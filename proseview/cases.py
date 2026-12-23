"""Cases: small Markdown tickets for tracking work on a scene or plan.

Each case is one Markdown file in the book's top-level ``cases/`` folder,
named by its reference (``cases/CS-1001.md``). The file stays readable on its
own and in git:

    ---
    number: CS-1001
    title: Chapter 3 pacing
    status: open
    priority: P1
    ...
    ---
    # Chapter 3 pacing

    The description, written by the author.

    ## Progress

    [//]: # (case-comment n=1 author=you created=2026-12-22T10:15:00-08:00)
    ### 1 · You · 2026-12-22 10:15

    Cut the second haggling exchange.

Each comment starts at a marker line, ``[//]: # (case-comment n=1 ...)``. It
is a Markdown link reference definition, so every renderer shows nothing for
it, and agent replies that contain their own headings cannot split a comment
in two. The visible ``###`` line under each marker is written from the
marker's data and dropped again when the file is read.

Numbers are never reused: a case reference is the highest number in
``cases/`` or Proseview's trash plus one, and each case remembers its last
comment number so a deleted comment's number stays retired. Deleting a case
moves its file to ``.proseview/trash/``, so it can be recovered by hand.

Ported and slimmed from holdview's ``cases.py``: no findings, baselines or
snapshots.
"""
from __future__ import annotations

import hashlib
import re
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import quote, unquote

from .lexical import FRONTMATTER_RE
from .repo import atomic_write_text

CASES_DIR = "cases"
FIRST_NUMBER = 1001
PRIORITIES = ("P0", "P1", "P2")
PRIORITY_LABELS = {"P0": "High", "P1": "Medium", "P2": "Low"}
STATUSES = ("open", "closed")
TITLE_MAX = 160
COMMENT_MAX = 200_000

_NUMBER_RE = re.compile(r"CS-([0-9]{1,9})", re.IGNORECASE)
_MARKER_RE = re.compile(r"^\[//\]: # \(case-comment([^()\n]*)\)[ \t]*$", re.MULTILINE)
_PROGRESS_RE = re.compile(r"^## Progress[ \t]*$", re.MULTILINE)
_MARKER_TEXT = "[//]: # (case-comment"
# A line of text that would read back as a comment marker.
_MARKER_LINE_RE = re.compile(r"^\[//\]: # \(case-comment", re.MULTILINE)
# The heading Proseview writes under each marker: "### 3 · You · 2026-…".
_COMMENT_HEADING_RE = re.compile(r"\A### \d+(?: · [^\n]*)?[ \t]*(?:\n|\Z)")
_META_ORDER = ("number", "title", "status", "priority", "created", "updated",
               "scenes", "threads", "resolution", "last_comment")
_COMMENT_KEYS = ("n", "author", "created", "updated", "agent", "model", "source")

_locks: dict[str, threading.Lock] = {}
_locks_guard = threading.Lock()


class CaseError(ValueError):
    """A request the user can fix: a missing case, a stale save, a bad field."""


