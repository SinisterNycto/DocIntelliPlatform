from fastapi import APIRouter, Depends, HTTPException

from app.api.auth import get_principal
from app.api.deps import (
    ensure_index_matches,
    get_managed_project,
    get_workspace_project,
    require_manage,
)
from app.api.responses import AcceptedResponse, SearchHit, SearchResponse, SourceRef, errors
from app.api.schemas import ProjectCreate, SearchRequest
from app.container import Services, get_services
from app.core.config import settings
from app.core.database import get_db
from app.core.hosted import check_project_allowance
from app.core.models import ProjectModel, ProjectOut
from app.core.ratelimit import rate_limit
from app.core.workspace import Principal
from app.rag.retrieval import retrieve
from app.services import audit
from app.services.projects import request_project_deletion

router = APIRouter()


@router.get("", response_model=list[ProjectOut], responses=errors(401))
async def list_projects(who: Principal = Depends(get_principal), db=Depends(get_db)):
    cursor = db.projects.find({**who.project_filter(), "status": {"$ne": "deleting"}}).sort(
        "created_at", -1
    )
    return [ProjectOut.from_mongo(document, who) async for document in cursor]


@router.post(
    "",
    status_code=201,
    response_model=ProjectOut,
    responses=errors(401, 403, 429),
    dependencies=[Depends(rate_limit("project_create", limit=10, window_s=60))],
)
async def create_project(
    body: ProjectCreate, who: Principal = Depends(get_principal), db=Depends(get_db)
):
    require_manage(who)
    active = {**who.project_filter(), "status": {"$ne": "deleting"}}
    if await db.projects.count_documents(active) >= settings.MAX_PROJECTS_PER_USER:
        raise HTTPException(status_code=403, detail="project limit reached")
    if settings.HOSTED_MODE:
        await check_project_allowance(db, who.user_id)
    new_project = ProjectModel(
        user_id=who.user_id,
        org_id=who.org_id,
        name=body.name,
        description=body.description,
        embedder_id=settings.EMBEDDER_MODEL,
    )
    result = await db.projects.insert_one(new_project.model_dump(by_alias=True, exclude_none=True))
    project_id = str(result.inserted_id)
    await audit.record(db, who, "project.create", project_id, body.name, project_id)
    return ProjectOut.from_mongo({**new_project.model_dump(), "_id": result.inserted_id}, who)


@router.get("/{project_id}", response_model=ProjectOut, responses=errors(401, 404))
async def get_project(
    project: dict = Depends(get_workspace_project), who: Principal = Depends(get_principal)
):
    return ProjectOut.from_mongo(project, who)


@router.delete(
    "/{project_id}",
    status_code=202,
    response_model=AcceptedResponse,
    responses=errors(401, 403, 404),
)
async def delete_project(
    project: dict = Depends(get_managed_project),
    who: Principal = Depends(get_principal),
    db=Depends(get_db),
):
    project_id = str(project["_id"])
    await request_project_deletion(db, project_id)
    await audit.record(db, who, "project.delete", project_id, project["name"], project_id)
    return AcceptedResponse(message="project deletion started")


@router.post(
    "/{project_id}/search",
    response_model=SearchResponse,
    responses=errors(401, 404, 409, 429, 504),
    dependencies=[Depends(rate_limit("search", limit=60, window_s=60))],
)
async def search_project(
    body: SearchRequest,
    project: dict = Depends(get_workspace_project),
    db=Depends(get_db),
    services: Services = Depends(get_services),
):
    """Ranked chunks for a query: used by the eval harness (and MCP later)."""
    ensure_index_matches(project, services)
    try:
        hits = await retrieve(db, services, str(project["_id"]), body.query, body.top_k)
    except TimeoutError as exc:
        raise HTTPException(status_code=504, detail="search timed out") from exc
    return SearchResponse(
        results=[
            SearchHit(
                rank=rank,
                chunk_id=hit.chunk_id,
                text=hit.text,
                score=hit.score,
                source=SourceRef(**hit.source),
            )
            for rank, hit in enumerate(hits, start=1)
        ]
    )
