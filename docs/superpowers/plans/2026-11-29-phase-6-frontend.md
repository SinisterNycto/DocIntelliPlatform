# Phase 6: Frontend Rebuild Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the v1 frontend with the "Exhibit File" design on the phase 5 API.

**Architecture:** New `frontend/src` on the existing toolchain. A typed client generated from `backend/openapi.json`, a small SSE reader and a pure turn reducer feed presentation components that the public replay reuses. Public routes need neither Clerk nor a backend.

**Tech Stack:** React 19, TypeScript, Vite 8, Tailwind 4, React Router 7, TanStack Query 5, Clerk, openapi-typescript + openapi-fetch, react-markdown + rehype-sanitize, Vitest + Testing Library, Playwright.

**Spec:** `docs/superpowers/specs/2026-11-29-phase-6-frontend-design.md` (also read `PRODUCT.md`). The chosen sketch is `.impeccable/mocks/decision/assigned.html` / `1-exhibit-file.png` (local, not committed).

## Global Constraints

- Branch `revamp`, in the worktree `.claude/worktrees/phase-5`. Never push. Commit messages lowercase, conventional, **no Claude credit or mention**.
- Do not touch the main folder checkout (`frontend/landing-analytics` work), and do not copy from it.
- New dependencies must be MIT/BSD/Apache/ISC. Exception approved: Public Sans and Source Serif 4 (OFL), self-hosted via `@fontsource-variable/*`.
- Light theme only. Blue `#1b4fd8`, tint `#eef1f7`, ink `#131a2b`. Public Sans for the interface; Source Serif 4 only for quoted source text.
- Vocabulary: a citation is an "Exhibit n"; the marked sentence is labelled "closest matching sentence", never "the cited sentence".
- No SaaS furniture. No invented numbers, users or testimonials.
- All markdown from the API goes through `rehype-sanitize`. No `dangerouslySetInnerHTML`.
- Breakpoints: ≥1280 px three columns; below, trace collapsed behind "How this was found"; below 768 px one column, rail in a drawer, exhibit in a bottom sheet.
- Keyboard operable, visible focus, labelled controls, contrast AA, `prefers-reduced-motion` respected.
- Per task: `cd frontend && npm test && npm run lint && npm run build` all pass before commit.
- UI tasks: read the impeccable `reference/craft-floor.md` and `reference/operate.md` before editing.

## Review Focus

1. Stream drops mid-answer, ends with no terminal event, or splits a UTF-8 character across chunks → text kept, error state shown, no garbled characters. (Task 4)
2. User switches thread or leaves while an answer streams → request aborted, no tokens appear elsewhere. (Task 8)
3. `arr[1]` or `[1]` inside code, tables or raw HTML in answers and passages → not turned into exhibits, nothing executes. (Task 5)
4. Citation in history whose chunk is superseded or deleted → said plainly, no crash. (Task 5)
5. 401, 409 or 429 on send → the typed question is not lost; the message names the problem and the wait. (Task 8)

## File map

```
frontend/src/
  main.tsx, router.tsx, index.css
  api/      schema.d.ts (generated), client.ts, errors.ts, stream.ts, queries.ts
  auth/     provider.tsx, provider.stub.tsx, AuthLayout.tsx
  ui/       Button, Field, Dialog, Notice, Skeleton, EmptyState
  features/evidence/  markers.ts, closestSentence.ts, AnswerText, ExhibitList, ExhibitSheet, TracePanel
  features/chat/      turn.ts, useSendMessage.ts, Answer, Composer, ThreadList, Feedback, Rail
  features/sources/   AddSource, SourceTable, DocumentTable, status.ts
  pages/    Landing, Eval, SignIn, Projects, Workspace, Sources, NotFound
  demo/     playback.ts, runs.json
  data/     eval.json (generated)
frontend/scripts/build-eval-data.mjs     frontend/e2e/smoke.spec.ts
eval/tools/record_demo.py
```

---

### Task 1: Project routes without trailing slash, create returns 201

**Files:** Modify `backend/app/api/projects.py`, `backend/openapi.json` (via `make openapi`), `eval/harness/client.py`, backend tests and `eval/tests` that call `/api/projects/`, `docs/architecture.md` (only if it spells the old route).

