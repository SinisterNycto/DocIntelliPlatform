# Phase 3: Data Layer and Privacy Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace v1's Jina/PyMuPDF/`langchain-pinecone` data path with ports and adapters (LangChain stays behind the ports for splitting, embeddings and chat models), so that document text lives only in MongoDB, Pinecone holds vectors and opaque IDs only, ingestion is a resumable state machine, deletes self-heal, and the LLM is local (Ollama) by default. Retrieval quality must not regress against the v1 baseline.

**Architecture:** `backend/app/ports.py` defines the protocols (`VectorIndex`, `LexicalIndex`, `Embedder`, `LLMProvider`, `Fetcher`) and their value types; `backend/app/adapters/` holds the real implementations; `backend/tests/fakes/` holds in-memory fakes. A cached `Services` container wires adapters from settings and is the single seam tests replace. The worker (sync PyMongo) runs `fetch → extract → chunk → write chunks → embed → upsert → commit` with conditional updates on `(document_id, version)`, and deletion goes through a `deleting` status plus an hourly reconciler. The API's query path embeds, queries Pinecone, then loads chunk text from Mongo and drops anything not in the document's `active_version`.

**Tech Stack:** Python 3.13, FastAPI, PyMongo async + sync, Celery 5 + beat, `pinecone` SDK (direct), LangChain (`langchain-text-splitters`, `langchain-huggingface`, `langchain-openai` for OpenAI-compatible servers and Ollama, `langchain-google-genai`), `httpx`, `trafilatura`, `docling`, testcontainers, `mongodb/mongodb-atlas-local` (mongot).

**Spec:** `docs/roadmap.md` (phase 3), `docs/architecture.md` (§4 data model, §5 flows, §7 interfaces, §8 privacy, §13 open questions, D2, D4–D7, D11, D12, D15, D16)

## Decisions for this phase
- **Where:** this worktree's branch `claude/phase-3-446a87`, reset to `revamp` at `8f027fe`. At the end of the phase, `revamp` is fast-forwarded to it with the user's OK (same as phase 2).
- **LangChain stays, behind the ports (user decision, 2026-11-22; reverses the original D6).** The text splitter, the Hugging Face embeddings and the chat-model clients are LangChain inside our adapters, so the rest of the app only sees the ports and tests use fakes. `langchain-pinecone` goes: `PineconeVectorStore` always writes chunk text into Pinecone metadata, which breaks the privacy guarantee, so the vector store adapter uses the Pinecone SDK directly. Jina and PyMuPDF are removed as planned.
- **No-regression comparison keeps v1's knobs:** MiniLM (`sentence-transformers/all-MiniLM-L6-v2`), 1000-character chunks with 200 overlap (PDFs chunked per page), chat top 5, condensation with a 5 s timeout, the v1 system prompt and refusal sentence, and v1's double-question history bug (CLAUDE.md, kept for phase 4). Only the plumbing changes. Phase 4 changes the knobs, one measured step at a time.
- **Answers are plain text.** v1's JSON structured output is dropped (its `sources` field was already ignored); D8's inline citations are phase 4 step 8.
- **The eval rerun answers and judges with Gemma 4 through the Gemini API** (`LLM_PROVIDER=gemini`), the same models as the v1 baseline, so differences come from the data layer. Ollama is the default for local use and gets a smoke test, not an eval run.
- **Ports are sync except `LLMProvider` and `LexicalIndex`** (async). The worker is sync; the API calls sync ports through `asyncio.to_thread`. `Reranker` and the `InMemoryBM25` fake wait for phase 4, where something first uses them.
- **Index naming:** `{PINECONE_INDEX_PREFIX}-{embedder.slug}`, e.g. `docintelli-dev-minilm-l6`, `docintelli-eval-minilm-l6`. The adapter creates a missing index (serverless, cosine, `PINECONE_CLOUD`/`PINECONE_REGION`, default `aws`/`us-east-1`, the free-tier region) on first upsert.
- **Re-ingest = same document, new version.** `documents` is unique on `(project_id, uri)`. URL docs use the URL as `uri`; uploads use `upload:{sanitized filename}`. Ingesting the same URL or re-uploading the same filename bumps `version` instead of creating a duplicate (this also fixes the phase 1 duplicate-filename delete bug).
- **v1 data is not migrated.** v2 documents need re-ingesting; the local dev database and the old `docintelli-eval` index (which still holds v1 chunk text) are left alone until the user decides.

