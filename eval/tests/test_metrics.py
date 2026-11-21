import pytest

from harness.metrics import citation_precision, percentile, recall_at_k, reciprocal_rank


def test_recall_at_k():
    texts = ["a x", "b", "c y"]

    assert recall_at_k(texts, ["x", "y"], 1) == 0.5
    assert recall_at_k(texts, ["x", "y"], 3) == 1.0


def test_reciprocal_rank():
    assert reciprocal_rank(["b", "c y"], ["y"]) == 0.5
    assert reciprocal_rank(["b", "c"], ["y"]) == 0.0


def test_percentile_nearest_rank():
    values = [float(v) for v in range(1, 11)]

    assert percentile(values, 50) == 5
    assert percentile(values, 95) == 10
    assert percentile([2.5], 95) == 2.5


def test_percentile_empty_raises():
    with pytest.raises(ValueError):
        percentile([], 50)


def test_citation_precision():
    assert citation_precision(["a", "b", None], {"a"}) == pytest.approx(1 / 3)
    assert citation_precision([], {"a"}) is None
