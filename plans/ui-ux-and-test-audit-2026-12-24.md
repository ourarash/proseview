# Proseview Comprehensive Product, UI/UX & Test Coverage Audit

**Date:** 2026-12-24  
**Scope:** All primary views, dialogs, popovers, utility dock tabs, editing/reading flows, responsive layouts, themes, `AGENTS.md` compliance, first-time usability, tooltips/labels, and test coverage.  
**Environment:** Isolated copy of `fixtures/demo-book` served on `http://127.0.0.1:7899`, tested via Playwright (Chromium) across Graphite Dark (default for audit), Graphite Light, and Hopscotch themes, plus viewports `1440×900`, `1280×800`, `1024×768`, `680×900`, and `390×844`. Static checks covered `proseview/` and `tests/`. Baseline unit/HTTP suite run: `.venv/bin/python -m pytest -n 4 -q` (**2,526 passed, 4 skipped, 7 warnings in 97.48s**).

---

## Executive Summary

Proseview already has remarkably strong foundations: clean literary typography, a thoughtful activity bar, fast local prose analysis, gorgeous Print Layout preview, rich Scene Image presets, zero console/page/HTTP errors across all audited routes, and 2,526 passing unit/HTTP tests.

The biggest gaps standing between Proseview and best-in-class OSS authoring studio polish fall into four areas:

1. **Data-safety & correctness bugs (P0):**
   - Viewing a non-scene file (`alice.md`, `.proseview.yaml`) leaves the **previous scene's History** open in the utility dock — clicking `Clear File History...` deletes the wrong file's history.
   - **Find and replace** lets you click an enabled coral **`Replace 398 matches`** button when `Replace with` is empty, silently deleting every match across 39 files.
   - Unintended **dashboard regenerations / SSE reloads** fired shortly after startup and during read-only browsing (triggering `Execution context was destroyed` mid-interaction in Playwright).
2. **`AGENTS.md` guideline violations (P0–P1):**
   - **17 native `window.confirm()` / `confirm()` / `alert()` calls** remain in JS (two confirmed live during clicking), plus modal `#sidebarDeleteDialog` instead of inline two-step confirmation.
   - **Bare `Loading…` text** in Settings panels and multiple JS modules instead of Proseview's skeleton patterns.
   - **CSS `content: attr(data-tip)` tooltips** flatten newlines into literal ` - ` bullets and clip outside overflow containers (confirmed on Outline `Cards`, `Board`, and `Grid`).
3. **First-time clarity, copy & consistency (P1):**
   - **Settings** mixes auto-saving tabs, `Save changes`-button tabs, and row-level `Save` buttons unpredictably.
   - **Plans** says `"No plans yet"` right beside `plans/book-plan.md` in the file tree with no explanation.
   - **Links** empty screen looks unfinished compared to `Arcs`/`Beats`; **Group** opens scrolled/clipped with `Sto...` / `Voi...` truncated chips and `"3 invitations"` jargon.
   - **Naming drift:** `Inspiration` vs `Reading Room`, `Chat` vs `Discuss`, `Agy` vs `Antigravity`, `Draft` vs `drafted`, plus a visible typo (`prosview-*.json`) in exported conversation downloads.
4. **Responsive, layout & visual craft (P1–P2):**
   - Mobile `390px` leaves the utility dock covering the whole screen with `×` wrapped to a second row; narrow `680px` clips top navigation tabs without scroll/overflow affordance.
   - Export duplicates Roman numerals (`Chapter One · I. Down the Rabbit-Hole`) and clips Step 2 style descriptions.
   - Word variety scatter modal overlaps point labels, wraps `703` across two lines (`7\n03 words`), and prints `dancex12` instead of `dance ×12`.
   - `Clear File History...` references undefined `var(--red)` so it renders gray instead of danger-styled.

---

## Priority Legend

- **P0 — Critical:** Data loss/safety risk, wrong-target destructive action, broken core UI/navigation, unexpected reloads, or direct `AGENTS.md` blocker affecting everyday reliability. Fix first.
- **P1 — High:** Major UX friction, confusing first-time journey, severe clipping/overlap, inconsistent state/save model, or missing accessibility/tooltip behavior.
- **P2 — Polish & Coverage:** Visual craft alignment, micro-copy cleanup, tap targets, edge-case hardening, and test coverage gaps/tooling.

---

## P0 — Critical Bugs, Data Safety & Hard Guideline Blockers

### P0-1. Utility dock History tab stays bound to the last scene when viewing non-scene files (wrong-target delete risk)
- **Where:** `proseview/templates/assets/js/68-discuss.js:1076`, `proseview/templates/assets/js/66-history.js:221-239`
- **Repro:** Open `ch01/01-down-the-rabbit-hole.md`, open the History dock tab, then navigate to `story-bible/characters/alice.md` or `.proseview.yaml`.
- **What happens:** The right History pane continues showing `01-down-the-rabbit-hole.md`'s entry (`08:28:01 AM 8/19/2026`, `Manual Save`, `782 words`). Clicking `Clear File History...` calls `clearSceneHistory()`, which unconditionally targets `paths[curIdx]` — **clearing the previous scene's history, not the viewed file's**.
- **Fix:** Track the active file path (scene or non-scene) uniformly for History (and reset/hide or retarget Analysis/Beats when viewing non-scene files like `.yaml`). Refresh or clear `sceneHistoryPane` whenever navigation switches to a file preview, and show the target filename in the History header and clear confirmation.
- **Acceptance:** Switching from a scene to `alice.md` or `.proseview.yaml` immediately loads that file's history (or a clear empty/unsupported state) and `Clear history` can never target a previously viewed scene.

