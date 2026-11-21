"""Helpers for handling user-supplied files safely."""

import os
import re
from pathlib import Path

_UNSAFE_CHARS = re.compile(r"[^A-Za-z0-9._ -]")


def sanitize_filename(name: str, max_length: int = 120) -> str:
    """Return a display-safe base name: no directories, no control or exotic characters.

    Only used for display. Files on disk are always stored under server-generated names.
    """
    base = _UNSAFE_CHARS.sub("_", name.replace("\\", "/").rsplit("/", 1)[-1])
    stem, ext = os.path.splitext(base)
    if not ext and stem.startswith(".") and stem.count(".") == 1:
        stem, ext = "", stem  # ".pdf" is an extension with no name, not a hidden file
    stem = stem.strip(" .") or "document"
    ext = ext[:10]
    return stem[: max_length - len(ext)] + ext


def is_within(path: str | Path, root: str | Path) -> bool:
    """True if `path` resolves to a location inside `root` (symlinks and `..` resolved)."""
    return Path(path).resolve().is_relative_to(Path(root).resolve())
