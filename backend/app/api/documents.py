import asyncio
import codecs
import uuid
from datetime import UTC, datetime

import anyio
from bson import ObjectId
from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile

from app.api.auth import get_current_user
from app.api.deps import ensure_index_matches, get_owned_project, load_owned_project
from app.api.responses import (
    AcceptedResponse,
    DocumentOut,
    DocumentStatus,
    IngestAccepted,
    UploadAccepted,
    errors,
)
from app.api.schemas import UrlIngestRequest
from app.container import Services, get_services
from app.core.config import settings
from app.core.database import get_db
from app.core.files import sanitize_filename, upload_ext_for
from app.core.net import UnsafeURLError, assert_public_http_url
from app.core.ratelimit import rate_limit
from app.ingest.pipeline import upload_path
from app.ingest.state import DocumentBusy, upsert_document
from app.tasks import enqueue

router = APIRouter()

DOCUMENT_NOT_FOUND = "document not found"
DOCUMENT_BUSY = "document is being deleted"
_PDF_MAGIC = b"%PDF-"
_CHUNK_BYTES = 1024 * 1024

ingest_limit = Depends(rate_limit("ingest", limit=10, window_s=60))


async def _check_document_quota(db, project_id: str, uri: str) -> None:
    """Re-ingesting a known source doesn't count; only new documents do."""
    if await db.documents.find_one({"project_id": project_id, "uri": uri}, {"_id": 1}):
        return
    if (
        await db.documents.count_documents({"project_id": project_id})
        >= settings.MAX_DOCUMENTS_PER_PROJECT
    ):
        raise HTTPException(status_code=403, detail="document limit reached")


@router.get(
    "/projects/{project_id}/documents",
    response_model=list[DocumentOut],
    responses=errors(401, 404),
)
async def list_documents(
    source_id: str | None = None,
    status: DocumentStatus | None = Query(default=None),
    project: dict = Depends(get_owned_project),
    db=Depends(get_db),
):
    """The project's documents, newest first (at most the per-project document limit)."""
    query: dict = {"project_id": str(project["_id"])}
    if source_id is not None:
        query["source_id"] = source_id
    if status is not None:
        query["status"] = status
    cursor = (
        db.documents.find(query).sort("created_at", -1).limit(settings.MAX_DOCUMENTS_PER_PROJECT)
    )
    return [DocumentOut.from_mongo(doc) async for doc in cursor]


async def _load_owned_document(db, document_id: str, user_id: str) -> dict:
    """The document if `user_id` owns its project. Missing, malformed and foreign IDs get the
    same 404."""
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
    return doc


@router.get("/documents/{document_id}", response_model=DocumentOut, responses=errors(401, 404))
async def get_document(
    document_id: str, user_id: str = Depends(get_current_user), db=Depends(get_db)
):
    return DocumentOut.from_mongo(await _load_owned_document(db, document_id, user_id))


@router.post(
    "/documents/url",
    response_model=IngestAccepted,
    responses=errors(400, 401, 403, 404, 409, 429),
    dependencies=[ingest_limit],
)
async def ingest_url(
    body: UrlIngestRequest,
    user_id: str = Depends(get_current_user),
    db=Depends(get_db),
    services: Services = Depends(get_services),
):
    project = await load_owned_project(db, body.project_id, user_id)
    ensure_index_matches(project, services)  # never mix two embedders' vectors in one project
    url = str(body.url)
    await _check_document_quota(db, body.project_id, url)
    try:
        await asyncio.to_thread(assert_public_http_url, url)
    except UnsafeURLError as exc:
        raise HTTPException(status_code=400, detail="url must be a public http(s) address") from exc

    try:
        doc_id, version, _ = await upsert_document(db, body.project_id, "url", url, url)
    except DocumentBusy as exc:
        raise HTTPException(status_code=409, detail=DOCUMENT_BUSY) from exc
    await enqueue.enqueue_ingest(doc_id, version)
    return {"message": "URL ingestion started", "document_id": doc_id, "version": version}


