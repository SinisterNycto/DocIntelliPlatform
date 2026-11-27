"""The worker's ingestion pipeline against real MongoDB (sync driver) and in-memory fakes."""

import hashlib
import io
from datetime import UTC, datetime

import pytest
from bson import ObjectId

from app.core.config import settings
from app.ingest.deletion import purge_version
from app.ingest.extract import ExtractedDoc, ExtractedPage, extract
from app.ingest.pipeline import IngestOutcome, run_ingestion, text_hash
from app.ports import FetchResult, TransientError
from tests.fakes.embedder import HashEmbedder
from tests.fakes.vectors import InMemoryVectorIndex

PAGE_URL = "https://docs.example.com/transports.md"
SECTION = (
    "## Retries\n\nThe transport retries failed connections. Each retry waits a little longer "
    "than the one before it, and the number of retries is configurable on the transport.\n\n"
)
PAGE = ("# Transports\n\n" + SECTION * 12).encode()  # ~3,000 characters


def _new_doc(sync_db, uri=PAGE_URL, kind="url", project_id="p1", **extra) -> str:
    """A document row as the API creates it (state.upsert_document)."""
    now = datetime.now(UTC)
    row = {
        "project_id": project_id,
        "kind": kind,
        "uri": uri,
        "filename": uri.removeprefix("upload:"),
        "title": None,
        "content_hash": None,
        "raw_hash": None,
        "version": 1,
        "active_version": None,
        "status": "queued",
        "progress": {"done": 0, "total": 0},
        "error": None,
        "attempts": 0,
        "chunk_count": 0,
        "bytes": 0,
        "created_at": now,
        "updated_at": now,
        "status_changed_at": now,
        **extra,
    }
    return str(sync_db.documents.insert_one(row).inserted_id)


def _bump(sync_db, doc_id: str) -> int:
    """What the API does on re-ingest: next version, back to queued."""
    sync_db.documents.update_one(
        {"_id": ObjectId(doc_id)}, {"$inc": {"version": 1}, "$set": {"status": "queued"}}
    )
    return sync_db.documents.find_one({"_id": ObjectId(doc_id)})["version"]


def _doc(sync_db, doc_id: str) -> dict:
    return sync_db.documents.find_one({"_id": ObjectId(doc_id)})


def _serve(services, content: bytes = PAGE, content_type="text/markdown", url=PAGE_URL):
    services.fetcher.pages[url] = FetchResult(url, content, content_type)


def _run(sync_db, services, doc_id, version=1, upload_dir="/nonexistent"):
    return run_ingestion(sync_db, services, doc_id, version, upload_dir)


def test_url_ingestion_end_to_end(sync_db, services):
    _serve(services)
    doc_id = _new_doc(sync_db)

    outcome = _run(sync_db, services, doc_id)

    assert outcome == IngestOutcome("ready", None)
    doc = _doc(sync_db, doc_id)
    assert (doc["status"], doc["active_version"], doc["title"]) == ("ready", 1, "Transports")
    assert doc["raw_hash"] == hashlib.sha256(PAGE).hexdigest()
    assert doc["content_hash"] == text_hash(extract(PAGE, "text/markdown", PAGE_URL))
    assert doc["content_hash"] != doc["raw_hash"]
    assert doc["bytes"] == len(PAGE)
    chunks = list(sync_db.chunks.find({"document_id": doc_id}).sort("ordinal", 1))
    assert len(chunks) == doc["chunk_count"] > 2
    assert [c["_id"] for c in chunks] == [f"{doc_id}:1:{n}" for n in range(len(chunks))]
    assert all(c["project_id"] == "p1" and c["version"] == 1 and c["text"] for c in chunks)
    assert doc["progress"] == {"done": len(chunks), "total": len(chunks)}
    ids = services.vectors.list_ids("p1", f"{doc_id}:")
    assert ids == sorted(c["_id"] for c in chunks)
    for record in services.vectors.namespaces["p1"].values():
        assert set(record.metadata) == {"document_id", "version", "ordinal"}


def test_chunks_store_heading_paths(sync_db, services):
    _serve(services)
    doc_id = _new_doc(sync_db)

    _run(sync_db, services, doc_id)

    chunk = sync_db.chunks.find_one({"document_id": doc_id, "ordinal": 0})
    assert chunk["heading_path"] == ["Transports", "Retries"]
    assert chunk["token_count"] > 0 and chunk["overlap_chars"] == 0
    assert not chunk["text"].startswith("Transports")  # the heading is not part of the text
    assert services.embedder.embedded[0] == chunk["text"]  # headings are not embedded by default