### P0-2. Find and replace allows one-click deletion of all matches when `Replace with` is empty
- **Where:** `proseview/templates/assets/js/16-book-replace.js:150-160`, `proseview/templates/index.html.j2` (`#bookReplaceDialog`)
- **Repro:** Open Find and replace, enter `Alice`, leave `Replace with` empty.
- **What happens:** The primary coral button reads **`Replace 398 matches`** and is **enabled** (and fires on `⌘↵` / `Ctrl+Enter`). A user can accidentally delete `"Alice"` 398 times across 39 files.
- **Fix:** When `replaceWith` is empty:
  - Change the button label to **`Delete 398 matches`** (or require explicit "Allow empty replacement / delete matches" confirmation step, e.g., two-step `Delete matches → Confirm delete`).
  - Show a clear inline warning banner right under the inputs: *"Replace with is empty — this will delete every ticked match."*
- **Acceptance:** Empty replacement cannot be mistaken for a normal rename; deleting requires unambiguous visual warning and inline confirmation.

### P0-3. Unexpected dashboard regeneration / SSE reload during idle startup and browsing
- **Where:** `proseview/server.py:5464` (file watcher / SSE live reload path)
- **Observation:** Server logs on a fresh copy of `fixtures/demo-book` showed `regenerated dashboard` firing repeatedly at `06:45:36` (0.83s), `06:45:40` (0.46s), and `06:46:49` (0.47s) with zero user edits. Twice during automated browsing/hovering, the browser execution context was destroyed mid-action by a navigation/reload.
- **Fix:** Audit what files/directories mutate on startup or read-only requests (e.g., `.proseview/` state, daily ledger snapshot, or mtime churn) and ensure Proseview's own internal state writes never invalidate the dashboard cache or broadcast SSE reloads.
- **Acceptance:** Starting Proseview and browsing every tab without editing files triggers zero extra regenerations or page reloads after initial boot.

### P0-4. Replace all remaining native `window.confirm()` / `confirm()` / `alert()` dialogs (`AGENTS.md` violation)
- **Where:**
  - `proseview/templates/assets/js/69-file-edit.js:430` (`window.confirm('Discard your changes to ...')`) — **confirmed live**
  - `proseview/templates/assets/js/66-history.js:223` (`confirm("Are you sure you want to clear all history...")`) — **confirmed live**; lines `107, 185, 201, 235` (`alert(...)`)
  - `proseview/templates/assets/js/80-settings.js:195` (`confirm("Are you sure you want to clear ALL backups...")`), line `203` (`alert(...)`)
  - `proseview/templates/assets/js/68-discuss.js:8601` (`window.confirm('Clear assistance results...')`)
  - `proseview/templates/assets/js/60-selection.js:563, 571, 631, 639` (`alert(...)`)
  - `proseview/templates/assets/js/40-prose-editor.js:1467, 1527` (`alert(...)`)
  - `proseview/templates/assets/js/30-router-modal.js:1106` (`alert(...)`)
  - `proseview/templates/assets/js/65-ai-proposals.js:403` (`alert(...)`)
  - `proseview/templates/assets/js/70-dashboard.js:1761, 1771, 2337` (`alert(...)`)
- **Fix:** Use Proseview's existing two-step inline confirmation / anchored popover (`Delete → Confirm delete`) for all destructive/discard actions (matching `discussArchiveConfirm` and scene edit discard patterns), and route all error fallbacks through `sidebarShowToast(..., true)` or inline status text instead of `alert()`.
- **Acceptance:** Zero calls to `confirm(`, `alert(`, or `prompt(` remain in `proseview/templates/assets/`.

### P0-5. CSS `content: attr(data-tip)` tooltips flatten newlines and clip inside cards
- **Where:** `proseview/templates/assets/app.css:13503` (`.scene-bookmark-tick[data-tip]::after`), `proseview/templates/assets/app.css:21845-21875` (`.fm-age`, `.fm-sync-btn`, `.pm-annotation-unstick`, `.scene-prev-tail-jump`, `.scene-view-btn`, `.scene-overview-card-words`, `.scene-overview-card-beat dt`, `.scene-edit-word-counts`, `#sceneEditTodoBtn`, `#sceneEditWordDelta`, `#sceneSprintBtn`), and `proseview/templates/assets/js/02-info-tooltips.js`.
- **Repro:** Open Outline → click `Cards`, `Board`, or `Grid`.
- **What happens:** Tooltips render raw inline ` - ` bullet text instead of formatted paragraphs/lists, and **clip off the left edge** of the Outline card (`"e card per scene, a row for each chapter. - ..."`). They also bypass viewport collision checks and `Escape` dismissal.
- **Fix:** Remove the CSS `::after` `attr(data-tip)` rules and route all `data-tip` elements through the single top-layer popover engine in `02-info-tooltips.js` (also adding `.has-tip` / matching `[data-tip]` globally, and ensuring adopted tooltips include `<input>`, `<label>`, `<span>`, `<div>` if they carry `title`). Ensure tooltips dismiss immediately on click rather than lingering over newly switched views (also observed on `Print layout` in `Book` view).
- **Acceptance:** Every tooltip supports formatted multi-line bullets, escapes overflow clipping via top-layer popover, never lingers after clicking its button, and dismisses cleanly on `Escape`.

