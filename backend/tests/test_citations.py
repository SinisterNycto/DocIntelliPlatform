import pytest

from app.rag.answer import NOT_FOUND
from app.rag.citations import Citation, is_refusal, strip_markers, validate_citations
from app.rag.retrieval import RetrievedChunk


def chunk(n: int, **kwargs) -> RetrievedChunk:
    return RetrievedChunk(
        chunk_id=f"doc{n}:1:0",
        document_id=f"doc{n}",
        text=f"text {n}",
        score=1.0,
        source={"label": f"label {n}", "url": f"https://x.dev/{n}", "page": n},
        **kwargs,
    )


CHUNKS = [chunk(1), chunk(2), chunk(3)]


def numbers(citations: list[Citation]) -> list[int]:
    return [c.n for c in citations]


def test_valid_markers_become_citations_in_order_of_first_appearance():
    answer = "Pool limit is 20 [2][3]. Timeout is five seconds [1]."

    cleaned, citations = validate_citations(answer, CHUNKS)

    assert cleaned == answer
    assert numbers(citations) == [2, 3, 1]
    assert citations[0] == Citation(
        n=2,
        chunk_id="doc2:1:0",
        document_id="doc2",
        label="label 2",
        url="https://x.dev/2",
        page=2,
        heading_path=[],
    )


def test_a_citation_keeps_the_section_of_its_passage():
    chunks = [chunk(1, heading_path=("Timeouts", "Setting timeouts")), chunk(2)]

    _, citations = validate_citations("One [1]. Two [2].", chunks)

    assert [c.heading_path for c in citations] == [["Timeouts", "Setting timeouts"], []]


def test_marker_groups_are_read():
    cleaned, citations = validate_citations("Both apply [1, 3].", CHUNKS)

    assert cleaned == "Both apply [1, 3]."
    assert numbers(citations) == [1, 3]


def test_out_of_range_markers_are_dropped_from_text_and_citations():
    cleaned, citations = validate_citations("Wrong [0] and wrong [9], right [2].", CHUNKS)

    assert cleaned == "Wrong and wrong, right [2]."
    assert numbers(citations) == [2]


def test_a_group_keeps_only_its_valid_numbers():
    cleaned, citations = validate_citations("Mixed [2, 9].", CHUNKS)

    assert cleaned == "Mixed [2]."
    assert numbers(citations) == [2]


def test_repeated_marker_is_one_citation():
    cleaned, citations = validate_citations("One [1] two [1] three [1][1].", CHUNKS)

    assert numbers(citations) == [1]
    assert cleaned.count("[1]") == 4  # the text keeps every valid marker


def test_markers_in_code_and_glued_to_identifiers_are_left_alone():
    answer = "Use `a[1]` or arr[1] and\n```python\nx = items[2]\n```\nthen [2]."

    cleaned, citations = validate_citations(answer, CHUNKS)

    assert cleaned == answer
    assert numbers(citations) == [2]


def test_out_of_range_look_alikes_in_code_are_not_deleted():
    answer = "Index with `rows[9]` and rows[7]."

    cleaned, citations = validate_citations(answer, CHUNKS)

    assert cleaned == answer and citations == []


def test_a_marker_after_punctuation_counts():
    _, citations = validate_citations("Done.[1] Also (see below)[2]", CHUNKS)

    assert numbers(citations) == [1, 2]


def test_no_markers_means_no_citations():
    assert validate_citations("Plain answer.", CHUNKS) == ("Plain answer.", [])


def test_strip_markers_removes_every_marker_outside_code():
    text = "Timeout is 5 s [1]. Pool is 20 [12][3]. Keep `a[1]` and arr[1]."

    assert strip_markers(text) == "Timeout is 5 s. Pool is 20. Keep `a[1]` and arr[1]."


@pytest.mark.parametrize(
    "answer",
    [
        NOT_FOUND,
        f'"{NOT_FOUND}"',
        f"  {NOT_FOUND}\n",
        NOT_FOUND.rstrip("."),
        NOT_FOUND.upper(),
        f"“{NOT_FOUND}”",
        f"{NOT_FOUND} [1]",
        f'"{NOT_FOUND.rstrip(".")}".',
        f"**{NOT_FOUND}**",
        NOT_FOUND.rstrip(".") + "!",
    ],
)
def test_refusal_variants_are_recognised(answer):
    assert is_refusal(answer)


@pytest.mark.parametrize(
    "answer",
    [
        "The timeout was not found to be configurable, but the default is 5 seconds [1].",
        f"{NOT_FOUND} However, see the pool section.",
        "",
    ],
)
def test_other_text_is_not_a_refusal(answer):
    assert not is_refusal(answer)
