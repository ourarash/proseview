"""Repo file tree for the dashboard's file browser and preview surface.

Walks the top-level folders listed in ``cfg.repo_tab.folders`` (plans,
continuity, outline, story-bible, docs, templates by default) and returns a
nested tree that the client renders. Manuscript content is excluded on
purpose: the Scene tab already covers it.

File bodies are embedded inline for files at or below
``cfg.repo_tab.preview_max_bytes`` so the dashboard can preview without a
server round-trip. Oversized files and non-text files carry metadata only;
the client renders a warning instead of loading their contents into the DOM.

The returned structure is JSON-safe so the generator can embed it directly
with ``json.dumps``.
"""

from __future__ import annotations

import codecs
import difflib
from datetime import datetime, timedelta, timezone
import os
from pathlib import Path
import re
import shutil
import tempfile
from typing import TYPE_CHECKING, Any
import unicodedata
import uuid

if TYPE_CHECKING:
    from .scenes import SpineScene

from .config import Config

TEXT_SUFFIXES: frozenset[str] = frozenset({
    ".md", ".markdown", ".txt", ".yaml", ".yml",
    ".json", ".toml", ".cfg", ".ini", ".rst",
})
CONTEXT_FILE_MAX_BYTES = 512 * 1024
CONTEXT_SKIP_DIRS: frozenset[str] = frozenset({
    ".git", ".proseview", ".pytest_cache", ".mypy_cache", ".ruff_cache",
    "node_modules", "__pycache__",
    # Skills are instructions to an agent, not story material. Prosview writes
    # its own defaults in here, and a manuscript view that counted them as
    # scenes would be reporting its own furniture back as prose.
    ".proseview/skills",
})


def _read_utf8_text(path: Path, max_bytes: int) -> str | None:
    """Read a bounded UTF-8 text file, rejecting binary-looking content."""
    try:
        if path.stat().st_size > max_bytes:
            return None
        payload = path.read_bytes()
    except OSError:
        return None
    if b"\x00" in payload:
        return None
    try:
        return payload.decode("utf-8-sig")
    except UnicodeDecodeError:
        return None


def is_context_text_file(path: Path, max_file_bytes: int = CONTEXT_FILE_MAX_BYTES) -> bool:
    """Return whether *path* is attachable UTF-8 repository context.

    Discuss is intentionally not limited to the dashboard preview suffixes:
    source files, templates, prompts, and extensionless text files are useful
    agent context too. Binary, malformed, and oversized files stay outside the
    browser inventory and are rejected again at the API boundary.
    """
    return path.is_file() and _read_utf8_text(path, max_file_bytes) is not None


def _iso_mtime(path: Path) -> str:
    ts = path.stat().st_mtime
    return (
        datetime.fromtimestamp(ts, tz=timezone.utc)
        .astimezone()
        .isoformat(timespec="seconds")
    )


def decode_repo_bytes(payload: bytes) -> tuple[str, bool]:
    """``(text, is_utf8)`` for bytes from the user's repository.

    ``utf-8-sig``, not ``utf-8``: a byte-order mark is invisible but it sits
    *before* the ``---`` that opens frontmatter, so the block fails to match and
    every field is silently lost -- the title falls back to the filename and the
    metadata leaks into the prose, inflating word counts and polluting search.
    Files exported from Word or written by Windows editors carry one routinely.

    Anything else still reads, so one odd file cannot take the page down:
    UTF-16 by its byte-order mark, otherwise Windows-1252, which is what
    older Windows editors wrote. *is_utf8* is False then, and such a file is
    not saved back from the dashboard (see :func:`require_utf8_file`).
    """
    try:
        return payload.decode("utf-8-sig"), True
    except UnicodeDecodeError:
        pass
    if payload[:2] in {b"\xff\xfe", b"\xfe\xff"}:
        try:
            return payload.decode("utf-16"), False
        except UnicodeDecodeError:
            pass
    return payload.decode("cp1252", errors="replace"), False


def read_repo_text(path: Path) -> str:
    """Read a file that came from the user's repository (see :func:`decode_repo_bytes`).

    Line endings come back as ``\n``, as text-mode reading gives them, so a
    Windows checkout's ``\r\n`` does not leak into what is parsed and saved.
    """
    text = decode_repo_bytes(path.read_bytes())[0]
    return text.replace("\r\n", "\n").replace("\r", "\n")


def encode_repo_edit(original: bytes, edited: str) -> bytes:
    """Encode an LF-normalized edit in the original file's UTF-8 format."""
    bom = codecs.BOM_UTF8 if original.startswith(codecs.BOM_UTF8) else b""
    original_lines = original[len(bom):].splitlines(keepends=True)
    endings = [line[len(line.rstrip(b"\r\n")):] for line in original_lines]
    default_ending = next((ending for ending in endings if ending), b"\n")
    normalized = [line.replace(b"\r\n", b"\n").replace(b"\r", b"\n") for line in original_lines]
    edited_lines = edited.encode("utf-8").splitlines(keepends=True)
    pieces = [bom]
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, normalized, edited_lines, autojunk=False).get_opcodes():
        if tag == "equal":
            pieces.extend(original_lines[i1:i2])
            continue
        for offset, line in enumerate(edited_lines[j1:j2]):
            ending = default_ending
            if i1 + offset < i2:
                ending = endings[i1 + offset] or default_ending
            pieces.append(line[:-1] + ending if line.endswith(b"\n") else line)
    return b"".join(pieces)


def require_utf8_file(path: Path) -> None:
    """Refuse to save over a file that is not UTF-8 on disk.

    It was shown through a fallback decoding; writing it back as UTF-8 would
    silently change every accented letter's bytes for whatever else reads it.
    """
    try:
        payload = path.read_bytes()
    except OSError:
        return
    if not decode_repo_bytes(payload)[1]:
        raise ValueError(
            f"{path.name} is not saved as UTF-8, so Proseview will not rewrite it. "
            "Save it as UTF-8 in your editor to edit it here."
        )