**Produces:** `GET /api/projects` → 200 `ProjectOut[]`; `POST /api/projects` → 201 `ProjectOut`.

- [ ] Change tests first: every `"/api/projects/"` becomes `"/api/projects"`; create assertions expect 201; eval fake routes become `r"/api/projects"` returning `(201, …)`.
- [ ] Run `cd backend && .venv/bin/pytest -q tests/test_projects.py tests/test_validation.py` (Docker running). Expect failures.
- [ ] Route paths `""`, `status_code=201`. Check the redirect behaviour: add `test_trailing_slash_is_not_the_route` asserting `(await client.get("/api/projects/")).status_code in (307, 404)`.
- [ ] Update `eval/harness/client.py:create_project`, run `make openapi`.
- [ ] `cd backend && .venv/bin/pytest -q && .venv/bin/ruff check . ../eval`; `cd eval && ../backend/.venv/bin/pytest -q`. All pass.
- [ ] Commit `feat(api): create projects with 201 on /api/projects`.

### Task 2: Foundation: design contract, theme, router, UI pieces, test setup

**Files:** Delete all of `frontend/src`; create `main.tsx`, `router.tsx`, `index.css`, `ui/*`, `pages/NotFound.tsx`, placeholder pages, `vitest.config.ts`, `src/test/setup.ts`; modify `package.json`, `index.html`, `public/favicon.svg`.

**Produces:**
- Tailwind theme tokens: colours `ink`, `muted`, `line`, `tint`, `blue`, `mark`, `danger`, `warn`; fonts `font-sans`, `font-serif`.
- `Button({variant?: 'primary'|'secondary'|'quiet'|'danger', busy?: boolean} & ButtonHTMLAttributes)`; `Field({label, hint?, error?, children})`; `Dialog({open, title, onClose, children})` (native `<dialog>`); `Notice({tone: 'info'|'warn'|'error', title, children?, action?})`; `Skeleton({className})`; `EmptyState({title, children, action?})`.
- Routes: `/`, `/eval`, `/sign-in/*`, `/app`, `/app/p/:projectId`, `/app/p/:projectId/t/:threadId`, `/app/p/:projectId/sources`, `*`. App and sign-in routes are lazy-loaded.

- [ ] Write the surface brief with the direction contract before any UI code: `impeccable surface-brief write frontend/src/pages/Workspace.tsx <body>` with the six blocks from the spec, FORM line `seed:b4de669d05335ced`, and the FINISH line from impeccable `new-work.md` §5.
- [ ] Dependencies: add `@fontsource-variable/public-sans`, `@fontsource-variable/source-serif-4`, dev `vitest`, `@testing-library/react`, `@testing-library/user-event`, `@testing-library/jest-dom`, `jsdom`. Remove `zustand`, `@clerk/themes`, `class-variance-authority`, `autoprefixer`, `postcss` and the `overrides` block. Script `"test": "vitest run"`.
- [ ] Test `router.test.tsx`: unknown path shows "Page not found" with a link home; `/` renders with `VITE_CLERK_PUBLISHABLE_KEY` unset (public routes never import Clerk).
- [ ] Test `Dialog.test.tsx`: has an accessible name equal to `title`; Escape calls `onClose`.
- [ ] Implement; run test, lint, build. Commit `feat(ui): new frontend foundation and theme`.

### Task 3: Typed client and auth

**Files:** Create `api/schema.d.ts`, `api/client.ts`, `api/errors.ts`, `api/queries.ts`, `auth/provider.tsx`, `auth/provider.stub.tsx`, `auth/AuthLayout.tsx`, `pages/SignIn.tsx`, `.env.example`; modify `package.json`, `vite.config.ts`, `router.tsx`.

