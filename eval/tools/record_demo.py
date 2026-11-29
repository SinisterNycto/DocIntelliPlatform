"""Record one real answer for the landing page's replay (frontend/src/demo/runs.json).

Asks one question in a new thread of an ingested project and writes the stream's events, with the
milliseconds since the question was sent, and the answer's trace. The run with the same id is
replaced; a run that did not turn out as its id says is not written. The thread is left in place.

From eval/, with the eval stack up (keys come from backend/.env and are never echoed):

    set -a; . ../backend/.env; set +a
    python -m tools.record_demo --project ID --id cited --question "..." \\
        --out ../frontend/src/demo/runs.json
"""

import argparse
import json
import os
import sys
from datetime import UTC, datetime
from pathlib import Path

from harness.__main__ import client_from_env
from harness.client import ApiClient

# In the order the page shows them.
RUN_IDS = ("cited", "refused")
# The runs are public: none of these may be a key anywhere in them.
PRIVATE_KEYS = frozenset({"authorization", "headers", "token", "user_id"})


class RecordingError(Exception):
    pass


def _check(run_id: str, events: list[tuple[float, str, dict]]) -> dict:
    """The `done` data of a stream that shows what `run_id` says it shows."""
    by_name = {name: data for _, name, data in events}
    if "error" in by_name:
        raise RecordingError(f"the answer failed: {by_name['error'].get('message')}")
    if not events or events[-1][1] != "done":
        raise RecordingError("the stream ended without a done event")
    if "token" not in by_name:
        raise RecordingError("the stream has no token event")
    done = by_name["done"]
    cited = bool(done.get("grounded")) and bool((by_name.get("citations") or {}).get("citations"))
    if run_id == "cited" and (done.get("refused") or not cited):
        raise RecordingError("not a cited answer: ask again or pick another question")
    if run_id == "refused" and not done.get("refused"):
        raise RecordingError("not a refusal: ask again or pick another question")
    return done


def record(client: ApiClient, project_id: str, question: str, run_id: str, corpus: str) -> dict:
    thread_id = client.create_thread(project_id)
    recorded_at = datetime.now(UTC).isoformat(timespec="seconds")
    events = client.stream_events(thread_id, question)
    done = _check(run_id, events)
    trace = client.get_trace(done["message_id"])
    return {
        "id": run_id,
        "question": question,
        "recorded_at": recorded_at,
        "model": trace["models"]["llm"],
        "corpus": corpus,
        "events": [{"t_ms": t, "event": name, "data": data} for t, name, data in events],
        "trace": trace,
    }


def _keys(value: object):
    if isinstance(value, dict):
        yield from value
        value = list(value.values())
    if isinstance(value, list):
        for item in value:
            yield from _keys(item)


def save(path: Path, run: dict, secret: str) -> None:
    runs = json.loads(path.read_text()) if path.exists() else []
    runs = [r for r in runs if r["id"] != run["id"]] + [run]
    runs.sort(key=lambda r: RUN_IDS.index(r["id"]))
    text = json.dumps(runs, indent=2, ensure_ascii=False) + "\n"
    private = PRIVATE_KEYS.intersection(str(key).lower() for key in _keys(runs))
    if private:
        raise RecordingError(f"not written: the run has the keys {sorted(private)}")
    if secret and secret in text:
        raise RecordingError("not written: the run contains the auth token")
    partial = path.with_name(path.name + ".part")
    partial.write_text(text)
    partial.replace(path)


def main(
    argv: list[str] | None = None, *, client: ApiClient | None = None, secret: str | None = None
) -> None:
    parser = argparse.ArgumentParser(prog="record_demo", description=__doc__.splitlines()[0])
    parser.add_argument("--project", required=True, help="id of an ingested project")
    parser.add_argument("--question", required=True)
    parser.add_argument("--id", required=True, choices=RUN_IDS, dest="run_id")
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--corpus", default="httpx", help="what the project holds")
    args = parser.parse_args(argv)
    client = client or client_from_env()
    secret = secret or os.environ.get("EVAL_AUTH_TOKEN", "")
    run = record(client, args.project, args.question, args.run_id, args.corpus)
    save(args.out, run, secret)
    first = next(e["t_ms"] for e in run["events"] if e["event"] == "token")
    print(f"wrote {args.run_id} to {args.out}: {run['model']}, first token after {first / 1000} s")


if __name__ == "__main__":
    try:
        main()
    except RecordingError as exc:
        sys.exit(str(exc))
