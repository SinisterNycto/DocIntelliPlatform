"""One frozen model holding every knob a sweep varies. Defaults are the phase 3 behaviour."""

from typing import Literal

from pydantic import BaseModel, ConfigDict

MINILM = "sentence-transformers/all-MiniLM-L6-v2"


class LabConfig(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str
    chunking: Literal["legacy", "structured"] = "legacy"
    embedder: str = MINILM
    chunk_tokens: int = 256  # structured chunking only; capped by the embedder's limit
    overlap_tokens: int = 0
    embed_headings: bool = True
    dense: bool = True  # False: lexical only (a diagnostic row, needs `lexical`)
    lexical: Literal["off", "standard", "identifier"] = "off"
    candidates: int = 40  # taken from each side before fusion (hybrid only)
    reranker: str = ""  # cross-encoder model name; empty = off
    rerank_candidates: int = 30
    context_chunks: int = 5  # chunks put in the prompt
    neighbour_radius: int = 0  # chunks added on each side of each of them