**Produces:**
- `npm run api` = `openapi-typescript ../backend/openapi.json -o src/api/schema.d.ts`. If the peer range rejects TypeScript 6, add an npm `overrides` entry for it, not `--legacy-peer-deps`.
- `type Schema = components['schemas']` exported from `api/client.ts`.
- `createApi(getToken: () => Promise<string|null>, baseUrl = API_URL)` → openapi-fetch client; `useApi()`; `API_URL = import.meta.env.VITE_API_URL ?? 'http://localhost:8000'`.
- `class ApiError extends Error { status: number; requestId: string|null; retryAfterS: number|null }`; `unwrap<T>(p: Promise<{data?: T; error?: unknown; response: Response}>): Promise<T>`; `toApiError(response: Response, body: unknown): ApiError`; `describeError(e: unknown): {title: string; detail: string}`.
- Auth module `@/auth/provider` exports `AuthProvider`, `useAuthToken()`, `SignInScreen`, `AccountButton`. `vite --mode e2e` aliases it to `provider.stub.tsx` (always signed in, token `e2e-stub-token`).
- `queries.ts`: hooks `useProjects`, `useProject(id)`, `useSources(projectId)`, `useDocuments(projectId)`, `useThreads(projectId)`, `useMessages(threadId)`, `useChunk(chunkId|null)`, `useTrace(messageId|null)`; keys `['projects']`, `['sources', pid]`, `['documents', pid]`, `['threads', pid]`, `['messages', tid]`, `['chunk', id]`, `['trace', id]`.

- [ ] Test `errors.test.ts`:
```ts
it('reads detail, request id and retry-after', () => {
  const e = toApiError(new Response(null, {status: 429, headers: {'Retry-After': '30'}}), {detail: 'rate limit exceeded', request_id: 'r1'})
  expect([e.status, e.retryAfterS, e.requestId, e.message]).toEqual([429, 30, 'r1', 'rate limit exceeded'])
})
it('describes a network failure plainly', () => {
  expect(describeError(new TypeError('Failed to fetch')).title).toBe("Couldn't reach the server")
})
it('names the wait on 429', () => { /* detail contains "30 seconds" */ })
```
A 422 body (`detail` as a list) becomes the joined `msg` values; assert it.
- [ ] Test `client.test.ts`: with a stubbed `fetch`, a request carries `Authorization: Bearer t1` and hits `/api/projects`.
- [ ] Test `auth` without a publishable key: `/app` shows "Sign-in is not configured".
- [ ] Implement. 401 from any query shows "Your session ended" with a sign-in link (QueryClient default error UI via `Notice`).
- [ ] Verify the stub is absent from production: `npm run build && ! grep -rq e2e-stub-token dist`.
- [ ] CI frontend job: add `npm test`, and `npm run api && git diff --exit-code src/api/schema.d.ts`. Commit `feat(ui): typed api client and auth`.

### Task 4: Stream reader and turn state

**Files:** Create `api/stream.ts`, `features/chat/turn.ts` and their tests.

**Produces:**
```ts
type StreamEvent =
  | {type: 'retrieval'; data: Schema['RetrievalEvent']} | {type: 'token'; data: Schema['TokenEvent']}
  | {type: 'citations'; data: Schema['CitationsEvent']} | {type: 'done'; data: Schema['DoneEvent']}
  | {type: 'error'; data: Schema['ErrorEvent']}
readSse(body: ReadableStream<Uint8Array>): AsyncGenerator<StreamEvent>
streamAnswer(o: {token: string|null; threadId: string; content: string; signal: AbortSignal; baseUrl?: string}): AsyncGenerator<StreamEvent>  // non-2xx throws ApiError
NOT_FOUND: string; NO_DOCUMENTS: string
type AnswerState = 'waiting'|'streaming'|'grounded'|'refused'|'uncited'|'no-documents'|'error'|'incomplete'
type Turn = {question: string; state: AnswerState; query: string|null; passages: Schema['PassageOut'][]; content: string; citations: Schema['CitationOut'][]; messageId: string|null; error: {code: string; message: string}|null}
startTurn(question: string): Turn
applyEvent(turn: Turn, event: StreamEvent): Turn
endOfStream(turn: Turn): Turn   // not terminal -> state 'error', content kept
stateOfMessage(m: Schema['MessageOut']): AnswerState
```

