# Proseview Friction-Free Novel Writing & UX Audit

**Date:** 2026-12-27  
**Baseline:** `0.7.0` (`13e959e`)  
**Previous audit:** `plans/ui-ux-and-test-audit-2026-12-24.md`

---

## High-Level Goal

Make Proseview an effortless, intuitive, distraction-free writing studio where a novelist—including a brand-new user who does not know Git, YAML, HTML comments, readability formulas, or AI CLI internals—can draft, organize, revise, and publish an entire novel without friction, surprises, jargon, or risk of losing work.

Every flow should feel predictable and calm:
- **Never lose prose:** work is protected against crashes, accidental deletes, and stale saves.
- **Stay in flow:** writing, saving, organizing chapters/scenes, and checking references shouldn't force page reloads, mode kicks, or trips to Finder/terminal.
- **Speak plain English:** labels, tooltips, settings, and empty states use one consistent, writer-friendly vocabulary with clear next actions.
- **Fail honestly:** errors are visible, recoverable, and specific—never silent or misleading.

---

## Context: Already Fixed Since the Dec 24 Audit

Commit `f97dd50` (and subsequent `0.7.0` work) resolved several earlier P0/P1 findings:
- Native `confirm()` / `alert()` / `prompt()` dialogs removed (`tests/test_no_native_dialogs.py` guards against regressions).
- CSS `content: attr(data-tip)` tooltips removed in favor of the shared bubble tooltip engine.
- Find & replace now relabels empty replacement to **`Delete N matches`**, shows `#replaceDeleteWarning`, and guards with `pvConfirmInline`.
- Modal `#sidebarDeleteDialog` removed; sidebar deletion uses inline `pvConfirmInline`.
- `#sceneHistoryClearBtn` now uses `settings-danger-btn` and inline confirmation.
- File watcher (`proseview/watch.py`) ignores `.proseview`, `.git`, and caches.
- `#sceneMoreMenu` gets `max-height` + `overflow-y: auto`.
- Export suppresses duplicate `"Chapter One"` when a chapter heading already starts with a number (`proseview/book.py`).
- Exported chat download typo (`prosview-*.json`) fixed in `proseview/templates/assets/js/68-discuss.js`.
- Group `Delete profile` now uses `pvConfirmInline`.
- `dancex12` word-repeat formatting fixed to `dance ×12` in `proseview/lexical.py`.

---

## Priority Legend

- **P0 — Critical:** Data-loss risk, security/injection bug, broken core interaction, silent state drift, or visible broken UI styling. Fix first.
- **P1 — High:** Major novel-writing friction, missing everyday workflows, confusing first-time journey, jargon/inconsistent copy, or partial audit regressions.
- **P2 — Polish & Depth:** Long-form structural features, discoverability improvements, visual consistency, cleanup, and test/regression guards.

---

## P0 — Critical Bugs, Data Safety & Broken UI

### P0-1. No autosave or crash-recovery drafts *(Missing)*
- **Where:** `proseview/templates/assets/js/40-prose-editor.js`, `proseview/templates/assets/js/69-file-edit.js`
- **Problem:** Unsaved edits live only in ProseMirror memory (`_pmView`). Protection is limited to a `beforeunload` warning. A browser crash, force-quit, power loss, or accidental tab kill wipes unsaved prose.
- **Fix:** Persist dirty scene/note drafts locally (debounced) with a one-click restore banner on reopen, and optionally offer background autosave to disk.
- **Acceptance:** Reloading or reopening a scene after an ungraceful close offers to restore the unsaved draft without overwriting newer disk content silently.

