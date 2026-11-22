import io

import pytest

from app.ingest.extract import ExtractedDoc, ExtractedPage, UnsupportedContent, extract

ARTICLE = b"""<!doctype html>
<html><head><title>Transports | httpx</title></head>
<body>
<nav><a href="/">Home</a> <a href="/api">API</a> <a href="/about">About us</a></nav>
<main><article>
<h1>Transports</h1>
<p>HTTPX's Client also accepts a transport argument. This argument allows you to provide a
custom Transport object that will be used to perform the actual sending of the requests.</p>
<p>For example, the number of connection retries can be configured on the transport, which is
useful when you need to retry on connection errors but not on other failures.</p>
<h2>Mounting transports</h2>
<p>You can also mount transports against given schemes or domains, to control which transport
an outgoing request should be routed via, with the same style used for specifying proxy routing.</p>
</article></main>
<footer>Copyright 2026 Example Corp. All rights reserved. Privacy policy. Cookie settings.</footer>
</body></html>"""


def test_html_extracts_main_text():
    doc = extract(ARTICLE, "text/html", "https://www.python-httpx.org/advanced/transports/")

    assert "number of connection retries can be configured" in doc.markdown
    assert "All rights reserved" not in doc.markdown
    assert doc.title == "Transports"  # trafilatura drops the " | site" suffix
    assert [p.number for p in doc.pages] == [None]


def test_raw_markdown_passthrough():
    raw = b"\xef\xbb\xbf# Clients\n\nUse a `Client` for connection pooling.\n"

    doc = extract(
        raw, "text/plain", "https://raw.githubusercontent.com/encode/httpx/x/docs/clients.md"
    )

    assert doc.title == "Clients"
    assert doc.markdown == "# Clients\n\nUse a `Client` for connection pooling.\n"


def test_markdown_content_type_without_md_extension():
    doc = extract(b"Plain *markdown* body", "text/markdown", "https://docs.example.com/page")

    assert doc.markdown == "Plain *markdown* body"
    assert doc.title is None


def test_invalid_utf8_is_replaced_not_fatal():
    doc = extract(b"caf\xe9 menu", "text/plain", "https://docs.example.com/menu.txt")

    assert doc.markdown == "caf� menu"


def test_unsupported_type():
    with pytest.raises(UnsupportedContent):
        extract(b"\x89PNG\r\n", "image/png", "https://docs.example.com/logo.png")


def test_markdown_property_joins_pages():
    doc = ExtractedDoc(title=None, pages=[ExtractedPage(1, "one"), ExtractedPage(2, "two")])

    assert doc.markdown == "one\n\ntwo"


def _two_page_pdf() -> bytes:
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas

    buffer = io.BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=A4)
    pdf.drawString(72, 750, "The on-call engineer acknowledges pages within ten minutes.")
    pdf.showPage()
    pdf.drawString(72, 750, "Escalate to the incident commander after thirty minutes.")
    pdf.showPage()
    pdf.save()
    return buffer.getvalue()


@pytest.mark.docling
def test_pdf_pages():
    # Served as octet-stream: the %PDF- magic decides, not the header.
    doc = extract(_two_page_pdf(), "application/octet-stream", "upload:oncall.pdf")

    assert [p.number for p in doc.pages] == [1, 2]
    assert "acknowledges pages within ten minutes" in doc.pages[0].markdown
    assert "incident commander" in doc.pages[1].markdown


def test_html_content_type_wins_over_md_suffix():
    # e.g. github.com/<org>/<repo>/blob/main/README.md is an HTML page
    doc = extract(ARTICLE, "text/html", "https://github.com/encode/httpx/blob/master/README.md")

    assert "<p>" not in doc.markdown
    assert "number of connection retries can be configured" in doc.markdown


def test_binary_content_type_wins_over_md_suffix():
    with pytest.raises(UnsupportedContent):
        extract(b"\x89PNG\r\n", "image/png", "https://docs.example.com/diagram.md")


def test_md_suffix_decides_for_generic_types():
    raw = b"# Notes\n\nbody"

    assert extract(raw, "application/octet-stream", "https://x.dev/notes.md").title == "Notes"
    assert extract(raw, "", "https://x.dev/notes.rst").markdown == "# Notes\n\nbody"
