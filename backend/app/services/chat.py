"""One streamed chat turn: lock, history, retrieval, generation, validation, persistence.

`stream_turn` yields server-sent events. Whatever happens (an LLM error, a timeout, the client
going away) the user's message, the assistant's message (with partial text) and the retrieval
trace are saved and the thread's lock is released. The exception is a thread or project that was
deleted meanwhile: nothing of the thread is left behind. The stream ends with `done` only when
the answer was stored, else with `error`.
"""

import asyncio
import contextlib
import logging
import time
from collections.abc import AsyncIterator
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime, timedelta

import anyio
from bson import ObjectId
from fastapi import HTTPException
from fastapi.sse import ServerSentEvent
from pydantic import BaseModel
from pymongo.asynchronous.database import AsyncDatabase

from app import telemetry
from app.adapters.llm import is_provider_busy
from app.api.events import (
    CitationsEvent,
    DoneEvent,
    ErrorEvent,
    PassageOut,
    RetrievalEvent,
    TokenEvent,
)
from app.api.responses import CitationOut
from app.container import Services
from app.core.config import settings
from app.rag.answer import (
    LLM_FAILED,
    LLM_TIMED_OUT,
    NO_DOCUMENTS,
    SEARCH_TIMED_OUT,
    PreparedTurn,
    finish_answer,
    passages,
    prepare_turn,
)
from app.rag.citations import strip_markers

logger = logging.getLogger(__name__)

REPLY_IN_PROGRESS = "a reply is already being written in this thread"
INTERNAL_ERROR = "Something went wrong while writing the answer. Please try again."
EMPTY_ANSWER = "The AI model returned no answer."
LLM_BUSY = "The language model is busy right now. Try again in a minute."
LOCK_MARGIN_S = 60
TITLE_MAX_CHARS = 80


def _event(name: str, data: BaseModel) -> ServerSentEvent:
    return ServerSentEvent(event=name, data=data)


def _ms(start: float) -> float:
    return (time.perf_counter() - start) * 1000


# --- thread lock -----------------------------------------------------------------------------


