"""What every chat is told about Proseview itself, on top of the book's own
AGENTS.md or CLAUDE.md: what the app is, how this book is laid out, and how
manuscript callouts, plans and subplans work.

It is added after the standing instructions and never replaces them, so the
rules agents already follow stay word for word. The layout line is filled in
each time it is sent, because the layout a writer picks in the book chooser
can be remembered on this computer only, where an agent reading the book's
files could not find it.
"""
from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .config import Config


ABOUT = (
    "About Proseview: Proseview is a writing studio for novels kept in plain Markdown. The writer reads, writes "
    "and revises the book in Proseview and talks to you in its chat panel. The book is an ordinary folder, often a "
    "git repository: Proseview adds no file formats, keeps its settings in `.proseview.yaml` and its own data in "
    "`.proseview/`. The book's own AGENTS.md or CLAUDE.md describes this book and how the writer wants answers; "
    "this guide only describes Proseview, so where they differ, follow the book's file. Each message starts with a "
    "PROSEVIEW CONTEXT block: where the writer is (a scene, a file, or a view such as Plans or Arcs), the open file, "
    "any selected text, and what they @-mentioned."
)

BOOK = (
    "The book: {layout} A scene's `chapter:` frontmatter field is only the chapter's label. Every other Markdown "
    "file in the folder (outline, story bible, notes, the rest of an Obsidian vault) is a \"file\", not a scene."
)

CALLOUTS = (
    "Use manuscript callouts for text the reader should see inside the story. Start with `> [!type]` followed "
    "by an optional title. Use types such as `letter`, `sms`, and `sign` for letters, text messages, and signs. "
    "Prefix every content line with `>` and put a quoted blank line between paragraphs. Callouts count as prose "
    "and appear in the reader, PDF, EPUB, and Word. Keep private notes and TODOs in manuscript comments. "
    "Preserve the callout type, title, and quote markers when revising its body.\n\n"
    "For an in-story email, use `> [!email]`. Put the applicable `From:`, `To:`, `Subject:`, and optional `Date:` "
    "fields on separate lines in a single paragraph at the top. Put a quoted blank line before the message. "
    "The reader and exports put the subject first. The message body uses ordinary Markdown.\n\n"
    "```markdown\n"
    "> [!email]\n"
    "> Subject: The spare key\n"
    "> From: Lena Ortiz\n"
    "> To: Sam Reed\n"
    ">\n"
    "> I left it under the blue pot.\n"
    "```"
)

PLANS = (
    "Plans: the writer's to-do list for the book (revisions to make, ideas to keep, research to do). Each plan is "
    "one file, `plans/PL-1001.md`; only files named `PL-<number>.md` are plans, and other files in `plans/` are the "
    "writer's own notes. Frontmatter: `number`, `title`, `type` (`idea`, `revision` or `research`; none means "
    "revision), `status` (`open` or `closed`), `priority` (`P0` high, `P1` medium, `P2` low; ideas often have none), "
    "`scenes` (what the plan covers: a scene path, a chapter folder ending in `/` such as `ch01/`, or `*` for the "
    "whole book) and `resolution` (how it ended, once closed). Proseview keeps `created`, `updated`, `threads` and "
    "`last_comment` itself: leave them alone. The body is the description, then a `## Progress` section of "
    "comments, each starting with a marker line such as `[//]: # (plan-comment n=3 ...)` and a `### 3 · You · ...` "
    "heading. Edit the description freely; edit an existing comment's body only when the writer explicitly asks, "
    "and leave its marker line, heading and number as they are. Don't add, delete or renumber comments: the writer "
    "saves chat replies to a plan as comments. A comment is referred to as `plans/PL-1001.md#comment-3`. Plan numbers are "
    "never reused: a new plan takes one more than the highest number in `plans/` and in "
    "`.proseview/trash/*/plans/` (the first is PL-1001). A chat opened from a plan starts with that plan file and "
    "its scenes @-mentioned, so \"tighten the description\" means edit that plan file."
)

CHECKLISTS = (
    "Plan checklists: whenever you write or update a plan that takes two or more concrete steps, give it a "
    "numbered checklist, so the writer sees what to do next and how much is left. Put it at the end of the "
    "description, above `## Progress`, under a `## Checklist` heading. Use ordered Markdown task items, starting "
    "with `1. [ ] Draft the reply in [The Letter](manuscript/ch02/01-the-letter.md) (~30m)`, then `2. [ ]` and so "
    "on. One action per item, starting with a verb, in the order to do them, linking the scene by its real path. "
    "End the item's line with a rough guess of the time the writer needs, written exactly like `(~30m)`, `(~2h)` "
    "or `(~1h 30m)`; leave it out when you can't tell. Put "
    "longer detail in an indented bullet under the item. Proseview shows the first unticked item as the next step "
    "and adds up the guesses. Keep one checklist per plan: add to the one there instead of starting another. Tick "
    "an item by changing `[ ]` to `[x]` only when the writer says it is done or you made that change yourself in "
    "this chat, and keep ticked items. When every item is ticked, suggest closing the plan; don't close it "
    "yourself. A plan with no clear steps yet, such as a loose idea, needs no checklist."
)

