"""Read Longform drafts without changing the vault."""
from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from functools import lru_cache
import os
from pathlib import Path
import re

from .repo import CONTEXT_SKIP_DIRS, read_repo_text, resolve_visible_repository_path
from .scenes import SpineScene, _is_scene, extract_scene_text, prose_only, split_frontmatter


@dataclass(frozen=True)
class Draft:
    index: Path
    folder: Path
    title: str
    draft_title: str
    format: str
    scenes: list
    ignored: tuple[str, ...]

    def order(self) -> list[tuple[str, int]]:
        return flatten_scene_list(self.scenes)


def flatten_scene_list(items: list, depth: int = 0) -> list[tuple[str, int]]:
    result = []
    for item in items:
        if isinstance(item, list):
            result.extend(flatten_scene_list(item, depth + 1))
        else:
            result.append((item, depth))
    return result


def markdown_files(root: Path):
    skipped = CONTEXT_SKIP_DIRS | {"node_modules", "exports"}
    for directory, dirs, files in os.walk(root):
        dirs[:] = sorted(name for name in dirs if not name.startswith(".") and name not in skipped
                         and not (Path(directory) / name).is_symlink())
        for name in sorted(files):
            if not name.startswith(".") and name.lower().endswith(".md"):
                path = Path(directory) / name
                if not path.is_symlink():
                    yield path


@lru_cache(maxsize=8192)
def _draft_header(path: Path, mtime: int, size: int) -> dict | None:
    with path.open("rb") as stream:
        if stream.readline(8).strip().removeprefix(b"\xef\xbb\xbf") != b"---":
            return None
        header = [b"---\n"]
        remaining = 256 * 1024
        while remaining > 0:
            line = stream.readline(remaining)
            if not line:
                break
            header.append(line)
            remaining -= len(line)
            if line.strip() == b"---":
                contents = b"".join(header)
                if b"longform" not in contents:
                    return None
                raw = contents.decode("utf-8").replace("\r\n", "\n")
                fields, _ = split_frontmatter(raw)
                return fields if "longform" in fields else None
    return None


def _valid_scenes(items: object) -> bool:
    return isinstance(items, list) and all(
        _valid_scenes(item) if isinstance(item, list)
        else isinstance(item, str) and bool(item.strip())
        and "/" not in item and "\\" not in item and not item.startswith(".")
        for item in items
    )


def read_draft(root: Path, relative: str, *, source: str | None = None) -> Draft:
    resolved = resolve_visible_repository_path(root, relative)
    if resolved.suffix.lower() != ".md" or not resolved.is_file():
        raise ValueError(f"Longform index is missing: {relative}")
    if source is None:
        info = resolved.stat()
        fields = _draft_header(resolved, info.st_mtime_ns, info.st_size)
    else:
        fields, _ = split_frontmatter(source.removeprefix("\ufeff").replace("\r\n", "\n"))
    options = fields.get("longform") if fields else None
    if not isinstance(options, dict) or options.get("format") not in {"single", "scenes"}:
        raise ValueError(f"Invalid Longform index: {relative}")
    fmt = options["format"]
    folder_setting = str(options.get("sceneFolder") or "/").strip("/")
    folder = resolved.parent / folder_setting
    key = folder.relative_to(root.resolve()).as_posix()
    folder = resolve_visible_repository_path(root, key)
    if fmt == "scenes" and not folder.is_dir():
        raise ValueError(f"Longform scene folder is missing: {key}")
    scenes = options.get("scenes", []) if fmt == "scenes" else []
    ignored = options.get("ignoredFiles", []) if fmt == "scenes" else []
    if not _valid_scenes(scenes) or not isinstance(ignored, list) or not all(isinstance(x, str) for x in ignored):
        raise ValueError(f"Invalid scene list in Longform index: {relative}")
    return Draft(resolved, folder, str(options.get("title") or resolved.stem),
                 str(options.get("draftTitle") or ""), fmt, scenes, tuple(ignored))


