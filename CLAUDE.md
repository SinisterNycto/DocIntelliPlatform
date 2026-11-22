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
| 2 Eval suite + v1 baseline | **complete** (2026-11-22) | plan: `docs/superpowers/plans/2026-11-21-phase-2-eval.md`; harness and docs in `eval/`; baselines in `eval/results/v1/` (Gemma 4 answers + Gemma 4 judge: recall@5 0.91, MRR 0.73, correctness 0.83, faithfulness 0.97, refusal accuracy 1.00, false refusals 15%) and `eval/results/v1-retrieval/` (no LLM); merged into `revamp`; 243 eval + 117 backend tests, ruff clean; judge was **not** hand-checked |
| 3 Data layer & privacy | **in progress** | plan: `docs/superpowers/plans/2026-11-22-phase-3-data-layer.md`; spikes: `docs/spikes/2026-11-22-phase-3.md`; tasks 1–11 done on branch `claude/phase-3-446a87` (worktree `.claude/worktrees/phase-3-446a87`, own venv `backend/.venv`); 247 backend + 245 eval tests |
| 4 Retrieval quality | not started | |
| 5 Product backend | not started | |
| 6 Frontend rebuild | not started | the user has frontend design skills installed; use them |
| 7 Enterprise depth | not started | |
| 8 Ship | not started | |

**Next action:** resume phase 3 at **Task 12** (dependency cleanup + license gate), then 13 (compose/mongot/Ollama smoke), 14 (eval rerun + privacy check), 15 (docs), then the final whole-branch review. Work in the worktree above; the execution ledger with every ruling so far is `.superpowers/sdd/2026-11-22-phase-3-data-layer/progress.md` (gitignored, in the worktree). LangChain stays behind the ports (D6, user decision); default local model `llama3.1:8b`; Ollama not installed yet. Optional cleanup of phase 2 leftovers (ask the user first): `make eval-teardown`, then delete the worktree `.claude/worktrees/nifty-hamilton-14ea94` and the branches `phase-2-eval` and `claude/nifty-hamilton-14ea94`.

### Phase 2 notes
- **Free-tier LLM limits drive the baseline.** The user's free Gemini key allows only 20 requests/day for `gemini-2.5-flash` (one run needs ~385). The baseline answers and judges with `gemma-4-26b-a4b-it` (30 req/min, 16K tokens/min, 14.4K req/day). v1's model is now the `LLM_MODEL` setting (default unchanged); `make eval-up` sets it from `GEN_MODEL`, the judge uses `JUDGE_MODEL`, and both names are recorded in `meta.json`. The user wants no paid services. Phase 3's local Ollama model removes the quota problem.
- **The judge is the generator** (self-preference bias) and was not hand-checked (the user skipped it; `make eval-spotcheck` + `make eval-agreement` still work). An informal read of the 20 sampled rows found the judge's labels right, but they were mostly clear-cut.
- **What v1 is weak at (phase 4 targets):** RFC 9110 recall@5 0.78 and 36% false refusals; multi-hop recall@5 0.72; multi-turn correctness 0.67 with 33% false refusals. Citation precision is unreliable because v1 lists the sources of every retrieved chunk, and the RFC is a single document (always 1.0).
- v1 bug found while building the eval (keep for phase 4): `send_message` stores the user message before loading history, so every turn runs the condensation LLM call and the question appears twice in the prompt.
- Eval token, `/search`, chat `contexts` and `DELETE /api/chat/project/{id}` were added to the API for the black-box harness.
- Harness extras beyond the plan: `run --resume` (keeps error-free records, re-asks the rest), `run --retrieval-only` (search only, no LLM), chat pacing (`EVAL_CHAT_RPM`, default 5), judge calls go through Gemini `v1beta` (JSON schema output is not enabled on `v1`).
- The eval projects stay in Pinecone `docintelli-eval` and MongoDB (ids in `eval/.state.json`, gitignored) so reruns skip setup; `make eval-teardown` deletes them, `make eval-down` stops the stack.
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