- [ ] Tests for `readSse`, building a stream from byte chunks: two events in one chunk; one event split at every byte (include "é" and "→" in the data); `\r\n` line ends; comment lines (`: ping`) ignored; unknown event names ignored; a trailing partial event dropped.
- [ ] Tests for `applyEvent`: retrieval → `waiting` with passages; tokens append and give `streaming`; `citations` **replaces** content; `done` with `grounded` → `grounded`, with `refused` → `refused`, neither → `uncited`; content `NO_DOCUMENTS` → `no-documents`; `error` keeps streamed text and gives `error`.
- [ ] `endOfStream` on a `streaming` turn → `state: 'error'`, content unchanged, message "The connection ended before the answer finished."
- [ ] `stateOfMessage`: `status` error/incomplete first; then `NO_DOCUMENTS`; then refusal (case, quotes, end punctuation ignored, as `app/rag/citations.py:is_refusal`); then `grounded`.
- [ ] Test that both constants appear verbatim in `../backend/app/rag/citations.py` and `answer.py` (join Python's split string literals before comparing).
- [ ] Implement, pass, commit `feat(chat): sse reader and turn state`.

### Task 5: Evidence: markers, closest sentence, exhibits

**Files:** Create `features/evidence/{markers.ts,closestSentence.ts,AnswerText.tsx,ExhibitList.tsx,ExhibitSheet.tsx}` and tests.

**Consumes:** `Schema['CitationOut']`, `Schema['PassageOut']`, `useChunk`.

**Produces:**
```ts
claimBefore(answer: string, n: number): string                       // sentence carrying [n]
closestSentence(claim: string, passage: string): {start: number; end: number} | null
AnswerText({content, citations, active: number|null, onOpen(n)})
ExhibitList({citations, active, onOpen})
type Exhibit = {n: number; label: string; url: string|null; page: number|null; headingPath: string[]; text: string; active: boolean}
ExhibitSheet({numbers: number[]; selected: number; exhibit: Exhibit|null; claim: string; status: 'ready'|'loading'|'gone'; onSelect(n); onClose?()})
```
Markers follow `app/rag/citations.py`: `[n]` or `[n, m]`, not inside inline or fenced code, not glued to a word, only numbers present in `citations`. Implement as a small remark plugin over text nodes so code nodes are never visited.

Closest sentence: lowercase alphanumeric words, English stopwords removed; score = shared unique words / claim's unique words; take the best, first on ties; return `null` when fewer than 2 words are shared, the score is below 0.3, or the sentence lies in a code block or table. Offsets index into `passage`.

- [ ] Tests: marks the second of two sentences when it matches; `null` for unrelated claim; `null` inside a fenced block and a table row; "e.g." and "15.3.5" do not split sentences.
- [ ] Tests `AnswerText`: `"x [1] and arr[1] and `y[1]`"` yields exactly one button named "Exhibit 1"; `[7]` without a citation stays text; `<img src=x onerror=alert(1)>` renders no `img`; the active marker has `aria-pressed="true"`; links get `rel="noreferrer noopener"`.
- [ ] Tests `ExhibitSheet`: heading path and page shown; mark present with "closest matching sentence"; without a match "No single sentence stands out"; `status="gone"` says "This source has since been removed"; `active: false` says "This source has changed since the answer"; tabs are a `tablist`, arrow keys move; "Open original" only for http(s) urls.
- [ ] Implement. Passage renders as sanitized markdown in `font-serif`; the mark is applied by splitting the matched range, falling back to no mark if the range crosses a block boundary (add a test).
- [ ] Commit `feat(evidence): exhibits with closest matching sentence`.

### Task 6: Projects page

**Files:** Create `pages/Projects.tsx`, test; `ui` header with `AccountButton`.

- [ ] Tests (fake API via stubbed `fetch`): loading shows skeletons; empty shows "No projects yet" with a create action; create posts `{name, description}` and navigates to `/app/p/{id}/sources`; delete asks for confirmation naming the project, then `DELETE`; 403 `project limit reached` shown next to the form; the name field is required and capped at 100.
- [ ] Implement, pass, commit `feat(ui): projects page`.

### Task 7: Sources page

**Files:** Create `features/sources/{status.ts,AddSource.tsx,SourceTable.tsx,DocumentTable.tsx}`, `pages/Sources.tsx`, tests.

**Produces:** `isWorking(sources, documents): boolean` (any document not `ready`/`failed`, or source `queued`/`running`); `syncErrorText(code: string, message: string): string`; `STATUS_LABEL: Record<Schema['DocumentOut']['status'], string>`. `useSources`/`useDocuments` refetch every 2000 ms while `isWorking`. The workspace rail reuses `STATUS_LABEL`.

- [ ] Tests: each add form (URL; sitemap with `max_pages`, `path_prefix`; Git with `ref`, `paths`; upload) posts exactly the schema's fields, omitting empty optional ones; default schedules `off`, `weekly`, `weekly`; upload rejects other extensions and files over 25 MB before sending (`.pdf .md .markdown .mdx .rst .txt`, matching what `backend/app/api/documents.py` accepts: read it and use its list); server 400/409 detail shown by the form, input kept.
- [ ] Tests: `isWorking` truth table; progress shown as "Embedding 14 of 22"; `removal_skipped`, `no_documents`, `partial_discovery`, `transient`, `robots_unavailable`, `stuck`, `enqueue_failed`, `internal` each map to plain text, unknown codes fall back to the message; "Sync now" disabled while running; delete confirms and says documents go too.
- [ ] Implement, pass, commit `feat(sources): add, watch and manage sources`.

### Task 8: Chat workspace

**Files:** Create `features/chat/{useSendMessage.ts,Answer.tsx,Composer.tsx,ThreadList.tsx,Feedback.tsx,Rail.tsx}`, `pages/Workspace.tsx`, tests.

**Consumes:** Tasks 4, 5, 7.

**Produces:** `useSendMessage(threadId): {turn: Turn|null; send(content): Promise<boolean>; error: unknown}` (false when the request never started); `Answer({question, state, content, citations, passagesFound, error, active, onOpen, onRetry})` — pure, reused by the replay. Workspace holds `{messageId|'live', n}` as the selected exhibit.

- [ ] Tests: on first send with no thread, `POST /threads` then stream, URL becomes `/t/{id}`; after `retrieval` shows "Found 5 passages" with their labels; after `done` the history is refetched and the live turn does not appear twice; Send disabled while a reply runs; Enter sends, Shift+Enter newlines; 4000-character cap.
- [ ] Tests for states: refused shows "No exhibit: the documents don't contain this"; uncited shows a warning "No passage was cited"; error shows message plus "Ask again"; incomplete says "Stopped before finishing"; zero ready documents shows an empty state linking to Sources.
- [ ] Review focus 2: switching thread mid-stream aborts the signal and the new thread shows none of the text.
- [ ] Review focus 5: 429, 409 and 401 on send leave the question in the box and show `describeError`.
- [ ] Opening a marker in history fetches `/api/chunks/{id}`; 404 gives `status="gone"`.
- [ ] Threads: new, rename, delete with confirm; 409 on delete shown. Older messages load with "Load earlier" using `next_cursor`.
- [ ] Feedback: "Helpful?" Yes / No; No opens an optional comment (1000 max); `PUT` / `DELETE`; current rating shown with `aria-pressed`.
- [ ] Streamed answer region `aria-live="polite"`, `aria-busy` while running; do not auto-scroll if the user scrolled up.
- [ ] Implement, pass, commit `feat(chat): streaming workspace with exhibits`.

### Task 9: Trace panel and small screens

**Files:** Create `features/evidence/TracePanel.tsx`, test; modify `pages/Workspace.tsx`, `features/chat/Rail.tsx`.

**Produces:** `TracePanel({trace: Schema['TraceOut']|null; status: 'ready'|'loading'|'gone'|'none'})`.

- [ ] Tests: shows the standalone question; one row per candidate with dense, BM25, fused, rerank, final; rows with `final_rank != null` marked "used"; null values render as "–"; timings in ms/s with null stages omitted; models and tokens; 404 says "Traces are kept for 30 days"; `reranker: null` says no reranker.
- [ ] Layout per Global Constraints: collapsible trace below 1280 px; below 768 px a drawer for the rail and a bottom sheet for the exhibit (focus moves in, Escape closes, focus returns to the marker; test with a matchMedia stub).
- [ ] Look at it: run `npm run dev -- --mode e2e` with a small mock or the real stack, screenshot at 1440×900, 1280×800, 390×844; no horizontal scroll.
- [ ] Commit `feat(ui): retrieval trace and small-screen layout`.

### Task 10: Landing page and recorded replay

**Files:** Create `eval/tools/record_demo.py`, `eval/tests/test_record_demo.py`, `frontend/src/demo/{playback.ts,runs.json}`, `pages/Landing.tsx`, tests.

**Produces:** `runs.json`: `{id: 'cited'|'refused', question, recorded_at, model, corpus, events: {t_ms, event, data}[], trace: TraceOut}[]`. `playback(run, {maxGapMs: 600}): {at: number; event: StreamEvent}[]`.

- [ ] Recorder test with the harness's fake API: output holds events in order with increasing `t_ms`, plus the trace; no token, header or `user_id` anywhere in the output.
- [ ] Implement `record_demo.py --project ID --question Q --id cited --out PATH` using `eval/harness` client auth and base URL.
- [ ] Record on the public httpx corpus (BSD-licensed; attribute it on the page): start the eval stack with the Ollama command in `CLAUDE.md`, create a thread, record one answerable and one unanswerable question. Check the cited answer's marker really supports its claim; re-record or pick another question if not. Never hand-edit the fixture.
- [ ] Tests: `playback` caps gaps at 600 ms and keeps order; reduced motion shows the final answer at once; "Skip" jumps to the end; clicking a marker opens its exhibit; the label shows "Recorded answer", model, date and the real time to first token.
- [ ] Page: headline, the replay (using `Answer`, `ExhibitSheet`, `TracePanel`), three points (text stays home; cited or refused; measured), numbers from `data/eval.json` (Task 11 may land first) with their limits, links to `/eval`, GitHub, sign-in once. No fetch to the API (test: `fetch` never called).
- [ ] Commit `feat(landing): replay of recorded answers`.

### Task 11: Eval page

**Files:** Create `frontend/scripts/build-eval-data.mjs`, `src/data/eval.json`, `pages/Eval.tsx`, tests.

**Produces:** `npm run eval-data` (`--check` exits 1 when the committed file differs). Shape: `{v1, current, stream}`, each `{label, started_at, generator_model, judge_model, items, overall, corpora}`; sources `eval/results/v1`, `v2-phase4` (answers), `v2-phase5-retrieval` (as `current.retrieval`), `v2-phase5-stream`.

- [ ] Tests: `current.overall["recall@5"]` equals the summary file's value; page shows v1 and current side by side for recall@5, MRR, correctness, faithfulness, refusal accuracy, false refusals; per-corpus table; caveats: judge is the answering model and not hand-checked; errored questions count; published scores use Gemma 4, the local default is llama3.1:8b; stream run is handbook only and its first-token p95 of 12.3 s misses the < 6 s target.
- [ ] CI: `npm run eval-data -- --check`. Tables scroll inside their own box on phones.
- [ ] Commit `feat(eval-page): committed results in the app`.

### Task 12: Smoke test, CI, docker and env

**Files:** Create `frontend/e2e/smoke.spec.ts`, `frontend/playwright.config.ts`; modify `package.json`, `.github/workflows/ci.yml`, `docker-compose.yml` (only if the frontend needs env), `frontend/.env.example`, `.gitignore`.

- [ ] Spec (`vite build --mode e2e --outDir dist-e2e` + preview; API faked with `page.route`, SSE body from the recorded run): create project → add URL source → status reaches Ready → ask → answer streams → click "Exhibit 1" → sheet shows the passage with a mark. A second test: `/` and `/eval` make no request to the API.
- [ ] `npm run e2e` passes locally; CI installs chromium (`npx playwright install --with-deps chromium`) and runs it.
- [ ] `npm audit --omit=dev` clean; license check of new packages.
- [ ] Commit `test(ui): playwright smoke test`.

### Task 13: Finish: review, real-stack pass, docs

- [ ] Impeccable `critique`, `audit`, `polish` on landing, eval, projects, sources and workspace; `impeccable detect --json --changed`; fix findings. Finish review and `DESIGN.md` per `new-work.md` §7.
- [ ] Manual pass on the real stack with real sign-in (ask the user to sign in; never type their password): create project, add source, ingest to ready, ask, open exhibit, open trace, give feedback, delete.
- [ ] Whole-branch review; fix critical and important findings.
- [ ] Verify: backend, eval, `npm test`, lint, build, e2e; `git log --format=%B | grep -i claude` prints nothing.
- [ ] Update `docs/roadmap.md` and `CLAUDE.md` Status (what was built, what was left open), commit `docs: phase 6 complete, session notes`, then stop and ask before phase 7.
