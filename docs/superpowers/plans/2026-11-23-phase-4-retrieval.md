# Phase 4: Retrieval Quality, Measured — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Improve retrieval and answer quality one step at a time (chunking, embedder, hybrid search, reranker, context size, condensation, citations, generator), keep a step only if the eval improves, and publish an honest before/after table, including the steps that did not help.

**Architecture:** Screening happens in an **offline lab** (`eval/lab/`): it runs the app's own chunker, embedder adapters, fusion and reranker over the three eval corpora in memory (no Pinecone, no MongoDB, no LLM), so a configuration costs about a minute instead of a re-ingest over a slow uplink. The lab is first calibrated against the committed phase 3 stack run; if it cannot reproduce those numbers it is not trusted. The winners are then wired into the product (settings defaults, ports and adapters, `retrieve`, `answer_question`) and confirmed once by the black-box harness on the real stack (`v2-phase4`). Lab rows and stack rows are labelled separately in the final table.

**Tech Stack:** Python 3.13, FastAPI, PyMongo async, mongot (`$search`), Pinecone SDK, sentence-transformers (embedders and cross-encoders, via LangChain `HuggingFaceEmbeddings` for embedders), LangChain text splitters, pytest + testcontainers, the existing `eval/harness`.

**Spec:** `docs/roadmap.md` (Phase 4), `docs/architecture.md` §5 Query flow, §6 knobs, §7 ports, §11 targets, decisions D3, D6, D8, D13; phase 4 targets recorded in `CLAUDE.md` (multi-turn retrieval, the doubled-question history bug, refusal detection by substring, citation precision). Baselines: `eval/results/v1*/`, `eval/results/v2-phase3*/`.

## Global Constraints

- Work on branch `revamp` in the main checkout. Never commit to `main`. Never push.
- Commit at least once per task. Messages are all lowercase and conventional (`feat(rag): ...`, `test(eval): ...`, `docs: ...`). **No `Co-Authored-By` trailer and no "generated with" line** (CLAUDE.md overrides any default attribution). After the last task, `git log --format=%B | grep -i claude` prints nothing.
- Tests first. Backend: `cd backend && .venv/bin/pytest -q`. Eval: `cd eval && ../backend/.venv/bin/pytest -q`. Lint: `ruff check` and `ruff format --check` in both. Docker Desktop must be running for backend tests.
- Every new dependency is MIT/BSD/Apache. `backend/scripts/check_licenses.sh` and `pip-audit -r requirements.txt` stay clean. Prefer no new dependencies (sentence-transformers already ships `CrossEncoder`).
- LangChain stays behind ports (D6). `trust_remote_code` is never enabled for any model.
- Pinecone receives vectors and opaque IDs only; metadata stays `document_id`, `version`, `ordinal` (D2). Heading paths are embedded as text but never sent to Pinecone as metadata.
- Never print or commit `backend/.env`. Tests never call real Pinecone, Gemini or Hugging Face (fakes; `HF_HUB_OFFLINE=1` stays in `conftest.py`). The lab and the stack runs do use the real keys and the network.
- No paid services. The free Gemini key returns 503 under load: use `run --resume` and `make eval-judge` loops. Eval API on host port 8001 (8000 is often taken by another project).
- Never delete Pinecone indexes, eval projects or worktrees without asking the user. Phase 4 builds its eval projects **alongside** the phase 3 ones (state file and name suffix, Task 9).
- **Keep rule** (applies to Tasks 2–7, quoted in the final table): a step's change becomes the default only if its target metric improves by **at least 0.02** over the previous kept configuration on the lab's 75 answerable questions, no corpus loses more than **0.05** recall@5 (the phase 3 rule), and its added cost fits (rerank: at most +300 ms p95 per query on CPU; embedder swap: query embedding p95 at most 100 ms on CPU). Target metrics: recall@5 for Tasks 2–4 (MRR breaks ties), context recall for Task 6, multi-turn MRR for Task 7 (n = 15, so read it as a tendency; require +0.05 MRR and no recall@5 loss). A step that fails the rule is recorded as "not kept" with its numbers and the default stays. One question is worth 0.013 recall, so a smaller change is noise.
- Lab runs force CPU (`MODELS_DEVICE=cpu`, Task 2) so latency matches the Docker worker.
- The chosen configurations are selected on the same 90 questions they are reported on. The README says so (Task 11).

## Review Focus

Inputs and conditions the spec implies and no step above exercises. The test for each is in the owning task.

1. **A project indexed with another embedder** (every existing dev project after the default embedder changes): search and chat must say "re-ingest" (HTTP 409), not return no results or "no documents" (Task 3).
2. **Citation markers a model gets wrong:** `[0]`, `[9]` when 3 documents were given, repeated `[1][1]`, `arr[1]` inside code or glued to an identifier, a refusal wrapped in quotes or with a trailing period, an answer that cites nothing (Task 8).
3. **Chunker inputs:** a single table or code fence larger than the token budget, a document with no headings, a heading with no body, a very long heading path that would push the embedded text past the model's limit (Task 2).
4. **mongot unavailable or a query with nothing to match** (`???`, only stop punctuation, Lucene special characters): hybrid retrieval falls back to dense results and the request still succeeds (Task 4).
5. **Neighbour expansion near version swaps and document ends:** only chunks of the document's `active_version`, never across documents, never past the first or last chunk, never from a `deleting` document (Task 6).

## File Structure

| Path | Responsibility |
|---|---|
| `eval/lab/config.py` | `LabConfig`: one frozen model holding every knob a sweep varies |
| `eval/lab/corpus.py` | Corpus documents → `ExtractedDoc` through the app's own extractors, cached on disk |
| `eval/lab/embeddings.py` | On-disk (SQLite) embedding cache and the embedder factory |
| `eval/lab/bm25.py` | Lucene-style BM25 with the `standard` and `identifier` analyzers |
| `eval/lab/pipeline.py` | `LabIndex`: chunk → embed → dense / lexical / fuse / rerank / context, per corpus |
| `eval/lab/sweeps.py` | Named sweeps (lists of `LabConfig`), one per step |
| `eval/lab/__main__.py` | `python -m lab sweep <name>`, `python -m lab table` |
| `eval/results/lab/<step>.json` | Committed rows: config + harness-shaped summary per configuration |
| `backend/app/ingest/chunking.py` | Structure-aware, token-sized chunker (Task 2) |
| `backend/app/rag/fusion.py` | `rrf_fuse` (Task 4) |
| `backend/app/rag/condense.py` | Condensation strategies (Task 7) |
| `backend/app/rag/citations.py` | Marker parsing, validation, refusal check (Task 8) |
| `backend/app/adapters/reranker.py` | `CrossEncoderReranker` (Task 5) |

