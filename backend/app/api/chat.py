from fastapi import APIRouter, Depends

from app.api.auth import get_current_user
from app.api.deps import get_owned_project, load_owned_project
from app.api.schemas import ChatRequest
from app.core.database import get_db
from app.core.models import ChatMessageModel, ChatReply
from app.core.ratelimit import rate_limit
from app.rag import pipeline

router = APIRouter()


@router.get("/project/{project_id}", response_model=list[ChatMessageModel])
async def get_chat_history(project: dict = Depends(get_owned_project), db=Depends(get_db)):
    project_id = str(project["_id"])
    messages = []
    cursor = db.messages.find({"project_id": project_id}).sort("created_at", 1)
    async for msg in cursor:
        messages.append(ChatMessageModel(**msg))
    return messages


@router.delete("/project/{project_id}")
async def clear_chat_history(project: dict = Depends(get_owned_project), db=Depends(get_db)):
    result = await db.messages.delete_many({"project_id": str(project["_id"])})
    return {"deleted": result.deleted_count}


@router.post(
    "/", response_model=ChatReply, dependencies=[Depends(rate_limit("chat", limit=20, window_s=60))]
)
async def send_message(
    body: ChatRequest, user_id: str = Depends(get_current_user), db=Depends(get_db)
):
    await load_owned_project(db, body.project_id, user_id)
    project_id, content = body.project_id, body.content

    user_msg = ChatMessageModel(project_id=project_id, role="user", content=content)
    await db.messages.insert_one(user_msg.model_dump(by_alias=True, exclude_none=True))

    history_cursor = db.messages.find({"project_id": project_id}).sort("created_at", -1).limit(10)
    history = []
    async for msg in history_cursor:
        history.append(msg)
    history.reverse()  # chronological order

    result = await pipeline.get_rag_pipeline().answer_question(
        project_id, content, chat_history=history
    )

    assistant_msg = ChatMessageModel(
        project_id=project_id,
        role="assistant",
        content=result["answer"],
        sources=list(result["sources"]),
    )
    result_insert = await db.messages.insert_one(
        assistant_msg.model_dump(by_alias=True, exclude_none=True)
    )
    assistant_msg.id = result_insert.inserted_id

    return ChatReply(**assistant_msg.model_dump(), contexts=result.get("contexts", []))
