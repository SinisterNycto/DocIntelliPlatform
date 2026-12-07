# DocIntelli v2 — Target Architecture

This is the system we are building toward. `docs/roadmap.md` says in what order; each phase gets its own detailed plan in `docs/superpowers/plans/` right before it starts.

## 1. Goals and non-goals

**Goals**
- Answer questions over a team's private documentation with grounded, clickable, chunk-level citations.
- Privacy by design: document text never leaves infrastructure you control (§8).
- Retrieval quality that is measured, not claimed: an eval suite whose numbers appear in the README.
- Multi-tenant: projects isolated per user, and per organization with admin and member roles (phase 7).
- Operable: idempotent ingestion, self-healing deletes, real traces of every answer, opt-in OpenTelemetry and an audit log of admin actions.

**Non-goals**
- A general web crawler or search engine.
- Fine-tuning models.
- Real-time collaborative editing of documents.
- Supporting every file format. Scope: web pages, PDFs, Markdown/MDX/RST, Git repos.
- Per-document access control, private Git repositories, custom roles, billing, OAuth sign-in for MCP, and MCP tools that write (phase 7 left these out).

## 2. Principles

1. **Plaintext stays home.** Text lives in MongoDB (self-hostable). Pinecone receives only vectors and opaque IDs. The LLM is local by default.
2. **Every external service sits behind an interface** (§7), so it can be swapped or faked in tests.
3. **Measure before changing retrieval.** No retrieval change merges without before/after eval numbers.
4. **Boring and explainable.** No framework we can't explain line by line. LangChain stays for well-understood building blocks (text splitting, embeddings, chat-model clients) inside our adapters; it never touches the vector store, so it can't put text in Pinecone (D6).

## 3. System overview

```mermaid
flowchart LR
  subgraph Browser
    FE[React app]
  end
  FE -- Clerk session JWT --> API
  FE <-- SSE token stream --> API
  Clerk[(Clerk)] -. JWKS .-> API
  Tool[MCP client<br/>Claude Code, Cursor] -- dik_ token --> API
  API -. membership check<br/>(organization tokens) .-> Clerk

  subgraph Your infrastructure
    API[FastAPI api]
    W[Celery worker + beat]
    R[(Redis<br/>broker, rate limits)]
    M[(MongoDB 8.2+<br/>system of record<br/>+ mongot full-text)]
    LLM[LLM runtime<br/>Ollama / vLLM]
    API --> R
    W --> R
    API --> M
    W --> M
    API --> LLM
  end

  API -- query vector --> P[(Pinecone<br/>vectors + IDs only)]
  W -- upsert vectors --> P
  W -- fetch pages --> Web((Doc sites / Git))
  API -. optional hosted LLM .-> G[(Gemini / OpenAI-compatible)]
```

| Component | Responsibility |
|---|---|
| **api** (FastAPI) | Auth, workspaces and roles, rate limits, CRUD, the query pipeline, SSE streaming, `/search` for eval, access tokens, the audit log, and `/mcp`, the read-only MCP server (same process, same retrieval pipeline) |
| **worker** (Celery) | Ingestion pipeline, deletion, source syncs, reconciliation. Celery beat starts due source syncs every 15 minutes and reconciles hourly |
| **MongoDB** | System of record: projects, documents, chunk text, threads, messages, traces, access tokens, the audit log. Lexical search through mongot (`$search`, BM25) |
| **Pinecone** | Dense vector retrieval. One namespace per project |
| **Redis** | Celery broker, rate-limit counters (including the MCP limit) |
| **LLM runtime** | Ollama on the host by default (on macOS it must run natively; Docker on Mac has no GPU access). Any OpenAI-compatible server works |
| **Clerk** | Identity: users, organizations and their roles. Sessions carry the active organization and role (D14); the Backend API is asked for membership only when an organization access token is used (D32) |
| **Jaeger, Prometheus** *(optional)* | Compose profile `observability` (`make observe`): traces and metrics from the api and worker over OTLP/HTTP when `OTEL_ENABLED=true` (D34). Off unless asked for |

## 4. Data model

### MongoDB collections

