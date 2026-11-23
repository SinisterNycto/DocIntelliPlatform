from app.ingest.chunking import ChunkDraft, make_chunks
from app.ingest.extract import ExtractedDoc, ExtractedPage


def count(text: str) -> int:
    """One token per whitespace-separated word: easy to reason about in assertions."""
    return len(text.split())


def md(*pages: str) -> ExtractedDoc:
    return ExtractedDoc(
        title=None,
        pages=[ExtractedPage(n if len(pages) > 1 else None, p) for n, p in enumerate(pages, 1)],
    )


def words(n: int, prefix: str = "w") -> str:
    return " ".join(f"{prefix}{i}" for i in range(n))


def test_heading_path_and_body():
    chunks = make_chunks(md("# A\n\nintro\n\n## B\n\nbody"), count, max_tokens=50)

    assert [(c.heading_path, c.text) for c in chunks] == [(("A",), "intro"), (("A", "B"), "body")]
    assert all("# " not in c.text for c in chunks)
    assert [c.ordinal for c in chunks] == [0, 1]


def test_code_fence_stays_whole():
    fence = "```python\nx = 1\n\ny = 2\n```"  # 8 tokens, with a blank line inside
    doc = md(f"# A\n\n{words(5, 'b')}\n\n{fence}\n\n{words(5, 'a')}")

    chunks = make_chunks(doc, count, max_tokens=10)

    assert any(c.text == fence for c in chunks)


def test_oversized_block_is_split_within_budget():
    table = "\n".join(f"| c{i} | d{i} |" for i in range(60))  # one table block, 240 tokens
    paragraph = words(100)  # one paragraph block
    doc = md(f"{table}\n\n{paragraph}")

    chunks = make_chunks(doc, count, max_tokens=20)

    assert len(chunks) > 10
    assert all(c.text.strip() and c.token_count <= 20 for c in chunks)
    assert "".join("".join(c.text.split()) for c in chunks) == "".join(
        f"{table} {paragraph}".split()
    )  # nothing lost


def test_no_headings_document():
    chunks = make_chunks(md("para one\n\npara two"), count, max_tokens=50)

    assert [(c.heading_path, c.text) for c in chunks] == [((), "para one\n\npara two")]


def test_heading_without_body_is_dropped():
    chunks = make_chunks(md("# A\n\n## B\n\nbody"), count, max_tokens=50)
    assert [c.heading_path for c in chunks] == [("A", "B")]
    assert make_chunks(md("# Only a heading"), count, max_tokens=50) == []


def test_repeated_heading_text_makes_separate_sections():
    chunks = make_chunks(md("# T\n\n## Same\n\none\n\n## Same\n\ntwo"), count, max_tokens=50)

    assert [c.text for c in chunks] == ["one", "two"]


def test_long_heading_path_shrinks_the_body_budget():
    heading = words(6, "h")
    doc = md(f"# {heading}\n\n{words(40)}")

    chunks = make_chunks(doc, count, max_tokens=20)

    assert len(chunks) > 2
    assert all(count(c.embed_text()) <= 20 for c in chunks)


def test_heading_longer_than_the_budget_keeps_half_the_budget_for_the_body():
    doc = md(f"# {words(30, 'h')}\n\n{words(40)}")

    chunks = make_chunks(doc, count, max_tokens=20)

    assert chunks and all(c.token_count <= 10 for c in chunks)


def test_embed_text_prefixes_the_heading_path():
    draft = ChunkDraft(ordinal=0, text="body", page=None, heading_path=("A", "B"))

    assert draft.embed_text() == "A > B\n\nbody"
    assert draft.embed_text(headings=False) == "body"
    assert ChunkDraft(ordinal=0, text="body", page=None).embed_text() == "body"


def test_page_is_the_first_blocks_page_and_sections_span_pages():
    doc = md("# Intro\n\nalpha", "beta\n\n## Next\n\ngamma")

    chunks = make_chunks(doc, count, max_tokens=50)

    assert [(c.page, c.heading_path, c.text) for c in chunks] == [
        (1, ("Intro",), "alpha\n\nbeta"),
        (2, ("Intro", "Next"), "gamma"),
    ]


def test_overlap_repeats_previous_block():
    blocks = [words(5, f"b{i}x") for i in range(4)]
    doc = md("\n\n".join(blocks))

    chunks = make_chunks(doc, count, max_tokens=12, overlap_tokens=6)

    assert len(chunks) == 3
    assert chunks[0].overlap_chars == 0
    assert chunks[1].text.startswith(blocks[1])
    assert chunks[1].text[chunks[1].overlap_chars :].startswith(blocks[2])
    assert chunks[2].text[chunks[2].overlap_chars :] == blocks[3]


def test_no_overlap_by_default():
    blocks = [words(5, f"b{i}x") for i in range(4)]

    chunks = make_chunks(md("\n\n".join(blocks)), count, max_tokens=12)

    assert [c.text for c in chunks] == [
        f"{blocks[0]}\n\n{blocks[1]}",
        f"{blocks[2]}\n\n{blocks[3]}",
    ]
    assert all(c.overlap_chars == 0 for c in chunks)


def test_empty_document_is_empty():
    assert make_chunks(md("  \n "), count, max_tokens=50) == []


def test_heading_tokens_are_not_reserved_when_headings_are_not_embedded():
    doc = md(f"# {words(6, 'h')}\n\n{words(40)}")

    reserved = make_chunks(doc, count, max_tokens=20)
    full = make_chunks(doc, count, max_tokens=20, reserve_heading_tokens=False)

    assert max(c.token_count for c in reserved) == 14  # 20 minus the 6 heading tokens
    assert max(c.token_count for c in full) == 20
    assert len(full) < len(reserved)


def test_a_code_fence_can_span_a_page_break():
    doc = md("# T\n\n```bash\nline1\n", "# install deps\npip install x\n```\n\ntext after")

    chunks = make_chunks(doc, count, max_tokens=50)

    assert {c.heading_path for c in chunks} == {("T",)}  # the shell comment is not a heading
    text = "\n".join(c.text for c in chunks)
    assert "```bash" in text and "# install deps" in text and text.endswith("text after")


def test_triple_backticks_inside_a_line_do_not_open_a_fence():
    chunks = make_chunks(md("# A\n\n```code``` is inline\n\n# B\n\nbody"), count, max_tokens=50)

    assert [(c.heading_path, c.text) for c in chunks] == [
        (("A",), "```code``` is inline"),
        (("B",), "body"),
    ]


def test_a_closing_fence_has_no_info_string():
    doc = md("# A\n\n```py\nx = 1\n```py\n# not a heading\n```\n\nafter")

    chunks = make_chunks(doc, count, max_tokens=50)

    assert {c.heading_path for c in chunks} == {("A",)}  # the ```py line did not close the fence


def test_tab_indented_hash_is_code_not_a_heading():
    chunks = make_chunks(md("# A\n\n\t# not a heading\n\ntext"), count, max_tokens=50)

    assert [c.heading_path for c in chunks] == [("A",)]
    assert "# not a heading" in chunks[0].text


def test_heading_text_keeps_a_hash_that_belongs_to_it():
    assert make_chunks(md("# C#\n\nbody"), count, max_tokens=50)[0].heading_path == ("C#",)
    assert make_chunks(md("# Title #\n\nbody"), count, max_tokens=50)[0].heading_path == ("Title",)
    assert make_chunks(md("## Notes ##  \n\nbody"), count, max_tokens=50)[0].heading_path == (
        "Notes",
    )
