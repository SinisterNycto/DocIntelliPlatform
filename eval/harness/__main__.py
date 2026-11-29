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
from harness.dataset import load_items, load_manifest
from harness.judge import JUDGE_MODEL, GeminiJudge, judge_run
from harness.report import render_markdown, summarize
from harness.run import load_done, run_items
from harness.setup import SetupError, setup, teardown
from harness.spotcheck import agreement, make_sheet

EVAL_DIR = Path(__file__).resolve().parent.parent
DATASET = EVAL_DIR / "datasets" / "questions.jsonl"
MANIFEST = EVAL_DIR / "corpora" / "manifest.json"
CACHE = EVAL_DIR / ".cache"
RESULTS = EVAL_DIR / "results"
DEFAULT_API_URL = "http://localhost:8001"
SEARCH_TOP_K = 10


def state_path() -> Path:
    """Where project ids are kept (EVAL_STATE_FILE, relative to eval/ unless absolute)."""
    return EVAL_DIR / os.environ.get("EVAL_STATE_FILE", ".state.json")


def project_suffix() -> str:
    """Appended to the eval project names (EVAL_PROJECT_SUFFIX), so a new generation of eval
    projects can sit beside the old ones."""
    return os.environ.get("EVAL_PROJECT_SUFFIX", "")


def client_from_env() -> ApiClient:
    """A client with the eval token, for the API at EVAL_API_URL."""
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


def cmd_setup(_args: argparse.Namespace) -> None:
    try:
        state = setup(
            client_from_env(),
            load_manifest(MANIFEST),
            load_items(DATASET),
            state_path(),
            CACHE,
            MANIFEST.parent,
            # Must outlast the stack's INGEST_TIME_LIMIT_S (3600 in docker-compose.eval.yml).
            timeout_s=float(os.environ.get("EVAL_SETUP_TIMEOUT_S", "3900")),
            project_suffix=project_suffix(),
        )
    except SetupError as exc:
        sys.exit(f"setup failed: {exc}")
    print(f"ready: {state}")


def cmd_teardown(_args: argparse.Namespace) -> None:
    teardown(client_from_env(), state_path())
    print("eval projects deleted")


def cmd_run(args: argparse.Namespace) -> None:
    if not state_path().exists():
        sys.exit(f"no {state_path().name}: run `python -m harness setup` first")
    state = json.loads(state_path().read_text())
    out_dir = RESULTS / args.label
    out_dir.mkdir(parents=True, exist_ok=True)
    raw_path, meta_path = out_dir / "raw.jsonl", out_dir / "meta.json"

    # --resume keeps the error-free records already in raw.jsonl and asks only the rest.
    kept = load_done(raw_path) if args.resume else []
    done = {r["item_id"] for r in kept}
    items = [
        i
        for i in load_items(DATASET)
        if (not args.corpus or i.corpus == args.corpus)
        and i.id not in done
        and not (args.retrieval_only and i.type == "unanswerable")
    ]
    items = items[: args.limit] if args.limit else items

    generator = os.environ.get("EVAL_LLM_MODEL")
    if args.resume and meta_path.exists():
        meta = json.loads(meta_path.read_text())
        if generator and meta.get("generator_model") not in (None, generator):
            sys.exit(
                f"results/{args.label} was answered by {meta['generator_model']}, "
                f"not {generator}: use another --label rather than mixing models"
            )
    else:
        meta = {
            "label": args.label,
            "git_sha": _git_sha(),
            "started_at": datetime.now(UTC).isoformat(timespec="seconds"),
            "api_url": os.environ.get("EVAL_API_URL", DEFAULT_API_URL),
            "top_k": SEARCH_TOP_K,
            "dataset_sha256": hashlib.sha256(DATASET.read_bytes()).hexdigest(),
            "retrieval_only": args.retrieval_only,
        }
    if generator:
        meta["generator_model"] = generator

    with raw_path.open("w") as out:
        for record in kept:
            out.write(json.dumps(record) + "\n")
        total = len(kept)
        for n, record in enumerate(
            run_items(
                client_from_env(),
                items,
                state,
                SEARCH_TOP_K,
                chat=not args.retrieval_only,
                chat_interval_s=60.0 / int(os.environ.get("EVAL_CHAT_RPM", "5")),
            ),
            start=1,
        ):
            out.write(json.dumps(record) + "\n")
            out.flush()
            total += 1
            status = record["error"] or "ok"
            print(f"[{n}/{len(items)}] {record['item_id']}: {status}", file=sys.stderr)
    meta["items"] = total
    meta_path.write_text(json.dumps(meta, indent=2) + "\n")


