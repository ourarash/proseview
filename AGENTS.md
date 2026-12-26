# Proseview agent instructions

Proseview is a local writing studio for novels in plain Markdown. Keep reading,
writing, and revising central, preserve the author's files and voice, and keep
AI features optional and explicitly requested.

## Shared instructions

This file is the canonical project instruction source for Codex, Claude, and
Antigravity (Agy). `CLAUDE.md` and `GEMINI.md` are relative symlinks to
`AGENTS.md`. Edit this file to update the instructions for all three agents;
keep the symlinks intact rather than creating separate copies or conflicting
agent-specific project instructions.

## Skills and workflows are opt-in

- Use a skill only when the user explicitly invokes it or asks for that named
  skill or workflow. This includes `novel-author` and all Proseview skills under
  `.agents/skills`, including `develop`, `commit`, `review-code`, `review-ui`,
  and `engineering-loop`. Required component skills are authorized only within
  a combined workflow the user explicitly requested.
- Ordinary writing, editing, review, formatting, implementation, and commit
  requests do not invoke skills. Discussing, configuring, mentioning, or
  declining a skill or workflow does not invoke it.
- Use Lavish only when explicitly requested by name, through `/lavish` or
  `$lavish`, or as an explicit request for a Lavish review artifact. Do not
  automatically create, open, or poll a Lavish artifact. Requests for plans,
  comparisons, diagrams, tables, diffs, reports, HTML, or other visual output
  do not authorize Lavish.
- Engineering loops and delegated code reviews require an explicit request for
  that workflow or an independent/delegated review. Ordinary implementation
  requests authorize implementation, relevant tests, and self-review; task
  complexity and skill recommendations do not authorize reviewer sub-agents
  or review loops.

## UI & Interaction Guidelines

- **Use the existing frontend:** Build UI changes with the current Jinja
  templates, plain JavaScript, CSS, and ProseMirror. Use shadcn/ui as a visual
  reference for restrained controls, spacing, hierarchy, and interactive
  states. This does not authorize installing shadcn/ui, React, Tailwind, or
  another component library, or migrating the frontend; those require an
  explicit user request.
- **Reuse one set of conventions:** Extend the existing shared controls,
  JavaScript helpers, and theme variables before adding new ones. Give the
  same action the same label, appearance, placement, and keyboard behavior
  across views. Keep button variants, control sizes, spacing, borders, radii,
  icons, and hover/focus/disabled states consistent. Consolidate repeated
  patterns when touching them rather than adding feature-specific copies or
  one-off colors and measurements.
- **Organize around the next action:** Keep related controls together and
  make the current state and next useful action clear. Link search hits,
  findings, tasks, and review results directly to the affected passage or
  file. Put secondary statistics, explanations, and advanced options behind
  inline expansion or anchored controls while keeping them discoverable.
- **Prioritize practical improvements:** Favor changes that reduce repeated
  steps, interruptions, lost work, or uncertainty in writing, navigation,
  and revision. Check the current implementation before proposing a feature
  that may already exist. Preserve existing capabilities, preferences,
  shortcuts, and safeguards; make focused views optional when they hide
  information or change an established workflow. A prototype is a proposal,
  not permission to remove functionality.
- **Check the real workspace:** Use the demo manuscript for UI examples and
  manual verification. Show design demos in Graphite Dark by default unless
  the user requests another theme, and make implemented changes work across
  existing themes. Check the affected flow with both side panes open, narrow
  widths, keyboard navigation, and zoom as relevant. Verify that the user can
  complete the task and recover from failure, as well as checking appearance.
- **Modern, calm, and prose-first:** Use clean Linear / GitHub Issues-style
  organization for controls while preserving Proseview's book typography and
  comfortable reading measure. Keep visual hierarchy, alignment, typography,
  and spacing consistent. Reuse existing components, theme variables, and
  styles in `proseview/templates/assets/app.css`; avoid cluttered boxes,
  duplicate headings, and oversized native form controls.
