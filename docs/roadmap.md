# DocIntelli v2 — Revamp Roadmap

Branch: `revamp` (main stays untouched and keeps serving the current demo until phase 7).

## Decision: level up this project, don't start a new one

- The idea is fine and the skeleton (FastAPI + Celery + React + Clerk, one namespace per project) is the right shape. A new project would rebuild the same skeleton and land at the same place.
- What's missing is depth, not breadth: privacy that is actually true, measured retrieval quality, security, and polish. Those are exactly what a revamp adds.
- A revamp gives a better interview story than a fresh repo: "here is v1, here is what was wrong with it, here are the numbers after I fixed it."

## The one-line pitch we're building toward

> A self-hostable documentation assistant: `docker compose up` runs fully offline (local LLM, local embeddings, Postgres + pgvector), answers are grounded with chunk-level citations, and retrieval quality is measured by an eval suite in CI.

## Stack decisions

| Keep | Change | Why |
|---|---|---|
| FastAPI, Celery + Redis, React + Vite + TS, Clerk | — | Already the right tools; rewriting them adds nothing to the story |
| — | MongoDB + Pinecone → **Postgres + pgvector** | Pinecone stores chunk plaintext in a third-party cloud (contradicts the pitch); one DB gives transactional deletes, native full-text search for hybrid retrieval, and one fewer service |
| — | Gemini-only → **LLM provider interface**, Ollama default, Gemini/OpenAI-compatible optional | Makes "runs fully offline" true while keeping a fast hosted option for the public demo |
| — | Jina Reader → **local extraction** (trafilatura; Playwright fallback for SPAs) | Jina sees every ingested page and can't reach VPN-only docs |
| — | PyMuPDF plain text → **pymupdf4llm** | Keeps headings, tables and code blocks for structure-aware chunking |
| — | all-MiniLM-L6-v2 → **bge-small-en-v1.5** (decided by eval in phase 3) | MiniLM is weak on code/identifiers and truncates at 256 tokens |
| — | LangChain → **direct SDK calls** | Only used for one splitter and two LLM calls; plain code is easier to explain line by line |

## Phases

Each phase ends with working software, its own tests, and small lowercase commits along the way.

### Phase 1 — Security & hygiene *(detailed plan: `docs/superpowers/plans/2026-11-21-phase-1-security.md`)*
First because almost all of it lives in the API layer, which survives the storage swap in phase 2, and because it adds the test harness every later phase relies on.
- Test harness (pytest, dependency overrides, lazy model loading)
- Remove deploy hacks, committed FAISS pickles, dead code, unused deps
- JWT hardening (JWKS rotation, `azp` check, no error leakage)
- Typed request schemas, a single ownership dependency (404 not 403), SSRF guard for URL ingestion
- Upload hardening (size cap, magic bytes, safe paths) + fix the PDF bug in docker-compose
- Per-user rate limits and quotas
- CORS/security headers, generic error handler, DB ports not exposed, config validation
- Raw-HTML rendering removed from the UI; sources returned as structured data; fake pipeline trace removed
- Secret scan of history + dependency audit

### Phase 2 — Storage & privacy: make the pitch true
- Postgres + pgvector schema (`users`, `projects`, `documents`, `chunks`, `messages`) with Alembic migrations; MongoDB and Pinecone removed
- `LLMProvider` interface: `OllamaProvider` (default), `GeminiProvider`; selected by config
- Local extraction for URLs and PDFs (no Jina)
- `docker compose up` runs with zero external API keys except Clerk
- Ingestion idempotency (content hash), delete by `document_id`, partial-failure cleanup, Celery retries

### Phase 3 — Retrieval quality, measured
Eval first, then every change is justified by numbers.
1. Eval harness: 60–100 questions over 2–3 real doc sets (human-written, multi-hop, unanswerable); runs the **production** pipeline at the production `k`; reports recall@5, MRR, faithfulness, answer correctness, "correctly refused" rate, p50/p95 latency
2. Baseline v1 numbers recorded
3. Structure-aware, token-sized chunking (headings path kept as metadata, code blocks never split)
4. Embedder comparison (MiniLM vs bge-small vs nomic) → pick by eval
5. Hybrid search (pgvector + Postgres full-text, fused with reciprocal rank fusion)
6. Cross-encoder reranker (bge-reranker-base)
7. Chunk-ID citations: model returns the IDs it used; answers carry inline `[1]` markers; "not found" becomes a structured flag
8. Results table (before/after per step) committed to the README

### Phase 4 — Product backend
- Streaming answers over Server-Sent Events
- Multiple chat threads per project
- Ingestion: whole-site crawl from sitemap, Git/Markdown repo ingestion, scheduled re-sync with change detection
- Thumbs up/down feedback stored per answer (feeds the eval set)

### Phase 5 — Frontend rebuild (using your frontend skills)
After phase 4 so the UI is built against stable API contracts (streaming, citations, threads).
- Design system and new landing page
- Workspace UI: document list with live ingestion progress, chat with streaming, citation chips that open the exact source snippet
- Empty, loading and error states; accessibility; mobile layout

### Phase 6 — Enterprise depth
- Organizations and teams; per-document access control enforced as a retrieval filter (users only get answers from docs they can see)
- MCP server exposing project search, so internal docs are usable from IDE agents
- Observability: per-stage latency, tokens, retrieved chunks per query (OpenTelemetry + self-hosted Langfuse); audit log

### Phase 7 — Ship
- GitHub Actions: lint, type check, tests, eval regression gate
- Real deployment (single VPS or Fly.io with compose), public demo using the hosted LLM provider
- README rewrite: architecture diagram, eval table, demo GIF, "run it offline in one command"
- Merge `revamp` into main; clean up the old "bypass" commit messages on main (needs a force push — your call at that time)
