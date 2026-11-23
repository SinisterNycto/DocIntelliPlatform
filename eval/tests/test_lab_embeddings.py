from lab.embeddings import EmbeddingCache
from tests.lab_stubs import StubEmbedder


def test_embedding_cache_hits(tmp_path):
    cache = EmbeddingCache(tmp_path / "emb.sqlite")
    embedder = StubEmbedder()

    first = cache.embed_documents(embedder, ["a", "b"])
    second = cache.embed_documents(embedder, ["b", "c"])

    assert embedder.embedded == ["a", "b", "c"]  # "b" came from the cache
    assert second[0] == first[1]
    assert second[1] == embedder.embed_documents(["c"])[0]


def test_embedding_cache_is_per_embedder(tmp_path):
    cache = EmbeddingCache(tmp_path / "emb.sqlite")
    one, other = StubEmbedder(), StubEmbedder()
    other.id = "stub/other"

    cache.embed_documents(one, ["a"])
    cache.embed_documents(other, ["a"])

    assert other.embedded == ["a"]
