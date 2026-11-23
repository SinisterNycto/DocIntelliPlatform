from harness.dataset import load_manifest  # noqa: F401  (import check: shared harness is reachable)
from lab.config import LabConfig
from lab.embeddings import EmbeddingCache
from lab.pipeline import LabIndex, run_config
from tests.lab_stubs import StubEmbedder, corpus, item, md_doc

TIMEOUT = "The default behavior is to raise a TimeoutException after five seconds of inactivity."


def test_run_config_records_match_harness_shape(tmp_path):
    docs = [
        md_doc("timeouts", TIMEOUT),
        md_doc("pool", "Connection pool limits control keepalive connections and pool size."),
        md_doc("ssl", "Certificates are verified with the certifi bundle unless disabled."),
    ]
    items = [
        item(
            "q1", "c", "What exception is raised after inactivity by default?", "timeouts", TIMEOUT
        ),
        item("u1", "c", "How do I bake sourdough bread?", None, None),
    ]

    result = run_config(
        LabConfig(name="t"),
        items,
        [corpus("c", "timeouts", "pool", "ssl")],
        load=lambda _corpus: docs,
        embedder=StubEmbedder(),
        cache=EmbeddingCache(tmp_path / "e.sqlite"),
    )

    summary = result.summary
    overall = summary["overall"]
    assert overall["n"] == 1  # the unanswerable question is skipped
    assert overall["recall@5"] == 1.0
    assert overall["mrr"] == 1.0
    assert overall["search_p50"] is not None
    assert summary["corpus:c"]["n"] == 1
    assert result.extra["embed_query_p95_ms"] >= 0
    assert result.extra["context_recall"] == 1.0
    assert result.extra["context_tokens"] > 0


def test_structured_chunking_embeds_the_heading_path(tmp_path):
    docs = [md_doc("a", "# Guide\n\n## Timeouts\n\nFive seconds by default.")]
    embedder = StubEmbedder()
    cache = EmbeddingCache(tmp_path / "e.sqlite")

    index = LabIndex.build(LabConfig(name="s", chunking="structured"), docs, embedder, cache)

    assert [c.text for c in index.chunks] == ["Five seconds by default."]
    assert embedder.embedded == ["Guide > Timeouts\n\nFive seconds by default."]
    plain = StubEmbedder()
    LabIndex.build(
        LabConfig(name="s", chunking="structured", embed_headings=False),
        docs,
        plain,
        EmbeddingCache(tmp_path / "f.sqlite"),
    )
    assert plain.embedded == ["Five seconds by default."]


class _ConstantEmbedder(StubEmbedder):
    """Every text gets the same vector: dense ranking is a tie, so lexical search decides."""

    def _vector(self, text: str) -> list[float]:
        return [1.0] + [0.0] * (self.dim - 1)


def test_hybrid_lets_the_lexical_side_decide(tmp_path):
    docs = [
        md_doc("d0", "alpha"),
        md_doc("d1", "beta"),
        md_doc("d2", "max_keepalive_connections limits idle sockets"),
    ]
    cache = EmbeddingCache(tmp_path / "e.sqlite")
    query = "max_keepalive_connections"

    dense = LabIndex.build(LabConfig(name="d"), docs, _ConstantEmbedder(), cache)
    hybrid = LabIndex.build(
        LabConfig(name="h", lexical="standard"), docs, _ConstantEmbedder(), cache
    )

    assert dense.search(query, 1)[0].document == "d0"  # a tie: first chunk wins
    assert hybrid.search(query, 1)[0].document == "d2"
    assert hybrid.search("???", 1)[0].document == "d0"  # nothing to match: dense order stands


def test_lexical_only_ignores_the_dense_side(tmp_path):
    docs = [md_doc("d0", "alpha"), md_doc("d1", "max_keepalive_connections limits idle sockets")]
    config = LabConfig(name="l", lexical="standard", dense=False)

    index = LabIndex.build(config, docs, _ConstantEmbedder(), EmbeddingCache(tmp_path / "e.sqlite"))

    assert [h.document for h in index.search("max_keepalive_connections", 5)] == ["d1"]


class _KeywordReranker:
    id = "fake/keyword"

    def __init__(self):
        self.seen: list[list[str]] = []

    def rerank(self, query, texts):
        self.seen.append(list(texts))
        return [1.0 if "needle" in t else 0.0 for t in texts]


def test_rerank_reorders_within_the_candidate_window(tmp_path):
    docs = [md_doc(f"d{n}", f"filler {n}" + (" needle" if n == 3 else "")) for n in range(6)]
    reranker = _KeywordReranker()
    config = LabConfig(name="r", reranker="fake/keyword", rerank_candidates=4)

    index = LabIndex.build(
        config, docs, _ConstantEmbedder(), EmbeddingCache(tmp_path / "e.sqlite"), reranker
    )
    hits = index.search("q", 2)

    assert [h.document for h in hits][0] == "d3"  # inside the window of 4, moved to the front
    assert len(reranker.seen[0]) == 4
    assert index.last_rerank_ms is not None and index.last_rerank_ms >= 0
    assert hits[0].score == 1.0


def test_rerank_never_promotes_a_chunk_outside_the_window(tmp_path):
    docs = [md_doc(f"d{n}", f"filler {n}" + (" needle" if n == 5 else "")) for n in range(6)]
    config = LabConfig(name="r", reranker="fake/keyword", rerank_candidates=3)

    index = LabIndex.build(
        config,
        docs,
        _ConstantEmbedder(),
        EmbeddingCache(tmp_path / "e.sqlite"),
        _KeywordReranker(),
    )

    assert "d5" not in [h.document for h in index.search("q", 3)]


def test_context_widens_hits_with_neighbours_and_merges_windows(tmp_path):
    doc = md_doc("a", "# A\n\none\n\n# B\n\ntwo\n\n# C\n\nthree\n\n# D\n\nfour\n\n# E\n\nfive")
    cache = EmbeddingCache(tmp_path / "e.sqlite")

    def context(radius: int, chunks: int, query: str) -> list[str]:
        config = LabConfig(
            name="c",
            chunking="structured",
            lexical="standard",
            dense=False,
            context_chunks=chunks,
            neighbour_radius=radius,
        )
        return LabIndex.build(config, [doc], _ConstantEmbedder(), cache).context(query)

    assert context(0, 1, "two") == ["two"]
    assert context(1, 1, "two") == ["one\n\ntwo\n\nthree"]
    assert context(1, 2, "two four") == ["one\n\ntwo\n\nthree\n\nfour\n\nfive"]  # windows touch
    assert context(1, 2, "one five") == ["one\n\ntwo", "four\n\nfive"]  # apart: two passages