def test_heading_path_is_embedded_when_enabled(sync_db, services, monkeypatch):
    monkeypatch.setattr(settings, "EMBED_HEADINGS", True)
    _serve(services)
    doc_id = _new_doc(sync_db)

    _run(sync_db, services, doc_id)

    chunk = sync_db.chunks.find_one({"document_id": doc_id, "ordinal": 0})
    assert services.embedder.embedded[0] == f"Transports > Retries\n\n{chunk['text']}"


def test_reingest_swaps_versions(sync_db, services):
    _serve(services)
    doc_id = _new_doc(sync_db)
    _run(sync_db, services, doc_id)
    _serve(services, PAGE + b"\n\nA new paragraph about proxies.")

    version = _bump(sync_db, doc_id)
    outcome = _run(sync_db, services, doc_id, version)
    purge_version(sync_db, services.vectors, "p1", doc_id, 1)

    assert outcome == IngestOutcome("ready", 1)
    assert _doc(sync_db, doc_id)["active_version"] == 2
    assert {c["version"] for c in sync_db.chunks.find({"document_id": doc_id})} == {2}
    assert all(":2:" in i for i in services.vectors.list_ids("p1", f"{doc_id}:"))


def test_unchanged_content_is_skipped(sync_db, services):
    _serve(services)
    doc_id = _new_doc(sync_db)
    _run(sync_db, services, doc_id)
    first_chunks = sync_db.chunks.count_documents({})

    outcome = _run(sync_db, services, doc_id, _bump(sync_db, doc_id))

    assert outcome == IngestOutcome("skipped", None)
    doc = _doc(sync_db, doc_id)
    assert (doc["status"], doc["active_version"], doc["version"]) == ("ready", 1, 2)
    assert sync_db.chunks.count_documents({}) == first_chunks
    assert services.vectors.list_ids("p1", f"{doc_id}:2:") == []


ARTICLE = (
    "<html><head><title>Transports</title>{head}</head><body><article><h1>Transports</h1>"
    "<p>The transport retries failed connections. Each retry waits a little longer than the "
    "one before it, and the number of retries is configurable on the transport.</p>"
    "<p>A proxy can sit between the client and the server. The transport honours the proxy "
    "settings from the environment and falls back to a direct connection when none are set.</p>"
    "<p>Timeouts apply to connecting, to each read and to the whole request, and each of them "
    "can be changed separately for every call that the transport makes on its own.</p>"
    "</article>{tail}</body></html>"
)


def _article(nonce: str) -> bytes:
    return ARTICLE.format(head="", tail=f"<script>window.nonce='{nonce}'</script>").encode()


def test_skip_when_text_unchanged_but_markup_changed(sync_db, services):
    _serve(services, _article("aaa111"), "text/html")
    doc_id = _new_doc(sync_db)
    assert _run(sync_db, services, doc_id).status == "ready"
    first = _doc(sync_db, doc_id)
    first_chunks = list(sync_db.chunks.find({"document_id": doc_id}).sort("ordinal"))
    _serve(services, _article("bbb222"), "text/html")  # only the script nonce differs

    outcome = _run(sync_db, services, doc_id, _bump(sync_db, doc_id))

    assert outcome == IngestOutcome("skipped", None)
    doc = _doc(sync_db, doc_id)
    assert (doc["status"], doc["active_version"], doc["version"]) == ("ready", 1, 2)
    assert doc["content_hash"] == first["content_hash"]
    assert doc["raw_hash"] == hashlib.sha256(_article("bbb222")).hexdigest()  # remembered
    assert list(sync_db.chunks.find({"document_id": doc_id}).sort("ordinal")) == first_chunks
    assert services.vectors.list_ids("p1", f"{doc_id}:2:") == []


def test_changed_text_is_reindexed(sync_db, services):
    _serve(services, _article("aaa111"), "text/html")
    doc_id = _new_doc(sync_db)
    _run(sync_db, services, doc_id)
    changed = _article("aaa111").replace(b"retries failed", b"gives up on failed")
    _serve(services, changed, "text/html")

    outcome = _run(sync_db, services, doc_id, _bump(sync_db, doc_id))

    assert outcome.status == "ready" and outcome.previous_version == 1
    assert _doc(sync_db, doc_id)["active_version"] == 2


