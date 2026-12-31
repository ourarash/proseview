"""Targeted changes to a Longform YAML list, with conflict checks on disk."""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass, replace
import hashlib
from itertools import takewhile
import json
from pathlib import Path
import re
import subprocess
import sys
from threading import RLock
import time
from typing import Callable

from ruamel.yaml import YAML
from ruamel.yaml.nodes import MappingNode, ScalarNode, SequenceNode

from .config import Config
from .longform import Draft, discover_drafts, flatten_scene_list, read_draft, unlisted_paths, untouched_chapter_assignments
from .repo import atomic_write_text, create_repository_entry, record_file_backup, resolve_visible_repository_path
from .scenes import extract_scene_text, prose_only, split_frontmatter

INDEX_LOCK = RLock()


class IndexConflict(RuntimeError):
    pass


class ObsidianRunning(IndexConflict):
    def __init__(self, status: bool | None) -> None:
        super().__init__("Quit Obsidian before continuing.")
        self.status = status


def obsidian_running() -> bool | None:
    """True/False when macOS can identify the running app, otherwise unknown."""
    if sys.platform != "darwin":
        return None
    script = 'ObjC.import("AppKit"); $.NSRunningApplication.runningApplicationsWithBundleIdentifier("md.obsidian").count > 0;'
    try:
        result = subprocess.run(["/usr/bin/osascript", "-l", "JavaScript", "-e", script],
                                capture_output=True, text=True, timeout=4)
    except (OSError, subprocess.SubprocessError):
        return None
    value = result.stdout.strip()
    return (value == "true") if result.returncode == 0 and value in {"true", "false"} else None


def require_quit(confirmed: bool) -> None:
    status = obsidian_running()
    if status is True or (status is None and not confirmed):
        raise ObsidianRunning(status)


def _revision(raw: str) -> str:
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _raw(draft: Draft) -> str:
    return draft.index.read_bytes().decode("utf-8")


@dataclass(frozen=True)
class _Row:
    name: str
    depth: int
    previous_depth: int
    prefix: str
    token: str
    tail: str
    leading: str = ""


def _children(node: SequenceNode, depth: int = 0):
    for value in node.value:
        if isinstance(value, SequenceNode) and not value.flow_style:
            yield from _children(value, depth + 1)
        elif isinstance(value, ScalarNode) and value.start_mark.line == value.end_mark.line:
            yield value, depth
        else:
            raise ValueError("This Longform list must use a block list with one scene per line.")


