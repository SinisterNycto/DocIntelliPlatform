# DocIntelli v2 — Revamp Roadmap

Branch: `revamp`. Main stays untouched and keeps serving the current demo until phase 8.
Target design: `docs/architecture.md`. Each phase gets its own detailed plan in `docs/superpowers/plans/`, written right before the phase starts, because its details depend on what earlier phases learn.

## Decision: level up this project, don't start a new one
- The idea is sound, and the skeleton (FastAPI + Celery + React + Clerk + MongoDB + Pinecone, one namespace per project) is the right shape. A new project would rebuild the same skeleton.
- What's missing is depth: privacy that's actually true, measured retrieval quality, security, operability, polish.
- The revamp itself is the interview story: "here's v1, here's what was wrong, here are the numbers after each fix."

## The pitch we're building toward
> A privacy-first documentation assistant. Document text never leaves your infrastructure: MongoDB holds the text, Pinecone holds only vectors, and the LLM runs locally by default. Answers stream with chunk-level citations, and retrieval quality is tracked by an eval suite: v1 scored X, v2 scores Y.

### Why MongoDB + Pinecone (how to answer "why not pgvector?")
Don't say "because I used Postgres elsewhere." Say:
- **MongoDB** is the system of record: a flexible schema for heterogeneous sources (pages, PDFs, repos), self-hostable, and its search engine (mongot) gives BM25 full-text search for the lexical half of hybrid retrieval.
- **Pinecone** does dense retrieval: serverless, a namespace per tenant, and no vector-index memory load on the system of record. It stores **vectors and opaque IDs only**, so the vector provider never sees document text.
- The cost is two systems to keep consistent. Deterministic chunk IDs, version swaps and a reconciler handle that (`architecture.md` §5). Being able to explain that trade-off is a strength in an interview.

## Stack changes
| Area | v1 | v2 | Why |
|---|---|---|---|
| Mongo driver | Motor | PyMongo async | Motor is deprecated |
| Vector store usage | LangChain wrapper, chunk text stored in Pinecone | Pinecone SDK directly, vectors + IDs only; text in a Mongo `chunks` collection | Privacy; lets the app control IDs and deletes |
| Lexical search | none | MongoDB `$search` (BM25) fused with dense via RRF | Technical docs are full of exact identifiers |
| LLM | Gemini only, via LangChain | Provider interface: OpenAI-compatible (Ollama default) + Gemini, on LangChain chat models | Local by default; hosted for the public demo |
| Extraction | Jina Reader, PyMuPDF plain text | Local fetch + trafilatura; Markdown-preserving PDF extraction | Jina sees every page and can't reach VPN-only docs |
| Chunking | 1000 characters | Markdown-aware, token-sized, heading path kept | MiniLM silently truncated long chunks |
| Embedder / reranker | MiniLM, no reranker | Chosen by eval | — |
| Framework | LangChain everywhere, including the vector store | LangChain behind our own interfaces (splitters, embeddings, chat models); no LangChain vector store | Familiar toolkit, while the app controls IDs, metadata and deletes |
| Tests / CI | none | pytest + testcontainers, GitHub Actions from phase 1 | — |

## Phases
Every phase: tests first, small lowercase commits as we go, and a working app at the end.

### Phase 1 — Security and foundations
*Plan: `docs/superpowers/plans/2026-11-21-phase-1-security.md`*
Done first because it hardens the API layer that every later phase builds on, and it creates the test setup and CI that every later phase relies on.
- Test harness against real MongoDB and Redis (testcontainers); switch to PyMongo async
- Remove the deploy hacks, committed FAISS pickles, dead code and unused dependencies
- Harden JWT checks; typed request schemas; one ownership check; SSRF guard
- Harden uploads and fix the docker-compose PDF bug; rate limits and quotas
- Security headers, generic errors, DB ports not exposed
- Sanitized markdown in the UI; structured sources; fake trace removed
- Secret scan, dependency audit, `docs/security.md`
- Ruff + GitHub Actions CI

**Done when:** all tests pass in CI, the app works end to end in docker-compose, and `docs/security.md` exists.

### Phase 2 — Measurement: eval suite and v1 baseline
Before changing retrieval, measure v1 so the improvements have a starting number.
- `POST /api/projects/{id}/search` returns ranked chunks (also reused by MCP later)
- Three corpora:
  - a public Markdown/HTML doc site
  - a long technical PDF
  - a **fictional company handbook and runbooks** the LLM can't have memorized
- 80–100 questions labelled with evidence quotes: single-hop, multi-hop, unanswerable, multi-turn
- Black-box harness over HTTP reports recall@k, MRR, faithfulness, answer correctness, refusal accuracy, citation precision and p50/p95 latency. An LLM judge is spot-checked by hand on 20 items and the agreement is reported.
- v1 baseline committed to `eval/results/`

**Done when:** `make eval` produces a results table for v1.

### Phase 3 — Data layer and privacy
- Spikes first: docling performance, mongot in dev/CI, Pinecone SDK behaviour (`architecture.md` §13)
- Ports and adapters (`architecture.md` §7) with fakes; LangChain kept behind the ports, `langchain-pinecone` removed
- `chunks` collection in Mongo; Pinecone holds vectors + IDs only; new index per embedder
- Local fetching (SSRF-safe, redirects re-checked) + trafilatura; docling for PDFs (PyMuPDF removed, keeping every dependency MIT-compatible)
- Ingestion state machine with progress, deterministic IDs, version swap, idempotent retries
- Deletion through the `deleting` state + hourly reconciler (Celery beat)
- LLM providers: OpenAI-compatible (Ollama default) and Gemini; switched by config
- docker-compose: mongot-enabled MongoDB, worker queues, Ollama documented as a native host install on macOS

