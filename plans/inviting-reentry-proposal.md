---
title: Inviting Re-Entry & Momentum Recovery for Returning Writers
status: proposal
date: 2026-12-13
---

# Inviting Re-Entry & Momentum Recovery for Returning Writers

## Goal

Make Proseview inviting to come back to. When a writer opens it after a 2–14+ day
break, the first screen should hook them within seconds and get them typing within
one click: remind them where the story is, tell them where to start, and give them
a small, grounded push. No guilt, no spinner, no gimmicks.

## Problem & Current Behavior

1. **The re-entry card vanishes after a week away.**
   [`_render_recent_changes_card`](../proseview/generator.py) returns `""` when
   [`repo.recent_changes`](../proseview/repo.py) finds nothing changed in its 7-day
   window. "No scene has changed this week." only shows when non-scene files changed.
   So the longer the break, the less help the writer gets. When the card does show,
   it is a list of scene titles and dates: no prose, no breadcrumbs, no story context.
2. **The Progress card leads with zeros.**
   [`_render_progress_card`](../proseview/generator.py) shows `Writing streak: 0 days`,
   `Scenes changed today: 0` and a depressed 7-day `Words a day` after any 2-day gap.
   The rhythm panel below already shows active days and longest streak, so the zeros
   add guilt without adding information.
3. **Useful material is already in memory but unused on Overview.** `SceneStats`
   ([`scenes.py`](../proseview/scenes.py)) carries `text`, `frontmatter` (`goal`,
   `conflict`, `outcome`, `pov`, `where`, `status`), `todos` and `notes`. The agent
   layer already has [`next_beats`](../proseview/skills/next_beats/SKILL.md) and
   [`craft_lamott`](../proseview/skills/craft_lamott/SKILL.md), both built for
   getting unstuck.

---

## Proposals

### A — Re-Entry Card (deterministic, always available)

Replace "Pick up where you left off" with a story-first card for the **most recently
modified scene**, regardless of how long ago. It must never be empty while the book
has a scene.

- **Fallback:** when `recent_changes` finds nothing in 7 days, pick the hero scene
  by its **last-touched time = max(file `mtime`, last commit touching it)**, so an
  uncommitted edit beats an older commit. When `mtime` values tie across the book
  (fresh `git clone`/`checkout`), use the commit time alone. If that still ties, take
  the last scene in chapter order with `status != done` (or the final scene). The
  7-day file list stays as the folded `<details>`.
- **Closing excerpt:** the last ~40–60 words of the scene, taken from `prose_only`
  text (no frontmatter, no `<!-- TODO/NOTE -->` comments, no markdown syntax).
- **Breadcrumb:** the last `NOTE:` or `TODO:` in the scene, as *"Note you left: …"*.
- **Scene job:** one muted line from `goal:` / `conflict:` when set.
- **Continue writing →**: opens the scene in edit mode and places the cursor beside
  the last `annotation` node (`NOTE`/`TODO` in [`40-prose-editor.js`](../proseview/templates/assets/js/40-prose-editor.js))
  if one sits in the final paragraphs, else at the end of the prose. Do not rely on
  the saved scroll position: it lives in `sessionStorage`
  ([`30-router-modal.js`](../proseview/templates/assets/js/30-router-modal.js)) and
  is gone after a break. In read-only static snapshots (`PROSEVIEW_STATIC &&
  !PROSEVIEW_STATIC_EDITS`, per [`69-file-edit.js`](../proseview/templates/assets/js/69-file-edit.js))
  the button opens the scene read-only; demo snapshots (`PROSEVIEW_STATIC_EDITS`) keep
  edit mode.
- **Last wrote:** a short caption, e.g. *"Last wrote Dec 8"*.

### B — Calm Return Metrics

- Compute `days_away` from the **last active day** in `writing_rhythm["days"]`, not
  from `baseline_date` (that is the last day Proseview *saw* the book, which may be a
  day the writer only read).
