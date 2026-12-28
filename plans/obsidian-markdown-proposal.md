---
title: Obsidian Markdown in Proseview
status: proposal
date: 2026-12-28
---

# Obsidian Markdown in Proseview

## Goal

Support the Markdown features writers already type, and match Obsidian, with
a few small differences. A writer who opens an Obsidian vault in Proseview
should see what Obsidian shows them, not raw symbols.

Two rules hold for everything below:

- **The file never changes.** Proseview only changes how text looks on
  screen. Saving writes back exactly what was typed, as today.
- **The scene editor works as it already does.** Bold, callouts and
  footnotes show finished while editing, and these forms do too. A link is
  edited in a small box when you click it while editing. `[[links]]` are
  part of the editor's schema and saving, so an edit never escapes the
  brackets, and saving stays lossless.

## Status

Nothing is built yet. This is what is planned.

## Where things stand today

Checked in the code at 669fc04, not yet clicked through in the app.

| Feature | Scene view | Read the book | File preview | Exports |
|---|---|---|---|---|
| `[[links]]`, `![[images]]`, `==highlights==`, `%%comments%%` | Raw | Raw | Raw | Handled (highlight color dropped) |
| ~~Strikethrough~~ and tables | Raw | Works | Works | Works |
| Task lists `- [ ]` | Raw | Works | Works | Prints `[ ]` |
| Callouts `> [!note]`, footnotes `[^1]` | Works | Works | Works | Works |

Why: the scene view uses a CommonMark-only parser, so anything beyond plain
CommonMark stays as text. Read the book and the file preview render in the
browser with marked, a GitHub-style parser, which knows tables and task
lists but not Obsidian's forms. Exports handle the Obsidian forms in Python
(markdown-it and `proseview/obsidian.py`). So the export rules are mirrored
in JavaScript, with test cases shared by both, as callouts and footnotes
already are. They apply only to book prose and files, never to chat replies.
Renaming a file (`rename_repository_entry` in `proseview/repo.py`) moves the
file only, so any `[[link]]` to it stops matching.

## What it looks like

A link while reading. It's a quiet underline, with no brackets:

```
  She called Nima twice before the train left.
             ‾‾‾‾
```

A link clicked while editing opens a small box under it:

```
  She called Nima twice before the train left.
             ‾‾‾‾
             ┌────────────────────────────┐
             │ File  characters/Nima.md   │
             │ Text  Nima                 │
             │            Remove   Done   │
             └────────────────────────────┘
```

A link with no matching file is dimmed, with a dashed underline:

```
  She left the keys with Mrs Dowd.
                         ┄┄┄┄┄┄┄┄  (gray)
```

A comment while editing is gray text, so it's clearly a note to yourself and
not story. While reading, and in the exported book, it's gone:

```
  Editing:  By the time she arrived, the last train had gone. %%check the timetable%%
                                                               └──── gray ─────────┘
  Reading:  By the time she arrived, the last train had gone.
```

A highlight looks like a highlighter pen in both modes:

```
  ▓▓check this▓▓  (soft yellow behind the words, no == shown)
```

## P0: show what is already in the file

1. **Links.** `[[Nima]]`, `[[Nima|her brother]]` and `[[Nima#Childhood]]`
   become links. Clicking opens the file, at that heading if one is named.
   Files match by name anywhere in the book, as in Obsidian (see Finding
   files). As in Obsidian, a plain click opens the file in place and Back
   returns. Cmd-click (or middle-click) opens it in a new tab, using the
   tabs the PWA and Chrome already support (Ctrl-click on Windows and
   Linux).
2. **Pictures.** `![[map.png]]` shows the picture. `![[map.png|300]]` sets its
   width to 300 pixels.
3. **Highlights.** `==check this==` gets a highlighter color.
4. **Comments.** `%%comments%%` are gray while editing, and hidden while
   reading and in exports.
5. **Strikethrough and checkboxes** show properly in scenes, the same as in
   Read the book. **Tables** show read-only in scenes, as the note editor
   already does ("Tables are kept as written").
6. **Lossless.** Saving never rewrites these forms, as with footnotes.
7. **File preview.** Character sheets and other notes show the same forms
   as Read the book. Viewing comes first; editing in files comes with the
   scene editor work.
8. **Word counts.** `%%comments%%` don't count in word counts or Analysis
   (`prose_only` in `lexical.py`, `highlights.py` and `scenes.py`).

Read the book gets the same treatment as the scene view: links, pictures and
highlights shown, comments hidden.

## Finding files

