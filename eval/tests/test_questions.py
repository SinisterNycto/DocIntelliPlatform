from collections import Counter
from pathlib import Path

import pytest

from harness.dataset import load_items, load_manifest
from harness.textmatch import evidence_in, normalize

EVAL_DIR = Path(__file__).resolve().parent.parent
ITEMS = load_items(EVAL_DIR / "datasets" / "questions.jsonl")
MANIFEST = load_manifest(EVAL_DIR / "corpora" / "manifest.json")
DOC_CORPUS = {doc.doc: corpus.name for corpus in MANIFEST for doc in corpus.docs}
SNAPSHOT = {
    doc.doc: (EVAL_DIR / "corpora" / doc.snapshot).read_text()
    for corpus in MANIFEST
    for doc in corpus.docs
}
EXPECTED_PER_CORPUS = {"single_hop": 14, "multi_hop": 6, "unanswerable": 5, "multi_turn": 5}


def test_counts_per_corpus_and_type():
    counts = Counter((item.corpus, item.type) for item in ITEMS)
    expected = {
        (corpus.name, kind): n for corpus in MANIFEST for kind, n in EXPECTED_PER_CORPUS.items()
    }
    assert dict(counts) == expected
    assert len(ITEMS) == 90


def test_ids_follow_convention():
    for item in ITEMS:
        assert item.id.startswith(f"{item.corpus}-{item.type}-"), item.id


@pytest.mark.parametrize("item", [i for i in ITEMS if i.evidence], ids=lambda i: i.id)
def test_evidence_is_verbatim_in_its_corpus(item):
    for evidence in item.evidence:
        assert DOC_CORPUS.get(evidence.doc) == item.corpus, evidence.doc
        words = len(evidence.quote.split())
        assert 6 <= words <= 40, f"{words} words: {evidence.quote}"
        assert evidence_in(SNAPSHOT[evidence.doc], evidence.quote, fuzzy=False), evidence.quote


@pytest.mark.parametrize("item", [i for i in ITEMS if i.type == "unanswerable"], ids=lambda i: i.id)
def test_unanswerable_terms_absent_from_corpus(item):
    assert item.absent_terms
    corpus_text = " ".join(
        normalize(text) for doc, text in SNAPSHOT.items() if DOC_CORPUS[doc] == item.corpus
    )
    for term in item.absent_terms:
        assert normalize(term) not in corpus_text, term


@pytest.mark.parametrize("item", [i for i in ITEMS if i.type == "multi_hop"], ids=lambda i: i.id)
def test_multi_hop_evidence_is_distinct(item):
    quotes = [normalize(e.quote) for e in item.evidence]
    assert len(set(quotes)) == len(quotes)
