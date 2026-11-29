"""Inline `[n]` citations: parsed and validated after generation, never trusted as written (D8).

A marker is `[n]` or a group `[n, m]`; adjacent `[1][2]` are two markers. The model numbers the
documents it was given from 1, so a marker is valid if `1 <= n <= number of chunks`. Markers
inside inline code or fenced code, and markers glued to a word character (`arr[1]`), are not
markers: they are code, and are left exactly as written.
"""

import re
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass

from app.rag.retrieval import RetrievedChunk

NOT_FOUND = "The answer to this question was not found in the ingested documentation."

_CODE = re.compile(r"```.*?```|`[^`\n]*`", re.DOTALL)
# An optional single space (removed with a dropped marker), then a marker not glued to a word.
_MARKER = re.compile(r"(?P<lead> ?)(?<!\w)\[(?P<numbers>\d+(?:\s*,\s*\d+)*)\]")
_DECORATION = "\"'“”‘’*_.! \t\n"  # quotes, bold/italic marks, end punctuation


@dataclass(frozen=True)
class Citation:
    n: int
    chunk_id: str
    document_id: str
    label: str
    url: str | None
    page: int | None
    heading_path: list[str]

    def as_dict(self) -> dict:
        return asdict(self)


def _map_prose(text: str, replace: Callable[[re.Match], str]) -> str:
    """Apply `replace` to marker matches in the prose between code spans."""
    parts, last = [], 0
    for code in _CODE.finditer(text):
        parts.append(_MARKER.sub(replace, text[last : code.start()]))
        parts.append(code.group())
        last = code.end()
    parts.append(_MARKER.sub(replace, text[last:]))
    return "".join(parts)


def validate_citations(answer: str, chunks: Sequence[RetrievedChunk]) -> tuple[str, list[Citation]]:
    """The answer without invalid markers, and the citations in order of first appearance."""
    citations: dict[int, Citation] = {}

    def keep_valid(match: re.Match) -> str:
        numbers = [int(n) for n in re.findall(r"\d+", match["numbers"])]
        valid = [n for n in numbers if 1 <= n <= len(chunks)]
        for n in valid:
            if n not in citations:
                chunk = chunks[n - 1]
                citations[n] = Citation(
                    n=n,
                    chunk_id=chunk.chunk_id,
                    document_id=chunk.document_id,
                    label=chunk.source["label"],
                    url=chunk.source["url"],
                    page=chunk.source["page"],
                    heading_path=list(chunk.heading_path),
                )
        if not valid:
            return ""
        if valid == numbers:
            return match.group()
        return f"{match['lead']}[{', '.join(str(n) for n in valid)}]"

    cleaned = _map_prose(answer, keep_valid)
    return cleaned, list(citations.values())


def strip_markers(text: str) -> str:
    """`text` without any citation marker (for replaying earlier answers as history)."""
    return _map_prose(text, lambda _match: "")


def _normalize(text: str) -> str:
    return text.strip(_DECORATION).casefold()


def is_refusal(answer: str) -> bool:
    """True when the answer is exactly the refusal sentence (quotes, bold, case, end punctuation
    and stray citation markers aside)."""
    return _normalize(strip_markers(answer)) == _normalize(NOT_FOUND)
