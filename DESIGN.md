---
name: DocIntelli
description: "Blue side rail: a light documentation assistant where every claim points at a numbered source, shown as a page beside the answer."
colors:
  white: "#ffffff"
  ink: "#131a2b"
  muted: "#556079"
  line: "#d5dbe6"
  faint: "#e9edf6"
  tint: "#eef1f7"
  page: "#f4f6fc"
  blue: "#1b4fd8"
  navy: "#12307f"
  wash: "#e3eaff"
  chip: "#eef2ff"
  stack: "#cbd8ff"
  pale: "#d5deff"
  mark: "#dbe6ff"
  highlight: "#ffe27a"
  ok: "#0c6b47"
  ok-wash: "#e3f6ec"
  busy: "#7a5600"
  busy-wash: "#fff4c9"
  danger: "#b42318"
  danger-wash: "#fbeceb"
  warn: "#8a5300"
  warn-wash: "#f8f1e5"
  control-border: "color-mix(in srgb, #556079 75%, white)"
typography:
  display:
    fontFamily: "Public Sans Variable, ui-sans-serif, system-ui, sans-serif"
    fontSize: "clamp(2.25rem, 4vw, 3.75rem)"
    fontWeight: 800
    lineHeight: 1.02
    letterSpacing: "-0.04em"
  headline:
    fontFamily: "Public Sans Variable, ui-sans-serif, system-ui, sans-serif"
    fontSize: "1.625rem"
    fontWeight: 800
    lineHeight: 1.15
    letterSpacing: "-0.025em"
  title:
    fontFamily: "Public Sans Variable, ui-sans-serif, system-ui, sans-serif"
    fontSize: "1rem"
    fontWeight: 800
  body:
    fontFamily: "Public Sans Variable, ui-sans-serif, system-ui, sans-serif"
    fontSize: "0.875rem"
    fontWeight: 400
    lineHeight: 1.5
  answer:
    fontFamily: "Public Sans Variable, ui-sans-serif, system-ui, sans-serif"
    fontSize: "0.96875rem"
    fontWeight: 400
    lineHeight: 1.7
  quote:
    fontFamily: "Source Serif 4 Variable, ui-serif, Georgia, serif"
    fontSize: "0.96875rem"
    fontWeight: 400
    lineHeight: 1.65
  small:
    fontFamily: "Public Sans Variable, ui-sans-serif, system-ui, sans-serif"
    fontSize: "0.78rem"
  label:
    fontFamily: "Public Sans Variable, ui-sans-serif, system-ui, sans-serif"
    fontSize: "0.75rem"
    fontWeight: 700
rounded:
  marker: "5px"
  control: "10px"
  chip: "0.75rem"
  card: "1rem"
  pill: "9999px"
spacing:
  "1": "0.25rem"
  "2": "0.5rem"
  "3": "0.75rem"
  "4": "1rem"
  "5": "1.25rem"
  "6": "1.5rem"
  "9": "2.25rem"
components:
  button-primary:
    backgroundColor: "{colors.blue}"
    textColor: "{colors.white}"
    rounded: "{rounded.control}"
    padding: "0.375rem 1rem"
    height: "2.5rem"
  button-secondary:
    backgroundColor: "{colors.white}"
    textColor: "{colors.ink}"
    rounded: "{rounded.control}"
    height: "2.5rem"
  button-quiet:
    textColor: "{colors.blue}"
    rounded: "{rounded.control}"
  button-danger:
    backgroundColor: "{colors.danger}"
    textColor: "{colors.white}"
    rounded: "{rounded.control}"
  input:
    backgroundColor: "{colors.white}"
    textColor: "{colors.ink}"
    rounded: "{rounded.control}"
    height: "2.5rem"
  card:
    backgroundColor: "{colors.white}"
    textColor: "{colors.ink}"
    rounded: "{rounded.card}"
  rail:
    backgroundColor: "{colors.blue}"
    textColor: "{colors.white}"
    width: "14.5rem"
  rail-link-current:
    backgroundColor: "{colors.white}"
    textColor: "{colors.navy}"
    rounded: "{rounded.control}"
  question:
    backgroundColor: "{colors.blue}"
    textColor: "{colors.white}"
    rounded: "{rounded.card}"
  source-marker:
    backgroundColor: "{colors.wash}"
    textColor: "{colors.blue}"
    rounded: "{rounded.marker}"
    height: "1.1875rem"
  source-marker-active:
    backgroundColor: "{colors.blue}"
    textColor: "{colors.white}"
  source-chip:
    backgroundColor: "{colors.white}"
    textColor: "{colors.ink}"
    rounded: "{rounded.chip}"
  source-chip-selected:
    backgroundColor: "{colors.chip}"
  kind-pill-selected:
    backgroundColor: "{colors.wash}"
    textColor: "{colors.navy}"
    rounded: "{rounded.pill}"
  status-ready:
    backgroundColor: "{colors.ok-wash}"
    textColor: "{colors.ok}"
    rounded: "{rounded.pill}"
  status-reading:
    backgroundColor: "{colors.busy-wash}"
    textColor: "{colors.busy}"
    rounded: "{rounded.pill}"
  status-failed:
    backgroundColor: "{colors.danger-wash}"
    textColor: "{colors.danger}"
    rounded: "{rounded.pill}"
