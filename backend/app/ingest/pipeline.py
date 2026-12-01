"""One ingestion run: fetch → extract → chunk → write chunks → embed → upsert → commit.

Every stage starts with a guarded state transition (app/ingest/state.py). If the document was
re-ingested or deleted meanwhile, the run stops, removes what it wrote for its own version and
reports `superseded`. Chunk and vector IDs are deterministic (`{document}:{version}:{ordinal}`),
so a retried run overwrites its own records instead of duplicating them (D4).
"""

import hashlib
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from bson import ObjectId
from pymongo import ReplaceOne
from pymongo.database import Database

from app import telemetry
from app.container import Services
from app.core.config import settings
from app.core.files import CONTENT_TYPE_BY_EXT, is_within
from app.core.net import UnsafeURLError
from app.ingest import state
from app.ingest.chunking import make_chunks
from app.ingest.deletion import purge_version
from app.ingest.extract import UnsupportedContent, extract, text_hash
from app.ports import FetchError, VectorRecord

logger = logging.getLogger(__name__)

EMBED_BATCH = 32
UPSERT_BATCH = 100


@dataclass(frozen=True)
class IngestOutcome:
    status: Literal["ready", "skipped", "failed", "superseded"]
    previous_version: int | None = None  # the active version this run replaced, to purge


