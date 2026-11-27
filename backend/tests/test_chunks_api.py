"""GET /api/chunks/{id}: the passage behind a citation."""

from bson import ObjectId

from tests.seed import add_chunks, seed_document
from tests.test_chat_stream import T0


async def _project(db, user_id="user_a", **extra) -> str:
    row = {"user_id": user_id, "name": "p", "created_at": T0, **extra}
    return str((await db.projects.insert_one(row)).inserted_id)


async def test_chunk_passage_and_active_flag(client, db, login, services):
    login("user_a")
    pid = await _project(db)
    did = await seed_document(
        db, services, pid, [("Use cluster.fork().", 3)], kind="upload", filename="guide.pdf"
    )
    await db.chunks.update_one({"_id": f"{did}:1:0"}, {"$set": {"heading_path": ["Intro", "Run"]}})

    current = await client.get(f"/api/chunks/{did}:1:0")

    assert current.status_code == 200, current.text
    assert current.json() == {
        "chunk_id": f"{did}:1:0",
        "document_id": did,
        "text": "Use cluster.fork().",
        "heading_path": ["Intro", "Run"],
        "page": 3,
        "label": "guide.pdf (page 3)",
        "url": None,
        "active": True,
    }

    # The document moved to version 2; version 1's chunk is still stored.
    await db.documents.update_one({"_id": ObjectId(did)}, {"$set": {"active_version": 2}})
    await add_chunks(db, services, pid, did, 2, ["New text."])
    old = await client.get(f"/api/chunks/{did}:1:0")
    new = await client.get(f"/api/chunks/{did}:2:0")
    assert old.status_code == 200 and old.json()["active"] is False
    assert new.json()["active"] is True and new.json()["text"] == "New text."


async def test_chunk_of_url_document_has_url(client, db, login, services):
    login("user_a")
    pid = await _project(db)
    did = await seed_document(db, services, pid, ["text"], uri="https://x.dev/a")

    body = (await client.get(f"/api/chunks/{did}:1:0")).json()

    assert body["url"] == "https://x.dev/a" and body["label"] == "https://x.dev/a"


async def test_chunk_not_found_cases_are_identical(client, db, login, services):
    login("user_a")
    pid = await _project(db)
    did = await seed_document(db, services, pid, ["text"])
    gone = await seed_document(db, services, pid, ["text"], uri="https://x.dev/gone")
    await db.documents.update_one({"_id": ObjectId(gone)}, {"$set": {"status": "deleting"}})
    orphan = await seed_document(
        db, services, await _project(db, status="deleting"), ["text"], uri="https://x.dev/o"
    )
    no_document = f"{ObjectId()}:1:0"
    await db.chunks.insert_one(
        {"_id": no_document, "project_id": pid, "document_id": no_document.split(":")[0]}
    )

    unreachable = [
        f"{gone}:1:0",  # document deleting
        f"{orphan}:1:0",  # project deleting
        no_document,  # document missing
        f"{did}:1:9",  # no such chunk
        "not-a-chunk-id",
        "x:y:z",
    ]
    responses = [await client.get(f"/api/chunks/{c}") for c in unreachable]
    login("user_b")
    responses.append(await client.get(f"/api/chunks/{did}:1:0"))  # foreign

    assert {r.status_code for r in responses} == {404}
    assert {r.content for r in responses} == {b'{"detail":"passage not found"}'}