def _uses_crlf(path: Path) -> bool:
    r"""Whether the file at *path* ends its first line with ``\r\n``."""
    try:
        with open(path, "rb") as handle:
            head = handle.read(65536)
    except OSError:
        return False
    newline = head.find(b"\n")
    return newline > 0 and head[newline - 1:newline] == b"\r"


def atomic_write_text(path: Path, text: str) -> None:
    r"""Replace *path*'s contents with *text* atomically.

    Every writer that touches a manuscript file goes through here. A partial
    write would truncate someone's prose, so the new content lands in a
    temporary file alongside the target and is moved into place with
    ``os.replace``, which is atomic on the same filesystem.

    Text that carries no ``\r`` was read through :func:`read_repo_text`,
    which turns ``\r\n`` into ``\n``; it goes back in the file's own line
    endings, so saving a Windows file does not rewrite every line. Text that
    already has ``\r`` is written exactly as given.
    """
    if "\r" not in text and _uses_crlf(path):
        text = text.replace("\n", "\r\n")
    atomic_write_bytes(path, text.encode("utf-8"))


def atomic_write_bytes(path: Path, payload: bytes) -> None:
    """Replace the file atomically while preserving its permissions."""
    tmp_path = None
    try:
        with tempfile.NamedTemporaryFile("wb", dir=path.parent, delete=False, suffix=".tmp") as tmp:
            tmp_path = tmp.name
            tmp.write(payload)
        try:
            # Temporary files are private to the user; keep the file's own mode.
            os.chmod(tmp_path, path.stat().st_mode & 0o7777)
        except OSError:
            pass
        os.replace(tmp_path, path)
        tmp_path = None
    finally:
        if tmp_path is not None:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass


def _is_hidden(name: str) -> bool:
    return name.startswith(".")


_SAFE_ROOT_DOTFILES: frozenset[str] = frozenset({
    ".proseview.yaml",
    ".gitignore",
    ".gitattributes",
    ".editorconfig",
})


def resolve_visible_repository_path(root: Path, value: str) -> Path:
    """Resolve a path shared by repository-facing browser capabilities."""
    resolved_root = root.resolve()
    raw = str(value or "").strip().replace("\\", "/")
    relative = Path(raw)
    is_safe_root_dotfile = len(relative.parts) == 1 and relative.parts[0] in _SAFE_ROOT_DOTFILES
    if (
        not raw
        or relative.is_absolute()
        or ".." in relative.parts
        or (
            not is_safe_root_dotfile
            and any(part.startswith(".") or part in CONTEXT_SKIP_DIRS for part in relative.parts)
        )
    ):
        raise ValueError("path must be a safe visible repository-relative path")

    candidate = resolved_root
    has_symlink = False
    for part in relative.parts:
        candidate = candidate / part
        if candidate.is_symlink():
            has_symlink = True
    resolved = candidate.resolve()
    if not resolved.is_relative_to(resolved_root):
        raise ValueError("path resolves outside the repository")
    if has_symlink:
        raise ValueError("symlinks are not a safe visible repository path")
    return resolved


_WINDOWS_RESERVED_NAME_RE = re.compile(
    r"^(?:CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\..*)?$", re.IGNORECASE
)
_PORTABLE_NAME_FORBIDDEN = frozenset('<>:"/\\|?*')


def _portable_entry_name(value: str) -> str:
    """Return one portable, visible file-browser name.

    Proseview supports Windows as well as POSIX. Rejecting the strictest common
    set here means a project created on macOS can still be cloned and edited on
    Windows without names that cannot be checked out or renamed there.
    """
    name = unicodedata.normalize("NFC", str(value or "").strip())
    if (
        not name
        or name in {".", ".."}
        or name.startswith(".")
        or name.endswith((".", " "))
        or any(char in _PORTABLE_NAME_FORBIDDEN or ord(char) < 32 for char in name)
        or _WINDOWS_RESERVED_NAME_RE.fullmatch(name)
        or len(name.encode("utf-8")) > 240
    ):
        raise ValueError("name must be a single visible name that works on every supported platform")
    return name


def lists_whole_folder(root: Path, cfg: Config) -> bool:
    """True when book operations use the repository root as their scope."""
    from .scenes import manuscript_missing, resolve_manuscript_dir

    resolved = root.resolve()
    return (
        resolve_manuscript_dir(resolved, cfg.manuscript_subdir) == resolved
        or manuscript_missing(resolved, cfg.manuscript_subdir)
    )


def managed_repository_roots(root: Path, cfg: Config) -> tuple[Path, ...]:
    """Existing configured sidebar roots (manuscript and ``repo_tab.folders``)."""
    resolved_root = root.resolve()
    if lists_whole_folder(resolved_root, cfg):
        return (resolved_root,)
    configured = (cfg.manuscript_subdir, *cfg.repo_tab.folders)
    managed: list[Path] = []
    for value in configured:
        relative = str(value or "").strip("/").strip()
        if not relative:
            continue
        try:
            candidate = resolve_visible_repository_path(resolved_root, relative)
        except ValueError:
            continue
        if candidate.is_dir() and candidate not in managed:
            managed.append(candidate)
    return tuple(managed)


def _same_path(a: Path, b: Path) -> bool:
    """True when *a* and *b* refer to the same existing filesystem entry.

    Uses ``samefile()`` so case-insensitive filesystems (APFS, Windows) cannot
    bypass protection checks with different casing like ``BOOK`` or ``Book/Manuscript``.
    """
    try:
        return a.exists() and b.exists() and a.samefile(b)
    except OSError:
        return False