### P0-2. History pane: unescaped `onclick` injection + stale-fetch race condition *(Bug)*
- **Where:** `proseview/templates/assets/js/66-history.js:35-82`, `:70`, `:249-256`
- **Problems:**
  1. Line 70 builds `<div class="history-item" onclick="openDiffModal('${scenePath}', '${item.file_ts}')">`. Any path containing `'` (e.g., `ch01/alice's-dream.md`) causes a JS syntax error on click, and crafted filenames break out of the HTML attribute (DOM XSS).
  2. `loadSceneHistory()` checks `if (scenePath !== sceneHistoryTarget() && sceneHistoryTarget()) return;` only *before* `fetch()`, never inside `.then()`. A slow fetch for scene A arriving after switching to scene B (or `.proseview.yaml`, where `sceneHistoryTarget()` is `null`) overwrites the History pane with A's history.
  3. `clearSceneHistory()` re-reads `sceneHistoryTarget()` inside the confirmation callback instead of capturing the file when armed.
- **Fix:** Bind click handlers via `addEventListener` and `dataset`, re-verify `scenePath === sceneHistoryTarget()` inside `.then()`, and lock the target path when the user first clicks **Clear file history**. Convert rows to keyboard-focusable `<button>` elements with a subtle cue that clicking compares changes before restoring.
- **Acceptance:** Filenames with quotes open diffs cleanly; fast navigation never flashes or shows another file's history; **Clear file history** always targets the file that was shown when armed.

### P0-3. `⌘⇧P` / `Ctrl+Shift+P` Quick Plan ignores edit mode, dialogs, and phone guards *(Bug)*
- **Where:** `proseview/templates/assets/js/71-plans-loader.js:106-114`
- **Problem:** The comment says *"Leaves a scene edit, a dialog or the phone alone,"* but neither the `keydown` handler nor `openQuickPlan()` checks `_pmEditMode`, an open `<dialog>` modal, or phone layout. Pressing `⌘⇧P` pops the Quick Plan overlay directly over an active edit or modal.
- **Fix:** Guard the shortcut against active scene/file edits, open `<dialog>` elements, and phone view, matching the stated behavior.
- **Acceptance:** `⌘⇧P` only opens Quick Plan outside blocking dialogs, active edits, and phone view.

### P0-4. Settings discard leaves stale edits, partial saves fail vaguely, and `Delete preset` has no confirmation *(Bug)*
- **Where:** `proseview/templates/assets/js/80-settings.js:152-174`, `:292-296`; `proseview/templates/assets/js/81-suggestion-settings.js:611-612`
- **Problems:**
  1. `_discardSettingsChanges()` disables **Save changes** without reverting edited inputs or resetting sub-tab dirty flags—so reopening Settings shows unsaved values with Save disabled.
  2. `saveSettings()` awaits `/api/settings` and five other sub-stores sequentially. If a later store fails, earlier ones already persisted, yet the button only flashes bare **`Error`** for 3 seconds with no failure reason or store attribution.
  3. **Delete preset** deletes immediately with zero confirmation (unlike **Delete profile**, which uses `pvConfirmInline`).
- **Fix:** Properly reload/reset form values and dirty flags on discard; surface explicit per-section save errors (never bare `"Error"`); and guard **Delete preset** with `pvConfirmInline`.
- **Acceptance:** Discarding truly reverts inputs; failed saves name what failed and why; deleting a preset requires inline two-step confirmation.

### P0-5. Inspiration settings swallow errors silently *(Bug)*
- **Where:** `proseview/templates/assets/js/78-reading-room-settings.js:212`, `:333`, `:385`, `:441`
- **Problem:** `setReadingRoomSourceEnabled`, `saveReadingRoomCuratorModel`, and `setReadingRoomSetting` use empty `.catch(function() {})` handlers and return silently on `!data.ok` without reverting controls or alerting the user. UI state drifts silently out of sync with persisted settings.
- **Fix:** Revert the control to its previous value on failure and show an error toast with the reason.
- **Acceptance:** Failed Inspiration settings updates visibly fail and leave the UI matching disk state.

