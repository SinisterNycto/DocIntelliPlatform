"""Pinecone through its SDK directly: vectors and opaque IDs only, never text (D2).

Behaviour of pinecone 10.x is recorded in docs/spikes/2026-11-22-phase-3.md §3.
"""

from collections.abc import Callable, Sequence

import pinecone
from pinecone import Pinecone, ServerlessSpec

from app.ports import Embedder, TransientError, VectorMatch, VectorRecord

# The only metadata Pinecone may hold. Text, titles and URLs stay in MongoDB.
ALLOWED_METADATA = frozenset({"document_id", "version", "ordinal"})
UPSERT_BATCH = 100
DELETE_BATCH = 1000

_TRANSIENT = (
    pinecone.RateLimitError,
    pinecone.ServiceError,
    pinecone.PineconeConnectionError,
    pinecone.PineconeTimeoutError,
)


def index_name_for(prefix: str, embedder: Embedder) -> str:
    return f"{prefix}-{embedder.slug}"


def _call[T](fn: Callable[[], T]) -> T:
    try:
        return fn()
    except _TRANSIENT as exc:
        raise TransientError(str(exc)) from exc
    except pinecone.ApiError as exc:
        if exc.status_code == 429 or exc.status_code >= 500:
            raise TransientError(str(exc)) from exc
        raise


class PineconeIndex:
    def __init__(
        self, api_key: str, index_name: str, dim: int, cloud: str, region: str, client=None
    ):
        self.index_name = index_name
        self.dim = dim
        self._spec = ServerlessSpec(cloud=cloud, region=region)
        self._client = client or Pinecone(api_key=api_key)
        self._handle = None

    def _index(self, create: bool):
        """The index handle, or None if the index doesn't exist and `create` is False."""
        if self._handle is None:
            if not _call(lambda: self._client.has_index(self.index_name)):
                if not create:
                    return None
                try:
                    _call(
                        lambda: self._client.create_index(
                            name=self.index_name,
                            spec=self._spec,
                            dimension=self.dim,
                            metric="cosine",
                        )
                    )
                except pinecone.ConflictError:
                    pass  # another worker created it between our check and our create
            self._handle = self._client.Index(name=self.index_name)
        return self._handle

    def upsert(self, namespace: str, records: Sequence[VectorRecord]) -> None:
        for record in records:
            extra = set(record.metadata) - ALLOWED_METADATA
            if extra:
                keys = sorted(extra)
                raise ValueError(f"metadata keys {keys} not allowed in Pinecone ({record.id})")
        index = self._index(create=True)
        for start in range(0, len(records), UPSERT_BATCH):
            batch = [
                {"id": r.id, "values": list(r.values), "metadata": dict(r.metadata)}
                for r in records[start : start + UPSERT_BATCH]
            ]
            _call(lambda b=batch: index.upsert(vectors=b, namespace=namespace, show_progress=False))

    def query(
        self, namespace: str, vector: list[float], top_k: int, filter: dict | None = None
    ) -> list[VectorMatch]:
        index = self._index(create=False)
        if index is None:
            return []
        response = _call(
            lambda: index.query(
                vector=vector,
                top_k=top_k,
                namespace=namespace,
                filter=filter,
                include_metadata=True,
            )
        )
        return [VectorMatch(m.id, float(m.score), dict(m.metadata or {})) for m in response.matches]

    def delete_ids(self, namespace: str, ids: Sequence[str]) -> None:
        index = self._index(create=False)
        if index is None:
            return
        for start in range(0, len(ids), DELETE_BATCH):
            batch = list(ids[start : start + DELETE_BATCH])
            _call(lambda b=batch: index.delete(ids=b, namespace=namespace))

    def delete_namespace(self, namespace: str) -> None:
        index = self._index(create=False)
        if index is None:
            return
        try:
            _call(lambda: index.delete_namespace(name=namespace))
        except pinecone.NotFoundError:
            pass

    def list_ids(self, namespace: str, prefix: str) -> list[str]:
        index = self._index(create=False)
        if index is None:
            return []
        pages = _call(lambda: list(index.list(prefix=prefix or None, namespace=namespace)))
        return [item.id for page in pages for item in page.vectors]

    def list_namespaces(self) -> list[str]:
        index = self._index(create=False)
        if index is None:
            return []
        pages = _call(lambda: list(index.list_namespaces()))
        return [ns.name for page in pages for ns in page.namespaces]