def protected_repository_paths(root: Path, cfg: Config) -> tuple[Path, ...]:
    """Visible paths the file browser must not rename or trash.

    Protects ``.proseview.yaml``, the configured manuscript directory, and any
    directory containing the manuscript directory (for nested paths like
    ``book/manuscript``).
    """
    from .scenes import resolve_manuscript_dir

    resolved_root = root.resolve()
    protected: list[Path] = []
    config_file = resolved_root / ".proseview.yaml"
    if config_file.exists():
        protected.append(config_file)
    manuscript_dir = resolve_manuscript_dir(resolved_root, cfg.manuscript_subdir).resolve()
    if (
        manuscript_dir != resolved_root
        and manuscript_dir.is_relative_to(resolved_root)
        and manuscript_dir.is_dir()
    ):
        current = manuscript_dir
        while current != resolved_root and current.is_relative_to(resolved_root):
            if current not in protected:
                protected.append(current)
            current = current.parent
    return tuple(protected)


def check_mutable_repository_path(
    root: Path,
    cfg: Config,
    value: str,
    *,
    action: str,
) -> Path:
    """Resolve a visible repository path and refuse protected entries."""
    from .scenes import resolve_manuscript_dir

    resolved_root = root.resolve()
    candidate = resolve_visible_repository_path(resolved_root, value)
    if _same_path(candidate, resolved_root) or candidate == resolved_root:
        raise PermissionError(f"the repository root cannot be {action}")
    match = next(
        (path for path in protected_repository_paths(resolved_root, cfg) if _same_path(candidate, path)),
        None,
    )
    if match is not None:
        if _same_path(match, resolved_root / ".proseview.yaml"):
            raise PermissionError(f".proseview.yaml cannot be {action}")
        manuscript_dir = resolve_manuscript_dir(resolved_root, cfg.manuscript_subdir).resolve()
        if _same_path(match, manuscript_dir):
            raise PermissionError(f"the manuscript folder cannot be {action}")
        raise PermissionError(f"folders containing the manuscript cannot be {action}")
    return candidate


def _matched_characters_ancestor(root: Path, cfg: Config, target: Path) -> tuple[str, Path, Path] | None:
    """Return ``(chars_rel, chars_dir, matched_ancestor)`` when *target* is or contains ``characters_path``."""
    chars_rel = str(cfg.characters_path or "").strip().replace("\\", "/").strip("/")
    if not chars_rel or chars_rel == ".":
        return None
    chars_dir = (root / chars_rel).resolve()
    if not chars_dir.is_dir() or not chars_dir.is_relative_to(root):
        return None
    if _same_path(target, chars_dir):
        return chars_rel, chars_dir, chars_dir
    for parent in chars_dir.parents:
        if parent == root or not parent.is_relative_to(root):
            break
        if _same_path(target, parent):
            return chars_rel, chars_dir, parent
    return None


def characters_path_after_folder_rename(
    root: Path,
    cfg: Config,
    old: Path,
    new_rel: str,
) -> dict[str, str] | None:
    """Return ``{"old": ..., "new": ...}`` when renaming *old* moves ``characters_path``."""
    resolved_root = root.resolve()
    matched = _matched_characters_ancestor(resolved_root, cfg, old)
    if matched is None:
        return None
    chars_rel, chars_dir, anchor = matched
    new_clean = str(new_rel or "").strip().replace("\\", "/").strip("/")
    if _same_path(anchor, chars_dir):
        updated = new_clean
    else:
        suffix = chars_dir.relative_to(anchor).as_posix()
        updated = f"{new_clean}/{suffix}"
    if updated == chars_rel:
        return None
    return {"old": chars_rel, "new": updated}


def repository_path_warning(root: Path, cfg: Config, path: str, action: str) -> str:
    """Return an optional warning when renaming or deleting a folder read by convention."""
    resolved_root = root.resolve()
    rel = str(path or "").strip().replace("\\", "/").strip("/")
    if not rel or rel == ".":
        return ""
    target = resolved_root / rel
    if not target.is_dir():
        return ""
    warnings: list[str] = []
    if _same_path(target, resolved_root / "plans"):
        if action == "delete":
            warnings.append(
                "Plans in plans/ will no longer appear in Plans (moved to .proseview/trash; plan numbers stay retired)."
            )
        else:
            warnings.append(
                "Renaming plans/ hides existing plans from Plans and lets new plans reuse their PL- numbers, "
                "which will collide if you move it back."
            )
    matched = _matched_characters_ancestor(resolved_root, cfg, target)
    if matched is not None:
        chars_rel = matched[0]
        if action == "delete":
            warnings.append(
                f"Character roster and stopword lookups use {chars_rel}/. "
                "Update characters_path in .proseview.yaml or move it back if needed."
            )
        else:
            warnings.append(f"Character roster and stopword lookups use {chars_rel}/.")
    return " ".join(warnings)


def repository_path_warnings(root: Path, cfg: Config) -> dict[str, str]:
    """Delete warnings keyed by on-disk relative folder path."""
    resolved_root = root.resolve()
    warnings: dict[str, str] = {}
    candidates: list[Path] = []
    plans_dir = resolved_root / "plans"
    if plans_dir.is_dir():
        candidates.append(plans_dir)
    chars_rel = str(cfg.characters_path or "").strip().replace("\\", "/").strip("/")
    if chars_rel and chars_rel != ".":
        chars_dir = (resolved_root / chars_rel).resolve()
        if chars_dir.is_dir() and chars_dir.is_relative_to(resolved_root):
            current = chars_dir
            while current != resolved_root and current.is_relative_to(resolved_root):
                candidates.append(current)
                current = current.parent
    seen: set[str] = set()
    for candidate in candidates:
        rel = candidate.relative_to(resolved_root).as_posix()
        if rel in seen:
            continue
        seen.add(rel)
        warning = repository_path_warning(resolved_root, cfg, rel, "delete")
        if warning:
            warnings[rel] = warning
    return warnings


