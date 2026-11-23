"""Builds the adapters behind the ports from settings. The single seam tests replace."""

from collections.abc import Callable
from dataclasses import dataclass
from functools import cache

from pymongo.asynchronous.database import AsyncDatabase

from app.adapters.embedder import HuggingFaceEmbedder
from app.adapters.fetcher import HttpFetcher
from app.adapters.llm import build_llm
from app.adapters.mongo_search import MongoSearchIndex
from app.adapters.pinecone_index import PineconeIndex, index_name_for
from app.core.config import settings
from app.ports import Embedder, Fetcher, LexicalIndex, LLMProvider, VectorIndex


@dataclass
class Services:
    embedder: Embedder
    vectors: VectorIndex
    llm: LLMProvider
    fetcher: Fetcher
    # Lexical search needs the request's database handle, so it is built per call.
    lexical: Callable[[AsyncDatabase], LexicalIndex] = MongoSearchIndex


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


@cache
def get_services() -> Services:
    """One set of adapters per process, built on first use (FastAPI dependency and worker)."""
    embedder = _build_embedder()
    return Services(
        embedder=embedder,
        vectors=_build_vectors(embedder),
        llm=_build_llm(),
        fetcher=_build_fetcher(),
    )
