from app.ingest.chunking import ChunkDraft, make_chunks, split_text
from app.ingest.extract import ExtractedDoc, ExtractedPage

WORDS = [f"word{i}" for i in range(600)]


def test_split_respects_size_and_overlap():
    text = " ".join(WORDS)  # one long paragraph, ~4,700 chars

    chunks = split_text(text, size=1000, overlap=200)

    assert len(chunks) > 4
    assert all(len(c) <= 1000 for c in chunks)
    for left, right in zip(chunks, chunks[1:], strict=False):
        shared = set(left.split()) & set(right.split())
        assert shared, "consecutive chunks should overlap"
        assert sum(len(w) + 1 for w in shared) <= 200 + 10
    seen = [w for c in chunks for w in c.split()]
    assert sorted(set(seen), key=WORDS.index) == WORDS


def test_split_prefers_paragraph_breaks():
    first, second = "a" * 600, "b" * 600

    assert split_text(f"{first}\n\n{second}") == [first, second]


def test_make_chunks_keeps_pages():
    doc = ExtractedDoc(
        title="Manual",
        pages=[
            ExtractedPage(1, " ".join(WORDS[:300])),
            ExtractedPage(2, "   \n\n  "),
            ExtractedPage(3, "Short final page."),
        ],
    )

    chunks = make_chunks(doc)

    assert [c.ordinal for c in chunks] == list(range(len(chunks)))
    assert {c.page for c in chunks} == {1, 3}
    assert chunks[-1] == ChunkDraft(ordinal=len(chunks) - 1, text="Short final page.", page=3)
    assert all(c.text.strip() for c in chunks)


def test_make_chunks_of_empty_doc_is_empty():
    assert make_chunks(ExtractedDoc(title=None, pages=[ExtractedPage(None, "  \n ")])) == []
