from collections.abc import Sequence


class IdentityReranker:
    """Scores strictly decrease with input position, so the order is unchanged."""

    id = "fake/identity"

    def rerank(self, query: str, texts: Sequence[str]) -> list[float]:
        return [float(len(texts) - n) for n in range(len(texts))]
