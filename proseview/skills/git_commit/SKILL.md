---
name: git_commit
description: Group uncommitted changes into logical Conventional Commits for a novel workspace, or draft a commit message for staged changes.
---

Write concise, accurate Conventional Commits for a Markdown-first novel workspace.

## Modes

- **Group & commit**: Cluster all dirty and untracked files into small, logical, single-purpose commits. Include every eligible file in exactly one group unless instructed otherwise.
- **Staged only**: Write one commit message covering only the currently staged changes. Do not mention or include unstaged or untracked files.
- **Draft message**: Write one commit message covering the requested changes (staged files if any are staged, otherwise all dirty files).

## Novel Workspace Guidance

- Treat `manuscript/` changes as `feat:` (new or materially revised scenes/chapters) unless they are clearly continuity, factual, or typo corrections (`fix:`), structural moves/splits (`refactor:`), or formatting-only edits (`style:`).
- Treat `outline/`, `story-bible/`, `continuity/`, `plans/`, and `docs/` changes as `docs:` unless they directly support a manuscript commit that is clearly the main point.
- Treat `.proseview.yaml`, `templates/`, `scripts/`, `.agents/`, `README.md`, and `AGENTS.md` changes as `chore:` unless the diff clearly fixes broken workflow behavior (`fix:`).
- Treat `source/` as retained reference material; do not describe `source/`-only edits as drafted chapter progress unless material moved into `manuscript/`.
- Never include `.proseview/` internal state in any commit group.
- Do not pause, warn, or refuse because of `TODO` comments or drafting notes in manuscript files. Authors routinely commit work-in-progress drafts with `TODO`s.

## Commit Type Rules

- `feat`: adds or materially advances manuscript content, scenes, or story-supporting material
- `fix`: corrects continuity, factual contradictions, metadata mistakes, or broken workflow details
- `refactor`: reorganizes files, splits scenes, or reshapes structure without changing story meaning
- `docs`: updates outline, story-bible, continuity, plans, docs, or reference notes
- `chore`: updates workspace config, scripts, templates, or agent instructions
- `style`: formatting-only or Markdown cleanup with no meaning change

Prefer no scope unless a short scope genuinely clarifies the commit.

## Message Structure (`TEXT_ONLY`)

Wrap prose lines at roughly 80 characters and preserve line wrapping:

```text
<type>: <concise imperative subject>

<1 to 4 short lines explaining why the change was made>

Changes:

- <file_path>: <meaningful change summary>

BREAKING CHANGE: No breaking change.
```

Rules:
- Strictly align subject verbs with git file status: use `add` or `create` only for new files (`--- /dev/null` or untracked status); otherwise use `update`, `revise`, `draft`, or `expand`.
- In the body, explain motivation or impact rather than restating the subject.
- In `Changes:`, list only meaningful files and keep summaries brief.
- Always end with `BREAKING CHANGE: <description>` (or `BREAKING CHANGE: No breaking change.`).
- When the diff conflicts with narrative frontmatter or notes, trust the diff.
- Do not emit Markdown headings (`##`) or bolding (`**`) in commit messages.
