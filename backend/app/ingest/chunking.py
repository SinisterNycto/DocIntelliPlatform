"""Text → chunks: Markdown-aware, token-sized, with the heading path kept (phase 4).

The document is cut into Markdown blocks (paragraphs, whole code fences, whole tables) tagged with
the heading path they sit under, then blocks are packed into chunks of at most `max_tokens`
measured with the embedder's tokenizer. A chunk belongs to one section: sections never merge.
All pages of a PDF form one block stream, so sections span pages; a chunk's page is the page of
its first block. The heading path is not part of `text`; it is stored on the chunk and prepended
to the text that gets embedded (`ChunkDraft.embed_text`).
"""

import re
from collections.abc import Callable, Iterator
from dataclasses import dataclass

from langchain_text_splitters import RecursiveCharacterTextSplitter

from app.ingest.extract import ExtractedDoc

CountTokens = Callable[[str], int]
BLOCK_SEPARATOR = "\n\n"
PATH_SEPARATOR = " > "

# CommonMark: up to 3 spaces of indent (a tab is code, not a fence or heading); a backtick fence's
# info string has no backticks; a closing fence has no info string; a heading's closing `#`s need
# a space before them (`# C#` is the heading "C#").
_FENCE_OPEN = re.compile(r"^ {0,3}(`{3,}(?=[^`]*$)|~{3,})")
_FENCE_CLOSE = re.compile(r"^ {0,3}(`{3,}|~{3,})[ \t]*$")
_HEADING = re.compile(r"^ {0,3}(#{1,6})[ \t]+(.+?)(?:[ \t]+#+)?[ \t]*$")
_TABLE_LINE = re.compile(r"^\s*\|")


@dataclass(frozen=True)
class ChunkDraft:
    ordinal: int
    text: str
    page: int | None
    heading_path: tuple[str, ...] = ()
    token_count: int = 0
    overlap_chars: int = 0  # leading characters repeated from the previous chunk (with separator)

    def embed_text(self, headings: bool = True) -> str:
        if headings and self.heading_path:
            return f"{PATH_SEPARATOR.join(self.heading_path)}{BLOCK_SEPARATOR}{self.text}"
        return self.text


@dataclass(frozen=True)
class _Block:
    text: str
    page: int | None
    path: tuple[str, ...]
    section: int  # increments at every heading, so repeated heading text stays separate


class _Parser:
    """Walks Markdown lines, keeping the heading stack, and yields finished blocks."""

    def __init__(self):
        self.stack: list[tuple[int, str]] = []
        self.section = 0
        self.lines: list[str] = []
        self.is_table = False
        self.fence: str | None = None

    def flush(self, page: int | None) -> Iterator[_Block]:
        text = "\n".join(self.lines).strip("\n")
        if text.strip():
            yield _Block(text, page, tuple(t for _, t in self.stack), self.section)
        self.lines, self.is_table = [], False

    def feed(self, line: str, page: int | None) -> Iterator[_Block]:
        if self.fence is not None:
            self.lines.append(line)
            match = _FENCE_CLOSE.match(line)
            if (
                match
                and match.group(1)[0] == self.fence[0]
                and len(match.group(1)) >= len(self.fence)
            ):
                self.fence = None
                yield from self.flush(page)
            return
        opening, heading = _FENCE_OPEN.match(line), _HEADING.match(line)
        if opening:
            yield from self.flush(page)
            self.fence = opening.group(1)
            self.lines.append(line)
        elif heading:
            yield from self.flush(page)
            level = len(heading.group(1))
            while self.stack and self.stack[-1][0] >= level:
                self.stack.pop()
            self.stack.append((level, heading.group(2)))
            self.section += 1
        elif not line.strip():
            yield from self.flush(page)
        else:
            table_line = bool(_TABLE_LINE.match(line))
            if self.lines and table_line != self.is_table:
                yield from self.flush(page)
            self.is_table = table_line
            self.lines.append(line)


def _blocks(doc: ExtractedDoc) -> Iterator[_Block]:
    parser = _Parser()
    for page in doc.pages:
        for line in page.markdown.splitlines():
            yield from parser.feed(line, page.number)
        # A paragraph never continues across pages. A code fence does: the block is cut at the
        # page end, and the next page's lines stay code until the fence closes.
        yield from parser.flush(page.number)


def _pack(
    blocks: list[_Block],
    count_tokens: CountTokens,
    max_tokens: int,
    overlap_tokens: int,
    ordinal: int,
    reserve_heading_tokens: bool,
) -> list[ChunkDraft]:
    """Chunks for one section (all `blocks` share a heading path)."""
    path = blocks[0].path
    prefix_tokens = (
        count_tokens(PATH_SEPARATOR.join(path)) if path and reserve_heading_tokens else 0
    )
    budget = max(max_tokens - prefix_tokens, max_tokens // 2)
    splitter = RecursiveCharacterTextSplitter(
        chunk_size=budget,
        chunk_overlap=min(overlap_tokens, budget // 2),
        length_function=count_tokens,
    )

    # (text, page, whole): oversized blocks are split and never take part in block overlap.
    pieces: list[tuple[str, int | None, bool]] = []
    for block in blocks:
        if count_tokens(block.text) <= budget:
            pieces.append((block.text, block.page, True))
        else:
            pieces.extend(
                (t, block.page, False) for t in splitter.split_text(block.text) if t.strip()
            )

    drafts: list[ChunkDraft] = []
    current: list[tuple[str, int | None, bool]] = []
    carried = False  # current[0] is a block repeated from the previous chunk

    def emit() -> None:
        texts = [t for t, _, _ in current]
        text = BLOCK_SEPARATOR.join(texts)
        overlap = len(texts[0]) + len(BLOCK_SEPARATOR) if carried else 0
        drafts.append(
            ChunkDraft(
                ordinal=ordinal + len(drafts),
                text=text,
                page=current[0][1],
                heading_path=path,
                token_count=count_tokens(text),
                overlap_chars=overlap,
            )
        )

    for piece in pieces:
        joined = BLOCK_SEPARATOR.join([*(t for t, _, _ in current), piece[0]])
        if current and count_tokens(joined) > budget:
            emit()
            last = current[-1]
            repeat = (
                overlap_tokens > 0
                and last[2]
                and piece[2]
                and count_tokens(last[0]) <= overlap_tokens
                and count_tokens(BLOCK_SEPARATOR.join([last[0], piece[0]])) <= budget
            )
            current, carried = ([last] if repeat else []), bool(repeat)
        current.append(piece)
    if current and (not carried or len(current) > 1):
        emit()
    return drafts


def make_chunks(
    doc: ExtractedDoc,
    count_tokens: CountTokens,
    *,
    max_tokens: int,
    overlap_tokens: int = 0,
    reserve_heading_tokens: bool = True,
) -> list[ChunkDraft]:
    """Chunks of at most `max_tokens`.

    With `reserve_heading_tokens` (use it when the heading path is embedded) the heading path
    counts against the budget, down to half of it, so the embedded text stays within the limit.
    """
    sections: dict[int, list[_Block]] = {}
    for block in _blocks(doc):
        sections.setdefault(block.section, []).append(block)
    drafts: list[ChunkDraft] = []
    for blocks in sections.values():
        drafts.extend(
            _pack(
                blocks,
                count_tokens,
                max_tokens,
                overlap_tokens,
                len(drafts),
                reserve_heading_tokens,
            )
        )
    return drafts
