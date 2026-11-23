from fastapi import APIRouter, Depends, HTTPException

from app.api.auth import get_current_user
from app.api.deps import ensure_index_matches, get_owned_project
from app.api.schemas import ProjectCreate, SearchRequest
from app.container import Services, get_services
from app.core.config import settings
from app.core.database import get_db
from app.core.models import ProjectModel
from app.core.ratelimit import rate_limit
from app.rag.retrieval import retrieve
from app.services.projects import request_project_deletion

router = APIRouter()


@router.get("/", response_model=list[ProjectModel])
async def list_projects(user_id: str = Depends(get_current_user), db=Depends(get_db)):
    projects = []
    cursor = db.projects.find({"user_id": user_id, "status": {"$ne": "deleting"}}).sort(
        "created_at", -1
    )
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
    active = {"user_id": user_id, "status": {"$ne": "deleting"}}
    if await db.projects.count_documents(active) >= settings.MAX_PROJECTS_PER_USER:
        raise HTTPException(status_code=403, detail="project limit reached")
    new_project = ProjectModel(
        user_id=user_id,
        name=body.name,
        description=body.description,
        embedder_id=settings.EMBEDDER_MODEL,
    )
    result = await db.projects.insert_one(new_project.model_dump(by_alias=True, exclude_none=True))
    new_project.id = result.inserted_id
    return new_project


@router.get("/{project_id}", response_model=ProjectModel)
async def get_project(project: dict = Depends(get_owned_project)):
    return ProjectModel(**project)


@router.delete("/{project_id}", status_code=202)
async def delete_project(project: dict = Depends(get_owned_project), db=Depends(get_db)):
    await request_project_deletion(db, str(project["_id"]))
    return {"status": "accepted", "message": "project deletion started"}


@router.post(
    "/{project_id}/search",
    dependencies=[Depends(rate_limit("search", limit=60, window_s=60))],
)
async def search_project(
    body: SearchRequest,
    project: dict = Depends(get_owned_project),
    db=Depends(get_db),
    services: Services = Depends(get_services),
):
    """Ranked chunks for a query: used by the eval harness (and MCP later)."""
    ensure_index_matches(project, services)
    try:
        hits = await retrieve(db, services, str(project["_id"]), body.query, body.top_k)
    except TimeoutError as exc:
        raise HTTPException(status_code=504, detail="search timed out") from exc
    return {
        "results": [
            {
                "rank": rank,
                "chunk_id": hit.chunk_id,
                "text": hit.text,
                "score": hit.score,
                "source": hit.source,
            }
            for rank, hit in enumerate(hits, start=1)
        ]
    }
