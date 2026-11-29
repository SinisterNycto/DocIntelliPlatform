# Phase 6: frontend rebuild (design)

Status: approved (2026-11-29), including the three decisions at the end. Product facts are in `PRODUCT.md`. Roadmap: `docs/roadmap.md`, phase 6.

## Changed after the build (2026-11-29, user decision)

The public pages below were replaced. The landing page is now a recorded answer beside its source with a thread to the marked sentence, one recorded refusal, and a footer with Source code and Contact. The `/eval` page, its data script and its CI check are deleted, and the app mentions no evaluation or first version. `eval/` is unchanged. See "Landing" in `DESIGN.md`. The parts of this spec about the replay, the trace on the landing page and the eval page no longer apply.

## Intent

DocIntelli is a resume project. A judge with a few minutes should see that answers are grounded and that the system shows its work. A signed-in user should be able to add sources, ask, and check the passage behind a claim.

**Goals:** a good-looking, simple frontend on the phase 5 API; the citation-to-passage moment; a readable retrieval trace; a public landing page that replays real answers; a public eval page.

**Non-goals:** dark mode; a feedback review screen; organizations or roles; a search screen; fixing phase 5's open backend gaps (no document retry, no per-project counts, 500s without CORS headers).

**Anti-goals:** SaaS furniture (product menus, repeated sign-up buttons, FAQ, big footer); claiming sentence-level citations; invented numbers, users or testimonials.

## Approaches

1. **Replace `frontend/src` on `revamp` with new code, keeping the toolchain (picked).** Vite, React 19, TypeScript, Tailwind 4, React Query, React Router, Clerk stay. No v1 screens survive.
2. A second app folder beside the old one. Safer to compare, but leaves dead code to remove later.
3. Restyle the v1 screens. Rejected: a fresh rebuild was asked for, and the v1 chat and upload routes no longer exist.

The landing draft in the main folder (`frontend/landing-analytics`, uncommitted) is reference only and is not edited or copied. How that branch meets `revamp` is decided in phase 8.

## Visual direction: Exhibit File

Chosen from four sketches (`.impeccable/mocks/decision/`, not committed).

- Calm, light, one blue. White work area, cool-tinted rail and evidence column, ink-navy text. Starting values: blue `#1b4fd8`, tint `#eef1f7`, ink `#131a2b`; final tokens go in `DESIGN.md`.
- Type: Public Sans for the interface; Source Serif 4 only for quoted source text. Both self-hosted. Both are OFL-licensed (permissive, but not one of the MIT/BSD/Apache licences the project rule names).
- Signature: every citation is a numbered **exhibit**. The same number appears on the inline marker, the exhibit list under the answer and the tab on the evidence sheet.
- The trace is a dense table, not decoration. Answer and evidence are two clear halves.
- Motion only for state changes; reduced motion respected.

## Screens

| Route | Access | What it holds |
|---|---|---|
| `/` | public | Headline, the replay, three points, eval numbers with limits, GitHub link, one sign-in link |
| `/eval` | public | v1 vs current results, per corpus, how measured, caveats |
| `/sign-in` | public | Clerk |
| `/app` | signed in | Projects: list, create, delete |
| `/app/p/:projectId` and `/t/:threadId` | signed in | Chat workspace |
| `/app/p/:projectId/sources` | signed in | Add and manage sources and documents |

Public routes load without Clerk configured and without a backend.

### Chat workspace

```
+----------------+---------------------------+---+----------------------+
| DocIntelli     | question                  | 1 | Exhibit 1 · title    |
| project        | answer … [1] … [2]        | 2 | heading path, page   |
|                |                           |   | passage (serif),     |
| Threads        | Exhibit 1  title › head   |   | closest sentence     |
| Sources + state| Exhibit 2  title › head   |   | marked · open original|
|                | grounded · helpful? · how |   +----------------------+
| Add a source   | [ ask ........... Send ]  |   | How this was found   |
+----------------+---------------------------+---+----------------------+
```

