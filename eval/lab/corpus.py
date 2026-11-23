"""Corpus documents → ExtractedDoc through the app's own extractors, cached on disk.

URL documents use their snapshot (the stack fetches the same pinned file as text/plain); PDFs run
the product extractor on the real PDF. Delete eval/.cache/extracted/ after changing an extractor.
"""

import hashlib
import json
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from app.ingest.extract import ExtractedDoc, ExtractedPage, extract

from harness.dataset import Corpus
from harness.setup import pdf_path


@dataclass(frozen=True)
class LabDoc:
    doc: str
    uri: str
    extracted: ExtractedDoc


def _to_json(doc: ExtractedDoc) -> str:
    pages = [{"number": p.number, "markdown": p.markdown} for p in doc.pages]
    return json.dumps({"title": doc.title, "pages": pages})


def _from_json(text: str) -> ExtractedDoc:
    data = json.loads(text)
    pages = [ExtractedPage(p["number"], p["markdown"]) for p in data["pages"]]
    return ExtractedDoc(title=data["title"], pages=pages)


def load_docs(
    corpus: Corpus,
    cache_dir: Path,
    corpora_dir: Path,
    extract_fn: Callable[[bytes, str, str], ExtractedDoc] = extract,
) -> list[LabDoc]:
    cache = cache_dir / "extracted"
    cache.mkdir(parents=True, exist_ok=True)
    docs = []
    for d in corpus.docs:
        if d.kind == "url":
            raw, content_type, uri = (
                (corpora_dir / d.snapshot).read_bytes(),
                "text/plain",
                d.location,
            )
        else:
            raw = pdf_path(d, cache_dir, corpora_dir).read_bytes()
            content_type, uri = "application/pdf", d.filename or d.location
        key = hashlib.sha256(raw + content_type.encode()).hexdigest()
        cached = cache / f"{key}.json"
        if cached.exists():
            extracted = _from_json(cached.read_text())
        else:
            extracted = extract_fn(raw, content_type, uri)
            cached.write_text(_to_json(extracted))
        docs.append(LabDoc(doc=d.doc, uri=uri, extracted=extracted))
    return docs
