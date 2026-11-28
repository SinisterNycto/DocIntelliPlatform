"""Sources API: create, list, read, schedule, sync now and delete."""

from datetime import UTC, datetime, timedelta

import pytest
from bson import ObjectId

from app.api.sources import clamp_caps
from app.core.config import settings

URL = "https://93.184.216.34/docs/"  # an IP literal is "public" without a DNS lookup
SITEMAP = "https://93.184.216.34/sitemap.xml"


@pytest.fixture
async def project_id(db, login):
    login("user_a")
    oid = ObjectId()
    await db.projects.insert_one({"_id": oid, "user_id": "user_a", "name": "p"})
    return str(oid)


async def create(client, project_id, **body):
    body = {"type": "url", "url": URL, **body}
    return await client.post(f"/api/projects/{project_id}/sources", json=body)


async def add_source(db, project_id, *, url=URL, status="idle", schedule="off", age_s=0, **sync):
    now = datetime.now(UTC)
    row = {
        "project_id": project_id,
        "user_id": "user_a",
        "type": "url",
        "key": f"url:{url}",
        "config": {"type": "url", "url": url},
        "sync": {
            "schedule": schedule,
            "status": status,
            "run_id": "r0",
            "started_at": now,
            "last_synced_at": None,
            "next_sync_at": None,
            "error": None,
            "stats": {},
            **sync,
        },
        "created_at": now - timedelta(seconds=age_s),
    }
    return str((await db.sources.insert_one(row)).inserted_id)


async def add_document(db, project_id, source_id, uri, status="ready"):
    now = datetime.now(UTC)
    row = {
        "project_id": project_id,
        "source_id": source_id,
        "kind": "url",
        "uri": uri,
        "filename": uri,
        "status": status,
        "version": 1,
        "created_at": now,
        "status_changed_at": now,
    }
    return str((await db.documents.insert_one(row)).inserted_id)


async def test_create_url_source_claims_and_enqueues(client, db, project_id, celery_tasks):
    response = await create(client, project_id)

    assert response.status_code == 202
    body = response.json()
    assert body["project_id"] == project_id and body["type"] == "url"
    assert body["config"] == {"type": "url", "url": URL}
    assert body["sync"]["status"] == "queued" and body["sync"]["schedule"] == "off"
    assert body["sync"]["error"] is None and body["sync"]["next_sync_at"] is None
    assert body["sync"]["stats"] == {
        "found": 0,
        "queued": 0,
        "unchanged": 0,
        "removed": 0,
        "skipped_quota": 0,
        "failed": 0,
    }
    assert body["documents"] == {"total": 0, "ready": 0, "working": 0, "failed": 0}
    row = await db.sources.find_one({"_id": ObjectId(body["id"])})
    assert (row["user_id"], row["key"]) == ("user_a", f"url:{URL}")
    assert celery_tasks.calls == [("sync_source", body["id"], row["sync"]["run_id"])]


async def test_create_sitemap_source(client, db, project_id, celery_tasks, monkeypatch):
    monkeypatch.setattr(settings, "SOURCE_MAX_DOCUMENTS", 150)

    response = await client.post(
        f"/api/projects/{project_id}/sources",
        json={"type": "sitemap", "url": SITEMAP, "max_pages": 1000, "path_prefix": "/docs/"},
    )

    assert response.status_code == 202
    body = response.json()
    assert body["type"] == "sitemap"
    assert body["config"] == {
        "type": "sitemap",
        "url": SITEMAP,
        "max_pages": 150,  # clamped to SOURCE_MAX_DOCUMENTS
        "path_prefix": "/docs/",
    }
    assert body["sync"]["schedule"] == "weekly" and body["sync"]["status"] == "queued"
    row = await db.sources.find_one({"_id": ObjectId(body["id"])})
    assert row["key"] == f"sitemap:{SITEMAP}" and row["config"]["max_pages"] == 150
    assert celery_tasks.calls == [("sync_source", body["id"], row["sync"]["run_id"])]


async def test_sitemap_source_defaults(client, db, project_id):
    response = await client.post(
        f"/api/projects/{project_id}/sources", json={"type": "sitemap", "url": SITEMAP}
    )

    assert response.status_code == 202
    assert response.json()["config"] == {
        "type": "sitemap",
        "url": SITEMAP,
        "max_pages": 200,
        "path_prefix": None,
    }


async def test_same_site_as_url_and_as_sitemap_are_different_sources(client, db, project_id):
    assert (await create(client, project_id, url=SITEMAP)).status_code == 202
    response = await client.post(
        f"/api/projects/{project_id}/sources", json={"type": "sitemap", "url": SITEMAP}
    )

    assert response.status_code == 202


