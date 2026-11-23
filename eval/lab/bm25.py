"""Lucene-style BM25 for the lab, with two analyzers.

`standard` approximates Lucene's standard analyzer (what mongot uses by default): lowercase,
tokens are runs of word characters, joined across a single `.` or `'` between word characters, so
`max_keepalive_connections` and `httpx.Limits` stay whole. `identifier` adds the parts of such
tokens (split on `_`, `.`, `-`, `'` and camelCase) next to the whole token, like a word-delimiter
filter that preserves the original.
"""

import math
import re
from collections import Counter
from typing import Literal

K1 = 1.2
B = 0.75

_WORD = re.compile(r"\w+(?:[.']\w+)*")
_SPLIT = re.compile(r"[_.\-']+")
_CAMEL = re.compile(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])")


def standard_tokens(text: str) -> list[str]:
    return [token.lower() for token in _WORD.findall(text)]


def identifier_tokens(text: str) -> list[str]:
    tokens: list[str] = []
    for word in _WORD.findall(text):
        tokens.append(word.lower())
        parts = [p for piece in _SPLIT.split(word) for p in _CAMEL.split(piece) if p]
        if len(parts) > 1:
            tokens.extend(p.lower() for p in parts)
    return tokens


ANALYZERS = {"standard": standard_tokens, "identifier": identifier_tokens}


class Bm25Index:
    def __init__(self, texts: dict[str, str], analyzer: Literal["standard", "identifier"]):
        self._analyze = ANALYZERS[analyzer]
        self._postings: dict[str, dict[str, int]] = {}
        self._length: dict[str, int] = {}
        for doc_id, text in texts.items():
            tokens = self._analyze(text)
            self._length[doc_id] = len(tokens)
            for term, tf in Counter(tokens).items():
                self._postings.setdefault(term, {})[doc_id] = tf
        self._average = sum(self._length.values()) / max(len(self._length), 1)

    def search(self, query: str, top_k: int) -> list[tuple[str, float]]:
        scores: dict[str, float] = {}
        for term in set(self._analyze(query)):
            holding = self._postings.get(term, {})
            idf = math.log(1 + (len(self._length) - len(holding) + 0.5) / (len(holding) + 0.5))
            for doc_id, tf in holding.items():
                length = self._length[doc_id]
                norm = tf * (K1 + 1) / (tf + K1 * (1 - B + B * length / self._average))
                scores[doc_id] = scores.get(doc_id, 0.0) + idf * norm
        ranked = sorted(scores.items(), key=lambda pair: (-pair[1], pair[0]))
        return ranked[:top_k]
