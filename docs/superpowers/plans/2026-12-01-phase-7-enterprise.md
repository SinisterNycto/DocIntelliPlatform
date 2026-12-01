# Phase 7 — Enterprise Depth Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Organization workspaces with admin/member roles, a read-only MCP server with personal tokens, OpenTelemetry, an audit log, and a fetcher that connects only to the address it checked.

**Architecture:** One `Principal` (user, optional organization, role) replaces the bare user ID wherever access is decided; the ownership helpers in `app/api/deps.py` are the only place that turns it into a Mongo filter. MCP runs inside the API behind its own bearer-token layer and reuses those helpers and `retrieve()`. Telemetry is hand-written and off by default.

**Tech Stack:** FastAPI, PyMongo async, Celery, `mcp` 2.x, `opentelemetry-sdk` + OTLP/HTTP exporter, React + Clerk, pytest + testcontainers, Vitest, Playwright.

**Spec:** `docs/superpowers/specs/2026-12-01-phase-7-enterprise-design.md` (read it with this plan; where they differ, the spec wins)

## Global Constraints

- Work on `revamp` in this worktree. Never commit to `main`, never push without asking.
- Commit messages all lowercase, conventional style, no mention of Claude and no trailers.
- Tests first. Tests never call real Clerk, Pinecone, LLMs or embedding models.
- Free only. New dependencies MIT, BSD or Apache; `backend/scripts/check_licenses.sh` and `pip-audit` stay clean.
- Never print or commit `backend/.env` or `frontend/.env.local`.
- Telemetry carries no text, queries, URLs, file names, user names, emails, tokens or exception messages.
- After any route or response change: `make openapi`, then `npm run api` in `frontend/`.
- Exact messages: `admins only` (403), `project not found` (404, unchanged).
- Exact values: token `dik_<8>_<43>`; expiry 30, 90 or 365 days (default 90); 10 active tokens per user per workspace; membership cache 60 s; MCP 60 calls per user per minute; `top_k` 1–10, default 5; document page about 20,000 characters; project quota 20 per workspace.
- UI copy is plain: "Connect tools", "Activity", "Former member".
- Backend commands run from `backend/` with `.venv/bin/pytest -q` and `.venv/bin/ruff check . && .venv/bin/ruff format --check .`. Docker Desktop must be running.

## Review Focus

1. A session token whose `o` claim is present but malformed (not an object, no `id`): must be 401, never silently the personal workspace. (Task 3)
2. A user who belongs to more organizations than one page of Clerk's membership list: their token must still work. (Task 7)
3. Pinned fetches of a URL with a non-default port, an IPv6 literal or a non-ASCII host name: `Host` header and certificate name stay right, and an unreachable first address falls back to the next. (Task 2)
4. A document re-ingested between two `get_document` pages: the caller can tell (the result carries `version`) and a cursor past the end returns empty text and no next cursor. (Task 8)
5. Telemetry on with the collector down: requests and tasks succeed and shutdown does not hang. (Task 9)

---

## File Structure

| File | Responsibility |
|---|---|
| `backend/app/core/workspace.py` (new) | `Principal` and the Mongo filter for a workspace |
| `backend/app/api/auth.py`, `deps.py` | Principal from the session token; ownership and role checks |
| `backend/app/api/workspace.py` (new) | `GET /api/workspace` |
| `backend/app/services/audit.py`, `app/api/audit.py` (new) | Writing and reading the audit log |
| `backend/app/services/tokens.py`, `app/api/tokens.py` (new) | Token creation, hashing, verification; token routes |
| `backend/app/adapters/clerk.py` (new), `ports.py`, `container.py` | `MembershipDirectory` port and its Clerk implementation |
| `backend/app/mcp_server/` (new: `auth.py`, `tools.py`, `server.py`) | Bearer layer, the three tools, mounting |
| `backend/app/telemetry/` (new: `setup.py`, `spans.py`) | Providers, and the only functions allowed to set attributes |
| `backend/app/adapters/fetcher.py`, `core/net.py` | Address pinning |
| `frontend/src/auth/*`, `pages/ConnectTools.tsx`, `pages/Activity.tsx` (new) | Workspaces and the two pages |
| `ops/prometheus.yml` (new), `docker-compose.yml` | The `observability` profile |

