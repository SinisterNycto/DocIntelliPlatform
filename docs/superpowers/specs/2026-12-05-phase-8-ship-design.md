# Phase 8 — Ship (without the deploy): design

Status: for the user's approval, 2026-12-05. Branch `revamp`, worktree `.claude/worktrees/phase-5`.

## 1. Intent

DocIntelli is a resume project. Phase 8 makes v2 ready to be put online and shown: the full app, usable by anyone who signs in, with a one-click way to try it on sample docs; a production setup that runs on whichever free host becomes available; and a README that explains what was built and how well it works.

**Deferred by the user (2026-12-04/05):**
- **The deploy itself.** The user is trying to get an Oracle Always Free ARM VM (capacity has been full). If that fails, a Hugging Face Space is the accepted fallback, using the same Gradio/ZeroGPU route as v1's running Space (`swastiknegi/docintelli-backend`), accepting that it sleeps after 48 h idle and takes about a minute to wake. Docker Spaces need a paid plan and are out.
- **Anything touching `main`:** no merge of `revamp`, no push, no history clean-up. `main` and the v1 Space keep working as they are.

**Decided by the user:**
- The live site (later) is the **whole app**: signed-in visitors can create projects and add their own sources. Frontend on Vercel (`*.vercel.app`, no own domain).
- Clerk stays a development instance; its "Development mode" banner is accepted.
- Nothing paid.
- **A "Try it with sample docs" button**, not a shared demo project (decided after weighing both, see §2).

### Goals
1. **Sample-docs button:** a signed-in visitor with an empty workspace gets a first answer in about a minute with one click.
2. **Safe to host publicly:** limits that keep one visitor from exhausting the free Gemini quota, the database or Pinecone; a plain notice of where documents go on the hosted site; clear messages when a limit or the LLM provider says no.
3. **Production readiness, host-agnostic:** the phase 7 carry-overs, a production compose file, ARM and x86 images, and a frontend that handles a sleeping or missing backend.
4. **README rewrite** on `revamp`: what it is, architecture diagram, eval table, demo GIF, run it privately with one command.

### Non-goals
- Deploying anywhere; Atlas, Oracle or Hugging Face setup.
- Merging into `main`, pushing, force-pushing.
- A public no-sign-in live demo (the landing's recorded answer covers visitors who don't sign in).
- Changing retrieval, models or the eval.

### Anti-goals
- One visitor able to use up the shared free quota or storage for everyone.
- A hosted site that sends visitors' documents to Gemini without telling them.
- Raw provider errors (429/503 from Gemini) reaching the user as unexplained failures.
- Scores or version comparisons coming back into the app or landing (user decision from phase 6). They belong in the README only.
- Changing how the private, self-run setup behaves: every new limit and notice is off unless the hosted setting is on.

## 2. Approaches

### Getting a signed-in visitor to a first answer
1. **"Try it with sample docs" button** (picked). On an empty Projects page, one click creates a project in the visitor's own workspace and adds the HTTPX docs as a Git source. They watch ingestion and can ask within about a minute. No new permission model; visitors cannot affect each other. Cost: a short wait and about 20 pages of vectors per visitor who clicks it.
2. **A shared read-only demo project** (first picked, then dropped by the user once the live site became the full app): instant, but adds a per-project permission model, a shared object strangers use, and more code and tests.
3. **Neither:** the empty state only explains how to add a source. Many recruiters would not know what to paste.

Earlier-dropped variants: copying a pre-ingested project into each new workspace (re-ingests for every sign-up anyway); a shared Clerk organization (users see each other).

### Hosting (decided earlier in the conversation, recorded here)
- Oracle Always Free ARM VM with Docker Compose and Caddy: first choice, waiting on capacity.
- Hugging Face Space through v1's Gradio/ZeroGPU route: fallback. Docker Spaces need PRO.
- Free 512 MB to 1 GB hosts (Render, Koyeb, e2-micro, t3.micro, B1s): cannot hold the in-process embedder and reranker.

## 3. Sample-docs button

