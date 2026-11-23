from harness.dataset import Item
from harness.run import load_done, run_items
from tests.fake_api import FakeApi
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


def api_with(*chat_replies):
    api = (
        FakeApi()
        .route("DELETE", r"/api/chat/project/p1", (200, {"deleted": 0}))
        .route("POST", r"/api/projects/p1/search", (200, {"results": [{"rank": 1, **CONTEXT}]}))
        .route("POST", r"/api/chat/", (200, {"content": "fine", "sources": [], "contexts": []}))
    )
    api.queue("POST", r"/api/chat/", *chat_replies)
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
        ("DELETE", "/api/chat/project/p1"),
        ("POST", "/api/projects/p1/search"),
        ("POST", "/api/chat/"),
        ("POST", "/api/chat/"),
    ]
    assert api.log[1][2] == {"query": "what is the pager of the deploy owner?", "top_k": 10}
    assert [t["question"] for t in record["turns"]] == multi.turns
    assert record["search"]["results"][0]["text"] == "chunk"
    assert record["error"] is None


def test_run_records_error_and_continues():
    apology = {
        "content": "I'm sorry, the AI model timed out. Please try again in a moment.",
        "sources": [],
        "contexts": [],
    }
    api = api_with((200, apology))

    records = list(run_items(make_client(api, []), [item("a"), item("b")], STATE))

    assert [r["item_id"] for r in records] == ["a", "b"]
    assert records[0]["error"].startswith("llm error")
    assert records[1]["error"] is None
    assert records[1]["turns"][0]["answer"] == "fine"


def test_run_records_api_error_and_continues():
    api = api_with((404, {"detail": "project not found"}))

    records = list(run_items(make_client(api, []), [item("a"), item("b")], STATE))

    assert records[0]["error"].startswith("api error 404")
    assert records[1]["error"] is None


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

    assert [(m, p) for m, p, _ in api.log] == [("POST", "/api/projects/p1/search")]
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
    assert len(api.calls("POST", r"/api/chat/")) == 3


def test_no_pacing_by_default():
    api = api_with()
    sleeps = []

    list(run_items(make_client(api, []), [item("c-a"), item("c-b")], STATE, sleep=sleeps.append))

    assert sleeps == []


def test_turns_record_citations_and_grounded():
    cited = {
        "content": "Five seconds [1].",
        "sources": [],
        "contexts": [],
        "citations": [{"n": 1, "chunk_id": "c", "document_id": "d", "label": "l"}],
        "grounded": True,
    }
    api = api_with((200, cited), (200, {"content": "plain", "sources": [], "contexts": []}))
    client = make_client(api, [])

    records = list(run_items(client, [item("a"), item("b")], STATE))
    first, second = (r["turns"][0] for r in records)

    assert first["citations"] == cited["citations"] and first["grounded"] is True
    assert second["citations"] == [] and second["grounded"] is None  # an older API