### P0-6. Undefined CSS custom properties break visible UI & animations *(Bug)*
- **Where:**
  - `proseview/templates/assets/lazy/reading-room.css:1286-1308` — `.rr-past-pill.is-active` sets `color: #fff` on `background: var(--accent)`, which is **undefined** (white text on transparent background in light themes).
  - `proseview/templates/assets/app.css:15779-16010` & `proseview/server.py:553`, `:1301` — undefined tokens with **no fallback**: `--accent`, `--accent-rgb` (makes `@keyframes codex-highlight-fade` post-restore animation invisible), `--editor-bg`, `--text-primary`, `--text`, `--text-dim`, `--text-faint`, `--muted`, `--surface-bg`, `--surface-hover`, `--surface-base`, `--border-color`, `--border-active`, `--font-mono`, `--bg-card`, `--bg-hover`.
  - *(Note: `--bar`, `--dot`, `--hue`, `--n`, `--word-pct`, `--scene-hue`, and `--link-hue` are dynamically set by JS/Python; some vars like `--red` at `app.css:22392` have fallbacks.)*
- **Fix:** Replace undefined variable names with Proseview's canonical theme tokens across `app.css`, `lazy/reading-room.css`, and `server.py`, and add a lightweight test asserting CSS `var(--...)` references without fallbacks resolve to a defined token.
- **Acceptance:** Active Inspiration past-issue pills, diff views, inline inputs, and post-restore highlights render cleanly across all 6 themes.

### P0-7. 3-agent Group drafts break on reload *(Bug)*
- **Where:** `proseview/templates/assets/js/69-group-composer.js:133-135`
- **Problem:** `_groupLoadDraft()` still restores only `['critic1', 'critic2', 'both']` and `saved.participants.length === 2`, silently dropping `critic3` and 3-seat rosters on reload.
- **Fix:** Generalize target choices and participant validation to support 2–3 seats dynamically.
- **Acceptance:** Reloading a 3-agent Group draft preserves both the selected target (including the third editor) and all 3 participants.

---

## P1 — Major Novel-Writing Friction, First-Time Clarity & Remaining Audit Items

### Writing & organizing workflows

#### P1-1. `⌘S` kicks you out of edit mode *(Intentional today, high friction)*
- **Where:** `proseview/templates/assets/js/40-prose-editor.js:220-234`, `:1401`, `:1517`; `proseview/templates/assets/js/69-file-edit.js:464-475`
- **Problem:** Pressing `⌘S` exits edit mode even when nothing changed (`"No changes. Back to reading."`), breaking typing flow and cursor position for habitual savers.
- **Fix:** Save in place on `⌘S` with a quiet `Saved` status in `#sceneEditBar`, and use `Done` / `Esc` (or `⌘↵`) to return to reading.

#### P1-2. No drag-and-drop reordering or moving scenes between chapters *(Missing)*
- **Where:** `proseview/repo.py:322-352`, `proseview/templates/assets/js/80-sidebar-init.js`, `proseview/templates/assets/lazy/board.css`, `proseview/templates/assets/lazy/grid.js`
- **Problem:** `rename_repository_entry()` cannot change a file's parent folder. Reorganizing a book forces writers out to Finder/terminal to rename numeric prefixes manually.
- **Fix:** Add a safe move/reorder API (updating prefixes with backups/undo) and support drag-and-drop plus keyboard move actions in Files and Board/Cards.

#### P1-3. No in-app Trash restore *(Missing)*
- **Where:** `proseview/repo.py:388-423`, `proseview/templates/assets/js/75-file-management.js:359-374`
- **Problem:** Deleting moves items to hidden `.proseview/trash/<timestamp>-<uuid>/`, with no UI to browse, restore, or empty it.
- **Fix:** Add a lightweight Trash popover (from Files footer or Settings) listing deleted files with **Restore** and **Empty trash**.

#### P1-4. No reference split-pane while drafting *(Missing)*
- **Where:** `proseview/templates/assets/js/30-router-modal.js` (`openBio`)
- **Problem:** Opening a character bio replaces the active scene instead of showing beside it, breaking drafting flow.
- **Fix:** Allow opening a character bio, outline, note, or prior scene in the right utility dock alongside the editor.

