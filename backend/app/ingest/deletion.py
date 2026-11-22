"""Removing chunk text (MongoDB) and vectors (Pinecone): one version, a document, a project."""

from bson import ObjectId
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


def delete_document_data(db: Database, vectors: VectorIndex, document_id: str) -> None:
    """Delete every version's vectors and chunks, then the document row. Safe to repeat."""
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
    db.documents.delete_one({"_id": ObjectId(document_id)})


def delete_project_data(db: Database, vectors: VectorIndex, project_id: str) -> None:
    """Delete a project's documents, namespace, messages and the project row. Safe to repeat."""
    for doc in db.documents.find({"project_id": project_id}, {"_id": 1}):
        delete_document_data(db, vectors, str(doc["_id"]))
    vectors.delete_namespace(project_id)
    db.chunks.delete_many({"project_id": project_id})
    db.messages.delete_many({"project_id": project_id})
    db.projects.delete_one({"_id": ObjectId(project_id)})
