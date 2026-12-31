"""Lightweight Git Source Control backend for Proseview's left sidebar.

Drives the local ``git`` CLI directly (no third-party Git library) so hooks,
``git-crypt`` smudge/clean filters, SSH keys, and OS keychains all behave as
the writer expects. Every invocation disables interactive terminal prompts and
enforces a timeout so a request can never hang waiting for credentials.
"""

from __future__ import annotations

import hashlib
import html
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
from typing import Any, Callable

from . import plans
from .config import Config
from .repo import (
    decode_repo_bytes,
    encode_repo_edit,
    record_file_backup,
    resolve_visible_repository_path,
    trash_checked_path,
)
from .scenes import collect_scene_stats

#: Default timeout (seconds) for local git commands.
LOCAL_TIMEOUT_S = 15.0
#: Longer timeout (seconds) for commits (hooks may be slow).
COMMIT_TIMEOUT_S = 60.0
#: Longer timeout (seconds) for network-bound Git commands.
REMOTE_TIMEOUT_S = 60.0
#: Magic header emitted by git-crypt when a blob is still encrypted.
_GIT_CRYPT_MAGIC = b"\x00GITCRYPT"

_STATUS_MAP = {
    "?": "U",
    "A": "A",
    "D": "D",
    "R": "R",
    "C": "R",
    "M": "M",
    "T": "M",
}


def _git_env(*, literal_paths: bool = True) -> dict[str, str]:
    env = os.environ.copy()
    env["GIT_TERMINAL_PROMPT"] = "0"
    env.setdefault("GCM_INTERACTIVE", "never")
    # Treat ?, *, and [ ] in repository file paths literally so discarding or
    # staging a file like `ch[1].md` can never match `ch1.md`. Hooks inherit
    # this environment, so commands that run them leave it out: with it, a
    # hook's own `git diff -- '*.md'` would silently match nothing.
    if literal_paths:
        env["GIT_LITERAL_PATHSPECS"] = "1"
    return env


def _run_git_sc(
    root: Path,
    args: list[str],
    *,
    timeout: float = LOCAL_TIMEOUT_S,
    literal_paths: bool = True,
    stdin_bytes: bytes | None = None,
    index_file: Path | None = None,
) -> tuple[int, bytes, bytes]:
    """Run ``git`` in *root* with no interactive prompts and a strict timeout."""
    env = _git_env(literal_paths=literal_paths)
    if index_file is not None:
        env["GIT_INDEX_FILE"] = str(index_file)
    try:
        result = subprocess.run(
            ["git", *args],
            cwd=root,
            env=env,
            input=stdin_bytes,
            capture_output=True,
            check=False,
            timeout=timeout,
        )
        return result.returncode, result.stdout, result.stderr
    except subprocess.TimeoutExpired:
        return 124, b"", b"Git command timed out."
    except OSError:
        return 127, b"", b"git executable not found"


def _clean_git_error(err: bytes, out: bytes = b"", *, kind: str = "") -> str:
    """Return a plain, actionable error message suitable for the sidebar UI."""
    err_text = (err or b"").decode("utf-8", errors="replace").strip()
    out_text = (out or b"").decode("utf-8", errors="replace").strip()
    combined = "\n".join(part for part in (err_text, out_text) if part).strip()
    if not combined:
        return "Git command failed."

    lower_all = combined.lower()
    if kind == "push":
        if any(tok in lower_all for tok in ("non-fast-forward", "fetch first", "updates were rejected", "[rejected]")):
            return "Push rejected: the remote has newer commits. Pull in a terminal first."
        if any(tok in lower_all for tok in ("could not read username", "authentication failed", "permission denied (publickey)")):
            return "Push failed: Git could not authenticate with the remote. Push once in a terminal to sign in."
        if any(tok in lower_all for tok in ("could not resolve host", "unable to access", "failed to connect", "network is unreachable")):
            return "Push failed: could not reach the remote."

    if kind == "commit":
        raw_lines = [line.rstrip() for line in (err_text or out_text).splitlines() if line.strip()]
        if err_text and out_text:
            seen = set(raw_lines)
            for line in out_text.splitlines():
                stripped = line.rstrip()
                if stripped.strip() and stripped not in seen:
                    raw_lines.append(stripped)
                    seen.add(stripped)
        lines = [line for line in raw_lines if not line.lstrip().lower().startswith("hint:")] or raw_lines
        clipped = lines[:12]
        message = "\n".join(clipped)
        if len(message) > 800:
            message = message[:799].rstrip() + "\u2026"
        elif len(lines) > 12:
            message += "\n\u2026"
        return message

    lines = [line.strip() for line in (err_text or out_text).splitlines() if line.strip()]
    for line in lines:
        lower = line.lower()
        if lower.startswith(("fatal:", "error:", "remote:")):
            return line
    return lines[0]


def _is_internal_path(rel: str) -> bool:
    norm = str(rel or "").replace("\\", "/")
    while norm.startswith("./"):
        norm = norm[2:]
    norm = norm.strip("/")
    if not norm:
        return False
    first = norm.split("/", 1)[0]
    return first in {".git", ".proseview"}


def _is_repo_root(root: Path) -> bool:
    code, out, _ = _run_git_sc(root, ["rev-parse", "--show-toplevel"])
    if code != 0:
        return False
    try:
        return Path(out.decode("utf-8", errors="replace").strip()).resolve() == root.resolve()
    except OSError:
        return False


def _has_head(root: Path) -> bool:
    code, _, _ = _run_git_sc(root, ["rev-parse", "--verify", "-q", "HEAD"])
    return code == 0


def resolve_git_path(root: Path, rel: str) -> tuple[str, Path]:
    """Validate *rel* as a safe path inside *root* and outside internal dirs.

    Unlike ``resolve_visible_repository_path``, dotfiles such as ``.gitignore``
    and ``.proseview.yaml`` are allowed because Source Control must show and
    manage them.
    """
    if not isinstance(rel, str) or "\x00" in rel:
        raise ValueError("invalid path")
    norm = rel.strip().replace("\\", "/")
    while norm.startswith("./"):
        norm = norm[2:]
    if not norm or norm.startswith("/"):
        raise ValueError("path must be repository-relative")
    parts = norm.split("/")
    if any(part in {"", ".", ".."} for part in parts):
        raise ValueError("path must be a clean repository-relative path")
    if parts[0] in {".git", ".proseview"}:
        raise PermissionError("internal repository paths are not allowed")

    resolved_root = root.resolve()
    candidate = resolved_root
    for part in parts:
        candidate = candidate / part
        if candidate.is_symlink():
            if not candidate.resolve().is_relative_to(resolved_root):
                raise ValueError("symlink escapes repository")
    resolved = candidate.resolve()
    if not resolved.is_relative_to(resolved_root) or resolved == resolved_root:
        raise ValueError("path resolves outside the repository")
    return "/".join(parts), candidate