- When `days_away >= 2`: hide the `Writing streak`, `Scenes changed today` and
  `Words a day` stats instead of showing zeros or a 7-day average dragged down by the
  break. The rhythm panel already shows active days and longest streak, so no new
  metrics are needed.
- Keep it to removal. The only return cue is A's *"Last wrote …"* caption; the
  Progress card adds none. No warm-up goal override: it would change what the daily
  goal means and add client-side state to the rhythm chart's goal line.

### C — Agent Re-Entry Brief (server mode with an agent configured)

A new built-in skill, `reentry` (registered in
[`builtin_manifest.json`](../proseview/skills/builtin_manifest.json)), alongside
`next_beats`. It reads the hero scene, the closing paragraphs of the scene before it,
frontmatter, and open NOTE/TODO items, and returns structured output for the card:

1. **Where you are:** 2 sentences on the current moment and *why it matters*, linking
   it to earlier setup. This is what a deterministic excerpt cannot do: *"Elena just
   saw the manifests contradict Marcus's alibi from Ch. 2, and he walked in before
   she could copy the page."*
2. **Start here:** one concrete first move, even when past-you left no NOTE: *"Marcus
   hasn't answered her accusation yet. Open with his reply."*
3. **Next-beat sparks:** 2–3 contrasting options in the `next_beats` style. Story
   turns only, never ghostwritten prose. Even a wrong option helps: rejecting it
   restarts the writer's own thinking.
4. **A grounded push** (see Proposal D).

**No waiting on return.** The brief is precomputed and cached.

- **Cache key:** a content hash of `(hero_scene_path, hero_frontmatter,
  hero_scene_text, prev_scene_tail, reentry_skill_version)` rather than `mtime`.
  Edits to the hero's frontmatter (e.g. `goal:`) or to the preceding scene's tail,
  and changes to the skill prompt, invalidate the brief; `touch` and branch switches
  that leave the content alone do not.
- **Cache location:** outside the manuscript, following the `beatmap_cache_dir`
  pattern in [`beatmap.py`](../proseview/beatmap.py). Nothing is written into the
  writer's scene files or book folder.
- **Settings toggle, off by default:** *"Prepare a re-entry brief after you write."*
  The first time an agent backend is configured, show a one-line explanation with
  the toggle. With it off, the card offers **Catch me up** on demand only.
- **Trigger (when the toggle is on):** the server's existing file watcher
  (`watch` in [`server.py`](../proseview/server.py)), debounced to ~10 minutes after
  the last change to a scene. This covers writers who draft in VS Code, Obsidian or
  any other editor, not only Proseview's own. Never on startup or on read-only
  visits.
- **Privacy:** the brief sends scene text only to the agent backend the writer has
  already configured; no other service is contacted.
- **Rendering:** the card renders A immediately; the cached brief fills in beside
  it. If the cache is stale or missing, show A alone with a quiet **Catch me up**
  button rather than a spinner.
- The brief is read-only: it never edits the manuscript.

### D — Grounded Inspiration, Not Generic Quotes

The writer's push should be specific and true. LLMs misquote and misattribute famous
lines, many real quotes come from copyrighted books, and generic encouragement stops
landing by the tenth return. In order of preference:

1. **The writer's own best line.** The agent picks one strong sentence or beat from
   their manuscript and says where it is: *"You wrote this in Ch. 3, the hallway
   exchange. It's good."* It cannot be hallucinated (verify the line exists verbatim
   in the scene text before showing it) and it speaks directly to the "my draft is
   terrible" doubt after a break.
2. **A craft nudge fitted to where they are**, drawing on the existing craft guides
   (`craft_lamott`, `craft_king`, …) as paraphrased advice, not quotation: *"Lamott's
   short assignment: just write the one-inch picture of Marcus at the door."*
3. **Literary quotes, only from a curated list.** If wanted, ship a small hand-checked
   set of public-domain quotes with verified sources. The agent may *choose* one that
   fits the scene's mood; it never writes or attributes one itself.

