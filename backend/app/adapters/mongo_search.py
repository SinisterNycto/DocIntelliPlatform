"""Lexical (BM25) search over chunk text with MongoDB `$search` (mongot), D3.

Hybrid retrieval (RETRIEVAL_MODE=hybrid) fuses these hits with the dense ones.
"""

from pymongo.asynchronous.database import AsyncDatabase

from app.ports import LexicalMatch

# The name changes whenever the definition does: a database that already has an index under the
# old name would otherwise keep it (`_ensure_search_index` only creates missing indexes).
SEARCH_INDEX = "chunks_text_v2"
# `identifier` keeps a token whole and adds its parts: max_keepalive_connections also matches
# "keepalive", httpx.Limits also matches "limits", PoolTimeout also matches "timeout" (eval lab,
# results/lab/step3-hybrid.json). flattenGraph is required after wordDelimiterGraph at index time.
SEARCH_INDEX_DEFINITION = {
    "analyzers": [
        {
            "name": "identifier",
            "tokenizer": {"type": "standard"},
            "tokenFilters": [
                {
                    "type": "wordDelimiterGraph",
                    "delimiterOptions": {
                        "generateWordParts": True,
                        "generateNumberParts": True,
                        "splitOnCaseChange": True,
                        "splitOnNumerics": False,
                        "preserveOriginal": True,
                    },
                },
                {"type": "flattenGraph"},
                {"type": "lowercase"},
            ],
        }
    ],
    "mappings": {
        "dynamic": False,
        "fields": {
            "text": {"type": "string", "analyzer": "identifier"},
            "project_id": {"type": "token"},
        },
    },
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
