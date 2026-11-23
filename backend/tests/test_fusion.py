from app.rag.fusion import rrf_fuse


def test_rrf_orders_by_combined_rank():
    fused = rrf_fuse([["a", "b", "c"], ["b", "a", "d"]])

    ids = [i for i, _ in fused]
    assert ids[:2] == ["a", "b"]  # equal scores: the first ranking's order breaks the tie
    assert fused[0][1] == fused[1][1] == 1 / 61 + 1 / 62
    assert ids[2:] == ["c", "d"]


def test_rrf_single_ranking_keeps_its_order():
    assert [i for i, _ in rrf_fuse([["x", "y", "z"]])] == ["x", "y", "z"]


def test_rrf_rewards_agreement_over_a_single_top_rank():
    fused = rrf_fuse([["only-dense", "both"], ["both"]])

    assert fused[0][0] == "both"


def test_rrf_of_nothing_is_empty():
    assert rrf_fuse([]) == []
    assert rrf_fuse([[], []]) == []


def test_rrf_k_controls_the_weight_of_top_ranks():
    sharp = dict(rrf_fuse([["a"]], k=1))
    flat = dict(rrf_fuse([["a"]], k=100))

    assert sharp["a"] == 1 / 2 and flat["a"] == 1 / 101
