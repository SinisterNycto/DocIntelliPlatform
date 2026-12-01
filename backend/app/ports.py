"""Interfaces to every external service (architecture.md §7).

Real implementations live in `app/adapters/`, in-memory fakes in `tests/fakes/`. Ports are
synchronous (the worker is sync; the API calls them through `asyncio.to_thread`) except
`LLMProvider` and `LexicalIndex`, which only the async API uses.
"""

from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass, field
from typing import Literal, Protocol


class TransientError(Exception):
    """A failure worth retrying: rate limits, 5xx responses, dropped connections."""


@dataclass(frozen=True)
class VectorRecord:
    id: str
    values: list[float]
    metadata: dict[str, str | int] = field(default_factory=dict)


@dataclass(frozen=True)
class VectorMatch:
    id: str
    score: float
    metadata: dict = field(default_factory=dict)


class VectorIndex(Protocol):
    def upsert(self, namespace: str, records: Sequence[VectorRecord]) -> None: ...

    def query(
        self, namespace: str, vector: list[float], top_k: int, filter: dict | None = None
    ) -> list[VectorMatch]:
        """Best match first. A missing namespace returns []."""
        ...

    def delete_ids(self, namespace: str, ids: Sequence[str]) -> None: ...

    def delete_namespace(self, namespace: str) -> None:
        """A namespace that doesn't exist is not an error."""
        ...

    def list_ids(self, namespace: str, prefix: str) -> list[str]: ...

    def list_namespaces(self) -> list[str]: ...


class Embedder(Protocol):
    id: str
    slug: str
    dim: int
    max_tokens: int  # the model's sequence limit: longer inputs are silently truncated

    def count_tokens(self, text: str) -> int:
        """Length in the model's own tokens, without special tokens."""
        ...

    def embed_documents(self, texts: list[str]) -> list[list[float]]: ...

    def embed_query(self, text: str) -> list[float]: ...


class Reranker(Protocol):
    id: str

    def rerank(self, query: str, texts: Sequence[str]) -> list[float]:
        """One relevance score per text, in input order; higher is better."""
        ...


@dataclass(frozen=True)
class ChatMessage:
    role: Literal["system", "user", "assistant"]
    content: str


class LLMProvider(Protocol):
    model: str

    async def complete(
        self, messages: list[ChatMessage], max_tokens: int = 2048, temperature: float = 0.2
    ) -> str: ...

    def stream(
        self,
        messages: list[ChatMessage],
        max_tokens: int = 2048,
        temperature: float = 0.2,
        usage: dict | None = None,
    ) -> AsyncIterator[str]:
        """Text pieces as they arrive. A `usage` dict passed in gets `in` and `out` (token
        counts) when the provider reports them, and stays empty otherwise."""
        ...


@dataclass(frozen=True)
class FetchResult:
    url: str  # final URL, after redirects
    content: bytes
    content_type: str  # MIME type, lowercased, without parameters


class FetchError(Exception):
    """A fetch that won't succeed on retry (4xx, too large, too many redirects)."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


class Fetcher(Protocol):
    def fetch(self, url: str, max_bytes: int | None = None) -> FetchResult:
        """`max_bytes` replaces the instance's byte cap for this call (`None` keeps it)."""
        ...


class HostThrottle(Protocol):
    def wait(self, host: str, interval_s: float) -> None:
        """Block until this caller may fetch from `host`, so that all callers together make at
        most one request per `interval_s` to it. Raises `TransientError` after waiting too long."""
        ...


@dataclass(frozen=True)
class LexicalMatch:
    chunk_id: str
    score: float


class LexicalIndex(Protocol):
    async def search(self, project_id: str, query: str, top_k: int) -> list[LexicalMatch]: ...


class DirectoryUnavailable(Exception):
    """The membership directory can't be asked and has no fresh answer. Callers must deny."""


class MembershipDirectory(Protocol):
    async def is_member(self, user_id: str, org_id: str) -> bool:
        """Whether `user_id` is currently a member of organization `org_id`.
        Raises `DirectoryUnavailable` when that can't be established (never guesses)."""
        ...
