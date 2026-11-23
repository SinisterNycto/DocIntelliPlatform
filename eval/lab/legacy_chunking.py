"""The v1/phase 3 chunker, kept here so the lab can always reproduce the baseline:
1000 characters, 200 overlap, PDFs split per page."""

from dataclasses import dataclass

from app.ingest.extract import ExtractedDoc
from langchain_text_splitters import RecursiveCharacterTextSplitter

CHUNK_SIZE = 1000
CHUNK_OVERLAP = 200


@dataclass(frozen=True)
class LegacyChunk:
    ordinal: int
    text: str
    page: int | None


def make_chunks(doc: ExtractedDoc) -> list[LegacyChunk]:
    splitter = RecursiveCharacterTextSplitter(chunk_size=CHUNK_SIZE, chunk_overlap=CHUNK_OVERLAP)
    pieces = [
        (page.number, text)
        for page in doc.pages
        for text in splitter.split_text(page.markdown)
        if text.strip()
    ]
    return [LegacyChunk(ordinal=n, text=text, page=page) for n, (page, text) in enumerate(pieces)]
