import json

import pytest

from harness.dataset import Corpus, CorpusDoc, Item
from harness.setup import SetupError, setup, teardown
from tests.fake_api import FakeApi
from tests.test_client import make_client

CORPORA = [
    Corpus(
        name="c",
        docs=[
            CorpusDoc(doc="web", kind="url", location="https://x.dev/a.md", snapshot="c/a.md"),
            CorpusDoc(
                doc="pdf",
                kind="pdf",
                location="c/b.pdf",
                filename="b.pdf",
                snapshot="c/b.md",
            ),
        ],
    )
]
ITEMS = [
    Item(
        id="c-unanswerable-01",
        corpus="c",
        type="unanswerable",
        turns=["dental?"],
        standalone="dental?",
        answer=None,
        evidence=[],
        absent_terms=["dental"],
    ),
    Item(
        id="c-single_hop-01",
        corpus="c",
        type="single_hop",
        turns=["probe question?"],
        standalone="probe question?",
        answer="a",
        evidence=[{"doc": "web", "quote": "some quote"}],
    ),
]


class Clock:
    def __init__(self):
        self.now = 0.0
        self.sleeps = []

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.now += seconds

    def __call__(self):
        return self.now


@pytest.fixture
def corpora_dir(tmp_path):
    (tmp_path / "corpora" / "c").mkdir(parents=True)
    (tmp_path / "corpora" / "c" / "b.pdf").write_bytes(b"%PDF-1.4")
    return tmp_path / "corpora"


FILENAMES = ["https://x.dev/a.md", "b.pdf"]


def docs(*statuses, error=None):
    return [
        {
            "id": f"d{n}",
            "filename": name,
            "status": status,
            "error": {"code": "x", "message": error} if error else None,
        }
        for n, (name, status) in enumerate(zip(FILENAMES, statuses, strict=True))
    ]


def ingest_api(document_states, search_states):
    """Documents and search results advance one state per poll."""
    doc_polls, search_polls = iter(document_states), iter(search_states)
    last = {}

    def list_documents(_request):
        last["docs"] = next(doc_polls, last.get("docs"))
        return 200, last["docs"]

    def search(_request):
        last["search"] = next(search_polls, last.get("search"))
        return 200, {"results": last["search"]}

    return (
        FakeApi()
        .route("POST", r"/api/projects/", (200, {"id": "p1"}))
        .route("POST", r"/api/projects/p1/sources", (202, {"id": "s0"}))
        .route("GET", r"/api/projects/p1/sources", (200, []))
        .route("POST", r"/api/projects/p1/uploads", (202, {"document_id": "d1", "version": 1}))
        .route("GET", r"/api/projects/p1/documents", list_documents)
        .route("POST", r"/api/projects/p1/search", search)
        .route("DELETE", r"/api/projects/p1", (200, {"status": "success"}))
    )


def run_setup(api, tmp_path, corpora_dir, clock, **kwargs):
    client = make_client(api, clock.sleeps)
    return setup(
        client,
        CORPORA,
        ITEMS,
        tmp_path / "state.json",
        tmp_path / "cache",
        corpora_dir,
        poll_s=5,
        sleep=clock.sleep,
        clock=clock,
        **kwargs,
    )


def test_setup_ingests_and_waits(tmp_path, corpora_dir):
    api = ingest_api(
        [
            docs("processing", "pending"),
            docs("completed", "processing"),
            docs("completed", "completed"),
        ],
        [[], [{"rank": 1, "text": "x"}]],
    )
    clock = Clock()

    state = run_setup(api, tmp_path, corpora_dir, clock)

    assert state == {"c": "p1"}
    assert json.loads((tmp_path / "state.json").read_text()) == {"c": "p1"}
    assert api.calls("POST", r"/api/projects/") == [{"name": "eval-c"}]
    assert api.calls("POST", r"/api/projects/p1/sources") == [
        {"type": "url", "url": "https://x.dev/a.md", "schedule": "off"}
    ]
    assert len(api.calls("POST", r"/api/projects/p1/uploads")) == 1
    assert api.calls("POST", r"/api/projects/p1/search")[0] == {
        "query": "probe question?",
        "top_k": 1,
    }
    assert clock.sleeps and set(clock.sleeps) == {5}


def test_setup_accepts_ready_status(tmp_path, corpora_dir):
    """v2 reports finished documents as `ready` (v1 said `completed`)."""
    api = ingest_api(
        [docs("indexing", "embedding"), docs("ready", "ready")],
        [[{"rank": 1, "text": "x"}]],
    )

    assert run_setup(api, tmp_path, corpora_dir, Clock()) == {"c": "p1"}


