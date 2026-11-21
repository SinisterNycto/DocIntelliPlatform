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
- **Never credit Claude in git:** no `Co-Authored-By` trailer, no "generated with" lines in commits or PRs. Check with `git log --format=%B | grep -i claude` (expect no output).
- Tests first (TDD); verify before claiming anything is done.

## Status
| Phase | State | Notes |
|---|---|---|
| 1 Security & foundations | in progress | plan: `docs/superpowers/plans/2026-11-21-phase-1-security.md` |
| 2 Eval suite + v1 baseline | not started | |
| 3 Data layer & privacy | not started | |
| 4 Retrieval quality | not started | |
| 5 Product backend | not started | |
| 6 Frontend rebuild | not started | the user has frontend design skills installed; use them |
| 7 Enterprise depth | not started | |
| 8 Ship | not started | |

**Next action:** continue phase 1 from the first unchecked task in its plan.

## Environment
- macOS arm64, 16 GB RAM, Python 3.13 (no 3.11/3.12 installed), Docker Desktop (needed for tests).
- Backend: `cd backend && .venv/bin/pytest -q`. Tests use testcontainers (real MongoDB 8.2 + Redis 7); Pinecone, LLMs and embedding models are always faked.
- Frontend: `cd frontend && npm run build && npm run lint`.
- `backend/.env` holds the user's real keys. Never print it, never commit it, never call real Pinecone/Gemini/Clerk from tests.
- Ollama (phase 3+) runs natively on the host, not in Docker (no GPU in Docker on Mac).
- License: MIT. Every new dependency must be MIT/BSD/Apache-compatible (no AGPL/GPL).