async def test_private_sitemap_source_is_400(client, db, project_id, celery_tasks):
    response = await client.post(
        f"/api/projects/{project_id}/sources",
        json={"type": "sitemap", "url": "http://169.254.169.254/sitemap.xml"},
    )

    assert response.status_code == 400
    assert await db.sources.count_documents({}) == 0 and celery_tasks.calls == []


@pytest.mark.parametrize("prefix", ["docs", "/a b", "/docs?x=1", "/docs#frag", "/" + "a" * 200])
async def test_sitemap_bad_path_prefix_422(client, db, project_id, celery_tasks, prefix):
    response = await client.post(
        f"/api/projects/{project_id}/sources",
        json={"type": "sitemap", "url": SITEMAP, "path_prefix": prefix},
    )

    assert response.status_code == 422
    assert await db.sources.count_documents({}) == 0 and celery_tasks.calls == []


@pytest.mark.parametrize("max_pages", [0, 1001, -5])
async def test_sitemap_max_pages_out_of_range_422(client, project_id, max_pages):
    response = await client.post(
        f"/api/projects/{project_id}/sources",
        json={"type": "sitemap", "url": SITEMAP, "max_pages": max_pages},
    )

    assert response.status_code == 422


async def test_schedule_is_stored(client, db, project_id):
    response = await create(client, project_id, schedule="weekly")

    assert response.status_code == 202
    assert response.json()["sync"]["schedule"] == "weekly"


async def test_private_url_source_is_400(client, db, project_id, celery_tasks):
    for url in ("http://127.0.0.1:8000/", "http://169.254.169.254/latest/meta-data"):
        response = await create(client, project_id, url=url)

        assert response.status_code == 400
        assert response.json() == {"detail": "url must be a public http(s) address"}
    assert await db.sources.count_documents({}) == 0
    assert celery_tasks.calls == []


@pytest.mark.parametrize("body", [{"type": "url"}, {"type": "sitemap"}])
async def test_url_with_credentials_is_400(client, db, project_id, celery_tasks, body):
    response = await client.post(
        f"/api/projects/{project_id}/sources",
        json={**body, "url": "https://user:secret@93.184.216.34/sitemap.xml"},
    )

    assert response.status_code == 400
    assert response.json() == {"detail": "url must not contain credentials"}
    assert await db.sources.count_documents({}) == 0 and celery_tasks.calls == []


async def test_non_http_url_is_validation_422(client, db, project_id, celery_tasks):
    response = await create(client, project_id, url="file:///etc/passwd")

    assert response.status_code == 422
    assert isinstance(response.json()["detail"], list)
    assert await db.sources.count_documents({}) == 0
    assert celery_tasks.calls == []


async def test_duplicate_source_409(client, db, project_id, celery_tasks):
    assert (await create(client, project_id)).status_code == 202

    response = await create(client, project_id)

    assert response.status_code == 409
    assert response.json() == {"detail": "this source already exists"}
    assert await db.sources.count_documents({}) == 1
    assert len(celery_tasks.calls) == 1


async def test_source_limit_403(client, db, project_id, monkeypatch, celery_tasks):
    monkeypatch.setattr(settings, "MAX_SOURCES_PER_PROJECT", 1)
    assert (await create(client, project_id)).status_code == 202

    response = await create(client, project_id, url="https://93.184.216.34/other")

    assert response.status_code == 403
    assert response.json() == {"detail": "source limit reached"}
    assert await db.sources.count_documents({}) == 1


async def test_same_url_in_another_project_is_allowed(client, db, project_id, login):
    other = ObjectId()
    await db.projects.insert_one({"_id": other, "user_id": "user_a", "name": "q"})
    assert (await create(client, project_id)).status_code == 202

    assert (await create(client, str(other))).status_code == 202


async def test_create_into_a_project_indexed_with_another_embedder_is_409(
    client, db, login, celery_tasks
):
    login("user_a")
    oid = ObjectId()
    await db.projects.insert_one(
        {"_id": oid, "user_id": "user_a", "name": "p", "embedder_id": "BAAI/bge-small-en-v1.5"}
    )

    response = await create(client, str(oid))

    assert response.status_code == 409
    assert "new project" in response.json()["detail"]
    assert celery_tasks.calls == [] and await db.sources.count_documents({}) == 0


async def test_extra_fields_rejected(client, db, project_id, celery_tasks):
    for extra in ({"user_id": "user_b"}, {"max_pages": 5}, {"schedule": "hourly"}):
        response = await create(client, project_id, **extra)

        assert response.status_code == 422
    unknown = await client.post(
        f"/api/projects/{project_id}/sources", json={"type": "ftp", "url": URL}
    )
    assert unknown.status_code == 422
    assert await db.sources.count_documents({}) == 0
    assert celery_tasks.calls == []


