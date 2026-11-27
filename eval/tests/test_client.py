import pytest

from harness.client import ApiClient, ApiError
from tests.fake_api import FakeApi, answer_events, sse_reply

SEARCH = r"/api/projects/p1/search"
MESSAGES = r"/api/threads/t1/messages"


def make_client(api: FakeApi, sleeps: list[float]) -> ApiClient:
    return ApiClient("http://api.test", "t" * 40, transport=api.transport(), sleep=sleeps.append)


def test_sends_bearer_token():
    seen = []
    api = FakeApi().route(
        "POST", SEARCH, lambda r: seen.append(r.headers["authorization"]) or (200, {"results": []})
    )

    make_client(api, []).search("p1", "q", 5)

    assert seen == ["Bearer " + "t" * 40]


def test_retries_after_429():
    api = FakeApi().queue("POST", SEARCH, (429, {"detail": "rate limit"}, {"Retry-After": "3"}))
    api.route("POST", SEARCH, (200, {"results": [{"rank": 1, "text": "x"}]}))
    sleeps: list[float] = []

    results, latency = make_client(api, sleeps).search("p1", "q", 5)

    assert results == [{"rank": 1, "text": "x"}]
    assert sleeps == [3]
    assert latency >= 0


def test_raises_after_three_5xx():
    api = FakeApi().route("POST", SEARCH, (500, {"detail": "boom"}))
    sleeps: list[float] = []

    with pytest.raises(ApiError) as exc:
        make_client(api, sleeps).search("p1", "q", 5)

    assert exc.value.status == 500
    assert sleeps == [2, 4, 8]
    assert len(api.calls("POST", SEARCH)) == 4


def test_4xx_raises_without_retry():
    api = FakeApi().route("POST", SEARCH, (404, {"detail": "project not found"}))
    sleeps: list[float] = []

    with pytest.raises(ApiError) as exc:
        make_client(api, sleeps).search("p1", "q", 5)

    assert exc.value.status == 404
    assert sleeps == []


def test_request_bodies():
    api = (
        FakeApi()
        .route("POST", r"/api/projects/", (200, {"id": "p9", "name": "eval-x"}))
        .route("POST", r"/api/projects/p9/sources", (202, {"id": "s1"}))
        .route("POST", r"/api/projects/p9/threads", (201, {"id": "t9", "title": "New chat"}))
        .route("POST", r"/api/threads/t9/messages", sse_reply(*answer_events("a [1]")))
        .route("DELETE", r"/api/threads/t9", (204, None))
    )
    client = make_client(api, [])

    assert client.create_project("eval-x") == "p9"
    assert client.ingest_url("p9", "https://x.dev/a.md") == "s1"
    thread_id = client.create_thread("p9")
    reply, _, _ = client.send_message(thread_id, "hello")
    client.delete_thread(thread_id)

    assert thread_id == "t9"
    assert api.calls("POST", r"/api/projects/p9/sources") == [
        {"type": "url", "url": "https://x.dev/a.md", "schedule": "off"}
    ]
    assert api.calls("POST", r"/api/threads/t9/messages") == [{"content": "hello"}]
    assert api.calls("DELETE", r"/api/threads/t9") == [None]
    assert reply["content"] == "a [1]"


def test_upload_pdf_sends_file(tmp_path):
    pdf = tmp_path / "x.pdf"
    pdf.write_bytes(b"%PDF-1.4 test")
    captured = []

    def upload(request):
        captured.append((request.url.query, request.content))
        return 202, {"document_id": "d2", "version": 1}

    api = FakeApi().route("POST", r"/api/projects/p9/uploads", upload)

    assert make_client(api, []).upload_pdf("p9", pdf, "handbook.pdf") == "d2"
    assert captured[0][0] == b""  # the project is in the path, not the query
    assert b'filename="handbook.pdf"' in captured[0][1]
    assert b"%PDF-1.4 test" in captured[0][1]


def test_upload_and_list_use_project_paths(tmp_path):
    pdf = tmp_path / "x.pdf"
    pdf.write_bytes(b"%PDF-1.4 test")
    api = (
        FakeApi()
        .route("POST", r"/api/projects/p9/uploads", (202, {"document_id": "d2", "version": 1}))
        .route("GET", r"/api/projects/p9/documents", (200, [{"id": "d2", "status": "ready"}]))
    )
    client = make_client(api, [])

    client.upload_pdf("p9", pdf, "handbook.pdf")
    documents = client.list_documents("p9")

    assert documents == [{"id": "d2", "status": "ready"}]
    assert [(m, p) for m, p, _ in api.log] == [
        ("POST", "/api/projects/p9/uploads"),
        ("GET", "/api/projects/p9/documents"),
    ]


def test_create_project_reads_id():
    api = FakeApi().route("POST", r"/api/projects/", (200, {"id": "p1", "name": "n"}))

    assert make_client(api, []).create_project("n") == "p1"


