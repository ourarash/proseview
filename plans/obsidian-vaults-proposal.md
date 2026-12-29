---
title: Frictionless Obsidian Vault Support in Proseview
status: proposal
date: 2026-12-29
---

# Frictionless Obsidian Vault Support in Proseview

## Goal

Make Proseview a reliable companion studio for Obsidian novel vaults:
**Keep Obsidian for drafting, mobile sync, and story-bible linking. Open the
same folder in Proseview for book-typography reading, prose revision,
structural views (Outline, Timeline, Arcs, Links), and print, EPUB, or Word
publishing.** Writers can create, reorder, rename, and delete scenes in
Proseview while continuing to use the same vault.

This proposal is a companion to
[obsidian-markdown-proposal.md](obsidian-markdown-proposal.md), which covers
in-file Obsidian Markdown syntax (`[[wikilinks]]`, `![[embeds]]`,
`==highlights==`, `%%comments%%`, callouts, rename-safe links). This document
covers **vault-level** support: a shared book spine with chapter identity,
string-safe YAML parsing, scoped natural sorting, opt-in layout switches,
Longform 2.2.2 support with native scene reordering and index edits that
preserve unrelated bytes, a confirm-and-save book chooser with preview, and
zero-signing vault startup.

### First-open experience

| Vault shape | First open | Why |
| :--- | :--- | :--- |
| Has a `manuscript/` folder | **0 clicks** (as today) | Explicit Proseview layout. |
| Single Longform `scenes` draft | **0 clicks** | Frontmatter explicitly declares the book; show *"Using Longform project · Change"* without writing `.proseview.yaml`. |
| Longform with several drafts | **1 click** | Pick a draft. Proseview remembers it locally by its vault-relative index path. |
| Flat folder of chapters (`Book/Chapter 1.md`..`12.md`) | **1 click** | Confirm `chapter_per_file: true`. |
| `Part / Chapter / Scene` folders | **1 click** | Confirm `parts: true`. |
| Big vault with other notes | **1 click** | Confirm book folder and `exclude_dirs`. |

### Guiding rules

- **Never reorganize the author's vault.** Do not require renaming files,
  adding `01-` prefixes, moving folders, or leaving Obsidian.
- **Keep the folder depth-2 limit by default.** Existing Proseview books rely
  on depth > 2 staying excluded so files like `ch02/review/notes.md` do not
  become scenes. 3-level `Part / Chapter / Scene` layouts use an explicit
  opt-in `parts: true` switch.
- **Confirm once per vault.** A single Longform `scenes` draft opens directly.
  For guessed layouts such as flat chapters, `parts: true`, or excluded
  folders, show preview counts and let the writer confirm. Proseview remembers
  the confirmed choice in its own settings across launches. **Save to
  `.proseview.yaml`** is an optional action for sharing the setup with the
  vault.
- **Manage Longform scenes in Proseview in the first release.** Phase 1B
  builds reading, prose editing, and live reload. Phase 1C adds scene
  reordering and other index edits that preserve unrelated bytes. Renaming
  or deleting a Longform scene requires quitting Obsidian. On macOS,
  Proseview skips the prompt when it confirms Obsidian is no longer running.
- **No multi-step setup wizard.** One confirmation screen when a choice is
  needed.
- **One shared spine with chapter identity.** Scene membership, `book_index`,
  `chapter_id`, and `chapter_title` are resolved once in
  [scenes.py](../proseview/scenes.py) and consumed directly by Reading,
  Outline, Sidebar ([repo.py](../proseview/repo.py)), Analysis
  ([generator.py](../proseview/generator.py)), and Export
  ([export.py](../proseview/export.py)).

## Status

