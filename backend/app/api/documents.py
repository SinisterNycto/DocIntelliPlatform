import asyncio

import anyio
from bson import ObjectId
from fastapi import APIRouter, Depends, File, HTTPException, UploadFile

from app.api.auth import get_current_user
from app.api.deps import get_owned_project, load_owned_project
from app.api.schemas import UrlIngestRequest
from app.core.config import settings
from app.core.database import get_db
from app.core.files import sanitize_filename
from app.core.models import DocumentModel
from app.core.net import UnsafeURLError, assert_public_http_url
from app.core.ratelimit import rate_limit
from app.tasks.ingestion import process_pdf_task, process_website_task
from app.vectorstore import pinecone_store

router = APIRouter()

DOCUMENT_NOT_FOUND = "document not found"
_PDF_MAGIC = b"%PDF-"
_CHUNK_BYTES = 1024 * 1024

ingest_limit = Depends(rate_limit("ingest", limit=10, window_s=60))


async def _check_document_quota(db, project_id: str) -> None:
    if (
        await db.documents.count_documents({"project_id": project_id})
        >= settings.MAX_DOCUMENTS_PER_PROJECT
    ):
        raise HTTPException(status_code=403, detail="document limit reached")


@router.get("/project/{project_id}", response_model=list[DocumentModel])
async def list_documents(project: dict = Depends(get_owned_project), db=Depends(get_db)):
    documents = []
    cursor = db.documents.find({"project_id": str(project["_id"])}).sort("created_at", -1)
    async for doc in cursor:
        documents.append(DocumentModel(**doc))
    return documents


@router.post("/url", dependencies=[ingest_limit])
async def ingest_url(
    body: UrlIngestRequest, user_id: str = Depends(get_current_user), db=Depends(get_db)
):
    await load_owned_project(db, body.project_id, user_id)
    await _check_document_quota(db, body.project_id)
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


@router.post("/upload", dependencies=[ingest_limit])
async def upload_pdf(
    file: UploadFile = File(...), project: dict = Depends(get_owned_project), db=Depends(get_db)
):
    project_id = str(project["_id"])
    if not file.filename or not file.filename.lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="Only PDF files are supported")
    await _check_document_quota(db, project_id)

    doc_id = ObjectId()
    upload_dir = anyio.Path(settings.UPLOAD_DIR)
    await upload_dir.mkdir(parents=True, exist_ok=True)
    # Never store under the user's filename: the path is always server-generated.
    dest = upload_dir / f"{doc_id}.pdf"
    await _save_pdf(file, dest, settings.MAX_UPLOAD_MB * 1024 * 1024)

    display_name = sanitize_filename(file.filename)
    new_doc = DocumentModel(
        id=doc_id, project_id=project_id, filename=display_name, status="pending"
    )
    try:
        await db.documents.insert_one(new_doc.model_dump(by_alias=True, exclude_none=True))
    except Exception:
        await dest.unlink(missing_ok=True)
        raise

    process_pdf_task.delay(str(doc_id), project_id, str(dest), display_name)

    return {"message": "PDF ingestion started", "document_id": str(doc_id)}


async def _save_pdf(file: UploadFile, dest: anyio.Path, max_bytes: int) -> None:
    """Stream the upload to `dest`, enforcing the size cap and the PDF magic bytes.

    Removes the partial file on any failure.
    """
    written = 0
    try:
        async with await anyio.open_file(dest, "wb") as out:
            while chunk := await file.read(_CHUNK_BYTES):
                if written == 0 and not chunk.startswith(_PDF_MAGIC):
                    raise HTTPException(status_code=400, detail="file is not a valid pdf")
                written += len(chunk)
                if written > max_bytes:
                    raise HTTPException(
                        status_code=413,
                        detail=f"file is larger than {max_bytes // (1024 * 1024)} MB",
                    )
                await out.write(chunk)
        if written == 0:
            raise HTTPException(status_code=400, detail="file is not a valid pdf")
    except BaseException:
        with anyio.CancelScope(shield=True):  # clean up even if the request was cancelled
            await dest.unlink(missing_ok=True)
        raise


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