def test_max_pages_clamped_to_setting(monkeypatch):
    monkeypatch.setattr(settings, "SOURCE_MAX_DOCUMENTS", 150)

    config = clamp_caps({"type": "sitemap", "url": URL, "max_pages": 1000, "path_prefix": None})
    git = clamp_caps({"type": "git", "url": URL, "max_files": 999})
    small = clamp_caps({"type": "sitemap", "url": URL, "max_pages": 20})

    assert config["max_pages"] == 150 and git["max_files"] == 150 and small["max_pages"] == 20
    assert clamp_caps({"type": "url", "url": URL}) == {"type": "url", "url": URL}


async def test_list_sources_counts_documents(client, db, project_id):
    first = await add_source(db, project_id, url="https://93.184.216.34/a", age_s=60)
    second = await add_source(db, project_id, url="https://93.184.216.34/b")
    for n, status in enumerate(("ready", "ready", "embedding", "queued", "failed", "deleting")):
        await add_document(db, project_id, first, f"https://93.184.216.34/a/{n}", status)
    await add_document(db, project_id, second, "https://93.184.216.34/b/0")
    await add_document(db, project_id, None, "upload:x.md", "ready")  # not part of any source
    await add_document(db, "other-project", first, "https://93.184.216.34/a/9")

    response = await client.get(f"/api/projects/{project_id}/sources")

    assert response.status_code == 200
    rows = {r["id"]: r for r in response.json()}
    assert rows[first]["documents"] == {"total": 5, "ready": 2, "working": 2, "failed": 1}
    assert rows[second]["documents"] == {"total": 1, "ready": 1, "working": 0, "failed": 0}
    assert response.json()[0]["id"] == second  # newest first


async def test_get_source(client, db, project_id):
    source_id = await add_source(db, project_id, status="failed")
    await db.sources.update_one(
        {"_id": ObjectId(source_id)},
        {"$set": {"sync.error": {"code": "boom", "message": "it broke"}}},
    )

    response = await client.get(f"/api/sources/{source_id}")

    assert response.status_code == 200
    body = response.json()
    assert body["id"] == source_id
    assert body["sync"]["status"] == "failed"
    assert body["sync"]["error"] == {"code": "boom", "message": "it broke"}


async def test_missing_malformed_or_foreign_source_is_one_404(client, db, project_id, login):
    source_id = await add_source(db, project_id)
    login("user_b")

    bodies = {
        (await client.get(f"/api/sources/{ref}")).content
        for ref in (source_id, str(ObjectId()), "not-an-id")
    }

    assert len(bodies) == 1
    assert (await client.get(f"/api/sources/{source_id}")).json() == {"detail": "source not found"}


async def test_source_of_a_deleting_project_is_404(client, db, project_id):
    source_id = await add_source(db, project_id)
    await db.projects.update_one({"_id": ObjectId(project_id)}, {"$set": {"status": "deleting"}})

    assert (await client.get(f"/api/sources/{source_id}")).status_code == 404


async def test_patch_schedule_sets_next_sync(client, db, project_id):
    source_id = await add_source(db, project_id)
    before = datetime.now(UTC)

    daily = await client.patch(f"/api/sources/{source_id}", json={"schedule": "daily"})
    weekly = await client.patch(f"/api/sources/{source_id}", json={"schedule": "weekly"})
    off = await client.patch(f"/api/sources/{source_id}", json={"schedule": "off"})

    assert [r.status_code for r in (daily, weekly, off)] == [200, 200, 200]
    assert daily.json()["sync"]["schedule"] == "daily"
    next_daily = datetime.fromisoformat(daily.json()["sync"]["next_sync_at"])
    next_weekly = datetime.fromisoformat(weekly.json()["sync"]["next_sync_at"])
    assert timedelta(hours=23) < next_daily.replace(tzinfo=UTC) - before < timedelta(hours=25)
    assert (
        timedelta(days=6, hours=23)
        < next_weekly.replace(tzinfo=UTC) - before
        < timedelta(days=7, hours=1)
    )
    assert off.json()["sync"]["schedule"] == "off" and off.json()["sync"]["next_sync_at"] is None
    row = await db.sources.find_one({"_id": ObjectId(source_id)})
    assert row["sync"]["schedule"] == "off" and row["sync"]["next_sync_at"] is None


