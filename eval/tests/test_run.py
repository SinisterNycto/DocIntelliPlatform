from harness.dataset import Item
from harness.run import load_done, run_items
from tests.fake_api import FakeApi, answer_events, sse_reply
from tests.test_client import make_client

STATE = {"c": "p1"}
CONTEXT = {"text": "chunk", "source": {"label": "a.pdf (page 1)", "url": None, "page": 1}}


def item(item_id, **overrides):
    base = {
        "id": item_id,
        "corpus": "c",
        "type": "single_hop",
        "turns": ["what?"],
        "standalone": "what?",
        "answer": "this.",
        "evidence": [{"doc": "d1", "quote": "chunk"}],
    }
    return Item(**{**base, **overrides})


MESSAGES = r"/api/threads/t\d+/messages"
THREAD = r"/api/threads/t\d+"


def api_with(*chat_replies):
    """Thread ids t1, t2, ... in creation order; every turn answers "fine" unless queued."""
    created = []

    def create_thread(_request):
        created.append(1)
        return 201, {"id": f"t{len(created)}", "title": "New chat"}

    api = (
        FakeApi()
        .route("POST", r"/api/projects/p1/threads", create_thread)
        .route("DELETE", THREAD, (204, None))
        .route("POST", r"/api/projects/p1/search", (200, {"results": [{"rank": 1, **CONTEXT}]}))
        .route("POST", MESSAGES, sse_reply(*answer_events("fine", citations=())))
    )
    api.queue("POST", MESSAGES, *chat_replies)
    return api


def test_run_multi_turn_order():
    api = api_with()
    multi = item(
        "c-multi_turn-01",
        type="multi_turn",
        turns=["who owns deploys?", "and their pager?"],
        standalone="what is the pager of the deploy owner?",
    )

    [record] = list(run_items(make_client(api, []), [multi], STATE))

    assert [(m, p) for m, p, _ in api.log] == [
        ("POST", "/api/projects/p1/threads"),
        ("POST", "/api/projects/p1/search"),
        ("POST", "/api/threads/t1/messages"),
        ("POST", "/api/threads/t1/messages"),
        ("DELETE", "/api/threads/t1"),
    ]
    assert api.log[1][2] == {"query": "what is the pager of the deploy owner?", "top_k": 10}
    assert [t["question"] for t in record["turns"]] == multi.turns
    assert record["search"]["results"][0]["text"] == "chunk"
    assert record["error"] is None


def test_run_records_error_and_continues():
    failed = {"code": "llm_timeout", "message": "the model took too long", "message_id": "m2"}
    events = [e for e in answer_events("Half") if e[0] in ("retrieval", "token")]
    api = api_with(sse_reply(*events, ("error", failed)))

    records = list(run_items(make_client(api, []), [item("a"), item("b")], STATE))

    assert [r["item_id"] for r in records] == ["a", "b"]
    assert records[0]["error"] == "llm error: llm_timeout: the model took too long"
    assert records[0]["turns"][0]["answer"] == "Half"  # what streamed before the failure
    assert records[1]["error"] is None
    assert records[1]["turns"][0]["answer"] == "fine"
    assert len(api.calls("DELETE", THREAD)) == 2  # the errored item's thread is deleted too


def test_run_records_v1_apology_as_an_error():
    apology = "I'm sorry, the AI model timed out. Please try again in a moment."
    api = api_with(sse_reply(*answer_events(apology, citations=())))

    [record] = list(run_items(make_client(api, []), [item("a")], STATE))

    assert record["error"].startswith("llm error: I'm sorry")


def test_run_records_api_error_and_continues():
    api = api_with((404, {"detail": "thread not found"}))

    records = list(run_items(make_client(api, []), [item("a"), item("b")], STATE))

    assert records[0]["error"].startswith("api error 404")
    assert records[1]["error"] is None
    assert len(api.calls("DELETE", THREAD)) == 2


def test_run_item_uses_one_thread_per_item_and_deletes_it():
    api = api_with()
    multi = item("m", type="multi_turn", turns=["one?", "two?"], standalone="one and two?")

    records = list(run_items(make_client(api, []), [multi, item("s")], STATE))

    assert len(api.calls("POST", r"/api/projects/p1/threads")) == 2
    assert api.calls("POST", r"/api/threads/t1/messages") == [
        {"content": "one?"},
        {"content": "two?"},
    ]
    assert api.calls("POST", r"/api/threads/t2/messages") == [{"content": "what?"}]
    deleted = [p for m, p, _ in api.log if m == "DELETE"]
    assert deleted == ["/api/threads/t1", "/api/threads/t2"]
    assert all(r["error"] is None for r in records)


