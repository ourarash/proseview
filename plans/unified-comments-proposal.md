---
title: Unifying TODOs, Notes, and Comments in Proseview
status: implemented
date: 2026-12-28
---

# Unifying TODOs, Notes, and Comments in Proseview

## Goal

Replace the current split across `TODO`, `NOTE[tag]`, plain HTML comments
(`<!-- ... -->`), and Obsidian comments (`%% ... %%`) with one
writer-facing concept: **Comments**, where **TODO** is an actionable
state/toggle rather than a separate feature.

Two rules hold for everything below:

- **Files stay lossless.** Existing `<!-- ... -->`, `<!-- NOTE[tag]: ... -->`,
  and `%% ... %%` wrappers are preserved on disk unless the writer explicitly
  changes a comment's TODO state or tag.
- **Comments never print in exports or count as words.** Word counts, Analysis,
  Read the book, and exports continue to exclude all comment forms.

## Status

Implemented (P0, P1, and P2) and verified.

## Where things stand today

Checked in the code at `e82c581`.

| Form | Scene (Read) | Scene (Edit) | Tasks tab | Re-entry / AI Suggest | Word count & Exports |
|---|---|---|---|---|---|
| `<!-- TODO: ... -->` | Pill (`TODO`, primary tint) | Clickable pill, **Resolve** | Listed under **TODOs** | Breadcrumb, Quick TODO, AI Suggest, Make a plan | Stripped |
| `<!-- NOTE: ... -->` / `<!-- NOTE[tag]: ... -->` | Pill (`Note`, amber tint) | Clickable pill, **Delete** | Listed under **Notes** + tag pills | Breadcrumb only (no Quick TODO, Suggest, or Make a plan) | Stripped |
| Plain block `<!-- ... -->` | Pill (`TODO`, via `AnnotationNodeView`) | Editing rewrites it as `<!-- TODO: ... -->` | Ignored (`scenes.py`) | Ignored | Stripped |
| Inline `<!-- ... -->` | Raw `<!-- ... -->` text | Raw text; **preserved on save** (`tokenizerKeepingInlineHtml`) | Ignored | Ignored | Stripped |
| Standalone `%% ... %%` (single-line or `%%\n...\n%%`) | Hidden (`display: none`) | Muted gray text, not editable inline as a pill | Ignored (`scenes.py`) | Ignored | Stripped (multi-line without standalone `%%` warns on export) |
| Inline `%% ... %%` | Hidden (`display: none`) | Muted gray text (atom node) | Ignored | Ignored | Stripped |
| Frontmatter `todos:` | Shown in frontmatter editor | Editable YAML list | Listed under **TODOs** (`In frontmatter`) | Breadcrumb fallback, Quick TODO, Make a plan | Stripped |
| `- [ ] ...` checkbox | Interactive checkbox | Interactive checkbox | Listed under **TODOs** (`source: 'task'`) | Counts as `scene.todos` | Exports print `☐` / `☑` |

Four things stand out in the current code:

1. **Redundant concepts.** TODOs and Notes already share the **Tasks** tab
   (`00-state.js:9`, `70-dashboard.js:1365-1470`), the `.pm-annotation` pill,
   and Re-entry's `extract_last_breadcrumb` (`reentry.py:149-176`). The Tasks
   header (`index.html.j2:770-785`) explains only **TODO** and **Plan**, never
   **Note**. The only difference a writer actually needs is actionable vs.
   non-actionable.
2. **Plain block HTML comments get silently rewritten into TODOs.** In both
   Read and Edit, the scene mounts `AnnotationNodeView`
   (`parseAnnotationRawForView` at `index.html.j2:1721-1739`), so a plain
   `<!-- maybe cut this -->` already *shows* as a `TODO` pill (`annotationSpec.toDOM`
   only runs outside the editor). Clicking and saving it falls through in both
   `parseAnnotationRawForView` and `parseAnnotationRaw`
   (`50-discard-confirm.js:90-100`) to `kind: 'todo', tag: 'TODO'`, rewriting
   the file to `<!-- TODO: maybe cut this -->`. There are also three separate
   copies of this parser (`toDOM`, `parseAnnotationRawForView`, and
   `parseAnnotationRaw`).
