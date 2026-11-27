# Phase 5: Product Backend — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Give the phase 6 frontend every API it needs, typed and tested: chat threads with answers streamed over SSE, sources (single URLs, whole sites from their sitemap, Git repositories, PDF and Markdown uploads) with scheduled re-sync that skips unchanged content, a stored trace per answer, thumbs up/down feedback that can become eval candidates through a human, and an OpenAPI schema clean enough to generate a TypeScript client from.

**Architecture:** The chat pipeline in `app/rag/answer.py` is split into `prepare_turn` (condense, retrieve with timings, build the prompt) and `finish_answer` (`is_refusal`, `validate_citations`, `grounded`), so the streaming route and the non-streaming `answer_question` share one validation path. A thread-scoped route streams `retrieval → token* → citations → done` (or `error`) with FastAPI's built-in `EventSourceResponse` over `POST` (D9), then persists the assistant message and its `query_traces` row. Sources are rows in a new `sources` collection; a `sync_source` Celery task turns a source into documents (one per page or file) and enqueues the existing ingestion pipeline, which already does versioning, idempotency and deletion. Sitemap pages are fetched by the worker through the SSRF-guarded `HttpFetcher`, paced per host by a Redis slot; Git repositories arrive as one HTTPS tar.gz archive read in memory (no git binary). Celery beat claims due sources every 15 minutes. Routes move to resource paths with `operation_id`s, response models and a committed `backend/openapi.json` that a test keeps current. The eval harness moves to threads and consumes the stream, so the black-box eval exercises exactly what the frontend will.

**Tech Stack:** Python 3.13, FastAPI 0.165 (built-in `fastapi.sse.EventSourceResponse`), PyMongo async + sync, Celery 5.7 + beat, Redis, httpx, stdlib `tarfile`, `gzip`, `xml.etree.ElementTree`, `urllib.robotparser`, pytest + testcontainers, the existing `eval/harness`. **No new dependencies.**

**Spec:** `docs/roadmap.md` (Phase 5), `docs/architecture.md` §4 (`sources`, `threads`, `messages`, `query_traces`), §5 (ingestion, query flow with SSE events and trace persistence, deletion and reconciliation), §7 ports, §9 security, decisions D2, D4, D6, D8, D9, D10, D13, D18, D20; `docs/security.md`; `CLAUDE.md` "Notes for phase 5+".

## Global Constraints

- Work on branch `revamp` in the main checkout. Never commit to `main`. Never push.
- Commit at least once per task. Messages are all lowercase and conventional (`feat(chat): ...`, `test(eval): ...`, `docs: ...`). **No `Co-Authored-By` trailer and no "generated with" line**, and no mention of Claude (say "session notes" for `CLAUDE.md`). After the last task, `git log --format=%B | grep -i claude` prints nothing.
- Tests first. Backend: `cd backend && .venv/bin/pytest -q` (testcontainers: Docker Desktop must be running). Eval: `cd eval && ../backend/.venv/bin/pytest -q`. Lint: `ruff check` and `ruff format --check` in `backend/` and `eval/`.
- Tests never call real Pinecone, Gemini, Ollama, Hugging Face, GitHub or any website: fakes (`tests/fakes/`) and `httpx.MockTransport` only. Never print or commit `backend/.env`.
- **No new dependency.** Everything here is stdlib, httpx, FastAPI, PyMongo, Celery or Redis, already present. If an implementer believes one is needed, stop and ask; it must be MIT/BSD/Apache and pass `backend/scripts/check_licenses.sh` and `pip-audit -r requirements.txt`.
- Streaming must reuse `app/rag/citations.py` through `finish_answer` (Task 3): `is_refusal`, `validate_citations` and `strip_markers` run after generation; `grounded` and `citations` are stored on the message. Never a second copy of that logic.
- Pinecone still receives vectors and opaque IDs only (D2). No source URL, file path, repo name or title goes into vector metadata.
- **Contract rules (D30), applied in every task that adds or changes a route:** resource paths under `/api`; `operation_id` = the handler's function name (unique, snake_case); a `response_model` (or `status_code=204`, or `EventSourceResponse`) on every route; tags; response models expose `id: str`, never `_id`; semantic rejections (unsafe URL, unsupported Git host, bad cursor, wrong message role) are **400** with `ErrorResponse`, and 422 stays reserved for FastAPI's request validation; no `settings` values inside request schemas (limits from settings are enforced in route code, so the OpenAPI snapshot does not depend on `.env`). After changing routes, run `make openapi` and commit `backend/openapi.json` with the task.
- Every new project-, thread-, message-, source-, document- or chunk-scoped route returns the **same 404 body** for missing, malformed and foreign IDs, and is added to `tests/test_authz.py`'s parametrized table.
- Rate limits use `app.core.ratelimit.rate_limit(bucket, limit, window_s)`. Buckets: `chat` 20/60 s (existing, now on the stream route), `thread_write` 30/60 s, `feedback` 60/60 s, `ingest` 10/60 s (existing: uploads and source creation), `source_sync` 6/3600 s, `search` 60/60 s (existing).
- The eval harness keeps working after every task: a task that changes a route the harness calls updates `eval/harness/` and `eval/tests/` in the same task.
- Never delete Pinecone indexes, eval projects, worktrees or Docker volumes without asking the user. The eval API runs on host port 8001.

## Review Focus

Inputs and conditions the spec implies and no happy-path test exercises. The test for each is in the owning task.

1. **Stream interrupted:** the client disconnects mid-answer, the LLM raises after some tokens, the LLM times out, retrieval times out, the project has no ready documents. Each ends with exactly one terminal event (`done` or `error`) when the client is still there, persists the assistant message with `status` `complete`, `error` or `incomplete` (partial content kept), never leaves the thread locked, and replays of an errored or incomplete message are excluded from later history (Task 5).
2. **Two sends to one thread at once:** the second gets 409 while the first is streaming; a crashed request's lock expires (Task 5).
3. **Sitemap inputs:** a sitemap index nesting another index (depth cap), gzip bomb, `<!DOCTYPE>`/`<!ENTITY>` in the XML, a `<loc>` on another host, `http` vs `https` and port differences, duplicates and fragments, more URLs than the page cap, robots.txt 404 (allow), 5xx (fail the run), `Disallow` and `Crawl-delay` above the cap, a page that redirects off-site, and a sitemap URL that resolves to a private address at fetch time (Task 10).
4. **Git archives:** symlinks and hard links, `../` and absolute member names, files over the per-file cap, more members than allowed, Git LFS pointer files, binary or non-UTF-8 files under an allowed extension, an archive larger than the download cap, an unsupported host or a crafted `ref` (`..`, spaces, `?`) (Task 11).
5. **Re-sync safety:** a discovery that fails, or returns zero URLs, or would remove more than half of the source's documents, removes nothing; a page whose markup changed but whose text did not is skipped; the project's document quota stops new documents but never blocks re-syncing existing ones; a source deleted while its sync runs leaves no live documents (Tasks 8–11).
6. **Ownership through indirection:** a thread, message, trace, chunk, source or document of user A requested by user B, including a message whose project has since entered `deleting`, gives the identical 404 (Tasks 4, 7, 9).

## File Structure

| Path | Responsibility |
|---|---|
| `backend/app/api/responses.py` | Response models (`ProjectOut`, `DocumentOut`, `ThreadOut`, `MessageOut`, `SourceOut`, `TraceOut`, …), `ErrorResponse`, `errors(*codes)` |
| `backend/app/api/events.py` | SSE payload models and `sse(event, payload) -> ServerSentEvent` |
| `backend/app/api/pagination.py` | Opaque `(datetime, ObjectId)` cursors and the keyset query |
| `backend/app/api/threads.py` | Thread CRUD, message list, the streaming send route |
| `backend/app/api/messages.py` | Trace read, feedback, project feedback list |
| `backend/app/api/chunks.py` | One passage by chunk ID (citation chips) |
| `backend/app/api/sources.py` | Source CRUD and manual sync |
| `backend/app/api/openapi.py` | Operation IDs and the SSE event schemas in components |
| `backend/app/services/chat.py` | `stream_turn`: one streamed turn, persistence, thread lock |
| `backend/app/core/migrations.py` | v1 project-level messages → an "Earlier chat" thread |
| `backend/app/sources/sitemap.py` | robots.txt, sitemap parsing, URL filtering (pure, over the `Fetcher` port) |
| `backend/app/sources/git.py` | Repo URL parsing, archive URL, in-memory tar reading |
| `backend/app/sources/sync.py` | `run_sync`: a source → documents → ingestion tasks; removal of vanished documents |
| `backend/app/adapters/throttle.py` | `RedisHostThrottle`: one fetch per host per crawl delay, across workers |
| `backend/app/tasks/sources.py` | `sync_source`, `sync_due_sources` (beat), `delete_source_documents` |
| `backend/app/tools/dump_openapi.py`, `backend/app/tools/export_feedback.py` | Snapshot writer; thumbs-down answers → draft eval items on stdout |
| `backend/openapi.json` | Committed schema for phase 6's generated client |

---

### Task 1: API contract foundation and OpenAPI snapshot

**Files:**
- Create: `backend/app/api/responses.py`, `backend/app/api/openapi.py`, `backend/app/tools/__init__.py`, `backend/app/tools/dump_openapi.py`, `backend/tests/test_openapi.py`, `backend/openapi.json`
- Modify: `backend/app/main.py`, `backend/app/api/projects.py`, `backend/app/api/documents.py` (response models only in this task), `backend/app/api/webhooks.py` (`include_in_schema=False`), `backend/app/core/models.py`, `Makefile` (`openapi` target), `docs/architecture.md` (§12 D25–D30, §4 table rows, see Interfaces), `eval/harness/client.py` (`create_project` reads `id`), `eval/tests/test_client.py`, `backend/tests/test_projects.py`

