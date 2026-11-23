"""Cross-encoder reranking with sentence-transformers' CrossEncoder (Apache-2.0)."""

import threading
from collections.abc import Sequence

from app.core.config import settings


class CrossEncoderReranker:
    def __init__(self, model_name: str, device: str = "", max_length: int = 512):
        self.id = model_name
        self._device = device or settings.MODELS_DEVICE
        self._max_length = max_length
        self._model = None
        self._lock = threading.Lock()

    @property
    def model(self):
        """Loaded on first use, so building the container stays cheap."""
        with self._lock:
            if self._model is None:
                from sentence_transformers import CrossEncoder

                self._model = CrossEncoder(
                    self.id, device=self._device or None, max_length=self._max_length
                )
            return self._model

    def rerank(self, query: str, texts: Sequence[str]) -> list[float]:
        if not texts:
            return []
        scores = self.model.predict(
            [(query, text) for text in texts], batch_size=16, show_progress_bar=False
        )
        return [float(score) for score in scores]