3. **Obsidian `%% ... %%` comments are invisible to Tasks and Re-entry.**
   `proseview/obsidian.py` strips them for counts and exports, and
   `14-obsidian.js` parses them as non-editable atom nodes hidden in Read mode
   (`app.css:28583-28586`). Meanwhile `TODO_RE` and `NOTE_RE` in `scenes.py`
   only match `<!--`, so `%% TODO: check date %%` never reaches Tasks,
   Re-entry, or AI Suggest.
4. **Tasks only scans scenes (`scenes.py:637`).** Once step 4 of
   `plans/unified-editor-proposal.md` brings **Add comment** / **TODO** to
   non-manuscript notes (character sheets, outlines, worldbuilding files), a
   TODO written in a note will not show up in Tasks unless Tasks is explicitly
   scoped or extended.

*(Note: Inline HTML comments are **not** dropped on save.
`tokenizerKeepingInlineHtml` at `12-lossless-markdown.js:16` turns
`html_inline` tokens into plain text before ProseMirror parses them, so
`html_inline: { ignore: true }` never fires, and
`tests/test_lossless_markdown.py:132` guards round-trip preservation. The
actual issue is purely visual: `He ran <!-- check clock --> home` displays as
raw `<!--` text in Scene Read mode — a small P2 polish item, with no new inline
comment node needed.)*

## Design (Option A)

**Agreed direction:** one writer-facing **Comment** concept with a **TODO**
toggle. (The alternative — keeping separate `Add TODO` and `Add Comment`
buttons — was rejected because it keeps two near-identical forms and menus for
what is one checkbox on the same remark.)

### Fast path & interactions

- The selection menu has one action: **Add comment** (replacing the
  **Add TODO** / **Add Note** split).
- **Add comment** opens with **TODO** already ticked, matching `⌘⇧T`, the
  editor toolbar **TODO** button, and the paragraph gutter `+`. The common
  drafting path stays one click; unchecking **TODO** turns it into a plain
  comment.
- An optional tag (`continuity`, `character`, `theme`, `question`) sits inside
  the same popover.

### What it looks like

Block comments in a scene share one quiet pill shape, tinted by whether the
comment is actionable:

```
  [COMMENT]     Maybe cut this beat if Chapter 3 runs long.
  [CONTINUITY]  Marcus dropped the second key in the hall.
  [TODO]        Check whether the last train leaves before midnight.
```

Clicking any block comment opens one inline editor:

```
  ┌──────────────────────────────────────────────────────────┐
  │ Check whether the last train leaves before midnight.     │
  │                                                          │
  │ [✓] TODO   Tag: [none ▾]                       Suggest   │
  │                                  Cancel  Resolve  Save   │
  └──────────────────────────────────────────────────────────┘
```

- When **TODO** is checked, the primary remove button reads **Resolve** and
  **Suggest** (AI beat-unstick) is available.
- When **TODO** is unchecked, the button reads **Delete**, **Suggest** is
  hidden, and the writer can optionally assign a tag.

### Single parse helper & lossless round-trip

Instead of a separate `format`/`placement` record type, fold the three
existing comment parsers (`toDOM`, `parseAnnotationRawForView`,
`parseAnnotationRaw`) into **one shared parse function** returning:

```text
{ kind, tag, text, wrapper }
```

- `kind`: `'todo' | 'note' | 'comment' | 'bookmark' | 'html'`
- `tag`: tag string when present (e.g. `'continuity'`), or `''` / `null`
- `text`: comment body
- `wrapper`: `'<!--'` or `'%%'`

Inline HTML comments stay as plain text via `tokenizerKeepingInlineHtml`, so no
`placement` field or new inline HTML node is needed.

Serialization preserves the original wrapper and form on round-trip:

