import math
import re
from collections import Counter

from app.ports import LexicalMatch

_TOKEN = re.compile(r"[a-z0-9_]+")


class InMemoryBM25:
    """LexicalIndex over a test database's `chunks` collection: word-overlap BM25."""

    def __init__(self, db):
        self.db = db

    async def search(self, project_id: str, query: str, top_k: int) -> list[LexicalMatch]:
        rows = [row async for row in self.db.chunks.find({"project_id": project_id})]
        docs = {row["_id"]: Counter(_TOKEN.findall(row["text"].lower())) for row in rows}
        terms = set(_TOKEN.findall(query.lower()))
        if not docs or not terms:
            return []
        average = sum(sum(c.values()) for c in docs.values()) / len(docs)
        scores: dict[str, float] = {}
        for term in terms:
            holding = [d for d, c in docs.items() if term in c]
            idf = math.log(1 + (len(docs) - len(holding) + 0.5) / (len(holding) + 0.5))
            for doc_id in holding:
                tf, length = docs[doc_id][term], sum(docs[doc_id].values())
                norm = tf * 2.2 / (tf + 1.2 * (0.25 + 0.75 * length / average))
                scores[doc_id] = scores.get(doc_id, 0.0) + idf * norm
        ranked = sorted(scores.items(), key=lambda item: -item[1])[:top_k]
        return [LexicalMatch(doc_id, score) for doc_id, score in ranked]
