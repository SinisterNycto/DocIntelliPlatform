"""Streaming answers: event order, validation, persistence and the failure paths."""

import asyncio
import json
from datetime import UTC, datetime, timedelta

import pytest
from bson import ObjectId

from app.core.config import settings
from app.rag import answer
from app.rag.answer import NO_DOCUMENTS
from app.services.chat import stream_turn
from tests.fakes.llm import ScriptedLLM
from tests.seed import seed_document
from tests.sse import parse_sse

T0 = datetime(2026, 1, 1, tzinfo=UTC)
QUESTION = "how do I start workers?"
CHUNK = "Use cluster.fork() to start workers."


async def make_thread(db, services, texts=(CHUNK,), user_id="user_a", **project_extra):
    """A project (with `texts` as one ready document) and an empty thread. Returns (pid, tid)."""
    pid = str(
        (
            await db.projects.insert_one(
                {"user_id": user_id, "name": "p", "created_at": T0, **project_extra}
            )
        ).inserted_id
    )
    if texts:
        await seed_document(db, services, pid, list(texts))
    thread = await db.threads.insert_one(
        {
            "project_id": pid,
            "user_id": user_id,
            "title": "New chat",
            "title_set": False,
            "created_at": T0,
            "updated_at": T0,
        }
    )
    return pid, str(thread.inserted_id)


def script(services, reply, **options):
    services.llm = ScriptedLLM(lambda messages: reply, **options)
    return services.llm


async def send(client, tid, content=QUESTION):
    return await client.post(f"/api/threads/{tid}/messages", json={"content": content})


async def send_ok(client, tid, content=QUESTION):
    response = await send(client, tid, content)
    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith("text/event-stream")
    return parse_sse(response.text)


async def assistant_message(db, tid):
    return await db.messages.find_one({"thread_id": tid, "role": "assistant"})


def names(events):
    return [name for name, _ in events]


async def test_stream_event_order(client, db, login, services):
    login("user_a")
    _, tid = await make_thread(db, services)
    script(services, "Use cluster.fork() [1].")

    events = await send_ok(client, tid)

    assert names(events)[0] == "retrieval"
    assert names(events)[-2:] == ["citations", "done"]
    tokens = [data["text"] for name, data in events if name == "token"]
    assert len(tokens) > 1
    assert "".join(tokens) == "Use cluster.fork() [1]."
    assert names(events).count("citations") == names(events).count("done") == 1
    retrieval = events[0][1]
    assert retrieval["thread_id"] == tid
    assert retrieval["query"]
    assert retrieval["passages"][0]["n"] == 1
    assert retrieval["passages"][0]["text"] == CHUNK
    done = events[-1][1]
    stored = await assistant_message(db, tid)
    assert done == {"message_id": str(stored["_id"]), "grounded": True, "refused": False}
    assert retrieval["message_id"] == done["message_id"]
    user = await db.messages.find_one({"thread_id": tid, "role": "user"})
    assert retrieval["user_message_id"] == str(user["_id"])
    assert user["content"] == QUESTION and user["status"] == "complete"
    assert stored["created_at"] > user["created_at"]


