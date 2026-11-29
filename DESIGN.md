---
name: DocIntelli
description: "Exhibit File: a light documentation assistant where every claim points at a numbered exhibit."
colors:
  white: "#ffffff"
  ink: "#131a2b"
  muted: "#556079"
  line: "#d5dbe6"
  tint: "#eef1f7"
  blue: "#1b4fd8"
  mark: "#dbe6ff"
  highlight: "#ffe27a"
  danger: "#b42318"
  warn: "#8a5300"
  control-border: "color-mix(in srgb, #556079 75%, white)"
typography:
  display:
    fontFamily: "Public Sans Variable, ui-sans-serif, system-ui, sans-serif"
    fontSize: "2.25rem"
    fontWeight: 700
    lineHeight: 1.25
    letterSpacing: "-0.025em"
  headline:
    fontFamily: "Public Sans Variable, ui-sans-serif, system-ui, sans-serif"
    fontSize: "1.25rem"
    fontWeight: 600
    lineHeight: 1.375
  title:
    fontFamily: "Public Sans Variable, ui-sans-serif, system-ui, sans-serif"
    fontSize: "1.125rem"
    fontWeight: 600
  body:
    fontFamily: "Public Sans Variable, ui-sans-serif, system-ui, sans-serif"
    fontSize: "0.9375rem"
    fontWeight: 400
    lineHeight: 1.55
  answer:
    fontFamily: "Public Sans Variable, ui-sans-serif, system-ui, sans-serif"
    fontSize: "1.0625rem"
    fontWeight: 400
    lineHeight: 1.6
  quote:
    fontFamily: "Source Serif 4 Variable, ui-serif, Georgia, serif"
    fontSize: "1.125rem"
    fontWeight: 400
    lineHeight: 1.7
  small:
    fontFamily: "Public Sans Variable, ui-sans-serif, system-ui, sans-serif"
    fontSize: "0.875rem"
  data:
    fontFamily: "Public Sans Variable, ui-sans-serif, system-ui, sans-serif"
    fontSize: "0.8125rem"
    lineHeight: 1.375
    fontFeature: "tnum"
  label:
    fontFamily: "Public Sans Variable, ui-sans-serif, system-ui, sans-serif"
    fontSize: "0.75rem"
rounded:
  marker: "3px"
  sm: "0.25rem"
  md: "0.375rem"
  lg: "0.5rem"
spacing:
  "1": "0.25rem"
  "1.5": "0.375rem"
  "2": "0.5rem"
  "3": "0.75rem"
  "4": "1rem"
  "5": "1.25rem"
  "6": "1.5rem"
  "8": "2rem"
  "12": "3rem"
components:
  button-primary:
    backgroundColor: "{colors.blue}"
    textColor: "{colors.white}"
    rounded: "{rounded.md}"
    padding: "0.375rem 1rem"
    height: "2.5rem"
  button-secondary:
    backgroundColor: "{colors.white}"
    textColor: "{colors.ink}"
    rounded: "{rounded.md}"
    padding: "0.375rem 1rem"
    height: "2.5rem"
  button-secondary-hover:
    backgroundColor: "{colors.tint}"
  button-quiet:
    textColor: "{colors.blue}"
    rounded: "{rounded.md}"
    height: "2.5rem"
  button-danger:
    backgroundColor: "{colors.danger}"
    textColor: "{colors.white}"
    rounded: "{rounded.md}"
    padding: "0.375rem 1rem"
    height: "2.5rem"
  input:
    backgroundColor: "{colors.white}"
    textColor: "{colors.ink}"
    rounded: "{rounded.md}"
    padding: "0.5rem 0.75rem"
    height: "2.5rem"
  exhibit-marker:
    textColor: "{colors.blue}"
    typography: "{typography.label}"
    rounded: "{rounded.marker}"
    padding: "0 0.25rem"
    height: "1.25rem"
  exhibit-marker-active:
    backgroundColor: "{colors.blue}"
    textColor: "{colors.white}"
  exhibit-tab:
    backgroundColor: "{colors.line}"
    textColor: "{colors.ink}"
    rounded: "{rounded.md}"
    height: "3.5rem"
  exhibit-tab-selected:
    backgroundColor: "{colors.white}"
    textColor: "{colors.blue}"
  exhibit-row:
    textColor: "{colors.ink}"
    padding: "0.5rem"
    height: "2.5rem"
  exhibit-row-active:
    backgroundColor: "{colors.tint}"
  used-tag:
    backgroundColor: "{colors.mark}"
    textColor: "{colors.ink}"
    typography: "{typography.label}"
    rounded: "{rounded.sm}"
    padding: "0 0.25rem"
  notice-info:
    backgroundColor: "{colors.tint}"
    textColor: "{colors.ink}"
    rounded: "{rounded.md}"
    padding: "0.75rem 1rem"
  rail:
    backgroundColor: "{colors.tint}"
    textColor: "{colors.ink}"
    width: "16.75rem"
