from harness.textmatch import evidence_in, normalize

QUOTE = "the client retries a failed connection up to three times before raising an error"


def test_normalize_quotes_dashes_hyphen_breaks_markdown():
    assert normalize("The “retry” — inter-\nface  `Client`") == 'the "retry" - interface client'


def test_normalize_drops_emphasis():
    assert normalize("**Bold** and _italic_ text") == "bold and italic text"


def test_evidence_across_line_wrap():
    chunk = "...max_retries defaults to\n3 attempts..."

    assert evidence_in(chunk, "max_retries defaults to 3 attempts")


def test_absent_evidence_does_not_match():
    chunk = "...max_retries defaults to\n3 attempts..."

    assert not evidence_in(chunk, "defaults to 5 attempts")


def test_hyphenated_pdf_break_matches():
    chunk = "Each trans-\nport keeps its own connection pool."

    assert evidence_in(chunk, "each transport keeps its own connection pool")


def test_partial_quote_fuzzy_threshold():
    cut_70 = QUOTE[: int(len(QUOTE) * 0.7)]
    cut_40 = QUOTE[: int(len(QUOTE) * 0.4)]
    chunk_70 = f"unrelated preamble. {cut_70}"
    chunk_40 = f"unrelated preamble. {cut_40}"

    assert evidence_in(chunk_70, QUOTE)
    assert not evidence_in(chunk_70, QUOTE, fuzzy=False)
    assert not evidence_in(chunk_40, QUOTE)
