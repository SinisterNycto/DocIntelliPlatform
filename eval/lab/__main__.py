"""CLI: python -m lab sweep <name> | table <name>... (run from eval/ with PYTHONPATH=../backend)."""

import argparse
import json
import os
import sys
from pathlib import Path

from harness.dataset import load_items, load_manifest
from lab.corpus import load_docs
from lab.embeddings import EmbeddingCache
from lab.pipeline import run_config
from lab.sweeps import SWEEPS
from lab.table import load_rows, render_table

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


def cmd_sweep(args: argparse.Namespace) -> None:
    if args.name not in SWEEPS:
        sys.exit(f"unknown sweep {args.name!r}; known: {', '.join(SWEEPS)}")
    items, corpora = load_items(DATASET), load_manifest(MANIFEST)
    cache = EmbeddingCache(CACHE / "embeddings.sqlite")
    embedders: dict[str, object] = {}
    rerankers: dict[str, object] = {}
    rows = []
    for config in SWEEPS[args.name]:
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
    (RESULTS / f"{args.name}.json").write_text(json.dumps(rows, indent=2) + "\n")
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
    sweep.set_defaults(func=cmd_sweep)
    table = sub.add_parser("table", help="print committed sweep results as Markdown")
    table.add_argument("names", nargs="+")
    table.set_defaults(func=cmd_table)
    args = parser.parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main()
