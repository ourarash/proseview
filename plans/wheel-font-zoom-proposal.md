---
title: Mouse Wheel Text Size Zoom
status: proposal
date: 2026-12-29
---

# Mouse Wheel Text Size Zoom

## Goal

Let writers adjust prose text size smoothly with `⌘ + scroll` on macOS and
`Ctrl + scroll` on Windows/Linux (inspired by VS Code's
`editor.mouseWheelZoom`), while staying calm, predictable, and safe against
accidental trackpad triggers.

- **Opt-in (off by default)** via a browser-local toggle in **Settings →
  Appearance** so writers enable it deliberately, matching VS Code's
  `editor.mouseWheelZoom: false`.
- **Presentation-only.** Reuses Proseview's existing `12–36px` reading and
  editing text size (`MODAL_FONT_SIZE_MIN` / `MODAL_FONT_SIZE_MAX` in
  `proseview/templates/assets/js/00-state.js`) and never modifies manuscript
  files.

## Status

Proposal only. Nothing is implemented yet.

## Decisions Locked In

1. **Include Read the book (Text mode)** alongside Scene and scalable File
   views. It already shares the `Text size` slider and saved preference, and
   continuous reading is one of the most natural places to adjust text size.
   Print layout stays excluded so its PDF page zoom is untouched.
2. **Exclude fixed-size surfaces in v1** (plain-text `<pre>`, File raw source
   textarea, and Scene raw source editor). Changing `#modalBody` or
   `#filePreviewBody` `fontSize` does not scale those surfaces, so leaving
   them alone prevents moving the slider and showing a new pixel size while
   visible text stays fixed.
3. **Add a compact size readout and Reset control in the `Aa` popover** (quiet
   `18px` readout with a `Reset` action shown/enabled only when the size is
   not `MODAL_FONT_SIZE_DEFAULT`). Easy to defer to a small follow-up if a
   minimal v1 PR is preferred.
4. **Opt-in (default off everywhere)**, matching VS Code
   (`editor.mouseWheelZoom: false`) so `Ctrl + scroll` browser zoom and
   touchpad pinch behavior never change by surprise on Windows or Linux.

## How It Compares to VS Code

Mirrors VS Code's **Mouse Wheel Zoom** (`editor.mouseWheelZoom`): off by
default, and when enabled, holding the platform modifier while scrolling
inside the document scales text size in place without zooming surrounding
chrome or sidebars.

Intentional differences for Proseview:

- **macOS uses `⌘ + scroll` only** (`event.metaKey && !event.ctrlKey`). This
  leaves two-finger trackpad pinch (`wheel` with `ctrlKey: true`) as native
  browser zoom and avoids conflicting with macOS Accessibility Zoom
  (`Ctrl + scroll`).
- **Windows / Linux uses `Ctrl + scroll`** (`event.ctrlKey && !event.metaKey`).
  Calling `event.preventDefault()` only on eligible scalable surfaces keeps
  normal browser full-page zoom working when hovering over the sidebar,
  header, or dock. (Note: Windows Precision Touchpad pinch also emits `wheel`
  with `ctrlKey: true`, so pinching over a scalable prose pane will resize
  text rather than zoom the page.)

## Where It Applies (and Where It Doesn't)

### Included

- **Scene view** (`#sceneModal .modal-content`): reading mode and ProseMirror
  edit mode, including the left/right margins around `#modalBody` so writers
  do not have to hover directly over a character.
- **File view** (`#filePreviewBody`), **only for surfaces whose text actually
  scales** with `#filePreviewBody`'s `fontSize`:
  - Markdown preview and ProseMirror edit (`.file-edit-host`).
  - YAML preview and edit (`.fm .fm-block` / `.fm .fm-editor`, which use
    `font-size: max(12px, 0.78em)` in
    `proseview/templates/assets/app.css:6591`).
- **Read the book / Book view — Text mode** (`#bookBody` when `#book-panel`
  does not have `.is-pages`). Book scrolls `window`, not `#bookBody`, so the
  wheel target (`#bookBody`) and the scroll container (`window`) are distinct
  elements.

### Explicitly Excluded

- **Fixed-size text surfaces** where changing `#modalBody` /
  `#filePreviewBody` `fontSize` does not scale visible text:
  - Plain-text file previews (`.repo-preview-body pre`, fixed `13px` at
    `proseview/templates/assets/app.css:5133`).
  - File raw source textarea (`.file-edit-source`, fixed `13.5px` at
    `proseview/templates/assets/app.css:16678`).
  - Scene raw source editor (`.source-editor`, fixed `13px` at
    `proseview/templates/assets/app.css:28765`).
