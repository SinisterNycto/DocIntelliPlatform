"""Builds the adapters behind the ports from settings. The single seam tests replace."""

from dataclasses import dataclass
from functools import cache

from app.ports import Embedder, Fetcher, LLMProvider, VectorIndex


@dataclass
class Services:
    embedder: Embedder
    vectors: VectorIndex
    llm: LLMProvider
    fetcher: Fetcher


def _build_embedder() -> Embedder:
    raise NotImplementedError("embedder adapter arrives in task 3")


def _build_vectors(embedder: Embedder) -> VectorIndex:
    raise NotImplementedError("pinecone adapter arrives in task 3")


def _build_llm() -> LLMProvider:
    raise NotImplementedError("llm providers arrive in task 4")


def _build_fetcher() -> Fetcher:
    raise NotImplementedError("fetcher arrives in task 5")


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