---

# Design System: DocIntelli

## Overview

**Creative North Star: "Blue side rail"**

The same product on both sides of sign-in: the landing's blue, its yellow highlighter and its heavy headings. Inside, a solid blue rail holds where you are; the work sits on white cards over a pale ground; and the source of an answer is a white page floating beside it, with the matching sentence in yellow. Every claim points at a number, and the same number is on the inline marker, on the chip under the answer and on the button on the page.

The system is light only. Text is small and calm (14px, answers 15.5px, page titles 26px); the finish comes from depth, hierarchy and hover and focus states, not size.

**Key Characteristics:**
- Numbered sources as the one navigational device between answer and passage.
- Blue rail, pale ground, white cards with a soft deep shadow.
- One blue, one highlighter. Status colours only beside a word.
- Plain words: no scores, model names, traces or developer terms.

## Colors

The theme clears Tailwind's default palette; these are the only colours.

- **Blue** (`blue`): rail, primary buttons, links, source numbers, the question bubble, focus ring.
- **Highlight** (`highlight`): the closest matching sentence, the middle page of a project's stack, the account picture, an error line on the rail, and the landing's thread.
- **Navy / Wash / Chip / Stack** (`navy`, `wash`, `chip`, `stack`): blue's family for the current item, number badges and icon tiles, the selected chip, and dashed borders.
- **Pale** (`pale`): secondary text on solid blue only. On the white-tinted current row use white.
- **White / Page / Faint** (`white`, `page`, `faint`): cards and the reading column, the ground behind them, rules inside a card.
- **Ink / Muted / Line** (`ink`, `muted`, `line`): text, secondary text, default borders. `tint` is the ground of code.
- **Control Edge** (`control-border`): input and composer borders, darker than `line` so the box reaches 3:1.
- **Status** (`ok`, `busy`, `danger`, `warn`, each with a wash): Ready, Reading, Failed, and warnings. The word carries the meaning.
- **Mark** (`mark`): text selection and hover on a number. Not the sentence highlight.

## Typography

Public Sans runs the interface; Source Serif 4 appears only where the words belong to a source document; the default monospace stack for code. Emphasis is by weight: 800 for headings and numbers, 700 for names and buttons, 400 for reading.

- **Headline** (26px, 800): page titles in the app. **Display** is the landing headline only.
- **Title** (16px, 800): card headings, dialog titles. The passage page's name is 15px.
- **Body** (14px, 1.5): everything in the app (the `.app` class; the landing keeps 15px).
- **Answer** (15.5px, 1.7, at most 62ch). **Quote** (serif, 15.5px, 1.65).
- **Small** (12.5px): details, hints, captions. **Label** (12px): pills, rail headings.

## Layout

- **Rail:** 14.5rem from 1280 px, 13rem from 1024, 15rem from 768 (12rem on a short landscape screen). Wordmark, project switcher (when a project is chosen), Projects / Chat / Sources, on the chat screen the conversations, and the account at the foot. On a screen under 30rem tall the whole rail scrolls.
- **Below 768 px:** a blue bar with a menu button, the conversation's name or the wordmark, and the account; the rail becomes a blue drawer; the passage a white bottom sheet (at most 85dvh).
- **Projects:** a title row with "New project", then cards in one, two or three columns by the column's width (at most 65.5rem), with a dashed "New project" tile. The form opens in a dialog.
- **Sources:** "Add a source" card, then one card of source rows, then "Documents" as the same kind of rows. Rows rearrange by the card's width, not the window's.
- **Chat:** a white conversation column (centred, at most 52rem) and, from 1024 px or on a landscape screen, the passage column on the pale ground (up to 27.5rem); on an upright tablet it sits under the conversation (3:2).

