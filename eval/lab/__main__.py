"""CLI: python -m lab sweep <name> | table <name>... (run from eval/ with PYTHONPATH=../backend)."""

import argparse
import json
import os
import sys
from pathlib import Path

from harness.dataset import load_items, load_manifest
from lab.condense import load_histories, run_condense
from lab.corpus import load_docs
from lab.embeddings import EmbeddingCache
from lab.pipeline import run_config
from lab.sweeps import KEPT, SWEEPS
from lab.table import load_rows, merge_rows, render_table

EVAL_DIR = Path(__file__).resolve().parent.parent
DATASET = EVAL_DIR / "datasets" / "questions.jsonl"
MANIFEST = EVAL_DIR / "corpora" / "manifest.json"
CACHE = EVAL_DIR / ".cache"
RESULTS = EVAL_DIR / "results" / "lab"


def _embedder(model: str):
    os.environ.setdefault("MODELS_DEVICE", "cpu")  # latency should match the CPU-only worker
    from app.adapters.embedder import HuggingFaceEmbedder

    return HuggingFaceEmbedder(model)


def _reranker(model: str):
    os.environ.setdefault("MODELS_DEVICE", "cpu")
    from app.adapters.reranker import CrossEncoderReranker

    return CrossEncoderReranker(model)


def cmd_condense(_args: argparse.Namespace) -> None:
    """Step 6: needs GEMINI_API_KEY (it asks the LLM to rewrite follow-up questions)."""
    from app.adapters.llm import GeminiProvider

    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        sys.exit("GEMINI_API_KEY is not set")
    model = os.environ.get("EVAL_LLM_MODEL", "gemma-4-26b-a4b-it")
    items, corpora = load_items(DATASET), load_manifest(MANIFEST)
    embedder = _embedder(KEPT.embedder)
    rows = run_condense(
        items,
        corpora,
        lambda c: load_docs(c, CACHE, MANIFEST.parent),
        embedder,
        EmbeddingCache(CACHE / "embeddings.sqlite"),
        KEPT,
        load_histories(RESULTS.parent / "v2-phase3" / "raw.jsonl"),
        GeminiProvider(api_key, model, 60.0),
        CACHE / "condense.json",
        llm_interval_s=60.0 / int(os.environ.get("EVAL_CHAT_RPM", "5")),
    )
    RESULTS.mkdir(parents=True, exist_ok=True)
    (RESULTS / "step6-condense.json").write_text(json.dumps(rows, indent=2) + "\n")
    print(render_table(rows))


def cmd_sweep(args: argparse.Namespace) -> None:
    if args.name == "step6-condense":
        return cmd_condense(args)
    if args.name not in SWEEPS:
        sys.exit(f"unknown sweep {args.name!r}; known: {', '.join(SWEEPS)}")
    items, corpora = load_items(DATASET), load_manifest(MANIFEST)
    cache = EmbeddingCache(CACHE / "embeddings.sqlite")
    embedders: dict[str, object] = {}
    rerankers: dict[str, object] = {}
    rows = []
    for config in SWEEPS[args.name]:
        if args.only and args.only not in config.name:
            continue
        embedder = embedders.setdefault(config.embedder, _embedder(config.embedder))
        reranker = (
            rerankers.setdefault(config.reranker, _reranker(config.reranker))
            if config.reranker
            else None
        )
        result = run_config(
            config,
            items,
            corpora,
            lambda c: load_docs(c, CACHE, MANIFEST.parent),
            embedder,
            cache,
            reranker,
        )
        rows.append(
            {"config": config.model_dump(), "summary": result.summary, "extra": result.extra}
        )
        o = result.summary["overall"]
        print(f"{config.name}: R@5 {o['recall@5']:.3f} MRR {o['mrr']:.3f}", file=sys.stderr)
    RESULTS.mkdir(parents=True, exist_ok=True)
    path = RESULTS / f"{args.name}.json"
    if args.only and path.exists():  # a partial run updates its rows and keeps the others
        rows = merge_rows(json.loads(path.read_text()), rows)
    path.write_text(json.dumps(rows, indent=2) + "\n")
    print(render_table(rows))


def cmd_table(args: argparse.Namespace) -> None:
    for name in args.names:
        print(f"### {name}\n")
        print(render_table(load_rows(RESULTS, name)))


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="lab")
    sub = parser.add_subparsers(dest="command", required=True)
    sweep = sub.add_parser("sweep", help="run a named sweep, write results/lab/<name>.json")
    sweep.add_argument("name")
    sweep.add_argument("--only", help="run only configs whose name contains this text")
    sweep.set_defaults(func=cmd_sweep)
    sub.add_parser("condense", help="step 6: condensation strategies").set_defaults(
        func=cmd_condense
    )
    table = sub.add_parser("table", help="print committed sweep results as Markdown")
    table.add_argument("names", nargs="+")
    table.set_defaults(func=cmd_table)
    args = parser.parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main()