async def test_stream_persists_message_and_trace(client, db, login, services):
    login("user_a")
    pid, tid = await make_thread(db, services)
    script(services, "Use cluster.fork() [1].")

    await send_ok(client, tid)

    stored = await assistant_message(db, tid)
    assert stored["content"] == "Use cluster.fork() [1]."
    assert [c["n"] for c in stored["citations"]] == [1]
    assert stored["grounded"] is True
    assert stored["status"] == "complete" and stored["error"] is None
    assert stored["thread_id"] == tid and stored["project_id"] == pid
    assert stored["user_id"] == "user_a"
    user = await db.messages.find_one({"thread_id": tid, "role": "user"})
    assert stored["reply_to"] == user["_id"]
    trace = await db.query_traces.find_one({"_id": stored["trace_id"]})
    assert trace["message_id"] == stored["_id"]
    assert trace["thread_id"] == ObjectId(tid)
    assert trace["project_id"] == pid
    assert trace["query"] and trace["retrieval_mode"] == "dense"
    assert trace["timings"]["ttft"] >= 0
    assert trace["timings"]["total"] >= trace["timings"]["ttft"]
    assert {"condense", "embed", "dense", "fetch"} <= trace["timings"].keys()
    assert [c["chunk_id"] for c in trace["candidates"]] == [stored["citations"][0]["chunk_id"]]
    assert trace["tokens"]["in"] > 0 and trace["tokens"]["out"] > 0
    assert trace["models"] == {
        "llm": "scripted",
        "embedder": services.embedder.id,
        "reranker": None,
    }
    thread = await db.threads.find_one({"_id": ObjectId(tid)})
    assert thread["updated_at"] > T0.replace(tzinfo=None)  # the driver returns naive UTC
    assert thread["replying_until"] is None


async def test_invalid_markers_removed_in_citations_event(client, db, login, services):
    login("user_a")
    _, tid = await make_thread(db, services)
    script(services, "Yes [1] [9].")

    events = await send_ok(client, tid)

    tokens = "".join(data["text"] for name, data in events if name == "token")
    assert tokens == "Yes [1] [9]."
    citations = dict(events)["citations"]
    assert citations["content"] == "Yes [1]."
    assert [c["n"] for c in citations["citations"]] == [1]
    assert citations["citations"][0]["label"] == "https://x.dev/a"
    assert (await assistant_message(db, tid))["content"] == "Yes [1]."


async def test_passages_and_citations_carry_structured_sources(client, db, login, services):
    login("user_a")
    pid, tid = await make_thread(db, services, texts=())
    await seed_document(
        db,
        services,
        pid,
        [("Chunk given to the model.", 2)],
        kind="upload",
        uri="upload:guide.pdf",
        filename="guide.pdf",
    )
    script(services, "Plain answer [1].")

    events = await send_ok(client, tid)

    passage = events[0][1]["passages"][0]
    assert (passage["label"], passage["url"], passage["page"]) == ("guide.pdf (page 2)", None, 2)
    assert passage["text"] == "Chunk given to the model."
    citation = dict(events)["citations"]["citations"][0]
    assert (citation["n"], citation["label"], citation["page"]) == (1, "guide.pdf (page 2)", 2)
    stored = await assistant_message(db, tid)
    assert stored["citations"] == [citation] and stored["grounded"] is True
    assert "sources" not in stored and "contexts" not in stored


async def test_first_question_makes_one_llm_call_and_appears_once(client, db, login, services):
    login("user_a")
    _, tid = await make_thread(db, services)
    llm = script(services, "Use cluster.fork() [1].")

    await send_ok(client, tid, "q-first")

    assert len(llm.calls) == 1  # no condensation for a first question
    assert [m.content for m in llm.calls[0] if m.role == "user"] == ["q-first"]


async def test_follow_up_is_condensed_and_appears_once(client, db, login, services):
    login("user_a")
    _, tid = await make_thread(db, services)
    llm = script(services, "Use cluster.fork() [1].")
    await send_ok(client, tid, "q-first")
    llm.calls.clear()

    await send_ok(client, tid, "q-second")

    assert len(llm.calls) == 2  # condensation, then the answer
    assert [m.content for m in llm.calls[-1] if m.role == "user"] == ["q-first", "q-second"]
    assert llm.calls[0][0].content.count("q-second") == 1  # the follow up, not in the history


async def test_refusal_streams_and_is_not_grounded(client, db, login, services):
    login("user_a")
    _, tid = await make_thread(db, services)
    script(services, answer.NOT_FOUND)

    events = await send_ok(client, tid)

    assert names(events)[-2:] == ["citations", "done"]
    assert events[-1][1]["grounded"] is False and events[-1][1]["refused"] is True
    assert dict(events)["citations"]["citations"] == []
    stored = await assistant_message(db, tid)
    assert stored["grounded"] is False and stored["status"] == "complete"


