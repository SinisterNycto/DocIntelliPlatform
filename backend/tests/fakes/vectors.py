from collections.abc import Sequence

import numpy as np

from app.ports import TransientError, VectorMatch, VectorRecord


class InMemoryVectorIndex:
    """VectorIndex over dicts, with numpy cosine similarity."""

    def __init__(self, fail_next_upserts: int = 0):
        self.namespaces: dict[str, dict[str, VectorRecord]] = {}
        self.fail_next_upserts = fail_next_upserts

    def upsert(self, namespace: str, records: Sequence[VectorRecord]) -> None:
        if self.fail_next_upserts > 0:
            self.fail_next_upserts -= 1
            raise TransientError("simulated rate limit")
        store = self.namespaces.setdefault(namespace, {})
        for record in records:
            store[record.id] = record

    def query(
        self, namespace: str, vector: list[float], top_k: int, filter: dict | None = None
    ) -> list[VectorMatch]:
        records = list(self.namespaces.get(namespace, {}).values())
        if not records:
            return []
        matrix = np.array([r.values for r in records], dtype=float)
        query = np.array(vector, dtype=float)
        norms = np.linalg.norm(matrix, axis=1) * (np.linalg.norm(query) or 1.0)
        scores = matrix @ query / np.where(norms == 0, 1.0, norms)
        order = np.argsort(-scores)[:top_k]
        return [
            VectorMatch(records[i].id, float(scores[i]), dict(records[i].metadata)) for i in order
        ]

    def delete_ids(self, namespace: str, ids: Sequence[str]) -> None:
        store = self.namespaces.get(namespace, {})
        for record_id in ids:
            store.pop(record_id, None)

    def delete_namespace(self, namespace: str) -> None:
        self.namespaces.pop(namespace, None)

    def list_ids(self, namespace: str, prefix: str) -> list[str]:
        return sorted(i for i in self.namespaces.get(namespace, {}) if i.startswith(prefix))

    def list_namespaces(self) -> list[str]:
        return [name for name, store in self.namespaces.items() if store]
