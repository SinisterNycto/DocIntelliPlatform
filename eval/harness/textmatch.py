"""Matching evidence quotes against retrieved text.

Labels are verbatim quotes, not chunk IDs, so they survive chunking changes (D13).
Both sides are normalized so extraction noise (line wraps, hyphenated breaks,
smart quotes, markdown emphasis) doesn't decide the score.
"""

import re
import unicodedata
from difflib import SequenceMatcher

FUZZY_COVERAGE = 0.6
FUZZY_MIN_CHARS = 24

_HYPHEN_BREAK = re.compile(r"(\w)-[ \t]*\r?\n\s*(\w)")
_EMPHASIS_UNDERSCORE = re.compile(r"(?<!\w)_+|_+(?!\w)")
_WHITESPACE = re.compile(r"\s+")
_TRANSLATE = str.maketrans(
    {
        "“": '"',
        "”": '"',
        "„": '"',
        "‘": "'",
        "’": "'",
        "–": "-",
        "—": "-",
        "−": "-",
        "`": None,
        "*": None,
    }
)


def normalize(text: str) -> str:
    text = _HYPHEN_BREAK.sub(r"\1\2", text)
    text = unicodedata.normalize("NFKC", text).translate(_TRANSLATE)
    text = _EMPHASIS_UNDERSCORE.sub("", text)
    return _WHITESPACE.sub(" ", text).strip().lower()


def evidence_in(text: str, quote: str, *, fuzzy: bool = True) -> bool:
    """True if `quote` appears in `text`.

    With `fuzzy`, a quote split across two chunks counts for the chunk holding most of
    it: the chunk must contain a prefix or a suffix of the quote that covers at least
    60 % of it and is at least 24 characters long. A block from the middle of the quote,
    or a short overlap, is a coincidence rather than a split.
    """
    needle, haystack = normalize(quote), normalize(text)
    if not needle:
        return False
    if needle in haystack:
        return True
    if not fuzzy:
        return False
    match = SequenceMatcher(None, needle, haystack, autojunk=False).find_longest_match(
        0, len(needle), 0, len(haystack)
    )
    anchored = match.a == 0 or match.a + match.size == len(needle)
    long_enough = match.size >= max(FUZZY_COVERAGE * len(needle), FUZZY_MIN_CHARS)
    return anchored and long_enough