def _patch_list(raw: str, field: str, transform: Callable[[list[_Row], str], list[_Row]]) -> str:
    lines = raw.splitlines(keepends=True)
    if not lines or lines[0].strip().lstrip("\ufeff") != "---":
        raise ValueError("The Longform index needs YAML frontmatter.")
    end = next((i for i, line in enumerate(lines[1:], 1) if line.strip() == "---"), None)
    if end is None:
        raise ValueError("The Longform frontmatter has no closing delimiter.")
    composed = YAML(typ="base").compose("".join(lines[1:end]))
    if not isinstance(composed, MappingNode):
        raise ValueError("The Longform frontmatter must be a mapping.")
    longform = next((v for k, v in composed.value if k.value == "longform"), None)
    if not isinstance(longform, MappingNode) or longform.flow_style:
        raise ValueError("The Longform properties must use a block mapping to edit scenes.")
    pair = next(((k, v) for k, v in longform.value if k.value == field), None)
    newline = "\r\n" if lines[0].endswith("\r\n") else "\n"
    key_indent = longform.value[0][0].start_mark.column
    indent = key_indent + 2
    rows = []
    if pair is None:
        start = stop = longform.end_mark.line + 1
        heading = " " * key_indent + field + ":" + newline
    else:
        key, sequence = pair
        if not isinstance(sequence, SequenceNode) or (sequence.flow_style and sequence.value):
            raise ValueError(f"Longform {field} must use a block list before it can be edited.")
        if not sequence.value:
            start = key.start_mark.line + 1
            stop = start + 1
            line = lines[start]
            heading = (line[:sequence.start_mark.column].rstrip()
                       + line[sequence.end_mark.column:])
        else:
            previous_line = sequence.start_mark.line
            previous_depth = 0
            for node, depth in _children(sequence):
                number = node.start_mark.line + 1
                line = lines[number]
                prefix = line[:node.start_mark.column]
                if not re.fullmatch(r" *(?:- +)+", prefix) or number <= previous_line:
                    raise ValueError("This Longform list cannot be edited without changing its formatting.")
                if not rows:
                    start = number
                    if node.start_mark.line != sequence.start_mark.line:
                        raise ValueError("Use Longform's standard nested scene list layout.")
                    indent = len(prefix) - len(prefix.lstrip())
                rows.append(_Row(node.value, depth, previous_depth, prefix,
                                 line[node.start_mark.column:node.end_mark.column],
                                 line[node.end_mark.column:],
                                 "".join(lines[previous_line + 1:number]) if rows else ""))
                previous_depth, previous_line = depth, number
            stop = previous_line + 1
            heading = ""
    changed = transform(rows, newline)
    rendered = []
    previous_depth = 0
    for row in changed:
        prefix = row.prefix if row.prefix and row.previous_depth == previous_depth else ""
        if not prefix:
            prefix = " " * (indent + 2 * min(row.depth, previous_depth)) + "- " * (1 + max(0, row.depth - previous_depth))
        rendered.append(row.leading + prefix + row.token + row.tail)
        previous_depth = row.depth

    if not rendered and pair is not None:
        key, _ = pair
        start = key.start_mark.line + 1
        original_key = lines[start].rstrip("\r\n")
        if "#" in original_key:
            head, comment = original_key.split("#", 1)
            heading = head.rstrip() + " [] #" + comment + newline
        else:
            heading = original_key.rstrip() + " []" + newline
    updated = "".join(lines[:start]) + heading + "".join(rendered) + "".join(lines[stop:])
    normalized = updated.removeprefix("\ufeff").replace("\r\n", "\n")
    values, _ = split_frontmatter(normalized)
    longform_values = values.get("longform")
    check = longform_values.get(field) if isinstance(longform_values, dict) else None
    expected = [(row.name, row.depth) for row in changed]
    if not isinstance(check, list) or flatten_scene_list(check) != expected:
        raise ValueError("The edit would change Longform's scene structure; the index was left untouched.")
    return updated


def _new_row(name: str, depth: int, newline: str) -> _Row:
    return _Row(name, depth, 0, "", json.dumps(name, ensure_ascii=False), newline)


def _find(rows: list[_Row], name: str) -> int:
    matches = [index for index, row in enumerate(rows) if row.name == name]
    if len(matches) != 1:
        raise ValueError("The scene must occur exactly once in the Longform index.")
    return matches[0]


def _end(rows: list[_Row], index: int) -> int:
    return next((i for i in range(index + 1, len(rows)) if rows[i].depth <= rows[index].depth), len(rows))


def _edit(raw: str, action: str, name: str, target: str = "") -> str:
    def change(rows: list[_Row], newline: str) -> list[_Row]:
        if action in {"add", "ignore"}:
            if any(row.name == name for row in rows):
                return rows
            if target:
                at = _find(rows, target)
                next_is_child = at + 1 < len(rows) and rows[at + 1].depth > rows[at].depth
                depth = rows[at].depth + int(not rows[at].depth and any(row.depth for row in rows))
                insert = at + 1 if next_is_child and not rows[at].depth else _end(rows, at)
            else:
                insert = len(rows)
                depth = max(1, rows[-1].depth) if any(row.depth for row in rows) else 0
            return [*rows[:insert], _new_row(name, depth, newline), *rows[insert:]]
        at = _find(rows, name)
        current = rows[at]
        if action == "rename":
            if any(row.name == target for row in rows):
                raise ValueError("The new name already occurs in the Longform index.")
            token = json.dumps(target, ensure_ascii=False)
            if current.token.startswith("'"):
                token = "'" + target.replace("'", "''") + "'"
            elif (not current.token.startswith('"') and re.fullmatch(r"[^\W\d][\w .,'()/-]*", target)
                  and target.casefold() not in {"true", "false", "null", "yes", "no", "on", "off"}):
                token = target
            return [*rows[:at], replace(current, name=target, token=token), *rows[at + 1:]]
        stop = _end(rows, at)
        remaining = rows[:at] + rows[stop:]
        if action == "delete":
            if stop != at + 1:
                raise ValueError("Move this scene’s nested scenes in Outline before deleting it.")
            if any(row.depth for row in rows) and not any(row.depth for row in remaining):
                raise ValueError("Removing the last nested scene would collapse the chapter layout.")
            if current.leading and at < len(remaining):
                remaining[at] = replace(remaining[at], leading=current.leading + remaining[at].leading)
            return remaining
        if action not in {"move", "move_into_chapter"}:
            raise ValueError("Unknown Longform index action.")
        if action == "move_into_chapter":
            if not target or not any(row.depth for row in rows):
                raise ValueError("Choose a chapter in a Longform draft that uses nested scenes.")
            chapter = _find(remaining, target)
            if remaining[chapter].depth != 0:
                raise ValueError("Choose a top-level chapter to move into.")
            insert, depth = chapter + 1, 1
        elif target:
            destination = _find(remaining, target)
            insert = _end(remaining, destination)
            depth = remaining[destination].depth
        else:
            insert = depth = 0
        moved = []
        for row in rows[at:stop]:
            new_depth = row.depth - current.depth + depth
            moved.append(replace(row, depth=new_depth, prefix=row.prefix if new_depth == row.depth else ""))
        result = remaining[:insert] + moved + remaining[insert:]
        if any(row.depth for row in rows) != any(row.depth for row in result):
            raise ValueError("This move would change whether indentation defines chapters in this book.")
        return result

    return _patch_list(raw, "ignoredFiles" if action == "ignore" else "scenes", change)


