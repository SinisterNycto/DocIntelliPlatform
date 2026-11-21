# DocIntelli — notes for Claude

Privacy-first RAG documentation assistant. Being rebuilt as v2 on branch **`revamp`**. `main` is v1 and stays untouched until phase 8.

## Read these first
- `docs/roadmap.md` — the 8 phases, in order, with "done when" criteria
- `docs/architecture.md` — target design: data model, flows, interfaces, privacy model, decision log (D1–D16). Don't contradict a decision without raising it with the user.
- `docs/superpowers/plans/` — one detailed plan per phase (`YYYY-MM-DD-phase-N-*.md`)

## Workflow rules (from the user — always follow)
- Work on `revamp` only. Never commit to `main`. Never push without asking.
- **One phase per chat.** At a phase's start: if its plan doesn't exist yet, write it with the writing-plans skill, commit it, then execute task by task. At a phase's end: update **Status** below, commit, then **stop and ask the user before starting the next phase.**
- Commit as you go (at least once per task). Messages are **all lowercase**, conventional style (`fix(auth): ...`, `test: ...`, `docs: ...`).
- **Never credit Claude in git:** no `Co-Authored-By` trailer, no "generated with" lines in commits or PRs. Commit messages shouldn't mention Claude at all (say "session notes" for this file). Check with `git log --format=%B | grep -i claude` (expect no output).
- Tests first (TDD); verify before claiming anything is done.

## Status
| Phase | State | Notes |
|---|---|---|
| 1 Security & foundations | **complete** (2026-11-21) | plan: `docs/superpowers/plans/2026-11-21-phase-1-security.md`; threat model: `docs/security.md`; 94 tests, ruff, pip-audit and npm audit clean |
| 2 Eval suite + v1 baseline | **in progress** | plan: `docs/superpowers/plans/2026-11-21-phase-2-eval.md`; tasks 1–9 done on branch `phase-2-eval` (worktree `.claude/worktrees/nifty-hamilton-14ea94`); task 10 (real v1 baseline run) waits on the user: question review + `EVAL_AUTH_TOKEN` in `backend/.env` |
| 3 Data layer & privacy | not started | |
| 4 Retrieval quality | not started | |
| 5 Product backend | not started | |
| 6 Frontend rebuild | not started | the user has frontend design skills installed; use them |
| 7 Enterprise depth | not started | |
| 8 Ship | not started | |

**Next action:** finish phase 2 task 10 (see the plan): symlink the worktree's `backend/.env` to the main checkout's, `make eval-index`, `make eval-up`, smoke run, full `make eval LABEL=v1`, spot-check with the user, then fast-forward `revamp` to `phase-2-eval` (ask first).

### Phase 2 notes so far
- v1 bug found while building the eval (keep for phase 4): `send_message` stores the user message before loading history, so every turn runs the condensation LLM call and the question appears twice in the prompt.
- Eval token, `/search`, chat `contexts` and `DELETE /api/chat/project/{id}` were added to the API for the black-box harness.
- ruff 0.17 formats code blocks inside Markdown: `eval/ruff.toml` excludes `corpora/` so snapshots stay byte-identical.

### Carried over from phase 1
- Deferred to phase 3: delete-by-source can collide on duplicate filenames; Celery `.delay()` blocks inside async handlers; real Gemini/Pinecone calls on LangChain 1.x were never exercised by tests (only fakes).
- Rate limiter fails open; while Redis is down, each request can wait up to 1 s on the Redis timeout.
- No dependency lock file yet (phase 8). Upload size cap applies after Starlette spools the body (proxy limit in phase 8).
- Pin celery's broker client directly (`redis>=6.4,<9`), not via `celery[redis]`: that extra hard-pins `packaging==26.3`, which conflicts with the Pinecone SDK's plugin.
- Port 8000 on the user's machine is often taken by another project's container; use another host port for local checks instead of stopping it.

## Environment
- macOS arm64, 16 GB RAM, Python 3.13 (no 3.11/3.12 installed), Docker Desktop (needed for tests).
- Backend: `cd backend && .venv/bin/pytest -q`. Tests use testcontainers (real MongoDB 8.2 + Redis 7); Pinecone, LLMs and embedding models are always faked.
- Frontend: `cd frontend && npm run build && npm run lint`.
- `backend/.env` holds the user's real keys. Never print it, never commit it, never call real Pinecone/Gemini/Clerk from tests.
- Config (phase 1): `ENV` (development|production), `CORS_ORIGINS` and `CLERK_AUTHORIZED_PARTIES` (comma-separated; default to the Vite dev server in development, required in production along with `CLERK_ISSUER_URL` and `CLERK_WEBHOOK_SECRET`), `UPLOAD_DIR`, `MAX_UPLOAD_MB`. `FRONTEND_URL` is no longer used.
- Ollama (phase 3+) runs natively on the host, not in Docker (no GPU in Docker on Mac).
- License: MIT. Every new dependency must be MIT/BSD/Apache-compatible (no AGPL/GPL).