- **Rail:** project switcher, threads (new, rename, delete), a compact source list with status, link to the sources page.
- **Streaming:** the question appears at once. On `retrieval`, show "Found N passages" and their titles, so the long wait for the first token (about 8 s locally) has content. Tokens stream in. `citations` replaces the text with the validated version without a layout jump.
- **Exhibits:** clicking a marker or list row opens that passage. During a live answer the text comes from the stream; for history it comes from `GET /api/chunks/{id}`. If the chunk is superseded (`active: false`) say so; if gone, say the source was removed.
- **Closest sentence (frontend):** compare the answer sentence carrying `[n]` with each sentence of passage `n` by shared words; mark the best one and label it "closest matching sentence". Below a threshold, or for code and tables, mark nothing and say no single sentence stands out.
- **How this was found:** from `GET /api/messages/{id}/trace`: the standalone question, candidates with dense, BM25, fused, rerank and final rank, which ones were used, stage timings, models, tokens. Traces expire after 30 days: say so.
- **Feedback:** yes or no, with an optional comment on no; can be removed.

Answer states, each visibly different: grounded; refused ("No exhibit: the documents don't contain this"); answered without a valid citation (warning); error (message and ask again; text already streamed is kept); incomplete (stopped); no ready documents yet.

### Sources page

- Add: web page or file URL, sitemap, Git repository, or file upload (PDF up to 25 MB; Markdown, reStructuredText and text up to 5 MB).
- Sources: type, schedule, sync status, counts, errors and `sync.error` codes in plain words; sync now, change schedule, delete.
- Documents: status and progress through `queued → fetching → parsing → embedding → indexing → ready`, error message, delete. Poll while any document or source is unfinished (D10).

### Landing replay

Two real recorded runs from the current stack on a public corpus: one cited answer and one refusal. A script saves the stream events and the trace as a committed fixture. The page plays them with the same components as the app (exhibits, closest sentence, trace), labelled "recorded answer" with model and date. Recording uses the local Ollama model and the existing Pinecone and MongoDB eval setup.

### Eval page

Built by a script from committed `eval/results/*` (the output is committed and a check fails when it is stale), never typed by hand. Shows v1 against the latest results (recall@5, MRR, correctness, faithfulness, refusal accuracy, false refusals) with the limits beside them: the judge is the answering model and was not hand-checked, some questions errored, and the published scores used Gemma 4 rather than the local default. The streaming run's missed first-token target is shown too.

### Everywhere

- Loading skeletons, empty states that say what to do next, errors that name the problem. 429 shows the wait from `Retry-After`; 409 shows its message (one reply per thread; embedder changed). Errors show the request id when there is one. A network failure (including a 500 without CORS headers) gets a plain "couldn't reach the server".
- Keyboard operable, visible focus, labelled controls, streamed answer announced politely, contrast AA.
- Layout: at 1280 px and up, three columns. Below that the trace collapses behind "How this was found". On a phone: one column, the rail becomes a drawer, the exhibit becomes a bottom sheet with its number tabs across the top.

## Code shape

- Typed client generated from `backend/openapi.json` with `openapi-typescript` + `openapi-fetch` (MIT). A check fails when the generated types are stale.
- The stream is read with `fetch` (D9) by one small module, tested on its own; event types come from the OpenAPI components.
- Auth token injection in one place. Markdown stays sanitized.
- Drop unused v1 dependencies (`zustand`, `@clerk/themes`, `class-variance-authority`, `autoprefixer`/`postcss` if Tailwind 4 doesn't need them).
- Tests: Vitest + Testing Library for the stream reader, closest sentence, citation rendering, answer states and forms. One Playwright smoke test: create project, add source, ask, open a citation.

## Decisions (approved)

1. **Project routes (D30).** Change `POST /api/projects/` to `POST /api/projects` returning 201, and drop the trailing slash on the list too, before generating the client; update the eval harness and `openapi.json`. This is cheapest now.
2. **Smoke test auth.** `architecture.md` §10 describes sign in through ingest and ask. Running that for real needs a Clerk test user, Pinecone and a model. Proposal: the Playwright test runs the built app with a test-only sign-in stub and a faked API, so it runs on every push; one manual pass against the real stack closes the phase. The stub must be impossible to enable in a production build.
3. **Fonts** under OFL, as above.

## Done when

All screens work against the running stack; the replay and eval pages work with no backend; `npm run build`, lint, Vitest and the smoke test pass; backend tests pass after the route change; Impeccable critique, audit and polish are done; `DESIGN.md` records the built system.

## Left to the builder

Component boundaries, exact tokens and spacing, the closest-sentence threshold, copy within the rules above, which two questions to record.
