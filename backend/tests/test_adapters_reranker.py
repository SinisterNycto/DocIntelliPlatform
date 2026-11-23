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


def test_a_failed_model_load_is_not_retried_until_the_pause_is_over(monkeypatch):
    import sentence_transformers

    attempts = []

    def failing(*args, **kwargs):
        attempts.append(1)
        raise OSError("model files are missing")

    monkeypatch.setattr(sentence_transformers, "CrossEncoder", failing)
    now = [1000.0]
    reranker = CrossEncoderReranker("some/model", clock=lambda: now[0], retry_after_s=60)

    for _ in range(2):
        try:
            reranker.rerank("q", ["a"])
        except OSError:
            pass
    assert len(attempts) == 1  # the second call failed at once, without loading

    now[0] += 61
    try:
        reranker.rerank("q", ["a"])
    except OSError:
        pass
    assert len(attempts) == 2  # the pause is over: one more try
