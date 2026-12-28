---
title: One editor and one viewer for scenes and files
status: proposal
date: 2026-12-28
---

# One editor and one viewer for scenes and files

## Goal

A single editor and viewer, the same code and module, with different
configs for scenes and for files.

Scenes and notes should look and behave the same. A character sheet should
have the same selection bar, shortcuts and forms as a scene. The only
differences should be measures of the manuscript, like word counts and
Analysis, which mean nothing for a note.

## Status

Nothing is built. This is a plan.

## Where things stand today

Checked in the code at 4e5296c.

There are two editors and three ways of showing a page:

```
 EDITORS                                   VIEWERS
 ┌───────────────────────────────┐        ┌───────────────────────────────┐
 │ 40-prose-editor.js  ~2,200 ln │        │ Scene, reading:                │
 │ scene editor                  │        │   the same ProseMirror view,   │
 │ + 41-scene-wrapping,          │        │   not editable                 │
 │   42-paragraph-source,        │        ├───────────────────────────────┤
 │   42-typewriter, 43-read-aloud│        │ File preview (70-dashboard.js) │
 │   11-bookmarks, 60-selection, │        │   renderSafeMarkdown → HTML    │
 │   65-ai-proposals …           │        ├───────────────────────────────┤
 ├───────────────────────────────┤        │ Read the book (45-book.js)     │
 │ 69-file-edit.js     ~750 ln   │        │   renderSafeMarkdown → HTML    │
 │ note editor, a smaller copy   │        └───────────────────────────────┘
 └───────────────────────────────┘
```

