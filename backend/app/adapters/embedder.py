"""Embedding models, through LangChain's Hugging Face integration (D6)."""

import threading
from dataclasses import dataclass

from app.core.config import settings


@dataclass(frozen=True)
class EmbedderSpec:
    slug: str  # used in the Pinecone index name
    dim: int
    max_tokens: int


EMBEDDERS: dict[str, EmbedderSpec] = {
    "sentence-transformers/all-MiniLM-L6-v2": EmbedderSpec("minilm-l6", 384, 256),
}


class HuggingFaceEmbedder:
    def __init__(self, model_name: str):
        if model_name not in EMBEDDERS:
            raise ValueError(f"unknown embedder {model_name!r}; known: {', '.join(EMBEDDERS)}")
        self.id = model_name
        spec = EMBEDDERS[model_name]
        self.slug, self.dim, self.max_tokens = spec.slug, spec.dim, spec.max_tokens
        self._model = None
        self._tokenizer = None
        self._lock = threading.Lock()

    @property
    def model(self):
        """Loaded on first use, so importing the app and building the container stay cheap."""
        with self._lock:
            if self._model is None:
                from langchain_huggingface import HuggingFaceEmbeddings

                self._model = HuggingFaceEmbeddings(
                    model_name=self.id,
                    model_kwargs={"device": settings.MODELS_DEVICE}
                    if settings.MODELS_DEVICE
                    else {},
                    encode_kwargs={"normalize_embeddings": True, "batch_size": 32},
                )
            return self._model

    @property
    def tokenizer(self):
        with self._lock:
            if self._tokenizer is None:
                from transformers import AutoTokenizer

                self._tokenizer = AutoTokenizer.from_pretrained(self.id)
            return self._tokenizer

    def count_tokens(self, text: str) -> int:
        return len(self.tokenizer.encode(text, add_special_tokens=False))

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return self.model.embed_documents(texts)

    def embed_query(self, text: str) -> list[float]:
        return self.model.embed_query(text)
