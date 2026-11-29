from datetime import UTC, datetime, timedelta

from bson import ObjectId

from app.core.config import settings
from app.core.migrations import migrate_v1_messages

T0 = datetime(2026, 1, 1, tzinfo=UTC)


async def _project(db, user_id="user_a", **extra) -> str:
    row = {"user_id": user_id, "name": "p", "created_at": T0, **extra}
    return str((await db.projects.insert_one(row)).inserted_id)


async def _thread(db, project_id, user_id="user_a", minutes=0, title="t") -> str:
    at = T0 + timedelta(minutes=minutes)
    row = {
        "project_id": project_id,
        "user_id": user_id,
        "title": title,
        "title_set": False,
        "created_at": at,
        "updated_at": at,
    }
    return str((await db.threads.insert_one(row)).inserted_id)


async def _messages(db, thread_id, project_id, count, user_id="user_a") -> list[str]:
    ids = []
    for i in range(count):
        row = {
            "thread_id": thread_id,
            "project_id": project_id,
            "user_id": user_id,
            "role": "user" if i % 2 == 0 else "assistant",
            "content": f"m{i + 1}",
            "status": "complete",
            "created_at": T0 + timedelta(minutes=i),
        }
        ids.append(str((await db.messages.insert_one(row)).inserted_id))
    return ids


async def test_create_list_rename_delete_thread(client, db, login):
    login("user_a")
    pid = await _project(db)

    created = await client.post(f"/api/projects/{pid}/threads", json={})
    assert created.status_code == 201
    thread = created.json()
    assert thread["title"] == "New chat"
    assert thread["project_id"] == pid
    assert "_id" not in thread
    stored = await db.threads.find_one({"_id": ObjectId(thread["id"])})
    assert stored["title_set"] is False and stored["user_id"] == "user_a"

    explicit = await client.post(f"/api/projects/{pid}/threads", json={"title": "  Deploy  "})
    assert explicit.json()["title"] == "Deploy"
    assert (await db.threads.find_one({"_id": ObjectId(explicit.json()["id"])}))["title_set"]

    listed = await client.get(f"/api/projects/{pid}/threads")
    assert [t["id"] for t in listed.json()["items"]] == [explicit.json()["id"], thread["id"]]
    assert listed.json()["next_cursor"] is None

    assert (await client.get(f"/api/threads/{thread['id']}")).json()["title"] == "New chat"

    renamed = await client.patch(f"/api/threads/{thread['id']}", json={"title": "Renamed"})
    assert renamed.status_code == 200 and renamed.json()["title"] == "Renamed"
    assert (await db.threads.find_one({"_id": ObjectId(thread["id"])}))["title_set"] is True

    message_ids = await _messages(db, thread["id"], pid, 2)
    await db.query_traces.insert_one({"message_id": ObjectId(message_ids[1]), "project_id": pid})
    await db.query_traces.insert_one({"message_id": ObjectId(), "project_id": pid})
    other_thread = await _thread(db, pid)
    await _messages(db, other_thread, pid, 1)

    deleted = await client.delete(f"/api/threads/{thread['id']}")
    assert deleted.status_code == 204
    assert (await client.get(f"/api/threads/{thread['id']}")).status_code == 404
    assert await db.messages.count_documents({"thread_id": thread["id"]}) == 0
    assert await db.messages.count_documents({"thread_id": other_thread}) == 1
    assert await db.query_traces.count_documents({}) == 1
    assert await db.query_traces.count_documents({"message_id": ObjectId(message_ids[1])}) == 0


async def test_thread_validation(client, db, login):
    login("user_a")
    pid = await _project(db)
    tid = await _thread(db, pid)

    assert (
        await client.post(f"/api/projects/{pid}/threads", json={"title": ""})
    ).status_code == 422
    assert (
        await client.post(f"/api/projects/{pid}/threads", json={"title": "x" * 101})
    ).status_code == 422
    assert (
        await client.post(f"/api/projects/{pid}/threads", json={"user_id": "x"})
    ).status_code == 422
    assert (await client.patch(f"/api/threads/{tid}", json={})).status_code == 422
    assert (await client.patch(f"/api/threads/{tid}", json={"title": "   "})).status_code == 422
    assert (await client.get(f"/api/projects/{pid}/threads?limit=0")).status_code == 422
    assert (await client.get(f"/api/projects/{pid}/threads?limit=101")).status_code == 422
    assert (await client.get(f"/api/projects/{pid}/threads?cursor=zzz")).status_code == 400


async def test_list_threads_pages_newest_first(client, db, login):
    login("user_a")
    pid = await _project(db)
    ids = [await _thread(db, pid, minutes=i) for i in range(3)]

    first = (await client.get(f"/api/projects/{pid}/threads?limit=2")).json()
    assert [t["id"] for t in first["items"]] == [ids[2], ids[1]]
    assert first["next_cursor"]

    second = (
        await client.get(f"/api/projects/{pid}/threads?limit=2&cursor={first['next_cursor']}")
    ).json()
    assert [t["id"] for t in second["items"]] == [ids[0]]
    assert second["next_cursor"] is None