def test_skip_when_raw_unchanged_does_not_extract(sync_db, services, monkeypatch):
    from app.ingest import pipeline

    calls = []
    real = pipeline.extract

    def counting(*args):
        calls.append(args[1])
        return real(*args)

    monkeypatch.setattr(pipeline, "extract", counting)
    _serve(services)
    doc_id = _new_doc(sync_db)
    _run(sync_db, services, doc_id)
    assert len(calls) == 1

    outcome = _run(sync_db, services, doc_id, _bump(sync_db, doc_id))

    assert outcome.status == "skipped"
    assert len(calls) == 1  # the second run never extracted


def test_a_document_without_an_active_version_is_never_skipped(sync_db, services):
    _serve(services)
    raw_hash = hashlib.sha256(PAGE).hexdigest()
    doc_id = _new_doc(sync_db, raw_hash=raw_hash, content_hash="whatever")  # e.g. failed before

    assert _run(sync_db, services, doc_id).status == "ready"


def test_a_legacy_raw_content_hash_is_reindexed_once(sync_db, services):
    """Phase 3 rows hold a raw hash in `content_hash` and no `raw_hash`."""
    _serve(services)
    doc_id = _new_doc(sync_db)
    _run(sync_db, services, doc_id)
    sync_db.documents.update_one(
        {"_id": ObjectId(doc_id)},
        {"$set": {"content_hash": hashlib.sha256(PAGE).hexdigest()}, "$unset": {"raw_hash": ""}},
    )

    first = _run(sync_db, services, doc_id, _bump(sync_db, doc_id))
    second = _run(sync_db, services, doc_id, _bump(sync_db, doc_id))

    assert first.status == "ready" and second.status == "skipped"


def test_text_hash_ignores_trailing_whitespace_and_blank_runs_but_not_words():
    def doc(markdown, title="T"):
        return ExtractedDoc(title, [ExtractedPage(None, markdown)])

    base = text_hash(doc("# T\n\nOne line.\n\nTwo lines."))

    assert text_hash(doc("# T  \n\n\n\nOne line.   \n\n\n\n\nTwo lines.\n\n")) == base
    assert text_hash(doc("# T\n\nOne line.\n\nTwo lines!")) != base
    assert text_hash(doc("# T\n\nOne line.\n\nTwo lines.", title="Other")) != base
    assert text_hash(doc("# T\n\nOne line.\n\nTwo lines.", title=None)) != base


def test_git_kind_reads_stored_file_and_labels_with_display_url(sync_db, services, tmp_path):
    from app.rag.retrieval import source_for

    doc_id = _new_doc(
        sync_db,
        uri="git:s1:docs/guide.md",
        kind="git",
        source_id="s1",
        display_url="https://github.com/o/r/blob/main/docs/guide.md",
        upload_ext="md",
        filename="o/r/docs/guide.md",
    )
    (tmp_path / f"{doc_id}-v1.md").write_bytes(PAGE)

    outcome = _run(sync_db, services, doc_id, upload_dir=str(tmp_path))

    assert outcome.status == "ready"
    assert services.fetcher.requested == []  # nothing fetched: the sync wrote the file
    doc = _doc(sync_db, doc_id)
    assert doc["title"] == "Transports" and doc["chunk_count"] > 2
    assert source_for(doc, None) == {
        "label": "o/r/docs/guide.md",
        "url": "https://github.com/o/r/blob/main/docs/guide.md",
        "page": None,
    }


@pytest.mark.parametrize(
    ("ext", "content_type"),
    [("md", "text/markdown"), ("rst", "text/x-rst"), ("txt", "text/plain")],
)
def test_stored_files_are_read_with_the_content_type_of_their_extension(
    sync_db, services, tmp_path, monkeypatch, ext, content_type
):
    from app.ingest import pipeline

    seen = []
    real = pipeline.extract
    monkeypatch.setattr(pipeline, "extract", lambda *a: (seen.append(a[1]), real(*a))[1])
    doc_id = _new_doc(sync_db, uri=f"upload:guide.{ext}", kind="upload", upload_ext=ext)
    (tmp_path / f"{doc_id}-v1.{ext}").write_bytes(PAGE)

    assert _run(sync_db, services, doc_id, upload_dir=str(tmp_path)).status == "ready"
    assert seen == [content_type]


def test_an_upload_row_without_upload_ext_is_a_pdf(sync_db, services, tmp_path):
    """Rows written before phase 5 have no `upload_ext`."""
    doc_id = _new_doc(sync_db, uri="upload:guide.pdf", kind="upload")  # no stored file

    _run(sync_db, services, doc_id, upload_dir=str(tmp_path))

    assert _doc(sync_db, doc_id)["error"]["code"] == "invalid_upload"


