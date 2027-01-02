"""Add a scene after another one in a folder book, renumbering what follows.

A folder book keeps its order in its file names (``03-shadis-friends.md``).
A scene added after ``03-…`` takes number 04, and the numbered scenes after it
in the same chapter folder move up by one until a gap absorbs the shift.
Nothing outside that folder is renamed. Unnumbered files are left alone: they
already sort after the numbered ones.

A scene cannot go after an unnumbered file, since no name puts it there. The
writer can number the chapter first, in its current order, as part of the same
change (``number_chapter``).

Every rename carries what Proseview keeps by scene path (:func:`carry_renames`),
rewrites wikilinks to the renamed files, and, when the writer ticks them,
plain-text mentions of the old names elsewhere in the book. The preview lists
every change with file hashes; applying refuses when any of them changed since.
One undo record reverses the whole change.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import time
import uuid
from pathlib import Path
from typing import Any, Iterable

from .config import Config
from .repo import _move_backups, atomic_write_text, read_repo_text, record_file_backup
from .scene_plan import MAX_TITLE, new_scene_text, read_template, scene_slug, title_from_typed
from .scenes import SCENE_TEMPLATE, load_spine, natural_path_key, resolve_manuscript_dir, split_frontmatter

NUMBER_RE = re.compile(r"^(\d+)(.*)$")
# 2026-01-01-note.md is dated, not scene 2026.
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}(?!\d)")
_LINK_SPAN_RE = re.compile(r"!?\[\[[^\[\]\n]+?\]\]")
_TEXT_SUFFIXES = {".md", ".markdown", ".txt", ".yaml", ".yml"}
UNDO_KEEP = 10


class Conflict(RuntimeError):
    """A file changed between the preview and the change."""


class NeedsNumbering(ValueError):
    """The scene has no number, so nothing can be placed right after it."""


def _hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _number_of(name: str) -> tuple[int, str, str] | None:
    """``04-x.md`` → ``(4, "04", "-x.md")``."""
    match = None if _DATE_RE.match(name) else NUMBER_RE.match(name)
    return (int(match.group(1)), match.group(1), match.group(2)) if match else None


def _fm_scene(raw: str) -> Any:
    value = split_frontmatter(raw)[0].get("scene")
    if isinstance(value, str) and value.strip().isdigit():
        return int(value.strip())
    return value if isinstance(value, int) and not isinstance(value, bool) else None


# ── the plan ────────────────────────────────────────────────────────────────


def plan_insert(root: Path, cfg: Config, after: str, title: str, *, number_chapter: bool = False,
                number: int | None = None, template: str | None = None) -> dict[str, Any]:
    """Work out the renames and the new file for a scene after *after*.

    *after* is a scene path as the page knows it (``ch08/03-shadis-friends.md``),
    or a chapter folder with no scenes yet, ending in ``/`` (``ch10/``).
    *number* puts the new scene at that number in *after*'s chapter instead
    (1 to the last number + 1). *template* is a Markdown file of the book the
    new scene starts from. Writes nothing. Raises NeedsNumbering when *after*
    has no number and *number_chapter* is false.
    """
    title = title_from_typed(title)
    if not title:
        raise ValueError("Give the new scene a title")
    if len(title) > MAX_TITLE:
        raise ValueError(f"Keep the title under {MAX_TITLE} characters")
    root = root.resolve()
    manuscript = resolve_manuscript_dir(root, cfg.manuscript_subdir).resolve()
    spine = load_spine(root, cfg)
    scenes = [entry.path for entry in spine]
    by_key = {p.relative_to(manuscript).as_posix(): p for p in scenes}
    key = str(after or "").strip()
    empty = key.endswith("/")
    if empty:
        folder = (manuscript / key).resolve()
        if not folder.is_dir() or not folder.is_relative_to(manuscript) or any(p.parent == folder for p in scenes):
            raise FileNotFoundError("That folder is not an empty chapter of the manuscript")
        before, siblings, index, following = None, [], -1, None
    else:
        before = by_key.get(key)
        if before is None:
            raise FileNotFoundError("That scene is no longer in the manuscript")
        folder = before.parent
        siblings = [p for p in scenes if p.parent == folder]
        index = siblings.index(before)
        following = siblings[index + 1] if index + 1 < len(siblings) else None
    chapter = folder.relative_to(manuscript).as_posix() if folder != manuscript else ""
    where = chapter or cfg.manuscript_subdir
    slug = scene_slug(title)
    numbered = _number_of(before.name) if before else (0, "00", "") if empty else None

    # (path or None for the new scene, new name), in the chapter's order.
    order: list[tuple[Path | None, str]]
    if numbered is None and not number_chapter:
        raise NeedsNumbering(f"{where} has unnumbered scenes, so a scene can't go after {before.name}.")
    if numbered is None or number_chapter:
        count = len(siblings) + 1
        widths = [len(n[1]) for n in (_number_of(p.name) for p in siblings) if n]
        width = max([2, len(str(count)), *widths])
        rows: list[Path | None] = [*siblings[:index + 1], None, *siblings[index + 1:]]
        order = []
        for number, path in enumerate(rows, 1):
            if path is None:
                order.append((None, f"{number:0{width}d}-{slug}.md"))
                continue
            own = _number_of(path.name)
            rest = own[2] if own else "-" + path.name
            order.append((path, f"{number:0{width}d}{rest}"))
        new_number = index + 2
    else:
        own_number, digits, _ = numbered
        width = len(digits)
        current = own_number + 1
        pos = index + 1
        if number is not None and number != current:
            last = max((n[0] for n in (_number_of(p.name) for p in siblings) if n), default=0)
            if not 1 <= number <= last + 1:
                raise ValueError(f"Pick a number from {1:0{width}d} to {last + 1:0{width}d}.")
            current = number
            counted = [p for p in siblings if _number_of(p.name)]
            pos = next((i for i, p in enumerate(siblings) if (_number_of(p.name) or (0,))[0] >= number),
                       siblings.index(counted[-1]) + 1 if counted else 0)
            before = siblings[pos - 1] if pos else None
            following = siblings[pos] if pos < len(siblings) else None
        index = pos - 1
        new_number = current
        order = [(p, p.name) for p in siblings[:pos]]
        order.append((None, f"{current:0{width}d}-{slug}.md"))
        shifting = True
        for path in siblings[pos:]:
            own = _number_of(path.name)
            if shifting and own and own[0] <= current:
                current += 1
                order.append((path, f"{current:0{len(own[1])}d}{own[2]}"))
            else:
                shifting = False
                order.append((path, path.name))

    renames = [(path, folder / name) for path, name in order if path is not None and path.name != name]
    new_name = next(name for path, name in order if path is None)
    new_file = folder / new_name
    sources = {old for old, _ in renames}
    for target in [new for _, new in renames] + [new_file]:
        if (target.exists() or target.is_symlink()) and target not in sources:
            raise FileExistsError(f"{target.relative_to(root).as_posix()} already exists"
                                  + (" as a broken link. Remove it first." if not target.exists() else ""))
    names = [name for _, name in order]
    if len(set(n.casefold() for n in names)) != len(names):
        raise ValueError("Two scenes in this chapter would get the same name. Rename one first.")
    key = natural_path_key if cfg.natural_scene_order else Path
    if sorted(names, key=lambda n: key(Path(n))) != names:
        raise ValueError("The new names would not keep this chapter's order. Turn on natural_sort, or rename by hand.")

    # A scene: number equal to the file's number moves with it.
    scene_fix: dict[Path, tuple[int, int]] = {}
    for old, new in renames:
        own, mine = _number_of(old.name), _number_of(new.name)
        if own and mine and _fm_scene(read_repo_text(old)) == own[0]:
            scene_fix[old] = (own[0], mine[0])
    def consistent(path: Path | None) -> bool:
        own = _number_of(path.name) if path else None
        return bool(own) and _fm_scene(read_repo_text(path)) == own[0]

    before_scene = _fm_scene(read_repo_text(before)) if before else None
    if number_chapter or numbered is None:
        use_number = before_scene is not None and before_scene == index + 1
    else:
        use_number = consistent(before) or (before is None and consistent(following))
    if use_number:
        scene_number = new_number
    elif following is None and isinstance(before_scene, int):
        scene_number = before_scene + 1
    else:
        scene_number = None
    text = new_scene_text(cfg, before, following, title, scene_number, read_template(root, template))
    if empty:
        text = _first_scene_fields(text, spine, folder)
    return {
        "root": root, "manuscript": manuscript, "folder": folder, "chapter": where,
        "chapter_title": next((e.chapter_title for e in spine if e.path.parent == folder), "") or where,
        "new_number": new_number, "width": width if (numbered is not None or empty) and not number_chapter else 0,
        "order": order, "before": before, "title": title, "renames": renames,
        "new_file": new_file, "new_text": text, "scene_fix": scene_fix,
        "titles": {e.path: _title_of(e.frontmatter) for e in spine if e.path.parent == folder},
    }


def _first_scene_fields(text: str, spine: list[Any], folder: Path) -> str:
    """The first scene of an empty chapter: chapter: and scene: as the
    chapter before it has them (chapter: 9 in ch09 → chapter: 10 in ch10)."""
    from .scenes import update_frontmatter_scalar

    own = _chapter_number(folder.name)
    if own is None:
        return text
    earlier = [e for e in spine if e.path.parent.parent == folder.parent
               and (_chapter_number(e.path.parent.name) or ("", "0", ""))[0] == own[0]
               and int((_chapter_number(e.path.parent.name) or ("", "0", ""))[1]) < int(own[1])]
    if not earlier:
        return text
    previous = max(earlier, key=lambda e: int(_chapter_number(e.path.parent.name)[1])).path.parent
    first = next(e for e in spine if e.path.parent == previous)
    chapter = str(first.frontmatter.get("chapter", "")).strip()
    if chapter.isdigit() and int(chapter) == int(_chapter_number(previous.name)[1]):
        text = update_frontmatter_scalar(text, "chapter", str(int(own[1])))
    if _fm_scene(read_repo_text(first.path)) is not None:
        text = update_frontmatter_scalar(text, "scene", "1")
    return text


def _chapter_folders(root: Path, manuscript: Path, spine: list[Any]) -> list[Path]:
    """Chapter folders: those with scenes, and numbered ones with none yet."""
    folders: list[Path] = []
    for entry in spine:
        if entry.path.parent != manuscript and entry.path.parent not in folders:
            folders.append(entry.path.parent)
    for parent in {manuscript, *(f.parent for f in folders)}:
        for child in sorted(parent.iterdir()) if parent.is_dir() else []:
            if (child.is_dir() and not child.name.startswith(".") and child not in folders
                    and _chapter_number(child.name) and child.resolve().is_relative_to(manuscript)):
                folders.append(child)
    return folders


def _title_of(frontmatter: dict[str, Any]) -> str:
    value = frontmatter.get("title")
    return " ".join(str(value).split()) if isinstance(value, (str, int, float)) and str(value).strip() else ""


# ── text edits: wikilinks, plain mentions, scene: numbers ───────────────────


def _text_files(root: Path) -> list[Path]:
    from .obsidian import build_vault_index

    return [root / rel for rel in build_vault_index(root)["files"] if Path(rel).suffix.lower() in _TEXT_SUFFIXES]


def _frontmatter_end(lines: list[str]) -> int:
    """Index of the closing ``---`` line, or 0 when there is no frontmatter."""
    if not lines or lines[0].strip() != "---":
        return 0
    for i in range(1, len(lines)):
        if lines[i].strip() in {"---", "..."}:
            return i
    return 0


def _mention_pattern(stems: Iterable[str]) -> re.Pattern[str]:
    # A plain word such as "epilogue" is a mention only as "epilogue.md";
    # "04-the-party" is one anywhere.
    # A number alone ("02" for 02.md) is a mention only as "02.md" or in a path.
    alternatives = "|".join(re.escape(s) + ("" if re.search(r"[\d_\-.]", s) and not s.isdigit() else r"(?=\.md)")
                            for s in sorted(stems, key=len, reverse=True))
    # Not when another extension follows: 04-the-letter.png is another file.
    # Also Proseview's own scene URLs: #/scene/ch08%2F04-the-party.md.
    return re.compile(r"(?:(?<![\w.\-/])|(?<=#/scene/))((?:[\w.\-]+?(?:/|%2F))*?)(" + alternatives
                      + r")(?![\w\-])(?!\.(?!md\b)\w)")


def _rewrite_mentions(line: str, pattern: re.Pattern[str], stems: dict[str, str], dirs: tuple[str, ...]) -> tuple[str, int]:
    """Replace old file stems outside wikilinks; a path into another folder stays."""
    count = 0

    def sub(match: re.Match[str]) -> str:
        nonlocal count
        prefix = match.group(1)
        path = prefix.replace("%2F", "/")
        if prefix and not any(path == d + "/" or path.endswith("/" + d + "/") for d in dirs):
            return match.group(0)
        count += 1
        return prefix + stems[match.group(2)]

    out, last = [], 0
    for span in _LINK_SPAN_RE.finditer(line):
        out.append(pattern.sub(sub, line[last:span.start()]))
        out.append(span.group(0))
        last = span.end()
    out.append(pattern.sub(sub, line[last:]))
    return "".join(out), count


def _short_pattern(dirs: Iterable[str]) -> re.Pattern[str]:
    """``ch08/04`` and ``ch08/04-08``: a chapter folder and scene numbers with
    nothing after them (``ch08/04-the-laptop`` is a full name)."""
    folders = "|".join(re.escape(d) for d in sorted(dirs, key=len, reverse=True))
    return re.compile(r"(?<![\w.\-/])(" + folders + r")/(\d+)(?:-(\d+))?(?![\w\-/])(?!\.\w)")


def _shift_short(line: str, pattern: re.Pattern[str], numbers: dict[int, int], gone: int | None) -> tuple[str, int]:
    """Renumber short references as the files are renumbered. Numbers with no
    file stay. A range ending on a deleted scene ends one earlier."""
    count = 0

    def sub(match: re.Match[str]) -> str:
        nonlocal count
        first, last = match.group(2), match.group(3)
        new_first = numbers.get(int(first), int(first))
        if last is None:
            if new_first == int(first):
                return match.group(0)
            count += 1
            return f"{match.group(1)}/{new_first:0{len(first)}d}"
        new_last = int(last) - 1 if gone is not None and int(last) == gone else numbers.get(int(last), int(last))
        if (new_first, new_last) == (int(first), int(last)):
            return match.group(0)
        count += 1
        if new_first >= new_last:
            return f"{match.group(1)}/{new_first:0{len(first)}d}"
        return f"{match.group(1)}/{new_first:0{len(first)}d}-{new_last:0{len(last)}d}"

    out, last_end = [], 0
    for span in _LINK_SPAN_RE.finditer(line):
        out.append(pattern.sub(sub, line[last_end:span.start()]))
        out.append(span.group(0))
        last_end = span.end()
    out.append(pattern.sub(sub, line[last_end:]))
    return "".join(out), count


def _fix_scene_number(text: str, old: int, new: int) -> str:
    lines = text.split("\n")
    end = _frontmatter_end(lines)
    for i in range(1, end):
        match = re.match(r"^(scene:\s*)(['\"]?)(\d+)(\2\s*(?:#.*)?)$", lines[i])
        if match and int(match.group(3)) == old:
            digits = f"{new:0{len(match.group(3))}d}"
            lines[i] = match.group(1) + match.group(2) + digits + match.group(4)
            break
    return "\n".join(lines)


def plan_text_edits(plan: dict[str, Any]) -> list[dict[str, Any]]:
    """Per file: its text with links, mentions and scene: numbers updated.

    Each entry has ``path`` (repository-relative, before the renames),
    ``before``, ``links`` (wikilinks rewritten), ``mentions`` (plain-text
    matches, each ``{"line", "text"}``), ``with_mentions`` and
    ``without_mentions`` (the two possible results), and ``scene`` (old, new).
    Plans' ``scenes:`` entries are mentions like any other.
    """
    from .obsidian import plan_link_renames_many

    root: Path = plan["root"]
    renames = plan["renames"]
    rel = {old: old.relative_to(root).as_posix() for old, _ in renames}
    mapping = {rel[old]: new.relative_to(root).as_posix() for old, new in renames}
    links = {c["path"]: c for c in plan_link_renames_many(root, mapping)} if mapping else {}
    stems = {old.stem: new.stem for old, new in renames}
    folder_rel = plan["folder"].relative_to(root).as_posix()
    chapter_rel = (plan["folder"].relative_to(plan["manuscript"]).as_posix()
                   if plan["folder"].is_relative_to(plan["manuscript"]) else "")
    dirs = tuple(d for d in {folder_rel, chapter_rel} if d and d != ".")
    skip = {root / x for x in plan.get("skip", ())}
    only = plan.get("only")
    pattern = _mention_pattern(stems) if stems else None
    # Short references (ch08/04, ch08/04-08) to the renumbered folder.
    numbers = {}
    for old, new in renames:
        own, mine = _number_of(old.name), _number_of(new.name)
        if old.parent == plan["folder"] and own and mine and own[0] != mine[0]:
            numbers[own[0]] = mine[0]
    gone = plan.get("gone")
    short = _short_pattern(dirs) if dirs and (numbers or gone is not None) else None
    edits = []
    for path in _text_files(root):
        if path in skip:
            continue
        path_rel = path.relative_to(root).as_posix()
        if only is not None and path_rel not in only:
            continue
        fix = plan["scene_fix"].get(path)
        link = links.get(path_rel)
        try:
            original = read_repo_text(path)
        except (OSError, UnicodeError):
            continue
        if pattern is None and not fix:
            continue
        if (pattern is not None and not link and not fix and not pattern.search(original)
                and not (short and short.search(original))):
            continue
        linked = link["updated"] if link else original
        lines = linked.split("\n")
        mentions = []
        updated_lines = list(lines)
        if pattern is not None:
            for i, line in enumerate(lines):
                new_line, count = _rewrite_mentions(line, pattern, stems, dirs)
                if short is not None:
                    new_line, shifted = _shift_short(new_line, short, numbers, gone)
                    count += shifted
                if count:
                    updated_lines[i] = new_line
                    mentions.append({"line": i + 1, "text": line.strip()[:160], "count": count})
        with_mentions = "\n".join(updated_lines)
        # Unticked, the writer's text stays as it is; only the scene: number
        # shown on the rename row changes.
        without = original
        if fix:
            with_mentions = _fix_scene_number(with_mentions, *fix)
            without = _fix_scene_number(without, *fix)
        if with_mentions == original:
            continue
        edits.append({
            "path": path_rel, "before": original, "links": link["count"] if link else 0,
            "mentions": mentions, "with_mentions": with_mentions, "without_mentions": without,
            "scene": list(fix) if fix else None,
        })
    return edits


# ── carrying Proseview's own per-scene data ─────────────────────────────────


def _remap(value: Any, mapping: dict[str, str]) -> tuple[Any, int]:
    """Replace every string (and key) that is an old path, or ``kind:old path``.

    The count is how many different old paths were found.
    """
    hit: set[str] = set()

    def one(text: str) -> str:
        if text in mapping:
            hit.add(text)
            return mapping[text]
        head, sep, tail = text.partition(":")
        if sep and tail in mapping and "/" not in head:
            hit.add(tail)
            return head + sep + mapping[tail]
        return text

    def walk(item: Any) -> Any:
        if isinstance(item, str):
            return one(item)
        if isinstance(item, list):
            return [walk(x) for x in item]
        if isinstance(item, dict):
            return {(one(k) if isinstance(k, str) else k): walk(v) for k, v in item.items()}
        return item

    result = walk(value)
    # A scene's repository and manuscript paths are one scene.
    return result, len({Path(h).name + ":" + Path(mapping[h]).name for h in hit})


def _move_all(moves: list[tuple[Path, Path]]) -> None:
    """Rename every source to its target at once, through temporary names."""
    staged = []
    for src, dst in moves:
        tmp = src.with_name(f".{src.name}.{uuid.uuid4().hex[:8]}.moving")
        src.rename(tmp)
        staged.append((tmp, dst))
    for tmp, dst in staged:
        dst.parent.mkdir(parents=True, exist_ok=True)
        tmp.replace(dst)


def _cache_paths(root: Path) -> list:
    from .beatmap import beatmap_cache_path
    from .reentry import reentry_cache_path
    from .scene_image import scene_image_meta_path

    return [("beatmaps", beatmap_cache_path), ("reentry", reentry_cache_path), ("scene images", scene_image_meta_path)]


_JSON_STORES = (("links", "setup_links.json"), ("arcs", "arcs.json"), ("craft notes", "craft-context.json"))


def carry_renames(
    root: Path,
    cfg: Config,
    pairs: list[tuple[str, str]],
    *,
    discuss_state: Any = None,
    group_runtime: Any = None,
    dry_run: bool = False,
    plans: bool = True,
) -> dict[str, int]:
    """Move what Proseview keeps by scene path from each old path to its new one.

    *pairs* are repository-relative file paths (old, new), all applied at once
    so ``04→05`` and ``05→06`` never collide. Covers Links, Arcs, craft notes,
    beat maps, re-entry briefs, scene image notes, plans' ``scenes:`` lists and
    chat history. Saved versions move with the file rename itself. Returns
    how many entries each store had (or would have, with *dry_run*).
    """
    root = root.resolve()
    manuscript = resolve_manuscript_dir(root, cfg.manuscript_subdir).resolve()
    repo_map = {old: new for old, new in pairs if old != new}
    scene_map: dict[str, str] = {}
    for old, new in repo_map.items():
        old_abs, new_abs = root / old, root / new
        if old_abs.is_relative_to(manuscript) and new_abs.is_relative_to(manuscript):
            scene_map[old_abs.relative_to(manuscript).as_posix()] = new_abs.relative_to(manuscript).as_posix()
    mapping = {**repo_map, **scene_map}
    counts: dict[str, int] = {}
    if not mapping:
        return counts
    state = root / ".proseview"
    for name, filename in _JSON_STORES:
        path = state / filename
        if not path.is_file():
            continue
        try:
            data = json.loads(read_repo_text(path))
        except (OSError, ValueError):
            continue  # an unreadable store is the writer's to fix; never overwrite it
        remapped, count = _remap(data, mapping)
        if count:
            counts[name] = count
            if not dry_run:
                atomic_write_text(path, json.dumps(remapped, indent=1, ensure_ascii=False))
    for name, cache_path in _cache_paths(root):
        moves = [(cache_path(root, old), cache_path(root, new)) for old, new in scene_map.items()]
        moves = [(src, dst) for src, dst in moves if src.is_file()]
        if moves:
            counts[name] = len(moves)
        if moves and not dry_run:
            for src, _ in moves:
                try:
                    data, _n = _remap(json.loads(src.read_text(encoding="utf-8")), mapping)
                    atomic_write_text(src, json.dumps(data, indent=2, ensure_ascii=False))
                except (OSError, ValueError):
                    pass
            _move_all(moves)
    plans_dir = root / "plans"
    plan_count = 0
    if plans and scene_map and plans_dir.is_dir():
        for plan in sorted(plans_dir.glob("*.md")):
            raw = read_repo_text(plan)
            lines = raw.split("\n")
            end = _frontmatter_end(lines)
            changed = False
            for i in range(1, end):
                match = re.match(r"^(\s*-\s*)(['\"]?)(.+?)(\2\s*)$", lines[i])
                if match and match.group(3) in scene_map:
                    lines[i] = match.group(1) + match.group(2) + scene_map[match.group(3)] + match.group(4)
                    changed = True
            if changed:
                plan_count += 1
                if not dry_run:
                    record_file_backup(root, plan, raw, "Before scene renames")
                    atomic_write_text(plan, "\n".join(lines))
    if plan_count:
        counts["plans"] = plan_count
    if discuss_state is not None:
        count = discuss_state.rename_paths(mapping, dry_run=dry_run)
        if count:
            counts["chats"] = count
    if group_runtime is not None:
        count = group_runtime.rename_paths(mapping, dry_run=dry_run)
        if count:
            counts["group chats"] = count
    return counts


def rename_pairs_for(root: Path, old_rel: str, new_rel: str) -> list[tuple[str, str]]:
    """The file pairs of a rename that already happened (a folder gives one per file)."""
    target = root.resolve() / new_rel
    if target.is_dir():
        return [(f"{old_rel}/{p.relative_to(target).as_posix()}", p.relative_to(root.resolve()).as_posix())
                for p in target.rglob("*") if p.is_file()]
    return [(old_rel, new_rel)]


# ── preview, apply, undo ────────────────────────────────────────────────────


def preview_insert(root: Path, cfg: Config, after: str, title: str, *, number_chapter: bool = False,
                   number: int | None = None, template: str | None = None,
                   discuss_state: Any = None, group_runtime: Any = None) -> dict[str, Any]:
    plan = plan_insert(root, cfg, after, title, number_chapter=number_chapter, number=number, template=template)
    root = plan["root"]
    edits = plan_text_edits(plan)
    pairs = [(o.relative_to(root).as_posix(), n.relative_to(root).as_posix()) for o, n in plan["renames"]]
    carried = carry_renames(root, cfg, pairs, discuss_state=discuss_state, group_runtime=group_runtime,
                            dry_run=True, plans=False)
    hashes = {o.relative_to(root).as_posix(): _hash(o) for o, _ in plan["renames"]}
    hashes.update({e["path"]: _hash(root / e["path"]) for e in edits})
    manuscript = plan["manuscript"]
    return {
        "chapter": plan["chapter"],
        "title": plan["title"],
        "after_name": plan["before"].name if plan["before"] else "",
        "after_title": plan["titles"].get(plan["before"], "") if plan["before"] else "",
        "new_number": plan["new_number"], "width": plan["width"],
        "has_default_template": (root / SCENE_TEMPLATE).is_file(),
        "new_path": plan["new_file"].relative_to(root).as_posix(),
        "new_scene_path": plan["new_file"].relative_to(manuscript).as_posix(),
        "chapter_title": plan["chapter_title"],
        "rows": _rows(plan),
        "renames": [{
            "from": o.relative_to(root).as_posix(), "to": n.relative_to(root).as_posix(),
            "scene": list(plan["scene_fix"][o]) if o in plan["scene_fix"] else None,
        } for o, n in plan["renames"]],
        "carried": carried,
        "mentions": _mention_list(edits),
        "expected_hashes": hashes,
        "git_tracked": _tracked(root, [o for o, _ in plan["renames"]]),
        "number_chapter": number_chapter,
    }


def _rows(plan: dict[str, Any]) -> list[dict[str, Any]]:
    """The whole chapter in order: what each file is called after."""
    rows = []
    titles = plan.get("titles", {})
    for path, name in plan["order"]:
        title = titles.get(path, "") if path is not None else plan["title"]
        if path is None:
            rows.append({"kind": "new", "name": name, "title": title})
        elif path == plan["before"]:
            rows.append({"kind": "after", "from": path.name, "name": name, "title": title})
        elif path.name != name:
            fix = plan["scene_fix"].get(path)
            rows.append({"kind": "rename", "from": path.name, "name": name, "scene": list(fix) if fix else None,
                         "title": title})
        else:
            rows.append({"kind": "same", "name": name, "title": title})
    return rows


def _undo_path(root: Path) -> Path:
    return root / ".proseview" / "scene-order-undo.json"


def _load_undo(root: Path) -> dict[str, Any]:
    try:
        data = json.loads(_undo_path(root).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _check_hashes(root: Path, touched: Iterable[Path], expected_hashes: dict[str, str] | None) -> None:
    if expected_hashes is None:
        return
    for path in touched:
        rel = path.relative_to(root).as_posix()
        if expected_hashes.get(rel) != _hash(path):
            raise Conflict(f"{rel} changed since the preview. Look again.")


def _write_edits(root: Path, edits: list[dict[str, Any]], pick: Any, moved: dict[Path, Path]) -> list[dict[str, Any]]:
    """Write each file's chosen text; the undo entries name it where it ends up."""
    undo_edits = []
    for edit in edits:
        text = pick(edit)
        if text == edit["before"]:
            continue
        path = root / edit["path"]
        record_file_backup(root, path, edit["before"], "Before scene renames")
        atomic_write_text(path, text)
        final = moved.get(path, path)
        undo_edits.append({"path": final.relative_to(root).as_posix(), "before": edit["before"], "after_hash": _hash(path)})
    return undo_edits


