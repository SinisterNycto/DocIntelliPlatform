import json

from harness.judge import Claim, Correctness, Faithfulness, FakeJudge, GeminiJudge, judge_run
from tests.records import FILLER, make_item, make_record

A, B, C = make_item("a"), make_item("b"), make_item("c")


def write_jsonl(path, rows):
    path.write_text("".join(json.dumps(r) + "\n" for r in rows))


def read_jsonl(path):
    return [json.loads(line) for line in path.read_text().splitlines()]


def test_judge_run_skips_errors_and_resumes(tmp_path):
    raw = [make_record(i, [FILLER]) for i in (A, B, C)]
    for record in raw:
        record.pop("judge")
    raw[1]["error"] = "llm error: timeout"
    write_jsonl(tmp_path / "raw.jsonl", raw)
    already = dict(raw[0], judge={"correctness": {"label": "correct"}, "faithfulness": None})
    write_jsonl(tmp_path / "judged.jsonl", [already])
    judge = FakeJudge(
        correctness=Correctness(label="partial", is_refusal=False, reason="half"),
        faithfulness=Faithfulness(claims=[Claim(claim="x", supported=True)]),
    )

    judge_run(tmp_path, judge, {i.id: i for i in (A, B, C)})

    out = read_jsonl(tmp_path / "judged.jsonl")
    assert [r["item_id"] for r in out] == ["a", "b", "c"]
    assert len(judge.correctness_calls) == 1
    assert out[0]["judge"]["correctness"] == {"label": "correct"}
    assert "judge" not in out[1]
    assert out[2]["judge"]["correctness"]["label"] == "partial"
    assert out[2]["judge"]["faithfulness"]["claims"][0]["supported"] is True


def test_refusal_skips_faithfulness(tmp_path):
    raw = make_record(A, [FILLER])
    raw.pop("judge")
    write_jsonl(tmp_path / "raw.jsonl", [raw])
    judge = FakeJudge(
        correctness=Correctness(label="incorrect", is_refusal=True, reason="declined"),
        faithfulness=Faithfulness(claims=[]),
    )

    judge_run(tmp_path, judge, {"a": A})

    assert judge.faithfulness_calls == []
    assert read_jsonl(tmp_path / "judged.jsonl")[0]["judge"]["faithfulness"] is None


class StubModels:
    def __init__(self, parsed):
        self.parsed = parsed
        self.calls = []

    def generate_content(self, *, model, contents, config):
        self.calls.append({"model": model, "contents": contents, "config": config})
        return type("Response", (), {"parsed": self.parsed})()


def test_gemini_judge_request():
    verdict = Correctness(label="correct", is_refusal=False, reason="matches")
    models = StubModels(verdict)
    client = type("Client", (), {"models": models})()
    judge = GeminiJudge("key", client=client, sleep=lambda s: None)

    result = judge.correctness("q?", "ref.", "answer")

    assert result == verdict
    call = models.calls[0]
    assert call["model"] == "gemini-2.5-flash"
    assert call["config"].temperature == 0
    assert call["config"].response_schema is Correctness
    assert "ref." in call["contents"]


def test_gemini_client_uses_v1beta(monkeypatch):
    # JSON-schema output is only enabled on v1beta; v1 answers 400 INVALID_ARGUMENT.
    from google import genai

    seen = {}
    monkeypatch.setattr(genai, "Client", lambda **kwargs: seen.update(kwargs) or object())

    GeminiJudge("key")

    assert seen["api_key"] == "key"
    assert seen["http_options"].api_version == "v1beta"
    assert seen["http_options"].timeout == 120_000  # a hung request must raise, not stall a run


class FlakyModels(StubModels):
    """Raises the given errors in order, then answers."""

    def __init__(self, parsed, errors_to_raise):
        super().__init__(parsed)
        self.to_raise = list(errors_to_raise)

    def generate_content(self, *, model, contents, config):
        if self.to_raise:
            raise self.to_raise.pop(0)
        return super().generate_content(model=model, contents=contents, config=config)


def _flaky_judge(errors_to_raise):
    from google.genai import errors

    verdict = Correctness(label="correct", is_refusal=False, reason="matches")
    models = FlakyModels(verdict, [errors.APIError(code, {}) for code in errors_to_raise])
    sleeps = []
    client = type("Client", (), {"models": models})()
    judge = GeminiJudge("key", client=client, rpm=6000, sleep=sleeps.append)
    return judge, sleeps, verdict


def test_overload_503s_are_retried_quickly_and_many_times():
    judge, sleeps, verdict = _flaky_judge([503] * 30)

    assert judge.correctness("q?", "ref.", "answer") == verdict
    waits = [s for s in sleeps if s >= 1]  # the rest is rate-limit pacing
    assert len(waits) == 30 and max(waits) <= 5  # a 503 is luck, not a quota: don't back off


def test_rate_limits_still_back_off_exponentially():
    judge, sleeps, _ = _flaky_judge([429, 429, 429])

    judge.correctness("q?", "ref.", "answer")

    assert [s for s in sleeps if s >= 1] == [5.0, 10.0, 20.0]


def test_a_permanent_error_is_raised_at_once():
    import pytest
    from google.genai import errors

    judge, _, _ = _flaky_judge([400])

    with pytest.raises(errors.APIError):
        judge.correctness("q?", "ref.", "answer")
