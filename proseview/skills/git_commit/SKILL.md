---
name: git_commit
description: Group changes into focused commits or draft a commit message with an editorial title and a plain-English body.
---

Write concise, accurate commit messages for a Markdown-first novel workspace.

## Modes

- **Group & commit**: Cluster all dirty and untracked files into small, logical, single-purpose commits. Include every eligible file in exactly one group unless instructed otherwise.
- **Staged only**: Write one commit message covering only the currently staged changes. Do not mention or include unstaged or untracked files.
- **Draft message**: Write one commit message covering the requested changes (staged files if any are staged, otherwise all dirty files).

## Manuscript titles

For commits whose main purpose is changing the manuscript, use one of these prefixes. Choose it based on the change to the writing. A new file can contain an existing scene that was moved or split.

| Prefix | Use it for | Example |
| --- | --- | --- |
| `Revision:` | Rework existing writing, including point of view, voice, pacing, structure, or a deliberate cut. | `Revision: Tell the scene from Nima’s point of view` |
| `Correction:` | Correct a continuity error, factual mistake, typo, or other clear error. | `Correction: Fix Nima’s arrival date in Chapter 4` |
| `Draft:` | Write a new scene, chapter, or standalone passage. | `Draft: Write Nima’s arrival scene` |
| `Expansion:` | Add meaningful material within an existing scene or passage. | `Expansion: Add Nima’s reaction to the letter` |

Write a short title with a direct verb. Name the character, scene, chapter, or story detail if it helps the author recognize the change. Base verbs such as `add` on what changed in the story. You can add a beat to a scene in an existing file.

For cuts and cleanup, name what was removed or improved. Use `Revision: Cut the repeated exchange in Chapter 4` for a deliberate edit and `Correction: Remove the duplicate paragraph in Chapter 4` when fixing an accidental duplication.

## Other workspace changes

- Treat `outline/`, `story-bible/`, `continuity/`, `plans/`, and `docs/` changes as `docs:` unless they directly support a commit whose main purpose is a manuscript change.
- Treat `.proseview.yaml`, `templates/`, `scripts/`, `.agents/`, `README.md`, and `AGENTS.md` changes as `chore:` unless the diff clearly fixes broken workflow behavior (`fix:`). Use `chore:` for workspace cleanup such as removing obsolete exports.
- Use conventional prefixes for software changes where appropriate (`feat:`, `fix:`, `refactor:`, `style:`).
- Treat `source/` as retained reference material. Use `docs:` for reference-only edits and a manuscript prefix when the main change is incorporating material into the draft.
- Never include `.proseview/` internal state in any commit group.
- Do not pause, warn, or refuse because of `TODO` comments or drafting notes in manuscript files. Authors routinely commit work-in-progress drafts with `TODO`s.

## Plain-text commit bodies

- Put the title on the first line. Leave a blank line, then write a short paragraph in plain English for an author who has not seen the diff.
- Explain what changed and give enough context to locate it. Name a scene, chapter, or character when the evidence supports it, and use familiar words and direct verbs.
- Explain why the change was made or what it affects when the diff or the author’s notes support that explanation. If the reason is unclear, describe the observable change. Trust the diff for what actually changed when it conflicts with frontmatter or notes.
- Add a short list of file paths with specific summaries only when it clarifies how several related files fit together.
- Wrap prose at roughly 80 characters and use plain text. Include a `BREAKING CHANGE:` footer only for an actual breaking software or workflow change.