def test_an_unknown_upload_ext_is_refused(sync_db, services, tmp_path):
    doc_id = _new_doc(sync_db, uri="upload:x.sh", kind="upload", upload_ext="sh")
    (tmp_path / f"{doc_id}-v1.sh").write_bytes(b"echo hi")

    _run(sync_db, services, doc_id, upload_dir=str(tmp_path))

    assert _doc(sync_db, doc_id)["error"]["code"] == "invalid_upload"


class MeddlingEmbedder(HashEmbedder):
    """Runs `meddle` once, while the pipeline is embedding (simulates a concurrent API call)."""

    def __init__(self, meddle):
        super().__init__()
        self.meddle = meddle

    def embed_documents(self, texts):
        if self.meddle:
            self.meddle()
            self.meddle = None
        return super().embed_documents(texts)


def test_superseded_run_aborts_and_purges(sync_db, services):
    _serve(services)
    doc_id = _new_doc(sync_db)
    services.embedder = MeddlingEmbedder(lambda: _bump(sync_db, doc_id))

    outcome = _run(sync_db, services, doc_id)

    assert outcome.status == "superseded"
    doc = _doc(sync_db, doc_id)
    assert (doc["version"], doc["status"], doc["active_version"]) == (2, "queued", None)
    assert sync_db.chunks.count_documents({"document_id": doc_id, "version": 1}) == 0
    assert services.vectors.list_ids("p1", f"{doc_id}:1:") == []


def test_delete_during_ingestion_wins(sync_db, services):
    _serve(services)
    doc_id = _new_doc(sync_db)
    services.embedder = MeddlingEmbedder(
        lambda: sync_db.documents.update_one(
            {"_id": ObjectId(doc_id)}, {"$set": {"status": "deleting"}}
        )
    )

    outcome = _run(sync_db, services, doc_id)

    assert outcome.status == "superseded"
    assert _doc(sync_db, doc_id)["status"] == "deleting"
    assert sync_db.chunks.count_documents({"document_id": doc_id}) == 0
    assert services.vectors.list_ids("p1", f"{doc_id}:") == []


def test_empty_document_fails(sync_db, services):
    _serve(services, b"<html><body><script>render()</script></body></html>", "text/html")
    doc_id = _new_doc(sync_db)

    outcome = _run(sync_db, services, doc_id)

    assert outcome.status == "failed"
    doc = _doc(sync_db, doc_id)
    assert (doc["status"], doc["error"]["code"]) == ("failed", "empty_document")
    assert doc["active_version"] is None


def test_unsupported_type_fails(sync_db, services):
    _serve(services, b"\x89PNG\r\n", "image/png")
    doc_id = _new_doc(sync_db)

    _run(sync_db, services, doc_id)

    assert _doc(sync_db, doc_id)["error"]["code"] == "unsupported_type"


def test_unsafe_url_fails(sync_db, services):
    from app.core.net import UnsafeURLError

    services.fetcher.pages[PAGE_URL] = UnsafeURLError("host resolves to a non-public address")
    doc_id = _new_doc(sync_db)

    _run(sync_db, services, doc_id)

    assert _doc(sync_db, doc_id)["error"]["code"] == "unsafe_url"


def test_crawled_page_waits_for_throttle(sync_db, services):
    _serve(services)
    doc_id = _new_doc(sync_db, crawl_delay_s=2.5)

    outcome = _run(sync_db, services, doc_id)

    assert outcome.status == "ready"
    assert services.throttle.waits == [("docs.example.com", 2.5)]


def test_plain_url_document_is_not_throttled(sync_db, services):
    _serve(services)
    doc_id = _new_doc(sync_db)

    _run(sync_db, services, doc_id)

    assert services.throttle.waits == []


def test_throttle_that_gives_up_is_transient_and_keeps_the_document_working(sync_db, services):
    class Busy:
        def wait(self, host, interval_s):
            raise TransientError("waited too long")

    services.throttle = Busy()
    _serve(services)
    doc_id = _new_doc(sync_db, crawl_delay_s=1.0)

    with pytest.raises(TransientError):
        _run(sync_db, services, doc_id)

    assert services.fetcher.requested == []  # never fetched
    assert _doc(sync_db, doc_id)["status"] == "fetching"  # a Celery retry can resume it


