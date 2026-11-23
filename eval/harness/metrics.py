"""Per-item metric functions. Aggregation lives in report.py."""

import math

from harness.textmatch import evidence_in


def recall_at_k(texts: list[str], evidence: list[str], k: int) -> float:
    """Fraction of evidence quotes found in the first `k` texts."""
    top = texts[:k]
    found = sum(1 for quote in evidence if any(evidence_in(t, quote) for t in top))
    return found / len(evidence)


def reciprocal_rank(texts: list[str], evidence: list[str]) -> float:
    """1 / rank of the first text holding any evidence quote, else 0."""
    for rank, text in enumerate(texts, start=1):
        if any(evidence_in(text, quote) for quote in evidence):
            return 1 / rank
    return 0.0


def percentile(values: list[float], p: float) -> float:
    """Nearest-rank percentile."""
    if not values:
        raise ValueError("percentile of an empty list")
    ordered = sorted(values)
    rank = max(1, math.ceil(p / 100 * len(ordered)))
    return ordered[rank - 1]


def citation_precision(cited_docs: list[str | None], evidence_docs: set[str]) -> float | None:
    """Fraction of cited docs that hold evidence; None when nothing was cited."""
    if not cited_docs:
        return None
    return sum(1 for doc in cited_docs if doc in evidence_docs) / len(cited_docs)


def chunk_citation_precision(cited_texts: list[str], evidence: list[str]) -> float | None:
    """Fraction of cited chunks whose text holds an evidence quote; None when nothing was cited."""
    if not cited_texts:
        return None
    return sum(1 for text in cited_texts if any(evidence_in(text, q) for q in evidence)) / len(
        cited_texts
    )