| On disk | `kind` | `tag` | `wrapper` | Saved back when unchanged |
|---|---|---|---|---|
| `<!-- TODO: fix pacing -->` | `'todo'` | `''` | `'<!--'` | `<!-- TODO: fix pacing -->` |
| `<!-- maybe cut this -->` | `'comment'` | `''` | `'<!--'` | `<!-- maybe cut this -->` |
| `<!-- NOTE: watch tone -->` | `'note'` | `''` | `'<!--'` | `<!-- NOTE: watch tone -->` |
| `<!-- NOTE[continuity]: key -->` | `'note'` | `'continuity'` | `'<!--'` | `<!-- NOTE[continuity]: key -->` |
| `%% TODO: check date %%` | `'todo'` | `''` | `'%%'` | `%% TODO: check date %%` |
| `%% NOTE[theme]: mirror %%` | `'note'` | `'theme'` | `'%%'` | `%% NOTE[theme]: mirror %%` |
| `%% alt ending idea %%` | `'comment'` | `''` | `'%%'` | `%% alt ending idea %%` |
| `%%\nTODO: expand beat\n%%` | `'todo'` | `''` | `'%%'` | `%%\nTODO: expand beat\n%%` |

Rules when toggling **TODO** or changing a tag:

- Toggling **TODO** on adds `TODO:` inside the comment's existing wrapper
  (`<!-- TODO: ... -->` or `%% TODO: ... %%`).
- Toggling **TODO** off writes a plain comment (`<!-- ... -->` or
  `%% ... %%`), or keeps `NOTE[tag]:` if a tag is set.
- Adding a tag writes `NOTE[tag]:` inside the existing wrapper so existing
  parsers and tools stay compatible.

Explicit boundaries — what is **not** a comment:

- `<!-- BOOKMARK ... -->` remains a bookmark node and stays in the bookmark
  rail.
- Raw HTML blocks (such as `<img>` tags) remain HTML nodes.
- Frontmatter `todos:` and `- [ ]` Markdown checkboxes remain actionable tasks
  in the **Tasks** tab with their existing editing behavior.

### Obsidian `%% ... %%` rules & write syntax

1. **Scan both single-line and standalone-delimiter multi-line blocks.**
   `scan_todos` and `scan_notes` recognize `TODO:`, `NOTE:`, and `NOTE[tag]:`
   inside standalone-line `%% ... %%` comments and `%%\n...\n%%` blocks.
2. **Keep mid-sentence `%% ... %%` inline.** Comments embedded in prose
   (`She walked %%maybe ran?%% home`) remain inline atom nodes and do not
   become block pills or break surrounding paragraphs.
3. **Preserve `%%` on edit; always write `<!-- ... -->` on create.** Editing
   an existing `%% ... %%` comment writes it back as `%% ... %%`. New comments
   created from Proseview's UI always write `<!-- ... -->` (Obsidian hides HTML
   comments natively too). No `comments.syntax` setting and no `.obsidian/`
   auto-detection.

### Visibility, Tasks tab, Re-entry, and AI

- **Visibility (no Read-mode toggle):** Show block HTML comments
  (`<!-- ... -->`, `<!-- TODO: ... -->`, `<!-- NOTE[tag]: ... -->`) and
  `%% TODO:` / `%% NOTE:` blocks as quiet pills in the scene; keep plain
  `%% ... %%` hidden in Scene Read mode (consistent with
  `plans/obsidian-markdown-proposal.md`); keep all comments hidden in **Read
  the book** and exports.
- **Tasks tab:** Do **not** list plain `<!-- ... -->` (or plain `%% ... %%`)
  comments in **Tasks** — writers routinely comment out cut paragraphs, and
  those should not flood Tasks. Only `TODO:` and `NOTE:` / `NOTE[tag]:` (plus
  frontmatter `todos:` and `- [ ]` checkboxes) appear in Tasks. **Tasks stays
  scenes-only for now** (matching Bookmarks in `plans/unified-editor-proposal.md`),
  and the Tasks header says so explicitly.
