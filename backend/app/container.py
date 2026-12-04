"""Builds the adapters behind the ports from settings. The single seam tests replace."""

from collections.abc import Callable
from dataclasses import dataclass
from functools import cache

from pymongo.asynchronous.database import AsyncDatabase

from app.adapters.clerk import ClerkDirectory
from app.adapters.embedder import HuggingFaceEmbedder
from app.adapters.fetcher import HttpFetcher
from app.adapters.llm import build_llm
from app.adapters.mongo_search import MongoSearchIndex
from app.adapters.pinecone_index import PineconeIndex, index_name_for
from app.adapters.reranker import CrossEncoderReranker
from app.adapters.throttle import RedisHostThrottle
from app.core.config import settings
from app.ports import (
    Embedder,
    Fetcher,
    HostThrottle,
    LexicalIndex,
    LLMProvider,
    MembershipDirectory,
    Reranker,
    VectorIndex,
)


@dataclass
class Services:
    embedder: Embedder
    vectors: VectorIndex
    llm: LLMProvider
    fetcher: Fetcher
    # Lexical search needs the request's database handle, so it is built per call.
    lexical: Callable[[AsyncDatabase], LexicalIndex] = MongoSearchIndex
    reranker: Reranker | None = None
    # Paces page fetches per host; only the worker uses it (the API never fetches pages).
    throttle: HostThrottle | None = None
    # Live organization-membership check (Clerk); `None` only in tests that don't need it.
    directory: MembershipDirectory | None = None


def _build_embedder() -> Embedder:
    return HuggingFaceEmbedder(settings.EMBEDDER_MODEL)


def _build_vectors(embedder: Embedder) -> VectorIndex:
    if not settings.PINECONE_API_KEY:
        raise RuntimeError("PINECONE_API_KEY is not set")
    return PineconeIndex(
        api_key=settings.PINECONE_API_KEY,
        index_name=index_name_for(settings.PINECONE_INDEX_PREFIX, embedder),
        dim=embedder.dim,
        cloud=settings.PINECONE_CLOUD,
        region=settings.PINECONE_REGION,
    )


def _build_llm() -> LLMProvider:
    return build_llm(settings)


def _build_fetcher() -> Fetcher:
    return HttpFetcher(
        max_bytes=settings.FETCH_MAX_MB * 1024 * 1024, timeout_s=settings.FETCH_TIMEOUT_S
    )


def _build_reranker() -> Reranker | None:
    return CrossEncoderReranker(settings.RERANKER_MODEL) if settings.RERANKER_MODEL else None


@cache
def get_services() -> Services:
    """One set of adapters per process, built on first use (FastAPI dependency and worker)."""
    embedder = _build_embedder()
    return Services(
        embedder=embedder,
        vectors=_build_vectors(embedder),
        llm=_build_llm(),
        fetcher=_build_fetcher(),
        reranker=_build_reranker(),
        throttle=RedisHostThrottle(settings.REDIS_URL),
        directory=ClerkDirectory(settings.CLERK_SECRET_KEY),
    )


def warm_up(services: Services) -> None:
    """Load the in-process models now (a first call loads them) rather than on the first request."""
    services.embedder.embed_query("warm up")
    if services.reranker is not None:
        services.reranker.rerank("warm up", ["warm up"])
