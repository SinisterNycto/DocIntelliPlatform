# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Users

- **Judges of the author's resume** (recruiters and engineers). They arrive from a resume or GitHub link, have minutes at most, usually do not sign in, and want to see that the thing is real and well built.
- **A signed-in user** asking questions about a team's documentation: they add sources, wait for ingestion, ask, and check the cited passage.

## Product Purpose

A privacy-first documentation assistant. It answers questions from the documents a user added, cites the passages it used, and refuses when the documents do not contain the answer. DocIntelli is a personal resume project, not a SaaS: success is a viewer understanding and trusting what was built.

## Positioning

Document text stays on infrastructure the user controls (MongoDB holds text, Pinecone holds only vectors and opaque ids, the LLM is local by default). Answers are cited or refused. Retrieval quality is measured by a committed eval suite, with v1 as the baseline.

## Operating Context

- Projects hold sources (web page, sitemap, Git repository) and uploads (PDF, Markdown, text).
- Ingestion is a visible state machine; the UI polls while any document is unfinished.
- Chat is thread-scoped and streams over server-sent events. The first token can take around 8 seconds on the local model.
- Every answer stores a trace in the backend; the app does not show it (user decision, 2026-11-29: it is a developer's view). Users can rate answers.
- Identity is Clerk.

## Capabilities and Constraints

- The API contract is `backend/openapi.json`; the frontend uses a client generated from it.
- Citations are **passage-level** (`[n]` maps to a chunk). Any sentence marked inside a passage is chosen by the frontend as the closest match and must be labelled that way.
- No per-project counts and no single-document retry in the API.
- React, TypeScript, Vite, Tailwind, React Query, Clerk. New dependencies must be MIT, BSD or Apache compatible.
- Deployment (phase 8, `docs/deploy.md`): static frontend on Vercel at a `*.vercel.app` address; the API stack on one free VM (Hugging Face Space as the fallback). Nothing paid; Clerk stays a development instance, so its "Development mode" banner shows. The hosted site is the whole app with `HOSTED_MODE` on: daily question caps, per-person project and document limits, and a notice where documents are added that they are stored on the demo server and sent to Gemini (D36).

## Brand Commitments

- Name: DocIntelli.
- Light look: one blue and one yellow highlighter, the same on the landing page and in the app (see `DESIGN.md`).
- Phrase "cited or refused".
- Copy is plain and states limits. The app says "Sources", "Conversations" and "New chat"; never "exhibit", scores, model names, traces or developer words (user decision, 2026-11-29).

## Evidence on Hand

- Eval results in `eval/results/` and their explanation in `eval/README.md`. Numbers must be quoted with their limits (the judge is the answering model and was not hand-checked; some questions errored).
- Public corpora used for eval: httpx docs, RFC 9110, and a fictional company handbook.
- No users, testimonials, customers or pricing exist. Do not invent them.

## Product Principles

1. Show the evidence: every claim in an answer leads back to a passage.
2. Never claim more than the system knows.
3. App first; the landing page only shows the app. It shows no evaluation scores and does not compare versions (user decision, 2026-11-29): a first-time visitor has no context for them.
4. Simple over complete: no SaaS furniture (product menus, repeated sign-up buttons, FAQ, big footer).

## Accessibility & Inclusion

Keyboard operable, visible focus, readable contrast, reduced-motion respected, usable on a phone.
