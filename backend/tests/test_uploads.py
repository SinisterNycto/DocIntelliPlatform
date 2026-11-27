import pytest
from bson import ObjectId

from app.core.config import settings
from app.core.files import sanitize_filename

PDF = b"%PDF-1.4\n% test document\n"


@pytest.fixture
def upload_dir(tmp_path, monkeypatch):
    target = tmp_path / "uploads"
    monkeypatch.setattr(settings, "UPLOAD_DIR", str(target))
    return target


@pytest.fixture
async def project_id(db, login):
    login("user_a")
    oid = ObjectId()
    await db.projects.insert_one({"_id": oid, "user_id": "user_a", "name": "p"})
    return str(oid)


async def upload(client, project_id, name, content, content_type="application/pdf"):
    return await client.post(
        f"/api/projects/{project_id}/uploads", files={"file": (name, content, content_type)}
    )


def stored_files(upload_dir):
    return sorted(p.name for p in upload_dir.iterdir()) if upload_dir.exists() else []


async def test_rejects_non_pdf_bytes(client, db, project_id, upload_dir, celery_tasks):
    response = await upload(client, project_id, "evil.pdf", b"MZ\x90\x00 not a pdf")

    assert response.status_code == 400
    assert response.json() == {"detail": "file is not a valid pdf"}
    assert await db.documents.count_documents({}) == 0
    assert stored_files(upload_dir) == []
    assert celery_tasks.calls == []


async def test_unknown_extension_400(client, db, project_id, upload_dir, celery_tasks):
    response = await upload(client, project_id, "notes.docx", PDF)

    assert response.status_code == 400
    assert response.json() == {"detail": "only pdf and markdown or text files are supported"}
    assert await db.documents.count_documents({}) == 0
    assert stored_files(upload_dir) == []
    assert celery_tasks.calls == []


async def test_pdf_named_as_text_is_not_sniffed(client, project_id, upload_dir):
    """A `.txt` upload is text: a PDF's bytes are not valid UTF-8 text."""
    response = await upload(client, project_id, "notes.txt", PDF + b"\xff\xfe")

    assert response.status_code == 400
    assert response.json() == {"detail": "file is not valid utf-8 text"}


async def test_rejects_oversized(client, db, project_id, upload_dir, monkeypatch, celery_tasks):
    monkeypatch.setattr(settings, "MAX_UPLOAD_MB", 1)
    big = PDF + b"0" * (1024 * 1024 + 512 * 1024)

    response = await upload(client, project_id, "big.pdf", big)

    assert response.status_code == 413
    assert await db.documents.count_documents({}) == 0
    assert stored_files(upload_dir) == []
    assert celery_tasks.calls == []


async def test_traversal_filename_sanitized(client, db, project_id, upload_dir):
    response = await upload(client, project_id, "../../etc/evil.pdf", PDF)

    assert response.status_code == 202
    doc_id = response.json()["document_id"]
    doc = await db.documents.find_one({"_id": ObjectId(doc_id)})
    assert doc["filename"] == "evil.pdf"
    assert doc["uri"] == "upload:evil.pdf"
    assert (doc["kind"], doc["upload_ext"], doc.get("source_id")) == ("upload", "pdf", None)
    assert stored_files(upload_dir) == [f"{doc_id}-v1.pdf"]
    assert (upload_dir / f"{doc_id}-v1.pdf").read_bytes() == PDF


async def test_uppercase_extension_accepted(client, project_id, upload_dir):
    response = await upload(client, project_id, "Manual.PDF", PDF)

    assert response.status_code == 202


async def test_enqueues_ingest_of_version_one(client, project_id, upload_dir, celery_tasks):
    response = await upload(client, project_id, "guide.pdf", PDF)

    body = response.json()
    assert body == {"document_id": body["document_id"], "version": 1}
    assert celery_tasks.calls == [("ingest", body["document_id"], 1)]


