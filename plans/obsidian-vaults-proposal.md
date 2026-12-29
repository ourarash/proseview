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
  reordering and other index edits that preserve unrelated bytes. Proseview
  shows the close-Obsidian warning before a rename or delete unless a verified
  macOS check confirms that the vault is closed.
- **No multi-step setup wizard.** One confirmation screen when a choice is
  needed.
- **One shared spine with chapter identity.** Scene membership, `book_index`,
  `chapter_id`, and `chapter_title` are resolved once in
  [scenes.py](../proseview/scenes.py) and consumed directly by Reading,
  Outline, Sidebar ([repo.py](../proseview/repo.py)), Analysis
  ([generator.py](../proseview/generator.py)), and Export
  ([export.py](../proseview/export.py)).

## Status

**Open proposal (`proposal`) — ready to implement Phase 1A.** Phases 1A
through 1C are implementation milestones for the first release. Phase 1B
builds Longform reading, prose editing, and live external reload. Phase 1C
completes scene management with **Reorder / New scene / Rename / Delete /
Add to index / Ignore**. The repeatable test-vault generator
([make_obsidian_test_vaults.py](../scripts/make_obsidian_test_vaults.py)) and
four *Alice's Adventures in Wonderland* test vaults are already built and
verified, including live verification against Obsidian's Longform 2.2.2
plugin. **Repo hygiene note:** commit `scripts/make_obsidian_test_vaults.py`
alongside this proposal so the test harness is versioned rather than
local-only.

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

### Baseline performance

Even on the 1,064-note vault (`04-big-everything-vault`),
`build_vault_index()` in [obsidian.py](../proseview/obsidian.py) completed in
**104.9 ms**, and `collect_scene_stats(..., lexical=False)` completed in
**~175–180 ms** on each readable book. Raw indexing speed is already strong.

## Where things stand today

### Existing zero-signing startup pieces

- **One-line `uv` installers already exist:** [site/install.sh](../site/install.sh)
  (macOS/Linux) and [site/install.ps1](../site/install.ps1) (Windows) install
  `uv` and Proseview from PyPI without requiring pre-installed Python or admin
  rights, and create a local Desktop launcher (`~/Desktop/Proseview.command` on
  macOS, `.desktop` on Linux). Files fetched via Terminal do not carry macOS's
  browser quarantine flag; the local macOS launcher should still be verified on
  a clean Mac.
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
     launcher; verify the locally generated `Proseview.command` launcher on a
     clean Mac.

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
- **Check whether the vault is closed before renaming or deleting.** On
  macOS, inspect the local `obsidian.json` entry for the resolved vault path
  before each **Rename** or **Delete**. The registry on the test Mac includes
  `open: true` for one vault and omits `open` for others. Verify what the
  field records when a vault opens, its window closes, and Obsidian quits
  before using it to skip the warning.
  - Skip the warning only when the verified macOS check confirms this vault
    is closed. Show it if the vault is open, the check is unavailable, or
    the result is uncertain. An absent field or unmatched vault entry is
    uncertain unless the Mac test establishes what it means.
  - Use the existing inline confirmation to show *"Close this vault in
    Obsidian before continuing. You can keep managing scenes here in
    Proseview."* Check again on **Continue**. If the vault still reports
    open, keep the warning visible. If the state is uncertain, let the
    writer confirm they closed the vault or cancel.
  - Reordering, creating a scene, adding to the index, and ignoring a file
    can proceed with Obsidian open.
- **Backup first.** Before Proseview's first edit to a Longform index in a
  vault, save a copy to `.proseview/backups/`.
- **Check freshness and replace the index atomically.** Before writing any
  edit, re-read the index. If it changed since it was loaded, reload it and
  ask the writer to retry. This also applies to changes synced from another
  device after the writer closes Obsidian.
- **Recover from a partial rename or delete.** Save the index change before
  renaming or trashing the scene file. Longform 2.2.2 can see a missing scene
  if it reloads between those steps, which is the reason for the close-vault
  prompt. If the index save fails, leave the scene file in place. If the
  file operation fails, restore the earlier index only if the on-disk bytes
  still match what Proseview wrote. Otherwise keep the external edit,
  reload, and tell the writer what failed.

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

