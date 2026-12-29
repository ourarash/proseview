"""Vault discovery and local book choices shared by the dashboard and CLI."""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import re
from typing import Any

from . import books
from .config import Config, manuscript_exclusions
from .longform import discover_drafts, markdown_files, read_draft
from .repo import atomic_write_text, resolve_visible_repository_path
from .scenes import load_spine

BOOK_FIELDS = ("manuscript_path", "longform_index", "parts", "chapter_per_file", "natural_sort",
               "exclude_dirs", "characters_path")
_EXCLUDED_NAMES = {"notes", "characters", "world", "research", "images", "attachments", "templates",
                   "daily", "daily notes", "zettelkasten", "projects", "reading", "archive"}
_CHAPTER = re.compile(r"^(?:(?:chapter|ch)\s*[-_. ]?\s*\d+|\d+[ ._-])", re.I)
_PART = re.compile(r"^part(?:[ ._-]|\d)", re.I)


def _choice_file(root: Path) -> Path:
    key = hashlib.sha256(str(root.resolve()).encode()).hexdigest()
    return books._books_file().parent / "book-choices" / f"{key}.json"


def _has_shared_layout(raw: dict) -> bool:
    return "longform_index" in raw or "manuscript_path" in raw


def _shared_options(cfg: Config, raw: dict) -> dict:
    return {key: getattr(cfg, key) for key in BOOK_FIELDS if key in raw}


def _read_choice(root: Path, raw: dict) -> dict:
    if _has_shared_layout(raw):
        return {}
    try:
        choice = json.loads(_choice_file(root).read_text(encoding="utf-8")).get("choice")
        if isinstance(choice, dict):
            return {key: choice[key] for key in BOOK_FIELDS if key in choice and key not in raw}
    except (OSError, ValueError, AttributeError):
        pass
    return {}


def _folder(root: Path, value: str, *, exists: bool = True) -> Path:
    path = resolve_visible_repository_path(root, value)
    if exists and not path.is_dir():
        raise ValueError(f"Folder not found: {value}")
    return path


def _detect_characters(root: Path, folder: Path) -> str | None:
    for candidate in (folder / "Characters", root / "Characters", root / "Story Bible" / "Characters"):
        if not candidate.is_dir():
            continue
        relative = candidate.relative_to(root).as_posix()
        try:
            resolve_visible_repository_path(root, relative)
        except (OSError, ValueError):
            continue
        return relative
    return None


def _draft_settings(root: Path, cfg: Config, *, detect_characters: bool = False) -> Config:
    root = root.resolve()
    draft = read_draft(root, cfg.longform_index)
    if draft.format != "scenes":
        raise ValueError("Single-file Longform drafts aren't supported yet.")
    manuscript = draft.folder.relative_to(root).as_posix()
    cfg = cfg.with_overrides(manuscript_path=manuscript + "/", longform_title=draft.draft_title or draft.title)
    if detect_characters and (characters := _detect_characters(root, draft.folder)):
        cfg = cfg.with_overrides(characters_path=characters, inferred_characters_path=characters)
    return cfg


def book_config(root: Path, cfg: Config, raw: dict, *, discovery=None) -> Config:
    """Resolve shared layout first, then a local choice, then vault discovery."""
    if cfg.longform_index:
        try:
            return _draft_settings(root, cfg, detect_characters="characters_path" not in raw)
        except (OSError, ValueError) as exc:
            return cfg.with_overrides(book_setup_issue=str(exc), book_setup_required=True)
    if _has_shared_layout(raw):
        return cfg
    local = _read_choice(root, raw)
    if local:
        try:
            choice = validate_choice(root, {**local, **_shared_options(cfg, raw)})
            chosen = cfg.with_overrides(**choice)
            return _draft_settings(root, chosen) if chosen.longform_index else chosen
        except (OSError, ValueError) as exc:
            return cfg.with_overrides(book_setup_issue=str(exc), book_setup_required=True)
    if (root / cfg.manuscript_subdir).is_dir() or not (root / ".obsidian").is_dir():
        return cfg
    drafts, errors = discover_drafts(root) if discovery is None else discovery
    if len(drafts) == 1 and not errors and drafts[0].format == "scenes":
        draft = drafts[0]
        chosen = cfg.with_overrides(longform_index=draft.index.relative_to(root.resolve()).as_posix())
        return _draft_settings(root, chosen, detect_characters="characters_path" not in raw)
    message = errors[0] if errors else "Single-file Longform drafts aren't supported yet." if (
        drafts and all(draft.format == "single" for draft in drafts)
    ) else ""
    return cfg.with_overrides(book_setup_issue=message, book_setup_required=bool(drafts or errors))


def validate_choice(root: Path, values: dict, *, default_characters_path: str | None = None) -> dict:
    root = root.resolve()
    index = str(values.get("longform_index") or "")
    manuscript = root if index else _folder(root, str(values.get("manuscript_path") or "."))
    if index:
        draft = read_draft(root, index)
        if draft.format != "scenes":
            raise ValueError("Single-file Longform drafts aren't supported yet.")
        index = draft.index.relative_to(root).as_posix()
        manuscript = draft.folder
    characters_path = values.get("characters_path", default_characters_path)
    if characters_path is None and index:
        characters_path = _detect_characters(root, manuscript)
    characters = _folder(root, str(characters_path or Config().characters_path), exists=False)
    switches = {}
    for name in ("parts", "chapter_per_file", "natural_sort"):
        switch = values.get(name, False)
        if not isinstance(switch, bool):
            raise ValueError(f"{name} must be on or off")
        switches[name] = switch
    return dict(manuscript_path=manuscript.relative_to(root).as_posix() + "/", longform_index=index,
                characters_path=characters.relative_to(root).as_posix() + "/",
                exclude_dirs=manuscript_exclusions(values.get("exclude_dirs")), **switches)