Why: the note editor came in one commit on 2026-10-08 (f901618, "Edit
story-bible and other Markdown notes from the file view"). It copied the
scene editor's basics: open, type, save with a backup, refuse to overwrite
a file changed elsewhere. Nothing since has been shared, because every
scene feature reads the open scene from globals: `_pmView` (about 300 uses in over 20
files, including lazy/highlight-card.js), `_pmEditMode`, `_pmDirty` and `paths[curIdx]`. The selection bar
only listens inside the scene window (`#modalBody`, 60-selection.js:1179).

The copies have already drifted. The Markdown parser is set up four times
(40-prose-editor.js:121 and :1723 for a restored draft, 65-ai-proposals.js:526,
69-file-edit.js:110), and the note editor has its own table handling
(69-file-edit.js:85) that only covers tables at the top level, while
`obsidianWrapTokenizerForTables` in 14-obsidian.js already covers tables in
quotes, callouts and lists.

### What each has

| Feature | Scene | Note |
|---|---|---|
| Rich editing, lossless save, backup, changed-elsewhere check | ✓ | ✓ |
| Frontmatter box, drafts kept over a reload, History | ✓ | ✓ |
| `[[links]]`, `==highlights==`, `%%comments%%`, callouts | ✓ | ✓ |
| Selection bar: Bold, Italic, Highlight, Quote, Callout, Footnote, Code, lists | ✓ | — |
| Selection menu: Add TODO, Add Note, Add Plan, Add Bookmark | ✓ | — |
| AI actions: Rewrite, Critique, Ask, Polish, Skills | ✓ | — |
| Shortcuts beyond ⌘B and ⌘I (lists, quote, footnote, TODO) | ✓ | — |
| Typed `[^1]` becomes a footnote | ✓ | — |
| Agent's suggested-edit cards in the text | ✓ | — |
| Bookmarks, source line numbers, line wrapping, typewriter mode | ✓ | — |
| Read aloud | ✓ | — (planned: ✓) |
| Analysis marks, word-count change while editing, word goal | ✓ | — (stays scene-only) |
| Mermaid diagrams drawn | — (planned: ✓) | ✓ (reading only) |
| Plain-Markdown box for notes with raw HTML | — | ✓ |
| `.yaml` files | — | ✓ |
| "Where this appears" (links to this note) | — | ✓ |

## Design

### One module, two configs

```
                ┌──────────────────────────────────────────┐
                │  createProseEditor(host, config)          │
                │                                          │
                │  schema · parser · lossless save          │
                │  input rules · keymap · node views        │
                │  selection bar · [[ list · link box       │
                │  drafts · changed-elsewhere check         │
                │  History hooks · suggested-edit cards     │
                │  read / edit switch (one view)            │
                └───────────────┬──────────────────────────┘
                     ┌──────────┴──────────┐
               sceneConfig              fileConfig
             (manuscript parts on)   (note parts on)
```

The module returns one object per open page, so the rest of the app asks
"the editor that's open" and never reaches for `_pmView`:

```js
var editor = createProseEditor(host, config);
editor.path          // 'manuscript/ch01/01-down.md' or 'story-bible/characters/alice.md'
editor.absPath       // the file on disk, for "Open in editor at line"
editor.lineOffset    // lines of frontmatter above the prose, for line numbers
editor.mtime         // the file's time when opened, for the changed-elsewhere check
editor.view          // the ProseMirror view
editor.editing       // true while editing
editor.dirty
editor.setEditing(true)
editor.save()        // returns a promise
editor.destroy()

activeProseEditor()  // the one open now, or null
```

`activeProseEditor()` picks by the view on show
(`document.documentElement.dataset.view`: scene or file), not by whichever
editor was made last, since a scene and a note can both be in the page.

Plugins and node views get the editor's own context passed in; none reads
a scene global. Three do today and move in P0: footnotes read `_pmView`
(14-footnotes.js:281-299), the Obsidian table view calls
`_obsidianCurrentSourceRel()` (14-obsidian.js:1050), and the scene image
view falls back to `paths[curIdx]` (40-prose-editor.js:20).

The two configs:

```js
var sceneConfig = {
    kind: 'scene',
    save: saveScene,                 // POST /save-scene, as today
    draftKind: 'scene',
    analysisMarks: true,             // Analysis highlights in the prose
    wordCounts: true,                // +words while editing, word goal
    readAloud: true,
    bookmarksInList: true,
    lineNumbers: true,
    wrapping: true,                  // hard-wrap kept per scene
    typewriter: true,
    plainMarkdownFallback: false
};

var fileConfig = {
    kind: 'file',
    save: saveFile,                  // POST /api/files/save, as today
    draftKind: 'file',
    analysisMarks: false,
    wordCounts: false,
    readAloud: true,
    bookmarksInList: false,          // bookmarks work in the note, not in the Bookmarks list
    lineNumbers: true,
    wrapping: true,
    typewriter: true,
    plainMarkdownFallback: true,     // raw HTML, or a save that would lose words:
                                     // edit as plain Markdown
    backlinks: true,                 // "Where this appears"
    previewLimitKB: 64               // larger notes show as text, as today
};
```

Everything not in the configs is the same for both: the selection bar, all
shortcuts, footnotes, callouts, tables (shown, kept as written), Obsidian
forms, Mermaid diagrams, the `[[` list, the link box, bookmarks, the AI
actions and their suggested-edit cards.

The plain-Markdown fallback (69-file-edit.js:145-168) has three triggers
today. Once notes use `obsidianWrapTokenizerForTables`, the nested-table
trigger (:150-152) goes. The raw-HTML trigger and the word-count check
(a save that would change the note's word count) stay on `fileConfig`,
since the word check stops a save from losing text.

The scene disk-change watcher in 60-selection.js (:1490-1622) stays with
scenes. Moving the selection bar onto `activeProseEditor()` takes only the
bar, not the watcher; notes keep their own changed-elsewhere check.

### One editor and one reader

Two parts, both built from the same Markdown rules (one parser and schema
setup, the same Obsidian forms, footnotes, callouts and Mermaid):

```
                 shared Markdown rules
            (parser · schema · forms · Mermaid)
                ┌──────────┴──────────┐
           EDITOR                   READER
   createProseEditor(…)       renderProseReader(…)
   a scene, reading/editing   Read the book: every scene on one page
   a note, editing            file preview: a note, reading
```

- **Editor.** Scenes, reading and editing, and notes while editing.
- **Reader.** Read the book and file preview. It turns the same rules into
  a plain page, not a live editor, so every scene stays on the page. That
  keeps ⌘F finding any word in the book, copying across scenes, and
  footnote numbers running on through the whole book.

```
 BEFORE                                AFTER
 scene:        40-prose-editor.js      scene:        editor (sceneConfig)
 note, edit:   69-file-edit.js         note, edit:   editor (fileConfig)
 note, read:   renderSafeMarkdown      note, read:   reader
 Read the book: renderSafeMarkdown     Read the book: reader
```

Read the book needs two fixes on the way:
- Footnotes take a starting number (`footnoteStart`, which 45-book.js:69
  passes today), and their anchor and reference ids stay unique across
  scenes, so a click on note 12 in chapter 3 goes to the right note.
- Time it on a long book first (open, scroll, memory), against today's.

File preview keeps what it has today: Mermaid diagrams, the 64 KB limit
(70-dashboard.js:2172), and "Where this appears" (70-dashboard.js:2184).

It also keeps drawing arc charts. A ```` ```proseview:arc ```` block, an arc
copied into a plan or note, is drawn today by `mountArcChart`
(73-arcs-loader.js:34), which renderSafeMarkdown calls when `ctx.mermaid` is
on (68-discuss.js:6726); it loads the Arcs code only when a page has one.
The reader keeps that path for files. Scenes don't get arc charts.

Chats and agent answers keep renderSafeMarkdown: they are not manuscript
files and are never edited.

### Mermaid diagrams in scenes

Ari wants Mermaid in scenes too, as notes and chats have it today.

How it draws today: 68-mermaid.js loads the vendored mermaid.min.js
(2.5 MB) only when a page has a ```` ```mermaid ```` fence, draws it with
`securityLevel: 'strict'`, follows the theme, and caches the drawing. Chats
and file preview use it; the scene editor shows the fence as code.

In scenes:

| Where | What you see |
|---|---|
| Scene, reading | The drawn diagram. |
| Scene, editing | The drawn diagram. Click it to edit its code in a small box under it, like the link-edit box; Done redraws it, Escape leaves it. A diagram with an error shows the error and its code. |
| Read the book | The drawn diagram. |
| Saving | The fence is written back byte for byte. A diagram node holds its source as written. |
| Exports | Drawn as pictures: SVG in EPUB and PDF, PNG in Word. Command-line exports print the code. |

Page size: mermaid.min.js stays out of the page and loads only when a
scene, note or book page has a diagram, as chats do now.

**Exports (Ari, 2026-12-28).** Proseview has no browser on the export
side (PDF is Typst, EPUB and Word are written in Python), and Mermaid needs
one to draw. So the browser draws each diagram when you export and sends it
with the request: SVG for EPUB and PDF, a PNG for Word, which handles SVG
poorly. No new dependency. Exports run from the command line, with no
browser, print the code as today.

### Actions that need a file path, not the open scene

Today these read `paths[curIdx]` and `meta[p]` (`abs_path`,
`txt_line_offset`; 60-selection.js:534-545, 569-585). A note has no
`meta[p]`, so they read the editor handle instead: `path`, `absPath`,
`lineOffset` and `mtime`.

| Action | Needs |
|---|---|
| Add TODO, Add Note | Write a comment into any Markdown file. Needs `path`, `lineOffset` and `mtime` (the saved time, so a TODO never lands in a changed file). The server's `_resolve_annotation_target` already accepts any path. |
| Add Bookmark | Bookmarks are `<!-- BOOKMARK: … -->` comments in the file, so they work in a note. The Bookmarks list stays scenes only; a test checks it leaves notes out. |
| Add Plan… | A plan's `scenes:` list already takes any path, so it can name a note. |
| Rewrite, Critique, Ask, Polish | Send the file path and its text; the server already reads any file. |
| Suggested-edit cards | Apply to the file the card names. |
| Open in editor at line | Needs `absPath` and `lineOffset`. |

### Not shared, and why

Only the measures of the manuscript stay scene-only: Analysis marks, word
counts and goals, beats, Timeline and Arcs. They count the book, and a
character sheet would skew them. Analysis never runs on a note, even when
asked. Bookmarks work inside a note but don't show in the Bookmarks list. `.yaml` editing stays file-only, since a
scene is never YAML.

## Priorities

**P0: one module, no behaviour change.**
1. Move the shared setup (schema, parser, serializer, keymap, input rules,
   node views) into one function both editors call. This removes the four
   parser setups and the note editor's own table code, and drops the
   fallback's nested-table trigger.
2. Pass the editor's context into plugins and node views (footnotes, the
   Obsidian table view, scene images), so none reads a scene global.
3. Add `activeProseEditor()`, picked by the view on show, and move the
   selection bar onto it, so the bar works in the note editor. Formatting
   buttons and all shortcuts come with it; the scene disk watcher stays
   behind.

**P1: notes get the scene features; one reader.**
4. TODO, Note, Bookmark and Add Plan read the editor handle.
5. AI actions and suggested-edit cards read the editor handle.
6. The reader: file preview and Read the book render from the shared
   rules, with footnote numbers and ids running across the book. Time Read
   the book on a long book first.
7. Read aloud works in notes.
8. Mermaid in scenes: drawn when reading, click to edit while editing,
   saved as written.

**P2: finish.**
9. 69-file-edit.js becomes a thin `fileConfig` wrapper; 40-prose-editor.js
   becomes the module plus `sceneConfig`.
10. Mermaid in exports: the browser draws each diagram at export time
    (SVG for EPUB and PDF, PNG for Word).

Each step ships on its own and leaves the app working.

## Tests that guard it

- Lossless save: the shared fixtures in tests/test_lossless_markdown.py,
  tests/test_obsidian_js.py, test_footnote_editor.py and
  test_callout_editor.py run against the one parser setup. Add the same
  fixtures saved through the note editor.
- Browser: test_browser_e2e.py, test_edit_bar_e2e.py,
  test_note_edit_e2e.py, test_edit_dirty_state_e2e.py, test_book_e2e.py and
  test_vault_e2e.py must pass unchanged after P0. test_book_e2e.py also
  guards step 6: ⌘F-style text search across the page, copying across two
  scenes, and footnote numbers and links running across chapters.
- New browser tests: the selection bar in a note (Bold, Highlight, TODO),
  a note's draft surviving a reload, a note changed elsewhere not being
  overwritten, the Bookmarks list leaving notes out, Mermaid in a scene
  (drawn, edited, saved byte for byte), and Mermaid and a `proseview:arc`
  chart still drawn in file preview.

## Risks

- **Lossless save.** Two editors become one parser; a difference in how
  tables or raw HTML are kept would rewrite notes. The fixtures above run
  on both configs before anything moves.
- **Drafts and the changed-elsewhere check.** Scenes and notes store drafts
  under different kinds ('scene', 'file'). Keep both names so drafts saved
  before the change still restore.
- **Footnotes, callouts, tables, Obsidian forms.** Each has its own node
  views today; they move once and are tested in both configs.
- **Global state.** About 300 uses of `_pmView` in over 20 files. P0 keeps `_pmView`
  working as an alias for `activeProseEditor().view` and moves files over one
  at a time.
- **Phone layout and the bar.** The selection bar's placement on a phone
  and in the file view needs checking at narrow widths and in zoom.
- **Read the book on a long book.** The reader must be no slower than
  today's page. Timed before step 6 ships. `_bookRedraw` (45-book.js:225)
  keeps the reading position by paragraph; the reader must keep the same
  paragraphs so that still works.
- **Mermaid while editing.** A diagram is drawn by a script outside the
  editor; its node view must never let the drawing into the saved text.
- **Page size.** The module must not grow the page: scene-only parts
  (Analysis marks, read aloud) can load lazily, as other views do in
  templates/assets/lazy/. mermaid.min.js (2.5 MB) loads only when a page
  has a diagram.

## Decisions (Ari, 2026-12-28)

1. Read aloud works in notes.
2. Read the book moves now (P1, step 6), as a plain page with every scene
   on it, built by the reader from the same rules as the editor. This
   replaces the earlier plan of views made as you scroll.
3. Bookmarks in notes don't show in the Bookmarks list.
4. Analysis never runs on a note.
5. Mermaid diagrams work in scenes too (P1, step 8).
6. Mermaid in exports is drawn as pictures: the browser draws each diagram
   when you export (SVG in EPUB and PDF, PNG in Word). Command-line exports
   still print the code.
