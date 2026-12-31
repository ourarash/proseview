"""Add an empty, planned scene to a chapter from the Overview cards.

The new scene goes right after a chosen scene in the same chapter folder. In
a folder book the order lives in the file names, so the scenes after it are
renumbered (see :mod:`proseview.scene_order`). Its frontmatter starts as a
sketch, with the chapter copied from the scene before it, and the storyline
(``story.thread_field``) too when both neighbours share it.
"""

from __future__ import annotations

import re
import unicodedata
from datetime import datetime
from pathlib import Path
from typing import Any

import yaml

from .config import Config
from .repo import read_repo_text
from .scenes import split_frontmatter

MAX_TITLE = 120


def scene_slug(title: str) -> str:
    text = unicodedata.normalize("NFKD", title).encode("ascii", "ignore").decode("ascii")
    text = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return text[:50].rstrip("-") or "untitled"


def _number(value: Any) -> Any:
    """A frontmatter value as YAML would read it: ``"3"`` is the number 3."""
    if isinstance(value, str) and value.strip().isdigit():
        return int(value.strip())
    return value


_MOMENT = re.compile(r"YYYY|YY|MMMM|MMM|MM|M|dddd|ddd|DD|D|HH|H|hh|h|mm|m|ss|s|A|a")


def _moment(when: datetime, fmt: str) -> str:
    """Format *when* with the moment.js tokens Obsidian's Templates use."""
    hour12 = when.hour % 12 or 12
    tokens = {
        "YYYY": f"{when.year:04d}", "YY": f"{when.year % 100:02d}", "MMMM": when.strftime("%B"),
        "MMM": when.strftime("%b"), "MM": f"{when.month:02d}", "M": str(when.month),
        "dddd": when.strftime("%A"), "ddd": when.strftime("%a"), "DD": f"{when.day:02d}", "D": str(when.day),
        "HH": f"{when.hour:02d}", "H": str(when.hour), "hh": f"{hour12:02d}", "h": str(hour12),
        "mm": f"{when.minute:02d}", "m": str(when.minute), "ss": f"{when.second:02d}", "s": str(when.second),
        "A": "AM" if when.hour < 12 else "PM", "a": "am" if when.hour < 12 else "pm",
    }
    return _MOMENT.sub(lambda m: tokens[m.group(0)], fmt)


def fill_template(text: str, title: str, when: datetime | None = None) -> str:
    """Obsidian's core Templates placeholders: {{title}}, {{date}}, {{time}},
    and {{date:FORMAT}} / {{time:FORMAT}}."""
    when = when or datetime.now()

    def sub(match: re.Match[str]) -> str:
        name, fmt = match.group(1).lower(), match.group(2)
        if name == "title":
            return title
        return _moment(when, fmt.strip() if fmt else ("YYYY-MM-DD" if name == "date" else "HH:mm"))

    return re.sub(r"\{\{\s*(title|date|time)\s*(?::([^}]*))?\}\}", sub, text, flags=re.IGNORECASE)


def title_from_typed(text: str) -> str:
    """What the writer typed as the new scene's title. A file slug such as
    ``the-laptop`` or ``the_laptop.md`` becomes ``The Laptop``."""
    title = " ".join(str(text or "").split())
    slug = re.sub(r"\.md$", "", title, flags=re.IGNORECASE)
    if re.fullmatch(r"[a-z0-9]+(?:[-_][a-z0-9]+)+", slug):
        return " ".join(word.capitalize() for word in re.split(r"[-_]", slug))
    return title


def read_template(root: Path, template: str | None) -> tuple[dict[str, Any], str, str] | None:
    """The template's frontmatter, body and frontmatter text as written, or
    None when there is none."""
    rel = str(template or "").strip().strip("/")
    if not rel:
        return None
    path = (root / rel).resolve()
    if not path.is_relative_to(root.resolve()) or path.suffix.lower() != ".md" or not path.is_file():
        raise FileNotFoundError(f"{rel} is not a Markdown file in this book")
    from .scenes import frontmatter_text

    raw = read_repo_text(path)
    fm, body = split_frontmatter(raw)
    return dict(fm or {}), body, frontmatter_text(raw) or ""


def new_scene_text(cfg: Config, before: Path | None, following: Path | None, title: str, scene_number: int | None,
                   template: tuple[dict[str, Any], str, str] | None = None) -> str:
    """The new scene's file: frontmatter from its neighbours (and the template,
    when there is one), then its title."""
    near = before or following
    before_fm, _ = split_frontmatter(read_repo_text(near)) if near else ({}, "")
    fm: dict[str, Any] = {}
    if template is not None:
        fm = {k: (fill_template(v, title) if isinstance(v, str) else v) for k, v in template[0].items()}
    chapter = before_fm.get("chapter")
    if not cfg.chapter_per_file and chapter not in (None, ""):
        number = _number(chapter)
        fm["chapter"] = number if str(number) == chapter else chapter
    if scene_number is not None:
        fm["scene"] = scene_number
    fm["title"] = title
    if template is None:
        fm["status"] = "sketch"
    thread_key = cfg.story.thread_field
    thread = before_fm.get(thread_key) if before else None
    if isinstance(thread, str) and thread.strip():
        after_fm = split_frontmatter(read_repo_text(following))[0] if following else {}
        if following is None or after_fm.get(thread_key) == thread:
            fm[thread_key] = thread
    if template is None:
        block = yaml.safe_dump(fm, sort_keys=False, allow_unicode=True, width=1000).strip()
        return f"---\n{block}\n---\n\n# {title}\n"
    # The template's frontmatter as written (empty keys, comments, block
    # lists), with its placeholders filled and Proseview's fields set.
    from .scenes import update_frontmatter_scalar

    head = f"---\n{fill_template(template[2], title).strip(chr(10))}\n---\n" if template[2].strip() else ""
    for key in ("chapter", "scene", "title", thread_key):
        value = fm.get(key)
        if value not in (None, "") and (key == "title" or value != template[0].get(key)):
            head = update_frontmatter_scalar(head, key, str(value))
    body = template[1].lstrip("\n")
    # The first heading is the scene's title, unless the template names it.
    first = re.search(r"^# (.*)$", body, flags=re.MULTILINE)
    if first and not re.search(r"\{\{\s*title", first.group(1), flags=re.IGNORECASE):
        body = body[:first.start(1)] + title + body[first.end(1):]
    body = fill_template(body, title)
    if not first:
        body = f"# {title}\n\n{body}" if body.strip() else f"# {title}\n"
    return f"{head.rstrip(chr(10))}\n\n{body}"


def plan_scene(root: Path, cfg: Config, after: str, title: str, *, discuss_state: Any = None,
               group_runtime: Any = None, template: str | None = None) -> dict[str, Any]:
    """Create an empty scene titled *title* right after scene *after*.

    Renumbers the scenes after it in the same folder, carrying their data,
    without plain-text mention updates. Raises ValueError (NeedsNumbering)
    when *after* has no number, and FileNotFoundError when it is not a scene.
    """
    from .scene_order import apply_insert

    return apply_insert(root, cfg, after, title, discuss_state=discuss_state, group_runtime=group_runtime,
                        template=template)
