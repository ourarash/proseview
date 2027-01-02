"""Minimal local HTTP server for ``proseview serve``.

Endpoints
---------
GET  /             Serve the dashboard HTML (cached, invalidated on file changes).
POST /insert-todo  Insert a TODO comment into a manuscript file.
"""

from __future__ import annotations

import base64
import gzip
import hashlib as _hashlib
from html import escape as html_escape
import json
import math
import os
import queue
import re
import secrets
import select
import signal
import sys
import tempfile
import threading
import uuid
import webbrowser
from datetime import datetime
from hmac import compare_digest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from time import perf_counter
from typing import Callable, Any

from .config import GENRE_MTLD_BANDS, LABEL_COLORS, Config, LabelsConfig, _parse_yaml, book_config_keys, lexical_bands, normalize_label_color, validated_band
from .agy_acp_client import AgyAuthError, AgyProtocolError, AgyUnavailableError
from .claude_agent_client import ClaudeProtocolError, ClaudeUnavailableError, claude_logged_in, open_login_terminal
from .codex_app_server import CodexAuthError, CodexProtocolError, CodexUnavailableError
from .discuss import ContextError, DiscussManager
from .export import ExportError
from .export_dashboard import (
    ExportJobs, PdfPages, PreviewCache, build_preview, exported_file, open_in_system, outline as export_outline,
    save_cover, save_reading_layout, selection_from_request,
)
from .highlights import strip_markdown_for_offsets
from .history import is_git_repo as _is_git_repo, record_today, what_changed
from .source_control import (
    git_commit as _git_commit,
    git_commit_paths as _git_commit_paths,
    git_diff as _git_diff,
    git_discard as _git_discard,
    git_discard_paths as _git_discard_paths,
    git_fetch as _git_fetch,
    git_in_progress as _git_in_progress,
    git_index_text as _git_index_text,
    git_push as _git_push,
    git_stage as _git_stage,
    git_stage_change as _git_stage_change,
    git_status as _git_status,
    git_unstage as _git_unstage,
    git_unstage_change as _git_unstage_change,
)
from .hunks import Block, all_block_ids, changed_blocks, classify_whitespace_change, compose, split_lines
from .patches import Hunk, parse_hunks
from .qr import svg as qr_svg
from .remote import LAPTOP_ONLY_PATHS, RemoteError, RemoteSession
from .privacy import PrivacyLock, parse_idle_minutes
from .ai_mode import AI_OFF_ERROR, ai_enabled, is_ai_route, set_ai_enabled
from .speech import SpeechError, SpeechService
from .generator import (
    TEMPLATE_DIR, _load_app_css, _load_asset, build_analysis_payload, build_dashboard,
    build_longform_outline, build_revision_payload,
    build_scene_data, scene_highlights,
)
from .lexical import paragraph_blocks, calculate_lexical_stats, prose_only
from .repo import (
    CONTEXT_SKIP_DIRS,
    _entry_name_for_kind,
    atomic_write_bytes,
    backup_dir_for,
    build_sidebar_tree,
    record_file_backup,
    _file_node as _repo_file_node,
    atomic_write_text as _atomic_write_text,
    create_repository_entry,
    decode_repo_bytes,
    encode_repo_edit,
    read_repo_text,
    require_utf8_file,
    rename_repository_entry,
    resolve_visible_repository_path,
    sidebar_file_changes,
    sidebar_files,
    trash_repository_entry,
)
from .scenes import (
    BOOKMARK_RE,
    _extract_scene_label,
    collect_scene_stats,
    extract_scene_text,
    filter_scenes,
    load_spine,
    spine_scene_keys,
    replace_frontmatter,
    resolve_manuscript_dir,
    scene_header,
    sort_scenes,
    split_frontmatter,
    update_frontmatter_scalar,
)
from .story import resolve_label_catalog
from .watch import watch as _watch
from urllib.parse import unquote, urlparse, parse_qs
import time as _time

DEFAULT_PORT = 7842


# ── AI proposal bridge ───────────────────────────────────────────────────────

_ai_proposals: dict[str, dict[str, Any]] = {}
_ai_clients: dict[str, dict[str, Any]] = {}
_ai_lock = threading.Lock()
_settings_lock = threading.Lock()
_HTML_COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)

#: POST endpoints that take an absolute file path from the page and write
#: through it. Each one is containment-checked against the served repo.
#: Every endpoint that takes a client-supplied ``abs_path``. Membership here is
#: what routes a request through :meth:`_Handler._contained_abs_path`, so an
#: omission is silent: the endpoint keeps working and simply stops being
#: contained. ``/delete-fm-todo`` was missing for exactly that reason.
#: ``tests/test_server.py`` reads the dispatch back and fails on a new gap.
_ABS_PATH_ENDPOINTS: frozenset[str] = frozenset({
    "/insert-todo", "/edit-todo", "/delete-todo", "/delete-fm-todo", "/todo-to-plan",
    "/add-note", "/edit-note", "/delete-note", "/add-comment",
    "/add-bookmark", "/edit-bookmark", "/delete-bookmark", "/clear-bookmarks",
    "/save-scene", "/scene-diff", "/add-frontmatter",
})


def _string_map(value: object) -> dict[str, str] | None:
    """A JSON object of strings (such as expected file hashes), or None."""
    return {str(k): str(v) for k, v in value.items()} if isinstance(value, dict) else None


def _runtime_file(root: Path) -> Path:
    return root / ".proseview" / "server.json"


def _write_runtime_file(root: Path, port: int, session_token: str = "") -> None:
    path = _runtime_file(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "url": f"http://localhost:{port}",
        "port": port,
        "repo_root": str(root.resolve()),
        "started_at": datetime.now().isoformat(timespec="seconds"),
        # How `proseview propose` and friends authenticate. A browser cannot
        # read this file, which is what keeps a hostile page out.
        "session_token": session_token,
    }
    # Written whole and private, then moved into place: the CLI reading it
    # mid-write found an empty file, and the token was briefly readable.
    temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            handle.write(json.dumps(payload, indent=2) + "\n")
        os.replace(temporary, path)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise


def _remove_runtime_file(root: Path, port: int) -> None:
    path = _runtime_file(root)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return
    if data.get("url") != f"http://localhost:{port}":
        return
    try:
        path.unlink()
    except OSError:
        pass


def _validated_manuscript_path(root: Path, value: object) -> str:
    """``manuscript_path`` as the dashboard may set it: ``.`` for the whole
    folder, or an existing visible folder inside it."""
    text = str(value or "").strip().strip("/")
    if text in {"", "."}:
        return "./"
    target = resolve_visible_repository_path(root.resolve(), text)
    if not target.is_dir():
        raise ValueError(f"{text} is not a folder in this book")
    return target.relative_to(root.resolve()).as_posix() + "/"


def _normalize_ai_scene_file(repo_root: str, value: str) -> str:
    rel = str(value or "").strip().replace("\\", "/")
    if not rel:
        raise ValueError("missing file")
    if rel.startswith("/") or ".." in Path(rel).parts:
        raise PermissionError("file must be a safe repo-relative manuscript path")
    root = Path(repo_root).resolve()
    cfg = Config.load(root)
    manuscript_root = resolve_manuscript_dir(root, cfg.manuscript_subdir).resolve()
    manuscript = cfg.manuscript_subdir.rstrip("/")
    if rel.startswith(manuscript + "/"):
        scene_rel = rel[len(manuscript) + 1:]
    else:
        scene_rel = rel
    target = (manuscript_root / scene_rel).resolve()
    if not target.is_relative_to(manuscript_root):
        raise PermissionError("file outside manuscript directory")
    if not target.is_file():
        raise FileNotFoundError(f"scene not found: {scene_rel}")
    return scene_rel


def _proposal_payload(prop: dict[str, Any], action: str) -> dict[str, Any]:
    return {"type": "ai:proposal", "action": action, "proposal": prop}


def _coerce_options(value: Any) -> list[dict[str, str]]:
    if not isinstance(value, list) or not value:
        raise ValueError("options must be a non-empty list")
    options: list[dict[str, str]] = []
    for i, item in enumerate(value, start=1):
        if isinstance(item, str):
            text = item.strip()
            label = f"Option {i}"
        elif isinstance(item, dict):
            text = str(item.get("text", "")).strip()
            label = str(item.get("label") or f"Option {i}").strip()
        else:
            raise ValueError("each option must be a string or object")
        if not text:
            raise ValueError("proposal options cannot be empty")
        option = {"label": label, "text": text}
        if isinstance(item, dict) and str(item.get("rationale") or "").strip():
            option["rationale"] = str(item["rationale"]).strip()
        options.append(option)
    return options


def _new_ai_proposal(repo_root: str, body: dict[str, Any]) -> dict[str, Any]:
    scene_rel = _normalize_ai_scene_file(repo_root, body.get("file", ""))
    prop_id = uuid.uuid4().hex[:10]
    now = datetime.now().isoformat(timespec="seconds")
    prop = {
        "id": prop_id,
        "client_id": body.get("client_id") or None,
        "file": scene_rel,
        "quote": str(body.get("quote") or ""),
        "range": body.get("range") or None,
        "message": str(body.get("message") or "").strip(),
        "options": _coerce_options(body.get("options")),
        "status": "created",
        "created_by": str(body.get("created_by") or "codex"),
        "created_at": now,
        "updated_at": now,
    }
    for field in (
        "origin", "client_request_id", "action_id", "selection_fingerprint", "source_mtime_ns",
        "task_id", "conversation_id", "refactor_task_id", "finding_id",
    ):
        if body.get(field) is not None:
            prop[field] = body[field]
    if not prop["quote"] and not prop["range"]:
        raise ValueError("proposal requires quote or range")
    if prop.get("origin") == "managed_selection_action" and isinstance(prop.get("range"), dict):
        start = int(prop["range"].get("start"))
        end = int(prop["range"].get("end"))
        if start < 0 or end <= start or not prop["quote"]:
            raise ValueError("managed proposal has an invalid selection target")
        prop["range"] = {"start": start, "end": end}
        prop["resolved_quote"] = str(body.get("resolved_quote") or prop["quote"])
    else:
        prop.update(_resolve_ai_target(repo_root, scene_rel, prop["quote"], prop["range"]))
    with _ai_lock:
        if not prop["client_id"]:
            matching = [c for c in _ai_clients.values() if c.get("active_scene") == scene_rel]
            if len(matching) == 1:
                prop["client_id"] = matching[0]["client_id"]
            elif len(matching) > 1:
                prop["needs_target"] = True
                prop["status"] = "needs_target"
            elif _ai_clients:
                latest = max(_ai_clients.values(), key=lambda c: c.get("last_seen", ""))
                prop["client_id"] = latest["client_id"]
        _ai_proposals[prop_id] = prop
    return prop


def _proposal_editor_text(markdown: str) -> str:
    text = _HTML_COMMENT_RE.sub("", markdown)
    text = re.sub(r"`([^`]+)`", r"\1", text)
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)
    text = re.sub(r"(?<!\w)(\*\*|__)(.+?)\1(?!\w)", r"\2", text)
    text = re.sub(r"(?<!\w)(\*|_)(.+?)\1(?!\w)", r"\2", text)
    return text


def _comment_spans(text: str) -> list[tuple[int, int]]:
    return [(m.start(), m.end()) for m in _HTML_COMMENT_RE.finditer(text)]


def _spans_overlap(a_start: int, a_end: int, b_start: int, b_end: int) -> bool:
    return a_start < b_end and b_start < a_end


def _reject_annotation_overlap(start: int, end: int, comment_spans: list[tuple[int, int]]) -> None:
    for c_start, c_end in comment_spans:
        if _spans_overlap(start, end, c_start, c_end):
            raise ValueError("target crosses NOTE/TODO annotations; target visible prose only")


def _editor_text_with_raw_map(markdown: str) -> tuple[str, list[int]]:
    text: list[str] = []
    raw_map: list[int] = []
    comment_ranges = _comment_spans(markdown)
    comment_idx = 0
    i = 0
    while i < len(markdown):
        if comment_idx < len(comment_ranges) and i == comment_ranges[comment_idx][0]:
            i = comment_ranges[comment_idx][1]
            comment_idx += 1
            continue
        text.append(markdown[i])
        raw_map.append(i)
        i += 1
    return _proposal_editor_text("".join(text)), raw_map


def _normalized_text_map(text: str) -> tuple[str, list[int]]:
    normalized: list[str] = []
    offsets: list[int] = []
    in_space = False
    for i, ch in enumerate(text):
        if ch.isspace():
            if not in_space:
                normalized.append(" ")
                offsets.append(i)
                in_space = True
            continue
        normalized.append(ch)
        offsets.append(i)
        in_space = False
    start = 0
    end = len(normalized)
    while start < end and normalized[start].isspace():
        start += 1
    while end > start and normalized[end - 1].isspace():
        end -= 1
    return "".join(normalized[start:end]), offsets[start:end]


def _extract_scene_text_with_offset(text: str) -> tuple[str, int]:
    lines = text.splitlines(keepends=True)
    start = 0
    offset = 0
    while start < len(lines) and not lines[start].strip():
        offset += len(lines[start])
        start += 1
    if start < len(lines) and lines[start].lstrip().startswith("# "):
        offset += len(lines[start])
        start += 1
    while start < len(lines) and not lines[start].strip():
        offset += len(lines[start])
        start += 1
    return "".join(lines[start:]), offset


def _resolve_quote_in_editor_text(editor_text: str, quote: str) -> tuple[int, int, str]:
    normalized_editor, offset_map = _normalized_text_map(editor_text)
    normalized_quote, _ = _normalized_text_map(_proposal_editor_text(quote))
    if not normalized_quote:
        raise ValueError("proposal requires quote or range")
    start = normalized_editor.find(normalized_quote)
    if start < 0:
        raise ValueError("quote not found in scene after editor normalization")
    if normalized_editor.find(normalized_quote, start + len(normalized_quote)) >= 0:
        raise ValueError("quote is ambiguous; use a longer quote")
    end = start + len(normalized_quote)
    if not offset_map or end - 1 >= len(offset_map):
        raise ValueError("quote could not be mapped to editor text")
    from_pos = offset_map[start]
    to_pos = offset_map[end - 1] + 1
    return from_pos, to_pos, editor_text[from_pos:to_pos]


def _line_col_to_offset(text: str, line: int, col: int) -> int:
    if line < 1 or col < 1:
        raise ValueError("line and column numbers are 1-based")
    lines = text.splitlines(keepends=True)
    if line > len(lines):
        raise ValueError(f"line {line} is outside file")
    line_text = lines[line - 1]
    line_no_newline = line_text.rstrip("\r\n")
    if col > len(line_no_newline) + 1:
        raise ValueError(f"column {col} is outside line {line}")
    return sum(len(x) for x in lines[:line - 1]) + col - 1


_BLANK_LINE_SEPARATOR_RE = re.compile(r"\n\s*\n+")


def _scene_to_editor_offset(scene_text: str, target: int) -> int:
    """Convert a position in ``scene_text`` to the offset the browser will
    compute in its flat-text view of the doc.

    The browser's ``aiDocTextMap`` inserts a single ``\\n`` between block-level
    nodes, while ``scene_text`` separates paragraphs with blank lines
    (``\\n\\s*\\n+``). Without this conversion the server's range offsets drift
    by one char per preceding paragraph break, which silently mis-aligns the
    fallback path when the browser cannot match ``resolved_quote`` (e.g. after
    a proposal has been applied).
    """
    if target <= 0:
        return 0
    if target > len(scene_text):
        target = len(scene_text)
    pos = 0
    editor_pos = 0
    first_block = True
    while pos < target:
        m = _BLANK_LINE_SEPARATOR_RE.search(scene_text, pos)
        if m:
            sep_start = m.start()
            sep_end = m.end()
        else:
            sep_start = len(scene_text)
            sep_end = len(scene_text)
        block_end = min(sep_start, target)
        block = scene_text[pos:block_end]
        if block.strip():
            if not first_block:
                editor_pos += 1
            editor_pos += len(_proposal_editor_text(block))
            first_block = False
        if block_end == target:
            return editor_pos
        if target < sep_end:
            return editor_pos
        pos = sep_end
        if pos == target and not first_block:
            editor_pos += 1
            return editor_pos
    return editor_pos


def _browser_editor_text(scene_text: str) -> str:
    """Approximate the flat text emitted by ``aiDocTextMap`` in the browser."""
    blocks = []
    for block in _BLANK_LINE_SEPARATOR_RE.split(scene_text):
        visible = _proposal_editor_text(block).strip()
        if visible:
            blocks.append(visible)
    return "\n".join(blocks)


def _resolve_line_col_target(repo_root: str, scene_rel: str, loc: dict[str, Any]) -> dict[str, Any]:
    root = Path(repo_root).resolve()
    cfg = Config.load(root)
    scene_path = (resolve_manuscript_dir(root, cfg.manuscript_subdir) / scene_rel).resolve()
    raw = read_repo_text(scene_path)
    start = _line_col_to_offset(raw, int(loc["start_line"]), int(loc["start_col"]))
    end = _line_col_to_offset(raw, int(loc["end_line"]), int(loc["end_col"]))
    if end <= start:
        raise ValueError("end line/column must be after start line/column")
    _fm, body = split_frontmatter(raw)
    scene_text, scene_offset = _extract_scene_text_with_offset(body)
    body_start = raw.find(body)
    if body_start < 0:
        raise ValueError("could not locate scene body")
    rel_start = start - body_start - scene_offset
    rel_end = end - body_start - scene_offset
    if rel_start < 0 or rel_end > len(scene_text):
        raise ValueError("line/column range must target visible scene prose")
    _reject_annotation_overlap(rel_start, rel_end, _comment_spans(scene_text))
    target_markdown = scene_text[rel_start:rel_end]
    resolved_quote = _proposal_editor_text(target_markdown).strip()
    if not resolved_quote:
        raise ValueError("line/column range has no visible prose")
    start_editor = _scene_to_editor_offset(scene_text, rel_start)
    return {
        "range": {"start": start_editor, "end": start_editor + len(resolved_quote)},
        "resolved_quote": resolved_quote,
        "source_range": {
            "start_line": int(loc["start_line"]),
            "start_col": int(loc["start_col"]),
            "end_line": int(loc["end_line"]),
            "end_col": int(loc["end_col"]),
        },
    }


def _resolve_ai_target(repo_root: str, scene_rel: str, quote: str, range_value: Any) -> dict[str, Any]:
    if isinstance(range_value, dict) and {"start_line", "start_col", "end_line", "end_col"}.issubset(range_value):
        return _resolve_line_col_target(repo_root, scene_rel, range_value)
    if isinstance(range_value, dict):
        start = int(range_value.get("start"))
        end = int(range_value.get("end"))
        if start < 0 or end <= start:
            raise ValueError("range must have start >= 0 and end > start")
        root = Path(repo_root).resolve()
        cfg = Config.load(root)
        scene_path = (resolve_manuscript_dir(root, cfg.manuscript_subdir) / scene_rel).resolve()
        raw = read_repo_text(scene_path)
        _fm, body = split_frontmatter(raw)
        editor_text = _browser_editor_text(extract_scene_text(body))
        if end > len(editor_text):
            raise ValueError("range is outside the current scene")
        resolved_quote = editor_text[start:end]
        normalized_target, _ = _normalized_text_map(resolved_quote)
        normalized_quote, _ = _normalized_text_map(_proposal_editor_text(quote))
        if not normalized_target or normalized_target != normalized_quote:
            raise ValueError("range does not match the selected quote in the current scene")
        return {"range": {"start": start, "end": end}, "resolved_quote": resolved_quote}

    root = Path(repo_root).resolve()
    cfg = Config.load(root)
    scene_path = (resolve_manuscript_dir(root, cfg.manuscript_subdir) / scene_rel).resolve()
    raw = read_repo_text(scene_path)
    _fm, body = split_frontmatter(raw)
    if _HTML_COMMENT_RE.search(quote):
        raise ValueError("quote includes NOTE/TODO annotations; target visible prose only")
    scene_text = extract_scene_text(body)
    editor_text = _browser_editor_text(scene_text)
    start, end, resolved_quote = _resolve_quote_in_editor_text(editor_text, quote)
    return {
        "range": {"start": start, "end": end},
        "resolved_quote": resolved_quote,
    }


# ── Scene editor ─────────────────────────────────────────────────────────────


_ERRNO_WORDS = {
    "Permission denied": "Proseview isn't allowed to change {path}. Check the file's permissions.",
    "Operation not permitted": "Proseview isn't allowed to change {path}. Check the file's permissions.",
    "No such file or directory": "{path} isn't there any more. It may have been moved or deleted.",
    "File exists": "{path} already exists. Choose another name.",
    "Is a directory": "{path} is a folder, not a file.",
    "Not a directory": "{path} is not a folder.",
    "Directory not empty": "{path} still has files in it.",
    "No space left on device": "The disk is full, so {path} could not be saved.",
    "Read-only file system": "{path} is on a disk that can't be written to.",
    "File name too long": "That name is too long for the disk.",
}


def plain_error(text: str, root: Path | None = None) -> str:
    """An OS error ("[Errno 13] Permission denied: '/abs/path'") in words a
    writer can act on, with the path shown relative to the book. Other
    messages, which the handlers already write for people, pass through."""
    match = re.match(r"^\[Errno \d+\] ([^:]+)(?:: '([^']*)')?", text)
    if not match:
        return text
    reason, raw_path = match.group(1).strip(), match.group(2) or ""
    shown = raw_path
    if raw_path and root is not None:
        try:
            shown = Path(raw_path).resolve().relative_to(Path(root).resolve()).as_posix()
        except (ValueError, OSError):
            shown = Path(raw_path).name
    template = _ERRNO_WORDS.get(reason)
    if template is None:
        return f"{reason}{': ' + shown if shown else ''}."
    if not shown:
        return template.format(path="the file").replace("the file", "The file", 1) if template.startswith("{path}") else template.format(path="the file")
    return template.format(path=shown)

class _FileConflictError(Exception):
    pass


_DIFF_NOTE_STYLE = (
    "text-align:center; color:var(--text-muted); font-size:12px; "
    "font-style:italic; background:var(--surface-muted);"
)


def _diff_note_row(text: str, mode: str) -> str:
    """A full-width row that carries a hunk header or an explanatory note."""
    escaped = html_escape(text)
    if mode == "inline":
        return (
            f'<tr><td class="diff_header">...</td><td class="diff_header">...</td>'
            f'<td style="{_DIFF_NOTE_STYLE}">{escaped}</td></tr>'
        )
    return (
        f'<tr><td class="diff_header">...</td><td style="{_DIFF_NOTE_STYLE}">{escaped}</td>'
        f'<td class="diff_header">...</td><td style="{_DIFF_NOTE_STYLE}"></td></tr>'
    )


_BLANK_LINE_TOKEN = "\x00BLANK"


def _word_level_html(old_text: str, new_text: str) -> tuple[str, str]:
    """Mark the words that actually differ between two paired lines."""
    import difflib

    old_words = re.findall(r"\S+|\s+", old_text)
    new_words = re.findall(r"\S+|\s+", new_text)
    matcher = difflib.SequenceMatcher(None, old_words, new_words)
    old_html: list[str] = []
    new_html: list[str] = []
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        old_chunk = html_escape("".join(old_words[i1:i2]))
        new_chunk = html_escape("".join(new_words[j1:j2]))
        if tag == "equal":
            old_html.append(old_chunk)
            new_html.append(new_chunk)
            continue
        if old_chunk:
            old_html.append(f'<del class="diff-delete">{old_chunk}</del>')
        if new_chunk:
            new_html.append(f'<ins class="diff-insert">{new_chunk}</ins>')
    return "".join(old_html), "".join(new_html)


def _tokenize_lines_for_block_diff(lines: list[str]) -> tuple[list[str], list[tuple[int, int, int]]]:
    """Tokenize *lines* into words plus blank-line sentinels, keeping (line_idx, start, end)."""
    keys: list[str] = []
    spans: list[tuple[int, int, int]] = []
    for line_idx, line in enumerate(lines):
        if not line.strip():
            keys.append(_BLANK_LINE_TOKEN)
            spans.append((line_idx, -1, -1))
            continue
        for match in re.finditer(r"\S+", line):
            keys.append(match.group(0))
            spans.append((line_idx, match.start(), match.end()))
    return keys, spans


def _coalesce_line_spans(line: str, spans: list[tuple[int, int]]) -> list[tuple[int, int]]:
    """Merge changed word spans separated only by horizontal whitespace on the same line."""
    if not spans:
        return []
    merged = [spans[0]]
    for start, end in spans[1:]:
        prev_start, prev_end = merged[-1]
        if start <= prev_end or line[prev_end:start].isspace():
            merged[-1] = (prev_start, max(prev_end, end))
        else:
            merged.append((start, end))
    return merged


def _render_line_changed_html(line: str, spans: list[tuple[int, int]], tag: str, css_class: str) -> str:
    """Wrap changed spans of *line* in `<del>`/`<ins>`, escaping untouched text."""
    merged = _coalesce_line_spans(line, spans)
    if not merged:
        return html_escape(line)
    parts: list[str] = []
    cursor = 0
    for start, end in merged:
        if start > cursor:
            parts.append(html_escape(line[cursor:start]))
        parts.append(f'<{tag} class="{css_class}">{html_escape(line[start:end])}</{tag}>')
        cursor = end
    if cursor < len(line):
        parts.append(html_escape(line[cursor:]))
    return "".join(parts)


def _block_diff_lines_html(
    removed: list[str],
    added: list[str],
) -> tuple[list[tuple[str, bool]], list[tuple[str, bool]], str | None, bool]:
    """Render reflow-aware word highlights across *removed* and *added* lines.

    Returns ``(removed_rendered, added_rendered, whitespace_kind, has_reflow)`` where each
    rendered entry is ``(html, has_word_change)``.
    """
    import difflib

    ws_kind = classify_whitespace_change(removed, added)
    if ws_kind is not None:
        return (
            [(html_escape(line), False) for line in removed],
            [(html_escape(line), False) for line in added],
            ws_kind,
            False,
        )

    old_keys, old_spans = _tokenize_lines_for_block_diff(removed)
    new_keys, new_spans = _tokenize_lines_for_block_diff(added)
    old_line_spans: list[list[tuple[int, int]]] = [[] for _ in removed]
    new_line_spans: list[list[tuple[int, int]]] = [[] for _ in added]
    old_blank_changed = [False] * len(removed)
    new_blank_changed = [False] * len(added)

    matcher = difflib.SequenceMatcher(None, old_keys, new_keys, autojunk=False)
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            continue
        if tag in ("delete", "replace"):
            for idx in range(i1, i2):
                li, start, end = old_spans[idx]
                if start < 0:
                    old_blank_changed[li] = True
                else:
                    old_line_spans[li].append((start, end))
        if tag in ("insert", "replace"):
            for idx in range(j1, j2):
                li, start, end = new_spans[idx]
                if start < 0:
                    new_blank_changed[li] = True
                else:
                    new_line_spans[li].append((start, end))

    removed_out = [
        (
            _render_line_changed_html(removed[i], old_line_spans[i], "del", "diff-delete"),
            bool(old_line_spans[i]) or old_blank_changed[i],
        )
        for i in range(len(removed))
    ]
    added_out = [
        (
            _render_line_changed_html(added[i], new_line_spans[i], "ins", "diff-insert"),
            bool(new_line_spans[i]) or new_blank_changed[i],
        )
        for i in range(len(added))
    ]
    has_reflow = bool(
        removed
        and added
        and (any(not changed for _h, changed in removed_out) or any(not changed for _h, changed in added_out))
    )
    return removed_out, added_out, None, has_reflow


def _diff_cell(kind: str, content: str) -> str:
    css = f' class="{kind}"' if kind else ""
    return f'<td{css} style="white-space:pre-wrap">{content}</td>'


def _hunk_label(hunk: Hunk) -> str:
    """Where in the file this hunk sits, said the way a writer reads a file.

    ``@@ -17,3 +17,3 @@`` is the right thing for a patch tool to print and the
    wrong thing to show someone deciding whether to keep a sentence.
    """
    span = len(hunk.new_lines)
    if span <= 1:
        return f"Line {hunk.new_start}"
    return f"Lines {hunk.new_start}\u2013{hunk.new_start + span - 1}"


def _hunk_rows_with_meta(hunk: Hunk, mode: str, header: bool = True) -> tuple[list[str], str | None, bool]:
    """Render one hunk's lines with reflow-aware word highlights and metadata."""
    rows = [_diff_note_row(_hunk_label(hunk), mode)] if header else []
    old_ln = hunk.old_start
    new_ln = hunk.new_start
    index = 0
    lines = hunk.lines
    group_ws_kinds: list[str | None] = []
    any_reflow = False
    while index < len(lines):
        op, text = lines[index]
        if op == " ":
            escaped = html_escape(text)
            if mode == "inline":
                rows.append(
                    f'<tr><td class="diff_header">{old_ln}</td>'
                    f'<td class="diff_header">{new_ln}</td>{_diff_cell("", escaped)}</tr>'
                )
            else:
                rows.append(
                    f'<tr><td class="diff_header">{old_ln}</td>{_diff_cell("", escaped)}'
                    f'<td class="diff_header">{new_ln}</td>{_diff_cell("", escaped)}</tr>'
                )
            old_ln += 1
            new_ln += 1
            index += 1
            continue

        removed: list[str] = []
        while index < len(lines) and lines[index][0] == "-":
            removed.append(lines[index][1])
            index += 1
        added: list[str] = []
        while index < len(lines) and lines[index][0] == "+":
            added.append(lines[index][1])
            index += 1

        removed_rendered, added_rendered, ws_kind, has_reflow = _block_diff_lines_html(removed, added)
        group_ws_kinds.append(ws_kind)
        if has_reflow:
            any_reflow = True

        for offset in range(max(len(removed), len(added))):
            old_entry = removed_rendered[offset] if offset < len(removed_rendered) else None
            new_entry = added_rendered[offset] if offset < len(added_rendered) else None
            old_html, old_changed = old_entry if old_entry is not None else ("", False)
            new_html, new_changed = new_entry if new_entry is not None else ("", False)
            old_cell_cls = "diff_sub" if old_entry is not None else ""
            new_cell_cls = "diff_add" if new_entry is not None else ""
            old_cell_no = old_ln if old_entry is not None else ""
            new_cell_no = new_ln if new_entry is not None else ""
            if mode == "inline":
                if old_entry is not None:
                    rows.append(
                        f'<tr><td class="diff_header">{old_cell_no}</td>'
                        f'<td class="diff_header"></td>{_diff_cell(old_cell_cls, old_html)}</tr>'
                    )
                if new_entry is not None:
                    rows.append(
                        f'<tr><td class="diff_header"></td>'
                        f'<td class="diff_header">{new_cell_no}</td>{_diff_cell(new_cell_cls, new_html)}</tr>'
                    )
            else:
                left = _diff_cell(old_cell_cls, old_html) if old_entry is not None else _diff_cell("", "")
                right = _diff_cell(new_cell_cls, new_html) if new_entry is not None else _diff_cell("", "")
                rows.append(
                    f'<tr><td class="diff_header">{old_cell_no}</td>{left}'
                    f'<td class="diff_header">{new_cell_no}</td>{right}</tr>'
                )
            if old_entry is not None:
                old_ln += 1
            if new_entry is not None:
                new_ln += 1

    hunk_ws: str | None = None
    if group_ws_kinds and all(k is not None for k in group_ws_kinds):
        hunk_ws = "wrap" if "wrap" in group_ws_kinds else "spaces"
    return rows, hunk_ws, any_reflow


def _hunk_rows(hunk: Hunk, mode: str, header: bool = True) -> list[str]:
    """Render one hunk's lines with reflow-aware word highlights."""
    rows, _ws_kind, _has_reflow = _hunk_rows_with_meta(hunk, mode, header=header)
    return rows


def _diff_table(rows: list[str], mode: str) -> str:
    return "\n".join([f'<table class="diff diff-{mode}">', *rows, "</table>"])


def _format_patch_hunks(patch: str, mode: str = "inline", headers: bool = True) -> list[dict[str, Any]]:
    """One rendered table per hunk, so the browser can offer per-hunk actions.

    With *headers* off the tables omit their own "Lines 17-19" row, for callers
    that label each hunk themselves and would otherwise say it twice.
    """
    return [
        {
            "index": hunk.index,
            "header": _hunk_label(hunk),
            "line": hunk.new_start,
            "html": _diff_table(_hunk_rows(hunk, mode, header=headers), mode),
        }
        for hunk in parse_hunks(patch)
    ]


def _blocks_as_hunks(before: str, after: str, context: int = 1) -> list[Hunk]:
    """Dress each changed block as a hunk, so one renderer serves both.

    The review compares two whole files rather than replaying a patch, but a
    changed region still reads best the way a diff reads: a settled line either
    side of the part that moved. Building that shape here means the picker and
    the patch views look identical without a second renderer. One line of
    context, not the usual three -- a line of prose is a whole paragraph, and
    three of them bury the sentence the writer is deciding about.
    """
    old_lines, new_lines = split_lines(before), split_lines(after)
    hunks: list[Hunk] = []
    for block in changed_blocks(before, after):
        stop = block.before_start + len(block.before)
        lead = max(0, block.before_start - context)
        trail = min(len(old_lines), stop + context)
        rows: list[tuple[str, str]] = []
        rows += [(" ", text.rstrip("\n")) for text in old_lines[lead:block.before_start]]
        rows += [("-", text.rstrip("\n")) for text in block.before]
        rows += [("+", text.rstrip("\n")) for text in block.after]
        rows += [(" ", text.rstrip("\n")) for text in old_lines[stop:trail]]
        hunks.append(Hunk(
            index=block.index,
            header="",
            old_start=lead + 1,
            new_start=max(1, block.after_start - (block.before_start - lead) + 1),
            lines=tuple(rows),
        ))
    return hunks


def _block_label(block) -> str:
    """Where the change itself sits -- not counting the settled lines shown around it."""
    if not block.after:
        span, start = len(block.before), block.before_start + 1
        return f"Line {start} removed" if span <= 1 else f"Lines {start}\u2013{start + span - 1} removed"
    span, start = len(block.after), block.after_start + 1
    if span <= 1:
        return f"Line {start}" if block.before else f"Line {start} added"
    end = start + span - 1
    return f"Lines {start}\u2013{end}" if block.before else f"Lines {start}\u2013{end} added"


