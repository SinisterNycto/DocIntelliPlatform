# Security notes

What DocIntelli protects, where the trust boundaries are, and which control covers which threat. Last updated at the end of phase 1 (security & foundations).

## Assets
- **Document content:** the text of users' private documentation (uploaded PDFs, ingested pages).
- **Chat history:** questions and answers, which can quote document content.
- **Account boundaries:** user A must never read, change or delete user B's projects.
- **Service credentials:** Pinecone, Gemini and Clerk secrets in `backend/.env`.
- **Availability and cost:** LLM and vector-store quotas that abuse could burn.

## Trust boundaries

```
browser ──(Clerk JWT)──> api ──> MongoDB, Redis           (our infrastructure)
                          │
                          ├──> Pinecone                    (third party: vectors + opaque IDs only)
                          ├──> LLM: Ollama on the host (default) or Gemini (third party: question + retrieved chunks)
                          └──> Celery worker ──> user-supplied URL   (fetched directly, no third party)
Clerk ──(signed webhook)──> api
```

Everything that crosses into the api is untrusted: request bodies, uploaded files, URLs, webhook payloads, and **retrieved document text and LLM output** (a page we ingest can contain prompt-injection text).

## Controls

| Threat | Control | Where |
|---|---|---|
| Forged or replayed session tokens | RS256 only (blocks `alg: none` and HS256 key confusion); issuer, `exp`, `iat`, `sub` required; `azp` must be one of our origins; 5 s leeway | `backend/app/api/auth.py` |
| Clerk key rotation, or forged `kid`s hammering Clerk | JWKS cached for 1 h; an unknown `kid` refetches at most once per 60 s; Clerk outage → 503, recovers automatically | `JWKSCache` in `auth.py` |
| Token error details leaking | Every rejection returns the same `401 {"detail": "invalid or expired token"}`; the reason is only logged | `auth.py` |
| Cross-tenant access (IDOR) | One ownership check for every project-scoped route; missing, malformed and foreign IDs return identical 404s (no ID probing) | `backend/app/api/deps.py` |
| Mass assignment, oversized input | Pydantic request schemas with `extra="forbid"` and length limits (name ≤ 100, message ≤ 4000, URL ≤ 2048) | `backend/app/api/schemas.py` |
| SSRF through URL ingestion | Only http(s); every resolved address must be public (blocks loopback, private, link-local/cloud metadata, IPv4-mapped IPv6); checked in the api, then by the worker's own fetcher before **every** request, redirects included (followed by hand, at most 5); responses capped at `FETCH_MAX_MB` (10 MB) while streaming | `backend/app/core/net.py`, `backend/app/adapters/fetcher.py` |
| Document text leaving our infrastructure | Pinecone receives vectors and opaque IDs only: the adapter rejects any metadata key except `document_id`, `version`, `ordinal` before calling Pinecone; chunk text, titles and URLs live in MongoDB; `make privacy-check` audits every vector in the eval index; the LLM is local (Ollama) by default | `backend/app/adapters/pinecone_index.py`, `eval/tools/privacy_check.py` |
| Deleted data still served | Deleting a document or project sets `deleting`, which retrieval filters out immediately; the worker then removes vectors (by chunk IDs plus an ID-prefix listing) and chunks; an hourly reconciler resumes deletions and drops vector namespaces whose project is gone | `backend/app/ingest/deletion.py`, `backend/app/ingest/reconcile.py` |
| Malicious uploads | `.pdf` extension + `%PDF-` magic bytes; 25 MB cap while streaming to disk; streamed to a random temp name, then stored as `{document_id}-v{version}.pdf` (never the user's filename); display name sanitized; worker only reads and deletes files inside `UPLOAD_DIR` | `backend/app/api/documents.py`, `backend/app/core/files.py`, `backend/app/ingest/pipeline.py` |
| Abuse and cost blow-ups | Per-user limits: chat 20/min, ingestion 10/min, project creation 10/min (Redis, fails open if Redis is down); quotas: 20 projects per user, 100 documents per project | `backend/app/core/ratelimit.py` |
| One document jamming ingestion for everyone (a PDF that exhausts worker memory or never finishes) | Worker capped at 2 processes, recycled every 10 tasks; a run that kills the worker is counted and the document fails as `worker_crashed` after 3 crashes instead of being redelivered forever; hard per-task time limit (`INGEST_TIME_LIMIT_S`) | `backend/app/tasks/ingestion.py`, `docker-compose.yml` |
| Forged Clerk webhooks | svix signature verification; secret from settings; `user.deleted` cascades the user's data through the same service as project deletion | `backend/app/api/webhooks.py`, `backend/app/services/projects.py` |
| Code execution through model repositories | Embedders and rerankers are loaded with `trust_remote_code` never enabled, and only models from `EMBEDDERS` and `RERANKER_MODEL` are loaded; `nomic-embed-text` was left out for needing remote code (D21); models are baked into the image, not downloaded at ingest time | `backend/app/adapters/embedder.py`, `backend/app/adapters/reranker.py`, `backend/Dockerfile` |
| Prompt injection from retrieved text | Chunks wrapped in `<document>` blocks that can't be closed from inside; system prompt marks them as untrusted data; citation markers in the answer are validated against the chunks actually given (unknown ones are dropped), and earlier answers' markers are stripped before replay | `backend/app/rag/answer.py` |
| XSS and HTML injection through answers | No raw HTML: markdown rendered with `rehype-sanitize`; sources returned as data and rendered by the UI, linked only if http(s) | `frontend/src/components/Chat.tsx`, `frontend/src/lib/sources.ts` |
| Information leakage in errors | Catch-all handler returns `500 {"detail": "internal server error", "request_id": …}`; the traceback is logged under the same request id | `backend/app/core/middleware.py` |
| Clickjacking, MIME sniffing, referrer leaks | `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer` on every response | `middleware.py` |
| Cross-origin abuse | CORS allow-list from `CORS_ORIGINS`; only GET/POST/DELETE; only `Authorization` and `Content-Type` headers; no credentials (auth is a bearer header) | `backend/app/main.py` |
| Eval-harness backdoor reaching production | `EVAL_AUTH_TOKEN` (phase 2) is a static bearer token mapped to one fixed user (`eval-user`) so `eval/` can call the API without Clerk. It is honoured only when `ENV=development`, compared in constant time, must be ≥ 32 characters, and `ENV=production` refuses to start if it is set at all | `backend/app/api/auth.py`, `backend/app/core/config.py` |
| Misconfigured production deploy | `ENV=production` refuses to start without the Clerk issuer, authorized parties, webhook secret and CORS origins; API docs disabled | `backend/app/core/config.py` |
| Exposed databases | MongoDB and Redis have no host ports in docker-compose (compose network only); images pinned | `docker-compose.yml` |
| Leaked secrets | `.env` is git-ignored; history scanned for API-key patterns (only a fake test value matched); tests override every secret and never call real services | `backend/tests/conftest.py` |
| Copyleft dependencies in an MIT project | CI fails on any GPL/AGPL package (`pip-licenses`); PyMuPDF (AGPL) was removed in phase 3 | `backend/scripts/check_licenses.sh` |
| Vulnerable dependencies | `pip-audit` and `npm audit` clean at the end of phase 1 (FastAPI/Starlette, LangChain 1.x, transformers, requests, python-multipart, react-router bumped; `postcss-selector-parser` pinned to ≥ 6.1.5 through npm `overrides`) | `backend/requirements.txt`, `frontend/package.json` |

## Known gaps and when they close

| Gap | Closes in |
|---|---|
| Gemini receives the question and retrieved chunks when `LLM_PROVIDER=gemini` (the public demo) | Accepted for the demo (public sample docs only); the default is a local LLM |
| DNS rebinding between the SSRF check and the connection: phase 3's fetcher re-checks before every request and redirect, but doesn't pin the checked IP, so a host whose DNS flips within that window could still reach an internal address | Open; pinning the resolved address in a custom httpx transport is a candidate for phase 7 |
| The old v1 index `docintelli-eval` still holds v1 chunk text in Pinecone metadata | Delete it once phase 3 is merged (the user decides) |
| The 25 MB upload cap applies after Starlette has spooled the request body to a temp file | Phase 8: request-body size limit at the reverse proxy (Caddy) |
| Embeddings are partially invertible, so Pinecone holds derived data | Accepted; documented in `docs/architecture.md` §8 |
| No audit log of admin actions | Phase 7 |

## Reporting
This is a portfolio project. Please report security issues privately to the repository owner rather than in a public issue.
