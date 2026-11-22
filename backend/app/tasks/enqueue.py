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
