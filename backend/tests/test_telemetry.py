"""Telemetry: spans and metrics from hand-written call sites, and what must never be in them."""

import contextlib
import json
import time
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from bson import ObjectId
from opentelemetry.sdk.metrics.export import InMemoryMetricReader
from opentelemetry.sdk.trace.export import SpanExporter
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from app.core.config import settings
from app.ports import FetchError, FetchResult, TransientError
from app.sources import sync
from app.tasks import ingestion, maintenance, sources
from app.telemetry import setup, spans
from tests.fakes.llm import ScriptedLLM
from tests.seed import seed_document
from tests.test_chat_stream import make_thread, send, send_ok
from tests.test_ingest_pipeline import PAGE, PAGE_URL, _new_doc
from tests.test_mcp import add_project, build_app, call, error_text, running, token_for
from tests.test_source_tasks import PID as SYNC_PID
from tests.test_source_tasks import add_source

CANARY = "zq9canaryx7k"


@pytest.fixture
def otel(monkeypatch):
    """Telemetry on, with in-memory exporters; `all_spans()` and `metrics()` read them."""
    monkeypatch.setattr(settings, "OTEL_ENABLED", True)
    exporter, reader = InMemorySpanExporter(), InMemoryMetricReader()
    setup.configure("test", setup.Exporters(exporter, reader))
    assert spans.enabled()

    def metrics() -> dict[str, list]:
        found: dict[str, list] = {}
        data = reader.get_metrics_data()
        for resource in data.resource_metrics if data else []:
            for scope in resource.scope_metrics:
                for metric in scope.metrics:
                    found.setdefault(metric.name, []).extend(metric.data.data_points)
        return found

    yield SimpleNamespace(
        all_spans=lambda: list(exporter.get_finished_spans()),
        metrics=metrics,
        dump=lambda: (
            [s.to_json() for s in exporter.get_finished_spans()]
            + [reader.get_metrics_data().to_json()]
        ),
        exporter=exporter,
        reader=reader,
    )
    setup.shutdown()


def named(otel, name, **attributes):
    return [
        s
        for s in otel.all_spans()
        if s.name == name and all(s.attributes.get(k) == v for k, v in attributes.items())
    ]


def parent_of(otel, span):
    return next(
        (s for s in otel.all_spans() if span.parent and s.context.span_id == span.parent.span_id),
        None,
    )


# --- the attribute guard ----------------------------------------------------------------------


def test_only_allowed_attributes_of_the_right_shape_are_kept(otel):
    with spans.span(
        "mcp.tool",
        tool="search_project",
        query="free text",  # not in the allow-list
        outcome="has spaces and ? marks",  # not identifier-like
        count="three",  # wrong type
        duration_ms=12.5,
        **{"http.route": "/api/threads/{thread_id}/messages", "http.response.status_code": True},
    ):
        pass
    attributes = dict(otel.all_spans()[0].attributes)
    assert attributes == {
        "tool": "search_project",
        "duration_ms": 12.5,
        "http.route": "/api/threads/{thread_id}/messages",
    }


LEAKY_VALUES = [
    "https://evil.example.com/a/b",
    "http://169.254.169.254/x",
    "report.pdf",
    "a/b/c.md",
    "has spaces",
]


@pytest.mark.parametrize("key", ["stage", "tool", "outcome", "error.code", "model"])
@pytest.mark.parametrize("value", LEAKY_VALUES)
def test_urls_and_file_names_are_dropped_for_every_string_key(otel, key, value):
    with spans.span("mcp.tool", **{key: value}):
        pass
    assert dict(otel.all_spans()[0].attributes) == {}


@pytest.mark.parametrize("key", ["project.id", "document.id"])
@pytest.mark.parametrize("value", [*LEAKY_VALUES, "abc", "G" * 24, "A" * 24, "a" * 25])
def test_ids_must_be_object_ids(otel, key, value):
    with spans.span("mcp.tool", **{key: value}):
        pass
    assert dict(otel.all_spans()[0].attributes) == {}


