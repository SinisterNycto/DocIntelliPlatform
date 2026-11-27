"""Aggregate judged records into summary.json and results.md."""

from collections import defaultdict
from statistics import mean

from harness.dataset import Corpus, Item
from harness.metrics import (
    chunk_citation_precision,
    citation_precision,
    percentile,
    recall_at_k,
    reciprocal_rank,
)

KS = (1, 3, 5, 10)
CORRECTNESS_SCORE = {"correct": 1.0, "partial": 0.5, "incorrect": 0.0}
METRICS = (
    *(f"recall@{k}" for k in KS),
    "mrr",
    "context_recall",
    "faithfulness",
    "correctness",
    "refusal_accuracy",
    "false_refusal_rate",
    "citation_precision",
    "citation_chunk_precision",
    "grounded_rate",
)
DEFAULT_MODEL = "gemini-2.5-flash"  # what runs without a recorded model name
LATENCIES = ("search", "chat", "ttft")


def _doc_index(manifest: list[Corpus]):
    by_url = {d.location: d.doc for c in manifest for d in c.docs if d.kind == "url"}
    by_file = {d.filename: d.doc for c in manifest for d in c.docs if d.filename}

    def doc_for(source: dict) -> str | None:
        if source.get("url") in by_url:
            return by_url[source["url"]]
        label = source.get("label") or ""
        for filename, doc in by_file.items():
            if label == filename or label.startswith(f"{filename} ("):
                return doc
        return None

    return doc_for


def _item_values(record: dict, item: Item, doc_for) -> dict[str, float]:
    """Metric values this item contributes (missing key = not eligible)."""
    values: dict[str, float] = {}
    answerable = item.type != "unanswerable"
    quotes = [e.quote for e in item.evidence]
    final = record["turns"][-1] if record["turns"] else None

    if answerable:
        texts = [r["text"] for r in record["search"]["results"]]
        for k in KS:
            values[f"recall@{k}"] = recall_at_k(texts, quotes, k)
        values["mrr"] = reciprocal_rank(texts, quotes)
        if final is not None:
            contexts = [c["text"] for c in final["contexts"]]
            values["context_recall"] = recall_at_k(contexts, quotes, len(contexts))

    judge = record.get("judge")
    if judge:
        correctness = judge["correctness"]
        refused = correctness["is_refusal"]
        if answerable:
            values["correctness"] = CORRECTNESS_SCORE[correctness["label"]]
            values["false_refusal_rate"] = float(refused)
            if not refused:
                cited = [doc_for(s) for s in final["sources"]]
                precision = citation_precision(cited, {e.doc for e in item.evidence})
                if precision is not None:
                    values["citation_precision"] = precision
                if final.get("grounded") is not None:
                    values["grounded_rate"] = float(final["grounded"])
                    context_texts = [c["text"] for c in final["contexts"]]
                    # A citation pointing outside the prompt's passages counts as a wrong one.
                    cited = [
                        context_texts[c["n"] - 1] if 1 <= c["n"] <= len(context_texts) else ""
                        for c in final.get("citations") or []
                    ]
                    chunk_precision = chunk_citation_precision(cited, quotes)
                    if chunk_precision is not None:
                        values["citation_chunk_precision"] = chunk_precision
        else:
            values["refusal_accuracy"] = float(refused)
        claims = (judge.get("faithfulness") or {}).get("claims") or []
        if not refused and claims:
            values["faithfulness"] = sum(c["supported"] for c in claims) / len(claims)
    return values


def summarize(records: list[dict], items: dict[str, Item], manifest: list[Corpus]) -> dict:
    doc_for = _doc_index(manifest)
    groups: dict[str, dict] = defaultdict(
        lambda: {"n": 0, "errors": 0, "values": defaultdict(list), "lat": defaultdict(list)}
    )
    for record in records:
        item = items[record["item_id"]]
        names = ("overall", f"corpus:{item.corpus}", f"type:{item.type}")
        for name in names:
            groups[name]["n"] += 1
        if record.get("error"):
            for name in names:
                groups[name]["errors"] += 1
            continue
        values = _item_values(record, item, doc_for)
        latencies = {"search": record["search"]["latency_s"]}
        if record["turns"]:
            final = record["turns"][-1]
            latencies["chat"] = final["latency_s"]
            if final.get("ttft_s") is not None:
                latencies["ttft"] = final["ttft_s"]
        for name in names:
            for key, value in values.items():
                groups[name]["values"][key].append(value)
            for key, value in latencies.items():
                groups[name]["lat"][key].append(value)

    summary = {}
    for name in sorted(groups, key=lambda g: (g != "overall", g)):
        group = groups[name]
        row = {"n": group["n"], "errors": group["errors"]}
        for metric in METRICS:
            values = group["values"].get(metric)
            row[metric] = mean(values) if values else None
        for kind in LATENCIES:
            values = group["lat"].get(kind)
            row[f"{kind}_p50"] = percentile(values, 50) if values else None
            row[f"{kind}_p95"] = percentile(values, 95) if values else None
        summary[name] = row
    return summary


