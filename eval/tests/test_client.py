import pytest

from harness.client import ApiClient, ApiError
from tests.fake_api import FakeApi

SEARCH = r"/api/projects/p1/search"


def make_client(api: FakeApi, sleeps: list[float]) -> ApiClient:
    return ApiClient("http://api.test", "t" * 40, transport=api.transport(), sleep=sleeps.append)


def test_sends_bearer_token():
    seen = []
    api = FakeApi().route(
        "POST", SEARCH, lambda r: seen.append(r.headers["authorization"]) or (200, {"results": []})
    )

    make_client(api, []).search("p1", "q", 5)

    assert seen == ["Bearer " + "t" * 40]


def test_retries_after_429():
    api = FakeApi().queue("POST", SEARCH, (429, {"detail": "rate limit"}, {"Retry-After": "3"}))
    api.route("POST", SEARCH, (200, {"results": [{"rank": 1, "text": "x"}]}))
    sleeps: list[float] = []

    results, latency = make_client(api, sleeps).search("p1", "q", 5)

    assert results == [{"rank": 1, "text": "x"}]
    assert sleeps == [3]
    assert latency >= 0


def test_raises_after_three_5xx():
    api = FakeApi().route("POST", SEARCH, (500, {"detail": "boom"}))
    sleeps: list[float] = []

    with pytest.raises(ApiError) as exc:
        make_client(api, sleeps).search("p1", "q", 5)

    assert exc.value.status == 500
    assert sleeps == [2, 4, 8]
    assert len(api.calls("POST", SEARCH)) == 4


def test_4xx_raises_without_retry():
    api = FakeApi().route("POST", SEARCH, (404, {"detail": "project not found"}))
    sleeps: list[float] = []

    with pytest.raises(ApiError) as exc:
        make_client(api, sleeps).search("p1", "q", 5)

    assert exc.value.status == 404
    assert sleeps == []


def test_request_bodies():
    api = (
        FakeApi()
        .route("POST", r"/api/projects/", (200, {"id": "p9", "name": "eval-x"}))
        .route("POST", r"/api/documents/url", (200, {"document_id": "d1"}))
        .route("POST", r"/api/chat/", (200, {"content": "a", "sources": [], "contexts": []}))
        .route("DELETE", r"/api/chat/project/p9", (200, {"deleted": 0}))
    )
    client = make_client(api, [])

    assert client.create_project("eval-x") == "p9"
    assert client.ingest_url("p9", "https://x.dev/a.md") == "d1"
    reply, _ = client.chat("p9", "hello")
    client.clear_chat("p9")

    assert api.calls("POST", r"/api/documents/url") == [
        {"project_id": "p9", "url": "https://x.dev/a.md"}
    ]
    assert api.calls("POST", r"/api/chat/") == [{"project_id": "p9", "content": "hello"}]
    assert reply["content"] == "a"


def test_upload_pdf_sends_file(tmp_path):
    pdf = tmp_path / "x.pdf"
    pdf.write_bytes(b"%PDF-1.4 test")
    captured = []

    def upload(request):
        captured.append((request.url.params["project_id"], request.content))
        return 200, {"document_id": "d2"}

    api = FakeApi().route("POST", r"/api/documents/upload", upload)

    assert make_client(api, []).upload_pdf("p9", pdf, "handbook.pdf") == "d2"
    assert captured[0][0] == "p9"
    assert b'filename="handbook.pdf"' in captured[0][1]
    assert b"%PDF-1.4 test" in captured[0][1]


def test_create_project_reads_id():
    api = FakeApi().route("POST", r"/api/projects/", (200, {"id": "p1", "name": "n"}))

    assert make_client(api, []).create_project("n") == "p1"
