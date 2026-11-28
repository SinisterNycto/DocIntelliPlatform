"""Contract details a browser client relies on: UTC offsets, enums and CORS headers."""

from datetime import UTC, datetime, timedelta

from bson import ObjectId

from tests.test_chat_stream import make_thread, send_ok

DATETIME_KEYS = {"created_at", "updated_at", "at", "last_synced_at", "next_sync_at"}
ORIGIN = "http://localhost:5173"
URL = "https://93.184.216.34/docs/"


def stamps(value):
    """Every non-null datetime field in a JSON body, as `(key, value)`."""
    if isinstance(value, dict):
        for key, item in value.items():
            if key in DATETIME_KEYS and item is not None:
                yield key, item
            else:
                yield from stamps(item)
    elif isinstance(value, list):
        for item in value:
            yield from stamps(item)


def assert_utc(response, expected: int = 1):
    assert response.status_code < 300, response.text
    found = list(stamps(response.json()))
    assert len(found) >= expected, response.text
    for key, text in found:
        assert datetime.fromisoformat(text).utcoffset() == timedelta(0), f"{key}: {text}"


async def test_every_datetime_carries_an_offset(client, db, login, services):
    login("user_a")
    created = await client.post("/api/projects/", json={"name": "dates"})
    assert_utc(created)
    assert_utc(await client.get("/api/projects/"))
    assert_utc(await client.get(f"/api/projects/{created.json()['id']}"))

    pid, tid = await make_thread(db, services)
    thread = await client.post(f"/api/projects/{pid}/threads", json={})
    assert_utc(thread, 2)
    assert_utc(await client.get(f"/api/projects/{pid}/threads"), 4)
    assert_utc(await client.get(f"/api/threads/{tid}"), 2)
    assert_utc(await client.patch(f"/api/threads/{tid}", json={"title": "t"}), 2)

    events = await send_ok(client, tid)
    mid = events[-1][1]["message_id"]
    assert_utc(await client.put(f"/api/messages/{mid}/feedback", json={"rating": "down"}))
    assert_utc(await client.get(f"/api/threads/{tid}/messages"), 3)
    assert_utc(await client.get(f"/api/projects/{pid}/feedback"))
    assert_utc(await client.get(f"/api/messages/{mid}/trace"))

    source = await client.post(f"/api/projects/{pid}/sources", json={"type": "url", "url": URL})
    assert_utc(source)
    sid = source.json()["id"]
    now = datetime.now(UTC)
    await db.sources.update_one(
        {"_id": ObjectId(sid)},
        {"$set": {"sync.last_synced_at": now, "sync.next_sync_at": now}},
    )
    assert_utc(await client.get(f"/api/sources/{sid}"), 3)
    assert_utc(await client.get(f"/api/projects/{pid}/sources"), 3)
    assert_utc(await client.patch(f"/api/sources/{sid}", json={"schedule": "daily"}), 3)

    documents = await client.get(f"/api/projects/{pid}/documents")
    assert_utc(documents, 2)
    assert_utc(await client.get(f"/api/documents/{documents.json()[0]['id']}"), 2)


async def test_feedback_rating_filter_is_an_enum(app):
    parameters = app.openapi()["paths"]["/api/projects/{project_id}/feedback"]["get"]["parameters"]
    rating = next(p for p in parameters if p["name"] == "rating")

    assert {"type": "string", "enum": ["up", "down"]} in rating["schema"]["anyOf"]


async def test_cors_exposes_retry_after_and_request_id(client):
    response = await client.get("/", headers={"Origin": ORIGIN})

    assert response.headers["access-control-allow-origin"] == ORIGIN
    exposed = {h.strip() for h in response.headers["access-control-expose-headers"].split(",")}
    assert {"Retry-After", "X-Request-ID"} <= exposed