def format_review_blocks(before: str, after: str, mode: str = "inline") -> list[dict[str, Any]]:
    """One rendered table per changed block, for the review picker."""
    hunks = {hunk.index: hunk for hunk in _blocks_as_hunks(before, after)}
    out: list[dict[str, Any]] = []
    for block in changed_blocks(before, after):
        rows, hunk_ws, has_reflow = _hunk_rows_with_meta(hunks[block.index], mode, header=False)
        ws_kind = block.whitespace_kind or hunk_ws
        whitespace_only = ws_kind in ("wrap", "spaces")
        note = ""
        wrap_detail = ""
        line_summary = ""
        if ws_kind == "spaces":
            note = "Spaces only \u00b7 same text"
            line_count = len(block.after)
            wrap_detail = (
                f"Only spacing changed across {line_count} {'line' if line_count == 1 else 'lines'}"
                " \u2014 words and line breaks are unchanged."
            )
            line_summary = f"{line_count} {'line' if line_count == 1 else 'lines'}"
        elif ws_kind == "wrap":
            note = "Wrapping / spaces only \u00b7 same words"
            b_cnt, a_cnt = len(block.before), len(block.after)
            wrap_detail = "Only line breaks shifted \u2014 words and paragraph breaks are unchanged."
            line_summary = f"{b_cnt} \u2192 {a_cnt} lines reflowed" if b_cnt != a_cnt else f"{a_cnt} lines reflowed"
        elif has_reflow:
            note = "Only darker words changed \u00b7 rest wrapped"
        out.append({
            "id": block.index,
            "header": _block_label(block),
            "kind": block.kind,
            "whitespace_only": whitespace_only,
            "whitespace_kind": ws_kind,
            "note": note,
            "wrap_detail": wrap_detail,
            "line_summary": line_summary,
            "html": _diff_table(rows, mode),
        })
    return out


def resolve_history_target(root: Path, cfg: Config, rel: str) -> Path:
    """The file whose saved versions *rel* names.

    Scene history has always spoken in manuscript-relative paths, and the
    editor still sends those. Agents write outside ``manuscript/`` too -- the
    story bible, notes -- and those versions are kept in the same place, so a
    repository-relative path is accepted as well. The manuscript reading wins
    whenever it names something real, which keeps every existing caller
    unchanged; a scene that has since been deleted still has versions worth
    reading, so having saved versions counts as real.
    """
    raw = str(rel or "").strip().replace("\\", "/")
    if not raw:
        raise ValueError("missing path")
    parts = Path(raw).parts
    if Path(raw).is_absolute() or ".." in parts or any(part.startswith(".") for part in parts):
        raise ValueError("path outside the repository")

    manuscript_root = resolve_manuscript_dir(root, cfg.manuscript_subdir).resolve()
    scene = (manuscript_root / raw).resolve()
    if scene.is_relative_to(manuscript_root) and (
        scene.is_file() or backup_dir_for(root, scene.relative_to(root).as_posix()).is_dir()
    ):
        return scene
    # Not a scene: read it as repository-relative, with the containment,
    # dotfile and symlink checks every other repository-facing path gets.
    try:
        return resolve_visible_repository_path(root, raw)
    except ValueError:
        raise ValueError("path outside the repository") from None


def _history_version(root: Path, cfg: Config, rel: str, timestamp: str) -> tuple[Path, str | None]:
    """The file *rel* names and the text of its saved version, if there is one."""
    target = resolve_history_target(root, cfg, rel)
    if not re.fullmatch(r"[0-9_]+", timestamp):
        return target, None
    saved = backup_dir_for(root, target.relative_to(root).as_posix()) / f"{timestamp}.json"
    return target, json.loads(saved.read_text(encoding="utf-8"))["content"] if saved.is_file() else None


#: Exact file contents before and after a diff restore, even without History.
_REVIEW_UNDO: dict[str, tuple[Path, bytes, bytes]] = {}
_REVIEW_WRITE_LOCK = threading.Lock()


def _format_patch_html(patch: str, mode: str = "inline") -> str:
    """Render a whole unified diff as one table."""
    hunks = parse_hunks(patch)
    if not hunks:
        return _diff_table([_diff_note_row("No changes to show.", mode)], mode)
    rows: list[str] = []
    for hunk in hunks:
        rows.extend(_hunk_rows(hunk, mode))
    return _diff_table(rows, mode)


def _compute_diff_summary(old_text: str, new_text: str) -> str:
    from .wrapping import wrapping_equivalent
    if old_text != new_text and wrapping_equivalent(old_text, new_text):
        return "Line wrapping · 0 words changed"
    import difflib
    old_lines = old_text.splitlines()
    new_lines = new_text.splitlines()
    additions = 0
    deletions = 0
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, old_lines, new_lines).get_opcodes():
        if tag == "replace":
            deletions += (i2 - i1)
            additions += (j2 - j1)
        elif tag == "delete":
            deletions += (i2 - i1)
        elif tag == "insert":
            additions += (j2 - j1)
    
    parts = []
    if additions: parts.append(f"+{additions} lines")
    if deletions: parts.append(f"-{deletions} lines")
    if not parts: return "No changes"
    return ", ".join(parts)

def _create_file_backup(resolved, old_raw: str, new_raw: str, source: str, repo_root: str) -> None:
    import hashlib, json
    from datetime import datetime
    
    old_no_notes = _HTML_COMMENT_RE.sub("", old_raw)
    new_no_notes = _HTML_COMMENT_RE.sub("", new_raw)
    
    if source == "Manual Save" and old_no_notes == new_no_notes and old_raw != new_raw:
        source = "Manual Save (Notes Only)"
        
    if old_raw == new_raw and source != "Pre-Restore State":
        return

    root = Path(repo_root).resolve()
    from .config import Config
    cfg = Config.load(root)
    max_backups = getattr(cfg, "max_backups", 50)
    if max_backups <= 0:
        return
        
    rel_path = resolved.relative_to(root).as_posix()
    path_hash = hashlib.md5(rel_path.encode("utf-8")).hexdigest()
    backups_dir = root / ".proseview" / "backups" / path_hash
    backups_dir.mkdir(parents=True, exist_ok=True)
    
    ts = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    backup_file = backups_dir / f"{ts}.json"
    
    wc = len(re.findall(r"\w+", old_no_notes))
    diff_summary = _compute_diff_summary(old_raw, new_raw)
    
    metadata = {
        "timestamp": datetime.now().isoformat(timespec="seconds"),
        "source": source,
        "word_count": wc,
        "diff_summary": diff_summary,
        "content": old_raw
    }
    
    backup_file.write_text(json.dumps(metadata, indent=2), encoding="utf-8")
    
    existing_backups = sorted(backups_dir.glob("*.json"))
    if len(existing_backups) > max_backups:
        for to_delete in existing_backups[:-max_backups]:
            try:
                to_delete.unlink()
            except OSError:
                pass


def _suggestion_save_source(raw: Any) -> str:
    """How History names a save that applied or undid a highlight suggestion.

    Built here from checked parts, never taken from the browser as text.
    """
    if not isinstance(raw, dict):
        return "Manual Save"
    check = str(raw.get("check") or "")
    agent = str(raw.get("agent") or "")
    if not re.fullmatch(r"[A-Za-z][A-Za-z ]{0,39}", check):
        return "Manual Save"
    if raw.get("undone"):
        return f"Suggestion undone: {check}"
    labels = {"codex": "Codex", "claude": "Claude", "agy": "Agy"}
    if agent not in labels:
        return "Manual Save"
    return f"Suggestion: {check} ({labels[agent]})"


def resolve_scene_write_target(
    abs_path: str,
    repo_root: str,
    manuscript_subdir: str = "manuscript",
) -> Path:
    """The scene file *abs_path* names, refused if it sits outside the manuscript."""
    resolved = Path(abs_path).resolve()
    # Resolved, not joined: when the repo has no manuscript/ directory the whole
    # repo is the manuscript, and joining blindly would reject every save in a
    # flat vault as "outside the manuscript".
    manuscript_root = resolve_manuscript_dir(Path(repo_root), manuscript_subdir).resolve()
    if not resolved.is_relative_to(manuscript_root):
        raise PermissionError(f"Path outside manuscript directory: {abs_path}")
    return resolved


def compose_scene_raw(raw: str, content: str) -> str:
    """Splice the editor's prose *content* into *raw*, keeping its header.

    The prose boundary is recomputed from the live file rather than trusted from
    the page, so frontmatter and any pre-prose header survive a save.
    """
    header = scene_header(raw)
    if header == raw:
        # No prose yet: start it on its own line, a blank one below a heading.
        header = header.rstrip("\n")
        if header:
            header += "\n\n" if header.splitlines()[-1].lstrip().startswith("# ") else "\n"

    body_out = content if content.endswith("\n") else content + "\n"
    return header + body_out


def save_scene_content(
    abs_path: str,
    content: str | None,
    open_mtime: float,
    repo_root: str,
    manuscript_subdir: str = "manuscript",
    source: str = "Manual Save",
    overwrite: bool = False,
    frontmatter: str | None = None,
) -> None:
    """Atomically replace the prose body and/or frontmatter of a scene file.

    When *content* is ``None``, the existing prose body and heading are left
    untouched (used when updating frontmatter alone from reading mode).
    *frontmatter*, when given, replaces the frontmatter block too, exactly as
    typed (see :func:`replace_frontmatter`); otherwise it is kept as it is.

    Validates the path is under manuscript/, detects concurrent edits via mtime,
    recomputes the prose boundary from the live file, and writes atomically.

    *overwrite* is the writer's explicit "mine wins" after seeing the conflict
    diff: it skips the mtime guard only. The version being replaced still goes
    through the same backup, so the discarded disk copy stays restorable from
    scene history.
    """
    if content is None and frontmatter is None:
        raise ValueError("Nothing to save: provide content or frontmatter")
    resolved = resolve_scene_write_target(abs_path, repo_root, manuscript_subdir)

    if not overwrite:
        current_mtime = resolved.stat().st_mtime
        if abs(current_mtime - open_mtime) > 0.01:
            raise _FileConflictError("File was modified since editor opened")

    require_utf8_file(resolved)
    raw = read_repo_text(resolved)
    new_raw = compose_scene_raw(raw, content) if content is not None else raw
    cfg = Config.load(Path(repo_root))
    if content is not None and cfg.wrap_on_save:
        from .wrapping import rewrap_markdown
        new_raw = rewrap_markdown(new_raw, cfg.wrap_width, changed_from=raw)["content"]
    if frontmatter is not None:
        new_raw = replace_frontmatter(new_raw, frontmatter)

    _create_file_backup(resolved, raw, new_raw, source, repo_root)

    _atomic_write_text(resolved, new_raw)




#: What the dashboard may edit outside the manuscript: Markdown notes and YAML files.
NOTE_SUFFIXES = frozenset({".md", ".markdown"})
YAML_SUFFIXES = frozenset({".yaml", ".yml"})
EDITABLE_REPO_SUFFIXES = NOTE_SUFFIXES | YAML_SUFFIXES


def _validate_yaml_content(target: Path, repo_root: Path, new_raw: str) -> None:
    """Validate arbitrary YAML syntax, and config schema when saving ``.proseview.yaml``."""
    import yaml

    try:
        loaded = yaml.safe_load(new_raw) if new_raw.strip() else {}
    except yaml.YAMLError as exc:
        raise ValueError(f"Invalid YAML: {exc}") from exc

    config_path = (repo_root.resolve() / ".proseview.yaml").resolve()
    if target.resolve() == config_path:
        if loaded is None:
            loaded = {}
        if not isinstance(loaded, dict):
            raise ValueError(f"Invalid .proseview.yaml: top-level YAML must be a mapping, got {type(loaded).__name__}")
        Config._from_raw(_parse_yaml(new_raw), source=target)


def split_note_header(raw: str) -> tuple[str, str]:
    """``(frontmatter block, body)`` of a note; the block is empty when it has none.

    The block runs from the opening ``---`` line to its closing ``---`` (or
    ``...``) line, exactly as written, so a save leaves it byte for byte.
    """
    lines = raw.splitlines(keepends=True)
    if lines and lines[0].strip() == "---":
        for index in range(1, len(lines)):
            if lines[index].strip() in {"---", "..."}:
                header = "".join(lines[: index + 1])
                return header, "".join(lines[index + 1:]).lstrip("\n")
    return "", raw


def resolve_note_write_target(path: str, repo_root: str) -> Path:
    """The editable Markdown or YAML file *path* (relative to the book), or why it cannot be saved.

    Only an existing Markdown or YAML file inside the book qualifies, reached
    without ``..``, hidden or tooling folders, or symlinks (the same rule as
    every other file route), so nothing outside the book can be written.
    """
    root = Path(repo_root).resolve()
    try:
        target = resolve_visible_repository_path(root, path)
    except ValueError as exc:
        raise PermissionError(str(exc)) from exc
    if target.suffix.lower() not in EDITABLE_REPO_SUFFIXES:
        raise PermissionError("Only Markdown and YAML files can be edited in the dashboard")
    if not target.is_file():
        raise FileNotFoundError(f"No such file: {path}")
    return target


def save_note_content(
    path: str,
    content: str,
    open_mtime: float,
    repo_root: str,
    overwrite: bool = False,
    frontmatter: str | None = None,
) -> tuple[Path, float]:
    """Replace an editable repo file (Markdown or YAML), returning the path and new mtime.

    The same guards as a scene save: a file changed on disk since the editor
    opened is refused (unless *overwrite*), YAML files are syntax/config
    checked before writing, and the replaced version goes to file history first.
    """
    resolved = resolve_note_write_target(path, repo_root)
    if not overwrite and abs(resolved.stat().st_mtime - open_mtime) > 0.01:
        raise _FileConflictError("File was modified since editor opened")
    require_utf8_file(resolved)
    raw = read_repo_text(resolved)
    if resolved.suffix.lower() in YAML_SUFFIXES:
        new_raw = content.rstrip("\n") + "\n" if content.strip() else ""
        _validate_yaml_content(resolved, Path(repo_root), new_raw)
    else:
        header, old_body = split_note_header(raw)
        # Keep the file's own spacing: the blank lines after the frontmatter and
        # the newlines at the end, so saving unchanged text leaves the file as is.
        stripped = old_body.rstrip("\n")
        ending = old_body[len(stripped):] if old_body else "\n"
        body = content.rstrip("\n") + ending if content.strip() else ""
        if header:
            gap = raw[len(header):len(raw) - len(old_body)] if old_body else "\n"
            if not header.endswith("\n"):
                header += "\n"
            new_raw = header + gap + body if body else header
        else:
            new_raw = body or "\n"
        if frontmatter is not None:
            new_raw = replace_frontmatter(new_raw, frontmatter)
    _create_file_backup(resolved, raw, new_raw, "Manual Save", repo_root)
    _atomic_write_text(resolved, new_raw)
    return resolved, resolved.stat().st_mtime


def render_scene_diff_html(
    old_raw: str,
    new_raw: str,
    mode: str = "inline",
    show_full: bool = False,
    _wrap_expanded: bool = False,
) -> str:
    """Render *old_raw* -> *new_raw* as the diff table the review modal shows.

    Shared by scene history (an older backup against the file on disk) and
    save conflicts (the file on disk against the draft in the editor), so a
    writer reads both kinds of change in the same table.
    """
    import difflib

    from .wrapping import wrapping_equivalent
    if not _wrap_expanded and old_raw != new_raw and wrapping_equivalent(old_raw, new_raw):
        details = render_scene_diff_html(old_raw, new_raw, mode, show_full, _wrap_expanded=True)
        return '<details class="source-wrap-history"><summary>Line wrapping · 0 words changed · Show source changes</summary>' + details + '</details>'

    if mode == "side-by-side":
        # Was difflib.HtmlDiff, which renders every space as &nbsp;. The table
        # looked right and copied wrong: lifting a passage out of it produced
        # U+00A0 between every word, which then travelled back into the
        # manuscript on paste. The patch renderer keeps the prose literal.
        old_lines, new_lines = split_lines(old_raw), split_lines(new_raw)
        context = max(len(old_lines), len(new_lines), 1) if show_full else 3
        rows: list[str] = []
        matcher = difflib.SequenceMatcher(None, old_lines, new_lines, autojunk=False)
        for number, group in enumerate(matcher.get_grouped_opcodes(context), 1):
            lines: list[tuple[str, str]] = []
            for tag, i1, i2, j1, j2 in group:
                if tag == "equal":
                    lines += [(" ", line.rstrip("\n")) for line in old_lines[i1:i2]]
                    continue
                lines += [("-", line.rstrip("\n")) for line in old_lines[i1:i2]]
                lines += [("+", line.rstrip("\n")) for line in new_lines[j1:j2]]
            rows += _hunk_rows(Hunk(number, "", group[0][1] + 1, group[0][3] + 1, tuple(lines)), mode)
        return _diff_table(rows or [_diff_note_row("No changes to show.", mode)], mode)

    old_lines = old_raw.splitlines(keepends=True)
    new_lines = new_raw.splitlines(keepends=True)

    diff_html = []
    diff_html.append('<table class="diff diff-inline">')

    sm = difflib.SequenceMatcher(None, old_lines, new_lines, autojunk=False)
    opcodes = sm.get_opcodes()

    if not show_full and len(opcodes) == 1 and opcodes[0][0] == 'equal':
        diff_html.append('<tr><td colspan="3" style="text-align:center; padding: 20px; color: var(--text-muted); font-style: italic;">No Differences Found</td></tr>')
        opcodes = []

    for idx, (tag, i1, i2, j1, j2) in enumerate(opcodes):
        if tag == 'equal':
            if not show_full:
                is_first = (idx == 0)
                is_last = (idx == len(opcodes) - 1)
                show_top = not is_first
                show_bottom = not is_last
                top_ctx = 3 if show_top else 0
                bottom_ctx = 3 if show_bottom else 0

                if (i2 - i1) > (top_ctx + bottom_ctx):
                    for k in range(top_ctx):
                        diff_html.append(f'<tr><td class="diff_header">{i1+k+1}</td><td class="diff_header">{j1+k+1}</td><td style="white-space:pre-wrap">{html_escape(old_lines[i1+k])}</td></tr>')
                    hidden = (i2 - i1) - top_ctx - bottom_ctx
                    diff_html.append(f'<tr><td class="diff_header">...</td><td class="diff_header">...</td><td style="text-align:center; color:var(--text-muted); font-size:12px; font-style:italic; background:var(--surface-muted);">... {hidden} unchanged lines ...</td></tr>')
                    for k in range(i2-i1-bottom_ctx, i2-i1):
                        diff_html.append(f'<tr><td class="diff_header">{i1+k+1}</td><td class="diff_header">{j1+k+1}</td><td style="white-space:pre-wrap">{html_escape(old_lines[i1+k])}</td></tr>')
                else:
                    for k in range(i2 - i1):
                        diff_html.append(f'<tr><td class="diff_header">{i1+k+1}</td><td class="diff_header">{j1+k+1}</td><td style="white-space:pre-wrap">{html_escape(old_lines[i1+k])}</td></tr>')
            else:
                for k in range(i2 - i1):
                    diff_html.append(f'<tr><td class="diff_header">{i1+k+1}</td><td class="diff_header">{j1+k+1}</td><td style="white-space:pre-wrap">{html_escape(old_lines[i1+k])}</td></tr>')
        elif tag == 'delete':
            for k in range(i2 - i1):
                diff_html.append(f'<tr><td class="diff_header">{i1+k+1}</td><td class="diff_header"></td><td class="diff_sub" style="white-space:pre-wrap">{html_escape(old_lines[i1+k])}</td></tr>')
        elif tag == 'insert':
            for k in range(j2 - j1):
                diff_html.append(f'<tr><td class="diff_header"></td><td class="diff_header">{j1+k+1}</td><td class="diff_add" style="white-space:pre-wrap">{html_escape(new_lines[j1+k])}</td></tr>')
        elif tag == 'replace':
            old_text = "".join(old_lines[i1:i2])
            new_text = "".join(new_lines[j1:j2])
            old_words = re.findall(r"\S+|[^\S\n]+|\n", old_text)
            new_words = re.findall(r"\S+|[^\S\n]+|\n", new_text)
            wsm = difflib.SequenceMatcher(None, old_words, new_words)

            old_html_lines = [[]]
            new_html_lines = [[]]

            for wtag, wi1, wi2, wj1, wj2 in wsm.get_opcodes():
                if wtag in ('equal', 'delete', 'replace'):
                    for w in old_words[wi1:wi2]:
                        if w == '\n': old_html_lines.append([])
                        else:
                            if wtag == 'equal': old_html_lines[-1].append(html_escape(w))
                            else: old_html_lines[-1].append(f'<del class="diff-delete">{html_escape(w)}</del>')
                if wtag in ('equal', 'insert', 'replace'):
                    for w in new_words[wj1:wj2]:
                        if w == '\n': new_html_lines.append([])
                        else:
                            if wtag == 'equal': new_html_lines[-1].append(html_escape(w))
                            else: new_html_lines[-1].append(f'<ins class="diff-insert">{html_escape(w)}</ins>')

            for k in range(i2 - i1):
                html_content = "".join(old_html_lines[k]) if k < len(old_html_lines) else ""
                diff_html.append(f'<tr><td class="diff_header">{i1+k+1}</td><td class="diff_header"></td><td class="diff_sub" style="white-space:pre-wrap">{html_content}</td></tr>')
            for k in range(j2 - j1):
                html_content = "".join(new_html_lines[k]) if k < len(new_html_lines) else ""
                diff_html.append(f'<tr><td class="diff_header"></td><td class="diff_header">{j1+k+1}</td><td class="diff_add" style="white-space:pre-wrap">{html_content}</td></tr>')

    diff_html.append('</table>')
    return "".join(diff_html)


def _review_key(old: str, new: str) -> str:
    return _hashlib.sha256(f"{len(old)}\0{old}{new}".encode("utf-8", "surrogatepass")).hexdigest()


def _tag_raw_changes(table: str, old: str, new: str) -> str:
    """Give the first row of each changed block its id and its lines."""
    rows = table.split("<tr>")
    at = 1
    for block in changed_blocks(old, new):
        if block.before:
            lead, css = f'<td class="diff_header">{block.before_start + 1}</td>', 'class="diff_sub"'
            cell = lead
        else:
            lead, css = '<td class="diff_header"></td>', 'class="diff_add"'
            cell = f'<td class="diff_header">{block.after_start + 1}</td>'
        found = next((k for k in range(at, len(rows))
                      if rows[k].startswith(lead) and cell in rows[k] and css in rows[k]), None)
        if found is None:
            continue
        rows[found] = (f'\0 class="raw-change" data-change="{block.index}" data-old-line="{block.before_start + 1}"'
                       f' data-new-line="{block.after_start + 1}">' + rows[found])
        at = found + 1
    return "<tr>".join(rows).replace("<tr>\0", "<tr")


def render_review_diff(
    path: str,
    old_raw: str,
    new_raw: str,
    mode: str = "inline",
    show_full: bool = False,
    raw: bool = False,
    review_blocks: bool = False,
) -> dict[str, Any]:
    """The review window's answer for one file: its HTML and which view it is.

    Markdown reads as prose unless the writer asked for the raw view. Every
    other file is code, so it has only the raw view. ``key`` names this exact
    pair of texts: taking a change from it is refused once either has moved on.
    """
    from .prose_diff import plain_text, render_prose_diff
    from .replace import MARKDOWN_SUFFIXES

    markdown = str(path).lower().endswith(MARKDOWN_SUFFIXES)
    old, new = plain_text(old_raw), plain_text(new_raw)
    prose = markdown and not raw
    if old == new and old_raw != new_raw:
        diff_html = '<p class="pd-note">Only the line endings changed. Every line reads the same.</p>'
    elif prose:
        diff_html = render_prose_diff(old, new, mode, show_full, review_blocks=review_blocks)
    else:
        diff_html = render_scene_diff_html(old, new, mode, show_full, _wrap_expanded=markdown)
        if old.strip() and new.strip():
            diff_html = _tag_raw_changes(diff_html, old, new)
    return {"diff_html": diff_html, "markdown": markdown, "view": "prose" if prose else "raw",
            "key": _review_key(old, new)}


def take_review_change(
    disk_raw: str, other_raw: str, *, disk_is_old: bool, view: str, change: str, key: str
) -> str:
    """The file on disk with one shown change replaced by the other version's text."""
    return take_review_changes(disk_raw, other_raw, disk_is_old=disk_is_old, view=view, changes=[change], key=key)


def take_review_changes(
    disk_raw: str, other_raw: str, *, disk_is_old: bool, view: str, changes: list[str], key: str
) -> str:
    """Take the selected blocks from one checked diff snapshot."""
    from .prose_diff import plain_text, take_changes

    disk, other = plain_text(disk_raw), plain_text(other_raw)
    old, new = (disk, other) if disk_is_old else (other, disk)
    if key != _review_key(old, new):
        raise _FileConflictError()
    if view == "prose":
        text = take_changes(other, disk, changes, source_is_old=not disk_is_old)
    else:
        blocks = set(all_block_ids(old, new))
        if any(not change.isdigit() or int(change) not in blocks for change in changes):
            raise ValueError("That change is no longer there.")
        selected = {int(change) for change in changes}
        keep = selected if disk_is_old else blocks - selected
        text = compose(old, new, keep)
    return ("\ufeff" if disk_raw.startswith("\ufeff") else "") + text


def _requested_diff_changes(body: dict[str, Any]) -> list[str]:
    changes = body.get("changes", [str(body.get("change") or "")])
    if not isinstance(changes, list) or not changes or any(not isinstance(change, str) or not change for change in changes):
        raise ValueError("Select at least one change.")
    return changes


class _AnnotationAnchorError(ValueError):
    """The paragraph an annotation was anchored to could not be found."""


def _annotation_open_mtime(body: dict[str, Any]) -> float | None:
    """The mtime the page had when it rendered the scene, if it sent one.

    Optional so the CLI and older pages keep working unguarded; the browser
    always sends it.
    """
    raw = body.get("open_mtime")
    return float(raw) if isinstance(raw, (int, float)) else None


def _resolve_annotation_target(
    abs_path: str, open_mtime: float | None = None
) -> tuple[Path, str, list[str]]:
    """Resolve *abs_path* and read it, returning the path, raw text, and lines.

    When *open_mtime* is given, refuse the write if the file has changed since
    the page loaded it. Annotations are anchored to a paragraph the reader could
    see, so editing the scene in Obsidian or Vim first means the anchor may no
    longer mean what they selected. Same guard, and same tolerance, as
    ``save_scene_content``.
    """
    path = Path(abs_path).resolve()
    if not path.exists():
        raise FileNotFoundError(f"File not found: {abs_path}")
    if open_mtime is not None and abs(path.stat().st_mtime - open_mtime) > 0.01:
        raise _FileConflictError(
            "This scene changed on disk since the page loaded it. Reload and try again"
        )
    raw = read_repo_text(path)
    return path, raw, raw.splitlines(keepends=True)


def _annotation_insert_line(
    path: Path, lines: list[str], selection_text: str, txt_line_offset: int,
    paragraph_line: int | None = None,
) -> int:
    """Return the 0-based line where an annotation anchored to *selection_text* goes.

    Raises rather than guessing. The previous behaviour silently fell back to the
    first paragraph, so a selection that had shifted since the page loaded put the
    comment at the top of the scene with no indication anything had gone wrong.

    Several paragraphs can share the selection's opening. The whole selection
    then narrows them, and *paragraph_line* (the 1-based line the page shows the
    paragraph starting on, which the phone sends for a tapped paragraph) picks
    the one meant; without it the first of the remaining matches is used.
    """
    extracted = "".join(lines[txt_line_offset:])
    paras = paragraph_blocks(extracted)
    if not paras:
        raise ValueError("No paragraphs found in scene")

    needle = selection_text.strip()[:50]
    if not needle:
        raise _AnnotationAnchorError(
            "No selected text to anchor to; select a passage and try again"
        )

    # Where each paragraph starts, found in order so a repeated paragraph gets
    # its own position rather than the first copy's.
    starts: list[int] = []
    cursor = 0
    for para in paras:
        pos = extracted.find(para, cursor)
        starts.append(pos)
        cursor = pos + len(para) if pos >= 0 else cursor

    def plain(text: str) -> str:
        return " ".join(strip_markdown_for_offsets(text).split())

    candidates = [i for i, para in enumerate(paras) if needle in para]
    if not candidates:
        # The page sends rendered text, so a paragraph that opens with *italics*,
        # **bold** or a link only matches once its Markdown is stripped too.
        plain_needle = " ".join(needle.split())
        candidates = [i for i, para in enumerate(paras) if plain_needle and plain_needle in plain(para)]
    if not candidates:
        raise _AnnotationAnchorError(
            f"Could not find the selected passage in {path.name}; it may have changed "
            "since the page loaded. Reload and try again"
        )

    whole = " ".join(selection_text.split())
    if len(candidates) > 1:
        narrowed = [i for i in candidates if whole in " ".join(paras[i].split()) or whole in plain(paras[i])]
        candidates = narrowed or candidates

    def line_of(i: int) -> int:
        return txt_line_offset + extracted[:starts[i]].count("\n")

    if paragraph_line is not None:
        chosen = [i for i in candidates if starts[i] >= 0 and line_of(i) == paragraph_line - 1]
        if not chosen:
            raise _AnnotationAnchorError(
                f"The paragraph has moved in {path.name} since the page loaded. Reload and try again"
            )
        para_idx = chosen[0]
    else:
        para_idx = candidates[0]

    if starts[para_idx] < 0:
        raise _AnnotationAnchorError(f"Cannot locate paragraph {para_idx} in {path.name}")

    # Absolute 0-based line in the full file where the target paragraph begins
    return line_of(para_idx)


def _paragraph_line(body: dict[str, Any]) -> int | None:
    """The tapped paragraph's 1-based start line, when the page sent one."""
    value = body.get("paragraph_line")
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        return None
    return value


def _saved_mtime(abs_path: str) -> float | None:
    """The file's mtime after a write, so the page can keep its baseline current."""
    try:
        return Path(abs_path).stat().st_mtime
    except OSError:
        return None


def _splice_annotation(lines: list[str], insert_at: int, comment: str) -> str:
    """Return *lines* with *comment* inserted at *insert_at*, blank-line padded."""
    to_insert: list[str] = []
    # Ensure a blank line before the comment if not already present
    if insert_at > 0 and lines[insert_at - 1].strip():
        to_insert.append("\n")
    to_insert.append(comment + "\n")
    to_insert.append("\n")

    spliced = list(lines)
    for i, line in enumerate(to_insert):
        spliced.insert(insert_at + i, line)
    return "".join(spliced)


def insert_todo(abs_path: str, selection_text: str, txt_line_offset: int, todo_text: str,
                open_mtime: float | None = None, paragraph_line: int | None = None) -> None:
    """Insert ``<!-- TODO: todo_text -->`` before the paragraph that contains *selection_text*.

    Uses *txt_line_offset* (frontmatter + heading line count) to locate the
    extracted prose within the raw file, then searches paragraph_blocks for the
    first block that contains the selection text and inserts the comment above it.
    """
    path, _raw, lines = _resolve_annotation_target(abs_path, open_mtime)
    insert_at = _annotation_insert_line(path, lines, selection_text, txt_line_offset, paragraph_line)

    _atomic_write_text(path, _splice_annotation(lines, insert_at, f"<!-- TODO: {todo_text} -->"))
    stamp = datetime.now().strftime("%H:%M:%S")
    print(f"[{stamp}] inserted TODO into {path.name} (line {insert_at + 1})")


def _comment_target_index(lines: list[str], comment: str, comment_line: int | None) -> int | None:
    """Return the 0-based line index matching *comment*, preferring *comment_line*."""
    if comment_line is not None and 1 <= comment_line <= len(lines):
        center = comment_line - 1
        for offset in (0, -1, 1, -2, 2):
            idx = center + offset
            if 0 <= idx < len(lines) and comment in lines[idx]:
                return idx
    for idx, line in enumerate(lines):
        if comment in line:
            return idx
    return None


def _replace_comment(path: Path, raw: str, old_comment: str, new_comment: str, kind: str,
                     comment_line: int | None = None) -> None:
    """Swap *old_comment* for *new_comment* in *path* (near *comment_line* when given)."""
    if comment_line is not None:
        lines = raw.splitlines(keepends=True)
        idx = _comment_target_index(lines, old_comment, comment_line)
        if idx is not None:
            lines[idx] = lines[idx].replace(old_comment, new_comment, 1)
            _atomic_write_text(path, "".join(lines))
            return
    if old_comment not in raw:
        raise ValueError(f"{kind} not found: {old_comment!r}")
    _atomic_write_text(path, raw.replace(old_comment, new_comment, 1))


def _remove_comment_line(path: Path, lines: list[str], comment: str, kind: str,
                         comment_line: int | None = None) -> None:
    """Remove *comment* (near *comment_line* when given); a line of its own goes with it."""
    target_idx = _comment_target_index(lines, comment, comment_line)
    if target_idx is None:
        raise ValueError(f"{kind} not found: {comment!r}")
    rest = lines[target_idx].replace(comment, "", 1)
    if rest.strip(" \t\r\n>*+-"):
        # The comment shares its line with prose: take out only the comment.
        before, after = lines[target_idx].split(comment, 1)
        if before[-1:] in {"", " "} and after[:1] == " ":
            after = after[1:]
        elif not after.strip():
            before = before.rstrip(" ")
        lines[target_idx] = before + after
        _atomic_write_text(path, "".join(lines))
        return
    new_lines = [line for idx, line in enumerate(lines) if idx != target_idx]

    # Collapse any double blank lines that result from the removal
    collapsed: list[str] = []
    prev_blank = False
    for line in new_lines:
        is_blank = not line.strip()
        if is_blank and prev_blank:
            continue
        collapsed.append(line)
        prev_blank = is_blank
    _atomic_write_text(path, "".join(collapsed))


def edit_todo(abs_path: str, old_todo_text: str, new_todo_text: str,
              open_mtime: float | None = None) -> None:
    """Replace an existing <!-- TODO: old_text --> comment with new text."""
    path, raw, _lines = _resolve_annotation_target(abs_path, open_mtime)
    _replace_comment(
        path, raw, f"<!-- TODO: {old_todo_text} -->", f"<!-- TODO: {new_todo_text} -->", "TODO"
    )
    stamp = datetime.now().strftime("%H:%M:%S")
    print(f"[{stamp}] edited TODO in {path.name}")


def delete_todo(abs_path: str, todo_text: str, open_mtime: float | None = None) -> None:
    """Remove a <!-- TODO: todo_text --> comment from the file."""
    path, _raw, lines = _resolve_annotation_target(abs_path, open_mtime)
    _remove_comment_line(path, lines, f"<!-- TODO: {todo_text} -->", "TODO")
    stamp = datetime.now().strftime("%H:%M:%S")
    print(f"[{stamp}] deleted TODO from {path.name}")


def delete_fm_todo(abs_path: str, todo_text: str, open_mtime: float | None = None) -> None:
    """Remove a list item from the frontmatter `todos` block."""
    path, _raw, lines = _resolve_annotation_target(abs_path, open_mtime)
    target_idx = -1
    for i, line in enumerate(lines[:100]):
        if re.match(r"^\s*-\s*[\"']?" + re.escape(todo_text) + r"[\"']?\s*$", line):
            target_idx = i
            break
    if target_idx >= 0:
        lines.pop(target_idx)
        _atomic_write_text(path, "".join(lines))
        stamp = datetime.now().strftime("%H:%M:%S")
        print(f"[{stamp}] deleted frontmatter TODO from {path.name}")
    else:
        raise ValueError(f"Frontmatter TODO not found: {todo_text!r}")


