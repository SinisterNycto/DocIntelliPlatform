import json

from lab.condense import build_histories, load_histories

RAW = [
    {
        "item_id": "x-multi_turn-01",
        "type": "multi_turn",
        "turns": [
            {"question": "How do I set timeouts?", "answer": "Pass a Timeout."},
            {"question": "And the pool?", "answer": "Use PoolTimeout."},
            {"question": "What is the default?", "answer": "5 seconds."},
        ],
        "error": None,
    },
    {
        "item_id": "x-single_hop-01",
        "type": "single_hop",
        "turns": [{"question": "q", "answer": "a"}],
    },
    {"item_id": "x-multi_turn-02", "type": "multi_turn", "turns": [], "error": "api error"},
]


def test_final_turn_history_is_everything_before_it():
    histories = build_histories(RAW)

    assert list(histories) == ["x-multi_turn-01"]  # single-turn and errored items are skipped
    assert histories["x-multi_turn-01"] == [
        {"role": "user", "content": "How do I set timeouts?"},
        {"role": "assistant", "content": "Pass a Timeout."},
        {"role": "user", "content": "And the pool?"},
        {"role": "assistant", "content": "Use PoolTimeout."},
    ]


def test_load_histories_reads_a_raw_jsonl(tmp_path):
    path = tmp_path / "raw.jsonl"
    path.write_text("\n".join(json.dumps(r) for r in RAW) + "\n")

    assert set(load_histories(path)) == {"x-multi_turn-01"}


class FlakyLLM:
    model = "flaky"

    def __init__(self, failures: int):
        self.failures, self.calls = failures, 0

    async def complete(self, messages, max_tokens=2048, temperature=0.2):
        from app.ports import TransientError

        self.calls += 1
        if self.calls <= self.failures:
            raise TransientError("503 high demand")
        return "How long is the default connection timeout in httpx?"


def _condense_inputs(tmp_path):
    from harness.dataset import Evidence, Item
    from lab.config import LabConfig
    from lab.embeddings import EmbeddingCache
    from tests.lab_stubs import StubEmbedder, corpus, md_doc

    doc = "The default connection timeout in httpx is five seconds."
    item = Item(
        id="c-multi_turn-01",
        corpus="c",
        type="multi_turn",
        turns=["How do I set timeouts?", "And the default?"],
        standalone="What is the default connection timeout in httpx?",
        answer="five seconds",
        evidence=[Evidence(doc="timeouts", quote=doc)],
    )
    histories = {item.id: [{"role": "user", "content": "How do I set timeouts?"}]}
    return dict(
        items=[item],
        corpora=[corpus("c", "timeouts")],
        load=lambda _c: [md_doc("timeouts", doc)],
        embedder=StubEmbedder(),
        cache=EmbeddingCache(tmp_path / "e.sqlite"),
        config=LabConfig(name="k"),
        histories=histories,
        query_cache_path=tmp_path / "queries.json",
        retry_sleep=lambda _s: None,
    )


def test_failed_rewrites_are_retried_and_never_cached_as_the_question(tmp_path):
    from lab.condense import run_condense

    llm = FlakyLLM(failures=2)

    rows = run_condense(llm=llm, **_condense_inputs(tmp_path))

    saved = json.loads((tmp_path / "queries.json").read_text())
    assert set(saved.values()) == {"How long is the default connection timeout in httpx?"}
    assert llm.calls == 4  # two failures, then one success per LLM strategy
    by_name = {r["config"]["name"]: r for r in rows}
    assert by_name["llm"]["extra"]["queries_equal_to_the_question"] == 0.0


def test_a_rewrite_that_keeps_failing_stops_the_run(tmp_path):
    import pytest

    from lab.condense import run_condense

    with pytest.raises(RuntimeError, match="gave up"):
        run_condense(llm=FlakyLLM(failures=99), **_condense_inputs(tmp_path))

    assert not (tmp_path / "queries.json").exists()