---

# Design System: DocIntelli

## Overview

**Creative North Star: "Exhibit File"**

DocIntelli reads like an evidence bundle: an answer on a white page, and beside it the numbered exhibit it rests on. Every claim points at a number, and the same number appears on the inline marker, on the row under the answer and on the tab of the evidence sheet. A refusal is set with the same rules and weight as a cited answer.

The system is light only and flat. A white work area sits against a cool tinted rail and evidence column, divided by hairlines. One blue carries every action and every pointer to evidence. Public Sans runs the interface; Source Serif 4 appears only where the words belong to a source document. It is not a chat-bubble column with footnote links, and not a dashboard of cards.

**Key Characteristics:**
- Numbered exhibits as the one navigational device between answer and evidence.
- Two tones of surface (white and tint), hairlines, and a 2 px ink rule to open a list.
- One accent. Dense, tabular figures for the retrieval trace.
- Plain copy that states limits.

## Colors

A cool, near-neutral set with a single saturated blue. These are the only colours: Tailwind's default palette is cleared in the theme.

### Primary
- **Exhibit Blue** (`blue`): primary buttons, links, exhibit numbers, the selected tab, radio and caret accent, the focus ring.
- **Mark Wash** (`mark`): the closest matching sentence, text selection, the "used" and exhibit tags in the trace, a chosen feedback button, marker hover.

### Neutral
- **White** (`white`): the work area and the evidence sheet.
- **Filing Tint** (`tint`): rail, evidence column, side column of app pages, drawers, code blocks, hover and active rows.
- **Ink** (`ink`): text and the 2 px list rule. At 40% it is the modal backdrop.
- **Muted Slate** (`muted`): secondary text, placeholders, table headers.
- **Hairline** (`line`): the default border colour of everything, the unselected exhibit tab, skeletons.
- **Control Edge** (`control-border`): input, select and composer borders, darker than the hairline so the box reaches 3:1.

### Status
- **Danger** (`danger`): failures, field errors, destructive actions.
- **Warn** (`warn`): stale data, an uncited or unfinished answer, skipped documents.

Warn and error notices are a 5% wash of the colour with a 40% border and an icon; the words carry the meaning as well.

### Named Rules
**The One Blue Rule.** Blue means "act" or "this is the evidence". It is never decoration, and no second accent is added.

## Typography

**Display and Body Font:** Public Sans Variable (with ui-sans-serif, system-ui)
**Quotation Font:** Source Serif 4 Variable (with ui-serif, Georgia)
**Code:** the default monospace stack, for code in answers, passages and run names only.

**Character:** a sober civic sans for the product, and a book serif that marks where the product stops speaking and the document begins. Both are self-hosted through Fontsource.