async def test_patch_rejects_bad_schedule_and_extra_fields(client, db, project_id):
    source_id = await add_source(db, project_id)

    for body in ({"schedule": "hourly"}, {"schedule": "daily", "url": URL}, {}):
        response = await client.patch(f"/api/sources/{source_id}", json=body)

        assert response.status_code == 422


async def test_sync_now_claims_a_run_and_enqueues(client, db, project_id, celery_tasks):
    source_id = await add_source(db, project_id, status="failed")
    await db.sources.update_one(
        {"_id": ObjectId(source_id)}, {"$set": {"sync.error": {"code": "x", "message": "y"}}}
    )

    response = await client.post(f"/api/sources/{source_id}/sync")

    assert response.status_code == 202
    assert response.json()["sync"]["status"] == "queued"
    assert response.json()["sync"]["error"] is None
    row = await db.sources.find_one({"_id": ObjectId(source_id)})
    assert row["sync"]["run_id"] != "r0"
    assert celery_tasks.calls == [("sync_source", source_id, row["sync"]["run_id"])]


@pytest.mark.parametrize("status", ["queued", "running"])
async def test_sync_now_409_while_running(client, db, project_id, celery_tasks, status):
    source_id = await add_source(db, project_id, status=status)

    response = await client.post(f"/api/sources/{source_id}/sync")

    assert response.status_code == 409
    assert response.json() == {"detail": "a sync is already running"}
    assert celery_tasks.calls == []
    row = await db.sources.find_one({"_id": ObjectId(source_id)})
    assert (row["sync"]["status"], row["sync"]["run_id"]) == (status, "r0")


async def test_sync_now_into_a_project_indexed_with_another_embedder_is_409(
    client, db, project_id, celery_tasks
):
    source_id = await add_source(db, project_id)
    await db.projects.update_one(
        {"_id": ObjectId(project_id)}, {"$set": {"embedder_id": "BAAI/bge-small-en-v1.5"}}
    )

    response = await client.post(f"/api/sources/{source_id}/sync")

    assert response.status_code == 409 and "new project" in response.json()["detail"]
    assert celery_tasks.calls == []


async def test_delete_source_hides_documents_and_enqueues(client, db, project_id, celery_tasks):
    source_id = await add_source(db, project_id)
    mine = [
        await add_document(db, project_id, source_id, f"https://93.184.216.34/docs/{n}")
        for n in range(2)
    ]
    other_source = await add_source(db, project_id, url="https://93.184.216.34/else")
    kept = await add_document(db, project_id, other_source, "https://93.184.216.34/else/0")

    response = await client.delete(f"/api/sources/{source_id}")

    assert response.status_code == 202
    assert response.json() == {"status": "accepted", "message": "source deletion started"}
    assert await db.sources.find_one({"_id": ObjectId(source_id)}) is None
    for doc_id in mine:
        assert (await db.documents.find_one({"_id": ObjectId(doc_id)}))["status"] == "deleting"
    assert (await db.documents.find_one({"_id": ObjectId(kept)}))["status"] == "ready"
    assert celery_tasks.calls == [("delete_source_documents", source_id, project_id)]
    assert (await client.get(f"/api/sources/{source_id}")).status_code == 404


async def test_source_rate_limit_buckets(client, db, project_id, celery_tasks):
    source_id = await add_source(db, project_id)
    statuses = []
    for _ in range(8):
        statuses.append((await client.post(f"/api/sources/{source_id}/sync")).status_code)
        await db.sources.update_one({"_id": ObjectId(source_id)}, {"$set": {"sync.status": "idle"}})

    assert statuses == [202] * 6 + [429, 429]


# --- git sources ---

REPO = "https://github.com/acme/docs"


async def create_git(client, project_id, **body):
    body = {"type": "git", "url": REPO, **body}
    return await client.post(f"/api/projects/{project_id}/sources", json=body)


async def test_create_git_source(client, db, project_id, celery_tasks, monkeypatch):
    monkeypatch.setattr(settings, "SOURCE_MAX_DOCUMENTS", 150)

    response = await create_git(
        client, project_id, ref="v1.0", paths=["docs", "README.md"], max_files=1000
    )

    assert response.status_code == 202
    body = response.json()
    assert body["type"] == "git"
    assert body["config"] == {
        "type": "git",
        "url": REPO,
        "ref": "v1.0",
        "paths": ["docs", "README.md"],
        "max_files": 150,  # clamped to SOURCE_MAX_DOCUMENTS
    }
    assert body["sync"]["schedule"] == "weekly" and body["sync"]["status"] == "queued"
    row = await db.sources.find_one({"_id": ObjectId(body["id"])})
    assert row["key"] == "git:github.com/acme/docs@v1.0"
    assert celery_tasks.calls == [("sync_source", body["id"], row["sync"]["run_id"])]