def test_off_site_redirect_fails_document(sync_db, services):
    services.fetcher.pages[PAGE_URL] = FetchResult(
        "https://elsewhere.example.org/x", PAGE, "text/markdown"
    )
    doc_id = _new_doc(sync_db, crawl_delay_s=1.0)

    outcome = _run(sync_db, services, doc_id)

    assert outcome.status == "failed"
    assert _doc(sync_db, doc_id)["error"]["code"] == "off_site_redirect"
    assert sync_db.chunks.count_documents({}) == 0


@pytest.mark.parametrize(
    "final", ["https://docs.example.com:8443/x.md", "http://docs.example.com/x.md"]
)
def test_redirect_to_another_port_or_scheme_fails_crawled_page(sync_db, services, final):
    services.fetcher.pages[PAGE_URL] = FetchResult(final, PAGE, "text/markdown")
    doc_id = _new_doc(sync_db, crawl_delay_s=1.0)

    assert _run(sync_db, services, doc_id).status == "failed"
    assert _doc(sync_db, doc_id)["error"]["code"] == "off_site_redirect"


def test_http_to_https_upgrade_is_fine_for_crawled_pages(sync_db, services):
    uri = "http://docs.example.com/transports.md"
    services.fetcher.pages[uri] = FetchResult(PAGE_URL, PAGE, "text/markdown")
    doc_id = _new_doc(sync_db, uri=uri, crawl_delay_s=1.0)

    assert _run(sync_db, services, doc_id).status == "ready"


def test_same_host_redirect_is_fine_for_crawled_pages(sync_db, services):
    services.fetcher.pages[PAGE_URL] = FetchResult(
        "https://DOCS.example.com/moved.md", PAGE, "text/markdown"
    )
    doc_id = _new_doc(sync_db, crawl_delay_s=1.0)

    assert _run(sync_db, services, doc_id).status == "ready"


def test_single_url_document_may_redirect_anywhere_public(sync_db, services):
    services.fetcher.pages[PAGE_URL] = FetchResult(
        "https://elsewhere.example.org/x", PAGE, "text/markdown"
    )
    doc_id = _new_doc(sync_db)

    assert _run(sync_db, services, doc_id).status == "ready"


def test_fetch_error_code_is_kept(sync_db, services):
    from app.ports import FetchError

    services.fetcher.pages[PAGE_URL] = FetchError("http_404", "server answered 404")
    doc_id = _new_doc(sync_db)

    _run(sync_db, services, doc_id)

    assert _doc(sync_db, doc_id)["error"] == {"code": "http_404", "message": "server answered 404"}


def test_upload_outside_dir_refused(sync_db, services, tmp_path):
    outside = tmp_path / "elsewhere"
    outside.mkdir()
    upload_dir = tmp_path / "uploads"
    upload_dir.mkdir()
    doc_id = _new_doc(sync_db, uri="upload:../elsewhere/x.pdf", kind="upload")
    (upload_dir / f"{doc_id}-v1.pdf").symlink_to(outside / "secret.pdf")
    (outside / "secret.pdf").write_bytes(b"%PDF-1.4 secret")

    outcome = _run(sync_db, services, doc_id, upload_dir=str(upload_dir))

    assert outcome.status == "failed"
    assert _doc(sync_db, doc_id)["error"]["code"] == "invalid_upload"


def test_missing_upload_fails(sync_db, services, tmp_path):
    doc_id = _new_doc(sync_db, uri="upload:guide.pdf", kind="upload")

    _run(sync_db, services, doc_id, upload_dir=str(tmp_path))

    assert _doc(sync_db, doc_id)["error"]["code"] == "invalid_upload"


@pytest.mark.docling
def test_upload_ingestion_keeps_pages(sync_db, services, tmp_path):
    from reportlab.pdfgen import canvas

    buffer = io.BytesIO()
    pdf = canvas.Canvas(buffer)
    pdf.drawString(72, 750, "Page one explains the deploy freeze.")
    pdf.showPage()
    pdf.drawString(72, 750, "Page two explains the rollback procedure.")
    pdf.showPage()
    pdf.save()
    doc_id = _new_doc(sync_db, uri="upload:runbook.pdf", kind="upload")
    (tmp_path / f"{doc_id}-v1.pdf").write_bytes(buffer.getvalue())

    outcome = _run(sync_db, services, doc_id, upload_dir=str(tmp_path))

    assert outcome.status == "ready"
    chunks = list(sync_db.chunks.find({"document_id": doc_id}).sort("ordinal", 1))
    # One section spans both pages: a chunk keeps the page of its first block.
    assert [c["page"] for c in chunks] == [1]
    assert "deploy freeze" in chunks[0]["text"] and "rollback procedure" in chunks[0]["text"]