| Collection | Key fields | Indexes |
|---|---|---|
| `projects` | `user_id` (v1's name for the creator), `org_id?` (absent or null: personal; set: owned by that Clerk organization), `name`, `description`, `status: active\|deleting`, `embedder_id`, `stats{documents,chunks}`, `created_at` | `(user_id, created_at)`, `(org_id, created_at)` |
| `sources` *(phase 5)* | `project_id`, `user_id`, `type: url\|sitemap\|git` (uploads are documents without a source), `key` (normalised identity), `config{…}`, `sync{schedule,status,run_id,started_at,last_synced_at,next_sync_at,error,stats}`, `created_at` | `(project_id, created_at)`, unique `(project_id, key)`, `(sync.status, sync.next_sync_at)` |
| `documents` | `project_id`, `source_id?`, `kind: url\|upload\|git`, `uri` (the URL, or `upload:{filename}`), `display_url?`, `upload_ext?`, `filename` (display name), `title`, `content_hash` (of the extracted text, D28), `raw_hash`, `crawl_delay_s?`, `version`, `active_version`, `status`, `progress{done,total}`, `error{code,message}`, `chunk_count`, `bytes`, timestamps | `(project_id, status)`, unique `(project_id, uri)` |
| `chunks` | `_id = "{document_id}:{version}:{ordinal}"`, `project_id`, `document_id`, `version`, `ordinal`, `text` (without its heading line), `heading_path[]`, `page?` (of its first block), `anchor?`, `token_count`, `overlap_chars` (leading characters repeated from the previous chunk; 0 unless overlap is on) | `(document_id, version)`; mongot search index on `text` with `project_id` as a filter field |
| `threads` *(phase 5)* | `project_id`, `user_id`, `title`, timestamps | `(project_id, user_id, updated_at)` |
| `messages` | `thread_id`, `project_id`, `user_id`, `role`, `content`, `citations[{n,chunk_id,document_id,label,url,page,heading_path}]`, `grounded`, `status: complete\|error\|incomplete`, `error?`, `reply_to?`, `trace_id`, `feedback?{rating,comment}`, `created_at` | `(thread_id, created_at)` |
| `query_traces` | `message_id`, `thread_id`, `project_id`, `query`, `retrieval_mode`, `timings{condense,embed,dense,lexical,fuse,fetch,rerank,ttft,total}`, `candidates[{chunk_id,dense_rank,lexical_rank,fused_score,rerank_score}]`, `models{llm,embedder,reranker}`, `tokens{in,out}`, `created_at` | unique `(message_id)`, `(project_id, created_at)`, TTL 30 days on `created_at` |
| `api_tokens` *(phase 7)* | `user_id`, `org_id?` (the workspace the token was created in), `name`, `prefix`, `sha256_hash` (of the whole token; the token itself is never stored), `scopes[]` (`["read"]`), `created_at`, `expires_at`, `last_used_at?` (refreshed at most once a minute), `revoked_at?` | unique `(prefix)`, `(user_id, org_id)`, `(org_id)` |
| `audit_log` *(phase 7)* | `org_id?`, `user_id` (the actor), `action` (one of ten: `project.create`, `project.delete`, `source.create`, `source.update`, `source.sync`, `source.delete`, `document.upload`, `document.delete`, `token.create`, `token.revoke`), `target_id`, `project_id?`, `label` (what a person needs to recognise a deleted thing: a name, file name, source address; at most 300 characters), `at` | `(org_id, user_id, at, _id)`, `(org_id, at, _id)` |

A project belongs to a **workspace**: personal (`org_id` absent or null; visible only to its creator) or an organization (`org_id` set; visible to all members, managed by admins). Existing projects have no `org_id` and stay personal; nothing was migrated. Threads, messages, traces and feedback keep their author's `user_id` and stay private to them, also inside an organization. Entries in `audit_log` hold only the actor's user ID: the browser shows names from Clerk's member list, and "Former member" for anyone no longer in it.

`documents.status` is a state machine: `queued → fetching → parsing → embedding → indexing → ready`, with `failed` reachable from any working state and `deleting` reachable from any state.

### Pinecone layout
- One serverless dense index per environment and embedder: `{PINECONE_INDEX_PREFIX}-{embedder_slug}`, e.g. `docintelli-dev-minilm-l6`, `docintelli-eval-minilm-l6` (cosine, dimension from the embedder). The adapter creates a missing index on first upsert (D17). Changing the embedder means a new index plus a background re-embed, so the old index keeps serving until the switch.
- Namespace = `project_id`. Record ID = chunk ID. Metadata: `document_id`, `version`, `ordinal`. (Per-document access control, which would have added filter fields here, was not built in phase 7.)
- **No text, titles or URLs** in Pinecone. URLs can leak internal hostnames.

## 5. Flows

### Ingestion
1. The API validates the request (SSRF guard, size limits, quotas), upserts the `documents` row (`queued`, `version + 1`) and enqueues `ingest_document(document_id, version)`.
2. The worker runs: fetch (httpx; SSRF re-checked on every redirect; timeouts; byte cap) → extract to Markdown (§7 `Extractor`) → structure-aware chunking → write `chunks` for this version → embed in batches → upsert to Pinecone in batches of 100. `progress` is updated after every stage and batch.
3. Commit with a conditional update: set `active_version = version` and `status = ready` **only if** the status isn't `deleting` and `version` is still the latest. Then enqueue deletion of the previous version's vectors and chunks.
4. Idempotency comes from deterministic IDs: re-running a task overwrites the same records.
5. Celery: `acks_late`, a time limit per task, retries with exponential backoff for network errors only, and separate `ingest` and `maintenance` queues. Source syncs run on the `ingest` queue; the scheduler and source deletion run on `maintenance`.

**Content-hash rule (D28).** A document keeps two hashes: `raw_hash` (the fetched bytes) and `content_hash` (the extracted text: title plus normalised Markdown). A new version whose `raw_hash` matches the previous version's is skipped before extraction. If only the markup changed, the `content_hash` matches the previous version's and the new version is marked `ready` without new chunks or vectors.

**Sources and re-sync (phase 5).** A source is a place documents come from. `type` is `url` (a web page, a PDF, or a Markdown or text file), `sitemap` (a site crawled from its sitemap, D27) or `git` (the documentation files of a public GitHub or GitLab repository at a ref, D26). Uploads are documents without a source.
- `POST /api/projects/{id}/sources` returns 202 and starts the first sync. `schedule` is `off`, `daily` or `weekly` (default `off` for a URL, `weekly` for a sitemap or Git source). `PATCH /api/sources/{id}` changes the schedule, `POST /api/sources/{id}/sync` runs a sync now, and `DELETE /api/sources/{id}` removes the source and every document it brought in.
- A run goes `queued → running → idle`, or `failed` with an `error` code. A run whose task cannot be put on the queue ends `failed` with `enqueue_failed` (a source that is being created is removed instead, so the request can be repeated), and an unexpected error ends it `failed` with `internal`. Beat's `sync-due-sources` task claims each source that is `idle` or `failed` and whose `next_sync_at` has passed; a source with a run in progress is never claimed twice. A task that starts with a stale `run_id` does nothing; one superseded while running no longer removes anything or updates the source.
- A run's `stats` count what it found, queued, left unchanged, removed, skipped at the quota (`skipped_quota`: a new document over the project's quota), and failed. `unchanged` counts only Git files, compared at discovery; web pages are always counted as `queued`, and the worker skips the unchanged ones. `failed` counts only documents that could not be queued or stored.
- Removal: a document is removed when it is absent from this run's list and the removal guard passes. The guard requires that discovery reported no problem, found at least one document, and that the removal would not take more than half of the source's documents. The list-based removal also covers pages or files pushed past the cap, and Git files now skipped (oversized, LFS pointers, non-UTF-8); none of those counts as a discovery problem. If the guard fails, nothing is removed, the run still ends `idle`, and `sync.error` holds `removal_skipped`.
- An `idle` run can carry two more codes in `sync.error`, when there is no `removal_skipped` to report: `no_documents` (the discovery found nothing, for example a sitemap that only lists another host, or Git `paths` that match no file; the message includes the first discovery problem, if any) and `partial_discovery` (documents were found, but discovery reported a problem, such as an unreadable child sitemap, so some may be missing).
- Limits: 20 sources per project; 200 documents per source (`SOURCE_MAX_DOCUMENTS`; larger `max_pages` or `max_files` are clamped to it); the project's document quota (500) applies to new documents only.
- A transient failure (5xx, 429, dropped connection) retries the run up to three times, with the same `run_id`, then ends `failed` with code `transient`.