### P0-6. `Clear File History...` button renders gray instead of danger color + undefined `--red` token
- **Where:** `proseview/templates/index.html.j2` (inside `#sceneHistoryPane`: `style="width: 100%; color: var(--red);"`)
- **What happens:** `--red` is undefined in Graphite Dark (and likely other themes), so a destructive action looks like a harmless muted outline button. Also uses ASCII `...` instead of `…` and Title Case instead of sentence case.
- **Fix:** Reuse the existing danger button class/token (matching `settings-danger-btn` / `var(--danger)`), convert to an inline two-step `Clear history → Confirm clear` control, and rename to `"Clear file history"`.
- **Acceptance:** Destructive button has consistent danger styling across all 6 themes and requires inline two-step confirmation.

### P0-7. Replace modal `#sidebarDeleteDialog` with inline/anchored confirmation (`AGENTS.md`)
- **Where:** `proseview/templates/index.html.j2` (`#sidebarDeleteDialog`), `proseview/templates/assets/js/75-file-management.js`
- **Guideline:** `AGENTS.md` explicitly prohibits modal dialogs for deleting files/scenes: *"Use a two-step control or anchored confirmation popover for actions such as deleting a scene or clearing a conversation… Do not use a modal or `window.confirm()`."*
- **Fix:** Replace `#sidebarDeleteDialog` with an anchored confirmation popover next to the file row/context menu stating it moves to `.proseview/trash`, with `Cancel` and `Move to trash` + `Escape` focus restoration.
- **Acceptance:** Deleting from the sidebar uses an anchored nonmodal popover without dimming/blocking the workspace.

---

## P1 — High Impact Bugs, Friction, First-Time Clarity & Responsive Issues

### P1-1. Mobile (`390px`) utility dock covers the entire screen with wrapped close button
- **Where:** `proseview/templates/assets/app.css`, `proseview/templates/assets/js/68-discuss.js`, `proseview/templates/assets/js/90-phone.js`
- **Repro:** Open a scene on desktop with the utility dock open, then switch to/load at `390×844`.
- **What happens:** The utility dock occupies 100% of the viewport, hiding the scene behind it, and the `×` close button wraps onto a second header row beneath `Analysis History Beats Codex Claude Agy Group`.
- **Fix:** Keep the dock header on one row (horizontally scrollable tab strip with a fixed `×` button pinned on the right), and avoid auto-opening the full-screen dock on mobile when opening a scene link unless explicitly tapped.

### P1-2. Narrow desktop (`680px`) clips top navigation tabs with no overflow affordance
- **Where:** `proseview/templates/index.html.j2` (`.top-banner`, `.tab-nav`), `proseview/templates/assets/app.css`
- **Repro:** Resize to `680×900` (where `#activityBar` hides and `.tab-nav` returns).
- **What happens:** `Search`, `Read`, `Export`, `Chat`, and `Settings` collapse to icon-only on the left (where `Files` and `Chat` icons look nearly identical), while **`Tasks` is clipped at the right edge** and `Plans` + `Inspiration` disappear off-screen with no scroll fade or overflow menu.
- **Fix:** Give `.tab-nav` a clean horizontal scroll container with edge fade or a `More ▾` overflow menu below 700px, and give `Files` vs `Chat` distinct tooltips and clearer icons (e.g., folder icon for Files, message/sparkle or right-dock icon for Chat).

### P1-3. Settings save model is inconsistent and confusing for first-time users
- **Where:** `proseview/templates/index.html.j2:960-1260`, `proseview/templates/assets/js/80-settings.js`, `proseview/templates/assets/js/81-suggestion-settings.js`, `proseview/templates/assets/js/78-reading-room-settings.js`
- **What happens:**
  - `General`: header `Save changes` button (disabled until edited), though `AI features` and `Cover when idle` save immediately.
  - `Appearance`: header `Save changes` stays visible & disabled even though **every** control on the tab saves immediately.
  - `Inspiration`: header `Save changes` disappears completely, replaced by separate inline `Save` buttons on `Curator` and `Literary agents`, while toggles save immediately.
  - `Suggestions` / `Group` / `Beat Map` / `Scene Image` / `Chat`: header `Save changes` returns, mixing `"On this computer"` auto/local settings and `".proseview.yaml"` book settings.
