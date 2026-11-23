"""Reciprocal rank fusion (D3): merges rankings without normalising their scores."""

from collections.abc import Sequence


def rrf_fuse(rankings: Sequence[Sequence[str]], k: int = 60) -> list[tuple[str, float]]:
    """Ids sorted by `sum(1 / (k + rank))` over the rankings they appear in (rank starts at 1).

    Ties keep the order in which an id first appeared, so earlier rankings win them.
    """
    scores: dict[str, float] = {}
    for ranking in rankings:
        for rank, item in enumerate(ranking, start=1):
            scores[item] = scores.get(item, 0.0) + 1 / (k + rank)
    return sorted(scores.items(), key=lambda pair: -pair[1])  # sorted() is stable
