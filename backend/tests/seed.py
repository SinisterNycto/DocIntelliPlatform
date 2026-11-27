"""Put documents and chunks in MongoDB and their vectors in the fake index, as ingestion would."""

from datetime import UTC, datetime

from bson import ObjectId

from app.ports import VectorRecord


async def add_chunks(db, services, project_id, document_id, version, texts) -> list[str]:
    """`texts` items are a string or a `(text, page)` pair. Returns the chunk IDs."""
    ids, records, rows = [], [], []
    for ordinal, item in enumerate(texts):
        text, page = item if isinstance(item, tuple) else (item, None)
        chunk_id = f"{document_id}:{version}:{ordinal}"
        ids.append(chunk_id)
        rows.append(
            {
                "_id": chunk_id,
                "project_id": project_id,
                "document_id": document_id,
                "version": version,
                "ordinal": ordinal,
                "text": text,
                "page": page,
                "heading_path": [],
                "token_count": None,
            }
        )
        records.append(
            VectorRecord(
                chunk_id,
                services.embedder.embed_query(text),
                {"document_id": document_id, "version": version, "ordinal": ordinal},
            )
        )
    await db.chunks.insert_many(rows)
    services.vectors.upsert(project_id, records)
    return ids


async def seed_document(
    db,
    services,
    project_id,
    texts,
    *,
    kind="url",
    uri="https://x.dev/a",
    filename=None,
    version=1,
    active_version=1,
    status="ready",
    display_url=None,
) -> str:
    now = datetime.now(UTC)
    doc_id = str(ObjectId())
    await db.documents.insert_one(
        {
            "_id": ObjectId(doc_id),
            "project_id": project_id,
            "kind": kind,
            "uri": uri,
            "filename": filename or uri,
            "title": None,
            "version": version,
            "active_version": active_version,
            "status": status,
            "progress": {"done": 0, "total": 0},
            "error": None,
            "chunk_count": len(texts),
            "source_id": None,
            "display_url": display_url,
            "created_at": now,
            "updated_at": now,
            "status_changed_at": now,
        }
    )
    await add_chunks(db, services, project_id, doc_id, version, texts)
    return doc_id
