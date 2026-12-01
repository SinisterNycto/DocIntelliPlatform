import logging

import httpx
import pytest

from app.adapters.clerk import ClerkDirectory
from app.ports import DirectoryUnavailable

SECRET = "sk_test_supersecretvalue123"
USER = "user_2abc"
ORG = "org_2xyz"


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


class Clerk:
    """A scripted Clerk: `handler(request)` answers; every request is recorded."""

    def __init__(self, handler):
        self.handler = handler
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return self.handler(request)

    def transport(self):
        return httpx.MockTransport(self)


def listing(total: int):
    return lambda request: httpx.Response(
        200,
        json={
            "data": [{"object": "organization_membership"}] * min(total, 1),
            "total_count": total,
        },
    )


def make(handler, clock=None, **kw):
    clerk = Clerk(handler)
    directory = ClerkDirectory(SECRET, transport=clerk.transport(), clock=clock or Clock(), **kw)
    return directory, clerk


async def test_a_member_is_found_with_one_scoped_request():
    directory, clerk = make(listing(1))

    assert await directory.is_member(USER, ORG) is True

    (request,) = clerk.requests
    assert request.method == "GET"
    assert request.url.host == "api.clerk.com"
    assert request.url.path == f"/v1/organizations/{ORG}/memberships"
    assert request.url.params["user_id"] == USER
    assert request.url.params["limit"] == "1"
    assert request.headers["authorization"] == f"Bearer {SECRET}"


async def test_a_user_who_is_not_listed_is_not_a_member():
    directory, _ = make(listing(0))

    assert await directory.is_member(USER, ORG) is False


async def test_a_404_means_not_a_member():
    directory, _ = make(lambda r: httpx.Response(404, json={"errors": []}))

    assert await directory.is_member(USER, ORG) is False


async def test_answers_are_cached_for_the_ttl_then_asked_again():
    clock = Clock()
    answers = iter([1, 0])
    directory, clerk = make(lambda r: listing(next(answers))(r), clock=clock)

    assert await directory.is_member(USER, ORG) is True
    clock.now += 59
    assert await directory.is_member(USER, ORG) is True
    assert len(clerk.requests) == 1

    clock.now += 2  # 61 s after the first answer: the removal is seen
    assert await directory.is_member(USER, ORG) is False
    assert len(clerk.requests) == 2


async def test_a_no_answer_is_cached_too():
    directory, clerk = make(listing(0))

    assert await directory.is_member(USER, ORG) is False
    assert await directory.is_member(USER, ORG) is False
    assert len(clerk.requests) == 1


async def test_the_cache_is_per_user_and_org():
    directory, clerk = make(listing(1))

    await directory.is_member(USER, ORG)
    await directory.is_member("user_other", ORG)
    await directory.is_member(USER, "org_other")

    assert len(clerk.requests) == 3


@pytest.mark.parametrize("status", [401, 403, 429, 500, 503])
async def test_a_failing_clerk_means_unavailable(status):
    directory, _ = make(lambda r: httpx.Response(status, json={}))

    with pytest.raises(DirectoryUnavailable):
        await directory.is_member(USER, ORG)


async def test_a_timeout_means_unavailable():
    def boom(request):
        raise httpx.ReadTimeout("slow", request=request)

    directory, _ = make(boom)

    with pytest.raises(DirectoryUnavailable):
        await directory.is_member(USER, ORG)


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(200, content=b"<html>not json"),
        httpx.Response(200, json=["list"]),
        httpx.Response(200, json={"data": []}),
        httpx.Response(200, json={"data": [], "total_count": "many"}),
    ],
)
async def test_a_bad_body_means_unavailable(response):
    directory, _ = make(lambda r: response)

    with pytest.raises(DirectoryUnavailable):
        await directory.is_member(USER, ORG)


async def test_an_empty_secret_key_means_unavailable_without_a_request():
    clerk = Clerk(listing(1))
    directory = ClerkDirectory("", transport=clerk.transport())

    with pytest.raises(DirectoryUnavailable):
        await directory.is_member(USER, ORG)
    assert clerk.requests == []


async def test_an_expired_yes_with_clerk_down_never_fails_open():
    clock = Clock()
    state = {"down": False}

    def handler(request):
        return httpx.Response(500) if state["down"] else listing(1)(request)

    directory, _ = make(handler, clock=clock)
    assert await directory.is_member(USER, ORG) is True

    state["down"] = True
    clock.now += 30  # still fresh: cached answer is used
    assert await directory.is_member(USER, ORG) is True
    clock.now += 31  # now stale
    with pytest.raises(DirectoryUnavailable):
        await directory.is_member(USER, ORG)


async def test_a_failure_is_not_cached():
    state = {"down": True}

    def handler(request):
        return httpx.Response(500) if state["down"] else listing(1)(request)

    directory, _ = make(handler)
    with pytest.raises(DirectoryUnavailable):
        await directory.is_member(USER, ORG)

    state["down"] = False
    assert await directory.is_member(USER, ORG) is True


async def test_the_secret_key_is_in_no_log_or_exception(caplog):
    caplog.set_level(logging.DEBUG)
    failures = [
        lambda r: httpx.Response(401, json={"errors": [{"message": f"bad key {SECRET}"}]}),
        lambda r: httpx.Response(500, text=SECRET),
        lambda r: httpx.Response(200, content=SECRET.encode()),
    ]

    def boom(request):
        raise httpx.ConnectError(f"cannot connect with {request.headers['authorization']}")

    failures.append(boom)
    for handler in failures:
        directory, _ = make(handler)
        with pytest.raises(DirectoryUnavailable) as info:
            await directory.is_member(USER, ORG)
        assert SECRET not in str(info.value)
        assert SECRET not in repr(info.value)
        chain = info.value.__cause__ or info.value.__context__
        assert chain is None or SECRET not in str(chain)

    assert SECRET not in caplog.text
    assert all(SECRET not in record.getMessage() for record in caplog.records)


@pytest.mark.parametrize(
    ("user_id", "org_id"),
    [
        ("user/../x", ORG),
        ("..", ORG),
        (USER, "org_1/memberships"),
        (USER, ".."),
        ("", ORG),
        (USER, ""),
        ("user 1", ORG),
        ("user_1&limit=500", ORG),
    ],
)
async def test_odd_ids_are_refused_before_any_request(user_id, org_id):
    directory, clerk = make(listing(1))

    assert await directory.is_member(user_id, org_id) is False
    assert clerk.requests == []


async def test_the_cache_is_bounded():
    directory, _ = make(listing(1), max_entries=3)

    for n in range(5):
        await directory.is_member(f"user_{n}", ORG)

    assert len(directory._cache) <= 3
    assert ("user_4", ORG) in directory._cache
    assert ("user_0", ORG) not in directory._cache


async def test_the_fake_directory_follows_the_port():
    from tests.fakes.directory import FakeDirectory

    directory = FakeDirectory({(USER, ORG)})
    assert await directory.is_member(USER, ORG) is True
    assert await directory.is_member("x", ORG) is False
    directory.down = True
    with pytest.raises(DirectoryUnavailable):
        await directory.is_member(USER, ORG)


async def test_aclose_closes_the_client_and_a_later_question_opens_a_new_one():
    directory, _ = make(listing(1))
    await directory.aclose()  # nothing opened yet: fine
    await directory.is_member(USER, ORG)
    client = directory._client
    assert client is not None and not client.is_closed

    await directory.aclose()

    assert client.is_closed and directory._client is None
    await directory.is_member("user_other", ORG)
    assert directory._client is not None and not directory._client.is_closed