class _TodoNotFound(ValueError):
    """The TODO being turned into a plan is not in the scene any more."""


_TODO_NOT_FOUND = "Couldn\u2019t find this TODO in the scene. It may have changed; reload and try again."


def _remove_todo_comment(path: Path, raw: str, todo_text: str, line: int | None) -> None:
    """Take out the ``<!-- TODO: … -->`` or standalone ``%% TODO: … %%`` comment
    whose words are *todo_text*.

    The scene sends a TODO as one line of text, while the file may wrap it
    over several lines, so the words are matched with any whitespace between
    them. Of several matches, the one nearest *line* (1-based) goes.
    """
    words = str(todo_text or "").split()
    if not words:
        raise _TodoNotFound(_TODO_NOT_FOUND)
    joined = r"\s+".join(re.escape(w) for w in words)
    pattern = re.compile(
        r"<!--\s*TODO:\s*" + joined + r"\s*-->"
        r"|^[ \t]*%%\s*\n\s*TODO:\s*" + joined + r"\s*\n\s*%%[ \t]*$"
        r"|^[ \t]*%%\s*TODO:\s*" + joined + r"\s*%%[ \t]*$",
        re.MULTILINE | re.IGNORECASE,
    )
    matches = list(pattern.finditer(raw))
    if not matches:
        raise _TodoNotFound(_TODO_NOT_FOUND)
    def distance(match: re.Match[str]) -> int:
        start_line = raw.count("\n", 0, match.start()) + 1
        end_line = start_line + match.group(0).count("\n")
        if not line:
            return 0
        return 0 if start_line <= line <= end_line else min(abs(line - start_line), abs(line - end_line))
    match = min(matches, key=distance)
    line_start = raw.rfind("\n", 0, match.start()) + 1
    line_end = raw.find("\n", match.end())
    line_end = len(raw) if line_end < 0 else line_end + 1
    before, after = raw[line_start:match.start()], raw[match.end():line_end]
    if (before + after).strip(" \t\r\n>*+-"):
        # The comment shares its lines with prose: take out only the comment.
        if before[-1:] in {"", " "} and after[:1] == " ":
            after = after[1:]
        elif not after.strip():
            before = before.rstrip(" ")
        new_raw = raw[:line_start] + before + after + raw[line_end:]
    else:
        new_raw = raw[:line_start] + raw[line_end:]
        # Leave no double blank line where the comment stood.
        head, tail = new_raw[:line_start], new_raw[line_start:]
        while head.endswith("\n\n") and tail.startswith("\n"):
            tail = tail[1:]
        if not tail.strip() and head.strip():
            head, tail = head.rstrip("\n") + "\n", ""
        new_raw = head + tail
    _atomic_write_text(path, new_raw)


#: Undo records for TODOs turned into plans, newest last: what the scene
#: held before, what it holds after, and the plan that was made.
_todo_plan_undos: dict[str, dict[str, Any]] = {}
_todo_plan_lock = threading.Lock()


def _tick_task(path: Path, raw: str, task_text: str, line: int | None, number: str) -> None:
    """Tick the ``- [ ]`` task whose words are *task_text*, noting its plan.

    An Obsidian task is ticked rather than removed, so the note keeps its
    list; the plan number after it says where the work went.
    """
    from .scenes import TASK_RE
    want = " ".join(str(task_text or "").split())
    best = None
    for match in TASK_RE.finditer(raw):
        if " ".join(match.group(1).split()) != want:
            continue
        at = raw[:match.start()].count("\n") + 1
        distance = abs(at - line) if line else 0
        if best is None or distance < best[0]:
            best = (distance, match)
    if best is None:
        raise _TodoNotFound(_TODO_NOT_FOUND)
    match = best[1]
    box = raw.index("[ ]", match.start())
    updated = raw[:box] + "[x]" + raw[box + 3:match.end()] + f" ({number})" + raw[match.end():]
    _atomic_write_text(path, updated)


def todo_to_plan(root: Path, abs_path: str, scene: str, todo_text: str, line: int | None = None,
                 source: str = "inline", open_mtime: float | None = None) -> dict[str, Any]:
    """Make a plan from a TODO, linked to its scene, then take the TODO out.

    The plan is made first; if the TODO then cannot be removed the plan is
    deleted again, so a failure leaves the scene and the plans as they were.
    """
    from . import plans
    import secrets
    text = " ".join(str(todo_text or "").split())
    if not text:
        raise ValueError("The TODO is empty")
    title = text if len(text) <= 120 else text[:117].rsplit(" ", 1)[0] + "\u2026"
    where = f"`{scene}`" + (f", line {line}" if line else "")
    description = f"From a TODO in {where}." + ("" if title == text else f"\n\n> {text}")
    path, before, lines = _resolve_annotation_target(abs_path, open_mtime)
    plan = plans.create_plan(root, {"title": title, "description": description, "scenes": [scene]})
    try:
        if source == "frontmatter":
            try:
                delete_fm_todo(str(path), str(todo_text))
            except ValueError:
                raise _TodoNotFound(_TODO_NOT_FOUND) from None
        elif source == "task":
            _tick_task(path, before, todo_text, line, plan["number"])
        else:
            _remove_todo_comment(path, before, todo_text, line)
    except Exception:
        plans.delete_plan(root, {"number": plan["number"]})
        raise
    undo_id = secrets.token_hex(8)
    with _todo_plan_lock:
        _todo_plan_undos[undo_id] = {"path": str(path), "before": before, "after": read_repo_text(path),
                                     "number": plan["number"], "hash": plan["hash"]}
        while len(_todo_plan_undos) > 20:
            _todo_plan_undos.pop(next(iter(_todo_plan_undos)))
    return {"plan": plan, "undo": undo_id}


def undo_todo_to_plan(root: Path, undo_id: str) -> dict[str, Any]:
    """Put the TODO back and delete the plan, if neither changed since."""
    from . import plans
    with _todo_plan_lock:
        record = _todo_plan_undos.get(str(undo_id or ""))
        if record is None:
            raise ValueError("This can no longer be undone")
        path = Path(record["path"])
        if read_repo_text(path) != record["after"]:
            raise ValueError("The scene changed since, so the TODO was not put back. The plan is still there.")
        try:
            plans.delete_plan(root, {"number": record["number"], "hash": record["hash"]})
        except plans.PlanError as exc:
            raise ValueError(f"The plan changed since, so it was kept: {exc}") from exc
        _atomic_write_text(path, record["before"])
        _todo_plan_undos.pop(str(undo_id), None)
    return {"number": record["number"], "path": record["path"]}


def _comment_markup(text: str, is_todo: bool, tag: str = "", syntax: str = "html") -> str:
    """Render a new comment as HTML (``<!-- ... -->``) or Obsidian (``%% ... %%``)."""
    use_obsidian = str(syntax or "html").strip().lower() == "obsidian"
    clean = str(text or "").strip()
    clean = clean.replace("%%", "% %") if use_obsidian else clean.replace("-->", "--")
    if is_todo:
        inner = f"TODO: {clean}"
    else:
        norm_tag = str(tag or "").strip().lower()
        if norm_tag and norm_tag not in {"note", "comment", "none"}:
            inner = f"NOTE[{norm_tag}]: {clean}"
        elif norm_tag == "note":
            inner = f"NOTE: {clean}"
        else:
            inner = clean
    if use_obsidian:
        if "\n" in inner:
            return f"%%\n{inner}\n%%"
        return f"%% {inner} %%"
    return f"<!-- {inner} -->"


def add_comment(abs_path: str, selection_text: str, txt_line_offset: int, text: str,
                is_todo: bool = True, tag: str = "", open_mtime: float | None = None,
                paragraph_line: int | None = None, syntax: str = "html") -> None:
    """Insert a unified comment (HTML or Obsidian wrapper)."""
    path, _raw, lines = _resolve_annotation_target(abs_path, open_mtime)
    insert_at = _annotation_insert_line(path, lines, selection_text, txt_line_offset, paragraph_line)
    markup = _comment_markup(text, is_todo=bool(is_todo), tag=tag, syntax=syntax)
    _atomic_write_text(path, _splice_annotation(lines, insert_at, markup))
    stamp = datetime.now().strftime("%H:%M:%S")
    kind_label = "TODO" if is_todo else ("NOTE" if tag and tag.strip().lower() not in {"comment", "none"} else "comment")
    print(f"[{stamp}] inserted {kind_label} into {path.name} (line {insert_at + 1})")


def _note_comment(note_text: str, tag: str) -> str:
    """Render the NOTE comment for *note_text*, tagged unless the tag is the default."""
    tag = tag.strip().lower() if tag and tag.strip() else "note"
    return f"<!-- NOTE: {note_text} -->" if tag == "note" else f"<!-- NOTE[{tag}]: {note_text} -->"


def add_note(abs_path: str, selection_text: str, txt_line_offset: int, note_text: str, tag: str,
             open_mtime: float | None = None, paragraph_line: int | None = None) -> None:
    """Insert <!-- NOTE[tag]: note_text --> before the paragraph containing *selection_text*."""
    path, _raw, lines = _resolve_annotation_target(abs_path, open_mtime)
    insert_at = _annotation_insert_line(path, lines, selection_text, txt_line_offset, paragraph_line)

    _atomic_write_text(path, _splice_annotation(lines, insert_at, _note_comment(note_text, tag)))
    stamp = datetime.now().strftime("%H:%M:%S")
    print(f"[{stamp}] inserted NOTE into {path.name} (line {insert_at + 1})")


def edit_note(abs_path: str, old_note_text: str, old_tag: str, new_note_text: str, new_tag: str,
              open_mtime: float | None = None) -> None:
    """Replace an existing NOTE comment with updated text/tag in-place."""
    path, raw, _lines = _resolve_annotation_target(abs_path, open_mtime)
    _replace_comment(
        path,
        raw,
        _note_comment(old_note_text, old_tag),
        _note_comment(new_note_text, new_tag),
        "Note",
    )
    stamp = datetime.now().strftime("%H:%M:%S")
    print(f"[{stamp}] edited NOTE in {path.name}")


def delete_note(abs_path: str, note_text: str, tag: str,
                open_mtime: float | None = None) -> None:
    """Remove the <!-- NOTE[tag]: note_text --> comment from the file."""
    path, _raw, lines = _resolve_annotation_target(abs_path, open_mtime)
    _remove_comment_line(path, lines, _note_comment(note_text, tag), "Note")
    stamp = datetime.now().strftime("%H:%M:%S")
    print(f"[{stamp}] deleted NOTE from {path.name}")


def _bookmark_comment(label: str) -> str:
    """Render an inline ``<!-- BOOKMARK -->`` or ``<!-- BOOKMARK: label -->`` comment."""
    clean = " ".join(str(label or "").split()).replace("--", "\u2014")
    return f"<!-- BOOKMARK: {clean} -->" if clean else "<!-- BOOKMARK -->"


def add_bookmark(abs_path: str, selection_text: str, txt_line_offset: int, label: str = "",
                 open_mtime: float | None = None, paragraph_line: int | None = None) -> int:
    """Insert an inline bookmark comment before the targeted paragraph; return 1-based line."""
    path, _raw, lines = _resolve_annotation_target(abs_path, open_mtime)
    if not selection_text.strip() and paragraph_line is not None and 1 <= paragraph_line <= len(lines):
        insert_at = paragraph_line - 1
    else:
        insert_at = _annotation_insert_line(path, lines, selection_text, txt_line_offset, paragraph_line)
    _atomic_write_text(path, _splice_annotation(lines, insert_at, _bookmark_comment(label)))
    stamp = datetime.now().strftime("%H:%M:%S")
    print(f"[{stamp}] inserted BOOKMARK into {path.name} (line {insert_at + 1})")
    return insert_at + 1


def edit_bookmark(abs_path: str, old_label: str, new_label: str,
                  open_mtime: float | None = None, comment_line: int | None = None) -> None:
    """Update the label of an inline BOOKMARK comment in place."""
    path, raw, _lines = _resolve_annotation_target(abs_path, open_mtime)
    _replace_comment(
        path,
        raw,
        _bookmark_comment(old_label),
        _bookmark_comment(new_label),
        "Bookmark",
        comment_line=comment_line,
    )
    stamp = datetime.now().strftime("%H:%M:%S")
    print(f"[{stamp}] edited BOOKMARK in {path.name}")


def delete_bookmark(abs_path: str, label: str = "",
                    open_mtime: float | None = None, comment_line: int | None = None) -> None:
    """Remove an inline BOOKMARK comment from the file."""
    path, _raw, lines = _resolve_annotation_target(abs_path, open_mtime)
    _remove_comment_line(path, lines, _bookmark_comment(label), "Bookmark", comment_line=comment_line)
    stamp = datetime.now().strftime("%H:%M:%S")
    print(f"[{stamp}] deleted BOOKMARK from {path.name}")


def delete_all_bookmarks(abs_path: str, open_mtime: float | None = None) -> int:
    """Remove all inline BOOKMARK comments from the file; return removed count."""
    path, raw, _lines = _resolve_annotation_target(abs_path, open_mtime)
    matches = list(BOOKMARK_RE.finditer(raw))
    if not matches:
        return 0
    cleaned = BOOKMARK_RE.sub("", raw)
    collapsed: list[str] = []
    prev_blank = False
    for line in cleaned.splitlines(keepends=True):
        is_blank = not line.strip()
        if is_blank and prev_blank:
            continue
        collapsed.append(line)
        prev_blank = is_blank
    _atomic_write_text(path, "".join(collapsed))
    stamp = datetime.now().strftime("%H:%M:%S")
    print(f"[{stamp}] cleared {len(matches)} BOOKMARK(s) from {path.name}")
    return len(matches)


#: Keys written by :func:`add_frontmatter_scaffold`, in the order they appear.
#: Deliberately the story fields the Scene tab shows, and no others -- ``title``
#: and ``chapter`` already fall back to the H1 and the folder, so writing them
#: would only duplicate what the file says.
FRONTMATTER_SCAFFOLD_FIELDS: tuple[str, ...] = (
    "characters", "where", "when", "goal", "conflict", "outcome",
)


class _FrontmatterExistsError(Exception):
    pass


def add_frontmatter_scaffold(abs_path: str, open_mtime: float | None = None) -> None:
    """Prepend an empty YAML block to a scene that has none.

    Every key is written blank. The values are the writer's to fill: a guessed
    ``where:`` or ``characters:`` would read exactly like something they typed
    themselves, and be wrong in their manuscript rather than in a panel. An
    empty key is a prompt; a wrong value is a lie. Filling them in is the job
    of a Codex skill, where the writer reviews a proposal before it lands.

    Refuses when the file already opens with a ``---`` block, so this can never
    clobber frontmatter someone is already using.
    """
    path, raw, _lines = _resolve_annotation_target(abs_path, open_mtime)

    existing, _body = split_frontmatter(raw)
    if existing or raw.lstrip("﻿").startswith("---"):
        raise _FrontmatterExistsError(
            f"{path.name} already has a frontmatter block; edit it in your editor"
        )

    block = "---\n" + "".join(f"{key}:\n" for key in FRONTMATTER_SCAFFOLD_FIELDS) + "---\n\n"
    _atomic_write_text(path, block + raw.lstrip("\n"))
    stamp = datetime.now().strftime("%H:%M:%S")
    print(f"[{stamp}] added frontmatter scaffold to {path.name}")


def _rewrite_manuscript_label(root: Path, cfg: Config, old_label: str, new_label: str) -> int:
    """Update or clear *old_label* across every matching scene in the manuscript."""
    man_dir = resolve_manuscript_dir(root, cfg.manuscript_subdir)
    if not man_dir.exists() or not man_dir.is_dir():
        return 0
    field_name = cfg.story.label_field
    source = f"Label renamed to {new_label}" if new_label else f"Label removed: {old_label}"
    updated = 0
    for entry in load_spine(root, cfg):
        path, raw = entry.path, entry.raw
        current, _is_list = _extract_scene_label(entry.frontmatter, field_name)
        if current != old_label:
            continue
        new_raw = update_frontmatter_scalar(raw, field_name, new_label)
        if new_raw == raw:
            continue
        require_utf8_file(path)
        _create_file_backup(path, raw, new_raw, source, str(root))
        _atomic_write_text(path, new_raw)
        updated += 1
    return updated


def _next_unused_label_slot(scenes: list, cfg: Config) -> str:
    slots, _catalog = resolve_label_catalog(scenes, cfg)
    used = {v for v in slots.values() if isinstance(v, int)}
    for idx in range(len(LABEL_COLORS)):
        if idx not in used:
            return LABEL_COLORS[idx]
    return LABEL_COLORS[0]