async def test_reupload_same_name_is_new_version(client, db, project_id, upload_dir, celery_tasks):
    first = (await upload(client, project_id, "guide.pdf", PDF)).json()
    second = (await upload(client, project_id, "guide.pdf", PDF + b"% edited\n")).json()

    doc_id = first["document_id"]
    assert (second["document_id"], second["version"]) == (doc_id, 2)
    assert await db.documents.count_documents({}) == 1
    assert (upload_dir / f"{doc_id}-v2.pdf").read_bytes().endswith(b"% edited\n")
    assert celery_tasks.calls[-1] == ("ingest", doc_id, 2)


async def test_upload_to_deleting_document_conflict(client, db, project_id, upload_dir):
    doc_id = (await upload(client, project_id, "guide.pdf", PDF)).json()["document_id"]
    await db.documents.update_one({"_id": ObjectId(doc_id)}, {"$set": {"status": "deleting"}})

    response = await upload(client, project_id, "guide.pdf", PDF)

    assert response.status_code == 409
    assert response.json() == {"detail": "document is being deleted"}
    assert stored_files(upload_dir) == [f"{doc_id}-v1.pdf"]


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("../../etc/evil.pdf", "evil.pdf"),
        ("C:\\Users\\me\\evil.pdf", "evil.pdf"),
        ("my doc (v2).pdf", "my doc _v2_.pdf"),
        ("a\x00b.pdf", "a_b.pdf"),
        (".pdf", "document.pdf"),
        ("", "document"),
    ],
)
def test_sanitize_filename(raw, expected):
    assert sanitize_filename(raw) == expected


def test_sanitize_filename_truncates_keeping_extension():
    result = sanitize_filename("x" * 300 + ".pdf")
    assert len(result) == 120
    assert result.endswith(".pdf")


async def test_upload_into_a_project_indexed_with_another_embedder_is_409(
    client, db, login, upload_dir, celery_tasks
):
    from bson import ObjectId

    login("user_a")
    oid = ObjectId()
    await db.projects.insert_one(
        {"_id": oid, "user_id": "user_a", "name": "p", "embedder_id": "BAAI/bge-small-en-v1.5"}
    )

    response = await upload(client, str(oid), "guide.pdf", b"%PDF-1.4 ok")

    assert response.status_code == 409
    assert celery_tasks.calls == [] and stored_files(upload_dir) == []


MARKDOWN = b"# Guide\n\n## Retries\n\nThe transport retries failed connections.\n"


async def test_markdown_upload_ingests(
    client, db, mongo_url, services, project_id, upload_dir, celery_tasks
):
    import pymongo

    from app.ingest.pipeline import run_ingestion

    sync_db = pymongo.MongoClient(mongo_url)[db.name]  # the worker's view of the API's database

    response = await upload(client, project_id, "guide.md", MARKDOWN, "text/markdown")

    assert response.status_code == 202
    doc_id = response.json()["document_id"]
    assert stored_files(upload_dir) == [f"{doc_id}-v1.md"]
    doc = await db.documents.find_one({"_id": ObjectId(doc_id)})
    assert (doc["kind"], doc["upload_ext"], doc["uri"]) == ("upload", "md", "upload:guide.md")

    outcome = run_ingestion(sync_db, services, doc_id, 1, str(upload_dir))

    assert outcome.status == "ready"
    chunk = sync_db.chunks.find_one({"document_id": doc_id, "ordinal": 0})
    assert chunk["heading_path"] == ["Guide", "Retries"]
    assert "retries failed connections" in chunk["text"]
    assert sync_db.documents.find_one({"_id": ObjectId(doc_id)})["title"] == "Guide"


@pytest.mark.parametrize(
    ("name", "ext"),
    [("a.mdx", "md"), ("a.markdown", "md"), ("A.MD", "md"), ("a.rst", "rst"), ("a.txt", "txt")],
)
async def test_text_extensions_are_stored_under_their_ext(
    client, db, project_id, upload_dir, name, ext
):
    response = await upload(client, project_id, name, MARKDOWN, "text/plain")

    assert response.status_code == 202
    doc_id = response.json()["document_id"]
    assert stored_files(upload_dir) == [f"{doc_id}-v1.{ext}"]
    assert (await db.documents.find_one({"_id": ObjectId(doc_id)}))["upload_ext"] == ext


