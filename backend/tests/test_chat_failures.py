"""A stream that outlives its project, or fails after retrieval, still ends cleanly."""

import asyncio

import pymongo
import pytest
from bson import ObjectId
from pymongo.asynchronous.collection import AsyncCollection

from app.core.config import settings
from app.ingest.deletion import delete_project_data
from app.rag.answer import LLM_FAILED
from app.services import chat
from app.services.chat import INTERNAL_ERROR, LLM_BUSY, stream_turn
from app.services.projects import request_project_deletion
from tests.fakes.llm import ScriptedLLM
from tests.test_chat_stream import (
    CHUNK,
    QUESTION,
    assistant_message,
    make_thread,
    names,
    script,
    send_ok,
)


async def counts(db, pid):
    return (
        await db.messages.count_documents({"project_id": pid}),
        await db.query_traces.count_documents({"project_id": pid}),
    )


@pytest.mark.parametrize("purged", [True, False], ids=["purged", "marked-deleting"])
async def test_project_deleted_mid_stream_leaves_no_orphans(db, services, mongo_url, purged):
    pid, tid = await make_thread(db, services)
    script(services, "abcdefghijklmnop [1]")
    thread = await db.threads.find_one({"_id": ObjectId(tid)})

    events = stream_turn(db, services, thread, QUESTION, "user_a")
    seen = [await anext(events), await anext(events)]
    await request_project_deletion(db, pid)
    if purged:
        client = pymongo.MongoClient(mongo_url)
        try:
            await asyncio.to_thread(delete_project_data, client[db.name], services.vectors, pid)
        finally:
            client.close()
    seen += [event async for event in events]

    assert await counts(db, pid) == (0, 0)
    assert seen[-1].event == "error" and seen[-1].data.code == "internal"
    assert seen[-1].data.message_id is None
    assert "done" not in [event.event for event in seen]


async def test_project_deleted_before_the_question_is_stored(db, services):
    pid, tid = await make_thread(db, services)
    llm = script(services, "answer")
    thread = await db.threads.find_one({"_id": ObjectId(tid)})
    await request_project_deletion(db, pid)  # after the route's ownership check

    events = [e async for e in stream_turn(db, services, thread, QUESTION, "user_a")]

    assert [e.event for e in events] == ["error"]
    assert events[0].data.message_id is None
    assert await counts(db, pid) == (0, 0)
    assert llm.calls == []


async def test_unexpected_failure_after_retrieval_is_a_terminal_error(
    client, db, login, services, monkeypatch
):
    login("user_a")
    _, tid = await make_thread(db, services)
    script(services, "Use cluster.fork() [1].")

    def broken(*args, **kwargs):
        raise RuntimeError("secret detail")

    monkeypatch.setattr(chat, "finish_answer", broken)

    events = await send_ok(client, tid)

    assert names(events)[0] == "retrieval" and names(events)[-1] == "error"
    assert "done" not in names(events) and "citations" not in names(events)
    error = events[-1][1]
    stored = await assistant_message(db, tid)
    assert error == {
        "code": "internal",
        "message": INTERNAL_ERROR,
        "message_id": str(stored["_id"]),
    }
    assert stored["status"] == "error" and stored["error"]["code"] == "internal"
    assert stored["content"] == "Use cluster.fork()."
    assert stored["citations"] == [] and stored["grounded"] is None
    assert (await db.threads.find_one({"_id": ObjectId(tid)}))["replying_until"] is None


@pytest.mark.parametrize("texts", [(CHUNK,), ()], ids=["llm", "no-documents"])
async def test_answer_that_cannot_be_stored_gets_no_done(
    client, db, login, services, monkeypatch, texts
):
    login("user_a")
    _, tid = await make_thread(db, services, texts=texts)
    script(services, "Use cluster.fork() [1].")
    original = AsyncCollection.insert_one

    async def insert_one(self, document, *args, **kwargs):
        if self.name == "messages" and document.get("role") == "assistant":
            raise RuntimeError("disk full")
        return await original(self, document, *args, **kwargs)

    monkeypatch.setattr(AsyncCollection, "insert_one", insert_one)

    events = await send_ok(client, tid)

    assert "done" not in names(events) and names(events)[-1] == "error"
    assert events[-1][1] == {"code": "internal", "message": INTERNAL_ERROR, "message_id": None}
    assert await assistant_message(db, tid) is None
    assert (await db.threads.find_one({"_id": ObjectId(tid)}))["replying_until"] is None


class _ProviderError(Exception):
    def __init__(self, status_code):
        super().__init__(f"provider answered {status_code}")
        self.status_code = status_code


@pytest.mark.parametrize(
    ("error", "code", "message"),
    [
        (_ProviderError(503), "llm_busy", LLM_BUSY),
        (_ProviderError(429), "llm_busy", LLM_BUSY),
        (RuntimeError("boom"), "llm_error", LLM_FAILED),
    ],
    ids=["unavailable", "rate-limited", "generic"],
)
async def test_busy_provider_gets_its_own_error(client, db, login, services, error, code, message):
    login("user_a")
    _, tid = await make_thread(db, services)
    script(services, "Use cluster.fork() [1].", raise_after=0, error=error)

    events = await send_ok(client, tid)

    assert names(events) == ["retrieval", "error"]
    stored = await assistant_message(db, tid)
    assert events[-1][1] == {"code": code, "message": message, "message_id": str(stored["_id"])}
    assert stored["status"] == "error"
    assert stored["error"]["code"] == code and stored["error"]["message"] == message
    assert (await db.threads.find_one({"_id": ObjectId(tid)}))["replying_until"] is None


async def test_busy_provider_during_condensation_still_answers(
    client, db, login, services, monkeypatch
):
    """A follow-up's condensation call failing busy falls back to the raw question."""
    monkeypatch.setattr(settings, "CONDENSE_STRATEGY", "llm")
    login("user_a")
    _, tid = await make_thread(db, services)
    script(services, "First answer [1].")
    await send_ok(client, tid)
    calls = 0

    def reply(messages):
        nonlocal calls
        calls += 1
        if calls == 1:  # the condensation call
            raise _ProviderError(503)
        return "Second answer [1]."

    services.llm = ScriptedLLM(reply)

    events = await send_ok(client, tid, "and what about workers?")

    assert names(events)[-1] == "done"
    assert calls == 2
