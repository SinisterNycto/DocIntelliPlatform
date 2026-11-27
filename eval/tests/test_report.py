import pytest

from harness.report import render_markdown, summarize
from tests.records import FILLER, MANIFEST, make_item, make_record

SINGLE = make_item("single")
MULTI = make_item("multi", "multi_hop", evidence=(("oncall", "alpha fact"), ("web", "beta fact")))
UNANSWERABLE = make_item("unans", "unanswerable")
WRONG_REFUSAL = make_item("refused")
ITEMS = {i.id: i for i in (SINGLE, MULTI, UNANSWERABLE, WRONG_REFUSAL)}


def records():
    return [
        make_record(SINGLE, [FILLER, "the alpha fact is here", FILLER]),
        make_record(MULTI, [FILLER, FILLER, FILLER, "see beta fact", FILLER], label="partial"),
        make_record(UNANSWERABLE, [FILLER], refused=True, label="correct"),
        make_record(WRONG_REFUSAL, [FILLER], refused=True, label="incorrect"),
    ]


def test_summary_numbers():
    overall = summarize(records(), ITEMS, MANIFEST)["overall"]

    assert overall["n"] == 4
    assert overall["errors"] == 0
    assert overall["recall@1"] == 0.0
    assert overall["recall@3"] == pytest.approx((1 + 0 + 0) / 3)
    assert overall["recall@10"] == pytest.approx((1 + 0.5 + 0) / 3)
    assert overall["mrr"] == pytest.approx((1 / 2 + 1 / 4 + 0) / 3)
    assert overall["correctness"] == pytest.approx((1 + 0.5 + 0) / 3)
    assert overall["refusal_accuracy"] == 1.0
    assert overall["false_refusal_rate"] == pytest.approx(1 / 3)


def test_groups_by_corpus_and_type():
    summary = summarize(records(), ITEMS, MANIFEST)

    assert summary["corpus:c"]["n"] == 4
    assert summary["type:single_hop"]["n"] == 2
    assert summary["type:unanswerable"]["recall@1"] is None
    assert summary["type:unanswerable"]["refusal_accuracy"] == 1.0


def test_errored_record_excluded():
    base = summarize(records(), ITEMS, MANIFEST)["overall"]
    broken = make_item("broken")
    items = {**ITEMS, "broken": broken}
    with_error = records() + [make_record(broken, [FILLER], error="llm error: timeout")]

    overall = summarize(with_error, items, MANIFEST)["overall"]

    assert overall["n"] == 5
    assert overall["errors"] == 1
    for key in ("recall@3", "mrr", "correctness", "false_refusal_rate", "chat_p50"):
        assert overall[key] == base[key]


def test_faithfulness_and_latency():
    claims = [{"claim": "a", "supported": True}, {"claim": "b", "supported": False}]
    recs = [
        make_record(SINGLE, ["alpha fact"], claims=claims, search_latency=0.2, chat_latency=2.0),
        make_record(UNANSWERABLE, [FILLER], refused=True, search_latency=0.4, chat_latency=4.0),
    ]

    overall = summarize(recs, ITEMS, MANIFEST)["overall"]

    assert overall["faithfulness"] == 0.5
    assert overall["search_p50"] == 0.2
    assert overall["chat_p95"] == 4.0


def test_context_recall_uses_final_contexts():
    rec = make_record(SINGLE, [FILLER], contexts=["alpha fact in the prompt"])

    overall = summarize([rec], ITEMS, MANIFEST)["overall"]

    assert overall["recall@10"] == 0.0
    assert overall["context_recall"] == 1.0


def test_citation_precision_maps_pdf_labels():
    sources = [
        {"label": "handbook-oncall.pdf (page 2)", "url": None, "page": 2},
        {"label": "https://x.dev/page.md", "url": "https://x.dev/page.md", "page": None},
    ]
    rec = make_record(SINGLE, ["alpha fact"], sources=sources)

    overall = summarize([rec], ITEMS, MANIFEST)["overall"]

    assert overall["citation_precision"] == 0.5


def test_markdown_has_caveats():
    summary = summarize(records(), ITEMS, MANIFEST)
    meta = {"label": "v1", "started_at": "2026-11-21T10:00:00+00:00", "git_sha": "abc1234"}

    plain = render_markdown(summary, meta, None)
    checked = render_markdown(
        summary,
        meta,
        {"n": 20, "label_agreement": 0.85, "refusal_agreement": 0.95, "cohen_kappa": 0.71},
    )

    assert "| overall |" in plain
    assert "judge not hand-checked" in plain
    assert "same model" in plain
    assert "cited sources" in plain
    assert "17/20" in checked
    assert "0.71" in checked


