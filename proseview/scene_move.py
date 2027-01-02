"""Move a scene to another chapter, keeping the book's numbering.

The scene takes a number in the target chapter (the next one by default) and
the scenes from there on move up one; with *close_gap*, the scenes after it in
its old chapter move down one. Files that name any moved scene can follow:
wikilinks, plans' ``scenes:`` entries, paths, scene URLs and short forms such
as ``ch08/04`` and ``ch08/04-06``. Undo goes through :func:`undo_insert`.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Iterable

from .config import Config
from .repo import read_repo_text
from .scene_order import (
    _LINK_SPAN_RE,
    _chapter_folders,
    _check_hashes,
    _chapter_number,
    _fix_scene_number,
    _fm_scene,
    _hash,
    _mention_list,
    _number_of,
    _pairs,
    _rename_all,
    _save_undo,
    _text_files,
    _title_of,
    _tracked,
    _write_edits,
    carry_renames,
)
from .scenes import load_spine, resolve_manuscript_dir, update_frontmatter_scalar


def plan_scene_move(root: Path, cfg: Config, path: str | Iterable[str], target: str, number: int | None = None,
                    close_gap: bool = True) -> dict[str, Any]:
    """*path* is a scene as the page knows it (``ch08/04-the-laptop.md``), or
    several from one chapter; *target* the chapter folder, repository-relative.
    The scenes land there in their current order from *number* on. Writes nothing."""
    from .obsidian import plan_link_renames_many

    root = root.resolve()
    manuscript = resolve_manuscript_dir(root, cfg.manuscript_subdir).resolve()
    spine = load_spine(root, cfg)
    by_key = {e.path.relative_to(manuscript).as_posix(): e for e in spine}
    keys = [path] if isinstance(path, str) else list(path)
    wanted = {str(k or "").strip() for k in keys}
    if not wanted or any(k not in by_key for k in wanted):
        raise FileNotFoundError("That scene is no longer in the manuscript")
    moving = [e.path for e in spine if e.path.relative_to(manuscript).as_posix() in wanted]
    source_folder = moving[0].parent
    if any(p.parent != source_folder for p in moving):
        raise ValueError("Pick scenes from one chapter.")
    chapters = _chapter_folders(root, manuscript, spine)
    folder = (root / str(target or "").strip("/")).resolve() if target else None
    if folder is None or not folder.is_dir() or not folder.is_relative_to(manuscript) or folder == manuscript:
        raise FileNotFoundError("Pick a chapter folder of the manuscript")
    if folder == source_folder:
        raise ValueError("The scene is already in that chapter.")
    titles = {e.path: _title_of(e.frontmatter) for e in spine}
    old_side = [e.path for e in spine if e.path.parent == source_folder]
    new_side = [e.path for e in spine if e.path.parent == folder]
    numbered = [_number_of(p.name) for p in new_side]
    own = {p: _number_of(p.name) for p in moving}
    # Where each numbered scene of both chapters ends up: (folder, number).
    where: dict[Path, tuple[Path, int]] = {}
    moves: list[tuple[Path, Path]] = []
    if all(n is None for n in numbered) and all(o is None for o in own.values()):
        # A book without numbers: the scenes keep their names.
        number = None
        arrivals = [folder / p.name for p in moving]
    elif any(n is None for n in numbered):
        raise ValueError(f"{folder.name} has scenes without numbers, so a numbered scene can't go in it. "
                         "Number that chapter first.")
    else:
        last = max((n[0] for n in numbered if n), default=0)
        width = max([len(n[1]) for n in numbered if n] or [len(o[1]) for o in own.values() if o] or [2])
        number = last + 1 if number is None else int(number)
        if not 1 <= number <= last + 1:
            raise ValueError(f"Pick a number from {1:0{width}d} to {last + 1:0{width}d}.")
        arrivals = []
        for i, p in enumerate(moving):
            o = own[p]
            arrivals.append(folder / f"{number + i:0{width}d}{o[2] if o else '-' + p.name}")
            where[p] = (folder, number + i)
        for p, n in zip(new_side, numbered):
            if n[0] >= number:
                moves.append((p, p.parent / f"{n[0] + len(moving):0{len(n[1])}d}{n[2]}"))
                where[p] = (folder, n[0] + len(moving))
    if close_gap:
        gone = sorted(o[0] for o in own.values() if o)
        for p in old_side:
            n = _number_of(p.name)
            if p in own or not n:
                continue
            down = sum(1 for g in gone if g < n[0])
            if down:
                moves.append((p, p.parent / f"{n[0] - down:0{len(n[1])}d}{n[2]}"))
                where[p] = (source_folder, n[0] - down)
    moves.extend(zip(moving, arrivals))
    sources = {old for old, _ in moves}
    for _, new in moves:
        if (new.exists() or new.is_symlink()) and new not in sources:
            raise FileExistsError(f"{new.relative_to(root).as_posix()} already exists")
    names = [new.name.casefold() for old, new in moves if new.parent == folder]
    names += [p.name.casefold() for p in new_side if p not in sources]
    if len(set(names)) != len(names):
        raise ValueError("Two scenes in that chapter would get the same name. Rename one first.")

    # scene: numbers that equal the file's number follow it.
    scene_fix: dict[Path, tuple[int, int]] = {}
    for p, (_, new_n) in where.items():
        old = _number_of(p.name)
        if old is None:
            continue
        old_n = old[0]
        if old_n != new_n and _fm_scene(read_repo_text(p)) == old_n:
            scene_fix[p] = (old_n, new_n)
    # chapter: follows when it named the old chapter: the target's own value
    # ("II. The Pool of Tears"), or its folder number.
    by_path = {e.path: e for e in spine}

    def common(paths: list[Path]) -> str:
        values = {str(by_path[p].frontmatter.get("chapter", "")).strip() for p in paths}
        return values.pop() if len(values) == 1 else ""

    old_ch, new_ch = _chapter_number(source_folder.name), _chapter_number(folder.name)
    old_common, new_common = common(old_side), common(new_side)
    chapter_fix: dict[Path, tuple[str, str]] = {}
    for p in moving:
        value = str(by_path[p].frontmatter.get("chapter", "")).strip()
        names_old = value and (value == old_common or (value.isdigit() and old_ch and int(value) == int(old_ch[1])))
        fix = (value, new_common) if names_old and new_common else \
            (value, str(int(new_ch[1]))) if names_old and value.isdigit() and new_ch else None
        if fix and fix[0] != fix[1]:
            chapter_fix[p] = fix

    edits, split = _move_text_edits(root, manuscript, source_folder, folder, moves, where,
                                    scene_fix, chapter_fix, plan_link_renames_many)
    return {"root": root, "manuscript": manuscript, "moving": moving, "source_folder": source_folder,
            "folder": folder, "arrivals": arrivals, "number": number, "moves": moves, "titles": titles,
            "old_side": old_side, "new_side": new_side, "chapters": chapters, "scene_fix": scene_fix,
            "chapter_fix": chapter_fix, "edits": edits, "split": split, "close_gap": close_gap}


def _forms(root: Path, manuscript: Path, folder: Path) -> list[str]:
    forms = [folder.relative_to(root).as_posix(), folder.relative_to(manuscript).as_posix()]
    return list(dict.fromkeys(forms))


def _move_text_edits(root: Path, manuscript: Path, source_folder: Path, folder: Path,
                     moves: list[tuple[Path, Path]], where: dict[Path, tuple[Path, int]],
                     scene_fix: dict[Path, tuple[int, int]], chapter_fix: dict[Path, tuple[str, str]],
                     plan_link_renames_many: Any) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    mapping = {old.relative_to(root).as_posix(): new.relative_to(root).as_posix() for old, new in moves}
    links = {c["path"]: c for c in plan_link_renames_many(root, mapping)}
    # Every old way of naming a moved file, and what it becomes.
    table: dict[str, str] = {}
    for old, new in moves:
        old_root, new_root = old.relative_to(root).as_posix()[:-3], new.relative_to(root).as_posix()[:-3]
        old_ms, new_ms = old.relative_to(manuscript).as_posix()[:-3], new.relative_to(manuscript).as_posix()[:-3]
        table[old_root] = new_root
        table[old_ms] = new_ms
        table[old_ms.replace("/", "%2F")] = new_ms.replace("/", "%2F")
        if re.search(r"[\d_\-.]", old.stem) and not old.stem.isdigit():
            table[old.stem] = new.stem
    # Short forms (ch08/04): each scene's old address, and its new one.
    forms = {f: source_folder for f in _forms(root, manuscript, source_folder)}
    forms.update({f: folder for f in _forms(root, manuscript, folder)})
    address = {(p.parent, old[0]): where[p] for p in where if (old := _number_of(p.name))}

    def short(form: str, new_folder: Path, n: int, digits: int) -> str:
        # The same style (book-relative or manuscript-relative) as was written.
        style = _forms(root, manuscript, forms[form]).index(form)
        target_forms = _forms(root, manuscript, new_folder)
        return f"{target_forms[min(style, len(target_forms) - 1)]}/{n:0{digits}d}"

    refs = re.compile(r"(?<![\w.\-/])(" + "|".join(re.escape(f) for f in sorted(forms, key=len, reverse=True))
                      + r")/(\d+)(?:-(\d+))?(?![\w\-/])(?!\.\w)")
    pattern = re.compile(r"(?:(?<![\w.\-/])|(?<=#/scene/))("
                         + "|".join(re.escape(k) for k in sorted(table, key=len, reverse=True))
                         + r")(?![\w\-])(?!\.(?!md\b)\w)")

    def shift_ref(match: re.Match[str]) -> tuple[str, bool]:
        """The new text for ch08/04 or ch08/03-05, and whether the move splits it:
        then the same scenes at their new addresses ("ch08/02-03, ch10/05")."""
        form, first, last = match.group(1), match.group(2), match.group(3)
        chapter = forms[form]
        lo, hi = int(first), int(last or first)
        found = [address.get((chapter, n)) for n in range(lo, hi + 1) if (chapter, n) in address]
        if not found:
            return match.group(0), False
        if last is None:
            new_folder, n = found[0]
            return short(form, new_folder, n, len(first)), False
        # Numbers in the range that stay put keep their place.
        ends = [address.get((chapter, n), (chapter, n)) for n in range(lo, hi + 1)]
        groups: dict[Path, list[int]] = {}
        for f, n in ends:
            groups.setdefault(f, []).append(n)
        if len(groups) == 1:
            # Still one chapter: the range's ends move, as with New scene.
            nums = sorted(n for _, n in ends)
            a, b = nums[0], nums[-1]
            return short(form, ends[0][0], a, len(first)) + (f"-{b:0{len(last)}d}" if b != a else ""), False
        parts = []
        for f, nums in groups.items():
            nums = sorted(nums)
            runs = [[nums[0], nums[0]]]
            for n in nums[1:]:
                if n == runs[-1][1] + 1:
                    runs[-1][1] = n
                else:
                    runs.append([n, n])
            parts += [short(form, f, a, len(first)) + (f"-{b:0{len(last)}d}" if b != a else "") for a, b in runs]
        return ", ".join(parts), len(parts) > 1

    def rewrite(line: str) -> tuple[str, int, list[tuple[str, str]]]:
        count, splits = 0, []

        def one(match: re.Match[str]) -> str:
            nonlocal count
            count += 1
            return table[match.group(1)]

        def one_ref(match: re.Match[str]) -> str:
            nonlocal count
            out, split = shift_ref(match)
            if split:
                splits.append((match.group(0), out))
            count += out != match.group(0)
            return out

        def part(text: str) -> str:
            # Short forms first: "ch08/04" is never a file name in the table.
            return pattern.sub(one, refs.sub(one_ref, text))

        out, last = [], 0
        for span in _LINK_SPAN_RE.finditer(line):
            out.append(part(line[last:span.start()]))
            out.append(span.group(0))
            last = span.end()
        out.append(part(line[last:]))
        return "".join(out), count, splits

    edits, split_refs = [], []
    for path in _text_files(root):
        rel = path.relative_to(root).as_posix()
        link = links.get(rel)
        fix = scene_fix.get(path)
        chapter = chapter_fix.get(path)
        try:
            original = read_repo_text(path)
        except (OSError, UnicodeError):
            continue
        if not link and not fix and not chapter and not pattern.search(original) and not refs.search(original):
            continue
        lines = (link["updated"] if link else original).split("\n")
        mentions = []
        for i, line in enumerate(lines):
            updated, count, splits = rewrite(line)
            for before, after in splits:
                split_refs.append({"path": rel, "line": i + 1, "before": before, "after": after})
            if updated != line:
                lines[i] = updated
                mentions.append({"line": i + 1, "text": line.strip()[:160], "count": count})
        with_mentions, without = "\n".join(lines), original
        if fix:
            with_mentions, without = _fix_scene_number(with_mentions, *fix), _fix_scene_number(without, *fix)
        if chapter:
            with_mentions = update_frontmatter_scalar(with_mentions, "chapter", chapter[1])
            without = update_frontmatter_scalar(without, "chapter", chapter[1])
        if with_mentions == original:
            continue
        edits.append({"path": rel, "before": original, "links": link["count"] if link else 0,
                      "mentions": mentions, "with_mentions": with_mentions, "without_mentions": without})
    return edits, split_refs


def _rows(plan: dict[str, Any], side: str) -> list[dict[str, Any]]:
    moved = dict(plan["moves"])
    titles = plan["titles"]
    rows = []
    for p in plan["old_side" if side == "from" else "new_side"]:
        if p in plan["moving"]:
            rows.append({"kind": "deleted", "name": p.name, "title": titles.get(p, ""),
                         "pill": "Moves to " + plan["folder"].name})
            continue
        new = moved.get(p, p)
        row = {"kind": "after" if p in moved else "same", "name": new.name, "title": titles.get(p, "")}
        if p in moved:
            row["from"] = p.name
        rows.append(row)
    if side == "to":
        arriving = [{"kind": "new", "name": new.name, "title": titles.get(old, ""), "pill": "Moves here"}
                    for old, new in zip(plan["moving"], plan["arrivals"])]
        at = next((i for i, r in enumerate(rows) if r.get("from")), len(rows))
        rows[at:at] = arriving
    return rows


def preview_scene_move(root: Path, cfg: Config, path: str | Iterable[str], target: str = "",
                       number: int | None = None, close_gap: bool = True) -> dict[str, Any]:
    """With no *target*, the chapter after the scenes' own (or before it, for
    the last chapter)."""
    keys = [path] if isinstance(path, str) else list(path)
    targets = move_targets(root, cfg, keys[0] if keys else "")
    if not target:
        manuscript = resolve_manuscript_dir(root.resolve(), cfg.manuscript_subdir).resolve()
        own = (manuscript / keys[0]).parent.relative_to(root.resolve()).as_posix() if keys else ""
        names = [t["path"] for t in targets]
        after = [t for t in names if t > own]
        target = (after or names[-1:] or [""])[0]
    plan = plan_scene_move(root, cfg, keys, target, number, close_gap)
    root, manuscript = plan["root"], plan["manuscript"]
    hashes = {e["path"]: _hash(root / e["path"]) for e in plan["edits"]}
    for old, _ in plan["moves"]:
        hashes[old.relative_to(root).as_posix()] = _hash(old)
    first = _number_of(plan["arrivals"][0].name)
    chapters = {tuple(v) for v in plan["chapter_fix"].values()}
    return {
        "targets": targets,
        "from": plan["source_folder"].relative_to(root).as_posix(),
        "to": plan["folder"].relative_to(root).as_posix(),
        "scenes": [{"path": p.relative_to(manuscript).as_posix(), "name": p.name, "title": plan["titles"].get(p, ""),
                    "checked": p in plan["moving"]} for p in plan["old_side"]],
        "new_names": [p.name for p in plan["arrivals"]],
        "number": plan["number"], "width": len(first[1]) if first and plan["number"] else 0,
        "rows_from": _rows(plan, "from"), "rows_to": _rows(plan, "to"),
        "renamed": len(plan["moves"]) - len(plan["moving"]),
        "chapter": list(chapters.pop()) if len(chapters) == 1 else None,
        "mentions": [{**m, "splits": [r for r in plan["split"] if r["path"] == m["path"]]}
                     for m in _mention_list(plan["edits"])],
        "expected_hashes": hashes,
        "git_tracked": _tracked(root, [old for old, _ in plan["moves"]]),
    }


def move_targets(root: Path, cfg: Config, path: str) -> list[dict[str, Any]]:
    """The chapters a scene can move to: every other chapter folder, in order."""
    root = root.resolve()
    manuscript = resolve_manuscript_dir(root, cfg.manuscript_subdir).resolve()
    spine = load_spine(root, cfg)
    source = next((e.path for e in spine if e.path.relative_to(manuscript).as_posix() == path), None)
    out = []
    for folder in _chapter_folders(root, manuscript, spine):
        if folder == (source.parent if source else None):
            continue
        label = next((e.chapter_title for e in spine if e.path.parent == folder and e.chapter_title), "")
        out.append({"path": folder.relative_to(root).as_posix(), "name": folder.name, "title": label})
    return out


def apply_scene_move(root: Path, cfg: Config, path: str | Iterable[str], target: str, number: int | None = None, *,
                     close_gap: bool = True, expected_hashes: dict[str, str] | None = None,
                     mentions: Iterable[str] | None = None, discuss_state: Any = None,
                     group_runtime: Any = None, git: bool = False) -> dict[str, Any]:
    """Move the scenes as the preview showed; one Undo reverses all of it."""
    plan = plan_scene_move(root, cfg, path, target, number, close_gap)
    root = plan["root"]
    chosen = set(mentions or ())
    _check_hashes(root, [old for old, _ in plan["moves"]] + [root / e["path"] for e in plan["edits"]],
                  expected_hashes)
    undo_edits = _write_edits(root, plan["edits"],
                              lambda e: e["with_mentions"] if e["path"] in chosen else e["without_mentions"],
                              dict(plan["moves"]))
    pairs = _pairs(root, plan["moves"])
    git_failed = _rename_all(root, plan["moves"], git)
    carry_renames(root, cfg, pairs, discuss_state=discuss_state, group_runtime=group_runtime, plans=False)
    undo_id = _save_undo(root, {"renames": pairs, "edits": undo_edits, "git": git})
    first = plan["arrivals"][0]
    return {
        "path": first.relative_to(root).as_posix(), "scene_path": first.relative_to(plan["manuscript"]).as_posix(),
        "moved": len(plan["moving"]), "renamed": len(pairs) - len(plan["moving"]), "git_failed": git_failed,
        "undo_id": undo_id,
        "updated": sum(1 for e in undo_edits if e["path"] not in {n for _, n in pairs}),
        "changed": [p for pair in pairs for p in pair] + [e["path"] for e in undo_edits],
    }
