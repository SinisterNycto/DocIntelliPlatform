"""Render the fictional handbook's Markdown to PDF (byte-deterministic).

v1 only ingests URLs and PDFs, and the handbook isn't published anywhere, so it is
uploaded as PDFs. The Markdown stays the source of truth and the label snapshot;
tests assert each committed PDF equals render(<its markdown>).

Usage (from eval/): python -m tools.render_handbook
"""

import io
import re
from html import escape
from pathlib import Path

from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Paragraph, Preformatted, SimpleDocTemplate, Spacer

HANDBOOK = Path(__file__).resolve().parent.parent / "corpora" / "handbook"
_BOLD = re.compile(r"\*\*(.+?)\*\*")
_CODE = re.compile(r"`([^`]+)`")
_NUMBERED = re.compile(r"^(\d+)\.\s+(.*)")


def _inline(text: str) -> str:
    text = escape(text, quote=False)
    text = _BOLD.sub(r"<b>\1</b>", text)
    return _CODE.sub(r'<font face="Courier">\1</font>', text)


def render(markdown: str) -> bytes:
    styles = getSampleStyleSheet()
    heading = {1: styles["Title"], 2: styles["Heading2"], 3: styles["Heading3"]}
    body, code = styles["BodyText"], styles["Code"]
    story: list = []
    title = "Pellucid Owl Systems"
    paragraph: list[str] = []

    def flush() -> None:
        if paragraph:
            story.append(Paragraph(_inline(" ".join(paragraph)), body))
            paragraph.clear()

    lines = iter(markdown.splitlines())
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("```"):
            flush()
            block = []
            for inner in lines:
                if inner.strip().startswith("```"):
                    break
                block.append(inner)
            story.append(Preformatted("\n".join(block), code))
        elif stripped.startswith("#"):
            flush()
            level = len(stripped) - len(stripped.lstrip("#"))
            text = stripped[level:].strip()
            if level == 1:
                title = text
            story.append(Paragraph(_inline(text), heading[min(level, 3)]))
        elif stripped.startswith("- "):
            flush()
            story.append(Paragraph(_inline(stripped[2:]), body, bulletText="•"))
        elif match := _NUMBERED.match(stripped):
            flush()
            story.append(Paragraph(_inline(match[2]), body, bulletText=f"{match[1]}."))
        elif not stripped:
            flush()
            story.append(Spacer(1, 4))
        else:
            paragraph.append(stripped)
    flush()

    buffer = io.BytesIO()
    doc = SimpleDocTemplate(
        buffer, pagesize=A4, invariant=True, title=title, author="Pellucid Owl Systems"
    )
    doc.build(story)
    return buffer.getvalue()


def main() -> None:
    out_dir = HANDBOOK / "pdf"
    out_dir.mkdir(exist_ok=True)
    for source in sorted(HANDBOOK.glob("*.md")):
        target = out_dir / f"{source.stem}.pdf"
        target.write_bytes(render(source.read_text()))
        print(f"wrote {target.relative_to(HANDBOOK.parent.parent)}")


if __name__ == "__main__":
    main()