### Query (one chat turn)
1. Auth → rate limit → load the thread's last N turns.
2. If there is history, condense it into a standalone question (the same LLM, 5 s timeout, falls back to the raw question).
3. In parallel: embed the query → Pinecone dense top 40, and mongot `$search` BM25 top 40 filtered to the project.
4. Fuse with reciprocal rank fusion (k = 60). Fetch chunk texts from Mongo. **Drop chunks whose `version != active_version` or whose document is `deleting`**; this makes re-ingest and delete invisible to readers.
5. Cross-encoder rerank → top 5 (`CONTEXT_CHUNKS`). Optionally add neighbouring chunks (decided by eval).
6. Prompt: chunks wrapped as `<document index="n">`, marked as untrusted data, with an instruction to cite `[n]` inline or answer with the refusal sentinel.
7. Stream over SSE (`POST /api/threads/{id}/messages`, D25). Events, in order:
   - `retrieval`: `thread_id`, `user_message_id`, `message_id`, `query` (the standalone question), `passages[]` (`n`, `chunk_id`, `document_id`, `label`, `url`, `page`, `heading_path`, `text`). `passages` is empty when no document is ready; the answer is then a fixed sentence, and no answer is generated by the LLM (a follow-up is still condensed).
   - `token`, one per piece of text, as the model wrote it (markers not yet validated).
   - `citations`: `content` (the final answer, invalid `[n]` markers removed; it replaces the streamed text) and `citations[]` (`n`, `chunk_id`, `document_id`, `label`, `url`, `page`, `heading_path`; markers mapped to chunks, unknown markers dropped).
   - `done`: `message_id`, `grounded`, `refused`.
   - or `error` in place of `citations` and `done` (or of `done` alone, after `citations`, when the finished answer could not be stored): `code` (`retrieval_timeout`, `llm_timeout`, `llm_error` or `internal`), `message`, `message_id`. Text streamed before the failure is kept. If retrieval itself fails (`retrieval_timeout`, `internal`), `error` is the only event: no `retrieval` comes first. `message_id` is null if no answer could be stored. Any unexpected failure after retrieval ends the stream with `internal`.
8. Persistence: the user's message is saved before retrieval, so a failed turn keeps its question. The assistant message and its `query_trace` are saved after `citations` and before `done`, or at once on an error (no trace when retrieval failed). If the client disconnects, generation stops and the message is saved with status `incomplete` and the text so far. The LLM call is bounded by `LLM_TIMEOUT_S` for the whole generation. Later turns' history leaves out failed and incomplete answers together with the question each one answered. A project or account deletion does not wait for a running reply: after storing the question and after storing the answer, the API checks that the thread still exists and its project is not `deleting`, and otherwise deletes that thread's messages and traces and ends the stream with `error`.

### MCP tool call (phase 7)
1. `POST /mcp` with `Authorization: Bearer dik_…` (stateless, plain JSON, no sessions). Our token layer runs first: hash lookup by prefix (not revoked, not expired), constant-time compare, then, for an organization token, `MembershipDirectory.is_member` (D32). Any credential failure is the same 401; Clerk unreachable is a 503; over 60 calls a minute is a 429. The SDK then checks the `Host` header against `MCP_ALLOWED_HOSTS` (421) and refuses any `Origin` (403). The two SDK checks run after the token check.
2. The identity reaches the tools as `Principal(user_id, org_id, "member")` on the request scope. A token holder is never an admin, and no tool calls the admin check because none writes.
3. `list_projects` lists the token's workspace; `search_project(project_id, query, top_k)` runs the same `retrieve()` as chat (same embedder guard, hybrid fusion, rerank); `get_document(project_id, document_id, cursor)` returns the active version's chunks in order, at most about 20,000 characters per call, with `next_cursor`. Project and document lookups use the REST routes' loaders, so missing, foreign and being-deleted things give the same error.
4. Each call is one `mcp.tool` span and one `mcp.calls` count by tool and outcome (D34); `last_used_at` is updated at most once a minute.

### Deletion and reconciliation
- Delete document: set `status = deleting` (it disappears from answers immediately) → the worker deletes vectors by the chunk IDs in Mongo, falling back to Pinecone `list(prefix="{document_id}:")` → delete chunks → delete the document.
- Delete project: the same per document, then `delete_namespace`.
- Hourly reconciler (Celery beat):
  - documents stuck in a working state for more than 30 min → retried or marked `failed`
  - `deleting` documents → deletion resumed
  - namespaces of projects that no longer exist → dropped
  - source syncs `running` for more than 30 min, or `queued` for more than `INGEST_QUEUED_STUCK_HOURS` (6; a backlog is not a stuck run) → `failed` with code `stuck`, so the schedule retries them
  - documents whose source no longer exists → marked `deleting`, and their deletion is queued

## 6. Retrieval pipeline decisions made by eval (phase 4)

Results and the keep rule are in `eval/README.md` (phase 4 results); the reasoning is in D22 and D24.

