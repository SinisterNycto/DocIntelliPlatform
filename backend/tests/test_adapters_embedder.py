import math
from pathlib import Path

import pytest

from app.adapters.embedder import EMBEDDERS, EmbedderSpec, HuggingFaceEmbedder

MINILM = "sentence-transformers/all-MiniLM-L6-v2"
QUERY_INSTRUCTION = "Represent this sentence for searching relevant passages: "
_CACHED = (
    Path.home() / ".cache/huggingface/hub/models--sentence-transformers--all-MiniLM-L6-v2"
).is_dir()


def test_registry_knows_minilm():
    embedder = HuggingFaceEmbedder(MINILM)

    assert (embedder.id, embedder.slug, embedder.dim) == (MINILM, "minilm-l6", 384)
    assert embedder.max_tokens == 256
    assert EMBEDDERS[MINILM] == EmbedderSpec("minilm-l6", 384, 256)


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


@pytest.mark.skipif(not _CACHED, reason="MiniLM is not in the local Hugging Face cache (offline)")
def test_count_tokens_uses_the_models_tokenizer():
    embedder = HuggingFaceEmbedder(MINILM)

    assert embedder.count_tokens("") == 0
    assert embedder.count_tokens("hello world") == 2
    assert embedder.count_tokens("max_keepalive_connections") > 3  # word pieces, not words


def test_registry_lists_the_candidates():
    assert EMBEDDERS == {
        MINILM: EmbedderSpec("minilm-l6", 384, 256),
        "BAAI/bge-small-en-v1.5": EmbedderSpec(
            "bge-small", 384, 512, query_prefix=QUERY_INSTRUCTION
        ),
        "Snowflake/snowflake-arctic-embed-s": EmbedderSpec(
            "arctic-s", 384, 512, query_prefix=QUERY_INSTRUCTION
        ),
    }


def test_nomic_is_not_registered_because_it_needs_remote_code():
    assert not any("nomic" in name for name in EMBEDDERS)


class _RecordingModel:
    def __init__(self):
        self.documents: list[str] = []
        self.queries: list[str] = []

    def embed_documents(self, texts):
        self.documents.extend(texts)
        return [[0.0] for _ in texts]

    def embed_query(self, text):
        self.queries.append(text)
        return [0.0]


def test_query_prefix_applies_to_queries_only():
    embedder = HuggingFaceEmbedder("BAAI/bge-small-en-v1.5")
    embedder._model = _RecordingModel()

    embedder.embed_query("how do retries work")
    embedder.embed_documents(["Retries are configured on the transport."])

    assert embedder._model.queries == [f"{QUERY_INSTRUCTION}how do retries work"]
    assert embedder._model.documents == ["Retries are configured on the transport."]


def test_embedders_without_prefixes_pass_text_through():
    embedder = HuggingFaceEmbedder(MINILM)
    embedder._model = _RecordingModel()

    embedder.embed_query("q")
    embedder.embed_documents(["d"])

    assert (embedder._model.queries, embedder._model.documents) == (["q"], ["d"])
