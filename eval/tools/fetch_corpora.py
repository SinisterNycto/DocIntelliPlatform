"""Download corpus files that aren't committed (pinned by sha256) into eval/.cache/.

Usage (from eval/): python -m tools.fetch_corpora
"""

import hashlib
import sys
from pathlib import Path

import httpx

from harness.dataset import load_manifest

EVAL_DIR = Path(__file__).resolve().parent.parent
MANIFEST = EVAL_DIR / "corpora" / "manifest.json"
CACHE = EVAL_DIR / ".cache"


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def fetch(manifest: Path = MANIFEST, cache: Path = CACHE) -> list[str]:
    """Fetch every pinned doc; return the filenames whose hash didn't match."""
    cache.mkdir(exist_ok=True)
    bad = []
    for corpus in load_manifest(manifest):
        for doc in corpus.docs:
            if not doc.sha256:
                continue
            target = cache / doc.filename
            if target.exists() and _sha256(target) == doc.sha256:
                print(f"cached  {doc.filename}")
                continue
            response = httpx.get(doc.location, follow_redirects=True, timeout=60)
            response.raise_for_status()
            target.write_bytes(response.content)
            if _sha256(target) != doc.sha256:
                bad.append(doc.filename)
                print(f"MISMATCH {doc.filename}: sha256 differs from the manifest")
            else:
                print(f"fetched {doc.filename}")
    return bad


if __name__ == "__main__":
    sys.exit(1 if fetch() else 0)
