from app.adapters.reranker import CrossEncoderReranker


class _StubModel:
    def __init__(self):
        self.pairs: list[list[tuple[str, str]]] = []

    def predict(self, pairs, batch_size, show_progress_bar):
        self.pairs.append(list(pairs))
        return [float(len(text)) for _, text in pairs]


def test_cross_encoder_adapter_scores_pairs():
    reranker = CrossEncoderReranker("cross-encoder/ms-marco-MiniLM-L-6-v2")
    reranker._model = _StubModel()

    scores = reranker.rerank("q", ["a", "bbb"])

    assert reranker._model.pairs == [[("q", "a"), ("q", "bbb")]]
    assert scores == [1.0, 3.0]
    assert all(isinstance(s, float) for s in scores)


def test_cross_encoder_adapter_with_nothing_to_score_loads_no_model():
    reranker = CrossEncoderReranker("cross-encoder/ms-marco-MiniLM-L-6-v2")

    assert reranker.rerank("q", []) == []
    assert reranker._model is None


def test_reranker_id_is_the_model_name():
    assert CrossEncoderReranker("some/model").id == "some/model"
