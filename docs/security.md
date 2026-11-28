# Security notes

What DocIntelli protects, where the trust boundaries are, and which control covers which threat. Last updated in phase 5 (sources, streamed answers and the thread API).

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
                          └──> Celery worker ──> user-supplied URL, sitemap or Git host archive   (fetched directly, no third party)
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
| Malicious uploads | PDFs: `.pdf` extension and `%PDF-` magic bytes, 25 MB cap. Markdown and text (`.md`, `.mdx`, `.markdown`, `.rst`, `.txt`): strict UTF-8 with no NUL bytes, 5 MB cap. Both caps apply while streaming to disk; files go to a random temp name, then are stored as `{document_id}-v{version}.{ext}` (never the user's filename); display name sanitized; worker only reads and deletes files inside `UPLOAD_DIR` | `backend/app/api/documents.py`, `backend/app/core/files.py`, `backend/app/ingest/pipeline.py` |
| Abuse and cost blow-ups | Per-user limits: chat 20/min, thread create and rename 30/min (one shared bucket; deletes are not limited), uploads and source creation 10/min (one shared bucket), manual source syncs 6/hour, search 60/min, feedback 60/min, project creation 10/min (Redis, fails open if Redis is down); quotas: 20 projects per user, 200 threads per user per project, 20 sources per project, 200 documents per source, 500 documents per project | `backend/app/core/ratelimit.py`, `backend/app/api/deps.py`, `backend/app/api/sources.py`, `backend/app/api/threads.py`, `backend/app/api/messages.py`, `backend/app/api/projects.py`, `backend/app/core/config.py` |
| SSRF through sitemaps and Git repositories | Sitemap, robots.txt and page fetches all go through the guarded fetcher, every hop checked. Sitemap and robots.txt redirects may leave the origin: they are SSRF-checked, but not origin-checked (the URLs they list are). A sitemap's child sitemaps and robots `Sitemap:` lines must share the root's scheme, host and port. Crawled pages stay on that origin (a plain `http` to `https` upgrade on the same host is allowed), and a crawled page that redirects elsewhere fails with `off_site_redirect`. URLs with credentials are rejected. Git sources accept only `https` URLs on GitHub or GitLab (`GIT_HOSTS` can narrow the list); the archive URL is built from the parsed owner, repository and ref, never copied from user input | `backend/app/sources/sitemap.py`, `backend/app/sources/git.py`, `backend/app/api/sources.py`, `backend/app/ingest/pipeline.py` |
| Crawler politeness and abuse | robots.txt is obeyed (any 4xx other than 429 means there is none and everything is allowed; a 429 or 5xx is retried, and other fetch errors fail the run); a decimal `Crawl-delay` is honoured and clamped to 1–10 s; one page fetch per delay per host across all workers (redirect hops within a fetch are not paced; a Redis slot per host, given up after 120 s); at most 200 pages per source; a sitemap crawl reads at most 50 sitemap files; a sync removes nothing when discovery is unreliable or would remove more than half of a source (see `architecture.md` §5) | `backend/app/sources/sitemap.py`, `backend/app/adapters/throttle.py`, `backend/app/sources/sync.py` |
| XML attacks in sitemaps | A sitemap that declares a DTD or entities is refused, so there is no entity expansion; a declared encoding other than UTF-8, ASCII or Latin-1, and any UTF-16 byte-order mark, is refused; the size is capped (`SITEMAP_MAX_MB`, 50 MB) both as downloaded and once gunzipped; an index listed by an index is ignored; at most 50 sitemap files are read per crawl (`SITEMAP_MAX_FILES`) | `backend/app/sources/sitemap.py` |
| Archive attacks in Git sources | The archive is read in memory and nothing is extracted. There is no git binary, so no hooks, filters, submodules or LFS smudge run; LFS pointers are skipped. Only regular files named `.md`, `.mdx`, `.markdown`, `.rst` or `.txt` are read; links, devices, absolute and `..` names are skipped; binary and non-UTF-8 files are skipped. Caps: download (`GIT_ARCHIVE_MAX_MB`, 50 MB), unpacked stream (20 times that), each file (`GIT_MAX_FILE_KB`, 1 MB), members (50,000), and tar metadata records (size, number in a row, total and global headers). Sparse members are refused. An archive that cannot be parsed fails the run, and so does one that is cut short anywhere: it must be a single complete gzip stream (trailer and CRC checked, within the unpacked cap) that ends with the tar end-of-archive marker | `backend/app/sources/git.py`, `backend/app/sources/sync.py` |
| Stream abuse on chat | One reply per thread at a time: a second send gets 409, and so does deleting the thread during a reply. Chat is limited to 20 messages per user per minute. The lock expires on its own, `LLM_TIMEOUT_S` plus 60 s after it was taken, so a crashed request cannot block a thread for long. A client that leaves stops generation, and the answer is saved as `incomplete`. The LLM call is bounded by `LLM_TIMEOUT_S` | `backend/app/services/chat.py`, `backend/app/api/threads.py` |
| Feedback privacy | Thumbs-down exports are written by an operator's command (`make feedback-export`) to `eval/candidates/`, which is git-ignored, on the operator's machine. Nothing is added to the eval dataset automatically; a draft stays invalid until a person edits it (D29) | `backend/app/tools/export_feedback.py`, `Makefile`, `.gitignore` |
| One document jamming ingestion for everyone (a PDF that exhausts worker memory or never finishes) | Worker capped at 2 processes, recycled every 10 tasks; a run that kills the worker is counted and the document fails as `worker_crashed` after 3 crashes instead of being redelivered forever; hard per-task time limit (`INGEST_TIME_LIMIT_S`) | `backend/app/tasks/ingestion.py`, `docker-compose.yml` |
| Forged Clerk webhooks | svix signature verification; secret from settings; `user.deleted` cascades the user's data through the same service as project deletion | `backend/app/api/webhooks.py`, `backend/app/services/projects.py` |
| Code execution through model repositories | Embedders and rerankers are loaded with `trust_remote_code` never enabled, and only models from `EMBEDDERS` and `RERANKER_MODEL` are loaded; `nomic-embed-text` was left out for needing remote code (D21); models are baked into the image, not downloaded at ingest time | `backend/app/adapters/embedder.py`, `backend/app/adapters/reranker.py`, `backend/Dockerfile` |
| Prompt injection from retrieved text | Chunks wrapped in `<document>` blocks that can't be closed from inside; system prompt marks them as untrusted data; citation markers in the answer are validated against the chunks actually given (unknown ones are dropped), and earlier answers' markers are stripped before replay | `backend/app/rag/answer.py` |
| XSS and HTML injection through answers | No raw HTML: markdown rendered with `rehype-sanitize`; sources returned as data and rendered by the UI, linked only if http(s) | `frontend/src/components/Chat.tsx`, `frontend/src/lib/sources.ts` |
| Information leakage in errors | Catch-all handler returns `500 {"detail": "internal server error", "request_id": …}`; the traceback is logged under the same request id | `backend/app/core/middleware.py` |
| Clickjacking, MIME sniffing, referrer leaks | `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer` on every response | `middleware.py` |
| Cross-origin abuse | CORS allow-list from `CORS_ORIGINS`; only GET, POST, PUT, PATCH, DELETE and OPTIONS; only `Authorization` and `Content-Type` headers; no credentials (auth is a bearer header) | `backend/app/main.py` |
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
| Private GitHub and GitLab repositories are not supported: no token is stored, and a private repository answers as not found (`repository_not_found`) | Phase 7 or later (D26) |
| robots.txt matching depends on the Python patch release: the image's `robotparser` (3.13.18 at the last build) honours `*` and `$`; older 3.13 releases such as 3.13.5 treat them as literal text. The base image is not pinned to a patch release | Phase 8: pin the base image |
| A tar header that is corrupt in the middle of an otherwise complete Git archive (valid gzip, end marker present) ends the listing there without an error, so fewer files can be indexed; a truncated archive is refused | Open |
| A redirect is checked after the request has gone out: the off-site check of a crawled page runs once its redirect target has been fetched (the SSRF check still runs before each hop's request). The page then fails and nothing is indexed | Open |
| Git skip notes (oversized files, LFS pointers, non-UTF-8 files, truncation at the file cap) are only logged (the note count and the first note), not shown to users | Open; a per-source notes field would close it |

## Reporting
This is a portfolio project. Please report security issues privately to the repository owner rather than in a public issue.