def _git(root: Path, *args: str) -> subprocess.CompletedProcess[bytes] | None:
    """Run git in the book, quietly and briefly; None when it can't run."""
    try:
        return subprocess.run(["git", "--literal-pathspecs", *args], cwd=root, capture_output=True, timeout=10,
                              env={**os.environ, "GIT_TERMINAL_PROMPT": "0"}, check=False)
    except (OSError, subprocess.SubprocessError):
        return None


def _tracked(root: Path, paths: Iterable[Path]) -> bool:
    """Whether git tracks any of *paths* (files, or files in folders)."""
    rels = [p.relative_to(root).as_posix() for p in paths]
    listed = _git(root, "ls-files", "-z", "--", *rels) if rels else None
    return bool(listed is not None and listed.returncode == 0 and listed.stdout)


def _move(root: Path, old: Path, new: Path, git: bool) -> bool:
    """Rename a file or folder. With *git*, a tracked one moves with ``git mv``,
    so git shows a rename and not a deleted and an untracked file; only the
    rename is staged. False when git was meant to and couldn't (no git, a
    locked index): the rename is then a plain one."""
    if git and _tracked(root, [old]):
        moved = _git(root, "mv", "--", old.relative_to(root).as_posix(), new.relative_to(root).as_posix())
        if moved is not None and moved.returncode == 0 and new.exists() and not old.exists():
            return True
        old.rename(new)
        return False
    old.rename(new)
    return True


