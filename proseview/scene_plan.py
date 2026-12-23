"""Add an empty, planned scene to a chapter from the Overview cards.

The new scene goes right after a chosen scene in the same chapter folder.
Scenes are ordered by file name, so the new file gets a name that sorts
between that scene and the next one (``03a-the-call.md`` between ``03-…`` and
``04-…``), and no existing file is renamed. Its frontmatter starts as a
sketch, with the chapter copied from the scene before it, and the storyline
(``story.thread_field``) too when both neighbours share it.

A scene inserted in the middle gets no ``scene:`` number: it would repeat the
next scene's, and chapter.scene references (``3.4``) depend on those numbers.
A scene added at the end of a chapter takes the next number.
"""

from __future__ import annotations

import re
import unicodedata
from pathlib import Path
from typing import Any

import yaml

from .config import Config
from .repo import read_repo_text
from .scenes import iter_scene_paths, resolve_manuscript_dir, split_frontmatter

MAX_TITLE = 120
_LETTERS = "abcdefghijklmnopqrstuvwxyz"


def _slug(title: str) -> str:
    text = unicodedata.normalize("NFKD", title).encode("ascii", "ignore").decode("ascii")
    text = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return text[:50].rstrip("-") or "untitled"


def _number(value: Any) -> Any:
    """A frontmatter value as YAML would read it: ``"3"`` is the number 3."""
    if isinstance(value, str) and value.strip().isdigit():
        return int(value.strip())
    return value


def _candidates(stem: str, at_end: bool) -> list[str]:
    """File-name prefixes that could follow *stem*, best first."""
    match = re.match(r"(\d+)([a-z]*)", stem)
    if not match:
        # prologue.md has no number to count on from: the title alone when it
        # sorts after it, else prologue2-….
        return ["", stem + "2"]
    number, suffix = match.groups()
    out = []
    if at_end and not suffix:
        out.append(f"{int(number) + 1:0{len(number)}d}")
    if suffix:  # after 03a comes 03b, before 03aa
        out += [number + suffix[:-1] + letter for letter in _LETTERS if letter > suffix[-1]]
    out += [number + suffix + letter for letter in _LETTERS]
    return out


def plan_scene(root: Path, cfg: Config, after: str, title: str) -> dict[str, Any]:
    """Create an empty scene titled *title* right after scene *after*.

    *after* is a scene path as the page knows it (``ch03/04-the-pitch.md``).
    Returns the new scene's path. Raises ValueError when there is no name
    that sorts between the two scenes (nothing fits between ``03-alpha.md``
    and ``03-beta.md``, and renaming the writer's files is not an option), and FileNotFoundError when *after* is
    not a scene.
    """
    title = " ".join(str(title or "").split())
    if not title:
        raise ValueError("Give the new scene a title")
    if len(title) > MAX_TITLE:
        raise ValueError(f"Keep the title under {MAX_TITLE} characters")

    manuscript = resolve_manuscript_dir(root, cfg.manuscript_subdir).resolve()
    scenes = iter_scene_paths(manuscript)
    by_key = {p.relative_to(manuscript).as_posix(): p for p in scenes}
    before = by_key.get(str(after or "").strip())
    if before is None:
        raise FileNotFoundError("That scene is no longer in the manuscript")

    siblings = [p for p in scenes if p.parent == before.parent]
    index = siblings.index(before)
    following = siblings[index + 1] if index + 1 < len(siblings) else None
    at_end = following is None

    slug = _slug(title)
    name = None
    for prefix in _candidates(before.stem, at_end):
        candidate = f"{prefix}-{slug}.md" if prefix else f"{slug}.md"
        if candidate <= before.name or (following is not None and candidate >= following.name):
            continue
        if (before.parent / candidate).exists():
            continue
        name = candidate
        break
    if name is None:
        where = f"{before.name} and {following.name}" if following else f"{before.name} and the end"
        raise ValueError(f"No file name fits between {where} without renaming files. "
                         + (f"Add the scene after {following.name} instead." if following else ""))

    before_fm, _ = split_frontmatter(read_repo_text(before))
    fm: dict[str, Any] = {}
    if before_fm.get("chapter") not in (None, ""):
        fm["chapter"] = _number(before_fm["chapter"])
    number = _number(before_fm.get("scene"))
    if at_end and isinstance(number, int) and not isinstance(number, bool):
        fm["scene"] = number + 1
    fm["title"] = title
    fm["status"] = "sketch"
    thread_key = cfg.story.thread_field
    thread = before_fm.get(thread_key)
    if isinstance(thread, str) and thread.strip():
        after_fm = split_frontmatter(read_repo_text(following))[0] if following else {}
        if following is None or after_fm.get(thread_key) == thread:
            fm[thread_key] = thread

    block = yaml.safe_dump(fm, sort_keys=False, allow_unicode=True, width=1000).strip()
    target = before.parent / name
    with target.open("x", encoding="utf-8", newline="") as handle:
        handle.write(f"---\n{block}\n---\n\n# {title}\n")
    return {
        "scene_path": target.relative_to(manuscript).as_posix(),
        "path": target.relative_to(root.resolve()).as_posix(),
    }