def discover_drafts(root: Path, paths=None) -> tuple[list[Draft], list[str]]:
    root = root.resolve()
    drafts = []
    errors = []
    for path in markdown_files(root) if paths is None else paths:
        try:
            info = path.stat()
            if _draft_header(path, info.st_mtime_ns, info.st_size) is not None:
                try:
                    drafts.append(read_draft(root, path.relative_to(root).as_posix()))
                except ValueError as exc:
                    errors.append(str(exc))
        except (OSError, UnicodeError):
            continue
    return drafts, errors


def index_spine(root: Path, draft: Draft, *, chapter_per_file: bool = False) -> list[SpineScene]:
    """Follow Longform's list, using top-level parents as chapters for indented drafts."""
    return [scene for _, scene in _index_entries(root, draft, chapter_per_file=chapter_per_file)]


def _index_entries(root: Path, draft: Draft, *, chapter_per_file: bool,
                   rename: tuple[str, str] | None = None) -> Iterator[tuple[str, SpineScene]]:
    root = root.resolve()
    order = draft.order()
    has_nesting = any(depth > 0 for _, depth in order)
    book_index = 0
    last_group = None
    chapter_id = ""
    parent = ""
    seen = set()
    for name, depth in order:
        if depth == 0 or not parent:
            parent = name
        path = draft.folder / f"{name}.md"
        source = draft.folder / f"{rename[0]}.md" if rename and name == rename[1] else path
        if path == draft.index or source.is_symlink() or path in seen or not source.is_file():
            continue
        try:
            raw = read_repo_text(source)
        except FileNotFoundError:
            continue
        seen.add(path)
        fields, body = split_frontmatter(raw)
        if not _is_scene(fields):
            continue
        explicit = str(fields.get("chapter") or "").strip()
        named = explicit or (parent if has_nesting else name if chapter_per_file else draft.title)
        chapter_scope = parent if has_nesting else name if chapter_per_file else ""
        group = (chapter_scope, named)
        if group != last_group:
            chapter_id = path.relative_to(root).as_posix()
            last_group = group
        if has_nesting and depth == 0 and not prose_only(extract_scene_text(body)).strip():
            continue
        yield chapter_scope, SpineScene(path, chapter_id, named, draft.folder.name, "", book_index, fields, body, raw)
        book_index += 1


def untouched_chapter_assignments(root: Path, draft: Draft, touched: set[str], *, chapter_per_file: bool,
                                  rename: tuple[str, str] | None = None) -> dict[str, tuple[str, str, str]]:
    """Identify chapters by scope, title and their first untouched scene."""
    assignments = {}
    first_untouched = {}
    for scope, scene in _index_entries(root, draft, chapter_per_file=chapter_per_file, rename=rename):
        name = scene.path.stem
        if name in touched:
            continue
        title = scene.chapter_title
        if rename and scope == rename[1]:
            scope = rename[0]
            if not str(scene.frontmatter.get("chapter") or "").strip():
                title = scope
        # A chapter ID can change when its first scene moves or is renamed.
        # Compare the group of untouched scenes using a stable member instead.
        first = first_untouched.setdefault(scene.chapter_id, name)
        assignments[name] = (scope, title, first)
    return assignments


def unlisted_paths(draft: Draft) -> list[Path]:
    listed = {name for name, _ in draft.order()}
    patterns = [
        re.compile("^" + "".join(".*" if char == "*" else "." if char == "?" else re.escape(char)
                                 for char in pattern) + "$")
        for pattern in draft.ignored if pattern
    ]
    return sorted(path for path in draft.folder.glob("*.md")
                  if path.is_file() and not path.is_symlink() and not path.name.startswith(".")
                  and path != draft.index and path.stem not in listed
                  and not any(pattern.match(path.stem) for pattern in patterns))