class _Handler(BaseHTTPRequestHandler):
    """Bound HTTP handler; concrete attributes injected by :func:`_make_handler`."""

    get_html: Callable[[], str]
    get_analysis_json: Callable[..., bytes]
    invalidate: Callable[..., None]
    subscribe: Callable[[], "queue.Queue[str]"]
    unsubscribe: Callable[["queue.Queue[str]"], None]
    publish_event: Callable[[dict[str, Any]], None]
    repo_root: str
    discuss_manager: DiscussManager
    session_token: str
    export_jobs: ExportJobs
    export_previews: PreviewCache
    pdf_pages: PdfPages
    privacy: PrivacyLock
    speech_service: SpeechService
    #: Set on the phone listener's handler only; see :mod:`proseview.remote`.
    remote: "RemoteSession | None" = None
    #: The running remote session, on both listeners (for Settings' QR code).
    remote_session: "RemoteSession | None" = None

    def log_message(self, fmt: str, *args: object) -> None:
        pass  # silence default access log

    def _refuse_ai_off(self) -> bool:
        """With AI switched off, answer an AI route with a plain refusal.

        Checked before any handler runs, so no agent is found or started
        whatever the page asks for.
        """
        if ai_enabled() or not is_ai_route(self.path):
            return False
        self._send_json({"ok": False, "error": AI_OFF_ERROR, "ai_off": True}, 403, cache_control="no-store")
        return True

    def _handle_app_settings(self) -> None:
        """Settings > General > AI features: save the app-wide switch."""
        try:
            body = self._read_json_limited(4096)
        except ContextError as exc:
            self._send_json({"ok": False, "error": str(exc)}, 400)
            return
        value = body.get("ai")
        if not isinstance(value, bool):
            self._send_json({"ok": False, "error": "ai must be true or false"}, 400)
            return
        if not value and ai_enabled() and self._ai_work_running():
            self._send_json({"ok": False, "busy": True,
                             "error": "An agent is still working. Wait for it to finish or stop it, then try again."}, 409)
            return
        set_ai_enabled(value)
        self._send_json({"ok": True, "ai": value})

    def _ai_work_running(self) -> bool:
        """True while a chat, Catch me up, Links, Arcs, beat map, scene image
        or Inspiration curator run is unfinished, so AI can't be switched off
        under it."""
        dm = getattr(self, "discuss_manager", None)
        if dm is not None and dm.any_busy():  # chats, suggestions, Catch me up
            return True
        root = Path(self.repo_root)
        from . import arcs, setup_links
        if any((mod.job_status(root) or {}).get("active") for mod in (setup_links, arcs)):
            return True
        from .beatmap import _active_beatmap_jobs, _active_beatmap_lock
        with _active_beatmap_lock:
            if _active_beatmap_jobs:
                return True
        from .scene_image import _active_image_jobs, _active_image_lock
        with _active_image_lock:
            if any(job.get("active") for job in _active_image_jobs.values()):
                return True
        from .reading_room import _ACTIVE_BUILDS, _ACTIVE_BUILDS_GUARD
        with _ACTIVE_BUILDS_GUARD:
            return any(t.is_alive() and getattr(t, "uses_curator", False) for t in _ACTIVE_BUILDS.values())

    def _send_json(self, data: dict, status: int = 200, *, cache_control: str | None = None) -> None:
        if status >= 400 and isinstance(data.get("error"), str):
            data = {**data, "error": plain_error(data["error"], getattr(self, "repo_root", None))}
        body = json.dumps(data).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        if cache_control:
            self.send_header("Cache-Control", cache_control)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _handle_speech_post(self, path: str) -> None:
        try:
            body = self._read_json_limited(24 * 1024)
            if path == "/api/read-aloud/cancel":
                self.speech_service.cancel(body.get("session"))
                self._send_json({"ok": True})
                return
            if body.get("engine") == "kokoro" and not ai_enabled():
                self._send_json({"ok": False, "error": AI_OFF_ERROR, "ai_off": True}, 403)
                return
            audio, elapsed = self.speech_service.synthesize(
                body.get("session"), body.get("text"), body.get("voice", ""), body.get("rate", 1),
                body.get("engine", "say"),
            )
        except ContextError as exc:
            self._send_json({"ok": False, "error": str(exc)}, 400)
            return
        except SpeechError as exc:
            self._send_json({"ok": False, "error": str(exc)}, exc.status)
            return
        self.send_response(200)
        self.send_header("Content-Type", "audio/wav")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(audio)))
        self.send_header("X-Proseview-Synthesis-Ms", str(elapsed))
        self.end_headers()
        self.wfile.write(audio)

    def _read_json_limited(self, limit: int = 3 * 1024 * 1024) -> dict[str, Any]:
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError as exc:
            raise ContextError("invalid Content-Length") from exc
        if length <= 0 or length > limit:
            raise ContextError(f"request body must be between 1 and {limit} bytes")
        try:
            body = json.loads(self.rfile.read(length))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ContextError(f"invalid JSON body: {exc}") from exc
        if not isinstance(body, dict):
            raise ContextError("JSON body must be an object")
        return body

    def _handle_privacy(self, path: str) -> None:
        """Remember a covered screen, uncover it given the password, or set
        the password from Settings.

        The password is checked here so its hash never reaches the page.
        Every open tab follows, through the event stream.
        """
        if path == "/api/privacy/activity":
            self.privacy.touch()
            self._send_json({"ok": True})
            return
        if path == "/api/privacy/lock":
            body: dict[str, Any] = {}
            if int(self.headers.get("Content-Length", "0") or 0) > 0:
                try:
                    body = self._read_json_limited(limit=4096)
                except ContextError:
                    body = {}
            if body.get("idle"):
                # The page's own timeout (any page may cover outright anyway).
                try:
                    seconds = max(0.0, float(body.get("idle_ms", 0)) / 1000)
                except (TypeError, ValueError):
                    seconds = 0.0
                state = self.privacy.idle_lock(seconds or self.privacy.idle_minutes() * 60)
                if state.get("busy"):
                    self._send_json({"ok": True, **state})
                    return
            else:
                state = self.privacy.lock()
            if state["locked"]:
                self.publish_event({"type": "privacy", "locked": True, "password": state["password"]})
            self._send_json({"ok": True, **state})
            return
        try:
            body = self._read_json_limited(limit=4096)
        except ContextError as exc:
            self._send_json({"ok": False, "error": str(exc)}, 400)
            return
        if path == "/api/privacy/idle":
            if not self.privacy.available:
                self._send_json({"ok": False, "error": "not available here"}, 404)
                return
            try:
                minutes = parse_idle_minutes(body.get("idle_minutes"))
            except ValueError as exc:
                self._send_json({"ok": False, "error": str(exc)}, 400)
                return
            state = self.privacy.set_idle_minutes(minutes)
            self.publish_event({"type": "privacy", "idle_minutes": state["idle_minutes"]})
            self._send_json({"ok": True, **state})
            return
        if path == "/api/privacy/password":
            if not self.privacy.available:
                self._send_json({"ok": False, "error": "no password here"}, 404)
            elif not self.privacy.change_password(str(body.get("current") or ""), str(body.get("password") or "")):
                self._send_json({"ok": False, "error": "wrong password"}, 403)
            else:
                self._send_json({"ok": True, **self.privacy.state()})
            return
        was_locked = self.privacy.state()["locked"]
        if not self.privacy.unlock(str(body.get("password") or "")):
            self._send_json({"ok": False, "error": "wrong password"}, 403)
            return
        if was_locked:
            self.publish_event({"type": "privacy", "locked": False})
        self._send_json({"ok": True, **self.privacy.state()})

    def _handle_obsidian_rename_plan(self) -> None:
        """Preview wikilink and embed updates for a proposed file or folder rename."""
        try:
            from .obsidian import plan_link_renames
            from .repo import check_mutable_repository_path, repository_path_warning

            body = self._read_json_limited(16 * 1024)
            root = Path(self.repo_root).resolve()
            cfg = Config.load(root)
            old_path = str(body.get("path") or "")
            new_name = str(body.get("name") or "")
            old_target = check_mutable_repository_path(root, cfg, old_path, action="renamed")
            if not old_target.exists():
                self._send_json({"ok": False, "error": f"{old_path} does not exist"}, 404)
                return
            kind = "file" if old_target.is_file() else "folder"
            entry_name = _entry_name_for_kind(new_name, kind, old_target)
            new_rel = (old_target.relative_to(root).parent / entry_name).as_posix()
            changes = []
            if new_rel != old_path.strip("/"):
                raw_changes = plan_link_renames(root, old_path, new_rel, is_dir=(kind == "folder"))
                changes = [
                    {
                        "path": c["path"],
                        "count": c["count"],
                        "matches": c["matches"],
                        "before_hash": c["before_hash"],
                    }
                    for c in raw_changes
                ]
            self._send_json({
                "ok": True,
                "old_path": old_path,
                "new_path": new_rel,
                "kind": kind,
                "changes": changes,
                "warning": repository_path_warning(root, cfg, old_path, "rename"),
            })
        except PermissionError as exc:
            self._send_json({"ok": False, "error": str(exc)}, 403)
        except (FileNotFoundError, ValueError) as exc:
            self._send_json({"ok": False, "error": str(exc)}, 400)
        except OSError as exc:
            self._send_json({"ok": False, "error": str(exc)}, 500)

    def _handle_file_mutation(self, path: str) -> None:
        """Apply one contained sidebar mutation and return its new route data."""
        from .longform_edit import ObsidianRunning, before_file_change, create_scene

        try:
            body = self._read_json_limited(16 * 1024)
            root = Path(self.repo_root).resolve()
            cfg = Config.load(root)
            if path == "/api/files/create":
                parent = str(body.get("parent") or "")
                kind = str(body.get("kind") or "")
                name = str(body.get("name") or "")
                longform_scene = {}
                if cfg.longform_index and kind == "file" and (parent.strip("/") or ".") == cfg.manuscript_subdir:
                    longform_scene = create_scene(root, cfg, name)
                    result_path = longform_scene["path"]
                else:
                    result_path = create_repository_entry(root, cfg, parent, name, kind)
                payload: dict[str, Any] = {
                    "ok": True,
                    "operation": "create",
                    "path": result_path,
                    "kind": kind,
                    **longform_scene,
                }
                status = 201
                changed_paths = (result_path,)
            elif path == "/api/files/rename" and isinstance(body.get("mentions"), list) and not cfg.longform_index:
                # The rename dialog: a file or folder, the ticked files' mentions, Undo.
                from .scene_order import Conflict, apply_folder_rename, apply_rename

                old_path = str(body.get("path") or "")
                is_folder = resolve_visible_repository_path(root, old_path.strip("/")).is_dir()
                rename = apply_folder_rename if is_folder else apply_rename
                try:
                    with before_file_change(root, cfg, old_path, "rename",
                                            target=Path(str(body.get("name") or "")).stem,
                                            confirmed=body.get("obsidian_quit_confirmed") is True,
                                            expected=str(body.get("index_revision") or "")):
                        rename_kwargs: dict[str, Any] = {
                            "expected_hashes": _string_map(body.get("expected_hashes")),
                            "mentions": [str(m) for m in body["mentions"]],
                            "discuss_state": self._discuss_state(),
                            "group_runtime": self._group_runtime(),
                            "git": body.get("git") is True,
                        }
                        if is_folder:
                            rename_kwargs["update_characters_path"] = body.get("update_characters_path") is True
                        result = rename(root, cfg, old_path, str(body.get("name") or ""), **rename_kwargs)
                except Conflict as exc:
                    self._send_json({"ok": False, "error": str(exc)}, 409)
                    return
                changed_paths = tuple(dict.fromkeys(result.pop("changed")))
                payload = {"ok": True, "operation": "rename", "kind": "folder" if is_folder else "file", **result}
                status = 200
            elif path == "/api/files/rename":
                from .obsidian import apply_link_renames, plan_link_renames

                old_path = str(body.get("path") or "")
                new_name = str(body.get("name") or "")
                update_links = bool(body.get("update_links", False))
                expected_hashes_raw = body.get("expected_hashes")
                expected_hashes = (
                    {str(k): str(v) for k, v in expected_hashes_raw.items()}
                    if isinstance(expected_hashes_raw, dict) else None
                )
                old_target = resolve_visible_repository_path(root, old_path)
                kind = "file" if old_target.is_file() else "folder"
                planned_changes: list[dict[str, Any]] = []
                if update_links:
                    entry_name = _entry_name_for_kind(new_name, kind, old_target)
                    preview_rel = (old_target.relative_to(root.resolve()).parent / entry_name).as_posix()
                    if preview_rel != old_path.strip("/"):
                        planned_changes = plan_link_renames(root, old_path, preview_rel, is_dir=(kind == "folder"))
                        # Verify expected hashes BEFORE renaming the file/folder itself.
                        if expected_hashes:
                            for change in planned_changes:
                                cpath = str(change["path"])
                                want = expected_hashes.get(cpath)
                                if want and change.get("before_hash") != want:
                                    self._send_json({
                                        "ok": False,
                                        "error": f"{cpath} changed since the rename preview. Try again.",
                                    }, 409)
                                    return
                destination = _entry_name_for_kind(new_name, kind, old_target)
                if destination == old_target.name:
                    result_path = old_path
                else:
                    with before_file_change(root, cfg, old_path, "rename",
                                            target=Path(destination).stem,
                                            confirmed=body.get("obsidian_quit_confirmed") is True,
                                            expected=str(body.get("index_revision") or "")):
                        result_path = rename_repository_entry(root, cfg, old_path, new_name)
                    from .scene_order import carry_renames, rename_pairs_for

                    carry_renames(root, cfg, rename_pairs_for(root, old_path.strip("/"), result_path),
                                  discuss_state=self._discuss_state(), group_runtime=self._group_runtime())
                updated_link_paths: list[str] = []
                if planned_changes:
                    # Remap any link edit that lived inside the renamed file or folder.
                    old_norm = old_path.strip("/")
                    remapped_changes = []
                    for change in planned_changes:
                        orig_path = str(change["path"])
                        if orig_path == cfg.longform_index:
                            continue
                        cpath = orig_path
                        if kind == "folder" and (cpath == old_norm or cpath.startswith(old_norm + "/")):
                            cpath = result_path + cpath[len(old_norm):]
                        elif kind == "file" and cpath == old_norm:
                            cpath = result_path
                        remapped_changes.append({**change, "path": cpath, "orig_path": orig_path})
                    updated_link_paths = apply_link_renames(root, remapped_changes, expected_hashes=expected_hashes)
                payload = {
                    "ok": True,
                    "operation": "rename",
                    "old_path": old_path,
                    "path": result_path,
                    "kind": kind,
                }
                if updated_link_paths:
                    payload["updated_links"] = updated_link_paths
                status = 200
                changed_paths = tuple(dict.fromkeys([old_path, result_path, *updated_link_paths]))
            elif path == "/api/files/delete" and body.get("dialog") is True and not cfg.longform_index:
                from .scene_order import Conflict, apply_delete

                source = str(body.get("path") or "")
                key = spine_scene_keys(root, cfg).get(source)
                try:
                    with before_file_change(root, cfg, source, "delete",
                                            confirmed=body.get("obsidian_quit_confirmed") is True,
                                            expected=str(body.get("index_revision") or "")):
                        result = apply_delete(root, cfg, source, close_gap=body.get("close_gap") is True,
                                              expected_hashes=_string_map(body.get("expected_hashes")),
                                              remove_refs=[str(m) for m in body.get("remove_refs") or []],
                                              mentions=[str(m) for m in body.get("mentions") or []],
                                              discuss_state=self._discuss_state(),
                                              group_runtime=self._group_runtime(),
                                              git=body.get("git") is True)
                except Conflict as exc:
                    self._send_json({"ok": False, "error": str(exc)}, 409)
                    return
                changed_paths = tuple(dict.fromkeys(result.pop("changed")))
                payload = {"ok": True, "operation": "delete", **result}
                if key is not None:
                    payload["scene_path"] = key
                status = 200
            elif path == "/api/files/delete":
                source = str(body.get("path") or "")
                key = spine_scene_keys(root, cfg).get(source)
                with before_file_change(root, cfg, source, "delete",
                                        confirmed=body.get("obsidian_quit_confirmed") is True,
                                        expected=str(body.get("index_revision") or "")):
                    result = trash_repository_entry(root, cfg, source)
                payload = {"ok": True, "operation": "delete", **result}
                if key is not None:
                    payload["scene_path"] = key
                status = 200
                changed_paths = (str(result["path"]),)
            else:  # defensive: the caller dispatches only the three paths
                self._send_json({"ok": False, "error": "File endpoint not found"}, 404)
                return

            if payload["kind"] == "file" and payload["operation"] != "delete":
                scene_path = spine_scene_keys(root, cfg).get(str(payload["path"]))
                if scene_path is not None:
                    payload["scene_path"] = scene_path
            if cfg.longform_index:
                changed_paths = (*changed_paths, cfg.longform_index)
            if ".proseview.yaml" in changed_paths:
                self.invalidate()
            else:
                self.invalidate("content", changed_paths)
            self._send_json(payload, status)
        except ObsidianRunning as exc:
            self._send_json({"ok": False, "error": str(exc), "obsidian_running": exc.status,
                             "requires_quit": True}, 409)
        except PermissionError as exc:
            self._send_json({"ok": False, "error": str(exc)}, 403)
        except FileNotFoundError as exc:
            self._send_json({"ok": False, "error": str(exc)}, 404)
        except FileExistsError as exc:
            self._send_json({"ok": False, "error": str(exc)}, 409)
        except RuntimeError as exc:
            self._send_json({"ok": False, "error": str(exc)}, 409)
        except (ContextError, ValueError) as exc:
            self._send_json({"ok": False, "error": str(exc)}, 400)
        except OSError as exc:
            self._send_json({"ok": False, "error": f"File operation failed: {exc}"}, 500)

    def _handle_file_dialog_preview(self, path: str) -> None:
        """What a sidebar rename or delete would change, for its dialog."""
        from .scene_order import preview_delete, preview_folder_rename, preview_rename
        try:
            body = self._read_json_limited(16 * 1024)
            root = Path(self.repo_root).resolve()
            cfg = Config.load(root)
            if cfg.longform_index:
                self._send_json({"ok": False, "error": "Longform books rename and delete as before."}, 400)
                return
            if path == "/api/files/rename/preview":
                target = str(body.get("path") or "")
                folder = resolve_visible_repository_path(root, target.strip("/")).is_dir()
                result = (preview_folder_rename if folder else preview_rename)(root, cfg, target, str(body.get("name") or ""))
            else:
                result = preview_delete(root, cfg, str(body.get("path") or ""), close_gap=body.get("close_gap") is True)
            self._send_json({"ok": True, **result})
        except PermissionError as exc:
            self._send_json({"ok": False, "error": str(exc)}, 403)
        except FileNotFoundError as exc:
            self._send_json({"ok": False, "error": str(exc)}, 404)
        except FileExistsError as exc:
            self._send_json({"ok": False, "error": str(exc)}, 409)
        except (ContextError, ValueError) as exc:
            self._send_json({"ok": False, "error": str(exc)}, 400)
        except OSError as exc:
            self._send_json({"ok": False, "error": str(exc)}, 500)

    def _discuss_state(self) -> Any:
        """The chat history store, when this server has one, for renames to carry."""
        return getattr(getattr(self, "discuss_manager", None), "state", None)

    def _group_runtime(self) -> Any:
        """The Group chat runtime, when this server has one, for renames to carry."""
        return getattr(getattr(self, "discuss_manager", None), "group_runtime", None)

    def _handle_scene_insert(self, path: str) -> None:
        """Preview, add or undo a scene after another one, renumbering what follows."""
        from .scene_order import NeedsNumbering, apply_insert, preview_insert, undo_insert
        try:
            body = self._read_json_limited(64 * 1024)
            root = Path(self.repo_root).resolve()
            cfg = Config.load(root)
            if cfg.longform_index:
                raise ValueError("A Longform book keeps its order in its index; use New scene there.")
            state = self._discuss_state()
            groups = self._group_runtime()
            if path.startswith("/api/scenes/move"):
                from .scene_move import apply_scene_move, preview_scene_move

                raw = body.get("number")
                number = raw if isinstance(raw, int) and not isinstance(raw, bool) else None
                paths = body.get("paths")
                scenes = [str(p) for p in paths] if isinstance(paths, list) and paths else str(body.get("path") or "")
                args = (root, cfg, scenes, str(body.get("target") or ""), number)
                close_gap = body.get("close_gap") is not False
                if path == "/api/scenes/move/preview":
                    self._send_json({"ok": True, **preview_scene_move(*args, close_gap=close_gap)})
                    return
                hashes, mentions = body.get("expected_hashes"), body.get("mentions")
                result = apply_scene_move(
                    *args, close_gap=close_gap,
                    expected_hashes={str(k): str(v) for k, v in hashes.items()} if isinstance(hashes, dict) else None,
                    mentions=[str(m) for m in mentions] if isinstance(mentions, list) else (),
                    discuss_state=state, group_runtime=groups, git=body.get("git") is True,
                )
                self.invalidate("content", tuple(result.pop("changed")))
                self._send_json({"ok": True, **result}, 201)
                return
            if path.startswith("/api/chapters/insert"):
                from .scene_order import apply_chapter_insert, preview_chapter_insert

                args = (root, cfg, str(body.get("after") or ""), str(body.get("name") or ""))
                if path == "/api/chapters/insert/preview":
                    self._send_json({"ok": True, **preview_chapter_insert(*args)})
                    return
                hashes, mentions = body.get("expected_hashes"), body.get("mentions")
                result = apply_chapter_insert(
                    *args,
                    expected_hashes={str(k): str(v) for k, v in hashes.items()} if isinstance(hashes, dict) else None,
                    mentions=[str(m) for m in mentions] if isinstance(mentions, list) else (),
                    discuss_state=state, group_runtime=groups, git=body.get("git") is True,
                )
                self.invalidate("content", tuple(result.pop("changed")))
                self._send_json({"ok": True, **result}, 201)
                return
            if path == "/api/scenes/insert/undo":
                result = undo_insert(root, cfg, str(body.get("undo_id") or ""),
                                     discuss_state=state, group_runtime=groups)
                changed = tuple(result.pop("changed"))
                if ".proseview.yaml" in changed:
                    self.invalidate()
                else:
                    self.invalidate("content", changed)
                self._send_json({"ok": True, **result})
                return
            after, title = str(body.get("after") or ""), str(body.get("title") or "")
            number_chapter = body.get("number_chapter") is True
            number = body.get("number") if isinstance(body.get("number"), int) and not isinstance(body.get("number"), bool) else None
            template = str(body.get("template") or "") or None
            if path == "/api/scenes/insert/preview":
                try:
                    preview = preview_insert(root, cfg, after, title or "Untitled", number_chapter=number_chapter,
                                             number=number, template=template, discuss_state=state,
                                             group_runtime=groups)
                except NeedsNumbering as exc:
                    self._send_json({"ok": True, "needs_numbering": True, "message": str(exc)})
                    return
                self._send_json({"ok": True, **preview})
                return
            hashes = body.get("expected_hashes")
            mentions = body.get("mentions")
            result = apply_insert(
                root, cfg, after, title, number_chapter=number_chapter, number=number, template=template,
                expected_hashes={str(k): str(v) for k, v in hashes.items()} if isinstance(hashes, dict) else None,
                mentions=[str(m) for m in mentions] if isinstance(mentions, list) else (),
                discuss_state=state, group_runtime=groups, git=body.get("git") is True,
            )
            self.invalidate("content", tuple(result.pop("changed")))
            self._send_json({"ok": True, **result}, 201)
        except FileNotFoundError as exc:
            self._send_json({"ok": False, "error": str(exc)}, 404)
        except FileExistsError as exc:
            self._send_json({"ok": False, "error": str(exc)}, 409)
        except RuntimeError as exc:
            self._send_json({"ok": False, "error": str(exc)}, 409)
        except (ContextError, ValueError) as exc:
            self._send_json({"ok": False, "error": str(exc)}, 400)
        except OSError as exc:
            self._send_json({"ok": False, "error": f"Could not add the scene: {exc}"}, 500)

    def _handle_scene_plan(self) -> None:
        """Add an empty, planned scene after another one (Overview cards)."""
        from .scene_plan import plan_scene
        try:
            body = self._read_json_limited(16 * 1024)
            root = Path(self.repo_root).resolve()
            cfg = Config.load(root)
            after, title = str(body.get("after") or ""), str(body.get("title") or "")
            if cfg.longform_index:
                from .longform_edit import create_scene

                result = create_scene(root, cfg, title, after=after, template=str(body.get("template") or "") or None)
            else:
                result = plan_scene(root, cfg, after, title, discuss_state=self._discuss_state(),
                                    group_runtime=self._group_runtime(),
                                    template=str(body.get("template") or "") or None)
            changed = (result.pop("changed", None) or [result["path"]])
            changed = (*changed, cfg.longform_index) if cfg.longform_index else tuple(changed)
            self.invalidate("content", changed)
            self._send_json({"ok": True, **result}, 201)
        except FileNotFoundError as exc:
            self._send_json({"ok": False, "error": str(exc)}, 404)
        except FileExistsError:
            self._send_json({"ok": False, "error": "A file with that name appeared meanwhile; try again"}, 409)
        except RuntimeError as exc:
            self._send_json({"ok": False, "error": str(exc)}, 409)
        except (ContextError, ValueError) as exc:
            self._send_json({"ok": False, "error": str(exc)}, 400)
        except OSError as exc:
            self._send_json({"ok": False, "error": f"Could not add the scene: {exc}"}, 500)

    def _handle_file_reveal(self) -> None:
        """Show a sidebar file or folder in Finder / Explorer / the file manager."""
        try:
            body = self._read_json_limited(16 * 1024)
            root = Path(self.repo_root).resolve()
            target = resolve_visible_repository_path(root, str(body.get("path") or ""))
            if not target.exists():
                raise FileNotFoundError("That file is no longer there.")
            open_in_system(target, reveal=True)
            self._send_json({"ok": True})
        except FileNotFoundError as exc:
            self._send_json({"ok": False, "error": str(exc)}, 404)
        except (ContextError, ValueError) as exc:
            self._send_json({"ok": False, "error": str(exc)}, 400)
        except ExportError:
            self._send_json({"ok": False, "error": "Could not open the folder."}, 500)

    def _handle_add_repo_folder(self) -> None:
        """Add a repository folder to repo_tab.folders in .proseview.yaml."""
        try:
            body = self._read_json_limited(16 * 1024)
            folder = str(body.get("folder") or "").strip().strip("/")
            if not folder:
                raise ContextError("folder name is required")
            root = Path(self.repo_root).resolve()
            candidate = root / folder
            if not candidate.is_dir():
                raise ContextError(f"Folder '{folder}' does not exist on disk")
            if folder.startswith(".") or folder in CONTEXT_SKIP_DIRS:
                raise ContextError(f"Folder '{folder}' cannot be added")
            from .config import add_repo_tab_folder
            folders = add_repo_tab_folder(root, folder)
            self.invalidate("content", (".proseview.yaml",))
            self._send_json({"ok": True, "folder": folder, "folders": folders})
        except ContextError as exc:
            self._send_json({"ok": False, "error": str(exc)}, 400)
        except Exception as exc:
            self._send_json({"ok": False, "error": str(exc)}, 500)

    def _handle_cases_get(self) -> None:
        """List the book's plans, or return one with ``?number=PL-1001``."""
        from . import plans
        query = parse_qs(urlparse(self.path).query)
        root = Path(self.repo_root)
        try:
            number = (query.get("number") or [""])[0]
            if number and (query.get("source") or [""])[0]:
                self._send_json({"ok": True, **plans.get_plan_source(root, number)})
                return
            self._send_json({"ok": True, "plan": plans.get_plan(root, number)} if number
                            else {"ok": True, **plans.list_plans(root)})
        except plans.PlanError as exc:
            self._send_json({"ok": False, "error": str(exc)}, 404 if "not found" in str(exc) else 400)

    def _handle_setup_links(self, path: str) -> None:
        """Setups and payoffs across scenes: read them, run a search, or edit one."""
        from . import setup_links
        root = Path(self.repo_root)
        try:
            if self.command == "GET":
                if path == "/api/setup-links/passages":
                    link_id = (parse_qs(urlparse(self.path).query).get("id") or [""])[0]
                    self._send_json(setup_links.read_passages(root, link_id))
                else:
                    self._send_json(setup_links.get_setup_links(root))
                return
            body = self._read_json_limited()
            if path == "/api/setup-links/run":
                self._send_json(setup_links.start_run(root, body, getattr(self, "discuss_manager", None)))
            elif path == "/api/setup-links/stop":
                setup_links.stop_run(root)
                self._send_json(setup_links.get_setup_links(root))
            elif path == "/api/setup-links/edit":
                self._send_json(setup_links.edit_setup_links(root, body))
            else:
                self._send_json({"ok": False, "error": "unknown action"}, 404)
        except (ContextError, ValueError) as exc:
            self._send_json({"ok": False, "error": str(exc)}, 400)
        except OSError:
            self._send_json({"ok": False, "error": "Could not save the links. Try again."}, 500)

    def _handle_arcs(self, path: str) -> None:
        """Arcs: read them, read an arc's scenes with the agent, or edit one."""
        from . import arcs
        root = Path(self.repo_root)
        try:
            if self.command == "GET":
                if path == "/api/arcs/scene":
                    query = parse_qs(urlparse(self.path).query, keep_blank_values=True)
                    quote = query.get("quote")
                    self._send_json(arcs.read_scene(root, (query.get("arc") or [""])[0], (query.get("path") or [""])[0],
                                                    quote[0] if quote else None))
                else:
                    self._send_json(arcs.get_arcs(root))
                return
            body = self._read_json_limited()
            manager = getattr(self, "discuss_manager", None)
            if path == "/api/arcs/run":
                self._send_json(arcs.start_run(root, body, manager))
            elif path == "/api/arcs/stop":
                arcs.stop_run(root)
                self._send_json(arcs.get_arcs(root))
            elif path == "/api/arcs/edit":
                self._send_json(arcs.edit_arcs(root, body))
            elif path == "/api/arcs/ends":
                self._send_json(arcs.suggest_ends(root, body, manager))
            elif path == "/api/arcs/copy-to-plan":
                from . import plans
                try:
                    result = arcs.copy_to_plan(root, body)
                except plans.PlanError as exc:
                    self._send_json({"ok": False, "error": str(exc)}, 400)
                    return
                self.invalidate("content", (result["plan"]["path"],))
                self._send_json(result)
            else:
                self._send_json({"ok": False, "error": "unknown action"}, 404)
        except (ContextError, ValueError) as exc:
            self._send_json({"ok": False, "error": str(exc)}, 400)
        except RuntimeError as exc:
            self._send_json({"ok": False, "error": str(exc)[:300]}, 502)
        except OSError:
            self._send_json({"ok": False, "error": "Could not save the arcs. Try again."}, 500)

    _PLAN_ACTIONS = {
        "/api/plans/create": "create_plan",
        "/api/plans/save": "save_plan",
        "/api/plans/step": "tick_step",
        "/api/plans/comment": "add_comment",
        "/api/plans/comment/save": "edit_comment",
        "/api/plans/comment/delete": "delete_comment",
        "/api/plans/delete": "delete_plan",
        "/api/plans/source/save": "save_plan_source",
    }

    def _handle_cases_post(self, path: str) -> None:
        from . import plans
        action = self._PLAN_ACTIONS.get(path)
        if action is None:
            self._send_json({"ok": False, "error": "unknown plan action"}, 404)
            return
        try:
            plan = getattr(plans, action)(Path(self.repo_root), self._read_json_limited())
            self.invalidate("content", (plan["path"],))
            self._send_json({"ok": True, "plan": plan})
        except plans.PlanError as exc:
            conflict = "changed since" in str(exc)
            self._send_json({"ok": False, "conflict": conflict, "error": str(exc)}, 409 if conflict else 400)
        except (ContextError, ValueError) as exc:
            self._send_json({"ok": False, "error": str(exc)}, 400)
        except OSError:
            self._send_json({"ok": False, "error": "Could not save the plan. Try again."}, 500)

    #: Proseview's own code as phones have been given it, by file name, already
    #: gzipped. The name carries a hash of the content, so a phone keeps the
    #: file for good and asks again only when Proseview changes.
    _linked_code: dict[str, bytes] = {}

    _LINKED_BLOCKS = (
        ('<style id="proseview-app-css">', "</style>", "css",
         '<link id="proseview-app-css" rel="stylesheet" href="/assets/phone/{name}">'),
        ('<script id="proseview-app">', "</script>", "js",
         '<script id="proseview-app" src="/assets/phone/{name}"></script>'),
    )

    def _link_app_code(self, html: str) -> str:
        """Move the page's inline app code into files the phone can keep."""
        for opening, closing, ext, tag in self._LINKED_BLOCKS:
            start = html.find(opening)
            end = html.find(closing, start)
            if start < 0 or end < 0:
                continue
            code = html[start + len(opening):end].encode("utf-8")
            name = f"app.{_hashlib.sha256(code).hexdigest()[:20]}.{ext}"
            if name not in self._linked_code:
                # Keep a few old versions for a page still loading them.
                for old in list(self._linked_code)[:-6]:
                    self._linked_code.pop(old, None)
                self._linked_code[name] = gzip.compress(code, compresslevel=6)
            html = html[:start] + tag.format(name=name) + html[end + len(closing):]
        return html

    def _handle_linked_code(self) -> None:
        name = urlparse(self.path).path[len("/assets/phone/"):]
        if name not in self._linked_code:
            # Asked for by a page from before a restart: build this version.
            try:
                self._link_app_code(self.get_html())
            except Exception:  # noqa: BLE001 - answered as missing below
                pass
        data = self._linked_code.get(name)
        if data is None:
            self.send_response(404)
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        packed = "gzip" in self.headers.get("Accept-Encoding", "")
        if not packed:
            data = gzip.decompress(data)
        self.send_response(200)
        self.send_header("Content-Type", "text/css; charset=utf-8" if name.endswith(".css")
                         else "application/javascript; charset=utf-8")
        self.send_header("Cache-Control", "private, max-age=31536000, immutable")
        self.send_header("Vary", "Accept-Encoding")
        if packed:
            self.send_header("Content-Encoding", "gzip")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _handle_lazy_asset(self) -> None:
        """Serve ``templates/assets/lazy/*.js|css``: features loaded on first use, kept out of the page."""
        name = urlparse(self.path).path[len("/assets/lazy/"):]
        target = TEMPLATE_DIR / "assets" / "lazy" / name
        types = {".js": "application/javascript; charset=utf-8", ".css": "text/css; charset=utf-8"}
        if "/" in name or ".." in name or target.suffix not in types or not target.is_file():
            self.send_response(404)
            self.end_headers()
            return
        data = target.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", types[target.suffix])
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _handle_note_save(self) -> None:
        """Save a Markdown note edited in the file view (story bible, plans, …)."""
        try:
            body = self._read_json_limited()
            relative = str(body.get("path") or "")
            content = body.get("content")
            if not isinstance(content, str):
                raise ContextError("content must be text")
            try:
                open_mtime = float(body.get("open_mtime"))
            except (TypeError, ValueError) as exc:
                raise ContextError("open_mtime must be a number") from exc
            frontmatter = body.get("frontmatter")
            target, mtime = save_note_content(
                relative, content, open_mtime, self.repo_root, overwrite=bool(body.get("overwrite")),
                frontmatter=frontmatter if isinstance(frontmatter, str) else None,
            )
            if target.resolve() == (Path(self.repo_root).resolve() / ".proseview.yaml").resolve():
                self.invalidate()
            else:
                self.invalidate("content", (relative,))
            self._send_json({"ok": True, "path": relative, "mtime": mtime})
        except _FileConflictError:
            self._send_json({"ok": False, "conflict": True, "error": "The file changed on disk since you opened it"}, 409)
        except PermissionError as exc:
            self._send_json({"ok": False, "error": str(exc)}, 403)
        except FileNotFoundError as exc:
            self._send_json({"ok": False, "error": str(exc)}, 404)
        except (ContextError, ValueError) as exc:
            self._send_json({"ok": False, "error": str(exc)}, 400)
        except OSError as exc:
            self._send_json({"ok": False, "error": f"Could not save: {exc}"}, 500)

    def _handle_bulk_wrapping(self, path: str) -> None:
        from . import bulk_wrapping
        try:
            body = self._read_json_limited()
            root = Path(self.repo_root)
            cfg = Config.load(root)
            action = path.rsplit("/", 1)[-1]
            if action == "catalog":
                result = bulk_wrapping.catalog(root, cfg)
            elif action == "scan":
                result = bulk_wrapping.scan(root, cfg, body.get("paths"), body.get("width", cfg.wrap_width))
            elif action == "apply":
                result = bulk_wrapping.apply(root, cfg, str(body.get("scan_id") or ""), body.get("paths"))
            else:
                result = bulk_wrapping.undo(root, str(body.get("batch_id") or ""))
            touched = [e["repo_path"] for e in result.get("changed", result.get("restored", []))]
            if touched:
                self.invalidate("content", tuple(touched))
            self._send_json(result)
        except PermissionError as exc:
            self._send_json({"ok": False, "error": str(exc)}, 403)
        except ValueError as exc:
            self._send_json({"ok": False, "error": str(exc)}, 400)
        except OSError as exc:
            self._send_json({"ok": False, "error": str(exc)}, 500)

    def _handle_book_replace(self, path: str) -> None:
        """Find and replace across the book: preview, apply, or undo (see replace.py)."""
        from . import replace as book_replace

        try:
            body = self._read_json_limited()
            root = Path(self.repo_root)
            if path == "/api/replace/undo":
                result = book_replace.undo(root, str(body.get("undo_id") or ""))
                touched = list(result["restored"])
            else:
                cfg = Config.load(root)
                opts = book_replace.ReplaceOptions.from_body(body)
                if path == "/api/replace/preview":
                    self._send_json(book_replace.preview(root, cfg, opts))
                    return
                result = book_replace.apply(root, cfg, opts, body.get("selections"))
                touched = [entry["path"] for entry in result["changed"]]
            if touched:
                self.invalidate("content", tuple(touched))
            self._send_json(result)
        except PermissionError as exc:
            self._send_json({"ok": False, "error": str(exc)}, 403)
        except (ContextError, ValueError) as exc:
            self._send_json({"ok": False, "error": str(exc)}, 400)
        except OSError as exc:
            self._send_json({"ok": False, "error": f"Could not replace: {exc}"}, 500)

    @staticmethod
    def _is_loopback_authority(value: str) -> bool:
        try:
            parsed = urlparse(value if "://" in value else f"http://{value}")
        except ValueError:
            return False
        return (parsed.hostname or "").lower() in {"localhost", "127.0.0.1", "::1"}

    def _is_local_request(self) -> bool:
        """Whether Host (and Origin, when sent) name this loopback server.

        The socket only listens on localhost, but that is not a boundary on its
        own: a DNS-rebinding page resolves its own hostname to 127.0.0.1 and
        then talks to us with its origin intact. Pinning Host closes that.
        """
        if self.remote is not None:
            # The phone listener: only the laptop's own Tailscale login.
            allowed = self.remote.gate.allows(self.headers)
            if allowed:
                self.remote.seen()
            return allowed
        host = self.headers.get("Host", "")
        origin = self.headers.get("Origin", "")
        if not self._is_loopback_authority(host):
            return False
        return not origin or self._is_loopback_authority(origin)

    def _contained_abs_path(self, body: dict[str, Any]) -> str | None:
        """Validate a client-supplied ``abs_path`` before we write through it.

        The annotation and save endpoints take an absolute path from the page.
        Resolving it unchecked lets a caller edit any file the user owns, so
        require it to land inside the served repository and to not be reached
        through a symlink.
        """
        raw = str(body.get("abs_path") or "")
        if not raw:
            self._send_json({"ok": False, "error": "missing abs_path"}, 400)
            return None
        root = Path(self.repo_root).resolve()
        candidate = Path(raw)
        resolved = candidate.resolve()
        if not resolved.is_relative_to(root) or candidate.is_symlink():
            self._send_json({"ok": False, "error": "path is outside this repository"}, 403)
            return None
        return str(resolved)

    def _authorize_mutation(self) -> bool:
        """Gate every state-changing request on the per-run session token.

        Without this, any page the user visits can post here: a form with
        ``enctype="text/plain"`` is not preflighted, so the browser sends it
        cross-origin and the side effect lands even though the response is
        unreadable. Requiring a custom header forces a preflight we never
        answer, and the token keeps out anything that cannot read the page or
        ``.proseview/server.json`` (which is how the local CLI authenticates).
        """
        if not self._is_local_request():
            self._send_json({"ok": False, "error": "request must come from this local Proseview server"}, 403)
            return False
        if self.remote is not None and urlparse(self.path).path in LAPTOP_ONLY_PATHS:
            self._send_json({"ok": False, "error": "This only works on the Mac."}, 403)
            return False
        supplied = self.headers.get("X-Proseview-Session", "")
        if not self.session_token or not compare_digest(supplied, self.session_token):
            self._send_json({"ok": False, "error": "Proseview was restarted since this page was opened. Reload the page to continue."}, 403)
            return False
        return True

    def _authorize_event_stream_generation(self) -> bool:
        """Reject EventSource clients rendered by an older server process.

        EventSource reconnects automatically after a server restart. Returning
        204 for an obsolete page session tells the browser to stop reconnecting
        and releases the HTTP/1.1 connection for the replacement dashboard.
        """
        values = parse_qs(
            urlparse(self.path).query, keep_blank_values=True
        ).get("session", [])
        supplied = values[0] if len(values) == 1 else ""
        if self.session_token and compare_digest(supplied, self.session_token):
            return True
        self.send_response(204)
        self.send_header("Cache-Control", "no-cache, no-store")
        self.send_header("Content-Length", "0")
        self.end_headers()
        return False

    def _send_discuss_error(self, exc: Exception) -> None:
        message = str(exc) or exc.__class__.__name__
        if isinstance(exc, (CodexAuthError, AgyAuthError)):
            status = 401
        elif isinstance(
            exc,
            (
                CodexUnavailableError,
                CodexProtocolError,
                ClaudeUnavailableError,
                ClaudeProtocolError,
                AgyUnavailableError,
                AgyProtocolError,
            ),
        ):
            status = 503
        elif isinstance(exc, ContextError):
            status = 409 if any(word in message.lower() for word in ("stale", "already", "not active", "busy")) else 400
            if "queue is full" in message.lower():
                status = 429
            elif "conversation not found" in message.lower():
                status = 404
        else:
            status = 500
        self._send_json({"ok": False, "error": message}, status)

    def _handle_discuss_events(self, conversation_id: str) -> None:
        raw_last = self.headers.get("Last-Event-ID")
        try:
            last_id = int(raw_last) if raw_last not in (None, "") else None
            if last_id is not None and last_id < 0:
                raise ValueError
        except ValueError:
            self._send_json({"ok": False, "error": "Last-Event-ID must be an integer"}, 400)
            return
        try:
            snapshot, replay, subscriber = self.discuss_manager.subscribe(conversation_id, last_id)
        except Exception as exc:
            self._send_discuss_error(exc)
            return
        try:
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-cache, no-store")
            self.send_header("Connection", "keep-alive")
            self.send_header("X-Accel-Buffering", "no")
            self.end_headers()

            def write_event(event_type: str, data: dict[str, Any], event_id: int | None = None) -> None:
                if event_id is not None:
                    self.wfile.write(f"id: {event_id}\n".encode("utf-8"))
                self.wfile.write(f"event: {event_type}\n".encode("utf-8"))
                self.wfile.write(("data: " + json.dumps(data, separators=(",", ":")) + "\n\n").encode("utf-8"))

            if snapshot is not None:
                write_event("snapshot", snapshot, snapshot.get("event_cursor"))
            for event in replay:
                write_event(event.type, event.data, event.id)
            self.wfile.flush()
            while True:
                try:
                    event = subscriber.get(timeout=15)
                    write_event(event.type, event.data, event.id)
                except queue.Empty:
                    self.wfile.write(b": heartbeat\n\n")
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass
        finally:
            self.discuss_manager.unsubscribe(conversation_id, subscriber)

    # Static MIME map for the small set of vendored asset extensions.
    _VENDOR_MIME: dict[str, str] = {
        ".js": "application/javascript; charset=utf-8",
        ".mjs": "application/javascript; charset=utf-8",
        ".css": "text/css; charset=utf-8",
        ".map": "application/json; charset=utf-8",
        ".woff": "font/woff",
        ".woff2": "font/woff2",
    }

    #: Image types this server will hand back. Anything else 404s rather than
    #: being sniffed, so a stray binary cannot be coaxed into executing.
    _ASSET_MIME: dict[str, str] = {
        ".png": "image/png",
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".gif": "image/gif",
        ".webp": "image/webp",
        ".avif": "image/avif",
        ".svg": "image/svg+xml",
        ".ico": "image/x-icon",
    }

    def _handle_repo_asset(self) -> None:
        """Serve an image from inside the served repository at ``/repo-asset/*``.

        Markdown can reference a cover or a diagram sitting next to the prose,
        and nothing else in the app hands back repository bytes, so this is the
        one route that does. It is deliberately narrow:

        - the path must resolve inside the repo, and must not be reached through
          a symlink, matching ``_contained_abs_path``
        - only the image extensions above are served; no sniffing
        - ``default-src 'none'`` means an SVG opened directly cannot fetch or
          execute anything, and ``nosniff`` stops type confusion
        """
        raw = unquote(urlparse(self.path).path[len("/repo-asset/"):])
        if not raw or raw.startswith("/") or ".." in Path(raw).parts:
            self.send_response(404)
            self.end_headers()
            return
        root = Path(self.repo_root).resolve()
        candidate = root / raw
        try:
            resolved = candidate.resolve()
        except OSError:
            self.send_response(404)
            self.end_headers()
            return
        mime = self._ASSET_MIME.get(resolved.suffix.lower())
        if (
            mime is None
            or not resolved.is_relative_to(root)
            or candidate.is_symlink()
            or not resolved.is_file()
        ):
            self.send_response(404)
            self.end_headers()
            return
        try:
            data = resolved.read_bytes()
        except OSError:
            self.send_response(500)
            self.end_headers()
            return
        self.send_response(200)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'")
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(data)

    def _handle_scene_style_thumb(self) -> None:
        """Serve built-in scene illustration style thumbnails at ``/assets/scene-styles/*``."""
        rel = urlparse(self.path).path[len("/assets/scene-styles/"):]
        if not rel or "/" in rel or "\\" in rel or ".." in rel:
            self.send_response(404)
            self.end_headers()
            return
        styles_root = (TEMPLATE_DIR / "assets" / "scene-styles").resolve()
        target = (styles_root / rel).resolve()
        mime = self._ASSET_MIME.get(target.suffix.lower())
        if not mime or not target.is_relative_to(styles_root) or not target.is_file():
            self.send_response(404)
            self.end_headers()
            return
        try:
            data = target.read_bytes()
        except OSError:
            self.send_response(500)
            self.end_headers()
            return
        self.send_response(200)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cache-Control", "public, max-age=3600")
        self.end_headers()
        self.wfile.write(data)

    def _handle_vendor(self) -> None:
        """Serve files under ``proseview/templates/vendor/`` at ``/vendor/*``.

        Lets the dashboard load chart.js, marked, xterm, etc. from the
        same origin instead of jsDelivr, so the page works offline and
        major upstream bumps can't break the dashboard mid-session.
        """
        rel = urlparse(self.path).path[len("/vendor/"):]
        # One nested directory is allowed so the ProseMirror ESM graph can live
        # in vendor/pm/ rather than scattering 36 files beside chart.js. Deeper
        # nesting stays refused, and containment is still enforced below by
        # resolving the path and checking it lands inside vendor/ -- which also
        # rejects a symlink pointing out of the tree.
        if not rel or ".." in rel or rel.count("/") > 1:
            self.send_response(404)
            self.end_headers()
            return
        vendor_root = (TEMPLATE_DIR / "vendor").resolve()
        target = (vendor_root / rel).resolve()
        if not target.is_relative_to(vendor_root) or not target.is_file():
            self.send_response(404)
            self.end_headers()
            return
        try:
            data = target.read_bytes()
        except OSError:
            self.send_response(500)
            self.end_headers()
            return
        ext = target.suffix.lower()
        mime = self._VENDOR_MIME.get(ext, "application/octet-stream")
        self.send_response(200)
        self.send_header("Content-Type", mime)
        # Vendored bytes are immutable per file (filename includes
        # version semantics or is generic; reload busts via path).
        self.send_header("Cache-Control", "public, max-age=86400")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    #: What makes the dashboard installable as its own app in Chrome and Edge:
    #: URL path -> (file under ``templates/app/``, content type).
    _APP_FILES: dict[str, tuple[str, str]] = {
        "/manifest.webmanifest": ("manifest.webmanifest", "application/manifest+json"),
        "/sw.js": ("sw.js", "application/javascript; charset=utf-8"),
        "/app-icon-192.png": ("icon-192.png", "image/png"),
        "/app-icon-512.png": ("icon-512.png", "image/png"),
    }

    def _handle_app_file(self) -> None:
        """Serve the web app manifest, its icons and the service worker.

        The worker has to come from ``/`` so its scope covers the whole page.
        """
        name, mime = self._APP_FILES[self.path]
        data = (TEMPLATE_DIR / "app" / name).read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", mime)
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _handle_diff_take(self, path: str) -> None:
        """Restore selected diff blocks in one write, or undo the restore."""
        try:
            body = self._read_json_limited(64 * 1024)
            root = Path(self.repo_root).resolve()
            with _REVIEW_WRITE_LOCK:
                if path == "/api/diff/undo":
                    undo = str(body.get("undo") or "")
                    record = _REVIEW_UNDO.get(undo)
                    if record is None:
                        raise _FileConflictError()
                    target, before, after = record
                    if (not target.is_relative_to(root) or target.resolve() != target
                            or not target.is_file() or target.read_bytes() != after):
                        raise _FileConflictError()
                    atomic_write_bytes(target, before)
                    _REVIEW_UNDO.pop(undo)
                    result = {"ok": True}
                else:
                    rel = str(body.get("path") or "")
                    history = body.get("source") == "history"
                    batch = "changes" in body
                    requested = _requested_diff_changes(body)
                    view = str(body.get("view") or "")
                    if batch and (body.get("source") != "changes" or view not in ("prose", "raw")):
                        raise ValueError("Select changes from the unstaged diff.")
                    if history:
                        target, other = _history_version(root, Config.load(root), rel, str(body.get("timestamp") or ""))
                    else:
                        if _git_in_progress(root):
                            raise ValueError("Finish the merge or rebase in Git first.")
                        target, other = _git_index_text(root, rel)
                    if other is None or not target.is_file() or target.resolve() != target:
                        raise ValueError("This file has no earlier text to take from.")
                    if batch and target.relative_to(root).as_posix() != rel:
                        raise _FileConflictError()

                    before = target.read_bytes()
                    disk, is_utf8 = decode_repo_bytes(before)
                    if not is_utf8:
                        raise ValueError("Save this file as UTF-8 in your editor before restoring text here.")
                    after_text = take_review_changes(
                        disk, other, disk_is_old=history, view=view,
                        changes=requested, key=str(body.get("key") or ""),
                    )
                    after = encode_repo_edit(before, after_text)
                    if after == before:
                        raise ValueError("The selected text already matches the earlier version.")
                    label = "Before discarding selected changes" if batch else "Before restoring one change"
                    record_file_backup(root, target, before.decode("utf-8"), label)
                    if batch and _git_index_text(root, rel)[1] != other:
                        raise _FileConflictError()
                    if target.resolve() != target or not target.is_file() or target.read_bytes() != before:
                        raise _FileConflictError()
                    atomic_write_bytes(target, after)
                    undo = secrets.token_hex(8)
                    _REVIEW_UNDO[undo] = (target, before, after)
                    while len(_REVIEW_UNDO) > 30:
                        _REVIEW_UNDO.pop(next(iter(_REVIEW_UNDO)))
                    result = {"ok": True, "undo": undo}
                shown = target.relative_to(root).as_posix()
                if "undo" in result:
                    result["path"] = shown
            self.invalidate("content", (shown,))
            self._send_json(result)
        except _FileConflictError:
            self._send_json({"ok": False, "conflict": True,
                             "error": "The file has changed since then, so nothing was replaced."}, 409)
        except (ValueError, PermissionError) as exc:
            self._send_json({"ok": False, "error": str(exc)}, 400)
        except Exception as exc:  # noqa: BLE001
            self._send_json({"ok": False, "error": str(exc)}, 500)

    def _handle_git_post(self, path: str) -> None:
        """Handle lightweight Source Control mutations for the left sidebar."""
        try:
            body_limit = 256 * 1024 if path in {"/api/git/commit-group", "/api/git/discard"} else 64 * 1024
            body = self._read_json_limited(body_limit)
            root = Path(self.repo_root).resolve()
            cfg = Config.load(root)
            if path == "/api/git/stage":
                res = _git_stage(
                    root,
                    paths=body.get("paths") if isinstance(body.get("paths"), list) else None,
                    all_files=bool(body.get("all")),
                )
            elif path in {"/api/git/stage-change", "/api/git/unstage-change"}:
                view = body.get("view")
                if view not in ("prose", "raw"):
                    raise ValueError("Unknown diff view.")
                changes = _requested_diff_changes(body)
                staging = path == "/api/git/stage-change"
                change_index = _git_stage_change if staging else _git_unstage_change
                key_field = "stage_key" if staging else "unstage_key"
                try:
                    res = change_index(
                        root, str(body.get("path") or ""), str(body.get(key_field) or ""),
                        lambda indexed, other: take_review_changes(
                            indexed, other, disk_is_old=staging, view=view, changes=changes, key=str(body.get("key") or ""),
                        ),
                    )
                except _FileConflictError:
                    res = {"ok": False, "conflict": True,
                           "error": "The diff changed. Review the refreshed diff and try again."}
            elif path == "/api/git/unstage":
                res = _git_unstage(
                    root,
                    paths=body.get("paths") if isinstance(body.get("paths"), list) else None,
                    all_files=bool(body.get("all")),
                )
            elif path == "/api/git/discard":
                if "entries" in body:
                    res = _git_discard_paths(root, cfg, body["entries"])
                    changed = tuple(result["path"] for result in res["results"] if result["ok"])
                else:
                    res = _git_discard(root, cfg, str(body.get("path") or ""))
                    changed = (res["path"],) if res.get("ok") else ()
                if changed:
                    self.invalidate("content", changed)
            elif path == "/api/git/commit":
                res = _git_commit(root, cfg, str(body.get("message") or ""), push=bool(body.get("push")))
                if res.get("ok") and res.get("committed"):
                    self.invalidate("content")
            elif path == "/api/git/commit-group":
                raw_paths = body.get("paths")
                res = _git_commit_paths(
                    root,
                    cfg,
                    [str(p) for p in raw_paths] if isinstance(raw_paths, list) else [],
                    str(body.get("message") or ""),
                    staged_only=bool(body.get("staged_only")),
                )
                if res.get("ok") and res.get("committed"):
                    self.invalidate("content")
            elif path == "/api/git/smart-plan":
                dm = getattr(self, "discuss_manager", None)
                if dm is None:
                    self._send_json({"ok": False, "error": "AI features are off."}, 400, cache_control="no-store")
                    return
                agent = str(body.get("agent") or "").strip().lower()
                if not agent:
                    agents = dm.agents()
                    available = [a["id"] for a in agents if a.get("available")]
                    agent = cfg.discuss.agent if cfg.discuss.agent in available else (available[0] if available else "")
                if not agent:
                    self._send_json({"ok": False, "error": "No AI agent is available."}, 400, cache_control="no-store")
                    return
                mode = str(body.get("mode") or "group").strip().lower()
                model = str(body.get("model") or "").strip()
                effort = str(body.get("effort") or "").strip()
                if mode in {"group", "staged"} and self.headers.get("Accept") == "application/x-ndjson":
                    self._stream_git_smart_plan(dm, agent, mode, model, effort)
                    return
                request_id = body.get("client_request_id")

                def publish_progress(stage: str) -> None:
                    self.publish_event({"type": "git:smart-progress", "request_id": request_id, "stage": stage})

                report_progress = (
                    publish_progress
                    if isinstance(request_id, str) and re.fullmatch(r"[A-Za-z0-9-]{1,80}", request_id)
                    else None
                )
                res = dm.plan_smart_commits(agent, mode=mode, model=model, effort=effort, on_progress=report_progress)
            elif path == "/api/git/push":
                res = _git_push(root)
            elif path == "/api/git/fetch":
                res = _git_fetch(root)
            else:
                res = {"ok": False, "error": "Unknown Git action"}
            self._send_json(res, 200, cache_control="no-store")
        except (ContextError, ValueError, PermissionError) as exc:
            self._send_json({"ok": False, "error": str(exc)}, 400, cache_control="no-store")
        except Exception as exc:  # noqa: BLE001
            self._send_json({"ok": False, "error": str(exc)}, 500, cache_control="no-store")

    def _stream_git_smart_plan(
        self, manager: DiscussManager, agent: str, mode: str, model: str, effort: str,
    ) -> None:
        """Send previews only on the authenticated request that started the plan."""
        self.close_connection = True
        try:
            self.send_response(200)
            self.send_header("Content-Type", "application/x-ndjson; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Connection", "close")
            self.send_header("X-Accel-Buffering", "no")
            self.end_headers()
        except OSError:
            return

        lock = threading.Lock()
        connected = True

        def emit(event: dict[str, Any]) -> None:
            nonlocal connected
            with lock:
                if not connected:
                    return
                try:
                    self.wfile.write((json.dumps(event) + "\n").encode("utf-8"))
                    self.wfile.flush()
                except OSError:
                    connected = False  # The user may have canceled the request.

        def preview_group(group: dict[str, Any]) -> None:
            emit({"type": "group", **group})

        try:
            result = manager.plan_smart_commits(
                agent, mode=mode, model=model, effort=effort,
                on_progress=lambda stage: emit({"type": "progress", "stage": stage}),
                on_group=preview_group,
            )
        except Exception as exc:  # noqa: BLE001
            result = {"ok": False, "error": plain_error(str(exc), self.repo_root)}
        emit({"type": "result", "result": result})

    def _handle_repo_file(self) -> None:
        """Return a fresh single-file node so the client can refresh a preview
        without reloading the whole page. Mirrors the shape produced by
        ``proseview.repo._file_node``.
        """
        try:
            qs = parse_qs(urlparse(self.path).query)
            rel = (qs.get("path") or [""])[0]
            if not rel:
                self._send_json({"ok": False, "error": "missing path"}, 400)
                return
            root = Path(self.repo_root).resolve()
            try:
                target = resolve_visible_repository_path(root, rel)
            except ValueError as exc:
                self._send_json({"ok": False, "error": str(exc)}, 403)
                return
            if not target.is_file():
                self._send_json({"ok": False, "error": "not a file"}, 404)
                return
            cfg = Config.load(root)
            preview_max = cfg.repo_tab.preview_max_bytes
            node = _repo_file_node(target, root, preview_max)
            self._send_json({"ok": True, "node": node})
        except Exception as exc:
            self._send_json({"ok": False, "error": str(exc)}, 500)

    # ── Export ───────────────────────────────────────────────────────────────

    #: Files a preview page may load from the book being previewed.
    _PREVIEW_MIME: dict[str, str] = {
        ".xhtml": "application/xhtml+xml; charset=utf-8",
        ".css": "text/css; charset=utf-8",
        ".png": "image/png",
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".gif": "image/gif",
        ".webp": "image/webp",
        ".svg": "image/svg+xml",
    }

    def _send_export_error(self, exc: Exception, status: int = 400) -> None:
        payload: dict[str, Any] = {"ok": False, "error": str(exc)}
        if isinstance(exc, ExportError) and exc.scene:
            payload["scene"] = exc.scene
            payload["scene_path"] = exc.scene + ".md"
        self._send_json(payload, status)

    def _handle_export_get(self, path: str) -> None:
        """Read-only export routes: the outline, job status, previews, files."""
        root = Path(self.repo_root).resolve()
        if path == "/api/export/outline":
            try:
                self._send_json(export_outline(root, Config.load(root)))
            except (ExportError, ValueError) as exc:
                self._send_export_error(exc)
            except Exception as exc:  # noqa: BLE001 -- answer rather than drop the connection
                self._send_json({"ok": False, "error": f"Could not read the book: {exc}"}, 500)
            return
        job_match = re.fullmatch(r"/api/export/jobs/([0-9a-f]{32})", path)
        if job_match:
            job = self.export_jobs.get(job_match.group(1))
            if job is None:
                self._send_json({"ok": False, "error": "No such export"}, 404)
            else:
                self._send_json(job.snapshot())
            return
        preview_match = re.fullmatch(
            r"/api/export/preview/([0-9a-f]{32})/((?:OEBPS|word)/[A-Za-z0-9._/-]+|page-\d{3}\.png)", path,
        )
        if preview_match:
            token, name = preview_match.groups()
            data = self.export_previews.file(token, name)
            mime = self._PREVIEW_MIME.get(Path(name).suffix.lower())
            if data is None or mime is None or ".." in name.split("/"):
                self.send_response(404)
                self.end_headers()
                return
            self.send_response(200)
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("X-Content-Type-Options", "nosniff")
            # A book page is text, styles and images from the same book:
            # nothing in it may run script or reach anywhere else.
            self.send_header(
                "Content-Security-Policy",
                "default-src 'none'; style-src 'self' 'unsafe-inline'; img-src 'self'; frame-ancestors 'self'",
            )
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)
            return
        if path == "/api/export/file":
            query = parse_qs(urlparse(self.path).query)
            try:
                target = exported_file(root, (query.get("path") or [""])[0])
                data = target.read_bytes()
            except (ExportError, OSError):
                self.send_response(404)
                self.end_headers()
                return
            self.send_response(200)
            from .docx import MIME as DOCX_MIME

            kinds = {".pdf": "application/pdf", ".docx": DOCX_MIME}
            self.send_header("Content-Type", kinds.get(target.suffix.lower(), "application/epub+zip"))
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Content-Disposition", f'attachment; filename="{target.name}"')
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)
            return
        self._send_json({"ok": False, "error": "Export endpoint not found"}, 404)

    def _handle_export_post(self, path: str) -> None:
        """Export routes that build, write or open something."""
        root = Path(self.repo_root).resolve()
        try:
            if path == "/api/export/cover":
                body = self._read_json_limited(28 * 1024 * 1024)
                try:
                    data = base64.b64decode(str(body.get("data") or ""), validate=True)
                except ValueError as exc:
                    raise ExportError("The image did not arrive intact; try again.") from exc
                cover = save_cover(root, str(body.get("name") or ""), data)
                self._send_json({"ok": True, "path": cover})
                return
            body = self._read_json_limited(512 * 1024)
            if path == "/api/export/preview":
                self._send_json(build_preview(root, Config.load(root), body, self.export_previews))
            elif path == "/api/export/pdf":
                # The whole PDF, as Export writes it, for the page viewer. A
                # layout chosen in the reader ("remember") becomes Export's.
                if "remember" in body:
                    save_reading_layout(root, Config.load(root), body.get("remember"))
                    body = {key: value for key, value in body.items() if key != "remember"}
                data, facts = self.pdf_pages.build(root, Config.load(root), body)
                self.send_response(200)
                self.send_header("Content-Type", "application/pdf")
                self.send_header("Content-Length", str(len(data)))
                for name, value in facts.items():
                    self.send_header("X-Proseview-" + name.title(), value)
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(data)
            elif path == "/api/export/start":
                job = self.export_jobs.start(root, body)
                self._send_json(job.snapshot(), 202)
            elif path == "/api/export/selections":
                from .export import collect_scene_documents, save_selection

                cfg = Config.load(root)
                name = str(body.get("name") or "").strip()
                if not name:
                    raise ExportError("Give the selection a name.")
                selection = selection_from_request(body, collect_scene_documents(root, cfg))
                if selection is None:
                    raise ExportError("The whole book is always one click away; tick part of it to save a selection.")
                saved = save_selection(root, cfg, selection.__class__(name=name, picks=selection.picks, order=selection.order))
                self._send_json({"ok": True, "name": saved.name, "outline": export_outline(root, Config.load(root))})
            elif path in {"/api/export/open", "/api/export/reveal"}:
                target = exported_file(root, str(body.get("path") or ""))
                open_in_system(target, reveal=path.endswith("reveal"))
                self._send_json({"ok": True})
            else:
                self._send_json({"ok": False, "error": "Export endpoint not found"}, 404)
        except ContextError as exc:
            self._send_json({"ok": False, "error": str(exc)}, 400)
        except (ExportError, ValueError) as exc:
            self._send_export_error(exc)
        except OSError as exc:
            self._send_json({"ok": False, "error": f"Could not do that: {exc}"}, 500)
        except BaseException as exc:  # noqa: BLE001 -- answer rather than drop the connection
            # Anything else (a crash inside Typst arrives as a BaseException)
            # would otherwise close the connection unanswered, and the page
            # could only say "Failed to fetch".
            if isinstance(exc, (KeyboardInterrupt, SystemExit)):
                raise
            self._send_json({
                "ok": False,
                "error": f"Something went wrong while doing that ({exc or exc.__class__.__name__}). "
                         "Please try again; if it happens twice, report it with this message.",
            }, 500)

    def _handle_ai_client(self, body: dict[str, Any]) -> None:
        client_id = str(body.get("client_id") or "").strip()
        if not client_id:
            self._send_json({"ok": False, "error": "missing client_id"}, 400)
            return
        with _ai_lock:
            _ai_clients[client_id] = {
                "client_id": client_id,
                "active_scene": body.get("active_scene") or None,
                "last_seen": datetime.now().isoformat(timespec="seconds"),
            }
        self._send_json({"ok": True, "client_id": client_id})

    def _handle_paragraph_source(self) -> None:
        from .paragraph_source import normalized, replace_paragraph
        try:
            body = self._read_json_limited()
            root = Path(self.repo_root)
            cfg = Config.load(root)
            rel = body.get("path")
            if not isinstance(rel, str) or not rel:
                raise ValueError("A scene path is required")
            target = resolve_scene_write_target(
                str(resolve_manuscript_dir(root, cfg.manuscript_subdir) / rel),
                str(root), cfg.manuscript_subdir,
            )
            require_utf8_file(target)
            opened = body.get("open_mtime")
            if isinstance(opened, bool) or not isinstance(opened, (int, float)) or not math.isfinite(opened):
                raise ValueError("A valid scene revision is required")
            raw = target.read_bytes().decode("utf-8")
            if abs(target.stat().st_mtime - opened) > 0.01:
                raise _FileConflictError("The scene changed on disk. Your paragraph draft is kept; cancel and reopen it to use the latest version.")
            source = normalized(raw)
            _, scene_body = split_frontmatter(source.removeprefix("\ufeff"))
            prose = extract_scene_text(scene_body)
            if body.get("scene_before") != prose:
                raise _FileConflictError("The scene changed on disk. Your paragraph draft is kept; cancel and reopen it to use the latest version.")
            line = body.get("line")
            if isinstance(line, bool) or not isinstance(line, int) or line < 1:
                raise ValueError("A valid paragraph line is required")
            offset = source[:source.rfind(prose)].count("\n") if prose else 0
            result = replace_paragraph(raw, offset + line, body.get("paragraph_before"), body.get("replacement"),
                                       formatting_only=body.get("formatting_only") is True)
            if target.read_bytes() != raw.encode("utf-8"):
                raise _FileConflictError("The scene changed while preparing this save. Your paragraph draft is kept.")
            new_raw = result["content"]
            if new_raw != raw:
                kind = result["kind"]
                label = f"{kind.title()} wrapping" if body.get("formatting_only") else f"{kind.title()} source edit"
                if body.get("undo"):
                    label = f"Undo {kind} change"
                _create_file_backup(target, raw, new_raw, label, str(root))
                if target.read_bytes() != raw.encode("utf-8"):
                    raise _FileConflictError("The scene changed while preparing this save. Your paragraph draft is kept.")
                _atomic_write_text(target, new_raw)
                self.invalidate("content", (target.relative_to(root.resolve()).as_posix(),))
            _, after_body = split_frontmatter(normalized(new_raw).removeprefix("\ufeff"))
            content = extract_scene_text(after_body)
            self._send_json({"ok": True, "content": content, "paragraph": normalized(result["after"]),
                             "mtime": target.stat().st_mtime, "revision": _hashlib.sha256(content.encode("utf-8")).hexdigest()})
        except _FileConflictError as exc:
            self._send_json({"ok": False, "conflict": True, "error": str(exc)}, 409)
        except PermissionError as exc:
            self._send_json({"ok": False, "error": str(exc)}, 403)
        except (ValueError, TypeError, OSError) as exc:
            self._send_json({"ok": False, "error": str(exc)}, 400)

    def _handle_scene_wrapping(self, endpoint: str) -> None:
        from .wrapping import rewrap_markdown, wrapping_equivalent
        try:
            body = self._read_json_limited()
            content = body.get("content")
            if not isinstance(content, str):
                raise ValueError("Markdown content is required")
            cfg = Config.load(Path(self.repo_root))
            if endpoint.endswith("/preview"):
                self._send_json({"ok": True, **rewrap_markdown(content, body.get("width", cfg.wrap_width), reflow_short_lines=True)})
                return
            before = body.get("before")
            if not isinstance(before, str) or not wrapping_equivalent(before, content):
                raise ValueError("Only verified source line wrapping can be applied here")
            target = resolve_scene_write_target(
                str(Path(self.repo_root) / cfg.manuscript_subdir / str(body.get("path") or "")),
                self.repo_root, cfg.manuscript_subdir,
            )
            require_utf8_file(target)
            if abs(target.stat().st_mtime - float(body.get("open_mtime") or 0)) > 0.01:
                raise _FileConflictError("The scene changed on disk. Refresh and preview again.")
            raw = target.read_bytes().decode("utf-8")
            normalized = raw.replace("\r\n", "\n").replace("\r", "\n")
            _, scene_body = split_frontmatter(normalized.removeprefix("\ufeff"))
            prose = extract_scene_text(scene_body)
            if prose.rstrip("\n") != before.rstrip("\n"):
                raise _FileConflictError("The scene changed on disk. Refresh and preview again.")
            endings = set(re.findall(r"\r\n|(?<!\r)\n|\r(?!\n)", raw))
            if len(endings) > 1:
                raise ValueError("This file uses mixed line endings; keep its source formatting in your editor")
            newline = next(iter(endings), "\n")
            offset = normalized.rfind(prose) if prose else len(normalized)
            header_lines = normalized[:offset].count("\n")
            header = "".join(raw.splitlines(keepends=True)[:header_lines])
            suffix = normalized[offset + len(prose):]
            new_raw = header + (content + suffix).replace("\r\n", "\n").replace("\n", newline)
            if not wrapping_equivalent(raw, new_raw):
                raise ValueError("The file's Markdown structure would change; nothing was saved")
            if raw != new_raw:
                _create_file_backup(target, raw, new_raw, "Line wrapping", self.repo_root)
                _atomic_write_text(target, new_raw)
                self.invalidate()
            self._send_json({"ok": True, "content": content, "mtime": target.stat().st_mtime,
                             "revision": _hashlib.sha256(content.encode("utf-8")).hexdigest()})
        except _FileConflictError as exc:
            self._send_json({"ok": False, "error": str(exc), "conflict": True}, 409)
        except PermissionError as exc:
            self._send_json({"ok": False, "error": str(exc)}, 403)
        except (ValueError, TypeError, OSError) as exc:
            self._send_json({"ok": False, "error": str(exc)}, 400)

    def _handle_settings_update(self, body: dict[str, Any]) -> None:
        # Several toolbar preferences may be changed before the first PATCH
        # finishes. Serialize the read/modify/write of the book settings.
        with _settings_lock:
            self._save_settings_update(body)

    def _save_settings_update(self, body: dict[str, Any]) -> None:
        try:
            root = Path(self.repo_root)
            cfg = Config.load(root)
            kwargs = {}
            unset = []
            for k, v in body.items():
                if k in {"wrap_width", "wrap_on_save"}:
                    from .config import _coerce_wrap_on_save, _coerce_wrap_width
                    kwargs[k] = _coerce_wrap_width(v) if k == "wrap_width" else _coerce_wrap_on_save(v)
                elif k in {"source_line_numbers", "source_line_breaks", "source_line_number_style"}:
                    from .config import _coerce_source_bool, _coerce_source_line_number_style
                    kwargs[k] = _coerce_source_line_number_style(v) if k == "source_line_number_style" else _coerce_source_bool(v, k)
                elif k == "comment_syntax":
                    from .config import _coerce_comment_syntax
                    kwargs[k] = _coerce_comment_syntax(v)
                elif k in ["target_words", "daily_target"]:
                    kwargs[k] = int(v)
                elif k == "genre":
                    kwargs[k] = str(v)
                elif k in ["mattr_band", "mtld_band"]:
                    # null puts the band back to its default.
                    if v is None:
                        unset.append(k)
                    else:
                        kwargs[k] = validated_band(k, v)
                elif k == "manuscript_path":
                    kwargs[k] = _validated_manuscript_path(root, v)
                elif k == "label_color":
                    if not isinstance(v, dict):
                        raise ValueError("label_color must be a mapping of label name to color")
                    palette_map = dict(cfg.labels.palette)
                    for lbl_name, raw_color in v.items():
                        clean_name = str(lbl_name or "").strip()
                        if not clean_name:
                            raise ValueError("label name cannot be empty")
                        if raw_color is None or str(raw_color).strip() == "":
                            palette_map.pop(clean_name, None)
                        else:
                            palette_map[clean_name] = normalize_label_color(raw_color, clean_name)
                    kwargs["labels"] = LabelsConfig(palette=tuple(palette_map.items()))
                elif k == "label_add":
                    if not isinstance(v, dict):
                        raise ValueError("label_add must be an object with name and optional color")
                    clean_name = str(v.get("name") or "").strip()
                    if not clean_name or "\n" in clean_name or "\r" in clean_name:
                        raise ValueError("Label name cannot be empty or multi-line")
                    palette_map = dict(cfg.labels.palette)
                    scenes_now = collect_scene_stats(root, cfg, lexical=False)
                    existing_names = set(palette_map) | {s.label for s in scenes_now if s.label}
                    if clean_name in existing_names:
                        raise ValueError(f"Label '{clean_name}' already exists")
                    raw_color = v.get("color")
                    color_val = (
                        normalize_label_color(raw_color, clean_name)
                        if raw_color is not None and str(raw_color).strip()
                        else _next_unused_label_slot(scenes_now, cfg)
                    )
                    palette_map[clean_name] = color_val
                    kwargs["labels"] = LabelsConfig(palette=tuple(palette_map.items()))
                elif k == "label_rename":
                    if not isinstance(v, dict):
                        raise ValueError("label_rename must be an object with old and new")
                    old_name = str(v.get("old") or "").strip()
                    new_name = str(v.get("new") or "").strip()
                    if not old_name or not new_name or "\n" in new_name or "\r" in new_name:
                        raise ValueError("Both old and new single-line label names are required")
                    if old_name != new_name:
                        palette_map = dict(cfg.labels.palette)
                        if old_name in palette_map:
                            old_color = palette_map.pop(old_name)
                            if new_name not in palette_map:
                                palette_map[new_name] = old_color
                            kwargs["labels"] = LabelsConfig(palette=tuple(palette_map.items()))
                        _rewrite_manuscript_label(root, cfg, old_name, new_name)
                elif k == "label_remove":
                    if not isinstance(v, dict):
                        raise ValueError("label_remove must be an object with name")
                    target_name = str(v.get("name") or "").strip()
                    if not target_name:
                        raise ValueError("Label name cannot be empty")
                    palette_map = dict(cfg.labels.palette)
                    if target_name in palette_map:
                        palette_map.pop(target_name, None)
                        kwargs["labels"] = LabelsConfig(palette=tuple(palette_map.items()))
                    _rewrite_manuscript_label(root, cfg, target_name, "")

            # Word variety's presets are genres: one picked saves the genre
            # and no ranges. An MTLD band the book never set follows its
            # genre, so a new genre brings its own band rather than pinning
            # the old one.
            genre = kwargs.get("genre", cfg.genre)
            if "mtld_band" not in kwargs and ("mtld_band" in unset or "mtld_band" not in book_config_keys(root)):
                kwargs["mtld_band"] = GENRE_MTLD_BANDS.get(genre, cfg.mtld_band)
            if "mattr_band" in unset:
                kwargs["mattr_band"] = Config().mattr_band

            new_cfg = cfg.with_overrides(**kwargs)
            new_cfg.save(root, unset=unset)

            self.invalidate()
            _, updated_catalog = resolve_label_catalog(
                collect_scene_stats(root, new_cfg, lexical=False),
                new_cfg,
            )
            self._send_json({
                "ok": True,
                "comment_syntax": new_cfg.comment_syntax,
                "source_settings": {k: getattr(new_cfg, k) for k in ("source_line_numbers", "source_line_number_style", "source_line_breaks", "wrap_width", "wrap_on_save")},
                "lexical_bands": lexical_bands(new_cfg, root),
                "label_catalog": updated_catalog,
            })
        except Exception as exc:
            self._send_json({"ok": False, "error": str(exc)}, 400)

    def _handle_ai_proposal_update(self, proposal_id: str, body: dict[str, Any]) -> None:
        try:
            with _ai_lock:
                prop = _ai_proposals.get(proposal_id)
                if not prop:
                    self._send_json({"ok": False, "error": "proposal not found"}, 404)
                    return
                for key in ("client_id", "message", "quote", "status", "error"):
                    if key in body:
                        prop[key] = body[key]
                if body.get("client_id"):
                    prop.pop("needs_target", None)
                if "range" in body:
                    resolved = _resolve_ai_target(
                        self.repo_root,
                        str(prop["file"]),
                        str(body.get("quote", prop.get("quote", ""))),
                        body["range"],
                    )
                    prop.update(resolved)
                    prop.pop("error", None)
                elif "quote" in body:
                    resolved = _resolve_ai_target(
                        self.repo_root,
                        str(prop["file"]),
                        str(body["quote"]),
                        None,
                    )
                    prop.update(resolved)
                    prop.pop("error", None)
                if "selected_option" in body:
                    prop["selected_option"] = body["selected_option"]
                if "options" in body:
                    prop["options"] = _coerce_options(body["options"])
                prop["updated_at"] = datetime.now().isoformat(timespec="seconds")
                event = _proposal_payload(dict(prop), "updated")
            self.publish_event(event)
            self._send_json({"ok": True, "proposal": event["proposal"]})
        except Exception as exc:
            self._send_json({"ok": False, "error": str(exc)}, 500)

    def _handle_ai_proposal_action(self, proposal_id: str, action: str, body: dict[str, Any]) -> None:
        try:
            with _ai_lock:
                prop = _ai_proposals.get(proposal_id)
                if not prop:
                    self._send_json({"ok": False, "error": "proposal not found"}, 404)
                    return
                if body.get("client_id"):
                    prop["client_id"] = str(body["client_id"])
                if action == "focus":
                    prop["status"] = "focused"
                elif action == "skip":
                    prop["status"] = "skipped"
                elif action == "validate":
                    scene_rel = _normalize_ai_scene_file(self.repo_root, str(prop["file"]))
                    cfg = Config.load(Path(self.repo_root))
                    target = resolve_manuscript_dir(Path(self.repo_root), cfg.manuscript_subdir) / scene_rel
                    expected_mtime = prop.get("source_mtime_ns")
                    if expected_mtime is not None and target.stat().st_mtime_ns != int(expected_mtime):
                        prop["status"] = "stale"
                        self._send_json({"ok": False, "error": "The scene changed after this rewrite was generated. Reselect the passage and try again."}, 409)
                        return
                    # Re-resolving the exact quote proves it still has one safe,
                    # unambiguous target. Managed actions additionally carry a
                    # source mtime, checked above, so no fuzzy retargeting occurs.
                    if prop.get("origin") != "managed_selection_action":
                        _resolve_ai_target(
                            self.repo_root, scene_rel, str(prop.get("quote") or ""), prop.get("range")
                        )
                    self._send_json({"ok": True, "proposal": dict(prop)})
                    return
                elif action == "apply":
                    if prop.get("needs_target") and not prop.get("client_id"):
                        self._send_json({"ok": False, "error": "proposal needs a target browser tab"}, 409)
                        return
                    option_index = int(body.get("option_index", body.get("option", 1))) - 1
                    if option_index < 0 or option_index >= len(prop.get("options", [])):
                        self._send_json({"ok": False, "error": "option index out of range"}, 400)
                        return
                    prop["selected_option"] = option_index
                    prop["status"] = "apply_requested"
                else:
                    self._send_json({"ok": False, "error": "unknown proposal action"}, 400)
                    return
                prop["updated_at"] = datetime.now().isoformat(timespec="seconds")
                event = _proposal_payload(dict(prop), action)
            self.publish_event(event)
            self._send_json({"ok": True, "proposal": event["proposal"]})
        except Exception as exc:
            self._send_json({"ok": False, "error": str(exc)}, 500)

    def do_DELETE(self) -> None:  # noqa: N802
        if not self._authorize_mutation():
            return
        if self._refuse_ai_off():
            return
            
        try:
            from urllib.parse import urlparse, parse_qs
            import shutil
            
            if self.path == "/api/backups":
                backups_dir = Path(self.repo_root).resolve() / ".proseview" / "backups"
                if backups_dir.exists():
                    shutil.rmtree(backups_dir)
                self._send_json({"ok": True})
                return
                
            if self.path.startswith("/api/scene/history"):
                qs = parse_qs(urlparse(self.path).query)
                rel = (qs.get("path") or [""])[0]
                if not rel:
                    self._send_json({"ok": False, "error": "missing path"}, 400)
                    return
                    
                import hashlib
                root = Path(self.repo_root).resolve()
                cfg = Config.load(root)
                scene_path = (resolve_manuscript_dir(root, cfg.manuscript_subdir) / rel).resolve()
                manuscript_root = resolve_manuscript_dir(root, cfg.manuscript_subdir).resolve()
                if not scene_path.is_relative_to(manuscript_root):
                    self._send_json({"ok": False, "error": "path outside manuscript"}, 403)
                    return
                    
                rel_path = scene_path.relative_to(root).as_posix()
                path_hash = hashlib.md5(rel_path.encode("utf-8")).hexdigest()
                backups_dir = root / ".proseview" / "backups" / path_hash
                
                if backups_dir.exists():
                    shutil.rmtree(backups_dir)
                self._send_json({"ok": True})
                return

            if self.path.startswith("/api/scene/beatmap"):
                qs = parse_qs(urlparse(self.path).query)
                rel = (qs.get("path") or [""])[0]
                if not rel:
                    self._send_json({"ok": False, "error": "missing path"}, 400)
                    return
                from .beatmap import delete_cached_beatmap
                deleted = delete_cached_beatmap(Path(self.repo_root), rel)
                self._send_json({"ok": True, "deleted": deleted})
                return
                
            self.send_response(404)
            self.end_headers()
        except Exception as exc:
            self._send_json({"ok": False, "error": str(exc)}, 500)

    def do_GET(self) -> None:  # noqa: N802
        # Reads are not token-gated (a browser navigating here cannot send a
        # custom header), but they must still address us as localhost so a
        # rebound hostname cannot pull scene text or conversation output.
        if not self._is_local_request():
            self._send_json({"ok": False, "error": "request must come from this local Proseview server"}, 403)
            return
        if self._refuse_ai_off():
            return
        discuss_path = urlparse(self.path).path
        if discuss_path == "/api/read-aloud/voices":
            # Kokoro is a local neural model, so it goes with AI; the system
            # voice stays.
            self._send_json(self.speech_service.capabilities(kokoro=ai_enabled()), cache_control="no-store")
            return
        if discuss_path in ("/api/longform/scenes", "/api/longform/outline"):
            from .longform_edit import describe

            root = Path(self.repo_root).resolve()
            cfg = Config.load(root)
            if not cfg.longform_index:
                self._send_json({"ok": False, "error": "Choose a Longform book first."}, 404)
                return
            try:
                data = (build_longform_outline(root, cfg) if discuss_path.endswith("/outline")
                        else describe(root, cfg))
                self._send_json({"ok": True, **data}, cache_control="no-store")
            except (OSError, ValueError) as exc:
                self._send_json({"ok": False, "error": str(exc)}, 400)
            return
        if discuss_path == "/api/books/open":
            if self.remote is not None:
                self._send_json({"ok": False, "error": "Open books from the computer running Proseview."}, 403)
                return
            from .books import available_books

            self._send_json({"ok": True, "current": self.repo_root,
                             "books": [{"name": p.name, "path": str(p)} for p in available_books()]},
                            cache_control="no-store")
            return
        if discuss_path == "/api/book/setup":
            if self.remote is not None:
                self._send_json({"ok": False, "error": "Book setup is available on the computer running Proseview."}, 403)
                return
            from .vaults import candidates

            self._send_json({"ok": True, **candidates(Path(self.repo_root))}, cache_control="no-store")
            return
        if discuss_path == "/api/obsidian/index":
            from .obsidian import build_vault_index, compact_vault_index

            self._send_json({"ok": True, **compact_vault_index(build_vault_index(Path(self.repo_root)))}, cache_control="no-store")
            return
        if discuss_path == "/api/obsidian/backlinks":
            from .obsidian import find_backlinks_and_mentions

            params = parse_qs(urlparse(self.path).query)
            target_path = (params.get("path") or [""])[0]
            try:
                resolved_target = resolve_visible_repository_path(Path(self.repo_root), target_path)
            except (PermissionError, FileNotFoundError, ValueError) as exc:
                self._send_json({"ok": False, "error": str(exc)}, 400)
                return
            rel = resolved_target.relative_to(Path(self.repo_root).resolve()).as_posix()
            cfg = Config.load(Path(self.repo_root))
            items = find_backlinks_and_mentions(
                Path(self.repo_root),
                rel,
                manuscript_subdir=cfg.manuscript_subdir,
                scenes_only=True,
                scene_paths=spine_scene_keys(Path(self.repo_root), cfg),
            )
            self._send_json({"ok": True, "path": rel, "items": items}, cache_control="no-store")
            return
        if self.remote is not None and discuss_path in LAPTOP_ONLY_PATHS:
            self._send_json({"ok": False, "error": "This only works on the Mac."}, 403)
            return
        discuss_match = re.fullmatch(r"/api/discuss/conversations/([^/]+)/(snapshot|events)", discuss_path)
        if discuss_match:
            conversation_id, action = discuss_match.groups()
            if action == "events":
                if not self._authorize_event_stream_generation():
                    return
                self._handle_discuss_events(conversation_id)
            else:
                try:
                    self._send_json({"ok": True, "snapshot": self.discuss_manager.get_snapshot(conversation_id)})
                except Exception as exc:
                    self._send_discuss_error(exc)
            return
        if discuss_path.startswith("/api/export/"):
            self._handle_export_get(discuss_path)
            return
        if discuss_path == "/api/remote":
            session = self.remote_session
            if session is None:
                self._send_json({"ok": False, "error": "remote mode is off"}, 404)
                return
            self._send_json({
                "ok": True, "url": session.identity.url, **session.status(),
                "qr": qr_svg(session.identity.url, label=f"QR code for {session.identity.url}"),
            })
            return
        if discuss_path == "/api/privacy":
            self._send_json({"ok": True, **self.privacy.state()})
            return
        if discuss_path == "/api/session":
            # Settings > Restart polls this with its own token: "current"
            # turns false only once a new run (with a new token) answers,
            # never while the old process is still winding down.
            values = parse_qs(urlparse(self.path).query).get("token", [])
            supplied = values[0] if len(values) == 1 else ""
            current = bool(self.session_token) and compare_digest(supplied, self.session_token)
            self._send_json({"ok": True, "current": current}, cache_control="no-store")
            return
        if discuss_path.startswith("/api/discuss/chat-images/"):
            from .chat_images import image_path
            from .scene_image import detect_image_format
            try:
                target = image_path(Path(self.repo_root), discuss_path.rsplit("/", 1)[-1])
                data = target.read_bytes()
                detected = detect_image_format(data)
                if detected is None:
                    raise ValueError("Invalid chat image.")
            except (ValueError, OSError):
                self.send_error(404, "Chat image not found")
                return
            self.send_response(200)
            self.send_header("Content-Type", detected[1])
            self.send_header("Content-Length", str(len(data)))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Cache-Control", "private, max-age=31536000, immutable")
            self.end_headers()
            self.wfile.write(data)
            return
        if discuss_path == "/api/discuss/beatmap-settings":
            try:
                settings = self.discuss_manager.beatmap_settings()
                self._send_json({"ok": True, "settings": settings})
            except Exception as exc:
                self._send_discuss_error(exc)
            return
        if discuss_path == "/api/discuss/scene-image-settings":
            try:
                settings = self.discuss_manager.scene_image_settings()
                self._send_json({"ok": True, "settings": settings})
            except Exception as exc:
                self._send_discuss_error(exc)
            return
        if discuss_path in ("/api/setup-links", "/api/setup-links/passages"):
            self._handle_setup_links(discuss_path)
            return
        if discuss_path in ("/api/arcs", "/api/arcs/scene"):
            self._handle_arcs(discuss_path)
            return
        if discuss_path == "/api/plans":
            self._handle_cases_get()
            return
        if discuss_path == "/api/discuss/discuss-settings":
            try:
                settings = self.discuss_manager.discuss_settings()
                self._send_json({"ok": True, "settings": settings})
            except Exception as exc:
                self._send_discuss_error(exc)
            return
        if discuss_path == "/events":
            if not self._authorize_event_stream_generation():
                return
            q: queue.Queue[str] = self.subscribe()
            if self.remote is not None:
                # The laptop shows a small dot while a phone is connected.
                self.remote.phone_connected(1)
                self.publish_event({"type": "remote", **self.remote.status()})
            try:
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Cache-Control", "no-cache")
                self.send_header("Connection", "keep-alive")
                self.end_headers()
                self.wfile.write(b"data: connected\n\n")
                self.wfile.flush()
                while True:
                    try:
                        msg = q.get(timeout=15)
                        self.wfile.write(f"data: {msg}\n\n".encode())
                        self.wfile.flush()
                    except queue.Empty:
                        self.wfile.write(b": heartbeat\n\n")
                        self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError, OSError):
                pass
            finally:
                self.unsubscribe(q)
                if self.remote is not None:
                    self.remote.phone_connected(-1)
                    self.publish_event({"type": "remote", **self.remote.status()})
            return
        elif self.path == "/assets/app.js":
            self.send_response(200)
            self.send_header("Content-Type", "application/javascript; charset=utf-8")
            self.send_header("Cache-Control", "no-cache, no-store, must-revalidate")
            self.end_headers()
            
            root = Path(self.repo_root)
            script_path = Path(__file__).parent / "templates" / "assets" / "js"
            scripts = sorted(script_path.glob("*.js"))
            for script in scripts:
                with open(script, "r", encoding="utf-8") as f:
                    self.wfile.write(f.read().encode("utf-8"))
                    self.wfile.write(b"\n")
            return
            
        elif self.path == "/assets/app.css":
            css = _load_app_css().encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/css; charset=utf-8")
            self.send_header("Cache-Control", "no-cache, no-store, must-revalidate")
            self.send_header("Content-Length", str(len(css)))
            self.end_headers()
            self.wfile.write(css)
            return
        if urlparse(self.path).path == "/api/what-changed":
            # Reads and refreshes the daily record, so it is gated like a write.
            if not self._authorize_mutation():
                return
            query = parse_qs(urlparse(self.path).query)
            pick = lambda key, default="": (query.get(key) or [default])[0]  # noqa: E731
            try:
                root = Path(self.repo_root).resolve()
                self._send_json(what_changed(
                    root, Config.load(root), source=pick("source", "record"),
                    period=pick("period", "today"), sha=pick("sha"),
                ))
            except Exception as exc:  # noqa: BLE001
                self._send_json({"ok": False, "error": str(exc)}, 500)
            return
        if urlparse(self.path).path == "/api/git/status":
            if not self._authorize_mutation():
                return
            try:
                root = Path(self.repo_root).resolve()
                self._send_json(_git_status(root, Config.load(root)), cache_control="no-store")
            except Exception as exc:  # noqa: BLE001
                self._send_json({"ok": False, "error": str(exc)}, 500, cache_control="no-store")
            return
        if urlparse(self.path).path == "/api/git/diff":
            if not self._authorize_mutation():
                return
            query = parse_qs(urlparse(self.path).query)
            pick = lambda key, default="": (query.get(key) or [default])[0]  # noqa: E731
            try:
                root = Path(self.repo_root).resolve()
                staged = pick("staged", "0") in {"1", "true", "yes"}
                self._send_json(
                    _git_diff(
                        root,
                        Config.load(root),
                        pick("path"),
                        staged=staged,
                        against_head=pick("against_head") == "1",
                        mode=pick("mode", "inline"),
                        context=pick("context", "changes"),
                        orig_path=pick("orig_path"),
                        render_diff=lambda *args: render_review_diff(pick("path"), *args, raw=pick("raw") == "1"),
                    ),
                    cache_control="no-store",
                )
            except (ValueError, PermissionError) as exc:
                self._send_json({"ok": False, "error": str(exc)}, 400, cache_control="no-store")
            except Exception as exc:  # noqa: BLE001
                self._send_json({"ok": False, "error": str(exc)}, 500, cache_control="no-store")
            return
        if self.path.split("?", 1)[0] == "/analysis.json":
            # ?part=core is everything but the git-history card, quick to
            # build; ?part=revisions is that card. No part is both at once.
            part = (parse_qs(urlparse(self.path).query).get("part") or [""])[0]
            try:
                body = self.get_analysis_json(part) if part in ("core", "revisions") else self.get_analysis_json()
            except Exception as exc:
                self.send_response(500)
                self.end_headers()
                self.wfile.write(str(exc).encode())
                return
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return

        if self.path == "/data.json":
            try:
                root = Path(self.repo_root)
                cfg = Config.load(root)
                scenes = collect_scene_stats(root, cfg)
                data = build_scene_data(scenes, root, cfg)
                body = json.dumps(data).encode("utf-8")
            except Exception as exc:
                self.send_response(500)
                self.end_headers()
                self.wfile.write(str(exc).encode())
                return
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if self.path == "/ai/proposals":
            with _ai_lock:
                proposals = [dict(p) for p in _ai_proposals.values()]
            self._send_json({"ok": True, "proposals": proposals})
            return
        if self.path.startswith("/ai/proposals/"):
            proposal_id = urlparse(self.path).path.rstrip("/").split("/")[-1]
            with _ai_lock:
                prop = _ai_proposals.get(proposal_id)
                if not prop:
                    self._send_json({"ok": False, "error": "proposal not found"}, 404)
                    return
                data = dict(prop)
            self._send_json({"ok": True, "proposal": data})
            return
        if self.path.startswith("/scene-data"):
            try:
                qs = parse_qs(urlparse(self.path).query)
                rel = (qs.get("path") or [""])[0]
                if not rel:
                    self._send_json({"ok": False, "error": "missing path"}, 400)
                    return
                root = Path(self.repo_root)
                cfg = Config.load(root)
                scene_path = (resolve_manuscript_dir(root, cfg.manuscript_subdir) / rel).resolve()
                manuscript_root = resolve_manuscript_dir(root, cfg.manuscript_subdir).resolve()
                if not scene_path.is_relative_to(manuscript_root):
                    self._send_json({"ok": False, "error": "path outside manuscript"}, 403)
                    return
                scenes = collect_scene_stats(root, cfg)
                data = build_scene_data(scenes, root, cfg)
                if rel not in data["contents"]:
                    self._send_json({"ok": False, "error": "scene not found"}, 404)
                    return
                body = json.dumps({
                    "contents": {rel: data["contents"][rel]},
                    "meta": {rel: data["meta"][rel]},
                    "highlightsByPath": {rel: data["highlightsByPath"][rel]},
                }).encode("utf-8")
            except Exception as exc:
                self.send_response(500)
                self.end_headers()
                self.wfile.write(str(exc).encode())
                return
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if self.path.startswith("/api/scene/highlights?"):
            # One scene's highlight marks, fetched when the scene opens.
            rel = (parse_qs(urlparse(self.path).query).get("path") or [""])[0]
            try:
                payload = scene_highlights(Path(self.repo_root), Config.load(Path(self.repo_root)), rel)
            except Exception as exc:
                self._send_json({"ok": False, "error": str(exc)}, 500)
                return
            if payload is None:
                self._send_json({"ok": False, "error": "scene not found"}, 404)
                return
            self._send_json({"ok": True, **payload})
            return
        if self.path.startswith("/api/scene/lexical?"):
            try:
                query = parse_qs(urlparse(self.path).query)
                rel = query.get("path", [""])[0]
                if not rel:
                    self._send_json({"ok": False, "error": "missing path"}, 400)
                    return
                root = Path(self.repo_root)
                cfg = Config.load(root)
                scene_path = (resolve_manuscript_dir(root, cfg.manuscript_subdir) / rel).resolve()
                manuscript_root = resolve_manuscript_dir(root, cfg.manuscript_subdir).resolve()
                if not scene_path.is_relative_to(manuscript_root) or not scene_path.exists():
                    self._send_json({"ok": False, "error": "invalid scene path"}, 403)
                    return
                raw = read_repo_text(scene_path)
                from proseview.scenes import split_frontmatter, extract_scene_text
                _, body = split_frontmatter(raw)
                txt = prose_only(extract_scene_text(body))
                lex = calculate_lexical_stats(txt)
                self._send_json({"ok": True, "mattr": lex.mattr, "mtld": lex.mtld})
            except Exception as exc:
                self._send_json({"ok": False, "error": str(exc)}, 500)
            return
        if discuss_path == "/api/scene/image/status":
            query = parse_qs(urlparse(self.path).query)
            rel = query.get("path", [""])[0]
            if not rel:
                self._send_json({"ok": False, "error": "missing path"}, 400)
                return
            try:
                from .scene_image import get_scene_image_status
                self._send_json(get_scene_image_status(Path(self.repo_root), rel))
            except Exception as exc:
                self._send_json({"ok": False, "error": str(exc)}, 500)
            return
        if discuss_path == "/api/scene/image/preview":
            query = parse_qs(urlparse(self.path).query)
            rel = query.get("path", [""])[0]
            take_id = query.get("take", [""])[0]
            if not rel:
                self.send_response(400)
                self.end_headers()
                return
            from .scene_image import load_preview_image_bytes
            loaded = load_preview_image_bytes(Path(self.repo_root), rel, take_id=take_id)
            if loaded is None:
                self.send_response(404)
                self.end_headers()
                return
            data, mime = loaded
            self.send_response(200)
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy", "default-src 'none'")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)
            return
        if discuss_path == "/api/scene/image/chat":
            query = parse_qs(urlparse(self.path).query)
            img_id = query.get("id", [""])[0]
            if not img_id:
                self.send_response(400)
                self.end_headers()
                return
            from .scene_image import load_chat_image_bytes
            loaded = load_chat_image_bytes(Path(self.repo_root), img_id)
            if loaded is None:
                self.send_response(404)
                self.end_headers()
                return
            data, mime = loaded
            self.send_response(200)
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy", "default-src 'none'")
            self.send_header("Cache-Control", "private, max-age=300")
            self.end_headers()
            self.wfile.write(data)
            return
        if discuss_path == "/api/scene/beatmap/status":
            query = parse_qs(urlparse(self.path).query)
            rel = query.get("path", [""])[0]
            if not rel:
                self._send_json({"ok": False, "error": "missing path"}, 400)
                return
            from .beatmap import get_beatmap_generation_status
            status = get_beatmap_generation_status(Path(self.repo_root), rel)
            self._send_json({"ok": True, "status": status})
            return
        if discuss_path == "/api/reading-room/image":
            from .reading_room import cached_image_path, reading_room_dir
            name = parse_qs(urlparse(self.path).query).get("file", [""])[0]
            img_path = cached_image_path(reading_room_dir(), name)
            if img_path is None:
                self.send_response(404)
                self.end_headers()
                return
            mime = {
                ".jpg": "image/jpeg",
                ".png": "image/png",
                ".webp": "image/webp",
            }.get(img_path.suffix.lower(), "application/octet-stream")
            data = img_path.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy", "default-src 'none'")
            self.send_header("Cache-Control", "private, max-age=86400")
            self.end_headers()
            self.wfile.write(data)
            return
        if discuss_path == "/api/reading-room/writer-image":
            from .reading_room import reading_room_dir
            from .writers import writer_image_path
            name = parse_qs(urlparse(self.path).query).get("file", [""])[0]
            img_path = writer_image_path(Path(self.repo_root), name, cache_dir=reading_room_dir() / "writers")
            if img_path is None:
                self.send_response(404)
                self.end_headers()
                return
            data = img_path.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "image/png" if img_path.suffix == ".png" else "image/jpeg")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy", "default-src 'none'")
            self.send_header("Cache-Control", "private, max-age=86400")
            self.end_headers()
            self.wfile.write(data)
            return
        if discuss_path == "/api/reading-room/issue":
            try:
                from .reading_room import get_issue_state
                from .reentry import _clean_scene_path, select_hero_scene
                query = parse_qs(urlparse(self.path).query)
                req_date = query.get("date", [""])[0]
                root = Path(self.repo_root)
                cfg = Config.load(root)
                privacy_locked = bool(getattr(self, "privacy", None) and self.privacy.state().get("locked"))
                dm = getattr(self, "discuss_manager", None)
                agents = dm.agents() if dm is not None else []
                available = [a["id"] for a in agents if a.get("available")] if dm is not None else None
                hero_path = ""
                try:
                    scenes = sort_scenes(
                        filter_scenes(collect_scene_stats(root, cfg, lexical=False), "all", cfg),
                        "path",
                        False,
                    )
                    if scenes:
                        hero, _ = select_hero_scene(scenes, [], root, cfg, display_scenes=scenes)
                        if hero is not None:
                            hero_path = _clean_scene_path(hero.path, cfg)
                except Exception:
                    hero_path = ""
                payload = get_issue_state(
                    date_str=req_date,
                    locked=privacy_locked,
                    # In a web browser (site/write/, the demo) there are no
                    # threads to build an issue in, and no way to reach the feeds.
                    static=sys.platform == "emscripten",
                    available_agents=available,
                )
                payload["hero_scene"] = hero_path
                payload["can_discuss"] = bool(available and hero_path and not privacy_locked)
                payload["tools_off_discuss"] = bool(any(a.get("available") and a.get("tools_off") for a in agents) and not privacy_locked)
                payload["default_agent"] = cfg.discuss.agent if (available and cfg.discuss.agent in available) else (available[0] if available else "")
                payload["agents"] = [
                    {
                        "id": str(a.get("id") or ""),
                        "label": str(a.get("label") or a.get("id") or "").strip(),
                        "available": bool(a.get("available")),
                    }
                    for a in agents
                ]
                self._send_json(payload, cache_control="no-store")
            except Exception as exc:
                self._send_json({"ok": False, "error": str(exc)}, 500, cache_control="no-store")
            return
        if discuss_path == "/api/reading-room/settings":
            try:
                from .reading_room import settings_payload
                dm = getattr(self, "discuss_manager", None)
                available = [a["id"] for a in dm.agents() if a.get("available")] if dm is not None else None
                self._send_json({"ok": True, **settings_payload(available_agents=available)}, cache_control="no-store")
            except Exception as exc:
                self._send_json({"ok": False, "error": str(exc)}, 500)
            return
        if discuss_path == "/api/reading-room/saved":
            try:
                from .reading_room import load_saved_items
                items = load_saved_items()
                self._send_json({"ok": True, "items": items, "saved_ids": [str(r["id"]) for r in items]})
            except Exception as exc:
                self._send_json({"ok": False, "error": str(exc)}, 500)
            return
        if discuss_path == "/api/reading-room/article":
            try:
                from .reading_room import fetch_reading_room_article
                item_id = parse_qs(urlparse(self.path).query).get("id", [""])[0]
                privacy_locked = bool(getattr(self, "privacy", None) and self.privacy.state().get("locked"))
                status_code, payload = fetch_reading_room_article(item_id, locked=privacy_locked, cache_only=True)
                self._send_json(payload, status_code)
            except Exception as exc:
                self._send_json({"ok": False, "error": str(exc)}, 500)
            return
        if self.path.startswith("/api/reentry?"):
            try:
                query = parse_qs(urlparse(self.path).query)
                rel = query.get("path", [""])[0]
                if not rel:
                    self._send_json({"ok": False, "error": "missing path"}, 400)
                    return
                root = Path(self.repo_root)
                cfg = Config.load(root)
                scenes = sort_scenes(
                    filter_scenes(collect_scene_stats(root, cfg, lexical=False), "all", cfg),
                    "path",
                    False,
                )
                from .reentry import get_cached_reentry_state
                from .generator import _render_reentry_brief_html
                res = get_cached_reentry_state(root, rel, scenes, cfg)
                agents = self.discuss_manager.agents() if getattr(self, "discuss_manager", None) else []
                available = [a["id"] for a in agents if a.get("available")]
                res["agent_available"] = bool(available)
                default_agent = cfg.discuss.agent if cfg.discuss.agent in available else (available[0] if available else "")
                res["default_agent"] = default_agent
                res["agents"] = [
                    {
                        "id": str(a.get("id") or ""),
                        "label": str(a.get("label") or a.get("id") or "").strip(),
                        "available": bool(a.get("available")),
                    }
                    for a in agents
                ]
                if res.get("has_brief") and isinstance(res.get("brief"), dict):
                    res["brief_html"] = _render_reentry_brief_html(res["brief"])
                self._send_json(res)
            except FileNotFoundError:
                # The scene was renamed or moved while the page asked.
                self._send_json({"ok": False, "error": "scene not found"}, 404)
            except Exception as exc:
                self._send_json({"ok": False, "error": str(exc)}, 500)
            return
        if self.path.startswith("/api/scene/beatmap?"):
            try:
                query = parse_qs(urlparse(self.path).query)
                rel = query.get("path", [""])[0]
                if not rel:
                    self._send_json({"ok": False, "error": "missing path"}, 400)
                    return
                from .beatmap import get_scene_beatmap
                res = get_scene_beatmap(Path(self.repo_root), rel)
                self._send_json(res)
            except FileNotFoundError:
                self._send_json({"ok": False, "error": "scene not found"}, 404)
            except Exception as exc:
                self._send_json({"ok": False, "error": str(exc)}, 500)
            return
        if self.path == "/api/backups/stats":
            try:
                backups_dir = Path(self.repo_root).resolve() / ".proseview" / "backups"
                total_size = 0
                if backups_dir.exists():
                    for f in backups_dir.rglob("*"):
                        if f.is_file():
                            total_size += f.stat().st_size
                
                size_mb = total_size / (1024 * 1024)
                self._send_json({"ok": True, "size_bytes": total_size, "formatted": f"{size_mb:.2f} MB"})
            except Exception as exc:
                self._send_json({"ok": False, "error": str(exc)}, 500)
            return

        if self.path.startswith("/api/scene/history/diff?"):
            try:
                qs = parse_qs(urlparse(self.path).query)
                rel = (qs.get("path") or [""])[0]
                ts = (qs.get("timestamp") or [""])[0]
                if not rel or not ts:
                    self._send_json({"ok": False, "error": "missing path or timestamp"}, 400)
                    return
                    
                root = Path(self.repo_root).resolve()
                cfg = Config.load(root)
                scene_path = resolve_history_target(root, cfg, rel)
                backup_file = backup_dir_for(root, scene_path.relative_to(root).as_posix()) / f"{ts}.json"
                
                if not backup_file.exists():
                    self._send_json({"ok": False, "error": "Backup not found"}, 404)
                    return
                
                with backup_file.open("r", encoding="utf-8") as f:
                    meta = json.load(f)
                
                mode = (qs.get("mode") or ["inline"])[0]
                context_mode = (qs.get("context") or ["changes"])[0]
                show_full = (context_mode == "full")
                old_raw = read_repo_text(scene_path)
                new_raw = meta["content"]
                
                raw = (qs.get("raw") or [""])[0] == "1"
                self._send_json({"ok": True, **render_review_diff(rel, old_raw, new_raw, mode, show_full, raw)})
            except Exception as exc:
                self._send_json({"ok": False, "error": str(exc)}, 500)
            return

        if self.path.startswith("/api/scene/history?"):
            try:
                qs = parse_qs(urlparse(self.path).query)
                rel = (qs.get("path") or [""])[0]
                if not rel:
                    self._send_json({"ok": False, "error": "missing path"}, 400)
                    return
                    
                root = Path(self.repo_root).resolve()
                cfg = Config.load(root)
                scene_path = resolve_history_target(root, cfg, rel)
                backups_dir = backup_dir_for(root, scene_path.relative_to(root).as_posix())
                
                backups = []
                if backups_dir.exists():
                    for f in backups_dir.glob("*.json"):
                        try:
                            with f.open("r", encoding="utf-8") as bf:
                                meta = json.load(bf)
                                backups.append({
                                    "timestamp": meta["timestamp"],
                                    "file_ts": f.stem,
                                    "source": meta["source"],
                                    "word_count": meta["word_count"],
                                    "diff_summary": meta["diff_summary"]
                                })
                        except Exception:
                            pass
                
                backups.sort(key=lambda x: x["timestamp"], reverse=True)
                
                import subprocess
                git_ignored = False
                is_git_repo = False
                try:
                    res_repo = subprocess.run(
                        ["git", "rev-parse", "--is-inside-work-tree"],
                        cwd=root, capture_output=True, text=True, encoding="utf-8"
                    )
                    if res_repo.returncode == 0 and res_repo.stdout.strip() == "true":
                        is_git_repo = True
                        res_ignore = subprocess.run(
                            ["git", "check-ignore", "-q", ".proseview/backups/"],
                            cwd=root, capture_output=True
                        )
                        if res_ignore.returncode == 0:
                            git_ignored = True
                except Exception:
                    pass
                
                self._send_json({"ok": True, "history": backups, "git_ignored": git_ignored, "is_git_repo": is_git_repo})
            except Exception as exc:
                self._send_json({"ok": False, "error": str(exc)}, 500)
            return

        if self.path.startswith("/repo-file"):
            self._handle_repo_file()
            return
        if self.path.startswith("/app.css"):
            try:
                # cache_clear() is called by the asset watcher when CSS changes,
                # so this returns the current on-disk content.
                css = _load_app_css().encode("utf-8")
            except Exception as exc:
                self.send_response(500)
                self.end_headers()
                self.wfile.write(str(exc).encode())
                return
            self.send_response(200)
            self.send_header("Content-Type", "text/css; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(css)))
            self.end_headers()
            self.wfile.write(css)
            return
        if self.path.startswith("/assets/scene-styles/"):
            self._handle_scene_style_thumb()
            return
        if self.path.startswith("/assets/lazy/"):
            self._handle_lazy_asset()
            return
        if self.path.startswith("/assets/phone/"):
            self._handle_linked_code()
            return
        if self.path.startswith("/vendor/"):
            self._handle_vendor()
            return
        if self.path.startswith("/repo-asset/"):
            self._handle_repo_asset()
            return
        if self.path in self._APP_FILES:
            self._handle_app_file()
            return
        if self.path not in ("/", "/index.html"):
            self.send_response(404)
            self.end_headers()
            return
        try:
            html = self.get_html()
            privacy = self.privacy.state()
            if privacy["locked"]:
                # Covered before first paint, so a reload shows no prose.
                mark = ' data-privacy-password="1"' if privacy["password"] else ""
                html = html.replace("<html ", f'<html data-privacy="locked"{mark} ', 1)
            if self.remote is not None:
                html = html.replace("<html ", '<html data-remote="phone" ', 1)
            if self.remote_session is not None:
                status = self.remote_session.status()
                seen = "" if status["last_seen"] is None else str(int(status["last_seen"] * 1000))
                attrs = (f'data-remote-url="{html_escape(self.remote_session.identity.url)}" '
                         f'data-remote-phones="{status["phones"]}" data-remote-last-seen="{seen}"')
                html = html.replace("<html ", f"<html {attrs} ", 1)
            if self.remote is not None:
                html = self._link_app_code(html)
            html = html.encode("utf-8")
        except Exception as exc:
            self.send_response(500)
            self.end_headers()
            self.wfile.write(str(exc).encode())
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        if self.remote is not None and "gzip" in self.headers.get("Accept-Encoding", ""):
            # The whole book is in the page: megabytes that a phone waits
            # for on every refresh. The laptop reads it from its own disk.
            html = gzip.compress(html, compresslevel=5)
            self.send_header("Content-Encoding", "gzip")
            self.send_header("Vary", "Accept-Encoding")
        self.send_header("Content-Length", str(len(html)))
        self.end_headers()
        self.wfile.write(html)

    #: Set by :func:`serve`; ``None`` where the server cannot restart itself
    #: (the in-browser try-it page, tests).
    request_restart: Callable[[], None] | None = None
    request_book_switch: Callable[[Path], None] | None = None

    def _handle_restart(self) -> None:
        """Settings > Restart Proseview: start this server again in place.

        Refused while an agent is working, so no reply is cut off. Unsaved
        edits live only in the page, which checks them before asking.
        """
        restart = type(self).request_restart
        if restart is None:
            self._send_json({"ok": False, "error": "Restarting is not available here."}, 404)
            return
        # Only agent work is waited for. Saves write files atomically, and the
        # page checks its unsaved edits before asking to restart.
        if self.discuss_manager.any_busy():
            self._send_json({"ok": False, "error": "An agent is still working. Wait for it to finish or stop it, then restart."}, 409)
            return
        self._send_json({"ok": True})
        restart()

    def do_PATCH(self) -> None:  # noqa: N802
        if not self._authorize_mutation():
            return
        if self._refuse_ai_off():
            return
        length = int(self.headers.get("Content-Length", 0))
        try:
            body = json.loads(self.rfile.read(length) or b"{}")
        except Exception as exc:
            self._send_json({"ok": False, "error": f"Bad JSON: {exc}"}, 400)
            return
        path = urlparse(self.path).path
        if path.startswith("/api/settings"):
            self._handle_settings_update(body)
            return
        if path.startswith("/ai/proposals/"):
            proposal_id = path.rstrip("/").split("/")[-1]
            self._handle_ai_proposal_update(proposal_id, body)
            return
        self.send_response(404)
        self.end_headers()

    def do_POST(self) -> None:  # noqa: N802
        path = urlparse(self.path).path
        if not self._authorize_mutation():
            return
        if self._refuse_ai_off():
            return
        if path in {"/api/longform/edit", "/api/longform/quit-check"}:
            from .longform import read_draft
            from .longform_edit import IndexConflict, describe, edit_index, obsidian_running

            try:
                root = Path(self.repo_root).resolve()
                cfg = Config.load(root)
                body = self._read_json_limited(16 * 1024)
                if not cfg.longform_index:
                    raise ValueError("Choose a Longform book first.")
                if path.endswith("/quit-check"):
                    draft = read_draft(root, cfg.longform_index)
                    target = resolve_visible_repository_path(root, str(body.get("path") or ""))
                    indexed = target.parent == draft.folder and target.suffix == ".md" and any(
                        target.stem == name for name, _ in draft.order()
                    )
                    status = obsidian_running() if indexed else False
                    self._send_json({"ok": True, "running": status, "requires_quit": status is not False,
                                     "revision": describe(root, cfg)["revision"] if indexed else ""})
                else:
                    edit_index(root, cfg, str(body.get("operation") or ""), str(body.get("name") or ""),
                               str(body.get("after") or ""), str(body.get("revision") or ""))
                    self.invalidate("content", (cfg.longform_index,))
                    self._send_json({"ok": True})
            except IndexConflict as exc:
                self._send_json({"ok": False, "error": str(exc)}, 409)
            except (OSError, ValueError) as exc:
                self._send_json({"ok": False, "error": str(exc)}, 400)
            return
        if path == "/api/books/open":
            switch = type(self).request_book_switch
            if self.remote is not None or switch is None:
                self._send_json({"ok": False, "error": "Open books from the computer running Proseview."}, 403)
                return
            if self.discuss_manager.any_busy():
                self._send_json({"ok": False, "error": "Wait for the active conversation to finish."}, 409)
                return
            from .books import remember_book, select_book

            try:
                body = self._read_json_limited(8192)
                selected = select_book(str(body.get("path") or ""))
            except (ValueError, OSError) as exc:
                self._send_json({"ok": False, "error": str(exc)}, 400)
                return
            if selected is None:
                self._send_json({"ok": True, "cancelled": True})
            else:
                remember_book(selected)
                self._send_json({"ok": True, "path": str(selected)})
                if selected != Path(self.repo_root).resolve():
                    switch(selected)
            return
        if path in {"/api/book/setup/preview", "/api/book/setup/save", "/api/book/setup/share"}:
            if self.remote is not None:
                self._send_json({"ok": False, "error": "Book setup is available on the computer running Proseview."}, 403)
                return
            from .vaults import preview, save_choice

            try:
                root = Path(self.repo_root)
                body = self._read_json_limited(16 * 1024)
                if path.endswith("/preview"):
                    self._send_json({"ok": True, **preview(root, body)})
                else:
                    with _settings_lock:
                        save_choice(root, body, share=path.endswith("/share"))
                    self.invalidate()
                    self._send_json({"ok": True})
            except (OSError, ValueError) as exc:
                self._send_json({"ok": False, "error": str(exc)}, 400)
            return
        if path == "/api/app-settings":
            self._handle_app_settings()
            return
        if path in {"/api/read-aloud/audio", "/api/read-aloud/cancel"}:
            self._handle_speech_post(path)
            return
        if path == "/api/discuss/chat-images":
            from .chat_images import store_image
            try:
                body = self._read_json_limited(8 * 1024 * 1024)
                image = store_image(Path(self.repo_root), body.get("data"), body.get("name"))
                self._send_json({"ok": True, "image": image})
            except ValueError as exc:
                self._send_json({"ok": False, "error": str(exc)}, 400)
            except OSError:
                self._send_json({"ok": False, "error": "Could not save the image. Try again."}, 500)
            return
        if path == "/api/restart":
            self._handle_restart()
            return
        if path == "/api/scene/paragraph/write":
            self._handle_paragraph_source()
            return
        if path in {"/api/scene/wrapping/preview", "/api/scene/wrapping/write"}:
            self._handle_scene_wrapping(path)
            return
        if path in {"/api/scenes/wrapping/catalog", "/api/scenes/wrapping/scan", "/api/scenes/wrapping/apply", "/api/scenes/wrapping/undo"}:
            self._handle_bulk_wrapping(path)
            return
        if path in {"/api/files/create", "/api/files/rename", "/api/files/delete"}:
            self._handle_file_mutation(path)
            return
        if path in {"/api/files/rename/preview", "/api/files/delete/preview"}:
            self._handle_file_dialog_preview(path)
            return
        if path == "/api/obsidian/rename-plan":
            self._handle_obsidian_rename_plan()
            return
        if path == "/api/scenes/plan":
            self._handle_scene_plan()
            return
        if path in {"/api/scenes/insert/preview", "/api/scenes/insert", "/api/scenes/insert/undo",
                    "/api/chapters/insert/preview", "/api/chapters/insert",
                    "/api/scenes/move/preview", "/api/scenes/move"}:
            self._handle_scene_insert(path)
            return
        if path == "/api/files/add-folder":
            self._handle_add_repo_folder()
            return
        if path.startswith("/api/setup-links/"):
            self._handle_setup_links(path)
            return
        if path.startswith("/api/arcs/"):
            self._handle_arcs(path)
            return
        if path.startswith("/api/plans/"):
            self._handle_cases_post(path)
            return
        if path == "/api/files/save":
            self._handle_note_save()
            return
        if path in {"/api/diff/take", "/api/diff/undo"}:
            self._handle_diff_take(path)
            return
        if path in {
            "/api/git/stage", "/api/git/stage-change", "/api/git/unstage", "/api/git/unstage-change",
            "/api/git/discard", "/api/git/commit",
            "/api/git/commit-group", "/api/git/smart-plan", "/api/git/push", "/api/git/fetch",
        }:
            self._handle_git_post(path)
            return
        if path in {"/api/replace/preview", "/api/replace/apply", "/api/replace/undo"}:
            self._handle_book_replace(path)
            return
        if path == "/api/files/reveal":
            self._handle_file_reveal()
            return
        if path in {"/api/privacy/lock", "/api/privacy/unlock", "/api/privacy/password", "/api/privacy/idle",
                    "/api/privacy/activity"}:
            self._handle_privacy(path)
            return
        if path.startswith("/api/export/"):
            self._handle_export_post(path)
            return
        if path == "/api/scene/image/generate":
            try:
                body = self._read_json_limited()
                rel = str(body.get("path") or body.get("scene_path") or "").strip()
                if not rel:
                    self._send_json({"ok": False, "error": "missing path"}, 400)
                    return
                agent = str(body.get("agent") or "").strip().lower()
                model = str(body.get("model") or "").strip()
                style_id = str(body.get("style_id") or "").strip().lower()
                style_text = str(body.get("style_text") or "").strip()
                aspect_ratio = str(body.get("aspect_ratio") or "").strip()
                note = str(body.get("note") or "").strip()
                refine = bool(body.get("refine"))
                if body.get("sync"):
                    from .scene_image import generate_scene_image
                    res = generate_scene_image(
                        Path(self.repo_root),
                        rel,
                        agent=agent,
                        model=model,
                        style_id=style_id,
                        style_text=style_text,
                        aspect_ratio=aspect_ratio,
                        note=note,
                        refine=refine,
                        discuss_manager=getattr(self, "discuss_manager", None),
                    )
                else:
                    from .scene_image import start_scene_image_job
                    res = start_scene_image_job(
                        Path(self.repo_root),
                        rel,
                        agent=agent,
                        model=model,
                        style_id=style_id,
                        style_text=style_text,
                        aspect_ratio=aspect_ratio,
                        note=note,
                        refine=refine,
                        discuss_manager=getattr(self, "discuss_manager", None),
                    )
                self._send_json(res)
            except FileNotFoundError:
                self._send_json({"ok": False, "error": "scene not found"}, 404)
            except ValueError as exc:
                self._send_json({"ok": False, "error": str(exc)}, 400)
            except Exception as exc:
                self._send_json({"ok": False, "error": str(exc)}, 500)
            return
        if path == "/api/scene/image/cancel":
            try:
                body = self._read_json_limited()
                rel = str(body.get("path") or body.get("scene_path") or "").strip()
                if not rel:
                    self._send_json({"ok": False, "error": "missing path"}, 400)
                    return
                from .scene_image import cancel_scene_image_job
                self._send_json(cancel_scene_image_job(Path(self.repo_root), rel))
            except Exception as exc:
                self._send_json({"ok": False, "error": str(exc)}, 500)
            return
        if path == "/api/scene/image/insert":
            try:
                body = self._read_json_limited()
                rel = str(body.get("path") or body.get("scene_path") or "").strip()
                if not rel:
                    self._send_json({"ok": False, "error": "missing path"}, 400)
                    return
                from .scene_image import insert_scene_image
                res = insert_scene_image(
                    Path(self.repo_root),
                    rel,
                    chat_image_id=str(body.get("chat_image_id") or "").strip(),
                    take_id=str(body.get("take_id") or "").strip(),
                    alt=str(body.get("alt") or "").strip(),
                    replace_existing=bool(body.get("replace_existing", True)),
                )
                self.invalidate()
                self._send_json(res)
            except FileNotFoundError as exc:
                self._send_json({"ok": False, "error": str(exc)}, 404)
            except ValueError as exc:
                self._send_json({"ok": False, "error": str(exc)}, 400)
            except Exception as exc:
                self._send_json({"ok": False, "error": str(exc)}, 500)
            return
        if path == "/api/scene/image/remove":
            try:
                body = self._read_json_limited()
                rel = str(body.get("path") or body.get("scene_path") or "").strip()
                if not rel:
                    self._send_json({"ok": False, "error": "missing path"}, 400)
                    return
                from .scene_image import remove_scene_image_from_scene
                res = remove_scene_image_from_scene(Path(self.repo_root), rel)
                self.invalidate()
                self._send_json(res)
            except FileNotFoundError:
                self._send_json({"ok": False, "error": "scene not found"}, 404)
            except Exception as exc:
                self._send_json({"ok": False, "error": str(exc)}, 500)
            return
        if path == "/api/scene/image/dismiss":
            try:
                body = self._read_json_limited()
                rel = str(body.get("path") or body.get("scene_path") or "").strip()
                if not rel:
                    self._send_json({"ok": False, "error": "missing path"}, 400)
                    return
                from .scene_image import dismiss_scene_image_preview
                dismissed = dismiss_scene_image_preview(Path(self.repo_root), rel)
                self._send_json({"ok": True, "dismissed": dismissed})
            except Exception as exc:
                self._send_json({"ok": False, "error": str(exc)}, 500)
            return
        if path == "/api/scene/image/select":
            try:
                body = self._read_json_limited()
                rel = str(body.get("path") or body.get("scene_path") or "").strip()
                take_id = str(body.get("take_id") or "").strip()
                if not rel or not take_id:
                    self._send_json({"ok": False, "error": "missing path or take_id"}, 400)
                    return
                from .scene_image import select_scene_image_take
                self._send_json(select_scene_image_take(Path(self.repo_root), rel, take_id))
            except FileNotFoundError as exc:
                self._send_json({"ok": False, "error": str(exc)}, 404)
            except Exception as exc:
                self._send_json({"ok": False, "error": str(exc)}, 500)
            return
        if path == "/api/scene/image/promote":
            try:
                body = self._read_json_limited()
                rel = str(body.get("path") or body.get("scene_path") or "").strip()
                chat_image_id = str(body.get("chat_image_id") or body.get("image_id") or "").strip()
                if not rel or not chat_image_id:
                    self._send_json({"ok": False, "error": "missing path or chat_image_id"}, 400)
                    return
                from .scene_image import promote_chat_image_to_preview
                res = promote_chat_image_to_preview(Path(self.repo_root), rel, chat_image_id)
                self._send_json(res)
            except FileNotFoundError as exc:
                self._send_json({"ok": False, "error": str(exc)}, 404)
            except Exception as exc:
                self._send_json({"ok": False, "error": str(exc)}, 500)
            return
        if path == "/api/reading-room/forums":
            try:
                from .reading_room import refresh_forums
                privacy_locked = bool(getattr(self, "privacy", None) and self.privacy.state().get("locked"))
                raw_len = int(self.headers.get("Content-Length", "0") or "0")
                body = self._read_json_limited() if raw_len > 0 else {}
                sort_val = body.get("forum_sort") if isinstance(body, dict) and "forum_sort" in body else (body.get("sort") if isinstance(body, dict) else None)
                status_code, payload = refresh_forums(
                    sort_mode=str(sort_val) if sort_val is not None else None,
                    source=str(body["source"]) if isinstance(body, dict) and "source" in body else None,
                    locked=privacy_locked,
                    static=False,
                )
                self._send_json(payload, status_code, cache_control="no-store")
            except ValueError as exc:
                self._send_json({"ok": False, "error": str(exc)}, 400, cache_control="no-store")
            except Exception as exc:
                self._send_json({"ok": False, "error": str(exc)}, 500, cache_control="no-store")
            return
        if path == "/api/reading-room/refresh":
            try:
                from .reading_room import request_refresh
                privacy_locked = bool(getattr(self, "privacy", None) and self.privacy.state().get("locked"))
                dm = getattr(self, "discuss_manager", None)
                available = [a["id"] for a in dm.agents() if a.get("available")] if dm is not None else None
                raw_len = int(self.headers.get("Content-Length", "0") or "0")
                body = self._read_json_limited() if raw_len > 0 else {}
                force_refresh = bool(isinstance(body, dict) and body.get("force"))
                status_code, payload = request_refresh(
                    locked=privacy_locked,
                    static=False,
                    available_agents=available,
                    force=force_refresh,
                )
                self._send_json(payload, status_code, cache_control="no-store")
            except Exception as exc:
                self._send_json({"ok": False, "error": str(exc)}, 500)
            return
        if path == "/api/reading-room/craft-example":
            try:
                if getattr(self, "privacy", None) and self.privacy.state().get("locked"):
                    self._send_json({"ok": False, "error": "Locked behind privacy screen."}, 423)
                    return
                body = self._read_json_limited()
                from .craft import generate_craft_example

                res = generate_craft_example(
                    Path(self.repo_root),
                    guide_id=str(body.get("guide_id") or "").strip(),
                    lane_id=str(body.get("lane_id") or "").strip(),
                    style=str(body.get("style") or "default").strip().lower(),
                    scene_path=str(body.get("scene_path") or "").strip(),
                    agent=str(body.get("agent") or "").strip().lower(),
                    model=str(body.get("model") or "").strip(),
                    effort=str(body.get("effort") or "").strip().lower(),
                    previous=body.get("previous") if isinstance(body.get("previous"), list) else None,
                    discuss_manager=getattr(self, "discuss_manager", None),
                )
                self._send_json(res)
            except FileNotFoundError as exc:
                self._send_json({"ok": False, "error": str(exc)}, 404)
            except ValueError as exc:
                self._send_json({"ok": False, "error": str(exc)}, 400)
            except Exception as exc:
                self._send_json({"ok": False, "error": str(exc)}, 500)
            return
        if path == "/api/reading-room/settings":
            try:
                from .reading_room import save_settings, settings_payload
                body = self._read_json_limited()
                save_settings(body if isinstance(body, dict) else {})
                dm = getattr(self, "discuss_manager", None)
                available = [a["id"] for a in dm.agents() if a.get("available")] if dm is not None else None
                self._send_json({"ok": True, **settings_payload(available_agents=available)})
            except ValueError as exc:
                self._send_json({"ok": False, "error": str(exc)}, 400)
            except Exception as exc:
                self._send_json({"ok": False, "error": str(exc)}, 500)
            return
        if path == "/api/reading-room/article":
            try:
                from .reading_room import fetch_reading_room_article
                body = self._read_json_limited()
                item_id = str((body or {}).get("id") or "").strip() if isinstance(body, dict) else ""
                privacy_locked = bool(getattr(self, "privacy", None) and self.privacy.state().get("locked"))
                status_code, payload = fetch_reading_room_article(item_id, locked=privacy_locked, cache_only=False)
                self._send_json(payload, status_code)
            except Exception as exc:
                self._send_json({"ok": False, "error": str(exc)}, 500)
            return
        if path == "/api/reading-room/saved":
            try:
                from .reading_room import toggle_saved_item
                body = self._read_json_limited()
                item_id = str((body or {}).get("id") or "").strip() if isinstance(body, dict) else ""
                want = body.get("saved") if isinstance(body, dict) and "saved" in body else None
                res = toggle_saved_item(item_id, save=want)
                self._send_json(res)
            except ValueError as exc:
                self._send_json({"ok": False, "error": str(exc)}, 400)
            except Exception as exc:
                self._send_json({"ok": False, "error": str(exc)}, 500)
            return
        if path == "/api/reentry/generate":
            try:
                body = self._read_json_limited()
                rel = str(body.get("path") or body.get("scene_path") or "").strip()
                if not rel:
                    self._send_json({"ok": False, "error": "missing path"}, 400)
                    return
                if body.get("background") and getattr(self, "privacy", None) and self.privacy.state().get("locked"):
                    self._send_json({"ok": False, "skipped": True, "reason": "privacy_locked"})
                    return
                root = Path(self.repo_root)
                cfg = Config.load(root)
                dm = getattr(self, "discuss_manager", None)
                agent = str(body.get("agent") or "").strip().lower()
                if not agent and dm is not None:
                    agents = dm.agents()
                    available = [a["id"] for a in agents if a.get("available")]
                    agent = cfg.discuss.agent if cfg.discuss.agent in available else (available[0] if available else "")
                model = str(body.get("model") or "").strip()
                from .reentry import generate_reentry_brief
                from .generator import _render_reentry_brief_html
                res = generate_reentry_brief(
                    root,
                    rel,
                    agent=agent,
                    model=model,
                    discuss_manager=dm,
                    cfg=cfg,
                )
                if isinstance(res.get("brief"), dict):
                    res["brief_html"] = _render_reentry_brief_html(res["brief"])
                self._send_json(res)
            except FileNotFoundError:
                self._send_json({"ok": False, "error": "scene not found"}, 404)
            except Exception as exc:
                self._send_json({"ok": False, "error": str(exc)}, 500)
            return
        if path == "/api/scene/beatmap/generate":
            try:
                body = self._read_json_limited()
                rel = str(body.get("path") or body.get("scene_path") or "").strip()
                if not rel:
                    self._send_json({"ok": False, "error": "missing path"}, 400)
                    return
                agent = str(body.get("agent") or "claude").strip().lower()
                model = str(body.get("model") or "").strip()
                guidance = str(body.get("guidance") or "").strip()
                from .beatmap import generate_scene_beatmap
                res = generate_scene_beatmap(
                    Path(self.repo_root),
                    rel,
                    agent=agent,
                    model=model,
                    guidance=guidance,
                    discuss_manager=getattr(self, "discuss_manager", None),
                )
                self._send_json(res)
            except FileNotFoundError:
                self._send_json({"ok": False, "error": "scene not found"}, 404)
            except Exception as exc:
                self._send_json({"ok": False, "error": str(exc)}, 500)
            return
        if path == "/api/scene/beatmap/patch":
            try:
                body = self._read_json_limited()
                rel = str(body.get("path") or body.get("scene_path") or "").strip()
                if not rel:
                    self._send_json({"ok": False, "error": "missing path"}, 400)
                    return
                from .beatmap import patch_scene_beatmap
                res = patch_scene_beatmap(
                    Path(self.repo_root),
                    rel,
                    body,
                )
                self._send_json(res)
            except FileNotFoundError:
                self._send_json({"ok": False, "error": "scene not found"}, 404)
            except ValueError as exc:
                self._send_json({"ok": False, "error": str(exc)}, 400)
            except Exception as exc:
                self._send_json({"ok": False, "error": str(exc)}, 500)
            return
        if path == "/api/scene/beatmap/delete":
            try:
                body = self._read_json_limited()
                rel = str(body.get("path") or body.get("scene_path") or "").strip()
                if not rel:
                    self._send_json({"ok": False, "error": "missing path"}, 400)
                    return
                from .beatmap import delete_cached_beatmap
                deleted = delete_cached_beatmap(Path(self.repo_root), rel)
                self._send_json({"ok": True, "deleted": deleted})
            except Exception as exc:
                self._send_json({"ok": False, "error": str(exc)}, 500)
            return
        if path.startswith("/api/discuss/"):
            try:
                body = self._read_json_limited()
                if path == "/api/discuss/agents":
                    self._send_json({
                        "ok": True,
                        "agents": self.discuss_manager.agents(),
                        "default": self.discuss_manager.context.cfg.discuss.agent,
                    })
                    return
                if path == "/api/discuss/claude/login":
                    try:
                        open_login_terminal()
                    except ClaudeUnavailableError as exc:
                        self._send_json({"ok": False, "error": str(exc)}, 400)
                        return
                    self._send_json({"ok": True})
                    return
                if path == "/api/discuss/claude/login-status":
                    self._send_json({"ok": True, "logged_in": claude_logged_in()})
                    return
                if path == "/api/discuss/actions":
                    # What each button says lives in the writer's skill files,
                    # so the panel asks rather than shipping the wording itself.
                    self._send_json({"ok": True, "actions": self.discuss_manager.list_actions()})
                    return
                if path == "/api/discuss/conversations/open":
                    snapshot = self.discuss_manager.open(
                        {"kind": body.get("kind"), "path": body.get("path")},
                        body.get("agent") or "codex",
                    )
                    self._send_json({"ok": True, "conversation_id": snapshot["conversation_id"], "snapshot": snapshot})
                    return
                if path == "/api/discuss/models":
                    self._send_json({
                        "ok": True,
                        "catalog": self.discuss_manager.list_models(body.get("agent") or "codex"),
                    })
                    return
                if path == "/api/discuss/highlight-suggest":
                    # One request outside every conversation: no chat, no History.
                    result = self.discuss_manager.suggest_for_highlight(
                        str(body.get("agent") or "codex"),
                        pass_name=str(body.get("pass") or ""),
                        label=str(body.get("label") or ""),
                        explanation=str(body.get("explanation") or ""),
                        note=str(body.get("note") or ""),
                        flagged=str(body.get("flagged") or ""),
                        text=str(body.get("text") or ""),
                        paragraph=str(body.get("paragraph") or ""),
                        scene=str(body.get("scene") or ""),
                        chat_model=str(body.get("chat_model") or ""),
                        chat_effort=str(body.get("chat_effort") or ""),
                    )
                    self._send_json({"ok": True, **result})
                    return
                if path == "/api/discuss/suggestion-settings":
                    if body.get("save"):
                        settings = self.discuss_manager.save_suggestion_settings(body)
                    else:
                        settings = self.discuss_manager.suggestion_settings()
                    self._send_json({"ok": True, "settings": settings})
                    return
                if path == "/api/discuss/suggestion-try":
                    manager = self.discuss_manager
                    result = manager.suggest_for_highlight(
                        str(body.get("agent") or "codex"),
                        pass_name="sticky_sentences", label="Sticky Sentences",
                        explanation=(
                            "Marks sentences of 10+ words where more than 60% are glue words like the, "
                            "of, in, her."
                        ),
                        note="79% glue words", text=manager.SUGGESTION_SAMPLE, paragraph="",
                        chat_model=str(body.get("chat_model") or ""),
                        chat_effort=str(body.get("chat_effort") or ""),
                    )
                    self._send_json({"ok": True, **result})
                    return
                if path == "/api/discuss/group-settings":
                    if body.get("save"):
                        settings = self.discuss_manager.save_group_settings(body)
                    else:
                        settings = self.discuss_manager.group_settings()
                    self._send_json({"ok": True, "settings": settings})
                    return
                if path == "/api/discuss/group-chat-models":
                    result = self.discuss_manager.group_chat_models(
                        scene=str(body.get("scene") or ""), group_id=str(body.get("group_id") or ""),
                    )
                    self._send_json({"ok": True, **result})
                    return
                if path == "/api/discuss/beatmap-settings":
                    if body.get("save"):
                        settings = self.discuss_manager.save_beatmap_settings(body)
                    else:
                        settings = self.discuss_manager.beatmap_settings()
                    self._send_json({"ok": True, "settings": settings})
                    return
                if path == "/api/discuss/scene-image-settings":
                    if body.get("save"):
                        settings = self.discuss_manager.save_scene_image_settings(body)
                    else:
                        settings = self.discuss_manager.scene_image_settings()
                    self._send_json({"ok": True, "settings": settings})
                    return
                if path == "/api/discuss/discuss-settings":
                    if body.get("save"):
                        settings = self.discuss_manager.save_discuss_settings(body)
                    else:
                        settings = self.discuss_manager.discuss_settings()
                    self._send_json({"ok": True, "settings": settings})
                    return
                if path == "/api/discuss/group-fork":
                    result = self.discuss_manager.fork_group(str(body.get("conversation_id") or ""), body,
                                                            create=body.get("action") == "create")
                    self._send_json({"ok": True, **result})
                    return
                if path == "/api/discuss/group-run":
                    self._send_json({"ok": True, "group": self.discuss_manager.group_command(body)})
                    return
                if path == "/api/discuss/group-turn":
                    result = self.discuss_manager.run_group_turn(
                        scene=str(body.get("scene") or ""),
                        live_content=str(body.get("live_content") or ""),
                        seat=int(body.get("seat") or 1),
                        turn_index=int(body.get("turn_index") or 1),
                        total_turns=int(body.get("total_turns") or 0),
                        preset_id=str(body.get("preset_id") or ""),
                        question=str(body.get("question") or ""),
                        history=body.get("history") if isinstance(body.get("history"), list) else [],
                        run_id=str(body.get("run_id") or ""),
                        debate_id=str(body.get("debate_id") or ""),
                        attachments=body.get("attachments"),
                        participants=body.get("participants"),
                        skill=body.get("skill"),
                    )
                    self._send_json({"ok": True, **result})
                    return
                if path == "/api/discuss/group-moderator":
                    result = self.discuss_manager.run_group_moderator(
                        scene=str(body.get("scene") or ""),
                        preset_id=str(body.get("preset_id") or ""),
                        question=str(body.get("question") or ""),
                        history=body.get("history") if isinstance(body.get("history"), list) else [],
                        run_id=str(body.get("run_id") or ""),
                        earlier=body.get("earlier") if isinstance(body.get("earlier"), list) else [],
                    )
                    self._send_json({"ok": True, **result})
                    return
                if path == "/api/discuss/group-stop":
                    stopped = self.discuss_manager.stop_group_turn(str(body.get("run_id") or ""))
                    self._send_json({"ok": True, "stopped": stopped})
                    return
                if path == "/api/discuss/group-history":
                    self._send_json({"ok": True, **self.discuss_manager.group_history(body)})
                    return
                if path == "/api/discuss/group-progress":
                    progress = self.discuss_manager.group_progress(str(body.get("run_id") or ""))
                    self._send_json({"ok": True, **progress})
                    return
                if path == "/api/discuss/skills":
                    skills = self.discuss_manager.list_skills(
                        force_reload=bool(body.get("force_reload")),
                        agent=body.get("agent") or "codex",
                    )
                    self._send_json({"ok": True, "skills": skills})
                    return
                if path == "/api/discuss/craft-context":
                    context = self.discuss_manager.craft_story_context(
                        str(body.get("scene_path") or ""), body.get("context")
                    )
                    self._send_json({"ok": True, "context": context})
                    return
                question_match = re.fullmatch(r"/api/discuss/conversations/([^/]+)/questions", path)
                follow_up_match = re.fullmatch(r"/api/discuss/conversations/([^/]+)/follow-up", path)
                if follow_up_match:
                    suggestion = self.discuss_manager.follow_up(
                        follow_up_match.group(1), str(body.get("turn_id") or ""), enabled=body.get("enabled") is True,
                    )
                    self._send_json({"ok": True, "suggestion": suggestion})
                    return
                context_preview_match = re.fullmatch(r"/api/discuss/conversations/([^/]+)/context-preview", path)
                proposal_match = re.fullmatch(r"/api/discuss/conversations/([^/]+)/tasks/([^/]+)/proposal", path)
                refactor_proposal_match = re.fullmatch(
                    r"/api/discuss/conversations/([^/]+)/tasks/([^/]+)/findings/([^/]+)/proposal", path
                )
                refactor_decision_match = re.fullmatch(
                    r"/api/discuss/conversations/([^/]+)/tasks/([^/]+)/findings/([^/]+)/decision", path
                )
                clear_tasks_match = re.fullmatch(r"/api/discuss/conversations/([^/]+)/tasks/clear", path)
                dismiss_notice_match = re.fullmatch(
                    r"/api/discuss/conversations/([^/]+)/notices/([^/]+)/dismiss", path
                )
                task_status_match = re.fullmatch(r"/api/discuss/conversations/([^/]+)/tasks/([^/]+)/status", path)
                cancel_queue_match = re.fullmatch(r"/api/discuss/conversations/([^/]+)/queue/([^/]+)/cancel", path)
                send_now_queue_match = re.fullmatch(r"/api/discuss/conversations/([^/]+)/queue/([^/]+)/send-now", path)
                history_list_match = re.fullmatch(r"/api/discuss/conversations/([^/]+)/history/list", path)
                history_action_match = re.fullmatch(
                    r"/api/discuss/conversations/([^/]+)/history/([^/]+)/(open|rename|remove|export|archive|unarchive)", path
                )
                fork_match = re.fullmatch(r"/api/discuss/conversations/([^/]+)/fork", path)
                model_match = re.fullmatch(r"/api/discuss/conversations/([^/]+)/model", path)
                new_match = re.fullmatch(r"/api/discuss/conversations/([^/]+)/new", path)
                stop_match = re.fullmatch(r"/api/discuss/conversations/([^/]+)/turns/([^/]+)/stop", path)
                side_question_match = re.fullmatch(r"/api/discuss/conversations/([^/]+)/side-questions", path)
                side_question_stop_match = re.fullmatch(
                    r"/api/discuss/conversations/([^/]+)/side-questions/([^/]+)/stop", path
                )
                approval_match = re.fullmatch(r"/api/discuss/conversations/([^/]+)/approvals/([^/]+)", path)
                turn_changes_match = re.fullmatch(r"/api/discuss/conversations/([^/]+)/changes", path)
                apply_changes_match = re.fullmatch(r"/api/discuss/conversations/([^/]+)/changes/apply", path)
                if path == "/api/discuss/format_patch":
                    mode_str = "side-by-side" if body.get("mode") == "side-by-side" else "inline"
                    try:
                        if "before" in body and "after" in body:
                            payload = {
                                "ok": True,
                                **render_review_diff(
                                    str(body.get("path") or "scene.md"),
                                    str(body.get("before") or ""),
                                    str(body.get("after") or ""),
                                    mode=mode_str,
                                    show_full=body.get("context") == "full",
                                    raw=bool(body.get("raw")),
                                ),
                            }
                            self._send_json(payload)
                            return
                        patch_str = body.get("patch", "")
                        payload = {"ok": True, "diff_html": _format_patch_html(patch_str, mode=mode_str)}
                        # Only the per-hunk card needs the split rendering; the
                        # expanded modal reads the whole patch as one table.
                        if body.get("hunks"):
                            payload["hunks"] = _format_patch_hunks(
                                patch_str, mode=mode_str, headers=body.get("hunk_headers", True) is not False
                            )
                        self._send_json(payload)
                    except Exception as exc:
                        self._send_json({"ok": False, "error": str(exc)}, 500)
                    return
                if path == "/api/discuss/compare-quote":
                    from .quote_compare import compare_passage
                    document = body.get("document") or {}
                    target = self.discuss_manager.context._document_target(document)
                    saved = self.discuss_manager.context._read_file(target).content.replace("\r\n", "\n").replace("\r", "\n")
                    live = self.discuss_manager._validated_live_document(document, body.get("live_document"))
                    live_offset = 0
                    if live is not None:
                        _, saved_body = split_frontmatter(saved)
                        prose = extract_scene_text(saved_body)
                        start = saved.find(prose) if prose else -1
                        live_offset = saved[:start].count("\n") if start >= 0 else 0
                    try:
                        result = compare_passage(saved, str(body.get("quote") or ""),
                            original=str(body.get("original") or ""), line=int(body.get("line") or 0) or None,
                            end_line=int(body.get("end_line") or 0) or None, live=live, live_line_offset=live_offset,
                            kind=str(body.get("kind") or "replace"), prefer_line=body.get("prefer_line") is True)
                    except ValueError as exc:
                        self._send_json({"ok": True, "unavailable": str(exc)})
                        return
                    self._send_json({"ok": True, **result, "unsaved": live is not None,
                                     "path": str(document.get("path") or ""), "kind": document.get("kind")})
                    return
                if context_preview_match:
                    preview = self.discuss_manager.context_preview(
                        context_preview_match.group(1),
                        document=body.get("document") if isinstance(body.get("document"), dict) else None,
                        live_document=body.get("live_document") if isinstance(body.get("live_document"), dict) else None,
                    )
                    self._send_json({"ok": True, **preview})
                    return
                if question_match:
                    result = self.discuss_manager.submit(
                        question_match.group(1),
                        client_request_id=body.get("client_request_id", ""),
                        prompt_suggestions=body.get("prompt_suggestions") is True,
                        view=body.get("view") if isinstance(body.get("view"), dict) else None,
                        question=body.get("question", ""),
                        document=body.get("document") if isinstance(body.get("document"), dict) else None,
                        selection=body.get("selection", ""),
                        selection_range=body.get("selection_range") if isinstance(body.get("selection_range"), dict) else None,
                        selection_snapshot=body.get("selection_snapshot") if isinstance(body.get("selection_snapshot"), dict) else None,
                        selection_source_task_id=str(body.get("selection_source_task_id") or ""),
                        live_document=body.get("live_document") if isinstance(body.get("live_document"), dict) else None,
                        attachments=body.get("attachments") or [],
                        include_current_document=body.get("include_current_document", False),
                        action_id=str(body.get("action_id") or ""),
                        action_scope=str(body.get("action_scope") or "selection"),
                        scenes=body.get("scenes"),
                        custom_instruction=str(body.get("custom_instruction") or ""),
                        craft_focus=str(body.get("craft_focus") or ""),
                        craft_context=str(body.get("craft_context") or ""),
                        craft_check_plan=body.get("craft_check_plan") is True,
                        craft_lanes=body.get("craft_lanes"),
                        review_lanes=body.get("review_lanes"),
                        review_contexts=body.get("review_contexts"),
                        comedy_styles=body.get("comedy_styles"),
                        comedy_goal=body.get("comedy_goal"),
                        comedy_goals=body.get("comedy_goals"),
                        review_max_findings=body.get("review_max_findings"),
                        review_include_keep=body.get("review_include_keep"),
                        review_include_diagram=body.get("review_include_diagram"),
                        review_open_critique=body.get("review_open_critique"),
                        skill=body.get("skill") if isinstance(body.get("skill"), dict) else None,
                        retry_of_task_id=str(body.get("retry_of_task_id") or ""),
                        verify_of_task_id=str(body.get("verify_of_task_id") or ""),
                        immediate=bool(body.get("immediate")) or body.get("mode") == "now",
                        include_frontmatter=body.get("include_frontmatter") if isinstance(body.get("include_frontmatter"), bool) else None,
                        include_adjacent=body.get("include_adjacent") if isinstance(body.get("include_adjacent"), bool) else None,
                        include_beatmap=body.get("include_beatmap") if isinstance(body.get("include_beatmap"), bool) else None,
                        prompt_context=body.get("prompt_context") if isinstance(body.get("prompt_context"), dict) else None,
                    )
                    self._send_json({"ok": True, **result}, 202)
                    return
                if proposal_match:
                    conversation_id = proposal_match.group(1)
                    task_id = proposal_match.group(2)
                    requested_client_id = body.get("client_id") or None
                    existing = None
                    with _ai_lock:
                        for candidate in reversed(list(_ai_proposals.values())):
                            if (
                                candidate.get("conversation_id") == conversation_id
                                and candidate.get("task_id") == task_id
                                and candidate.get("status") not in {"accepted", "skipped"}
                            ):
                                candidate["client_id"] = requested_client_id
                                candidate["updated_at"] = datetime.now().isoformat(timespec="seconds")
                                existing = dict(candidate)
                                break
                    if existing is not None:
                        self._send_json({"ok": True, "proposal": existing})
                        return
                    proposal_body = self.discuss_manager.proposal_for_task(
                        conversation_id, task_id
                    )
                    proposal_body["client_id"] = requested_client_id
                    prop = _new_ai_proposal(self.repo_root, proposal_body)
                    self.publish_event(_proposal_payload(dict(prop), "created"))
                    self._send_json({"ok": True, "proposal": prop})
                    return
                if refactor_proposal_match:
                    conversation_id, task_id, finding_id = refactor_proposal_match.groups()
                    requested_client_id = body.get("client_id") or None
                    existing = None
                    with _ai_lock:
                        for candidate in reversed(list(_ai_proposals.values())):
                            if (
                                candidate.get("conversation_id") == conversation_id
                                and candidate.get("refactor_task_id") == task_id
                                and candidate.get("finding_id") == finding_id
                                and candidate.get("status") not in {"accepted", "skipped"}
                            ):
                                candidate["client_id"] = requested_client_id
                                candidate["updated_at"] = datetime.now().isoformat(timespec="seconds")
                                existing = dict(candidate)
                                break
                    if existing is not None:
                        self._send_json({"ok": True, "proposal": existing})
                        return
                    proposal_body = self.discuss_manager.proposal_for_refactor_finding(
                        conversation_id, task_id, finding_id
                    )
                    proposal_body["client_id"] = requested_client_id
                    prop = _new_ai_proposal(self.repo_root, proposal_body)
                    self.discuss_manager.set_refactor_finding_decision(
                        conversation_id, task_id, finding_id, "proposal"
                    )
                    self.publish_event(_proposal_payload(dict(prop), "created"))
                    self._send_json({"ok": True, "proposal": prop})
                    return
                if refactor_decision_match:
                    conversation_id, task_id, finding_id = refactor_decision_match.groups()
                    result = self.discuss_manager.set_refactor_finding_decision(
                        conversation_id, task_id, finding_id, str(body.get("decision") or "")
                    )
                    self._send_json({"ok": True, **result})
                    return
                if clear_tasks_match:
                    result = self.discuss_manager.clear_tasks(clear_tasks_match.group(1))
                    self._send_json({"ok": True, **result})
                    return
                if dismiss_notice_match:
                    result = self.discuss_manager.dismiss_notice(
                        dismiss_notice_match.group(1), dismiss_notice_match.group(2)
                    )
                    self._send_json({"ok": True, **result})
                    return
                if apply_changes_match:
                    if "files" in body:
                        selections = body["files"]
                        if not isinstance(selections, list) or not selections:
                            raise ContextError("Choose at least one file to review")
                        results = self.discuss_manager.apply_file_selections(
                            apply_changes_match.group(1), selections
                        )
                        self._send_json({"ok": True, "files": results})
                        return
                    raw_keep = body.get("keep")
                    result = self.discuss_manager.apply_file_selection(
                        apply_changes_match.group(1),
                        str(body.get("path") or ""),
                        [int(value) for value in raw_keep] if isinstance(raw_keep, list) else [],
                        fingerprint=str(body.get("fingerprint") or ""),
                    )
                    self._send_json({"ok": True, **result})
                    return
                if turn_changes_match:
                    review = self.discuss_manager.turn_file_changes(turn_changes_match.group(1))
                    if body.get("include_text") is True:
                        import difflib
                        archived = self.discuss_manager.turn_file_changes(turn_changes_match.group(1), original=True)
                        review["history_files"] = []
                        for row in archived["files"]:
                            review["history_files"].append({"path": row["path"], "before": row["before"], "after": row["after"],
                                "diff": "\n".join(difflib.unified_diff(row["before"].splitlines(), row["after"].splitlines(),
                                                                      fromfile=row["path"], tofile=row["path"], lineterm="")) + "\n"})
                    mode_str = "side-by-side" if body.get("mode") == "side-by-side" else "inline"
                    show_full = body.get("context") == "full"
                    raw_view = bool(body.get("raw"))
                    want_review_diff = body.get("review_diff") is True
                    # The manager deals in text; the HTML is put on here so it
                    # never has to know how a diff looks.
                    for row in review["files"]:
                        row["blocks"] = format_review_blocks(row["before"], row["after"], mode=mode_str)
                        if want_review_diff:
                            row.update(
                                render_review_diff(
                                    row["path"],
                                    row["before"],
                                    row["after"],
                                    mode=mode_str,
                                    show_full=show_full,
                                    raw=raw_view,
                                    review_blocks=True,
                                )
                            )
                        if body.get("include_text") is not True:
                            row.pop("before", None)
                            row.pop("after", None)
                    self._send_json({"ok": True, **review})
                    return
                if task_status_match:
                    result = self.discuss_manager.set_task_status(
                        task_status_match.group(1), task_status_match.group(2), str(body.get("status") or ""),
                        selected_option=body.get("selected_option"),
                    )
                    self._send_json({"ok": True, **result})
                    return
                if cancel_queue_match:
                    result = self.discuss_manager.cancel_queued(
                        cancel_queue_match.group(1), cancel_queue_match.group(2)
                    )
                    self._send_json({"ok": True, **result})
                    return
                if send_now_queue_match:
                    result = self.discuss_manager.promote_queued(
                        send_now_queue_match.group(1), send_now_queue_match.group(2)
                    )
                    self._send_json({"ok": True, **result})
                    return
                if history_list_match:
                    result = self.discuss_manager.list_conversations(history_list_match.group(1))
                    self._send_json({"ok": True, **result})
                    return
                if history_action_match:
                    conversation_id, thread_id, action = history_action_match.groups()
                    if action == "open":
                        snapshot = self.discuss_manager.open_conversation(conversation_id, thread_id)
                        self._send_json({"ok": True, "snapshot": snapshot})
                    elif action == "rename":
                        result = self.discuss_manager.rename_conversation(
                            conversation_id, thread_id, str(body.get("title") or "")
                        )
                        self._send_json({"ok": True, "conversation": result})
                    elif action == "remove":
                        result = self.discuss_manager.remove_conversation(conversation_id, thread_id)
                        self._send_json({"ok": True, **result})
                    elif action in {"archive", "unarchive"}:
                        result = self.discuss_manager.archive_conversation(
                            conversation_id, thread_id, action == "archive"
                        )
                        self._send_json({"ok": True, **result})
                    else:
                        result = self.discuss_manager.export_conversation(conversation_id, thread_id)
                        self._send_json({"ok": True, "export": result})
                    return
                if fork_match:
                    try:
                        user_messages = int(body["user_messages"]) if body.get("user_messages") is not None else None
                    except (TypeError, ValueError):
                        user_messages = None
                    result = self.discuss_manager.fork_conversation(
                        fork_match.group(1),
                        turn_id=str(body.get("turn_id") or ""),
                        user_messages=user_messages,
                        drop_last_turn=body.get("drop_last_turn") is True,
                    )
                    self._send_json({"ok": True, **result})
                    return
                if model_match:
                    result = self.discuss_manager.set_model(model_match.group(1), {
                        "model": body.get("model"),
                        "effort": body.get("effort"),
                    })
                    self._send_json({"ok": True, **result})
                    return
                if new_match:
                    snapshot = self.discuss_manager.new_conversation(new_match.group(1))
                    self._send_json({"ok": True, "snapshot": snapshot})
                    return
                if side_question_match:
                    result = self.discuss_manager.side_question(
                        side_question_match.group(1),
                        client_request_id=str(body.get("client_request_id") or ""),
                        question=str(body.get("question") or ""),
                        prior_turns=body.get("prior_turns") if isinstance(body.get("prior_turns"), list) else None,
                        document=body.get("document") if isinstance(body.get("document"), dict) else None,
                        selection=str(body.get("selection") or ""),
                        live_document=body.get("live_document") if isinstance(body.get("live_document"), dict) else None,
                        attachments=body.get("attachments") or [],
                        skill=body.get("skill") if isinstance(body.get("skill"), dict) else None,
                    )
                    self._send_json({"ok": True, **result}, 202)
                    return
                if side_question_stop_match:
                    stopped = self.discuss_manager.cancel_side_question(
                        side_question_stop_match.group(1),
                        side_question_stop_match.group(2),
                    )
                    self._send_json({"ok": True, "stopped": stopped})
                    return
                if stop_match:
                    result = self.discuss_manager.stop(stop_match.group(1), stop_match.group(2))
                    self._send_json({"ok": True, **result})
                    return
                if approval_match:
                    result = self.discuss_manager.approve(
                        approval_match.group(1), approval_match.group(2), str(body.get("decision") or ""), body
                    )
                    self._send_json({"ok": True, "approval": result})
                    return
                self._send_json({"ok": False, "error": "Discuss endpoint not found"}, 404)
            except Exception as exc:
                self._send_discuss_error(exc)
            return
        length = int(self.headers.get("Content-Length", 0))
        try:
            body = json.loads(self.rfile.read(length))
        except Exception as exc:
            self._send_json({"ok": False, "error": f"Bad JSON: {exc}"}, 400)
            return
        path = urlparse(self.path).path
        if path in _ABS_PATH_ENDPOINTS:
            contained = self._contained_abs_path(body)
            if contained is None:
                return
            body["abs_path"] = contained
        if path in ("/ai/clients/register", "/ai/clients/heartbeat"):
            self._handle_ai_client(body)
        elif path == "/ai/proposals":
            try:
                prop = _new_ai_proposal(self.repo_root, body)
                self.publish_event(_proposal_payload(dict(prop), "created"))
                self._send_json({"ok": True, "proposal": prop})
            except _FileConflictError as exc:
                self._send_json({"ok": False, "error": str(exc), "conflict": True}, 409)
            except Exception as exc:
                self._send_json({"ok": False, "error": str(exc)}, 500)
        elif path.startswith("/ai/proposals/"):
            parts = path.strip("/").split("/")
            if len(parts) == 3 and parts[0] == "ai" and parts[1] == "proposals":
                self._handle_ai_proposal_update(parts[2], body)
            elif len(parts) == 4 and parts[0] == "ai" and parts[1] == "proposals":
                self._handle_ai_proposal_action(parts[2], parts[3], body)
            else:
                self.send_response(404)
                self.end_headers()
        elif path == "/add-frontmatter":
            try:
                add_frontmatter_scaffold(body["abs_path"], _annotation_open_mtime(body))
                self.invalidate()
                self._send_json({"ok": True})
            except _FileConflictError as exc:
                self._send_json({"ok": False, "error": str(exc), "conflict": True}, 409)
            except _FrontmatterExistsError as exc:
                self._send_json({"ok": False, "error": str(exc)}, 409)
            except Exception as exc:
                self._send_json({"ok": False, "error": str(exc)}, 500)
        elif self.path == "/insert-todo":
            try:
                insert_todo(
                    body["abs_path"],
                    body.get("selection_text", ""),
                    int(body.get("txt_line_offset", 0)),
                    body["todo_text"],
                    _annotation_open_mtime(body),
                    _paragraph_line(body),
                )
                self.invalidate()
                self._send_json({"ok": True, "mtime": _saved_mtime(body["abs_path"])})
            except _FileConflictError as exc:
                self._send_json({"ok": False, "error": str(exc), "conflict": True}, 409)
            except Exception as exc:
                self._send_json({"ok": False, "error": str(exc)}, 500)
        elif self.path == "/edit-todo":
            try:
                edit_todo(body["abs_path"], body["old_todo_text"], body["new_todo_text"],
                          _annotation_open_mtime(body))
                self.invalidate()
                self._send_json({"ok": True})
            except _FileConflictError as exc:
                self._send_json({"ok": False, "error": str(exc), "conflict": True}, 409)
            except Exception as exc:
                self._send_json({"ok": False, "error": str(exc)}, 500)
        elif self.path == "/delete-todo":
            try:
                delete_todo(body["abs_path"], body["todo_text"], _annotation_open_mtime(body))
                self.invalidate()
                self._send_json({"ok": True})
            except _FileConflictError as exc:
                self._send_json({"ok": False, "error": str(exc), "conflict": True}, 409)
            except Exception as exc:
                self._send_json({"ok": False, "error": str(exc)}, 500)
        elif self.path == "/delete-fm-todo":
            try:
                delete_fm_todo(body["abs_path"], body["todo_text"], _annotation_open_mtime(body))
                self.invalidate()
                self._send_json({"ok": True})
            except _FileConflictError as exc:
                self._send_json({"ok": False, "error": str(exc), "conflict": True}, 409)
            except Exception as exc:
                self._send_json({"ok": False, "error": str(exc)}, 500)
        elif self.path == "/todo-to-plan":
            from . import plans as _plans
            try:
                line = body.get("line")
                result = todo_to_plan(Path(self.repo_root), body["abs_path"], str(body.get("scene") or ""),
                                      str(body.get("todo_text") or ""), int(line) if line else None,
                                      str(body.get("source") or "inline"), _annotation_open_mtime(body))
                self.invalidate()
                self._send_json({"ok": True, **result})
            except _FileConflictError:
                self._send_json({"ok": False, "conflict": True,
                                 "error": "The scene changed since it was opened. Reload and try again."}, 409)
            except _TodoNotFound as exc:
                self._send_json({"ok": False, "error": str(exc)}, 409)
            except _plans.PlanError as exc:
                self._send_json({"ok": False, "error": f"Couldn\u2019t make the plan: {exc}"}, 400)
            except ValueError:
                self._send_json({"ok": False, "error": "Couldn\u2019t turn this TODO into a plan. Reload and try again."}, 400)
            except Exception:
                self._send_json({"ok": False, "error": "Couldn\u2019t turn this TODO into a plan. Reload and try again."}, 500)
        elif self.path == "/todo-to-plan/undo":
            try:
                undo_todo_to_plan(Path(self.repo_root), str(body.get("undo") or ""))
                self.invalidate()
                self._send_json({"ok": True})
            except ValueError as exc:
                self._send_json({"ok": False, "error": str(exc)}, 409)
            except Exception:
                self._send_json({"ok": False, "error": "Couldn\u2019t undo. The TODO and the plan are as they were."}, 500)
        elif self.path == "/add-comment":
            try:
                from .config import _coerce_comment_syntax
                raw_syntax = body.get("syntax")
                if raw_syntax is not None and str(raw_syntax).strip():
                    syntax = _coerce_comment_syntax(str(raw_syntax).strip().lower())
                else:
                    syntax = Config.load(Path(self.repo_root)).comment_syntax
                add_comment(
                    body["abs_path"],
                    body.get("selection_text", ""),
                    int(body.get("txt_line_offset", 0)),
                    body["text"],
                    bool(body.get("is_todo", True)),
                    str(body.get("tag", "") or ""),
                    _annotation_open_mtime(body),
                    _paragraph_line(body),
                    syntax=syntax,
                )
                self.invalidate()
                self._send_json({"ok": True, "mtime": _saved_mtime(body["abs_path"])})
            except _FileConflictError as exc:
                self._send_json({"ok": False, "error": str(exc), "conflict": True}, 409)
            except Exception as exc:
                self._send_json({"ok": False, "error": str(exc)}, 500)
        elif self.path == "/add-note":
            try:
                add_note(
                    body["abs_path"],
                    body.get("selection_text", ""),
                    int(body.get("txt_line_offset", 0)),
                    body["note_text"],
                    body.get("tag", "note"),
                    _annotation_open_mtime(body),
                    _paragraph_line(body),
                )
                self.invalidate()
                self._send_json({"ok": True, "mtime": _saved_mtime(body["abs_path"])})
            except _FileConflictError as exc:
                self._send_json({"ok": False, "error": str(exc), "conflict": True}, 409)
            except Exception as exc:
                self._send_json({"ok": False, "error": str(exc)}, 500)
        elif self.path == "/edit-note":
            try:
                edit_note(
                    body["abs_path"],
                    body["old_note_text"],
                    body.get("old_tag", "note"),
                    body["new_note_text"],
                    body.get("new_tag", "note"),
                    _annotation_open_mtime(body),
                )
                self.invalidate()
                self._send_json({"ok": True})
            except _FileConflictError as exc:
                self._send_json({"ok": False, "error": str(exc), "conflict": True}, 409)
            except Exception as exc:
                self._send_json({"ok": False, "error": str(exc)}, 500)
        elif self.path == "/delete-note":
            try:
                delete_note(
                    body["abs_path"],
                    body["note_text"],
                    body.get("tag", "note"),
                    _annotation_open_mtime(body),
                )
                self.invalidate()
                self._send_json({"ok": True})
            except _FileConflictError as exc:
                self._send_json({"ok": False, "error": str(exc), "conflict": True}, 409)
            except Exception as exc:
                self._send_json({"ok": False, "error": str(exc)}, 500)
        elif self.path == "/add-bookmark":
            try:
                line = add_bookmark(
                    body["abs_path"],
                    body.get("selection_text", ""),
                    int(body.get("txt_line_offset", 0)),
                    body.get("label", ""),
                    _annotation_open_mtime(body),
                    _paragraph_line(body),
                )
                self.invalidate()
                self._send_json({"ok": True, "line": line, "mtime": _saved_mtime(body["abs_path"])})
            except _FileConflictError as exc:
                self._send_json({"ok": False, "error": str(exc), "conflict": True}, 409)
            except Exception as exc:
                self._send_json({"ok": False, "error": str(exc)}, 500)
        elif self.path == "/edit-bookmark":
            try:
                edit_bookmark(
                    body["abs_path"],
                    body.get("old_label", ""),
                    body.get("new_label", ""),
                    _annotation_open_mtime(body),
                    _paragraph_line({"paragraph_line": body.get("comment_line")}),
                )
                self.invalidate()
                self._send_json({"ok": True, "mtime": _saved_mtime(body["abs_path"])})
            except _FileConflictError as exc:
                self._send_json({"ok": False, "error": str(exc), "conflict": True}, 409)
            except Exception as exc:
                self._send_json({"ok": False, "error": str(exc)}, 500)
        elif self.path == "/delete-bookmark":
            try:
                delete_bookmark(
                    body["abs_path"],
                    body.get("label", ""),
                    _annotation_open_mtime(body),
                    _paragraph_line({"paragraph_line": body.get("comment_line")}),
                )
                self.invalidate()
                self._send_json({"ok": True, "mtime": _saved_mtime(body["abs_path"])})
            except _FileConflictError as exc:
                self._send_json({"ok": False, "error": str(exc), "conflict": True}, 409)
            except Exception as exc:
                self._send_json({"ok": False, "error": str(exc)}, 500)
        elif self.path == "/clear-bookmarks":
            try:
                removed = delete_all_bookmarks(
                    body["abs_path"],
                    _annotation_open_mtime(body),
                )
                self.invalidate()
                self._send_json({"ok": True, "removed": removed, "mtime": _saved_mtime(body["abs_path"])})
            except _FileConflictError as exc:
                self._send_json({"ok": False, "error": str(exc), "conflict": True}, 409)
            except Exception as exc:
                self._send_json({"ok": False, "error": str(exc)}, 500)
        elif self.path == "/api/scene/history/restore":
            try:
                rel = (body.get("path") or "")
                ts = (body.get("timestamp") or "")
                
                root = Path(self.repo_root).resolve()
                cfg = Config.load(root)
                scene_path = resolve_history_target(root, cfg, rel)
                backup_file = backup_dir_for(root, scene_path.relative_to(root).as_posix()) / f"{ts}.json"
                
                if not backup_file.exists():
                    self._send_json({"ok": False, "error": "Backup not found"}, 404)
                    return
                
                with backup_file.open("r", encoding="utf-8") as f:
                    meta = json.load(f)
                
                require_utf8_file(scene_path)
                raw = read_repo_text(scene_path)
                new_raw = meta["content"]
                if not new_raw.endswith("\n"):
                    new_raw += "\n"
                
                record_file_backup(root, scene_path, raw, "Pre-Restore State")
                _atomic_write_text(scene_path, new_raw)
                
                self.invalidate()
                self._send_json({"ok": True})
            except Exception as exc:
                self._send_json({"ok": False, "error": str(exc)}, 500)

        elif self.path == "/scene-diff":
            # What saving would do to the file as it stands right now: the
            # conflict dialog's "Show changes". Same renderer as scene history,
            # so both kinds of change read the same way.
            try:
                target = resolve_scene_write_target(body["abs_path"], self.repo_root)
                disk_raw = read_repo_text(target)
                draft_raw = compose_scene_raw(disk_raw, body["content"])
                shown = render_review_diff(
                    str(target),
                    disk_raw,
                    draft_raw,
                    str(body.get("mode") or "inline"),
                    str(body.get("context") or "changes") == "full",
                    bool(body.get("raw")),
                )
                self._send_json({"ok": True, **shown})
            except Exception as exc:
                self._send_json({"ok": False, "error": str(exc)}, 500)
        elif self.path == "/save-scene":
            try:
                # Overwriting is the writer's explicit choice after reading the
                # diff, so the stale baseline they opened with is moot.
                overwrite = bool(body.get("overwrite"))
                source = "Overwrote Disk Version" if overwrite else _suggestion_save_source(body.get("suggestion"))
                raw_content = body.get("content")
                save_scene_content(
                    body["abs_path"],
                    raw_content if isinstance(raw_content, str) else None,
                    float(body.get("open_mtime") or 0) if overwrite else float(body["open_mtime"]),
                    self.repo_root,
                    Config.load(Path(self.repo_root)).manuscript_subdir,
                    source=source,
                    overwrite=overwrite,
                    frontmatter=body.get("frontmatter") if isinstance(body.get("frontmatter"), str) else None,
                )
                self.invalidate()
                # Return the post-save mtime so the client can update its
                # baseline and keep editing without hitting a stale-mtime
                # conflict on the next save.
                saved_content = raw_content
                try:
                    saved_path = Path(body["abs_path"])
                    new_mtime = saved_path.stat().st_mtime
                    _frontmatter, saved_body = split_frontmatter(read_repo_text(saved_path))
                    saved_content = extract_scene_text(saved_body)
                    new_revision = _hashlib.sha256(
                        extract_scene_text(saved_body).encode("utf-8")
                    ).hexdigest()
                except OSError:
                    new_mtime = None
                    new_revision = None
                self._send_json({"ok": True, "mtime": new_mtime, "revision": new_revision,
                                 "content": saved_content})
            except _FileConflictError:
                # Shape is the documented contract; tests/e2e assert it exactly.
                self._send_json({"conflict": True}, 409)
            except ValueError as exc:
                # Frontmatter that is not YAML, or a file not saved as UTF-8:
                # the writer's to fix, so say what and keep the edit open.
                self._send_json({"ok": False, "error": str(exc)}, 400)
            except Exception as exc:
                self._send_json({"ok": False, "error": str(exc)}, 500)
        else:
            self.send_response(404)
            self.end_headers()


def _make_handler(
    get_html: Callable[[], str],
    get_analysis_json: Callable[..., bytes],
    invalidate: Callable[..., None],
    subscribe: Callable[[], "queue.Queue[str]"],
    unsubscribe: Callable[["queue.Queue[str]"], None],
    publish_event: Callable[[dict[str, Any]], None],
    repo_root: str,
    discuss_manager: DiscussManager,
    session_token: str,
    export_jobs: ExportJobs | None = None,
    export_previews: PreviewCache | None = None,
    pdf_pages: PdfPages | None = None,
    privacy: PrivacyLock | None = None,
    speech_service: SpeechService | None = None,
) -> type:
    class BoundHandler(_Handler):
        pass
    BoundHandler.get_html = staticmethod(get_html)  # type: ignore[method-assign]
    BoundHandler.get_analysis_json = staticmethod(get_analysis_json)  # type: ignore[method-assign]
    BoundHandler.invalidate = staticmethod(invalidate)  # type: ignore[method-assign]
    BoundHandler.subscribe = staticmethod(subscribe)  # type: ignore[method-assign]
    BoundHandler.unsubscribe = staticmethod(unsubscribe)  # type: ignore[method-assign]
    BoundHandler.publish_event = staticmethod(publish_event)  # type: ignore[method-assign]
    BoundHandler.repo_root = repo_root  # type: ignore[method-assign]
    BoundHandler.discuss_manager = discuss_manager  # type: ignore[method-assign]
    BoundHandler.session_token = session_token  # type: ignore[method-assign]
    BoundHandler.export_jobs = export_jobs or ExportJobs()  # type: ignore[method-assign]
    BoundHandler.export_previews = export_previews or PreviewCache()  # type: ignore[method-assign]
    BoundHandler.pdf_pages = pdf_pages or PdfPages()  # type: ignore[method-assign]
    BoundHandler.privacy = privacy or PrivacyLock()  # type: ignore[method-assign]
    BoundHandler.speech_service = speech_service or SpeechService()  # type: ignore[method-assign]
    return BoundHandler


def _restart_argv(root: Path, port: int, watch_interval: float, remote: bool) -> list[str]:
    """The command that starts this server again: same book, options and port.

    The port actually in use, not the one asked for, so a server that fell
    back to 7844 comes back there and the open tab keeps working. No
    ``--open``: the page that asked is already open and reloads itself.
    """
    argv = [
        sys.executable, "-m", "proseview", "serve",
        "--root", str(root.resolve()),
        "--port", str(port),
        "--interval", str(watch_interval),
    ]
    if remote:
        argv.append("--remote")
    return argv


def _restart_process(argv: list[str]) -> None:
    """Replace this process with a fresh server, loading the current code.

    On macOS and Linux the same process (and Terminal window, and Ctrl-C)
    carries on. Windows has no real exec, so the new server runs as a child
    and this process exits with it.
    """
    print("Restarting Proseview…", flush=True)
    sys.stderr.flush()
    if os.name == "nt":
        import subprocess
        raise SystemExit(subprocess.call(argv))
    os.execv(argv[0], argv)


def _is_reload_message(msg: str) -> str | None:
    """Return the reload kind (``"content"``, ``"css"``, ``"html"``) or ``None``."""
    if msg == "reload" or msg == "reload:content":
        return "content"
    if msg == "reload:css":
        return "css"
    if msg in ("reload:html", "reload:js"):
        return "html"
    if msg.startswith("{"):
        try:
            payload = json.loads(msg)
        except json.JSONDecodeError:
            return None
        kind = payload.get("type") if isinstance(payload, dict) else None
        if kind in ("reload", "reload:content"):
            return "content"
    return None


def _enqueue_reload_event(q: queue.Queue[str], msg: str, kind: str) -> None:
    """Enqueue a reload SSE event, coalescing pending reloads on overflow.

    Never silently drops a reload signal: when *q* is full, pending reload
    events collapse into a single bare ``reload`` (or the stronger asset
    reload), preserving non-reload events when space allows.
    """
    try:
        q.put_nowait(msg)
        return
    except queue.Full:
        pass
    pending: list[str] = []
    while True:
        try:
            pending.append(q.get_nowait())
        except queue.Empty:
            break
    other: list[str] = []
    kinds: set[str] = {kind}
    for item in pending:
        item_kind = _is_reload_message(item)
        if item_kind is None:
            other.append(item)
        else:
            kinds.add("html" if item_kind == "js" else item_kind)
    coalesced: list[str] = []
    if "html" in kinds or "js" in kinds:
        coalesced.append("reload:html")
    else:
        if "content" in kinds:
            coalesced.append("reload")
        if "css" in kinds:
            coalesced.append("reload:css")
    if not coalesced:
        coalesced.append(msg)
    keep = max(0, q.maxsize - len(coalesced)) if q.maxsize > 0 else len(other)
    for item in (other[-keep:] if keep else []):
        try:
            q.put_nowait(item)
        except queue.Full:
            break
    for item in coalesced:
        try:
            q.put_nowait(item)
        except queue.Full:
            break


def serve(
    root: Path,
    port: int = DEFAULT_PORT,
    watch_interval: float = 2.0,
    open_browser: bool = False,
    remote: bool = False,
) -> None:
    """Start the proseview HTTP server and block until interrupted.

    With *remote*, also open a phone listener and publish it on the tailnet
    with ``tailscale serve`` (see :mod:`proseview.remote`).
    """
    remote_session: RemoteSession | None = None
    if remote:
        # Checked before anything starts, so a missing Tailscale is one plain line.
        try:
            remote_session = RemoteSession.prepare()
        except RemoteError as exc:
            sys.stderr.write(f"proseview --remote: {exc}\n")
            sys.exit(1)
    lock = threading.Lock()
    _cache: list[str] = []
    _stale = [True]
    _analysis_cache: list[bytes] = []
    _analysis_stale = [True]
    _revision_lock = threading.Lock()
    _revision_cache: list[bytes] = []
    _revision_stale = [True]
    _sse_clients: list[queue.Queue[str]] = []
    _sse_lock = threading.Lock()
    discuss_manager = DiscussManager(root)
    session_token = uuid.uuid4().hex

    _cache_ai: list[bool] = []

    def get_html() -> str:
        with lock:
            # The AI switch changes the page, so a flip rebuilds it.
            ai_now = ai_enabled()
            if _stale[0] or not _cache or _cache_ai != [ai_now]:
                started = perf_counter()
                cfg = Config.load(root)
                html = build_dashboard(root, cfg, session_token=session_token)
                _cache[:] = [html]
                _cache_ai[:] = [ai_now]
                _stale[0] = False
                elapsed = perf_counter() - started
                stamp = datetime.now().strftime("%H:%M:%S")
                print(f"[{stamp}] regenerated dashboard in {elapsed:.2f}s")
            return _cache[0]

    def _core_analysis_json() -> bytes:
        with lock:
            if _analysis_stale[0] or not _analysis_cache:
                started = perf_counter()
                cfg = Config.load(root)
                payload = build_analysis_payload(root, cfg, revisions=False)
                _analysis_cache[:] = [json.dumps(payload).encode("utf-8")]
                _analysis_stale[0] = False
                stamp = datetime.now().strftime("%H:%M:%S")
                print(f"[{stamp}] built analysis payload in {perf_counter() - started:.2f}s")
            return _analysis_cache[0]

    def _revision_analysis_json() -> bytes:
        # Its own lock: it reads git history, and the rest of the tab (and
        # the dashboard) should not wait behind it.
        with _revision_lock:
            if _revision_stale[0] or not _revision_cache:
                started = perf_counter()
                payload = build_revision_payload(root, Config.load(root))
                _revision_cache[:] = [json.dumps(payload).encode("utf-8")]
                _revision_stale[0] = False
                stamp = datetime.now().strftime("%H:%M:%S")
                print(f"[{stamp}] built revision history in {perf_counter() - started:.2f}s")
            return _revision_cache[0]

    def get_analysis_json(part: str = "") -> bytes:
        """Serve the Analysis tab's payload, built on first request and cached.

        This is the expensive lexical/style pass, plus the git-history card.
        Both share the HTML cache's staleness, so a file change drops them,
        but they are only recomputed if someone opens the Analysis tab. The
        page asks for the two parts separately so the first shows sooner.
        """
        if part == "core":
            return _core_analysis_json()
        if part == "revisions":
            return _revision_analysis_json()
        merged = json.loads(_core_analysis_json())
        merged.update(json.loads(_revision_analysis_json()))
        return json.dumps(merged).encode("utf-8")

    def invalidate(
        kind: str = "content",
        changed_paths: tuple[str, ...] = (),
        files: dict[str, Any] | None = None,
    ) -> None:
        """Invalidate the cached HTML and notify SSE clients.

        ``kind`` controls the SSE message:
        - ``"content"`` (default) -> ``reload`` so existing clients re-fetch
          ``/data.json`` and re-render the open scene without losing the
          open conversation.
        - ``"css"`` -> ``reload:css`` so the client hot-swaps the inlined
          stylesheet from ``/app.css``.
        - ``"html"`` (or ``"js"``) -> ``reload:html`` so the client surfaces a
          banner offering a full page reload (which the user can defer).

        ``files`` reports sidebar additions, removals and moves with the new
        tree. It also reports when a Longform note starts or stops counting
        as a scene, so the page can refresh Outline in place.
        """
        with lock:
            _stale[0] = True
            _analysis_stale[0] = True
        with _revision_lock:
            _revision_stale[0] = True
        if kind == "content" and changed_paths:
            payload: dict[str, Any] = {"type": "reload", "paths": list(changed_paths)}
            if files:
                payload["files"] = files
            msg = json.dumps(payload)
        else:
            msg = "reload" if kind == "content" else f"reload:{kind}"
        with _sse_lock:
            for q in list(_sse_clients):
                _enqueue_reload_event(q, msg, kind)

    def publish_event(payload: dict[str, Any]) -> None:
        msg = json.dumps(payload)
        with _sse_lock:
            for q in list(_sse_clients):
                try:
                    q.put_nowait(msg)
                except queue.Full:
                    pass

    def subscribe() -> queue.Queue[str]:
        q: queue.Queue[str] = queue.Queue(maxsize=4)
        with _sse_lock:
            _sse_clients.append(q)
        return q

    def unsubscribe(q: queue.Queue[str]) -> None:
        with _sse_lock:
            try:
                _sse_clients.remove(q)
            except ValueError:
                pass

    def record_day_now() -> None:
        # The daily record behind Today and What changed. Written off the
        # watcher's thread: it reads every scene, and a slow book must not
        # delay the reload the browser is waiting for.
        try:
            if _is_git_repo(root):
                record_today(root, Config.load(root))
        except Exception as exc:  # noqa: BLE001 -- a record is never worth a crash
            print(f"proseview: could not update the daily record: {exc}", file=sys.stderr)

    def build_sidebar() -> tuple[list[dict[str, Any]] | None, bool]:
        try:
            cfg = Config.load(root)
            return build_sidebar_tree(root, cfg), bool(cfg.longform_index)
        except Exception as exc:  # noqa: BLE001 -- the watcher must keep running
            print(f"proseview: could not list the book's files: {exc}", file=sys.stderr)
            return None, False

    # Compare sidebar listings to find file moves and changes to the spine.
    first_sidebar, _ = build_sidebar()
    listed_files = sidebar_files(first_sidebar) if first_sidebar is not None else None

    def on_change(changed: tuple[str, ...]) -> None:
        nonlocal listed_files
        files = None
        sidebar, longform = build_sidebar()
        listed = sidebar_files(sidebar) if sidebar is not None else None
        if listed is not None and listed_files is not None:
            change = sidebar_file_changes(listed_files, listed)
            if change["added"] or change["removed"]:
                files = {**change, "sidebar": sidebar}
            if longform:
                reclassified = [
                    path for path in changed
                    if path in listed_files and path in listed and listed_files[path] != listed[path]
                ]
                if reclassified:
                    files = {**(files or {}), "sceneMembershipChanged": reclassified}
        if listed is not None:
            listed_files = listed
        invalidate("content", changed, files)
        threading.Thread(target=record_day_now, daemon=True).start()

    threading.Thread(target=record_day_now, daemon=True).start()
    cfg = Config.load(root)
    watcher = threading.Thread(
        target=_watch,
        args=(root, on_change),
        kwargs={"interval": watch_interval, "cfg": cfg},
        daemon=True,
    )
    watcher.start()

    # Asset watcher: poll the proseview templates dir on its own loop so edits
    # to .css / .js / .j2 files trigger an SSE event without restarting the
    # server. CSS-only changes are hot-swapped in the browser; .js and .j2
    # changes raise a "Reload to apply" banner that the user can defer.
    def _snap_assets() -> dict[str, tuple[int, int]]:
        result: dict[str, tuple[int, int]] = {}
        try:
            for fp in TEMPLATE_DIR.rglob("*"):
                if not fp.is_file():
                    continue
                try:
                    st = fp.stat()
                except OSError:
                    continue
                rel = str(fp.relative_to(TEMPLATE_DIR))
                result[rel] = (st.st_mtime_ns, st.st_size)
        except OSError:
            pass
        return result

    def _classify_asset_changes(changed: set[str]) -> str:
        if changed and all(p.endswith(".css") for p in changed):
            return "css"
        return "html"

    def _watch_assets() -> None:
        baseline = _snap_assets()
        while True:
            _time.sleep(max(0.5, watch_interval))
            current = _snap_assets()
            if current == baseline:
                continue
            _time.sleep(0.3)  # debounce
            current = _snap_assets()
            changed = {p for p in set(baseline) | set(current)
                       if baseline.get(p) != current.get(p)}
            baseline = current
            if not changed:
                continue
            kind = _classify_asset_changes(changed)
            try:
                _load_asset.cache_clear()
            except AttributeError:
                pass
            invalidate(kind)

    asset_watcher = threading.Thread(target=_watch_assets, daemon=True)
    asset_watcher.start()

    handler_cls = _make_handler(
        get_html,
        get_analysis_json,
        invalidate,
        subscribe,
        unsubscribe,
        publish_event,
        str(root.resolve()),
        discuss_manager,
        session_token,
    )

    class _Server(ThreadingHTTPServer):
        def handle_error(self, request: object, client_address: object) -> None:
            import sys
            exc = sys.exc_info()[1]
            if isinstance(exc, (ConnectionResetError, BrokenPipeError)):
                return  # normal on browser reload / SSE disconnect
            super().handle_error(request, client_address)

    original_port = port
    max_port = port + 20
    
    while port <= max_port:
        try:
            httpd = _Server(("localhost", port), handler_cls)
            break
        except OSError as e:
            if getattr(e, "errno", None) == 48:
                if original_port != DEFAULT_PORT and original_port != 0:
                    sys.stderr.write(f"Error: Requested port {original_port} is already in use.\n")
                    sys.exit(1)
                port += 1
            else:
                raise
    else:
        sys.stderr.write(f"Error: Could not find an open port (tried {original_port}-{max_port}).\n")
        sys.exit(1)

    port = httpd.server_address[1]

    restart_requested = threading.Event()
    restart_root = [root]

    def _request_restart() -> None:
        # shutdown() blocks until serve_forever returns, so not on the
        # request thread; the cleanup below then runs as it does for Ctrl-C.
        restart_requested.set()
        threading.Thread(target=httpd.shutdown, daemon=True).start()

    def _switch_book(selected: Path) -> None:
        restart_root[0] = selected
        _request_restart()

    handler_cls.request_restart = staticmethod(_request_restart)  # type: ignore[assignment]
    handler_cls.request_book_switch = staticmethod(_switch_book)  # type: ignore[assignment]

    if port != original_port and original_port != 0:
        if port == original_port + 1:
            print(f"Default port {original_port} is in use (likely by another Proseview session).")
        else:
            print(f"Default ports {original_port}-{port-1} are in use (likely by other Proseview sessions).")
        print(f"Started on fallback port {port}.")

    phone_httpd = None
    if remote_session is not None:
        handler_cls.remote_session = remote_session

        class PhoneHandler(handler_cls):  # type: ignore[misc, valid-type]
            pass
        PhoneHandler.remote = remote_session
        phone_httpd = _Server(("127.0.0.1", 0), PhoneHandler)
        threading.Thread(target=phone_httpd.serve_forever, daemon=True).start()
        try:
            remote_session.start(phone_httpd.server_address[1])
        except RemoteError as exc:
            phone_httpd.shutdown()
            httpd.server_close()
            sys.stderr.write(f"proseview --remote: {exc}\n")
            sys.exit(1)
        print(f"On your phone (same Tailscale login): {remote_session.identity.url}")
        print("This Mac stays awake while Proseview runs (with the lid open).")

    url = f"http://localhost:{port}"
    open_url = url
    starter = root / "manuscript" / "ch01" / "01-first-scene.md"
    try:
        from .books import FIRST_SCENE
        if starter.is_file() and starter.read_text(encoding="utf-8") == FIRST_SCENE:
            open_url = f"{url}/#/scene/ch01%2F01-first-scene.md"
    except OSError:
        pass
    print(f"proseview serving at {open_url}")
    print("Press Ctrl-C to stop.", flush=True)

    if open_browser:
        threading.Timer(0.5, lambda: webbrowser.open(open_url)).start()

    # Windows has no SIGINT for another process; Ctrl-Break is what a caller
    # can actually deliver. Route it into the same unwind so the runtime file
    # is still removed rather than left pointing at a dead port.
    def _break(_signum, _frame):
        raise KeyboardInterrupt

    # A launcher or imported client may have left SIGINT ignored. The
    # foreground server owns Ctrl+C rather than relying on inherited state.
    for signal_name in ("SIGINT", "SIGBREAK"):
        if not hasattr(signal, signal_name):
            continue
        try:
            signal.signal(getattr(signal, signal_name), _break)
        except (ValueError, OSError):
            pass
    # A plain kill (SIGTERM) unwinds the same way, so --remote still stops its
    # tailscale serve; left running, serve would keep port 443.
    if remote_session is not None and hasattr(signal, "SIGTERM"):
        try:
            signal.signal(signal.SIGTERM, _break)
        except (ValueError, OSError):
            pass

    try:
        _write_runtime_file(root, port, session_token)
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        if remote_session is not None:
            remote_session.stop()
        if phone_httpd is not None:
            phone_httpd.shutdown()
            phone_httpd.server_close()
        # serve_forever already stopped. shutdown() waits for that loop and
        # can deadlock if Ctrl+C arrived just before it started.
        httpd.server_close()
        handler_cls.speech_service.close()
        discuss_manager.close()
        _remove_runtime_file(root, port)
    if restart_requested.is_set():
        _restart_process(_restart_argv(restart_root[0], port, watch_interval, remote))