def git_in_progress(root: Path) -> str | None:
    """Return the active multi-step Git operation name, or ``None``."""
    code, out, _ = _run_git_sc(root, ["rev-parse", "--git-dir"])
    if code != 0:
        return None
    raw_dir = out.decode("utf-8", errors="replace").strip()
    if not raw_dir:
        return None
    git_dir = Path(raw_dir)
    if not git_dir.is_absolute():
        git_dir = (root / git_dir).resolve()
    if (git_dir / "MERGE_HEAD").exists():
        return "merge"
    if (git_dir / "rebase-merge").exists() or (git_dir / "rebase-apply").exists():
        return "rebase"
    if (git_dir / "CHERRY_PICK_HEAD").exists():
        return "cherry-pick"
    if (git_dir / "REVERT_HEAD").exists():
        return "revert"
    return None


def _in_progress_error(op: str) -> dict[str, Any]:
    return {"ok": False, "error": f"A Git {op} is in progress. Finish it in a terminal."}


def _scene_lookup(root: Path, cfg: Config) -> dict[str, tuple[str, str]]:
    """Map repo-relative POSIX scene path -> ``(title, scene_rel_path)``."""
    lookup: dict[str, tuple[str, str]] = {}
    try:
        scenes = collect_scene_stats(root, cfg)
    except Exception:  # noqa: BLE001 -- status must still work if scene metadata is broken
        return lookup
    for scene in scenes:
        repo_rel = scene.path.as_posix()
        prefix = cfg.manuscript_subdir.strip("/")
        s_rel = scene.path.relative_to(prefix).as_posix() if prefix and prefix != "." else repo_rel
        lookup[repo_rel] = (scene.title or Path(repo_rel).name, s_rel)
    return lookup


def _is_previewable_repo_file(root: Path, rel: str) -> bool:
    try:
        target = resolve_visible_repository_path(root, rel)
    except ValueError:
        return False
    return target.is_file()


def _parse_porcelain_v2_z(raw: bytes) -> dict[str, Any]:
    """Parse output of ``git status --porcelain=v2 -z --branch -uall``."""
    branch = ""
    unborn = False
    upstream = ""
    ahead = 0
    behind = 0
    has_unmerged = False
    entries: list[dict[str, str]] = []

    tokens = raw.split(b"\x00")
    i = 0
    while i < len(tokens):
        tok = tokens[i]
        i += 1
        if not tok:
            continue
        text = tok.decode("utf-8", errors="surrogateescape")
        if text.startswith("# "):
            if text.startswith("# branch.oid "):
                if text[len("# branch.oid "):].strip() == "(initial)":
                    unborn = True
            elif text.startswith("# branch.head "):
                head_name = text[len("# branch.head "):].strip()
                branch = "DETACHED" if head_name == "(detached)" else head_name
            elif text.startswith("# branch.upstream "):
                upstream = text[len("# branch.upstream "):].strip()
            elif text.startswith("# branch.ab "):
                parts = text[len("# branch.ab "):].split()
                for part in parts:
                    if part.startswith("+"):
                        try:
                            ahead = int(part[1:])
                        except ValueError:
                            ahead = 0
                    elif part.startswith("-"):
                        try:
                            behind = int(part[1:])
                        except ValueError:
                            behind = 0
        elif text.startswith("1 "):
            parts = text.split(" ", 8)
            if len(parts) == 9:
                xy, path = parts[1], parts[8]
                entries.append({"xy": xy, "path": path, "orig_path": ""})
        elif text.startswith("2 "):
            parts = text.split(" ", 9)
            orig = ""
            if i < len(tokens):
                orig = tokens[i].decode("utf-8", errors="surrogateescape")
                i += 1
            if len(parts) == 10:
                xy, path = parts[1], parts[9]
                entries.append({"xy": xy, "path": path, "orig_path": orig})
        elif text.startswith("u "):
            parts = text.split(" ", 10)
            has_unmerged = True
            if len(parts) == 11:
                entries.append({"xy": parts[1], "path": parts[10], "orig_path": ""})
        elif text.startswith("? "):
            entries.append({"xy": "??", "path": text[2:], "orig_path": ""})

    return {
        "branch": branch,
        "unborn": unborn,
        "upstream": upstream,
        "ahead": ahead,
        "behind": behind,
        "has_unmerged": has_unmerged,
        "entries": entries,
    }


def _plan_title(root: Path, rel: str) -> str:
    """``PL-1003 Fix the ending`` for a plan file, or "" for anything else."""
    folder, _, name = rel.rpartition("/")
    if folder != plans.PLANS_DIR:
        return ""
    try:
        number = plans.normalize_number(Path(name).stem)
        if name != f"{number}.md":
            return ""
        title = str(plans.get_plan(root, number).get("title") or "").strip()
    except (ValueError, OSError):
        return ""  # deleted or unreadable: the file name still says which one
    return f"{number} {title}" if title else ""


def _row_order(row: dict[str, Any]) -> tuple[int, str]:
    """Scenes first, then plans, then everything else, each by path."""
    if row["scene_path"]:
        group = 0
    elif row["path"].startswith(f"{plans.PLANS_DIR}/"):
        group = 1
    else:
        group = 2
    return group, row["path"]