def describe(root: Path, cfg: Config) -> dict:
    draft = read_draft(root, cfg.longform_index)
    raw = _raw(draft)
    indexed = []
    order = draft.order()
    nested = any(depth for _, depth in order)
    for name, depth in order:
        path = draft.folder / f"{name}.md"
        exists = path.is_file() and not path.is_symlink()
        divider = False
        if exists and nested and depth == 0:
            try:
                _, body = split_frontmatter(path.read_text(encoding="utf-8-sig"))
                divider = not prose_only(extract_scene_text(body)).strip()
            except (OSError, UnicodeError):
                pass
        indexed.append({"name": name, "depth": depth, "exists": exists, "divider": divider,
                        "path": path.relative_to(root.resolve()).as_posix()})
    return {"revision": _revision(raw), "indexed": indexed,
            "unlisted": [{"name": p.stem, "path": p.relative_to(root).as_posix()} for p in unlisted_paths(draft)]}


def _before(draft: Draft, expected: str = "") -> str:
    raw = _raw(draft)
    if expected and expected != _revision(raw):
        raise IndexConflict("The Longform index changed. Reload the scene list and try again.")
    return raw


def _check_chapter_assignments(root: Path, cfg: Config, raw: str, updated: str,
                               action: str, name: str, target: str) -> None:
    before = read_draft(root, cfg.longform_index, source=raw)
    after = read_draft(root, cfg.longform_index, source=updated)
    touched = {name}
    rename = (name, target) if action == "rename" else None
    if rename:
        touched.add(target)
    if action in {"move", "move_into_chapter"}:
        order = before.order()
        position = next(i for i, (scene, _) in enumerate(order) if scene == name)
        depth = order[position][1]
        touched.update(child for child, _ in takewhile(lambda row: row[1] > depth, order[position + 1:]))
    chapter_per_file = cfg.chapter_per_file
    current = untouched_chapter_assignments(root, before, touched, chapter_per_file=chapter_per_file)
    proposed = untouched_chapter_assignments(root, after, touched, chapter_per_file=chapter_per_file, rename=rename)
    for scene in sorted(current.keys() | proposed.keys()):
        if current.get(scene) != proposed.get(scene):
            raise ValueError(f'This edit would change the chapter assignment of "{scene}". The index was left untouched.')


def _commit(root: Path, cfg: Config, draft: Draft, raw: str, updated: str, *,
            action: str, name: str, target: str = "") -> None:
    if updated == raw:
        return
    if action != "ignore":
        _check_chapter_assignments(root, cfg, raw, updated, action, name, target)
    record_file_backup(root, draft.index, raw, "Longform scene index")
    if _raw(draft) != raw:
        raise IndexConflict("The Longform index changed. Reload the scene list and try again.")
    atomic_write_text(draft.index, updated)


def edit_index(root: Path, cfg: Config, action: str, name: str, target: str, expected: str) -> None:
    if action not in {"move", "move_into_chapter", "add", "ignore"} or not expected:
        raise ValueError("Reload the scene list before editing the Longform index.")
    with INDEX_LOCK:
        draft = read_draft(root, cfg.longform_index)
        if action in {"add", "ignore"} and name not in {path.stem for path in unlisted_paths(draft)}:
            raise ValueError("Choose an unlisted Markdown file.")
        raw = _before(draft, expected)
        updated = _edit(raw, action, name, target)
        _commit(root, cfg, draft, raw, updated, action=action, name=name, target=target)


