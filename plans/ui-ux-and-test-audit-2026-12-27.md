# Proseview Second-Pass UI/UX & Test Coverage Audit

**Date:** 2026-12-27  
**Previous baseline:** [ui-ux-and-test-audit-2026-12-24.md](file:///Users/ari/github/proseview/plans/ui-ux-and-test-audit-2026-12-24.md)  
**Head commit:** `d1a1af3` (`Show a sample Group discussion in the online demo, and answer new ones there`)  
**Environment:** Isolated copy of `fixtures/demo-book` served on `http://127.0.0.1:7899`, tested via Playwright (Chromium) across Graphite Dark, `1440×900`, `680×900`, and `390×844`. Static checks run across `proseview/` and `tests/`. Unit/HTTP suite: `.venv/bin/python -m pytest -n 4 -q` (**2,562 passed, 4 skipped, 7 warnings in 81.11s** — +36 tests since Dec 24, 0 console/page/HTTP errors, 0 native dialogs).

---

## Summary Scorecard

All **7 P0 items** are now **Fixed** (with only hover tooltip suppression in dense button groups left as P1-12). What remains is primarily **P1 layout/consistency/first-time UX items** and **P2 polish + test coverage**.

| Severity | Fixed | Partially Fixed | Still Open | New Findings |
| :--- | :---: | :---: | :---: | :---: |
| **P0** | 7 / 7 | 0 | 0 | 0 |
| **P1** | 4 | 3 | 9 | 0 |
| **P2** | 1 | 2 | 3 groups (several sub-items fixed) | 3 |

---

## Verified Fixed Since 2026-12-24

- **P0-1 (History wrong-target delete bug):** Fixed. `sceneHistoryTarget()` follows the open file (`alice.md` shows `"No local backups found."`; `.proseview.yaml` shows `"Proseview keeps no history for this file."`), and `Clear file history` confirms with the target filename (`Confirm clear history of alice.md`). Covered by `tests/e2e/test_audit_safety_e2e.py`.
- **P0-2 (Find & replace empty deletion):** Fixed. Empty `Replace with` shows red warning (`"Replace with is empty, so every ticked match will be deleted."`), re-labels the button **`Delete 398 matches`** with `.is-deleting` danger styling, and requires a second confirmation click. Covered by `test_audit_safety_e2e.py`.
- **P0-3 (Idle startup / browsing SSE reloads):** Fixed. Server logs showed a single initial dashboard regeneration (`09:00:44`), analysis build (`09:00:48`), and revision history build (`09:00:54`), with zero unexpected reloads during browsing. Update banner flow covered by `test_an_update_to_proseview_asks_before_reloading_the_page`.
- **P0-4 (Native `confirm()` / `alert()` / `prompt()`):** Fixed. Static grep across `proseview/templates/assets/js/` and `lazy/` is **clean**, and Playwright observed **0 native dialogs**.
- **P0-5 (CSS `content: attr(data-tip)` tooltips):** Fixed. Zero `attr(data-tip)` rules remain in `proseview/templates/assets/`; Outline `Cards` / `Board` / `Grid` no longer flatten bullets or clip off cards. *(Hover suppression in dense groups remains open under P1-12 below.)*
- **P0-6 (`Clear File History...` undefined `var(--red)` & casing):** Fixed. Zero `var(--red)` references remain; button uses `settings-danger-btn` (`rgb(252, 165, 165)`), sentence case `"Clear file history"`, and inline two-step confirmation.
- **P0-7 (Modal `#sidebarDeleteDialog`):** Fixed. Removed from DOM (`sidebar_delete_dialog_exists: false`).
- **P1-8 (`Scene Tools` menu clipping & `Settings...`):** Fixed. `#sceneMoreMenu` fits cleanly within `900px` (`top: 49`, `bottom: 809`, `overflow-y: auto`, zero clipping) and uses Unicode `Settings…`.
- **P1-11 (partial — Export duplicate Roman numerals):** Fixed in both Step 1 (`I. Down the Rabbit-Hole`) and Step 3 preview (`I. Down the Rabbit-Hole`).
- **P1-13 (`prosview-*.json` download typo):** Fixed. No non-attribute `prosview-` strings remain.
- **P1-15 (`Draft an update` / `Not updated yet` clarity):** Improved with explicit descriptive tooltip in `40-prose-editor.js:1271,1286`.
- **P2 (partial):**
  - `<title>` now renders `Overview — Proseview` instead of `Manuscript Dashboard`.
  - Word variety modal now prints `dance ×12, mock ×11, turtle ×11` and `38 words` (previously `dancex12` and `38w`).
  - `Links` tab now renders a clean setup→payoff diagram with Bezier connectors.
  - `Plans` tab now has 3 starter demo plans (`PL-1001`–`PL-1003`) + quick-capture bar (`"Jot an idea and press Enter"`).
  - `Sketches` filter pill now has a clear tooltip (`"Only scenes with status: sketch"`).
  - `Group` cards now say `"3 turns"` instead of `"3 invitations"`.
  - `Settings → Group` `Delete profile` now uses `settings-danger-btn` + `pvConfirmInline`.
  - `Settings → Inspiration` Curator note now says `"Using claude, with no access to your files."`.
  - `P0-T1`–`P0-T4` regression tests added in `tests/e2e/test_audit_safety_e2e.py`.

---

## Remaining Tasks (Prioritized)

### P1 — High Impact (Still Open / Partially Fixed)

#### P1-1. Mobile (`390px`) utility dock covers the entire screen with wrapped close button
- **Status:** Still open (verified in `shots_pass2/22b-scene-390.png`: `dock_w: 390`, `close_wrapped: true`).
- **Fix:** Pin `×` to the right on the same row as a horizontally scrollable `.utility-tabs` strip, and avoid auto-opening the full-screen dock on mobile when navigating to a scene.

#### P1-2. Narrow desktop (`680px`) clips top navigation tabs without overflow cue
- **Status:** Partially fixed. `.tab-nav` now sets `overflow-x: auto` (so tabs are reachable by scrolling), but `Plans` and `Inspiration` still sit hidden off the right edge (`scroll_w: 558`, `client_w: 424`) with no fade gradient or overflow indicator.
- **Fix:** Add a right-edge fade / subtle scroll hint or `More ▾` overflow button below 700px.

#### P1-3. Settings `Save changes` button behavior still inconsistent across tabs
- **Status:** Still open (verified live):
  - `Appearance`: `Save changes` stays visible & disabled even though every control auto-saves.
  - `Inspiration`: `Save changes` is hidden, replaced by inline row `Save` buttons and auto-saving toggles.
  - `General`, `Suggestions`, `Group`, `Beat Map`, `Scene Image`, `Chat`: `Save changes` is visible & disabled.
- **Fix:** Hide `Save changes` on auto-save-only tabs (`Appearance`), label auto-saving vs `.proseview.yaml` sections clearly, and show inline `"Saved"` feedback / real error reasons on failure.

#### P1-4. Remaining bare `"Loading…"` strings (and `Settings → Group` still loads slowly / bare)
- **Status:** Still open. Confirmed in `shots_pass2/14-settings-group.png` (`has_bare_loading: true`) and statically at:
  - `proseview/templates/index.html.j2:1255, 1259, 1263, 1267, 1271` (Suggestions, Group, Beat Map, Scene Image, Chat)
  - `proseview/templates/assets/js/67-review-setup.js:171`
  - `proseview/templates/assets/js/66-history.js:117` (`Loading diff...`)
  - `proseview/templates/assets/js/69-quote-compare.js:153` (`Loading passage…`)
  - `proseview/templates/assets/js/69-group-composer.js:266` (`Loading models…`)
  - `proseview/templates/assets/js/68-discuss.js:8723, 12927`
  - `proseview/templates/assets/js/70-dashboard.js:2271, 2272, 2514`
  - `proseview/templates/assets/lazy/export.js:107` (`Loading chapters…`)
  - `proseview/templates/assets/lazy/reading-room.js:921, 2299`
- **Fix:** Replace with `.reentry-skeleton` / `.analysis-skeleton` + `sr-only` status text, and verify why `Settings → Group` still displays `"Loading…"` 650ms after opening.

#### P1-6. `Group` tab: initial scroll clip, truncated chips, 2-vs-3 editor mismatch, and leftover `"invitations"` text
- **Status:** Partially fixed (`3 turns` and inline `Delete profile` confirm landed). Still open in `shots_pass2/16-dock-group.png`:
  1. First workflow card (`Editorial critique`) opens partially scrolled off the top.
  2. Quick-mention chips next to `+` still truncate to **`Sto...`** and **`Voi...`**.
  3. Header lists 2 editors (`Story Editor · Codex ↔ Voice Editor · Cla...`), `To:` says **`Group (All 3: Codex, Claude, Agy)`**, and bottom chip shows `Continuity Editor · Gemini Neon · high ▾`.
  4. Leftover `"invitations"` wording in `68-discuss.js:3094, 3241` and `81-suggestion-settings.js:565`.

#### P1-9. `Overview` `Progress` card empty vertical void & unlabelled dotted goal
- **Status:** Still open (`shots_pass2/01-overview.png`). When no git history / daily rhythm exists, ~450px of empty card space sits under `8 days`, and `30,000` still has a dotted underline without an explicit edit cue.
- **Fix:** Align cards with `align-items: start` or fill the space with non-git local stats (chapters, statuses, TODOs, average scene length); add an edit hover cue on `30,000`.

#### P1-10. `Word variety by scene` modal: overlapping labels, `7\n03 words` wrap, clipped help box
- **Status:** Partially fixed (`dance ×12` and `38 words` landed). Still open in `shots_pass2/03c-lexical-modal.png`:
  1. Point labels overlap (`Sentence First, Verdict Afterwards` & `Voice of the Lobster`, `A Mad Tea-Party` & yellow dot).
  2. Selected scene header still wraps `703` across two lines (**`7\n03 words`** — needs `white-space: nowrap`).
  3. `HOW TO READ THIS` box at bottom-right is still clipped vertically.

#### P1-11 (remaining). `Export` Step 2 clips style descriptions & Step 3 folder-name title hint
- **Status:** Partially fixed (duplicate Roman numerals gone). Still open:
  - `shots_pass2/13-export-step2.png`: `Classic`, `Modern`, and `Romance` second description lines are still clipped by the footer.
  - `shots_pass2/13-export-step3.png`: Title falls back silently to directory name (`Demo Book Pass2`) without a subtle `"from folder name"` hint.

#### P1-12. Dense-toolbar hover tooltip suppression
- **Status:** Still open. `proseview/templates/assets/js/02-info-tooltips.js:172` still runs `if (!place && !byKeyboard) { hide(); return; }`. Confirmed live in Pass 2: hovering **`#sceneViewCardsBtn`** and **`#sceneViewGridBtn`** returned `null` (no tooltip shown!).
- **Fix:** Fall back to clamped below/above placement instead of suppressing tooltips completely when adjacent buttons are nearby.

#### P1-14. Hard `location.reload()` after adding TODO/NOTE or editing frontmatter
- **Status:** Still open in `60-selection.js:570, 638`, `70-dashboard.js:1754` (`postAndReload`), and `lazy/card-tools.js:141`.
- **Fix:** Replace with targeted `refreshContent()` / partial DOM update to preserve scroll position, open dock tabs, and highlight toggles.

#### P1-16. `Settings → Inspiration` clipped placeholders, flipped toggle label, squeezed checkbox lists
- **Status:** Still open (`shots_pass2/14-settings-readingroom.png`):
  - `Curator` input clips `"Optional model (e.g. claude-s"`.
  - `Literary agents` input clips `"e.g. agent.bsky."`.
  - `Show Inspiration` label sits right of the switch (unlike `General`'s label-left, switch-right).
  - `Forum sources` and `Essays & Criticism` remain cramped in the right column.

---

### P2 — Polish, New Micro-Bugs & Coverage

#### New Micro-Bugs Found in Pass 2
- **NEW-1 (`shots_pass2/20-file-preview-yaml.png`):** When viewing `.proseview.yaml` (where Proseview keeps no history and `#sceneHistoryClearBtn` is hidden), the History pane footer still displays dangling **`"Saved versions of "`** with an empty filename. Hide the footer row when `sceneHistoryTarget()` is `null`.
- **NEW-2 (`shots_pass2/19-file-preview-alice.png`):** `Clear file history` stays enabled even when `"No local backups found."` is displayed. Disable or hide it when there are zero snapshots.
- **NEW-3 (`proseview/templates/assets/js/16-book-replace.js` / `tests/e2e/test_audit_safety_e2e.py:81`):** After deleting matches via empty `Replace with`, `#replaceStatus` says `"Replaced 2 matches in 2 files"` instead of `"Deleted 2 matches in 2 files"`.

#### Remaining Prior P2 Items
- **P2-1 (Dialog button/checkbox styling):** `Rewrap scenes` (`shots_pass2/12-bulk-wrap.png`) still uses white primary button + white checkboxes; `Export` uses coral button + coral checkboxes; `Find and replace` uses red-outline/coral button + blue native checkboxes.
- **P2-2 (Two separate diff modals):** `#discussDiffModalOverlay` and `#diffModalOverlay` (`index.html.j2:2705, 2740`) remain separate custom overlays with differing defaults and features.
- **P2-3 (Remaining terminology drift):**
  - `proseview/templates/assets/js/81-suggestion-settings.js:768` still says `"Include ±1 adjacent scene excerpts in scene & Craft passes"`.
  - `proseview/templates/assets/js/81-suggestion-settings.js:799` still says `"Built-in Discuss & Craft skill prompts"` (tab is titled `Chat`).
  - `proseview/templates/assets/lazy/reading-room.css:1` (comments only; UI consistently uses `Inspiration`).
  - `Settings → Beat Map` casing/tooltips and `Settings → General` `30000` formatting / `"Variety"` vs `"Nearby words"`.
- **P2-5 (Utility dock & Appearance polish):**
  - `shots_pass2/16-dock-analysis.png`: `MTLD\n77.5 ⓘ` still wraps awkwardly inside `This scene`.
  - `shots_pass2/17-scene-appearance-menu.png`: `84 chars` and `1.0x` still dangle alone below their sliders, and `Font`/`Theme` pills still differ from `Engine`/`Voice` native `<select>`s.
  - `shots_pass2/21b-book-print.png`: Bottom bar still repeats `Pages 2–3` select right beside `Pages 2–3 of 89`, and verso/recto running heads both show folder fallback `DEMO BOOK PASS2`.
- **P2-6 (Minor visual polish):**
  - `Sidebar` footer still truncates `"Showing manuscript & 2 fol..."` beside `"+ Show more"` and `"On disk: + skills"`.
  - `shots_pass2/05-links.png`: `"Scene 3 · 1\nlink"` wraps `"link"` onto its own line.
  - `shots_pass2/07-plans.png`: `plans/book-plan.md` sits alongside `PL-1001`–`PL-1003` with no subtle note explaining why non-numbered notes in `plans/` aren't listed as plans.
  - `shots_pass2/11-find-replace.png`: mid-word snippet truncation without `…`, raw `*very*` asterisks, and `All scenes` dropdown wrapping onto row 2.
  - `Overview` `Around your book` (`around_book_hydrated`): 4 cards still showed skeleton bars (`Analysis`, `Links`, `Arcs`, `Plans`) after 1.2s scrolled down — confirm lazy loading triggers promptly near the fold.

---

## Test Coverage & Verification Gaps

- **Unit/HTTP suite (`.venv/bin/python -m pytest -n 4 -q`):** **2,562 passed, 4 skipped, 7 warnings** (81.11s). Same 7 minor warnings as Pass 1 (5× `anyio` `CallSpec2` `PytestRemovedIn10Warning`, 2× `pty.forkpty()` deprecation in `tests/e2e/test_cli_interrupt_e2e.py`).
- **Coverage tooling still missing:** Neither `coverage` nor `pytest-cov` is installed in `.venv`.
- **Python modules with 0 direct mentions in `tests/` (3):** `demo_chat` *(new since Dec 24)*, `export_demo`, `kokoro_worker`.
- **JS files with 0 direct mentions in `tests/` (21):** `js/19-card-split.js`, `js/20-theme-font-charts.js`, `js/32-copy-file-path.js`, `js/41-scene-wrapping.js`, `js/65-ai-proposals.js`, `js/67-chat-input-resize.js`, `js/67-chat-rich-input.js`, `js/68-sentence-rhythm.js`, `js/69-group-scroll.js`, `js/71-around-book.js`, `js/71-plans-loader.js`, `js/72-beatmap-loader.js`, `js/72-links-loader.js`, `js/73-arcs-loader.js`, `js/75-file-management.js`, `js/76-export-loader.js`, `js/77-manuscript-setup.js`, `js/78-reading-room-loader.js`, `js/78-reading-room-settings.js`, `js/86-new-tab-links.js`, `lazy/around-book.js`.
- **Recommended next tests:**
  1. Add unit/E2E coverage for `demo_chat.py` (new demo Group discussion module).
  2. Extend `tests/e2e/test_info_tooltips_e2e.py` to assert hovering `.scene-view-btn` (`Cards`, `Board`, `Grid`) actually displays `.info-tooltip` (currently suppressed!).
  3. Add static guard test forbidding `window.confirm` / `window.alert` / `confirm(` / `alert(` / `attr(data-tip)` / `var(--red)` so fixed P0s never regress.
  4. Add mobile `390×844` and narrow `680×900` layout assertions for dock close row alignment and tab-strip overflow affordance.
  5. Add `pytest-cov` to `dev` dependencies and CI for measured line/branch coverage.