- The server keeps a name index of every file in the book, outside dot
  folders, and tells the page where each link leads.
- When names repeat: a full path wins, then a file in the same folder as the
  file with the link, then the shortest path (sorted order on a tie).
  Exports use the same order, so the screen and the book agree.
- Creating a missing file shows where it will go (by default the folder of
  the file with the link) and lets the writer change it.

## P1: make links pleasant to use

9. **Suggestions.** Typing `[[` lists the book's files as you type.
10. **Renames.** Renaming a file or a folder updates the links that point to
    it, in every form: `[[folder/old]]`, `[[old.md]]`, `[[old#Heading]]`,
    `[[old|alias]]` and `![[old.png]]`. Proseview lists the files it will
    change and asks first. If a linked file has unsaved edits, it asks the
    writer to save them first.
11. **Preview.** Hovering a link shows the start of that file.
12. **Export checkboxes.** Exports print ☐ and ☑ instead of `[ ]`.
13. **Export warning.** The check after export warns about a `%%` comment
    written over several lines without a line that is just `%%`, since it
    would print (see Where Proseview differs from Obsidian).
14. **Other names for a file (small).** Proseview reads the `aliases` list
    in a file's frontmatter, as Obsidian does, so `[[Nim]]` or
    `[[Detective Rahimi]]` opens Nima's page instead of looking like a
    missing file. Proseview doesn't read aliases today. Aliases also show
    in the `[[` suggestions.

## P2: where a character or place appears

15. **Where this appears (medium).** A file's page, such as a character
    sheet, lists every scene that links to it or mentions it, with the line.
    It searches for the file's name and its aliases, so it works even
    without `[[links]]`. Obsidian calls these backlinks; this is one plain
    list, not a panel of linked and unlinked mentions.

## Where Proseview differs from Obsidian

- **Missing files.** Obsidian creates the file when you click a link to
  nothing. Proseview says "No file called Nima" and offers to create it,
  showing where.
- **Renames ask first** (item 10). Obsidian has a setting for this. Proseview
  always shows the list, because a rename touching many scenes should never be
  a surprise.
- **Multi-line comments.** A comment over several lines opens and closes
  only on a line that is just `%%`, so a stray `%%` in prose can't hide the
  rest of the book. `%%start` … `end%%` across lines is therefore not a
  comment, and it would print, so the check after export warns about it.
- **Left out unless asked for:** opening a link beside the scene (split
  view), graph view, canvas, plugins, `#tags`, math,
  embedding whole notes (`![[Nima]]`), and block links (`[[Nima#^abc]]` opens
  the file but not the block).
- **`#tags`: labels already cover this.** Each scene has one label, shown in
  color in the file tree and in Read the book. Setting
  `story.label_field: tags` in `.proseview.yaml` uses each scene's first tag
  as its label. A `#subplot` typed in the prose stays plain text.
- **Quick switcher and search.** Obsidian's are covered by ⌘K, which
  searches scenes, prose, notes and files.

## Order

By priority:

1. P0, starting with the smallest step: Read the book and file preview
   viewing, with the duplicate-name order for links and exports. Then the
   rest of P0, including the scene editor (which is changing right now) and
   `%%comments%%` out of word counts (item 8).
2. P1, including the export warning (item 13) and other names for a file
   (item 14).
3. P2, where this appears (item 15).

## Not changing

- No new file format and no sidecar data. Links resolve from file names on
  every load.
- No change to how exports treat these forms today, other than items 12
  and 13 and the duplicate-name order.

## Decisions

Decided: Read the book comes first.
Decided: a link click opens the file in place; Cmd-click (or middle-click)
opens it in a new tab. No Cmd-Option-click and no split view (Ari,
2026-12-28).

Decided by Ari, 2026-12-28:
- No symbols at the cursor; the scene editor works as it does for bold,
  callouts and footnotes, with a small box for editing a link.
- Read the book and the file preview mirror the export rules in JavaScript,
  with shared test cases, for book prose only, not chat replies.
- Tables are read-only in scenes.
- File preview viewing comes with Read the book; editing in files comes
  with the scene editor work.
- `%%comments%%` don't count as story in word counts or Analysis.
- Duplicate names: full path, then same folder, then shortest path.
- Creating a missing file shows where it will go and lets the writer change
  it.
- Renames cover folders and every link form, and ask the writer to save
  unsaved edits first.
- The check after export warns about `%%` comments over several lines.
- Other names for a file (`aliases`) go into P1.
- Where this appears (a plain list of backlinks and mentions) goes into P2,
  after P1. Backlinks are no longer left out.
