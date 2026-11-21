"""CLI: python -m harness <stage> (run from eval/; see eval/README.md)."""

import argparse
import hashlib
import json
import os
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

from harness.client import ApiClient
from harness.dataset import load_items
from harness.run import run_items

EVAL_DIR = Path(__file__).resolve().parent.parent
DATASET = EVAL_DIR / "datasets" / "questions.jsonl"
MANIFEST = EVAL_DIR / "corpora" / "manifest.json"
STATE = EVAL_DIR / ".state.json"
CACHE = EVAL_DIR / ".cache"
RESULTS = EVAL_DIR / "results"
DEFAULT_API_URL = "http://localhost:8001"
SEARCH_TOP_K = 10


def _client() -> ApiClient:
    token = os.environ.get("EVAL_AUTH_TOKEN")
    if not token:
        sys.exit("EVAL_AUTH_TOKEN is not set")
    return ApiClient(os.environ.get("EVAL_API_URL", DEFAULT_API_URL), token)


def _git_sha() -> str:
    result = subprocess.run(
        ["git", "rev-parse", "HEAD"],  # noqa: S607 - git from PATH is fine for a dev tool
        capture_output=True,
        text=True,
        cwd=EVAL_DIR,
        check=False,
    )
    return result.stdout.strip() or "unknown"


def cmd_run(args: argparse.Namespace) -> None:
    if not STATE.exists():
        sys.exit("no eval/.state.json: run `python -m harness setup` first")
    state = json.loads(STATE.read_text())
    items = [i for i in load_items(DATASET) if not args.corpus or i.corpus == args.corpus]
    items = items[: args.limit] if args.limit else items

    out_dir = RESULTS / args.label
    out_dir.mkdir(parents=True, exist_ok=True)
    meta = {
        "label": args.label,
        "git_sha": _git_sha(),
        "started_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "api_url": os.environ.get("EVAL_API_URL", DEFAULT_API_URL),
        "top_k": SEARCH_TOP_K,
        "dataset_sha256": hashlib.sha256(DATASET.read_bytes()).hexdigest(),
        "items": len(items),
    }
    (out_dir / "meta.json").write_text(json.dumps(meta, indent=2) + "\n")

    with (out_dir / "raw.jsonl").open("w") as out:
        for n, record in enumerate(run_items(_client(), items, state, SEARCH_TOP_K), start=1):
            out.write(json.dumps(record) + "\n")
            out.flush()
            status = record["error"] or "ok"
            print(f"[{n}/{len(items)}] {record['item_id']}: {status}", file=sys.stderr)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="harness")
    sub = parser.add_subparsers(dest="command", required=True)

    run = sub.add_parser("run", help="ask every question, write results/LABEL/raw.jsonl")
    run.add_argument("--label", required=True)
    run.add_argument("--corpus")
    run.add_argument("--limit", type=int)
    run.set_defaults(func=cmd_run)

    args = parser.parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main()