| Knob | Candidates | Chosen |
|---|---|---|
| Chunking | Markdown-aware sections; code fences kept whole; 128 / 192 / 256 tokens (MiniLM's limit; 384 / 512 for the larger embedders); 0 or 12 % overlap; heading path prepended to the embedded text | Markdown-aware, 256 tokens, no overlap, heading path stored (and shown to the model) but not embedded |
| Embedder | `all-MiniLM-L6-v2` (v1 baseline), `bge-small-en-v1.5`, `snowflake-arctic-embed-s` (`nomic-embed-text-v1.5` excluded, D21) | MiniLM; bge-small was a near miss (R@5 +0.013, MRR +0.069) |
| Lexical | none vs mongot BM25 (standard analyzer vs one tuned for code identifiers) | Hybrid with the identifier analyzer, RRF k = 60, 40 candidates per side |
| Reranker | none, `cross-encoder/ms-marco-MiniLM-L-6-v2`, `bge-reranker-base` (latency budget §11) | MiniLM cross-encoder over 20 candidates (+70 ms); bge-reranker-base costs 7× for a lower MRR |
| Context | 4 / 5 / 6 / 8 chunks, with and without neighbouring chunks | 5 chunks, no neighbours (no measurable difference in context recall) |
| Condensation | LLM rewrite (two prompts) vs last turn + question vs none | v1's LLM rewrite over the last 4 messages |
| Generator | llama3.1:8b and qwen2.5:7b in Ollama vs Gemma 4 on the Gemini API | see `eval/README.md` (generator comparison) |

## 7. Internal interfaces

All in `backend/app/ports.py`; implementations in `backend/app/adapters/`; fakes in `backend/tests/fakes/`. A cached `Services` container (`backend/app/container.py`) builds the adapters from settings (the directory included); it is the one seam tests replace. Ports are synchronous, except `LLMProvider` and `LexicalIndex`: the Celery worker is sync, and the API calls sync ports through `asyncio.to_thread`. Adapters turn rate limits, 5xx responses and dropped connections into `TransientError`, which Celery retries. `Reranker` arrived with phase 4; `Embedder` also exposes `max_tokens` and `count_tokens` so chunk budgets are measured with the model's own tokenizer.

| Protocol | Methods | Real implementations | Test fake |
|---|---|---|---|
| `VectorIndex` | `upsert(ns, items)`, `query(ns, vector, top_k, filter)`, `delete_ids(ns, ids)`, `delete_namespace(ns)`, `list_ids(ns, prefix)` | `PineconeIndex` | `InMemoryVectorIndex` (numpy cosine) |
| `LexicalIndex` | `search(project_id, query, top_k)` | `MongoSearchIndex` (`$search`) | `InMemoryBM25` |
| `Embedder` | `id`, `dim`, `max_tokens`, `count_tokens(text)`, `embed_documents(texts)`, `embed_query(text)` | `HuggingFaceEmbedder` (LangChain `HuggingFaceEmbeddings`) | `HashEmbedder` (deterministic) |
| `Reranker` | `rerank(query, texts) -> scores` | `CrossEncoderReranker` | identity |
| `LLMProvider` | `stream(messages, max_tokens, temperature, usage)`, `complete(messages, max_tokens, temperature)`. `stream` sets `usage["in"]` and `usage["out"]` when the provider reports token counts, and leaves the dict empty otherwise | `OpenAICompatibleProvider` (LangChain `ChatOpenAI`: Ollama, vLLM, LM Studio, OpenAI), `GeminiProvider` (LangChain `ChatGoogleGenerativeAI`) | `ScriptedLLM` |
| `Fetcher` | `fetch(url, max_bytes=None) -> FetchResult`; `max_bytes` replaces the instance's byte cap for one call. Per hop it resolves the host once, checks every address is public, and connects to one of them (D35) | `HttpFetcher` (+ optional `BrowserFetcher`, Playwright) | dict-backed |
| `HostThrottle` | `wait(host, interval_s)`: all workers together make at most one page fetch per interval to a host (redirect hops within a fetch are not paced). Raises `TransientError` after waiting 120 s | `RedisHostThrottle` (one Redis key per host, set with `NX` and a millisecond expiry) | `RecordingThrottle` (never waits) |
| `Extractor` | `extract(raw, content_type, uri) -> ExtractedDoc(markdown, title, pages)` | HTML: `trafilatura`; PDF: `docling` (D16); Markdown: passthrough | — |
| `MembershipDirectory` *(phase 7)* | `is_member(user_id, org_id) -> bool`; raises `DirectoryUnavailable` when Clerk cannot be asked. `aclose()` closes its HTTP client at shutdown | `ClerkDirectory`: `GET /v1/organizations/{org}/memberships?user_id=…&limit=1` with `CLERK_SECRET_KEY`, 5 s timeout, yes and no answers cached 60 s per user and organization, failures never cached, a stale yes never reused (D32) | `FakeDirectory` |

Models run in-process (api: embedder + reranker; worker: embedder). If memory or latency measurements show a problem, they move to a dedicated inference service; the interfaces don't change.

## 8. Privacy model

| Data | Private profile (default) | Hosted profile (`HOSTED_MODE=true`, the public site) |
|---|---|---|
| Raw documents and chunk text | MongoDB, self-hosted | MongoDB on the demo server (bundled in `docker-compose.prod.yml`; MongoDB Atlas only on the Hugging Face fallback): **visitors' own documents**, plus the HTTPX docs the sample button adds |
| Document URLs and titles | MongoDB only | same |
| Embeddings and query vectors | Pinecone | Pinecone |
| Questions + retrieved chunks | Local LLM | Gemini API (free tier: `gemma-4-26b-a4b-it`, with `gemini-3.5-flash-lite` as the backup, D38) |
| Page fetches | Directly from the worker | same |
| Identity (email) | Clerk | Clerk (a development instance) |
| Organization membership (user and organization IDs) | Clerk, asked only for organization access tokens | same |
| Document text read through MCP | The connected tool and its model, **outside** our control | same |
| Traces and metrics | Nothing leaves unless `OTEL_ENABLED=true`, then only counts, durations and opaque IDs go to the collector you run | same |

**The hosted profile is the same code with one setting on** (D36). Signed-in visitors use the whole app, so the demo server holds whatever they add, not only public sample docs. Where a source is added or a file uploaded, the app says so: "On this hosted demo, your documents are stored on the demo server and passages are sent to Google's Gemini to write answers. Run DocIntelli yourself to keep them private." The frontend learns the mode from the API (`hosted_mode` on `GET /api/workspace`), so one frontend build serves both profiles. Google's terms for the unpaid Gemini API let it use what it receives to improve its products, which is one more reason the notice points to running DocIntelli yourself. Daily question caps and per-person project and document limits keep one visitor from using up the free quotas for everyone (`docs/security.md`).

**Residual risks we state openly:** embeddings are partially invertible (research such as vec2text recovers text from some embedding models), so Pinecone holds *derived* data, not nothing. Clerk sees user emails.

**MCP qualifies "plaintext stays home".** The principle holds for what our infrastructure sends to third parties: Pinecone, Clerk, the telemetry collector and the LLM we choose. It does not hold for an MCP client the user connects: `search_project` and `get_document` return passages and whole documents to that tool, and its model sees them. The token screen says so ("Anything a connected tool reads is sent to that tool and the model it uses"). The tools are read-only, tokens expire and are revocable, and a client can read only the workspace its token was created in, but once text is in a tool, we cannot take it back.

For an air-gapped deployment, swap `PineconeIndex` for a self-hosted `VectorIndex`; that is a one-adapter change.

## 9. Security model
Summary here; full threat model in `docs/security.md` (phase 1, task 9).
- Clerk JWT checks: RS256 only, issuer, `azp`, expiry; JWKS rotation handled.
- Every project-scoped route goes through one workspace dependency (404 for missing, foreign and other-workspace projects alike); in an organization, admin-only actions return 403 to members.
- SSRF guard at the API and again before every fetch and redirect.
- Upload size caps and content checks: `%PDF-` magic for PDFs, strict UTF-8 for Markdown, reStructuredText and text; files never stored under user-supplied names.
- Per-user rate limits and quotas.
- Retrieved text and LLM output treated as untrusted: delimited in prompts, markdown sanitized in the UI.
- Security headers, generic 500s, no database ports exposed, config validated at startup in production.
- Hashed, expiring, revocable, read-only access tokens for MCP, accepted by `/mcp` only; organization tokens re-checked against Clerk's membership (60 s cache, fail closed).
- The MCP endpoint has its own token layer, host and Origin checks and a rate limit; its tools cannot write.
- An audit log of admin actions; hand-written telemetry with an attribute allow-list (D34).
- The fetcher connects to the address that passed the SSRF check (D35).

## 10. Testing strategy

| Layer | Tooling | Runs |
|---|---|---|
| Unit | pytest with fakes from §7 | every push |
| Integration | real MongoDB and Redis via testcontainers; `InMemoryVectorIndex` for Pinecone | every push (CI runners have Docker) |
| Pinecone contract | `pytest -m pinecone` against a dedicated test index in a separate Pinecone project (Pinecone Local reached end of life in Oct 2026) | manually + nightly in CI with a secret |
| Eval | black-box over HTTP (`/search`, chat); see `eval/README.md` (phase 2) | retrieval subset in CI as a regression gate; full run manually, results committed |
| Frontend | Vitest + Testing Library; one Playwright smoke test (sign in → create project → ingest → ask → citation opens) | every push / pre-release |

## 11. Non-functional targets

| Metric | Target |
|---|---|
| Retrieval stage (embed + dense ∥ lexical + fetch + rerank), p95 | < 500 ms |
| Time to first token, p95 | < 2.5 s (Gemini Flash); < 6 s (local 8B model on an M-series Mac, Ollama native) |
| 100-page text PDF ingested | < 2 min on the CPU worker |
| Retrieval recall@6 (evidence in final context) | ≥ 0.85 |
| Faithfulness (claims supported by cited chunks) | ≥ 0.90 |
| Correct refusal on unanswerable questions | ≥ 0.80 |
| Monthly cost of the public demo | Nothing: an Always Free VM (or the Hugging Face fallback), Vercel, and the free tiers of Pinecone, Gemini and Clerk (`docs/deploy.md`) |

Quality targets are goals; phase 2 records the v1 baseline and phase 4 reports what we actually reach.

## 12. Decision log

| # | Decision | Alternatives considered | Why | Revisit if |
|---|---|---|---|---|
| D1 | MongoDB stays the system of record | Postgres + pgvector | Flexible schema fits heterogeneous sources; self-hostable; mongot gives BM25 full-text in Community 8.2+; keeps this project's stack distinct from the author's Postgres project | Need for multi-document transactions grows |
| D2 | Pinecone for dense retrieval, **vectors + opaque IDs only** | Pinecone with text in metadata (v1); MongoDB Vector Search | Serverless, no ANN memory pressure on the system of record, namespace-per-tenant isolation; storing no text keeps principle 1 | Air-gapped requirement → self-hosted `VectorIndex` |
| D3 | Hybrid = Pinecone dense + MongoDB `$search` BM25, fused with RRF in the app | Pinecone Documents API full-text (text must live in Pinecone); Pinecone sparse-dense (hashed bag-of-words leaves the infra; score weighting needs tuning); legacy Mongo `$text` (weaker scoring) | Text stays home; RRF needs no score normalization; BM25 handles exact identifiers that dense models miss | Eval shows hybrid adds < 2 points recall |
| D4 | Deterministic chunk IDs `{doc}:{version}:{ordinal}` + version swap | Random UUIDs; delete-then-insert | Idempotent retries, zero-downtime re-ingest, prefix listing for cleanup | — |
| D5 | Two LLM adapters: OpenAI-compatible + Gemini, both on LangChain chat models | One adapter per vendor; raw vendor SDKs | Ollama, vLLM, LM Studio and OpenAI all speak the OpenAI API; `google-generativeai` is deprecated | — |
| D6 | Keep LangChain behind the ports (splitters, embeddings, chat models); drop `langchain-pinecone` (user decision, 2026-11-22; originally "remove LangChain") | Remove LangChain entirely; keep the LangChain Pinecone store | A familiar, widely used toolkit with solid splitters and chat clients; behind our own interfaces it stays swappable and testable with fakes. `PineconeVectorStore` always stores chunk text in metadata, which breaks principle 1, so the vector adapter uses the Pinecone SDK directly | A LangChain upgrade breaks an adapter, or its abstractions block a phase 4 change (e.g. streaming citations) |
| D7 | Models in-process | Separate inference service (e.g. TEI) | Simplest; TEI CPU images are awkward on arm64 | Memory or p95 targets missed |
| D8 | Inline `[n]` citations, validated after streaming | JSON structured output (v1) | Streams naturally; invalid markers are dropped; the `grounded` flag replaces the v1 "not found" string check | — |
| D9 | Chat over SSE via `fetch` streaming (POST + Authorization header) | WebSockets; `EventSource` | One-way stream is enough; `EventSource` can't send auth headers | — |
| D10 | Ingestion progress by polling (React Query, while any document isn't terminal) | SSE/WebSocket push | Simple; at most a few seconds of staleness is fine | — |
| D11 | PyMongo native async (`AsyncMongoClient`) | Motor | Motor is deprecated in favor of PyMongo's async API | — |
| D12 | Real Mongo/Redis in tests via testcontainers; Pinecone faked + opt-in contract tests | mongomock/fakeredis; Pinecone Local | Mocks drift from real behavior (and mongomock can't run `$search`); Pinecone Local is end-of-life | — |
| D13 | Eval is black-box over HTTP, labels are **evidence quotes** (not chunk IDs), and one corpus is fictional | Chunk-ID labels (v1); public docs only | Labels survive chunking changes; the fictional corpus can't be answered from the LLM's training data, so it truly tests retrieval | — |
| D14 | Organizations through Clerk Organizations (phase 7) | Own org/role tables | Clerk puts the active organization and role in the session token (the v2 `o` claim: `o.id`, `o.rol`); less code to secure. Built as D31 | — |
| D15 | CPU-only torch wheels in Docker and CI | Default PyPI torch | Default Linux torch pulls GBs of CUDA libraries | GPU deployment |
| D17 | Pinecone index name `{PINECONE_INDEX_PREFIX}-{embedder_slug}`, created by the adapter on first upsert | One fixed index name per environment; manual index creation | A prefix keeps dev, eval and demo apart; creating on demand means switching embedders needs no manual step | Index limits on the Pinecone plan |
| D18 | Re-ingesting a source (same URL, or the same upload filename) is a new **version** of the same document: unique `(project_id, uri)`, uploads keyed `upload:{filename}` | A new document per ingest (v1) | No duplicates; the version swap (D4) gives zero-downtime re-ingest; v1's delete-by-filename collisions disappear | Users need two different files with the same name in one project |
| D19 | `mongodb/mongodb-atlas-local` (mongod + mongot) in docker-compose and in `-m mongot` tests; the main test suite stays on plain `mongo:8.2` | Community mongod + a separate mongot container | One image, native arm64, healthy in seconds (spike report §2) | The image's licence or availability changes |
| D20 | Worker limits: 2 processes by default (`WORKER_CONCURRENCY`), recycled every 10 tasks; a run that kills the worker is counted (`in_flight`/`crashes` on the document) and fails as `worker_crashed` after `INGEST_MAX_ATTEMPTS`; per-task limit `INGEST_TIME_LIMIT_S` (900 s, 3600 s in the eval stack) must be shorter than `INGEST_STUCK_MINUTES`; Pinecone upserts go 20 vectors per request with 3 in-place attempts | One process per CPU; Celery's unbounded redelivery under `acks_late`; fixed 900 s limit; 100-vector requests | Found by the phase 3 stack run: a 194-page PDF ran 10 processes out of memory and was redelivered forever; 0.8 MB requests outlived the read timeout on a slow uplink, and each timeout re-parsed the PDF | Throughput on a large host is capped until `WORKER_CONCURRENCY` is raised |
| D21 | `nomic-embed-text-v1.5` is not an embedder candidate | Allowing `trust_remote_code` for it | The model needs code from its Hugging Face repository executed at load time: a supply-chain risk this project refuses (`security.md`) | nomic ships a model class in `transformers` itself |
| D22 | Retrieval options are screened in an offline lab (`eval/lab/`, the app's own chunker, adapters, fusion and reranker, in memory) under a keep rule fixed beforehand (+0.02 on the target metric, no corpus losing 0.05 recall@5, bounded cost), then confirmed by one black-box stack run | Re-ingesting every variant through Pinecone; trusting lab numbers alone | A re-ingest over this link costs hours; the lab was calibrated on the phase 3 stack run (R@5 0.907 vs 0.920) and the final stack run matched its final row exactly. The keep rule stops one-question differences from deciding anything | The lab and a stack run disagree by more than 0.03 |
| D23 | Inline citations (D8) were built before the generator comparison, so generators are compared on the final prompt and output format | Roadmap order (generators first) | Following the citation format is part of what a generator is good or bad at | — |
| D24 | Phase 4 defaults: structured 256-token chunks (no overlap, headings stored but not embedded), `all-MiniLM-L6-v2`, hybrid retrieval (dense + BM25 with the identifier analyzer, RRF k=60, 40 candidates each) in compose, cross-encoder `ms-marco-MiniLM-L-6-v2` over 20 candidates, 5 chunks of context, the LLM rewrite for follow-up questions, inline `[n]` citations with a `grounded` flag | bge-small (near miss), bge-reranker-base, overlap, embedded headings, neighbours | Each is the measured result of one step (`eval/README.md`, phase 4 results) | A larger or held-out question set changes a step's verdict |
| D16 | Project license **MIT**; PDF extraction with **docling** (MIT) | AGPL-3.0 + `pymupdf4llm`/PyMuPDF (AGPL) | MIT is the norm for portfolio and open-source tools and lets companies adopt it freely; every dependency must be MIT/BSD/Apache-compatible. PyMuPDF (AGPL, used by v1) is removed in phase 3 | docling misses the 100-page target in §11 → fall back to `pypdfium2` (Apache/BSD) + our own heading heuristics |
| D25 | Chat is thread-scoped: `POST /api/threads/{id}/messages` streams `retrieval → token* → citations → done` or `error` with FastAPI's built-in `EventSourceResponse` (D9); `retrieval` carries the passages' text, `citations` carries the final validated text; the message and its trace are saved even if the client leaves (`incomplete`). The v1 project-level chat routes are removed and old messages migrated into an "Earlier chat" thread; the eval harness consumes the stream | Keep `/api/chat` beside threads; a non-streaming JSON route for the harness; `sse-starlette` | One code path for the UI and the eval, which now measures time to first token; built-in SSE adds no dependency and sends keep-alives; passage text in the stream serves citation chips and the harness without a second request | A proxy buffers SSE, or a client needs resumable streams |
| D26 | Git repositories are ingested from the host's HTTPS tar.gz archive (GitHub, GitLab; public repositories only), downloaded through the SSRF-guarded fetcher and read in memory: regular text files only, no links, traversal names skipped, size and member caps | `git clone` with a git binary (shallow, no submodules, hooks off) | No code from the repository can run (no hooks, filters, LFS smudge, submodules); the SSRF guard and the byte cap apply as for any fetch; no new binary in the image | Private repositories are needed (token storage, phase 7+), or another host matters |
| D27 | Sitemap crawls stay on the root's host and port, obey robots.txt (404 = allow, 5xx = fail the run), cap pages per source, and fetch at most one page per crawl delay per host across all workers (a Redis slot; delay = robots `Crawl-delay` clamped to 1–10 s). A re-sync removes pages that left the sitemap unless discovery failed, found nothing, or would remove more than half (as built: any 4xx except 429 = allow; 429, 5xx and dropped connections are retried three times, then the run fails with `transient`; other robots fetch errors fail it with `robots_unavailable`) | Celery countdowns for pacing; following links instead of sitemaps; always removing vanished pages | Polite by construction even with retries and two workers; a broken sitemap cannot wipe a project | Sites without sitemaps matter |
| D28 | `content_hash` is the hash of the extracted text (title + normalised Markdown); a raw-bytes hash is kept as a cheap first check | Raw-bytes hash only (phase 3); HTTP `ETag`/`If-Modified-Since` | Most HTML pages change bytes on every request (nonces, timestamps) without changing their text, so a raw hash would re-index them on every re-sync | Conditional requests become worth the extra state |
| D29 | Feedback reaches the eval set only through a human: `make feedback-export` writes thumbs-down answers as draft items (deliberately invalid until edited) to a gitignored folder on the operator's machine; nothing is added to `eval/datasets/` automatically | Auto-appending to the dataset; an API endpoint returning drafts | Production questions and answers can quote private documents and must never reach a public repo; an eval item needs evidence quotes only a human can choose (D13) | — |
| D30 | API contract for generated clients: resource paths, `operation_id` = handler name, a response model on every route, `id` not `_id`, one `ErrorResponse` shape, 400 for semantic rejections and 422 only for request validation, and a committed `backend/openapi.json` kept current by a test | Generating the schema from a running server; FastAPI's default operation IDs | Stable, readable generated names; phase 6 builds against a reviewed file; schema drift fails CI | — |
| D31 | Workspaces and roles: a project belongs to the creator's personal workspace (no `org_id`) or to a Clerk organization (`org_id`); the active workspace comes from the session token and a request sees only that workspace; in an organization, admins manage and members read, search, chat and keep their own conversations; a member's attempt at an admin action is 403 `admins only`; the UI asks the server (`can_manage`, `GET /api/workspace`) instead of working out permissions. Existing projects stay personal (no migration), and a project cannot move between workspaces. `user.deleted` removes the user's personal projects, their conversations in organization projects and their tokens, and leaves what they added to an organization; `organization.deleted` removes the organization's projects, tokens and audit entries | Own member tables with our own invitations; per-document access control; custom roles | Clerk's free plan gives Admin and Member roles and the invitation UI, so there is nothing of ours to secure or keep in sync; per-document access would change retrieval and Pinecone metadata for little a reviewer can check | Roles beyond admin and member are needed (needs a paid Clerk plan or our own tables), or a project must move between workspaces |
| D32 | Organization membership for access tokens is asked from Clerk's Backend API on use and cached 60 s per user and organization, failing closed (503) when Clerk cannot be asked; browser sessions need no check because the signed token carries the role. Needs `CLERK_SECRET_KEY`; without it, personal tokens still work and organization tokens cannot be created. The port is `MembershipDirectory` (§7) | Mirror memberships from webhooks; tokens for personal projects only | A removal takes effect within about a minute with nothing to keep in sync; webhooks cannot reach localhost and a missed one would leave access open. The cost is a dependency on Clerk being up for organization tokens, and an organization-scoped call per use (cached) | Call volume makes the Clerk rate limit a problem (a shared cache in Redis), or Clerk offers membership events we can trust |
| D33 | MCP is guarded by our own token layer (`dik_` bearer tokens, hashed, expiring, revocable, read-only, bound to a workspace), not by the SDK's OAuth support; the server runs inside the api, stateless, at `/mcp`; host and Origin checks stay on | OAuth 2.1 with dynamic client registration; a separate MCP service; session-based transport | The SDK's OAuth would publish discovery metadata we cannot honour and needs an authorization server; clients that matter here (Claude Code, Cursor) accept a custom `Authorization` header; one process means no new service to deploy. claude.ai web connectors (which need OAuth) are not supported | A target client needs OAuth, or MCP traffic needs to scale apart from the api |
| D34 | Telemetry is written by hand with the OpenTelemetry SDK and the OTLP/HTTP exporter, off by default: fixed span and metric names, a 12-key attribute allow-list with shape checks, no exception text, no inbound trace context, private (non-global) providers, and a compose profile with Jaeger and Prometheus on 127.0.0.1 | Auto-instrumentation (FastAPI, httpx, pymongo); a vendor agent | Auto-instrumentation records URLs (those of fetched pages), query text and exception messages, which would break "plaintext stays home" (D2) on the telemetry path; hand-written spans make the leak test meaningful (a mutation check showed it fails if a path, message or exception is recorded) | A collector run by someone else needs more attributes, each added to the allow-list on purpose |
| D35 | The fetcher connects to an address the SSRF check validated, per hop, keeping the original host for `Host`, TLS server name and certificate check; if one address fails it tries the next; no connection reuse across hosts; it ignores proxy and CA environment variables | A custom DNS resolver inside the HTTP client; allow-listing hosts; a forward proxy that enforces the policy | Closes the window between "is this host public?" and "connect to it" with one small change in the transport, without losing certificate verification of the real name; reading proxy settings would let a proxy bypass the pin | A deployment needs a proxy or private CA: add explicit settings for those rather than reading the environment |
| D36 | The hosted site runs the whole app with `HOSTED_MODE=true`: signed-in visitors create projects and add their own sources, within daily question caps (`HOSTED_QUESTIONS_PER_USER_PER_DAY` 30 and `HOSTED_QUESTIONS_PER_DAY` 500, per UTC day, 429 with `Retry-After`), `HOSTED_MAX_PROJECTS_PER_USER` (3) and `HOSTED_MAX_DOCUMENTS_PER_USER` (200) per person, and a notice where documents are added that they are stored on the demo server and sent to Gemini. An empty Projects page offers "Try it with sample docs": one click creates a project in the visitor's own workspace with the HTTPX docs (Git source, pinned to the eval corpus commit, `docs` folder) and opens its sources. Everything hosted-only is off by default; the private, self-run setup is unchanged | A shared read-only demo project (first picked, dropped once the live site became the full app); no sample at all (the empty state only explains how to add a source); copying a pre-ingested project into each new workspace; a shared Clerk organization; a public demo without sign-in | The button reaches a first answer in about a minute with no new permission model and no shared object strangers use, so visitors cannot affect each other; a shared project needed per-project permissions and more code and tests; many recruiters would not know what to paste into an empty state; copying re-ingests for every sign-up anyway; a shared organization lets users see each other; visitors who don't sign in get the landing's recorded answer. The caps are sized for Gemma 4's free quota (14.4K requests a day, 30 a minute; a follow-up can cost two LLM calls). Cost: a short wait and about 20 pages of vectors per visitor who clicks the button, and limits that are per person rather than per organization (`docs/security.md`) | Real usage exceeds the caps, or a paid LLM is available |
| D37 | Until an Oracle VM exists, the backend runs on a free Hugging Face Space (Gradio SDK, ZeroGPU placeholder) with Atlas M0 for MongoDB. One launcher process (`space/app.py`) supervises Redis, the Celery worker, Celery beat and uvicorn, and exits if any child dies so the Space restarts. Gradio's pins of `mcp` and pydantic conflict with the backend's, so at start-up the launcher installs the backend's pins into a temporary folder that only the backend processes import from | A Docker Space (needs a paid PRO plan); a paid host; running without Redis or beat; patching Gradio's requirements; dropping the `mcp` extra from Gradio | It is the only free host that runs the whole app. Atlas M0 supports the search index, so retrieval stays hybrid. The override folder keeps one lock for Gradio and one set of pins for the backend, with no fork of either | An Oracle (or other Docker) host is available, or Hugging Face stops accepting the placeholder |
| D38 | An optional backup model (`LLM_FALLBACK_MODEL`, same provider) answers when the main one is busy, unreachable, finishes empty or has not started within `LLM_FIRST_TOKEN_TIMEOUT_S` (15 s); no switch once text has been sent, and a bad key or request is not retried. The answer's trace names the backup when it was used. Gemma 4 on the free Gemini API often answers 503 or hangs; retrying the same model does not help while it is overloaded. Cost: some live answers come from a model the eval has not measured. |

## 13. Open questions (spikes at the start of the phase that needs them)
- **Resolved in phase 3** (`docs/spikes/2026-11-22-phase-3.md`): docling meets the §11 target (194-page RFC in about 60 s on CPU, tables on), so no D16 fallback; `mongodb-atlas-local` runs on arm64 under testcontainers and a `project_id` filter field works; `pinecone` 10.3 (`list(prefix=…)` pages of 100, freshness about 6 s after upsert).
- **Resolved in phase 8b:** Atlas M0 accepts the `chunks_text_v2` index with its custom `identifier` analyzer, and hybrid retrieval (RRF) runs on it, so the Hugging Face Space needs no dense-only fallback. M0 allows 3 search indexes per cluster.
- **Resolved in phase 4:** splitting `snake_case` / `camelCase` / dotted names next to the whole token (a `wordDelimiterGraph` custom analyzer, index `chunks_text_v2`) raised MRR by 0.020 at equal recall@5 in hybrid retrieval, and mongot accepts it.
- **Resolved in phase 7** (`docs/spikes/2026-12-01-phase-7.md`): the `mcp` 2.x SDK mounts at `/mcp` only through plain routes (a Starlette mount redirects `POST /mcp`), stateless with JSON replies, and takes the caller's identity from the request scope; Clerk's `organizations/{org}/memberships?user_id=…` answers membership in one small call. The `user_id` filter of that call was confirmed against real Clerk on 2026-12-02; the signed `user.deleted` and `organization.deleted` events are still only fixtures.
