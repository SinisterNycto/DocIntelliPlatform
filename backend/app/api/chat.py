from fastapi import APIRouter, HTTPException, Depends
from typing import List
from app.core.database import get_db
from app.core.models import ChatMessageModel
from app.rag import pipeline
from bson import ObjectId
from app.api.auth import get_current_user

router = APIRouter()

async def verify_project_ownership(db, project_id: str, user_id: str):
    if not ObjectId.is_valid(project_id):
        raise HTTPException(status_code=400, detail="Invalid project ID")
    project = await db.projects.find_one({"_id": ObjectId(project_id), "user_id": user_id})
    if not project:
        raise HTTPException(status_code=403, detail="Not authorized to access this project")
    return project

@router.get("/project/{project_id}", response_model=List[ChatMessageModel])
async def get_chat_history(project_id: str, user_id: str = Depends(get_current_user), db=Depends(get_db)):
    await verify_project_ownership(db, project_id, user_id)
        
    messages = []
    cursor = db.messages.find({"project_id": project_id}).sort("created_at", 1)
    async for msg in cursor:
        messages.append(ChatMessageModel(**msg))
    return messages

@router.post("/")
async def send_message(payload: dict, user_id: str = Depends(get_current_user), db=Depends(get_db)):
    project_id = payload.get("project_id")
    content = payload.get("content")
    
    if not project_id or not content:
        raise HTTPException(status_code=400, detail="project_id and content are required")
        
    await verify_project_ownership(db, project_id, user_id)

    user_msg = ChatMessageModel(project_id=project_id, role="user", content=content)
    await db.messages.insert_one(user_msg.model_dump(by_alias=True, exclude_none=True))
    
    history_cursor = db.messages.find({"project_id": project_id}).sort("created_at", -1).limit(10)
    history = []
    async for msg in history_cursor:
        history.append(msg)
    history.reverse() # chronological order
    
    result = await pipeline.get_rag_pipeline().answer_question(project_id, content, chat_history=history)
    
    assistant_msg = ChatMessageModel(
        project_id=project_id, 
        role="assistant", 
        content=result["answer"],
        sources=[{"name": src} for src in result["sources"]]
    )
    result_insert = await db.messages.insert_one(assistant_msg.model_dump(by_alias=True, exclude_none=True))
    assistant_msg.id = result_insert.inserted_id
    
    return assistant_msg