def test_send_message_parses_stream():
    api = FakeApi().route("POST", MESSAGES, sse_reply(*answer_events("Five seconds [1].")))
    # each clock read advances 1 s: the request starts at 1, the first token is read at 4
    ticks = iter(range(1, 100))
    client = ApiClient(
        "http://api.test",
        "t" * 40,
        transport=api.transport(),
        sleep=lambda _s: None,
        clock=lambda: float(next(ticks)),
    )

    reply, latency, ttft = client.send_message("t1", "how long?")

    assert reply == {
        "content": "Five seconds [1].",
        "citations": [
            {
                "n": 1,
                "chunk_id": "c1",
                "document_id": "d1",
                "label": "a.pdf (page 1)",
                "url": None,
                "page": 1,
            }
        ],
        "grounded": True,
        "contexts": [
            {"text": "chunk", "source": {"label": "a.pdf (page 1)", "url": None, "page": 1}}
        ],
        "query": "standalone question",
        "message_id": "m2",
        "error": None,
    }
    assert ttft is not None and 0 < ttft < latency


def test_send_message_truncated_stream_is_an_error_with_partial_content():
    events = [e for e in answer_events("partial text") if e[0] in ("retrieval", "token")]
    api = FakeApi().route("POST", MESSAGES, sse_reply(*events))  # no done, no error

    reply, _, ttft = make_client(api, []).send_message("t1", "q")

    assert reply["error"] == {
        "code": "stream_incomplete",
        "message": "stream ended without a done or error event",
    }
    assert reply["content"] == "partial text"
    assert reply["citations"] == [] and reply["grounded"] is None
    assert ttft is not None


def test_send_message_empty_stream_is_an_error():
    api = FakeApi().route("POST", MESSAGES, sse_reply())

    reply, _, ttft = make_client(api, []).send_message("t1", "q")

    assert reply["error"]["code"] == "stream_incomplete"
    assert reply["content"] == "" and ttft is None


def test_send_message_complete_stream_has_no_error():
    api = FakeApi().route("POST", MESSAGES, sse_reply(*answer_events()))

    reply, _, _ = make_client(api, []).send_message("t1", "q")

    assert reply["error"] is None


def test_send_message_malformed_event_raises_api_error():
    body = b"event: retrieval\r\ndata: {not json\r\n\r\n"
    api = FakeApi().route("POST", MESSAGES, (200, body))

    with pytest.raises(ApiError) as exc:
        make_client(api, []).send_message("t1", "q")

    assert exc.value.status == 0
    assert "malformed stream event" in str(exc.value)


def test_send_message_error_event():
    error = {"code": "llm_timeout", "message": "the model took too long", "message_id": "m2"}
    events = [e for e in answer_events("Half an ans") if e[0] in ("retrieval", "token")]
    api = FakeApi().route("POST", MESSAGES, sse_reply(*events, ("error", error)))

    reply, latency, ttft = make_client(api, []).send_message("t1", "q")

    assert reply["error"] == error
    assert reply["content"] == "Half an ans"  # what was streamed before the failure
    assert reply["grounded"] is None
    assert ttft is not None and latency >= ttft


def test_send_message_without_tokens_has_no_ttft():
    events = [e for e in answer_events("") if e[0] != "token"]
    api = FakeApi().route("POST", MESSAGES, sse_reply(*events))

    _, _, ttft = make_client(api, []).send_message("t1", "q")

    assert ttft is None


def test_send_message_429_before_stream_is_retried():
    api = FakeApi().queue("POST", MESSAGES, (429, {"detail": "rate limit"}, {"Retry-After": "7"}))
    api.route("POST", MESSAGES, sse_reply(*answer_events()))
    sleeps: list[float] = []

    reply, _, _ = make_client(api, sleeps).send_message("t1", "q")

    assert sleeps == [7]
    assert reply["content"] == "Five seconds [1]."
    assert len(api.calls("POST", MESSAGES)) == 2


def test_send_message_5xx_before_stream_is_retried_then_raises():
    api = FakeApi().route("POST", MESSAGES, (500, {"detail": "boom"}))
    sleeps: list[float] = []

    with pytest.raises(ApiError) as exc:
        make_client(api, sleeps).send_message("t1", "q")

    assert exc.value.status == 500
    assert sleeps == [2, 4, 8]


def test_send_message_409_raises_without_retry():
    api = FakeApi().route("POST", MESSAGES, (409, {"detail": "a reply is being written"}))
    sleeps: list[float] = []

    with pytest.raises(ApiError) as exc:
        make_client(api, sleeps).send_message("t1", "q")

    assert exc.value.status == 409
    assert sleeps == []
    assert len(api.calls("POST", MESSAGES)) == 1


def test_ingest_url_creates_url_source_with_schedule_off():
    api = FakeApi().route("POST", r"/api/projects/p9/sources", (202, {"id": "s1"}))

    source_id = make_client(api, []).ingest_url("p9", "https://x.dev/a.md")

    assert source_id == "s1"
    assert api.calls("POST", r"/api/projects/p9/sources") == [
        {"type": "url", "url": "https://x.dev/a.md", "schedule": "off"}
    ]
