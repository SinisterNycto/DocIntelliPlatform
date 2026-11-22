"""Removing chunk text (MongoDB) and vectors (Pinecone) for a document version."""

from pymongo.database import Database

from app.ports import VectorIndex


def purge_version(
    db: Database, vectors: VectorIndex, project_id: str, document_id: str, version: int
) -> None:
    """Delete one version's vectors and chunks. Safe to repeat."""
    ids = vectors.list_ids(project_id, f"{document_id}:{version}:")
    if ids:
        vectors.delete_ids(project_id, ids)
    db.chunks.delete_many({"document_id": document_id, "version": version})
