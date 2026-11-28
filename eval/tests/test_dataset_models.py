import json
from datetime import datetime

import pytest
from app.tools.export_feedback import draft_item
from pydantic import ValidationError

from harness.dataset import Item, load_items, load_manifest

EVIDENCE = [{"doc": "d1", "quote": "some quote"}]


def item(**overrides):
    base = {
        "id": "c-single_hop-01",
        "corpus": "c",
        "type": "single_hop",
        "turns": ["what?"],
        "standalone": "what?",
        "answer": "this.",
        "evidence": EVIDENCE,
    }
    return {**base, **overrides}


def test_valid_items():
    Item(**item())
    Item(**item(type="unanswerable", answer=None, evidence=[], absent_terms=["dental"]))
    Item(**item(type="multi_turn", turns=["a?", "and b?"], standalone="a and b?"))
    Item(**item(type="multi_hop", evidence=EVIDENCE * 2))


@pytest.mark.parametrize(
    "bad",
    [
        item(type="unanswerable", answer=None),  # has evidence
        item(type="unanswerable", evidence=[]),  # has an answer
        item(answer=None, evidence=[]),  # answerable without evidence
        item(type="multi_turn"),  # one turn
        item(turns=["a?", "b?"]),  # single-hop with two turns
        item(standalone="something else?"),  # single-hop standalone != turn
        item(type="multi_hop"),  # one evidence
        item(turns=[]),
    ],
)
def test_invalid_items(bad):
    with pytest.raises(ValidationError):
        Item(**bad)


@pytest.mark.parametrize("turns", [["what?"], ["a?", "and b?"]])
def test_draft_candidate_is_not_a_valid_item(tmp_path, turns):
    """A line of `make feedback-export` is refused until a human finishes it (D29)."""
    answer = {
        "_id": "670000000000000000000001",
        "content": "a bad answer",
        "citations": [{"label": "guide.md"}],
        "feedback": {"rating": "down", "comment": "wrong", "at": datetime(2026, 11, 20)},
    }
    line = draft_item(answer, turns, None, "c")
    path = tmp_path / "candidates.jsonl"
    path.write_text(json.dumps(line) + "\n")

    with pytest.raises(ValidationError):
        Item(**line)
    with pytest.raises(ValidationError):
        load_items(path)

    # Removing `draft` is not enough: the answer and evidence quotes are still missing.
    without_draft = {key: value for key, value in line.items() if key != "draft"}
    with pytest.raises(ValidationError):
        Item(**without_draft)
    Item(**{**without_draft, "answer": "this.", "evidence": EVIDENCE})


def test_load_items_rejects_duplicate_ids(tmp_path):
    path = tmp_path / "q.jsonl"
    path.write_text("\n".join(json.dumps(item()) for _ in range(2)) + "\n")

    with pytest.raises(ValueError, match="duplicate"):
        load_items(path)


def test_load_items_skips_blank_lines(tmp_path):
    path = tmp_path / "q.jsonl"
    path.write_text(json.dumps(item()) + "\n\n")

    assert [i.id for i in load_items(path)] == ["c-single_hop-01"]


def test_load_manifest(tmp_path):
    path = tmp_path / "manifest.json"
    path.write_text(
        json.dumps(
            {
                "corpora": [
                    {
                        "name": "c",
                        "docs": [
                            {
                                "doc": "d1",
                                "kind": "pdf",
                                "location": "c/d1.pdf",
                                "filename": "d1.pdf",
                                "snapshot": "c/d1.md",
                            }
                        ],
                    }
                ]
            }
        )
    )

    corpora = load_manifest(path)

    assert corpora[0].docs[0].filename == "d1.pdf"
    assert corpora[0].docs[0].sha256 is None