## Global Constraints
- `VENV=/Users/swastiknegi/DocIntelliPlatform/.claude/worktrees/phase-3-446a87/backend/.venv` (created in Task 1; the main checkout's venv stays untouched). Backend tests: `cd backend && $VENV/bin/pytest -q`. Eval tests: `cd eval && $VENV/bin/pytest -q`.
- Commit messages are all lowercase, conventional, and never mention Claude (no trailer, no "generated with"). Commit at least once per task. Never push.
- Both suites pass and `ruff check` + `ruff format --check` stay clean for `backend/` and `eval/` after every task.
- Unit and integration tests make no network calls. Real Pinecone, Gemini and Ollama are reached only by opt-in markers (`-m pinecone`, `-m llm`), by Task 1's spikes, and by Tasks 13–14.
- Never print or commit `backend/.env`.
- Every new dependency must be MIT/BSD/Apache-compatible (no GPL/AGPL). Task 12 adds a CI gate.
- **Pinecone records carry no text, titles or URLs.** Metadata keys are exactly `document_id`, `version`, `ordinal`.
- Status strings are exactly: `queued`, `fetching`, `parsing`, `embedding`, `indexing`, `ready`, `failed`, `deleting`.
- Chunk IDs are exactly `f"{document_id}:{version}:{ordinal}"` (ordinal from 0).
- The search response (`results[{rank, chunk_id, text, score, source{label,url,page}}]`), the chat reply (`content`, `sources`, `contexts`) and v1's error strings (`"I'm sorry, …"`, `"An error occurred while communicating with the AI model."`) keep their shapes: the eval harness depends on them. Source labels stay v1's: the URL for URL docs, `filename` or `filename (page N)` for uploads.
- The eval API listens on host port 8001. Port 8000 is often taken on this machine.

## Review Focus
1. **Re-ingest while an older version is still running** (same URL submitted twice, or a duplicate Celery delivery under `acks_late`): only the newest version becomes `active_version`; the superseded run stops at its next stage check and purges its own chunks and vectors; a reader never sees chunks from two versions → `test_superseded_run_aborts_and_purges` in Task 8.
2. **Delete during ingestion:** a document marked `deleting` while its task is mid-embed must not be resurrected by the commit, and once the delete task runs nothing of it is left in Mongo or the vector index → `test_delete_during_ingestion_wins` in Task 8 and `test_delete_document_removes_everything` in Task 11.
3. **Redirect to a private address** (public URL `302 → http://169.254.169.254/`) is refused before the second request, and redirect chains stop after 5 hops → `test_redirect_to_private_address_refused`, `test_redirect_limit` in Task 5.
4. **A source with no extractable text** (JS-only HTML page, image-only PDF) ends `failed` with `error.code == "empty_document"`, never `ready` with 0 chunks → `test_empty_document_fails` in Task 8.
5. **A transient Pinecone failure (429/5xx) mid-upsert** is retried by Celery and finishes with exactly one copy of every vector (deterministic IDs); after the last retry the document is `failed`, not stuck in `indexing` → `test_transient_index_error_retries_then_fails` in Task 8.

---

### Task 1: Workspace and spikes

Answers the three open questions in `architecture.md` §13 before any code depends on them. No production code; the output is a spike report the later tasks follow.

**Files:**
- Create: `docs/spikes/2026-11-22-phase-3.md`, `backend/.venv` (gitignored)
- Modify: `Makefile` (`VENV ?= $(CURDIR)/backend/.venv` instead of the hardcoded main-checkout path)
- Scratch scripts go in the session scratchpad, not the repo.

**Interfaces:**
- Produces: the spike report, with one section per spike ending in a **Decision** line that Tasks 3, 6, 12 and 13 follow (docling pipeline options and how its models are provisioned in tests, CI and Docker; the atlas-local image tag and how testcontainers waits for mongot; the `pinecone` version pin and the exact calls for list-by-prefix, namespace listing and namespace deletion).

- [ ] **Step 1: Create the venv** `python3.13 -m venv backend/.venv && backend/.venv/bin/pip install -r backend/requirements-dev.txt`, then run both suites → PASS (baseline: 117 backend + 243 eval tests).
- [ ] **Step 2: docling spike.** Install the latest `docling` into the venv. Copy `eval/.cache/rfc9110.pdf` from `.claude/worktrees/nifty-hamilton-14ea94/eval/.cache/` into this worktree's `eval/.cache/`. Convert it and one handbook PDF with OCR off (`PdfPipelineOptions(do_ocr=False)`), with and without table structure. Record: pages, wall time, peak RSS, s/page, the size and location of the model files, and whether per-page Markdown (`export_to_markdown(page_no=n)`) keeps headings and code blocks. Check that 20 of the RFC evidence quotes from `eval/datasets/questions.jsonl` still match the extracted text via `harness.textmatch.evidence_in`. Run `pip-licenses` over docling's dependency tree. **Gate:** if a 100-page projection exceeds 2 min or any dependency is GPL/AGPL, record the D16 fallback (`pypdfium2` text per page) as the decision and tell the user before Task 6.
- [ ] **Step 3: mongot spike.** Start `mongodb/mongodb-atlas-local` (latest 8.x tag) with testcontainers on this arm64 Mac. Measure the time until healthy. Create a search index on a `chunks` collection with `mappings: {dynamic: false, fields: {text: {type: "string"}, project_id: {type: "token"}}}`, insert 3 docs across 2 projects, and time until `$search` with `compound: {must: [{text: {query, path: "text"}}], filter: [{equals: {path: "project_id", value}}]}` returns hits (poll, don't sleep). Record which volumes the image needs for data and mongot index persistence. **Gate:** if it fails, stop and ask the user (D3 depends on it).
- [ ] **Step 4: Pinecone spike.** Check the latest `pinecone` release on PyPI and install it. Against the existing `docintelli-eval` index (384 dims), in a throwaway namespace `spike-<uuid>`: upsert 250 records with IDs `doc:1:<n>` in batches of 100, time until `describe_index_stats` shows them, `list(prefix="doc:1:", namespace=…)` (paging behaviour), query a missing namespace (expect empty, no error), `delete(ids=…)`, list namespaces, delete the namespace, and delete a namespace that doesn't exist. Record the exception class and status attribute for 404/429/5xx. Delete the namespace at the end.
- [ ] **Step 5: Write the report** with measured numbers and the decisions, and commit: `docs: phase 3 spikes (docling, mongot, pinecone sdk)` (include the Makefile fix).

### Task 2: Ports, fakes and the service container

**Files:**
- Create: `backend/app/ports.py`, `backend/app/container.py`, `backend/tests/fakes/__init__.py`, `backend/tests/fakes/vectors.py`, `backend/tests/fakes/embedder.py`, `backend/tests/fakes/llm.py`, `backend/tests/fakes/fetcher.py`, `backend/tests/contract/__init__.py`, `backend/tests/contract/test_vector_index.py`
- Modify: `backend/tests/conftest.py`, `backend/pytest.ini` (register markers `pinecone`, `llm`, `mongot`, `docling`; `addopts = -m "not pinecone and not llm"`)

**Interfaces:**
- Produces, in `app/ports.py` (frozen dataclasses + `typing.Protocol`):
  - `TransientError(Exception)`: retry-worthy failure from any adapter.
  - `VectorRecord(id: str, values: list[float], metadata: dict[str, str | int])`, `VectorMatch(id: str, score: float, metadata: dict)`.
  - `VectorIndex`: `upsert(namespace: str, records: Sequence[VectorRecord]) -> None`, `query(namespace, vector: list[float], top_k: int, filter: dict | None = None) -> list[VectorMatch]` (best first; missing namespace → `[]`), `delete_ids(namespace, ids: Sequence[str]) -> None`, `delete_namespace(namespace) -> None` (missing → no error), `list_ids(namespace, prefix: str) -> list[str]`, `list_namespaces() -> list[str]`.
  - `Embedder`: attributes `id: str`, `slug: str`, `dim: int`; `embed_documents(texts: list[str]) -> list[list[float]]`, `embed_query(text: str) -> list[float]`.
  - `ChatMessage(role: Literal["system","user","assistant"], content: str)`; `LLMProvider`: attribute `model: str`; `async complete(messages: list[ChatMessage], max_tokens: int = 2048, temperature: float = 0.2) -> str`; `stream(messages, max_tokens=2048, temperature=0.2) -> AsyncIterator[str]`.
  - `FetchResult(url: str, content: bytes, content_type: str)` (final URL; MIME type lowercased without parameters); `FetchError(code: str, message: str)` (non-retryable); `Fetcher`: `fetch(url: str) -> FetchResult`.
  - `LexicalMatch(chunk_id: str, score: float)`; `LexicalIndex`: `async search(project_id: str, query: str, top_k: int) -> list[LexicalMatch]`.
- Produces, in `app/container.py`: `@dataclass Services(embedder, vectors, llm, fetcher)` and `get_services() -> Services` (`functools.cache`; builds the real adapters from settings; Tasks 3–5 fill in the builders). API routes take it via `Depends(get_services)`; worker code calls `get_services()`.
- Produces, in `tests/fakes/`: `InMemoryVectorIndex` (numpy cosine; `fail_next_upserts: int` raises `TransientError` that many times), `HashEmbedder(dim=16)` (deterministic: token hashes into a normalized vector, so texts sharing words score higher), `ScriptedLLM(replies: list[str] | Callable[[list[ChatMessage]], str], delay_s: float = 0)` recording `calls`, `DictFetcher(pages: dict[str, FetchResult | Exception])`.
- Produces, in `conftest.py`: fixture `services` (fakes) that monkeypatches `app.container.get_services` and sets `app.dependency_overrides[get_services]`; the `app` fixture uses it, replacing the old `vectors` MagicMock.

- [ ] **Step 1: Write the vector index contract tests** in `tests/contract/test_vector_index.py`, parametrized over an `index` fixture whose params are `"memory"` (always) and `"pinecone"` (marked `pinecone`; built in Task 3, skipped with a reason until then). Each test uses a fresh `uuid` namespace and cleans up:
  - `test_upsert_then_query_ranks_by_cosine`: three records; querying with record B's vector returns B first with score ≈ 1.0 (poll up to 30 s for freshness on Pinecone).
  - `test_upsert_same_id_overwrites`: upserting id `d:1:0` twice leaves one record with the second vector.
  - `test_query_missing_namespace_is_empty`.
  - `test_list_ids_by_prefix`: ids `a:1:0..2`, `a:2:0`, `b:1:0`; `list_ids(ns, "a:1:")` == `["a:1:0","a:1:1","a:1:2"]` (sorted).
  - `test_delete_ids` and `test_delete_namespace_twice_is_fine`.
  - `test_namespaces_are_isolated`.
- [ ] **Step 2: Write fake tests** in `tests/test_fakes.py`: `HashEmbedder` is deterministic, unit-length, and `"retry transport"` scores closer to `"transport retries config"` than to `"vacation policy"`; `ScriptedLLM` returns replies in order and records messages; `InMemoryVectorIndex.fail_next_upserts=1` raises `TransientError` once and then succeeds.
- [ ] **Step 3: Run** `$VENV/bin/pytest tests/contract tests/test_fakes.py -q` → FAIL (imports).
- [ ] **Step 4: Implement** `ports.py`, the fakes and `container.py` (builders may raise `NotImplementedError` until Tasks 3–5), and switch `conftest.py` to the `services` fixture. Existing tests that used the `vectors` MagicMock keep passing by keeping `pinecone_store` untouched for now.
- [ ] **Step 5: Run** the whole backend suite → PASS.
- [ ] **Step 6: Commit** `feat(core): ports, in-memory fakes and a service container`

### Task 3: Embedder and Pinecone adapters

**Files:**
- Create: `backend/app/adapters/__init__.py`, `backend/app/adapters/embedder.py`, `backend/app/adapters/pinecone_index.py`
- Modify: `backend/app/core/config.py`, `backend/app/container.py`, `backend/requirements.txt` (`pinecone` pinned per the spike), `backend/.env.example`, `backend/tests/contract/test_vector_index.py` (real `pinecone` param)
- Test: `backend/tests/test_adapters_embedder.py`, `backend/tests/test_adapters_pinecone.py`

**Interfaces:**
- Consumes: `VectorIndex`, `Embedder`, `VectorRecord`, `TransientError` (Task 2).
- Produces:
  - Settings: `EMBEDDER_MODEL: str = "sentence-transformers/all-MiniLM-L6-v2"`, `PINECONE_INDEX_PREFIX: str = "docintelli-dev"`, `PINECONE_CLOUD: str = "aws"`, `PINECONE_REGION: str = "us-east-1"`. `PINECONE_INDEX_NAME` is removed.
  - `EMBEDDERS: dict[str, tuple[str, int]] = {"sentence-transformers/all-MiniLM-L6-v2": ("minilm-l6", 384)}` in `adapters/embedder.py`; an unknown model raises `ValueError` at startup.
  - `HuggingFaceEmbedder(model_name: str)`: wraps `langchain_huggingface.HuggingFaceEmbeddings(model_name=..., encode_kwargs={"normalize_embeddings": True, "batch_size": 32})`, created lazily on first embed.
  - `PineconeIndex(api_key: str, index_name: str, dim: int, cloud: str, region: str, client=None)`: `client` injectable for tests. `upsert` sends batches of 100 and creates the index on first use if it is missing. Metadata keys must be a subset of `ALLOWED_METADATA = frozenset({"document_id", "version", "ordinal"})`, otherwise `ValueError` before any network call. Pinecone 429/5xx and connection errors become `TransientError`. `query` on a missing index returns `[]`.
  - `index_name_for(prefix: str, embedder: Embedder) -> str` returns `f"{prefix}-{embedder.slug}"`.

- [ ] **Step 1: Write failing tests:**
  - `test_index_name_for`: `("docintelli-eval", minilm)` → `"docintelli-eval-minilm-l6"`.
  - `test_unknown_embedder_rejected`.
  - `test_upsert_rejects_text_metadata` (privacy guard): a record with metadata `{"document_id": "d", "text": "secret"}` raises `ValueError` and the fake client records no call.
  - `test_upsert_batches_of_100`: 250 records → fake client sees batch sizes `[100, 100, 50]`.
  - `test_creates_missing_index_once`: fake client without the index → one `create_index(name, dimension=384, metric="cosine", spec=ServerlessSpec(cloud, region))`, then upserts; a second upsert doesn't create it again.
  - `test_rate_limit_becomes_transient`: the fake client raises the spike's 429 exception → `TransientError`; a 400 propagates unchanged.
  - `test_embedder_shapes`: 3 texts → 3 vectors of length 384, unit norm (skipped with a reason when MiniLM isn't in the local Hugging Face cache, since tests run offline).
- [ ] **Step 2: Run** them → FAIL.
- [ ] **Step 3: Implement** both adapters, the settings and `container` builders, and the `pinecone` contract-test param. It reads the index name from `PINECONE_TEST_INDEX` and skips with a reason when that or `PINECONE_API_KEY` is unset; tests only ever touch throwaway `uuid` namespaces.
- [ ] **Step 4: Run** the backend suite → PASS. Run `$VENV/bin/pytest -m pinecone tests/contract -q` once with `PINECONE_API_KEY` from `backend/.env` and `PINECONE_TEST_INDEX=docintelli-eval` (no new index) → PASS.
- [ ] **Step 5: Commit** `feat(vectors): pinecone adapter that stores vectors and ids only` (embedder may be its own commit).

### Task 4: LLM providers

**Files:**
- Create: `backend/app/adapters/llm.py`
- Modify: `backend/app/core/config.py`, `backend/app/container.py`, `backend/requirements.txt` (add `langchain-openai`; `langchain-core` and `langchain-google-genai` stay), `backend/.env.example`
- Test: `backend/tests/test_adapters_llm.py`, `backend/tests/contract/test_llm.py` (marked `llm`)

**Interfaces:**
- Consumes: `LLMProvider`, `ChatMessage`, `TransientError`.
- Produces:
  - Settings: `LLM_PROVIDER: Literal["openai_compatible", "gemini"] = "openai_compatible"`, `LLM_BASE_URL: str = "http://localhost:11434/v1"`, `LLM_API_KEY: str = ""` (sent as `"unused"` when empty; Ollama ignores it), `LLM_MODEL` default becomes the Ollama model chosen with the user at plan review, `LLM_TIMEOUT_S: float = 60`. `GEMINI_API_KEY` stays. `LLM_PROVIDER=gemini` without `GEMINI_API_KEY` is a startup error.
  - Both providers convert `ChatMessage`s to LangChain `SystemMessage` / `HumanMessage` / `AIMessage`; `complete` calls `ainvoke` and returns `.content`, `stream` calls `astream` and yields each chunk's text. Provider rate-limit, 5xx and connection errors become `TransientError`.
  - `OpenAICompatibleProvider(base_url, api_key, model, timeout_s, http_async_client: httpx.AsyncClient | None = None)` wrapping `langchain_openai.ChatOpenAI(base_url=..., api_key=..., model=..., timeout=timeout_s, max_retries=0, http_async_client=...)`.
  - `GeminiProvider(api_key, model, timeout_s, chat_model: BaseChatModel | None = None)` wrapping `langchain_google_genai.ChatGoogleGenerativeAI`; `chat_model` is injectable for tests. If the contract test shows the Gemma model rejects system messages, merge the system text into the first human message instead (and say so in a comment).
  - `build_llm(settings) -> LLMProvider`.

- [ ] **Step 1: Write failing tests** (OpenAI-compatible via an `httpx.MockTransport` passed as `http_async_client`; Gemini via an injected fake chat model that records what it receives):
  - `test_openai_complete_sends_messages`: request JSON has `model`, the three messages in order, `max_tokens`, `temperature`; returns the reply's content.
  - `test_openai_stream_yields_deltas`: an SSE body of three `data:` chunks + `[DONE]` yields `["Hel", "lo", "!"]`.
  - `test_openai_503_is_transient`.
  - `test_gemini_maps_roles`: system, user, assistant messages reach the chat model as `SystemMessage`, `HumanMessage`, `AIMessage`, in order.
  - `test_build_llm_requires_gemini_key`.
  - Contract (`-m llm`): `test_real_provider_answers` asks the configured provider "Reply with the single word: pong" and expects `"pong"` in the lowercased reply.
- [ ] **Step 2: Run** → FAIL. **Step 3: Implement.** **Step 4: Run** the suite → PASS; run `-m llm` once with `LLM_PROVIDER=gemini LLM_MODEL=gemma-4-26b-a4b-it` → PASS.
- [ ] **Step 5: Commit** `feat(llm): openai-compatible and gemini providers`

### Task 5: Local fetcher

**Files:**
- Create: `backend/app/adapters/fetcher.py`
- Modify: `backend/app/core/config.py` (`FETCH_MAX_MB: int = 10`, `FETCH_TIMEOUT_S: float = 20`), `backend/app/container.py`
- Test: `backend/tests/test_fetcher.py`

**Interfaces:**
- Consumes: `assert_public_http_url`, `UnsafeURLError` (`app/core/net.py`), `FetchResult`, `FetchError`, `TransientError`.
- Produces: `HttpFetcher(max_bytes: int, timeout_s: float, transport: httpx.BaseTransport | None = None, check_url=assert_public_http_url)`. `follow_redirects=False`, at most 5 redirects followed by hand, and `check_url` runs before **every** request. Responses are streamed and stop once `max_bytes` is exceeded (`FetchError("too_large")`). User-Agent `DocIntelliBot/2.0`. Status 429/5xx and `httpx.TransportError` → `TransientError`; other 4xx → `FetchError("http_<status>")`; `UnsafeURLError` propagates.

- [ ] **Step 1: Write failing tests** (`httpx.MockTransport`; `check_url` replaced by a fake that refuses hosts in a set):
  - `test_fetch_returns_content_and_type`: `text/html; charset=utf-8` → `content_type == "text/html"`.
  - `test_redirect_to_private_address_refused`: `302 Location: http://169.254.169.254/` → `UnsafeURLError`, and the transport saw exactly one request.
  - `test_redirect_followed_and_rechecked`: two hops; `check_url` called 3 times; `result.url` is the final URL.
  - `test_redirect_limit`: a loop of redirects → `FetchError` with code `too_many_redirects` after 6 requests.
  - `test_too_large_stops_reading` (body of `max_bytes + 1`).
  - `test_503_is_transient`, `test_404_is_fetch_error`.
- [ ] **Step 2: Run** → FAIL. **Step 3: Implement.** **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat(ingest): local fetcher that re-checks every redirect`

### Task 6: Extraction and chunking

**Files:**
- Create: `backend/app/ingest/__init__.py`, `backend/app/ingest/extract.py`, `backend/app/ingest/chunking.py`
- Modify: `backend/requirements.txt` (`trafilatura`, `docling` or the spike's fallback), `.github/workflows/ci.yml` (provision docling models as the spike decided, cached)
- Test: `backend/tests/test_extract.py`, `backend/tests/test_chunking.py`

**Interfaces:**
- Produces:
  - `ExtractedPage(number: int | None, markdown: str)`, `ExtractedDoc(title: str | None, pages: list[ExtractedPage])` with property `markdown` (pages joined by `"\n\n"`).
  - `UnsupportedContent(Exception)`.
  - `extract(raw: bytes, content_type: str, uri: str) -> ExtractedDoc`, dispatching on: PDF (`application/pdf` or `%PDF-` magic) → docling, one `ExtractedPage` per page with `number` from 1; Markdown/plain text (`text/markdown`, `text/plain`, `text/x-rst`, or a URI path ending in `.md`, `.mdx`, `.rst`, `.txt`) → decoded UTF-8 (BOM stripped, invalid bytes replaced), one page with `number=None`, title from the first `# ` heading; HTML (`text/html`, `application/xhtml+xml`) → `trafilatura.extract(output_format="markdown", include_tables=True, include_links=False)`, title from `trafilatura.extract_metadata`; anything else → `UnsupportedContent`. Raw GitHub `.md` files come back as `text/plain` and must take the Markdown path.
  - `split_text(text: str, size: int = 1000, overlap: int = 200) -> list[str]`: `langchain_text_splitters.RecursiveCharacterTextSplitter(chunk_size=size, chunk_overlap=overlap)`, exactly v1's chunker.
  - `ChunkDraft(ordinal: int, text: str, page: int | None)`; `make_chunks(doc: ExtractedDoc) -> list[ChunkDraft]`: splits each page separately (keeps page attribution like v1), drops whitespace-only pieces, numbers ordinals 0..n-1 across the document.

- [ ] **Step 1: Write failing tests:**
  - `test_html_extracts_main_text`: an article page with nav/footer boilerplate → the article paragraph is in `markdown`, the footer text isn't; title from `<title>`.
  - `test_raw_markdown_passthrough`: `b"\xef\xbb\xbf# Clients\n\nUse a Client."` with `text/plain` and a `.md` URI → title `"Clients"`, markdown unchanged minus the BOM.
  - `test_pdf_pages` (marked `docling`): a 2-page PDF built with `reportlab` in the test → two pages numbered 1 and 2 containing their text.
  - `test_unsupported_type`: `image/png` → `UnsupportedContent`.
  - `test_split_respects_size_and_overlap`: every chunk ≤ 1000 chars; consecutive chunks of a long single paragraph share a 1–200 char overlap; joined text covers every word of the input in order.
  - `test_split_prefers_paragraph_breaks`: two 600-char paragraphs → two chunks, each one paragraph.
  - `test_make_chunks_keeps_pages`: a two-page doc → chunk pages `[1, ..., 2, ...]`, ordinals contiguous from 0.
- [ ] **Step 2: Run** → FAIL. **Step 3: Implement** (docling converter built once per process and cached). **Step 4: Run** → PASS, including `-m docling`.
- [ ] **Step 5: Commit** `feat(ingest): markdown extraction (trafilatura, docling) and v1-equivalent chunking`

### Task 7: Documents, chunks and state transitions

**Files:**
- Create: `backend/app/ingest/state.py`
- Modify: `backend/app/core/models.py`, `backend/app/core/database.py`, `backend/app/core/config.py` (`INGEST_MAX_ATTEMPTS: int = 3`, `INGEST_STUCK_MINUTES: int = 30`)
- Test: `backend/tests/test_state.py`, `backend/tests/test_database.py`

**Interfaces:**
- Produces:
  - Document fields (Mongo): `project_id`, `kind: "url" | "upload"`, `uri`, `filename` (display name: the URL, or the sanitized upload name), `title`, `content_hash`, `version: int`, `active_version: int | None`, `status`, `progress {done, total}`, `error {code, message} | None`, `chunk_count`, `bytes`, `attempts`, `created_at`, `updated_at`, `status_changed_at`.
  - Chunk fields: `_id = f"{document_id}:{version}:{ordinal}"`, `project_id`, `document_id`, `version`, `ordinal`, `text`, `page`, `heading_path: []`, `token_count: None` (phase 4 fills both).
  - `DocumentOut` (response model): `id, project_id, filename, url, title, status, progress, error_message, chunk_count, created_at`, where `error_message = error.message`. `ProjectModel` gains `status: str = "active"` and `embedder_id: str | None = None`.
  - `init_db` adds: unique `(project_id, uri)`, `(project_id, status)`, `(status, status_changed_at)` on documents; `(document_id, version)` and `(project_id)` on chunks.
  - Async, for the API: `async upsert_document(db, project_id: str, kind: str, uri: str, filename: str) -> tuple[str, int, bool]` returns `(document_id, version, created)`. It is one `find_one_and_update(..., upsert=True, return_document=AFTER)` that `$inc`s `version`, sets `status="queued"`, `progress={0,0}`, `error=None`, `attempts=0`, and `$setOnInsert`s the rest. Refuses with `DocumentBusy` if the existing doc is `deleting`.
  - Sync, for the worker (all conditional on `{_id, version, status != "deleting"}`; return `False` when nothing matched, meaning superseded or deleting): `advance(db, document_id, version, status, total: int | None = None) -> bool`, `set_progress(db, document_id, version, done: int) -> bool`, `commit(db, document_id, version, chunk_count: int, content_hash: str) -> bool` (sets `active_version=version`, `status="ready"`), `mark_skipped(db, document_id, version) -> bool` (content unchanged: `status="ready"`, `active_version` kept), `fail(db, document_id, version, code: str, message: str) -> bool`. Each sets `updated_at`; status changes also set `status_changed_at`.

- [ ] **Step 1: Write failing tests** (real Mongo; a sync `pymongo.MongoClient(mongo_url)` fixture `sync_db` added to `conftest.py`):
  - `test_upsert_creates_then_bumps_version`: first call → `(id, 1, True)`; same uri → `(id, 2, False)`, status `queued`.
  - `test_upsert_refuses_deleting_document`.
  - `test_unique_uri_per_project`: same uri in two projects → two documents.
  - `test_advance_ignores_superseded_version`: after a bump to v2, `advance(..., 1, "parsing")` → `False` and the doc is unchanged.
  - `test_commit_refused_while_deleting`.
  - `test_commit_sets_active_version`.
  - `test_document_out_maps_error_message`.
  - `test_indexes_created` (extend `test_database.py`).
- [ ] **Step 2: Run** → FAIL. **Step 3: Implement.** **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat(data): versioned documents, chunks collection and guarded state transitions`

### Task 8: Ingestion pipeline and Celery tasks

**Files:**
- Create: `backend/app/ingest/pipeline.py`, `backend/app/ingest/deletion.py` (only `purge_version` here; Task 11 adds the rest)
- Modify: `backend/app/tasks/ingestion.py` (rewritten), `backend/app/tasks/celery_app.py`
- Test: `backend/tests/test_ingest_pipeline.py`, `backend/tests/test_celery_config.py`, `backend/tests/test_ingestion_tasks.py` (rewritten)

**Interfaces:**
- Consumes: `Services`, `state.*`, `extract`, `make_chunks`, `TransientError`, `FetchError`, `UnsafeURLError`, `UnsupportedContent`.
- Produces:
  - `IngestOutcome(status: Literal["ready", "skipped", "failed", "superseded"], previous_version: int | None)`.
  - `run_ingestion(db: Database, services: Services, document_id: str, version: int, upload_dir: str) -> IngestOutcome`. Stages: `fetching` (URL: `services.fetcher.fetch(uri)`; upload: read `{upload_dir}/{document_id}-v{version}.pdf`, refusing paths outside `upload_dir`) → `content_hash = sha256(raw)`; unchanged from the doc's stored hash with an `active_version` → `mark_skipped` → `parsing` (`extract`, `make_chunks`; zero chunks → `fail("empty_document")`) → write all chunks with `bulk_write` of `ReplaceOne(upsert=True)` → `embedding` (`total = len(chunks)`, embed in batches of 32, `set_progress` after each) → `indexing` (`VectorRecord(id=chunk_id, values, metadata={"document_id", "version", "ordinal"})`, upsert in batches of 100) → `commit`. If any guarded call returns `False`, the run calls `purge_version(db, vectors, project_id, document_id, version)` unless that version is active, and returns `superseded`. After a successful commit it returns `ready` with `previous_version` set to the `active_version` read at the start, and the Celery task enqueues purging of that version.
  - Error codes passed to `fail`: `unsafe_url`, `too_large`, `too_many_redirects`, `http_<status>`, `unsupported_type`, `empty_document`, `internal`. `TransientError` is re-raised for Celery to retry.
  - `purge_version(db, vectors, project_id, document_id, version) -> None`: deletes vector ids `list_ids(project_id, f"{document_id}:{version}:")` and the chunks of that version.
  - Celery (`app/tasks/ingestion.py`): `ingest_document(document_id: str, version: int)` with `bind=True, max_retries=INGEST_MAX_ATTEMPTS`. It catches `TransientError`: if `self.request.retries >= self.max_retries` it calls `fail(..., "transient", str(exc))`, otherwise `raise self.retry(exc=exc, countdown=min(300, 10 * 2 ** self.request.retries))`. Any other unexpected exception → `fail(..., "internal", ...)` and is logged with its traceback. It deletes the upload file once the outcome is terminal (not on retry). `purge_document_version(document_id: str, version: int)` is a task too and looks up `project_id` itself.
  - `celery_app` config: `task_acks_late=True`, `task_reject_on_worker_lost=True`, `worker_prefetch_multiplier=1`, `task_time_limit=900`, `task_soft_time_limit=840`, `task_routes` sending `app.tasks.ingestion.*` to queue `ingest` and `app.tasks.maintenance.*` to `maintenance`, `include` both modules (`maintenance` is created in Task 11; until then only `ingestion`).

- [ ] **Step 1: Write failing tests** (real sync Mongo, `DictFetcher`, `HashEmbedder`, `InMemoryVectorIndex`):
  - `test_url_ingestion_end_to_end`: a 3,000-char Markdown page → `ready`, `active_version == 1`, chunk docs `d:1:0..n` with text, and the vector index holds the same ids, each with metadata keys exactly `{"document_id", "version", "ordinal"}`.
  - `test_reingest_swaps_versions`: ingest v1, bump to v2 with changed content, run v2 → `active_version == 2`; after `purge_version(..., 1)` only `:2:` ids remain in Mongo and the index.
  - `test_unchanged_content_is_skipped`: v2 with identical bytes → `ready`, `active_version == 1`, no new chunks.
  - `test_superseded_run_aborts_and_purges` (Review Focus 1): the fake embedder bumps the document to v2 during v1's embedding → result `"superseded"`; no `:1:` chunks or vectors remain; the doc is untouched by the v1 run.
  - `test_delete_during_ingestion_wins` (Review Focus 2): the fake embedder sets `status="deleting"` mid-run → `"superseded"`, status still `deleting`, no chunks of the run remain.
  - `test_empty_document_fails` (Review Focus 4): HTML whose body is only `<script>` → `failed`, `error.code == "empty_document"`.
  - `test_unsafe_url_fails` and `test_upload_outside_dir_refused`.
  - `test_transient_index_error_retries_then_fails` (Review Focus 5): `fail_next_upserts=1` → `run_ingestion` raises `TransientError`; running again succeeds with each id present once. Then `ingest_document.apply(args=(id, 1), retries=INGEST_MAX_ATTEMPTS)` with `fail_next_upserts=1` again marks the doc `failed` with code `transient`, and the upload file (for an upload doc) is gone.
  - `test_celery_config`: the settings and routes above.
- [ ] **Step 2: Run** → FAIL. **Step 3: Implement**, deleting the old `process_website_task` / `process_pdf_task` and the PyMuPDF/Jina code. **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat(worker): resumable ingestion with deterministic ids and version swap`

### Task 9: Ingestion API

**Files:**
- Create: `backend/app/tasks/enqueue.py`
- Modify: `backend/app/api/documents.py`, `backend/app/api/projects.py` (store `embedder_id` on create), `backend/tests/conftest.py` (replace the `celery_tasks` fixture), `eval/harness/setup.py`
- Test: `backend/tests/test_uploads.py`, `backend/tests/test_documents_api.py`, `eval/tests/test_setup.py`

**Interfaces:**
- Consumes: `upsert_document`, `DocumentOut`, `DocumentBusy`, Celery tasks.
- Produces:
  - `app/tasks/enqueue.py`: `async enqueue_ingest(document_id: str, version: int)`, which runs `ingest_document.delay` in `asyncio.to_thread`, so the event loop never blocks on the broker (phase 1 carry-over). Task 11 adds the delete helpers here the same way. The `celery_tasks` fixture becomes an autouse recorder of these calls, as `(name, *args)` tuples.
  - `POST /api/documents/url` → `{"message", "document_id", "version"}`; a re-submitted URL bumps the version; a `deleting` document → 409 `"document is being deleted"`. The quota counts only new documents.
  - `POST /api/documents/upload` stores the file at `{UPLOAD_DIR}/{document_id}-v{version}.pdf` (same size and magic checks), keyed by `uri = f"upload:{display_name}"`.
  - `GET /api/documents/project/{id}` → `list[DocumentOut]`, newest first.
  - `eval/harness/setup.py`: `TERMINAL_OK = frozenset({"completed", "ready"})`, so the harness reads v1 and v2.

- [ ] **Step 1: Write failing tests:**
  - `test_ingest_url_enqueues_version`: → 200 with `version == 1`, and the recorder saw `("ingest", id, 1)`.
  - `test_resubmitting_url_bumps_version`: same URL → same `document_id`, `version == 2`, still one document.
  - `test_reupload_same_name_is_new_version`: file written as `{id}-v2.pdf`.
  - `test_quota_ignores_reingest`: at `MAX_DOCUMENTS_PER_PROJECT`, a new URL → 403, a known URL → 200.
  - `test_ingest_deleting_document_conflict`.
  - `test_list_documents_shape`: keys exactly `DocumentOut`'s fields, `error_message` from `error.message`.
  - Keep every existing upload safety test passing (size cap, magic bytes, path never from the user's name).
  - Eval: `test_setup_accepts_ready_status`.
- [ ] **Step 2: Run** → FAIL. **Step 3: Implement.** **Step 4: Run** both suites → PASS.
- [ ] **Step 5: Commit** `feat(api): versioned ingestion endpoints that enqueue off the event loop`

### Task 10: Query path over the ports

**Files:**
- Create: `backend/app/rag/retrieval.py`, `backend/app/rag/answer.py`
- Delete: `backend/app/rag/pipeline.py`, `backend/app/vectorstore/`
- Modify: `backend/app/api/projects.py` (search), `backend/app/api/chat.py`
- Test: `backend/tests/test_retrieval.py`, `backend/tests/test_answer.py` (replacing `test_rag.py`), `backend/tests/test_search.py`, `backend/tests/test_chat.py`

**Interfaces:**
- Consumes: `Services`, chunk and document fields (Task 7).
- Produces:
  - `Source` TypedDict `{label, url, page}` and `source_for(doc: dict, page: int | None) -> Source` (v1 labels; see Global Constraints).
  - `RetrievedChunk(chunk_id: str, document_id: str, text: str, score: float, source: Source)`.
  - `async retrieve(db, services, project_id: str, query: str, top_k: int) -> list[RetrievedChunk]`: embed and query (each in `asyncio.to_thread`, together under the 10 s `SEARCH_TIMEOUT_S`, raising `TimeoutError`), over-fetching `min(top_k * 2, 100)` matches. Then load chunks with `_id $in` and their documents, keep a chunk only if its document exists, isn't `deleting`, and `chunk.version == document.active_version`. Keep score order and return `top_k`.
  - `build_context(chunks: list[RetrievedChunk]) -> str`: v1's `<document index="n" source="…">` blocks with closing tags stripped from the text.
  - `async answer_question(db, services, project_id: str, question: str, chat_history: list[dict], top_k: int = 5) -> dict` returning `{"answer", "sources", "contexts"}`, the same contract and strings as v1: condensation via `llm.complete` under a 5 s timeout, falling back to the raw question; generation under `LLM_TIMEOUT_S`; the v1 timeout and error answers; `sources` are unique labels in retrieval order, empty when the answer contains `"not found"`; empty project → v1's "ingest some documents first" answer.
  - `/search` returns `results[{rank, chunk_id, text, score, source}]`.

- [ ] **Step 1: Write failing tests** (fakes + real Mongo; documents and chunks seeded directly):
  - `test_retrieve_returns_text_from_mongo`: vector metadata has no text; the hit's `text` equals the Mongo chunk's.
  - `test_retrieve_drops_inactive_versions`: chunks `d:1:*` and `d:2:*` both in the index with `active_version == 2` → only `:2:` ids.
  - `test_retrieve_drops_deleting_documents`.
  - `test_retrieve_overfetches_to_fill_top_k`: half the top matches are stale → still `top_k` results.
  - `test_source_labels_match_v1`: a URL doc → label and url = the URL; upload page 3 → `"manual.pdf (page 3)"`, url `None`.
  - Port the meaningful `test_rag.py` cases to `test_answer.py` with `ScriptedLLM`: no HTML in answers, structured sources, refusal → empty sources, closing `</document>` stripped, condensation timeout falls back to the raw question (`delay_s=6`), generation failure → the v1 error string, contexts returned.
  - `test_search.py` / `test_chat.py`: same assertions as today, against the `services` fixture instead of a monkeypatched pipeline.
- [ ] **Step 2: Run** → FAIL. **Step 3: Implement** and delete the old modules (`grep -rn "langchain_pinecone\|pinecone_store\|get_rag_pipeline\|with_structured_output" backend/app` → no output; LangChain imports appear only in `app/adapters/` and `app/ingest/chunking.py`). **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat(rag): query path over ports, chunk text served from mongo`

### Task 11: Deletion and the reconciler

**Files:**
- Create: `backend/app/tasks/maintenance.py`, `backend/app/ingest/reconcile.py`
- Modify: `backend/app/ingest/deletion.py`, `backend/app/services/projects.py`, `backend/app/api/documents.py`, `backend/app/api/projects.py`, `backend/app/api/deps.py`, `backend/app/api/webhooks.py`, `backend/app/tasks/celery_app.py` (include `maintenance`, beat schedule)
- Test: `backend/tests/test_deletion.py`, `backend/tests/test_reconcile.py`, `backend/tests/test_projects.py`, `backend/tests/test_webhooks.py`

**Interfaces:**
- Produces:
  - `deletion.delete_document_data(db, vectors, document_id: str) -> None`: vector ids from the doc's chunks, plus `list_ids(project_id, f"{document_id}:")` for any vector without a chunk row. Delete the vectors, then the chunks, then the document row. Safe to repeat.
  - `deletion.delete_project_data(db, vectors, project_id: str) -> None`: each document as above, then `vectors.delete_namespace(project_id)`, messages, and the project row.
  - `app/tasks/enqueue.py` gains `async enqueue_delete_document(document_id: str)` and `async enqueue_delete_project(project_id: str)`, recorded by the same fixture.
  - `services/projects.py`: `async request_project_deletion(db, project_id)` sets the project and all its documents to `deleting` and enqueues `delete_project`; `async request_user_deletion(db, user_id) -> int` does that for each of the user's projects.
  - API: `DELETE /api/documents/{id}` sets `deleting` and enqueues, returning `202 {"message": "document deletion started"}`; `DELETE /api/projects/{id}` → `202`. `load_owned_project` and the project list ignore projects with `status == "deleting"` (they 404 like missing ones).
  - Celery (`maintenance` queue): `delete_document(document_id)`, `delete_project(project_id)`, `reconcile()`; beat entry `"reconcile-hourly"` every 3600 s.
  - `reconcile(db, vectors, now: datetime, enqueue: Enqueuer) -> dict[str, int]`, where `Enqueuer` has `ingest(document_id, version)`, `delete_document(document_id)`, `delete_project(project_id)` (sync Celery calls in production, a recorder in tests). It re-enqueues documents stuck in a working state for more than `INGEST_STUCK_MINUTES` (incrementing `attempts`; at `INGEST_MAX_ATTEMPTS`, `fail("stuck")` instead), resumes deletion of `deleting` documents and projects, and drops vector namespaces with no matching project. Returns counts `{"retried", "failed", "deleting_documents", "deleting_projects", "orphan_namespaces"}`.

- [ ] **Step 1: Write failing tests:**
  - `test_delete_document_removes_everything` (Review Focus 2): after ingesting two versions with the old one not purged, deletion leaves no chunks, vectors or document row; running it again doesn't raise.
  - `test_delete_finds_vectors_without_chunk_rows`: a vector `d:3:0` with no chunk row is deleted via the prefix listing.
  - `test_delete_document_api_hides_immediately`: after the API call, `/search` no longer returns its chunks even though the task hasn't run (recorder only).
  - `test_delete_project_api_202_and_404_after`: then `GET /api/projects/{id}` → 404 and the recorder saw `("delete_project", id)`.
  - `test_reconcile_retries_stuck_and_fails_after_max`, `test_reconcile_resumes_deleting`, `test_reconcile_drops_orphan_namespaces` (a namespace for a nonexistent project id is deleted; a live project's namespace is kept), `test_reconcile_ignores_fresh_work` (a doc in `embedding` for 5 minutes is left alone).
  - Webhook `user.deleted` marks the user's projects `deleting` and enqueues one deletion per project.
- [ ] **Step 2: Run** → FAIL. **Step 3: Implement.** **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat(worker): deletion through a deleting state and an hourly reconciler`

### Task 12: Dependency cleanup and license gate

**Files:**
- Modify: `backend/requirements.txt`, `backend/requirements-dev.txt` (add `pip-licenses`), `backend/pytest.ini` (drop the `fitz` filter), `.github/workflows/ci.yml`
- Create: `backend/scripts/check_licenses.sh`

**Interfaces:**
- Produces: runtime requirements without `langchain-pinecone`, `PyMuPDF`, `requests` (the other LangChain packages stay); a script that runs `pip-licenses --from=mixed --partial-match --fail-on="GPL;Affero"` over the installed environment and fails on a GPL/AGPL package. If an LGPL package appears, stop and ask the user whether it's acceptable before allowing it explicitly. CI runs it after installing dependencies.

- [ ] **Step 1:** Remove the packages from `requirements.txt`, rebuild the venv from scratch (`rm -rf backend/.venv` and repeat Task 1 step 1), and run both suites → PASS. `grep -rniE "langchain_pinecone|fitz|pymupdf|jina|requests\." backend/app` → no output.
- [ ] **Step 2:** Add the script and the CI step; run it locally → exit 0. Run `pip-audit -r requirements.txt` → clean.
- [ ] **Step 3: Commit** `chore(deps): drop langchain-pinecone, pymupdf and requests; gate licenses in ci`

### Task 13: docker-compose, mongot and local LLM

**Files:**
- Modify: `docker-compose.yml`, `docker-compose.eval.yml`, `backend/Dockerfile`, `backend/app/core/database.py`, `backend/app/core/config.py` (`MONGOT_ENABLED: bool = False`), `backend/.env.example`, `README.md` (a short "Local LLM with Ollama" section), `Makefile` (remove `eval-index`: the adapter now creates the index), `eval/README.md` (one-time setup no longer needs `make eval-index`)
- Delete: `eval/tools/create_index.py` and any test of it
- Create: `backend/app/adapters/mongo_search.py`, `backend/tests/test_mongo_search.py` (marked `mongot`), fixture `atlas_url` in `conftest.py`

**Interfaces:**
- Produces:
  - `init_db` creates the search index `chunks_text` (`text: string`, `project_id: token`) when `MONGOT_ENABLED`, and skips it when the index already exists.
  - `MongoSearchIndex(db)` implementing `LexicalIndex.search` with the compound `$search` from the spike, projecting `{_id, score: {$meta: "searchScore"}}`. It is not wired into retrieval; phase 4 measures it.
  - Compose: `mongodb` uses the atlas-local tag from the spike with a healthcheck and the volumes the spike found; `backend` and `celery_worker` depend on it being healthy and get `MONGOT_ENABLED=true`, `LLM_BASE_URL=http://host.docker.internal:11434/v1`; the worker runs `celery -A app.tasks worker -Q ingest,maintenance`; a new `celery_beat` service runs `celery -A app.tasks beat`. The eval override sets `PINECONE_INDEX_PREFIX=docintelli-eval`, `LLM_PROVIDER=gemini`, `LLM_MODEL=${EVAL_LLM_MODEL:-gemma-4-26b-a4b-it}` on backend and worker.
  - Dockerfile: provisions docling models at build time as the spike decided, so the worker never downloads models at runtime.

- [ ] **Step 1: Write the failing mongot test** `test_search_filters_by_project` (marked `mongot`, uses `atlas_url`, polls up to 60 s for the index to become queryable): chunks in projects A and B containing "transport" → searching A returns only A's chunk ids, best first.
- [ ] **Step 2: Run** `$VENV/bin/pytest -m mongot -q` → FAIL. **Step 3: Implement** the adapter and `init_db` change. **Step 4: Run** → PASS. Add `-m mongot` to CI if the spike measured startup under 2 minutes; otherwise record in the spike report that it runs manually.
- [ ] **Step 5: Compose smoke test.** Check `docker ps` first: if the phase 2 stack or another `docintelli_*` container is running, ask the user before stopping it. `BACKEND_PORT=8001 docker compose up -d --build`, then through the API with the eval token: create a project, ingest one httpx doc URL and one handbook PDF, wait for `ready`, `/search` returns hits, delete one document and see its hits disappear, and check `docker compose logs celery_beat` shows the schedule. With Ollama installed natively and the chosen model pulled (the user does this; ask), one chat turn answers. Without Ollama, the chat returns v1's error string, which is the expected failure mode.
- [ ] **Step 6: Commit** `feat(infra): mongot-enabled mongodb, worker queues, beat and local llm defaults`

### Task 14: Eval rerun and privacy check

**Files:**
- Create: `eval/tools/privacy_check.py`, `eval/tests/test_privacy_check.py`, `eval/results/v2-phase3/`, `eval/results/v2-phase3-retrieval/`
- Modify: `Makefile` (`privacy-check` target), `eval/README.md`

**Interfaces:**
- Produces: `check_index(index, namespaces: list[str]) -> PrivacyReport(vectors: int, violations: list[str])`. It lists every id in each namespace, fetches metadata in batches of 100, and records a violation for any key outside `{document_id, version, ordinal}` or any string value longer than 64 chars. `python -m tools.privacy_check` reads the project ids from `.state.json`, checks `docintelli-eval-minilm-l6`, writes `results/v2-phase3/privacy.json` and exits non-zero on violations.

- [ ] **Step 1: Write failing tests** with a fake index: clean metadata → 0 violations; a record with `text` → one violation naming the id and key; a 200-char `document_id` → a violation.
- [ ] **Step 2: Run** → FAIL. **Step 3: Implement.** **Step 4: Run** → PASS. Commit `feat(eval): privacy check over pinecone metadata`.
- [ ] **Step 5: Run the eval** on the Task 13 stack with the eval override (`make eval-up`; the new compose project starts with an empty database, so setup ingests fresh into `docintelli-eval-minilm-l6`): `make eval-fetch eval-setup`, then `make eval-run LABEL=v2-phase3-retrieval ARGS="--retrieval-only" && make eval-report LABEL=v2-phase3-retrieval`, then the full `make eval-run eval-judge eval-report LABEL=v2-phase3`. Then `make privacy-check` → 0 violations.
- [ ] **Step 6: Compare with v1.** No regression means all of these hold:
  - overall R@5 ≥ 0.887 and MRR ≥ 0.712 (v1 minus 0.02);
  - no corpus loses more than 0.05 R@5;
  - correctness ≥ 0.777 and faithfulness ≥ 0.92 (v1 minus 0.05; generation is noisy);
  - refusal accuracy ≥ 0.93, false refusal rate ≤ 0.20.

  If one fails, use superpowers:systematic-debugging to find which corpus and stage moved (extraction is the likely cause: docling Markdown vs PyMuPDF text, raw Markdown vs Jina) and report to the user before changing anything. Put the comparison table in `eval/README.md`.
- [ ] **Step 7: Commit** `test(eval): phase 3 results and privacy check`

### Task 15: Docs and session notes

**Files:**
- Modify: `docs/architecture.md` (§7 sync/async note and the real signatures; §4 index naming and `uri` scheme; D-log entries for decisions the spikes made; resolve the §13 items), `docs/security.md` (Jina removed, local fetch with per-redirect SSRF checks and the byte cap, no text in Pinecone, `deleting` hides data at once, the reconciler), `docs/roadmap.md` (nothing unless scope moved), `CLAUDE.md`

- [ ] **Step 1:** Update the docs. Status row 3 → **complete** with: plan path, spike report path, the eval comparison numbers, the privacy check result, test counts, and the carry-overs that phase 3 resolved (duplicate-filename deletes, blocking `.delay()`, Pinecone contract tests now exist). **Next action:** ask the user to fast-forward `revamp` to this branch, offer to delete the `docintelli-eval` index (v1 text in metadata) and the phase 2 worktree, then phase 4 in a new chat.
- [ ] **Step 2:** `git log revamp..HEAD --format=%B | grep -i claude` → no output. Run both suites, ruff, the license script → all clean.
- [ ] **Step 3: Commit** `docs: mark phase 3 complete and record results`, then stop and ask the user before phase 4.