- **Fix:** Adopt one predictable model: clearly badge each section or row (`Saved automatically` vs `Saved to .proseview.yaml`), hide/suppress the header `Save changes` button cleanly on auto-save-only tabs (like `Appearance`), and show a brief inline `"Saved"` toast/indicator when an auto-save completes. Show specific failure messages when `saveSettings()` errors (currently `80-settings.js:169` only flashes `"Error"` for 3 seconds with no reason).

### P1-4. Replace all bare `"Loading…"` strings with skeleton states (`AGENTS.md`)
- **Where:**
  - `proseview/templates/index.html.j2:1234, 1238, 1242, 1246, 1250` (Settings: Suggestions, Group, Beat Map, Scene Image, Chat — **Group visibly caught stuck on `Loading…` in screenshot**)
  - `proseview/templates/assets/js/67-review-setup.js:171` (`'Loading…'`)
  - `proseview/templates/assets/js/66-history.js:89` (`Loading diff...`)
  - `proseview/templates/assets/js/69-quote-compare.js:127` (`Loading passage…`)
  - `proseview/templates/assets/js/69-group-composer.js:266` (`Loading models…`)
  - `proseview/templates/assets/js/68-discuss.js:12892` (`Loading models for ...`)
  - `proseview/templates/assets/js/70-dashboard.js:2244-2245` (`Loading preview…`) & `2479` (`Loading models for ...`)
  - `proseview/templates/assets/lazy/export.js:107` (`Loading chapters…`)
  - `proseview/templates/assets/lazy/reading-room.js:921` (`Loading article…`) & `2299` (`Loading threads…`)
- **Fix:** Reuse `.reentry-skeleton` / `.analysis-skeleton` with accessible `role="status"` + `.sr-only` text everywhere. Also investigate why `Settings → Group` was still showing `Loading…` 500ms after click when `Beat Map` loaded promptly.

### P1-5. `Plans` tab says `"No plans yet"` right next to `plans/book-plan.md` in Files
- **Where:** `proseview/templates/assets/lazy/plans.js`, `proseview/plans.py`, `fixtures/demo-book/plans/book-plan.md`
- **What happens:** A first-time user exploring the demo book sees `plans/book-plan.md` in the left sidebar, clicks **Plans**, and sees **`"No plans yet."`** alongside an unnecessary full Search / Priority / Sort filter toolbar.
- **Fix:**
  - Hide or dim the Search / Priority / Sort bar when there are zero plans.
  - Explain briefly what qualifies as a tracked Plan (numbered plan files with status/priority frontmatter), and either link/list other notes found in `plans/` (`"1 other note in plans/: book-plan.md — open"`) or include a starter demo plan in `fixtures/demo-book`.

### P1-6. `Group` tab opens scrolled/clipped with truncated chips and 2-vs-3 editor mismatch
- **Where:** `proseview/templates/assets/js/69-group-composer.js`, `proseview/templates/assets/js/70-group-runtime.js`, `proseview/templates/assets/js/81-suggestion-settings.js`
- **What we saw live:**
  1. Initial scroll position cuts off the top of the first workflow card (`Editorial critique`).
  2. Composer quick-mention buttons next to `+` truncate illegibly to **`Sto...`** and **`Voi...`**.
  3. Header reads `"Story Editor · Codex ↔ Voice Editor · Cla..."` (2 agents), `To:` reads **`Group (All 3: Codex, Claude, Agy)`**, and bottom chip reads **`Continuity Editor · Gemini Neon · high ▾`** (3 agents!).
  4. Cards show `"3 invitations"` — cryptic internal jargon; rename to `"3 turns"` or `"3 rounds"`.
  5. `Delete profile` in `Settings → Group` (`81-suggestion-settings.js:542`) deletes immediately with zero inline confirmation.
- **Fix:** Reset scroll to top on first open, show full readable role chips (or wrap gracefully / use clean icon+short-name chips with tooltip), synchronize header/dropdown/chip participant count, replace `"invitations"` with `"turns"`, and add inline two-step confirm on `Delete profile`.

### P1-7. `Links` tab empty state feels unfinished and lacks context
- **Where:** `proseview/templates/assets/lazy/setup-links.js`, `proseview/templates/assets/lazy/setup-links.css`
- **What we saw live:** Compared to `Arcs` and `Beats` (which look crisp and inviting), `Links` shows three cramped raw native `<select>` boxes (`Claude`, `Default model`, `Default effort (high)`) sitting directly on the page background with `"Find links"` marooned on the far right, and no example/card explaining what setup→payoff links look like or roughly how long/token-heavy a whole-book scan is.
- **Fix:** Wrap in a clean card matching `Beats` / `Arcs` with a brief visual preview of a setup→payoff link card, align the agent/model/effort controls neatly with the primary button, and give honest time/quota expectations for `"Whole book (39 scenes)"`.