**Interfaces:**
- `ErrorResponse(detail: str, request_id: str | None = None)`; `errors(*codes: int) -> dict[int, dict]` returning `{code: {"model": ErrorResponse}}` for use in `responses=`.
- `ProjectOut(id: str, name: str, description: str, status: Literal["active","deleting"], embedder_id: str | None, created_at: datetime)` with `ProjectOut.from_mongo(doc)`. `ProjectModel` stays the Mongo-side model; routes return `ProjectOut`.
- `SearchHit(rank: int, chunk_id: str, text: str, score: float, source: SourceRef)`, `SourceRef(label: str, url: str | None, page: int | None)`, `SearchResponse(results: list[SearchHit])` for `POST /api/projects/{project_id}/search` (path unchanged: the harness uses it).
- `AcceptedResponse(status: Literal["accepted"], message: str)` for 202s.
- `app.api.openapi.operation_id(route: APIRoute) -> str` (= `route.name`), passed as `generate_unique_id_function`; `install_openapi(app, extra_models: Sequence[type[BaseModel]])` overrides `app.openapi` to add `extra_models` to `components.schemas` (used by Task 5 for SSE payloads; empty now).
- `GET /` gets `include_in_schema=False`. CORS `allow_methods` becomes `GET, POST, PUT, PATCH, DELETE, OPTIONS`.
- `python -m app.tools.dump_openapi` prints `json.dumps(create_app(Settings(ENV="development")).openapi(), indent=2, sort_keys=True)` plus a newline. `make openapi` runs `cd backend && .venv/bin/python -m app.tools.dump_openapi > openapi.json`. Request schemas hold no settings values (D30), so a local `.env` cannot change the output.
- `docs/architecture.md`: add D25–D30 (text in the "Decisions added" list at the end of this plan) to §12, and update §4: `sources.type` is `url|sitemap|git` (uploads are documents without a source), `sources` gains `key`, `sync{schedule,status,run_id,started_at,last_synced_at,next_sync_at,error,stats}`; `documents` gains `source_id?`, `kind: url|upload|git`, `display_url?`, `upload_ext?`, `raw_hash`, `crawl_delay_s?`; `messages` gains `status`, `error?`, `reply_to?`; `query_traces` gains `thread_id`, `query`, `retrieval_mode`, `created_at`, indexes as in Task 2.

- [ ] **Step 1: Preflight.** `git status` clean on `revamp`; Docker running; backend and eval suites pass (expect 391 and 282); note the counts.
- [ ] **Step 2: Write failing tests** in `test_openapi.py`:
  - `test_schema_generates`: `create_app().openapi()` has `openapi`, `paths`, `components.schemas.ErrorResponse`.
  - `test_every_route_is_typed`: for every `APIRoute` with `include_in_schema`, `route.response_model is not None or route.status_code == 204 or issubclass(route.response_class, EventSourceResponse)`; `route.tags` is non-empty; the operation ID matches `^[a-z][a-z0-9_]*$`.
  - `test_operation_ids_unique`.
  - `test_declared_errors_use_error_response`: every 4xx/5xx response except 422 in the schema references `#/components/schemas/ErrorResponse`.
  - `test_no_underscore_id_in_responses`: no response schema has a property named `_id`.
  - `test_snapshot_is_current`: the generated schema equals `backend/openapi.json` (failure message: "run make openapi").
  - In `test_projects.py`: `test_create_project_returns_id` (`"id"` in the body, `"_id"` not).
  - Eval: `test_create_project_reads_id` with the fake API returning `{"id": ...}`.
- [ ] **Step 3: Run; they fail.**
- [ ] **Step 4: Implement.** Add `responses=errors(401, 404, 429)` (as applicable) to the existing routes; give `search_project` its `SearchResponse`; `list_documents`/`delete_document` keep their paths in this task (Task 8 moves them). Write D25–D30 and the §4 updates into `docs/architecture.md`. Generate `backend/openapi.json`.
- [ ] **Step 5: Run backend and eval suites and ruff; they pass.**
- [ ] **Step 6: Commit** `feat(api): typed responses, operation ids and an openapi snapshot`.

---

### Task 2: Data model, indexes, v1 message migration, deletion cascade

**Files:**
- Modify: `backend/app/core/database.py`, `backend/app/core/config.py`, `backend/app/main.py` (lifespan), `backend/app/ingest/deletion.py`, `backend/tests/test_database.py`, `backend/tests/test_deletion.py`, `backend/tests/test_config_defaults.py`
- Create: `backend/app/core/migrations.py`, `backend/tests/test_migrations.py`