async def test_threads_are_per_user_within_a_project(client, db, login):
    pid = await _project(db, "user_a")
    mine = await _thread(db, pid, "user_a")
    theirs = await _thread(db, pid, "user_b")

    login("user_a")
    listed = (await client.get(f"/api/projects/{pid}/threads")).json()["items"]
    assert [t["id"] for t in listed] == [mine]
    assert (await client.get(f"/api/threads/{theirs}")).status_code == 404

    login("user_b")
    assert (await client.get(f"/api/projects/{pid}/threads")).status_code == 404
    assert (await client.get(f"/api/threads/{mine}")).status_code == 404


async def test_thread_limit_403(client, db, login, monkeypatch):
    monkeypatch.setattr(settings, "MAX_THREADS_PER_PROJECT", 2)
    login("user_a")
    pid = await _project(db)
    other = await _project(db)
    await _thread(db, pid)
    await _thread(db, pid, "user_b")  # not counted against user_a
    assert (await client.post(f"/api/projects/{pid}/threads", json={})).status_code == 201

    blocked = await client.post(f"/api/projects/{pid}/threads", json={})

    assert blocked.status_code == 403
    assert blocked.json()["detail"] == "thread limit reached"
    assert (await client.post(f"/api/projects/{other}/threads", json={})).status_code == 201


async def test_list_messages_pages_backwards_in_chronological_pages(client, db, login):
    login("user_a")
    pid = await _project(db)
    tid = await _thread(db, pid)
    await _messages(db, tid, pid, 5)

    page1 = (await client.get(f"/api/threads/{tid}/messages?limit=2")).json()
    assert [m["content"] for m in page1["items"]] == ["m4", "m5"]
    page2 = (
        await client.get(f"/api/threads/{tid}/messages?limit=2&cursor={page1['next_cursor']}")
    ).json()
    assert [m["content"] for m in page2["items"]] == ["m2", "m3"]
    page3 = (
        await client.get(f"/api/threads/{tid}/messages?limit=2&cursor={page2['next_cursor']}")
    ).json()
    assert [m["content"] for m in page3["items"]] == ["m1"]
    assert page3["next_cursor"] is None


async def test_message_fields(client, db, login):
    login("user_a")
    pid = await _project(db)
    tid = await _thread(db, pid)
    trace_id = ObjectId()
    citation = {
        "n": 1,
        "chunk_id": "c1",
        "document_id": "d1",
        "label": "Guide",
        "url": "https://example.com",
        "page": 3,
    }
    await db.messages.insert_one(
        {
            "thread_id": tid,
            "project_id": pid,
            "user_id": "user_a",
            "role": "assistant",
            "content": "answer [1]",
            "citations": [citation],
            "grounded": True,
            "status": "error",
            "error": {"code": "llm_error", "message": "boom"},
            "feedback": {"rating": "up", "comment": None, "at": T0},
            "trace_id": trace_id,
            "created_at": T0,
        }
    )

    [message] = (await client.get(f"/api/threads/{tid}/messages")).json()["items"]

    assert message["thread_id"] == tid and "_id" not in message
    # Stored before citations kept their section: it reads back as empty.
    assert message["citations"] == [{**citation, "heading_path": []}]
    assert message["grounded"] is True and message["status"] == "error"
    assert message["error"] == {"code": "llm_error", "message": "boom"}
    assert message["feedback"]["rating"] == "up" and message["feedback"]["comment"] is None
    assert message["has_trace"] is True
    assert "trace_id" not in message


async def test_v1_migrated_messages_list(client, db, login):
    login("user_a")
    pid = await _project(db)
    await db.messages.insert_one(
        {"project_id": pid, "role": "assistant", "content": "old", "created_at": T0}
    )
    await migrate_v1_messages(db)
    thread = await db.threads.find_one({"project_id": pid})

    page = (await client.get(f"/api/threads/{thread['_id']}/messages")).json()

    [message] = page["items"]
    assert message["content"] == "old"
    assert message["status"] == "complete"
    assert message["citations"] == []
    assert message["grounded"] is None
    assert message["feedback"] is None and message["error"] is None
    assert message["has_trace"] is False


async def test_thread_of_deleting_project_is_404(client, db, login):
    login("user_a")
    pid = await _project(db, status="deleting")
    tid = await _thread(db, pid)

    for response in (
        await client.get(f"/api/threads/{tid}"),
        await client.patch(f"/api/threads/{tid}", json={"title": "x"}),
        await client.delete(f"/api/threads/{tid}"),
        await client.get(f"/api/threads/{tid}/messages"),
    ):
        assert response.status_code == 404
        assert response.json()["detail"] == "thread not found"
    assert await db.threads.count_documents({}) == 1


async def test_malformed_missing_and_foreign_thread_have_one_body(client, db, login):
    pid = await _project(db, "user_a")
    tid = await _thread(db, pid)
    login("user_b")

    bodies = {
        (await client.get(f"/api/threads/{x}")).content for x in (tid, ObjectId(), "not-an-id")
    }

    assert len(bodies) == 1


async def test_thread_write_is_rate_limited(client, db, login):
    login("user_a")
    pid = await _project(db)

    codes = [
        (await client.post(f"/api/projects/{pid}/threads", json={})).status_code for _ in range(31)
    ]

    assert codes[:30] == [201] * 30 and codes[30] == 429