### P1-8. `Scene Tools` menu clips at the bottom of a `900px` viewport
- **Where:** `proseview/templates/index.html.j2` (`#sceneMoreMenu`), `proseview/templates/assets/app.css`
- **What we saw live:** Clicking the wrench icon (`Scene tools`) opens a popover whose bottom item (`Settings...`) is cut cleanly in half by the bottom edge of a `1440×900` window with no scrollbar indicator. Also uses ASCII `...` instead of `…` (`Settings...`).
- **Fix:** Tighten vertical padding slightly or add `max-height: calc(100dvh - 72px); overflow-y: auto` with a subtle bottom fade, group `Preview paragraph wrapping…` cleanly so the `↵` icon doesn't wrap onto 2 lines, and fix `Settings...` → `Settings…`.

### P1-9. `Overview` `Progress` card displays a giant empty void without git history
- **Where:** `proseview/templates/assets/app.css`, `proseview/generator.py` (Progress card)
- **What we saw live:** On a non-git book (or day 1 of a new book), `Pick up where you left off` stretches ~640px tall while `Progress` only shows `26,477 of 30,000 words` and `8 days`, leaving ~450px of empty gray box underneath. Also, `30,000` has a dotted underline with no visible affordance/label indicating it's editable on click.
- **Fix:** Either align cards to `align-items: start` (or populate the lower area with useful local non-git stats: chapter count, status breakdown Draft/Revision/Done, TODOs/notes count, estimated reading time, average scene length, and a helpful prompt to start tracking daily rhythm), and add an edit pencil icon on hover/tooltip on the `30,000` goal.

### P1-10. `Word variety by scene` modal: overlapping labels, broken number wrap, and jammed word counts
- **Where:** `proseview/templates/assets/js/19-analysis.js`, `proseview/templates/assets/app.css`
- **What we saw live:**
  1. Point labels overlap (`"Sentence First, Verdict Afterwards"` directly collides with `"Voice of the Lobster"`, and `"A Mad Tea-Party"` hits the adjacent yellow dot).
  2. Selected scene metadata wraps the integer `703` across lines: **`7\n03 words`**.
  3. Repeated words print without spacing or multiplication symbol: **`dancex12, mockx11, turtlex11`** (also in the Analysis card: `repeats "dancex12"`).
  4. `HOW TO READ THIS` box at the bottom-right is clipped vertically with no scroll cue.
  5. Unit inconsistency: `75 words` in Analysis card vs `38 w` vs `38w` in the modal sidebar.
- **Fix:** Add simple label collision avoidance (or default to showing only top 3 non-overlapping outliers), add `white-space: nowrap` to word counts, format repeated counts as `dance ×12` (`\u00a0×12`), standardize unit display (`words` / `×`), and ensure the inspector scrolls cleanly without cutting off text.

### P1-11. `Export` dialog: duplicate Roman numerals, clipped style descriptions, and folder-name title
- **Where:** `proseview/templates/assets/lazy/export.js`, `proseview/export.py`, `proseview/epub.py`, `proseview/pdf.py`
- **What we saw live:**
  1. Step 1 lists **`Chapter One · I. Down the Rabbit-Hole`** (and Step 3 preview prints `CHAPTER ONE` above `I. Down the Rabbit-Hole` and dropdown `Chapter One: I. Down the Rabbit-Hole`).
  2. Step 2 clips the second lines of the **`Classic`**, **`Modern`**, and **`Romance`** book style descriptions against the footer.
  3. Step 3 defaults Title to `"Demo Book Copy"` (raw folder name); totally fine as a fallback when no title is set, but a small hint (`"Taken from folder name — edit for readers"`) prevents shipping a wrong title.
- **Fix:** Avoid duplicating leading chapter numbers/Roman numerals when the chapter heading already starts with one (or offer a toggle), increase Step 2 dialog height/scroll margin so all style cards fit comfortably without clipping, and add a subtle helper hint if Title is auto-derived from the directory name.

### P1-12. Tooltip engine suppresses hover tooltips in dense toolbars
- **Where:** `proseview/templates/assets/js/02-info-tooltips.js:158-167`
- **Issue:** For any `.has-tip` control (including all adopted `title` attributes on buttons), `_tipNearbyControls()` hides the tooltip completely on hover if adjacent buttons exist on all 4 sides (`if (!place && !byKeyboard) { hide(); return; }`). Dense icon-only toolbars (like the scene header, utility dock header, and sidebar header) are where first-time users need tooltips *most*!
- **Fix:** Always fall back to placing the tooltip below/above (with viewport clamping and a short pointer delay) instead of silently dropping it — never hide the only label an icon-only button has. Also unify naming across `aria-label`, `data-tip`, and `title` (`Inspiration` vs `Reading Room`, `Chat` vs `Discuss`, `Agy` vs `Antigravity`).

### P1-13. Exported chat filename typo (`prosview-*.json`)
- **Where:** `proseview/templates/assets/js/68-discuss.js:8585`
- **Issue:** `link.download = 'prosview-' + (slug || 'conversation') + '.json';` (missing `e` in `proseview`).
- **Fix:** Change to `'proseview-'`.

