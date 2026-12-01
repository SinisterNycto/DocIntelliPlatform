"""Passage lookup: the text behind a citation."""

from bson import ObjectId
from fastapi import APIRouter, Depends, HTTPException

from app.api.auth import get_principal
from app.api.deps import load_project
from app.api.responses import ChunkOut, errors
from app.core.database import get_db
from app.core.workspace import Principal
from app.rag.retrieval import source_for

router = APIRouter()

PASSAGE_NOT_FOUND = "passage not found"


@router.get("/{chunk_id}", response_model=ChunkOut, responses=errors(401, 404))
async def get_chunk(chunk_id: str, who: Principal = Depends(get_principal), db=Depends(get_db)):
    """A cited passage. `active` is false when its document was re-ingested since, so the
    passage is no longer what the document says. A missing, foreign or malformed ID is a 404."""
    not_found = HTTPException(status_code=404, detail=PASSAGE_NOT_FOUND)
    chunk = await db.chunks.find_one({"_id": chunk_id})
    if chunk is None or not ObjectId.is_valid(chunk.get("document_id", "")):
        raise not_found
    doc = await db.documents.find_one({"_id": ObjectId(chunk["document_id"])})
    if doc is None or doc.get("status") == "deleting" or doc["project_id"] != chunk["project_id"]:
        raise not_found
    try:
        await load_project(db, doc["project_id"], who)
    except HTTPException:
        raise not_found from None
    source = source_for(doc, chunk.get("page"))
    return ChunkOut(
        chunk_id=chunk["_id"],
        document_id=chunk["document_id"],
        text=chunk["text"],
        heading_path=list(chunk.get("heading_path") or ()),
        page=chunk.get("page"),
        label=source["label"],
        url=source["url"],
        active=chunk["version"] == doc.get("active_version"),
    )