COLUMNS = (
    ("n", "n"),
    ("errors", "errors"),
    ("recall@1", "R@1"),
    ("recall@3", "R@3"),
    ("recall@5", "R@5"),
    ("recall@10", "R@10"),
    ("mrr", "MRR"),
    ("context_recall", "ctx recall"),
    ("faithfulness", "faithful"),
    ("correctness", "correct"),
    ("refusal_accuracy", "refusal acc"),
    ("false_refusal_rate", "false refusal"),
    ("citation_precision", "cite prec"),
    ("citation_chunk_precision", "cite chunk prec"),
    ("grounded_rate", "grounded"),
    ("search_p50", "search p50 s"),
    ("search_p95", "search p95 s"),
    ("chat_p50", "chat p50 s"),
    ("chat_p95", "chat p95 s"),
    ("ttft_p50", "ttft p50 s"),
    ("ttft_p95", "ttft p95 s"),
)


RETRIEVAL_KEYS = {
    "n",
    "errors",
    *(f"recall@{k}" for k in KS),
    "mrr",
    "search_p50",
    "search_p95",
}


def _cell(key: str, value) -> str:
    if value is None:
        return "–"
    if key in ("n", "errors"):
        return str(value)
    if key.endswith(("_p50", "_p95")):
        return f"{value:.2f}"
    return f"{value:.3f}"


def _judge_caveat(generator: str, judge: str) -> list[str]:
    if generator == judge:
        who = (
            f"The judge is {judge}, the same model that writes v1's answers, so it may "
            "favour its own answers (self-preference bias)."
        )
    else:
        who = (
            f"The judge is {judge}, a different model from the generator ({generator}), "
            "which limits but does not remove self-preference bias."
        )
    return [
        f"- {who} Faithfulness and correctness are judged; retrieval metrics, refusal "
        "flags aside, are computed from evidence quotes."
    ]


def render_markdown(summary: dict, meta: dict, agreement: dict | None) -> str:
    retrieval_only = meta.get("retrieval_only", False)
    generator = meta.get("generator_model", DEFAULT_MODEL)
    judge = meta.get("judge_model", DEFAULT_MODEL)
    columns = [c for c in COLUMNS if not retrieval_only or c[0] in RETRIEVAL_KEYS]
    lines = [
        f"# Eval results: {meta.get('label', '?')}",
        "",
        f"- Run: {meta.get('started_at', '?')} at commit `{meta.get('git_sha', '?')[:7]}`",
        "- Retrieval only: no answers were generated or judged; embedder: all-MiniLM-L6-v2; "
        "metrics use `/search` top 10 with the standalone question"
        if retrieval_only
        else f"- Generator: {generator} · embedder: all-MiniLM-L6-v2 · judge: {judge}",
        "- Chat retrieves top 5 chunks; retrieval metrics use `/search` top 10 with the "
        "standalone question"
        if not retrieval_only
        else "- Unanswerable questions are skipped: they have no evidence to retrieve.",
        "",
        "| group | " + " | ".join(label for _, label in columns) + " |",
        "|---|" + "---:|" * len(columns),
    ]
    for name, row in summary.items():
        cells = " | ".join(_cell(key, row.get(key)) for key, _ in columns)
        lines.append(f"| {name} | {cells} |")

    if retrieval_only:
        lines += [
            "",
            "## Caveats",
            "",
            "- Retrieval metrics are computed from evidence quotes, so no model is involved.",
            "",
        ]
        return "\n".join(lines)

    lines += [
        "",
        "## Caveats",
        "",
        *_judge_caveat(generator, judge),
    ]
    if agreement:
        n = agreement["n"]
        agree = round(agreement["label_agreement"] * n)
        refusal = round(agreement["refusal_agreement"] * n)
        lines.append(
            f"- Hand check: on {n} sampled items, {agree}/{n} judge labels agree with a human "
            f"(Cohen's κ = {agreement['cohen_kappa']:.2f}); refusal flags agree on {refusal}/{n}."
        )
    else:
        lines.append(
            "- Hand check not done: judge not hand-checked against human labels "
            "(`make eval-spotcheck`, then `make eval-agreement` to do so)."
        )
    lines += [
        "- Citation precision is document-level: a cited source counts if its document holds "
        "one of the item's evidence quotes. Runs before phase 4 list the source of every "
        "retrieved chunk instead of the cited sources, so they mostly measure retrieval; and a "
        "corpus of one document (RFC 9110) scores 1.0 by construction. Chunk citation precision "
        "(phase 4 runs) counts a cited chunk if its own text holds an evidence quote; grounded "
        "is the share of non-refused answers with at least one valid citation.",
        "- Errored items (API failures or v1's apology answers) count only in `errors`.",
        "",
    ]
    return "\n".join(lines)