def test_transient_index_error_propagates_then_retry_is_idempotent(sync_db, services):
    _serve(services)
    doc_id = _new_doc(sync_db)
    services.vectors.fail_next_upserts = 1

    with pytest.raises(TransientError):
        _run(sync_db, services, doc_id)
    assert _doc(sync_db, doc_id)["status"] == "indexing"

    outcome = _run(sync_db, services, doc_id)

    assert outcome.status == "ready"
    ids = services.vectors.list_ids("p1", f"{doc_id}:")
    assert len(ids) == len(set(ids)) == _doc(sync_db, doc_id)["chunk_count"]


def test_superseded_before_start_does_nothing(sync_db, services):
    _serve(services)
    doc_id = _new_doc(sync_db)
    _bump(sync_db, doc_id)

    assert _run(sync_db, services, doc_id, version=1).status == "superseded"
    assert services.fetcher.requested == []


def test_redelivery_after_ready_leaves_the_active_version_alone(sync_db, services):
    """acks_late can redeliver a finished task (killed before the ack, or a broker timeout)."""
    _serve(services)
    doc_id = _new_doc(sync_db)
    _run(sync_db, services, doc_id)
    before = list(sync_db.chunks.find({"document_id": doc_id}).sort("ordinal"))
    _serve(services, content=b"# Changed\n\nThe page now says something else entirely.")

    outcome = _run(sync_db, services, doc_id)

    assert outcome.status == "superseded"
    assert _doc(sync_db, doc_id)["status"] == "ready"
    assert list(sync_db.chunks.find({"document_id": doc_id}).sort("ordinal")) == before
    assert services.fetcher.requested == [PAGE_URL]  # only the first run fetched


def test_redelivery_of_a_finished_upload_is_not_marked_failed(sync_db, services, tmp_path):
    doc_id = _new_doc(sync_db, uri="upload:guide.pdf", kind="upload")
    sync_db.documents.update_one(
        {"_id": ObjectId(doc_id)}, {"$set": {"status": "ready", "active_version": 1}}
    )  # the first run finished and removed the uploaded file

    outcome = _run(sync_db, services, doc_id, upload_dir=str(tmp_path))

    assert outcome.status == "superseded"
    assert _doc(sync_db, doc_id)["status"] == "ready"


def test_redelivery_after_failed_does_nothing(sync_db, services):
    _serve(services, content=b"")
    doc_id = _new_doc(sync_db)
    _run(sync_db, services, doc_id)
    _serve(services)

    assert _run(sync_db, services, doc_id).status == "superseded"
    assert _doc(sync_db, doc_id)["status"] == "failed"


class LaggingListing(InMemoryVectorIndex):
    """Pinecone lists new vectors only seconds after the write: fresh IDs aren't listed yet."""

    def __init__(self, on_upsert):
        super().__init__()
        self.fresh: set[str] = set()
        self.on_upsert = on_upsert

    def upsert(self, namespace, records):
        super().upsert(namespace, records)
        self.fresh.update(r.id for r in records)
        self.on_upsert()

    def list_ids(self, namespace, prefix):
        return [i for i in super().list_ids(namespace, prefix) if i not in self.fresh]


def _stored_ids(vectors, prefix: str) -> list[str]:
    return [i for store in vectors.namespaces.values() for i in store if i.startswith(prefix)]


def test_superseded_after_upsert_purges_vectors_not_yet_listed(sync_db, services):
    _serve(services)
    doc_id = _new_doc(sync_db)
    services.vectors = LaggingListing(lambda: _bump(sync_db, doc_id))

    outcome = _run(sync_db, services, doc_id)

    assert outcome.status == "superseded"
    assert _stored_ids(services.vectors, f"{doc_id}:1:") == []


def test_deleted_after_upsert_purges_vectors_not_yet_listed(sync_db, services):
    _serve(services)
    doc_id = _new_doc(sync_db)

    def mark_deleting():
        sync_db.documents.update_one({"_id": ObjectId(doc_id)}, {"$set": {"status": "deleting"}})

    services.vectors = LaggingListing(mark_deleting)

    assert _run(sync_db, services, doc_id).status == "superseded"
    assert _stored_ids(services.vectors, f"{doc_id}:") == []