def _row_dict(
    root: Path,
    rel: str,
    orig_path: str,
    code: str,
    scenes: dict[str, tuple[str, str]],
) -> dict[str, Any]:
    status_letter = _STATUS_MAP.get(code, code or "M")
    scene_info = scenes.get(rel)
    plan_title = "" if scene_info else _plan_title(root, rel)
    title = scene_info[0] if scene_info else (plan_title or Path(rel).name)
    scene_path = scene_info[1] if scene_info else ""
    # The folder tells rows apart; a plan's number already does, and every
    # scene sits in the manuscript folder, so its chapter is enough.
    shown_path = "" if plan_title else (scene_path or rel)
    folder = Path(shown_path).parent.as_posix() if "/" in shown_path else ""
    openable = (status_letter != "D") and (bool(scene_path) or _is_previewable_repo_file(root, rel))
    return {
        "path": rel,
        "orig_path": orig_path,
        "status": status_letter,
        "title": title,
        "folder": folder,
        "scene_path": scene_path,
        "openable": openable,
    }


def git_status(root: Path, cfg: Config) -> dict[str, Any]:
    """Return structured working-tree status for the Source Control sidebar."""
    if not _is_repo_root(root):
        return {"ok": True, "is_git_repo": False}

    code, out, err = _run_git_sc(
        root,
        ["status", "--porcelain=v2", "-z", "--branch", "--untracked-files=all"],
    )
    if code != 0:
        return {"ok": False, "is_git_repo": True, "error": _clean_git_error(err, out)}

    parsed = _parse_porcelain_v2_z(out)
    remote_code, remotes, _ = _run_git_sc(root, ["remote"])
    in_progress = git_in_progress(root)
    if not in_progress and parsed["has_unmerged"]:
        in_progress = "merge"

    scenes = _scene_lookup(root, cfg)
    staged: list[dict[str, Any]] = []
    changes: list[dict[str, Any]] = []

    for entry in parsed["entries"]:
        rel = entry["path"]
        orig_path = entry["orig_path"]
        if _is_internal_path(rel) or (orig_path and _is_internal_path(orig_path)):
            continue
        xy = entry["xy"]
        if xy == "??":
            changes.append(_row_dict(root, rel, "", "?", scenes))
            continue
        x = xy[0] if len(xy) > 0 else "."
        y = xy[1] if len(xy) > 1 else "."
        if x != ".":
            staged.append(_row_dict(root, rel, orig_path, x, scenes))
        if y != ".":
            changes.append(_row_dict(root, rel, "", y, scenes))

    staged.sort(key=_row_order)
    changes.sort(key=_row_order)
    unique_paths = {r["path"] for r in staged} | {r["path"] for r in changes}
    return {
        "ok": True,
        "is_git_repo": True,
        "branch": parsed["branch"],
        "unborn": parsed["unborn"],
        "upstream": parsed["upstream"],
        "has_remote": remote_code == 0 and bool(remotes.strip()),
        "ahead": parsed["ahead"],
        "behind": parsed["behind"],
        "in_progress": in_progress,
        "staged": staged,
        "changes": changes,
        "count": len(unique_paths),
    }


def _read_blob_bytes(root: Path, spec: str, *, path: str = "") -> bytes | None:
    """Read a blob through repository filters (``--filters`` decrypts git-crypt)."""
    args = ["cat-file", "--filters"]
    if path:
        args.append(f"--path={path}")
    code, out, _ = _run_git_sc(root, [*args, spec])
    if code != 0:
        return None
    return out


def _is_binary(raw: bytes | None) -> bool:
    if raw is None:
        return False
    return raw.startswith(_GIT_CRYPT_MAGIC) or b"\x00" in raw[:8000]


def _fmt_size(size: int) -> str:
    if size < 1024:
        return f"{size} B"
    if size < 1024 * 1024:
        return f"{size / 1024:.1f} KB"
    return f"{size / (1024 * 1024):.1f} MB"


def _find_staged_orig_path(root: Path, rel: str) -> str:
    # Do not pass `-- <rel>` here: filtering out the old path prevents Git
    # from detecting the staged rename and emitting orig_path.
    code, out, _ = _run_git_sc(
        root,
        ["status", "--porcelain=v2", "-z", "--untracked-files=all"],
    )
    if code != 0:
        return ""
    parsed = _parse_porcelain_v2_z(out)
    for entry in parsed["entries"]:
        if entry["path"] == rel and entry["orig_path"]:
            return entry["orig_path"]
    return ""


def _decode_text(raw: bytes | None) -> str:
    if raw is None:
        return ""
    text, _is_utf8 = decode_repo_bytes(raw)
    return text.replace("\r\n", "\n").replace("\r", "\n")


def git_index_text(root: Path, path: str) -> tuple[Path, str | None]:
    """The file at *path* and its staged text: the left side of an unstaged diff."""
    rel, target = resolve_git_path(root, path)
    staged = _read_blob_bytes(root, f":{rel}")
    return target, None if staged is None or _is_binary(staged) else _decode_text(staged)


def _regular_index_entry(root: Path, path: str) -> tuple[str, str] | None:
    code, raw, _ = _run_git_sc(root, ["ls-files", "--stage", "-z", "--", path])
    header, _, matched = raw.removesuffix(b"\0").partition(b"\t")
    fields = header.split()
    if code or matched != os.fsencode(path) or len(fields) != 3:
        return None
    mode, oid, stage = fields
    if stage != b"0" or mode not in {b"100644", b"100755"}:
        return None
    return mode.decode("ascii"), oid.decode("ascii")


def _stage_change_key(entry: tuple[str, str], working: bytes) -> str:
    mode, oid = entry
    return f"{mode}:{oid}:{hashlib.sha256(working).hexdigest()}"


def _staged_base_path(root: Path, path: str) -> str:
    original = _find_staged_orig_path(root, path)
    return original if original and not _is_internal_path(original) else path


def _regular_head_entry(root: Path, path: str) -> tuple[str, str] | None:
    code, raw, _ = _run_git_sc(root, ["ls-tree", "-z", "HEAD", "--", path])
    header, _, matched = raw.removesuffix(b"\0").partition(b"\t")
    fields = header.split()
    if code or matched != os.fsencode(path) or len(fields) != 3:
        return None
    mode, kind, oid = fields
    if kind != b"blob" or mode not in {b"100644", b"100755"}:
        return None
    return mode.decode("ascii"), oid.decode("ascii")


def _unstage_change_key(entry: tuple[str, str], base: tuple[str, str], base_path: str) -> str:
    return ":".join((*entry, *base, base_path))