async def test_no_documents_streams_notice(client, db, login, services):
    login("user_a")
    _, tid = await make_thread(db, services, texts=())

    events = await send_ok(client, tid)

    assert names(events) == ["retrieval", "token", "citations", "done"]
    assert events[0][1]["passages"] == []
    assert events[1][1]["text"] == NO_DOCUMENTS
    assert events[2][1] == {"content": NO_DOCUMENTS, "citations": []}
    assert events[3][1]["grounded"] is False
    stored = await assistant_message(db, tid)
    assert stored["content"] == NO_DOCUMENTS and stored["status"] == "complete"
    assert services.llm  # never called
    assert await db.query_traces.count_documents({"message_id": stored["_id"]}) == 1


async def test_retrieval_timeout_emits_error_and_saves_error_message(
    client, db, login, services, monkeypatch
):
    login("user_a")
    _, tid = await make_thread(db, services)

    async def slow(*args, **kwargs):
        raise TimeoutError

    monkeypatch.setattr(answer, "retrieve", slow)

    events = await send_ok(client, tid)

    assert names(events) == ["error"]
    error = events[0][1]
    assert error["code"] == "retrieval_timeout" and error["message"]
    stored = await assistant_message(db, tid)
    assert error["message_id"] == str(stored["_id"])
    assert stored["status"] == "error" and stored["content"] == ""
    assert stored["error"]["code"] == "retrieval_timeout"
    assert stored["trace_id"] is None
    assert (await db.threads.find_one({"_id": ObjectId(tid)})).get("replying_until") is None


async def test_llm_error_after_tokens_keeps_partial_content(client, db, login, services):
    login("user_a")
    _, tid = await make_thread(db, services)
    script(services, "abcdefghijklmnop", raise_after=2)

    events = await send_ok(client, tid)

    assert names(events) == ["retrieval", "token", "token", "error"]
    assert events[-1][1]["code"] == "llm_error"
    stored = await assistant_message(db, tid)
    assert stored["status"] == "error"
    assert stored["content"] == "abcdefgh"
    assert stored["error"]["code"] == "llm_error"
    assert stored["trace_id"] is not None
    assert (await db.query_traces.find_one({"_id": stored["trace_id"]}))["timings"]["ttft"] >= 0
    assert (await db.threads.find_one({"_id": ObjectId(tid)})).get("replying_until") is None


async def test_llm_timeout(client, db, login, services, monkeypatch):
    login("user_a")
    _, tid = await make_thread(db, services)
    monkeypatch.setattr(settings, "LLM_TIMEOUT_S", 0.2)
    script(services, "abcdefghijklmnop", hang_after=1)

    events = await send_ok(client, tid)

    assert names(events) == ["retrieval", "token", "error"]
    assert events[-1][1]["code"] == "llm_timeout"
    stored = await assistant_message(db, tid)
    assert stored["status"] == "error" and stored["content"] == "abcd"
    assert (await db.threads.find_one({"_id": ObjectId(tid)})).get("replying_until") is None


async def test_empty_llm_answer_is_an_error(client, db, login, services):
    login("user_a")
    _, tid = await make_thread(db, services)
    script(services, "")

    events = await send_ok(client, tid)

    assert names(events) == ["retrieval", "error"]
    assert events[-1][1]["code"] == "llm_error"
    assert (await assistant_message(db, tid))["status"] == "error"


async def test_unexpected_failure_before_retrieval_is_internal_error(
    client, db, login, services, monkeypatch
):
    login("user_a")
    _, tid = await make_thread(db, services)

    async def broken(*args, **kwargs):
        raise RuntimeError("secret detail")

    monkeypatch.setattr(answer, "retrieve", broken)

    events = await send_ok(client, tid)

    assert names(events) == ["error"]
    assert events[0][1]["code"] == "internal"
    assert "secret" not in json.dumps(events)
    assert (await assistant_message(db, tid))["status"] == "error"