def _entry_name_for_kind(name: str, kind: str, source: Path | None = None) -> str:
    if kind not in {"file", "folder"}:
        raise ValueError("kind must be file or folder")
    portable = _portable_entry_name(name)
    if kind == "file" and (source is None or source.suffix.lower() == ".md"):
        if portable.lower().endswith(".md"):
            portable = portable[:-3]
            portable = _portable_entry_name(portable)
        portable += ".md"
    return portable


def create_repository_entry(
    root: Path,
    cfg: Config,
    parent_path: str,
    name: str,
    kind: str,
) -> str:
    """Create one empty Markdown file or one folder in the visible sidebar.

    Parent directories are never created implicitly and existing paths are
    never overwritten. The returned path is repository-relative POSIX text.
    """
    resolved_root = root.resolve()
    parent_rel = str(parent_path or "").strip().replace("\\", "/").strip("/")
    if not parent_rel or parent_rel == ".":
        parent = resolved_root
    else:
        parent = resolve_visible_repository_path(resolved_root, parent_rel)
    if not parent.is_dir():
        raise FileNotFoundError("parent folder does not exist")
    entry_name = _entry_name_for_kind(name, kind)
    # Build from the already validated, resolved parent. Reusing the raw input
    # here would interpret Windows-style separators differently on POSIX.
    relative = (parent.relative_to(resolved_root) / entry_name).as_posix()
    target = resolve_visible_repository_path(resolved_root, relative)
    if target.parent != parent:
        raise ValueError("target must stay inside the selected folder")
    if target.exists():
        raise FileExistsError(f"{relative} already exists")
    if kind == "folder":
        target.mkdir()
    else:
        with target.open("xb"):
            pass
    return target.relative_to(resolved_root).as_posix()


def rename_repository_entry(
    root: Path,
    cfg: Config,
    path: str,
    new_name: str,
) -> str:
    """Rename a visible file or nested folder without changing its parent."""
    resolved_root = root.resolve()
    source = check_mutable_repository_path(resolved_root, cfg, path, action="renamed")
    if not source.exists():
        raise FileNotFoundError(f"{path} does not exist")
    if not (source.is_file() or source.is_dir()):
        raise ValueError("path must name a regular file or folder")
    kind = "file" if source.is_file() else "folder"
    entry_name = _entry_name_for_kind(new_name, kind, source)
    destination_rel = (source.relative_to(resolved_root).parent / entry_name).as_posix()
    checked = resolve_visible_repository_path(resolved_root, destination_rel)
    # Windows resolves a path to the case already on disk, so a change of case
    # alone would look like no change at all. Rename to the name as typed.
    destination = checked.parent / entry_name
    if str(destination) == str(source):
        return destination_rel
    # On a case-insensitive disk (macOS, Windows) "notes.md" -> "Notes.md"
    # finds the file itself at the destination; that is a rename, not a clash.
    if destination.exists() and not destination.samefile(source):
        raise FileExistsError(f"{destination_rel} already exists")
    source.rename(destination)
    _move_backups(resolved_root, source, destination)
    return destination.relative_to(resolved_root).as_posix()


def _move_backups(root: Path, source: Path, destination: Path) -> None:
    """Keep each renamed file's saved versions with it: they are stored by path."""
    if destination.is_dir():
        pairs = [
            (source / new.relative_to(destination), new)
            for new in destination.rglob("*") if new.is_file() and not new.is_symlink()
        ]
    else:
        pairs = [(source, destination)]
    for old, new in pairs:
        old_dir = backup_dir_for(root, old.relative_to(root).as_posix())
        new_dir = backup_dir_for(root, new.relative_to(root).as_posix())
        if not old_dir.is_dir():
            continue
        try:
            new_dir.mkdir(parents=True, exist_ok=True)
            for backup in old_dir.glob("*.json"):
                # Versions of an earlier file that had this name stay as well.
                if not (new_dir / backup.name).exists():
                    backup.rename(new_dir / backup.name)
            old_dir.rmdir()
        except OSError:
            continue  # the rename itself worked; what is left stays on disk


