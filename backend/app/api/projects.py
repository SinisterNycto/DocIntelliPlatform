from typing import List

from fastapi import APIRouter, Depends, HTTPException

from app.api.auth import get_current_user
from app.api.deps import get_owned_project
from app.api.schemas import ProjectCreate
from app.core.config import settings
from app.core.database import get_db
from app.core.ratelimit import rate_limit
from app.core.models import ProjectModel
from app.services.projects import delete_project_data

router = APIRouter()


@router.get("/", response_model=List[ProjectModel])
async def list_projects(user_id: str = Depends(get_current_user), db=Depends(get_db)):
    projects = []
    cursor = db.projects.find({"user_id": user_id}).sort("created_at", -1)
    async for document in cursor:
        projects.append(ProjectModel(**document))
    return projects


@router.post(
    "/",
    response_model=ProjectModel,
    dependencies=[Depends(rate_limit("project_create", limit=10, window_s=60))],
)
async def create_project(
    body: ProjectCreate, user_id: str = Depends(get_current_user), db=Depends(get_db)
):
    if await db.projects.count_documents({"user_id": user_id}) >= settings.MAX_PROJECTS_PER_USER:
        raise HTTPException(status_code=403, detail="project limit reached")
    new_project = ProjectModel(user_id=user_id, name=body.name, description=body.description)
    result = await db.projects.insert_one(new_project.model_dump(by_alias=True, exclude_none=True))
    new_project.id = result.inserted_id
    return new_project


@router.get("/{project_id}", response_model=ProjectModel)
async def get_project(project: dict = Depends(get_owned_project)):
    return ProjectModel(**project)


@router.delete("/{project_id}")
async def delete_project(project: dict = Depends(get_owned_project), db=Depends(get_db)):
    await delete_project_data(db, str(project["_id"]))
    return {"status": "success", "message": "Project deleted successfully"}