def _rename_all(root: Path, moves: list[tuple[Path, Path]], git: bool = False) -> int:
    """Rename every file at once, through temporary names, with its saved
    versions. Returns how many git couldn't rename (see :func:`_move`)."""
    staged, failed = [], 0
    for old, new in moves:
        tmp = old.with_name(f".{old.name}.{uuid.uuid4().hex[:8]}.moving")
        failed += not _move(root, old, tmp, git)
        _move_backups(root, old, tmp)
        staged.append((tmp, new))
    for tmp, new in staged:
        failed += not _move(root, tmp, new, git)
        _move_backups(root, tmp, new)
    return failed


def _save_undo(root: Path, record: dict[str, Any]) -> str:
    record = {"id": uuid.uuid4().hex[:12], "created": time.time(), **record}
    store = _load_undo(root)
    store[record["id"]] = record
    keep = sorted(store.values(), key=lambda r: r.get("created", 0))[-UNDO_KEEP:]
    _undo_path(root).parent.mkdir(parents=True, exist_ok=True)
    atomic_write_text(_undo_path(root), json.dumps({r["id"]: r for r in keep}, ensure_ascii=False))
    return record["id"]


def _pairs(root: Path, renames: list[tuple[Path, Path]]) -> list[tuple[str, str]]:
    return [(o.relative_to(root).as_posix(), n.relative_to(root).as_posix()) for o, n in renames]


