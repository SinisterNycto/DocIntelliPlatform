"""Chat threads and their message history."""

from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, Query, Response

from app.api.auth import get_current_user
from app.api.deps import get_owned_project, get_owned_thread
from app.api.pagination import before, encode_cursor
from app.api.responses import MessageOut, MessagePage, ThreadOut, ThreadPage, errors
from app.api.schemas import ThreadCreate, ThreadUpdate
from app.core.config import settings
from app.core.database import get_db
from app.core.ratelimit import rate_limit

router = APIRouter()

DEFAULT_TITLE = "New chat"
_TRACE_DELETE_BATCH = 1000


@router.get(
    "/projects/{project_id}/threads",
    response_model=ThreadPage,
    responses=errors(400, 401, 404),
)
async def list_threads(
    project: dict = Depends(get_owned_project),
    user_id: str = Depends(get_current_user),
    db=Depends(get_db),
    limit: int = Query(20, ge=1, le=100),
    cursor: str | None = None,
):
    """The caller's threads in this project, most recently active first."""
    query = {"project_id": str(project["_id"]), "user_id": user_id, **before("updated_at", cursor)}
    rows = [
        row
        async for row in db.threads.find(query)
        .sort([("updated_at", -1), ("_id", -1)])
        .limit(limit + 1)
    ]
    page = rows[:limit]
    next_cursor = (
        encode_cursor(page[-1]["updated_at"], page[-1]["_id"]) if len(rows) > limit else None
    )
    return ThreadPage(items=[ThreadOut.from_mongo(row) for row in page], next_cursor=next_cursor)


@router.post(
    "/projects/{project_id}/threads",
    status_code=201,
    response_model=ThreadOut,
    responses=errors(401, 403, 404, 429),
    dependencies=[Depends(rate_limit("thread_write", limit=30, window_s=60))],
)
async def create_thread(
    body: ThreadCreate,
    project: dict = Depends(get_owned_project),
    user_id: str = Depends(get_current_user),
    db=Depends(get_db),
):
    project_id = str(project["_id"])
    owned = {"project_id": project_id, "user_id": user_id}
    if await db.threads.count_documents(owned) >= settings.MAX_THREADS_PER_PROJECT:
        raise HTTPException(status_code=403, detail="thread limit reached")
    now = datetime.now(UTC)
    row = {
        **owned,
        "title": body.title or DEFAULT_TITLE,
        "title_set": body.title is not None,
        "created_at": now,
        "updated_at": now,
    }
    result = await db.threads.insert_one(row)
    return ThreadOut.from_mongo({**row, "_id": result.inserted_id})


@router.get("/threads/{thread_id}", response_model=ThreadOut, responses=errors(401, 404))
async def get_thread(thread: dict = Depends(get_owned_thread)):
    return ThreadOut.from_mongo(thread)


@router.patch(
    "/threads/{thread_id}",
    response_model=ThreadOut,
    responses=errors(401, 404, 429),
    dependencies=[Depends(rate_limit("thread_write", limit=30, window_s=60))],
)
async def rename_thread(
    body: ThreadUpdate, thread: dict = Depends(get_owned_thread), db=Depends(get_db)
):
    changes = {"title": body.title, "title_set": True}
    await db.threads.update_one({"_id": thread["_id"]}, {"$set": changes})
    return ThreadOut.from_mongo({**thread, **changes})


@router.delete("/threads/{thread_id}", status_code=204, responses=errors(401, 404))
async def delete_thread(thread: dict = Depends(get_owned_thread), db=Depends(get_db)):
    """Delete the thread, its messages and their query traces."""
    thread_id = str(thread["_id"])
    message_ids = [
        row["_id"] async for row in db.messages.find({"thread_id": thread_id}, {"_id": 1})
    ]
    for start in range(0, len(message_ids), _TRACE_DELETE_BATCH):
        batch = message_ids[start : start + _TRACE_DELETE_BATCH]
        # `message_id` is stored as the message's string id; cover an ObjectId too.
        await db.query_traces.delete_many({"message_id": {"$in": [*map(str, batch), *batch]}})
    await db.messages.delete_many({"thread_id": thread_id})
    await db.threads.delete_one({"_id": thread["_id"]})
    return Response(status_code=204)


@router.get(
    "/threads/{thread_id}/messages",
    response_model=MessagePage,
    responses=errors(400, 401, 404),
)
async def list_messages(
    thread: dict = Depends(get_owned_thread),
    db=Depends(get_db),
    limit: int = Query(50, ge=1, le=100),
    cursor: str | None = None,
):
    """The newest messages older than `cursor`, oldest first; `next_cursor` points further back."""
    query = {"thread_id": str(thread["_id"]), **before("created_at", cursor)}
    rows = [
        row
        async for row in db.messages.find(query)
        .sort([("created_at", -1), ("_id", -1)])
        .limit(limit + 1)
    ]
    page = rows[:limit]
    next_cursor = (
        encode_cursor(page[-1]["created_at"], page[-1]["_id"]) if len(rows) > limit else None
    )
    return MessagePage(
        items=[MessageOut.from_mongo(row) for row in reversed(page)], next_cursor=next_cursor
    )