- **Don't ship a lesser version of what was asked:** When the user asks for
  something that already exists elsewhere in Proseview, such as a chart,
  picker or card, reuse the real component with the same look and
  interactions, not a simplified stand-in. If you're about to build something
  simpler than what was asked, flag it first: say what would be missing and
  why, and let the user choose between the full version and dropping it.
  Before calling UI work done,
  open it, look at it and click through it as a writer would.
- **Make the smallest useful change:** Preserve the existing navigation,
  visual style, components, and familiar reading, editing, and agent workflows
  unless the user explicitly requests a broader redesign.
- **Prefer inline controls and anchored dropdowns:** Use lightweight anchored
  popovers or dropdowns for scene tools, metadata pickers, filters, conversation
  history, copy path/URL menus, and secondary actions. Reserve full modals for
  complex multi-field forms or focused document previews, such as export
  setup or diff review.
- **Keep the workspace available:** Never add modal side drawers or slide-over
  panels that dim, blur, or block the rest of the application. Use inline
  expansion, ordinary pages with Back navigation, or nonmodal panes in the
  layout, following the existing utility dock and split-view patterns.
- **Confirm destructive actions inline:** Use a two-step control or anchored
  confirmation popover for actions such as deleting a scene or clearing a
  conversation (for example, **Delete → Confirm delete**). Do not use a modal
  or `window.confirm()`. Preserve the existing backup, conflict protection,
  and undo behavior when an action changes manuscript files.
- **Predictable dismissal and keyboard support:** Every dropdown, popover, and
  menu must close on `Escape` and clicking outside. Restore focus to its opener
  after keyboard dismissal. Reuse the relevant existing dismissal handlers,
  such as `closeSceneToolbarMenus()` in
  `proseview/templates/assets/js/30-router-modal.js`, and keep Escape handling
  scoped so dismissing a menu does not also close the scene or discard an edit.
  Support `⌘↵` / `Ctrl+Enter` to submit multi-line forms, notes, and comments;
  preserve established chat shortcuts and `⌘S` / `Ctrl+S` for saving prose.
- **Keep navigation and chrome compact:** Above 700px a narrow activity bar
  on the far left (`#activityBar`) holds every way between views: Files
  (opens and closes the file browser), the story views (Overview, Outline,
  Analysis, Timeline, Links, Arcs), the lists the writer works from (Plans,
  Tasks, Inspiration), and Settings at the bottom. It replaces the top tab
  strip and the header Files and Settings buttons there; add new views to
  the bar, not to the header. Below 700px, on a phone and in CSS zoom the bar
  hides and the tab strip and header buttons return. Left offsets add
  `--activity-w`, which is 0 wherever the bar is hidden. Preserve the
  manuscript file tree in the left sidebar and the analysis/history/agent
  tools in the right utility dock. Keep the scene toolbar on one row at supported desktop widths,
  including when both side panes are open; use anchored overflow menus for
  secondary actions and respect the existing focus and auto-hide modes.
- **Consistent loading and empty states:** Reuse Proseview's existing skeleton
  patterns, such as `.reentry-skeleton`, `.analysis-skeleton`, and Reading Room
  skeleton cards in `proseview/templates/assets/app.css`, for content loading
  instead of bare “Loading…” text. Respect `prefers-reduced-motion`, provide
  accessible status text, and give empty states a clear next action such as
  creating a scene, opening a book, or starting a conversation.
- **Avoid clipping and wasted space:** Keep agent and Group composers
  auto-growing and easily resizable without clipped lines or hidden send
  controls. Avoid redundant avatars and decorative elements that reduce the
  space for prose or conversation. Size nested editor and dock containers to
  their available parent height (`height: 100%`, with `min-height: 0` where
  needed in flex/grid layouts) rather than nesting fixed `100vh` heights.
  Keep bottom controls reachable with browser infobars, zoom, and mobile
  keyboards, using the existing responsive layout conventions.