@router.post(
    "/projects/{project_id}/uploads",
    status_code=202,
    response_model=UploadAccepted,
    responses=errors(400, 401, 403, 404, 409, 413, 429),
    dependencies=[ingest_limit],
)
async def upload_file(
    file: UploadFile = File(...),
    project: dict = Depends(get_owned_project),
    db=Depends(get_db),
    services: Services = Depends(get_services),
):
    """Upload a PDF, or a Markdown, reStructuredText or plain text file, for ingestion."""
    ensure_index_matches(project, services)  # never mix two embedders' vectors in one project
    project_id = str(project["_id"])
    ext = upload_ext_for(file.filename or "")
    if ext is None:
        raise HTTPException(
            status_code=400, detail="only pdf and markdown or text files are supported"
        )
    display_name = sanitize_filename(file.filename or "")
    uri = f"upload:{display_name}"
    await _check_document_quota(db, project_id, uri)

    upload_dir = anyio.Path(settings.UPLOAD_DIR)
    await upload_dir.mkdir(parents=True, exist_ok=True)
    # Never stored under the user's filename: first a random temp name, then
    # `{document_id}-v{version}.{ext}` once the document row exists.
    partial = upload_dir / f"{uuid.uuid4().hex}.part"
    max_mb = settings.MAX_UPLOAD_MB if ext == "pdf" else settings.MAX_TEXT_UPLOAD_MB
    await _save_upload(file, partial, ext, max_mb * 1024 * 1024)
    try:
        doc_id, version, _ = await upsert_document(
            db, project_id, "upload", uri, display_name, upload_ext=ext
        )
        await partial.rename(upload_path(settings.UPLOAD_DIR, doc_id, version, ext))
    except DocumentBusy as exc:
        await partial.unlink(missing_ok=True)
        raise HTTPException(status_code=409, detail=DOCUMENT_BUSY) from exc
    except BaseException:
        with anyio.CancelScope(shield=True):
            await partial.unlink(missing_ok=True)
        raise

    await enqueue.enqueue_ingest(doc_id, version)
    return UploadAccepted(document_id=doc_id, version=version)


async def _save_upload(file: UploadFile, dest: anyio.Path, ext: str, max_bytes: int) -> None:
    """Stream the upload to `dest`, enforcing the size cap and the content check for its type:
    the `%PDF-` magic bytes for a PDF, strict UTF-8 without NUL bytes for text.

    Removes the partial file on any failure.
    """
    is_pdf = ext == "pdf"
    bad_file = "file is not a valid pdf" if is_pdf else "file is not valid utf-8 text"
    decoder = codecs.getincrementaldecoder("utf-8")(errors="strict")
    written = 0
    try:
        async with await anyio.open_file(dest, "wb") as out:
            while chunk := await file.read(_CHUNK_BYTES):
                if is_pdf:
                    if written == 0 and not chunk.startswith(_PDF_MAGIC):
                        raise HTTPException(status_code=400, detail=bad_file)
                elif b"\x00" in chunk:
                    raise HTTPException(status_code=400, detail=bad_file)
                written += len(chunk)
                if written > max_bytes:
                    raise HTTPException(
                        status_code=413,
                        detail=f"file is larger than {max_bytes // (1024 * 1024)} MB",
                    )
                if not is_pdf:
                    try:
                        decoder.decode(chunk)
                    except UnicodeDecodeError as exc:
                        raise HTTPException(status_code=400, detail=bad_file) from exc
                await out.write(chunk)
        if is_pdf and written == 0:
            raise HTTPException(status_code=400, detail=bad_file)
        if not is_pdf:
            try:
                decoder.decode(b"", final=True)  # a multi-byte character cut off at the end
            except UnicodeDecodeError as exc:
                raise HTTPException(status_code=400, detail=bad_file) from exc
    except BaseException:
        with anyio.CancelScope(shield=True):  # clean up even if the request was cancelled
            await dest.unlink(missing_ok=True)
        raise


@router.delete(
    "/documents/{document_id}",
    status_code=202,
    response_model=AcceptedResponse,
    responses=errors(401, 404),
)
async def delete_document(
    document_id: str, user_id: str = Depends(get_current_user), db=Depends(get_db)
):
    doc = await _load_owned_document(db, document_id, user_id)

    # Hidden from answers and search at once; the worker removes vectors and chunks.
    now = datetime.now(UTC)
    await db.documents.update_one(
        {"_id": doc["_id"]},
        {"$set": {"status": "deleting", "status_changed_at": now, "updated_at": now}},
    )
    await enqueue.enqueue_delete_document(document_id)
    return AcceptedResponse(message="document deletion started")
