"""Raw bytes → Markdown: trafilatura for HTML, docling for PDFs, passthrough for Markdown/text."""

import hashlib
import io
import re
import threading
from dataclasses import dataclass
from functools import cache
from urllib.parse import urlsplit

from app.core.config import settings

_PDF_MAGIC = b"%PDF-"
_HTML_TYPES = {"text/html", "application/xhtml+xml"}
_TEXT_TYPES = {"text/markdown", "text/x-markdown", "text/plain", "text/x-rst"}
_TEXT_SUFFIXES = (".md", ".mdx", ".markdown", ".rst", ".txt")
_GENERIC_TYPES = {"application/octet-stream", "binary/octet-stream"}
_FIRST_H1 = re.compile(r"^#[ \t]+(.+?)[ \t#]*$", re.MULTILINE)


class UnsupportedContent(Exception):
    """A content type we can't turn into text."""


@dataclass(frozen=True)
class ExtractedPage:
    number: int | None  # 1-based page number for PDFs, None otherwise
    markdown: str


@dataclass(frozen=True)
class ExtractedDoc:
    title: str | None
    pages: list[ExtractedPage]

    @property
    def markdown(self) -> str:
        return "\n\n".join(page.markdown for page in self.pages)


def text_hash(extracted: ExtractedDoc) -> str:
    """Hash of what a document says (D28): its title and Markdown, minus whitespace noise.

    Trailing whitespace on each line and runs of blank lines don't count, so a page whose markup
    changed but whose text did not hashes the same.
    """
    lines = (line.rstrip() for line in extracted.markdown.splitlines())
    body = re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()
    return hashlib.sha256(f"{extracted.title or ''}\n\n{body}".encode()).hexdigest()


def extract(raw: bytes, content_type: str, uri: str) -> ExtractedDoc:
    content_type = content_type.split(";", 1)[0].strip().lower()
    if content_type == "application/pdf" or raw.startswith(_PDF_MAGIC):
        return _extract_pdf(raw)
    if content_type in _HTML_TYPES:  # before the suffix: GitHub's blob/.../README.md is HTML
        return _extract_html(raw)
    if content_type in _TEXT_TYPES:
        return _extract_text(raw)
    # The URL's suffix decides only when the server's type says nothing more specific.
    path = urlsplit(uri).path.lower() if "://" in uri else uri.lower()
    generic = not content_type or content_type in _GENERIC_TYPES or content_type.startswith("text/")
    if generic and path.endswith(_TEXT_SUFFIXES):
        return _extract_text(raw)
    raise UnsupportedContent(f"unsupported content type {content_type or 'unknown'!r}")


def _extract_text(raw: bytes) -> ExtractedDoc:
    text = raw.decode("utf-8-sig", errors="replace")
    heading = _FIRST_H1.search(text)
    return ExtractedDoc(
        title=heading.group(1) if heading else None, pages=[ExtractedPage(None, text)]
    )


def _extract_html(raw: bytes) -> ExtractedDoc:
    import trafilatura

    html = raw.decode("utf-8", errors="replace")
    markdown = trafilatura.extract(
        html, output_format="markdown", include_tables=True, include_links=False
    )
    metadata = trafilatura.extract_metadata(html)
    title = metadata.title if metadata and metadata.title else None
    return ExtractedDoc(title=title, pages=[ExtractedPage(None, markdown or "")])


_converter_lock = threading.Lock()


@cache
def _pdf_converter():
    """Built once per process: loading docling's models costs ~2 s (spike report §1)."""
    from docling.datamodel.base_models import InputFormat
    from docling.datamodel.pipeline_options import PdfPipelineOptions
    from docling.document_converter import DocumentConverter, PdfFormatOption

    options = PdfPipelineOptions(do_ocr=False, do_table_structure=True)
    if settings.DOCLING_ARTIFACTS_PATH:
        options.artifacts_path = settings.DOCLING_ARTIFACTS_PATH
    return DocumentConverter(
        format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=options)}
    )


def _extract_pdf(raw: bytes) -> ExtractedDoc:
    from docling.datamodel.base_models import DocumentStream

    source = DocumentStream(name="document.pdf", stream=io.BytesIO(raw))
    with _converter_lock:
        result = _pdf_converter().convert(source)
    document = result.document
    pages = [
        ExtractedPage(number, document.export_to_markdown(page_no=number))
        for number in sorted(document.pages)
    ]
    return ExtractedDoc(title=None, pages=pages)
