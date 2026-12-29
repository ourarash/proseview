---
title: Source Control sidebar
status: proposal
date: 2026-12-28
---

# Source Control sidebar

## Goal

Writers can't currently see what has changed since their last commit. Give
them a **Source Control** view in the left sidebar that looks and works like
VS Code's: a message box, a **Commit** button, and a list of changed files.
Clicking a file shows the diff. Each row can be opened, discarded or staged,
and a push sends the commits to GitHub.

The work is complete when a writer can see every uncommitted change, read each
one as prose, commit and push, all without leaving Proseview. Proseview should not
turn into a Git IDE in the process.

## Status

Nothing is built. This is a proposal. It replaces an earlier draft that had
recent commits and a Record mode, which were cut to keep v1 small.

## Why no Git library

Proseview runs the `git` command and reads its output, which is what VS Code's
Source Control does too. The command already honours everything the writer's
setup depends on: hooks, git-crypt filters, SSH keys and the Mac keychain.
Libraries that reimplement Git (pygit2, dulwich) get those things wrong. For
example, git-crypt files would come back as encrypted bytes. GitPython is a
thin wrapper around the same command, so it adds a dependency and saves no
work. Diffs reuse Proseview's own renderer, `render_scene_diff_html`, which
already keeps prose readable and copies cleanly, so a JS diff library such as
diff2html adds little.

## Where things stand today

Checked in the code at `b8abb0d`.

- **What changed** (`#ledgerDialog`, `history.py:what_changed`,
  `lazy/what-changed.js`) shows words written and cut per scene against a
  commit or Proseview's record. It covers the manuscript only, counts words
  rather than showing text, and opens the scene editor, not a diff. It stays
  as it is.
- **The diff modal** (`#diffModalOverlay`, `_showDiffModal` in
  `66-history.js`, `render_scene_diff_html` in `server.py`) renders Inline,
  Split and whole-file diffs. Today its footer has two fixed buttons
  (Restore, Overwrite), and Escape closes it without returning focus to
  whatever opened it.
- **Git helpers**: `_run_git` / `_run_git_bytes` in `history.py`. They set no
  timeout and no `GIT_TERMINAL_PROMPT=0`. The git-crypt handling lives in
  `_git_blob_texts`, not in `_run_git`.
- **Safety helpers**: `record_file_backup` in `repo.py` keeps a restorable
  copy of any file in the repository, which the History tab shows.
  `trash_repository_entry` moves a file into `.proseview/trash/`.
- **Activity bar** (`#activityBar` in `index.html.j2`, `80-sidebar-init.js`):
  **Files** toggles `#repoSidebar`. Static snapshots leave out the views that
  need a server.

## Design

### Activity bar

- Add a **Source Control** button below **Files**, with VS Code's branch
  icon. When files are uncommitted, the icon shows a small count badge, as in
  VS Code.
- **Files** and **Source Control** share `#repoSidebar`, and only one is shown
  at a time. Clicking the mode that's already active closes the sidebar, as
  in VS Code. Sidebar width, resizing and the phone overlay all stay the same.
- Hidden in static snapshots, in the in-browser app, and in books that aren't
  Git repositories.
- On a phone or a narrow window, where the activity bar is hidden, the
  sidebar header gets a `Files | Source Control` switch.

### The panel (top to bottom)

1. **Header**: `Source Control` and a Refresh button.
2. **Message box**: `Message (⌘Enter to commit on "main")`. It grows as the
   writer types.
3. **Commit button**: commits the staged files when there are any, and
   otherwise every change. The label says which: `Commit all (5)` when
   nothing is staged, `Commit staged (2)` when something is, so a file
   staged and forgotten ten minutes ago can't surprise the writer. "Every
   change" stages the explicit list of non-`.proseview/` dirty/untracked paths
   from `git status` (never a bare `git add -A`, and never `:!.proseview`,
   which fails when `.gitignore` ignores `.proseview/`). The button stays
   disabled while the
   message box is empty. Its drop-down (`⌄`) has
   **Commit** and **Commit & Push**.
   - **Push**: when the branch has an upstream and is ahead, a quiet
     `Push (N↑)` button sits under Commit. It runs `git push` and nothing
     else (no pull, no force). If the branch is behind or has no upstream,
     push is hidden and one muted line says so (`Behind origin by N. Pull in
     a terminal.` or `No upstream branch.`). A rejected push shows Git's own
     message in one line.
   - **Commit & Push when the push fails** (offline, rejected): the commit
     still counts. The message box clears, the list refreshes so
     `Push (1↑)` appears, and the push error shows in one line, so the
     writer doesn't think the commit failed and submit it again.