Presentation: one small, dismissible line on the card, not a motivational banner.
Proseview's calm tone is part of what makes it inviting.

### E — Quick-TODO Door

A single link on the card: *"Or clear a quick one: [shortest scene with an open
TODO or < 200 words]"*, using the same criteria as `#issueFilter` in
[`index.html.j2`](../proseview/templates/index.html.j2). A 3-minute win for days when
continuing the main scene feels too heavy.

### F — Leave a Hook for Tomorrow (opt-in)

When a session that added 200+ words ends and the scene has no NOTE near its end,
offer a dismissible pill: *"Leave a note for next time?"* It writes a standard
`<!-- NOTE: ... -->` at the cursor, which feeds Proposal A's breadcrumb and
Proposal C's brief. Off by default or shown rarely; it must not nag on quick edits.

### Dropped

- **Warm-up goal override:** see B.
- **10-minute sprint timer:** overlaps with typewriter mode and adds timer state across
  navigation.
- **Read last bit aloud from Overview:** read-aloud
  ([`43-read-aloud.js`](../proseview/templates/assets/js/43-read-aloud.js)) reads from
  the open ProseMirror doc, so it would mean opening the scene and selecting the tail
  first. Revisit once A ships.

---

## ROI & Ranking

| Rank | Proposal | Impact on return | Effort | Risk |
|---|---|---|---|---|
| 1 | **A. Re-Entry Card** | Very high: fixes the empty card, restores voice and context, one click to typing. Works offline and without an agent. | Low–medium | Low |
| 2 | **B. Calm Return Metrics** | High: removes the guilt signal at the moment of return. | Low | Low |
| 3 | **C + D. Agent Brief with grounded inspiration** | High: the only part that restores *why the moment matters* and suggests a start when no NOTE was left. | Medium: skill prompt, cache and invalidation, structured output, verbatim-line check. | Medium: token cost, stale cache, agent-backend coupling. Contained by precompute and A as the fallback. |
| 4 | **E. Quick-TODO Door** | Medium | Low | Low |
| 5 | **F. Leave a Hook** | Medium, compounds over time | Low | Medium: can feel naggy |

## Implementation Sequence

1. **Phase 1:** A + B. Deterministic, ships value to every user, and gives C a card to
   fill.
2. **Phase 2:** C + D. The `reentry` skill, precompute cache, card hydration and the
   verbatim check for own-line quotes. Curated quote list only if the own-line
   approach proves too repetitive.
3. **Phase 3:** E and F.

## Verification Plan

- **Unit (`tests/test_generator.py`, `tests/test_goals.py`):**
  - The card renders the hero scene when nothing changed in the last 7 days (today this
    returns `""`), including deterministic fallback when file `mtime` values tie.
  - A scene edited 10 days ago but never committed beats a scene last committed 12
    days ago.
  - The excerpt excludes frontmatter and NOTE/TODO comments; the last NOTE/TODO is
    shown as the breadcrumb.
  - `days_away` comes from the last active day; streak, scenes-today and words-a-day
    stats are hidden when `days_away >= 2`.
- **Agent (`reentry` + `tests/test_builtin_skills.py`):**
  - The cache is reused when the key hash is unchanged and invalidated when the
    hero's text or frontmatter, the preceding scene's tail, or the skill version
    changes.
  - Cache files land in the cache dir, never in the book folder.
  - With the toggle off, no brief is generated automatically; with it on, a scene
    saved by an external editor triggers one brief after the debounce, not one per
    save.
  - Startup and read-only visits with a cold cache do not fire an agent turn.
  - An own-line quote not found verbatim in the scene is dropped.
  - Output never contains ghostwritten continuation prose.
- **Browser E2E:** Continue writing opens the scene in edit mode with the cursor at the
  `annotation` breadcrumb or the end; the card renders without the agent brief when no
  agent is configured or the cache is cold; read-only static snapshots open the scene
  read-only while `PROSEVIEW_STATIC_EDITS` keeps edit mode.