- **Where:** the Projects page when the active workspace has no projects, as the main action beside "New project". In an organization workspace it shows only to someone who can manage (members can't create projects). Not shown once the workspace has any project.
- **What it does, frontend only, through the existing API:** create a project ("HTTPX docs (sample)", one-line description) and add a Git source for `encode/httpx`, ref `7cff5f79bc78649bbcd3fd9aa7a74c86e0f63016` (the commit the eval corpus was snapshotted from), path `docs`. Then open that project's Sources view so ingestion progress is visible. Pinning the commit keeps the content stable and matches the eval corpus; the Git source path (D26) is the one already smoke-tested on this repo in phase 5.
- **Suggested first questions:** once the project has ready documents and no threads, the chat shows two or three example questions about HTTPX as clickable suggestions.
- **Failure:** if the project is created but the source fails, the user lands in the project with the normal source error (no silent half state); clicking again on a non-empty workspace is not possible, so no duplicates from double clicks (button disabled while the requests run).
- **Licence:** HTTPX docs are BSD-3-Clause; the notice already ships as `frontend/public/licenses/httpx.txt`.
- **Measured once on the local stack:** click to first answerable state, recorded in the README.

## 4. Hosting safety (`HOSTED_MODE`)

One setting, `HOSTED_MODE` (default `false`). Everything in this section applies only when it is `true`; the private self-run setup is unchanged.

- **Question caps:** per user per UTC day (`HOSTED_QUESTIONS_PER_USER_PER_DAY`, default 30) and across all users per UTC day (`HOSTED_QUESTIONS_PER_DAY`, default 500), counted in Redis. Reaching either answers sending a message with **429**, `Retry-After` until the next UTC midnight and a plain message ("Today's question limit for the hosted demo is reached. Try again tomorrow, or run DocIntelli yourself."). Defaults are sized for Gemma 4's free quota (14.4K requests/day, 30/min); a follow-up question can cost two LLM calls (condensation), which the defaults allow for.
- **Ingest limits:** per user, `HOSTED_MAX_PROJECTS_PER_USER` (default 3) and a cap on stored documents per user (`HOSTED_MAX_DOCUMENTS_PER_USER`, default 200), on top of the existing per-source page cap and upload size limit. Over the limit is a 400 with a plain message. This bounds MongoDB and Pinecone growth.
- **Provider errors:** when Gemini answers 429 (quota) or 503 (overloaded) after its retries, the SSE `error` event carries a stable code and the plain message "The language model is busy right now. Try again in a minute." The frontend shows it instead of a generic error. This mapping applies in every mode (it is just a better error); only the wording mentions "hosted demo" when `HOSTED_MODE` is on.
- **Notice:** where a source is added or a file uploaded, one line: "On this hosted demo, your documents are stored on the demo server and passages are sent to Google's Gemini to write answers. Run DocIntelli yourself to keep them private." The frontend learns the mode from the API (a field on the existing workspace response or the health response), never from a build flag, so the same frontend build works against both.
- **Demo LLM:** Gemma 4 (`gemma-4-26b-a4b-it`) via the existing Gemini provider; set in the production env example, not hard-coded.
- **Docs:** `docs/architecture.md` §8 "Demo profile" column rewritten to say what the hosted site really holds (visitors' own documents, not only public samples) and a new decision (D36: full app on the hosted site with `HOSTED_MODE` limits; sample-docs button over a shared demo project). `docs/security.md` gains the hosted limits and their residual risk (they fail open with Redis down, like the existing limiter).

## 5. Production readiness (host-agnostic)

- **Phase 7 carry-overs:** `HF_HUB_DISABLE_XET=1` in the Dockerfile; load the embedder and reranker during API start-up (and the embedder when a worker process starts) so the first question after a restart does not time out; a start-up warning in production when `MCP_ALLOWED_HOSTS` is empty; add `data/` to `backend/.dockerignore`.
- **Health endpoint:** `GET /api/health`, no auth, cheap, reports ready only once models are loaded. Used by the frontend and by compose healthchecks.
- **Frontend with a sleeping or missing backend:** the signed-in app checks health first. While the backend does not answer, it shows "Waking up the live demo, this can take a minute" and keeps retrying for a bounded time, then "The live demo is offline right now", with the landing still fully usable. A production build without `VITE_API_URL` fails at build time instead of calling its own origin (the e2e mode keeps its stub).
- **Production compose** (`docker-compose.prod.yml`): api (no `--reload`), worker (`WORKER_CONCURRENCY=1` default for small hosts), beat, Redis, MongoDB with search (the same `mongodb-atlas-local` image as the dev stack, so hybrid retrieval works and Atlas M0 limits don't apply), and Caddy for TLS with the site address from the environment (a free name such as sslip.io works). `MONGODB_URI` can point at Atlas instead (for the Hugging Face fallback), in which case the bundled MongoDB is not started (a compose profile). `RETRIEVAL_MODE=hybrid` by default. No published database ports; a request body limit in Caddy matching `MAX_UPLOAD_MB` (phase 1 open item); `HOSTED_MODE=true` in the production env example. An env example lists every required setting without values.
- **Architectures:** the image must build on `linux/arm64` (Oracle) and `linux/amd64` (Hugging Face). The local Mac build covers ARM. A CI job builds the backend image on GitHub's x86 runner without pushing it; it stays **unverified until `revamp` is pushed** (no push in this phase), recorded as open. No emulated local x86 build (hours on the external USB drive).
- **Small open items folded in:** 500 responses carry CORS headers (phase 5 open item); pin the Python base image to a patch release; a dependency lock file for the backend (phase 1 deferred it to phase 8).
- **Hugging Face fallback is documented, not built:** a short deploy-notes section describes how the same image would run as a Gradio Space (one process launching api, worker, beat and Redis, MongoDB on Atlas). No Space is created.

## 6. README (on `revamp`)

- What it is and the privacy pitch (from `docs/roadmap.md`), with the honest limits (embeddings are partially invertible, Clerk sees emails, MCP clients see what they read, the hosted demo uses Gemini).
- Architecture diagram as Mermaid (renders on GitHub, no image to maintain).
- Eval table: v1 baseline against phase 4's full run (same Gemma 4 generator and judge, so the comparison is fair), plus phase 7's retrieval-only numbers; how they were measured and their limits (judge not hand-checked, small question set); the streaming run's TTFT miss stated plainly.
- Demo GIF: recorded from the real local stack (sign in, click the sample-docs button, watch ingestion, ask, click a citation). Sign-in needs the user in the browser.
- "Run it privately with one command": the existing compose stack with local Ollama.
- Links: live site placeholder until the deploy, docs, licence.
- `docs/roadmap.md` records phase 8 as split: done without the deploy and merge, which come later.

## 7. Verification
- Backend, tests first: `HOSTED_MODE` off changes nothing; both question caps and their 429 with `Retry-After`; ingest limits; provider 429/503 mapped to the SSE error code; health readiness; CORS on 500; the MCP host warning. Full suite, ruff, pip-audit, licence check.
- `make openapi` and regenerated frontend types (D30).
- Frontend unit tests: the sample-docs button (shown only when empty and allowed, disabled while running, the two requests and the navigation, the half-failure case), suggested questions, the notice in hosted mode only, limit and busy messages, waking and offline states, the build-time `VITE_API_URL` check; lint, build, e2e.
- Real stack once: click the button with real Clerk sign-in, time it to the first answer, ask a suggested question, check the notice with `HOSTED_MODE=true`.
- Production compose brought up locally and the health check passing.

## 8. Calls made by the designer (check these)
- Gemma 4 as the hosted model; the default cap numbers.
- Bundled MongoDB with search in the production compose, Atlas optional.
- x86 build left unverified until a push.
- Eval table rows (v1 vs phase 4 full run, plus phase 7 retrieval).
- The HTTPX repo pinned at the eval corpus commit, docs folder only.
- `HOSTED_MODE` as one switch for all hosted-only behaviour.

## 9. Left to the builder
- Module and function names, exact Redis keys, error code strings.
- Where the frontend reads the hosted flag from (workspace or health response).
- Health check retry timing in the frontend.
- The example questions' wording.
- The lock file tool (must be MIT/BSD/Apache).
- GIF tooling (no AGPL tools; ffmpeg as an external program is fine).
- Exact README wording and order.
