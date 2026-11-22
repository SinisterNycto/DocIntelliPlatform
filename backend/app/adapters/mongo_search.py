"""Lexical (BM25) search over chunk text with MongoDB `$search` (mongot), D3.

Not wired into retrieval yet: phase 4 measures hybrid retrieval before adopting it.
"""

from pymongo.asynchronous.database import AsyncDatabase

from app.ports import LexicalMatch

SEARCH_INDEX = "chunks_text"
SEARCH_INDEX_DEFINITION = {
    "mappings": {
        "dynamic": False,
        "fields": {"text": {"type": "string"}, "project_id": {"type": "token"}},
    }
}


class MongoSearchIndex:
    def __init__(self, db: AsyncDatabase):
        self.db = db

    async def search(self, project_id: str, query: str, top_k: int) -> list[LexicalMatch]:
        pipeline = [
            {
                "$search": {
                    "index": SEARCH_INDEX,
                    "compound": {
                        "must": [{"text": {"query": query, "path": "text"}}],
                        "filter": [{"equals": {"path": "project_id", "value": project_id}}],
                    },
                }
            },
            {"$limit": top_k},
            {"$project": {"_id": 1, "score": {"$meta": "searchScore"}}},
        ]
        cursor = await self.db.chunks.aggregate(pipeline)
        return [LexicalMatch(doc["_id"], float(doc["score"])) async for doc in cursor]
