"""`python -m app.tools.export_feedback`: thumbs-down answers as draft eval items on stdout."""

import json
from datetime import UTC, datetime, timedelta

import pymongo
import pytest
from bson import ObjectId

from app.core.config import settings
from app.tools import export_feedback
from tests.test_chat_stream import QUESTION, assistant_message, make_thread, script, send_ok

T0 = datetime(2026, 11, 10, 12, tzinfo=UTC)
PID = "6700000000000000000000aa"
OTHER_PID = "6700000000000000000000bb"


@pytest.fixture
def export(mongo_url, sync_db, monkeypatch, capsys):
    """Run the CLI against the test database; returns the JSON lines it wrote to stdout."""
    monkeypatch.setattr(settings, "MONGODB_URI", mongo_url)
    monkeypatch.setattr(settings, "DATABASE_NAME", sync_db.name)

    def _export(*args: str) -> list[dict]:
        capsys.readouterr()
        export_feedback.main(list(args))
        return [json.loads(line) for line in capsys.readouterr().out.splitlines()]

    return _export


def exchange(
    db,
    thread_id,
    question,
    minute,
    *,
    project_id=PID,
    rating=None,
    rated=None,
    comment=None,
    answer="An answer [1].",
    citations=(),
    query=None,
):
    """A stored question and answer, shaped as `app/services/chat.py` writes them. `query` adds
    the answer's trace. Returns the answer's id."""
    asked = T0 + timedelta(minutes=minute)
    user_id, answer_id = ObjectId(), ObjectId()
    common = {"thread_id": thread_id, "project_id": project_id, "user_id": "user_a"}
    db.messages.insert_one(
        {**common, "_id": user_id, "role": "user", "content": question, "created_at": asked}
    )
    row = {
        **common,
        "_id": answer_id,
        "role": "assistant",
        "content": answer,
        "citations": list(citations),
        "reply_to": user_id,
        "status": "complete",
        "created_at": asked + timedelta(seconds=1),
    }
    if rating:
        at = rated or asked + timedelta(seconds=30)
        row["feedback"] = {"rating": rating, "comment": comment, "at": at}
    db.messages.insert_one(row)
    if query is not None:
        db.query_traces.insert_one({"message_id": answer_id, "query": query})
    return answer_id


def test_exports_only_thumbs_down_of_the_project(sync_db, export):
    citation = {"n": 1, "chunk_id": "d:1:0", "document_id": "d", "label": "guide.md"}
    wanted = exchange(
        sync_db,
        "t1",
        "How do workers start?",
        0,
        rating="down",
        rated=datetime(2026, 11, 20, 8, 30, tzinfo=UTC),
        comment="made up",
        answer="With magic [1].",
        citations=[citation, {**citation, "n": 2, "label": "https://x.dev/a"}],
        query="How do workers start?",
    )
    exchange(sync_db, "t2", "Liked?", 1, rating="up", rated=datetime(2026, 11, 20, tzinfo=UTC))
    exchange(sync_db, "t3", "Unrated?", 2)
    exchange(
        sync_db,
        "t4",
        "Elsewhere?",
        3,
        project_id=OTHER_PID,
        rating="down",
        rated=datetime(2026, 11, 20, tzinfo=UTC),
    )
    exchange(
        sync_db,
        "t5",
        "Old?",
        4,
        rating="down",
        rated=datetime(2026, 11, 14, 23, 59, tzinfo=UTC),
    )

    lines = export("--project", PID, "--corpus", "handbook", "--since", "2026-11-15")

    assert lines == [
        {
            "id": f"cand-{wanted}",
            "corpus": "handbook",
            "type": "single_hop",
            "turns": ["How do workers start?"],
            "standalone": "How do workers start?",
            "answer": None,
            "evidence": [],
            "draft": {
                "message_id": str(wanted),
                "bad_answer": "With magic [1].",
                "comment": "made up",
                "cited": ["guide.md", "https://x.dev/a"],
                "rated_at": "2026-11-20T08:30:00+00:00",
            },
        }
    ]
    # Without --since the older rating is included too (oldest rating first).
    assert [line["turns"] for line in export("--project", PID)] == [
        ["Old?"],
        ["How do workers start?"],
    ]


def test_corpus_defaults_to_unassigned(sync_db, export):
    exchange(sync_db, "t1", "Why?", 0, rating="down")

    [line] = export("--project", PID)

    assert line["corpus"] == "unassigned"
    assert line["draft"]["comment"] is None and line["draft"]["cited"] == []


