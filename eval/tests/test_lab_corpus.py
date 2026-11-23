import json
from pathlib import Path

from app.ingest.extract import ExtractedDoc, ExtractedPage

from harness.dataset import Corpus, CorpusDoc
from lab.corpus import load_docs


def _corpus_on_disk(tmp_path: Path) -> tuple[Corpus, Path, Path]:
    corpora = tmp_path / "corpora"
    (corpora / "c").mkdir(parents=True)
    (corpora / "c" / "a.md").write_text("# Title\n\nbody")
    (corpora / "c" / "b.pdf").write_bytes(b"%PDF-1.4 fake")
    corpus = Corpus(
        name="c",
        docs=[
            CorpusDoc(doc="a", kind="url", location="http://x/a.md", snapshot="c/a.md"),
            CorpusDoc(doc="b", kind="pdf", location="c/b.pdf", filename="b.pdf", snapshot="c/a.md"),
        ],
    )
    return corpus, corpora, tmp_path / "cache"


def test_load_docs_caches_extraction(tmp_path):
    corpus, corpora, cache = _corpus_on_disk(tmp_path)
    calls: list[tuple[str, str]] = []

    def fake_extract(raw: bytes, content_type: str, uri: str) -> ExtractedDoc:
        calls.append((content_type, uri))
        return ExtractedDoc(title="t", pages=[ExtractedPage(1, raw.decode("latin-1"))])

    first = load_docs(corpus, cache, corpora, extract_fn=fake_extract)
    second = load_docs(corpus, cache, corpora, extract_fn=fake_extract)

    assert first == second
    assert len(calls) == 2  # once per document, not per load
    assert ("application/pdf", "b.pdf") in calls
    assert ("text/plain", "http://x/a.md") in calls
    assert [d.doc for d in first] == ["a", "b"]
    assert first[1].extracted.pages[0].number == 1
    assert json.loads(next((cache / "extracted").glob("*.json")).read_text())["pages"]
