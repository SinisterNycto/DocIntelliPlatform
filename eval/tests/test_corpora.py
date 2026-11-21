import re
from pathlib import Path

import pytest

from harness.dataset import load_manifest
from tools.render_handbook import render

CORPORA = Path(__file__).resolve().parent.parent / "corpora"
MANIFEST = load_manifest(CORPORA / "manifest.json")
DOCS = [doc for corpus in MANIFEST for doc in corpus.docs]


def test_three_corpora():
    assert sorted(c.name for c in MANIFEST) == ["handbook", "httpx", "rfc9110"]


def test_doc_keys_unique():
    keys = [doc.doc for doc in DOCS]
    assert len(keys) == len(set(keys))


@pytest.mark.parametrize("doc", DOCS, ids=lambda d: d.doc)
def test_snapshot_exists(doc):
    snapshot = CORPORA / doc.snapshot
    assert snapshot.is_file()
    assert snapshot.read_text().strip()


@pytest.mark.parametrize("doc", [d for d in DOCS if d.kind == "url"], ids=lambda d: d.doc)
def test_urls_pinned_to_a_commit(doc):
    assert re.search(r"/[0-9a-f]{40}/", doc.location)


@pytest.mark.parametrize("doc", [d for d in DOCS if d.kind == "pdf"], ids=lambda d: d.doc)
def test_pdfs_have_filename_and_source(doc):
    assert doc.filename and doc.filename.endswith(".pdf")
    if doc.sha256:
        assert re.fullmatch(r"[0-9a-f]{64}", doc.sha256)
        assert doc.location.startswith("https://")
    else:
        assert (CORPORA / doc.location).read_bytes().startswith(b"%PDF-")


@pytest.mark.parametrize(
    "doc", [d for d in DOCS if d.kind == "pdf" and not d.sha256], ids=lambda d: d.doc
)
def test_handbook_pdfs_match_sources(doc):
    source = (CORPORA / doc.snapshot).read_text()
    assert (CORPORA / doc.location).read_bytes() == render(source)


def test_render_is_deterministic():
    text = "# Title\n\nA paragraph with **bold** and `code`.\n\n- one\n- two\n"
    assert render(text) == render(text)
    assert render(text).startswith(b"%PDF-")
