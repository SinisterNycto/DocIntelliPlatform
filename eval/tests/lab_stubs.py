"""Small stand-ins shared by the lab tests."""

import hashlib
import math
import re

from app.ingest.extract import ExtractedDoc, ExtractedPage

from harness.dataset import Corpus, CorpusDoc, Evidence, Item
from lab.corpus import LabDoc

_TOKEN = re.compile(r"[a-z0-9_]+")


class StubEmbedder:
    """Bag-of-words hash embedder that counts the texts it embeds."""

    id = "stub/hash"
    slug = "hash"
    dim = 32
    max_tokens = 512

    def __init__(self):
        self.embedded: list[str] = []

    def _vector(self, text: str) -> list[float]:
        vector = [0.0] * self.dim
        for token in _TOKEN.findall(text.lower()):
            vector[int.from_bytes(hashlib.sha256(token.encode()).digest()[:4], "big") % 32] += 1
        norm = math.sqrt(sum(x * x for x in vector)) or 1.0
        return [x / norm for x in vector]

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        self.embedded.extend(texts)
        return [self._vector(t) for t in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._vector(text)

    def count_tokens(self, text: str) -> int:
        return len(_TOKEN.findall(text.lower()))


def md_doc(doc: str, text: str) -> LabDoc:
    return LabDoc(
        doc=doc, uri=f"http://x/{doc}.md", extracted=ExtractedDoc(None, [ExtractedPage(None, text)])
    )


def corpus(name: str, *docs: str) -> Corpus:
    return Corpus(
        name=name,
        docs=[
            CorpusDoc(doc=d, kind="url", location=f"http://x/{d}.md", snapshot=f"{name}/{d}.md")
            for d in docs
        ],
    )


def item(item_id: str, corpus_name: str, question: str, doc: str | None, quote: str | None) -> Item:
    if doc is None:
        return Item(
            id=item_id,
            corpus=corpus_name,
            type="unanswerable",
            turns=[question],
            standalone=question,
            answer=None,
            evidence=[],
        )
    return Item(
        id=item_id,
        corpus=corpus_name,
        type="single_hop",
        turns=[question],
        standalone=question,
        answer="a",
        evidence=[Evidence(doc=doc, quote=quote)],
    )