async def test_disconnect_saves_incomplete_and_unlocks(db, services):
    _, tid = await make_thread(db, services)
    script(services, "abcdefghijklmnop")
    await db.threads.update_one(
        {"_id": ObjectId(tid)}, {"$set": {"replying_until": datetime.now(UTC) + timedelta(hours=1)}}
    )
    thread = await db.threads.find_one({"_id": ObjectId(tid)})

    events = stream_turn(db, services, thread, QUESTION, "user_a")
    assert (await anext(events)).event == "retrieval"
    assert (await anext(events)).event == "token"
    await events.aclose()

    stored = await assistant_message(db, tid)
    assert stored["status"] == "incomplete"
    assert stored["content"] == "abcd"
    assert stored["trace_id"] is not None
    assert (await db.threads.find_one({"_id": ObjectId(tid)})).get("replying_until") is None


async def test_cancellation_saves_incomplete_and_unlocks(db, services):
    """The route path: FastAPI cancels the producer task that is waiting on the model."""
    _, tid = await make_thread(db, services)
    script(services, "abcdefghijklmnop", hang_after=1)
    thread = await db.threads.find_one({"_id": ObjectId(tid)})
    got_token = asyncio.Event()

    async def consume():
        async for event in stream_turn(db, services, thread, QUESTION, "user_a"):
            if event.event == "token":
                got_token.set()

    task = asyncio.create_task(consume())
    await asyncio.wait_for(got_token.wait(), timeout=5)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    stored = await assistant_message(db, tid)
    assert stored["status"] == "incomplete" and stored["content"] == "abcd"
    assert (await db.threads.find_one({"_id": ObjectId(tid)})).get("replying_until") is None


def _asgi_scope(app, tid, spec_version):
    return {
        "type": "http",
        "asgi": {"version": "3.0", "spec_version": spec_version},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": f"/api/threads/{tid}/messages",
        "raw_path": f"/api/threads/{tid}/messages".encode(),
        "query_string": b"",
        "headers": [(b"host", b"test"), (b"content-type", b"application/json")],
        "server": ("test", 80),
        "client": ("test", 1),
        "app": app,
    }


@pytest.mark.parametrize("spec_version", ["2.3", "2.4"])
async def test_route_disconnect_saves_incomplete_and_unlocks(
    app, db, login, services, spec_version
):
    """Through the real route: the client goes away after the second token while the model is
    still writing. With ASGI 2.3 (what uvicorn speaks) the server sends `http.disconnect`; with
    2.4 a failing `send` signals it."""
    login("user_a")
    _, tid = await make_thread(db, services)
    script(services, "abcdefghijklmnop", hang_after=2)
    disconnected = asyncio.Event()
    delivered = asyncio.Event()

    async def receive():
        if not delivered.is_set():
            delivered.set()
            return {
                "type": "http.request",
                "body": json.dumps({"content": QUESTION}).encode(),
                "more_body": False,
            }
        await disconnected.wait()
        return {"type": "http.disconnect"}

    tokens = 0

    async def send(message):
        nonlocal tokens
        if message["type"] != "http.response.body" or b"event: token" not in message["body"]:
            return
        tokens += 1
        if tokens == 2:
            disconnected.set()
            if spec_version == "2.4":
                raise OSError("client went away")

    try:
        await asyncio.wait_for(app(_asgi_scope(app, tid, spec_version), receive, send), timeout=10)
    except ExceptionGroup:
        assert spec_version == "2.4"  # Starlette reports the failed send as ClientDisconnect
    # Finalizers of abandoned generators run on the loop; give them a moment.
    for _ in range(50):
        stored = await assistant_message(db, tid)
        if stored:
            break
        await asyncio.sleep(0.05)

    assert stored["status"] == "incomplete"
    assert stored["content"]
    assert (await db.threads.find_one({"_id": ObjectId(tid)})).get("replying_until") is None
    assert await db.messages.count_documents({"thread_id": tid}) == 2


