"""Thumbs feedback on answers, and the project's feedback list."""

from datetime import UTC, datetime, timedelta

import pytest
from bson import ObjectId

from tests.test_chat_stream import QUESTION, assistant_message, make_thread, script, send_ok
from tests.test_threads import T0


async def answered(client, db, services, user_id="user_a"):
    """A streamed exchange. Returns (project id, thread id, assistant message id)."""
    pid, tid = await make_thread(db, services, user_id=user_id)
    script(services, "Use cluster.fork() [1].")
    await send_ok(client, tid)
    return pid, tid, str((await assistant_message(db, tid))["_id"])


async def test_feedback_set_replace_clear(client, db, login, services):
    login("user_a")
    _, _, mid = await answered(client, db, services)

    first = await client.put(f"/api/messages/{mid}/feedback", json={"rating": "down"})
    assert first.status_code == 200
    assert first.json()["rating"] == "down" and first.json()["comment"] is None
    stored = (await db.messages.find_one({"_id": ObjectId(mid)}))["feedback"]
    assert stored["rating"] == "down"

    second = await client.put(
        f"/api/messages/{mid}/feedback", json={"rating": "up", "comment": "thanks"}
    )
    assert second.status_code == 200
    assert (second.json()["rating"], second.json()["comment"]) == ("up", "thanks")
    stored = (await db.messages.find_one({"_id": ObjectId(mid)}))["feedback"]
    assert (stored["rating"], stored["comment"]) == ("up", "thanks")

    cleared = await client.delete(f"/api/messages/{mid}/feedback")
    assert cleared.status_code == 204
    assert "feedback" not in await db.messages.find_one({"_id": ObjectId(mid)})
    assert (await client.delete(f"/api/messages/{mid}/feedback")).status_code == 204


async def test_feedback_on_user_message_is_400(client, db, login, services):
    login("user_a")
    _, tid, _ = await answered(client, db, services)
    user = await db.messages.find_one({"thread_id": tid, "role": "user"})

    response = await client.put(f"/api/messages/{user['_id']}/feedback", json={"rating": "up"})

    assert response.status_code == 400
    assert response.json()["detail"] == "feedback is only for answers"


@pytest.mark.parametrize("status", ["error", "incomplete"])
async def test_feedback_on_error_message_is_400(client, db, login, services, status):
    login("user_a")
    _, _, mid = await answered(client, db, services)
    await db.messages.update_one({"_id": ObjectId(mid)}, {"$set": {"status": status}})

    response = await client.put(f"/api/messages/{mid}/feedback", json={"rating": "down"})

    assert response.status_code == 400
    assert "feedback" not in await db.messages.find_one({"_id": ObjectId(mid)})


async def test_comment_too_long_is_422(client, db, login, services):
    login("user_a")
    _, _, mid = await answered(client, db, services)

    too_long = await client.put(
        f"/api/messages/{mid}/feedback", json={"rating": "down", "comment": "x" * 1001}
    )
    exact = await client.put(
        f"/api/messages/{mid}/feedback", json={"rating": "down", "comment": "x" * 1000}
    )
    bad_rating = await client.put(f"/api/messages/{mid}/feedback", json={"rating": "meh"})
    extra = await client.put(f"/api/messages/{mid}/feedback", json={"rating": "up", "x": 1})

    assert too_long.status_code == 422
    assert exact.status_code == 200
    assert bad_rating.status_code == 422 and extra.status_code == 422


async def _rate(db, mid, rating, minutes, comment=None):
    feedback = {"rating": rating, "comment": comment, "at": T0 + timedelta(minutes=minutes)}
    await db.messages.update_one({"_id": ObjectId(mid)}, {"$set": {"feedback": feedback}})


async def test_list_feedback_filters_and_pages(client, db, login, services):
    login("user_a")
    pid, tid = await make_thread(db, services)
    script(services, "Use cluster.fork() [1].")
    ids = []
    for i in range(3):
        await send_ok(client, tid, f"{QUESTION} {i}")
    async for row in db.messages.find({"thread_id": tid, "role": "assistant"}).sort("created_at"):
        ids.append(str(row["_id"]))
    await _rate(db, ids[0], "down", 1, "wrong")
    await _rate(db, ids[1], "up", 2)
    await _rate(db, ids[2], "down", 3)

    downs = await client.get(f"/api/projects/{pid}/feedback?rating=down")
    assert downs.status_code == 200
    items = downs.json()["items"]
    assert [i["message_id"] for i in items] == [ids[2], ids[0]]
    assert items[0]["question"] == f"{QUESTION} 2"
    # Follow-up questions are condensed by the (scripted) LLM, so the query is the trace's.
    trace = await db.query_traces.find_one({"message_id": ObjectId(ids[2])})
    assert items[0]["query"] == trace["query"]
    assert items[0]["answer"] == "Use cluster.fork() [1]."
    assert items[0]["citations"][0]["n"] == 1 and items[0]["grounded"] is True
    assert items[0]["thread_id"] == tid and items[0]["rating"] == "down"
    assert items[1]["comment"] == "wrong"
    assert downs.json()["next_cursor"] is None

    everything = await client.get(f"/api/projects/{pid}/feedback")
    assert [i["message_id"] for i in everything.json()["items"]] == [ids[2], ids[1], ids[0]]

    # An expired trace leaves the question and drops only the query.
    await db.query_traces.delete_many({})
    item = (await client.get(f"/api/projects/{pid}/feedback?rating=down")).json()["items"][0]
    assert item["query"] is None and item["question"] == f"{QUESTION} 2"

    first = await client.get(f"/api/projects/{pid}/feedback?limit=2")
    assert [i["message_id"] for i in first.json()["items"]] == [ids[2], ids[1]]
    cursor = first.json()["next_cursor"]
    assert cursor
    rest = await client.get(f"/api/projects/{pid}/feedback?limit=2&cursor={cursor}")
    assert [i["message_id"] for i in rest.json()["items"]] == [ids[0]]
    assert rest.json()["next_cursor"] is None

    assert (await client.get(f"/api/projects/{pid}/feedback?cursor=junk")).status_code == 400
    assert (await client.get(f"/api/projects/{pid}/feedback?rating=meh")).status_code == 422


async def test_list_feedback_is_only_the_callers(client, db, login, services):
    login("user_a")
    pid, _, mid = await answered(client, db, services)
    await _rate(db, mid, "down", 1)
    # Another user's rated message in the same project.
    await db.messages.insert_one(
        {
            "thread_id": str(ObjectId()),
            "project_id": pid,
            "user_id": "user_b",
            "role": "assistant",
            "content": "other",
            "status": "complete",
            "feedback": {"rating": "down", "comment": None, "at": datetime.now(UTC)},
            "created_at": T0,
        }
    )

    items = (await client.get(f"/api/projects/{pid}/feedback")).json()["items"]

    assert [i["message_id"] for i in items] == [mid]
