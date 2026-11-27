"""Hand-built items, manifest and run records shared by report/judge tests."""

from harness.dataset import Corpus, CorpusDoc, Item

MANIFEST = [
    Corpus(
        name="c",
        docs=[
            CorpusDoc(
                doc="oncall",
                kind="pdf",
                location="c/oncall.pdf",
                filename="handbook-oncall.pdf",
                snapshot="c/oncall.md",
            ),
            CorpusDoc(
                doc="web",
                kind="url",
                location="https://x.dev/page.md",
                snapshot="c/page.md",
            ),
        ],
    )
]

FILLER = "nothing relevant here"


def make_item(item_id, type_="single_hop", evidence=(("oncall", "alpha fact"),), **extra):
    data = {
        "id": item_id,
        "corpus": "c",
        "type": type_,
        "turns": ["q?"],
        "standalone": "q?",
        "answer": "ref.",
        "evidence": [{"doc": d, "quote": q} for d, q in evidence],
    }
    if type_ == "unanswerable":
        data.update(answer=None, evidence=[], absent_terms=["dental"])
    return Item(**{**data, **extra})


def make_record(
    item,
    texts,
    *,
    refused=False,
    label="correct",
    sources=(),
    claims=None,
    error=None,
    search_latency=0.1,
    chat_latency=1.0,
    ttft=None,
    contexts=None,
    citations=None,
    grounded=None,
):
    results = [{"rank": n, "text": t, "source": {}} for n, t in enumerate(texts, start=1)]
    judge = {
        "correctness": {"label": label, "is_refusal": refused, "reason": ""},
        "faithfulness": None if refused else {"claims": claims or []},
    }
    record = {
        "item_id": item.id,
        "corpus": item.corpus,
        "type": item.type,
        "search": {"query": item.standalone, "results": results, "latency_s": search_latency},
        "turns": [
            {
                "question": item.turns[-1],
                "answer": "not found" if refused else "an answer",
                "sources": list(sources),
                "contexts": [{"text": t, "source": {}} for t in (contexts or texts[:5])],
                "citations": list(citations or []),
                "grounded": grounded,
                "latency_s": chat_latency,
                **({"ttft_s": ttft} if ttft is not None else {}),
            }
        ],
        "error": error,
    }
    if error is None:
        record["judge"] = judge
    return record