### Hierarchy
- **Display** (800, `clamp(2.75rem, 5.4vw, 5.5rem)`, 0.98, -0.04em): the landing headline only. The landing's second heading is the same face at up to 3.5rem.
- **Headline** (600, 1.25rem, 1.375): the asked question and app page titles. Standalone public and error pages use 1.5rem for their title.
- **Title** (600, 1.125rem): section headings, dialog titles, empty states. The wordmark is the same size at 700.
- **Answer** (400, 1.0625rem, 1.6, at most 68ch): the answer text.
- **Quote** (serif 400, 1.0625rem on phones and 1.125rem from 640 px, 1.7): passage text.
- **Body** (400, 0.9375rem, 1.55): everything else. Prose blocks cap at 62 to 65ch.
- **Small** (0.875rem): trace, source details, state lines.
- **Data** (0.8125rem, tabular figures): the trace table, stage times, code blocks.
- **Label** (0.75rem): captions, hints under exhibits, tags.

Emphasis is by weight: 600 for headings, labels and row names, 700 for the wordmark and exhibit numbers.

### Named Rules
**The Borrowed Words Rule.** The serif is for quoted source text and nothing else.

## Layout

The workspace is a full-height frame in which each column scrolls on its own.

- **From 1280 px:** three columns. A 16.75rem tinted rail, the thread, and a tinted evidence column of `clamp(26rem, 39vw, 35rem)` holding the sheet with the trace below it.
- **768 to 1279 px:** a 15rem rail, the thread and a narrower evidence column; on an upright screen the sheet sits under the thread (3:2 rows). The trace moves behind "How this was found".
- **Below 768 px:** one column. The rail is a left drawer, the exhibit a bottom sheet (at most 85dvh) with its tabs across the top.

App pages use a 56 px header, then content with a 24rem tinted side column from 1024 px that stacks below on narrower screens. The landing page is the exception to the app's rules (see Landing).

Spacing is a 4 px scale. Rows pad 8 to 16 px, page gutters are 16 px rising to 32 px, and exchanges in a thread are 48 px apart. Wide tables and code scroll inside their own box. On coarse pointers, buttons and rows grow to 44 px and inputs use 16px text.

## Elevation & Depth

Flat. Depth is the step between white and tint plus 1 px hairlines. Only true overlays cast a shadow.

### Shadow Vocabulary
- **Overlay** (`box-shadow: 0 20px 25px -5px rgb(0 0 0 / 0.1), 0 8px 10px -6px rgb(0 0 0 / 0.1)`): modal dialogs and the bottom sheet.

Inset shadows are drawn lines, not depth: the selected tab's 4 px blue edge, the 2 px underline of the marked sentence, and a 1 px edge on a sticky table column on phones.

Motion is short and functional: 150 ms colour, margin and rotation changes, a 200 ms drawer slide on `cubic-bezier(0.22, 1, 0.36, 1)`, spinners and skeleton pulses. Reduced motion collapses all of it.

### Named Rules
**The Paper Rule.** Nothing at rest on the page casts a shadow.

## Shapes

Small, firm corners: 3px on the inline marker, 0.25rem on tags and inline code, 0.375rem on buttons, inputs, notices and dialogs, 0.5rem on the bottom sheet's top corners. The evidence sheet is square-cornered, like paper. Exhibit tabs round only their outer side (left when beside the sheet, top when above it). Lists are not boxed: they are rows between hairlines.

## Landing

The one page built to be noticed, not worked in. It may break the app's flat, tinted-white rules; the app may not borrow from it.

- **Blue field:** the first screen is solid `blue` with white text. A recorded question and answer sit beside the cited passage on one white page, which has a numbered button for each passage. No scores are shown.
- **Thread:** from 1024 px a `highlight` line runs from the picked number, under its line of text, to the marked sentence. It never crosses the words. Narrower screens have no thread; picking a number brings the page into view.
- **Highlight:** the closest matching sentence is marked in `highlight` (yellow) here only; the app keeps `mark`.
- **Depth:** the page casts a large shadow and tilts one degree.
- **Motion:** the page moves to the second exhibit once, after 4 s; the mark sweeps and the thread draws. Reduced motion: none of it.
- **Copy for a first visit:** the answer stays short (220 characters at most, tested). No model name, scores or app terms such as "exhibit" in the visible text (user decision).
- **Below:** a recorded refusal, then an `ink` footer. Links: Source code, Contact (a mail link; the address is not printed), Sign in.

