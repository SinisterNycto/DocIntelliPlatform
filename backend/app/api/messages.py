"""Answer traces and thumbs feedback on assistant messages."""

from datetime import UTC, datetime
from typing import Literal

from bson import ObjectId
from fastapi import APIRouter, Depends, HTTPException, Query, Response

from app.api.auth import get_current_user
from app.api.deps import get_owned_message, get_workspace_project
from app.api.pagination import before, encode_cursor
from app.api.responses import (
    CitationOut,
    FeedbackItem,
    FeedbackOut,
    FeedbackPage,
    TraceOut,
    errors,
)
from app.api.schemas import FeedbackIn
from app.core.database import get_db
from app.core.ratelimit import rate_limit
from app.rag.retrieval import source_for

router = APIRouter()

feedback_limit = Depends(rate_limit("feedback", limit=60, window_s=60))


@router.get(
    "/messages/{message_id}/trace",
    response_model=TraceOut,
    responses=errors(401, 404),
)
async def get_message_trace(message: dict = Depends(get_owned_message), db=Depends(get_db)):
    """How the answer was found: stage timings, the candidate chunks and the models used.
    404 when the message has no trace (an older message) or it has expired."""
    trace = await db.query_traces.find_one({"message_id": message["_id"]})
    if trace is None:
        raise HTTPException(status_code=404, detail="trace not found")
    doc_ids = {
        ObjectId(c["document_id"])
        for c in trace.get("candidates") or []
        if ObjectId.is_valid(c["document_id"])
    }
    labels = {
        str(doc["_id"]): source_for(doc, None)["label"]
        async for doc in db.documents.find({"_id": {"$in": list(doc_ids)}})
    }
    return TraceOut.from_mongo(trace, labels)


@router.put(
    "/messages/{message_id}/feedback",
    response_model=FeedbackOut,
    responses=errors(400, 401, 404, 429),
    dependencies=[feedback_limit],
)
async def set_feedback(
    body: FeedbackIn, message: dict = Depends(get_owned_message), db=Depends(get_db)
):
    """Rate an answer; rating again replaces the earlier rating and comment."""
    if message["role"] != "assistant" or message.get("status") != "complete":
        raise HTTPException(status_code=400, detail="feedback is only for answers")
    feedback = {"rating": body.rating, "comment": body.comment, "at": datetime.now(UTC)}
    await db.messages.update_one({"_id": message["_id"]}, {"$set": {"feedback": feedback}})
    return FeedbackOut(**feedback)


@router.delete(
    "/messages/{message_id}/feedback",
    status_code=204,
    responses=errors(401, 404, 429),
    dependencies=[feedback_limit],
)
async def clear_feedback(message: dict = Depends(get_owned_message), db=Depends(get_db)):
    await db.messages.update_one({"_id": message["_id"]}, {"$unset": {"feedback": ""}})
    return Response(status_code=204)


@router.get(
    "/projects/{project_id}/feedback",
    response_model=FeedbackPage,
    responses=errors(400, 401, 404),
)
async def list_feedback(
    project: dict = Depends(get_workspace_project),
    user_id: str = Depends(get_current_user),
    db=Depends(get_db),
    rating: Literal["up", "down"] | None = None,
    limit: int = Query(50, ge=1, le=100),
    cursor: str | None = None,
):
    """The caller's rated answers in this project, most recently rated first, each with the
    question it answered. `rating` keeps only thumbs up or thumbs down."""
    query = {
        "project_id": str(project["_id"]),
        "user_id": user_id,
        "feedback.rating": rating if rating else {"$exists": True},
        **before("feedback.at", cursor),
    }
    rows = [
        row
        async for row in db.messages.find(query)
        .sort([("feedback.at", -1), ("_id", -1)])
        .limit(limit + 1)
    ]
    page = rows[:limit]
    questions = {
        row["_id"]: row.get("content") or ""
        async for row in db.messages.find(
            {"_id": {"$in": [r["reply_to"] for r in page if r.get("reply_to")]}}
        )
    }
    queries = {
        row["message_id"]: row["query"]
        async for row in db.query_traces.find({"message_id": {"$in": [r["_id"] for r in page]}})
    }
    items = [
        FeedbackItem(
            message_id=str(row["_id"]),
            thread_id=row["thread_id"],
            question=questions.get(row.get("reply_to"), ""),
            answer=row.get("content") or "",
            citations=[CitationOut(**c) for c in row.get("citations") or []],
            grounded=row.get("grounded"),
            rating=row["feedback"]["rating"],
            comment=row["feedback"].get("comment"),
            at=row["feedback"]["at"],
            query=queries.get(row["_id"]),
        )
        for row in page
    ]
    next_cursor = (
        encode_cursor(page[-1]["feedback"]["at"], page[-1]["_id"]) if len(rows) > limit else None
    )
    return FeedbackPage(items=items, next_cursor=next_cursor)
