"""Text → chunks. Phase 3 keeps v1's chunker exactly (1000 characters, 200 overlap, PDFs split
per page) so the eval compares data layers, not chunking. Phase 4 measures alternatives."""

from dataclasses import dataclass

from langchain_text_splitters import RecursiveCharacterTextSplitter

from app.ingest.extract import ExtractedDoc

CHUNK_SIZE = 1000
CHUNK_OVERLAP = 200


@dataclass(frozen=True)
class ChunkDraft:
    ordinal: int
    text: str
    page: int | None


def split_text(text: str, size: int = CHUNK_SIZE, overlap: int = CHUNK_OVERLAP) -> list[str]:
    return RecursiveCharacterTextSplitter(chunk_size=size, chunk_overlap=overlap).split_text(text)


def make_chunks(doc: ExtractedDoc) -> list[ChunkDraft]:
    pieces = [
        (page.number, text)
        for page in doc.pages
        for text in split_text(page.markdown)
        if text.strip()
    ]
    return [ChunkDraft(ordinal=n, text=text, page=page) for n, (page, text) in enumerate(pieces)]
