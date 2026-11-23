"""Markdown table over lab result files."""

import json
from pathlib import Path

CORPORA = ("handbook", "httpx", "rfc9110")


def _fmt(value, digits: int = 3) -> str:
    return "–" if value is None else f"{value:.{digits}f}"


def render_table(rows: list[dict]) -> str:
    """Rows are `{"config": {...}, "summary": {...}, "extra": {...}?}` as written by a sweep."""
    extra_keys = sorted({k for row in rows for k in row.get("extra", {})})
    header = ["config", "n", "R@1", "R@3", "R@5", "R@10", "MRR", *(f"R@5 {c}" for c in CORPORA)]
    header += ["search p50 ms", "search p95 ms", *extra_keys]
    lines = ["| " + " | ".join(header) + " |", "|---|" + "---:|" * (len(header) - 1)]
    for row in rows:
        s = row["summary"]
        o = s["overall"]
        cells = [row["config"]["name"], str(o["n"])]
        cells += [_fmt(o[f"recall@{k}"]) for k in (1, 3, 5, 10)] + [_fmt(o["mrr"])]
        cells += [_fmt(s.get(f"corpus:{c}", {}).get("recall@5")) for c in CORPORA]
        cells += [_fmt(o["search_p50"] and o["search_p50"] * 1000, 0)]
        cells += [_fmt(o["search_p95"] and o["search_p95"] * 1000, 0)]
        cells += [_fmt(row.get("extra", {}).get(k)) for k in extra_keys]
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines) + "\n"


def load_rows(results_dir: Path, name: str) -> list[dict]:
    return json.loads((results_dir / f"{name}.json").read_text())


def merge_rows(existing: list[dict], new: list[dict]) -> list[dict]:
    """`existing` with rows of the same config name replaced by `new`'s; new names appended."""
    replacements = {row["config"]["name"]: row for row in new}
    merged = [replacements.pop(row["config"]["name"], row) for row in existing]
    return merged + list(replacements.values())
