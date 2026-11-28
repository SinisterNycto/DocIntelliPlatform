"""Thumbs-down answers of one project as draft eval items: `make feedback-export` (D29).

Writes JSONL to stdout and nothing else, because the drafts quote the project's documents and
questions: the operator chooses where they go. A draft is deliberately not a valid eval item
(eval/harness/dataset.py) until a human writes the answer and evidence and removes `draft`.
"""

import argparse
import json
import sys
from collections.abc import Iterator
from datetime import UTC, datetime

import pymongo
from pymongo.database import Database

from app.core.config import settings

# JSON leaves these raw, and the eval loader's `splitlines()` would break a line on them.
_LINE_BREAKS = {ord(c): f"\\u{ord(c):04x}" for c in "\x85  "}


def draft_item(answer: dict, turns: list[str], query: str | None, corpus: str | None) -> dict:
    """The draft for a rated-down assistant message. `turns` are the thread's questions up to
    it; `query` is its trace's standalone question, None once the trace has expired."""
    feedback = answer["feedback"]
    message_id = str(answer["_id"])
    return {
        "id": f"cand-{message_id}",
        "corpus": corpus or "unassigned",
        "type": "multi_turn" if len(turns) > 1 else "single_hop",
        "turns": turns,
        "standalone": query or (turns[-1] if turns else ""),
        "answer": None,
        "evidence": [],
        "draft": {
            "message_id": message_id,
            "bad_answer": answer.get("content") or "",
            "comment": feedback.get("comment"),
            "cited": [c["label"] for c in answer.get("citations") or []],
            # PyMongo returns naive UTC datetimes.
            "rated_at": feedback["at"].replace(tzinfo=UTC).isoformat(),
        },
    }


def _questions(db: Database, answer: dict) -> list[str]:
    """The thread's questions up to the one `answer` replies to, oldest first."""
    replied_to = db.messages.find_one({"_id": answer.get("reply_to")}, {"created_at": 1})
    # Answers migrated from v1 have no `reply_to`: everything asked before them.
    until = (replied_to or answer)["created_at"]
    rows = db.messages.find(
        {"thread_id": answer["thread_id"], "role": "user", "created_at": {"$lte": until}},
        {"content": 1},
    ).sort([("created_at", 1), ("_id", 1)])
    return [row.get("content") or "" for row in rows]


def draft_items(
    db: Database, project_id: str, corpus: str | None = None, since: datetime | None = None
) -> Iterator[dict]:
    """A draft per thumbs-down answer of the project rated at or after `since`, oldest first."""
    query: dict = {"project_id": project_id, "role": "assistant", "feedback.rating": "down"}
    if since is not None:
        query["feedback.at"] = {"$gte": since}
    for answer in db.messages.find(query).sort([("feedback.at", 1), ("_id", 1)]):
        trace = db.query_traces.find_one({"message_id": answer["_id"]}, {"query": 1})
        yield draft_item(answer, _questions(db, answer), trace["query"] if trace else None, corpus)


def _date(value: str) -> datetime:
    try:
        return datetime.strptime(value, "%Y-%m-%d").replace(tzinfo=UTC)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"not a YYYY-MM-DD date: {value!r}") from exc


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        prog="python -m app.tools.export_feedback",
        description="Write a project's thumbs-down answers to stdout as draft eval items (JSONL).",
    )
    parser.add_argument("--project", required=True, help="project id")
    parser.add_argument("--corpus", help="corpus name to put in the drafts (default: unassigned)")
    parser.add_argument("--since", type=_date, help="only ratings from this UTC date, YYYY-MM-DD")
    args = parser.parse_args(argv)

    count = 0
    with pymongo.MongoClient(settings.MONGODB_URI) as client:
        db = client[settings.DATABASE_NAME]
        for item in draft_items(db, args.project, args.corpus, args.since):
            print(json.dumps(item, ensure_ascii=False).translate(_LINE_BREAKS))
            count += 1
    # stderr: stdout is redirected into the candidates file.
    print(f"exported {count} draft item(s)", file=sys.stderr)


if __name__ == "__main__":
    main()