def save_choice(root: Path, values: dict, *, share: bool = False) -> Config:
    from .config import _parse_yaml

    root = root.resolve()
    path = root / ".proseview.yaml"
    raw = _parse_yaml(path.read_text(encoding="utf-8-sig")) if path.is_file() else {}
    choice = validate_choice(root, values, default_characters_path=raw.get("characters_path"))
    if share:
        from io import StringIO
        from ruamel.yaml import YAML

        writer = YAML()
        writer.preserve_quotes = True
        existing = writer.load(path) if path.is_file() else {}
        existing = existing if existing is not None else {}
        for key, value in choice.items():
            existing[key] = list(value) if isinstance(value, tuple) else value
        output = StringIO()
        writer.dump(existing, output)
        atomic_write_text(path, output.getvalue())
    local = _choice_file(root)
    local.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_text(local, json.dumps({"choice": choice}) + "\n")
    return Config.load(root)


@dataclass
class FolderEvidence:
    direct: list[str]
    children: set[str]


def _evidence(root: Path, files: list[Path]) -> dict[Path, FolderEvidence]:
    folders: dict[Path, FolderEvidence] = {root: FolderEvidence([], set())}
    for file in files:
        parts = file.relative_to(root).parts
        if len(parts) > 6 or file.name.lower() == "readme.md":
            continue
        folders.setdefault(file.parent, FolderEvidence([], set())).direct.append(file.stem)
        for directory in file.parent.parents:
            if not directory.is_relative_to(root):
                break
            child = file.relative_to(directory).parts[0]
            folders.setdefault(directory, FolderEvidence([], set())).children.add(child)
    return folders


def candidates(root: Path) -> dict[str, Any]:
    root = root.resolve()
    path = root / ".proseview.yaml"
    from .config import _parse_yaml

    raw = _parse_yaml(path.read_text(encoding="utf-8-sig")) if path.is_file() else {}
    files = list(markdown_files(root))
    drafts, errors = discover_drafts(root, paths=files)
    configured = Config._from_raw(raw)
    cfg = book_config(root, configured, raw, discovery=(drafts, errors))
    options: list[tuple[float, dict]] = []
    for draft in drafts:
        index = draft.index.relative_to(root).as_posix()
        folder = draft.folder.relative_to(root).as_posix()
        characters = configured.characters_path
        if "characters_path" not in raw:
            characters = _detect_characters(root, draft.folder) or characters
        options.append((10000, {"path": folder, "index": index, "name": draft.draft_title or draft.title,
                               "unsupported": draft.format == "single", "natural_sort": False,
                               "characters_path": characters}))
    folders = _evidence(root, files)
    for folder, evidence in folders.items():
        rel = folder.relative_to(root)
        if len(rel.parts) > 3 or any(part.casefold() in _EXCLUDED_NAMES for part in rel.parts):
            continue
        children = {name for name in evidence.children if name.casefold() not in _EXCLUDED_NAMES}
        chapter_children = sum(bool(_CHAPTER.match(name)) for name in children)
        flat_chapters = sum(bool(_CHAPTER.match(name)) for name in evidence.direct)
        part_children = sum(bool(_PART.match(name)) for name in children)
        score = flat_chapters * 8 + chapter_children * 11 + part_children * 28
        if not score and folder != root:
            score = min(len(evidence.direct), 6)
        if not score and folder != root:
            continue
        characters = _detect_characters(root, folder) or cfg.characters_dir
        options.append((score, {"path": rel.as_posix(), "name": rel.as_posix(),
                               "parts": part_children > 0, "chapter_per_file": flat_chapters > 0 and not children,
                               "natural_sort": bool(score > 6),
                               "exclude_dirs": sorted(evidence.children - children),
                               "characters_path": characters}))
    return {"options": [option for _, option in sorted(options, key=lambda item: (-item[0], item[1]["path"]))],
            "errors": list(dict.fromkeys(([cfg.book_setup_issue] if cfg.book_setup_issue else []) + errors)),
            "current": {key: getattr(cfg, key) for key in BOOK_FIELDS}}


def preview(root: Path, values: dict) -> dict:
    from .config import _parse_yaml

    path = root / ".proseview.yaml"
    raw = _parse_yaml(path.read_text(encoding="utf-8-sig")) if path.is_file() else {}
    base = Config._from_raw(raw)
    settings = validate_choice(root, values, default_characters_path=raw.get("characters_path"))
    shared_layout = _has_shared_layout(raw)
    shared_options = {} if shared_layout else _shared_options(base, raw)
    cfg = base.with_overrides(**{**settings, **shared_options})
    spine = load_spine(root, cfg)
    return {"path": cfg.manuscript_subdir, "scene_count": len(spine),
            "chapter_count": len({entry.chapter_id for entry in spine}), "excluded": list(cfg.exclude_dirs),
            "shared_layout": shared_layout, "shared_options": bool(shared_options)}