---

### Task 1: Lab foundation and calibration

**Files:**
- Create: `eval/lab/__init__.py`, `config.py`, `corpus.py`, `embeddings.py`, `legacy_chunking.py` (a copy of today's v1 chunker, so the lab keeps the baseline after the app moves on), `pipeline.py`, `sweeps.py`, `__main__.py`
- Create: `eval/tests/test_lab_corpus.py`, `test_lab_embeddings.py`, `test_lab_pipeline.py`, `test_lab_sweeps.py`
- Modify: `eval/pytest.ini` (`pythonpath = . ../backend`), `Makefile` (`lab` target), `eval/README.md` (one paragraph: the lab is a screening tool, stack runs are the committed truth), `.github/workflows/ci.yml` only if the eval tests need extra setup
- Create (output): `eval/results/lab/baseline.json`

**Interfaces:**
- Consumes: `harness.dataset.{Corpus, Item, load_items, load_manifest}`, `harness.report.summarize(records, items, manifest) -> dict`, `app.ingest.extract.extract`, `app.ingest.chunking.make_chunks` (the v1 chunker today; the lab copies it into `legacy_chunking.py`), `app.ports.Embedder`, `app.adapters.embedder.HuggingFaceEmbedder`.
- Produces:
  - `lab.config.LabConfig` (pydantic, frozen): `name: str`, `chunking: Literal["legacy","structured"] = "legacy"`, `embedder: str = "sentence-transformers/all-MiniLM-L6-v2"`. Later tasks add fields; every field has a default equal to the phase 3 behaviour.
  - `lab.corpus.LabDoc` (`doc: str`, `uri: str`, `extracted: ExtractedDoc`) and `load_docs(corpus: Corpus, cache_dir: Path, corpora_dir: Path, extract_fn=extract) -> list[LabDoc]`. URL documents use their snapshot bytes as `text/plain` (the stack fetches the same pinned file); PDF documents run the product extractor on the real PDF (path logic from `harness.setup._pdf_path`, renamed public `pdf_path`). Extraction results are cached as JSON under `eval/.cache/extracted/` keyed by the sha256 of the bytes.
  - `lab.embeddings.EmbeddingCache(path: Path)` with `embed_documents(embedder, texts) -> list[list[float]]` (cached per `(embedder.id, sha256(text))` in SQLite, float32 blobs) and `embed_query` (not cached).
  - `lab.pipeline.LabIndex.build(config: LabConfig, docs: list[LabDoc], embedder: Embedder, cache: EmbeddingCache) -> LabIndex` and `LabIndex.search(query: str, top_k: int) -> list[LabHit]`; `LabHit(chunk_id: str, document: str, text: str, score: float)`.
  - `lab.pipeline.run_config(config, items, corpora, cache_dir, corpora_dir) -> dict`: builds one index per corpus, asks every answerable item's `standalone` question for the top 10, returns `harness.report.summarize(...)` over records shaped exactly like `raw.jsonl` retrieval-only records (`search.results[*].text`, `turns: []`, `error: None`, `search.latency_s`).
  - CLI: `python -m lab sweep <name>` runs the named sweep and writes `eval/results/lab/<name>.json` as `[{"config": {...}, "summary": {...}}]`; `python -m lab table <name>...` prints a Markdown table (R@1/3/5/10, MRR, per-corpus R@5, p50/p95 search ms, plus any extra metrics a row carries).
  - `make lab SWEEP=<name>` runs `cd eval && $(WITH_ENV) PYTHONPATH=../backend $(PY) -m lab sweep $(SWEEP)`.

- [ ] **Step 1: Preflight.** `git status` clean on `revamp`; `cd backend && .venv/bin/pytest -q` and `cd eval && ../backend/.venv/bin/pytest -q` pass (note the counts, 274 and 249 expected); Docker is running.
- [ ] **Step 2: Write failing tests.**
  - `test_load_docs_caches_extraction`: a counting `extract_fn`; two `load_docs` calls produce equal `LabDoc`s and the counter is 1 for the PDF doc; the URL doc never calls `extract_fn` with a PDF.
  - `test_embedding_cache_hits`: a stub embedder counting calls; embedding `["a","b"]` then `["b","c"]` makes the stub embed only `"c"` the second time; returned vectors are in input order.
  - `test_run_config_records_match_harness_shape`: with a stub embedder and two tiny `LabDoc`s, `run_config` returns a summary whose `overall` row has `n`, `recall@5`, `mrr`, and `search_p50` not `None`, and an unanswerable item is skipped.
  - `test_sweeps_are_well_formed`: every sweep in `sweeps.SWEEPS` has unique config names and each config validates.
- [ ] **Step 3: Run them; they fail** (`ModuleNotFoundError: lab`): `cd eval && ../backend/.venv/bin/pytest tests/test_lab_*.py -q`.
- [ ] **Step 4: Implement** the modules above. Dense search is brute-force cosine in numpy over L2-normalised vectors. Chunking `legacy` uses `legacy_chunking.make_chunks`. Register `SWEEPS = {"baseline": [LabConfig(name="baseline")]}` in `sweeps.py`.
- [ ] **Step 5: Run the tests; they pass.** `ruff check` and `ruff format --check` on `eval/`.
- [ ] **Step 6: Calibrate.** `make lab SWEEP=baseline` (first run extracts the RFC with docling natively, about a minute, and downloads MiniLM if absent). Compare `results/lab/baseline.json` with `results/v2-phase3-retrieval/summary.json`. **Gate:** overall recall@5 within 0.027 and MRR within 0.03 of 0.920 / 0.761, and no corpus recall@5 more than 0.06 away. If it is outside, find the cause (extractor path, snapshot vs fetched bytes, cache, Pinecone approximation) and fix the lab; if it cannot be made to match, stop and tell the user.
- [ ] **Step 7: Commit** `test(eval): offline retrieval lab calibrated against the phase 3 stack run`.

---

### Task 2: Structure-aware, token-sized chunking

**Files:**
- Modify: `backend/app/ports.py` (`Embedder`), `backend/app/adapters/embedder.py`, `backend/app/ingest/chunking.py`, `backend/app/ingest/pipeline.py`, `backend/app/core/config.py`, `backend/tests/fakes/embedder.py`
- Modify tests: `backend/tests/test_chunking.py`, `test_ingest_pipeline.py`, `test_adapters_embedder.py`
- Modify: `eval/lab/config.py`, `pipeline.py`, `sweeps.py`
- Create (output): `eval/results/lab/step1-chunking.json`

**Interfaces:**
- Consumes: Task 1's lab API.
- Produces:
  - `Embedder` gains `max_tokens: int` (the model's sequence limit) and `count_tokens(text: str) -> int` (tokenizer length without special tokens). `HuggingFaceEmbedder.count_tokens` uses the loaded model's tokenizer; the registry entry for MiniLM carries `max_tokens=256`. `HashEmbedder.count_tokens` counts its regex tokens; `max_tokens = 512`.
  - `Settings.MODELS_DEVICE: str = ""` (empty = auto; the lab sets `cpu`), passed as the device to every in-process model.
  - `ChunkDraft(ordinal: int, text: str, page: int | None, heading_path: tuple[str, ...] = (), token_count: int = 0, overlap_chars: int = 0)` with `embed_text(headings: bool = True) -> str` = `" > ".join(heading_path) + "\n\n" + text` when `headings` and a path exists, else `text`.
  - `make_chunks(doc: ExtractedDoc, count_tokens: Callable[[str], int], *, max_tokens: int, overlap_tokens: int = 0) -> list[ChunkDraft]`.
  - `Settings.CHUNK_TOKENS: int = 256`, `CHUNK_OVERLAP_TOKENS: int = 0`, `EMBED_HEADINGS: bool = True`. The effective budget is `min(CHUNK_TOKENS, embedder.max_tokens - 2)`.
  - Chunk documents in Mongo now store `heading_path: list[str]`, `token_count: int`, `overlap_chars: int`.
  - `LabConfig` gains `chunk_tokens: int = 256`, `overlap_tokens: int = 0`, `embed_headings: bool = True`.

Chunking rules the signature does not determine:
- Blocks are Markdown blocks separated by blank lines; a fenced code block (including blank lines inside it) and a run of table lines each stay one block. An ATX heading (outside fences) starts a new section and updates the heading stack; the heading line itself is not part of `text`.
- All pages of a PDF form one block stream (so sections span pages); a chunk's `page` is the page of its first block, and the heading stack carries across pages. Non-PDF documents have `page=None`.
- A chunk belongs to one section: blocks are packed greedily within a section up to the budget; sections never merge; a heading with no body produces no chunk.
- The body budget for a section is `max_tokens` minus the tokens of its embedded heading prefix, never below `max_tokens // 2`.
- A block larger than the budget is split with `RecursiveCharacterTextSplitter(length_function=count_tokens, chunk_size=budget, chunk_overlap=overlap_tokens)`.
- Overlap, when `overlap_tokens > 0`, repeats the previous chunk's last block at the start of the next chunk of the same section if that block fits within `overlap_tokens`; `overlap_chars` is the length of the repeated prefix.

- [ ] **Step 1: Write failing tests** (backend, all with the fake counter):
  - `test_heading_path_and_body`: `"# A\n\nintro\n\n## B\n\nbody"` gives chunks `("A",)`/`"intro"` and `("A","B")`/`"body"`, and no chunk text contains `"# "`.
  - `test_code_fence_stays_whole`: a fenced block with an internal blank line under the budget appears in exactly one chunk, intact.
  - `test_oversized_block_is_split_within_budget`: a table and a paragraph each 5× the budget produce chunks with `token_count <= budget` and no empty text.
  - `test_no_headings_document`: plain paragraphs pack into chunks with `heading_path == ()`.
  - `test_heading_without_body_is_dropped`.
  - `test_long_heading_path_shrinks_the_body_budget`: `count_tokens(draft.embed_text()) <= max_tokens` for every chunk (except when the floor applies, asserted separately).
  - `test_page_is_the_first_blocks_page` and `test_sections_span_pages`.
  - `test_overlap_repeats_previous_block`: `overlap_chars > 0` and the chunk text starts with the previous chunk's last block.
  - `test_empty_document_is_empty`.
  - `test_pipeline_stores_heading_path_and_embeds_prefixed_text`: after ingesting a Markdown document with the fake embedder, a stored chunk has `heading_path` as a list and `token_count > 0`, and the embedder received the prefixed text.
- [ ] **Step 2: Run; they fail.**
- [ ] **Step 3: Implement** the port changes, adapter, `make_chunks`, settings, and the pipeline (embed `draft.embed_text(settings.EMBED_HEADINGS)`, store the new fields, budget from `min(CHUNK_TOKENS, embedder.max_tokens - 2)`). Delete `split_text` from the app (the lab has its own copy since Task 1).
- [ ] **Step 4: Run the full backend suite and ruff; they pass.**
- [ ] **Step 5: Commit** `feat(ingest): structure-aware token-sized chunking with heading paths`.
- [ ] **Step 6: Add the lab options** (`legacy` vs `structured`, token counter from the embedder) and the sweep `step1-chunking`, one factor at a time from the baseline, MiniLM only (it truncates beyond 254 tokens, so larger sizes wait for Task 3): `legacy`; `structured` at 128, 192, 256 tokens; then at the best size, overlap 0 vs 12 % of the size; then embedded headings on vs off. Set `MODELS_DEVICE=cpu` in the lab. `make lab SWEEP=step1-chunking`.
- [ ] **Step 7: Decide by the keep rule.** If structured chunking is kept, set `CHUNK_TOKENS`, `CHUNK_OVERLAP_TOKENS`, `EMBED_HEADINGS` to the winners. If it is not kept, set the defaults to the legacy-equivalent and note it (the code stays; the table says "not kept"). Commit `test(eval): chunking sweep results` with `results/lab/step1-chunking.json`.

---

### Task 3: Embedder comparison

**Files:**
- Modify: `backend/app/adapters/embedder.py`, `backend/app/core/config.py`, `backend/app/api/deps.py` (or the module holding project helpers), `backend/app/api/projects.py`, `backend/app/api/chat.py`, `backend/Dockerfile`, `eval/lab/config.py`, `pipeline.py`, `sweeps.py`
- Modify tests: `backend/tests/test_adapters_embedder.py`, `test_search.py`, `test_chat.py`
- Create (output): `eval/results/lab/step2-embedder.json`

**Interfaces:**
- Consumes: Task 2 (`Embedder.max_tokens`, `count_tokens`, `Settings.CHUNK_TOKENS`).
- Produces:
  - `EmbedderSpec(slug: str, dim: int, max_tokens: int, query_prefix: str = "", document_prefix: str = "")` and the registry `EMBEDDERS: dict[str, EmbedderSpec]` with exactly: `sentence-transformers/all-MiniLM-L6-v2` (`minilm-l6`, 384, 256), `BAAI/bge-small-en-v1.5` (`bge-small`, 384, 512, query prefix `"Represent this sentence for searching relevant passages: "`), `Snowflake/snowflake-arctic-embed-s` (`arctic-s`, 384, 512, the same query prefix). `nomic-embed-text-v1.5` is **excluded**: it needs `trust_remote_code`, which executes code from the model repository (recorded as D21, Task 11). `embed_query` applies `query_prefix`, `embed_documents` applies `document_prefix`.
  - `MINILM_ID = "sentence-transformers/all-MiniLM-L6-v2"` and `ensure_index_matches(project: dict, services: Services) -> None` raising `HTTPException(409, "this project was indexed with <old>; re-ingest its documents to search with <new>")` when `(project.get("embedder_id") or MINILM_ID) != services.embedder.id`. Called by `POST /{id}/search` and by `send_message` before any retrieval.
  - `LabConfig.embedder` already exists; `chunk_tokens` is now capped per embedder in the lab as in the app.

- [ ] **Step 1: Write failing tests.**
  - `test_registry_lists_the_candidates` and `test_unknown_embedder_rejected` (extends the existing ones).
  - `test_query_prefix_applies_to_queries_only`: a `HuggingFaceEmbedder` with a stub `model` records the strings it receives; the query gets the prefix, documents do not.
  - `test_search_on_project_with_other_embedder_is_409` and `test_chat_on_project_with_other_embedder_is_409` (message mentions "re-ingest"); `test_project_without_embedder_id_counts_as_minilm` (no 409 when the service embedder is MiniLM, 409 when it is another).
- [ ] **Step 2: Run; they fail.** Implement the registry, prefixes and the guard. Run; they pass.
- [ ] **Step 3: Commit** `feat(embedder): embedder registry with query prefixes and a reindex guard`.
- [ ] **Step 4: Lab sweep** `step2-embedder`: the three embedders × chunk size `{256, 384, 512}` where the embedder allows it (`size <= max_tokens - 2`; MiniLM runs 256 only), using the structure and overlap decisions from Task 2. Extra metric per row: p95 `embed_query` milliseconds on CPU, measured over the 75 questions. `make lab SWEEP=step2-embedder`.
- [ ] **Step 5: Decide by the keep rule.** If another embedder wins: set `EMBEDDER_MODEL`, `CHUNK_TOKENS` to the winners, add the model to the `snapshot_download` line in `backend/Dockerfile` (models are baked in; the worker never downloads at ingest time), and add a backend test that the settings default is a registry key. Record the licence of each candidate in the results JSON. Commit `test(eval): embedder sweep results` (and `feat(embedder): default to <winner>` if changed).

---

### Task 4: Hybrid retrieval (BM25 + dense, RRF)

**Files:**
- Create: `backend/app/rag/fusion.py`, `backend/tests/fakes/lexical.py`, `backend/tests/test_fusion.py`, `eval/lab/bm25.py`, `eval/tests/test_lab_bm25.py`
- Modify: `backend/app/container.py` (`Services`), `backend/app/rag/retrieval.py`, `backend/app/core/config.py`, `backend/app/adapters/mongo_search.py`, `backend/tests/test_retrieval.py`, `backend/tests/test_mongo_search.py`, `backend/tests/conftest.py` (the `services` fixture), `eval/lab/config.py`, `pipeline.py`, `sweeps.py`
- Create (output): `eval/results/lab/step3-hybrid.json`

**Interfaces:**
- Consumes: `LexicalIndex.search(project_id, query, top_k) -> list[LexicalMatch]` (existing), `MongoSearchIndex(db)`.
- Produces:
  - `rrf_fuse(rankings: Sequence[Sequence[str]], k: int = 60) -> list[tuple[str, float]]`: ids sorted by `sum(1 / (k + rank))` (rank from 1); ties keep the first ranking's order.
  - `Services.lexical: Callable[[AsyncDatabase], LexicalIndex]` (real: `MongoSearchIndex`; fake: `InMemoryBM25` over the test database's `chunks`).
  - `Settings.RETRIEVAL_MODE: Literal["dense","hybrid"] = "dense"`, `RETRIEVAL_CANDIDATES: int = 40`; a validator rejects `hybrid` unless `MONGOT_ENABLED`.
  - `retrieve(...)` keeps its signature. In `hybrid` mode it runs dense and lexical concurrently (`asyncio.gather`), fuses with `rrf_fuse`, then the existing fetch and stale-version filter. A lexical error or timeout logs a warning and continues with dense only.
  - `eval/lab/bm25.Bm25Index(texts: dict[str, str], analyzer: Literal["standard","identifier"])` with `search(query, top_k) -> list[tuple[str, float]]`: Lucene scoring (`idf = ln(1 + (N - n + 0.5) / (n + 0.5))`, `k1 = 1.2`, `b = 0.75`). `standard`: lowercase, tokens are runs of word characters, joined across a single `.` between word characters (so `httpx.Limits` and `max_keepalive_connections` stay whole). `identifier`: `standard` tokens plus their parts split on `_`, `.`, `-` and camelCase boundaries.
  - `LabConfig` gains `lexical: Literal["off","standard","identifier"] = "off"`, `candidates: int = 40`; `LabIndex.search` fuses with `rrf_fuse` imported from the app.
  - If the identifier analyzer is kept: the search index definition gains a custom analyzer and is renamed `chunks_text_v2` (`SEARCH_INDEX`), so existing databases create the new index instead of keeping the old definition.

- [ ] **Step 1: Write failing tests.**
  - `test_rrf_orders_by_combined_rank`: `rrf_fuse([["a","b","c"],["b","a","d"]])` returns `a` and `b` first with equal scores and `a` first (tie order), `c` and `d` after; a single ranking returns its own order.
  - `test_bm25_exact_identifier_beats_prose` (lab): a chunk containing `max_keepalive_connections` ranks first for that query under `standard`; under `identifier` the query `keepalive` also finds it, under `standard` it does not.
  - `test_hybrid_surfaces_lexical_only_hit` (backend, fake lexical + `InMemoryVectorIndex`): a chunk the dense side ranks last but the lexical side ranks first appears in the top 3.
  - `test_hybrid_drops_stale_versions_from_both_sides`.
  - `test_hybrid_falls_back_to_dense_when_lexical_raises` and `test_hybrid_ignores_a_query_with_no_terms` (`"???"`: lexical returns `[]`, dense results still returned).
  - `test_hybrid_requires_mongot` (settings validator).
  - `@pytest.mark.mongot test_mongo_search_finds_identifier_parts` (only when the identifier analyzer is kept).
- [ ] **Step 2: Run; they fail.** Implement `fusion.py`, the fake, `Services.lexical`, the hybrid path and settings. Run backend tests (and `-m mongot`); they pass.
- [ ] **Step 3: Commit** `feat(rag): hybrid retrieval with reciprocal rank fusion`.
- [ ] **Step 4: Lab sweep** `step3-hybrid`: dense only; `standard` lexical alone (diagnostic row); hybrid `standard`; hybrid `identifier`; fusion candidates 20 vs 40 on the better analyzer. `make lab SWEEP=step3-hybrid`.
- [ ] **Step 5: Decide by the keep rule.** If kept: `RETRIEVAL_MODE=hybrid` in `docker-compose.yml` is already satisfied (`MONGOT_ENABLED=true`); set the default in settings only if every environment that runs the API has mongot (it does: compose and the eval stack), otherwise leave `dense` and say so in the README. If `identifier` wins, check `wordDelimiterGraph` works on mongot with a `-m mongot` test; if mongot rejects it, keep `standard`, record the lab result as "not deployable" and say why. Commit `test(eval): hybrid sweep results`.

---

### Task 5: Cross-encoder reranker

**Files:**
- Modify: `backend/app/ports.py`, `backend/app/container.py`, `backend/app/rag/retrieval.py`, `backend/app/core/config.py`, `backend/Dockerfile`, `backend/tests/conftest.py`, `eval/lab/config.py`, `pipeline.py`, `sweeps.py`
- Create: `backend/app/adapters/reranker.py`, `backend/tests/fakes/reranker.py`, `backend/tests/test_adapters_reranker.py`
- Modify tests: `backend/tests/test_retrieval.py`
- Create (output): `eval/results/lab/step4-rerank.json`

**Interfaces:**
- Produces:
  - `Reranker` protocol (`ports.py`): `id: str`; `rerank(query: str, texts: Sequence[str]) -> list[float]` (one score per text, higher is better, input order). Synchronous like the other model ports.
  - `CrossEncoderReranker(model_name: str, device: str = "", max_length: int = 512)` on `sentence_transformers.CrossEncoder`, loaded lazily like `HuggingFaceEmbedder`, `predict(..., batch_size=16)`.
  - `IdentityReranker` fake: scores strictly decreasing with input position (order unchanged).
  - `Services.reranker: Reranker | None` (`None` when `Settings.RERANKER_MODEL == ""`); `Settings.RERANKER_MODEL: str = ""`, `RERANK_CANDIDATES: int = 30`.
  - In `retrieve`: after fusion and the stale filter, the first `RERANK_CANDIDATES` chunks are scored on `embed_text`-style text (heading path + text) in `asyncio.to_thread`, re-sorted, cut to `top_k`; `RetrievedChunk.score` becomes the rerank score. A reranker error logs a warning and keeps the fused order.
  - `LabConfig` gains `reranker: str = ""`, `rerank_candidates: int = 30`; the lab records per-query rerank milliseconds.

- [ ] **Step 1: Write failing tests.**
  - `test_rerank_reorders_candidates`: a stub reranker scoring by a keyword puts a low-ranked chunk first in `retrieve`'s result.
  - `test_rerank_only_scores_the_candidate_window`: with 40 fused chunks and `RERANK_CANDIDATES=30`, the stub saw 30 texts.
  - `test_rerank_failure_keeps_fused_order`.
  - `test_reranker_off_by_default` (`Services.reranker is None` when the setting is empty).
  - `test_cross_encoder_adapter_scores_pairs` with a stub model: `rerank("q", ["a","b"])` calls `predict` once with `[("q","a"),("q","b")]` and returns floats.
- [ ] **Step 2: Run; they fail.** Implement. Run backend tests; they pass.
- [ ] **Step 3: Commit** `feat(rag): optional cross-encoder reranking`.
- [ ] **Step 4: Lab sweep** `step4-rerank` on the Task 4 winner: none; `cross-encoder/ms-marco-MiniLM-L-6-v2`; `BAAI/bge-reranker-base`; candidate windows 20 and 30 for each model. Extra metric: p50/p95 rerank milliseconds per query (CPU). `make lab SWEEP=step4-rerank`.
- [ ] **Step 5: Decide by the keep rule** (including +300 ms p95). If kept: set `RERANKER_MODEL`, `RERANK_CANDIDATES`; add the model to the `Dockerfile` `snapshot_download`; record model licences. The README states the end-to-end retrieval p95 against the §11 target of 500 ms honestly, whatever it is. Commit `test(eval): rerank sweep results`.

---

### Task 6: Context size and neighbouring chunks

**Files:**
- Modify: `backend/app/rag/retrieval.py`, `backend/app/rag/answer.py`, `backend/app/core/config.py`, `backend/tests/test_retrieval.py`, `backend/tests/test_answer.py`, `eval/lab/config.py`, `pipeline.py`, `sweeps.py`
- Create (output): `eval/results/lab/step5-context.json`

**Interfaces:**
- Produces:
  - `Settings.CONTEXT_CHUNKS: int = 5` (replaces the hard-coded `top_k=5` in `answer_question`), `NEIGHBOUR_RADIUS: int = 0`.
  - `async expand_with_neighbours(db: AsyncDatabase, chunks: list[RetrievedChunk], radius: int) -> list[RetrievedChunk]`: for each hit, the chunks of the same `document_id` and `version` with `ordinal` within `radius`; windows of the same document that touch or overlap are merged into one passage (kept at the best hit's position, `chunk_id` of that hit, text joined with a blank line, each chunk's `overlap_chars` prefix dropped when merging). `RetrievedChunk` gains `heading_path: tuple[str, ...]`. `/search` is unchanged (it returns hit chunks, not passages).
  - `LabConfig` gains `context_chunks: int = 5`, `neighbour_radius: int = 0`; `LabIndex.context(query) -> list[str]` returns the passages the prompt would hold. Extra metrics per lab row: `context_recall` (evidence found in the concatenated passages) and mean context tokens.

- [ ] **Step 1: Write failing tests.**
  - `test_neighbours_add_adjacent_chunks`: a hit at ordinal 3 with radius 1 returns text containing ordinals 2, 3, 4 in order.
  - `test_adjacent_hits_merge_into_one_passage`: hits at ordinals 3 and 4 with radius 1 give one passage spanning 2–5.
  - `test_neighbours_stop_at_document_edges` (ordinal 0 and the last ordinal; no error, no wrap).
  - `test_neighbours_never_cross_documents_or_versions`: a same-ordinal chunk of another document, and one of an older version of the same document, are not included.
  - `test_neighbours_skip_deleting_documents`.
  - `test_overlap_prefix_is_not_duplicated_when_merging`.
  - `test_answer_uses_context_chunks_setting`: the prompt holds exactly `CONTEXT_CHUNKS` `<document>` blocks.
- [ ] **Step 2: Run; they fail.** Implement and wire `answer_question` (call `expand_with_neighbours` only when `NEIGHBOUR_RADIUS > 0`). Run backend tests; they pass.
- [ ] **Step 3: Commit** `feat(rag): configurable context size with neighbouring chunks`.
- [ ] **Step 4: Lab sweep** `step5-context` on the Task 5 winner: `context_chunks ∈ {4, 6, 8}` × `neighbour_radius ∈ {0, 1}`. `make lab SWEEP=step5-context`.
- [ ] **Step 5: Decide:** target metric is context recall; pick the **cheapest** configuration (fewest mean tokens) within 0.01 of the best context recall and at least 0.02 above the current default (5, 0); otherwise keep it and record "not kept". Set the defaults. Commit `test(eval): context sweep results`.

---

### Task 7: Fix the doubled question; condensation strategy

**Files:**
- Create: `backend/app/rag/condense.py`, `backend/tests/test_condense.py`, `eval/lab/condense.py`, `eval/tests/test_lab_condense.py`
- Modify: `backend/app/api/chat.py`, `backend/app/rag/answer.py`, `backend/app/core/config.py`, `backend/tests/test_answer.py`, `backend/tests/test_chat.py`, `eval/lab/sweeps.py`, `eval/lab/__main__.py`
- Create (output): `eval/results/lab/step6-condense.json`

**Interfaces:**
- Produces:
  - `condense(services: Services, question: str, history: list[dict], strategy: Literal["llm","llm_full","concat","none"], timeout_s: float = 5.0) -> str`. `history` is chronological messages `{"role","content"}` **not including** the current question. `llm` is today's prompt on the last 4 messages. `llm_full` uses a stricter prompt (answer with the standalone question only, keep identifiers verbatim) on the last 6 messages with each assistant message cut to 300 characters. `concat` returns `f"{last user message} {question}"` with no LLM call. `none` returns `question`. Empty history always returns `question` without an LLM call. Output is trimmed, cut at the first newline, stripped of a leading `Standalone question:`, capped at 500 characters; an empty result, a timeout or a provider error returns `question`.
  - `Settings.CONDENSE_STRATEGY: Literal["llm","llm_full","concat","none"] = "llm"`.
  - `send_message` loads the history **before** inserting the new user message, so the question appears once in the prompt and a first question makes no condensation call.
  - Lab: `python -m lab condense` rebuilds each multi-turn item's history for its **final** turn from `results/v2-phase3/raw.jsonl` (earlier turns' questions and the system's answers), runs each strategy (LLM strategies through `app.adapters.llm.build_llm(settings)`, outputs cached under `eval/.cache/condense/`, paced at `EVAL_CHAT_RPM`), searches the Task 6 winner's lab index with the produced query, and writes recall@5 and MRR over the 15 items for: `none`, `llm`, `llm_full`, `concat`, and `oracle` (the labelled `standalone`, the upper bound).

- [ ] **Step 1: Write failing tests.**
  - `test_question_appears_once_in_the_prompt` and `test_first_question_makes_one_llm_call` (a scripted LLM records its calls), in `test_chat.py`.
  - `test_empty_history_skips_the_llm`, `test_llm_output_is_cleaned` (multi-line output, prefix, 600 characters), `test_timeout_falls_back_to_the_question`, `test_concat_strategy`, `test_none_strategy`, in `test_condense.py`.
  - `test_lab_history_comes_from_raw_results` (lab): given a two-turn raw record, the final turn's history is `[user q1, assistant a1]`.
- [ ] **Step 2: Run; they fail.** Implement; remove `_condense` from `answer.py` in favour of `condense.condense` with `settings.CONDENSE_STRATEGY`. Run backend tests; they pass.
- [ ] **Step 3: Commit** `fix(chat): load history before saving the question, so it is not repeated` (the bug fix) then `feat(rag): condensation strategies`.
- [ ] **Step 4: Run the lab condensation sweep** (`make lab SWEEP=step6-condense` maps to `python -m lab condense`; needs `GEMINI_API_KEY` from `backend/.env`).
- [ ] **Step 5: Decide by the keep rule** and set `CONDENSE_STRATEGY`. Commit `test(eval): condensation results`.

---

### Task 8: Inline `[n]` citations and the `grounded` flag

**Files:**
- Create: `backend/app/rag/citations.py`, `backend/tests/test_citations.py`
- Modify: `backend/app/rag/answer.py`, `backend/app/api/chat.py`, `backend/app/core/models.py`, `backend/tests/test_answer.py`, `backend/tests/test_chat.py`, `eval/harness/run.py`, `eval/harness/report.py`, `eval/tests/test_run.py`, `eval/tests/test_report.py`, `eval/tests/fake_api.py`

**Interfaces:**
- Produces:
  - `citations.is_refusal(answer: str) -> bool`: true when the answer, trimmed and stripped of surrounding quotes and a trailing period, equals `NOT_FOUND` ignoring case. The substring check `"not found" in answer.lower()` is deleted.
  - `Citation` (`n: int`, `chunk_id: str`, `document_id: str`, `label: str`, `url: str | None`, `page: int | None`) and `validate_citations(answer: str, chunks: Sequence[RetrievedChunk]) -> tuple[str, list[Citation]]`: returns the answer with invalid markers removed and the citations in order of first appearance, one per `n`. A marker is `[n]`, `[n, m]` or adjacent `[n][m]`. Valid means `1 <= n <= len(chunks)`. Markers inside inline code or fenced code, and markers glued to a word character with no space or punctuation before them (`arr[1]`), are not markers and are left untouched.
  - `strip_markers(text: str) -> str` (same rules) used on assistant messages replayed into the prompt and into condensation history, so `[n]` from an earlier turn never points at the wrong document.
  - Prompt (`SYSTEM_PROMPT`): adds "Cite the documents you used with their index in square brackets, for example [1], right after the sentence they support. Do not cite documents you did not use." The refusal sentence is unchanged. `build_context` adds `section="A > B"` to each `<document>` tag when the chunk has a heading path.
  - `answer_question` returns `{"answer", "sources", "citations", "grounded", "contexts"}`; `sources` is derived from the citations (deduplicated by label), so a refusal and an uncited answer have none; `grounded = (not is_refusal(answer)) and len(citations) >= 1`.
  - `ChatReply` and stored assistant messages gain `citations: list[dict] = []` and `grounded: bool | None = None`; v1 messages still load.
  - Harness: turn records keep `citations` and `grounded`; new metrics `grounded_rate` (share of non-refused answerable final turns with at least one valid citation) and `citation_chunk_precision` (share of cited chunks, found at `contexts[n - 1]`, whose text holds an evidence quote; `None` when nothing was cited); both added to `METRICS` and `COLUMNS`. The existing document-level `citation_precision` keeps working (it now reads cited-only `sources`). The report caveat about "v1 lists every retrieved source" is replaced by what the numbers now mean.

- [ ] **Step 1: Write failing tests.**
  - `test_valid_markers_become_citations`: answer `"Five seconds [1]. Pool limit is 20 [2][3]."` with 3 chunks gives citations `n = 1, 2, 3` in that order and an unchanged text.
  - `test_out_of_range_markers_are_dropped`: `[0]` and `[9]` with 3 chunks are removed from the text and absent from the citations.
  - `test_repeated_marker_is_one_citation`.
  - `test_markers_in_code_and_glued_to_identifiers_are_ignored`: ``"use `a[1]` or arr[1] [2]"`` yields only `n = 2`, with `a[1]` and `arr[1]` intact.
  - `test_is_refusal_variants`: the sentinel in quotes, with a trailing period, with surrounding whitespace, and in different case is a refusal; a sentence that merely contains "not found" is not.
  - `test_uncited_answer_is_not_grounded` and `test_refusal_is_not_grounded` and `test_cited_answer_is_grounded`, in `test_answer.py`; `sources` is empty for the first two.
  - `test_history_markers_are_stripped_before_replay`: the prompt's assistant history contains no `[n]`.
  - `test_chat_persists_citations_and_grounded`, `test_v1_messages_still_load`, in `test_chat.py`.
  - Harness: `test_grounded_rate_and_chunk_precision` with a fake API reply holding two citations of which one cited context holds the quote (precision 0.5), and one with no citations (`None`).
- [ ] **Step 2: Run; they fail.** Implement. Run backend and eval suites and ruff; they pass.
- [ ] **Step 3: Commit** `feat(rag): inline citations validated after generation, with a grounded flag`.

---

### Task 9: Confirm on the real stack

**Files:**
- Modify: `eval/harness/__main__.py` (`EVAL_STATE_FILE`, resolved relative to `eval/`, and `EVAL_PROJECT_SUFFIX`), `eval/harness/setup.py`, `eval/tests/test_setup.py`, `.gitignore` (add `eval/.state-*.json`), `Makefile`, `docker-compose.eval.yml` (only if a winner needs an environment variable the defaults don't cover), `eval/README.md`
- Create (outputs): `eval/results/v2-phase4-retrieval/`, `eval/results/v2-phase4/`

**Interfaces:**
- Consumes: all kept defaults from Tasks 2–8 (no per-run overrides, so the stack tests what ships).
- Produces: `EVAL_STATE_FILE` (default `eval/.state.json`) and `EVAL_PROJECT_SUFFIX` (default empty, appended to `eval-<corpus>` project names) honoured by `setup`, `run`, `teardown`; labels `v2-phase4-retrieval` and `v2-phase4`.

- [ ] **Step 1: Failing test** `test_setup_uses_suffixed_project_names_and_state_file` (fake API: projects are created as `eval-httpx-p4`, the state goes to the given file, and a state file for another suffix is left alone). Implement; the eval suite passes.
- [ ] **Step 2: Commit** `feat(eval): separate state file and project suffix per eval generation`.
- [ ] **Step 3: Bring the stack up and ingest.** Start Docker Desktop, then `make eval-up` (rebuilds the image with the baked-in models) and `EVAL_STATE_FILE=.state-p4.json EVAL_PROJECT_SUFFIX=-p4 make eval-setup`. The phase 3 projects stay untouched. If a Pinecone index limit blocks the new `docintelli-eval-<slug>` index, stop and ask the user; do not delete indexes.
- [ ] **Step 4: Retrieval-only run:** `... make eval-run LABEL=v2-phase4-retrieval ARGS="--retrieval-only"`, then `make eval-report LABEL=v2-phase4-retrieval`. Compare with the lab's final configuration row: overall recall@5 and MRR should agree within 0.03; a larger gap is a finding to explain (mongot BM25 differs from the lab's BM25, Pinecone ANN, reranker batch effects) before continuing.
- [ ] **Step 5: Full run:** `make eval LABEL=v2-phase4` (paced; resume with `ARGS="--corpus <name> --resume"` after 503s; `make eval-judge` loops), then `make privacy-check LABEL=v2-phase4`. Expect 40–60 minutes plus waiting on the free tier.
- [ ] **Step 6: Check the results** against `v2-phase3` and the targets (§11: context recall ≥ 0.85, faithfulness ≥ 0.90, refusal accuracy ≥ 0.80; phase 3 rule: no corpus loses more than 0.05 recall@5). Misses are reported, not tuned away on the eval set. Add the stack rows to `eval/README.md`. Commit `test(eval): phase 4 stack results` (with both result directories).

---

### Task 10: Generator comparison

**Files:**
- Modify: `docker-compose.eval.yml` (`LLM_PROVIDER`, `LLM_BASE_URL`, `LLM_API_KEY` from `EVAL_LLM_*`), `Makefile` (`GEN_PROVIDER`, `GEN_BASE_URL`), `eval/README.md`, `backend/app/core/config.py` (the default `LLM_MODEL` and, if local models need it, `LLM_TIMEOUT_S`)
- Create (outputs): `eval/results/v2-phase4-gen-<model>/` per candidate

- [ ] **Step 1: Ask the user** (this is theirs to decide): Ollama is not installed, it must run natively on the host (Docker on Mac has no GPU), and each 7–8B model is a download of about 5 GB. Ask whether to install it and which models to pull (suggested: `llama3.1:8b`, the project default, and `qwen2.5:7b-instruct`). If they decline, compare only the hosted models the free key allows and say that local models were not compared.
- [ ] **Step 2: Wire the provider overrides** and run `make eval-up GEN_PROVIDER=openai_compatible GEN_BASE_URL=http://host.docker.internal:11434/v1 GEN_MODEL=<model>` for each candidate, with `EVAL_CHAT_RPM` raised for local models. Every candidate answers the same retrieval (the final pipeline); the **judge stays Gemma 4** for all rows, and the table says the Gemma 4 row is judged by itself.
- [ ] **Step 3: Run** `make eval LABEL=v2-phase4-gen-<model>` per candidate; keep the model name in `meta.json`.
- [ ] **Step 4: Compare** correctness, faithfulness, grounded rate, refusal accuracy, false refusals, chat p50/p95 (§11: local 8B time to first token under 6 s is a streaming metric for phase 5; report whole-answer latency now). Choose the default `LLM_MODEL` for the private profile by quality, then latency; the hosted choice for the demo is noted, not decided here. Commit `test(eval): generator comparison`.

---

### Task 11: Results table, decisions and phase wrap-up

**Files:**
- Modify: `eval/README.md` (the before/after table; "Phase 4 results"), `docs/architecture.md` (§4 `chunks` fields, §6 chosen values, §7 `Reranker` and `count_tokens`, §12 new decisions), `docs/roadmap.md`, `docs/security.md` (one line: no model is loaded with `trust_remote_code`), `CLAUDE.md` (Status, Next action, notes for phase 5)

- [ ] **Step 1: Render the table** with `python -m lab table step1-chunking step2-embedder step3-hybrid step4-rerank step5-context step6-condense` and paste it into `eval/README.md` next to the stack rows (`v1`, `v2-phase3`, `v2-phase4`, generators). Every step appears once, including "not kept" ones, with the keep-rule verdict and the cost (ms, tokens). State plainly: lab rows are offline screening and were selected on the same 90 questions they are reported on (optimistic by construction); stack rows are black-box and judged by Gemma 4 (the generator for the baseline row), not hand-checked; the multi-turn step has n = 15. The root `README.md` is rewritten in phase 8, which copies this table; until then this file is "the README" the roadmap refers to.
- [ ] **Step 2: Decision log** entries in `docs/architecture.md` §12: D21 nomic excluded (`trust_remote_code`); D22 the offline lab as a calibrated screening tool and the keep rule; D23 citations (Task 8) before the generator comparison (Task 10) so generators are compared on the final prompt; D24 the chosen defaults (chunking, embedder, retrieval mode, reranker, context, condensation, generator) with the numbers behind each.
- [ ] **Step 3: Full verification.** Backend suite, `-m mongot`, eval suite, ruff (both), `pip-audit -r requirements.txt`, `backend/scripts/check_licenses.sh`, `git log --format=%B | grep -i claude` (no output). Record the test counts.
- [ ] **Step 4: Update `CLAUDE.md`**: phase 4 row (complete, date, plan path, result labels, counts, headline numbers, honest caveats), Next action (phase 5, new chat, Docker first), the leftover cleanup list (phase 3 eval projects and index, the new `-p4` projects and index), and anything phase 5 needs to know (streaming must use `answer.py`'s validation, `Reranker` and models load in the API process, mongot required for hybrid).
- [ ] **Step 5: Commit** `docs: phase 4 results, decisions and session notes`. **Stop and ask the user before starting phase 5.**
