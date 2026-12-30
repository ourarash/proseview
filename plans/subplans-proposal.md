# Subplans: one `parent:` field

A plan becomes a subplan by naming its parent in its own frontmatter. The list nests it under the parent, the parent shows a Subplans card, and nothing else in Plans changes. Mocks below are the real Plans UI from the online demo, with sample Alice plans added.

![Plans list with three subplans indented under PL-1002](mocks/subplans/mock-list.jpg)

## The file

Only the child stores the link, so there is one place to edit and no list on the parent that can drift out of date.

```yaml
---
number: PL-1004
title: Show the tarts on the Queen's table
type: revision
status: open
priority: P1
parent: PL-1002
scenes:
- ch08/
---
```

## UI

- **Plans list:** subplans sit indented under their parent as normal rows (number, priority, type, title, status), without the summary line. The parent's meta line adds "3 subplans · 1 closed".
- **Parent page:** a Subplans card under Description, using the list's own rows, so priority, type and status change in place. "+ New subplan" opens New plan with the parent already set. "Add existing plan" opens the plan picker that Copy to plan already uses (`pickPlan` in lazy/plans.js) and sets `parent:` on the picked plan.
![Parent plan page with a Subplans card under the description](mocks/subplans/mock-parent.jpg)

- **Subplan page:** a "Part of" row in the links area, next to Chapters and Scenes. Click it to open the parent, or click × to detach it.

![Subplan page with a Part of row above Chapters](mocks/subplans/mock-subplan.jpg)

## Rules

- **One level, enforced.** Create, save and the Markdown editor reject a self-link, a cycle, and second-level nesting (a subplan can't have subplans, and a plan with subplans can't get a parent), with a plain message such as "PL-1004 is already a subplan of PL-1002." If an edit made outside Proseview creates an invalid link, the plan stays visible at the top level with a warning, and its file is left as it is.
- **Any type can be a subplan**, so an idea can sit under a bigger revision.
- **Status stays manual.** Closing every subplan doesn't close the parent, and closing the parent doesn't close the subplans.
- **Filters apply to every plan.** Only matching subplans show. If a subplan matches but its parent doesn't, the parent row stays as clickable, dimmed context. An Open filter shows an open subplan under a closed parent, without its closed siblings. Sorting applies to top-level plans; subplans stay under their parent in number order. The "1 of 3 closed" count always counts all direct subplans, so it doesn't change with filters.
- **A missing parent shows as missing.** If the parent is deleted, the subplan's Part of row says "PL-1002 · missing", and in the list it sits at the top level with "Part of PL-1002 (missing)". The `parent:` reference is kept and no file is edited automatically, so restoring the parent from the trash reconnects its subplans.
- **By hand or by an agent:** typing `parent: PL-1002` in the Markdown view does the same as the buttons, with the same checks.

## Adding subplans

- The Subplans card shows on every plan that can be a parent (one that isn't a subplan itself), even when it's empty, so "+ New subplan" and "Add existing plan" are always there.
- "Add existing plan" gets its own picker options: it lists eligible plans, open and closed, and leaves out the plan itself, its parent, plans that already have subplans, and plans that already have a parent. It doesn't offer to create a plan; "+ New subplan" does that.
- In v1, moving a subplan to another parent means detaching it first (× on its Part of row).

## Loading and refresh

A plan page opened from a direct link currently fetches only that plan (`loadPlan`). The Subplans card and the Part of row need the plan list too: load it on first open, and redraw both when a related plan changes, including edits on disk (`filesChanged`), without losing a comment or description draft being typed.

## Left out on purpose

Deeper nesting, moving a subplan straight to another parent, drag to nest, collapse arrows, progress bars, passing priority or status up to the parent, cleanup of subplans when a parent is deleted.

## Size

`proseview/plans.py`: add `parent` to the metadata (`_META_ORDER`, `_normalized_meta`, `create_plan`, `save_plan`), normalised with `normalize_number`. `proseview/templates/assets/lazy/plans.js`: group rows in `drawRows`, add the Subplans card to `drawPlan`, add the Part of group to `linkedRow`. `plans.py` also gets the nesting checks in `create_plan`, `save_plan` and `save_plan_source`. Tests for each, including the filter cases and on-disk edits. About a day: the field and rows are quick, and the loading/refresh work and filter cases take most of the time.