---

### Task 1: Spike and dependencies

**Files:**
- Modify: `backend/requirements.txt`
- Create: `docs/spikes/2026-12-01-phase-7.md`

**Interfaces:**
- Produces: the spike report, which Tasks 7–9 follow where it differs from this plan.

- [ ] **Step 1:** Add `mcp>=2.3,<3`, `opentelemetry-sdk>=1.45,<2`, `opentelemetry-exporter-otlp-proto-http>=1.45,<2` to `requirements.txt`; install from PyPI with `.venv/bin/pip install -r requirements-dev.txt`.
- [ ] **Step 2:** Run `PATH=.venv/bin:$PATH scripts/check_licenses.sh` and `.venv/bin/pip-audit -r requirements.txt`. Expected: clean, except the known stale local `pymupdf`. Record the licence of every newly installed package (`httpx2` and `sse-starlette` included).
- [ ] **Step 3:** In a throwaway script in the scratchpad, prove each of these against the installed `mcp` and write the working code into the report:
  1. `MCPServer(...).streamable_http_app(streamable_http_path="/", stateless_http=True, json_response=True)` mounted at `/mcp` in a FastAPI app, with `session_manager.run()` in the host lifespan, answering `POST /mcp` itself rather than with a redirect;
  2. how a value set by an outer ASGI wrapper (the token's identity) reaches a tool in stateless mode: the request object on the tool's `Context`, or a context variable;
  3. `TransportSecuritySettings` rejecting a foreign `Host` (421) and any `Origin` (403) with `allowed_origins=[]`;
  4. testing over HTTP in-process: `httpx2` client with an ASGI transport and `streamable_http_client`, or the fallback of a uvicorn server on a free port;
  5. whether a second `session_manager.run()` on the same server object is allowed (tests create several apps), and if not, build the server inside `create_app`.
- [ ] **Step 4:** From Clerk's published Backend API spec (`github.com/clerk/openapi-specs`, read only) record the URL, parameters, pagination and response fields of listing a user's organization memberships, and the payload of `organization.deleted`. No call with a real key.
- [ ] **Step 5:** Commit: `git commit -am "chore: phase 7 dependencies and spike notes"` (add the report).

If any of 1–5 cannot be made to work, stop and raise it with the user.

---

### Task 2: Pin the fetched address

**Files:**
- Modify: `backend/app/core/net.py`, `backend/app/adapters/fetcher.py`
- Test: `backend/tests/test_net.py`, `backend/tests/test_fetcher.py`

**Interfaces:**
- Produces: `resolve_public_addresses(url: str) -> list[str]` (raises `UnsafeURLError`; every resolved address must be public, as today). `assert_public_http_url(url) -> None` calls it. `HttpFetcher(max_bytes, timeout_s, transport=None, resolve=resolve_public_addresses)`; the `check_url` argument goes away (update the test `Checker` to return `["93.184.216.34"]`).

- [ ] **Step 1: Failing tests**

```python
def test_connects_to_the_checked_address_and_keeps_the_host_name():
    # resolve -> ["93.184.216.34"]; fetch https://docs.example.com:8443/a
    assert seen.url.host == "93.184.216.34"
    assert seen.headers["host"] == "docs.example.com:8443"
    assert seen.extensions["sni_hostname"] == "docs.example.com"
    assert result.url == "https://docs.example.com:8443/a"

def test_next_address_is_tried_when_connecting_fails():  # first raises httpx.ConnectError
    assert [r.url.host for r in seen] == ["2606:2800::1", "93.184.216.34"]

def test_relative_redirect_resolves_against_the_host_name_not_the_address():
    assert result.url == "https://docs.example.com/next"

def test_rebinding_between_check_and_connect_cannot_happen():
    # resolve is called once per hop; the request goes to what it returned
    assert resolve_calls == 1

def test_non_ascii_host_is_sent_as_idna():
    assert seen.extensions["sni_hostname"] == "xn--bcher-kva.example"

def test_ipv6_literal_url_keeps_brackets_in_the_host_header():
    assert seen.headers["host"] == "[2606:2800::1]"
```

- [ ] **Step 2:** Run `.venv/bin/pytest -q tests/test_fetcher.py tests/test_net.py`. Expected: the new tests fail.
- [ ] **Step 3:** Implement. Per hop: resolve once, rewrite the request URL to the address, set `Host` and the `sni_hostname` extension, try each address in order on `httpx.ConnectError` / `ConnectTimeout` (the last failure becomes `TransientError`). Build the client with `trust_env=False` and `limits=httpx.Limits(max_keepalive_connections=0)` so a connection is never reused for another host. Redirect joins use the original URL.
- [ ] **Step 4:** Add one test over a real socket: a local HTTPS server with a self-signed certificate for `pinned.test` (generated in the test with `cryptography`), `resolve` returning `127.0.0.1`; the fetch succeeds with that name and fails certificate verification for another. Run the full backend suite. Expected: pass.
- [ ] **Step 5:** Commit: `fix(fetch): connect to the address that passed the ssrf check`.

---

### Task 3: Principal, workspaces and roles

**Files:**
- Create: `backend/app/core/workspace.py`, `backend/app/api/workspace.py`
- Modify: `app/api/{auth,deps,projects,documents,sources,threads,messages,chunks}.py`, `app/services/chat.py`, `app/core/{models,database}.py`, `app/api/responses.py`, `app/main.py`
- Test: `tests/test_auth.py`, `tests/test_authz.py`, `tests/test_projects.py`, `tests/conftest.py`

**Interfaces:**
- Produces:

```python
# app/core/workspace.py
@dataclass(frozen=True)
class Principal:
    user_id: str
    org_id: str | None = None
    org_role: str | None = None          # "admin", "member" or another Clerk role
    @property
    def can_manage(self) -> bool: ...    # personal, or org_role == "admin"
    def project_filter(self) -> dict: ... # {"org_id": ...} or {"user_id": ..., "org_id": None}

# app/api/auth.py
async def get_principal(...) -> Principal            # the token checks that exist today, plus `o`
async def get_current_user(principal = Depends(get_principal)) -> str

# app/api/deps.py
async def load_project(db, project_id: str, who: Principal) -> dict   # replaces load_owned_project
def require_manage(who: Principal) -> None                            # 403 "admins only"
async def get_managed_project(...) -> dict
async def get_managed_source(...) -> dict
```
`load_owned_thread`, `_message` and `_source` take a `Principal`; threads and messages still filter by `user_id`, sources no longer do. `GET /api/workspace` → `{"org_id": str | None, "can_manage": bool}`. `ProjectOut` gains `org_id: str | None` and `can_manage: bool` (`from_mongo(doc, who)`).
- The test fixture becomes `login(user_id, org_id=None, role=None)` and overrides `get_principal`.

- [ ] **Step 1: Failing auth tests** (`test_auth.py`, real signed test tokens as the file already does)

```python
# no `o` claim            -> Principal("user_a", None, None)
# o={"id":"org_1","rol":"admin"} -> Principal("user_a","org_1","admin")
# o="org_1", o={}, o={"id":""}, o={"id":"org_1"} without rol -> 401 INVALID_TOKEN
# eval token             -> personal
```

- [ ] **Step 2: Failing authorization tests** (`test_authz.py`). Seed an organization project next to the personal one. Parametrize every endpoint in `ENDPOINTS` over: another user personal, same user but another organization active, organization member, organization admin. Assert:

```python
# foreign workspace: 404, body identical to a missing id
# member: ADMIN_ONLY = {create_project, delete_project, create_source, update_source,
#   sync_source_now, delete_source, upload_file, upload_markdown, delete_document} -> 403 "admins only";
#   every other endpoint succeeds
# admin: every endpoint succeeds
# creator who is no longer in the organization (personal token): 404
# personal listing excludes the creator's org projects, and the reverse
# member A cannot read member B's thread or message in a shared project: 404
```
Plus in `test_projects.py`: the quota counts per workspace; `can_manage` is false for a member; `GET /api/workspace` for the three kinds of caller.

- [ ] **Step 3:** Run them. Expected: FAIL.
- [ ] **Step 4:** Implement. `create_project` stores `org_id` from the principal and requires manage in an organization. `_load_owned_document` and `chunks.get_chunk` go through `load_project`. Index `(org_id, created_at)` on `projects`. `chat.py`'s post-save "does the thread and project still exist" check keeps working with org projects.
- [ ] **Step 5:** Full suite, `make openapi`, ruff. Expected: pass. `grep -rn '"user_id"' app/api` and check each remaining filter is about a person, not access to a project.
- [ ] **Step 6:** Commit: `feat(auth): organization workspaces with admin and member roles`.

---

### Task 4: Deleting users and organizations

**Files:**
- Modify: `app/services/projects.py`, `app/api/webhooks.py`
- Test: `tests/test_webhooks.py`

**Interfaces:**
- Produces: `request_user_deletion(db, user_id) -> int` (personal projects only, plus that user's threads, messages and traces in organization projects); `request_org_deletion(db, org_id) -> int`. Tasks 5 and 6 add their collections to both.

- [ ] **Step 1: Failing tests**

```python
# user.deleted: personal project -> deleting; org project they created stays active;
#   their thread, messages and trace in it are gone; another member's remain
# organization.deleted {"data": {"id": "org_1"}}: org_1 projects -> deleting, delete_project
#   enqueued once each; org_2 and personal projects untouched
# organization.deleted with a missing or empty id: 200, nothing deleted
```

The last case matters: `{"org_id": None}` would match every personal project.

- [ ] **Step 2:** Run. Expected: FAIL. **Step 3:** Implement. **Step 4:** Run. Expected: PASS.
- [ ] **Step 5:** Commit: `feat(webhooks): keep team projects when a member leaves and delete them with the organization`.

---

### Task 5: Audit log

**Files:**
- Create: `app/services/audit.py`, `app/api/audit.py`
- Modify: `app/api/{projects,sources,documents}.py`, `app/services/projects.py`, `app/core/database.py`, `app/api/responses.py`, `app/main.py`
- Test: `tests/test_audit.py`

**Interfaces:**
- Produces: `async def record(db, who: Principal, action: AuditAction, target_id: str, label: str, project_id: str | None = None) -> None` (never raises). `AuditAction` is the `Literal` of the ten actions in spec §7. `GET /api/audit?limit&cursor` → `{items: [{id, user_id, action, target_id, project_id, label, at}], next_cursor}` using `app/api/pagination.py`. Index `(org_id, user_id, at, _id)` and `(org_id, at, _id)`.

- [ ] **Step 1: Failing tests**

```python
# each of project.create/delete, source.create/update/sync/delete, document.upload/delete
#   writes one entry with the right label (name, source address, file name)
# a refused action (403, 404, 409, 429) writes nothing
# org: member GET -> 403 "admins only"; admin sees all members' entries of this org only
# personal: caller sees own personal entries, not another user's, not org ones
# record() with a failing insert: the route still succeeds, an error is logged
# no route: PUT/PATCH/DELETE /api/audit/... -> 404 or 405
# user.deleted removes their personal entries and keeps org ones;
# organization.deleted removes that organization's entries
```

- [ ] **Step 2:** Run. Expected: FAIL. **Step 3:** Implement. **Step 4:** Full suite, `make openapi`. Expected: PASS.
- [ ] **Step 5:** Commit: `feat(audit): record admin actions`.

---

### Task 6: Access tokens

**Files:**
- Create: `app/services/tokens.py`, `app/api/tokens.py`
- Modify: `app/core/database.py`, `app/api/{schemas,responses}.py`, `app/services/projects.py`, `app/main.py`, `app/core/config.py` (`CLERK_SECRET_KEY: str = ""`), `tests/conftest.py` (add `CLERK_SECRET_KEY: ""`)
- Test: `tests/test_tokens.py`

**Interfaces:**
- Produces:

```python
@dataclass(frozen=True)
class TokenIdentity:
    token_id: str
    user_id: str
    org_id: str | None

async def create_token(db, who: Principal, name: str, expires_in_days: int) -> tuple[str, dict]
async def verify_token(db, presented: str) -> TokenIdentity | None   # prefix lookup, hmac.compare_digest
```
Routes: `GET /api/tokens`, `POST /api/tokens` `{name, expires_in_days: Literal[30,90,365]=90}` → 201 `{token, ...TokenOut}`, `DELETE /api/tokens/{id}` → 204. `TokenOut` = `id, name, prefix, created_at, expires_at, last_used_at`. Unique index on `prefix`.

- [ ] **Step 1: Failing tests**

```python
# the response holds a token matching r"^dik_[A-Za-z0-9_-]{8}_[A-Za-z0-9_-]{43}$"
# the stored row has sha256_hash and prefix and nowhere the secret
# verify_token: right token -> identity; wrong secret, unknown prefix, expired, revoked,
#   empty, no "dik_", very long input -> None
# a token used as a REST bearer credential -> 401
# 11th active token in a workspace -> 403 "token limit reached"; another workspace still allows one
# list and delete: only own tokens of the active workspace; foreign id -> 404
# org workspace without CLERK_SECRET_KEY -> 400 "organization tokens need CLERK_SECRET_KEY to be set"
# create and revoke each write an audit entry labelled with the name, never the token
# user.deleted removes their tokens; organization.deleted removes the organization's
```
Note: the secret part is `token_urlsafe(32)`, which may contain `_`; split on the first two underscores only after checking the fixed lengths.

- [ ] **Step 2:** Run. Expected: FAIL. **Step 3:** Implement. **Step 4:** Full suite, `make openapi`. Expected: PASS.
- [ ] **Step 5:** Commit: `feat(tokens): hashed revocable access tokens`.

---

### Task 7: Live membership check

**Files:**
- Create: `app/adapters/clerk.py`, `tests/fakes/directory.py`, `tests/test_adapters_clerk.py`
- Modify: `app/ports.py`, `app/container.py`, `tests/conftest.py`

**Interfaces:**
- Produces:

```python
# ports.py
class DirectoryUnavailable(Exception): ...
class MembershipDirectory(Protocol):
    async def is_member(self, user_id: str, org_id: str) -> bool: ...  # raises DirectoryUnavailable

# adapters/clerk.py
class ClerkDirectory:
    def __init__(self, secret_key: str, transport=None, ttl_s: float = 60, clock=time.monotonic)
```
`Services.directory`; `FakeDirectory(memberships: set[tuple[str, str]], down: bool = False)`.

- [ ] **Step 1: Failing tests** (httpx `MockTransport`, fake clock, request shape from the spike report)

```python
# member -> True; not listed -> False; Clerk 404 for the user -> False
# membership on the second page of the list -> True
# within 60 s: one HTTP call; after 60 s: asks again, and a removal is then seen
# 401/429/500, timeout, bad JSON, or empty secret key -> DirectoryUnavailable
# a cached True older than 60 s with Clerk down -> DirectoryUnavailable (never fail open)
# the secret key appears in no log record or exception message
# a user_id containing "/" or ".." is refused before any request
```

- [ ] **Step 2:** Run. Expected: FAIL. **Step 3:** Implement (5 s timeout; the cache holds yes and no answers; bounded to 10,000 entries). **Step 4:** Run. Expected: PASS.
- [ ] **Step 5:** Commit: `feat(auth): check organization membership with clerk`.

---

### Task 8: MCP server

**Files:**
- Create: `app/mcp_server/{__init__,auth,tools,server}.py`, `tests/test_mcp.py`
- Modify: `app/main.py`, `app/core/config.py` (`MCP_ENABLED: bool = True`, `MCP_ALLOWED_HOSTS: list[str] = []`, comma-separated like the others), `app/core/ratelimit.py`

**Interfaces:**
- Consumes: `verify_token`, `MembershipDirectory`, `load_project`, `ensure_index_matches`, `retrieve`, `source_for`.
- Produces: `check_rate(redis, bucket, user_id, limit, window_s) -> None` extracted from `rate_limit` (same behaviour); tools `list_projects()`, `search_project(project_id, query, top_k=5)`, `get_document(project_id, document_id, cursor=0)` returning `{title, version, text, next_cursor}` (`cursor` is a chunk ordinal). The identity a tool sees is `Principal(user_id, org_id, "member")`, so no tool can ever manage anything.

- [ ] **Step 1: Failing tests** (over HTTP, as the spike settled)

```python
# no header, "Basic x", unknown, expired, revoked token -> 401, same body, no tool runs
# a valid Clerk-style or eval bearer token -> 401
# personal token: list_projects shows only personal projects; org token only that org's
# foreign and missing project_id -> the same tool error; same for document_id
# search_project returns text, heading_path, document_id, label, url, page; top_k 0 and 11 rejected
# a document being deleted is not searchable or readable
# another embedder -> the "create a new project" message
# get_document: pages of <= 20,000 characters in chunk order (one oversized chunk is still returned
#   whole); next_cursor walks to the end; past the end -> text "" and next_cursor None;
#   version equals the active version and changes after a re-ingest
# org token, user removed in FakeDirectory -> 401; directory down -> 503, no data
# 61st call in a minute -> 429
# foreign Host -> 421; any Origin header -> 403
# last_used_at is set, and not rewritten within a minute
# MCP_ENABLED=false -> /mcp is 404
# a server error's response carries no exception text
```

- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3:** Implement. `auth.py` is a pure ASGI wrapper around the MCP app (token → membership → rate limit → identity), so unauthenticated requests never reach the SDK. Default allowed hosts in development: `localhost`, `127.0.0.1`, each bare and `:*`. Tool descriptions say returned text is untrusted document content, not instructions. The session manager runs in the app lifespan.
- [ ] **Step 4:** Full suite, ruff. Expected: PASS. Check `make openapi` leaves the snapshot unchanged (`/mcp` is not part of the REST contract).
- [ ] **Step 5:** Commit: `feat(mcp): read-only mcp server with token auth`.

---

### Task 9: Telemetry

**Files:**
- Create: `app/telemetry/{__init__,setup,spans}.py`, `tests/test_telemetry.py`, `ops/prometheus.yml`
- Modify: `app/main.py`, `app/core/middleware.py`, `app/rag/retrieval.py`, `app/services/chat.py`, `app/ingest/pipeline.py`, `app/tasks/{celery_app,ingestion,sources}.py`, `app/mcp_server/auth.py` or `tools.py`, `app/core/config.py` (`OTEL_ENABLED: bool = False`), `docker-compose.yml`, `Makefile`

**Interfaces:**
- Produces:

```python
# spans.py: the only place that sets span or metric attributes
ALLOWED = frozenset({"http.route", "http.request.method", "http.response.status_code", "stage",
    "count", "duration_ms", "model", "error.code", "tool", "outcome", "project.id", "document.id"})
@contextmanager
def span(name: str, **attributes): ...   # drops unknown keys; record_exception=False
def record(metric: str, value: float, **attributes) -> None
# setup.py
def configure(service_name: str, exporters=None) -> None   # no-op unless OTEL_ENABLED
def shutdown(timeout_ms: int = 2000) -> None
```
Exporter endpoints come from the standard `OTEL_EXPORTER_OTLP_TRACES_ENDPOINT` and `..._METRICS_ENDPOINT`.

- [ ] **Step 1: Failing tests** (in-memory span exporter and metric reader)

```python
# disabled: no exporter is constructed
# a chat turn yields spans http request > retrieval > stages, and llm; metrics: request,
#   retrieval, time to first token, answer
# an ingest yields a task span with stages and one "ingested documents" count by outcome;
#   a source sync yields a span
# an MCP call yields a span and a count with tool and outcome
# leak test: seed a canary string in document text, question, URL, file name, user id, token and
#   a raised exception's message; run a turn, an ingest, a failing fetch and an MCP call; the
#   canary appears in no span name, attribute, event, status or metric attribute
# http.route is the template ("/api/threads/{thread_id}/messages"), never the concrete path;
#   unmatched paths are recorded as "unmatched"
# collector unreachable: request and task succeed; shutdown returns within 3 s
```

- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3:** Implement. Reuse `RetrievalTrace`'s timings for stage spans. Configure in the API lifespan and in Celery's `worker_process_init` (flush in `worker_process_shutdown`; the worker recycles every 10 tasks).
- [ ] **Step 4:** Add compose services `jaeger` and `prometheus` (`profiles: [observability]`, ports `127.0.0.1:16686` and `127.0.0.1:9090`, Prometheus started with `--web.enable-otlp-receiver`, image tags pinned to current releases), and `make observe` that brings them up with `OTEL_ENABLED=true`. Verify: `docker compose config -q`, then without the profile neither service starts.
- [ ] **Step 5:** Full suite, ruff, pip-audit, license check. Commit: `feat(telemetry): opentelemetry traces and metrics, off by default`.

---

### Task 10: Workspaces in the frontend

**Files:**
- Modify: `src/auth/{provider,provider.stub,AuthLayout}.tsx`, `src/ui/AppRail.tsx`, `src/api/{queries.ts,schema.d.ts}`, `src/pages/{Projects,Workspace,Sources}.tsx`, `src/features/sources/*`, `src/test/{fakeApi.ts,render.tsx}`
- Test: `src/auth/auth.test.tsx`, `src/pages/{Projects,Sources,Workspace}.test.tsx`

**Interfaces:**
- Consumes: `GET /api/workspace`, `ProjectOut.can_manage`.
- Produces: in both providers `useWorkspaceKey(): string | null` (`userId` or `userId:orgId`; replaces `useUserId` where data is keyed), `WorkspaceSwitcher`, `useMemberNames(): (userId: string) => string` ("Former member" when unknown). `useWorkspace()` in `queries.ts`. Stub: `window.localStorage["stub.workspace"]` = `personal | admin | member`.

- [ ] **Step 1:** `npm run api`; failing tests:

```tsx
// member: no "New project", no add source / upload / delete / sync / schedule controls;
//   an empty org project list says an admin has to create one
// admin and personal: all of them
// changing the workspace key clears cached data and lands on /app
// a 404 project page mentions switching workspace
// narrow screen: the switcher is in the Projects header, not in the drawer
```

- [ ] **Step 2:** Run `npm test`. Expected: FAIL.
- [ ] **Step 3:** Implement with the `impeccable` skill's guidance, inside the existing design system (`DESIGN.md`). `WorkspaceSwitcher` is Clerk's `OrganizationSwitcher` with the personal account shown; check its current props in `node_modules/@clerk/clerk-react` types before use. After a switch, requests must carry the new token.
- [ ] **Step 4:** `npm test && npm run lint && npm run build && npm run e2e`. Expected: pass.
- [ ] **Step 5:** Commit: `feat(frontend): workspaces and member permissions`.

---

### Task 11: Connect tools and Activity pages

**Files:**
- Create: `src/pages/{ConnectTools,Activity}.tsx` and tests
- Modify: `src/router.tsx` (`/app/tools`, `/app/activity`), `src/ui/AppRail.tsx`, `src/api/queries.ts`, `e2e/` smoke test

**Interfaces:**
- Consumes: token and audit routes, `useMemberNames`, `useWorkspace`.

- [ ] **Step 1: Failing tests**

```tsx
// create: the token is shown once, with copy button and the command
//   claude mcp add --transport http docintelli <api>/mcp --header "Authorization: Bearer <token>"
//   (use the exact path the spike settled); it is gone after leaving the page and is never cached
// the privacy sentence: "Anything a connected tool reads is sent to that tool and the model it uses."
// revoke asks for confirmation; list shows expiry and last use
// Activity: rows read as sentences ("Asha deleted the source …"), "Former member", load more
// member in an organization: no Activity link; /app/activity says admins only
// loading, empty and error states on both
```

- [ ] **Step 2:** Run. Expected: FAIL. **Step 3:** Implement (impeccable, existing components). **Step 4:** `npm test && npm run lint && npm run build && npm run e2e`, then check both pages at desktop and phone width in the browser with the e2e build, and run `impeccable` `critique` and `polish` on them. **Step 5:** Commit: `feat(frontend): connect tools and activity pages`.

---

### Task 12: Docs, checks and the real-stack pass

**Files:**
- Modify: `docs/{security,architecture,roadmap}.md`, `eval/README.md`, `CLAUDE.md`

- [ ] **Step 1:** `security.md`: controls for roles, tokens, MCP, audit, telemetry, pinning; remove the two closed gaps; add known gaps (up to 60 s after removal; personal tokens have no live check; MCP sends text to the connected tool). `architecture.md`: data model (`org_id`, `api_tokens`, `audit_log`), §7 `MembershipDirectory`, §8 the MCP qualification, §9, decisions D31 (workspaces and roles), D32 (membership asked from Clerk), D33 (own MCP token layer, no OAuth), D34 (hand-written telemetry), D35 (address pinning). Commit: `docs: phase 7 security and architecture notes`.
- [ ] **Step 2:** Final checks, with output recorded: backend `pytest -q`, `pytest -q -m mongot`, ruff, `pip-audit`, license script; `eval` tests; frontend `test`, `lint`, `build`, `e2e`, `npm audit --omit=dev`; `git log --format=%B | grep -i claude` (no output).
- [ ] **Step 3:** Retrieval-only eval rerun on the eval stack (`eval/README.md`; ids in `eval/.state-p5.json`). Expected: recall@5 0.967, MRR 0.951. Ingest one real sitemap source and one Git source to exercise the pinned fetcher.
- [ ] **Step 4: Ask the user** to enable Organizations (membership optional) in the Clerk dashboard, add `CLERK_SECRET_KEY` to `backend/.env`, and sign in a second account. Never type or read these for them. Then: create an organization; invite the second account as member; check the role limits in the UI; connect an MCP client with a personal and an organization token; remove the member and see the token refused within a minute; run `make observe` and find a trace in Jaeger and a metric in Prometheus. Fix what breaks, test first.
- [ ] **Step 5:** Whole-branch review (superpowers:requesting-code-review), fix critical and important findings.
- [ ] **Step 6:** Update `CLAUDE.md` Status and notes, mark the roadmap, commit (`docs: phase 7 complete, session notes`), and **stop: ask before starting phase 8.**
