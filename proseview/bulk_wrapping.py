"""Verified scene reflow with guarded writes and a durable batch undo journal."""
from __future__ import annotations

from collections import OrderedDict
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import threading
from typing import Any
import uuid

from .config import Config
from .repo import atomic_write_text, record_file_backup, require_utf8_file, resolve_visible_repository_path
from .scenes import collect_scene_stats, resolve_manuscript_dir
from .wrapping import rewrap_markdown, validate_width, wrapping_equivalent

_LOCK = threading.RLock()
_SCANS: OrderedDict[str, dict] = OrderedDict()
MAX_SCANS = 10
MAX_BATCHES = 10


def _selection(value: Any) -> list[str]:
    if not isinstance(value, list) or not value or any(not isinstance(p, str) or not p for p in value):
        raise ValueError("Select at least one scene")
    return list(dict.fromkeys(value))


def _journal_dir(root: Path) -> Path:
    folder = root / ".proseview" / "wrapping-batches"
    if not folder.resolve().is_relative_to(root.resolve()):
        raise ValueError("The batch history must stay inside the book folder")
    return folder


def _persist(root: Path, batch: dict) -> None:
    folder = _journal_dir(root)
    folder.mkdir(parents=True, exist_ok=True)
    atomic_write_text(folder / (batch["id"] + ".json"), json.dumps(batch, ensure_ascii=False))


def _batch(root: Path, batch_id: str) -> dict:
    if not re.fullmatch(r"[a-f0-9]{32}", batch_id):
        raise ValueError("That wrapping batch is unavailable")
    path = _journal_dir(root) / (batch_id + ".json")
    if path.is_symlink():
        raise ValueError("That wrapping batch is unavailable")
    try:
        batch = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError("That wrapping batch is unavailable. Scene History still keeps its backups.") from exc
    if not isinstance(batch, dict) or batch.get("root") != str(root.resolve()) or batch.get("id") != batch_id:
        raise ValueError("That wrapping batch belongs to another book")
    if not isinstance(batch.get("entries"), list) or any(
        not isinstance(entry, dict) or any(not isinstance(entry.get(key), str)
                                          for key in ("repo_path", "scene_path", "before", "after"))
        for entry in batch["entries"]
    ):
        raise ValueError("That wrapping batch is incomplete. Use Scene History to restore its backups.")
    validate_width(batch.get("width"))
    return batch


def _receipt(batch: dict) -> dict:
    pending = [e for e in batch["entries"] if not e.get("restored")]
    return {"id": batch["id"], "width": batch["width"], "created": batch["created"],
            "scene_count": len(pending), "paths": [e["scene_path"] for e in pending]}


