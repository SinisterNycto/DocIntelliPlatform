import hashlib
import math
import re

_TOKEN = re.compile(r"[a-z0-9]+")


class HashEmbedder:
    """Deterministic bag-of-words embedder: texts that share words score higher."""

    id = "fake/hash"
    slug = "hash"
    max_tokens = 512

    def __init__(self, dim: int = 16):
        self.dim = dim
        self.embedded: list[str] = []  # every text passed to embed_documents, for assertions
        self.queries: list[str] = []  # every text passed to embed_query

    def _embed(self, text: str) -> list[float]:
        vector = [0.0] * self.dim
        for token in _TOKEN.findall(text.lower()):
            stem = token.rstrip("s")[:6]  # crude stemming so "retry"/"retries" overlap
            bucket = int.from_bytes(hashlib.sha256(stem.encode()).digest()[:4], "big") % self.dim
            vector[bucket] += 1.0
        norm = math.sqrt(sum(x * x for x in vector))
        if norm == 0:
            vector[0], norm = 1.0, 1.0
        return [x / norm for x in vector]

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        self.embedded.extend(texts)
        return [self._embed(text) for text in texts]

    def embed_query(self, text: str) -> list[float]:
        self.queries.append(text)
        return self._embed(text)

    def count_tokens(self, text: str) -> int:
        return len(_TOKEN.findall(text.lower()))