4. **Banners**, shown above Commit only when they apply:
   - **Unsaved edits in *name*. Save** appears when the open scene or file has
     unsaved edits, so the commit doesn't miss them. It uses the editor's
     unsaved flag (`editor.dirty` once the unified editor lands, `_pmDirty`
     plus the file editor's flag before then).
   - **A Git merge or rebase is in progress. Finish it in a terminal.**
     appears when `.git/MERGE_HEAD`, `rebase-merge` or `rebase-apply` exists.
     Commit, Stage and Discard are disabled until it's finished.
5. **Staged Changes**: shown only once something is staged, with
   **Unstage all**.
6. **Changes**: modified, new, deleted and renamed files, with a count.
   - Each row shows the scene title, or the file name for other files, with
     its folder in a muted colour and a status letter (`M`, `U`, `D`, `R`).
   - On hover or focus: **Open**, **Discard**, **+** (Stage). Staged rows
     show **−** (Unstage) instead.
   - Clicking a row opens its diff.

There is no branch picker, pull, commit history or `...` menu in v1.

### Diff

Reuse `#diffModalOverlay` and `render_scene_diff_html`, keeping Inline / Split,
whole file, the remembered font size and Escape to close.

- A changed file is compared with its staged version, or with `HEAD` if it
  has none. A staged file is compared from `HEAD` to its staged version.
  Committed text is read through `_git_blob_texts` (`HEAD:<path>`) and staged
  text through the same filters with `:<path>` (`git cat-file --filters`), so
  git-crypt books show text, not bytes, in both.
- In a new repository with no commits yet (no `HEAD`), the old side is
  empty instead of an error.
- A new file shows every line as added, and a deleted file shows every line
  as removed.
- Images, PDFs and other binary files show `Binary file changed` and the
  sizes instead of a diff.
- The footer gets **Open**, **Stage** / **Unstage**, **Discard** and
  **Close**. This means changing `_showDiffModal` so that callers pass their
  own buttons in place of the two fixed ones.
- Escape and Close return focus to the row that opened the diff.

### Never losing words

- **Discard** confirms in place: the first click changes the button to
  **Confirm discard**, and there's no pop-up.
  - A changed text file: Proseview saves its current text with
    `record_file_backup` first, so the writer can get it back from History.
  - A deleted file: nothing is on disk to back up, and restoring brings it
    back, so there's no backup.
  - A changed binary file (cover, image, PDF): a copy goes to
    `.proseview/trash/` before restoring, since `record_file_backup` stores
    text only.
  - A new (untracked) file moves to `.proseview/trash/`, and a toast says
    where it went. `trash_repository_entry` only accepts paths inside the
    file browser's folders (`_resolve_managed_repository_path`), so pull its
    move into a small helper that takes any checked repository path outside
    `.git/` and `.proseview/`, and have both callers use it.
- If the discarded file is open, the editor reloads it. If the open file has
  unsaved edits, Discard asks the writer to save or close it first.
- Paths are checked to be inside the repository. `.proseview/` is never
  listed, staged or committed, whether or not it's gitignored: status rows
  under it are dropped, `all` stages only the listed non-`.proseview/` paths,
  and commit unstages `.proseview/` first if it was staged outside Proseview.

### Git calls that can't hang

Every call goes through one helper that sets `GIT_TERMINAL_PROMPT=0` and a
timeout. If a commit fails (a hook rejects it, or `user.name` / `user.email`
isn't set), the panel shows Git's own message in one plain line under the
button and keeps the message box text.

## Backend

One small module (`proseview/source_control.py`), built on `_run_git`:

- `GET /api/git/status` returns `{branch, upstream, ahead, behind,
  in_progress, staged: [...], changes: [...]}` from `git status --porcelain=v2 -z --branch --untracked-files=all`, with
  scene titles. `--branch` gives the branch, upstream and ahead/behind
  counts. `--untracked-files=all` lists each file in a new chapter folder
  instead of one folder line, so each can be diffed and staged.
- `GET /api/git/diff?path=&staged=0|1&mode=&context=` returns `{ok,
  diff_html, binary}`.
- `POST /api/git/stage` and `POST /api/git/unstage` take `{paths}` or
  `{all: true}` (stage-all passes the explicit non-`.proseview/` paths from
  status).
- `POST /api/git/discard` takes `{path}` and returns `backup_path` or
  `trash_path`.
- `POST /api/git/commit` takes `{message, push: false}`.
- `POST /api/git/push` runs `git push` with a longer timeout than the other
  calls, and returns `{ok, error}`.

The badge needs one status call when the page loads, since it shows while
the sidebar is closed or on Files. After that the panel refreshes when it opens, after each action, after a save or an
agent edit, and when the window gets focus. There's no background polling.

## Scope

| In v1 | Later, if writers ask | Not planned |
|---|---|---|
| Icon with count badge | Commit history | Branches |
| Message box, Commit and Commit & Push | Git history in a scene's History tab | Pull, fetch, sign-in setup |
| Push when ahead (no login prompts) | | Merge and conflict tools, force push |
| Changes and Staged Changes lists | | Staging single lines or hunks |
| Open, Discard, Stage and Unstage per row | | Stashes, submodules |
| Prose diff on click | | |
| Unsaved edits and merge-in-progress banners | | |

## Tests

- **Backend (temporary repositories)**: a clean repository; modified, new,
  deleted, renamed and binary files; a file both staged and changed again;
  commit with and without staged files; discard backs up first, or moves the
  file to trash; merge-in-progress blocks writes; a failing hook and missing
  `user.email` give a plain error; a call can't hang waiting for a prompt;
  push succeeds to a local bare remote, is hidden when behind or with no
  upstream, and a rejected or unreachable push gives a plain error without
  hanging; paths outside the repository and `.proseview/` are refused, and Commit all
  leaves `.proseview/` out in a repository that doesn't ignore it; a new
  chapter folder lists each file; a repository with no commits diffs and
  commits; discarding a deleted file and a binary file; Commit & Push
  with a failing push keeps the commit and shows `Push (1↑)`; a git-crypt
  book diffs as text, both committed and staged.
- **UI**: Graphite Dark and a light theme; switching between Files and
  Source Control; closing and reopening the sidebar; reloading; phone width;
  ⌘Enter; Discard then Confirm discard; Escape returning focus; non-Git books
  and static snapshots hide the icon. Check it on a copy of Ari's book, not
  the book itself.

## Decisions (Ari, 2026-12-28)

- The badge shows a number, like VS Code.
- Push is in v1.
