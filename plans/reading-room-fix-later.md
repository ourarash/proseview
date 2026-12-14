# Reading Room: fix later

Review notes from 2026-12-14. Nothing here is fixed yet.

## Bugs

1. **Rebuild loop.** `get_issue_state` rebuilds whenever today's issue has no
   writer and no On this day entries. When Wikipedia is unreachable both stay
   empty, so every 3 s tab poll starts a full build again (feeds, Wikipedia,
   and Claude if it curates). Reproduced: 4 GETs started 4 builds. Rebuild only
   when the issue was built without the writer, quote and On this day sections
   (e.g. a CLI build), not when fetching them failed, or add a cooldown.
2. **Curator effectively off in the app.** The server passes the open book's
   Discuss agent (default Codex); `start_background_build` falls back to rules
   because Codex can't turn tools off. Today's issue also depends on which
   book's tab opened first. Add the proposal's Curator setting
   (Auto = Claude, Codex, Agy, then Off).
3. **`POST /saved` stores any item the page sends** when the id isn't in a
   stored issue; the reader and Discuss then fetch its URL. Allow saving stored
   items only. `GET /article` also reaches the network from a GET.
4. **Article discussion.** Strip `</reading_room_item>` from article text, and
   send the article (up to 12,000 characters) once per conversation, not with
   every question.
5. **Companion filters.** On this day let through "Miranda Hart, English
   actress"; Wikiquote picks can be a narrator's line from a novel rather than
   the writer's own view.

## UI

1. **Toolbar overlap:** at 1024 px or narrower, the "Reading Room" tab runs into
   the Files icon.
2. **The craft card is too tall.** Put "From famous books" and "Another
   illustration" behind a disclosure, or use the mock's two-column layout with
   the companions in a side column.
3. **Too many buttons** (29 on the page). Full Read here / Save / Discuss on
   the lead only; icons or hover actions elsewhere; no Discuss on On this day.
4. **The masthead doesn't say who picked the issue:** add "Curated by Claude" or
   "Picked by rules".
5. **Literary agents card without handles:** add a hint like "Follow agents on
   Bluesky → Settings". The "Publishing deal" badge matched a new-agency
   announcement ("literary agency").
6. **Pick cards:** pin the action rows to the bottom of the card.
7. **The "EL" monogram** fills a whole image slot; use a smaller tile.
8. **The Try on button repeats itself** when the chapter and scene titles
   match: "Try on VII. A Mad Tea-Party · A Mad Tea-Party".
9. **The Reading Room settings are hard to find.** They sit at the bottom of
   Settings → Appearance, below Labels. There is no Curator setting.
10. **The Settings dialog can't scroll, so the page behind it does**
    (confirmed). `#settingsDialog` is opened non-modally, is
    `position: fixed` with no `max-height` and `overflow: visible`. In a 768 px
    window it is 816 px tall (top at -24 px), so its top and bottom are cut
    off, and the wheel scrolls the page underneath (scrollY 0 → 1000). Fix:
    `showModal()`, `max-height: 85vh`, scroll the body inside the dialog, keep
    the header with Save visible, `overscroll-behavior: contain`.

## Make it great (UI ideas)

- **Magazine layout:** on desktop, a main column (lead plus a 2×2 grid of
  picks) and a sticky side column (craft, writer & quote, On this day,
  agents). One column on phones.
- **Calm masthead:** the date with ‹ › arrows and the past-day pills; a quiet
  byline "Curated by Claude · 7:02 · 11 of 11 sources"; Refresh as an icon
  that shows its cooldown.
- **One obvious action per card:** clicking a card opens the reader; Save as a
  bookmark icon in the corner; Discuss lives in the reader.
- **The reader as a full-screen sheet** in Proseview's reading typography,
  with reading time, Save, Discuss, "Open original ↗", and ←/→ to move
  between items.
- **Filter chips** across the top (All · Essays · Craft · News · Translated)
  and a reading time on each card.
- **Read state:** dim what you've opened; mark what's new since yesterday.
- **Compact craft card:** title, one-line brief, a Flat / Working switch, and
  "Try on *scene*" as the primary button; why it works, famous examples and
  another illustration behind "More".
- **Writer & quote:** portrait, name, one fact, and the quote as a large serif
  pull quote; more facts on demand.
- **On this day** as a quiet timeline (years in their own column, no buttons).
- **Saved** as a drawer with a count, not a text button.
- **Loading:** skeletons shaped like the cards, and real progress
  ("Fetching 11 sources… Curating…").
- **Images:** one aspect ratio, lazy loading with a soft fade-in; monogram
  tiles tinted per source.
- **Keyboard:** j/k to move between items, o to open, s to save, d to discuss,
  Esc to close.
- **Settings:** a Reading Room tab of its own with the Curator choice, sources
  grouped by kind with toggles, and Bluesky handles as validated chips.
- **Check dark mode and phones** (the Tailscale phone mode) once the layout
  settles.

## Housekeeping

- Commit the Reading Room work in slices; the uncommitted change now covers
  phases 1–4.
