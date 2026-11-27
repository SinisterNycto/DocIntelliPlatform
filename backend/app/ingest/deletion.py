"""Removing chunk text (MongoDB) and vectors (Pinecone): one version, a document, a project."""

from collections.abc import Sequence
from pathlib import Path

from bson import ObjectId
from pymongo.database import Database

from app.core.files import UPLOAD_EXTS, is_within
from app.ports import VectorIndex


def purge_version(
    db: Database,
    vectors: VectorIndex,
    project_id: str,
    document_id: str,
    version: int,
    known_ids: Sequence[str] = (),
) -> None:
    """Delete one version's vectors and chunks. Safe to repeat.

    Pinecone lists a vector only seconds after it is written, so a caller that knows the IDs it
    wrote passes them as `known_ids`; they are deleted along with whatever the listing finds.
    """
    ids = set(known_ids) | set(vectors.list_ids(project_id, f"{document_id}:{version}:"))
    if ids:
        vectors.delete_ids(project_id, sorted(ids))
    db.chunks.delete_many({"document_id": document_id, "version": version})


def remove_uploads(upload_dir: str, document_id: str, version: int | None = None) -> None:
    """Delete a document's stored uploads (`{id}-v{n}.{ext}`), one version or all. Safe to repeat.

    Only files with an extension the API writes, inside `upload_dir`, are removed.
    """
    pattern = f"{document_id}-v*.*" if version is None else f"{document_id}-v{version}.*"
    for path in Path(upload_dir).glob(pattern):
        if path.suffix.removeprefix(".") in UPLOAD_EXTS and is_within(path, upload_dir):
            path.unlink(missing_ok=True)


def delete_document_data(
    db: Database, vectors: VectorIndex, document_id: str, upload_dir: str | None = None
) -> None:
    """Delete every version's vectors, chunks and uploaded files, then the row. Safe to repeat."""
    doc = db.documents.find_one({"_id": ObjectId(document_id)}, {"project_id": 1})
    chunk = db.chunks.find_one({"document_id": document_id}, {"project_id": 1})
    owner = doc or chunk
    if owner is not None:
        project_id = owner["project_id"]
        ids = {c["_id"] for c in db.chunks.find({"document_id": document_id}, {"_id": 1})}
        # Vectors whose chunk rows are gone (a crash between writes) are found by ID prefix.
        ids.update(vectors.list_ids(project_id, f"{document_id}:"))
        if ids:
            vectors.delete_ids(project_id, sorted(ids))
    db.chunks.delete_many({"document_id": document_id})
    if upload_dir:
        remove_uploads(upload_dir, document_id)
    db.documents.delete_one({"_id": ObjectId(document_id)})


def delete_project_data(
    db: Database, vectors: VectorIndex, project_id: str, upload_dir: str | None = None
) -> None:
    """Delete a project's documents, namespace, threads, messages, traces, sources and the project
    row. Safe to repeat."""
    for doc in db.documents.find({"project_id": project_id}, {"_id": 1}):
        delete_document_data(db, vectors, str(doc["_id"]), upload_dir)
    vectors.delete_namespace(project_id)
    db.chunks.delete_many({"project_id": project_id})
    for collection in (db.messages, db.threads, db.query_traces, db.sources):
        collection.delete_many({"project_id": project_id})
    db.projects.delete_one({"_id": ObjectId(project_id)})