**Done when:** eval rerun shows no regression vs v1, and a privacy check confirms no chunk text in Pinecone metadata.

### Phase 4 — Retrieval quality, measured *(complete, 2026-11-24: plan `docs/superpowers/plans/2026-11-23-phase-4-retrieval.md`, results in `eval/README.md`)*
Each step is kept only if eval improves (steps 1–6 were screened in an offline lab, then confirmed on the stack; step 8 was built before step 7 so generators were compared on the final prompt):
1. Structure-aware, token-sized chunking with heading context
2. Embedder comparison
3. Hybrid: mongot BM25 + dense, fused with RRF
4. Cross-encoder reranker (within the latency budget)
5. Context window size and neighbouring chunks
6. Condensation strategy for multi-turn questions
7. Generator comparison (local models vs Gemini)
8. Inline `[n]` citations, validated after generation, with a `grounded` flag

**Done when:** the README has a before/after table for every step, with honest numbers, including steps that didn't help. (Until the phase 8 rewrite, "the README" is `eval/README.md`.)

### Phase 5 — Product backend *(complete, 2026-11-28: plan `docs/superpowers/plans/2026-11-27-phase-5-product-backend.md`, checks in `eval/README.md`)*
- Streaming answers over SSE (`retrieval`, `token`, `citations`, `done`, `error` events)
- Chat threads (several per project)
- Sources: crawl a whole site from its sitemap (robots.txt respected, page cap), Git repo ingestion, Markdown uploads, scheduled re-sync that skips unchanged pages by content hash
- Query traces stored per answer; thumbs up/down feedback (bad answers feed the eval set)
- OpenAPI schema cleaned up for type generation

**Done when:** every API the new frontend needs exists, is typed and is tested.

### Phase 6 — Frontend rebuild (using your frontend skills) *(complete 2026-11-29: plan `docs/superpowers/plans/2026-11-29-phase-6-frontend.md`)*
After phase 5, so the UI is built against stable contracts.
- Design system, landing page, sign-in
- Workspace: sources panel with live ingestion progress, streaming chat, citation chips that open the exact source passage
- **Retrieval inspector:** the real pipeline trace per answer (candidates, ranks, rerank scores, timings), replacing v1's fake trace
- Eval dashboard page showing the committed results
- Typed API client generated from OpenAPI; empty, loading and error states; accessibility; mobile layout
- Vitest component tests + one Playwright smoke test

### Phase 7 — Enterprise depth *(complete 2026-12-02: plan `docs/superpowers/plans/2026-12-01-phase-7-enterprise.md`, spike `docs/spikes/2026-12-01-phase-7.md`; per-document access control stayed out of scope)*
- Clerk Organizations: org-owned projects, admin/member roles
- MCP server (`/mcp`) exposing project search and document fetch, authenticated with hashed, scoped, revocable personal API tokens
- OpenTelemetry traces and metrics; audit log of admin actions
- Stretch: per-document access control enforced as a Pinecone metadata filter

### Phase 8 — Ship *(split by the user on 2026-12-05: 8a gets everything ready without the deploy and the merge; 8b does those later. Plan `docs/superpowers/plans/2026-12-05-phase-8-ship.md`, design `docs/superpowers/specs/2026-12-05-phase-8-ship-design.md`)*

#### 8a — Ready to ship (no deploy, no merge)
- The hosted site is the whole app (D36): `HOSTED_MODE` turns on daily question caps, per-person project and document limits, and a notice of where documents go; it is off by default, so the self-run setup is unchanged
- A "Try it with sample docs" button (the HTTPX docs as a Git source in the visitor's own workspace) replaces the seeded read-only demo workspace
- A busy or out-of-quota LLM gets its own plain error
- `GET /api/health`, models loaded at start-up, and a frontend that waits for a sleeping backend ("waking up", then "offline")
- Production compose with Caddy (TLS, request-body limit) and MongoDB with search bundled, so Atlas M0 is needed only for the Hugging Face fallback; pinned base image, dependency lock, an x86 image build in CI next to the local ARM build
- Deploy guide (`docs/deploy.md`) and the README rewrite: architecture diagram, eval table, "run it privately with one command" (the demo GIF was dropped by the user)

#### 8b — Deploy and merge (later, when a host exists)
- Deploy, as described in `docs/deploy.md`:
  - API, worker, beat, Redis, MongoDB with search and Caddy on an Oracle Always Free ARM VM (waiting on capacity); a Hugging Face Space through v1's Gradio route is the accepted fallback
  - Pinecone serverless free tier
  - Gemma 4 on the free Gemini API as the hosted LLM
  - frontend on Vercel (`*.vercel.app`); Clerk stays a development instance
- After the first push: confirm the x86 image build in CI; after the deploy: see a real Clerk `user.deleted` event arrive
- Merge `revamp` into main; clean up the old "bypass" commit messages on main (needs a force push — your call then)