- Events where `event.defaultPrevented` is already `true`.
- Nested zoomable components: Mermaid diagrams (`.md-mermaid-viewport` in
  `proseview/templates/assets/js/68-mermaid.js`) and PDF page viewers
  (`.pdf-pages` in `proseview/templates/assets/js/44-pdf-pages.js`, including
  Read the book's Print layout).
- Non-text file previews in `#filePreviewBody` (images `.repo-image`,
  binary/oversized notices `.repo-warn`, `.repo-note`).
- App chrome: left file sidebar, activity bar, right utility dock, story and
  list views (Overview, Outline, Timeline, Analysis, Links, Arcs, Plans,
  Tasks, Inspiration), toolbars (`.modal-header`), anchored popovers
  (`.scene-toolbar-popover`), and the Settings dialog.
- Touch/phone layout (`html.pv-phone`), or when `altKey` or `shiftKey` is
  also held.

## Reliability & Anti-Misfire Design

1. **Take over from the first eligible event.**
   Once an eligible vertical wheel gesture is accepted (setting enabled,
   platform modifier matches, pointer is on a scalable surface, not
   suppressed by the momentum guard), call `event.preventDefault()` on the
   **very first cancelable event**—including while accumulated pixel delta is
   still below threshold and when already clamped at `12px` or `36px`—so
   browser zoom or page scroll never leaks through mid-gesture.
2. **Line-mode notch reliability + pixel accumulator.**
   - For discrete line/page events (`deltaMode === 1` or `2`, e.g. Firefox or
     Windows notched mice where one notch is commonly 3 lines): step
     immediately by `±1px` on the first eligible notch. (Converting 3 lines at
     16px yields `48px`, which would repeatedly fall short of a `50px`
     threshold and expire on idle during slow turns.)
   - For pixel-mode events (`deltaMode === 0`, trackpads and high-res mice):
     accumulate `deltaY` against a ~45px threshold per `±1px` step, reset on
     direction reversal or after a >180ms idle gap, and cap single-event
     steps to `±2px` so smooth trackpads cannot slam text from `18px` to
     `36px`.
3. **macOS momentum-scroll guard (heuristic).**
   Track the timestamp of the latest unmodified `wheel` event
   (`lastUnmodifiedWheelAt`). If a modified `wheel` arrives during an active
   inertia tail (within ~300ms of an unmodified `wheel` event, or until wheel
   events stop for >250ms), ignore it so scrolling and immediately pressing
   `⌘S`, `⌘C`, `⌘F`, or `⌘Tab` never resizes text. Once a legitimate
   wheel-zoom gesture begins (modifier already held), allow continuous
   stepping until the user pauses or releases the modifier. Treat this as a
   heuristic and verify it on real macOS trackpad hardware, not only
   synthetic wheel events.
4. **Direction.**
   `deltaY < 0` (scroll up) increases font size; `deltaY > 0` (scroll down)
   decreases font size, matching VS Code and Proseview's existing wheel zoom
   in `68-mermaid.js` and `44-pdf-pages.js`.
5. **Paragraph-anchored scroll preservation.**
   Avoid percentage-of-scroll-height restoration, which drifts onto different
   passages as paragraphs rewrap. Instead, capture the first visible block
   and its viewport top offset before resizing, then restore that offset
   after reflow:
   - **Scene view:** reuse `_sceneReadingAnchor()` /
     `_restoreSceneReadingAnchor()` in
     `proseview/templates/assets/js/40-prose-editor.js:571-596` (including
     `_sceneScrollIsOursUntil` so the correction does not trigger toolbar
     auto-hide).
   - **Book view (Text mode):** reuse the block-anchor pattern from
     `_bookRedraw()` in `proseview/templates/assets/js/45-book.js:214-230`,
     restoring scroll on `window` rather than `#bookBody`.
   - **File view:** apply the same first-visible-block top-offset anchor
     inside `#filePreviewBody`.
6. **One live font size (no wheel-only debounce).**
   Call `updateFontSize(nextSize)` synchronously per committed `1px` step
   instead of maintaining a wheel-only `localStorage` debounce timer.
   `renderBook()` (`proseview/templates/assets/js/45-book.js:146-148`) and
   `_charsPerLine()` (`proseview/templates/assets/js/20-theme-font-charts.js:522-527`)
   both read `localStorage` directly, so deferring storage writes would show
   stale characters-per-line readouts, risk restoring the old size if Book
   opens mid-debounce, or let a queued timer overwrite a newer slider drag.
   Because committed steps are already rate-limited by the accumulator,
   synchronous writes are inexpensive and keep one single source of truth.
7. **Calm visual feedback.**
   Show a small, non-interactive transient size indicator (e.g., `20px`, or
   `12px (min)` / `36px (max)`) for ~1.1s. Style it with existing theme
   variables, respect `prefers-reduced-motion`, and update a polite live
   region (debounced) for screen-reader accessibility.

## Reading Appearance (`Aa`) Popover — Readout & Reset

Add a compact current-size readout (`18px`) next to `Text size` in all three
`Aa` popovers in `proseview/templates/index.html.j2` (`#sceneAppearanceMenu`,
`#fileAppearanceMenu`, and `#bookAppearanceMenu`), plus a quiet `Reset`
button shown/enabled only when the current size differs from
`MODAL_FONT_SIZE_DEFAULT` (`18px`).

Both the readout and the `Reset` button stay synchronized with wheel zoom
and slider changes through `updateFontSize()` and `syncModalFontSize()`.

## Settings UI & Persistence

- **Location:** **Settings → Appearance** (`#settingsPanelAppearance` in
  `proseview/templates/index.html.j2`), directly below **Color theme** and
  **Label colors**, alongside the other browser-local preferences.
- **Control:** Reuse the existing `.settings-row` and `.export-switch`
  (`role="switch"`) pattern with id `#settingWheelFontZoom`.
- **Label & copy:**
  - Label: `Mouse wheel text zoom`
  - Hint (platform-aware via JS, with a cross-platform static fallback):
    - macOS: `Hold ⌘ and scroll in Scene, Markdown/YAML files, and Read the book views to change text size. Saved in this browser, not in your book.`
    - Windows / Linux: `Hold Ctrl and scroll in Scene, Markdown/YAML files, and Read the book views to change text size. Saved in this browser, not in your book.`
    - Static fallback: `Hold ⌘ (Mac) or Ctrl (Windows/Linux) and scroll in Scene, Markdown/YAML files, and Read the book views to change text size. Saved in this browser, not in your book.`
- **Storage:** Browser-local `localStorage` key
  `proseview-wheel-font-zoom` (`'true'` / `'false'`, defaulting to `'false'`
  when unset; the switch starts unchecked until enabled). Takes effect
  immediately on toggle with no **Save changes** button required, matching
  **Color theme** and **Label colors**.

## Implementation Plan (Files & Symbols)

- `proseview/templates/assets/js/00-state.js`
  - Add `WHEEL_FONT_ZOOM_STORAGE_KEY = 'proseview-wheel-font-zoom'` beside
    the `MODAL_FONT_SIZE_*` constants.
- `proseview/templates/assets/js/30-router-modal.js`
  - Keep `updateFontSize(v)` synchronous as the single source of truth; add
    updates for the `Aa` size readouts and `Reset` buttons across all three
    views.
- `proseview/templates/assets/js/20-theme-font-charts.js`
  - Update `syncModalFontSize()` to sync the `Aa` readouts and `Reset`
    buttons.
  - Add `loadWheelFontZoomEnabled()`, `setWheelFontZoomEnabled(enabled)`, and
    `syncWheelFontZoomSetting()`.
  - Attach `{ passive: false }` wheel-zoom listeners to
    `#sceneModal .modal-content`, `#filePreviewBody`, and `#bookBody` with
    first-event `preventDefault()`, line-mode notch stepping, pixel
    accumulation, momentum-scroll heuristic, fixed-surface exclusions,
    block-anchored scroll preservation (reusing `40-prose-editor.js` /
    `45-book.js` patterns with `window` scrolling for Book), and the
    transient readout pill.
- `proseview/templates/index.html.j2`
  - Add the `Mouse wheel text zoom` switch row inside
    `#settingsPanelAppearance`.
  - Add the compact size readout and quiet `Reset` button beside `Text size`
    in `#sceneAppearanceMenu`, `#fileAppearanceMenu`, and
    `#bookAppearanceMenu`.
- `proseview/templates/assets/js/80-settings.js`
  - Call `syncWheelFontZoomSetting()` inside `openSettings()`.
- `proseview/templates/assets/app.css`
  - Add theme-aware styles for the transient size pill and the compact `Aa`
    readout/reset control (supporting Graphite Dark, Light, other existing
    themes, and `prefers-reduced-motion`).

## Explicit Non-Goal for v1

- Overriding `⌘`/`Ctrl` + `+`/`-`/`0` keyboard shortcuts; those remain bound
  to browser full-page zoom.

## Verification Plan

- **Playwright E2E tests** (`tests/e2e/test_wheel_font_zoom_e2e.py`):
  - macOS `metaKey` zoom in/out in Scene, Markdown/YAML File, and Book (Text
    mode) views, checking slider sync, `localStorage` persistence, and
    `12–36px` clamping.
  - macOS `ctrlKey` (trackpad pinch) is ignored.
  - Windows/Linux `ctrlKey` zoom in/out calls `preventDefault()`.
  - First eligible event calls `preventDefault()` even below the pixel
    threshold and when already at `12px` or `36px`.
  - Line-mode (`deltaMode === 1`, `deltaY: ±3`) steps reliably on a single
    notch.
  - Momentum-scroll cooldown suppresses modified wheel events immediately
    after unmodified scrolling.
  - Fixed-size exclusions: plain-text `<pre>`, `.file-edit-source`, and
    `.source-editor` do not capture wheel events or change font size, while
    Markdown and YAML files do.
  - Other exclusions: `.md-mermaid-viewport`, `.pdf-pages`, image previews
    (`.repo-image`), and chrome outside document views.
  - Block-anchored scroll preservation keeps the visible passage anchored in
    Scene, File, and Book (`window` scroll) views.
  - `Aa` readout and `Reset` control stay synced across views and return to
    `18px`.
  - **Settings → Appearance** toggle is off by default (modified wheel events
    are ignored until enabled), enables wheel zoom, persists across reload,
    and disables it again.
- **Manual verification on real hardware:**
  - macOS trackpad: two-finger pinch still zooms the browser page, and a
    momentum flick immediately followed by `⌘S` does not resize text.
  - Demo manuscript in Graphite Dark (and Light) with both side panes open,
    ProseMirror Edit mode active, and narrow widths.
