import asyncio
import os
import shutil
from typing import List

from bson import ObjectId
from fastapi import APIRouter, Depends, File, HTTPException, UploadFile

from app.api.auth import get_current_user
from app.api.deps import get_owned_project, load_owned_project
from app.api.schemas import UrlIngestRequest
from app.core.database import get_db
from app.core.models import DocumentModel
from app.core.net import UnsafeURLError, assert_public_http_url
from app.tasks.ingestion import process_pdf_task, process_website_task
from app.vectorstore import pinecone_store

router = APIRouter()

DOCUMENT_NOT_FOUND = "document not found"


@router.get("/project/{project_id}", response_model=List[DocumentModel])
async def list_documents(project: dict = Depends(get_owned_project), db=Depends(get_db)):
    documents = []
    cursor = db.documents.find({"project_id": str(project["_id"])}).sort("created_at", -1)
    async for doc in cursor:
        documents.append(DocumentModel(**doc))
    return documents


@router.post("/url")
async def ingest_url(
    body: UrlIngestRequest, user_id: str = Depends(get_current_user), db=Depends(get_db)
):
    await load_owned_project(db, body.project_id, user_id)
    url = str(body.url)
    try:
        await asyncio.to_thread(assert_public_http_url, url)
    except UnsafeURLError as exc:
        raise HTTPException(status_code=422, detail="url must be a public http(s) address") from exc

    new_doc = DocumentModel(project_id=body.project_id, filename=url, url=url, status="pending")
    result = await db.documents.insert_one(new_doc.model_dump(by_alias=True, exclude_none=True))
    doc_id = str(result.inserted_id)

    process_website_task.delay(doc_id, body.project_id, url)

    return {"message": "URL ingestion started", "document_id": doc_id}


@router.post("/upload")
async def upload_pdf(
    file: UploadFile = File(...), project: dict = Depends(get_owned_project), db=Depends(get_db)
):
    project_id = str(project["_id"])
    if not file.filename.endswith('.pdf'):
        raise HTTPException(status_code=400, detail="Only PDF files are supported")

    new_doc = DocumentModel(project_id=project_id, filename=file.filename, status="pending")
    result = await db.documents.insert_one(new_doc.model_dump(by_alias=True, exclude_none=True))
    doc_id = str(result.inserted_id)

    upload_dir = "/tmp/uploads"
    os.makedirs(upload_dir, exist_ok=True)
    file_path = os.path.join(upload_dir, f"{doc_id}_{file.filename}")

    with open(file_path, "wb") as buffer:
        shutil.copyfileobj(file.file, buffer)

    process_pdf_task.delay(doc_id, project_id, file_path, file.filename)

    return {"message": "PDF ingestion started", "document_id": doc_id}


@router.delete("/{document_id}")
async def delete_document(
    document_id: str, user_id: str = Depends(get_current_user), db=Depends(get_db)
):
    if not ObjectId.is_valid(document_id):
        raise HTTPException(status_code=404, detail=DOCUMENT_NOT_FOUND)
    doc = await db.documents.find_one({"_id": ObjectId(document_id)})
    if not doc:
        raise HTTPException(status_code=404, detail=DOCUMENT_NOT_FOUND)
    try:
        await load_owned_project(db, doc["project_id"], user_id)
    except HTTPException as exc:
        # Someone else's document looks exactly like a missing one.
        raise HTTPException(status_code=404, detail=DOCUMENT_NOT_FOUND) from exc

    source = doc.get("url") or doc.get("filename")
    pinecone_store.get_vector_store_manager().delete_by_source(doc["project_id"], source)

    await db.documents.delete_one({"_id": ObjectId(document_id)})

    return {"message": "Document deleted successfully"}