def test_values_the_call_sites_really_emit_are_kept(otel):
    oid = "0123456789abcdef01234567"
    with spans.span(
        "mcp.tool",
        stage="embed",
        tool="search_project",
        outcome="ok",
        error_code="ValueError",
        project_id=oid,
        document_id=oid,
    ):
        pass
    attributes = dict(otel.all_spans()[0].attributes)
    assert attributes == {
        "stage": "embed",
        "tool": "search_project",
        "outcome": "ok",
        "error.code": "ValueError",
        "project.id": oid,
        "document.id": oid,
    }


@pytest.mark.parametrize(
    "model",
    [
        "llama3.1:8b",
        "qwen2.5:7b-instruct",
        "gemma-4-26b-a4b-it",
        "gemini-2.5-flash",
        "models/gemini-2.5-flash",
        "meta-llama/Llama-3.1-8B-Instruct",
    ],
)
def test_real_model_ids_are_kept(otel, model):
    with spans.span("llm", model=model):
        pass
    assert dict(otel.all_spans()[0].attributes) == {"model": model}


def test_an_unknown_span_name_is_replaced_and_unknown_metrics_are_dropped(otel):
    with spans.span(f"GET /users/{CANARY}"):
        pass
    spans.record(f"made.up.{CANARY}", 1)
    assert [s.name for s in otel.all_spans()] == ["unknown"]
    assert otel.metrics() == {}


def test_a_failing_span_has_no_description_event_or_message(otel):
    with pytest.raises(ValueError):
        with spans.span("ingest.task"):
            raise ValueError(f"boom {CANARY}")
    [span] = otel.all_spans()
    assert span.status.status_code.name == "ERROR"
    assert span.status.description is None
    assert span.events == ()
    assert span.attributes == {"error.code": "ValueError"}


def test_spans_made_while_disabled_do_nothing():
    assert not spans.enabled()
    with spans.span("retrieval", count=1) as handle:
        handle.set(count=2)
        handle.fail("x")
    spans.start("llm").end()
    spans.record("mcp.calls", 1, tool="x")


# --- configuration ----------------------------------------------------------------------------