async def acquire_reply_lock(db: AsyncDatabase, thread: dict) -> datetime:
    """Take the thread's reply lock (409 when another reply holds it) and return its token.

    The lock is a `replying_until` timestamp; a crashed request's lock simply expires."""
    now = datetime.now(UTC)
    until = now + timedelta(seconds=settings.LLM_TIMEOUT_S + LOCK_MARGIN_S)
    until = until.replace(microsecond=until.microsecond // 1000 * 1000)  # BSON keeps milliseconds
    held = await db.threads.find_one_and_update(
        {
            "_id": thread["_id"],
            "$or": [{"replying_until": None}, {"replying_until": {"$lt": now}}],
        },
        {"$set": {"replying_until": until}},
    )
    if held is None:
        raise HTTPException(status_code=409, detail=REPLY_IN_PROGRESS)
    return until


async def release_reply_lock(
    db: AsyncDatabase, thread_id: ObjectId, token: datetime | None = None
) -> None:
    """Release the lock. With a `token`, only the lock that was taken with it (an expired lock
    another reply has since taken over stays)."""
    query: dict = {"_id": thread_id}
    if token is not None:
        query["replying_until"] = token
    await db.threads.update_one(query, {"$set": {"replying_until": None}})


# --- deletion while a reply is written -------------------------------------------------------


class _ThreadGone(Exception):
    """The thread or its project was deleted while the reply was being written."""


async def _discard_if_deleted(db: AsyncDatabase, thread: dict) -> bool:
    """Call right *after* writing messages or traces. A project or account deletion does not take
    the reply lock, and its purge may already have passed: if the thread is gone or its project is
    gone or `deleting`, delete what the thread holds and return True. (A deletion that starts after
    this check purges what was written before it.)"""
    thread_exists = await db.threads.count_documents({"_id": thread["_id"]}, limit=1)
    project = await db.projects.find_one({"_id": ObjectId(thread["project_id"])}, {"status": 1})
    if thread_exists and project is not None and project.get("status") != "deleting":
        return False
    await db.messages.delete_many({"thread_id": str(thread["_id"])})
    await db.query_traces.delete_many({"thread_id": thread["_id"]})
    return True


# --- one turn --------------------------------------------------------------------------------


@dataclass
class _Turn:
    """What a turn has produced so far and how to save it."""

    db: AsyncDatabase
    services: Services
    thread: dict
    user_id: str
    lock: datetime | None
    started: float
    user_message_id: ObjectId = field(default_factory=ObjectId)
    message_id: ObjectId = field(
        default_factory=ObjectId
    )  # allocated after the user's: sorts later
    user_created_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    user_saved: bool = False
    saved: bool = False  # `save` has run
    stored: bool = False  # ... and the assistant message is in the database
    # The assistant message. Until a terminal outcome is set the turn counts as interrupted.
    status: str = "incomplete"
    content: str = ""
    partial: str = ""  # the text streamed so far; what an error or interruption keeps
    citations: list[dict] = field(default_factory=list)
    grounded: bool | None = None
    error: dict | None = None
    # The trace, once retrieval has run.
    prepared: PreparedTurn | None = None
    usage: dict = field(default_factory=dict)
    timings: dict[str, float] = field(default_factory=dict)

    def message_ref(self) -> str | None:
        return str(self.message_id) if self.stored else None

    async def fail(self, code: str, message: str, partial: str = "") -> ServerSentEvent:
        """Store the failed answer (keeping the text so far) and return its `error` event."""
        self.status = "error"
        self.error = {"code": code, "message": message}
        self.partial = partial
        self.citations, self.grounded = [], None
        await self.save()
        return _event(
            "error", ErrorEvent(code=code, message=message, message_id=self.message_ref())
        )

    async def done(self, refused: bool) -> ServerSentEvent:
        """Store the finished answer and return `done`, or `error` if it could not be stored."""
        if not await self.save():
            return _event("error", ErrorEvent(code="internal", message=INTERNAL_ERROR))
        return _event(
            "done",
            DoneEvent(
                message_id=str(self.message_id), grounded=bool(self.grounded), refused=refused
            ),
        )

    async def save(self) -> bool:
        """Write the assistant message and trace and release the lock, once. Shielded, so a
        cancelled request still saves. Returns whether the message is stored."""
        if self.saved:
            return self.stored
        self.saved = True
        with anyio.CancelScope(shield=True):
            try:
                self.stored = await self._write()
            except Exception:
                logger.exception("could not save the reply")
            finally:
                await self._unlock()
        return self.stored

    async def _write(self) -> bool:
        self.timings["total"] = _ms(self.started)
        telemetry.record("answer.duration", self.timings["total"], outcome=self.status)
        now = datetime.now(UTC)
        thread_id = self.thread["_id"]
        await self.db.threads.update_one({"_id": thread_id}, {"$set": {"updated_at": now}})
        if not self.user_saved:
            return False
        trace_id = None
        if self.prepared is not None:
            trace_id = ObjectId()
            try:
                await self.db.query_traces.insert_one(self._trace(self.prepared, trace_id, now))
            except Exception:
                logger.exception("could not save the trace")
                trace_id = None
        # Strictly after the user's message, whatever the clock's resolution.
        created_at = max(now, self.user_created_at + timedelta(milliseconds=1))
        # Citations of an unfinished answer were never validated: show it without markers.
        content = self.content if self.status == "complete" else strip_markers(self.partial)
        await self.db.messages.insert_one(
            {
                "_id": self.message_id,
                "thread_id": str(thread_id),
                "project_id": self.thread["project_id"],
                "user_id": self.user_id,
                "role": "assistant",
                "content": content,
                "citations": self.citations,
                "grounded": self.grounded,
                "status": self.status,
                "error": self.error,
                "reply_to": self.user_message_id,
                "trace_id": trace_id,
                "created_at": created_at,
            }
        )
        return not await _discard_if_deleted(self.db, self.thread)

    def _trace(self, prepared: PreparedTurn, trace_id: ObjectId, now: datetime) -> dict:
        services = self.services
        return {
            "_id": trace_id,
            "message_id": self.message_id,
            "thread_id": self.thread["_id"],
            "project_id": self.thread["project_id"],
            "query": prepared.query,
            "retrieval_mode": prepared.trace.mode,
            "timings": {**prepared.trace.timings, **self.timings},
            "candidates": [asdict(c) for c in prepared.trace.candidates],
            "models": {
                # the backup names itself here when it wrote the answer
                "llm": self.usage.get("model") or getattr(services.llm, "model", None),
                "embedder": services.embedder.id,
                "reranker": services.reranker.id if services.reranker else None,
            },
            "tokens": {"in": self.usage.get("in"), "out": self.usage.get("out")},
            "created_at": now,
        }

    async def _unlock(self) -> None:
        try:
            await release_reply_lock(self.db, self.thread["_id"], self.lock)
        except Exception:
            logger.exception("could not release the thread lock")  # it expires on its own


async def _history(db: AsyncDatabase, thread_id: str) -> list[dict]:
    """The thread's recent complete exchanges, oldest first. A failed or interrupted answer is
    left out together with the question it answered."""
    limit = settings.HISTORY_MESSAGES
    if limit <= 0:
        return []
    rows = [
        row
        async for row in db.messages.find({"thread_id": thread_id})
        .sort([("created_at", -1), ("_id", -1)])
        .limit(limit * 2)
    ]
    rows.reverse()
    failed = [r for r in rows if r["role"] == "assistant" and r.get("status") != "complete"]
    skipped = {r["_id"] for r in failed} | {r.get("reply_to") for r in failed}
    return [r for r in rows if r["_id"] not in skipped][-limit:]


async def _store_question(db: AsyncDatabase, turn: _Turn, question: str) -> None:
    """Save the user's message; the thread's first one also names an unnamed thread."""
    thread = turn.thread
    first = await db.messages.count_documents({"thread_id": str(thread["_id"])}, limit=1) == 0
    await db.messages.insert_one(
        {
            "_id": turn.user_message_id,
            "thread_id": str(thread["_id"]),
            "project_id": thread["project_id"],
            "user_id": turn.user_id,
            "role": "user",
            "content": question,
            "status": "complete",
            "created_at": turn.user_created_at,
        }
    )
    turn.user_saved = True
    if await _discard_if_deleted(db, thread):
        turn.user_saved = False
        raise _ThreadGone
    if first:
        title = question.strip().splitlines()[0][:TITLE_MAX_CHARS]
        await db.threads.update_one(
            {"_id": thread["_id"], "title_set": False}, {"$set": {"title": title}}
        )


async def stream_turn(
    db: AsyncDatabase,
    services: Services,
    thread: dict,
    question: str,
    user_id: str,
    lock: datetime | None = None,
) -> AsyncIterator[ServerSentEvent]:
    """Answer `question` in `thread`, as events: `retrieval`, `token`..., `citations`, `done`
    (or `error`, which is always the last event of a failed turn). `lock` is the token from
    `acquire_reply_lock`; without one the thread's lock is cleared unconditionally when the turn
    ends."""
    turn = _Turn(
        db=db,
        services=services,
        thread=thread,
        user_id=user_id,
        lock=lock,
        started=time.perf_counter(),
    )
    llm_stream = None
    llm_span = telemetry.SpanHandle()  # replaced by the generation's span once it starts
    try:
        try:
            history = await _history(db, str(thread["_id"]))
            await _store_question(db, turn, question)
            prepared = await prepare_turn(db, services, thread["project_id"], question, history)
        except _ThreadGone:
            logger.info("the thread was deleted before its question could be stored")
            yield await turn.fail("internal", INTERNAL_ERROR)
            return
        except TimeoutError:
            logger.error("retrieval timed out")
            yield await turn.fail("retrieval_timeout", SEARCH_TIMED_OUT)
            return
        except Exception:
            logger.exception("could not prepare the answer")
            yield await turn.fail("internal", INTERNAL_ERROR)
            return

        turn.prepared = prepared
        yield _event(
            "retrieval",
            RetrievalEvent(
                thread_id=str(thread["_id"]),
                user_message_id=str(turn.user_message_id),
                message_id=str(turn.message_id),
                query=prepared.query,
                passages=[PassageOut(**p) for p in passages(prepared.chunks)],
            ),
        )

        if not prepared.chunks:
            yield _event("token", TokenEvent(text=NO_DOCUMENTS))
            turn.content, turn.grounded, turn.status = NO_DOCUMENTS, False, "complete"
            yield _event("citations", CitationsEvent(content=NO_DOCUMENTS, citations=[]))
            yield await turn.done(refused=False)
            return

        text = ""
        failure: tuple[str, str] | None = None
        deadline = asyncio.get_running_loop().time() + settings.LLM_TIMEOUT_S
        llm_span = telemetry.start("llm", model=getattr(services.llm, "model", None))
        llm_stream = services.llm.stream(prepared.messages, usage=turn.usage).__aiter__()
        while True:
            try:
                # The deadline covers the whole generation; each wait is bounded by what is left.
                async with asyncio.timeout_at(deadline):
                    piece = await anext(llm_stream)
            except StopAsyncIteration:
                break
            except TimeoutError:
                logger.error("LLM call timed out")
                failure = ("llm_timeout", LLM_TIMED_OUT)
                break
            except Exception as exc:
                logger.error("LLM call failed: %s", type(exc).__name__)
                if is_provider_busy(exc):
                    failure = ("llm_busy", LLM_BUSY)
                else:
                    failure = ("llm_error", LLM_FAILED)
                break
            if not piece:
                continue  # e.g. a usage-only final chunk
            if not text:
                turn.timings["ttft"] = _ms(turn.started)
                telemetry.record("chat.ttft", turn.timings["ttft"])
            text += piece
            turn.partial = text  # kept if the client goes away now
            yield _event("token", TokenEvent(text=piece))
        if failure is None and not text.strip():
            failure = ("llm_error", EMPTY_ANSWER)
        if failure is not None:
            llm_span.fail(failure[0])
            llm_span.end(outcome="error", error_code=failure[0])
            yield await turn.fail(*failure, partial=text)
            return
        llm_span.end(outcome="ok")

        result = finish_answer(text, prepared.chunks)
        turn.content = result.content
        turn.citations = [c.as_dict() for c in result.citations]
        turn.grounded = result.grounded
        turn.status = "complete"
        yield _event(
            "citations",
            CitationsEvent(
                content=result.content, citations=[CitationOut(**c) for c in turn.citations]
            ),
        )
        yield await turn.done(refused=result.refused)
    except Exception:
        # Anything unforeseen after retrieval still ends the stream with a terminal event.
        logger.exception("could not finish the answer")
        yield await turn.fail("internal", INTERNAL_ERROR, partial=turn.partial)
    finally:
        # Runs on completion, on an error, and when the client goes away: FastAPI cancels the
        # producer task (CancelledError) or the iterator is closed (GeneratorExit). Either way
        # `turn` is still "incomplete" unless a terminal outcome was reached, and is saved so.
        llm_span.end(outcome="interrupted")  # a no-op when the generation already ended
        with anyio.CancelScope(shield=True):
            await turn.save()
            if llm_stream is not None:
                with contextlib.suppress(Exception):
                    await llm_stream.aclose()
