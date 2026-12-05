# Deploying the hosted site

How to put DocIntelli online as the public demo: the whole app, with `HOSTED_MODE` on (D36 in `architecture.md`). Nothing here is paid. Not deployed yet: this guide was written in phase 8 before a host was available, so its steps have been run only against a local Docker host (`SITE_ADDRESS=localhost`).

To run DocIntelli privately on your own machine instead, use the main `docker-compose.yml` with a local LLM (see the README); none of the hosted limits apply there.

## What runs where

| Part | Where | Notes |
|---|---|---|
| Frontend | Vercel, at a `*.vercel.app` address | Static build of `frontend/` |
| API, worker, beat, Redis, MongoDB with search, Caddy | One Docker host: an Oracle Always Free ARM VM (first choice) | `docker-compose.prod.yml`; Caddy gets the TLS certificate |
| Vectors (opaque IDs only) | Pinecone serverless, free tier | Index `{PINECONE_INDEX_PREFIX}-{embedder}`, created on first upsert |
| LLM | Gemma 4 (`gemma-4-26b-a4b-it`) on the free Gemini API | About 14.4K requests a day, 30 a minute and 16K tokens a minute; the daily caps are sized for it, and the token limit is the real ceiling (see the deploy notes) |
| Sign-in | Clerk, a development instance | Its "Development mode" banner shows on the site; accepted |
| Fallback backend host | A Hugging Face Space through v1's Gradio route | Described below, not built |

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

## 2. Fallback: a Hugging Face Space (described only)

If no Oracle VM becomes available, the accepted fallback is a Hugging Face Space. Nothing for it is built in this repository; this is the route as it would work.

- **Why this route.** Free Hugging Face accounts get only ZeroGPU Gradio Spaces; Docker Spaces need a paid PRO plan, so they are out. v1's Space already runs this way, from `app.py` at the root of `main`: one Python process that starts Redis and a Celery worker, launches a placeholder Gradio app with a `@spaces.GPU` function to satisfy the ZeroGPU supervisor, and runs the API with uvicorn on port 7860. v2 would need the same file plus Celery beat. It is a workaround: it depends on the ZeroGPU supervisor accepting a placeholder, and could stop working without notice.
- **No compose, no Caddy.** A Gradio Space installs Python packages from a root `requirements.txt` (and system packages from `packages.txt`) rather than from `backend/Dockerfile`, and it runs on x86 (`backend/requirements.lock` is resolved for both architectures). Hugging Face terminates TLS, so Caddy's request-body limit is missing and only the API's own upload cap applies (`security.md`, known gaps). The settings go into the Space's secrets instead of `.env.prod`.
- **MongoDB on Atlas M0.** Point `MONGODB_URI` at a free Atlas cluster (the `bundled-db` profile has no equivalent there). Whether Atlas M0 accepts the full-text index (`chunks_text_v2`, with its custom analyzer) is still unconfirmed (`architecture.md` §13). If it does not, set `MONGOT_ENABLED=false` and `RETRIEVAL_MODE=dense`, which loses the hybrid retrieval measured in phase 4.
- **It sleeps.** A free Space sleeps after 48 hours without visitors and takes about a minute to wake. The frontend covers this: it shows "Waking up the live demo, this can take a minute." while it retries the health check every 5 s, and "The live demo is offline right now." with a "Try again" button after 3 minutes; the landing page keeps working.
- **No persistent disk.** On a free Space, Redis data and uploaded files are lost when it restarts, so the daily question counts start again from zero after a restart.
- **Host names.** `VITE_API_URL` and `MCP_ALLOWED_HOSTS` take the Space's own `*.hf.space` address.

## 3. Frontend on Vercel

- Import the repository in Vercel with **Root Directory** `frontend`. The Vite preset gives the build command (`npm run build`) and output directory (`dist`); `frontend/vercel.json` sends every path to `index.html` so the app's own routes work on reload.
- Set the production branch to the branch that holds v2 (`revamp` until it is merged into `main`). Vercel builds from the pushed branch, so this waits for a push.
- **Environment variables** (Production):
  - `VITE_API_URL`: the backend's address, e.g. `https://<SITE_ADDRESS>`, without a trailing slash. A production build without it fails on purpose, instead of sending sign-in tokens to the page's own origin.
  - `VITE_CLERK_PUBLISHABLE_KEY`: the Clerk development instance's publishable key.
- After the first deploy, put the `*.vercel.app` origin into `CLERK_AUTHORIZED_PARTIES` and `CORS_ORIGINS` on the backend and restart it.
- An origin missing from `CORS_ORIGINS` (a Vercel preview URL, say) fails the health check on CORS, so the app shows "Waking up…" and then "offline" although the backend is up: check `CORS_ORIGINS` first.
- The frontend asks the API whether it is the hosted site (`hosted_mode` on `GET /api/workspace`), so the same build works against a private backend too: the hosted notice shows only when the API says so.

## 4. Deploy notes

- **`MCP_ALLOWED_HOSTS`.** Left empty in production, the MCP server at `/mcp` refuses every request (421) and the API logs a warning at start-up. Set it to the public host name (`SITE_ADDRESS`, or the Space's host on the fallback).
- **The fetcher ignores proxy and CA environment variables.** It is built with `trust_env=False`, so `HTTP_PROXY`/`HTTPS_PROXY`, `SSL_CERT_FILE` and `SSL_CERT_DIR` have no effect (reading them would let a proxy bypass the address pinning, D35). A host behind a TLS-inspecting proxy with a private CA cannot fetch HTTPS sources; there is no setting for an extra CA file yet (`security.md`, known gaps).
- **Clerk stays a development instance.** Its "Development mode" banner shows on the hosted site; accepted.
- **Gemini's free-tier throughput.** The ceiling is Gemma 4's 16K tokens a minute, not its 30 requests a minute: an answer sends the retrieved passages and the history, so the whole site manages roughly 5–7 answers a minute. Past that, visitors get "The language model is busy right now" at once (the chat path does not retry).
- **Gemini's free tier.** Google's terms for the unpaid API let it use what it receives to improve its products. The hosted notice tells visitors that passages are sent to Gemini and points them to running DocIntelli themselves.
- **Hugging Face Hub at start-up.** The models are baked into the image and the image sets `HF_HUB_OFFLINE=1`, so start-up never contacts the Hub. A different `EMBEDDER_MODEL` is not in the image: set `HF_HUB_OFFLINE=0` in `.env.prod` so it can be downloaded (and plan for a new project, since the embedder changes).
- **HTTP/3.** Caddy advertises HTTP/3, but the compose file publishes only TCP 443, so browsers stay on HTTP/2. Harmless.

## 5. After deploying

1. `curl https://<SITE_ADDRESS>/api/health` answers `{"status":"ok"}`.
2. Sign in on the `*.vercel.app` site; on an empty Projects page, "Try it with sample docs" creates "HTTPX docs (sample)" and shows its ingestion; ask one of the suggested questions and open a citation.
3. The hosted notice shows where a source is added.
4. An MCP client with an access token reaches `https://<SITE_ADDRESS>/mcp` (a 421 means `MCP_ALLOWED_HOSTS` is wrong).
5. Delete a throwaway Clerk user and check its projects are gone: the `user.deleted` and `organization.deleted` handlers have only been tested with signed fixtures so far.
6. After the first push, check that the `image` job in CI built the backend on x86.