def test_multi_turn_draft_has_all_earlier_questions(sync_db, export):
    exchange(sync_db, "t1", "What is a worker?", 0)
    wanted = exchange(
        sync_db,
        "t1",
        "How do I start one?",
        1,
        rating="down",
        query="How do I start a worker?",
    )
    exchange(sync_db, "t1", "And stop it?", 2)  # asked later: not part of the draft
    exchange(sync_db, "t2", "Another thread?", 0)

    [line] = export("--project", PID)

    assert line["id"] == f"cand-{wanted}"
    assert line["type"] == "multi_turn"
    assert line["turns"] == ["What is a worker?", "How do I start one?"]
    assert line["standalone"] == "How do I start a worker?"


def test_standalone_falls_back_without_trace(sync_db, export):
    exchange(sync_db, "t1", "What is a worker?", 0)
    exchange(sync_db, "t1", "How do I start one?", 1, rating="down")

    [line] = export("--project", PID)

    assert line["standalone"] == "How do I start one?"


def test_answer_without_reply_to_takes_the_questions_before_it(sync_db, export):
    """v1 messages moved into threads by the migration have no `reply_to` and no trace."""
    exchange(sync_db, "t1", "First?", 0)
    wanted = exchange(sync_db, "t1", "Second?", 1, rating="down")
    exchange(sync_db, "t1", "Third?", 2)
    sync_db.messages.update_one({"_id": wanted}, {"$unset": {"reply_to": "", "citations": ""}})

    [line] = export("--project", PID)

    assert line["turns"] == ["First?", "Second?"]
    assert line["standalone"] == "Second?"
    assert line["draft"]["cited"] == []


def test_each_draft_stays_on_one_line_and_keeps_non_ascii_text(sync_db, export, capsys):
    # The eval loader splits on every Unicode line break, not only "\n".
    answer = "naïve second third\x85fourth"
    exchange(sync_db, "t1", "Über?", 0, rating="down", answer=answer)
    capsys.readouterr()

    export_feedback.main(["--project", PID])
    out = capsys.readouterr().out

    assert len(out.splitlines()) == 1
    assert "Über?" in out and "naïve" in out
    assert json.loads(out)["draft"]["bad_answer"] == answer


def test_writes_only_drafts_to_stdout_and_nothing_to_disk(
    sync_db, export, capsys, tmp_path, monkeypatch
):
    monkeypatch.chdir(tmp_path)
    exchange(sync_db, "t1", "Why?", 0, rating="down")
    capsys.readouterr()

    export_feedback.main(["--project", PID])
    first = capsys.readouterr()
    export_feedback.main(["--project", OTHER_PID])
    nothing = capsys.readouterr()

    assert len(first.out.splitlines()) == 1 and "1 draft" in first.err
    assert nothing.out == "" and "0 draft" in nothing.err
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("since", ["yesterday", "2026-13-01", "20261115", "2026-11-15T10:00"])
def test_since_must_be_a_date(export, since, capsys):
    with pytest.raises(SystemExit) as exit_info:
        export("--project", PID, "--since", since)

    assert exit_info.value.code == 2
    assert capsys.readouterr().out == ""


def test_project_is_required(export):
    with pytest.raises(SystemExit) as exit_info:
        export()

    assert exit_info.value.code == 2


async def test_exports_a_streamed_exchange_rated_through_the_api(
    client, db, login, services, mongo_url, monkeypatch, capsys
):
    """Guards the stored types the export queries by (string ids, `reply_to`, the trace)."""
    login("user_a")
    pid, tid = await make_thread(db, services)
    script(services, "Use cluster.fork() [1].")
    await send_ok(client, tid)
    mid = str((await assistant_message(db, tid))["_id"])
    rated = await client.put(
        f"/api/messages/{mid}/feedback", json={"rating": "down", "comment": "wrong"}
    )
    assert rated.status_code == 200
    monkeypatch.setattr(settings, "MONGODB_URI", mongo_url)
    monkeypatch.setattr(settings, "DATABASE_NAME", db.name)
    capsys.readouterr()

    export_feedback.main(["--project", pid])
    [line] = [json.loads(row) for row in capsys.readouterr().out.splitlines()]

    with pymongo.MongoClient(mongo_url) as sync_client:
        trace = sync_client[db.name].query_traces.find_one({"message_id": ObjectId(mid)})
    assert line["id"] == f"cand-{mid}"
    assert line["turns"] == [QUESTION] and line["standalone"] == trace["query"]
    assert line["draft"]["bad_answer"] == "Use cluster.fork() [1]."
    assert len(line["draft"]["cited"]) == 1 and line["draft"]["cited"][0]