def test_disabled_builds_no_exporter(monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError("an exporter was constructed")

    monkeypatch.setattr(settings, "OTEL_ENABLED", False)
    monkeypatch.setattr(setup, "_otlp", forbidden)
    monkeypatch.setattr(setup, "Resource", forbidden)
    setup.configure("test")
    setup.configure("test", setup.Exporters(InMemorySpanExporter(), InMemoryMetricReader()))
    assert not spans.enabled() and not setup.is_configured()
    setup.shutdown()  # nothing to do


def test_a_failed_setup_leaves_telemetry_off(monkeypatch):
    monkeypatch.setattr(settings, "OTEL_ENABLED", True)
    monkeypatch.setattr(setup, "_otlp", lambda: 1 / 0)
    setup.configure("test")
    assert not spans.enabled() and not setup.is_configured()


# --- a chat turn ------------------------------------------------------------------------------


async def test_a_chat_turn_has_http_retrieval_stage_and_llm_spans(
    otel, client, login, db, services
):
    login("user_a")
    services.llm = ScriptedLLM(lambda messages: "Use cluster.fork() [1].")
    _, tid = await make_thread(db, services)

    await send_ok(client, tid)

    [http_span] = named(otel, "http.request")
    assert http_span.attributes["http.route"] == "/api/threads/{thread_id}/messages"
    assert http_span.attributes["http.request.method"] == "POST"
    assert http_span.attributes["http.response.status_code"] == 200
    [retrieval] = named(otel, "retrieval")
    assert parent_of(otel, retrieval).name == "http.request"
    assert retrieval.attributes["count"] >= 1
    stages = named(otel, "retrieval.stage")
    assert {"embed", "dense", "fetch"} <= {s.attributes["stage"] for s in stages}
    assert all(parent_of(otel, s).name == "retrieval" for s in stages)
    assert all(s.attributes["duration_ms"] >= 0 for s in stages)
    [llm] = named(otel, "llm")
    assert parent_of(otel, llm).name == "http.request"
    assert llm.attributes["model"] == "scripted"
    assert llm.attributes["outcome"] == "ok"

    metrics = otel.metrics()
    for name in (
        "docintelli.request.duration",
        "docintelli.retrieval.duration",
        "docintelli.chat.ttft",
        "docintelli.answer.duration",
    ):
        assert metrics[name][0].count >= 1, name
    [request_point] = metrics["docintelli.request.duration"]
    assert request_point.attributes["http.route"] == "/api/threads/{thread_id}/messages"
    assert metrics["docintelli.answer.duration"][0].attributes == {"outcome": "complete"}


# --- retrieval stages --------------------------------------------------------------------------


async def _hybrid_retrieval(db, services, monkeypatch, reranker, lexical_ids=None):
    from tests.test_retrieval import P, _RankedLexical, _RankedVectors, _six_chunks

    monkeypatch.setattr(settings, "RETRIEVAL_MODE", "hybrid")
    ids = await _six_chunks(db, services)
    services.vectors = _RankedVectors(ids)
    services.lexical = lambda _db: _RankedLexical(lexical_ids or [ids[5]])
    services.reranker = reranker
    return P


def stage_spans(otel):
    return {s.attributes["stage"]: s for s in named(otel, "retrieval.stage")}


async def test_a_hybrid_search_with_a_reranker_has_a_span_for_every_stage(
    otel, db, services, monkeypatch
):
    from app.rag.retrieval import retrieve
    from tests.fakes.reranker import IdentityReranker

    project = await _hybrid_retrieval(db, services, monkeypatch, IdentityReranker())

    await retrieve(db, services, project, "anything", top_k=3)

    stages = stage_spans(otel)
    assert set(stages) == {"embed", "dense", "lexical", "fuse", "fetch", "rerank"}
    [retrieval] = named(otel, "retrieval")
    for span in stages.values():
        assert parent_of(otel, span) is retrieval
        assert span.attributes["outcome"] == "ok"
        assert span.attributes["duration_ms"] >= 0
        assert span.status.status_code.name != "ERROR"
    # the sides of a hybrid search overlap; the later stages follow in order
    assert stages["lexical"].start_time == stages["embed"].start_time
    assert stages["fuse"].start_time <= stages["fetch"].start_time <= stages["rerank"].start_time


async def test_a_reranker_that_times_out_still_has_its_span_marked_as_a_timeout(
    otel, db, services, monkeypatch
):
    import asyncio

    from app.rag import retrieval as retrieval_module

    monkeypatch.setattr(retrieval_module, "RERANK_TIMEOUT_S", 0.05)

    class Hanging:
        id = "fake/hanging"

        def rerank(self, query, texts):
            time.sleep(0.3)
            return [0.0] * len(texts)

    project = await _hybrid_retrieval(db, services, monkeypatch, Hanging())

    hits = await retrieval_module.retrieve(db, services, project, "anything", top_k=3)

    assert hits  # answered in the retrieval order
    rerank = stage_spans(otel)["rerank"]
    assert rerank.attributes["outcome"] == "timeout"
    assert rerank.status.status_code.name == "ERROR"
    assert rerank.attributes["duration_ms"] >= 50
    [retrieval] = named(otel, "retrieval")
    assert retrieval.attributes["outcome"] == "ok"  # the search itself still worked
    await asyncio.sleep(0.3)


async def test_a_reranker_that_fails_has_its_span_marked_as_an_error(
    otel, db, services, monkeypatch
):
    from app.rag.retrieval import retrieve

    class Broken:
        id = "fake/broken"

        def rerank(self, query, texts):
            raise RuntimeError(f"model failed {CANARY}")

    project = await _hybrid_retrieval(db, services, monkeypatch, Broken())

    await retrieve(db, services, project, "anything", top_k=3)

    rerank = stage_spans(otel)["rerank"]
    assert rerank.attributes["outcome"] == "error"
    assert rerank.status.status_code.name == "ERROR"
    assert CANARY not in json.dumps(otel.dump())


async def test_a_cancelled_rerank_still_has_its_span(otel, db, services, monkeypatch):
    import asyncio

    from app.rag.retrieval import retrieve

    class Slow:
        id = "fake/slow"

        def rerank(self, query, texts):
            time.sleep(0.3)
            return [0.0] * len(texts)

    project = await _hybrid_retrieval(db, services, monkeypatch, Slow())
    task = asyncio.create_task(retrieve(db, services, project, "anything", top_k=3))
    await asyncio.sleep(0.15)  # the fakes answer at once, so the rerank is under way
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    rerank = stage_spans(otel)["rerank"]
    assert rerank.attributes["outcome"] == "cancelled"
    [retrieval] = named(otel, "retrieval")
    assert retrieval.attributes["outcome"] == "error"
    await asyncio.sleep(0.3)


async def test_a_search_that_times_out_keeps_the_spans_of_the_stages_it_reached(
    otel, db, services, monkeypatch
):
    import asyncio

    from app.rag import retrieval as retrieval_module
    from tests.test_retrieval import _RankedVectors

    class SlowVectors(_RankedVectors):
        def query(self, namespace, vector, top_k, filter=None):
            time.sleep(0.3)
            return super().query(namespace, vector, top_k, filter)

    project = await _hybrid_retrieval(db, services, monkeypatch, None)
    services.vectors = SlowVectors(services.vectors.ids)
    monkeypatch.setattr(retrieval_module, "SEARCH_TIMEOUT_S", 0.1)

    with pytest.raises(TimeoutError):
        await retrieval_module.retrieve(db, services, project, "anything", top_k=3)

    stages = stage_spans(otel)
    assert stages["embed"].attributes["outcome"] == "ok"
    assert stages["dense"].attributes["outcome"] == "timeout"
    assert stages["dense"].status.status_code.name == "ERROR"
    assert stages["lexical"].attributes["outcome"] == "ok"
    [retrieval] = named(otel, "retrieval")
    assert retrieval.attributes["outcome"] == "error"
    await asyncio.sleep(0.3)


async def test_a_failed_generation_ends_the_llm_span_with_its_error_code(
    otel, client, login, db, services
):
    login("user_a")
    services.llm = ScriptedLLM(lambda messages: "abcdefgh", raise_after=0)
    _, tid = await make_thread(db, services)

    await send(client, tid)

    [llm] = named(otel, "llm")
    assert llm.attributes["outcome"] == "error"
    assert llm.attributes["error.code"] == "llm_error"
    assert otel.metrics()["docintelli.answer.duration"][0].attributes == {"outcome": "error"}


# --- routes -----------------------------------------------------------------------------------


async def test_http_route_is_the_template_and_unmatched_paths_are_unmatched(otel, client, login):
    login("user_a")
    await client.get(f"/api/threads/{CANARY}/messages")
    await client.get(f"/no/such/path/{CANARY}")
    await client.request("PURGE", "/")

    routes = {
        (s.attributes["http.route"], s.attributes["http.request.method"])
        for s in named(otel, "http.request")
    }
    assert routes == {
        ("/api/threads/{thread_id}/messages", "GET"),
        ("unmatched", "GET"),
        ("/", "_OTHER"),
    }
    statuses = {s.attributes["http.response.status_code"] for s in named(otel, "http.request")}
    assert 404 in statuses


async def test_a_request_that_crashes_is_a_500_without_the_message(otel, app):
    @app.get("/boom")
    async def boom():
        raise ValueError(f"private {CANARY}")

    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get("/boom")

    assert response.status_code == 500
    [span] = named(otel, "http.request", **{"http.route": "/boom"})
    assert span.attributes["http.response.status_code"] == 500
    assert span.status.status_code.name == "ERROR"
    assert span.status.description is None and span.events == ()
    assert CANARY not in json.dumps(otel.dump())


# --- ingestion --------------------------------------------------------------------------------


@pytest.fixture
def worker(sync_db, services, monkeypatch, tmp_path):
    purged = []
    monkeypatch.setattr(ingestion, "get_sync_db", lambda: sync_db)
    monkeypatch.setattr(settings, "UPLOAD_DIR", str(tmp_path))
    monkeypatch.setattr(ingestion.purge_document_version, "delay", lambda *a: purged.append(a))
    monkeypatch.setattr(ingestion.ingest_document, "delay", lambda *a: None)
    monkeypatch.setattr(maintenance.delete_document, "delay", lambda *a: None)
    monkeypatch.setattr(sources.sync_source, "delay", lambda *a: None)
    services.fetcher.pages[PAGE_URL] = FetchResult(PAGE_URL, PAGE, "text/markdown")
    sync_db.projects.insert_one({"_id": ObjectId(SYNC_PID), "user_id": "u", "name": "p"})
    return SimpleNamespace(purged=purged)


def test_an_ingest_has_a_task_span_with_stages_and_one_count_by_outcome(otel, worker, sync_db):
    doc_id = _new_doc(sync_db)

    ingestion.ingest_document.apply(args=(doc_id, 1))

    [task] = named(otel, "ingest.task")
    assert task.attributes["document.id"] == doc_id
    assert task.attributes["outcome"] == "ready"
    stages = named(otel, "ingest.stage")
    assert {"fetch", "parse", "chunk", "embed", "index"} <= {s.attributes["stage"] for s in stages}
    assert all(parent_of(otel, s).name == "ingest.task" for s in stages)
    [chunk_stage] = [s for s in stages if s.attributes["stage"] == "chunk"]
    assert chunk_stage.attributes["count"] >= 1
    [point] = otel.metrics()["docintelli.ingest.documents"]
    assert (point.value, dict(point.attributes)) == (1, {"outcome": "ready"})


def test_a_failed_fetch_counts_as_failed_with_the_pipeline_code(otel, worker, sync_db, services):
    services.fetcher.pages[PAGE_URL] = FetchError("not_found", f"gone {CANARY}")
    doc_id = _new_doc(sync_db)

    ingestion.ingest_document.apply(args=(doc_id, 1))

    [task] = named(otel, "ingest.task")
    assert task.attributes["outcome"] == "failed"
    assert task.attributes["error.code"] == "not_found"
    assert task.status.status_code.name == "ERROR"  # handled, but it did fail
    [point] = otel.metrics()["docintelli.ingest.documents"]
    assert dict(point.attributes) == {"outcome": "failed"}


def test_a_successful_ingest_span_is_not_an_error(otel, worker, sync_db):
    ingestion.ingest_document.apply(args=(_new_doc(sync_db), 1))

    [task] = named(otel, "ingest.task")
    assert task.status.status_code.name != "ERROR"


def test_an_ingest_that_is_retried_is_not_an_error_until_it_gives_up(
    otel, worker, sync_db, services, monkeypatch
):
    def embed(texts):
        raise TransientError(f"embedder busy {CANARY}")

    monkeypatch.setattr(services.embedder, "embed_documents", embed)

    ingestion.ingest_document.apply(args=(_new_doc(sync_db), 1))

    tasks = sorted(named(otel, "ingest.task"), key=lambda s: s.start_time)
    assert len(tasks) == 1 + ingestion.ingest_document.max_retries
    *retried, last = tasks
    assert {t.attributes["outcome"] for t in retried} == {"retry"}
    assert all(t.status.status_code.name != "ERROR" for t in retried)
    assert last.attributes["outcome"] == "failed"
    assert last.status.status_code.name == "ERROR"
    assert [dict(p.attributes) for p in otel.metrics()["docintelli.ingest.documents"]] == [
        {"outcome": "failed"}
    ]


def test_a_source_sync_has_a_span(otel, worker, sync_db):
    source_id = add_source(sync_db, status="queued", run_id="r1")

    sources.sync_source.apply(args=(source_id, "r1"))

    [span] = named(otel, "source.sync")
    assert span.attributes["outcome"] == "ok"
    assert span.status.status_code.name != "ERROR"


def test_a_sync_that_is_retried_is_not_an_error_until_it_gives_up(
    otel, worker, sync_db, monkeypatch
):
    def discover(config, services, max_items, source_id):
        raise TransientError(f"robots said {CANARY}")

    monkeypatch.setitem(sync.DISCOVERERS, "fake", discover)
    source_id = add_source(sync_db, type="fake", status="queued", run_id="r1")

    sources.sync_source.apply(args=(source_id, "r1"))

    runs = sorted(named(otel, "source.sync"), key=lambda s: s.start_time)
    assert len(runs) == 1 + sources.sync_source.max_retries
    *retried, last = runs
    assert {r.attributes["outcome"] for r in retried} == {"retry"}
    assert all(r.status.status_code.name != "ERROR" for r in retried)
    assert last.attributes["outcome"] == "failed"
    assert last.attributes["error.code"] == "transient"
    assert last.status.status_code.name == "ERROR"


def test_a_sync_that_crashes_is_an_error(otel, worker, sync_db, monkeypatch):
    def run_sync(*args, **kwargs):
        raise RuntimeError(f"bug {CANARY}")

    monkeypatch.setattr(sources, "run_sync", run_sync)
    source_id = add_source(sync_db, type="fake", status="queued", run_id="r1")

    sources.sync_source.apply(args=(source_id, "r1"))

    [span] = named(otel, "source.sync")
    assert span.attributes["outcome"] == "failed"
    assert span.status.status_code.name == "ERROR"


# --- MCP --------------------------------------------------------------------------------------


async def test_an_mcp_call_has_a_span_and_a_count_by_tool_and_outcome(otel, db, redis, services):
    app = build_app(db, redis, services)
    token = await token_for(db, "user_a")
    pid = await add_project(db, "user_a")
    await seed_document(db, services, pid, ["Use cluster.fork() to start."])

    async with running(app, token) as http:
        listed = await call(http, "list_projects")
        found = await call(http, "search_project", project_id=pid, query="cluster fork")
        missing = await call(http, "get_document", project_id=pid, document_id="nope")

    assert not listed.is_error and not found.is_error
    assert error_text(missing) == "document not found"
    tools = {(s.attributes["tool"], s.attributes["outcome"]) for s in named(otel, "mcp.tool")}
    assert tools == {
        ("list_projects", "ok"),
        ("search_project", "ok"),
        ("get_document", "rejected"),
    }
    points = {
        (p.attributes["tool"], p.attributes["outcome"]): p.value
        for p in otel.metrics()["docintelli.mcp.calls"]
    }
    assert points == {
        ("list_projects", "ok"): 1,
        ("search_project", "ok"): 1,
        ("get_document", "rejected"): 1,
    }
    [rejected] = named(otel, "mcp.tool", tool="get_document")
    assert rejected.status.status_code.name != "ERROR"  # an anticipated refusal is not a crash
    assert named(otel, "retrieval")  # the search ran inside the call
    assert all(parent_of(otel, s).name == "http.request" for s in named(otel, "mcp.tool"))


async def test_a_cancelled_mcp_call_is_counted_as_cancelled_not_ok(otel):
    import asyncio

    from app.mcp_server.tools import _traced

    started = asyncio.Event()

    @_traced("search_project")
    async def slow():
        started.set()
        await asyncio.sleep(30)

    task = asyncio.create_task(slow())
    await started.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    [span] = named(otel, "mcp.tool")
    assert span.attributes["outcome"] == "cancelled"
    [point] = otel.metrics()["docintelli.mcp.calls"]
    assert dict(point.attributes) == {"tool": "search_project", "outcome": "cancelled"}


# --- the exporter can never hurt the app ------------------------------------------------------


class ExplodingExporter(SpanExporter):
    def export(self, spans):
        raise RuntimeError(f"collector exploded {CANARY}")

    def shutdown(self):
        pass


async def test_an_exporter_that_raises_never_fails_a_request(monkeypatch, client, login):
    monkeypatch.setattr(settings, "OTEL_ENABLED", True)
    setup.configure("test", setup.Exporters(ExplodingExporter(), InMemoryMetricReader()))
    try:
        login("user_a")
        response = await client.get("/api/threads/abc/messages")
        assert response.status_code in (404, 422)
        assert (await client.get("/")).status_code == 200
    finally:
        setup.shutdown()


async def test_an_unreachable_collector_fails_nothing_and_shutdown_returns_in_time(
    monkeypatch, client, worker, sync_db
):
    monkeypatch.setattr(settings, "OTEL_ENABLED", True)
    # Nothing listens on port 1 of the loopback: every export is refused at once.
    monkeypatch.setenv("OTEL_EXPORTER_OTLP_TRACES_ENDPOINT", "http://127.0.0.1:1/v1/traces")
    monkeypatch.setenv("OTEL_EXPORTER_OTLP_METRICS_ENDPOINT", "http://127.0.0.1:1/v1/metrics")
    setup.configure("test")
    assert spans.enabled()

    assert (await client.get("/")).status_code == 200
    result = ingestion.ingest_document.apply(args=(_new_doc(sync_db), 1))
    assert result.successful() and result.get() == "ready"

    started = time.monotonic()
    setup.shutdown()
    assert time.monotonic() - started < 3
    assert not spans.enabled()


# --- the app's lifespan ----------------------------------------------------------------------


async def test_the_lifespan_starts_and_flushes_telemetry_when_enabled(monkeypatch, app):
    monkeypatch.setattr(settings, "OTEL_ENABLED", True)
    exporter, reader = InMemorySpanExporter(), InMemoryMetricReader()
    monkeypatch.setattr(setup, "_otlp", lambda: setup.Exporters(exporter, reader))

    async with app.router.lifespan_context(app):
        assert spans.enabled()
        with spans.span("retrieval"):
            pass

    assert not spans.enabled() and not setup.is_configured()  # shut down with the app
    assert [s.name for s in exporter.get_finished_spans()] == ["retrieval"]


async def test_the_lifespan_builds_nothing_when_disabled(monkeypatch, app):
    monkeypatch.setattr(setup, "_otlp", lambda: pytest.fail("an exporter was constructed"))
    async with app.router.lifespan_context(app):
        assert not spans.enabled()


async def test_the_lifespan_leaves_telemetry_it_did_not_start_running(otel, app):
    async with app.router.lifespan_context(app):
        pass
    assert spans.enabled()  # configured by the fixture, so still the fixture's to shut down


def test_worker_processes_start_telemetry_on_init_and_flush_on_shutdown(monkeypatch):
    from celery.signals import worker_process_init, worker_process_shutdown

    monkeypatch.setattr(settings, "OTEL_ENABLED", True)
    exporter = InMemorySpanExporter()
    monkeypatch.setattr(setup, "_otlp", lambda: setup.Exporters(exporter, InMemoryMetricReader()))
    import app.tasks.celery_app  # noqa: F401  (connects the handlers)

    worker_process_init.send(sender=None)
    assert spans.enabled()
    with spans.span("ingest.task"):
        pass
    worker_process_shutdown.send(sender=None, pid=1, exitcode=0)

    assert not spans.enabled()
    assert [s.name for s in exporter.get_finished_spans()] == ["ingest.task"]


# --- the key test: nothing private is ever recorded -------------------------------------------


class BoomLLM(ScriptedLLM):
    async def stream(self, messages, max_tokens=2048, temperature=0.2, usage=None):
        raise RuntimeError(f"llm said {CANARY}")
        yield ""  # pragma: no cover


async def test_no_private_value_reaches_a_span_or_a_metric(
    otel, client, login, app, db, services, worker, sync_db, redis, monkeypatch
):
    user = f"user_{CANARY}"
    login(user)
    private_text = f"Use cluster.fork() to start workers. {CANARY} is private."
    question = f"how do I start workers? {CANARY}"

    # 1. Chat turns: a good one, a failing generation, a failing retrieval; odd requests.
    services.llm = ScriptedLLM(lambda messages: f"Use cluster.fork() [1]. {CANARY}")
    pid, tid = await make_thread(db, services, texts=(private_text,), user_id=user)
    response = await client.post(
        f"/api/threads/{tid}/messages?q={CANARY}",
        json={"content": question},
        headers={"X-Request-ID": f"req-{CANARY}-0123456789"},
    )
    assert response.status_code == 200 and CANARY in response.text  # the canary did flow through

    services.llm = BoomLLM(lambda messages: "x")
    _, tid2 = await make_thread(db, services, texts=(private_text,), user_id=user)
    await send(client, tid2, question)

    services.llm = ScriptedLLM(lambda messages: "x")
    real_embed = services.embedder.embed_query

    def failing_embed(text):
        raise RuntimeError(f"embedder said {CANARY}")

    monkeypatch.setattr(services.embedder, "embed_query", failing_embed)
    _, tid3 = await make_thread(db, services, texts=(), user_id=user)
    await send(client, tid3, question)
    monkeypatch.setattr(services.embedder, "embed_query", real_embed)

    await client.get(f"/api/threads/{CANARY}/messages?token={CANARY}")
    await client.get(f"/{CANARY}/unmatched")
    await client.request(CANARY.upper(), f"/{CANARY}")

    @app.get("/boom")
    async def boom():
        raise ValueError(f"private {CANARY}")

    crashing = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=crashing, base_url="http://test") as other:
        assert (await other.get(f"/boom?x={CANARY}")).status_code == 500

    # 2. Ingestion: a page with the canary in its URL and text, a failing fetch whose exception
    # carries it, a crash inside embedding, and a source sync that keeps failing.
    page_url = f"https://docs.example.com/{CANARY}/page.md"
    services.fetcher.pages[page_url] = FetchResult(
        page_url, PAGE + f"\n\n{CANARY} text".encode(), "text/markdown"
    )
    ingestion.ingest_document.apply(args=(_new_doc(sync_db, uri=page_url), 1))

    bad_url = f"https://docs.example.com/{CANARY}/gone.md"
    services.fetcher.pages[bad_url] = FetchError("not_found", f"gone {CANARY}")
    ingestion.ingest_document.apply(args=(_new_doc(sync_db, uri=bad_url), 1))

    upload = _new_doc(sync_db, uri=f"upload:{CANARY}.md", kind="upload", upload_ext="md")
    (Path(settings.UPLOAD_DIR) / f"{upload}-v1.md").write_bytes(
        f"# {CANARY}\n\nsome text {CANARY}".encode()
    )
    monkeypatch.setattr(
        services.embedder,
        "embed_documents",
        lambda texts: (_ for _ in ()).throw(RuntimeError(f"embedder said {CANARY}")),
    )
    ingestion.ingest_document.apply(args=(upload, 1))

    def discover(config, services, max_items, source_id):
        raise TransientError(f"robots said {CANARY}")

    monkeypatch.setitem(sync.DISCOVERERS, "fake", discover)
    source_id = add_source(sync_db, type="fake", status="queued", run_id="r1")
    sources.sync_source.apply(args=(source_id, "r1"))

    # 3. MCP: a search, a tool crash, a refusal, an unknown tool, a wrong token.
    mcp_app = build_app(db, redis, services)
    token = await token_for(db, user)
    mcp_pid = await add_project(db, user, name=f"name {CANARY}")
    await seed_document(db, services, mcp_pid, [private_text])
    monkeypatch.setattr(services.embedder, "embed_query", real_embed)
    async with running(mcp_app, token) as http:
        await call(http, "search_project", project_id=mcp_pid, query=question)
        await call(http, "get_document", project_id=mcp_pid, document_id=CANARY)
        await call(http, "get_document", project_id=CANARY, document_id=CANARY)
        monkeypatch.setattr(services.embedder, "embed_query", failing_embed)
        await call(http, "search_project", project_id=mcp_pid, query=question)
        with contextlib.suppress(Exception):  # the client may raise for an unknown tool
            await call(http, f"tool_{CANARY}")
        bad = await http.post(
            "/mcp",
            json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
            headers={
                "Authorization": f"Bearer {CANARY}",
                "Accept": "application/json, text/event-stream",
            },
        )
        assert bad.status_code == 401

    # Every family of span and metric was produced (so the search below is not vacuous) ...
    produced = {s.name for s in otel.all_spans()}
    assert {
        "http.request",
        "retrieval",
        "retrieval.stage",
        "llm",
        "ingest.task",
        "ingest.stage",
        "source.sync",
        "mcp.tool",
    } <= produced
    assert {
        "docintelli.request.duration",
        "docintelli.retrieval.duration",
        "docintelli.chat.ttft",
        "docintelli.answer.duration",
        "docintelli.ingest.documents",
        "docintelli.mcp.calls",
    } <= set(otel.metrics())
    assert any(s.status.status_code.name == "ERROR" for s in otel.all_spans())

    # ... only allow-listed attribute keys were used, nothing carries an event or a description ...
    for span in otel.all_spans():
        assert set(span.attributes) <= spans.ALLOWED, span.name
        assert span.events == () and span.links == (), span.name
        assert span.status.description is None, span.name
    for points in otel.metrics().values():
        for point in points:
            assert set(point.attributes) <= spans.ALLOWED

    # ... and no private value is anywhere in the exported data (names, attributes, events,
    # status, resource, scope, metric attributes), neither the canary nor the access token.
    everything = json.dumps(otel.dump()).lower()
    for secret in (CANARY, token, "scripted failure"):
        assert secret.lower() not in everything, secret
    for fragment in ("docs.example.com", "cluster.fork", "how do i start", "http://", "https://"):
        assert fragment not in everything, fragment