def _run_dir(label: str) -> Path:
    run_dir = RESULTS / label
    if not (run_dir / "raw.jsonl").exists():
        sys.exit(f"no results/{label}/raw.jsonl: run `python -m harness run --label {label}`")
    return run_dir


def _items() -> dict:
    return {item.id: item for item in load_items(DATASET)}


def _read_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines()]


def cmd_judge(args: argparse.Namespace) -> None:
    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        sys.exit("GEMINI_API_KEY is not set")
    rpm = int(os.environ.get("EVAL_JUDGE_RPM", "10"))
    model = os.environ.get("EVAL_JUDGE_MODEL", JUDGE_MODEL)
    run_dir = _run_dir(args.label)
    meta_path = run_dir / "meta.json"
    meta = json.loads(meta_path.read_text())
    meta["judge_model"] = model
    meta_path.write_text(json.dumps(meta, indent=2) + "\n")
    judge_run(run_dir, GeminiJudge(api_key, model=model, rpm=rpm), _items())


def _write_report(run_dir: Path) -> None:
    meta = json.loads((run_dir / "meta.json").read_text())
    # A retrieval-only run has no answers to judge, so its report reads raw.jsonl directly.
    judged = run_dir / ("raw.jsonl" if meta.get("retrieval_only") else "judged.jsonl")
    if not judged.exists():
        sys.exit(f"no {judged.name}: run `python -m harness judge {run_dir.name}`")
    summary = summarize(_read_jsonl(judged), _items(), load_manifest(MANIFEST))
    agreement_path = run_dir / "agreement.json"
    agreed = json.loads(agreement_path.read_text()) if agreement_path.exists() else None
    (run_dir / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    (run_dir / "results.md").write_text(render_markdown(summary, meta, agreed))
    print(f"wrote {run_dir / 'results.md'}")


def cmd_report(args: argparse.Namespace) -> None:
    _write_report(_run_dir(args.label))


def cmd_spotcheck(args: argparse.Namespace) -> None:
    run_dir = _run_dir(args.label)
    make_sheet(run_dir / "judged.jsonl", run_dir / "spotcheck.csv", _items())
    print(f"fill in human_label / human_refusal in {run_dir / 'spotcheck.csv'}")


def cmd_agreement(args: argparse.Namespace) -> None:
    run_dir = _run_dir(args.label)
    result = agreement(run_dir / "spotcheck.csv")
    (run_dir / "agreement.json").write_text(json.dumps(result, indent=2) + "\n")
    _write_report(run_dir)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="harness")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("setup", help="create and ingest one project per corpus").set_defaults(
        func=cmd_setup
    )
    sub.add_parser("teardown", help="delete the eval projects").set_defaults(func=cmd_teardown)

    run = sub.add_parser("run", help="ask every question, write results/LABEL/raw.jsonl")
    run.add_argument("--label", required=True)
    run.add_argument("--corpus")
    run.add_argument("--limit", type=int)
    run.add_argument(
        "--retrieval-only",
        action="store_true",
        help="search only: no chat turns, no LLM; skips unanswerable questions",
    )
    run.add_argument(
        "--resume", action="store_true", help="keep finished records, ask only the rest"
    )
    run.set_defaults(func=cmd_run)

    for name, func, text in (
        ("judge", cmd_judge, "judge results/LABEL/raw.jsonl with Gemini"),
        ("report", cmd_report, "write summary.json and results.md"),
        ("spotcheck", cmd_spotcheck, "sample 20 judged items for a hand check"),
        ("agreement", cmd_agreement, "score the filled-in spotcheck.csv, re-render results.md"),
    ):
        stage = sub.add_parser(name, help=text)
        stage.add_argument("label")
        stage.set_defaults(func=func)

    args = parser.parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main()