def test_thread_is_deleted_even_when_search_fails():
    api = api_with()
    api.route("POST", r"/api/projects/p1/search", (404, {"detail": "project not found"}))

    [record] = list(run_items(make_client(api, []), [item("a")], STATE))

    assert record["error"].startswith("api error 404")
    assert [p for m, p, _ in api.log if m == "DELETE"] == ["/api/threads/t1"]


def test_a_failed_thread_delete_does_not_lose_the_record():
    api = api_with()
    api.route("DELETE", THREAD, (404, {"detail": "thread not found"}))

    [record] = list(run_items(make_client(api, []), [item("a")], STATE))

    assert record["error"] is None
    assert record["turns"][0]["answer"] == "fine"


def test_load_done_keeps_only_records_without_errors(tmp_path):
    raw = tmp_path / "raw.jsonl"
    raw.write_text(
        '{"item_id": "a", "error": null}\n'
        '{"item_id": "b", "error": "llm error: busy"}\n'
        '{"item_id": "c", "error": null}\n'
    )

    done = load_done(raw)

    assert [r["item_id"] for r in done] == ["a", "c"]


def test_load_done_without_a_file_is_empty(tmp_path):
    assert load_done(tmp_path / "missing.jsonl") == []


def test_run_without_chat_only_searches():
    api = api_with()

    [record] = list(run_items(make_client(api, []), [item("c-single_hop-01")], STATE, chat=False))

    assert [(m, p) for m, p, _ in api.log] == [("POST", "/api/projects/p1/search")]  # no thread
    assert record["turns"] == []
    assert record["search"]["results"][0]["text"] == "chunk"
    assert record["error"] is None


def test_chat_turns_are_paced():
    api = api_with()
    sleeps = []
    items = [item(f"c-single_hop-0{n}") for n in (1, 2, 3)]
    # every turn takes 2 s of (fake) time; the pace is one chat turn per 12 s
    now = {"t": 0.0}

    def sleep(seconds):
        sleeps.append(seconds)
        now["t"] += seconds

    def clock():
        now["t"] += 1.0
        return now["t"]

    list(
        run_items(
            make_client(api, []), items, STATE, chat_interval_s=12.0, sleep=sleep, clock=clock
        )
    )

    assert len(sleeps) == 2  # nothing to wait for before the first turn
    assert all(0 < s <= 12.0 for s in sleeps)
    assert len(api.calls("POST", MESSAGES)) == 3


def test_no_pacing_by_default():
    api = api_with()
    sleeps = []

    list(run_items(make_client(api, []), [item("c-a"), item("c-b")], STATE, sleep=sleeps.append))

    assert sleeps == []


def test_turns_record_citations_grounded_contexts_and_ttft():
    cited = sse_reply(*answer_events("Five seconds [1]."))
    plain = sse_reply(*answer_events("plain", citations=(), grounded=False))
    api = api_with(cited, plain)
    client = make_client(api, [])

    records = list(run_items(client, [item("a"), item("b")], STATE))
    first, second = (r["turns"][0] for r in records)

    assert first["answer"] == "Five seconds [1]."
    assert first["citations"][0]["chunk_id"] == "c1" and first["grounded"] is True
    assert first["sources"] == [{"label": "a.pdf (page 1)", "url": None, "page": 1}]
    assert first["contexts"] == [CONTEXT]
    assert first["query"] == "standalone question"
    assert first["ttft_s"] is not None and 0 <= first["ttft_s"] <= first["latency_s"]
    assert second["citations"] == [] and second["grounded"] is False
    assert second["sources"] == []


def test_run_records_a_truncated_stream_as_an_error():
    events = [e for e in answer_events("Half") if e[0] in ("retrieval", "token")]
    api = api_with(sse_reply(*events))

    [record] = list(run_items(make_client(api, []), [item("a")], STATE))

    assert record["error"].startswith("llm error: stream_incomplete: ")
    assert record["turns"][0]["answer"] == "Half"


def test_run_records_a_malformed_stream_and_continues():
    api = api_with((200, b"event: token\r\ndata: {oops\r\n\r\n"))

    records = list(run_items(make_client(api, []), [item("a"), item("b")], STATE))

    assert records[0]["error"].startswith("api error 0: malformed stream event")
    assert records[1]["error"] is None
    assert len(api.calls("DELETE", THREAD)) == 2