- **Actionable-only workflows:** **Make a plan**, **Quick TODO** in Re-entry,
  and **AI Suggest (Unstick)** apply only to `TODO:` items, frontmatter
  `todos:`, and `- [ ]` checkboxes.
- **Post-edit hook nudge:** Switch *"Leave a note for next time?"*
  (`submitSceneHookNote` at `40-prose-editor.js:2180`, button in
  `index.html.j2`) from writing `<!-- NOTE: ... -->` to writing
  `<!-- TODO: ... -->`. Its placeholder (*"e.g. Have Marcus ask about the
  second key"*) is already an action, and as a `TODO` it also surfaces in
  **Quick TODO** and **Tasks**.
- **Shared editor alignment:** Keep the single comment parser, node view, and
  popover self-contained so scenes and non-manuscript files share them under
  `plans/unified-editor-proposal.md`.

## Phased implementation plan

### P0 — Stop silent rewrites & scan `%%` tasks

1. **Fix the plain-comment fallthrough immediately (standalone, no dependency
   on `unified-editor-proposal.md`).** The plain-comment-to-`TODO:` rewrite
   modifies files today, so ship the two-line fix on its own now: update the
   fallthroughs in `parseAnnotationRawForView` (`index.html.j2:1734`) and
   `parseAnnotationRaw` (`50-discard-confirm.js:99`) — plus their
   `buildAnnotationRaw*` counterparts — so plain `<!-- ... -->` returns
   `kind: 'comment'` and writes back as `<!-- text -->` instead of
   `<!-- TODO: text -->`.
2. **Fold the 3 comment parsers into one** (`toDOM`, `parseAnnotationRawForView`,
   `parseAnnotationRaw`) later during step 1 of `plans/unified-editor-proposal.md`
   (shared setup), returning `{ kind, tag, text, wrapper }`.
3. **Extend `scenes.py` (`scan_todos`, `scan_notes`) and `reentry.py`
   (`extract_last_breadcrumb`)** to recognize `TODO:` and `NOTE[tag]:` inside
   Obsidian `%% ... %%` comments (single-line and standalone multi-line
   blocks) while ignoring plain comments and leaving mid-sentence `%%...%%`
   inline.

### P1 — Unified Comment UI & Obsidian parity

4. **Merge `selectionTodoForm` and `selectionNoteForm` in `60-selection.js`**
   into one Comment form during (or right after) step 4 of
   `plans/unified-editor-proposal.md` so `60-selection.js` is not edited
   twice. Open **Add comment** with **TODO** pre-ticked.
5. **Upgrade `AnnotationNodeView` (`index.html.j2`)** with the **TODO**
   toggle, optional tag picker, conditional **Suggest** button, **Resolve** vs.
   **Delete** label, and wrapper-preserving save.
6. **Render standalone `%% TODO:` / `%% NOTE:` blocks** with the same pill UI
   as HTML comment pills. Keep plain `%% ... %%` hidden in Scene Read mode,
   as Obsidian does, and keep all comments hidden in Read the book and exports.
7. **Update Tasks tab labels and empty state** (`index.html.j2`,
   `70-dashboard.js`) to reflect unified comments while listing only `TODO:`
   and `NOTE:` / `NOTE[tag]:` (never plain `<!-- ... -->`), and state in the
   header that Tasks scans scenes only for now.
8. **Switch the hook nudge to `TODO:`** (`submitSceneHookNote` in
   `40-prose-editor.js:2180`, button label in `index.html.j2`) so new nudges
   write `<!-- TODO: ... -->` and appear in **Quick TODO** and **Tasks**.
9. **Unify server comment helpers** in `proseview/server.py` (supporting both
   `<!--` and `%%` wrappers while keeping backward compatibility for existing
   endpoints if needed).

### P2 — Polish, docs, and AI prompt updates

10. **Hide inline `<!-- ... -->` in Scene Read mode with a ProseMirror
    decoration.** Plain CSS cannot hide inline `<!-- ... -->` because
    `tokenizerKeepingInlineHtml` leaves it as plain text inside the paragraph
    with no element around it. Add a small inline **decoration** that matches
    `<!-- ... -->` inside text nodes in Read mode (still no new schema node,
    keeping lossless save untouched).
11. **Update `proseview/discuss.py` prompts** so AI helpers describe unified
    Comments / `TODO:` cleanly and preserve existing `%%` comments.
12. **Update `docs/manuscript.md`, `docs/ai.md`, and `docs/export.md`** to
    match the unified terminology and Obsidian `%%` support.

## Where this touches the codebase

| File | Change |
|---|---|
| `proseview/scenes.py` | Scan `TODO:` / `NOTE[tag]:` inside `%% ... %%` (never plain comments) |
| `proseview/reentry.py` | Read `TODO:` and `NOTE:` inside `%% ... %%` as breadcrumbs |
| `proseview/server.py` | Unified comment insert/update/remove helper supporting `<!--` and `%%` wrappers |
| `proseview/obsidian.py` | Shared comment-prefix parsing helpers so Python and JS stay in sync |
| `proseview/discuss.py` | Update manuscript syntax prompt guidance for unified Comments |
| `proseview/templates/index.html.j2` | Ship standalone plain-comment fallthrough fix now; later fold parsers into `{ kind, tag, text, wrapper }`; upgrade `AnnotationNodeView`; update hook nudge button & Tasks header copy |
| `proseview/templates/assets/js/14-obsidian.js` | Standalone `%% TODO:` / `%% NOTE:` block handling matching HTML comment pills |
| `proseview/templates/assets/js/40-prose-editor.js` | Switch `submitSceneHookNote` to `<!-- TODO: ... -->`; add P2 inline-comment Read-mode decoration |
| `proseview/templates/assets/js/50-discard-confirm.js` | Ship standalone plain-comment fallthrough fix now; later remove duplicate `parseAnnotationRaw` / `buildAnnotationRaw` copies |
| `proseview/templates/assets/js/60-selection.js` | Merge `selectionTodoForm` and `selectionNoteForm` (sequenced with `unified-editor-proposal.md` step 4); default **TODO** ticked |
| `proseview/templates/assets/js/70-dashboard.js` | Tasks tab copy and filter labels (still `TODO:` and `NOTE:`/`NOTE[tag]:` only) |
| `proseview/templates/assets/app.css` | Pill styles for plain Comment, tagged Comment, and TODO |
| `tests/` | Round-trip tests for plain HTML comments, `%% TODO:` / `%% NOTE:` scanning, and JS/Python parity |

## Decisions (Ari, 2026-12-28)

1. One unified **Comment** concept with a clean **Comment | TODO** switch
   (no tag picker in the UI); **Add comment** defaults to **Comment**. Legacy
   `NOTE[tag]:` comments already in files stay lossless when edited.
2. Book-level setting in **Settings → General → Comment format**
   (`comment_syntax: html | obsidian` in `.proseview.yaml`, default `html` /
   `<!-- -->`) controls the syntax for newly created comments and TODOs.
   Existing `%% ... %%` and `<!-- ... -->` comments always keep their own
   wrapper on edit.
3. No Read-mode comment visibility toggle; standalone block comments (both
   `<!-- ... -->` and `%% ... %%`) and `TODO:` / `NOTE:` show as quiet pills
   in Scene view. Mid-sentence inline comments (`%%...%%` and `<!-- ... -->`)
   stay hidden in Read mode, and all comments stay hidden in Read the book and
   exports.
4. Plain `<!-- ... -->` and `%% ... %%` comments do not appear in **Tasks**;
   **Tasks** stays scenes-only for now and says so in its header.
5. Switch the *"Leave a note for next time?"* hook nudge to write a `TODO:`
   (using the book's `comment_syntax`) so it also surfaces in **Quick TODO**.
6. Ship the two-line plain-comment fallthrough fix immediately on its own; fold
   the three parser copies together during step 1 of
   `plans/unified-editor-proposal.md`.
