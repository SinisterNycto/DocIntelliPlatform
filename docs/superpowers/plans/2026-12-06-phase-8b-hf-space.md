# Phase 8b — Hugging Face Space deploy: implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Put v2 live: the backend on a new free Hugging Face Space (`swastiknegi/docintelli-v2`, ZeroGPU, Gradio SDK), the frontend on Vercel.

**Architecture:** A `space/` folder holds a one-process launcher (`app.py`), a Python 3.12 lock and the Space's metadata. `make space-stage` assembles `backend/` plus `space/` into a folder that `make space-push` uploads to the Space. MongoDB is Atlas M0; everything else is unchanged from `docker-compose.prod.yml`, which stays the primary route.

**Tech Stack:** Python 3.12 on the Space (3.13 everywhere else), Gradio + `spaces` (ZeroGPU), uv for the lock, `hf` CLI (from `huggingface_hub`) for the upload, Vercel.

**Spec:** `docs/superpowers/specs/2026-12-06-phase-8b-hf-space-design.md` (and `docs/deploy.md` §2, which it replaces).

## Global Constraints
- Work on `revamp` only. Commit messages all lowercase, conventional; never credit Claude, no `Co-Authored-By`.
- Never push `revamp` without the user's explicit OK; never touch `main` or v1's Space `swastiknegi/docintelli-backend`.
- Ask before creating or changing anything on Hugging Face, Atlas, Vercel or Clerk. The user types every key, password and secret; never print `backend/.env` or `frontend/.env.local`.
- Nothing paid. New dependencies MIT/BSD/Apache-compatible.
- `docker-compose.prod.yml`, `backend/Dockerfile` and `backend/requirements.lock` stay unchanged.

## Review Focus
1. A child process (worker, beat, Redis, uvicorn) dies after start-up: the launcher must exit non-zero so the Space restarts, not keep serving a half-dead app. Test in Task 1.
2. The staged upload must never contain secrets or local junk (`.env`, `.venv`, `data/`, `tests/`, `__pycache__`). Test in Task 3.
3. `UPLOAD_DIR` and the docling model path must point at writable local disk on the Space (`/data` does not exist on a free Space). Test in Task 1.
4. `space/requirements.txt` drifts from `backend/requirements.txt`: a check that it re-resolves byte for byte. Task 2.
5. The Gradio version pinned in the lock must equal the README's `sdk_version`, or the Space installs two Gradios. Test in Task 3.

---

### Task 1: The launcher `space/app.py`

**Files:**
- Create: `space/app.py`, `space/tests/test_app.py`

**Interfaces:**
- Produces: `space_env(environ: Mapping[str, str]) -> dict[str, str]` (defaults applied with environ winning); `child_commands() -> list[tuple[str, list[str]]]` (name, argv, run from `backend/`); `supervise(procs: list[tuple[str, subprocess.Popen]], poll_s: float = 2.0) -> int` (returns the exit code of the first child to exit); `main() -> None`.

- [ ] **Step 1: Write the failing tests** (run with `backend/.venv/bin/pytest space/tests -q`; `app.py` must import without `gradio` or `spaces` installed, so those imports live inside `main()`):
  - `test_space_env_defaults`: `space_env({})` has `UPLOAD_DIR == "/tmp/docintelli/uploads"`, `DOCLING_ARTIFACTS_PATH == "/tmp/docintelli/docling-models"`, `HF_HUB_DISABLE_XET == "1"`, `REDIS_URL == "redis://localhost:6379/0"`, `CELERY_BROKER_URL`/`CELERY_RESULT_BACKEND` pointing at that Redis (check the exact setting names in `backend/app/core/config.py`).
  - `test_space_env_keeps_secrets_set`: `space_env({"UPLOAD_DIR": "/x"})["UPLOAD_DIR"] == "/x"`.
  - `test_child_commands`: names are `["redis", "worker", "beat", "api"]`; worker argv contains `-Q`, `ingest,maintenance`, `--concurrency=1`, `--max-tasks-per-child=10`; beat uses `--schedule /tmp/celerybeat-schedule`; api is `uvicorn app.main:app --host 0.0.0.0 --port 7860`; redis runs in the foreground (no `--daemonize yes`) bound to `127.0.0.1` with `--save "" --appendonly no`.
  - `test_supervise_returns_first_exit`: two `Popen`s of `python -c` (one sleeps 30 s, one exits 3) → `supervise` returns 3 and the sleeper is terminated.
