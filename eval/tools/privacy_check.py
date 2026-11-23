"""Privacy check: Pinecone must hold vectors and opaque IDs only, never document text.

Lists every vector in the eval projects' namespaces and checks its metadata: only the keys
`document_id`, `version`, `ordinal`, and no long string values.

Usage (from eval/, with PINECONE_API_KEY in the environment):
    python -m tools.privacy_check [--index NAME] [--out results/<label>/privacy.json]
"""

import argparse
import json
import os
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path

EVAL_DIR = Path(__file__).resolve().parent.parent
STATE = EVAL_DIR / os.environ.get("EVAL_STATE_FILE", ".state.json")
ALLOWED_KEYS = frozenset({"document_id", "version", "ordinal"})
MAX_STRING = 64  # longer than any id we store; chunk text or a URL would exceed it
FETCH_BATCH = 100


@dataclass
class PrivacyReport:
    vectors: int = 0
    violations: list[str] = field(default_factory=list)


def check_index(index, namespaces: list[str]) -> PrivacyReport:
    report = PrivacyReport()
    for namespace in namespaces:
        ids = [item.id for page in index.list(namespace=namespace) for item in page.vectors]
        for start in range(0, len(ids), FETCH_BATCH):
            batch = ids[start : start + FETCH_BATCH]
            fetched = index.fetch(ids=batch, namespace=namespace).vectors
            for vector_id in batch:
                report.vectors += 1
                metadata = dict(fetched[vector_id].metadata or {})
                where = f"{namespace}/{vector_id}"
                for key in sorted(set(metadata) - ALLOWED_KEYS):
                    report.violations.append(f"{where}: key {key!r} is not allowed")
                for key, value in sorted(metadata.items()):
                    if isinstance(value, str) and len(value) > MAX_STRING:
                        report.violations.append(
                            f"{where}: value of {key!r} is {len(value)} characters long"
                        )
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--index", default="docintelli-eval-minilm-l6")
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args()

    from pinecone import Pinecone

    namespaces = sorted(json.loads(STATE.read_text()).values())
    index = Pinecone(api_key=os.environ["PINECONE_API_KEY"]).Index(name=args.index)
    report = check_index(index, namespaces)
    result = {"index": args.index, "namespaces": namespaces, **asdict(report)}
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(result, indent=2) + "\n")
    print(f"checked {report.vectors} vectors in {len(namespaces)} namespaces of {args.index}")
    for violation in report.violations:
        print("VIOLATION", violation)
    sys.exit(1 if report.violations else 0)


if __name__ == "__main__":
    main()