def retrieval_only(item, texts):
    record = make_record(item, texts)
    record["turns"] = []
    del record["judge"]
    return record


def test_summary_of_retrieval_only_records():
    recs = [
        retrieval_only(SINGLE, [FILLER, "the alpha fact is here"]),
        retrieval_only(MULTI, [FILLER, "see beta fact"]),
    ]

    overall = summarize(recs, ITEMS, MANIFEST)["overall"]

    assert overall["n"] == 2
    assert overall["recall@3"] == pytest.approx((1 + 0.5) / 2)
    assert overall["mrr"] == pytest.approx(0.5)
    assert overall["search_p50"] == 0.1
    for metric in ("context_recall", "correctness", "faithfulness", "chat_p50"):
        assert overall[metric] is None


def test_markdown_for_retrieval_only_run_omits_answer_claims():
    summary = summarize(
        [retrieval_only(SINGLE, [FILLER, "the alpha fact is here"])], ITEMS, MANIFEST
    )

    text = render_markdown(summary, {"label": "v1", "retrieval_only": True}, None)

    assert "Retrieval only" in text
    assert "self-preference" not in text
    assert "Hand check" not in text
    assert "Generator" not in text
    for header in ("faithful", "correct", "refusal acc", "chat p50"):
        assert header not in text
    assert "R@5" in text
    assert "search p50" in text


def test_markdown_names_the_models_from_meta():
    summary = summarize(records(), ITEMS, MANIFEST)
    same = {"label": "v1", "generator_model": "gemma-x", "judge_model": "gemma-x"}
    other = {"label": "v1", "generator_model": "gemma-x", "judge_model": "gemini-y"}

    text_same = render_markdown(summary, same, None)
    text_other = render_markdown(summary, other, None)

    assert "Generator: gemma-x" in text_same
    assert "judge: gemma-x" in text_same
    assert "same model" in text_same
    assert "Generator: gemma-x" in text_other
    assert "judge: gemini-y" in text_other
    assert "same model" not in text_other
    assert "different model" in text_other


def test_grounded_rate_and_chunk_citation_precision():
    one_right_one_wrong = make_record(
        SINGLE,
        ["alpha fact"],
        contexts=["the alpha fact is here", FILLER],
        citations=[{"n": 1}, {"n": 2}],
        grounded=True,
    )
    uncited = make_record(
        SINGLE, ["alpha fact"], contexts=["the alpha fact is here"], grounded=False
    )
    refused = make_record(WRONG_REFUSAL, [FILLER], refused=True, label="incorrect", grounded=False)

    overall = summarize([one_right_one_wrong, uncited, refused], ITEMS, MANIFEST)["overall"]

    assert overall["grounded_rate"] == 0.5  # the refusal is not counted
    assert overall["citation_chunk_precision"] == 0.5  # only the first record cited anything


def test_citations_outside_the_contexts_do_not_count_as_right():
    rec = make_record(
        SINGLE,
        ["alpha fact"],
        contexts=["the alpha fact is here"],
        citations=[{"n": 1}, {"n": 7}],
        grounded=True,
    )

    overall = summarize([rec], ITEMS, MANIFEST)["overall"]

    assert overall["citation_chunk_precision"] == 0.5


def test_older_records_without_a_grounded_flag_have_no_grounded_rate():
    rec = make_record(SINGLE, ["alpha fact"])
    del rec["turns"][0]["grounded"], rec["turns"][0]["citations"]

    overall = summarize([rec], ITEMS, MANIFEST)["overall"]

    assert overall["grounded_rate"] is None and overall["citation_chunk_precision"] is None


def test_report_has_ttft():
    recs = [
        make_record(SINGLE, ["alpha fact"], chat_latency=2.0, ttft=0.5),
        make_record(WRONG_REFUSAL, [FILLER], refused=True, chat_latency=4.0, ttft=1.5),
    ]

    summary = summarize(recs, ITEMS, MANIFEST)
    overall = summary["overall"]
    markdown = render_markdown(summary, {"label": "x"}, None)

    assert overall["ttft_p50"] == 0.5  # nearest rank
    assert overall["ttft_p95"] == 1.5
    assert "ttft p50 s" in markdown and "ttft p95 s" in markdown


def test_ttft_is_empty_for_older_records_and_retrieval_only_runs():
    overall = summarize(records(), ITEMS, MANIFEST)["overall"]  # no ttft_s in these turns

    assert overall["ttft_p50"] is None and overall["ttft_p95"] is None
    markdown = render_markdown({"overall": overall}, {"label": "x", "retrieval_only": True}, None)
    assert "ttft" not in markdown