async def test_concurrent_send_is_409(client, db, login, services):
    login("user_a")
    _, tid = await make_thread(db, services)
    await db.threads.update_one(
        {"_id": ObjectId(tid)}, {"$set": {"replying_until": datetime.now(UTC) + timedelta(hours=1)}}
    )

    response = await send(client, tid)

    assert response.status_code == 409
    assert response.json()["detail"] == "a reply is already being written in this thread"
    assert await db.messages.count_documents({"thread_id": tid}) == 0
    assert (await db.threads.find_one({"_id": ObjectId(tid)}))["replying_until"] is not None


async def test_two_sends_at_once_one_wins(client, db, login, services):
    login("user_a")
    _, tid = await make_thread(db, services)
    script(services, "abcdefghijklmnop", delay_s=0.3)

    first, second = await asyncio.gather(send(client, tid), send(client, tid))

    assert sorted([first.status_code, second.status_code]) == [200, 409]
    assert await db.messages.count_documents({"thread_id": tid}) == 2
    assert (await db.threads.find_one({"_id": ObjectId(tid)})).get("replying_until") is None


async def test_expired_lock_is_taken_over(client, db, login, services):
    login("user_a")
    _, tid = await make_thread(db, services)
    await db.threads.update_one(
        {"_id": ObjectId(tid)},
        {"$set": {"replying_until": datetime.now(UTC) - timedelta(minutes=1)}},
    )

    events = await send_ok(client, tid)

    assert names(events)[-1] == "done"
    assert (await db.threads.find_one({"_id": ObjectId(tid)})).get("replying_until") is None


async def test_invalid_body_does_not_leave_the_thread_locked(client, db, login, services):
    login("user_a")
    _, tid = await make_thread(db, services)

    for body in ({"content": ""}, {"content": "x" * 4001}, {"content": "hi", "user_id": "x"}):
        response = await client.post(f"/api/threads/{tid}/messages", json=body)
        assert response.status_code == 422

    assert (await db.threads.find_one({"_id": ObjectId(tid)})).get("replying_until") is None
    assert await db.messages.count_documents({"thread_id": tid}) == 0


async def test_content_is_whitespace_stripped(client, db, login, services):
    login("user_a")
    _, tid = await make_thread(db, services)

    await send_ok(client, tid, "  \n hello there \n ")

    user = await db.messages.find_one({"thread_id": tid, "role": "user"})
    assert user["content"] == "hello there"


async def test_history_excludes_errored_messages_and_strips_markers(client, db, login, services):
    login("user_a")
    _, tid = await make_thread(db, services)
    llm = script(services, "Use cluster.fork() [1].")
    await send_ok(client, tid, "first question about workers")
    script(services, "abcdefghijklmnop", raise_after=1)
    await send_ok(client, tid, "second question about workers")
    llm = script(services, "Third answer [1].")

    await send_ok(client, tid, "third question about workers")

    prompt = llm.calls[-1]
    history = [(m.role, m.content) for m in prompt[1:-1]]
    assert history == [
        ("user", "first question about workers"),
        ("assistant", "Use cluster.fork()."),
    ]
    assert prompt[-1].content == "third question about workers"
    errored = await db.messages.count_documents({"thread_id": tid, "status": "error"})
    assert errored == 1


async def test_history_is_limited_to_recent_messages(client, db, login, services, monkeypatch):
    login("user_a")
    _, tid = await make_thread(db, services)
    monkeypatch.setattr(settings, "HISTORY_MESSAGES", 2)
    llm = script(services, "ok [1]")
    for n in range(3):
        await send_ok(client, tid, f"question {n} about workers")

    history = [m.content for m in llm.calls[-1][1:-1]]

    assert history == ["question 1 about workers", "ok"]


