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


async def upload(client, project_id, name, content):
    return await client.post(
        f"/api/documents/upload?project_id={project_id}",
        files={"file": (name, content, "application/pdf")},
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


async def test_rejects_wrong_extension(client, db, project_id, upload_dir):
    response = await upload(client, project_id, "notes.txt", PDF)

    assert response.status_code == 400
    assert await db.documents.count_documents({}) == 0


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

    assert response.status_code == 200
    doc_id = response.json()["document_id"]
    doc = await db.documents.find_one({"_id": ObjectId(doc_id)})
    assert doc["filename"] == "evil.pdf"
    assert doc["uri"] == "upload:evil.pdf"
    assert stored_files(upload_dir) == [f"{doc_id}-v1.pdf"]
    assert (upload_dir / f"{doc_id}-v1.pdf").read_bytes() == PDF


async def test_uppercase_extension_accepted(client, project_id, upload_dir):
    response = await upload(client, project_id, "Manual.PDF", PDF)

    assert response.status_code == 200


async def test_enqueues_ingest_of_version_one(client, project_id, upload_dir, celery_tasks):
    response = await upload(client, project_id, "guide.pdf", PDF)

    body = response.json()
    assert body["version"] == 1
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
