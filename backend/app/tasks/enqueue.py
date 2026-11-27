"""Enqueue Celery tasks from async code without blocking the event loop.

`task.delay` talks to the broker synchronously (and can wait on a Redis timeout), so it runs in
a worker thread. Tests replace these functions with a recorder (see tests/conftest.py).
"""

import asyncio

from app.tasks.ingestion import ingest_document


async def enqueue_ingest(document_id: str, version: int) -> None:
    await asyncio.to_thread(ingest_document.delay, document_id, version)


async def enqueue_delete_document(document_id: str) -> None:
    from app.tasks.maintenance import delete_document

    await asyncio.to_thread(delete_document.delay, document_id)


async def enqueue_delete_project(project_id: str) -> None:
    from app.tasks.maintenance import delete_project

    await asyncio.to_thread(delete_project.delay, project_id)


async def enqueue_sync_source(source_id: str, run_id: str) -> None:
    from app.tasks.sources import sync_source

    await asyncio.to_thread(sync_source.delay, source_id, run_id)


async def enqueue_delete_source_documents(source_id: str, project_id: str) -> None:
    from app.tasks.sources import delete_source_documents

    await asyncio.to_thread(delete_source_documents.delay, source_id, project_id)
