# Phase 7 — Enterprise depth: design

Approved in conversation on 2026-12-01 (design, scope and membership option A). Builds on `docs/architecture.md`; decisions D1–D30 still hold. Items marked *(call)* were settled while writing this document, not discussed.

## 1. Intent

DocIntelli is a personal resume project. Phase 7 adds depth a reviewer can check: team access control, a way for other tools to use the index, observability and an audit trail. It must not turn the app into a SaaS product.

**Goals**
- Projects can belong to a Clerk Organization, with admin and member roles.
- An MCP server lets a connected tool list, search and read projects, using revocable personal tokens.
- OpenTelemetry traces and metrics, off by default.
- An audit log of admin actions.
- The page fetcher connects to the IP address it checked (closes the DNS rebinding gap).

**Non-goals**
- Per-document access control (changes retrieval and Pinecone metadata; Clerk's free plan has no custom roles to hang it on).
- Private Git repositories (needs stored third-party credentials).
- Moving an existing project between workspaces; custom roles; billing; member invitations of our own (Clerk's components do that).
- OAuth sign-in for MCP (claude.ai web connectors); MCP tools that write.
- Dashboards inside the app. Retrieval-quality changes. The TTFT target missed in phase 5.

**Anti-goals** (failures even if it works): any paid service; document text, questions, answers or URLs in telemetry; a membership change that leaves access open for longer than about a minute; SaaS furniture in the UI.

**Constraints:** free only. New dependencies MIT, BSD or Apache compatible (the CI license gate stays). Clerk's free plan: 20 members per organization, 100 monthly retained organizations, Admin and Member roles. Tests never call real Clerk, Pinecone or LLMs.

## 2. Approaches

Membership for API tokens, which carry no Clerk session:

| Approach | Trade-off | |
|---|---|---|
| **A. Ask Clerk's Backend API, cache 60 s** | Removal takes effect within a minute; organization tokens stop when Clerk is unreachable; needs `CLERK_SECRET_KEY` | **chosen** |
| B. Mirror memberships from webhooks | No call per use, but a missed webhook leaves access open, and webhooks don't reach localhost | rejected |
| C. Tokens for personal projects only | Simplest; teams get no MCP access | rejected |

Browser sessions read the organization and role from the signed session token (D14); nothing is mirrored.

## 3. Workspaces and roles

A **workspace** is either one person (personal) or one organization. The active workspace comes from the session token: Clerk's v2 `o` claim (`o.id`, `o.rol` without the `org:` prefix); no `o` claim means personal. `rol == "admin"` is admin; any other role is a member.

- A project has `user_id` (who created it) and, in an organization, `org_id`. Existing projects have no `org_id` and stay personal. No data migration.
- A request sees only its active workspace. Personal: `user_id` is the caller **and** no `org_id`. Organization: `org_id` equals the token's. Anything else is the same 404 as a missing ID.
- In personal, the caller may do everything. In an organization:

| Action | Member | Admin |
|---|---|---|
| List and read projects, documents, sources, passages; search; chat; own conversations; rate answers | yes | yes |
| Create and delete projects | no | yes |
| Add, change, sync and delete sources; upload and delete documents | no | yes |
| Create and revoke own access tokens | yes | yes |
| Read the organization's activity log | no | yes |

- A member attempting an admin action gets **403** `admins only` (they can already see the project).
- Conversations, messages, traces and feedback stay private to their author. Someone removed from an organization loses access to theirs along with the projects.
- The project quota (20) counts per workspace. Rate limits stay per user. Other quotas are unchanged.
- The eval token is a personal workspace.
- Project responses gain `org_id` and `can_manage`, and `GET /api/workspace` returns the active workspace (`org_id?`, `can_manage`) for screens with no project, such as an empty project list. The UI does not work out permissions itself. *(call)*

**Deletion**
- `user.deleted`: delete that user's **personal** projects (as today), their conversations (with messages and traces) in organization projects, and their access tokens. Organization projects, sources and documents they added stay. Audit entries keep the user ID.
- `organization.deleted` (new): delete the organization's projects through the same service, plus its tokens and audit entries.
- Webhooks cannot reach localhost, so both are tested with signed fixtures. If one is missed, the data stays but is unreachable once Clerk stops issuing that organization or user.

## 4. Access tokens

- Collection `api_tokens`: `user_id`, `org_id?`, `name`, `prefix`, `sha256_hash`, `scopes` (`["read"]` only), `created_at`, `expires_at`, `last_used_at?`, `revoked_at?`.
- Format `dik_<8 chars>_<43 chars>`, from a cryptographic random source. Only the SHA-256 hash and the prefix are stored; the token is shown once. Looked up by prefix, compared in constant time.
- A token is bound to the workspace it was created in. It works only for MCP, never for the REST API.
- *(call)* Expiry is required: 30, 90 or 365 days, default 90. At most 10 active tokens per user in each workspace (what the list shows is what counts). A token of someone removed from an organization stops working but is not revoked, so it works again if they rejoin before it expires.
- Routes (Clerk session only): `GET`, `POST /api/tokens`, `DELETE /api/tokens/{id}`; they list and manage the caller's own tokens of the active workspace.
- **Organization tokens** are checked on use against Clerk's Backend API: is this user still a member of this organization? The answer (yes or no) is cached for 60 s per user and organization. If Clerk cannot be asked and there is no fresh cached answer, the call fails (503): never fail open. Without `CLERK_SECRET_KEY`, creating an organization token is refused with a clear message, and personal tokens still work.
- Personal tokens have no live check. They end by revocation, expiry or the `user.deleted` webhook.

## 5. MCP server

- Inside the API at `/mcp`: the official `mcp` SDK (2.x, MIT), streamable HTTP, stateless. No new service. `MCP_ENABLED` (default true).
- Bearer token checked by our own ASGI layer, not the SDK's OAuth support (which would publish OAuth metadata we cannot honour). Missing, malformed, unknown, expired and revoked tokens get the same 401.
- Tools, all read-only:
  - `list_projects()`: ID, name, description of each project in the token's workspace.
  - `search_project(project_id, query, top_k=5)` (`top_k` 1–10): the existing retrieval pipeline; each hit has text, heading path, document ID, label, URL, page.
  - `get_document(project_id, document_id, cursor=0)`: the active version's text in chunk order, at most about 20,000 characters per call, with `next_cursor`.
- Missing and foreign projects and documents give the same error. A project indexed with another embedder gives the same "create a new project" message as search. Documents being deleted are invisible.
- Tool descriptions say returned text is untrusted document content, not instructions.
- 60 calls per minute per user. `last_used_at` updated at most once a minute.
- Host and Origin checks stay on: `MCP_ALLOWED_HOSTS` (development default: localhost and 127.0.0.1, any port); requests carrying a browser `Origin` are refused.
- Target clients: those that accept a custom `Authorization` header (Claude Code, Cursor).
- **Privacy:** whatever a connected tool reads goes to that tool and its model. This qualifies "text stays home" and is stated on the token screen and in `docs/security.md` and `docs/architecture.md` §8.

## 6. Telemetry

- OpenTelemetry SDK with the OTLP/HTTP exporter, in the API and the worker. `OTEL_ENABLED` defaults to false; disabled means no exporter and no network calls.
- **Spans and metrics are written by hand; no auto-instrumentation**, which would record URLs, including those of fetched pages.
- Attributes come from a fixed allow-list: route template, method, status, stage name, counts, durations, model IDs, error codes, tool name, and opaque project and document IDs. Never text, queries, URLs, file names, user names, emails, tokens or exception messages.
- Spans: HTTP request, retrieval and its stages, LLM generation, ingestion task and its stages, source sync, MCP tool call.
- Metrics: request duration, retrieval duration, time to first token, answer duration, ingested documents by outcome, MCP calls by tool and outcome.
- A failing or unreachable exporter never fails a request or a task.
- Compose profile `observability`: Jaeger (traces) and Prometheus with its OTLP receiver (metrics), ports bound to 127.0.0.1. Both Apache-2.0. Off unless asked for.

## 7. Audit log

- Collection `audit_log`: `org_id?`, `user_id` (actor), `action`, `target_id`, `project_id?`, `label`, `at`.
- Actions: `project.create`, `project.delete`, `source.create`, `source.update`, `source.sync`, `source.delete`, `document.upload`, `document.delete`, `token.create`, `token.revoke`.
- `label` is what a person needs to recognise a deleted thing: project name, file name, source address or token name. It lives only in MongoDB.
- Recorded after the action succeeds. *(call)* If writing the entry fails, the action still succeeds and the failure is logged.
- No route edits or deletes entries. They go only with their organization or, for personal ones, their user.
- `GET /api/audit` (cursor paged, newest first): in an organization, admins only; in personal, the caller's own entries.
- Scheduled syncs and membership changes are not recorded (Clerk's dashboard holds the latter).
- Entries hold only the actor's user ID. *(call)* The browser shows names from Clerk's member list, and "Former member" for anyone no longer in it.

## 8. Fetcher address pinning

The SSRF check returns the public addresses it validated, and the fetcher connects to one of those, keeping the original host for the `Host` header, TLS server name and certificate check. Applies to every hop, including redirects. If an address cannot be connected to, the next validated one is tried. Connections are not reused across hosts. *(call)* The fetcher ignores proxy environment variables, which would bypass the pin.

## 9. Frontend

Existing design system ("Blue side rail", `DESIGN.md`); plain copy; no developer words beyond what connecting a tool needs.
- Clerk's `OrganizationSwitcher` in the rail (with personal workspace). *(call)* Clerk's menu cannot be used inside the narrow-screen drawer, so there it sits in the Projects page header.
- Switching workspace drops cached data and goes to Projects. A link into another workspace shows "not found", with a hint to switch workspace.
- Members don't see admin actions.
- **Connect tools** page: create (name, expiry), the token shown once with a copy button and an example client command, list with last use and expiry, revoke with confirmation, and the privacy sentence.
- **Activity** page: the audit log as a plain list; shown to organization admins and in personal.
- The e2e sign-in stub gains workspaces and roles. The landing page is unchanged.

## 10. Verification

- TDD throughout; every route gets a case in the authorization tests for foreign workspace, member and admin.
- A retrieval-only eval rerun shows no change (recall@5 0.967, MRR 0.951), and an ingestion smoke test on a real site exercises the pinned fetcher.
- A real-stack pass with real Clerk: create an organization, second account as member, role limits, an MCP client against a personal and an organization token, removal cutting the token within a minute, and a trace visible in Jaeger.
- **Needs the user** (all free): enable Organizations in the Clerk dashboard with membership optional; add `CLERK_SECRET_KEY` to `backend/.env`; a second test account.

## 11. Left to the builder

Module layout, exact response shapes, span names, UI component structure, Jaeger and Prometheus image versions, and how the token's identity reaches an MCP tool (settled by a spike at the start).