def _lock(root: Path) -> threading.Lock:
    key = str(Path(root).resolve())
    with _locks_guard:
        return _locks.setdefault(key, threading.Lock())


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _digest(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def normalize_number(value: Any) -> str:
    """``cs-1001`` or ``1001`` -> ``CS-1001``; anything else is an error."""
    text = str(value or "").strip()
    if text.isdigit():
        text = "CS-" + text
    match = _NUMBER_RE.fullmatch(text)
    if not match:
        raise CaseError("Invalid case reference")
    return f"CS-{int(match.group(1))}"


def case_path(root: Path, number: Any) -> Path:
    return Path(root) / CASES_DIR / f"{normalize_number(number)}.md"


def _clean_title(value: Any) -> str:
    return " ".join(str(value or "").split())[:TITLE_MAX]


def _clean_scenes(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    seen: list[str] = []
    for item in value:
        path = str(item or "").strip().replace("\\", "/")
        # "*" is the whole book; a path ending in "/" is a chapter folder.
        if path == "*":
            if path not in seen:
                seen.append(path)
            continue
        if not path or path.startswith("/") or ".." in Path(path).parts:
            continue
        if path not in seen:
            seen.append(path)
    return seen


def _clean_threads(value: Any) -> list[dict[str, str]]:
    """Chats that belong to the case: agent, thread id and a title to show."""
    if not isinstance(value, list):
        return []
    rows: list[dict[str, str]] = []
    for item in value:
        if not isinstance(item, dict):
            continue
        agent = str(item.get("agent") or "").strip().lower()[:40]
        thread_id = str(item.get("thread_id") or "").strip()[:200]
        title = " ".join(str(item.get("title") or "").split())[:200]
        if agent and thread_id and not any(r["agent"] == agent and r["thread_id"] == thread_id for r in rows):
            rows.append({"agent": agent, "thread_id": thread_id, **({"title": title} if title else {})})
    return rows


# --- File format -------------------------------------------------------------

def _comment_heading(meta: dict[str, Any]) -> str:
    author = meta.get("author")
    who = "You" if author == "you" else str(meta.get("agent") or "Agent").strip().title()
    when = str(meta.get("created") or "")[:16].replace("T", " ")
    return f"### {meta['n']} · {who} · {when}".rstrip(" ·")


def _escape_markers(text: str) -> str:
    """Keep a marker-like line in prose from splitting the file on reading."""
    return _MARKER_LINE_RE.sub("[//]: # (case comment", text)


def _render(meta: dict[str, Any], description: str, comments: list[dict[str, Any]]) -> str:
    import yaml

    ordered = {key: meta[key] for key in _META_ORDER if key in meta}
    ordered.update({k: v for k, v in meta.items() if k not in ordered})
    front = yaml.safe_dump(ordered, sort_keys=False, allow_unicode=True, default_flow_style=False, width=1000)
    parts = [f"---\n{front}---\n# {meta['title']}\n"]
    if description.strip():
        parts.append(f"\n{_escape_markers(description.strip())}\n")
    parts.append("\n## Progress\n")
    for comment in comments:
        data = {k: comment[k] for k in _COMMENT_KEYS if comment.get(k) not in (None, "")}
        fields = "".join(f" {k}={quote(str(v), safe='-_.:+@')}" for k, v in data.items())
        body = _escape_markers(comment["body"].strip())
        parts.append(f"\n{_MARKER_TEXT}{fields})\n{_comment_heading(data)}\n\n{body}\n")
    return "".join(parts)


def _parse(raw: str) -> tuple[dict[str, Any], str, list[dict[str, Any]]]:
    import yaml

    match = FRONTMATTER_RE.match(raw)
    if not match:
        raise CaseError("This case file has no frontmatter")
    try:
        meta = yaml.safe_load(match.group(1)) or {}
    except yaml.YAMLError as exc:
        raise CaseError(f"This case file's frontmatter is not valid YAML: {exc}") from None
    if not isinstance(meta, dict):
        raise CaseError("This case file's frontmatter is not a mapping")
    body = raw[match.end():]
    markers = list(_MARKER_RE.finditer(body))
    head = body[:markers[0].start()] if markers else body
    head = re.sub(r"\A\s*# [^\n]*\n?", "", head, count=1)
    # The generated "## Progress" heading is the last one before the first
    # comment; one the writer typed inside the description stays.
    progress = None
    for progress in _PROGRESS_RE.finditer(head):
        pass
    description = (head[:progress.start()] + head[progress.end():] if progress else head).strip()
    comments: list[dict[str, Any]] = []
    for index, marker in enumerate(markers):
        end = markers[index + 1].start() if index + 1 < len(markers) else len(body)
        text = body[marker.end():end].strip("\n")
        text = _COMMENT_HEADING_RE.sub("", text, count=1).strip()
        data = {}
        for pair in marker.group(1).split():
            key, _, value = pair.partition("=")
            if key in _COMMENT_KEYS:
                data[key] = unquote(value)
        try:
            n = int(data.get("n"))
        except (TypeError, ValueError):
            n = 0
        comments.append({**{k: data[k] for k in _COMMENT_KEYS if k in data}, "n": n, "body": text})
    return meta, description, comments


def _normalized_meta(meta: dict[str, Any], number: str) -> dict[str, Any]:
    status = meta.get("status") if meta.get("status") in STATUSES else "open"
    priority = str(meta.get("priority") or "").upper()
    return {
        **meta,
        "number": number,
        "title": _clean_title(meta.get("title")) or number,
        "status": status,
        "priority": priority if priority in PRIORITIES else "P1",
        "created": str(meta.get("created") or ""),
        "updated": str(meta.get("updated") or meta.get("created") or ""),
        "scenes": _clean_scenes(meta.get("scenes")),
        "threads": _clean_threads(meta.get("threads")),
        "resolution": str(meta.get("resolution") or ""),
    }


def _read(root: Path, number: str) -> tuple[dict[str, Any], str, list[dict[str, Any]], str]:
    path = case_path(root, number)
    if not path.is_file():
        raise CaseError("Case not found")
    raw_bytes = path.read_bytes()
    try:
        raw = raw_bytes.decode("utf-8")
    except UnicodeDecodeError:
        raise CaseError("This case file is not UTF-8 text") from None
    meta, description, comments = _parse(raw)
    return _normalized_meta(meta, number), description, comments, _digest(raw_bytes)


def _write(root: Path, meta: dict[str, Any], description: str, comments: list[dict[str, Any]]) -> None:
    path = case_path(root, meta["number"])
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_text(path, _render(meta, description, comments))


def _view(root: Path, meta: dict[str, Any], description: str, comments: list[dict[str, Any]], digest: str) -> dict[str, Any]:
    return {
        **meta,
        "priority_label": PRIORITY_LABELS[meta["priority"]],
        "description": description,
        "comments": comments,
        "comment_count": len(comments),
        "path": f"{CASES_DIR}/{meta['number']}.md",
        "hash": digest,
    }


# --- Public API ----------------------------------------------------------------

def _case_files(root: Path) -> list[tuple[int, Path]]:
    folder = Path(root) / CASES_DIR
    if not folder.is_dir():
        return []
    rows = []
    for path in folder.glob("*.md"):
        match = _NUMBER_RE.fullmatch(path.stem)
        if match and path.stem == f"CS-{int(match.group(1))}":
            rows.append((int(match.group(1)), path))
    return sorted(rows)


def _trashed_numbers(root: Path) -> list[int]:
    numbers = []
    for path in (Path(root) / ".proseview" / "trash").glob(f"*/{CASES_DIR}/CS-*.md"):
        match = _NUMBER_RE.fullmatch(path.stem)
        if match:
            numbers.append(int(match.group(1)))
    return numbers


def list_cases(root: Path) -> dict[str, Any]:
    """Every readable case, most recently updated first.

    A file that cannot be parsed is reported in ``errors`` rather than hiding
    the other cases.
    """
    cases: list[dict[str, Any]] = []
    errors: list[dict[str, str]] = []
    for _, path in _case_files(root):
        try:
            meta, description, comments, digest = _read(root, path.stem)
        except CaseError as exc:
            errors.append({"path": f"{CASES_DIR}/{path.name}", "error": str(exc)})
            continue
        view = _view(root, meta, description, comments, digest)
        view["search_text"] = "\n".join([meta["number"], meta["title"], description, meta["resolution"],
                                         *meta["scenes"], *(c["body"] for c in comments)])
        last = comments[-1] if comments else None
        view["latest_comment"] = {k: last.get(k, "") for k in ("n", "author", "agent", "created")} if last else None
        view.pop("comments")
        cases.append(view)
    cases.sort(key=lambda c: (c["updated"], c["number"]), reverse=True)
    return {"cases": cases, "errors": errors}


def get_case(root: Path, number: Any) -> dict[str, Any]:
    number = normalize_number(number)
    return _view(root, *_read(root, number))


def create_case(root: Path, data: dict[str, Any]) -> dict[str, Any]:
    title = _clean_title(data.get("title"))
    if not title:
        raise CaseError("Give the case a title")
    priority = str(data.get("priority") or "P1").upper()
    if priority not in PRIORITIES:
        raise CaseError("Choose P0, P1 or P2")
    with _lock(root):
        taken = [n for n, _ in _case_files(root)] + _trashed_numbers(root)
        number = f"CS-{max([FIRST_NUMBER - 1, *taken]) + 1}"
        stamp = _now()
        meta = {
            "number": number, "title": title, "status": "open", "priority": priority,
            "created": stamp, "updated": stamp,
            "scenes": _clean_scenes(data.get("scenes")),
            "threads": _clean_threads(data.get("threads")),
            "resolution": "", "last_comment": 0,
        }
        description = str(data.get("description") or "").strip()
        _write(root, meta, description, [])
        return get_case(root, number)


def save_case(root: Path, data: dict[str, Any]) -> dict[str, Any]:
    """Update a case's fields. Refuses to overwrite a newer version."""
    number = normalize_number(data.get("number"))
    with _lock(root):
        meta, description, comments, digest = _read(root, number)
        if data.get("hash") != digest:
            raise CaseError("This case changed since you opened it. Reload it before saving.")
        if "title" in data:
            title = _clean_title(data["title"])
            if not title:
                raise CaseError("Give the case a title")
            meta["title"] = title
        if "status" in data:
            if data["status"] not in STATUSES:
                raise CaseError("Choose open or closed")
            meta["status"] = data["status"]
        if "priority" in data:
            priority = str(data["priority"] or "").upper()
            if priority not in PRIORITIES:
                raise CaseError("Choose P0, P1 or P2")
            meta["priority"] = priority
        if "resolution" in data:
            meta["resolution"] = str(data["resolution"] or "").strip()
        if "scenes" in data:
            meta["scenes"] = _clean_scenes(data["scenes"])
        if "threads" in data:
            meta["threads"] = _clean_threads(data["threads"])
        if "description" in data:
            description = str(data["description"] or "").strip()
        meta["updated"] = _now()
        _write(root, meta, description, comments)
        return get_case(root, number)


def _next_comment_number(meta: dict[str, Any], comments: list[dict[str, Any]]) -> int:
    try:
        last = int(meta.get("last_comment") or 0)
    except (TypeError, ValueError):
        last = 0
    return max([last, *(c["n"] for c in comments)]) + 1


# Comment changes take no ``hash``, unlike save_case(), on purpose: each one
# re-reads the file under the lock and changes only its own comment, so it
# cannot overwrite a newer edit to anything else in the case. An edit or
# delete may send ``expected`` (the text the writer opened) so a comment
# changed elsewhere since is not silently replaced.

def add_comment(root: Path, data: dict[str, Any]) -> dict[str, Any]:
    """Append a progress note, written by the author or kept from an agent reply."""
    number = normalize_number(data.get("number"))
    text = str(data.get("text") or "").strip()
    if not text:
        raise CaseError("Write a comment")
    if len(text) > COMMENT_MAX:
        raise CaseError("This comment is too long")
    agent = str(data.get("agent") or "").strip()[:40]
    with _lock(root):
        meta, description, comments, _ = _read(root, number)
        n = _next_comment_number(meta, comments)
        comment: dict[str, Any] = {"n": n, "author": "agent" if agent else "you", "created": _now(), "body": text}
        if agent:
            comment["agent"] = agent
            for key, limit in (("model", 120), ("source", 300)):
                value = str(data.get(key) or "").strip()[:limit]
                if value:
                    comment[key] = value
        comments.append(comment)
        if agent and comment.get("source"):
            # A kept reply ties its conversation to the case.
            meta["threads"] = _clean_threads(meta["threads"] + [
                {"agent": agent, "thread_id": comment["source"], "title": data.get("thread_title")}])
        meta["last_comment"] = n
        meta["updated"] = comment["created"]
        _write(root, meta, description, comments)
        return get_case(root, number)


def _check_expected(comment: dict[str, Any], data: dict[str, Any]) -> None:
    expected = data.get("expected")
    if expected is not None and str(expected).strip() != comment["body"].strip():
        raise CaseError("This comment changed since you opened it. Reload the case and try again.")


def _find_comment(comments: list[dict[str, Any]], n: Any) -> dict[str, Any]:
    try:
        wanted = int(n)
    except (TypeError, ValueError):
        raise CaseError("Choose a comment in this case") from None
    comment = next((c for c in comments if c["n"] == wanted), None)
    if comment is None:
        raise CaseError("Choose a comment in this case")
    return comment


def edit_comment(root: Path, data: dict[str, Any]) -> dict[str, Any]:
    number = normalize_number(data.get("number"))
    text = str(data.get("text") or "").strip()
    if not text:
        raise CaseError("Write a comment")
    if len(text) > COMMENT_MAX:
        raise CaseError("This comment is too long")
    with _lock(root):
        meta, description, comments, _ = _read(root, number)
        comment = _find_comment(comments, data.get("n"))
        _check_expected(comment, data)
        comment["body"] = text
        comment["updated"] = meta["updated"] = _now()
        _write(root, meta, description, comments)
        return get_case(root, number)


def delete_comment(root: Path, data: dict[str, Any]) -> dict[str, Any]:
    number = normalize_number(data.get("number"))
    with _lock(root):
        meta, description, comments, _ = _read(root, number)
        comment = _find_comment(comments, data.get("n"))
        _check_expected(comment, data)
        meta["last_comment"] = _next_comment_number(meta, comments) - 1
        comments.remove(comment)
        meta["updated"] = _now()
        _write(root, meta, description, comments)
        return get_case(root, number)


def delete_case(root: Path, data: dict[str, Any]) -> dict[str, Any]:
    """Move a case file to Proseview's trash; its number stays retired.

    A broken file can be deleted too, so a stale ``hash`` is only checked
    when one is given.
    """
    number = normalize_number(data.get("number"))
    root = Path(root)
    with _lock(root):
        source = case_path(root, number)
        if not source.is_file():
            raise CaseError("Case not found")
        if data.get("hash") and _digest(source.read_bytes()) != data.get("hash"):
            raise CaseError("This case changed since you opened it. Reload it before deleting.")
        resolved = root.resolve()
        internal = resolved / ".proseview"
        trash = internal / "trash"
        if internal.is_symlink() or trash.is_symlink():
            raise CaseError("Proseview Trash must not be a symlink")
        stamp = datetime.now(tz=timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        destination = trash / f"{stamp}-{uuid.uuid4().hex[:8]}" / CASES_DIR / source.name
        destination.parent.mkdir(parents=True, exist_ok=False)
        source.rename(destination)
        return {"number": number, "path": f"{CASES_DIR}/{source.name}",
                "trash_path": destination.relative_to(resolved).as_posix()}