async def test_git_source_defaults_and_key_ignores_url_spelling(client, db, project_id):
    response = await create_git(client, project_id)

    assert response.status_code == 202
    assert response.json()["config"] == {
        "type": "git",
        "url": REPO,
        "ref": "HEAD",
        "paths": [],
        "max_files": 200,
    }
    row = await db.sources.find_one({})
    assert row["key"] == "git:github.com/acme/docs@HEAD"
    # the same repository and ref written another way is the same source
    again = await create_git(client, project_id, url="https://GITHUB.com/acme/docs.git/")
    assert again.status_code == 409
    # another ref is another source
    assert (await create_git(client, project_id, ref="main")).status_code == 202


@pytest.mark.parametrize(
    "url,detail",
    [
        ("https://bitbucket.org/acme/docs", "unsupported git host"),
        ("https://93.184.216.34/acme/docs", "unsupported git host"),
        ("https://gitlab.com.evil.com/acme/docs", "unsupported git host"),
        ("http://github.com/acme/docs", "invalid repository url"),
        ("https://github.com/acme", "invalid repository url"),
        ("https://github.com/acme/docs/issues", "invalid repository url"),
    ],
)
async def test_git_source_unsupported_host_400(client, db, project_id, celery_tasks, url, detail):
    response = await create_git(client, project_id, url=url)

    assert response.status_code == 400
    assert response.json() == {"detail": detail}
    assert await db.sources.count_documents({}) == 0 and celery_tasks.calls == []


async def test_git_source_with_credentials_is_400(client, db, project_id, celery_tasks):
    response = await create_git(client, project_id, url="https://user:secret@github.com/a/b")

    assert response.status_code == 400
    assert response.json() == {"detail": "url must not contain credentials"}
    assert await db.sources.count_documents({}) == 0


async def test_git_source_does_not_resolve_the_user_url(
    client, db, project_id, celery_tasks, monkeypatch
):
    def boom(url):
        raise AssertionError("the user's URL is never fetched for a git source")

    monkeypatch.setattr("app.api.sources.assert_public_http_url", boom)

    assert (await create_git(client, project_id)).status_code == 202


@pytest.mark.parametrize("ref", ["has space", "a?b", "a%2e%2e", "x" * 201, ""])
async def test_git_source_bad_ref_422(client, db, project_id, celery_tasks, ref):
    response = await create_git(client, project_id, ref=ref)

    assert response.status_code == 422
    assert celery_tasks.calls == []


async def test_git_source_dotdot_ref_is_400(client, db, project_id, celery_tasks):
    response = await create_git(client, project_id, ref="a..b")

    assert response.status_code == 400
    assert response.json() == {"detail": "invalid repository url"}


@pytest.mark.parametrize(
    "extra",
    [
        {"paths": ["../etc"]},
        {"paths": ["docs/../../x"]},
        {"paths": ["x" * 201]},
        {"paths": [f"d{i}" for i in range(21)]},
        {"max_files": 0},
        {"max_files": 1001},
        {"max_pages": 5},
    ],
)
async def test_git_source_bad_fields_422(client, db, project_id, celery_tasks, extra):
    response = await create_git(client, project_id, **extra)

    assert response.status_code == 422
    assert celery_tasks.calls == []


# --- a broker that can't be reached ---


@pytest.fixture
def broker_down(monkeypatch):
    from app.tasks import enqueue

    async def refuse(source_id, run_id):
        raise ConnectionError("broker unreachable")

    def down():
        monkeypatch.setattr(enqueue, "enqueue_sync_source", refuse)

    return down


async def test_create_that_cannot_be_enqueued_leaves_no_source(
    client, db, project_id, broker_down, monkeypatch
):
    from app.tasks import enqueue

    working = enqueue.enqueue_sync_source
    broker_down()
    with pytest.raises(ConnectionError):
        await create(client, project_id)

    assert await db.sources.count_documents({}) == 0

    monkeypatch.setattr(enqueue, "enqueue_sync_source", working)
    assert (await create(client, project_id)).status_code == 202  # a retry is not a 409


async def test_sync_now_that_cannot_be_enqueued_fails_the_run(client, db, project_id, broker_down):
    source_id = await add_source(db, project_id, schedule="daily")
    broker_down()

    with pytest.raises(ConnectionError):
        await client.post(f"/api/sources/{source_id}/sync")

    state = (await db.sources.find_one({"_id": ObjectId(source_id)}))["sync"]
    assert (state["status"], state["error"]["code"]) == ("failed", "enqueue_failed")
    assert state["next_sync_at"] is not None
