# Deploying the hosted site

How to put DocIntelli online as the public demo: the whole app, with `HOSTED_MODE` on (D36 in `architecture.md`). Nothing here is paid. **Status:** the site is live through the Hugging Face Space route (section 2) with the frontend on Vercel (section 3), at https://doc-intelli-platform.vercel.app (also https://docintelli-v2.vercel.app). Section 1 (an Oracle VM) was written first and has been run only against a local Docker host (`SITE_ADDRESS=localhost`); it stays the primary route for later.

To run DocIntelli privately on your own machine instead, use the main `docker-compose.yml` with a local LLM (see the README); none of the hosted limits apply there.

## What runs where

| Part | Where | Notes |
|---|---|---|
| Frontend | Vercel, at a `*.vercel.app` address | Static build of `frontend/` |
| API, worker, beat, Redis | A Hugging Face Space (live now, section 2), or one Docker host such as an Oracle Always Free ARM VM (section 1, later) | The Space runs them in one process; the Docker host uses `docker-compose.prod.yml`, and Caddy gets the TLS certificate |
| MongoDB with search | Atlas M0 on the Space; `mongodb-atlas-local` in the compose file | Both serve the `chunks_text_v2` search index |
| Vectors (opaque IDs only) | Pinecone serverless, free tier | Index `{PINECONE_INDEX_PREFIX}-{embedder}`, created on first upsert |
| LLM | The free Gemini API: `gemma-4-26b-a4b-it`, with `gemini-3.5-flash-lite` as the backup (D38) | The daily caps were sized for Gemma 4; Flash Lite's free limits have not been checked (see the deploy notes) |
| Sign-in | Clerk, a development instance | Its "Development mode" banner shows on the site; accepted |

You need: a Pinecone API key, a Gemini API key, and the Clerk instance's issuer URL, publishable key and webhook signing secret (its secret key only if organization access tokens should work).

## 1. Backend on an Oracle Always Free VM

The backend image builds on `linux/arm64` (checked on an M-series Mac) and on `linux/amd64` (the `image` job in `.github/workflows/ci.yml`, unverified until `revamp` is pushed).

**The VM.** An Ampere A1 (arm64) instance with Ubuntu. The API holds the embedder and the reranker in memory, and the worker can peak at 2–3 GB while parsing a large PDF, so give it as much of the free memory as the account allows.

**Open ports 80 and 443.** Caddy needs both: 80 for the certificate challenge and the redirect, 443 for the site. On Oracle that takes two changes:
1. In the console, add ingress rules for TCP 80 and 443 from `0.0.0.0/0` to the security list (or network security group) of the instance's subnet.
2. Oracle's Ubuntu images also reject incoming traffic in the VM's own iptables rules. Insert accept rules before the final `REJECT` rule (check its position with `sudo iptables -L INPUT --line-numbers`), then save them:
   ```sh
   sudo iptables -I INPUT 6 -m state --state NEW -p tcp --dport 80 -j ACCEPT
   sudo iptables -I INPUT 6 -m state --state NEW -p tcp --dport 443 -j ACCEPT
   sudo netfilter-persistent save
   ```