def test_setup_reuses_v2_state(tmp_path, corpora_dir):
    (tmp_path / "state.json").write_text(json.dumps({"c": "p1"}))
    api = ingest_api([docs("ready", "ready")], [[{"rank": 1, "text": "x"}]])

    run_setup(api, tmp_path, corpora_dir, Clock())

    assert api.calls("POST", r"/api/projects/") == []


def test_setup_fails_on_failed_document(tmp_path, corpora_dir):
    api = ingest_api([docs("completed", "failed", error="Extracted text is too short")], [[]])

    with pytest.raises(SetupError, match=r"b\.pdf: Extracted text is too short"):
        run_setup(api, tmp_path, corpora_dir, Clock())

    # The half-ingested project is recorded, so the next run replaces it instead of
    # leaving a duplicate behind.
    assert json.loads((tmp_path / "state.json").read_text()) == {"c": "p1"}


def test_setup_times_out_listing_unfinished(tmp_path, corpora_dir):
    api = ingest_api([docs("completed", "processing")], [[]])

    with pytest.raises(SetupError, match=r"b\.pdf"):
        run_setup(api, tmp_path, corpora_dir, Clock(), timeout_s=30)


def test_setup_reuses_state(tmp_path, corpora_dir):
    (tmp_path / "state.json").write_text(json.dumps({"c": "p1"}))
    api = ingest_api([docs("completed", "completed")], [[{"rank": 1, "text": "x"}]])

    state = run_setup(api, tmp_path, corpora_dir, Clock())

    assert state == {"c": "p1"}
    assert api.calls("POST", r"/api/projects/") == []
    assert api.calls("POST", r"/api/projects/p1/sources") == []


def test_setup_replaces_incomplete_project(tmp_path, corpora_dir):
    (tmp_path / "state.json").write_text(json.dumps({"c": "p1"}))
    api = ingest_api(
        [docs("completed", "failed"), docs("completed", "completed")],
        [[{"rank": 1, "text": "x"}]],
    )

    run_setup(api, tmp_path, corpora_dir, Clock())

    assert len(api.calls("DELETE", r"/api/projects/p1")) == 1
    assert api.calls("POST", r"/api/projects/") == [{"name": "eval-c"}]


def test_setup_needs_fetched_pdf(tmp_path, corpora_dir):
    pinned = Corpus(
        name="c",
        docs=[
            CorpusDoc(
                doc="rfc",
                kind="pdf",
                location="https://example.org/rfc.pdf",
                filename="rfc.pdf",
                snapshot="c/rfc.txt",
                sha256="0" * 64,
            )
        ],
    )
    api = ingest_api([], [])

    with pytest.raises(SetupError, match="fetch_corpora"):
        setup(
            make_client(api, []),
            [pinned],
            ITEMS,
            tmp_path / "state.json",
            tmp_path / "cache",
            corpora_dir,
        )


def test_teardown_deletes_projects_and_state(tmp_path):
    state = tmp_path / "state.json"
    state.write_text(json.dumps({"c": "p1"}))
    api = ingest_api([], [])

    teardown(make_client(api, []), state)

    assert len(api.calls("DELETE", r"/api/projects/p1")) == 1
    assert not state.exists()


def test_setup_suffixes_project_names(tmp_path, corpora_dir):
    api = ingest_api([docs("ready", "ready")], [[{"rank": 1, "text": "x"}]])

    run_setup(api, tmp_path, corpora_dir, Clock(), project_suffix="-p4")

    assert api.calls("POST", r"/api/projects/") == [{"name": "eval-c-p4"}]


def test_setup_fails_on_failed_source_sync(tmp_path, corpora_dir):
    """The page's document never appears when its source's sync fails; say why, don't time out."""
    api = ingest_api([[]], [[]]).route(
        "GET",
        r"/api/projects/p1/sources",
        (
            200,
            [
                {
                    "id": "s0",
                    "config": {"type": "url", "url": "https://x.dev/a.md"},
                    "sync": {
                        "status": "failed",
                        "error": {"code": "embedder_mismatch", "message": "create a new project"},
                    },
                }
            ],
        ),
    )

    with pytest.raises(SetupError, match=r"https://x\.dev/a\.md: create a new project"):
        run_setup(api, tmp_path, corpora_dir, Clock())