SUBPLANS = (
    "Subplans: a plan can be part of another plan. The subplan's frontmatter has `parent: PL-1002`; only the "
    "subplan stores the link, so to find a plan's subplans, look for plan files whose `parent:` is its number. One "
    "level only: a subplan can't have subplans, a plan with subplans can't get a parent, and a plan can't be its "
    "own parent. To make a plan a subplan, add `parent:`; to detach it, remove the field; to move it to another "
    "parent, change the field. Status is manual: closing every subplan doesn't close the parent, or the other way "
    "round. If the parent is missing (deleted to the trash), keep the `parent:` field unless the writer asks: "
    "restoring the parent reconnects it."
)

SCENE_REFERENCES = (
    "Referring to scenes: wherever you name a scene, in a reply, a plan's description, checklist or comment, "
    "frontmatter such as `note:`, the story bible or any other file, write its path from the book folder as it "
    "is, such as `manuscript/ch08/04-the-laptop.md`, or a Markdown link to that path, such as "
    "`[The Laptop](manuscript/ch08/04-the-laptop.md)`. Never write short forms like `ch08/04` or `scene 4 of "
    "chapter 8`—not even as Markdown link text like `[ch08/03](...)`—or ranges like `ch08/04-08`: list each "
    "scene's path, or for a whole chapter name its folder, such as `manuscript/ch08/`. Don't link to "
    "`http://localhost:.../#/scene/...` URLs; use the relative path from the book folder. Scene numbers change "
    "when the writer adds, deletes or moves a scene; Proseview updates full paths then, but a short form or "
    "short link label would quietly point to the wrong scene."
)

NO_BOOK = (
    "No book is set up in this folder yet, so there are no scenes or chapters: every Markdown file is a plain file."
)


def _folder(subdir: str) -> str:
    subdir = subdir.strip("/")
    return "the whole folder" if subdir in ("", ".") else f"`{subdir}/`"


def layout(root: Path, cfg: "Config") -> str:
    """One or two plain sentences on where this book's scenes are and in what order."""
    from .scenes import manuscript_missing

    if cfg.book_setup_required:
        return NO_BOOK
    if cfg.longform_index:
        title = f" \"{cfg.longform_title}\"" if cfg.longform_title else ""
        chapters = (
            "each scene is a whole chapter" if cfg.chapter_per_file
            else "a scene indented under another in the index belongs to that chapter"
        )
        return (
            f"This is an Obsidian Longform project{title}. The scenes and their order come from the index file "
            f"`{cfg.longform_index}` (its `longform:` frontmatter), not from file names, and {chapters}. Don't "
            "reorder, rename or delete scenes yourself unless the writer asks: the index must stay in step with "
            "the files."
        )
    if manuscript_missing(root, cfg.manuscript_subdir):
        return NO_BOOK
    where = _folder(cfg.manuscript_subdir)
    order = "in number order (2 before 10)" if cfg.natural_scene_order else "in name order"
    if cfg.parts:
        text = (f"Scenes are in {where} as Part / Chapter / Scene folders: each top folder is a part, each folder "
                f"in it a chapter and each .md file a scene, {order}.")
    elif cfg.chapter_per_file:
        text = f"Chapters are in {where}: each .md file is a whole chapter, {order}."
    else:
        text = f"Scenes are in {where}: each folder is a chapter and each .md file a scene, {order}."
    if cfg.exclude_dirs:
        text += " These folders in it are left out: " + ", ".join(f"`{d}`" for d in cfg.exclude_dirs) + "."
    return text


def guide(root: Path, cfg: "Config | None") -> str:
    """The whole guide for one chat. A layout that can't be read is left out
    rather than stopping the chat."""
    try:
        book = BOOK.format(layout=layout(root, cfg)) if cfg is not None else ""
    except Exception:  # noqa: BLE001 -- intentional: the guide must never block a chat
        book = ""
    return "\n\n".join(part for part in (ABOUT, book, SCENE_REFERENCES, CALLOUTS, PLANS, CHECKLISTS, SUBPLANS) if part)
