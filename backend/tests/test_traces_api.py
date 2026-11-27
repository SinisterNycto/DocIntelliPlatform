"""GET /api/messages/{id}/trace: what a streamed answer recorded."""

from tests.test_chat_stream import QUESTION, assistant_message, make_thread, script, send_ok

TIMING_KEYS = {
    "condense", "embed", "dense", "lexical", "fuse", "fetch", "rerank", "ttft", "total",
}  # fmt: skip


async def test_trace_round_trip(client, db, login, services):
    login("user_a")
    _, tid = await make_thread(db, services)
    script(services, "Use cluster.fork() [1].")
    await send_ok(client, tid)
    message = await assistant_message(db, tid)

    response = await client.get(f"/api/messages/{message['_id']}/trace")

    assert response.status_code == 200, response.text
    trace = response.json()
    assert trace["message_id"] == str(message["_id"])
    assert trace["query"] == QUESTION
    assert trace["retrieval_mode"] in ("dense", "hybrid")
    assert set(trace["timings"]) == TIMING_KEYS
    assert trace["timings"]["total"] > 0 and trace["timings"]["embed"] is not None
    assert trace["candidates"]
    first = trace["candidates"][0]
    assert first["label"] == "https://x.dev/a"
    assert first["chunk_id"].startswith(first["document_id"])
    assert set(first) >= {"dense_rank", "lexical_rank", "fused_score", "rerank_score", "final_rank"}
    assert trace["models"]["embedder"] == services.embedder.id
    assert set(trace["tokens"]) == {"input", "output"}
    assert "_id" not in trace


async def test_trace_label_is_null_when_document_is_gone(client, db, login, services):
    login("user_a")
    _, tid = await make_thread(db, services)
    script(services, "Use cluster.fork() [1].")
    await send_ok(client, tid)
    message = await assistant_message(db, tid)
    await db.documents.delete_many({})

    trace = (await client.get(f"/api/messages/{message['_id']}/trace")).json()

    assert trace["candidates"] and all(c["label"] is None for c in trace["candidates"])


async def test_trace_missing_is_404(client, db, login, services):
    login("user_a")
    _, tid = await make_thread(db, services)
    script(services, "Use cluster.fork() [1].")
    await send_ok(client, tid)
    message = await assistant_message(db, tid)
    user = await db.messages.find_one({"thread_id": tid, "role": "user"})

    no_trace = await client.get(f"/api/messages/{user['_id']}/trace")
    await db.query_traces.delete_many({})
    expired = await client.get(f"/api/messages/{message['_id']}/trace")

    for response in (no_trace, expired):
        assert response.status_code == 404
        assert response.json()["detail"] == "trace not found"