async def test_first_message_sets_title_once(client, db, login, services):
    login("user_a")
    _, tid = await make_thread(db, services)
    long_line = "w" * 100
    await send_ok(client, tid, f"{long_line}\nsecond line")

    title = (await db.threads.find_one({"_id": ObjectId(tid)}))["title"]
    assert title == "w" * 80

    await send_ok(client, tid, "another question")
    assert (await db.threads.find_one({"_id": ObjectId(tid)}))["title"] == title

    _, renamed = await make_thread(db, services)
    await client.patch(f"/api/threads/{renamed}", json={"title": "Mine"})
    await send_ok(client, renamed, "a question")
    assert (await db.threads.find_one({"_id": ObjectId(renamed)}))["title"] == "Mine"


async def test_embedder_mismatch_is_409_before_stream(client, db, login, services):
    login("user_a")
    _, tid = await make_thread(db, services, embedder_id="other/embedder")

    response = await send(client, tid)

    assert response.status_code == 409
    assert "create a new project" in response.json()["detail"]
    assert response.headers["content-type"].startswith("application/json")
    assert await db.messages.count_documents({"thread_id": tid}) == 0
    assert (await db.threads.find_one({"_id": ObjectId(tid)})).get("replying_until") is None


async def test_foreign_thread_is_404_and_stores_nothing(client, db, login, services):
    login("user_b")
    _, tid = await make_thread(db, services, user_id="user_a")

    response = await send(client, tid)

    assert response.status_code == 404
    assert await db.messages.count_documents({}) == 0
    assert await db.query_traces.count_documents({}) == 0


async def test_delete_thread_is_409_while_a_reply_is_streaming(client, db, login, services):
    login("user_a")
    _, tid = await make_thread(db, services)
    await db.threads.update_one(
        {"_id": ObjectId(tid)}, {"$set": {"replying_until": datetime.now(UTC) + timedelta(hours=1)}}
    )

    response = await client.delete(f"/api/threads/{tid}")

    assert response.status_code == 409
    assert response.json()["detail"] == "a reply is already being written in this thread"
    assert await db.threads.count_documents({"_id": ObjectId(tid)}) == 1


async def test_delete_thread_removes_streamed_messages_and_traces(client, db, login, services):
    login("user_a")
    _, tid = await make_thread(db, services)
    await send_ok(client, tid)
    assert await db.query_traces.count_documents({}) == 1

    assert (await client.delete(f"/api/threads/{tid}")).status_code == 204

    assert await db.messages.count_documents({"thread_id": tid}) == 0
    assert await db.query_traces.count_documents({}) == 0


def test_openapi_has_sse_event_schemas(app):
    schema = app.openapi()
    components = schema["components"]["schemas"]

    for name in (
        "RetrievalEvent",
        "PassageOut",
        "TokenEvent",
        "CitationsEvent",
        "CitationOut",
        "DoneEvent",
        "ErrorEvent",
    ):
        assert name in components, name
    assert components["ErrorEvent"]["properties"]["code"]["enum"] == [
        "retrieval_timeout",
        "llm_timeout",
        "llm_error",
        "llm_busy",
        "internal",
    ]
    operation = schema["paths"]["/api/threads/{thread_id}/messages"]["post"]
    assert operation["operationId"] == "send_message"
    assert "text/event-stream" in operation["responses"]["200"]["content"]
    assert "retrieval" in operation["responses"]["200"]["description"]
    for code in ("401", "404", "409", "429"):  # errors are JSON, only the 200 is a stream
        assert list(operation["responses"][code]["content"]) == ["application/json"]
    assert set(operation["responses"]) >= {"200", "401", "404", "409", "422", "429"}
    assert app.openapi() == schema
    assert json.dumps(app.openapi(), sort_keys=True) == json.dumps(schema, sort_keys=True)
