import math
from pathlib import Path

import pytest

from app.adapters.embedder import EMBEDDERS, HuggingFaceEmbedder

MINILM = "sentence-transformers/all-MiniLM-L6-v2"
_CACHED = (
    Path.home() / ".cache/huggingface/hub/models--sentence-transformers--all-MiniLM-L6-v2"
).is_dir()


def test_registry_knows_minilm():
    embedder = HuggingFaceEmbedder(MINILM)

    assert (embedder.id, embedder.slug, embedder.dim) == (MINILM, "minilm-l6", 384)
    assert EMBEDDERS[MINILM] == ("minilm-l6", 384)


def test_unknown_embedder_rejected():
    with pytest.raises(ValueError, match="unknown embedder"):
        HuggingFaceEmbedder("someone/unknown-model")


@pytest.mark.skipif(not _CACHED, reason="MiniLM is not in the local Hugging Face cache (offline)")
def test_embedder_shapes():
    embedder = HuggingFaceEmbedder(MINILM)

    vectors = embedder.embed_documents(["one", "two", "three"])
    query = embedder.embed_query("one")

    assert [len(v) for v in vectors] == [384, 384, 384]
    assert math.isclose(sum(x * x for x in query), 1.0, rel_tol=1e-4)