def trash_checked_path(
    root: Path,
    source: Path,
    *,
    copy_only: bool = False,
) -> dict[str, Any]:
    """Move or copy a validated repository path into ``.proseview/trash/``.

    Unlike :func:`trash_repository_entry`, this works for any path already
    checked to live inside *root* and outside ``.git/`` and ``.proseview/``,
    so Source Control can safely discard untracked or binary files anywhere in
    the repository.
    """
    resolved_root = root.resolve()
    resolved_source = source.resolve()
    if not resolved_source.is_relative_to(resolved_root) or resolved_source == resolved_root:
        raise ValueError("path resolves outside the repository")
    rel_parts = resolved_source.relative_to(resolved_root).parts
    if not rel_parts or rel_parts[0] in {".git", ".proseview"}:
        raise PermissionError("internal repository paths cannot be trashed")
    if not resolved_source.exists():
        raise FileNotFoundError(f"{resolved_source.relative_to(resolved_root).as_posix()} does not exist")
    if not (resolved_source.is_file() or resolved_source.is_dir()):
        raise ValueError("path must name a regular file or folder")

    kind = "file" if resolved_source.is_file() else "folder"
    entry_count = 1 if kind == "file" else sum(1 for _entry in resolved_source.rglob("*"))
    stamp = datetime.now(tz=timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    internal = resolved_root / ".proseview"
    trash = internal / "trash"
    if internal.is_symlink() or trash.is_symlink():
        raise PermissionError("Proseview Trash must not be a symlink")
    trash.mkdir(parents=True, exist_ok=True)
    if not trash.resolve().is_relative_to(resolved_root):
        raise PermissionError("Proseview Trash resolves outside the repository")
    bucket = trash / f"{stamp}-{uuid.uuid4().hex[:8]}"
    rel = resolved_source.relative_to(resolved_root)
    destination = bucket / rel
    destination.parent.mkdir(parents=True, exist_ok=False)
    if copy_only:
        if kind == "file":
            shutil.copy2(resolved_source, destination)
        else:
            shutil.copytree(resolved_source, destination)
    else:
        resolved_source.rename(destination)
    return {
        "path": rel.as_posix(),
        "kind": kind,
        "entry_count": entry_count,
        "trash_path": destination.relative_to(resolved_root).as_posix(),
    }


def trash_repository_entry(root: Path, cfg: Config, path: str) -> dict[str, Any]:
    """Move a visible file or nested folder into Proseview's local trash.

    Moving instead of recursively unlinking keeps deletion recoverable without
    adding a restore workflow to the sidebar. The trash lives on the same
    filesystem under ``.proseview/``, so the move is a single rename.
    """
    resolved_root = root.resolve()
    source = check_mutable_repository_path(resolved_root, cfg, path, action="deleted")
    if not source.exists():
        raise FileNotFoundError(f"{path} does not exist")
    return trash_checked_path(resolved_root, source, copy_only=False)


def scene_relative_path(rel: str, manuscript_subdir: str) -> str | None:
    """Return the scene-index key for *rel*, or ``None`` when it is not a scene.

    Mirrors ``scenes.iter_scene_paths``, which is what actually populates the
    client's scene index for files in chapter folders, and READMEs are
    skipped. Deeper manuscript
    notes (``manuscript/ch05/review/foo.md``) are ordinary repository files —
    flagging them as scenes routes the client to a scene it cannot find.
    """
    subdir = manuscript_subdir.strip("/")
    prefix = "" if subdir in {"", "."} else subdir + "/"
    if not rel.startswith(prefix):
        return None
    scene_rel = rel[len(prefix):]
    parts = Path(scene_rel).parts
    if len(parts) != 2 or not parts[1].endswith(".md") or parts[1].lower() == "readme.md":
        return None
    return scene_rel


def _file_node(path: Path, root: Path, preview_max: int) -> dict[str, Any]:
    rel = path.relative_to(root).as_posix()
    size = path.stat().st_size
    too_large = size > preview_max
    body = _read_utf8_text(path, preview_max)
    not_utf8 = False
    if body is None and not too_large and path.suffix.lower() in TEXT_SUFFIXES:
        # A Markdown or text file in another encoding still shows; it is
        # just not edited here (see require_utf8_file).
        try:
            payload = path.read_bytes()
        except OSError:
            payload = b"\x00"
        if b"\x00" not in payload:
            body, not_utf8 = decode_repo_bytes(payload)[0], True
    is_text = body is not None or (too_large and path.suffix.lower() in TEXT_SUFFIXES)
    return {
        "not_utf8": not_utf8,
        "name": path.name,
        "path": rel,
        "abs_path": str(path.resolve()),
        "is_file": True,
        "modified_at": _iso_mtime(path),
        # The exact time, for the file view's editor: a save is refused when
        # the file changed on disk after this.
        "mtime": path.stat().st_mtime,
        "size": size,
        "is_text": is_text,
        "too_large": too_large,
        "body": body,
    }


def _dir_node(path: Path, root: Path, preview_max: int, excluded: set[str]) -> dict[str, Any] | None:
    rel = path.relative_to(root).as_posix()
    if rel in excluded:
        return None
    children: list[dict[str, Any]] = []
    try:
        entries = sorted(
            path.iterdir(),
            key=lambda p: (p.is_file(), p.name.lower()),
        )
    except OSError:
        entries = []
    for child in entries:
        if _is_hidden(child.name):
            continue
        if child.is_dir():
            sub = _dir_node(child, root, preview_max, excluded)
            if sub is not None:
                children.append(sub)
        elif child.is_file():
            children.append(_file_node(child, root, preview_max))
    return {
        "name": path.name,
        "path": rel,
        "is_file": False,
        "modified_at": _iso_mtime(path),
        "children": children,
    }


def _dir_node_manuscript(
    path: Path, root: Path, scene_keys: dict[str, str], ranks: dict[str, int],
    *, show_root_dotfiles: bool = False,
) -> dict[str, Any] | None:
    """Walk the sidebar without reading bodies, ordering scenes by the spine."""
    children: list[dict[str, Any]] = []
    try:
        listed = list(path.iterdir())
    except OSError:
        listed = []

    def rank(p: Path) -> float:
        own = ranks.get(p.relative_to(root).as_posix())
        if own is not None or not p.is_dir():
            return len(ranks) if own is None else own
        # A numbered folder with no scenes yet (a new chapter) sits among the
        # chapters with its prefix: ch04-tea-time before ch05.
        own_prefix = re.match(r"(\D*)\d", p.name)
        if own_prefix is None:
            return len(ranks)
        later = [ranks[k] for q in listed if q.is_dir() and q.name.lower() > p.name.lower()
                 and (m := re.match(r"(\D*)\d", q.name)) and m.group(1) == own_prefix.group(1)
                 and (k := q.relative_to(root).as_posix()) in ranks]
        return min(later) - 0.5 if later else len(ranks)

    entries = sorted(listed, key=lambda p: (rank(p), p.is_file(), p.name.lower()))
    for child in entries:
        if child.name in CONTEXT_SKIP_DIRS or child.is_symlink():
            continue
        if _is_hidden(child.name):
            if show_root_dotfiles and path == root and child.name in _SAFE_ROOT_DOTFILES and child.is_file():
                children.append(_file_node_meta(child, root))
            continue
        if child.is_dir():
            sub = _dir_node_manuscript(child, root, scene_keys, ranks)
            if sub is not None:
                children.append(sub)
        elif child.is_file():
            children.append(_file_node_meta(child, root, scene_keys))
    return {
        "name": path.name,
        "path": path.relative_to(root).as_posix(),
        "is_file": False,
        "children": children,
    }


def _file_node_meta(
    path: Path, root: Path, scene_keys: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Store the path to open, using a scene route when it is in the spine."""
    relative = path.relative_to(root).as_posix()
    scene_path = scene_keys.get(relative) if scene_keys is not None else None
    return {
        "name": path.name,
        "path": relative,
        "is_file": True,
        "is_scene": scene_path is not None,
        "scene_path": scene_path,
    }


def _dir_node_meta(path: Path, root: Path, excluded: set[str]) -> dict[str, Any] | None:
    """Walk a directory for the sidebar without embedding file bodies."""
    rel = path.relative_to(root).as_posix()
    if rel in excluded:
        return None
    children: list[dict[str, Any]] = []
    try:
        entries = sorted(path.iterdir(), key=lambda p: (p.is_file(), p.name.lower()))
    except OSError:
        entries = []
    for child in entries:
        if _is_hidden(child.name):
            continue
        if child.is_dir():
            sub = _dir_node_meta(child, root, excluded)
            if sub is not None:
                children.append(sub)
        elif child.is_file():
            children.append(_file_node_meta(child, root))
    return {
        "name": path.name,
        "path": rel,
        "is_file": False,
        "modified_at": _iso_mtime(path),
        "children": children,
    }


def _listed_folders(root: Path, cfg: Config) -> list[str]:
    """The folders Files lists beside the manuscript.

    An Obsidian vault keeps its notes in folders of its own naming
    (``Characters/``, ``Daily/``), not the default ``plans`` and
    ``story-bible``. Unless the writer chose the list, a vault's top-level
    folders that hold Markdown are listed too, so picking the book folder
    does not hide the notes.
    """
    from .config import DEFAULT_REPO_TAB_FOLDERS

    folders = list(cfg.repo_tab.folders)
    if tuple(folders) != DEFAULT_REPO_TAB_FOLDERS or not (root / ".obsidian").is_dir():
        return folders
    manuscript_top = cfg.manuscript_subdir.strip("/").split("/")[0]
    for child in sorted(root.iterdir(), key=lambda p: p.name.lower()):
        if (not child.is_dir() or child.name.startswith(".") or child.name in folders
                or child.name == manuscript_top or child.is_symlink()):
            continue
        if next(child.rglob("*.md"), None) is not None:
            folders.append(child.name)
    return folders


def build_sidebar_tree(
    root: Path, cfg: Config, *, spine: list[SpineScene] | None = None,
    configured_only: bool = False,
) -> list[dict[str, Any]]:
    """List the workspace, or use the configured scope for snapshots and replace."""
    from .scenes import resolve_manuscript_dir, spine_scene_keys

    nodes: list[dict[str, Any]] = []
    scene_keys = spine_scene_keys(root, cfg, spine)
    ranks: dict[str, int] = {}
    for index, key in enumerate(scene_keys):
        relative = Path(key)
        for path in (relative, *relative.parents):
            ranks.setdefault(path.as_posix(), index)

    ms = resolve_manuscript_dir(root, cfg.manuscript_subdir)
    if not configured_only:
        # Prioritize the manuscript branch even if it has no scenes yet.
        if ms.is_relative_to(root):
            relative = ms.relative_to(root)
            for path in (relative, *relative.parents):
                ranks[path.as_posix()] = -1
        root_node = _dir_node_manuscript(root, root, scene_keys, ranks, show_root_dotfiles=True)
        return root_node["children"] if root_node else []

    whole_folder = lists_whole_folder(root, cfg)
    if whole_folder:
        root_node = _dir_node_manuscript(root, root, scene_keys, ranks)
        nodes.extend(root_node["children"] if root_node else [])
    elif ms.is_dir():
        ms_node = _dir_node_manuscript(ms, root, scene_keys, ranks)
        if ms_node is not None:
            nodes.append(ms_node)

    excluded = {cfg.manuscript_subdir}
    for name in [] if whole_folder else _listed_folders(root, cfg):
        trimmed = name.strip("/").strip()
        if not trimmed or trimmed in excluded:
            continue
        candidate = root / trimmed
        if not candidate.exists() or not candidate.is_dir():
            continue
        node = _dir_node_meta(candidate, root, excluded)
        if node is not None:
            nodes.append(node)

    yaml_path = root / ".proseview.yaml"
    if yaml_path.exists() and yaml_path.is_file():
        nodes.append({
            "name": ".proseview.yaml",
            "path": ".proseview.yaml",
            "is_file": True,
            "is_scene": False,
        })

    return nodes


def sidebar_files(nodes: list[dict[str, Any]]) -> dict[str, str | None]:
    """Every file in a sidebar tree, mapped to its scene path (None if not a scene)."""
    files: dict[str, str | None] = {}

    def walk(nodes: list[dict[str, Any]]) -> None:
        for node in nodes:
            if node.get("is_file"):
                files[str(node["path"])] = node.get("scene_path") if node.get("is_scene") else None
            else:
                walk(node.get("children") or [])

    walk(nodes)
    return files


def sidebar_file_changes(
    before: dict[str, str | None], after: dict[str, str | None]
) -> dict[str, Any]:
    """Which sidebar files appeared and which went between two listings.

    A file that went while exactly one file of the same name appeared was
    moved, so a page that had it open can follow it to the new place.
    """
    added = sorted(set(after) - set(before))
    removed = sorted(set(before) - set(after))
    moved: dict[str, dict[str, str | None]] = {}
    for old in removed:
        name = old.rsplit("/", 1)[-1]
        targets = [new for new in added if new.rsplit("/", 1)[-1] == name]
        if len(targets) == 1:
            moved[old] = {"path": targets[0], "scene_path": after[targets[0]]}
    return {"added": added, "removed": removed, "moved": moved}


def _git_uncommitted(root: Path) -> set[str] | None:
    """Repo-relative paths with changes not yet committed, or None without git."""
    from .history import is_git_repo  # avoid circular at module level
    import subprocess as _sp

    if not is_git_repo(root):
        return None
    try:
        result = _sp.run(
            ["git", "status", "--porcelain", "-z", "--untracked-files=all"],
            cwd=root, capture_output=True, timeout=30, check=False,
        )
    except (FileNotFoundError, _sp.TimeoutExpired):
        return None
    if result.returncode != 0:
        return None
    paths: set[str] = set()
    records = result.stdout.decode("utf-8", errors="replace").split("\0")
    skip_next = False
    for record in records:
        if skip_next:  # the source path of a rename
            skip_next = False
            continue
        if len(record) < 4:
            continue
        status, path = record[:2], record[3:]
        if "R" in status or "C" in status:
            skip_next = True
        paths.add(path)
    return paths


def recent_changes(
    root: Path,
    cfg: Config,
    since: timedelta = timedelta(days=7),
    *,
    spine: list[SpineScene] | None = None,
) -> tuple[list[dict[str, Any]], bool]:
    """Files in the book changed on disk within *since*, newest first.

    Read from the files' modification dates, so an edit counts the moment it
    is saved, committed or not, and a folder without git has the list too.
    In a git repository each entry also says whether it has changes that are
    not committed yet. Returns ``(entries, True)``; the flag is kept for the
    callers' shape.

    Each entry carries:
      path          relative path from repo root (forward slashes)
      abs_path      resolved absolute path string
      is_scene      True when the file is in the client's scene index
      scene_path    the scene's key in that index, else None
      modified_at   ISO time of the file's last modification
      uncommitted   True when git has the file as changed or new
    """
    from .scenes import resolve_manuscript_dir, spine_scene_keys

    scene_keys = {
        (root / path).resolve(): key for path, key in spine_scene_keys(root, cfg, spine).items()
    }
    resolved = root.resolve()
    manuscript_dir = resolve_manuscript_dir(resolved, cfg.manuscript_subdir)
    if lists_whole_folder(resolved, cfg):
        folders = [resolved]
    else:
        folders = [manuscript_dir] + [resolved / name.strip("/") for name in cfg.repo_tab.folders if name.strip("/")]
    cutoff = datetime.now().timestamp() - since.total_seconds()
    uncommitted = _git_uncommitted(resolved) or set()

    found: dict[str, tuple[float, Path]] = {}
    for folder in folders:
        if not folder.is_dir():
            continue
        for current, dirs, files in os.walk(folder):
            dirs[:] = [
                d for d in dirs
                if not _is_hidden(d) and d not in CONTEXT_SKIP_DIRS and not (Path(current) == resolved and d == "exports")
            ]
            for name in files:
                if _is_hidden(name):
                    continue
                path = Path(current) / name
                try:
                    if path.is_symlink():
                        continue
                    mtime = path.stat().st_mtime
                except OSError:
                    continue
                if mtime >= cutoff:
                    found[path.relative_to(resolved).as_posix()] = (mtime, path)

    entries: list[dict[str, Any]] = []
    for rel, (mtime, path) in sorted(found.items(), key=lambda item: item[1][0], reverse=True):
        scene_path = scene_keys.get(path.resolve())
        entries.append({
            "path": rel,
            "abs_path": str(path.resolve()),
            "is_scene": scene_path is not None,
            "scene_path": scene_path,
            "modified_at": datetime.fromtimestamp(mtime).astimezone().isoformat(timespec="seconds"),
            "uncommitted": rel in uncommitted,
        })
    return entries, True


def build_tree(root: Path, cfg: Config) -> list[dict[str, Any]]:
    """Return the top-level tree nodes for the dashboard file browser.

    Only configured folders that exist on disk as directories are included.
    The manuscript directory is excluded even if it appears in
    ``cfg.repo_tab.folders``: the Scene tab is the authoritative surface
    for that content.
    """
    preview_max = cfg.repo_tab.preview_max_bytes
    excluded = {cfg.manuscript_subdir}
    nodes: list[dict[str, Any]] = []
    for name in cfg.repo_tab.folders:
        trimmed = name.strip("/").strip()
        if not trimmed or trimmed in excluded:
            continue
        candidate = root / trimmed
        if not candidate.exists() or not candidate.is_dir():
            continue
        node = _dir_node(candidate, root, preview_max, excluded)
        if node is not None:
            nodes.append(node)
    return nodes


def _repository_file_node(
    path: Path,
    root: Path,
    cfg: Config,
    context_max_bytes: int,
    scene_keys: dict[str, str],
) -> dict[str, Any] | None:
    """Return capability metadata for one contained repository file."""
    try:
        resolved = path.resolve()
        if path.is_symlink() or not resolved.is_relative_to(root) or not resolved.is_file():
            return None
        size = resolved.stat().st_size
    except OSError:
        return None
    inspection_limit = max(cfg.repo_tab.preview_max_bytes, context_max_bytes)
    text = _read_utf8_text(resolved, inspection_limit)
    rel = path.relative_to(root).as_posix()
    scene_rel = scene_keys.get(rel)
    return {
        "name": path.name,
        "path": rel,
        "is_file": True,
        "is_scene": scene_rel is not None,
        "scene_path": scene_rel,
        "is_text": text is not None or (
            size > inspection_limit and path.suffix.lower() in TEXT_SUFFIXES
        ),
        "previewable": size <= cfg.repo_tab.preview_max_bytes and text is not None,
        "attachable": size <= context_max_bytes and text is not None,
        "too_large": size > cfg.repo_tab.preview_max_bytes,
        "size": size,
    }


def _repository_dir_node(
    path: Path,
    root: Path,
    cfg: Config,
    context_max_bytes: int,
    scene_keys: dict[str, str],
) -> dict[str, Any] | None:
    """Walk one repository directory for the canonical metadata index."""
    if path.name.startswith(".") or path.name in CONTEXT_SKIP_DIRS or path.is_symlink():
        return None
    try:
        entries = sorted(path.iterdir(), key=lambda item: (item.is_file(), item.name.lower()))
    except OSError:
        return None
    children: list[dict[str, Any]] = []
    for child in entries:
        if child.name.startswith(".") or child.name in CONTEXT_SKIP_DIRS:
            continue
        if child.is_dir():
            node = _repository_dir_node(child, root, cfg, context_max_bytes, scene_keys)
        elif child.is_file():
            node = _repository_file_node(child, root, cfg, context_max_bytes, scene_keys)
        else:
            node = None
        if node is not None:
            children.append(node)
    if not children:
        return None
    return {
        "name": path.name,
        "path": path.relative_to(root).as_posix(),
        "is_file": False,
        "attachable": any(bool(child.get("attachable")) for child in children),
        "children": children,
    }


def build_repository_tree(
    root: Path,
    cfg: Config | None = None,
    *,
    context_max_bytes: int = CONTEXT_FILE_MAX_BYTES,
    spine: list[SpineScene] | None = None,
) -> list[dict[str, Any]]:
    """Return the canonical metadata-only repository inventory.

    Consumers select files by explicit capability flags instead of maintaining
    separate universes for navigation and agent context. Hidden/internal paths
    and symlinks remain outside the inventory; no file bodies or absolute paths
    are serialized into the browser.
    """
    from .scenes import spine_scene_keys

    resolved_root = root.resolve()
    cfg = cfg or Config.load(resolved_root)
    scene_keys = spine_scene_keys(root, cfg, spine)
    try:
        entries = sorted(resolved_root.iterdir(), key=lambda item: (item.is_file(), item.name.lower()))
    except OSError:
        return []
    nodes: list[dict[str, Any]] = []
    for entry in entries:
        if (entry.name.startswith(".") and entry.name != ".proseview.yaml") or entry.name in CONTEXT_SKIP_DIRS:
            continue
        if entry.is_dir():
            node = _repository_dir_node(entry, resolved_root, cfg, context_max_bytes, scene_keys)
        elif entry.is_file():
            node = _repository_file_node(entry, resolved_root, cfg, context_max_bytes, scene_keys)
        else:
            node = None
        if node is not None:
            nodes.append(node)
    return nodes


def build_context_tree(
    root: Path,
    *,
    max_file_bytes: int = CONTEXT_FILE_MAX_BYTES,
) -> list[dict[str, Any]]:
    """Compatibility projection containing only attachable context paths."""
    repository = build_repository_tree(root, context_max_bytes=max_file_bytes)

    def project(nodes: list[dict[str, Any]]) -> list[dict[str, Any]]:
        projected: list[dict[str, Any]] = []
        for node in nodes:
            if node.get("is_file"):
                if node.get("attachable"):
                    projected.append(dict(node))
                continue
            children = project(list(node.get("children") or []))
            if children:
                copy = dict(node)
                copy["children"] = children
                projected.append(copy)
        return projected

    return project(repository)


# ── Saved versions ───────────────────────────────────────────────────────────
# Proseview keeps the replaced text every time a file it manages is written, so
# any change is restorable without a commit. Agents write these files too, and
# their edits belong in the same history as the writer's own saves.

_BACKUP_WORD_RE = re.compile(r"\w+")
_BACKUP_NOTE_RE = re.compile(r"<!--.*?-->", re.DOTALL)


def file_fingerprint(text: str) -> str:
    """A short digest of *text*, for noticing that a file moved underneath us."""
    import hashlib
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def backup_dir_for(root: Path, rel_path: str) -> Path:
    """Where the saved versions of one repository-relative path are kept."""
    import hashlib
    return root / ".proseview" / "backups" / hashlib.md5(rel_path.encode("utf-8")).hexdigest()


def record_file_backup(root: Path, resolved: Path, old_raw: str, source: str) -> Path | None:
    """Keep *old_raw* as a restorable version of *resolved*, and return its file.

    Scene saves are no longer the only writer here. An agent editing the
    manuscript is making the same kind of change a writer would, and it belongs
    in the same history -- so this takes any path inside the repository, not
    only one under ``manuscript/``, and is called with the content that is
    about to be replaced.
    """
    import json
    from datetime import datetime

    from .config import Config

    max_backups = getattr(Config.load(root), "max_backups", 50)
    if max_backups <= 0:
        return None
    try:
        rel_path = resolved.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return None
    backups_dir = backup_dir_for(root, rel_path)
    backups_dir.mkdir(parents=True, exist_ok=True)

    backup_file = backups_dir / f"{datetime.now().strftime('%Y%m%d_%H%M%S_%f')}.json"
    backup_file.write_text(json.dumps({
        "timestamp": datetime.now().isoformat(timespec="seconds"),
        "source": source,
        "word_count": len(_BACKUP_WORD_RE.findall(_BACKUP_NOTE_RE.sub("", old_raw))),
        "diff_summary": "",
        "content": old_raw,
        "path": rel_path,
    }, indent=2), encoding="utf-8")

    existing = sorted(backups_dir.glob("*.json"))
    for stale in existing[:-max_backups] if len(existing) > max_backups else []:
        try:
            stale.unlink()
        except OSError:
            pass
    return backup_file