@contextmanager
def before_file_change(root: Path, cfg: Config, relative: str, action: str, *,
                       target: str = "", confirmed: bool = False, expected: str = ""):
    """Patch the active index before a rename/trash, then roll back on file failure."""
    if not cfg.longform_index:
        yield
        return
    path = resolve_visible_repository_path(root, relative)
    with INDEX_LOCK:
        draft = read_draft(root, cfg.longform_index)
        if path == draft.index or (path.is_dir() and (draft.index.is_relative_to(path) or draft.folder.is_relative_to(path))):
            raise ValueError("Change the selected Longform draft before moving its index or scene folder.")
        if path.parent != draft.folder or path.suffix != ".md":
            yield
            return
        # A second index may also point at this file. Leave that shared scene
        # intact until the writer moves it out of the other draft.
        drafts, _ = discover_drafts(root)
        if any(other.index != draft.index and other.folder == draft.folder and
               path.stem in {name for name, _ in other.order()} for other in drafts):
            raise ValueError("This file is also in another Longform draft. Remove it from that draft first.")
        if path.stem not in {name for name, _ in draft.order()}:
            yield
            return
        require_quit(confirmed)
        raw = _before(draft, expected)
        updated = _edit(raw, action, path.stem, target)
        _commit(root, cfg, draft, raw, updated, action=action, name=path.stem, target=target)
        try:
            yield
        except Exception:
            if _raw(draft) == updated:
                atomic_write_text(draft.index, raw)
            else:
                raise IndexConflict("The scene file operation failed and the index changed externally. Review the current scene list.") from None
            raise


def _refresh_new_scene(draft: Draft, raw: str, name: str) -> None:
    """Repeat the metadata notification if Longform suppressed its next event.

    Longform's file-created handler can mark its own index event to ignore
    even when its write leaves the index unchanged. Change only the new
    entry's quoting so Obsidian sees a second, equivalent metadata update.
    """
    def alternative_quote(rows: list[_Row], _newline: str) -> list[_Row]:
        index = _find(rows, name)
        row = rows[index]
        return [*rows[:index], replace(row, token="'" + name.replace("'", "''") + "'"), *rows[index + 1:]]

    time.sleep(0.6)
    with INDEX_LOCK:
        if _raw(draft) == raw:
            renewed = _patch_list(raw, "scenes", alternative_quote)
            if renewed != raw and _raw(draft) == raw:
                atomic_write_text(draft.index, renewed)


def create_scene(root: Path, cfg: Config, name: str, *, after: str = "", expected: str = "",
                 template: str | None = None) -> dict:
    from .repo import atomic_write_text
    from .scene_plan import new_scene_text, read_template, title_from_typed

    filled = read_template(root, template)
    with INDEX_LOCK:
        draft = read_draft(root, cfg.longform_index)
        raw = _before(draft, expected)
        parent = draft.folder.relative_to(root.resolve()).as_posix()
        relative = create_repository_entry(root, cfg, "" if parent == "." else parent, name, "file")
        if filled is not None:
            title = title_from_typed(str(name).removesuffix(".md"))
            atomic_write_text(root / relative, new_scene_text(cfg, None, None, title, None, filled))
    # Obsidian can deliver the index event before its vault watcher recognizes
    # the new file. Leave the file visible on disk before publishing its entry.
    running = obsidian_running()
    if running is not False:
        time.sleep(1)
    stem = Path(relative).stem
    try:
        with INDEX_LOCK:
            if not (root / relative).is_file():
                raise IndexConflict("The scene file was moved before it could be indexed.")
            updated = _edit(raw, "add", stem, Path(after).stem if after else "")
            _commit(root, cfg, draft, raw, updated, action="add", name=stem)
    except (OSError, ValueError, IndexConflict) as exc:
        return {"path": relative, "unlisted": True, "warning": f"Scene saved. Add it to the index from Outline. {exc}"}
    if running is True:
        try:
            _refresh_new_scene(draft, updated, stem)
        except (OSError, ValueError):
            # The entry is already saved. A new external edit belongs to
            # the writer and the watcher will load it.
            pass
    return {"path": relative, "scene_path": Path(relative).name}
