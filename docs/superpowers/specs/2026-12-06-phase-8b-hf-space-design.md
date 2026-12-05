# Phase 8b — Deploy on a Hugging Face Space: design

Status: approved by the user, 2026-12-06. Branch `revamp`, worktree `.claude/worktrees/phase-5`.

## Intent
Ship v2 live now. No Oracle VM is available, so the backend runs as a free Hugging Face Space through v1's Gradio/ZeroGPU route (accepted by the user in phase 8, despite the risk). The frontend runs on Vercel. A move to an Oracle VM later must stay easy: `docker-compose.prod.yml` stays the primary route and is not changed.

## Goals
- The live site works end to end: sign in, the sample-docs button, ask a question.
- The daily-limit message and the waking screen are checked live.
- The README links the live site.

## Non-goals and anti-goals
- No change to v1's Space (`swastiknegi/docintelli-backend`) or to `main`. Nothing paid.
- No app behaviour change beyond what hosting needs.

## Findings that shaped it
- v1's Space runs on `zero-a10g` with Gradio 4.36.1.
- ZeroGPU supports only Python 3.12.12 and 3.10.13 (Hub docs). v2 targets 3.13, and `requirements.txt` resolves cleanly for 3.12.
- Atlas M0 allows 3 search indexes. v2 needs one (`chunks_text_v2`); vectors are in Pinecone. Hybrid retrieval is a plain `$search` with fusion in Python. Whether M0 accepts the custom `identifier` analyzer is checked on the real cluster.
- Upload files are only needed until ingestion ends (they are deleted after), so the Space's ephemeral disk is fine. A restart mid-ingest fails or retries that document.

## Approaches
1. **A `space/` folder in the repo plus a push script** (picked). The wrapper, a Python 3.12 lock and the Space's metadata live on `revamp`. A make target assembles `backend/` plus `space/` and uploads them to a new Space.
2. Maintain the Space's own git repo by hand: drifts from `revamp`, rejected.
3. Change v1's Space in place: breaks v1, rejected by the user.

## Design
- `space/app.py`: one process starts Redis, the Celery worker and beat, a placeholder Gradio app with a `@spaces.GPU` function (needed by the ZeroGPU supervisor), then the API with uvicorn on port 7860. It exits if a child dies so the Space restarts.
- `space/requirements.txt`: locked for Python 3.12 on x86 (same uv command as `backend/requirements.lock`, `--python-version 3.12`), plus `gradio` and `spaces`. `space/packages.txt`: `redis-server`. `space/README.md`: the Space's front matter (`sdk: gradio`, `python_version: 3.12`, `app_file: app.py`).
- Models download when the Space starts (no image to bake them into), so cold starts are slower.
- New Space `swastiknegi/docintelli-v2`, hardware ZeroGPU. Settings go into its secrets: `ENV=production`, `HOSTED_MODE=true`, Gemma 4 on Gemini, Atlas M0 `MONGODB_URI`, Pinecone, Clerk, `CORS_ORIGINS`, `MCP_ALLOWED_HOSTS`, `UPLOAD_DIR` on local disk.
- Atlas: try `RETRIEVAL_MODE=hybrid` with `MONGOT_ENABLED=true`. If the index is refused, switch to `dense` and tell the user.
- Frontend on Vercel from `revamp` (`frontend/` root), with `VITE_API_URL` set to the Space's `*.hf.space` address and the Clerk publishable key. Clerk stays a development instance.
- `docs/deploy.md` section 2 is rewritten from "described only" to the real steps.

## Left to the builder
File layout inside the upload, the make target's name, how the wrapper supervises children, the Gradio version (must support ZeroGPU on Python 3.12).

## Risk
The route depends on ZeroGPU accepting a placeholder GPU function and can stop working without notice.