### P1-14. Hard `location.reload()` after adding a TODO or NOTE disrupts flow
- **Where:** `proseview/templates/assets/js/60-selection.js:556, 626`, `proseview/templates/assets/js/70-dashboard.js:1753` (`postAndReload`)
- **Issue:** Inserting a TODO/NOTE or updating frontmatter calls `location.reload()`, flashing the entire app and losing open dock state, scroll position, and analysis highlight toggles.
- **Fix:** Refresh only the affected scene/dashboard payload in place (or call existing `refreshContent()` + mark dashboard/analysis stale) instead of reloading the page.

### P1-15. Frontmatter `"Not updated yet"` / `"Draft an update"` lacks first-time clarity
- **Where:** `proseview/templates/assets/js/13-frontmatter.js` (scene header bar)
- **Observation:** In `15-scene-read-1440.png`, the top of every scene frontmatter card shows `• Not updated yet` + `Draft an update`. New users cannot tell whether that updates the prose, the frontmatter, or calls AI.
- **Fix:** Rename/clarify with a tooltip or explicit copy (`"Frontmatter not synced"` + `"Sync from prose (AI)"` or concise `data-tip` explaining it drafts YAML fields from the scene text for review without overwriting prose).

### P1-16. `Settings → Inspiration` clipped inputs & misaligned switch layout
- **Where:** `proseview/templates/index.html.j2:1185-1230`, `proseview/templates/assets/app.css`
- **What we saw live:**
  1. `Curator` model input clips placeholder: `"Optional model (e.g. claude-s"`.
  2. `Literary agents` input clips placeholder: `"e.g. agent.bsky."`.
  3. `Tab visibility` puts `"Show Inspiration"` to the **right** of the toggle switch, while `AI features` in General puts its label on the **left** and the switch on the **right**.
  4. `Forum sources` and `Essays & Criticism` squeeze into the right half leaving the left column blank; `FEED SOURCES` heading cuts off awkwardly below.
- **Fix:** Give inputs proper `min-width`/flex layout so placeholders fit, standardize switch-label placement across all Settings tabs, and stack long multi-checkbox source lists cleanly full-width.

---

## P2 — Polish, Micro-Interactions, Visual Consistency & Accessibility

### P2-1. Unify primary button and checkbox styles across dialogs
- **Where:** `Rewrap scenes` (`#bulkWrappingDialog`), `Export` (`#exportDialog`), `Find and replace` (`#bookReplaceDialog`)
- **What we saw live:** Three dialogs use **three different button/checkbox color languages** — `Rewrap scenes` uses white/gray primary button + white checkboxes; `Export` uses coral primary button + coral checkboxes; `Find and replace` uses coral primary button + native blue accent checkboxes.
- **Fix:** Standardize on one shared primary button style, one custom checkbox/switch style, and one shared dialog header/footer layout token set across all dialogs.

### P2-2. Unify `discussDiffModalOverlay` and `diffModalOverlay` behavior
- **Where:** `proseview/templates/index.html.j2:2650-2753`, `proseview/templates/assets/js/66-history.js`
- **Issue:** Two separate custom `<div class="modal-overlay">` diff modals diverge: Discuss defaults to **Split** and closes on backdrop click with a font-size slider + Hide formatting; History defaults to **Inline**, ignores backdrop clicks, and lacks font-size/formatting toggles. Both use custom drag overlays instead of native `<dialog>`.
- **Fix:** Share one diff modal component/options helper with consistent default mode, backdrop click dismissal, Escape handling, and keyboard focus trapping.

### P2-3. Consistent terminology & casing across UI
- **Examples found:**
  - `Inspiration` (tab/Settings label) vs `Reading Room` (comments, docs, CLI, README, JS labels)
  - `Chat` (tab/header) vs `Discuss` (`"Built-in Discuss & Craft skill prompts"` in `Settings → Chat`)
  - `Agy` (dock tab/Settings column) vs `Antigravity` (modals/README) — add tooltip `"Antigravity (Gemini) CLI"` on short `Agy` labels
  - `Draft` (Outline badge/filter) vs `drafted` (frontmatter/Timeline legend/Export filter)
  - `Settings → Beat Map` mixes Title Case (`Default Agent`, `Project Instructions`) with sentence case (`Beats per scene`, `Most setups & echoes`) — also add tooltips explaining what `Most setups & echoes`, `Most left open`, and `Most threads` control
  - `Settings → Chat` says `"Include ±1 adjacent scene excerpts"` — rewrite in plain English (`"Previous & next scenes"`)
  - `Settings → General` shows `30000` (no comma) vs `26,477` on Overview, and `"Variety 0.66–0.72 · MTLD 60–85"` vs Analysis's `"Nearby words"` / `"Across a scene"`
  - `Codex` quick-reply chip `good, apply it` (lowercase) sits next to `Deepen the subtext.` (sentence case)

### P2-4. `Analysis` visual & discoverability polish
- **Where:** `proseview/templates/index.html.j2` (`#tab-analysis`), `proseview/templates/assets/js/19-analysis.js`
- **Items:**
  - Make `"Settings → Word variety"` in *What stands out* a **clickable button/link** (matching `Settings → Inspiration` in the Inspiration header).
  - `Characters by chapter`: add subtle hint `"Click a name to show/hide"` so writers know they can untangle the 13-line spaghetti chart.
  - `Characters who share scenes`: format `"Alice + Queen"` with spaces around `+`, and use gentle intensity/grouped coloring rather than 8 identical flat purple bars.
  - `Every scene` table / `Overview` `Scenes` card: add tooltip explaining what counts as `"Sketches"`.