def _plan_title(path: str, text: str) -> str:
    """A plan's title, for the dialogs' file lists ("PL-1013 · title")."""
    return _title_of(split_frontmatter(text)[0]) if re.fullmatch(r"plans/PL-\d+\.md", path) else ""


def _mention_list(edits: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Everything a file's checkbox changes: wikilinks, plans' scenes: lists and
    plain mentions, counted as they are changed."""
    return [{"path": e["path"], "count": e["links"] + sum(m["count"] for m in e["mentions"]),
             "lines": e["mentions"][:3], "title": _plan_title(e["path"], e["before"])}
            for e in edits if e["links"] or e["mentions"]]


def apply_insert(root: Path, cfg: Config, after: str, title: str, *, number_chapter: bool = False,
                 number: int | None = None, template: str | None = None,
                 expected_hashes: dict[str, str] | None = None, mentions: Iterable[str] | None = None,
                 discuss_state: Any = None, group_runtime: Any = None, git: bool = False) -> dict[str, Any]:
    """Make the change the preview showed. With *git*, tracked files move with
    ``git mv``. *mentions* lists the files whose
    plain-text mentions to update; *expected_hashes* (from the preview) makes
    any change since then a Conflict."""
    plan = plan_insert(root, cfg, after, title, number_chapter=number_chapter, number=number, template=template)
    root = plan["root"]
    edits = plan_text_edits(plan)
    chosen = set(mentions or ())
    _check_hashes(root, [o for o, _ in plan["renames"]] + [root / e["path"] for e in edits], expected_hashes)
    undo_edits = _write_edits(root, edits, lambda e: e["with_mentions"] if e["path"] in chosen else e["without_mentions"],
                              dict(plan["renames"]))
    pairs = _pairs(root, plan["renames"])
    git_failed = _rename_all(root, plan["renames"], git)
    with plan["new_file"].open("x", encoding="utf-8", newline="") as handle:
        handle.write(plan["new_text"])
    carry_renames(root, cfg, pairs, discuss_state=discuss_state, group_runtime=group_runtime, plans=False)
    new_rel = plan["new_file"].relative_to(root).as_posix()
    undo_id = _save_undo(root, {"renames": pairs, "new_file": new_rel, "new_hash": _hash(plan["new_file"]),
                                "edits": undo_edits, "git": git})
    return {
        "path": new_rel, "git_failed": git_failed,
        "scene_path": plan["new_file"].relative_to(plan["manuscript"]).as_posix(),
        "renamed": len(pairs),
        "updated": sum(1 for e in undo_edits if e["path"] not in {new for _, new in pairs}),
        "undo_id": undo_id,
        "changed": [new_rel, *[p for pair in pairs for p in pair], *[e["path"] for e in undo_edits]],
    }


def undo_insert(root: Path, cfg: Config, undo_id: str, *, discuss_state: Any = None,
                group_runtime: Any = None) -> dict[str, Any]:
    """Reverse one recorded change (an insert, rename or delete), when nothing
    it touched changed since."""
    root = root.resolve()
    store = _load_undo(root)
    record = store.get(str(undo_id or ""))
    if not record:
        raise FileNotFoundError("There is nothing to undo.")
    new_file = root / record["new_file"] if record.get("new_file") else None
    if new_file is not None and (not new_file.is_file() or _hash(new_file) != record["new_hash"]):
        raise Conflict(f"{record['new_file']} was edited, so the change can't be undone. Delete it by hand.")
    folder = root / record["new_folder"] if record.get("new_folder") else None
    if folder is not None and folder.is_dir() and any(p != new_file for p in folder.iterdir()):
        raise Conflict(f"{record['new_folder']} has other files now, so the change can't be undone.")
    for edit in record["edits"]:
        path = root / edit["path"]
        if not path.is_file() or _hash(path) != edit["after_hash"]:
            raise Conflict(f"{edit['path']} changed since, so the change can't be undone.")
    for old, new in record["renames"]:
        if not (root / new).exists():
            raise Conflict(f"{new} is no longer there, so the change can't be undone.")
    sources = {new for _, new in record["renames"]}
    for old, _ in record["renames"]:
        if (root / old).exists() and old not in sources and old not in {record.get("new_file"), record.get("new_folder")}:
            raise Conflict(f"{old} exists again, so the change can't be undone.")
    trashed = record.get("trashed")
    if trashed:
        if not (root / trashed["trash_path"]).is_file():
            raise Conflict(f"{trashed['path']} is no longer in Proseview Trash, so the change can't be undone.")
        if (root / trashed["path"]).exists() and trashed["path"] not in sources:
            raise Conflict(f"{trashed['path']} exists again, so the change can't be undone.")
    if new_file is not None:
        new_file.unlink()
    # A new chapter's folder goes too, when nothing else was put in it.
    if record.get("new_folder"):
        try:
            (root / record["new_folder"]).rmdir()
        except OSError:
            pass
    for edit in record["edits"]:
        atomic_write_text(root / edit["path"], edit["before"])
    _rename_all(root, [(root / new, root / old) for old, new in record["renames"]], bool(record.get("git")))
    carry_renames(root, cfg, [(new, old) for old, new in record.get("carry", record["renames"])],
                  discuss_state=discuss_state, group_runtime=group_runtime, plans=False)
    if trashed:
        (root / trashed["trash_path"]).rename(root / trashed["path"])
    store.pop(record["id"], None)
    atomic_write_text(_undo_path(root), json.dumps(store, ensure_ascii=False))
    restored = [p for pair in record["renames"] for p in pair]
    extra = [record["new_file"]] if record.get("new_file") else []
    if trashed:
        extra.append(trashed["path"])
    return {"undone": True, "changed": [*extra, *restored, *[e["path"] for e in record["edits"]]]}


# ── rename and delete from the sidebar ──────────────────────────────────────


def plan_rename(root: Path, cfg: Config, path: str, name: str) -> dict[str, Any]:
    """The rename of one file, and what its new name changes elsewhere."""
    from .repo import _entry_name_for_kind, check_mutable_repository_path

    root = root.resolve()
    old = check_mutable_repository_path(root, cfg, str(path or "").strip("/"), action="renamed")
    if not old.is_file():
        raise FileNotFoundError(f"{path} is not a file")
    new = old.parent / _entry_name_for_kind(name, "file", old)
    if new.exists() and not new.samefile(old):
        raise FileExistsError(f"{new.relative_to(root).as_posix()} already exists")
    renames = [(old, new)] if new.name != old.name else []
    scene_fix: dict[Path, tuple[int, int]] = {}
    own, mine = _number_of(old.name), _number_of(new.name)
    if renames and own and mine and own[0] != mine[0] and _fm_scene(read_repo_text(old)) == own[0]:
        scene_fix[old] = (own[0], mine[0])
    manuscript = resolve_manuscript_dir(root, cfg.manuscript_subdir).resolve()
    return {"root": root, "manuscript": manuscript, "folder": old.parent, "renames": renames,
            "scene_fix": scene_fix, "old": old, "new": new}


def preview_rename(root: Path, cfg: Config, path: str, name: str) -> dict[str, Any]:
    plan = plan_rename(root, cfg, path, name)
    root, old, new = plan["root"], plan["old"], plan["new"]
    edits = plan_text_edits(plan) if plan["renames"] else []
    hashes = {old.relative_to(root).as_posix(): _hash(old)}
    hashes.update({e["path"]: _hash(root / e["path"]) for e in edits})
    fix = plan["scene_fix"].get(old)
    return {
        "old_path": old.relative_to(root).as_posix(), "new_path": new.relative_to(root).as_posix(),
        "folder": old.parent.relative_to(root).as_posix() if old.parent != root else "",
        "rows": [{"kind": "rename", "from": old.name, "name": new.name, "scene": list(fix) if fix else None,
                  "title": _title_of(split_frontmatter(read_repo_text(old))[0]) if old.suffix == ".md" else ""}],
        "mentions": _mention_list(edits), "expected_hashes": hashes,
        "git_tracked": bool(plan["renames"]) and _tracked(root, [old]),
    }


def apply_rename(root: Path, cfg: Config, path: str, name: str, *, expected_hashes: dict[str, str] | None = None,
                 mentions: Iterable[str] | None = None, discuss_state: Any = None, group_runtime: Any = None,
                 git: bool = False) -> dict[str, Any]:
    plan = plan_rename(root, cfg, path, name)
    root, old, new = plan["root"], plan["old"], plan["new"]
    if not plan["renames"]:
        rel = old.relative_to(root).as_posix()
        return {"path": rel, "old_path": rel, "renamed": 0, "updated": 0, "undo_id": "", "changed": []}
    edits = plan_text_edits(plan)
    chosen = set(mentions or ())
    _check_hashes(root, [old] + [root / e["path"] for e in edits], expected_hashes)
    undo_edits = _write_edits(root, edits, lambda e: e["with_mentions"] if e["path"] in chosen else e["without_mentions"],
                              {old: new})
    pairs = _pairs(root, plan["renames"])
    git_failed = _rename_all(root, plan["renames"], git)
    carry_renames(root, cfg, pairs, discuss_state=discuss_state, group_runtime=group_runtime, plans=False)
    undo_id = _save_undo(root, {"renames": pairs, "edits": undo_edits, "git": git})
    new_rel = new.relative_to(root).as_posix()
    return {
        "path": new_rel, "old_path": pairs[0][0], "renamed": 1, "git_failed": git_failed,
        "updated": sum(1 for e in undo_edits if e["path"] != new_rel), "undo_id": undo_id,
        "changed": [pairs[0][0], new_rel, *[e["path"] for e in undo_edits]],
    }


def plan_folder_rename(root: Path, cfg: Config, path: str, name: str) -> dict[str, Any]:
    """A folder's rename: every file inside moves, and files outside that name
    a path inside it (wikilinks, plans' scenes: entries, plain paths) can follow."""
    from .obsidian import plan_link_renames_many
    from .repo import _entry_name_for_kind, characters_path_after_folder_rename, check_mutable_repository_path

    root = root.resolve()
    old = check_mutable_repository_path(root, cfg, str(path or "").strip("/"), action="renamed")
    if not old.is_dir() or old == root:
        raise FileNotFoundError(f"{path} is not a folder")
    new = old.parent / _entry_name_for_kind(name, "folder", old)
    if new.exists() and not new.samefile(old):
        raise FileExistsError(f"{new.relative_to(root).as_posix()} already exists")
    old_rel, new_rel = old.relative_to(root).as_posix(), new.relative_to(root).as_posix()
    inside = sorted(p for p in old.rglob("*") if p.is_file())
    files = [(p.relative_to(root).as_posix(), f"{new_rel}/{p.relative_to(old).as_posix()}") for p in inside]
    edits: list[dict[str, Any]] = []
    characters_path_update = (
        characters_path_after_folder_rename(root, cfg, old, new_rel) if new.name != old.name else None
    )
    if new.name != old.name:
        links = {c["path"]: c for c in plan_link_renames_many(root, dict(files))}
        # A path into the folder, from the book's root or from the manuscript
        # folder (as plans' scenes: entries write it).
        manuscript = resolve_manuscript_dir(root, cfg.manuscript_subdir).resolve()
        prefixes = {old_rel: new_rel}
        if old.is_relative_to(manuscript) and old != manuscript:
            prefixes[old.relative_to(manuscript).as_posix()] = new.relative_to(manuscript).as_posix()
        pattern = re.compile(r"(?<![\w.\-/])(" + "|".join(re.escape(k) for k in sorted(prefixes, key=len, reverse=True))
                             + r")(?=/)")
        for text_path in _text_files(root):
            if text_path.is_relative_to(old):
                continue
            rel = text_path.relative_to(root).as_posix()
            try:
                original = read_repo_text(text_path)
            except (OSError, UnicodeError):
                continue
            link = links.get(rel)
            if not link and not pattern.search(original):
                continue
            lines = (link["updated"] if link else original).split("\n")
            mentions = []
            for i, line in enumerate(lines):
                updated, count = pattern.subn(lambda m: prefixes[m.group(1)], line)
                if count:
                    lines[i] = updated
                    mentions.append({"line": i + 1, "text": line.strip()[:160], "count": count})
            with_mentions = "\n".join(lines)
            if with_mentions == original:
                continue
            edits.append({"path": rel, "before": original, "links": link["count"] if link else 0,
                          "mentions": mentions, "with_mentions": with_mentions, "without_mentions": original})
    return {"root": root, "old": old, "new": new, "files": files, "edits": edits,
            "characters_path_update": characters_path_update}


def preview_folder_rename(root: Path, cfg: Config, path: str, name: str) -> dict[str, Any]:
    from .repo import repository_path_warning

    plan = plan_folder_rename(root, cfg, path, name)
    root, old, new = plan["root"], plan["old"], plan["new"]
    old_rel = old.relative_to(root).as_posix()
    hashes = {e["path"]: _hash(root / e["path"]) for e in plan["edits"]}
    chars_update = plan["characters_path_update"]
    config_file = root / ".proseview.yaml"
    if chars_update and config_file.is_file():
        hashes[".proseview.yaml"] = _hash(config_file)
    count = len(plan["files"])
    return {
        "old_path": old_rel, "new_path": new.relative_to(root).as_posix(),
        "folder": old.parent.relative_to(root).as_posix() if old.parent != root else "",
        "is_folder": True, "files": count,
        "warning": repository_path_warning(root, cfg, old_rel, "rename"),
        "characters_path_update": chars_update,
        "rows": [{"kind": "rename", "from": old.name + "/", "name": new.name + "/", "folder": True,
                  "title": f"{old.name}/ \u2192 {new.name}/", "note": f"{count} file{'' if count == 1 else 's'} inside"}],
        "mentions": _mention_list(plan["edits"]), "expected_hashes": hashes,
        "git_tracked": _tracked(root, [old]),
    }


def apply_folder_rename(root: Path, cfg: Config, path: str, name: str, *,
                        expected_hashes: dict[str, str] | None = None, mentions: Iterable[str] | None = None,
                        discuss_state: Any = None, group_runtime: Any = None, git: bool = False,
                        update_characters_path: bool = False) -> dict[str, Any]:
    from .config import render_characters_path_update

    plan = plan_folder_rename(root, cfg, path, name)
    root, old, new = plan["root"], plan["old"], plan["new"]
    old_rel = old.relative_to(root).as_posix()
    if new.name == old.name:
        return {"path": old_rel, "old_path": old_rel, "renamed": 0, "updated": 0, "undo_id": "", "changed": []}
    edits, chosen = plan["edits"], set(mentions or ())
    chars_update = plan["characters_path_update"] if update_characters_path else None
    config_file = root / ".proseview.yaml"
    touched = [root / e["path"] for e in edits]
    if chars_update and config_file.is_file():
        touched.append(config_file)
    _check_hashes(root, touched, expected_hashes)
    undo_edits = _write_edits(root, edits, lambda e: e["with_mentions"] if e["path"] in chosen else e["without_mentions"], {})
    config_changed: list[str] = []
    if chars_update:
        if config_file.is_file():
            before_cfg = read_repo_text(config_file)
            after_cfg = render_characters_path_update(before_cfg, chars_update["new"])
            undo_edits.extend(_write_edits(
                root,
                [{"path": ".proseview.yaml", "before": before_cfg, "with_mentions": after_cfg,
                  "without_mentions": after_cfg}],
                lambda e: e["with_mentions"],
                {},
            ))
        else:
            atomic_write_text(config_file, render_characters_path_update("", chars_update["new"]))
        config_changed.append(".proseview.yaml")
    git_failed = _rename_all(root, [(old, new)], git)
    carry_renames(root, cfg, plan["files"], discuss_state=discuss_state, group_runtime=group_runtime, plans=False)
    new_rel = new.relative_to(root).as_posix()
    undo_id = _save_undo(root, {"renames": [(old_rel, new_rel)], "carry": plan["files"], "edits": undo_edits,
                                "git": git})
    return {
        "path": new_rel, "old_path": old_rel, "renamed": len(plan["files"]), "git_failed": git_failed,
        "updated": len(undo_edits), "undo_id": undo_id,
        "changed": [old_rel, new_rel, *[n for _, n in plan["files"]], *[e["path"] for e in undo_edits], *config_changed],
    }


def _unlink_wikilinks(root: Path, rel: str, text: str, target: str, index: dict[str, Any]) -> tuple[str, int]:
    """Turn each ``[[link]]`` to *target* into its plain text (alias or name)."""
    from .obsidian import _CODE_SPAN_RE, _FENCE_RE, _WIKILINK_RE, resolve_obsidian_target_with_kind

    count = 0

    def sub(match: re.Match[str]) -> str:
        nonlocal count
        start = match.start()
        if start and match.string[start - 1] == "!":
            return match.group(0)
        inner = match.group(1)
        page, _, alias = inner.partition("|")
        resolved, _kind = resolve_obsidian_target_with_kind(page.partition("#")[0].strip(), index, rel, is_embed=False)
        if resolved != target:
            return match.group(0)
        count += 1
        shown = alias.strip() or page.partition("#")[0].strip()
        return shown.rsplit("/", 1)[-1].removesuffix(".md")

    out, fenced = [], False
    for line in text.split("\n"):
        if _FENCE_RE.match(line):
            fenced = not fenced
        if fenced or "[[" not in line:
            out.append(line)
            continue
        parts, last = [], 0
        for code in _CODE_SPAN_RE.finditer(line):
            parts.append(_WIKILINK_RE.sub(sub, line[last:code.start()]))
            parts.append(code.group(0))
            last = code.end()
        parts.append(_WIKILINK_RE.sub(sub, line[last:]))
        out.append("".join(parts))
    return "\n".join(out), count


def _drop_plan_entry(text: str, scene_key: str) -> tuple[str, int]:
    """Remove ``- <scene>`` lines from a plan's frontmatter."""
    lines = text.split("\n")
    end = _frontmatter_end(lines)
    keep, count = [], 0
    for i, line in enumerate(lines):
        match = re.match(r"^\s*-\s*(['\"]?)(.+?)\1\s*$", line) if 0 < i < end else None
        if match and match.group(2) == scene_key:
            count += 1
            continue
        keep.append(line)
    return "\n".join(keep), count


def plan_delete(root: Path, cfg: Config, path: str, *, close_gap: bool = False) -> dict[str, Any]:
    """A file going to trash: what names it, and the renames that close its gap."""
    from .obsidian import build_vault_index
    from .repo import check_mutable_repository_path

    root = root.resolve()
    target = check_mutable_repository_path(root, cfg, str(path or "").strip("/"), action="deleted")
    if not target.is_file():
        raise FileNotFoundError(f"{path} is not a file")
    rel = target.relative_to(root).as_posix()
    manuscript = resolve_manuscript_dir(root, cfg.manuscript_subdir).resolve()
    spine = load_spine(root, cfg) if not cfg.longform_index else []
    scenes = [entry.path for entry in spine]
    is_scene = target in scenes
    siblings = [p for p in scenes if p.parent == target.parent] if is_scene else []
    order: list[tuple[Path, str]] = [(p, p.name) for p in siblings] or [(target, target.name)]
    shifts: list[tuple[Path, Path]] = []
    numbered = _number_of(target.name) if is_scene else None
    if numbered:
        expected = numbered[0] + 1
        for later in siblings[siblings.index(target) + 1:]:
            own = _number_of(later.name)
            if not own or own[0] != expected:
                break
            shifts.append((later, later.parent / f"{own[0] - 1:0{len(own[1])}d}{own[2]}"))
            expected += 1
    renames = shifts if close_gap else []
    sources = {o for o, _ in renames} | {target}
    for _, new in renames:
        if new.exists() and new not in sources:
            raise FileExistsError(f"{new.relative_to(root).as_posix()} already exists")
    scene_fix: dict[Path, tuple[int, int]] = {}
    for old, new in renames:
        own, mine = _number_of(old.name), _number_of(new.name)
        if _fm_scene(read_repo_text(old)) == own[0]:
            scene_fix[old] = (own[0], mine[0])
    plan = {"root": root, "manuscript": manuscript, "folder": target.parent, "renames": renames,
            "scene_fix": scene_fix, "skip": [rel], "gone": numbered[0] if renames and numbered else None}
    rename_edits = {e["path"]: e for e in plan_text_edits(plan)} if renames else {}
    # What names the deleted file: wikilinks and plans' scenes: entries can go;
    # other mentions are only listed.
    scene_key = target.relative_to(manuscript).as_posix() if target.is_relative_to(manuscript) else None
    index = build_vault_index(root)
    pattern = _mention_pattern([target.stem])
    folder_rel = target.parent.relative_to(root).as_posix()
    chapter_rel = target.parent.relative_to(manuscript).as_posix() if target.parent.is_relative_to(manuscript) else ""
    dirs = tuple(d for d in {folder_rel, chapter_rel} if d and d != ".")
    refs: dict[str, dict[str, Any]] = {}
    for file in _text_files(root):
        file_rel = file.relative_to(root).as_posix()
        if file == target:
            continue
        try:
            original = read_repo_text(file)
        except (OSError, UnicodeError):
            continue
        if target.stem not in original:
            continue
        cleaned, entries = original, 0
        if scene_key and file_rel.startswith("plans/"):
            cleaned, entries = _drop_plan_entry(cleaned, scene_key)
        plain = []
        # Counted before the links become text, so a link is not also a mention.
        for i, line in enumerate(cleaned.split("\n")):
            _new, count = _rewrite_mentions(line, pattern, {target.stem: target.stem}, dirs)
            if count:
                plain.append({"line": i + 1, "text": line.strip()[:160], "count": count})
        cleaned, links = _unlink_wikilinks(root, file_rel, cleaned, rel, index)
        if links or entries or plain:
            refs[file_rel] = {"path": file_rel, "before": original, "cleaned": cleaned,
                              "removable": links + entries, "plain": plain}
    titles = {e.path: _title_of(e.frontmatter) for e in spine if e.path.parent == target.parent}
    if target not in titles and target.suffix == ".md":
        titles[target] = _title_of(split_frontmatter(read_repo_text(target))[0])
    return {"root": root, "manuscript": manuscript, "target": target, "rel": rel, "is_scene": is_scene,
            "titles": titles, "chapter_title": next((e.chapter_title for e in spine if e.path == target), ""),
            "order": order, "shifts": shifts, "renames": renames, "scene_fix": scene_fix,
            "rename_edits": rename_edits, "refs": refs, "edit_plan": plan}


def _delete_rows(plan: dict[str, Any]) -> list[dict[str, Any]]:
    moved = {o: n for o, n in plan["renames"]}
    rows = []
    for path, name in plan["order"]:
        title = plan["titles"].get(path, "")
        if path == plan["target"]:
            rows.append({"kind": "deleted", "name": name, "title": title})
        elif path in moved:
            fix = plan["scene_fix"].get(path)
            rows.append({"kind": "rename", "from": name, "name": moved[path].name, "scene": list(fix) if fix else None,
                         "title": title})
        else:
            rows.append({"kind": "same", "name": name, "title": title})
    return rows


def _deleted_short_refs(plan: dict[str, Any]) -> list[dict[str, Any]]:
    """Lines whose ``ch08/04`` (or a range ending on 04) names the scene being
    deleted, when closing the gap gives its number to the next one. Listed for
    the writer to fix; not changed."""
    root, folder, gone = plan["root"], plan["target"].parent, plan["edit_plan"].get("gone")
    if gone is None:
        return []
    chapter = folder.relative_to(plan["manuscript"]).as_posix() if folder.is_relative_to(plan["manuscript"]) else ""
    dirs = [d for d in {folder.relative_to(root).as_posix(), chapter} if d and d != "."]
    if not dirs:
        return []
    pattern = _short_pattern(dirs)
    found = []
    for file in _text_files(root):
        if file == plan["target"]:
            continue
        try:
            text = read_repo_text(file)
        except (OSError, UnicodeError):
            continue
        if not pattern.search(text):
            continue
        rel = file.relative_to(root).as_posix()
        for number, line in enumerate(text.split("\n"), 1):
            if any(int(m.group(2)) == gone or (m.group(3) and int(m.group(3)) == gone)
                   for m in pattern.finditer(line)):
                found.append({"path": rel, "line": number, "text": line.strip()[:200],
                              "title": _plan_title(rel, text)})
    return found


def preview_delete(root: Path, cfg: Config, path: str, *, close_gap: bool = False) -> dict[str, Any]:
    plan = plan_delete(root, cfg, path, close_gap=close_gap)
    root = plan["root"]
    hashes = {plan["rel"]: _hash(plan["target"])}
    for rel in set(plan["refs"]) | set(plan["rename_edits"]):
        hashes[rel] = _hash(root / rel)
    for old, _ in plan["renames"]:
        hashes[old.relative_to(root).as_posix()] = _hash(old)
    folder = plan["target"].parent
    return {
        "path": plan["rel"], "is_scene": plan["is_scene"],
        "folder": folder.relative_to(root).as_posix() if folder != root else "",
        "can_close_gap": bool(plan["shifts"]), "close_gap": close_gap,
        "rows": _delete_rows(plan),
        "refs": [{"path": r["path"], "removable": r["removable"],
                  "plain": sum(m["count"] for m in r["plain"]), "lines": r["plain"][:3],
                  "title": _plan_title(r["path"], r["before"])}
                 for r in plan["refs"].values()],
        "mentions": _mention_list(list(plan["rename_edits"].values())),
        "deleted_refs": _deleted_short_refs(plan),
        "expected_hashes": hashes,
        "git_tracked": _tracked(root, [o for o, _ in plan["renames"]]),
    }


def apply_delete(root: Path, cfg: Config, path: str, *, close_gap: bool = False,
                 expected_hashes: dict[str, str] | None = None, remove_refs: Iterable[str] | None = None,
                 mentions: Iterable[str] | None = None, discuss_state: Any = None, group_runtime: Any = None,
                 git: bool = False) -> dict[str, Any]:
    """Move the file to trash; in the files ticked in *remove_refs*, turn links
    to it into plain text and drop it from plans' scene lists; with
    *close_gap*, move the later scenes up one number."""
    from .repo import trash_repository_entry

    plan = plan_delete(root, cfg, path, close_gap=close_gap)
    root = plan["root"]
    refs, rename_edits = plan["refs"], plan["rename_edits"]
    remove, chosen = set(remove_refs or ()) & set(refs), set(mentions or ())
    touched = {plan["target"], *(o for o, _ in plan["renames"]), *(root / r for r in set(refs) | set(rename_edits))}
    _check_hashes(root, sorted(touched), expected_hashes)
    # Links to the deleted file go first, on the original text: once the
    # later scenes move up, a link to the scene that takes its number would
    # look like one. Files that are also renamed get their rename edits
    # again from that cleaned text.
    both = remove & set(rename_edits)
    for rel in both:
        atomic_write_text(root / rel, refs[rel]["cleaned"])
    try:
        redone = {e["path"]: e for e in plan_text_edits({**plan["edit_plan"], "only": both})} if both else {}
    except Exception:
        for rel in both:
            atomic_write_text(root / rel, refs[rel]["before"])
        raise
    edits = []
    for rel in sorted(set(rename_edits) | remove):
        renamed = redone.get(rel) or (None if rel in both else rename_edits.get(rel))
        original = rename_edits[rel]["before"] if rel in rename_edits else refs[rel]["before"]
        if renamed:
            text = renamed["with_mentions"] if rel in chosen else renamed["without_mentions"]
        else:
            text = refs[rel]["cleaned"] if rel in remove else original
        edits.append({"path": rel, "before": original, "text": text})
    undo_edits = _write_edits(root, edits, lambda e: e["text"], dict(plan["renames"]))
    trashed = trash_repository_entry(root, cfg, plan["rel"])
    pairs = _pairs(root, plan["renames"])
    git_failed = _rename_all(root, plan["renames"], git)
    carry_renames(root, cfg, pairs, discuss_state=discuss_state, group_runtime=group_runtime, plans=False)
    undo_id = _save_undo(root, {"renames": pairs, "edits": undo_edits, "git": git,
                                "trashed": {"path": trashed["path"], "trash_path": trashed["trash_path"]}})
    return {
        **trashed, "renamed": len(pairs), "git_failed": git_failed,
        "updated": sum(1 for e in undo_edits if e["path"] not in {new for _, new in pairs}),
        "undo_id": undo_id,
        "changed": [plan["rel"], *[p for pair in pairs for p in pair], *[e["path"] for e in undo_edits]],
    }


# ── a new chapter after another one ─────────────────────────────────────────

_CHAPTER_RE = re.compile(r"^(\D*?)(\d+)(.*)$")


def _chapter_number(name: str) -> tuple[str, str, str] | None:
    """``ch08`` → ``("ch", "08", "")``; ``08-the-market`` → ``("", "08", "-the-market")``."""
    if _DATE_RE.match(name):
        return None
    match = _CHAPTER_RE.match(name)
    return (match.group(1), match.group(2), match.group(3)) if match else None


def _fix_chapter_number(text: str, old: int, new: int) -> str:
    lines = text.split("\n")
    for i in range(1, _frontmatter_end(lines)):
        match = re.match(r"^(chapter:\s*)(['\"]?)(\d+)(\2\s*(?:#.*)?)$", lines[i])
        if match and int(match.group(3)) == old:
            lines[i] = match.group(1) + match.group(2) + f"{new:0{len(match.group(3))}d}" + match.group(4)
            break
    return "\n".join(lines)


def plan_chapter_insert(root: Path, cfg: Config, after: str, name: str = "") -> dict[str, Any]:
    """A new, empty chapter folder after *after* (a chapter folder,
    repository-relative); the numbered chapters after it move up one number.
    Writes nothing."""
    from .obsidian import plan_link_renames_many

    root = root.resolve()
    manuscript = resolve_manuscript_dir(root, cfg.manuscript_subdir).resolve()
    spine = load_spine(root, cfg)
    chapters = _chapter_folders(root, manuscript, spine)
    target = (root / str(after or "").strip("/")).resolve()
    if target not in chapters:
        raise FileNotFoundError("That folder is not a chapter of the manuscript")
    own = _chapter_number(target.name)
    if own is None:
        raise ValueError(f"{target.name} has no number, so a chapter can't go after it. "
                         "Rename the chapter folders with numbers first.")
    prefix, digits, _ = own
    new_number = int(digits) + 1
    siblings = sorted((c for c in chapters if c.parent == target.parent),
                      key=lambda c: (int(_chapter_number(c.name)[1]) if _chapter_number(c.name) else 10**9, c.name))
    renames = []
    numbers: dict[Path, tuple[int, int]] = {}
    for folder in siblings:
        parts = _chapter_number(folder.name)
        if parts and parts[0] == prefix and int(parts[1]) >= new_number:
            number = int(parts[1])
            renames.append((folder, folder.parent / f"{prefix}{number + 1:0{len(parts[1])}d}{parts[2]}"))
            numbers[folder] = (number, number + 1)
    title = title_from_typed(name)
    slug = scene_slug(title) if title else ""
    new_folder = target.parent / (f"{prefix}{new_number:0{len(digits)}d}" + (f"-{slug}" if slug else ""))
    sources = {old for old, _ in renames}
    for path in [new for _, new in renames] + [new_folder]:
        if path.exists() and path not in sources:
            raise FileExistsError(f"{path.relative_to(root).as_posix()} already exists")
    # Every file inside a moved chapter moves with it.
    files = []
    for old, new in renames:
        for path in sorted(p for p in old.rglob("*") if p.is_file()):
            files.append((path.relative_to(root).as_posix(), (new / path.relative_to(old)).relative_to(root).as_posix()))
    chapter_fix = {}
    for entry in spine:
        if entry.path.parent in numbers:
            old_number, next_number = numbers[entry.path.parent]
            value = str(split_frontmatter(read_repo_text(entry.path))[0].get("chapter", "")).strip()
            if value.isdigit() and int(value) == old_number:
                chapter_fix[entry.path] = (old_number, next_number)
    # Files that name a moved chapter: wikilinks, plans' scenes: entries,
    # paths, scene URLs and short forms (ch09, ch09/03, ch09/03-05).
    edits: list[dict[str, Any]] = []
    if renames:
        folder_map = {old.name: new.name for old, new in renames}
        links = {c["path"]: c for c in plan_link_renames_many(root, dict(files))}
        parent = target.parent
        dirs = tuple(d for d in {parent.relative_to(root).as_posix(),
                                 parent.relative_to(manuscript).as_posix() if parent.is_relative_to(manuscript) else ""}
                     if d and d != ".")
        pattern = _mention_pattern(folder_map)
        for path in _text_files(root):
            rel = path.relative_to(root).as_posix()
            fix = chapter_fix.get(path)
            link = links.get(rel)
            try:
                original = read_repo_text(path)
            except (OSError, UnicodeError):
                continue
            if not link and not fix and not pattern.search(original):
                continue
            lines = (link["updated"] if link else original).split("\n")
            mentions = []
            for i, line in enumerate(lines):
                updated, count = _rewrite_mentions(line, pattern, folder_map, dirs)
                if count:
                    lines[i] = updated
                    mentions.append({"line": i + 1, "text": line.strip()[:160], "count": count})
            with_mentions, without = "\n".join(lines), original
            if fix:
                with_mentions, without = _fix_chapter_number(with_mentions, *fix), _fix_chapter_number(without, *fix)
            if with_mentions == original:
                continue
            edits.append({"path": rel, "before": original, "links": link["count"] if link else 0,
                          "mentions": mentions, "with_mentions": with_mentions, "without_mentions": without,
                          "chapter": list(fix) if fix else None})
    return {"root": root, "manuscript": manuscript, "target": target, "siblings": siblings, "spine": spine,
            "renames": renames, "numbers": numbers, "new_folder": new_folder, "files": files, "chapter_fix": chapter_fix, "edits": edits}


def _chapter_rows(plan: dict[str, Any]) -> list[dict[str, Any]]:
    moved = dict(plan["renames"])
    spine = plan["spine"]
    fixes = plan["chapter_fix"]
    rows = []

    def number(name: str) -> str:
        parts = _chapter_number(name)
        return parts[1] if parts else ""

    for folder in plan["siblings"]:
        scenes = [e for e in spine if e.path.parent == folder]
        label = next((e.chapter_title for e in scenes if e.chapter_title), "")
        new = moved.get(folder, folder)
        note = f"{len(scenes)} scene{'' if len(scenes) == 1 else 's'}"
        fixed = [fixes[e.path] for e in scenes if e.path in fixes]
        if fixed:
            note += f" · chapter: {fixed[0][0]} → {fixed[0][1]}"
        row = {"kind": "after" if folder in moved else "same", "name": new.name, "num": number(new.name),
               "title": label or folder.name, "note": note}
        if folder in moved:
            row.update({"from": folder.name, "was": number(folder.name)})
        rows.append(row)
        if folder == plan["target"]:
            rows.append({"kind": "new", "name": plan["new_folder"].name, "num": number(plan["new_folder"].name),
                         "note": "No scenes yet"})
    return rows


def preview_chapter_insert(root: Path, cfg: Config, after: str, name: str = "") -> dict[str, Any]:
    plan = plan_chapter_insert(root, cfg, after, name)
    root = plan["root"]
    return {
        "folder": plan["target"].parent.relative_to(root).as_posix(),
        "new_folder": plan["new_folder"].name,
        "rows": _chapter_rows(plan),
        "mentions": _mention_list(plan["edits"]),
        "expected_hashes": {e["path"]: _hash(root / e["path"]) for e in plan["edits"]},
        "git_tracked": _tracked(root, [old for old, _ in plan["renames"]]),
    }


def apply_chapter_insert(root: Path, cfg: Config, after: str, name: str = "", *,
                         expected_hashes: dict[str, str] | None = None,
                         mentions: Iterable[str] | None = None, discuss_state: Any = None,
                         group_runtime: Any = None, git: bool = False) -> dict[str, Any]:
    """Make the new chapter the preview showed; Undo reverses all of it."""
    plan = plan_chapter_insert(root, cfg, after, name)
    root = plan["root"]
    chosen = set(mentions or ())
    _check_hashes(root, [root / e["path"] for e in plan["edits"]], expected_hashes)
    moved = {root / old: root / new for old, new in plan["files"]}
    undo_edits = _write_edits(root, plan["edits"],
                              lambda e: e["with_mentions"] if e["path"] in chosen else e["without_mentions"], moved)
    git_failed = _rename_all(root, plan["renames"], git)
    plan["new_folder"].mkdir()
    carry_renames(root, cfg, plan["files"], discuss_state=discuss_state, group_runtime=group_runtime, plans=False)
    pairs = _pairs(root, plan["renames"])
    new_folder = plan["new_folder"].relative_to(root).as_posix()
    undo_id = _save_undo(root, {"renames": pairs, "carry": plan["files"], "edits": undo_edits, "git": git,
                                "new_folder": new_folder})
    return {
        "folder": new_folder,
        "scene_path": plan["new_folder"].relative_to(plan["manuscript"]).as_posix() + "/",
        "renamed": len(pairs), "git_failed": git_failed, "undo_id": undo_id,
        "updated": sum(1 for e in undo_edits if e["path"] not in set(dict(plan["files"]).values())),
        "changed": [new_folder, *[p for pair in pairs for p in pair], *[n for _, n in plan["files"]],
                    *[e["path"] for e in undo_edits]],
    }