async def test_mdx_stored_as_md(client, project_id, upload_dir):
    doc_id = (await upload(client, project_id, "page.mdx", MARKDOWN)).json()["document_id"]

    assert stored_files(upload_dir) == [f"{doc_id}-v1.md"]


async def test_non_utf8_text_is_400(client, db, project_id, upload_dir, celery_tasks):
    response = await upload(client, project_id, "notes.md", b"# caf\xe9 latin-1\n")

    assert response.status_code == 400
    assert response.json() == {"detail": "file is not valid utf-8 text"}
    assert await db.documents.count_documents({}) == 0
    assert stored_files(upload_dir) == []
    assert celery_tasks.calls == []


async def test_multibyte_character_split_across_read_chunks_is_valid(
    client, project_id, upload_dir, monkeypatch
):
    from app.api import documents

    monkeypatch.setattr(documents, "_CHUNK_BYTES", 5)
    text = "# naïve café ünï\n".encode()

    response = await upload(client, project_id, "notes.md", text)

    assert response.status_code == 202


async def test_nul_byte_text_is_400(client, db, project_id, upload_dir, celery_tasks):
    response = await upload(client, project_id, "notes.txt", b"hello\x00world")

    assert response.status_code == 400
    assert response.json() == {"detail": "file is not valid utf-8 text"}
    assert await db.documents.count_documents({}) == 0
    assert stored_files(upload_dir) == []


async def test_text_upload_cap_413(client, db, project_id, upload_dir, monkeypatch, celery_tasks):
    monkeypatch.setattr(settings, "MAX_TEXT_UPLOAD_MB", 1)
    big = b"a" * (1024 * 1024 + 512 * 1024)

    response = await upload(client, project_id, "big.md", big)

    assert response.status_code == 413
    assert await db.documents.count_documents({}) == 0
    assert stored_files(upload_dir) == []
    assert celery_tasks.calls == []


async def test_text_cap_is_separate_from_the_pdf_cap(client, project_id, upload_dir, monkeypatch):
    monkeypatch.setattr(settings, "MAX_TEXT_UPLOAD_MB", 1)
    monkeypatch.setattr(settings, "MAX_UPLOAD_MB", 3)
    body = b"a" * (2 * 1024 * 1024)

    assert (await upload(client, project_id, "big.md", body)).status_code == 413
    assert (await upload(client, project_id, "big.pdf", PDF + body)).status_code == 202


async def test_reupload_markdown_same_name_is_new_version(
    client, db, project_id, upload_dir, celery_tasks
):
    first = (await upload(client, project_id, "guide.md", MARKDOWN)).json()
    second = (await upload(client, project_id, "guide.md", MARKDOWN + b"\nMore.\n")).json()

    doc_id = first["document_id"]
    assert (second["document_id"], second["version"]) == (doc_id, 2)
    assert await db.documents.count_documents({}) == 1
    assert stored_files(upload_dir) == [f"{doc_id}-v1.md", f"{doc_id}-v2.md"]
    assert celery_tasks.calls[-1] == ("ingest", doc_id, 2)


async def test_upload_to_a_foreign_project_is_404_and_stores_nothing(
    client, db, login, project_id, upload_dir, celery_tasks
):
    login("user_b")

    response = await upload(client, project_id, "guide.md", MARKDOWN)

    assert response.status_code == 404
    assert stored_files(upload_dir) == [] and celery_tasks.calls == []


async def test_old_upload_route_is_gone(client, project_id):
    response = await client.post(
        f"/api/documents/upload?project_id={project_id}",
        files={"file": ("a.pdf", PDF, "application/pdf")},
    )

    assert response.status_code in (404, 405)