### P2-5. `Scene` & `Utility Dock` micro-polish
- **Items:**
  - `Utility dock → Analysis`: keep `MTLD 77.5 ⓘ` together (`white-space: nowrap`) so `77.5 ⓘ` doesn't orphan onto a second centered line; add slight spacing between the row count and `ⓘ` button.
  - `Utility dock → Analysis`: align `Dialogue Tags` (`0`, no `"none"`) and `First Person` (`0` + `"none"`).
  - `Utility dock → History`: add a subtle hover/helper cue (`"Click a snapshot to compare or restore"`) so first-time users realize rows are clickable.
  - `Utility dock → Beats`: change the icon on `Generate Beat Map` from a circular refresh arrow to a sparkle/layers icon when no beat map exists yet; add tooltips to `Top Strip` and `Pin`.
  - `Utility dock → Codex/Claude/Agy`: add a subtle vertical divider between the tab list (`… Agy Group`) and the action icon cluster (`✎ ⑂ ↺ ▤ ×`).
  - `Scene Edit` bar word count drift: Reading view & Analysis report **`761` words** for `ch01/01-down-the-rabbit-hole.md` while Edit bar reports **`759 / 26,477`** — align Python and ProseMirror word counting rules.
  - `Scene Appearance` popover & `Settings → Appearance`: put `84 chars` and `1.0x` readouts **inline** beside their labels/sliders instead of dangling alone below the track, and unify `<select>` styling between `Font`/`Theme` pills and `Engine`/`Voice` dropdowns.
  - `Scene` toolbar `Files` icon in `#activityBar`: currently uses a document icon; a folder or sidebar-panel icon better signals "Files browser".

### P2-6. `Outline`, `Tasks`, `Search`, `Find & Replace`, `Sidebar`, and `Book` polish
- **Items:**
  - `Sidebar` footer: `"Showing manuscript & 2 fol..."` truncates awkwardly next to `+ Show more`, and `"On disk: + skills"` feels technical/jargony. Shorten copy (e.g., `"3 folders shown"`) with a plain-English tooltip explaining how to add folders like `skills/`.
  - `Outline → Cards / Board / Grid`: add a subtle right-edge fade / horizontal scroll hint where chapter 4 is clipped; add tooltip/label to the tiny `x` button under `Alice` in Grid view (`"Hide row"` vs `"Delete"?`).
  - `Outline → Table`: standardize `"1 todo"` pill casing (`1 TODO` to match `Tasks` and `Overview`).
  - `Tasks`: offer `Make a plan` on `NOTE` / `CONTINUITY` / `ENDING` items too (not just `TODO`); replace `"Write <!-- TODO: … --> in the scene"` with guidance highlighting the Edit bar `TODO` button first; fix orphan wrap (`"line."`).
  - `Search palette`: tone down selected result filename coloring (keep filename neutral and highlight only the matched substring for higher contrast).
  - `Find and replace`: avoid mid-word snippet slicing without `…`, render/clean raw `*very*` asterisks cleanly, and align `All scenes` dropdown onto the same option row.
  - `Read the book → Print layout`: remove duplicate `Pages 2–3` readout (`Pages 2–3` select sits right next to `Pages 2–3 of 89`), clarify which scene `Edit` opens, and improve verso/recto running head fallback when `author` is blank.
  - `Timeline → Book map`: show `day X → Y` consistently (or hide consistently with hover tooltip) instead of only on wider 4-scene chapters (`IV`, `VI`, `VIII`).
  - `Settings → Scene Image`: crop/match the white margin baked into the `Minimalist Gouache` preview thumbnail; add bottom padding so the `Default agent` description isn't clipped before scrolling.
  - `Settings → Suggestions`: add plain-English tooltips/explanations next to raw MCP server keys (like `computer-use (off in its config)`).
  - `<title>` tag (`index.html.j2:7`): currently literally `'Manuscript Dashboard'` — include the book title + `"Proseview"` (e.g. `"Alice's Adventures — Proseview"`).
  - `Settings` close buttons (`×`) and dialog close buttons: add `data-tip="Close (Esc)"` across all dialogs, and enlarge narrow chevron tap targets (`sceneCopyPathOptionsBtn` 16px wide, `sceneImageOptionsBtn` 18px wide, `+ Show more` 19px tall, `+ skills` 16px tall).
  - Empty states: check `Around your book` on Overview — all 8 cards rendered as bare skeleton bars initially on full-page load; ensure hydration triggers promptly above/near fold without waiting on intersection delay.

---

## Test Coverage & Verification Gaps

### Baseline Status
- **Unit & HTTP suite (`pytest -n 4 -q`):** **2,526 passed, 4 skipped, 7 warnings** (97.48s).
  - Minor warnings: 5× `anyio` `CallSpec2` `PytestRemovedIn10Warning`, 2× `pty.forkpty()` deprecation in `tests/e2e/test_cli_interrupt_e2e.py`.