#### P1-5. Search caps results at 30 / 2 per scene and skips body text outside `manuscript/` *(Clunky)*
- **Where:** `proseview/templates/assets/js/15-search.js:6`, `:9-10`, `:199-240`, `:467-469`
- **Problem:** Extra hits are hidden with no **Show all** expansion, and `story-bible/`, `outline/`, `plans/`, and `continuity/` are matched by filename only—never content.
- **Fix:** Add expandable/full results and full-text search across managed non-manuscript Markdown folders (with clear scope filtering).

#### P1-6. Sidebar creation feels code-oriented, hides front/back matter, and triggers hard reloads *(Clunky)*
- **Where:** `proseview/repo.py:316-317`, `proseview/config.py:34-36`, `proseview/export.py:335-336`, `proseview/templates/assets/js/75-file-management.js:468-485`, `:533`, `:613`
- **Problems:**
  - Creating inside `manuscript/` creates a 0-byte empty file and labels actions **New file / New folder** instead of **New scene / New chapter**.
  - Inline rename silently cancels typed text on `blur`.
  - `front-matter/` and `back-matter/` are compiled by Export but omitted from `DEFAULT_REPO_TAB_FOLDERS`.
  - Hard `location.reload()` wipes dock/scroll/editor state after:
    - Sidebar create/rename/delete (`75-file-management.js:533`)
    - Inserting TODO/NOTE (`60-selection.js:570`, `:638`)
    - Saving `.proseview.yaml` (`69-file-edit.js:520`)
    - Updating frontmatter (`70-dashboard.js:1754`)
    - Adding a planned scene from Cards (`lazy/card-tools.js:141`)
- **Fix:** Update sidebar/scene/dashboard state incrementally instead of reloading; offer starter **New scene** / **New chapter** actions inside `manuscript/`; include `front-matter` and `back-matter` in default folders; preserve or confirm inline rename on `blur`.

#### P1-7. Raw YAML frontmatter editing & missing drafting tools *(Clunky + Bug)*
- **Where:** `proseview/templates/assets/js/40-prose-editor.js:141-148`, `:1388-1399`; `proseview/templates/assets/js/60-selection.js:415`; `proseview/templates/assets/js/13-source-editor.js:22-24`
- **Problems:**
  - Frontmatter in edit mode is a raw YAML `<textarea>`; a typo blocks saving prose.
  - **Bug:** The Quote button tooltip advertises `Quote (⌘⇧9)` (`60-selection.js:415`), but `Mod-Shift-9` is not bound anywhere in `40-prose-editor.js`.
  - Missing everyday fiction tools: optional smart quotes / em-dash (`--`/`---`) / ellipsis input rules, a **Scene break (`***`)** button, Headings/Links in the format bar, and spellcheck enabled in the Markdown source editor (off only for YAML).
- **Fix:** Add structured inline scene-detail pickers (with a Raw YAML toggle), bind `Mod-Shift-9` (or fix the tooltip), and add optional smart typography + Scene break + spellcheck toggle.

#### P1-8. Focus mode only hides the scene toolbar *(Clunky)*
- **Where:** `proseview/templates/assets/js/30-router-modal.js:930-944`, `:1015`
- **Problem:** `toggleFocusMode()` leaves the sidebar, activity bar, and utility dock open, and plain `F` is disabled in edit mode with no `⌘⇧F` shortcut while typing.
- **Fix:** Provide a true distraction-free writing mode (or `⌘⇧F` in edit mode) that hides surrounding chrome and restores it on exit.

### First-time UX, tooltips, layouts & empty states

#### P1-9. Tooltip engine suppresses hover tooltips on dense toolbars *(Still open)*
- **Where:** `proseview/templates/assets/js/02-info-tooltips.js:170`, `:202`, `:228`
- **Problems:**
  - `if (!place && !byKeyboard) { hide(); return; }` silently hides hover tooltips whenever adjacent controls occupy all 4 sides—right where unfamiliar icon-only toolbars need labels most.
  - 700ms hover delay on non-activity-bar controls feels sluggish.
  - `adoptTitle` skips `span[title]`, `div[title]`, and `label[title]`, leaving tiny native tooltips mixed with styled bubbles.
