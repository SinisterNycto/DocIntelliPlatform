# DocIntelli

A privacy-first documentation assistant. You add documentation (web pages, a whole site from its sitemap, a Git repository, PDF, Markdown or text files), and DocIntelli answers questions about it with citations to the exact passages it used. When the documents do not hold the answer, it says so instead of guessing.

Document text stays on infrastructure you run: MongoDB holds the text, Pinecone holds only vectors and opaque IDs, and the language model runs locally (Ollama) by default. Retrieval and answer quality are measured by a committed eval suite, so every change from v1 to v2 has before and after numbers.

**Live site:** [doc-intelli-platform.vercel.app](https://doc-intelli-platform.vercel.app). It is a hosted demo with daily limits that answers with Gemini, so documents you add there are stored on the demo server. To keep them private, [run it yourself](#run-it-privately-with-one-command).

## What it does

- **Sources:** single web pages, whole sites from a sitemap (robots.txt respected, page cap), public Git repositories, and uploads (PDF, Markdown, text). Sources can re-sync on a schedule and skip pages whose content has not changed.
- **Ingestion you can watch:** every document moves through a visible state machine (queued, fetching, parsing, embedding, indexing, then ready or failed).
- **Streaming answers with citations:** answers stream over server-sent events, and each `[n]` marker opens the passage it cites. Citations are checked after generation; an answer without a valid citation is marked as not grounded.
- **Hybrid retrieval:** dense vectors (MiniLM) and BM25 full-text search (MongoDB's mongot), fused and then reranked by a cross-encoder.
- **Threads, feedback and traces:** several chat threads per project, thumbs up and down (bad answers can become eval items), and a stored trace of every answer (candidates, ranks, timings, models).
- **Workspaces:** personal projects, and organization projects with admin and member roles (Clerk Organizations).
- **MCP server:** `/mcp` lets MCP clients (coding assistants and editors) search a project and read its documents with a scoped, expiring, revocable access token. Read-only.
- **Operations:** idempotent ingestion, a reconciler that finishes interrupted deletes, an audit log of admin actions, and opt-in OpenTelemetry traces and metrics.
- **Try it with sample docs:** on an empty workspace, one click creates a project from the HTTPX documentation (pinned to the commit the eval uses) and suggests first questions.

## Where your data goes

| Data | Running it yourself (default) | The hosted demo |
|---|---|---|
| Document text, URLs and titles | Your MongoDB | MongoDB on the demo server |
| Embeddings and query vectors | Pinecone (vectors and opaque IDs only, no text) | same |
| Questions and retrieved passages | Your local LLM (Ollama) | Google's Gemini API (Gemma 4, with Gemini 3.5 Flash Lite as a backup; free tier) |
| Sign-in identity (email) | Clerk | Clerk |
| Text read through MCP | The tool you connect, and its model | same |
| Traces and metrics | Nowhere, unless you turn on OpenTelemetry and point it at your own collector | same |

What this does **not** promise:

- **Embeddings are partially invertible.** Research such as vec2text recovers text from some embedding models, so Pinecone holds data derived from your documents, not nothing. For an air-gapped setup, the vector index sits behind one interface and can be swapped for a self-hosted one.
- **Clerk sees users' email addresses.** Sign-in goes through Clerk in both setups.
- **MCP clients see what they read.** Passages and documents returned to a connected tool go to that tool and its model, outside DocIntelli's control. The token screen says so.
- **The hosted demo uses Gemini.** On the hosted site, passages are sent to Google's Gemini to write answers, and Google's terms for the unpaid API let it use what it receives to improve its products. The app says this where documents are added. Run DocIntelli yourself to keep documents private.

The full privacy model is in [`docs/architecture.md`](docs/architecture.md) (§8) and the threat model in [`docs/security.md`](docs/security.md).

## Architecture

```mermaid
flowchart LR
  Browser["Browser"] --> FE["Frontend: React and Vite, on Vercel when hosted"]
  FE -- "Clerk session token, answers over SSE" --> API["API: FastAPI with the embedder and reranker in process"]
  Clerk["Clerk"] -. "signing keys" .-> API
  Tool["MCP client"] -- "access token" --> API
  API --> Mongo[("MongoDB: text, threads, traces, full-text search")]
  API -- "query vector" --> Pinecone[("Pinecone: vectors and IDs only")]
  API -- "question and passages" --> LLM["LLM: Ollama locally, Gemini on the hosted demo"]
  API --> Redis[("Redis: task broker, rate limits")]
  Worker["Celery worker and beat"] --> Redis
  Worker --> Mongo
  Worker -- "vectors" --> Pinecone
  Worker -- "fetch" --> Web["Doc sites and Git repositories"]
```

| Part | What it does |
|---|---|
| **API** (FastAPI) | Auth, workspaces and roles, rate limits, the query pipeline and its answer stream, access tokens, the audit log and the MCP server. The MiniLM embedder and the `ms-marco-MiniLM-L-6-v2` cross-encoder run in this process. |
| **Worker** (Celery, with beat) | Fetching, parsing, chunking and embedding; deletes; daily or weekly source syncs (beat checks every 15 minutes for sources that are due) and an hourly reconciler. |
| **MongoDB** (with mongot) | System of record: projects, documents, chunk text, threads, messages, traces, tokens, audit log. BM25 full-text search for the lexical half of hybrid retrieval. |
| **Pinecone** | Dense vector search, one namespace per project. Holds vectors and opaque IDs only. |
| **Redis** | Celery broker and rate-limit counters. |
| **LLM** | Any OpenAI-compatible server; Ollama on the host by default (`llama3.1:8b`). Gemini for the hosted demo. |
| **Clerk** | Users, organizations and roles. |

One chat turn: the question (rewritten into a standalone question when it follows earlier turns) is embedded and searched in Pinecone and in MongoDB's full-text index at the same time; the results are fused, the top candidates reranked, and the best five passages go to the LLM with instructions to cite them. The answer streams to the browser, its citations are validated, and the message and its trace are stored. Design, data model and the decision log: [`docs/architecture.md`](docs/architecture.md).

**Stack:** Python 3.13, FastAPI, Celery, PyMongo (async), sentence-transformers, docling, trafilatura, LangChain (behind the app's own interfaces), React, TypeScript, Vite, Tailwind, React Query, Clerk, Docker Compose, GitHub Actions.

## How well it works

<!--
Every number in this section is copied from committed eval files:
- v1:                       eval/results/v1/summary.json (and results.md, meta.json)
- v2, phase 4, Gemma 4:     eval/results/v2-phase4/summary.json (and results.md, meta.json)
- v2, phase 4, llama3.1:8b: eval/results/v2-phase4-gen-llama3.1-8b/summary.json (and results.md)
- v2, phase 7, retrieval:   eval/results/v2-phase7-retrieval/summary.json (and results.md, meta.json)
- phase 4 retrieval only:   eval/results/v2-phase4-retrieval/summary.json (quoted in the notes below the table)
- streaming TTFT:           eval/results/v2-phase5-stream/summary.json (and results.md, meta.json)
- TTFT target:              docs/architecture.md §11
-->

A black-box harness asks the running API questions over HTTP, the way a client does ([`eval/README.md`](eval/README.md)). The question set has 90 hand-labelled questions over three corpora, 30 each: the HTTPX documentation, RFC 9110 (a 194-page PDF), and a handbook for a company invented for this eval, so no model can answer from memory. Each corpus has single-hop, multi-hop, unanswerable and multi-turn questions. Each question is labelled with evidence quotes from the source: retrieval metrics count whether those quotes are in the retrieved passages (no model involved); correctness and faithfulness are graded by an LLM judge.

| | v1 | v2, phase 4 | v2, phase 4, local model | v2, phase 7, retrieval only |
|---|---:|---:|---:|---:|
| Generator | Gemma 4 | Gemma 4 | llama3.1:8b | none |
| Questions (errors) | 90 (0) | 90 (5) | 90 (0) | 75 (0) |
| Recall@1 | 0.540 | 0.857 | 0.867 | 0.867 |
| Recall@5 | 0.907 | 0.964 | 0.967 | 0.967 |
| MRR | 0.732 | 0.948 | 0.951 | 0.951 |
| Context recall | 0.840 | 0.921 | 0.953 | – |
| Correctness | 0.827 | 0.957 | 0.867 | – |
| Faithfulness | 0.970 | 0.986 | 0.939 | – |
| Refusal accuracy (unanswerable) | 1.000 | 1.000 | 1.000 | – |
| False refusals (answerable) | 0.147 | 0.014 | 0.040 | – |
| Grounded (answers with a valid citation) | – | 0.986 | 0.958 | – |
| Chunk citation precision | – | 0.857 | 0.833 | – |
| Search p50, s | 1.31 | 1.12 | 1.89 | 0.74 |
| Whole answer p50 / p95, s | 10.01 / 18.67 | 6.81 / 15.98 | 11.32 / 20.03 | – |

Gemma 4 is `gemma-4-26b-a4b-it` on the free Gemini API; every judged column uses it as the judge. v2 changed chunking, added hybrid search and the reranker, fixed a v1 bug that put every question into the prompt twice, and added validated inline citations; [`eval/README.md`](eval/README.md) has the before and after numbers for each step, including the ones that did not help.

How to read it:

- **v1 against v2 phase 4 is a like-for-like comparison:** the same 90 questions, the same generator and the same judge. The phase 4 run is v2's full answer run with the hosted model.
- **The judge was not hand-checked**, and for the Gemma 4 columns it grades its own answers, so it may favour them. The local-model column is judged by a different model.
- **The question set is small**, and v2's settings were chosen on the same questions they are reported on, so the v2 numbers are optimistic. There is no held-out set yet.
- **5 multi-turn questions never got an answer in the phase 4 run** because Gemini's free tier kept answering 503. They count as errors and are left out of the answer metrics.
- **v1 had no inline citations** (it listed the source of every retrieved chunk), so it has no grounded rate or chunk citation precision.
- **Retrieval metrics are over the answerable questions** (75, minus any that errored). The phase 7 run is retrieval only, made after workspaces, MCP and telemetry were added; it matches phase 4's own retrieval-only run (recall@5 0.967, MRR 0.951).
- **The live site can answer with a model that is not in this table.** Gemma 4 on the free API is often overloaded, so `gemini-3.5-flash-lite` steps in; no eval run has been made with that model.
- **The local model is what the private setup uses by default.** It retrieves the same passages but writes less accurate answers than Gemma 4 and is slower on a laptop.
- **Search latency misses its target.** Most of it is the Pinecone round trip from this network; `docs/architecture.md` §11 asks for a retrieval p95 under 500 ms.
- **Time to first token misses its target.** In the streaming run (`v2-phase5-stream`: llama3.1:8b through Ollama on a MacBook Air, the 30 handbook questions), the first token arrived after 8.53 s at p50 and 12.30 s at p95, against a target of under 6 s at p95 for a local 8B model. The Mac was on battery in Low Power Mode, and the run was not repeated on mains power, so whether the target is met there is unknown.

## Run it privately with one command

Everything runs in Docker on your machine except the LLM, which runs natively through Ollama (Docker on macOS has no GPU access). Built and tested on an M-series Mac with 16 GB of memory.

**You need:**
- Docker Desktop (or Docker Engine with the Compose plugin)
- [Ollama](https://ollama.com) installed and running on the host (`brew install ollama` on macOS)
- A free [Pinecone](https://www.pinecone.io) API key (it stores vectors and opaque IDs only)
- A free [Clerk](https://clerk.com) application (a development instance is fine) for sign-in: its issuer (Frontend API) URL and its publishable key

**Set up once:**

```sh
ollama pull llama3.1:8b                         # about 5 GB
cp backend/.env.example backend/.env            # fill in PINECONE_API_KEY and CLERK_ISSUER_URL
cp frontend/.env.example frontend/.env.local    # fill in VITE_CLERK_PUBLISHABLE_KEY
```

**Start it:**

```sh
docker compose up -d --build
```

Then open http://localhost:5173 and sign in. The API is at http://localhost:8000 (`/api/health` answers `{"status":"ok"}` once the models are loaded). The first build takes a while: the embedder and the reranker are baked into the backend image.

Measured once on 2026-12-05 on an Apple M4 MacBook with 16 GB, with the local Docker Compose stack and llama3.1:8b on Ollama: after clicking "Try it with sample docs", the first HTTPX document was ready in about 15 seconds and all 23 in about 83 seconds. The first question then took 17.4 s to the first token and 26.3 s in total (the model was cold).

Notes:
- **Port 8000 in use?** Start with `BACKEND_PORT=8001 docker compose up -d --build` and set `VITE_API_URL=http://localhost:8001` in `frontend/.env.local`.
- **Another model:** set `LLM_MODEL` in `backend/.env` to any model Ollama has pulled. To answer with Gemini instead (questions and passages then go to Google), set `LLM_PROVIDER=gemini`, `GEMINI_API_KEY` and `LLM_MODEL`.
- **Deleting users and organizations:** Clerk's `user.deleted` and `organization.deleted` webhooks remove their data. Locally this needs `CLERK_WEBHOOK_SECRET` and a way for Clerk to reach your API; sign-in works without it.
- **Traces and metrics** (optional): `make observe` starts the stack with OpenTelemetry on, plus Jaeger (http://localhost:16686) and Prometheus (http://localhost:9090) bound to this machine; `make observe-down` stops them. Spans and metrics carry counts, durations, status codes and opaque IDs, never document text, queries or user names.
- **Stop:** `docker compose down` keeps your data; `docker compose down -v` deletes it.

To host it for other people (the public demo setup, with daily question caps and per-person limits), see [`docs/deploy.md`](docs/deploy.md).

## Development

Each block starts from the repository root. Local development installs `requirements.txt` and `requirements-dev.txt`; `requirements.lock` pins the Linux image and CI (its CPU-only torch builds have no macOS wheels), so it does not install on a Mac.

```sh
# backend (Python 3.13; the tests start MongoDB and Redis with testcontainers, so Docker must be running)
cd backend
python3.13 -m venv .venv && .venv/bin/pip install -r requirements.txt -r requirements-dev.txt
.venv/bin/pytest -q && .venv/bin/ruff check .
```

```sh
# frontend
cd frontend
npm ci && npm test && npm run lint
```

```sh
# eval harness tests (against a fake API; uses the backend's virtualenv)
cd eval
../backend/.venv/bin/pytest -q
```

Pinecone, LLMs and the embedding models are faked in tests. Running the eval itself against a stack: [`eval/README.md`](eval/README.md).

## Documentation

- [`docs/architecture.md`](docs/architecture.md): design, data model, flows, privacy model and the decision log
- [`docs/roadmap.md`](docs/roadmap.md): the eight phases of the v2 rebuild and what each delivered
- [`docs/security.md`](docs/security.md): threat model and known gaps
- [`docs/deploy.md`](docs/deploy.md): hosting the public demo
- [`eval/README.md`](eval/README.md): the eval suite, every result and how to run it
- [`docs/superpowers/plans/`](docs/superpowers/plans/): the plan for each phase

## Licence

[MIT](LICENSE). The HTTPX documentation used by the sample button and the eval is BSD-3-Clause ([notice](frontend/public/licenses/httpx.txt)).