- **Coverage measurement gap:** Neither `coverage` nor `pytest-cov` is installed in `.venv` (`ModuleNotFoundError: No module named 'coverage'`), so exact line/branch coverage % cannot currently be tracked in CI or locally.
- **Unreferenced Python modules (0 direct mentions in `tests/`):**
  - `proseview/export_demo.py`
  - `proseview/kokoro_worker.py`
- **JS files with zero direct filename/module references in `tests/` (21 files):**
  - `js/19-card-split.js`, `js/20-theme-font-charts.js`, `js/32-copy-file-path.js`, `js/41-scene-wrapping.js`, `js/65-ai-proposals.js`, `js/67-chat-input-resize.js`, `js/67-chat-rich-input.js`, `js/68-sentence-rhythm.js`, `js/69-group-scroll.js`, `js/71-around-book.js`, `js/71-plans-loader.js`, `js/72-beatmap-loader.js`, `js/72-links-loader.js`, `js/73-arcs-loader.js`, `js/75-file-management.js`, `js/76-export-loader.js`, `js/77-manuscript-setup.js`, `js/78-reading-room-loader.js`, `js/78-reading-room-settings.js`, `js/86-new-tab-links.js`, `lazy/around-book.js`.
  *(Note: several are exercised indirectly by full-page E2E tests, e.g., loaders and theme helpers, while others like `65-ai-proposals.js`, `75-file-management.js`, `77-manuscript-setup.js`, and `78-reading-room-settings.js` deserve direct flow tests.)*

### Priority Test Tasks
- **P0-T1:** Add regression E2E test: open scene → History tab → open non-scene file (`story-bible/characters/alice.md` & `.proseview.yaml`) → assert History pane updates/clears and `Clear` never targets the prior scene.
- **P0-T2:** Add regression E2E test: open Find and replace with non-empty Find and empty `Replace with` → assert explicit delete label/warning and confirmation guard prevent accidental wipe.
- **P0-T3:** Add static/E2E guard test failing on any `window.confirm`, `window.alert`, `confirm(`, or `alert(` in `proseview/templates/assets/js/` and `lazy/`.
- **P0-T4:** Add E2E regression test asserting opening Proseview on a fresh copy of `demo-book` triggers zero unexpected SSE reloads during idle browsing across tabs.
- **P1-T1:** Add tooltip test extending `tests/e2e/test_info_tooltips_e2e.py` to cover `.scene-view-btn` (`Cards`/`Board`/`Grid`) and all scene toolbar icon buttons (ensuring no clipping, no raw ` - ` bullets, and no silent suppression in dense toolbars).
- **P1-T2:** Add mobile (`390×844`) & narrow (`680×900`) layout regression tests verifying header tab access, dock close button stays on one row, and no clipped popovers (`#sceneMoreMenu` fits/scrolls at `1440×900`).
- **P1-T3:** Add `pytest-cov` / `coverage` to `dev` dependencies and CI with a coverage summary report (tracking uncovered branches in `server.py`, `discuss.py`, `export_demo.py`, `kokoro_worker.py`).
- **P2-T1:** Add first-time user journey E2E tests covering: non-manuscript folder (`fixtures/demo-repo`) setup chooser → empty `Plans` explanation → Settings auto-save vs explicit Save feedback → `Export` duplicate Roman numeral handling → `Word variety` modal label/word-count formatting.
- **P2-T2:** Add guard test verifying `prosview-*.json` typo is gone and checking ASCII `...` vs `…` consistency in UI labels.

---

## Recommended Execution Order

1. **Wave 1 (Safety & Trust — P0):** `P0-1` (History wrong-target bug), `P0-2` (Find & replace empty wipe), `P0-3` (startup SSE reloads), `P0-4` (kill native `confirm`/`alert`), `P0-7` (inline sidebar delete), `P0-6` (`--red` danger button), `P0-5` (fix CSS `attr(data-tip)` tooltips) + regression tests `P0-T1`–`P0-T4`.
2. **Wave 2 (First-Time Clarity & Broken Layouts — P1):** `P1-1` (390px dock), `P1-2` (680px top tabs), `P1-3` (Settings save clarity), `P1-4` (bare `Loading…` → skeletons), `P1-5` (Plans empty state vs `book-plan.md`), `P1-6` (Group tab scroll/chips/mismatch), `P1-8` (Scene Tools clipping), `P1-10` (Word variety modal bugs), `P1-11` (Export numbering/clipping), `P1-12` (dense toolbar tooltips), `P1-13` (`prosview` typo), `P1-14` (replace hard reloads), `P1-15` (frontmatter button clarity), `P1-16` (Inspiration Settings layout), `P1-7` (Links empty state), `P1-9` (Overview Progress empty card).
3. **Wave 3 (Craft & Coverage — P2):** `P2-1`–`P2-6` visual/copy/terminology unification + `P1-T1`–`P2-T2` coverage expansion.
