"""Cross-encoder reranking with sentence-transformers' CrossEncoder (Apache-2.0)."""

import threading
import time
from collections.abc import Callable, Sequence

from app.core.config import settings


class CrossEncoderReranker:
    def __init__(
        self,
        model_name: str,
        device: str = "",
        max_length: int = 512,
        clock: Callable[[], float] = time.monotonic,
        retry_after_s: float = 60.0,
    ):
        self.id = model_name
        self._clock = clock
        self._retry_after_s = retry_after_s
        self._failure: Exception | None = None  # why the last load failed
        self._retry_at = 0.0
        self._device = device or settings.MODELS_DEVICE
        self._max_length = max_length
        self._model = None
        self._lock = threading.Lock()

    @property
    def model(self):
        """Loaded on first use, so building the container stays cheap."""
        with self._lock:
            if self._model is None:
                # A model that failed to load (files missing, Hub unreachable) is not retried on
                # every request: that would add the failure's latency to each of them.
                if self._failure is not None and self._clock() < self._retry_at:
                    raise self._failure
                from sentence_transformers import CrossEncoder

                try:
                    self._model = CrossEncoder(
                        self.id, device=self._device or None, max_length=self._max_length
                    )
                except Exception as exc:
                    self._failure, self._retry_at = exc, self._clock() + self._retry_after_s
                    raise
                self._failure = None
            return self._model

    def rerank(self, query: str, texts: Sequence[str]) -> list[float]:
        if not texts:
            return []
        scores = self.model.predict(
            [(query, text) for text in texts], batch_size=16, show_progress_bar=False
        )
        return [float(score) for score in scores]