- [ ] **Step 2:** Run; expect import failure.
- [ ] **Step 3: Implement.** `main()`: apply `space_env` to `os.environ`; create the upload dir; download docling models (`docling-tools models download layout tableformer -o $DOCLING_ARTIFACTS_PATH`, skip if the folder exists, retry 3 times); start Redis and wait for `redis-cli ping`; start worker and beat; define a `@spaces.GPU` no-op and launch a placeholder `gr.Interface` on `127.0.0.1:7861` with `prevent_thread_lock=True` (as v1's `app.py` on `main`); start uvicorn; `sys.exit(supervise(...))`. Children get SIGTERM, then SIGKILL after 10 s. Print one line per stage (no settings values).
- [ ] **Step 4:** Tests pass; `backend/.venv/bin/ruff check space && backend/.venv/bin/ruff format --check space` clean (add `space` to ruff's paths if needed).
- [ ] **Step 5:** `git commit -m "feat(space): one-process launcher for the hugging face space"`

### Task 2: The Python 3.12 lock

**Files:**
- Create: `space/requirements.in` (`-r ../backend/requirements.txt`, `gradio==<G>`, `spaces`), `space/requirements.txt` (generated), `space/packages.txt` (`redis-server`)
- Modify: `Makefile` (target `space-lock`), `.github/workflows/ci.yml` (one step in the `backend` job: re-run the space lock command and `git diff --exit-code space/requirements.txt`)

- [ ] **Step 1:** Pick `G`: the newest Gradio that resolves with the backend's pins on Python 3.12 and that ZeroGPU supports (Hub docs say Gradio 4+). Record why in a comment at the top of `requirements.in`.
- [ ] **Step 2:** `make space-lock` runs `uv pip compile space/requirements.in --python-version 3.12 --python-platform x86_64-manylinux_2_28 --index-strategy unsafe-best-match --emit-index-url -o space/requirements.txt`, seeded from `backend/requirements.lock` so shared packages keep the same pins (copy it to the output first when the output does not exist). Run it; expect success and `torch==2.15.0+cpu`.
- [ ] **Step 3:** Licences: no Python 3.12 is installed locally, so the lock can't be installed and gated here; list the packages new to this lock versus `backend/requirements.lock` and check each one's licence on PyPI; any GPL/AGPL stops the task. Write the list in the commit body.
- [ ] **Step 4:** `git commit -m "build(space): python 3.12 lock with gradio and spaces"`

### Task 3: Staging and upload

**Files:**
- Create: `space/README.md` (front matter: `title: DocIntelli v2`, `sdk: gradio`, `sdk_version: <G>`, `python_version: "3.12"`, `app_file: app.py`, `pinned: false`, `license: mit`; body: one paragraph saying it is the backend of DocIntelli and linking the repository), `space/stage.sh`, `space/tests/test_stage.py`
- Modify: `Makefile` (targets `space-stage`, `space-push`)

**Interfaces:**
- Produces: `space/stage.sh <out_dir>` writes `app.py`, `requirements.txt`, `packages.txt`, `README.md` at the root and `backend/` holding only `app/` (the code the API and worker import; no `scripts/`, tests or data). `make space-push` = `space-stage` into `space/.stage` (gitignored) then `hf upload swastiknegi/docintelli-v2 space/.stage . --repo-type space --delete "*"`.

- [ ] **Step 1: Failing tests** (`test_stage.py` runs the script into `tmp_path`): root has exactly those four files plus `backend/`; `backend/app/main.py` exists; no path in the tree matches `.env*`, `.venv`, `data`, `tests`, `__pycache__`, `*.pyc`; the README's `sdk_version` equals the `gradio==` pin in `requirements.txt`.
- [ ] **Step 2:** Run; fail. **Step 3:** Implement with `rsync` include/exclude rules. **Step 4:** Pass. **Step 5:** `git commit -m "build(space): stage and upload the space from revamp"`

### Task 4: Atlas, the Space, the first deploy (with the user)

No code unless something breaks; fixes go through TDD in the relevant task's files.

- [ ] **Step 1 (user):** create an Atlas M0 cluster, a database user, network access `0.0.0.0/0` (the Space has no fixed IP), and keep the connection string private.
- [ ] **Step 2:** Check the search index on the real cluster: the user runs a one-off script (written here, reading `MONGODB_URI` from the environment, printing no URI) that creates `chunks_text_v2` from `SEARCH_INDEX_DEFINITION` on a scratch collection and waits for `READY`, then drops it. READY → hybrid. Refused → `RETRIEVAL_MODE=dense`, `MONGOT_ENABLED=false`, tell the user.
- [ ] **Step 3 (user):** `hf auth login` on the Mac (write token). With the user's OK, create the Space `swastiknegi/docintelli-v2` (Gradio SDK, ZeroGPU hardware, public).
- [ ] **Step 4 (user):** fill the Space's secrets: `ENV=production`, `HOSTED_MODE=true`, `LLM_PROVIDER=gemini`, `LLM_MODEL=gemma-4-26b-a4b-it`, `GEMINI_API_KEY`, `PINECONE_API_KEY`, `MONGODB_URI`, `RETRIEVAL_MODE`, `MONGOT_ENABLED`, `CLERK_ISSUER_URL`, `CLERK_WEBHOOK_SECRET`, `CLERK_AUTHORIZED_PARTIES` and `CORS_ORIGINS` (the Vercel origin once known; a placeholder until Task 6), `MCP_ALLOWED_HOSTS=swastiknegi-docintelli-v2.hf.space`. Settings not listed keep `config.py` defaults; compare with `.env.prod.example` for anything the compose file sets.
- [ ] **Step 5:** `make space-push`; watch the build and runtime logs; `curl https://swastiknegi-docintelli-v2.hf.space/api/health` → `{"status":"ok"}`.

### Task 5: Push `revamp` and CI (user's OK first)

- [ ] **Step 1:** Ask the user; on yes, `git push -u origin revamp`.
- [ ] **Step 2:** Read the CI run (`gh run list --branch revamp`, `gh run view`). Expected trouble: the licence gate on numpy's bundled libgfortran (same case as scipy: exempt it with the same comment, only if the licence text is the GCC runtime exception) and the x86 `image` job. Fix, commit, push again with the user's OK.

### Task 6: Vercel and Clerk (with the user)

- [ ] **Step 1 (user):** import the repo in Vercel, root `frontend`, production branch `revamp`, env `VITE_API_URL=https://swastiknegi-docintelli-v2.hf.space` and `VITE_CLERK_PUBLISHABLE_KEY`.
- [ ] **Step 2 (user):** put the `*.vercel.app` origin into the Space's `CORS_ORIGINS` and `CLERK_AUTHORIZED_PARTIES` (Space restarts); add the Clerk webhook at `https://swastiknegi-docintelli-v2.hf.space/api/webhooks/clerk` for `user.deleted` and `organization.deleted`, its secret into `CLERK_WEBHOOK_SECRET`.

### Task 7: Live checks, docs, Status

- [ ] **Step 1:** In the built-in browser with the user signed in: sample-docs button → ingestion → a suggested question answered with citations; open a citation; hosted notice where a source is added.
- [ ] **Step 2:** Daily-limit message: with the user's OK, set `HOSTED_QUESTIONS_PER_USER_PER_DAY=1` on the Space, ask twice, see the limit message, restore the setting.
- [ ] **Step 3:** Waking screen: with the user's OK, pause the Space (or restart it), load the app, see "Waking up the live demo…", then the app once health answers.
- [ ] **Step 4:** Docs: `README.md` live link replaces "coming soon"; `docs/deploy.md` §2 rewritten as the real steps (`make space-lock|space-stage|space-push`, the secrets, Atlas, Python 3.12, models downloaded at start); `docs/architecture.md` §13 Atlas M0 answer; a short decision D37 (Space deploy, separate 3.12 lock). Commit `docs: live on a hugging face space`.
- [ ] **Step 5:** Final review of the branch diff since `bb15ccf`; fix findings.
- [ ] **Step 6:** `CLAUDE.md` Status row 8 and Next action; `git log --format=%B | grep -i claude` prints nothing; commit `docs: phase 8b complete, session notes`. Stop, ask the user, remind them to quit Docker before ejecting Expansion.