**Docker.** Install Docker Engine with the Compose plugin (Docker's own instructions for Ubuntu), then clone the repository and check out the branch that holds v2 (`revamp` until it is merged).

**Settings.** Copy the example and fill it in:
```sh
cp .env.prod.example .env.prod
```
`.env.prod` is gitignored; never commit it. Every setting not in the file keeps its default from `backend/app/core/config.py`. The ones to fill:

| Setting | Value |
|---|---|
| `SITE_ADDRESS` | The VM's public host name. Without a domain, a free `<ip>.sslip.io` name works: `203-0-113-7.sslip.io` for `203.0.113.7` |
| `GEMINI_API_KEY`, `PINECONE_API_KEY` | Your keys |
| `CLERK_ISSUER_URL` | The Clerk instance's issuer (Frontend API) URL |
| `CLERK_AUTHORIZED_PARTIES`, `CORS_ORIGINS` | The frontend's origin, e.g. `https://docintelli.vercel.app` (comma-separated for several) |
| `CLERK_WEBHOOK_SECRET` | The signing secret of the webhook below |
| `CLERK_SECRET_KEY` | Optional: needed only to create organization access tokens |
| `MCP_ALLOWED_HOSTS` | Set it to `SITE_ADDRESS` (see the deploy notes) |

The example already sets `ENV=production`, `HOSTED_MODE=true` with the default caps, `LLM_PROVIDER=gemini` with `LLM_MODEL=gemma-4-26b-a4b-it`, the bundled MongoDB (`COMPOSE_PROFILES=bundled-db`, `MONGODB_URI=mongodb://mongodb:27017/?directConnection=true`), `MONGOT_ENABLED=true`, `RETRIEVAL_MODE=hybrid` and `WORKER_CONCURRENCY=1`. `MAX_UPLOAD_MB` (25) is the largest PDF upload in MiB (Markdown and text files have their own 5 MiB cap, `MAX_TEXT_UPLOAD_MB`): Caddy refuses bigger request bodies, and the API checks it too. Caddy measures the whole request body, so a PDF right at the cap can still be refused there: the multipart framing adds a few hundred bytes.

`ENV=production` refuses to start without the Clerk issuer, authorized parties, webhook secret and CORS origins. The API also loads its models before it answers (`WARM_UP_MODELS`, on by default), which needs `PINECONE_API_KEY` set: without it, start-up fails. Set `WARM_UP_MODELS=false` only for a stack with no Pinecone key, and expect the first question after a restart to be slow.

**The env file is read twice.** Compose reads it with `--env-file` for the values in `docker-compose.prod.yml` (`SITE_ADDRESS`, `MAX_UPLOAD_MB`, `COMPOSE_PROFILES`, ...), and the api, worker and beat containers read it as their environment through the file named by its own `PROD_ENV_FILE` line (`.env.prod`). So:
- Always pass the env file. The make targets do (`make prod-up`, `make prod-down`, `make prod-config`); with `docker compose` directly, use `docker compose -f docker-compose.prod.yml --env-file .env.prod ...`. Without it, compose stops on the `SITE_ADDRESS` check.
- If the file lives somewhere else (say `/etc/docintelli/env.prod`), set `PROD_ENV_FILE` inside it to that same path and pass that path to `--env-file`; the make targets assume `.env.prod` in the repository root.

**Start it.**
```sh
make prod-config   # validates the compose file with .env.prod, without printing secrets
make prod-up       # builds the backend image and starts everything
```
The first start builds the image (the models are baked in) and loads the models before the API accepts requests; the API's healthcheck allows 180 s for that. Until then Caddy answers 502, and the frontend shows its waking screen. Then:
```sh
curl https://<SITE_ADDRESS>/api/health   # {"status":"ok"}
```

**Clerk webhook.** In the Clerk dashboard, add an endpoint at `https://<SITE_ADDRESS>/api/webhooks/clerk` for the `user.deleted` and `organization.deleted` events, put its signing secret in `CLERK_WEBHOOK_SECRET`, and restart with `make prod-down && make prod-up`.

**Stopping, updating, data.** `make prod-down` stops the stack and keeps the data volumes (MongoDB, mongot, Redis with the day's question counts, uploads and Caddy's certificates). To update: pull the new code, then `make prod-up` (it rebuilds). Only `docker compose -f docker-compose.prod.yml --env-file .env.prod down -v` deletes the volumes, and with them every project, document and user's data on the site; it cannot be undone.

## 2. Backend on a Hugging Face Space (live)

This is the route in use today, until an Oracle VM exists. Free Hugging Face accounts get only ZeroGPU Gradio Spaces (Docker Spaces need PRO), so the backend runs the way v1's Space did: `space/app.py` is a launcher that supervises Redis, a Celery worker, Celery beat and uvicorn (port 7860), plus a placeholder Gradio app with a `@spaces.GPU` function to satisfy the ZeroGPU supervisor. If any child exits it stops the rest and exits non-zero, so the Space restarts instead of serving a half-dead app. It is a workaround: it depends on the supervisor accepting a placeholder and could stop working without notice.

**Steps**

1. **Create the Space** at huggingface.co: SDK Gradio, hardware ZeroGPU, name `swastiknegi/docintelli-v2`. Its front matter (`space/README.md`) pins Gradio 6.33.0 and Python 3.12.
2. **MongoDB: an Atlas M0 cluster** (free). M0 does support the Atlas Search index we need: create `chunks_text_v2` with the custom `identifier` analyzer, so hybrid retrieval (RRF) works as on the compose host. M0 allows only **3 search indexes per cluster**, and `chunks_text_v2` uses one. Allow the Space to connect under Atlas network access: a Space has no fixed address, so this means allowing all addresses, and the database user's password is then the only protection.
3. **Space variables and secrets** (Settings, Variables and secrets). Names and purpose only; values never go in the repository:
   - `MONGODB_URI` (secret): the Atlas connection string. `MONGOT_ENABLED` and `RETRIEVAL_MODE=hybrid` control hybrid retrieval (set `MONGOT_ENABLED=false` and `RETRIEVAL_MODE=dense` only if the search index is unavailable).
   - `GEMINI_API_KEY` (secret), `LLM_PROVIDER`, `LLM_MODEL` (`gemma-4-26b-a4b-it`) and `LLM_FALLBACK_MODEL` (`gemini-3.5-flash-lite`): the language model and its backup (D38). Gemma 4 is often overloaded: on 2026-12-07 it answered 503 "high demand" or timed out on 8 of 10 test requests in one run, while Flash Lite answered all of its test requests.
   - `PINECONE_API_KEY` (secret), `PINECONE_INDEX_PREFIX`: vectors and opaque IDs.
   - `CLERK_ISSUER_URL`, `CLERK_AUTHORIZED_PARTIES`, `CLERK_WEBHOOK_SECRET` (secret): sign-in checks and the webhook. `CLERK_SECRET_KEY` only if organization access tokens should work.
   - `CORS_ORIGINS` and `CLERK_AUTHORIZED_PARTIES`: both `https://docintelli-v2.vercel.app,https://doc-intelli-platform.vercel.app`.
   - `MCP_ALLOWED_HOSTS`: the Space's host name, `swastiknegi-docintelli-v2.hf.space`.
   - `ENV=production`, `HOSTED_MODE=true` and the four `HOSTED_*` limits (`.env.prod.example` lists them).
   - The launcher fills in the rest (`UPLOAD_DIR` and `DOCLING_ARTIFACTS_PATH` under `/tmp/docintelli`, `REDIS_URL` for the local Redis, `HF_HUB_DISABLE_XET=1`).
4. **Build and upload from this repository** (`hf auth login` first):
   - `make space-lock` re-resolves `space/requirements.txt` for Python 3.12 on x86, seeded from the backend's own lock so shared packages keep their pins. It also writes `space/overrides.txt`.
   - `make space-stage` copies the backend and the `space/` files into a fresh temporary folder and prints where.
   - `make space-push` stages and uploads, replacing the Space's files (`--delete "*"`), with the commit message `deploy revamp <short hash>`. Hugging Face then rebuilds the Space.
5. **Check it:** `curl https://swastiknegi-docintelli-v2.hf.space/api/health` answers `{"status":"ok"}`.

**Why start-up overrides.** Gradio's `mcp` extra requires an `mcp` 1.x and an older pydantic, but the backend's MCP server (D33) needs `mcp` 2.x (2.3.0) and pydantic 2.14.x. The Space's lock keeps what Gradio needs. At start-up the launcher installs the backend's own pins of those packages (`space/overrides.txt`) into `/tmp/docintelli/overrides` with `pip install --no-deps` and puts that folder first on `PYTHONPATH` for the backend processes only, so Gradio and the launcher keep the versions the builder chose (D37).

**Constraints**

- **No compose, no Caddy.** Hugging Face terminates TLS, so Caddy's request-body limit is missing and only the API's own upload cap applies (`security.md`, known gaps).
- **It sleeps.** A free Space sleeps after 48 hours without visitors and takes about a minute to wake. The frontend shows "Waking up the live demo, this can take a minute." while it retries the health check every 5 s, and "The live demo is offline right now." with a "Try again" button after 3 minutes; the landing page keeps working.
- **No persistent disk.** Redis data and uploaded files are lost when the Space restarts, so the daily question counts start again from zero.

**Clerk webhook.** In the Clerk dashboard, add an endpoint at `https://swastiknegi-docintelli-v2.hf.space/api/webhooks/clerk` for the `user.deleted` and `organization.deleted` events and put its signing secret in the Space's `CLERK_WEBHOOK_SECRET`. Clerk is a development instance, so its "Development mode" banner shows; accepted.

**Checked on the live site (2026-12-07), with a real sign-in:**

- signing in at https://docintelli-v2.vercel.app;
- "Try it with sample docs": all 23 documents reach ready, in about 1.5 minutes on the Space's shared CPU;
- a question gets a streamed answer with citations, and a citation opens its passage (with Gemma 4 alone this often answered "The language model is busy right now", an overload on Google's side, hence the backup model);
- the daily-limit message: the 429 carries "Today's question limit for the hosted demo is reached…" with a `Retry-After`, and the app shows "Daily limit reached". The cap counts before the model is called, so it was reached with empty-body requests that cost no Gemini quota;
- `/mcp` with a real access token: `initialize`, `tools/list` (`list_projects`, `search_project`, `get_document`), `list_projects` and a `search_project` query all answered, and the token was refused (401) once revoked; without a token, or with a made-up one, `/mcp` answers 401;
- the Clerk webhook: Clerk's "Send example" for `user.deleted` was delivered and answered 200 ("Scheduled deletion of 0 projects", since the example user owns none); an unsigned POST is refused with 400.

**Still not checked live:** the waking and offline screens after the Space really sleeps (covered by unit tests only), and the deletion of a real user's projects through the webhook.

**Two problems found on the first live run, both fixed:**

- **Python 3.12.** The Space runs Python 3.12, but the backend's tests, CI and image use 3.13, so a 3.12-only break passes CI. Git sources failed with "the repository archive is not a valid tar.gz" because `tarfile` has no `stream` option on 3.12; the reader now passes it only where it exists (`backend/app/sources/git.py`, with a test that simulates the older `tarfile`). Any new code that needs a 3.13-only feature will fail the same way on the Space.
- **Pinecone's free plan allows 5 serverless indexes per project.** With all 5 used, creating the app's own index failed with 403 on every document ("unexpected error while ingesting"). The Space creates `{PINECONE_INDEX_PREFIX}-{embedder}` on its first upsert, and the API key's own project decides which indexes count, so check the project that key belongs to (a second Pinecone account hid this once). Delete an unused index, or point `PINECONE_INDEX_PREFIX` at one that already matches, before the first sync.

## 3. Frontend on Vercel

- Import the repository in Vercel with **Root Directory** `frontend`. The Vite preset gives the build command (`npm run build`) and output directory (`dist`); `frontend/vercel.json` sends every path to `index.html` so the app's own routes work on reload.
- Set the production branch to the branch that holds v2: Settings, Environments, Production, Branch Tracking (`revamp` until it is merged into `main`; the project's default is `main`, so the first deploy built v1 until this was changed). Redeploy after changing it. Live project: `docintelli-v2`, which also serves v1's old address `doc-intelli-platform.vercel.app`; the old v1 project no longer has that domain.
- **Environment variables** (Production):
  - `VITE_API_URL`: the backend's address, e.g. `https://<SITE_ADDRESS>` or `https://swastiknegi-docintelli-v2.hf.space`, without a trailing slash. A production build without it fails on purpose, instead of sending sign-in tokens to the page's own origin.
  - `VITE_CLERK_PUBLISHABLE_KEY`: the Clerk development instance's publishable key.
- After the first deploy, put the `*.vercel.app` origin into `CLERK_AUTHORIZED_PARTIES` and `CORS_ORIGINS` on the backend and restart it.
- An origin missing from `CORS_ORIGINS` (a Vercel preview URL, say) fails the health check on CORS, so the app shows "Waking up…" and then "offline" although the backend is up: check `CORS_ORIGINS` first.
- The frontend asks the API whether it is the hosted site (`hosted_mode` on `GET /api/workspace`), so the same build works against a private backend too: the hosted notice shows only when the API says so.

## 4. Deploy notes

- **`MCP_ALLOWED_HOSTS`.** Left empty in production, the MCP server at `/mcp` refuses every request (421) and the API logs a warning at start-up. Set it to the public host name (`SITE_ADDRESS`, or the Space's host on the fallback).
- **The fetcher ignores proxy and CA environment variables.** It is built with `trust_env=False`, so `HTTP_PROXY`/`HTTPS_PROXY`, `SSL_CERT_FILE` and `SSL_CERT_DIR` have no effect (reading them would let a proxy bypass the address pinning, D35). A host behind a TLS-inspecting proxy with a private CA cannot fetch HTTPS sources; there is no setting for an extra CA file yet (`security.md`, known gaps).
- **Clerk stays a development instance.** Its "Development mode" banner shows on the hosted site; accepted.
- **Gemini's free-tier throughput.** With Gemma 4 the ceiling is 16K tokens a minute, not 30 requests a minute: an answer sends the retrieved passages and the history, so the whole site manages roughly 5–7 answers a minute. Flash Lite's limits have not been checked. Past a limit, or when Google is overloaded, the backup model answers; visitors get "The language model is busy right now" only if it fails too (nothing is retried on the same model).
- **Gemini's free tier.** Google's terms for the unpaid API let it use what it receives to improve its products. The hosted notice tells visitors that passages are sent to Gemini and points them to running DocIntelli themselves.
- **Hugging Face Hub at start-up.** The models are baked into the image and the image sets `HF_HUB_OFFLINE=1`, so start-up never contacts the Hub. A different `EMBEDDER_MODEL` is not in the image: set `HF_HUB_OFFLINE=0` in `.env.prod` so it can be downloaded (and plan for a new project, since the embedder changes).
- **HTTP/3.** Caddy advertises HTTP/3, but the compose file publishes only TCP 443, so browsers stay on HTTP/2. Harmless.

## 5. After deploying

1. `curl https://<SITE_ADDRESS>/api/health` answers `{"status":"ok"}`.
2. Sign in on the `*.vercel.app` site; on an empty Projects page, "Try it with sample docs" creates "HTTPX docs (sample)" and shows its ingestion; ask one of the suggested questions and open a citation.
3. The hosted notice shows where a source is added.
4. An MCP client with an access token reaches `https://<SITE_ADDRESS>/mcp` (a 421 means `MCP_ALLOWED_HOSTS` is wrong).
5. In the Clerk dashboard, send an example `user.deleted` event to the webhook endpoint and check it is delivered with 200 (the signing secret matches). Deleting a real throwaway user and checking its projects are gone has not been done live.
6. After the first push, check that the `image` job in CI built the backend on x86.