class _Failed(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code, self.message = code, message


def upload_path(upload_dir: str, document_id: str, version: int, ext: str) -> Path:
    """Where a version's uploaded (or synced) file is stored: `{document_id}-v{version}.{ext}`."""
    return Path(upload_dir) / f"{document_id}-v{version}.{ext}"


def _origin(url: str) -> tuple[str, str, int] | None:
    """(scheme, host, effective port) of a URL, or None when it has no host."""
    try:
        parts = urlsplit(url)
        host = (parts.hostname or "").lower()
        return (parts.scheme, host, parts.port or (443 if parts.scheme == "https" else 80))
    except ValueError:
        return None


def _stays_on_site(start: tuple[str, str, int] | None, end: tuple[str, str, int] | None) -> bool:
    """The same scheme, host and port, or a plain http to https upgrade on the same host."""
    if start is None or end is None:
        return False
    return start == end or (
        start[0] == "http" and start[2] == 80 and end == ("https", start[1], 443)
    )


def _load(doc: dict, services: Services, upload_dir: str) -> tuple[bytes, str]:
    """The raw bytes and content type of this version's source."""
    if doc["kind"] == "url":
        # A crawled page (its source set a delay) takes its turn on the host and must stay on it.
        delay, origin = doc.get("crawl_delay_s"), _origin(doc["uri"])
        if delay and services.throttle is not None and origin and origin[1]:
            services.throttle.wait(origin[1], delay)
        try:
            result = services.fetcher.fetch(doc["uri"])
        except UnsafeURLError as exc:
            raise _Failed("unsafe_url", "url must be a public http(s) address") from exc
        except FetchError as exc:
            raise _Failed(exc.code, exc.message) from exc
        if delay is not None and not _stays_on_site(origin, _origin(result.url)):
            raise _Failed("off_site_redirect", "the page redirected to another site")
        return result.content, result.content_type
    ext = doc.get("upload_ext") or "pdf"  # rows from before Markdown uploads have none
    content_type = CONTENT_TYPE_BY_EXT.get(ext)
    if content_type is None:
        raise _Failed("invalid_upload", "uploaded file has an unsupported type")
    path = upload_path(upload_dir, str(doc["_id"]), doc["version"], ext)
    # Only ever read files the API (or a source sync) wrote into the upload directory.
    if not is_within(path, upload_dir) or not path.is_file():
        raise _Failed("invalid_upload", "uploaded file is missing")
    return path.read_bytes(), content_type


def run_ingestion(
    db: Database, services: Services, document_id: str, version: int, upload_dir: str
) -> IngestOutcome:
    doc = db.documents.find_one({"_id": ObjectId(document_id)})
    # Only a version still in a working state runs: a redelivered task for a version that already
    # finished (acks_late after a kill, a broker timeout) must not touch the live chunks. A Celery
    # retry leaves the status at its working stage, so retries still pass.
    if doc is None or doc["version"] != version or doc["status"] not in state.WORKING:
        return IngestOutcome("superseded")
    project_id, previous = doc["project_id"], doc.get("active_version")

    written: list[str] = []  # vector IDs this run may have upserted

    def stop() -> IngestOutcome:
        if version != previous:
            purge_version(db, services.vectors, project_id, document_id, version, written)
        return IngestOutcome("superseded")

    if not state.advance(db, document_id, version, "fetching"):
        return stop()
    try:
        with telemetry.span("ingest.stage", stage="fetch"):
            raw, content_type = _load(doc, services, upload_dir)
        raw_hash = hashlib.sha256(raw).hexdigest()
        if previous is not None and doc.get("raw_hash") == raw_hash:
            if not state.mark_skipped(db, document_id, version):
                return stop()
            return IngestOutcome("skipped")

        if not state.advance(db, document_id, version, "parsing"):
            return stop()
        try:
            with telemetry.span("ingest.stage", stage="parse"):
                extracted = extract(raw, content_type, doc["uri"])
        except UnsupportedContent as exc:
            raise _Failed("unsupported_type", str(exc)) from exc
        # Markup that changed without changing the text (a nonce, a timestamp) is not an edit.
        content_hash = text_hash(extracted)
        if previous is not None and doc.get("content_hash") == content_hash:
            if not state.mark_skipped(db, document_id, version, raw_hash=raw_hash):
                return stop()
            return IngestOutcome("skipped")
        with telemetry.span("ingest.stage", stage="chunk") as stage:
            drafts = make_chunks(
                extracted,
                services.embedder.count_tokens,
                max_tokens=min(settings.CHUNK_TOKENS, services.embedder.max_tokens - 2),
                overlap_tokens=settings.CHUNK_OVERLAP_TOKENS,
                reserve_heading_tokens=settings.EMBED_HEADINGS,
            )
            stage.set(count=len(drafts))
        if not drafts:
            raise _Failed("empty_document", "no text could be extracted from this source")
    except _Failed as failure:
        logger.info("ingestion of %s v%d failed: %s", document_id, version, failure.code)
        telemetry.annotate(error_code=failure.code)  # on the task's span: the code is a fixed one
        if not state.fail(db, document_id, version, failure.code, failure.message):
            return stop()
        return IngestOutcome("failed")

    chunk_ids = [f"{document_id}:{version}:{d.ordinal}" for d in drafts]
    written.extend(chunk_ids)
    db.chunks.bulk_write(
        [
            ReplaceOne(
                {"_id": chunk_id},
                {
                    "_id": chunk_id,
                    "project_id": project_id,
                    "document_id": document_id,
                    "version": version,
                    "ordinal": draft.ordinal,
                    "text": draft.text,
                    "page": draft.page,
                    "heading_path": list(draft.heading_path),
                    "token_count": draft.token_count,
                    "overlap_chars": draft.overlap_chars,
                },
                upsert=True,
            )
            for chunk_id, draft in zip(chunk_ids, drafts, strict=True)
        ],
        ordered=False,
    )

    if not state.advance(db, document_id, version, "embedding", total=len(drafts)):
        return stop()
    vectors: list[list[float]] = []
    with telemetry.span("ingest.stage", stage="embed", count=len(drafts)):
        for start in range(0, len(drafts), EMBED_BATCH):
            batch = [
                d.embed_text(settings.EMBED_HEADINGS) for d in drafts[start : start + EMBED_BATCH]
            ]
            vectors.extend(services.embedder.embed_documents(batch))
            if not state.set_progress(db, document_id, version, len(vectors)):
                return stop()

    if not state.advance(db, document_id, version, "indexing"):
        return stop()
    records = [
        VectorRecord(
            id=chunk_id,
            values=vector,
            metadata={"document_id": document_id, "version": version, "ordinal": draft.ordinal},
        )
        for chunk_id, vector, draft in zip(chunk_ids, vectors, drafts, strict=True)
    ]
    with telemetry.span("ingest.stage", stage="index", count=len(records)):
        for start in range(0, len(records), UPSERT_BATCH):
            services.vectors.upsert(project_id, records[start : start + UPSERT_BATCH])

    committed = state.commit(
        db,
        document_id,
        version,
        chunk_count=len(drafts),
        content_hash=content_hash,
        raw_hash=raw_hash,
        size_bytes=len(raw),
        title=extracted.title,
    )
    if not committed:
        return stop()
    return IngestOutcome("ready", previous)