- **Fix:** Always fall back to placing the tooltip above/below with viewport clamping, reduce hover delay slightly, and adopt all `title` elements consistently.

#### P1-10. Settings save model is unpredictable across tabs *(Still open)*
- **Where:** `proseview/templates/index.html.j2:960-1275`, `proseview/templates/assets/js/80-settings.js`, `proseview/templates/assets/js/81-suggestion-settings.js:235`, `:285`, `proseview/templates/assets/app.css:27675-27676`
- **Problems:**
  - `Appearance` auto-saves immediately while keeping a visible disabled **Save changes** button.
  - `Inspiration` auto-saves and *hides* the header **Save changes** button (hiding pending edits made on other tabs).
  - Other tabs batch into **Save changes**, while **Try it** silently saves all dirty Suggestion settings too.
  - `Inspiration` flips switch alignment (`switch` left, label right) opposite `General`, and `.settings-rr-model-input` (`200px`) clips its placeholder.
- **Fix:** Badge each tab/section clearly (`Saved automatically` vs `Saved to .proseview.yaml`), unify switch-label alignment, keep pending save state visible if another tab is dirty, and give model inputs responsive width.

#### P1-11. Narrow desktop (`641–700px`) clips `.tab-nav` with no fade hint *(Partial regression)*
- **Where:** `proseview/templates/assets/app.css:616`, `:18117-18125`, `:20743-20752`
- **Problem:** The scroll edge-fade mask sits inside `@media (max-width: 640px)`, while `#activityBar` hides at `700px`—leaving `641–700px` (including `680px`) without the overflow affordance.
- **Fix:** Align the fade mask breakpoint to `700px` (or container width where `.tab-nav` overflows).

#### P1-12. Empty states leave new users unsure what to do next *(Still open)*
- **Where:** `proseview/templates/assets/lazy/plans.js:496-498`, `:2022`; `proseview/templates/assets/lazy/setup-links.js:176-188`; `proseview/templates/assets/lazy/reading-room.js:2103`, `:2247`, `:2680-2682`
- **Problems:**
  - **Plans** says *"No plans yet"* beside `plans/book-plan.md` with no explanation of tracked plans and no **New plan** button inside the empty state.
  - **Links** places raw `<select>` controls on the page background with no preview card or time/quota expectation for whole-book scans.
  - **Inspiration** tells users to *"Unlock the privacy screen or click Refresh"* even when the privacy screen isn't on, and references `Settings › Inspiration` as plain text rather than a button/link.
- **Fix:** Add brief contextual guidance, one clear primary action button/link, and a visual preview card where appropriate.

#### P1-13. Bare `Loading…` text instead of skeletons *(Still open)*
- **Where:** `proseview/templates/index.html.j2:1255`, `:1259`, `:1263`, `:1267`, `:1271`; `66-history.js:117`; `67-review-setup.js:171`; `68-discuss.js:1691`, `:2184`, `:2680`, `:3142`, `:8723`, `:8930`, `:12927`; `69-quote-compare.js:153`; `69-group-composer.js:266`; `70-dashboard.js:2271-2272`, `:2514`; `lazy/export.js:107`; `lazy/reading-room.js:921`, `:2299`
- **Fix:** Reuse `.reentry-skeleton` / `.analysis-skeleton` with accessible `role="status"` + `.sr-only` labels.

#### P1-14. Word count drift between Reading view/Analysis and Edit bar *(Still open)*
- **Where:** `proseview/lexical.py:25`, `:302-303` vs `proseview/templates/assets/js/40-prose-editor.js:645-648`
- **Problem:** Python counts `word—word` as 2 words and ignores standalone `—`/`***`/`...`; ProseMirror splits on whitespace. Also `words` vs `w` units vary across views.
- **Fix:** Align JS live word counting with Python's `WORD_RE` rules and standardize units.