On coarse pointers, buttons and rows grow to 44 px and inputs use 16px text. Wide tables and code scroll in their own box; code on the passage page wraps.

## Elevation & Depth

- **Page** (`shadow-page`): every card, the passage page, dialogs and the bottom sheet.
- **Float** (`shadow-float`): the composer.
- Chips, pills and inputs are drawn with 1 to 1.5px rings, not shadows.

Motion is short: 150 ms colour changes, a project card lifting 2 px on hover, progress bars easing, a 200 ms drawer slide. Reduced motion collapses all of it.

## Shapes

5px on number badges, 10px on buttons, inputs and rail rows, 12px on chips and notices, 16px on cards, dialogs and the sheet. Pills for the source kinds, statuses and the composer. The question bubble has one tight corner (bottom right).

## Landing

The public page keeps its own look and shares only the tokens, `AnswerText` and `Passage`. Rules scoped to `.hero-answer` and `.hero-page` keep it as designed when those components change; check it with screenshots before and after.

- **Blue field:** the first screen is solid `blue` with white text. A recorded question and answer sit beside the cited passage on one white page, which has a numbered button for each passage. No scores are shown.
- **Thread:** from 1024 px a `highlight` line runs from the picked number, under its line of text, to the marked sentence. It never crosses the words. Narrower screens have no thread; picking a number brings the page into view.
- **Depth:** the page casts a large shadow and tilts one degree.
- **Motion:** the page moves to the second source once, after 4 s; the mark sweeps and the thread draws. Reduced motion: none of it.
- **Copy for a first visit:** the answer stays short (220 characters at most, tested). No model name or scores (user decision).
- **Below:** a recorded refusal, then an `ink` footer. Links: Source code, Contact (a mail link; the address is not printed), Sign in.

## Components

- **Buttons:** bold label, 40 px tall. Primary blue, secondary white with a ring, quiet text, danger red. Busy keeps its width, shows a spinner and stays focusable.
- **Focus:** 2 px outline offset 2 px, blue; white on solid blue; blue again on a white box inside it (`.on-white`, dialogs).
- **Rail:** the current place is a white row with navy text; the open conversation a white tint. Rename and delete show on the open row, on hover, on focus and on touch.
- **Project card:** a stack of three pages with the project's first letter, name, description, created date, "Open". The whole card opens the chat; "Sources" and delete sit at the top right.
- **Source row:** icon tile, name and details, status pill with a progress bar while reading, counts, and "More" which opens schedule, Sync now and Delete in a strip under the row (open by itself when the sync reported a problem; Escape closes it). Not a floating menu.
- **Answer:** the question as a blue bubble at the right; the answer as plain text with number badges; source chips; "Was this helpful?" with Yes and No.
- **Uncited:** one muted line, "No source cited. Check this before relying on it." **Refusal:** a dashed box, "Not found in your documents".
- **Passage page:** name and section, a numbered button per source, a rule, the passage in serif, and at its foot "Closest matching sentence marked" (or "No single sentence stands out") with "Open original". Name and numbers stay put while the passage scrolls.
- **Notices:** opaque washes with an icon and a bold title, so they read on white, pale and blue. **Empty states:** a dashed box with a title, one sentence and at most one action. **Loading:** pulsing bars in a card.
- **Plain pages** (not found, sign-in not set up): the wordmark and one white card on blue. Sign-in is Clerk's card on blue.

## Do's and Don'ts

### Do:
- **Do** give a source the same number on its marker, chip and page button.
- **Do** call a marked sentence the "closest matching sentence"; citations are passage-level.
- **Do** say "Source 1", "Sources", "Conversations" and "New chat". Code may keep older names (`ExhibitSheet`, `ThreadList`).
- **Do** pair every status colour with words.
- **Do** keep keyboard focus visible, contrast at AA, touch targets at 44 px and reduced motion honoured.

### Don't:
- **Don't** show "exhibit", scores, model names, traces or developer words in the interface.
- **Don't** make text bigger to make the app look finished.
- **Don't** set interface text in the serif.
- **Don't** add colours outside the theme, a second accent or a dark variant without a deliberate change to the system.
- **Don't** change how the landing looks as a side effect of changing the app.
- **Don't** invent numbers, users or testimonials, or counts the API does not give.