**Core vault support is implemented in the working tree.** The shared
spine, vault chooser, Longform reading and reload, and native scene
management are in place. Outline now counts a Longform divider as a
scene when it gains prose, without a page reload. The clean-Mac
install and double-click launch are verified, completing the release
checks in this proposal. See the
[release sweep results](#batched-release-verification-on-macos).

A layout or draft in `.proseview.yaml` takes precedence over a remembered
local choice. Explicit shared options also apply when the vault uses a
local layout. Sharing from the chooser remains optional. Before changing
the index, Proseview checks that scenes outside the edit keep their
resolved chapter assignments.

The versioned test-vault generator
([make_obsidian_test_vaults.py](../scripts/make_obsidian_test_vaults.py))
creates the four *Alice's Adventures in Wonderland* test vaults.

## Why Obsidian vaults first

- **Companion, not replacement.** Asking an author to abandon Word or Scrivener
  creates high switching cost. As a plain-Markdown studio, Proseview lets
  Obsidian writers keep their vault, Canvas, worldbuilding, and plugins while
  gaining what Obsidian lacks between first draft and finished book.
- **Longform leaves a clean, well-defined gap.** Inspecting Longform 2.2.2
  live in Obsidian confirmed that most of its workflow is its **Scenes** tab
  (drag-and-drop scene ordering and indentation stored in `Index.md`'s YAML
  frontmatter), plus multi-draft switching, session word goals, and a raw
  `manuscript.md` compiler. It has **no** continuous book reading view, **no**
  prose checks or style analytics, **no** Outline board, Timeline, or
  character presence tracking, and **no** typeset PDF/EPUB/DOCX export.
- **Focused scope.** Supporting Longform's `Index.md` also gives Proseview a
  proven, non-proprietary index format rather than inventing a competing one.

## Test vault harness (already built)

[scripts/make_obsidian_test_vaults.py](../scripts/make_obsidian_test_vaults.py)
is a stdlib-only, repeatable generator that builds four realistic Obsidian
vaults from Proseview's public-domain *Alice's Adventures in Wonderland* demo
manuscript ([fixtures/demo-book/](../fixtures/demo-book)).

By default it writes **outside this repository** to
`~/github/proseview-test-vaults/` (with an index at
`~/github/proseview-test-vaults/README.md`) so Git-backed vaults have clean,
standalone `.git` repositories and Obsidian's `.obsidian/workspace.json` writes
never dirty Proseview's worktree.

```bash
# Create or reset all four vaults (use --only to avoid overwriting installed plugins)
python3 scripts/make_obsidian_test_vaults.py --force
python3 scripts/make_obsidian_test_vaults.py --force --only 02-flat-chapters-vault
```

| Vault | Git | Book path | MD files | What it tests | Baseline Proseview probe |
| :--- | :--- | :--- | ---: | :--- | :--- |
| `01-longform-vault` | No (Obsidian Sync / iCloud style) | `Alice in Wonderland/` | 50 (39 scenes + `Index.md` + 2 `ignoredFiles` + `Characters/` + `World/`) | Longform v2 `Index.md` nested order, flat unnumbered scenes, aliases, wikilinks, embeds, `%%comments%%`, callouts, tasks | Default `manuscript/`: 0 scenes. Pointed at `Alice in Wonderland`: **42 scenes** (counts `Index.md`, `Scratch Notes.md`, `Cut Opening.md`), **1 chapter**, sorted alphabetically starting `A French Mouse`, `A Head to Cut Off`, `A Mad Tea-Party`, `A Queer-Looking Party`. |
| `02-flat-chapters-vault` | Yes (4 backdated commits) | `Book/` | 15 (12 chapters + notes/template) | One file per chapter, zero frontmatter, unpadded `Chapter 1`..`12`, Git history/streaks | Default `manuscript/`: 0 scenes. Pointed at `Book`: **12 scenes**, **1 chapter** (`Book`), sorted `Chapter 1`, `Chapter 10`, `Chapter 11`, `Chapter 12`. |
| `03-nested-parts-vault` | Yes (3 backdated commits) | `Novel/` | 44 (39 scenes + 5 characters) | 3-level `Part / Chapter / Scene` folders, unpadded `Chapter 10`..`12`, Obsidian Properties (`"[[Alice]]"`, mixed block & inline YAML lists) | Default `manuscript/`: 0 scenes. Pointed at `Novel`: **0 scenes** (depth > 2 skipped). |
| `04-big-everything-vault` | No | `Writing/Alice Novel/` | 1,064 (39 scenes + 5 characters + 365 Daily Notes + 500 Zettelkasten + 100 Projects + 50 Reading + 5 Templates + `.canvas` + `.base`) | Large personal vault, non-Git, novel nested beside unrelated notes | Default `manuscript/`: 0 scenes. Pointed at `Writing/Alice Novel`: **44 scenes** across **13 chapters** (counts `Characters/` as chapter 13), sorted `Chapter 1`, `Chapter 10`, `Chapter 11`, `Chapter 12`, `Chapter 2`…. |

### Live Longform 2.2.2 check

Installing Longform **2.2.2** directly in `01-longform-vault` verified two
important real-world details:

1. Our `Alice in Wonderland/Index.md` YAML schema was recognized immediately
   (`26,505w project`, all 39 scenes indexed in exact reading order in
   `.obsidian/plugins/longform/data.json`, and `ignoredFiles` excluded):
   ```yaml
   longform:
     format: scenes
     title: Alice's Adventures in Wonderland
     workflow: Default Workflow
     sceneFolder: /
     scenes:
       - Down the Rabbit-Hole
       - - Down, Down, Down
         - Drink Me
     ignoredFiles:
       - Scratch Notes
       - Cut Opening
   ```
2. Longform leaves `Index.md` visually raw in Obsidian's Properties panel
   (orange JSON summary) because Properties cannot render nested YAML
   objects; on first load with `selectedDraftVaultPath: null`, users run
   `Longform: Open current note’s project` to activate the **Scenes** tab.

### macOS open and quit check

On macOS 26.5.2 with Obsidian 1.12.7, `obsidian.json` still marked the test
vault `open: true` after its only window closed and after the app quit. Use
the vault list for discovery and check whether the Obsidian app is running
when deciding if a rename or delete can proceed.

**Live rename and delete are verified in both flows.** Both operations ran
through Proseview's browser UI on temporary copies of `01-longform-vault`.

- **Obsidian already quit.** Both operations skipped the quit prompt.
  Delete still required its normal inline confirmation.
- **Quit prompt and Continue.** Both operations started with the copied
  vault open in Obsidian. After closing only the vault window, clicking
  **Continue** reported that Obsidian was still running. The prompt stayed
  open, and the scene and index files were untouched. After quitting
  Obsidian, clicking **Continue** again completed each operation.

In both flows, renaming `Drink Me.md` to `Drink Me verification.md` preserved
the scene file byte for byte and changed exactly one line in the Longform
index. Delete removed only the scene's index entry, kept the other 38 scenes
in order, and moved the intact file to `.proseview/trash`.

A follow-up run used an isolated Obsidian profile and a fresh vault copy.

- **Cancel verified for rename and delete.** In each quit prompt, **Cancel**
  dismissed the prompt without sending a file operation or changing the
  scene or index files.
- **Stale `open: true` flag verified.** After Obsidian quit normally, its
  registry still marked the copied vault open. Proseview found the vault
  in the list and completed both actions without showing the quit prompt.
- **Longform scene list verified after reopening.** Longform 2.2.2 showed
  all 38 expected scenes in order. `Drink Me verification` occupied the
  original `Drink Me` slot, and the deleted `The Pool of Tears` was absent.

The original vault was untouched, and the temporary copies were removed.

### macOS rename and delete failure recovery

All four cases were verified through Proseview's browser UI on macOS
26.5.2 using copies of `01-longform-vault`. Each test paused after the
index write and briefly made the copied scene immutable so macOS rejected
the actual rename or trash operation.

- **No newer edit.** Both operations restored the original Longform index
  byte for byte, kept the scene at its original path, and displayed the
  permissions error.
- **Newer external index edit.** Both operations preserved the newer index
  byte for byte, kept the scene and original index backup, reported the
  conflict, and refreshed Outline. The newer index retained the staged
  rename or removal. The scene file remained at its original path.

### macOS character bios and chapter moves

Both checks ran on macOS 26.5.2 through Proseview's browser UI using
temporary copies of `01-longform-vault`.

- **All five character bios verified.** Proseview detected the vault's
  `Characters/` folder. A copied scene's frontmatter listed Alice,
  Cheshire Cat, Mad Hatter, Queen of Hearts, and White Rabbit. Each link
  opened its matching bio and displayed the expected text, including
  filenames with spaces.
- **Move into a childless chapter verified live in Longform.** A temporary
  top-level chapter opener started with no children. In Outline,
  **Move into chapter** placed `Drink Me` immediately below that opener at
  depth 1. Longform 2.2.2 showed the new position and indentation while
  Obsidian stayed open. The move changed only the Longform index.

The temporary copies were removed.

### macOS shared setup and chapter guard

Both checks ran on macOS 26.5.2 through Proseview's browser UI using
temporary copies of `01-longform-vault`.

- **Shared setup wins after relaunch.** The chooser opened a two-scene
  draft and remembered it locally without writing `.proseview.yaml`.
  After the copy's `.proseview.yaml` was set to the original `Index.md` and
  Proseview was fully relaunched, the 39-scene draft opened. The saved
  local choice was still present and unchanged.
- **Chapter guard blocks changes to untouched scenes.** A temporary
  chapter override made moving `Down, Down, Down` into
  `Curiouser and Curiouser` affect the grouping of other scenes. Outline
  refused the move and identified `A French Mouse` as an affected scene.
  The index, scene files, and displayed outline stayed unchanged. No
  index backup was written.

### macOS two-vault relaunch and sharing

The flat-chapters and nested-parts vault copies passed these checks on
macOS 26.5.2 through Proseview's browser UI.

- **Two-vault relaunch verified.** After confirming both layouts and
  restarting Proseview, `02-flat-chapters-vault` reopened `Book/` with
  12 scenes across 12 chapters. `03-nested-parts-vault` reopened `Novel/`
  with 39 scenes across 12 chapters. Each used its own remembered
  choice without creating `.proseview.yaml`.
- **Optional Save and fresh-profile reopening verified.** **Save to
  `.proseview.yaml`** wrote the active vault's file without changing the
  other vault's configuration. Each file restored its vault's layout
  and scene order in a fresh Proseview profile with no remembered choices.

### Baseline performance

Even on the 1,064-note vault (`04-big-everything-vault`),
`build_vault_index()` in [obsidian.py](../proseview/obsidian.py) completed in
**104.9 ms**, and `collect_scene_stats(..., lexical=False)` completed in
**~175–180 ms** on each readable book. Raw indexing speed is already strong.

## Baseline before implementation

### Existing zero-signing startup pieces

- **One-line `uv` installers already exist:** [site/install.sh](../site/install.sh)
  (macOS/Linux) and [site/install.ps1](../site/install.ps1) (Windows) install
  `uv` and Proseview from PyPI without requiring pre-installed Python or admin
  rights, and create a local Desktop launcher (`~/Desktop/Proseview.command` on
  macOS, `.desktop` on Linux). Files fetched via Terminal do not carry macOS's
  browser quarantine flag.
- **Native folder picker already exists in Python:** `choose_folder()` in
  [books.py](../proseview/books.py) uses `osascript` on macOS, PowerShell
  `FolderBrowserDialog` on Windows, and `zenity`/`kdialog` on Linux. It is
  currently only called from [cli.py](../proseview/cli.py), not from an
  **"Open folder…"** button in the browser UI, and Proseview does not yet read
  Obsidian's vault registry (`obsidian.json`).

### Code-level gaps

1. **No shared book spine — and export, sidebar, and analysis re-infer or re-sort independently.**
   `iter_scene_paths()` in [scenes.py](../proseview/scenes.py) is the primary
   scene-discovery choke point used across `scenes.py`,
   [export.py](../proseview/export.py), [server.py](../proseview/server.py),
   [arcs.py](../proseview/arcs.py),
   [setup_links.py](../proseview/setup_links.py),
   [scene_plan.py](../proseview/scene_plan.py),
   [discuss.py](../proseview/discuss.py), and [repo.py](../proseview/repo.py).
   It performs `sorted(manuscript_dir.rglob("*.md"))`, ignores Longform
   draft indexes and `ignoredFiles`, and has no spine model. Worse, downstream
   code re-infers chapters, membership, and ordering separately:
   - `chapter_summaries()` sorts chapters with `sorted(grouped)`
     ([scenes.py:775](../proseview/scenes.py#L775)).
   - `sort_scenes()` sorts `"path"` by `s.path.as_posix()` and `"chapter"` by
     `(s.chapter, s.path.as_posix())`
     ([scenes.py:846-861](../proseview/scenes.py#L846-L861)), called by
     [generator.py:1535](../proseview/generator.py#L1535).
   - `generator.py` builds `chapters = sorted({scene.chapter for scene in scenes})`
     ([generator.py:1547](../proseview/generator.py#L1547)).
   - [export.py:114-142](../proseview/export.py#L114-L142) re-infers chapters
     from `path.parent` and `fm["chapter"]`, then numbers them by runs of
     matching labels via `number_documents()`.
   - [repo.py:554-568](../proseview/repo.py#L554-L568) separately infers
     sidebar scene membership from paths when `scene_keys` is not provided.
   Fixing `iter_scene_paths()` alone would still shuffle both natural-sorted
   chapters (`Chapter 10` before `Chapter 2`) and Longform chapter titles
   (like `"Down the Rabbit-Hole"`), and let Reading, Outline, Sidebar, and
   Export disagree on chapter boundaries.
2. **Alphabetical instead of natural sorting.**
   `Chapter 10`, `Chapter 11`, and `Chapter 12` sort ahead of `Chapter 2`
   (and `Scene 10` ahead of `Scene 2`). Most Obsidian authors do not zero-pad
   filenames.
3. **No opt-in `parts: true` support for 3-level layouts.**
   `iter_scene_paths()` skips `len(relative.parts) > 2` (correctly protecting
   books with `ch02/review/notes.md`), so `03-nested-parts-vault` returns
   **0 scenes** until an explicit opt-in switch exists.
4. **Flat one-file-per-chapter folders collapse into one chapter.**
   `scene_chapter()` in [scenes.py](../proseview/scenes.py) assigns every file
   sitting directly inside the manuscript folder to a single chapter named
   after that folder (`Book`) unless files set `chapter:` frontmatter.
5. **Non-scene subfolders inside a book folder count as chapters.**
   `Writing/Alice Novel/Characters/` in `04-big-everything-vault` is counted
   as a 13th chapter (adding 5 bio files to scene and word counts).
   [config.py](../proseview/config.py) currently has no exclude setting, so
   adding `exclude_dirs` is clean and non-redundant.
6. **Hand-rolled YAML parser in `scenes.py`.**
   `parse_simple_yaml()` in [scenes.py](../proseview/scenes.py) re-implements
   a subset of YAML even though `ruamel.yaml` is already a required dependency
   in [pyproject.toml](../pyproject.toml). It struggles with nested mappings,
   quoted flow lists (dropping commas inside quoted items), multi-line
   structures, and wikilink-wrapped Obsidian Properties (`pov: "[[Alice]]"`,
   `characters: ["[[Alice]]", "[[White Rabbit]]"]`). Also note that blank YAML
   keys (`todos:\n`, `characters:\n`) currently return `[]` in
   `parse_simple_yaml()` but return `""` under `ruamel.yaml`
   `YAML(typ="base")`.
7. **Story-bible path mismatch.**
   `characters_path` defaults to `story-bible/characters/`
   ([config.py](../proseview/config.py)), whereas Obsidian vaults typically
   place character bios in top-level `Characters/` or `Story Bible/Characters/`
   (or inside the book folder).
8. **Chooser only inspects top-level folders.**
   [77-manuscript-setup.js](../proseview/templates/assets/js/77-manuscript-setup.js)
   only evaluates direct children of the vault root, assigns `weight: 0` to
   flat chapter folders (`Book/Chapter 1.md`..`12.md`), and does not offer
   Longform, `parts: true`, `chapter_per_file: true`, or `exclude_dirs`
   confirmations.
9. **Non-Git vault UX needs a dedicated pass.**
   `is_git_repo()` in [history.py](../proseview/history.py) properly rejects
   parent repos and identifies non-Git vaults, but Overview, Goals, local save
   backups/History, and Source Control should be audited together so Obsidian
   Sync / iCloud vaults (without `.git/`) feel complete and intentional.

## Phased roadmap

### Phase 1A — Shared spine, string-safe YAML parser, scoped natural sorting & layout switches

Build the shared foundation before adding Longform support and the chooser.

1. **Shared spine with order, chapter identity & resolved membership**
   - Before changing discovery, audit every Python and JS call site that sorts
     or groups scenes/chapters—including [scenes.py](../proseview/scenes.py),
     [generator.py](../proseview/generator.py), [repo.py](../proseview/repo.py),
     [story.py](../proseview/story.py), [export.py](../proseview/export.py),
     the sidebar tree, Outline, and Timeline.
   - Define one resolved spine where each scene carries its **`book_index: int`**,
     **`chapter_id`**, **`chapter_title`**, optional **`part`**, and explicit
     scene membership.
   - Update `chapter_summaries()`, `sort_scenes()` (default `"path"` and
     `"chapter"`), `generator.py`'s chapter list, `export.py` chapter grouping
     (replacing the independent `path.parent` / label-run inference at
     [export.py:114-142](../proseview/export.py#L114-L142)), and sidebar
     membership ([repo.py:554-568](../proseview/repo.py#L554-L568)) to consume
     the shared spine directly.
2. **Replace `parse_simple_yaml()` with `ruamel.yaml` `YAML(typ="base")` (YAML 1.2)**
   - Do **not** use `yaml.safe_load` for frontmatter: it silently coerces
     `title: No` → `False`, `chapter: 01` → `1`, and `date: 2026-01-01` →
     `datetime.date`.
   - `ruamel.yaml`'s `YAML(typ="base")` with `version = (1, 2)` (already a
     required dependency in [pyproject.toml](../pyproject.toml)) parses full
     YAML 1.2 structure (nested dicts, nested lists, quoted flow lists such as
     `tags: [draft, "ch, 2"]`, multiline strings) while keeping **every scalar
     as a `str`** (`'No'`, `'01'`, `'2026-01-01'`, `'false'`), verified in
     `.venv`. Keep a safe fallback for malformed YAML.
   - **Documented behavior-level changes vs. `parse_simple_yaml()`:**
     - Commas inside quoted flow-list items (`tags: [draft, "ch, 2"]`) are now
       preserved correctly instead of split.
     - Blank YAML keys (`todos:\n`, `characters:\n`) return `""` instead of
       `[]` (verified in `.venv`). Audit and update every list consumer to
       treat `""` as empty.
   - Audit every `frontmatter` / `fm` consumer expecting raw text—starting with
     `_extract_scene_label()` ([scenes.py:533-553](../proseview/scenes.py#L533-L553)),
     which currently re-parses stringified `label: [a, b]`, as well as `todos`,
     `characters`, `tags`, `pov`, `chapter`, and `day`—so real YAML lists and
     nested structures are handled cleanly.
   - Add a **behavior-level parity regression test** verifying that every scene
     in a copy of [fixtures/demo-book/](../fixtures/demo-book) **and** a copy
     of a real manuscript (covering a prologue's `chapter: 0`, flow lists, and
     notes) matches today's behavior (with the two intentional differences
     above asserted explicitly), plus edge-case tests for `title: No`,
     `chapter: 01`, and `date: 2026-01-01`.
   - Unwrap `[[Target]]` and `[[Target|Alias]]` in structured fields (`pov`,
     `characters`, `where`) without altering raw frontmatter on disk unless
     the writer edits it.
3. **Scoped natural sorting (preserve existing books' default order)**
   - Do **not** silently change what `sort_scenes("path")` does for existing
     Proseview books, which could alter an existing book's reading or export
     order.
   - Apply the shared natural sort key (`Chapter 2` before `Chapter 10`,
     `Scene 2` before `Scene 10`) to the **new vault layouts** first (or when
     explicitly opted in).
4. **Explicit `.proseview.yaml` layout switches (keep depth-2 default)**
   - **Keep the default depth-2 limit** in `iter_scene_paths()` so existing
     books with `ch02/review/notes.md` remain excluded.
   - `parts: true` — opt-in 3-level `Part / Chapter / Scene` discovery
     (recording the optional `part` grouping on each scene).
   - `chapter_per_file: true` — treat each top-level `.md` file inside the
     manuscript folder as its own chapter rather than collapsing all into one.
   - `exclude_dirs: [...]` — skip named subfolders inside the manuscript folder
     (such as `Characters/` or `Notes/`). No existing exclude setting exists
     in [config.py](../proseview/config.py).

### Phase 1B — Longform reading and reload, confirm-and-save chooser & zero-signing vault startup

1. **Longform 2.2.2 reading and reload (`proseview/longform.py` + `scenes.py`)**
   - **Match Longform 2.2.2's real discovery:** scan Markdown frontmatter
     across the vault for `longform:` **regardless of filename** (not only
     `Index.md`). Do not rely on a depth-limited `Index.md` scan that could
     falsely declare a vault unambiguous.
   - **Format scope:** scope the first release to `longform.format: scenes`.
     When a `format: single` draft is found, surface a plain message:
     *"Single-file Longform drafts aren't supported yet"* instead of silently
     skipping it.
   - **Remember the draft locally.** Store the selected draft's vault-relative
     index path (e.g., `Alice in Wonderland/Index.md`) in Proseview's settings
     under the resolved vault path.
   - **Missing or malformed index:** surface a clear error naming the missing
     or malformed draft index before falling back to folder-based discovery.
   - Read Longform v2 frontmatter (`format: scenes`, `title`, optional
     `draftTitle`, `sceneFolder` relative to the index file's folder, any
     valid YAML array for `scenes:` — block lists, `scenes: []`, and inline
     flow lists — and `ignoredFiles` patterns) directly into the shared spine
     (`book_index`, `chapter_id`, `chapter_title`, membership).
   - **0 clicks when unambiguous.** If a vault has no explicit or remembered
     book choice, no `manuscript/`, and **exactly one** supported `scenes` draft
     with no other Longform drafts, open it directly. Show a quiet
     *"Using Longform project · Change"* status.
   - **Multi-draft projects:** when multiple Longform drafts exist, let the
     writer pick the draft in the chooser (**1 click**) and show the current
     draft in Settings with a **Change** link.
   - **Indentation-as-chapters rule:**
     - Use Longform indentation for chapters by default (`chapter:` frontmatter
       on a scene still wins when set). No separate on/off switch.
     - Top-level (`indent: 0`) items start a chapter group.
     - Any item nested at **any deeper level (`indent >= 1`, including
       `indent >= 2`)** is a scene inside that enclosing chapter in reading
       order.
     - An indent-0 note with prose body (as in `01-longform-vault`) is
       **Scene 1** of that chapter and supplies the chapter title (without
       duplicating the title heading on export).
     - An empty or heading-only indent-0 divider note supplies only the chapter
       title and is not counted as an empty scene. Show a quiet UI note on
       divider notes (*"Chapter divider — add prose to count it as a scene"*) so
       adding prose never causes an unexplained scene-count change.
     - A completely flat `scenes:` list (no nested children) stays one chapter
       unless scenes declare `chapter:` frontmatter or `chapter_per_file: true`
       is set.
   - **Live reload and unlisted files:** reload the index automatically when
     Obsidian or Longform changes it on disk. Show `.md` files in
     `sceneFolder` that are absent from `scenes:` and unmatched by
     `ignoredFiles:` as **"Not in index"**. Phase 1C adds controls for
     changing the index.
2. **Confirm-and-save book chooser with pre-save preview (no wizard)**
   - Add lightweight Python candidate scanning (2–3 levels deep for folder
     layouts; full frontmatter-header scan for `longform:` drafts, skipping
     `.obsidian/`, `.git/`, and `node_modules/`). Rank Longform drafts,
     chapter-folder trees, `Part / Chapter / Scene` trees, and flat
     chapter-per-file folders above general vault folders (`Daily Notes/`,
     `Zettelkasten/`, `Projects/`, `Reading/`, `Templates/`).
   - **Speed check:** measure the first scan on `04-big-everything-vault`
     (1,064+ notes) and verify it stays fast (target < 200 ms).
   - Upgrade
     [77-manuscript-setup.js](../proseview/templates/assets/js/77-manuscript-setup.js)
     to preview the proposed setup for ambiguous vaults before confirmation.
     - Proposed book path
     - Resolved **scene and chapter counts**
     - **Excluded folders** (e.g., `Characters/`)
     - Toggleable layout choices (`parts: true`, `chapter_per_file: true`,
       `exclude_dirs`, `characters_path`)
     - Manual folder choice fallback when ranking misses
   - **Restore the confirmed setup on launch.** Store the chosen manuscript
     folder or Longform draft and layout options in Proseview's local book
     settings, keyed by the resolved vault path. Use an explicit layout or
     draft in `.proseview.yaml` first, then a valid local choice, and then
     discovery. Reopen the chooser when the writer selects **Change** or the
     saved folder or draft no longer works.
   - **Offer Save to `.proseview.yaml` as a separate action.** Confirming the
     chooser writes to Proseview's settings. Use the optional save action to
     share the setup with the vault.
3. **Zero-signing vault startup ("Your Obsidian vaults" + "Open folder…")**
   - Keep the read-only Obsidian vault list (silently skipped if missing):
     - macOS: `~/Library/Application Support/obsidian/obsidian.json`
     - Windows: `%APPDATA%\obsidian\obsidian.json`
     - Linux: `~/.config/obsidian/obsidian.json`
   - Show **"Your Obsidian vaults"** alongside an **"Open folder…"** button
     wired to the existing `choose_folder()` helper in
     [books.py](../proseview/books.py) (`osascript` / PowerShell / `zenity` /
     `kdialog`). (`proseview open` already works on the CLI, but only opens a
     folder dialog without the Obsidian vault list.)
   - When `proseview` is run with no folder (and no remembered book, or from
     the book switcher), show this picker screen in the browser.
   - Continue using the existing one-line `uv` installers
     ([site/install.sh](../site/install.sh),
     [site/install.ps1](../site/install.ps1)) and existing local Desktop
     launcher. The generated `Proseview.command` passed the
     [clean-Mac launcher check](#batched-release-verification-on-macos).

### Phase 1C — Native scene reordering and Longform index edits

Complete this milestone before the first release, after reading, prose
editing, and external reload work end to end.

- **Preserve unrelated bytes (no YAML round-trip):**
  - Never re-serialize the index's YAML (default `ruamel.yaml` round-tripping
    reindented the entire scene list in memory even with quote preservation
    enabled). Patch the index as text, preserving all unrelated bytes.
- **Supported editable shapes:**
  - While Phase 1B *reads* any valid YAML array (`scenes: []`, inline flow
    lists, block lists), Phase 1C **writes only** to standard block lists
    (plus empty `scenes: []` / `ignoredFiles: []`) that the patcher can edit
    and re-parse reliably. Drafts with nonempty inline flow lists open for
    reading and prose editing, with a message that scene management requires
    a block list.
- **Chapter-safe edits and spine verification:**
  - **Reorder:** use move controls in Outline to move a scene within or
    between chapters. Move its nested scenes with it, persist the new order
    in the existing Longform index, and refresh the shared spine. Scene files
    stay at their current paths.
  - **New scene:** create the Markdown file, then add it at the destination
    chapter's nesting level, after the target scene or at the end of that
    chapter. Keep the chapter opener and its nested block together. If the
    index changes before the entry can be saved, show the new file under
    **"Not in index"** with **Add to index**.
  - **Rename:** replace the name on its matching line, keeping indentation and
    quoting (quote the name when YAML needs it: `:`, `#`, leading `-`, etc.).
  - **Delete:** remove the entry and move its file to `.proseview/trash`. If
    the scene has nested children, ask the writer to move them in Outline
    before deleting it. When deleting the first nested child in Longform's
    `- - Name` form, promote the next sibling's leading `  - ` to `- - ` so
    the YAML stays valid.
    If deleting a scene would remove the **last indented scene** in the entire
    draft and silently trigger the flat-list rule (collapsing remaining
    chapters into one), refuse or warn explicitly before changing the index.
  - **Unlisted files ("Not in index"):** add **Add to index** and **Ignore**
    actions using the same patcher (adding the first ignored entry converts
    `ignoredFiles: []` into a block item without reformatting the rest of the
    file).
  - **Verify the resulting spine before saving.** Re-parse the patch in
    memory and check the intended scene order and chapter assignments,
    including chapter membership for scenes outside the edit.
- **Require quitting Obsidian before renaming or deleting a Longform
  scene.** On macOS, check whether the Obsidian app is running before every
  **Rename** or **Delete**. Skip the quit prompt when macOS confirms the app
  has stopped. Keep the normal inline delete confirmation.
  - If Obsidian is running or its state is unknown, show *"Quit Obsidian
    before continuing. You can keep managing scenes here in Proseview."*
    On **Continue**, check again. If Obsidian is still running, keep the
    prompt visible and leave both files untouched. Closing the vault window
    leaves the requirement to quit the app in place.
  - If Proseview cannot check the app's state, require the writer to confirm
    they quit Obsidian or cancel.
  - Reading, prose editing, reordering, creating a scene, adding to the
    index, and ignoring a file can proceed with Obsidian open.
- **Backup first.** Before Proseview's first edit to a Longform index in a
  vault, save a copy to `.proseview/backups/`.
- **Check freshness and replace the index atomically.** Before writing any
  edit, re-read the index. If it changed since it was loaded, reload it and
  ask the writer to retry. This also applies to changes synced from another
  device after the writer quits Obsidian.
- **Recover from a partial rename or delete.** Save the index change before
  renaming or trashing the scene file. While Obsidian is quit, Longform
  cannot reload between those changes. If the index save fails, leave the
  scene file in place. If the file operation fails, restore the earlier
  index only if the on-disk bytes still match what Proseview wrote.
  Otherwise keep the external edit, reload, and tell the writer what failed.

### Phase 2 — Non-Git vault UX & large-vault hygiene

- **Non-Git vault audit:** click through `01-longform-vault` and
  `04-big-everything-vault` (no `.git/`) across Overview, Goals,
  History/backups, and Source Control to verify empty states clearly explain
  what works locally (automatic save backups, word counts, exports) without
  nagging about Git.
- **Large-vault isolation (`04-big-everything-vault`):** verify that once
  `Writing/Alice Novel/` is confirmed (with `exclude_dirs: [Characters]`),
  unrelated folders (`Daily Notes/`, `Zettelkasten/`, `Projects/`, `Reading/`,
  `Templates/`, `.canvas`, `.base`) never leak into Tasks, Analysis, word
  counts, character presence, or exports—while `[[wikilink]]` resolution and
  search remain fast.

## Deferred / out of scope

- **Signed downloadable desktop apps** (macOS `.dmg` / Windows installer),
  companion Obsidian plugin, and community launch plans: separate decision
  outside this proposal.

## Verification plan

### Batched release verification on macOS

The sweep used copies of all four test vaults on macOS 26.5.2. It reused
the live Longform, quit prompt, recovery, relaunch, and sharing checks
documented above. **114 existing tests passed**, covering exports, goals,
history, Source Control, search, and Timeline. Read-only checks also
covered valid, missing, and malformed vault registries, unsupported or
invalid Longform indexes, and Continue and Cancel with a simulated
unknown app state.

- **YAML compatibility verified.** Compared 39 demo scenes and 65 scenes
  from a real manuscript with the pre-change parser and scene loader.
  Scene membership, path order, chapter assignments, prose, word counts,
  and checked metadata matched. Separate checks confirmed quoted list
  commas, blank keys, string scalars, and `chapter: 0`.
- **Four-vault workflow and export checks passed.** Reading, Outline, and
  Sidebar agreed on scene order in all four vaults. Reading and Outline
  agreed on chapter boundaries. Editing, saving, reopening a scene, and
  History worked in each vault. Timeline, Analysis, and Tasks rendered.
  EPUB, DOCX, and shareable PDF from every vault contained the expected
  scene sequence. The export model retained all 12 chapter groups for
  each format, and the EPUB chapter files also matched those groups.
- **Non-Git and large-vault checks passed.** Overview displayed word
  counts and the book goal on both non-Git copies, and scene History
  showed local backups. Git controls were absent. The large vault ranked
  `Writing/Alice Novel/` first in 56 ms and opened 39 scenes after excluding
  `Characters/`. Unrelated notes remained searchable and resolvable by
  wikilink, and stayed outside manuscript counts, Tasks, Analysis, and
  exports. The search check took 256 ms including browser latency.
- **Clean-Mac install and launcher verified.** The installer ran against
  a wheel built from the working tree in a fresh macOS 15.7.7 Tart VM.
  The guest started without uv or Proseview. The installer requested
  Python 3.11 or newer, and uv selected Python 3.15.3. It created the
  starter book and put `Proseview.command` on the Desktop. After stopping
  the installer's server, double-clicking the shortcut in Finder ran
  Proseview with `--open`. macOS asked to let Terminal access Documents.
  After **Allow**, the shortcut started a new server and Safari displayed
  the starter scene. The earlier isolated-state smoke check opened the
  remembered test vault.
- **Live divider refresh verified.** In Chrome on macOS 26.5.2, adding
  prose to a heading-only divider in a copy of `01-longform-vault` took
  Outline from 39 to 40 scenes. Removing the prose returned it to 39.
  Both changes reached the open page without a reload or an index edit.
  Cards counted 40 scenes, the sidebar and divider message updated, and
  the new scene opened. The unlisted note still showed **Not in index**.
  The browser regression test also verifies that Outline catches up
  when the writer returns from an open scene.

### Acceptance tests (non-Git vault)

Before shipping Phases 1A–1C together, run the shared checks on
`01-longform-vault` and `04-big-everything-vault`. Use `01-longform-vault` for
the Longform-specific checks.

1. **Scene sequence and chapter boundaries verified.** Reading, Outline,
   Sidebar, and EPUB, PDF, and DOCX agreed on scene order in the release
   sweep. Chapter grouping was checked in Reading, Outline, and the export
   model. See the [release sweep results](#batched-release-verification-on-macos).
2. **Unrelated vault note isolation verified.** The large vault's unrelated
   notes were searchable and excluded from manuscript counts and exports.
   See the [release sweep results](#batched-release-verification-on-macos).
3. **Live dual-app index reload verified.** Reordering in Longform while
   Obsidian was open refreshed Proseview's scene order. The divider check
   verifies that Outline counts a divider once it has prose, without
   a page reload or an index edit.
4. **Native scene management verified.** Earlier live checks covered
   reordering and creating a scene from Proseview with Obsidian and Longform
   2.2.2 open. Existing automated tests cover subtree movement and chapter
   boundaries.
   - **Move into a childless chapter verified live.** Proseview and Longform
     showed the moved scene directly beneath the chapter opener while
     Obsidian stayed open. See the [Mac move result](#macos-character-bios-and-chapter-moves).
   - **Chapter guard verified live.** Outline blocked a move that would
     change an untouched scene's chapter. The index, scene files, and
     displayed outline stayed unchanged. See the
     [Mac chapter guard result](#macos-shared-setup-and-chapter-guard).
5. **Rename and delete on macOS.**
   - **Verified live with Obsidian already quit.** Both operations skipped
     the quit prompt, and Delete still required its normal inline
     confirmation. See the [Mac test results](#macos-open-and-quit-check).
   - **Continue verified live for both operations.** Closing only the vault
     window kept the prompt open and both files untouched on **Continue**.
     Quitting Obsidian and clicking **Continue** again completed the action.
   - **Cancel verified live for both operations.** The prompt closed
     without changing the scene or index files.
   - **Stale open flag verified live.** Both operations skipped the quit
     prompt after Obsidian quit while the registry still showed `open: true`.
   - **Longform scene list verified live after reopening.** The Scenes tab
     showed the renamed scene in its original position and omitted the
     deleted scene, with all 38 remaining scenes in the expected order.
6. **Rename and delete failure recovery verified live.** Both operations
   restored the original index after a file-move failure when it had not
   changed. Both preserved a newer external index edit, reported the
   conflict, and refreshed Outline. See the
   [Mac recovery results](#macos-rename-and-delete-failure-recovery).
7. **Remembered setup.**
   - **Shared precedence verified live after relaunch.** Proseview opened
     the 39-scene draft from `.proseview.yaml` while the two-scene local
     choice remained saved. See the
     [Mac shared setup result](#macos-shared-setup-and-chapter-guard).
   - **Two-vault relaunch and optional Save verified live on macOS.** Both
     vaults reopened their own local layouts without creating a shared
     file. Explicit Save wrote each vault's setup, and each setup reopened
     correctly in a fresh profile. See the
     [Mac relaunch and sharing results](#macos-two-vault-relaunch-and-sharing).
8. **Character bios verified live on macOS.** Scene links opened all five
   matching bios from the test vault's `Characters/` folder. See the
   [Mac bio results](#macos-character-bios-and-chapter-moves).

### Unit, integration & live checks

- **Phase 1A tests:**
  - Shared spine consistency: identical `book_index`, `chapter_id`,
    `chapter_title`, and scene membership across `chapter_summaries()`,
    `sort_scenes()`, `generator.py`, `export.py`, `repo.py` sidebar, and UI
    views.
  - Legacy order preservation: existing books keep their default
    `sort_scenes("path")` reading and export order untouched.
  - `ruamel.yaml` `YAML(typ="base")` (YAML 1.2) behavior-level parity test on
    a copy of [fixtures/demo-book/](../fixtures/demo-book) **and** a copy of a
    real manuscript (with `chapter: 0`, flow lists, and notes), explicitly
    checking the two expected changes (quoted commas preserved in flow lists;
    blank keys returning `""` instead of `[]`).
  - Frontmatter consumer tests for list-valued fields and blank `""` values
    (e.g., `label: [a, b]` in `_extract_scene_label()`, `todos`, `characters`,
    `tags`).
  - Scalar preservation tests: `title: No` stays `"No"`, `chapter: 01` stays
    `"01"`, `date: 2026-01-01` stays `"2026-01-01"`, plus malformed YAML
    fallback.
  - `[[Target]]` / `[[Target|Alias]]` unwrapping in `pov`, `characters`, and
    `where`.
  - Natural sorting (`Chapter 1, 2, 10, 12`, `Scene 1, 2, 10`) on the new vault
    layouts.
  - Depth-2 limit preserved by default (`ch02/review/notes.md` excluded);
    opt-in `parts: true`, `chapter_per_file: true`, and `exclude_dirs`.
- **Phase 1B tests (Longform reading and reload, chooser, vault startup):**
  - Longform 2.2.2 discovery: non-`Index.md` draft filenames, vault-relative
    draft persistence, `format: single` message (*"Single-file Longform drafts
    aren't supported yet"*), and missing/malformed index surfaced before folder
    discovery.
  - Longform `scenes:` parsing: block lists, `scenes: []`, inline flow arrays,
    `sceneFolder`, `ignoredFiles`, indent-0 prose parent scene,
    empty/heading-only chapter divider note + UI copy, deeper nesting
    (`indent >= 2` treated as scenes in enclosing chapter), flat `scenes:`
    list, `chapter:` frontmatter override, and multi-draft sibling index files.
  - External index edits refresh the shared spine and unlisted files appear
    under **"Not in index"**. Adding or removing prose from a divider
    updates Outline without a page reload.
  - Candidate scanner ranking across all four vault shapes + **speed test** on
    `04-big-everything-vault` (1,064+ notes, target < 200 ms).
  - Chooser preview accuracy (proposed path, scene/chapter counts, excluded
    folders, and manual fallback). Verify local choices are keyed by vault,
    survive relaunch, yield to explicit shared configuration, and return
    to the chooser when invalid. Check that **Save to `.proseview.yaml`**
    is the separate action that writes the shared book setup.
  - Read-only `obsidian.json` vault list parsing (valid file, missing file,
    invalid JSON).
- **Phase 1C tests (native reordering and Longform index edits):**
  - Byte diffs on a real Longform 2.2.2 index for reorder, create, rename,
    delete, **Add to index**, and **Ignore**. Cover nested list promotion,
    adding the first entry to `ignoredFiles: []`, the limitation for nonempty
    inline flow lists, and names needing quotes.
  - Check chapter-safe insertion, subtree moves, and chapter boundaries
    after reordering, including when deleting the last indented scene would
    change the book's grouping. Verify that a scene with children can be
    deleted after moving the children in Outline.
  - Verify that rename and delete require Obsidian to quit. On macOS,
    confirm the prompt is skipped when the app has stopped and remains
    visible on **Continue** while it is running. Cover an unavailable app
    check, manual confirmation, and cancel. Verify that other scene actions
    skip the quit prompt.
  - Verify stale-index handling, the initial backup, and atomic index writes.
    A failed create index update leaves a recoverable **"Not in index"** file.
    A failed index update for rename or delete leaves the scene file in
    place. A later file failure rolls back only when the index still matches
    the bytes Proseview wrote.
- **Live checks across `~/github/proseview-test-vaults/`:**
  - `01-longform-vault`: opens in **0 clicks** with **39 scenes / 12 chapters**
    in exact Longform order, `Index.md` and `ignoredFiles` excluded, quiet
    *"Using Longform project · Change"* note, no
    `.proseview.yaml` written. Live checks covered **"Not in index"**, reload
    after Longform index edits, and scene reordering and creation with
    Obsidian open. Adding and removing prose changed the divider's
    scene membership in the open Outline.
    See the [Mac rename and delete checks](#macos-open-and-quit-check),
    [failure recovery](#macos-rename-and-delete-failure-recovery), and
    [character bios and chapter movement](#macos-character-bios-and-chapter-moves).
  - `02-flat-chapters-vault`: chooser previews path, counts, and
    `chapter_per_file: true`. Shows **12 chapters** in `1..12` order with
    Git history/streaks. The local layout restored after relaunch, and
    the explicitly saved file restored it in a fresh profile. See the
    [Mac relaunch and sharing results](#macos-two-vault-relaunch-and-sharing).
  - `03-nested-parts-vault`: chooser previews `parts: true` and
    `characters_path: Characters/`; shows **39 scenes** across **3 parts /
    12 chapters** in `1..12` order with `[[Alice]]` Properties resolved.
    Its local layout and explicitly saved setup passed the same relaunch
    and fresh-profile checks.
  - `04-big-everything-vault`: chooser ranks `Writing/Alice Novel/` first,
    previews `exclude_dirs: [Characters]` and `characters_path`; shows
    **39 scenes / 12 chapters**, keeps unrelated notes searchable yet out of
    book views and exports, and stays fast.
  - Reading, Edit/Save, Outline, Timeline, Analysis, Tasks, and PDF/EPUB/DOCX
    export were checked on all four vaults. The clean-Mac install and
    Finder double-click passed. See the
    [release sweep results](#batched-release-verification-on-macos).