#### P1-15. Safety surprise, typo & stale confirm count in AI/Replace UI
- **Where:** `proseview/templates/index.html.j2:1526`; `proseview/templates/assets/js/69-group-composer.js:82`; `proseview/templates/assets/js/16-book-replace.js:154-160`, `:238-244`, `:326-339`
- **Problems:**
  - **`Off the record · Can edit files`** surprises writers who read "off the record" as read-only—clarify copy or make read-only distinct.
  - Typo: **`Prosview sends no model…`** → **`Proseview`**.
  - Changing `Find` while `Confirm delete N matches` is armed in Find & Replace does not disarm `applyBtn._pvConfirm`, risking deletion of an updated match count without re-confirming.

### Label, jargon & copy improvements

| Location | Current text | Clearer text |
| :--- | :--- | :--- |
| `index.html.j2:258` | `Configure repo_tab.folders in .proseview.yaml` | `Choose which folders appear here` (keep key name in docs/advanced tooltip) |
| `index.html.j2:604` | `Missing Goal or Conflict in frontmatter` | `Missing Goal or Conflict` (tooltip: `Scenes without a Goal or Conflict in their scene details`) |
| `index.html.j2:776` | `Write <!-- TODO: … --> in the scene; delete it there…` | `Click TODO in the editor toolbar (⌘⇧T) to add a reminder, or type <!-- TODO: … --> in Markdown.` |
| `index.html.j2:728` | `Most massaged scenes` | `Most revised scenes` |
| `index.html.j2:1053` | `Variety 0.66–0.72 · MTLD 60–85` | `Nearby words (MATTR) 66–72% · Across a scene (MTLD) 60–85 words` (match Analysis tab units) |
| `index.html.j2:1074` | `Only a hash of the password is kept` | `Stored securely on this computer, never in your book.` |
| `index.html.j2:1080`, `80-settings.js:582` | `Change it on your Mac` / `Start it again on your Mac` | Use detected OS (`this computer` or `hostPlatform`) |
| `index.html.j2:1254`, `:1383` | `invite both` / `two AI critics` | `invite all` / `2–3 AI editors debate this scene` |
| `40-prose-editor.js:1270-1282` | `Not updated yet` · `Draft an update` | `Scene details out of date` · `Update details (AI)` |
| `81-suggestion-settings.js:767` | `Include ±1 adjacent scene excerpts` | `Include the end of the previous scene and start of the next` |
| `81-suggestion-settings.js:780` | `Discuss threads` / `Built-in Discuss & Craft skill prompts` | `Chat conversations` / `Built-in Chat & Craft review prompts` |
| `81-suggestion-settings.js:635` | `…outcome, frontmatter_updated)` | Drop internal `frontmatter_updated` key |
| `83-scene-image-settings.js:178-203`, `:244` | `native image generation` / `requires image MCP server` / `width="…" on <img>` | `built-in image creation` / `needs an image add-on` / `Image width in the scene` |
| `68-discuss.js:3091-3241`, `70-group-runtime.js:85-86` | `3 invitations` | `3 turns` (standardize `turn` vs `invitation`, `editor` vs `participant`) |
| `67-review-setup.js:378-382` | `Mermaid flowchart` / `Lanes to review` | `Before vs. After diagram` / `Focus areas` |
| `lazy/plans.js:10` | `P0` / `P1` / `P2` badges | `High` / `Medium` / `Low` |
| `lazy/beatmap.js:2431-2454` | `Tension 25%` + `revision hash` | `Tension 25 / 100` (match rubric) + `flagged when the scene changes` |
| `lazy/reading-room.js:151-202` | `pre-filter score below (min 0.70 pts)` / `RSS blurb length` | Plain summary (`Ranked by relevance, excerpt, and image`) with details behind an expandable toggle |
| `13-frontmatter.js:294` | `Frontmatter` / `Frontmatter (YAML)` | `Scene details` (keep `YAML` only on raw editor) |