## Components

### Buttons
Plain and solid; semibold label, 40 px tall (44 px on touch).
- **Primary:** blue with white text. Hover dims to 90% brightness, press to 75%.
- **Secondary:** white with a hairline border; hover tint, press hairline fill.
- **Quiet:** text only in blue, with a faint ink wash on hover. Row-level Delete is quiet in danger red.
- **Danger:** filled red, used to confirm a deletion.
- **Busy and disabled:** busy keeps the label's width, shows a spinner and stays focusable; disabled is 50% opacity.
- **Focus (all controls):** 2 px blue outline, offset 2 px.

### Inputs / Fields
Label in semibold above, muted hint, then a white control with the Control Edge border. Invalid turns the border red and adds an icon with the message below; disabled is tint with muted text. The composer is one bordered box holding a growing textarea and Send, and the whole box takes the focus ring.

### Notices and States
A bordered block with a leading icon and a semibold title: info on tint, warn and error as washes. Empty states are a title, one muted paragraph and at most one action, with no illustration. Loading is pulsing hairline bars; list skeletons start with the same 2 px ink rule as the list.

### Navigation
The rail holds the wordmark, a project select, threads, sources with a text status, and "Add a source" pinned at the bottom. The current thread is a white semibold row on the tint; rename and delete appear on hover, focus, the current row and touch screens. Page headers are a wordmark, a breadcrumb or a few text links, and a hairline.

### Lists and Tables
A 2 px ink rule on top, hairlines between rows, muted headers, right-aligned tabular figures. No zebra fill and no card around a row.

### Exhibit marker, row and tab
The signature, one number in three places.
- **Marker:** a small blue-outlined button inline in the answer, with a larger hit area than its box. When it would start a sentence it reads "Exhibit n". Open is solid blue.
- **Row:** under the answer, "Exhibit n" in bold blue in a 5.5rem column, then the document name, page and section.
- **Tab:** beside the sheet, a hairline-filled tab that nudges out on hover. The selected one is white, joins the sheet and carries a **4 px blue side stripe** (a top stripe when the tabs run across on phones). The side stripe was chosen by the user for this tab.

### Evidence sheet
A white bordered sheet on the tint: "Exhibit n" with the document name, a rule, the heading path and page, then the passage in serif. The heading stays sticky when the passage scrolls. The closest matching sentence has a Mark Wash fill and a blue underline, and the caption below says exactly that, or that no sentence stands out.

### Retrieval trace
The searched query, a one-line timing summary, a dense table of candidates (used ones first, tagged in Mark Wash), stage times in a hairline grid and model facts as a two-column list. Each carries a short note on how to read it.

### Refusal
Drawn as deliberately as a citation: the 2 px ink rule and a semibold row reading "No exhibit: the documents don't contain this".

## Do's and Don'ts

### Do:
- **Do** give an exhibit the same number on its marker, row and tab.
- **Do** call a marked sentence the "closest matching sentence"; citations are passage-level.
- **Do** open a list or results table with the 2 px ink rule and separate rows with hairlines.
- **Do** keep the rail and evidence column on the tint and the reading surfaces white.
- **Do** pair every status colour with words.
- **Do** keep keyboard focus visible, contrast at AA, touch targets at 44 px and reduced motion honoured.

### Don't:
- **Don't** set interface text in the serif.
- **Don't** add colours outside the theme, a second accent or a dark variant without a deliberate change to the system.
- **Don't** turn the conversation into chat bubbles or citations into footnote links.
- **Don't** box content into a grid of cards or add SaaS furniture.
- **Don't** put shadows on anything that is not an overlay.
- **Don't** spread the blue side stripe to rows, notices or cards; it marks the selected exhibit tab only.
- **Don't** invent numbers, users or testimonials.