**Interfaces:**
- Settings (all with defaults; documented in `config.py` comments): `TRACE_TTL_DAYS: int = 30`, `HISTORY_MESSAGES: int = 10`, `MAX_THREADS_PER_PROJECT: int = 200`, `MAX_SOURCES_PER_PROJECT: int = 20`, `SOURCE_MAX_DOCUMENTS: int = 200` (page/file cap per source), `MAX_DOCUMENTS_PER_PROJECT` raised from 100 to **500**, `MAX_TEXT_UPLOAD_MB: int = 5`, `SYNC_DUE_INTERVAL_S: int = 900`, `CRAWL_DELAY_S: float = 1.0`, `CRAWL_MAX_DELAY_S: float = 10.0`, `SITEMAP_MAX_FILES: int = 50`, `SITEMAP_MAX_MB: int = 50` (decompressed), `GIT_HOSTS: list[str] = ["github.com", "gitlab.com"]` (CSV like `CORS_ORIGINS`), `GIT_ARCHIVE_MAX_MB: int = 50`, `GIT_MAX_FILE_KB: int = 1024`, `GIT_MAX_MEMBERS: int = 50000`.
- `init_db` adds (all `create_index`, idempotent):
  - `threads`: `[("project_id",1),("user_id",1),("updated_at",-1),("_id",-1)]`
  - `messages`: `[("thread_id",1),("created_at",-1),("_id",-1)]`; partial `[("project_id",1),("feedback.at",-1),("_id",-1)]` with `partialFilterExpression={"feedback.rating": {"$exists": True}}`; the existing `(project_id, created_at)` stays (project deletion).
  - `query_traces`: unique `[("message_id",1)]`; `[("project_id",1),("created_at",-1)]`; TTL `[("created_at",1)]` with `expireAfterSeconds=TRACE_TTL_DAYS*86400` (a TTL index must be single-field, so §4's `(project_id, created_at)` + TTL is two indexes).
  - `sources`: `[("project_id",1),("created_at",-1)]`; unique `[("project_id",1),("key",1)]`; `[("sync.status",1),("sync.next_sync_at",1)]`.
  - `documents`: partial `[("source_id",1)]` with `partialFilterExpression={"source_id": {"$type": "string"}}`.
- `migrate_v1_messages(db: AsyncDatabase) -> int`: for every `project_id` with messages lacking `thread_id`, create one thread `{project_id, user_id: <project owner>, title: "Earlier chat", title_set: True, created_at: first message time, updated_at: last message time}` and set `thread_id`, `user_id` and `status: "complete"` on those messages. Messages of a missing project are deleted. Returns the number of threads created. Called in `lifespan` after `init_db`.
- `delete_project_data` additionally deletes `threads`, `query_traces` and `sources` with `project_id`.

- [ ] **Step 1: Write failing tests.**
  - `test_init_db_creates_phase5_indexes`: index names/keys present; the TTL index has `expireAfterSeconds == 2592000`.
  - `test_init_db_is_idempotent` (extend the existing one).
  - `test_migrate_v1_messages_groups_by_project`: two projects with v1 messages give two threads titled "Earlier chat", owned by each project's `user_id`, messages carry `thread_id`; a second run returns 0 and creates nothing.
  - `test_migrate_drops_messages_of_missing_projects`.
  - `test_delete_project_removes_threads_traces_sources`.
  - `test_document_quota_default_is_500` in `test_config_defaults.py`.
- [ ] **Step 2: Run; they fail. Implement. Run the full suite and ruff; they pass.**
- [ ] **Step 3: Commit** `feat(db): threads, traces and sources collections with indexes and v1 message migration`.

---

### Task 3: Shared turn pipeline, retrieval trace, LLM usage

**Files:**
- Modify: `backend/app/rag/answer.py`, `backend/app/rag/retrieval.py`, `backend/app/ports.py` (`LLMProvider.stream`), `backend/app/adapters/llm.py`, `backend/tests/fakes/llm.py`, `backend/tests/test_answer.py`, `backend/tests/test_retrieval.py`, `backend/tests/test_adapters_llm.py`

**Interfaces:**
- `retrieval.RetrievalTrace` (mutable dataclass): `timings: dict[str, float]` (milliseconds; keys from `embed, dense, lexical, fuse, fetch, rerank`), `candidates: list[TraceCandidate]`, `mode: str`. `TraceCandidate(chunk_id: str, document_id: str, dense_rank: int | None, lexical_rank: int | None, fused_score: float | None, rerank_score: float | None, final_rank: int | None)`; ranks are 1-based positions in each side's list; `fused_score` is the RRF score (hybrid) or the dense score (dense mode). `candidates` holds the window that survived the version/deleting filter (at most `RERANK_CANDIDATES`), in final order first, then the rest.
- `retrieve(db, services, project_id, query, top_k, trace: RetrievalTrace | None = None)`; with `trace=None` behaviour and cost are unchanged.
- `LLMProvider.stream(messages, max_tokens=2048, temperature=0.2, usage: dict | None = None)`: when a dict is passed, the adapter sets `usage["in"]` and `usage["out"]` from the provider's usage metadata if reported (LangChain `AIMessageChunk.usage_metadata`; `ChatOpenAI(..., stream_usage=True)`), and leaves them absent otherwise. `ScriptedLLM.stream` sets `in = sum(len(m.content) for m in messages) // 4`, `out = len(reply) // 4`.
- `answer.PreparedTurn(query: str, chunks: list[RetrievedChunk], messages: list[ChatMessage], trace: RetrievalTrace)`; `async def prepare_turn(db, services, project_id, question, history, top_k=None) -> PreparedTurn` (condense — timing key `condense` — strip history markers, retrieve with a trace, build the prompt; raises `TimeoutError` when retrieval times out; `chunks == []` when nothing is ready).
- `answer.AnswerResult(content: str, citations: list[Citation], sources: list[Source], grounded: bool, refused: bool)`; `def finish_answer(answer: str, chunks: Sequence[RetrievedChunk]) -> AnswerResult` = today's tail of `answer_question` (refusal → no citations, not grounded; else `validate_citations`, sources from citations, `grounded = bool(citations)`).
- `passages(chunks) -> list[dict]`: `{"n", "chunk_id", "document_id", "label", "url", "page", "heading_path", "text"}`, `n` from 1 (the prompt's numbering).
- `answer_question(...)` keeps its signature and return shape and is rewritten as `prepare_turn` + `llm.complete` + `finish_answer` (used by tests and kept for scripts).

- [ ] **Step 1: Write failing tests.**
  - `test_retrieve_records_trace_hybrid`: with `InMemoryBM25` and two documents, `trace.timings` has `embed, dense, lexical, fuse, fetch` (and `rerank` with `tests.fakes.reranker.IdentityReranker`), every candidate has a `dense_rank` or `lexical_rank`, and `final_rank` is 1..k for the returned chunks in order.
  - `test_retrieve_trace_skips_dropped_versions`: a stale-version chunk is not a candidate.
  - `test_retrieve_without_trace_unchanged` (existing results equal with and without a trace).
  - `test_finish_answer_matches_answer_question`: for a cited answer, a refusal and an uncited answer, `finish_answer` gives the same `citations`/`grounded`/`sources` that `answer_question` returns.
  - `test_prepare_turn_strips_history_markers_and_times_condense`.
  - `test_openai_stream_reports_usage` (adapter, with a fake `http_async_client` returning a final chunk with usage) and `test_stream_without_usage_leaves_dict_empty`.
- [ ] **Step 2: Run; they fail. Implement. Full suite and ruff pass** (all existing `test_answer.py` tests must pass unchanged).
- [ ] **Step 3: Commit** `refactor(rag): shared turn pipeline with retrieval traces and llm usage`.

---

### Task 4: Threads and message history

**Files:**
- Create: `backend/app/api/pagination.py`, `backend/app/api/threads.py`, `backend/tests/test_threads.py`, `backend/tests/test_pagination.py`
- Modify: `backend/app/api/deps.py`, `backend/app/api/schemas.py`, `backend/app/api/responses.py`, `backend/app/main.py`, `backend/tests/test_authz.py`, `backend/openapi.json`

**Interfaces:**
- `pagination.encode_cursor(at: datetime, oid: ObjectId) -> str` (urlsafe base64 of `"{iso}|{oid}"`), `decode_cursor(cursor: str) -> tuple[datetime, ObjectId]` (raises `HTTPException(400, "invalid cursor")`), `before(field: str, cursor: str | None) -> dict` (keyset filter `{"$or": [{field: {"$lt": t}}, {field: t, "_id": {"$lt": oid}}]}` or `{}`).
- `deps.load_owned_thread(db, thread_id, user_id) -> dict` and dependency `get_owned_thread(thread_id, ...)`: the thread must exist with `user_id` and its project must pass `load_owned_project`; any failure → `404 "thread not found"`.
- Schemas: `ThreadCreate(title: str | None = Field(None, min_length=1, max_length=100))`, `ThreadUpdate(title: str = Field(min_length=1, max_length=100))`, both `extra="forbid"`, whitespace-stripped.
- Responses: `ThreadOut(id, project_id, title, created_at, updated_at)`, `ThreadPage(items: list[ThreadOut], next_cursor: str | None)`, `CitationOut(n, chunk_id, document_id, label, url, page)`, `FeedbackOut(rating: Literal["up","down"], comment: str | None, at: datetime)`, `MessageError(code: str, message: str)`, `MessageOut(id, thread_id, role: Literal["user","assistant"], content, citations: list[CitationOut], grounded: bool | None, status: Literal["complete","error","incomplete"], error: MessageError | None, feedback: FeedbackOut | None, has_trace: bool, created_at)`, `MessagePage(items: list[MessageOut], next_cursor: str | None)`.
- Routes (tag `threads`):
  - `GET /api/projects/{project_id}/threads?limit=20&cursor=` → `ThreadPage` (`list_threads`; newest `updated_at` first; `limit` 1–100). Only the caller's threads.
  - `POST /api/projects/{project_id}/threads` → 201 `ThreadOut` (`create_thread`; `thread_write` limit; 403 `"thread limit reached"` at `MAX_THREADS_PER_PROJECT`; `title` defaults to `"New chat"` with `title_set: False`, an explicit title sets `title_set: True`).
  - `GET /api/threads/{thread_id}` → `ThreadOut` (`get_thread`).
  - `PATCH /api/threads/{thread_id}` → `ThreadOut` (`rename_thread`; sets `title_set: True`; `thread_write` limit).
  - `DELETE /api/threads/{thread_id}` → 204 (`delete_thread`; deletes its messages and their `query_traces` by `message_id`).
  - `GET /api/threads/{thread_id}/messages?limit=50&cursor=` → `MessagePage` (`list_messages`; the page holds the newest messages older than the cursor, returned oldest first; `next_cursor` points to older ones; `limit` 1–100).

- [ ] **Step 1: Write failing tests.**
  - Pagination: `test_cursor_round_trip`, `test_bad_cursor_is_400`, `test_keyset_breaks_ties_by_id` (three rows with the same timestamp page correctly with limit 1).
  - `test_create_list_rename_delete_thread` (delete removes messages and traces).
  - `test_threads_are_per_user_within_a_project` (user B never sees user A's threads; `list_threads` on A's project is 404 for B).
  - `test_thread_limit_403`.
  - `test_list_messages_pages_backwards_in_chronological_pages`: 5 messages, `limit=2` gives [4,5], then [2,3], then [1] with `next_cursor` null.
  - `test_v1_migrated_messages_list` (a migrated message has `status: "complete"`, empty citations, `has_trace: false`).
  - Authz table: `list_threads`, `create_thread`, `get_thread`, `rename_thread`, `delete_thread`, `list_messages`, using a foreign thread fixture; plus `test_thread_of_deleting_project_is_404`.
- [ ] **Step 2: Run; they fail. Implement. Regenerate the snapshot. Full suite and ruff pass.**
- [ ] **Step 3: Commit** `feat(chat): threads with paginated message history`.

---

### Task 5: Streaming answers over SSE with persisted traces

**Files:**
- Create: `backend/app/api/events.py`, `backend/app/services/chat.py`, `backend/tests/test_chat_stream.py`, `backend/tests/sse.py` (test helper parsing an SSE body into `[(event, data)]`)
- Modify: `backend/app/api/threads.py`, `backend/app/api/schemas.py`, `backend/app/api/openapi.py`, `backend/app/main.py`, `backend/tests/fakes/llm.py` (an option to raise after N chunks and to hang), `backend/tests/test_authz.py`, `backend/tests/test_ratelimit.py`, `backend/openapi.json`

**Interfaces:**
- `MessageCreate(content: str = Field(min_length=1, max_length=4000))`, `extra="forbid"`, whitespace-stripped.
- `POST /api/threads/{thread_id}/messages` (`send_message`, tag `threads`, `response_class=EventSourceResponse`, `chat` rate limit, `responses=errors(401, 404, 409, 429)` plus a 200 `text/event-stream` description naming the events). Ownership, the embedder guard (`ensure_index_matches`) and the thread lock run **before** the stream starts, so their failures are ordinary JSON errors.
- Events (`events.py`, each a Pydantic model; sent as `ServerSentEvent(event=<name>, data=<model>)`):
  - `retrieval` → `RetrievalEvent(thread_id, user_message_id, message_id, query: str, passages: list[PassageOut])`; `PassageOut(n, chunk_id, document_id, label, url, page, heading_path: list[str], text)`. Passage text goes to the project's owner only; it is what citation chips open and what the eval harness reads as `contexts`.
  - `token` → `TokenEvent(text: str)`.
  - `citations` → `CitationsEvent(content: str, citations: list[CitationOut])`: `content` is the final text (invalid markers removed); the client replaces the streamed text with it.
  - `done` → `DoneEvent(message_id: str, grounded: bool, refused: bool)`.
  - `error` → `ErrorEvent(code: Literal["retrieval_timeout","llm_timeout","llm_error","internal"], message: str, message_id: str | None)`.
  - `install_openapi` adds these seven models to `components.schemas` so phase 6 can generate their types.
- `services.chat.stream_turn(db, services, thread: dict, question: str, user_id: str) -> AsyncIterator[ServerSentEvent]`:
  1. History: the thread's last `HISTORY_MESSAGES` messages with `status == "complete"`, chronological.
  2. Insert the user message (`thread_id, project_id, user_id, role: "user", content, status: "complete", created_at`); if `title_set` is false and this is the thread's first message, set `title` to the question's first line cut to 80 characters. Pre-allocate the assistant `message_id` (`ObjectId()`).
  3. `prepare_turn`; `TimeoutError` → `error(retrieval_timeout)`. Emit `retrieval`. No chunks → stream `NO_DOCUMENTS` as one `token`, then `citations` (empty), `done(grounded=False)`.
  4. Stream `services.llm.stream(messages, usage=usage)` under `asyncio.timeout(settings.LLM_TIMEOUT_S)`; emit each non-empty piece as `token`; record `ttft` at the first piece. `TimeoutError` → `error(llm_timeout)`; other exceptions → `error(llm_error)` (logged with the type only).
  5. `finish_answer(full_text, chunks)` → emit `citations`, persist, emit `done`.
  6. Persistence (in `finally`, under `anyio.CancelScope(shield=True)`, so a disconnect still saves): assistant message `{_id: message_id, thread_id, project_id, user_id, role: "assistant", content, citations, grounded, status, error, reply_to: user_message_id, trace_id, created_at}` with `status` `complete`, `error` (partial content kept) or `incomplete` (client went away: `asyncio.CancelledError` from FastAPI's producer task, or `GeneratorExit` when the iterator is closed; both are caught, persisted, and re-raised); a `query_traces` row `{_id: trace_id, message_id, thread_id, project_id, query, retrieval_mode, timings{condense,embed,dense,lexical,fuse,fetch,rerank,ttft,total}, candidates[...], models{llm,embedder,reranker}, tokens{in,out}, created_at}` whenever retrieval ran; `threads.updated_at = now`; release the lock.
- Thread lock: `threads.replying_until`. Acquire with `find_one_and_update({"_id": id, "$or": [{"replying_until": None}, {"replying_until": {"$lt": now}}]}, {"$set": {"replying_until": now + LLM_TIMEOUT_S + 60 s}})`; no match → `409 "a reply is already being written in this thread"`. Released (`$set: None`) in the `finally`.

- [ ] **Step 1: Write failing tests** (`test_chat_stream.py`, parse with `tests/sse.py`):
  - `test_stream_event_order`: events are `retrieval`, ≥1 `token`, `citations`, `done`; joined tokens equal the scripted answer; `done.message_id` is the stored assistant message.
  - `test_stream_persists_message_and_trace`: the assistant message has `citations`, `grounded: true`, `status: "complete"`, `trace_id`; the trace has `timings.ttft`, `timings.total`, candidates and `tokens.in`.
  - `test_invalid_markers_removed_in_citations_event`: scripted `"Yes [1] [9]."` with one chunk → `citations.content == "Yes [1]."` and one citation.
  - `test_refusal_streams_and_is_not_grounded`.
  - `test_no_documents_streams_notice`.
  - `test_retrieval_timeout_emits_error_and_saves_error_message` (patch `retrieve` to raise `TimeoutError`).
  - `test_llm_error_after_tokens_keeps_partial_content` (fake raises after 2 chunks: `error(llm_error)`, stored `status: "error"`, content = the 2 chunks).
  - `test_llm_timeout` (fake hangs; `LLM_TIMEOUT_S` patched to 0.2).
  - `test_disconnect_saves_incomplete_and_unlocks`: call `stream_turn` directly, consume the `retrieval` event and one token, `aclose()` the iterator; stored `status: "incomplete"`, `replying_until` is null.
  - `test_concurrent_send_is_409` (lock held → 409 JSON) and `test_expired_lock_is_taken_over`.
  - `test_history_excludes_errored_messages_and_strips_markers` (the second turn's prompt holds the first complete answer without `[n]` and not the errored one).
  - `test_first_message_sets_title_once` (a renamed thread keeps its title).
  - `test_embedder_mismatch_is_409_before_stream`.
  - `test_openapi_has_sse_event_schemas`: `RetrievalEvent`, `TokenEvent`, `CitationsEvent`, `DoneEvent`, `ErrorEvent` in components; the route's 200 content type is `text/event-stream`.
  - Authz: `send_message` (foreign thread → 404, no message stored). Rate limit: the 21st send in a minute is 429 (adapt the existing chat test).
- [ ] **Step 2: Run; they fail. Implement. Regenerate the snapshot. Full suite and ruff pass.**
- [ ] **Step 3: Commit** `feat(chat): stream answers over sse and store a trace per answer`.

---

### Task 6: Retire the v1 chat routes; the eval harness moves to threads and SSE

**Files:**
- Delete: `backend/app/api/chat.py`; v1-route tests in `backend/tests/test_chat.py` (keep and port the still-meaningful ones into `test_chat_stream.py`: structured sources → citations, v1 messages still load through the migration)
- Modify: `backend/app/main.py`, `backend/app/core/models.py` (drop `ChatMessageModel`, `ChatReply`, `ContextChunk` once unused), `backend/tests/test_authz.py`, `backend/tests/test_ratelimit.py`, `backend/openapi.json`
- Modify: `eval/harness/client.py`, `eval/harness/run.py`, `eval/harness/report.py`, `eval/tests/fake_api.py`, `eval/tests/test_client.py`, `eval/tests/test_run.py`, `eval/tests/test_report.py`, `eval/README.md` (how chat is called now)

**Interfaces:**
- `ApiClient.create_thread(project_id) -> str`, `ApiClient.delete_thread(thread_id) -> None`, `ApiClient.send_message(thread_id, content) -> tuple[dict, float, float | None]` returning `(reply, latency_s, ttft_s)`: streams with `httpx.Client.stream("POST", ...)`, keeps the existing 429/5xx retry policy for the response **before** the stream starts, parses events, and returns `{"content": citations.content (or joined tokens), "citations", "grounded", "contexts": [{"text", "source": {"label","url","page"}} from retrieval.passages], "query", "message_id", "error": ErrorEvent | None}`. `chat` and `clear_chat` are removed.
- `run_item` creates one thread per item, asks its turns in it, records `ttft_s` per turn, maps an `error` event to `record["error"] = "llm error: <code>: <message>"` (the v1 string check stays for old raw files), and deletes the thread in a `finally`.
- `report.LATENCIES` gains `"ttft"` (`ttft_p50`, `ttft_p95` columns; `None` for retrieval-only runs).

- [ ] **Step 1: Write failing eval tests:** `test_send_message_parses_stream` (fake API returns an SSE body with all five event kinds; reply fields and `contexts` correct; `ttft_s` measured with an injected clock), `test_send_message_error_event`, `test_send_message_429_before_stream_is_retried`, `test_run_item_uses_one_thread_per_item_and_deletes_it`, `test_report_has_ttft`. Update `fake_api.py` with thread routes and an SSE reply helper.
- [ ] **Step 2: Remove the v1 routes**; backend tests for `/api/chat/*` are removed or ported; authz and rate-limit tables reference the new routes only.
- [ ] **Step 3: Run backend and eval suites and ruff; they pass. Regenerate the snapshot.**
- [ ] **Step 4: Commit** `feat(eval): harness chats through threads and the sse stream; v1 chat routes removed`.

---

### Task 7: Traces, feedback and passages

**Files:**
- Create: `backend/app/api/messages.py`, `backend/app/api/chunks.py`, `backend/tests/test_traces_api.py`, `backend/tests/test_feedback.py`, `backend/tests/test_chunks_api.py`
- Modify: `backend/app/api/deps.py`, `backend/app/api/schemas.py`, `backend/app/api/responses.py`, `backend/app/main.py`, `backend/tests/test_authz.py`, `backend/openapi.json`

**Interfaces:**
- `deps.load_owned_message(db, message_id, user_id) -> dict`: message with `user_id`, whose thread passes `load_owned_thread`; else `404 "message not found"`.
- `TraceOut(message_id, query, retrieval_mode, created_at, timings: TraceTimings, candidates: list[TraceCandidateOut], models: TraceModels, tokens: TraceTokens)`; `TraceTimings` has the nine keys as `float | None` (ms); `TraceCandidateOut` = `TraceCandidate` fields plus `label: str | None` (joined from `documents`, null if the document is gone); `TraceModels(llm: str, embedder: str, reranker: str | None)`; `TraceTokens(input: int | None, output: int | None)` (Mongo `tokens.in`/`tokens.out`).
- `GET /api/messages/{message_id}/trace` → `TraceOut` (`get_message_trace`, tag `messages`); 404 `"trace not found"` when the message has none or it expired (TTL).
- `FeedbackIn(rating: Literal["up","down"], comment: str | None = Field(None, max_length=1000))`, `extra="forbid"`.
- `PUT /api/messages/{message_id}/feedback` → `FeedbackOut` (`set_feedback`; `feedback` limit; 400 `"feedback is only for answers"` on a user message or a message whose `status != "complete"`; stores `feedback{rating, comment, at}`; repeating the call replaces it).
- `DELETE /api/messages/{message_id}/feedback` → 204 (`clear_feedback`).
- `FeedbackItem(message_id, thread_id, question: str, answer: str, citations: list[CitationOut], grounded: bool | None, rating, comment, at, query: str | None)`; `FeedbackPage(items, next_cursor)`. `GET /api/projects/{project_id}/feedback?rating=down&limit=50&cursor=` (`list_feedback`; newest `feedback.at` first; `question` from the `reply_to` message; `query` from the trace when it still exists; only the caller's messages).
- `ChunkOut(chunk_id, document_id, text, heading_path: list[str], page: int | None, label: str, url: str | None, active: bool)`; `GET /api/chunks/{chunk_id}` (`get_chunk`, tag `chunks`): `active` is `version == document.active_version`; 404 `"passage not found"` when the chunk, its document or its project is missing, foreign or `deleting`, or the ID is malformed.

- [ ] **Step 1: Write failing tests.**
  - `test_trace_round_trip` (after a streamed answer, `GET .../trace` returns timings and candidates with labels).
  - `test_trace_missing_is_404` (a v1 message; a message whose trace row was deleted).
  - `test_feedback_set_replace_clear`, `test_feedback_on_user_message_is_400`, `test_feedback_on_error_message_is_400`, `test_comment_too_long_is_422`.
  - `test_list_feedback_filters_and_pages` (two downs, one up; `rating=down` returns two, newest first, with `question` and `query`).
  - `test_chunk_passage_and_active_flag` (an old version's chunk still present → `active: false`).
  - Authz table: `get_message_trace`, `set_feedback`, `clear_feedback`, `list_feedback`, `get_chunk`; `test_missing_and_foreign_message_identical`.
- [ ] **Step 2: Run; they fail. Implement. Regenerate the snapshot. Full suite and ruff pass.**
- [ ] **Step 3: Commit** `feat(api): answer traces, thumbs feedback and passage lookup`.

---

### Task 8: Documents under projects, Markdown uploads, text-based content hash

**Files:**
- Modify: `backend/app/api/documents.py`, `backend/app/api/responses.py` (`DocumentOut` moves here from `core/models.py`), `backend/app/ingest/pipeline.py`, `backend/app/ingest/state.py`, `backend/app/ingest/deletion.py`, `backend/app/tasks/ingestion.py`, `backend/app/rag/retrieval.py` (`source_for`), `backend/app/core/files.py` (if the extension helpers fit there)
- Modify tests: `test_uploads.py`, `test_documents_api.py`, `test_documents_delete.py`, `test_ingest_pipeline.py`, `test_ingestion_tasks.py`, `test_deletion.py`, `test_retrieval.py`, `test_authz.py`, `test_ratelimit.py`
- Modify: `eval/harness/client.py` (`upload_pdf`, `list_documents` paths), `eval/tests/test_client.py`, `eval/tests/fake_api.py`, `backend/openapi.json`

**Interfaces:**
- `DocumentOut(id, project_id, source_id: str | None, kind: Literal["url","upload","git"], filename, url: str | None (the page URL, or `display_url` for git), title, status, progress: DocumentProgress(done, total), error: MessageError | None, chunk_count, created_at, updated_at)`.
- Routes (tag `documents`): `GET /api/projects/{project_id}/documents?source_id=&status=` → `list[DocumentOut]` (`list_documents`; at most `MAX_DOCUMENTS_PER_PROJECT` rows, newest first); `GET /api/documents/{document_id}` → `DocumentOut` (`get_document`); `DELETE /api/documents/{document_id}` → 202 `AcceptedResponse` (`delete_document`, unchanged behaviour); `POST /api/projects/{project_id}/uploads` (multipart `file`) → 202 `UploadAccepted(document_id, version)` (`upload_file`, `ingest` limit). The old `GET /api/documents/project/{id}` and `POST /api/documents/upload` are removed; `POST /api/documents/url` stays until Task 9.
- Uploads: `.pdf` (25 MB, `%PDF-` magic, as today) or `.md`, `.mdx`, `.markdown`, `.rst`, `.txt` (`MAX_TEXT_UPLOAD_MB`, must decode as strict UTF-8 and contain no NUL byte; else 400 `"file is not valid utf-8 text"`); other extensions 400 `"only pdf and markdown or text files are supported"`. Stored as `upload_path(upload_dir, document_id, version, ext)` = `{document_id}-v{version}.{ext}` with `ext` in `{"pdf","md","rst","txt"}` (`.mdx`/`.markdown` store as `md`); the document row gets `upload_ext`. `remove_uploads(upload_dir, document_id, version=None)` globs `{id}-v*.*` (or `-v{version}.*`) and deletes only allowed extensions inside `UPLOAD_DIR`.
- Pipeline: `kind` `upload` and `git` read the stored file (content type from `upload_ext`: `application/pdf`, `text/markdown`, `text/x-rst`, `text/plain`); `url` fetches.
- **Content hash (D28):** `raw_hash = sha256(raw)`; after extraction `content_hash = text_hash(extracted)` where `text_hash` is sha256 of the title plus the Markdown with trailing whitespace stripped per line and runs of blank lines collapsed. Skip (`mark_skipped`) when the document has an active version and `raw_hash` equals the stored `raw_hash` (before extraction) or `content_hash` equals the stored `content_hash` (after extraction). `commit` stores both. Existing rows hold a raw hash in `content_hash`, so each is re-indexed once on its first re-sync; this is expected.
- `state.upsert_document(db, project_id, kind, uri, filename, *, source_id=None, display_url=None, upload_ext=None, crawl_delay_s=None)` and a sync twin `upsert_document_sync(db: Database, ...)` sharing one `_upsert_update(...)` builder; `source_id`, `display_url`, `crawl_delay_s` are `$set` (a re-sync may adopt an older document with the same `uri`).
- `source_for(doc, page)`: `kind == "git"` → `Source(label=doc["filename"], url=doc.get("display_url"), page=None)`; others unchanged.

- [ ] **Step 1: Write failing tests.**
  - `test_markdown_upload_ingests` (stored as `-v1.md`, pipeline extracts it as Markdown, heading paths present).
  - `test_mdx_stored_as_md`, `test_non_utf8_text_is_400`, `test_nul_byte_text_is_400`, `test_text_upload_cap_413`, `test_unknown_extension_400`.
  - `test_reupload_same_name_is_new_version` (D18 still holds for Markdown).
  - `test_skip_when_text_unchanged_but_markup_changed`: two HTML bodies differing only in a `<script>` nonce → second run `skipped`, `active_version` unchanged.
  - `test_skip_when_raw_unchanged_does_not_extract` (counting extractor).
  - `test_git_kind_reads_stored_file_and_labels_with_display_url`.
  - `test_list_documents_filters_by_source_and_status`, `test_get_document`.
  - `test_remove_uploads_only_touches_known_extensions` (a stray `{id}-v1.sh` file is left alone).
  - Eval: `test_upload_and_list_use_project_paths`.
  - Authz table and the shared ingest-limit test move to the new paths.
- [ ] **Step 2: Run; they fail. Implement. Regenerate the snapshot. Backend and eval suites and ruff pass.**
- [ ] **Step 3: Commit** `feat(ingest): markdown uploads, project-scoped document routes and text content hashes`.

---

### Task 9: Sources, sync runs, schedules and reconciliation

**Files:**
- Create: `backend/app/api/sources.py`, `backend/app/sources/__init__.py`, `backend/app/sources/sync.py`, `backend/app/tasks/sources.py`, `backend/tests/test_sources_api.py`, `backend/tests/test_sync.py`, `backend/tests/test_source_tasks.py`
- Modify: `backend/app/api/schemas.py`, `backend/app/api/responses.py`, `backend/app/api/documents.py` (remove `POST /api/documents/url`), `backend/app/main.py`, `backend/app/tasks/celery_app.py`, `backend/app/tasks/enqueue.py`, `backend/app/ingest/reconcile.py`, `backend/app/tasks/maintenance.py` (`CeleryEnqueuer`), `backend/tests/conftest.py` (recorder: `sync_source`, `delete_source_documents`), `backend/tests/test_celery_config.py`, `backend/tests/test_reconcile.py`, `backend/tests/test_authz.py`, `backend/tests/test_ratelimit.py`, `backend/tests/test_validation.py`
- Modify: `eval/harness/client.py` (`ingest_url` → `POST /api/projects/{id}/sources` with `{"type": "url", "url": ..., "schedule": "off"}`), `eval/tests/test_client.py`, `eval/tests/test_setup.py`, `eval/tests/fake_api.py`, `backend/openapi.json`

**Interfaces:**
- Schemas (discriminated on `type`, `extra="forbid"`): `UrlSourceCreate(type: Literal["url"], url: AnyHttpUrl ≤2048, schedule: Schedule = "off")`; `SourceCreate = Annotated[UrlSourceCreate, Field(discriminator="type")]` in this task (Task 10 adds `SitemapSourceCreate`, Task 11 `GitSourceCreate` to the union, with their config models, discovery and tests); `Schedule = Literal["off","daily","weekly"]`; `SourceUpdate(schedule: Schedule)`. Per-source caps (`max_pages`, `max_files`) above `SOURCE_MAX_DOCUMENTS` are clamped in the route, not the schema.
- Mongo `sources` row: `{project_id, user_id, type, key, config{...the create body minus schedule, normalised}, sync{schedule, status: "queued"|"running"|"idle"|"failed", run_id, started_at, last_synced_at, next_sync_at, error{code,message}|None, stats{found, queued, unchanged, removed, skipped_quota, failed}}, created_at}`. `key` = `url:{url}`, `sitemap:{url}`, `git:{host}/{owner}/{repo}@{ref}` (lowercased host).
- Responses: `SourceOut(id, project_id, type, config: SourceConfig, sync: SyncOut, documents: DocumentCounts(total, ready, working, failed), created_at)`; `SourceConfig` is a discriminated union on `type` (`UrlSourceConfig(type, url)` now; Tasks 10 and 11 add theirs); `SyncOut(schedule, status, last_synced_at, next_sync_at, error: MessageError | None, stats: SyncStats)`.
- Routes (tag `sources`): `POST /api/projects/{project_id}/sources` → 202 `SourceOut` (`create_source`; `ingest` limit; `ensure_index_matches`; 403 `"source limit reached"`; 409 `"this source already exists"`; 400 `"url must be a public http(s) address"` after `assert_public_http_url` (in a thread); claims a run and enqueues `sync_source`); `GET /api/projects/{project_id}/sources` → `list[SourceOut]` (`list_sources`; counts from one `$group` over `documents`); `GET /api/sources/{source_id}` (`get_source`); `PATCH /api/sources/{source_id}` → `SourceOut` (`update_source`; recomputes `next_sync_at`); `POST /api/sources/{source_id}/sync` → 202 `SourceOut` (`sync_source_now`; `source_sync` limit; 409 `"a sync is already running"` when `queued`/`running`); `DELETE /api/sources/{source_id}` → 202 `AcceptedResponse` (`delete_source`: documents with this `source_id` → `deleting` at once, source row deleted, `delete_source_documents` enqueued). `deps.get_owned_source` → `404 "source not found"`.
- `sources.sync.claim(db, source_id, now) -> str | None` (conditional `status ∉ {queued, running}` → `queued`, new `run_id`, `started_at`); `run_sync(db: Database, services: Services, source_id: str, run_id: str, now: datetime, enqueue: SyncEnqueuer, upload_dir: str) -> SyncStats`: `queued`→`running` only if `run_id` matches (else return; a stale task); discover `Planned` items through `DISCOVERERS[type]` (a dict of functions; `url` → one item; Tasks 10 and 11 register `sitemap` and `git`); per item: stop if the source row is gone (re-checked every 20 items); new `uri` beyond `MAX_DOCUMENTS_PER_PROJECT` → `skipped_quota`; a git item whose `text_hash` equals the ready document's `content_hash` → `unchanged` (no new version); otherwise `upsert_document_sync` (`DocumentBusy` → `failed`), write the stored file for git items, `enqueue.ingest`. Then **removal**: documents of the source whose `uri` was not planned are set `deleting` and `enqueue.delete_document`, unless discovery reported errors, found zero items, or removal would exceed half of the source's documents (then `removed = 0` and `sync.error = {code: "removal_skipped", ...}` while status is `idle`). Finish: `status: idle`, `last_synced_at`, `next_sync_at = now + 1 day | 7 days | None`, `stats`. `SyncError(code, message)` → `status: failed`, `error`, `next_sync_at` as above.
- `Planned(uri: str, filename: str, kind: Literal["url","git"], display_url: str | None = None, content: bytes | None = None, upload_ext: str | None = None, crawl_delay_s: float | None = None)`; `Discovery(items: list[Planned], errors: list[str])`.
- `SyncEnqueuer` protocol: `ingest(document_id, version)`, `delete_document(document_id)`.
- Tasks: `app.tasks.sources.sync_source(source_id, run_id)` (queue `ingest`; `TransientError` retried 3 times with backoff, then `failed`); `sync_due_sources()` (queue `maintenance`; beat entry `sync-due-sources` every `SYNC_DUE_INTERVAL_S`; claims sources with `sync.schedule != "off"`, `next_sync_at <= now`, status `idle`/`failed`, and enqueues them); `delete_source_documents(source_id, project_id)` (queue `maintenance`; `delete_document_data` for each document with that `source_id`). `enqueue.enqueue_sync_source`, `enqueue.enqueue_delete_source_documents`.
- Reconciler additions: sources `queued`/`running` with `started_at` older than `INGEST_STUCK_MINUTES` → `failed` (`"stuck"`); documents whose `source_id` names no existing source → `deleting` + `delete_document`. New counters `stuck_sources`, `orphan_documents`.

- [ ] **Step 1: Write failing tests.**
  - API: `test_create_url_source_claims_and_enqueues` (202, `sync.status == "queued"`, recorder has `("sync_source", id, run_id)`), `test_private_url_source_is_400`, `test_duplicate_source_409`, `test_source_limit_403`, `test_sync_now_409_while_running`, `test_patch_schedule_sets_next_sync`, `test_delete_source_hides_documents_and_enqueues`, `test_list_sources_counts_documents`, `test_extra_fields_rejected` (validation), `test_max_pages_clamped_to_setting`.
  - Sync: `test_url_source_creates_document_with_source_id`, `test_stale_run_id_does_nothing`, `test_quota_skips_new_but_resyncs_existing`, `test_vanished_documents_removed`, `test_no_removal_when_discovery_failed_or_empty`, `test_no_removal_above_half`, `test_source_deleted_mid_sync_stops`, `test_sync_error_marks_failed_with_next_sync`.
  - Tasks/beat: `test_beat_schedule_has_sync_due` (celery config), `test_sync_due_claims_only_due_sources` (`off`, future `next_sync_at`, and `running` are left alone), `test_transient_error_retries_then_fails`.
  - Reconcile: `test_stuck_sync_marked_failed`, `test_orphan_source_documents_deleted`.
  - Authz table: `create_source`, `list_sources`, `get_source`, `update_source`, `sync_source_now`, `delete_source`.
  - Eval: `test_ingest_url_creates_url_source_with_schedule_off`.
- [ ] **Step 2: Run; they fail. Implement. Remove `POST /api/documents/url` (its SSRF and quota tests move to `create_source`). Regenerate the snapshot. Backend and eval suites and ruff pass.**
- [ ] **Step 3: Commit** `feat(sources): sources with scheduled sync runs, removal guard and reconciliation`.

---

### Task 10: Whole-site crawl from a sitemap

**Files:**
- Create: `backend/app/sources/sitemap.py`, `backend/app/adapters/throttle.py`, `backend/tests/test_sitemap.py`, `backend/tests/test_throttle.py`, `backend/tests/fakes/throttle.py`
- Modify: `backend/app/api/schemas.py`, `backend/app/api/responses.py`, `backend/app/api/sources.py`, `backend/tests/test_sources_api.py`, `backend/openapi.json`, `backend/app/ports.py` (`HostThrottle`, `Fetcher.fetch` gains `max_bytes`), `backend/app/adapters/fetcher.py`, `backend/tests/fakes/fetcher.py`, `backend/app/container.py` (`Services.throttle`), `backend/app/sources/sync.py`, `backend/app/ingest/pipeline.py`, `backend/tests/test_sync.py`, `backend/tests/test_ingest_pipeline.py`, `backend/tests/test_fetcher.py`

**Interfaces:**
- `SitemapSourceCreate(type: Literal["sitemap"], url, max_pages: int = Field(200, ge=1, le=1000), path_prefix: str | None = Field(None, pattern=r"^/[^\s?#]*$", max_length=200), schedule: Schedule = "weekly")` joins `SourceCreate`; `SitemapSourceConfig(type, url, max_pages, path_prefix)` joins `SourceConfig`; `key = "sitemap:{url}"`; the create route runs `assert_public_http_url` on it.
- `HostThrottle` protocol: `wait(host: str, interval_s: float) -> None` (blocks until this caller may fetch from `host`; raises `TransientError` after `max_wait_s`). `RedisHostThrottle(redis_url: str, max_wait_s: float = 120)`: loop `SET polite:{host} 1 NX PX <interval ms>`; on failure sleep `min(PTTL, 1 s)`. `Services.throttle: HostThrottle | None = None` (built in `get_services`; the API never calls it). Fake `RecordingThrottle` records `(host, interval)`.
- `Fetcher.fetch(url: str, max_bytes: int | None = None) -> FetchResult` (`None` = the instance cap). `DictFetcher` accepts and ignores it.
- `sitemap.Robots(parser: RobotFileParser | None, crawl_delay_s: float, sitemaps: list[str])`; `load_robots(fetcher, origin: str) -> Robots`: 4xx → allow all; `TransientError` propagates (the run retries, then fails `robots_unavailable`); crawl delay = `min(max(robots Crawl-delay for USER_AGENT, CRAWL_DELAY_S), CRAWL_MAX_DELAY_S)`.
- `parse_sitemap(data: bytes) -> tuple[Literal["urlset","sitemapindex"], list[str]]`: gunzips when the bytes start with `\x1f\x8b` (read at most `SITEMAP_MAX_MB`; more → `SyncError("sitemap_too_large")`); rejects any `<!DOCTYPE` or `<!ENTITY` (`SyncError("sitemap_invalid")`); parses with `xml.etree.ElementTree`, namespace-agnostic `loc` elements.
- `discover(fetcher, throttle, config: SitemapSourceConfig, max_pages: int) -> Discovery`: root = `config.url`; the sitemap is the URL itself if its path ends in `.xml`/`.xml.gz`, else robots `Sitemap:` lines on the same host, else `{origin}/sitemap.xml`. Breadth-first over at most `SITEMAP_MAX_FILES` sitemap files and depth 2 (an index inside an index is ignored and noted in `errors`); every fetch goes through `throttle.wait(host, delay)` and the SSRF-checking fetcher. Page URLs are kept when: scheme http(s); host and port equal the root's (case-insensitive); path starts with `path_prefix` if set; `robots.can_fetch("DocIntelliBot", url)`; fragment removed; first occurrence wins. Stops once `max_pages` URLs are kept. Items are `Planned(uri=url, filename=url, kind="url", crawl_delay_s=delay)`.
- Pipeline: a `url` document with `crawl_delay_s` calls `services.throttle.wait(host, crawl_delay_s)` before fetching, and fails `off_site_redirect` if the final URL's host differs from the document's.

- [ ] **Step 1: Write failing tests** (all with `DictFetcher` or `httpx.MockTransport`):
  - Robots: `test_robots_404_allows_all`, `test_robots_5xx_is_transient`, `test_disallow_filters_urls`, `test_crawl_delay_clamped` (robots 60 → 10; none → 1).
  - Parsing: `test_urlset_and_index_parsed_namespace_agnostic`, `test_gzip_sitemap`, `test_gzip_bomb_rejected` (a stream that inflates past the cap), `test_doctype_or_entity_rejected`.
  - Discovery: `test_nested_index_depth_capped`, `test_sitemap_file_cap`, `test_off_host_and_other_port_dropped`, `test_fragment_and_duplicate_dedup`, `test_path_prefix`, `test_page_cap`, `test_sitemap_from_robots_then_default`, `test_every_fetch_is_throttled`.
  - SSRF: `test_sitemap_on_private_address_fails_run` (real `HttpFetcher` with a `check_url` that raises for one host → `SyncError`/`failed`, nothing upserted).
  - Throttle (Redis testcontainer): `test_second_wait_blocks_for_interval` (two calls ≥ interval apart), `test_wait_gives_up_with_transient_error`.
  - Pipeline: `test_crawled_page_waits_for_throttle`, `test_off_site_redirect_fails_document`.
  - API: `test_create_sitemap_source` (202, config echoed, `max_pages` clamped), `test_sitemap_bad_path_prefix_422`.
  - Sync: `test_sitemap_source_end_to_end` (three pages discovered, three documents with `source_id` and `crawl_delay_s`, three ingest enqueues; a second sync with one page gone removes it).
- [ ] **Step 2: Run; they fail. Implement. Regenerate the snapshot. Full suite and ruff pass.**
- [ ] **Step 3: Commit** `feat(sources): crawl a site from its sitemap, respecting robots.txt and a per-host pace`.

---

### Task 11: Git repository ingestion from HTTPS archives

**Files:**
- Create: `backend/app/sources/git.py`, `backend/tests/test_git_source.py`
- Modify: `backend/app/sources/sync.py`, `backend/app/api/schemas.py`, `backend/app/api/responses.py`, `backend/app/api/sources.py`, `backend/tests/test_sync.py`, `backend/tests/test_sources_api.py`, `backend/openapi.json`

**Interfaces:**
- `GitSourceCreate(type: Literal["git"], url, ref: str = Field("HEAD", pattern=r"^[A-Za-z0-9._/-]{1,200}$"), paths: list[str] = Field([], max_length=20), max_files: int = Field(200, ge=1, le=1000), schedule: Schedule = "weekly")` (each path ≤ 200 characters, no `..` part) joins `SourceCreate`; `GitSourceConfig(type, url, ref, paths, max_files)` joins `SourceConfig`; `key = "git:{host}/{owner}/{repo}@{ref}"`.
- `RepoRef(host: str, owner: str, repo: str, ref: str)`; `parse_repo_url(url: str, ref: str, allowed_hosts: Sequence[str]) -> RepoRef`: `https` only; host in `allowed_hosts`; GitHub path exactly `/{owner}/{repo}` (optional `.git`, trailing slash); GitLab `/{group}[/{subgroup}…]/{repo}` up to 5 segments; segments match `^[A-Za-z0-9_.-]{1,100}$` and are not `.`/`..`; `ref` matches the schema pattern and contains no `..`; else `ValueError` (the route turns it into 400 `"unsupported git host"` or `"invalid repository url"`).
- `archive_url(repo: RepoRef) -> str`: GitHub `https://codeload.github.com/{owner}/{repo}/tar.gz/{ref}`; GitLab `https://gitlab.com/{path}/-/archive/{ref}/{repo}-{ref}.tar.gz` (`ref` URL-quoted with `safe=""`, path segments quoted). `blob_url(repo, path) -> str` for citations (`https://github.com/{o}/{r}/blob/{ref}/{path}`, `https://gitlab.com/{path}/-/blob/{ref}/{path}`).
- `GitFile(path: str, content: bytes, ext: str)`; `read_archive(data: bytes, *, include: Sequence[str], max_files: int, max_file_bytes: int, max_members: int) -> tuple[list[GitFile], list[str]]` (files, notes): `tarfile.open(fileobj=BytesIO(data), mode="r|gz")`, streaming; never writes to disk and never calls `extract`/`extractall`. Per member: count it (over `max_members` → `SyncError("archive_too_many_entries")`); skip unless `isreg()` (symlinks, hard links, devices, directories); drop the first path component (the archive's root folder); reject absolute paths and any `..` part; keep only `.md .mdx .markdown .rst .txt`; skip unless under one of `include` (empty = everything); skip if `size > max_file_bytes` (noted); read it; skip Git LFS pointers (`content.startswith(b"version https://git-lfs.github.com/spec/v1")`), non-UTF-8 or NUL-containing files (noted). Stop after `max_files` kept files. A corrupt archive → `SyncError("archive_invalid")`.
- `discover_git(fetcher, config: GitSourceConfig, max_files: int, source_id: str) -> Discovery`: `fetcher.fetch(archive_url, max_bytes=GIT_ARCHIVE_MAX_MB MiB)` (`FetchError("too_large")` → `SyncError("archive_too_large")`; 404 → `SyncError("repository_not_found", "public repository or ref not found")`), then `read_archive`; items are `Planned(uri=f"git:{source_id}:{path}", filename=f"{owner}/{repo}/{path}", kind="git", display_url=blob_url(...), content=..., upload_ext="md" | "rst" | "txt")`.

- [ ] **Step 1: Write failing tests** (archives built in-test with `tarfile` + `gzip` in memory):
  - URL parsing: `test_github_and_gitlab_urls`, `test_rejects_other_hosts_http_and_userinfo`, `test_rejects_bad_ref` (`..`, space, `?`, `%2e%2e`), `test_rejects_dot_segments`, `test_archive_and_blob_urls`.
  - Archive: `test_reads_allowed_text_files_only`, `test_skips_symlink_and_hardlink`, `test_rejects_traversal_and_absolute_names` (skipped, noted, nothing outside is read), `test_file_size_cap`, `test_member_count_cap`, `test_lfs_pointer_skipped`, `test_non_utf8_skipped`, `test_include_paths`, `test_max_files`, `test_corrupt_archive`.
  - Fetch: `test_archive_download_cap` (`FetchError("too_large")` → run `failed`, `archive_too_large`), `test_missing_repo_404`.
  - Sync: `test_git_source_end_to_end` (two files → two `git` documents with stored `.md` files and `display_url`; a re-sync with one file unchanged and one edited enqueues only the edited one; a removed file is deleted).
  - API: `test_create_git_source`, `test_git_source_unsupported_host_400`, `test_git_source_bad_ref_422`.
- [ ] **Step 2: Run; they fail. Implement. Regenerate the snapshot. Full suite and ruff pass.**
- [ ] **Step 3: Commit** `feat(sources): ingest public git repositories from https archives`.

---

### Task 12: Thumbs-down answers become draft eval items (through a human)

**Files:**
- Create: `backend/app/tools/export_feedback.py`, `backend/tests/test_export_feedback.py`
- Modify: `Makefile` (`feedback-export` target), `.gitignore` (`eval/candidates/`), `eval/README.md` ("From feedback to eval items"), `eval/tests/test_dataset_models.py`

**Interfaces:**
- `python -m app.tools.export_feedback --project <id> [--corpus <name>] [--since YYYY-MM-DD]` uses the sync driver on `MONGODB_URI` and writes JSONL to **stdout** (the operator redirects it; nothing is written into the repo by the tool). One line per thumbs-down answer: `{"id": "cand-<message_id>", "corpus": <corpus or "unassigned">, "type": "single_hop" | "multi_turn", "turns": [user questions of the thread up to this answer], "standalone": <trace query or the last question>, "answer": null, "evidence": [], "draft": {"message_id", "bad_answer", "comment", "cited": [labels], "rated_at"}}`.
- `make feedback-export PROJECT=<id> [CORPUS=<name>] [STACK=eval]` runs it inside the API container (`docker compose exec -T backend ...` for the dev stack; `$(COMPOSE) exec -T backend ...`, the eval compose project, with `STACK=eval`) and redirects into `eval/candidates/<project>-<date>.jsonl` (gitignored).
- Draft lines are deliberately **not** valid `Item`s (`draft` is a forbidden extra field, and `answer`/`evidence` are empty for an answerable type), so `load_items` refuses them until a human writes the answer and evidence quotes, removes `draft`, and moves the item into `eval/datasets/questions.jsonl` (D29).

- [ ] **Step 1: Write failing tests.** `test_exports_only_thumbs_down_of_the_project` (an `up`, another project's `down` and a `down` older than `--since` are excluded), `test_multi_turn_draft_has_all_earlier_questions`, `test_standalone_falls_back_without_trace`. Eval: `test_draft_candidate_is_not_a_valid_item` (`Item(**line)` raises).
- [ ] **Step 2: Run; they fail. Implement. Backend and eval suites and ruff pass.**
- [ ] **Step 3: Commit** `feat(eval): export thumbs-down answers as draft eval items for human review`.

---

### Task 13: Documentation of the new surface

**Files:**
- Modify: `docs/architecture.md` (§3 component table: beat also runs source syncs; §5 Ingestion gets "Sources and re-sync" and the content-hash rule; §5 Query names the events with their payloads and the persistence order; §7 adds `HostThrottle` and the `Fetcher.fetch(max_bytes)` and `LLMProvider.stream(usage)` changes), `docs/security.md` (rows below), `eval/README.md` (TTFT column; harness uses threads + SSE), `backend/README` only if one exists

**security.md rows to add:** SSRF through sitemaps and repos (every sitemap, robots and page fetch through the guarded fetcher; same host and port; off-site redirects fail the page; Git hosts allow-listed, archive URL built by us, never from user input verbatim); crawler politeness and abuse (robots.txt, crawl delay ≥ 1 s per host across workers, page cap per source, sources per project, `source_sync` limit); XML attacks (DTD/entity rejection, decompressed-size cap, file count and depth caps); archive attacks (no git binary, no hooks or submodules or LFS, in-memory reading of regular files only, traversal and link members skipped, size and member caps, text extensions only); stream abuse (one reply per thread at a time, chat rate limit, generation stops when the client leaves, persisted as `incomplete`); feedback privacy (exports go to stdout of the operator's own machine, the candidates folder is gitignored, nothing is added to the dataset automatically). Known gaps: private repositories are not supported; DNS rebinding remains as stated (phase 7).

- [ ] **Step 1: Write the documentation.** Check every route, event and field name against the code and `backend/openapi.json`.
- [ ] **Step 2: Commit** `docs: phase 5 api, sources, streaming and security notes`.

---

### Task 14: Phase-end verification, eval regression and real-world smoke

Needs Docker Desktop running, the network, the user's keys (`backend/.env`, never printed) and local Ollama for the chat run.

- [ ] **Step 1: Full verification.** Backend suite, `pytest -q -m mongot`, eval suite, ruff (both), `pip-audit -r requirements.txt`, `backend/scripts/check_licenses.sh` (if it fails only on the stale v1 `pymupdf*` packages in the local venv, record that, as in phase 4; do not uninstall without asking), `cd frontend && npm run build && npm run lint` (the v1 UI still compiles, though its chat and ingestion calls now point at removed routes; phase 6 replaces it), `make openapi` leaves `git status` clean, `git log --format=%B | grep -i claude` prints nothing. Record the counts.
- [ ] **Step 2: Bring up the eval stack** with local Ollama: `make eval-up GEN_PROVIDER=openai_compatible GEN_BASE_URL=http://host.docker.internal:11434/v1 GEN_MODEL=llama3.1:8b GEN_TIMEOUT_S=180` (rebuilds the image; the startup migration runs on the eval database).
- [ ] **Step 3: Retrieval regression on the existing phase 4 projects** (search path unchanged, no re-ingest): `EVAL_STATE_FILE=.state-p4.json EVAL_PROJECT_SUFFIX=-p4 make eval-run LABEL=v2-phase5-retrieval ARGS="--retrieval-only"` then `make eval-report LABEL=v2-phase5-retrieval`. **Gate:** overall recall@5 and MRR within 0.013 (one question) of `eval/results/v2-phase4-retrieval/summary.json`, and no corpus loses more than 0.05 recall@5. A miss is a regression to find and fix before continuing.
- [ ] **Step 4: Fresh ingestion through the new routes:** `EVAL_STATE_FILE=.state-p5.json EVAL_PROJECT_SUFFIX=-p5 make eval-setup` (URL sources with schedule `off`, PDF uploads), then `... make eval-run LABEL=v2-phase5-ingest-retrieval ARGS="--retrieval-only"`, the same gate against `v2-phase4-retrieval`, and `make privacy-check LABEL=v2-phase5-ingest-retrieval` (0 violations). If the RFC re-ingest over this uplink is projected beyond about two hours, stop and ask the user whether to limit this step to `handbook` and `httpx`. Do not tear down the `-p4` or `-p5` projects.
- [ ] **Step 5: Streaming chat run** (the harness now uses threads + SSE): `EVAL_STATE_FILE=.state-p4.json EVAL_PROJECT_SUFFIX=-p4 make eval-run LABEL=v2-phase5-stream ARGS="--corpus handbook"`, then `make eval-judge LABEL=v2-phase5-stream` (resumable; Gemma 4 free tier 503s) and `make eval-report`. Compare correctness, grounded rate, refusal accuracy and false refusals with `v2-phase4-gen-llama3.1-8b` on the handbook rows (same model, same retrieval: expect equal within noise), and report TTFT p50/p95 against §11's 6 s target for a local 8B model. If the judge quota blocks, report the non-judged metrics and say so.
- [ ] **Step 6: Real-world smoke on the eval stack** (a scratch project owned by the eval user, created through the API with the eval token): a sitemap source for the httpx documentation site with `max_pages: 15`, and a Git source `https://github.com/encode/httpx` with `paths: ["docs"]`, `max_files: 15`. Wait until documents are terminal; ask one streamed question and read its trace; trigger `POST /api/sources/{id}/sync` on both and confirm every document is skipped (`stats.unchanged` for git; documents return to `ready` without a new `active_version` for the sitemap); give one answer a thumbs down and run `make feedback-export PROJECT=<id> STACK=eval`. Then delete the scratch project through the API (this deletes only what the smoke created).
- [ ] **Step 7: Write results.** Add a short "Phase 5 checks" section to `eval/README.md` (the three labels, gates, TTFT, smoke outcome, caveats: Gemma 4 judge, not hand-checked). Commit `test(eval): phase 5 regression, streaming and smoke results` with the result directories.
- [ ] **Step 8: Final whole-branch review** of everything since `e693959` (a separate reviewer pass: spec coverage against the roadmap bullets, the Review Focus list, contract rules, security rows). Fix critical and important findings with tests; list deferred minors in the ledger (`.superpowers/sdd/2026-11-27-phase-5-product-backend/progress.md`, gitignored). Commit fixes as `fix: review fixes for ...`.
- [ ] **Step 9: Update `CLAUDE.md`** (phase 5 row: complete, date, plan path, test counts, labels and headline numbers, TTFT, review outcome; Next action: phase 6 in a new chat, Docker first, generate the client from `backend/openapi.json`, use the frontend design skills; notes for phase 6: event order and payloads, `citations.content` replaces streamed text, passages carry text, documents are polled (D10), v1 routes are gone; the cleanup list gains the `-p5` eval projects) and `docs/roadmap.md` (phase 5 marked done). Commit `docs: phase 5 complete, results and session notes`. **Stop and ask the user before starting phase 6.**

---

## Decisions added (Task 1 writes them into `docs/architecture.md` §12)

| # | Decision | Alternatives considered | Why | Revisit if |
|---|---|---|---|---|
| D25 | Chat is thread-scoped: `POST /api/threads/{id}/messages` streams `retrieval → token* → citations → done` or `error` with FastAPI's built-in `EventSourceResponse` (D9); `retrieval` carries the passages' text, `citations` carries the final validated text; the message and its trace are saved even if the client leaves (`incomplete`). The v1 project-level chat routes are removed and old messages migrated into an "Earlier chat" thread; the eval harness consumes the stream | Keep `/api/chat` beside threads; a non-streaming JSON route for the harness; `sse-starlette` | One code path for the UI and the eval, which now measures time to first token; built-in SSE adds no dependency and sends keep-alives; passage text in the stream serves citation chips and the harness without a second request | A proxy buffers SSE, or a client needs resumable streams |
| D26 | Git repositories are ingested from the host's HTTPS tar.gz archive (GitHub, GitLab; public repositories only), downloaded through the SSRF-guarded fetcher and read in memory: regular text files only, no links, traversal names skipped, size and member caps | `git clone` with a git binary (shallow, no submodules, hooks off) | No code from the repository can run (no hooks, filters, LFS smudge, submodules); the SSRF guard and the byte cap apply as for any fetch; no new binary in the image | Private repositories are needed (token storage, phase 7+), or another host matters |
| D27 | Sitemap crawls stay on the root's host and port, obey robots.txt (404 = allow, 5xx = fail the run), cap pages per source, and fetch at most one page per crawl delay per host across all workers (a Redis slot; delay = robots `Crawl-delay` clamped to 1–10 s). A re-sync removes pages that left the sitemap unless discovery failed, found nothing, or would remove more than half | Celery countdowns for pacing; following links instead of sitemaps; always removing vanished pages | Polite by construction even with retries and two workers; a broken sitemap cannot wipe a project | Sites without sitemaps matter |
| D28 | `content_hash` is the hash of the extracted text (title + normalised Markdown); a raw-bytes hash is kept as a cheap first check | Raw-bytes hash only (phase 3); HTTP `ETag`/`If-Modified-Since` | Most HTML pages change bytes on every request (nonces, timestamps) without changing their text, so a raw hash would re-index them on every re-sync | Conditional requests become worth the extra state |
| D29 | Feedback reaches the eval set only through a human: `make feedback-export` writes thumbs-down answers as draft items (deliberately invalid until edited) to a gitignored folder on the operator's machine; nothing is added to `eval/datasets/` automatically | Auto-appending to the dataset; an API endpoint returning drafts | Production questions and answers can quote private documents and must never reach a public repo; an eval item needs evidence quotes only a human can choose (D13) | — |
| D30 | API contract for generated clients: resource paths, `operation_id` = handler name, a response model on every route, `id` not `_id`, one `ErrorResponse` shape, 400 for semantic rejections and 422 only for request validation, and a committed `backend/openapi.json` kept current by a test | Generating the schema from a running server; FastAPI's default operation IDs | Stable, readable generated names; phase 6 builds against a reviewed file; schema drift fails CI | — |

## Self-review notes

- **Spec coverage:** SSE events (Task 5), threads (4), sitemap crawl with robots and page cap (10), Git (11), Markdown uploads (8), scheduled re-sync skipping unchanged content (8, 9, 10, 11), traces (3, 5, 7), feedback and eval feed (7, 12), OpenAPI cleanup (1, every task, 14), "every API the frontend needs" (projects, sources, documents with polling, uploads, threads, messages, stream, traces, feedback, passages; the eval dashboard reads committed result files and needs no API).
- **Type consistency:** `CitationOut` is used by `MessageOut`, `CitationsEvent` and `FeedbackItem`; `PassageOut` matches `answer.passages()`; `TraceCandidate` (Task 3) → `TraceCandidateOut` (Task 7); `Planned`/`Discovery` (Task 9) are produced by Tasks 10 and 11; `upsert_document_sync` (Task 8) is used by Task 9.
- **Out of scope here:** private repositories, conditional GETs, link-following crawls, per-document exclusions inside a sitemap source (a deleted page returns on the next sync), server-side LLM title generation.