### Terminology drift to unify
- **Inspiration** vs `Reading Room` (keep `Inspiration` everywhere user-facing; consider aliasing `#/tab/inspiration`).
- **Chat** vs `Discuss`.
- **Agy** vs `Antigravity` / **Claude** vs `Claude Code` (introduce once in `Settings → General`, then stay consistent).
- **History / saved versions** vs `backups` / `snapshots`.
- **Status ladder:** `proseview/books.py:23` uses `status: drafting`, `proseview/scene_plan.py:113` uses `sketch`, `docs/manuscript.md:60` documents `draft / revision / done`, and Overview normalizes `drafted` → `draft`. Standardize on one canonical ladder.
- **Beat map** vs `Beat Map`; **Side panel** vs `Chat` vs `scene panel` (align dock toggle naming across views).

---

## P2 — Long-Form Depth, Discoverability, Cleanup & Guards

- **Parts / Acts hierarchy:** `proseview/scenes.py:474-476` drops paths deeper than 2 levels (`chapter/scene.md`), so `part-1/ch01/01-scene.md` disappears from word counts, Timeline, Analysis, and Export. Add optional `part:` frontmatter grouping or 3-level nesting.
- **Split scene at cursor / Merge with next scene:** No built-in command exists for splitting overgrown scenes or merging adjacent beats.
- **In-app book switcher & richer `proseview new`:** `proseview/books.py:46-63` remembers only one `last` book and scaffolds only `manuscript/ch01/01-first-scene.md`. Add a recent-books switcher and optional starter folders / `.proseview.yaml`.
- **Per-scene / per-chapter word goals & sprint timer presets:** `proseview/goals.py:57-59` divides the book goal evenly across chapters; the sprint timer (`40-prose-editor.js:751-797`) is hardcoded to `15m` with no duration picker or chime.
- **Book-wide Bookmarks list & scratchpad:** Bookmarks are scene-only (`11-bookmarks.js`); add a cross-scene list and a lightweight cut-snippets scratchpad backed by a plain `.md` file.
- **Surface hidden shortcuts & affordances:** Show subtle sort arrows on sortable table headers before first click; add an edit indicator to Overview's clickable goal (`of 80,000 words`); surface `/` jump-to-find in Overview Scenes and Inspiration shortcuts (`j/k`, `o`, `s`, `d`); add a `"Derived from folder name"` hint on Export Title when unset; standardize `Review Changes` modal defaults/titles (Split vs Inline) and replace custom inline confirms (`beatmap.js`, `plans.js`) with shared `pvConfirmInline`.
- **Code cleanup:** Remove dead `if (typeof sidebarShowToast === 'function') … else sidebarShowToast(…)` duplicate branches in `66-history.js`, `60-selection.js`, and `70-dashboard.js`; handle empty `.catch(function() {})` blocks in `69-file-edit.js`, `03-privacy.js`, `73-scene-image.js`, and `42-paragraph-source.js`.
- **Regression tests & guards:**
  - Add a test guarding against undefined CSS custom properties without fallbacks.
  - Add tests for `66-history.js` single-quote filenames, stale-fetch ordering, and locked clear target.
  - Add tests for `⌘⇧P` guards inside edit mode, dialogs, and phone view.
  - Add tests for `80-settings.js` discard reset and partial-save error reporting, plus `Delete preset` confirmation.
  - Add a test for 3-seat Group draft persistence across reload and `16-book-replace.js` disarm on `Find` edit.

---

## Suggested Execution Order