def git_diff(
    root: Path,
    cfg: Config,
    path: str,
    *,
    staged: bool = False,
    against_head: bool = False,
    mode: str = "inline",
    context: str = "changes",
    orig_path: str = "",
    render_diff: Callable[..., str | dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Return rendered diff HTML (or binary metadata) for one changed file."""
    del cfg  # reserved for future diff settings
    rel, target = resolve_git_path(root, path)
    clean_orig = ""
    if orig_path:
        clean_orig, _ = resolve_git_path(root, orig_path)

    entry = None
    base = None
    if rel == path and (staged or (not against_head and target.is_file() and not target.is_symlink())):
        entry = _regular_index_entry(root, rel)
    if staged or against_head:
        base_path = clean_orig or _staged_base_path(root, rel)
        clean_orig = base_path if base_path != rel else ""
        if staged and entry:
            base = _regular_head_entry(root, base_path)
        if base:
            old_bytes = _read_blob_bytes(root, base[1], path=base_path)
        else:
            old_bytes = _read_blob_bytes(root, f"HEAD:{base_path}") if _has_head(root) else None
    else:
        old_bytes = _read_blob_bytes(root, entry[1], path=rel) if entry else _read_blob_bytes(root, f":{rel}")
    if staged:
        new_bytes = _read_blob_bytes(root, entry[1], path=rel) if entry else _read_blob_bytes(root, f":{rel}")
    else:
        new_bytes = target.read_bytes() if target.is_file() else None

    if _is_binary(old_bytes) or _is_binary(new_bytes):
        old_size = len(old_bytes) if old_bytes is not None else 0
        new_size = len(new_bytes) if new_bytes is not None else 0
        encrypted = (
            (old_bytes is not None and old_bytes.startswith(_GIT_CRYPT_MAGIC))
            or (new_bytes is not None and new_bytes.startswith(_GIT_CRYPT_MAGIC))
        )
        title = "Encrypted file changed" if encrypted else "Binary file changed"
        detail = (
            "This file is still encrypted by git-crypt."
            if encrypted
            else f"Before: {_fmt_size(old_size)} &rarr; After: {_fmt_size(new_size)}"
        )
        diff_html = (
            f'<div class="git-sc-binary-diff">'
            f'<strong>{html.escape(title)}</strong>'
            f'<p>{detail}</p>'
            f'</div>'
        )
        return {
            "ok": True,
            "path": rel,
            "staged": staged,
            "binary": True,
            "old_size": old_size,
            "new_size": new_size,
            "diff_html": diff_html,
        }

    old_text = _decode_text(old_bytes)
    new_text = _decode_text(new_bytes)
    diff_mode = "side-by-side" if mode == "side-by-side" else "inline"
    show_full = context == "full"
    shown = render_diff(old_text, new_text, diff_mode, show_full) if render_diff else ""
    if not isinstance(shown, dict):
        shown = {"diff_html": shown}
    if entry and old_bytes is not None and new_bytes is not None:
        if decode_repo_bytes(old_bytes)[1] and decode_repo_bytes(new_bytes)[1]:
            if staged and base:
                shown["unstage_key"] = _unstage_change_key(entry, base, base_path)
            elif not staged:
                shown["stage_key"] = _stage_change_key(entry, new_bytes)
    return {
        "ok": True,
        "path": rel,
        "orig_path": clean_orig,
        "staged": staged,
        "binary": False,
        **shown,
    }


def _index_change_conflict() -> dict[str, Any]:
    return {"ok": False, "conflict": True, "error": "The diff changed. Review the refreshed diff and try again."}


def _stage_worktree_bytes(target: Path) -> bytes | None:
    try:
        return target.read_bytes() if target.is_file() and not target.is_symlink() else None
    except FileNotFoundError:
        return None


def git_stage_change(
    root: Path, path: str, stage_key: str, select: Callable[[str, str], str],
) -> dict[str, Any]:
    """Stage a selected change from the filtered diff, leaving the worktree alone."""
    rel, target = resolve_git_path(root, path)
    if rel != path:
        return _index_change_conflict()
    entry = _regular_index_entry(root, rel)
    in_progress = git_in_progress(root)
    if in_progress:
        return _in_progress_error(in_progress)

    working = _stage_worktree_bytes(target)
    if entry is None or working is None or stage_key != _stage_change_key(entry, working):
        return _index_change_conflict()
    original = _read_blob_bytes(root, entry[1], path=rel)
    if original is None or any(_is_binary(raw) or not decode_repo_bytes(raw)[1] for raw in (original, working)):
        return {"ok": False, "error": "Staging a change requires a UTF-8 text file."}

    selected = select(_decode_text(original), _decode_text(working))
    return _update_index_text(root, rel, entry, original, selected, lambda: _stage_worktree_bytes(target) == working)


def git_unstage_change(
    root: Path, path: str, unstage_key: str, select: Callable[[str, str], str],
) -> dict[str, Any]:
    """Put one staged text block back to its HEAD version in the index."""
    rel, _ = resolve_git_path(root, path)
    if rel != path:
        return _index_change_conflict()
    in_progress = git_in_progress(root)
    if in_progress:
        return _in_progress_error(in_progress)

    entry = _regular_index_entry(root, rel)
    base_path = _staged_base_path(root, rel)
    base = _regular_head_entry(root, base_path)
    if entry is None or base is None or unstage_key != _unstage_change_key(entry, base, base_path):
        return _index_change_conflict()
    original = _read_blob_bytes(root, entry[1], path=rel)
    committed = _read_blob_bytes(root, base[1], path=base_path)
    if original is None or committed is None or any(
        _is_binary(raw) or not decode_repo_bytes(raw)[1] for raw in (original, committed)
    ):
        return {"ok": False, "error": "Unstaging a change requires a UTF-8 text file."}

    selected = select(_decode_text(original), _decode_text(committed))

    def base_is_current() -> bool:
        return _staged_base_path(root, rel) == base_path and _regular_head_entry(root, base_path) == base

    return _update_index_text(root, rel, entry, original, selected, base_is_current)


def _update_index_text(
    root: Path, path: str, entry: tuple[str, str], original: bytes, selected: str,
    comparison_is_current: Callable[[], bool],
) -> dict[str, Any]:
    mode, oid = entry
    # A reversible filter should round-trip the old blob. If the attributes or
    # filter changed since staging, avoid mixing that conversion into this edit.
    hash_args = ["hash-object", "--stdin", f"--path={path}"]
    code, out, err = _run_git_sc(root, hash_args, stdin_bytes=original)
    if code:
        return {"ok": False, "error": _clean_git_error(err, out)}
    if out.strip() != oid.encode("ascii"):
        return {"ok": False, "error": "Git filters changed the staged text. Use the whole-file action for this file."}
    code, out, err = _run_git_sc(root, [*hash_args, "-w"], stdin_bytes=encode_repo_edit(original, selected))
    if code:
        return {"ok": False, "error": _clean_git_error(err, out)}
    if out.strip() == oid.encode("ascii"):
        return {"ok": False, "error": "This block already matches the Git index."}

    index_info = mode.encode("ascii") + b" " + out.strip() + b"\t" + os.fsencode(path) + b"\0"
    return _replace_index_entry(root, path, entry, index_info, comparison_is_current)


def _replace_index_entry(
    root: Path, path: str, entry: tuple[str, str], index_info: bytes, comparison_is_current: Callable[[], bool],
) -> dict[str, Any]:
    # Hold Git's real index lock through the final check and installation. Git
    # updates a copy so errors can never leave a partially written index behind.
    code, out, err = _run_git_sc(root, ["rev-parse", "--git-path", "index"])
    if code:
        return {"ok": False, "error": _clean_git_error(err, out)}
    index = root / os.fsdecode(out.removesuffix(b"\n"))
    lock = index.with_name(index.name + ".lock")
    try:
        lock.open("xb").close()
    except FileExistsError:
        return {"ok": False, "error": "Git is updating the index. Try again after it finishes."}
    try:
        if _regular_index_entry(root, path) != entry:
            return _index_change_conflict()
        fd, copy_name = tempfile.mkstemp(prefix="proseview-index-", dir=index.parent)
        os.close(fd)
        copy = Path(copy_name)
        try:
            shutil.copy2(index, copy)
            code, out, err = _run_git_sc(
                root, ["update-index", "-z", "--index-info"], stdin_bytes=index_info, index_file=copy,
            )
            if code:
                return {"ok": False, "error": _clean_git_error(err, out)}
            if not comparison_is_current():
                return _index_change_conflict()
            os.replace(copy, index)
        finally:
            copy.unlink(missing_ok=True)
    finally:
        lock.unlink()
    return {"ok": True, "path": path}


def git_stage(
    root: Path,
    paths: list[str] | None = None,
    *,
    all_files: bool = False,
) -> dict[str, Any]:
    """Stage specific repository paths or all non-``.proseview/`` changes."""
    in_progress = git_in_progress(root)
    if in_progress:
        return _in_progress_error(in_progress)

    if all_files:
        # Stage the exact non-internal dirty/untracked paths instead of
        # `git add -A -- . :!.proseview`: when `.gitignore` ignores
        # `.proseview/`, Git exits non-zero complaining that the negative
        # pathspec matched an ignored path.
        s_code, s_out, s_err = _run_git_sc(
            root,
            ["status", "--porcelain=v2", "-z", "--untracked-files=all"],
        )
        if s_code != 0:
            return {"ok": False, "error": _clean_git_error(s_err, s_out)}
        parsed = _parse_porcelain_v2_z(s_out)
        clean_paths: list[str] = []
        for entry in parsed["entries"]:
            rel = entry["path"]
            if _is_internal_path(rel):
                continue
            xy = entry["xy"]
            if xy == "??" or (len(xy) > 1 and xy[1] != "."):
                clean_paths.append(rel)
        if not clean_paths:
            return {"ok": True}
        for i in range(0, len(clean_paths), 200):
            chunk = clean_paths[i:i + 200]
            code, out, err = _run_git_sc(root, ["add", "-A", "--", *chunk])
            if code != 0:
                return {"ok": False, "error": _clean_git_error(err, out)}
        return {"ok": True}
    else:
        if not paths:
            return {"ok": False, "error": "No paths provided."}
        clean_paths = [resolve_git_path(root, p)[0] for p in paths]
        code, out, err = _run_git_sc(root, ["add", "-A", "--", *clean_paths])
        if code != 0:
            return {"ok": False, "error": _clean_git_error(err, out)}
        return {"ok": True}


def git_unstage(
    root: Path,
    paths: list[str] | None = None,
    *,
    all_files: bool = False,
) -> dict[str, Any]:
    """Unstage specific repository paths or all staged files."""
    in_progress = git_in_progress(root)
    if in_progress:
        return _in_progress_error(in_progress)

    has_head = _has_head(root)
    if all_files:
        args = ["reset", "-q", "HEAD", "--", "."] if has_head else ["rm", "--cached", "-r", "-q", "--", "."]
    else:
        if not paths:
            return {"ok": False, "error": "No paths provided."}
        clean_paths = [resolve_git_path(root, p)[0] for p in paths]
        args = (["reset", "-q", "HEAD", "--", *clean_paths] if has_head
                else ["rm", "--cached", "-q", "--", *clean_paths])

    code, out, err = _run_git_sc(root, args)
    if code != 0:
        return {"ok": False, "error": _clean_git_error(err, out)}
    return {"ok": True}


def git_discard(
    root: Path, cfg: Config, path: str, *, expected_status: str | None = None,
) -> dict[str, Any]:
    """Safely discard working-tree changes for *path*.

    - Untracked files move into ``.proseview/trash/`` via ``trash_checked_path``.
    - Deleted tracked files are restored directly (nothing on disk to back up).
    - Modified binary tracked files are copied into ``.proseview/trash/`` first.
    - Modified text tracked files are saved via ``record_file_backup`` first.
    """
    del cfg
    in_progress = git_in_progress(root)
    if in_progress:
        return _in_progress_error(in_progress)

    rel, target = resolve_git_path(root, path)
    if expected_status is not None and rel != path:
        return {"ok": False, "error": "The selected path could not be matched exactly."}
    if target.is_symlink():
        return {"ok": False, "error": "Discard is unavailable for symbolic links. Use Git in a terminal."}
    code, out, err = _run_git_sc(
        root,
        ["status", "--porcelain=v2", "-z", "--untracked-files=all", "--", rel],
    )
    if code != 0:
        return {"ok": False, "error": _clean_git_error(err, out)}
    parsed = _parse_porcelain_v2_z(out)
    entry = next((e for e in parsed["entries"] if e["path"] == rel), None)
    if entry is None:
        return {"ok": False, "error": "No uncommitted changes for this file."}
    status = entry["xy"][1]
    if expected_status is not None and (status == "." or _STATUS_MAP.get(status, status) != expected_status):
        return {"ok": False, "error": "Git status changed. Review this file before discarding."}

    if entry["xy"] == "??":
        trashed = trash_checked_path(root, target, copy_only=False)
        return {"ok": True, "action": "trashed", "path": rel, "trash_path": trashed["trash_path"]}

    if not target.exists():
        c_code, c_out, c_err = _run_git_sc(root, ["checkout", "--", rel])
        if c_code != 0:
            return {"ok": False, "error": _clean_git_error(c_err, c_out)}
        return {"ok": True, "action": "restored", "path": rel}

    raw = target.read_bytes()
    backup_path = ""
    trash_path = ""
    if _is_binary(raw):
        trash_path = trash_checked_path(root, target, copy_only=True)["trash_path"]
    else:
        text, _is_utf8 = decode_repo_bytes(raw)
        backup = record_file_backup(root, target, text, "Pre-Discard State")
        if backup is not None:
            try:
                backup_path = backup.resolve().relative_to(root.resolve()).as_posix()
            except ValueError:
                backup_path = ""
        else:
            # max_backups <= 0 (or backup skipped): still keep a copy in trash.
            trash_path = trash_checked_path(root, target, copy_only=True)["trash_path"]

    c_code, c_out, c_err = _run_git_sc(root, ["checkout", "--", rel])
    if c_code != 0:
        return {"ok": False, "error": _clean_git_error(c_err, c_out)}

    result: dict[str, Any] = {"ok": True, "action": "restored", "path": rel}
    if backup_path:
        result["backup_path"] = backup_path
    if trash_path:
        result["trash_path"] = trash_path
    return result


def git_discard_paths(root: Path, cfg: Config, entries: Any) -> dict[str, Any]:
    """Discard the confirmed working-tree paths and report each outcome."""
    if not isinstance(entries, list) or not entries:
        raise ValueError("No files selected for discard.")
    paths: dict[str, str] = {}
    for entry in entries:
        if (not isinstance(entry, dict) or not isinstance(entry.get("path"), str)
                or not entry["path"] or not isinstance(entry.get("status"), str) or not entry["status"]):
            raise ValueError("Each selected file must have a path and Git status.")
        if entry["path"] in paths:
            raise ValueError("A file was selected more than once.")
        paths[entry["path"]] = entry["status"]

    results = []
    for path, status in paths.items():
        try:
            result = git_discard(root, cfg, path, expected_status=status)
        except (OSError, ValueError) as exc:
            result = {"ok": False, "error": str(exc)}
        results.append({**result, "path": path})
    return {"ok": all(result["ok"] for result in results), "results": results}


def _unstage_internal_paths(root: Path) -> None:
    """Unstage ``.proseview/`` if it was staged outside Proseview."""
    if _has_head(root):
        _run_git_sc(root, ["reset", "-q", "HEAD", "--", ".proseview"])
    else:
        _run_git_sc(root, ["rm", "--cached", "-r", "-q", "--ignore-unmatch", "--", ".proseview"])


def _head_commit_info(root: Path) -> tuple[str, str]:
    """Return ``(short_hash, subject)`` for HEAD, or ``("", "")``."""
    code, out, _ = _run_git_sc(root, ["log", "-1", "--format=%h%x00%s"])
    if code != 0:
        return "", ""
    parts = out.decode("utf-8", errors="replace").strip().split("\x00", 1)
    if not parts:
        return "", ""
    return parts[0], (parts[1] if len(parts) > 1 else "")


#: Per-file and total character caps for diffs sent to Smart Commit planning.
_MAX_FILE_DIFF = 6_000
_MAX_TOTAL_DIFF = 48_000


def _clip_diff_text(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    return text[:limit].rstrip() + "\n... [truncated]"


def git_smart_commit_context(
    root: Path,
    cfg: Config,
    *,
    staged_only: bool = False,
) -> dict[str, Any]:
    """Collect status metadata and bounded diffs for Smart Commit planning."""
    if not _is_repo_root(root):
        return {"ok": False, "error": "Not a Git repository."}

    in_progress = git_in_progress(root)
    if in_progress:
        return _in_progress_error(in_progress)

    status = git_status(root, cfg)
    if not status.get("ok"):
        return status

    if staged_only:
        rows = list(status["staged"])
        if not rows:
            return {"ok": False, "error": "No staged changes."}
    else:
        seen: dict[str, dict[str, Any]] = {}
        for row in status["staged"]:
            seen[row["path"]] = dict(row, staged=True)
        for row in status["changes"]:
            if row["path"] in seen:
                seen[row["path"]]["unstaged"] = True
            else:
                seen[row["path"]] = dict(row, staged=False)
        rows = sorted(seen.values(), key=_row_order)
        if not rows:
            return {"ok": False, "error": "No uncommitted changes."}

    has_head = _has_head(root)
    sections: list[str] = []
    remaining = _MAX_TOTAL_DIFF
    files_meta: list[dict[str, Any]] = []

    for row in rows:
        rel = row["path"]
        orig_path = row.get("orig_path") or ""
        letter = row.get("status") or "M"
        files_meta.append({
            "path": rel,
            "orig_path": orig_path,
            "status": letter,
            "title": row.get("title") or Path(rel).name,
            "folder": row.get("folder") or "",
        })
        if remaining <= 0:
            sections.append(f"### {rel} [{letter}]\n(diff omitted to fit budget)")
            continue

        cap = min(_MAX_FILE_DIFF, remaining)
        diff_text = ""
        if letter == "U" and not staged_only:
            try:
                _clean, target = resolve_git_path(root, rel)
                raw = target.read_bytes() if target.is_file() else b""
            except (ValueError, PermissionError, OSError):
                raw = b""
            if _is_binary(raw):
                diff_text = f"New binary file ({_fmt_size(len(raw))})."
            else:
                decoded = _decode_text(raw)
                body_lines = "\n".join(f"+{line}" for line in decoded.splitlines()[:200])
                diff_text = f"--- /dev/null\n+++ b/{rel}\n{body_lines}"
        else:
            diff_args = ["--no-pager", "diff", "--no-color", "--no-ext-diff"]
            if staged_only:
                diff_args.append("--staged")
            elif has_head:
                diff_args.append("HEAD")
            else:
                diff_args.append("--cached")
            diff_args.append("--")
            if orig_path:
                diff_args.append(orig_path)
            diff_args.append(rel)
            d_code, d_out, _ = _run_git_sc(root, diff_args)
            if d_code == 0 and d_out:
                if _is_binary(d_out):
                    diff_text = "Binary file changed."
                else:
                    diff_text = d_out.decode("utf-8", errors="replace").strip()
            else:
                # Fall back to working-tree diff when an unborn repo has unstaged edits.
                if not staged_only and not has_head:
                    w_code, w_out, _ = _run_git_sc(root, ["--no-pager", "diff", "--no-color", "--no-ext-diff", "--", rel])
                    if w_code == 0 and w_out and not _is_binary(w_out):
                        diff_text = w_out.decode("utf-8", errors="replace").strip()
                if not diff_text:
                    diff_text = f"Status: {letter} (no textual diff available)"

        clipped = _clip_diff_text(diff_text, cap)
        header = f"### {rel} [{letter}]" + (f" (renamed from {orig_path})" if orig_path else "")
        section = f"{header}\n{clipped}"
        sections.append(section)
        remaining -= len(section)

    meta_header = [
        f"Branch: {status.get('branch') or '(unknown)'}",
        f"Scope: {'staged changes only' if staged_only else 'all uncommitted changes'} ({len(rows)} files)",
        f"Eligible paths ({len(rows)}):",
        *[f"- {f['path']} [{f['status']}]" for f in files_meta],
        "",
        "Diffs:",
        "",
    ]
    return {
        "ok": True,
        "branch": status.get("branch", ""),
        "upstream": status.get("upstream", ""),
        "ahead": status.get("ahead", 0),
        "behind": status.get("behind", 0),
        "unborn": status.get("unborn", False),
        "staged_only": staged_only,
        "files": files_meta,
        "prompt_context": "\n".join(meta_header) + "\n\n".join(sections),
    }


def smart_commit_group(
    item: Any, number: int, eligible: set[str], claimed: set[str],
) -> dict[str, Any] | None:
    """Keep only eligible paths that have not been assigned to an earlier group."""
    if not isinstance(item, dict) or not isinstance(item.get("paths"), list):
        return None
    message = str(item.get("message") or "").strip()
    if not message:
        return None
    paths: list[str] = []
    for path in item["paths"]:
        rel = str(path or "").strip().replace("\\", "/")
        if rel in eligible and rel not in claimed:
            claimed.add(rel)
            paths.append(rel)
    if not paths:
        return None
    return {
        "id": f"grp-{number}",
        "paths": paths,
        "subject": message.splitlines()[0].strip(),
        "message": message,
    }


class SmartCommitPreview:
    """Read complete group objects from a streamed JSON plan."""

    _opening = re.compile(r'\{\s*"groups"\s*:\s*\[')

    def __init__(self, eligible: set[str]) -> None:
        self.eligible = eligible
        self.claimed: set[str] = set()
        self.pending = ""
        self.decoder = json.JSONDecoder()
        self.number = 0
        self.opened = False
        self.needs_comma = False
        self.finished = False

    def feed(self, delta: str) -> list[dict[str, Any]]:
        if self.finished:
            return []
        self.pending += delta
        if len(self.pending) > 524_288:
            self.finished = True
            return []
        if not self.opened:
            opening = self._opening.search(self.pending)
            if opening is None:
                return []
            self.opened = True
            self.pending = self.pending[opening.end():]

        groups = []
        while self.number < 20:
            self.pending = self.pending.lstrip()
            if not self.pending:
                break
            if self.needs_comma and self.pending.startswith(","):
                self.pending = self.pending[1:]
                self.needs_comma = False
                continue
            if self.needs_comma or not self.pending.startswith("{"):
                self.finished = True
                break
            try:
                item, end = self.decoder.raw_decode(self.pending)
            except json.JSONDecodeError:
                break  # The next chunk may complete this object.
            except RecursionError:
                self.finished = True
                break
            self.pending = self.pending[end:]
            self.needs_comma = True
            self.number += 1
            group = smart_commit_group(item, self.number, self.eligible, self.claimed)
            if group:
                groups.append(group)
        if self.number == 20:
            self.finished = True
        return groups


def git_commit_paths(
    root: Path,
    cfg: Config,
    paths: list[str],
    message: str,
    *,
    staged_only: bool = False,
) -> dict[str, Any]:
    """Commit a specific subset of *paths* (or the staged index when *staged_only*).

    Leaves unrelated dirty and unrelated already-staged files untouched so
    grouped Smart Commit execution is atomic per group.
    """
    del cfg
    in_progress = git_in_progress(root)
    if in_progress:
        return _in_progress_error(in_progress)

    if not _is_repo_root(root):
        return {"ok": False, "error": "Not a Git repository."}

    msg = str(message or "").strip()
    if not msg:
        return {"ok": False, "error": "Commit message cannot be empty."}

    _unstage_internal_paths(root)

    if staged_only:
        c_code, _, _ = _run_git_sc(root, ["diff", "--cached", "--quiet"])
        if c_code == 0:
            return {"ok": False, "error": "No staged changes."}
        code, out, err = _run_git_sc(
            root,
            ["commit", "-F", "-"],
            timeout=COMMIT_TIMEOUT_S,
            literal_paths=False,
            stdin_bytes=(msg + "\n").encode("utf-8"),
        )
        if code != 0:
            return {"ok": False, "error": _clean_git_error(err, out, kind="commit")}
        short_hash, subject = _head_commit_info(root)
        return {"ok": True, "committed": True, "hash": short_hash, "subject": subject}

    if not paths:
        return {"ok": False, "error": "No paths provided for commit group."}

    clean_paths: list[str] = []
    seen_paths: set[str] = set()
    for raw_p in paths:
        rel, _ = resolve_git_path(root, raw_p)
        if rel not in seen_paths:
            seen_paths.add(rel)
            clean_paths.append(rel)

    s_code, s_out, s_err = _run_git_sc(
        root,
        ["status", "--porcelain=v2", "-z", "--untracked-files=all"],
    )
    if s_code != 0:
        return {"ok": False, "error": _clean_git_error(s_err, s_out)}
    parsed = _parse_porcelain_v2_z(s_out)

    commit_paths = list(clean_paths)
    commit_set = set(commit_paths)
    already_staged_orig: set[str] = set()
    orig_staged: list[str] = []
    for entry in parsed["entries"]:
        rel = entry["path"]
        orig = entry["orig_path"]
        if _is_internal_path(rel) or (orig and _is_internal_path(orig)):
            continue
        xy = entry["xy"]
        if xy != "??" and len(xy) > 0 and xy[0] != ".":
            if rel not in orig_staged:
                orig_staged.append(rel)
            if orig and orig not in orig_staged:
                orig_staged.append(orig)
        if orig and rel in commit_set and orig not in commit_set:
            commit_set.add(orig)
            commit_paths.append(orig)
            already_staged_orig.add(orig)

    add_paths = [p for p in commit_paths if p not in already_staged_orig]

    if _has_head(root):
        if add_paths:
            add_code, add_out, add_err = _run_git_sc(root, ["add", "-A", "--", *add_paths])
            if add_code != 0:
                return {"ok": False, "error": _clean_git_error(add_err, add_out)}
        # Use explicit :(literal) pathspecs so hooks keep globbing normally
        # while paths containing [, ], *, or ? are matched literally.
        literal_specs = [f":(literal){p}" for p in commit_paths]
        code, out, err = _run_git_sc(
            root,
            ["commit", "-F", "-", "--only", "--", *literal_specs],
            timeout=COMMIT_TIMEOUT_S,
            literal_paths=False,
            stdin_bytes=(msg + "\n").encode("utf-8"),
        )
        if code != 0:
            return {"ok": False, "error": _clean_git_error(err, out, kind="commit")}
        short_hash, subject = _head_commit_info(root)
        return {"ok": True, "committed": True, "hash": short_hash, "subject": subject}

    # Unborn repository (initial commit): temporarily stage only this group.
    _run_git_sc(root, ["rm", "--cached", "-r", "-q", "--ignore-unmatch", "--", "."])
    add_code, add_out, add_err = _run_git_sc(root, ["add", "-A", "--", *commit_paths])
    if add_code != 0:
        if orig_staged:
            _run_git_sc(root, ["add", "-A", "--", *orig_staged])
        return {"ok": False, "error": _clean_git_error(add_err, add_out)}
    code, out, err = _run_git_sc(
        root,
        ["commit", "-F", "-"],
        timeout=COMMIT_TIMEOUT_S,
        literal_paths=False,
        stdin_bytes=(msg + "\n").encode("utf-8"),
    )
    if code != 0:
        _run_git_sc(root, ["rm", "--cached", "-r", "-q", "--ignore-unmatch", "--", "."])
        if orig_staged:
            _run_git_sc(root, ["add", "-A", "--", *orig_staged])
        return {"ok": False, "error": _clean_git_error(err, out, kind="commit")}

    restore_staged = [p for p in orig_staged if p not in commit_set]
    if restore_staged:
        _run_git_sc(root, ["add", "-A", "--", *restore_staged])
    short_hash, subject = _head_commit_info(root)
    return {"ok": True, "committed": True, "hash": short_hash, "subject": subject}


def git_commit(
    root: Path,
    cfg: Config,
    message: str,
    *,
    push: bool = False,
) -> dict[str, Any]:
    """Commit staged changes, or all non-``.proseview/`` changes if none staged."""
    in_progress = git_in_progress(root)
    if in_progress:
        return _in_progress_error(in_progress)

    msg = str(message or "").strip()
    if not msg:
        return {"ok": False, "error": "Commit message cannot be empty."}

    status = git_status(root, cfg)
    if not status.get("ok"):
        return status
    if not status.get("is_git_repo"):
        return {"ok": False, "error": "Not a Git repository."}

    # Ensure internal files staged in a terminal never slip into a commit.
    _unstage_internal_paths(root)

    status = git_status(root, cfg)
    if not status.get("ok"):
        return status

    if not status["staged"]:
        if not status["changes"]:
            return {"ok": False, "error": "Nothing to commit."}
        stage_res = git_stage(root, all_files=True)
        if not stage_res["ok"]:
            return stage_res

    code, out, err = _run_git_sc(
        root,
        ["commit", "-F", "-"],
        timeout=COMMIT_TIMEOUT_S,
        literal_paths=False,
        stdin_bytes=(msg + "\n").encode("utf-8"),
    )
    if code != 0:
        return {"ok": False, "error": _clean_git_error(err, out, kind="commit")}

    if push:
        push_res = git_push(root)
        if not push_res["ok"]:
            return {
                "ok": True,
                "committed": True,
                "pushed": False,
                "push_error": push_res["error"],
            }
        return {"ok": True, "committed": True, "pushed": True}

    return {"ok": True, "committed": True, "pushed": False}


def git_push(root: Path) -> dict[str, Any]:
    """Push the current branch to its upstream remote with no prompts."""
    in_progress = git_in_progress(root)
    if in_progress:
        return _in_progress_error(in_progress)

    u_code, _, _ = _run_git_sc(
        root,
        ["rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}"],
    )
    if u_code != 0:
        return {"ok": False, "error": "No upstream branch."}

    code, out, err = _run_git_sc(root, ["push"], timeout=REMOTE_TIMEOUT_S, literal_paths=False)
    if code != 0:
        return {"ok": False, "error": _clean_git_error(err, out, kind="push")}
    return {"ok": True}


def git_fetch(root: Path) -> dict[str, Any]:
    """Update remote-tracking refs without integrating them into the branch."""
    if not _is_repo_root(root):
        return {"ok": False, "error": "This folder is not a Git repository."}
    code, out, err = _run_git_sc(
        root, ["fetch", "--no-recurse-submodules"], timeout=REMOTE_TIMEOUT_S, literal_paths=False,
    )
    if code != 0:
        return {"ok": False, "error": _clean_git_error(err, out)}
    return {"ok": True}