### Acceptance tests (non-Git vault)

Before shipping Phases 1A–1C together, run the shared checks on
`01-longform-vault` and `04-big-everything-vault`. Use `01-longform-vault` for
the Longform-specific checks.

1. **Identical scene sequence and chapter boundaries** across Reading, Outline,
   Sidebar, and Export (EPUB, PDF, DOCX).
2. **Unrelated vault notes remain searchable** while excluded from manuscript
   counts and exports.
3. **Live dual-app reload:** keep Obsidian open on the same vault, reorder
   scenes in Longform's **Scenes** tab, and confirm Proseview reloads and
   reflects the new order cleanly.

4. **Native scene management:** with Obsidian and Longform 2.2.2 open, reorder
   scenes in Outline and create a scene in Proseview. Check that both apps
   show the expected order and membership. Test a move within a chapter and
   a move across chapters with nested scenes.
5. **Rename and delete on macOS:** record the registry state when opening
   the test vault, closing its window while another vault is open, and
   quitting Obsidian. Use only verified closed states to skip the warning.
   Check that an open or uncertain vault shows the warning and that
   **Continue** checks again. Cancel once and verify both files are
   untouched. After closing the vault, complete the operation and reopen
   it to check the result in Longform.
6. **Partial failure and external edits:** deliberately pause between the
   index save and the rename or trash operation. Simulate failure both with
   and without a newer external index edit. Verify the recovery preserves
   external changes and reports what happened.
7. **Remembered setup:** confirm different choices in two vaults, quit
   Proseview, and reopen each vault. Verify that each opens its own confirmed
   folder or draft without creating `.proseview.yaml`. Use **Save to
   `.proseview.yaml`** to verify the setup can be shared separately.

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
  - External edits refresh the shared spine and unlisted files appear under
    **"Not in index"**.
  - Candidate scanner ranking across all four vault shapes + **speed test** on
    `04-big-everything-vault` (1,064+ notes, target < 200 ms).
  - Chooser preview accuracy (proposed path, scene/chapter counts, excluded
    folders, and manual fallback). Verify local choices are keyed by vault,
    survive relaunch, apply after explicit vault configuration, and return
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
  - Verify the rename and delete warning for open and uncertain vaults and
    the skip for a verified closed vault on macOS. Cover a missing or
    unreadable registry and an unmatched vault. Test cancel and the recheck
    on **Continue**, and confirm other scene actions skip the warning.
  - Verify stale-index handling, the initial backup, and atomic index writes.
    A failed create index update leaves a recoverable **"Not in index"** file.
    A failed index update for rename or delete leaves the scene file in
    place. A later file failure rolls back only when the index still matches
    the bytes Proseview wrote.
- **Live checks across `~/github/proseview-test-vaults/`:**
  - `01-longform-vault`: opens in **0 clicks** with **39 scenes / 12 chapters**
    in exact Longform order, `Index.md` and `ignoredFiles` excluded, quiet
    *"Using Longform project · Change"* note, no
    `.proseview.yaml` written. Verify **"Not in index"**, the divider note
    prose toggle, and live reload after edits in Longform 2.2.2. Reorder and
    create scenes in Proseview with Obsidian open, then check rename and
    delete through the close-vault warning and the partial failure cases.
  - `02-flat-chapters-vault`: chooser previews path, counts, and
    `chapter_per_file: true`. Shows **12 chapters** in `1..12` order with
    Git history/streaks. Relaunch without saving `.proseview.yaml` and
    verify the confirmed layout opens directly.
  - `03-nested-parts-vault`: chooser previews `parts: true` and
    `characters_path: Characters/`; shows **39 scenes** across **3 parts /
    12 chapters** in `1..12` order with `[[Alice]]` Properties resolved.
  - `04-big-everything-vault`: chooser ranks `Writing/Alice Novel/` first,
    previews `exclude_dirs: [Characters]` and `characters_path`; shows
    **39 scenes / 12 chapters**, keeps unrelated notes searchable yet out of
    book views and exports, and stays fast.
  - Test the locally created macOS `Proseview.command` launcher on a clean Mac.
  - Run Reading, Edit/Save, Outline, Timeline, Analysis, Tasks, and
    PDF/EPUB/DOCX export on each vault.
