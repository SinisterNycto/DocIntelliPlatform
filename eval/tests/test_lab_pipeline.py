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

    summary = run_config(
        LabConfig(name="t"),
        items,
        [corpus("c", "timeouts", "pool", "ssl")],
        load=lambda _corpus: docs,
        embedder=StubEmbedder(),
        cache=EmbeddingCache(tmp_path / "e.sqlite"),
    )

    overall = summary["overall"]
    assert overall["n"] == 1  # the unanswerable question is skipped
    assert overall["recall@5"] == 1.0
    assert overall["mrr"] == 1.0
    assert overall["search_p50"] is not None
    assert summary["corpus:c"]["n"] == 1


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