def _last_batch(root: Path) -> dict | None:
    files = sorted(_journal_dir(root).glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
    for file in files:
        try:
            batch = _batch(root, file.stem)
            receipt = _receipt(batch)
            if receipt["scene_count"]:
                return receipt
        except (ValueError, OSError):
            continue
    return None


def catalog(root: Path, cfg: Config) -> dict:
    root = root.resolve()
    manuscript = resolve_manuscript_dir(root, cfg.manuscript_subdir).resolve()
    scenes = []
    for scene in collect_scene_stats(root, cfg, lexical=False):
        rel = (root / scene.path).relative_to(manuscript).as_posix()
        folder = Path(rel).parent.as_posix()
        scenes.append({"path": rel, "repo_path": scene.path.as_posix(),
                       "chapter_key": folder, "chapter": scene.chapter or (folder if folder != "." else "Manuscript"),
                       "title": scene.title})
    with _LOCK:
        return {"ok": True, "scenes": scenes, "width": cfg.wrap_width, "last_batch": _last_batch(root)}


def scan(root: Path, cfg: Config, paths: Any, width: int) -> dict:
    root = root.resolve()
    validate_width(width)
    wanted = _selection(paths)
    available = {s["path"]: s for s in catalog(root, cfg)["scenes"]}
    if any(path not in available for path in wanted):
        raise ValueError("The selection contains a file outside the current manuscript scenes. Refresh the list.")
    files, snapshots = [], {}
    for path in wanted:
        info = dict(available[path])
        try:
            target = resolve_visible_repository_path(root, info["repo_path"])
            require_utf8_file(target)
            raw = target.read_bytes().decode("utf-8")
            result = rewrap_markdown(raw, width, reflow_short_lines=True)
            info.update({"changed_paragraphs": result["changed_paragraphs"],
                         "skipped_paragraphs": result["skipped_paragraphs"],
                         "paragraphs": [p for p in result["paragraphs"] if p["changed"]],
                         "status": "ready" if result["changed_paragraphs"] else "unchanged"})
            snapshots[path] = {"repo_path": info["repo_path"], "before": raw, "after": result["content"],
                               "changed_paragraphs": result["changed_paragraphs"]}
        except (ValueError, OSError) as exc:
            info.update({"status": "error", "error": str(exc), "changed_paragraphs": 0,
                         "skipped_paragraphs": 0, "paragraphs": []})
        files.append(info)
    scan_id = uuid.uuid4().hex
    with _LOCK:
        _SCANS[scan_id] = {"root": str(root), "files": snapshots, "width": width,
                           "manuscript": str(resolve_manuscript_dir(root, cfg.manuscript_subdir).resolve()),
                           "consumed": False}
        while len(_SCANS) > MAX_SCANS:
            _SCANS.popitem(last=False)
    return {"ok": True, "scan_id": scan_id, "files": files, "width": width}


def apply(root: Path, cfg: Config, scan_id: str, paths: Any) -> dict:
    root = root.resolve()
    wanted = _selection(paths)
    with _LOCK:
        preview = _SCANS.get(scan_id)
        if not preview or preview["root"] != str(root) or preview["consumed"]:
            raise ValueError("This scan is no longer available. Scan the scenes again.")
        if preview["manuscript"] != str(resolve_manuscript_dir(root, cfg.manuscript_subdir).resolve()):
            raise ValueError("The manuscript folder changed. Scan the scenes again.")
        # Validate the entire selection before writing even the first file.
        if any(p not in preview["files"] or not preview["files"][p]["changed_paragraphs"] for p in wanted):
            raise ValueError("Apply only scenes with changes in this scan")
        batch = {"id": uuid.uuid4().hex, "root": str(root), "width": preview["width"],
                 "created": datetime.now(timezone.utc).isoformat(), "entries": []}
        conflicts, changed = [], []
        for path in wanted:
            entry = dict(preview["files"][path], scene_path=path, restored=False)
            try:
                target = resolve_visible_repository_path(root, entry["repo_path"])
                if target.read_bytes() != entry["before"].encode("utf-8"):
                    raise ValueError("Changed since the scan. Scan again to include it.")
                if not wrapping_equivalent(entry["before"], entry["after"]):
                    raise ValueError("Markdown verification failed; left as written.")
                batch["entries"].append(entry)
            except (ValueError, OSError) as exc:
                conflicts.append({"path": path, "reason": str(exc)})
        if not batch["entries"]:
            return {"ok": True, "changed": [], "conflicts": conflicts, "batch": None}
        # Persist every original before the first write. A crash between a file
        # write and the receipt is recoverable by comparing its exact contents.
        _persist(root, batch)
        # Consumed even if every write below fails: those failures mean the
        # file changed after the scan, so a fresh scan is the right next step.
        preview["consumed"] = True
        for entry in batch["entries"]:
            try:
                target = resolve_visible_repository_path(root, entry["repo_path"])
                if target.read_bytes() != entry["before"].encode("utf-8"):
                    raise ValueError("Changed since the scan. Scan again to include it.")
                record_file_backup(root, target, entry["before"], "Rewrap scenes")
                if target.read_bytes() != entry["before"].encode("utf-8"):
                    raise ValueError("Changed while preparing the save; left as written.")
                atomic_write_text(target, entry["after"])
                changed.append({"path": entry["scene_path"], "repo_path": entry["repo_path"],
                                "paragraphs": entry["changed_paragraphs"]})
            except (ValueError, OSError) as exc:
                entry["restored"] = True  # This batch never wrote this file.
                conflicts.append({"path": entry["scene_path"], "reason": str(exc)})
        _persist(root, batch)
        # Keep a small number of complete originals; ordinary scene backups
        # remain available independently of these batch receipts.
        journals = sorted(_journal_dir(root).glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
        for old in journals[MAX_BATCHES:]:
            try:
                old.unlink()
            except OSError:
                pass
        return {"ok": True, "changed": changed, "conflicts": conflicts,
                "batch": _receipt(batch) if changed else None}


def undo(root: Path, batch_id: str) -> dict:
    root = root.resolve()
    with _LOCK:
        batch = _batch(root, batch_id)
        restored, conflicts = [], []
        for entry in batch["entries"]:
            if entry.get("restored"):
                continue
            try:
                target = resolve_visible_repository_path(root, entry["repo_path"])
                current = target.read_bytes()
                before, after = entry["before"], entry["after"]
                if current == before.encode("utf-8"):
                    entry["restored"] = True
                    continue
                if current != after.encode("utf-8"):
                    raise ValueError("Edited after wrapping; kept the newer version. Its earlier source is in History.")
                if not wrapping_equivalent(after, before):
                    raise ValueError("Markdown verification failed; nothing was restored.")
                record_file_backup(root, target, after, "Undo rewrap scenes")
                if target.read_bytes() != current:
                    raise ValueError("Changed while preparing Undo; kept the newer version.")
                atomic_write_text(target, before)
                entry["restored"] = True
                restored.append({"path": entry["scene_path"], "repo_path": entry["repo_path"]})
            except (ValueError, OSError) as exc:
                conflicts.append({"path": entry["scene_path"], "reason": str(exc)})
        # One write for the whole batch: the journal holds every scene's full
        # text, so writing it per scene costs O(N²). Nothing is lost if Undo
        # stops partway; a scene already back to its original is recognised
        # by its contents (above) and counted as restored next time.
        _persist(root, batch)
        receipt = _receipt(batch)
        return {"ok": True, "restored": restored, "conflicts": conflicts,
                "batch": receipt if receipt["scene_count"] else None}
