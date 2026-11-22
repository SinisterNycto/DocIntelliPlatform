"""Embedding models, through LangChain's Hugging Face integration (D6)."""

import threading

# model name → (slug used in the Pinecone index name, vector dimension)
EMBEDDERS: dict[str, tuple[str, int]] = {
    "sentence-transformers/all-MiniLM-L6-v2": ("minilm-l6", 384),
}


class HuggingFaceEmbedder:
    def __init__(self, model_name: str):
        if model_name not in EMBEDDERS:
            raise ValueError(f"unknown embedder {model_name!r}; known: {', '.join(EMBEDDERS)}")
        self.id = model_name
        self.slug, self.dim = EMBEDDERS[model_name]
        self._model = None
        self._lock = threading.Lock()

    @property
    def model(self):
        """Loaded on first use, so importing the app and building the container stay cheap."""
        with self._lock:
            if self._model is None:
                from langchain_huggingface import HuggingFaceEmbeddings

                self._model = HuggingFaceEmbeddings(
                    model_name=self.id,
                    encode_kwargs={"normalize_embeddings": True, "batch_size": 32},
                )
            return self._model

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return self.model.embed_documents(texts)

    def embed_query(self, text: str) -> list[float]:
        return self.model.embed_query(text)
