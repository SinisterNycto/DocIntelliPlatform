import json

import pytest

from harness.client import ApiClient, ApiError
from tests.fake_api import FakeApi, answer_events, sse_reply
from tools import record_demo

TOKEN = "t" * 40
THREADS = r"/api/projects/p1/threads"
MESSAGES = r"/api/threads/t1/messages"
TRACE = r"/api/messages/m2/trace"

TRACE_BODY = {
    "message_id": "m2",
    "query": "standalone question",
    "retrieval_mode": "hybrid",
    "created_at": "2026-11-29T10:00:00Z",
    "timings": {"ttft": 900.0, "total": 1500.0},
    "candidates": [],
    "models": {"llm": "llama3.1:8b", "embedder": "minilm", "reranker": None},
    "tokens": {"input": 700, "output": 12},
}


def refusal_events():
    text = "The answer to this question was not found in the ingested documentation."
    events = answer_events(text, citations=(), grounded=False)
    done = {"message_id": "m2", "grounded": False, "refused": True}
    return [*events[:-1], ("done", done)]


def fake_api(events=None) -> FakeApi:
    return (
        FakeApi()
        .route("POST", THREADS, (201, {"id": "t1", "title": "New chat"}))
        .route("POST", MESSAGES, sse_reply(*(events or answer_events())))
        .route("GET", TRACE, (200, TRACE_BODY))
    )


def make_client(api: FakeApi) -> ApiClient:
    # each clock read is half a second later than the one before
    ticks = iter(range(1, 1000))
    return ApiClient(
        "http://api.test",
        TOKEN,
        transport=api.transport(),
        sleep=lambda _s: None,
        clock=lambda: next(ticks) / 2,
    )


def record(api: FakeApi, tmp_path, run_id="cited", question="How long?"):
    out = tmp_path / "runs.json"
    record_demo.main(
        ["--project", "p1", "--question", question, "--id", run_id, "--out", str(out)],
        client=make_client(api),
        secret=TOKEN,
    )
    return out


def test_keeps_the_events_in_order_with_increasing_times_and_the_trace(tmp_path):
    api = fake_api()

    [run] = json.loads(record(api, tmp_path).read_text())

    assert [e["event"] for e in run["events"]] == [
        "retrieval",
        "token",
        "token",
        "citations",
        "done",
    ]
    times = [e["t_ms"] for e in run["events"]]
    assert times == sorted(set(times))
    assert times[0] > 0
    assert [e["data"] for e in run["events"]] == [data for _, data in answer_events()]
    assert run["trace"] == TRACE_BODY
    assert (run["id"], run["question"], run["model"], run["corpus"]) == (
        "cited",
        "How long?",
        "llama3.1:8b",
        "httpx",
    )
    assert run["recorded_at"].endswith("+00:00")
    assert api.calls("POST", MESSAGES) == [{"content": "How long?"}]


def test_times_count_from_when_the_question_was_sent():
    client = make_client(fake_api())

    events = client.stream_events("t1", "q")

    # one clock read for the send, then one per event, half a second apart
    assert [t for t, _, _ in events] == [500.0, 1000.0, 1500.0, 2000.0, 2500.0]


def test_only_creates_a_thread_and_asks(tmp_path):
    api = fake_api()

    record(api, tmp_path)

    assert [(method, path) for method, path, _ in api.log] == [
        ("POST", "/api/projects/p1/threads"),
        ("POST", "/api/threads/t1/messages"),
        ("GET", "/api/messages/m2/trace"),
    ]


def test_output_holds_no_token_header_or_user_id(tmp_path):
    text = record(fake_api(), tmp_path).read_text()

    assert TOKEN not in text
    for word in ("user_id", "Authorization", "authorization", "Bearer"):
        assert word not in text


@pytest.mark.parametrize(
    "leak",
    [{"user_id": "u1"}, {"headers": {}}, {"authorization": "x"}, {"query": f"said {TOKEN}"}],
)
def test_refuses_to_write_an_answer_that_would_leak(tmp_path, leak):
    api = fake_api()
    api.route("GET", TRACE, (200, {**TRACE_BODY, **leak}))

    with pytest.raises(record_demo.RecordingError) as error:
        record(api, tmp_path)

    assert TOKEN not in str(error.value)
    assert not (tmp_path / "runs.json").exists()


def test_replaces_the_run_with_the_same_id_and_keeps_the_other(tmp_path):
    record(fake_api(refusal_events()), tmp_path, "refused", "first refusal")
    record(fake_api(), tmp_path, "cited", "first cited")
    out = record(fake_api(), tmp_path, "cited", "second cited")

    runs = json.loads(out.read_text())

    assert [(r["id"], r["question"]) for r in runs] == [
        ("cited", "second cited"),
        ("refused", "first refusal"),
    ]


FAILED = [
    *answer_events()[:2],
    ("error", {"code": "llm_failed", "message": "model down", "message_id": "m2"}),
]


@pytest.mark.parametrize(
    ("run_id", "events", "message"),
    [
        ("cited", refusal_events(), "not a cited answer"),
        ("cited", answer_events(citations=(), grounded=False), "not a cited answer"),
        ("refused", answer_events(), "not a refusal"),
        ("cited", FAILED, "model down"),
        ("cited", answer_events()[:3], "without a done event"),
        ("cited", [answer_events()[0], *answer_events()[3:]], "no token"),
    ],
)
def test_keeps_the_old_file_when_the_answer_is_not_what_the_run_shows(
    tmp_path, run_id, events, message
):
    record(fake_api(), tmp_path)
    before = (tmp_path / "runs.json").read_text()

    with pytest.raises(record_demo.RecordingError, match=message):
        record(fake_api(events), tmp_path, run_id)

    assert (tmp_path / "runs.json").read_text() == before


def test_a_refused_request_raises_and_asks_only_once(tmp_path):
    api = fake_api()
    api.route("POST", MESSAGES, (429, {"detail": "slow down"}, {"Retry-After": "1"}))

    with pytest.raises(ApiError) as error:
        record(api, tmp_path)

    assert error.value.status == 429
    assert len(api.calls("POST", MESSAGES)) == 1
    assert not (tmp_path / "runs.json").exists()


def test_needs_the_eval_token(tmp_path, monkeypatch):
    monkeypatch.delenv("EVAL_AUTH_TOKEN", raising=False)

    with pytest.raises(SystemExit, match="EVAL_AUTH_TOKEN"):
        record_demo.main(
            ["--project", "p1", "--question", "q", "--id", "cited", "--out", str(tmp_path / "r")]
        )
