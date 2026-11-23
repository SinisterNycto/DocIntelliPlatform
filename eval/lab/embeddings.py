"""On-disk embedding cache (SQLite): a repeated chunk text costs nothing across configs."""

import hashlib
import sqlite3
from pathlib import Path

import numpy as np
from app.ports import Embedder


class EmbeddingCache:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(path)
        self._db.execute(
            "CREATE TABLE IF NOT EXISTS emb (embedder TEXT, h TEXT, vec BLOB, "
            "PRIMARY KEY (embedder, h))"
        )

    def embed_documents(self, embedder: Embedder, texts: list[str]) -> list[list[float]]:
        keys = [hashlib.sha256(t.encode()).hexdigest() for t in texts]
        found: dict[str, list[float]] = {}
        for key in set(keys):
            row = self._db.execute(
                "SELECT vec FROM emb WHERE embedder = ? AND h = ?", (embedder.id, key)
            ).fetchone()
            if row:
                found[key] = np.frombuffer(row[0], dtype=np.float32).astype(float).tolist()
        missing = [
            (k, t) for k, t in dict.fromkeys(zip(keys, texts, strict=True)) if k not in found
        ]
        if missing:
            vectors = embedder.embed_documents([t for _, t in missing])
            for (key, _), vector in zip(missing, vectors, strict=True):
                found[key] = vector
                blob = np.asarray(vector, dtype=np.float32).tobytes()
                self._db.execute(
                    "INSERT OR REPLACE INTO emb VALUES (?, ?, ?)", (embedder.id, key, blob)
                )
            self._db.commit()
        return [found[k] for k in keys]