1. **Wave 1 (Safety & Correctness — P0):** `P0-2` (History quoting/race), `P0-3` (`⌘⇧P` guards), `P0-4` (Settings discard/errors/preset confirm), `P0-5` (Inspiration error handling), `P0-6` (undefined CSS vars), `P0-7` (3-seat Group reload), and `P0-1` (draft recovery / autosave).
2. **Wave 2 (Core Writing Flow — P1):** `P1-1` (`⌘S` in-place option/default), `P1-2` (move/reorder API + drag-and-drop), `P1-3` (Trash restore UI), `P1-4` (reference split-pane), `P1-5` (full-text search & show all), `P1-6` (sidebar creation/folders/no hard reload), `P1-7` (`⌘⇧9`, scene-detail pickers, smart typography), `P1-8` (Zen focus mode).
3. **Wave 3 (Clarity & Polish — P1/P2):** `P1-9` (tooltip fallback/delay), `P1-10` (Settings save consistency), `P1-11` (`641–700px` fade), `P1-12` (empty states), `P1-13` (skeletons), `P1-14` (word count parity), `P1-15` (copy/safety/typo), the label/terminology table, and Wave 4 (`P2` long-form depth + guards).

---

## Review Comments & Pushback (2026-12-27)

Checked against the code at `13e959e`; the running app was not exercised. Most bugs listed are real, but too much is rated P0, and several items ask to undo deliberate design.

### Deliberate behavior (drop or move to a later phase)
- **P1-1 `⌘S` leaves edit mode:** deliberate. `40-prose-editor.js:220` — "Edit is a mode you enter on purpose, so saving finishes it." Drop, or offer as an opt-in setting later.
- **P1-3 Trash restore UI:** deliberate. `repo.py:390` — trash keeps deletion recoverable *without* adding a restore workflow. Later phase.
- **P1-8 Focus mode:** deliberate. `30-router-modal.js:929` — focus mode "leaves the panel alone: the writer opens and closes that themselves."
- **P1-9 Tooltip suppression:** deliberate. `02-info-tooltips.js` — "with no clear side it does not show"; keyboard focus still shows it. Only the `span/div/label[title]` adoption point is fair (P2).
- **P2 Parts / Acts depth:** deliberate. `scenes.py` treats files deeper than `chapter/scene.md` as notes, matching the file browser. A feature request, not a bug.
- **Label table, `P0/P1/P2` → `High/Medium/Low`:** reject; P-tags are the project convention.
- **P1-5 Search cap:** the palette is a quick jump; book-wide Find & Replace already covers full-text search. "Show all" is P2 at most.

### Real but over-rated
- **P0-2 → P1 / P2:** "DOM XSS" from the author's own filenames in a local, single-user app is overstated. The `'`-in-filename click break is real (**P1**); the stale-fetch race is **P2**.
- **P0-3 → P2:** confirmed that the guard the comment promises is missing, but it only opens a popover; no prose is at risk.
- **P0-4 → P1:** confirmed — `_discardSettingsChanges()` only disables Save, so a discarded edit is persisted by the next Save. **Delete preset** happens in the unsaved form, so fixing discard covers most of its risk.
- **P0-5 → P1:** confirmed — empty `.catch(function() {})` at `78-reading-room-settings.js:212, 264, 333, 385, 441`.
- **P0-6 → P1:** confirmed — `--accent`, `--text-primary` (21 uses), `--surface-bg`, `--border-color`, `--font-mono`, etc. are never defined. Visible, but not data risk.
- **P0-7 → P1:** confirmed — `69-group-composer.js:135` still restores only 2 seats.
- **P1-2 drag-and-drop, P1-4 reference split-pane, P1-7 scene-detail pickers / smart typography:** new features, not friction fixes. Later phase.
- **P1-14 word-count drift → P2:** real (`WORD_RE` vs whitespace split) but low impact.

### Suggested order
1. **P0 — P0-1 draft recovery.** The only real data-loss risk. A debounced local draft per scene plus a restore banner is enough; no disk autosave.
2. **P1 — Settings discard actually reverts** (P0-4 part 1).
3. **P1, small fixes:** History quote fix, 3-seat Group draft reload, undefined CSS variables, Inspiration silent catches, unbound `⌘⇧9` Quote tooltip, the `Prosview` typo in `69-group-composer.js:82`.
4. **P1, later:** the 17 `location.reload()` calls that wipe dock, scroll, and editor state.

Not verified: the Find & Replace disarm claim in P1-15.
