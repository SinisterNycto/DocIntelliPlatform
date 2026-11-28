---
version: 1
slug: "frontend-src-pages-workspace-tsx"
primary_target: "frontend/src/pages/Workspace.tsx"
related_targets: []
---

# Surface: chat workspace and the app around it

Mode: Operate. Code-led build.

Scope: the signed-in app (projects, workspace, sources). The public landing and eval pages reuse its theme and answer components.

Audience and job: a signed-in user asks about a team's documentation and checks the cited passage; a resume judge with a few minutes sees the same pieces in a recorded replay. Primary action: ask a question, then open an exhibit.

Proof and content: real passages with title, heading path and page; the retrieval trace; answer states (grounded, refused, uncited, error, incomplete, no documents). No invented numbers or users.

Constraints: light theme only; citations are passage-level, so a marked sentence is "closest matching sentence"; keyboard operable, contrast AA, reduced motion respected. From 1280 px three columns; below it the trace sits behind "How this was found"; below 768 px one column, rail in a drawer, exhibit in a bottom sheet.

## Direction contract

THESIS: Every claim points at a numbered exhibit; no exhibit, no claim. Refuses the chat-bubble column with footnote links and the SaaS dashboard of cards.

OWN-WORLD: White work area, cool tint #eef1f7 for rail and evidence column, ink #131a2b, one blue #1b4fd8. Public Sans for the interface; Source Serif 4 only for quoted source text. Numbered exhibit tabs, hairline rules, one dense tabular trace. Answer and evidence are two hard halves.

STORY: The visitor sees an answer, follows its number to the passage, sees how it was found, and believes it because a refusal looks just as deliberate.

FIRST VIEWPORT: Left, 268 px tinted rail: DocIntelli, project, sources with status, Add a source. Middle: question at 20 px, answer at 17 px with inline exhibit numbers, exhibit list under a 2 px ink rule, composer with Send at the bottom. Right, about 560 px tinted: number tabs beside a white evidence sheet in serif, the trace table below. Primary action: Send.

FORM: Exhibit File (evidence bundles with numbered tabs), the roll-assigned option, chosen from four sketches. Signature: one exhibit number is the same on the inline marker, the list row and the sheet tab. seed:b4de669d05335ced

FINISH: unreviewed and undocumented is unfinished; this build ends with the finish review, the verdict, DESIGN.md, and every shipping raster carrying its provenance

## Unresolved

Closest-sentence threshold; which two questions the replay records.
