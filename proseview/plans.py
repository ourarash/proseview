"""Plans: small Markdown tickets for tracking work on a scene or plan.

Each plan is one Markdown file in the book's top-level ``plans/`` folder,
named by its reference (``plans/PL-1001.md``). The file stays readable on its
own and in git:

    ---
    number: PL-1001
    title: Chapter 3 pacing
    status: open
    priority: P1
    ...
    ---
    # Chapter 3 pacing

    The description, written by the author.

    ## Progress

    [//]: # (plan-comment n=1 author=you created=2026-12-22T10:15:00-08:00)
    ### 1 · You · 2026-12-22 10:15

    Cut the second haggling exchange.

Each comment starts at a marker line, ``[//]: # (plan-comment n=1 ...)``. It
is a Markdown link reference definition, so every renderer shows nothing for
it, and agent replies that contain their own headings cannot split a comment
in two. The visible ``###`` line under each marker is written from the
marker's data and dropped again when the file is read.

The folder may hold the writer's own planning notes too: only files named
``PL-<number>.md`` are plans, and the rest are never read or changed. Plans
were once cases, kept as ``cases/CS-1001.md``; a book that still has those
gets them moved here the first time its plans are listed.

Numbers are never reused: a plan reference is the highest number in
``plans/`` or Proseview's trash plus one, and each plan remembers its last
comment number so a deleted comment's number stays retired. Deleting a plan
moves its file to ``.proseview/trash/``, so it can be recovered by hand.

Ported and slimmed from holdview's ``plans.py``: no findings, baselines or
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

PLANS_DIR = "plans"
FIRST_NUMBER = 1001
PRIORITIES = ("P0", "P1", "P2")
PRIORITY_LABELS = {"P0": "High", "P1": "Medium", "P2": "Low"}
STATUSES = ("open", "closed")
# What kind of plan it is. A file with no type is a revision, as every plan
# was before types; an idea is a thought caught on the fly. Every type has a
# priority; an idea saved before ideas had one reads as P1.
TYPES = ("idea", "revision", "research")
DEFAULT_TYPE = "revision"
TITLE_MAX = 160
COMMENT_MAX = 200_000

_NUMBER_RE = re.compile(r"PL-([0-9]{1,9})", re.IGNORECASE)
_MARKER_RE = re.compile(r"^\[//\]: # \((?:plan|case)-comment([^()\n]*)\)[ \t]*$", re.MULTILINE)
_PROGRESS_RE = re.compile(r"^## Progress[ \t]*$", re.MULTILINE)
_MARKER_TEXT = "[//]: # (plan-comment"
# A line of text that would read back as a comment marker.
_MARKER_LINE_RE = re.compile(r"^\[//\]: # \((?:plan|case)-comment", re.MULTILINE)
# The heading Proseview writes under each marker: "### 3 · You · 2026-…".
_COMMENT_HEADING_RE = re.compile(r"\A### \d+(?: · [^\n]*)?[ \t]*(?:\n|\Z)")
COMMENT_REF_RE = re.compile(rf"^{re.escape(PLANS_DIR)}/(PL-[0-9]{{1,9}})\.md#comment-([1-9][0-9]*)$", re.IGNORECASE)
# A checklist step: a Markdown task item, "- [ ] Draft the reply (~30m)".
_STEP_RE = re.compile(r"^[ \t]*(?:>[ \t]*)*(?:[-*+]|\d{1,9}[.)])[ \t]+\[([ xX])\][ \t]+(\S.*?)[ \t]*$")
_STEP_BREAK_RE = re.compile(r"^[ \t]*(?:>[ \t]*)*(?:(?:[-*+]|\d{1,9}[.)])[ \t]|#{1,6}[ \t]|$)")
_FENCE_RE = re.compile(r"^[ \t]*(?:>[ \t]*)*(?:(?:[-*+]|\d{1,9}[.)])[ \t]+)?(`{3,}|~{3,})(.*)$")
_HTML_COMMENT_RE = re.compile(r"<!--.*?(?:-->|\Z)", re.DOTALL)
# A step's time guess, at the end of a line: (~30m), (~2h), (~1.5h), (~1h 30m).
_STEP_TIME_RE = re.compile(r"\(~(?=\d)(?:(\d{1,3}(?:\.\d+)?)h)?[ ]?(?:(\d{1,4})m)?\)[ \t]*$", re.MULTILINE)
_META_ORDER = ("number", "title", "type", "status", "priority", "parent", "related", "created", "updated",
               "scenes", "threads", "resolution", "last_comment")
_COMMENT_KEYS = ("n", "author", "created", "updated", "agent", "model", "source")

_locks: dict[str, threading.Lock] = {}
_locks_guard = threading.Lock()


class PlanError(ValueError):
    """A request the user can fix: a missing plan, a stale save, a bad field."""


def _lock(root: Path) -> threading.Lock:
    key = str(Path(root).resolve())
    with _locks_guard:
        return _locks.setdefault(key, threading.Lock())


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _digest(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def normalize_number(value: Any) -> str:
    """``pl-1001`` or ``1001`` -> ``PL-1001``; anything else is an error."""
    text = str(value or "").strip()
    if text.isdigit():
        text = "PL-" + text
    match = _NUMBER_RE.fullmatch(text)
    if not match:
        raise PlanError("Invalid plan reference")
    return f"PL-{int(match.group(1))}"


def plan_path(root: Path, number: Any) -> Path:
    return Path(root) / PLANS_DIR / f"{normalize_number(number)}.md"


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
    """Chats that belong to the plan: agent, thread id and a title to show."""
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
    """Keep a marker-like line in prose from splitting the file on reading.

    The old ``case-comment`` form is escaped too, on purpose and even in a code
    block: ``_MARKER_RE`` still reads it, so left alone it would split the file.
    """
    return _MARKER_LINE_RE.sub("[//]: # (plan comment", text)


def _render(meta: dict[str, Any], description: str, comments: list[dict[str, Any]]) -> str:
    import yaml

    ordered = {key: meta[key] for key in _META_ORDER if key in meta}
    ordered.update({k: v for k, v in meta.items() if k not in ordered})
    # Bookkeeping with nothing to say stays out of the file: no conclusion
    # yet, no comments yet, no linked chats.
    for key, empty in (("resolution", ""), ("last_comment", 0), ("threads", []), ("related", []), ("parent", None)):
        if key in ordered and ordered[key] in (empty, None):
            del ordered[key]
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
        raise PlanError("This plan file has no frontmatter")
    try:
        meta = yaml.safe_load(match.group(1)) or {}
    except yaml.YAMLError as exc:
        raise PlanError(f"This plan file's frontmatter is not valid YAML: {exc}") from None
    if not isinstance(meta, dict):
        raise PlanError("This plan file's frontmatter is not a mapping")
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


def parse_comment_ref(value: str) -> tuple[str, int] | None:
    """Parse ``plans/PL-1001.md#comment-3`` into ``("PL-1001", 3)``."""
    match = COMMENT_REF_RE.fullmatch(str(value or "").strip())
    if not match:
        return None
    return normalize_number(match.group(1)), int(match.group(2))


def comment_line_ranges(raw: str) -> dict[int, tuple[int, int]]:
    """Return 1-based inclusive ``(start_line, end_line)`` for each comment."""
    text = raw.replace("\r\n", "\n")
    match = FRONTMATTER_RE.match(text)
    if not match:
        return {}
    body_offset = match.end()
    body = text[body_offset:]
    markers = list(_MARKER_RE.finditer(body))
    ranges: dict[int, tuple[int, int]] = {}
    for index, marker in enumerate(markers):
        end = markers[index + 1].start() if index + 1 < len(markers) else len(body)
        chunk = body[marker.start():end].rstrip("\n")
        if not chunk:
            continue
        start_abs = body_offset + marker.start()
        end_abs = body_offset + marker.start() + len(chunk)
        start_line = text.count("\n", 0, start_abs) + 1
        end_line = text.count("\n", 0, end_abs) + 1
        data = {}
        for pair in marker.group(1).split():
            key, _, value = pair.partition("=")
            if key == "n":
                data[key] = unquote(value)
        try:
            n = int(data.get("n"))
        except (TypeError, ValueError):
            continue
        if n > 0:
            ranges[n] = (start_line, end_line)
    return ranges


def resolve_comment_mention(root: Path, number: Any, n: Any) -> dict[str, Any]:
    """Resolve one plan comment for chat context, including its file line range."""
    number = normalize_number(number)
    try:
        wanted = int(n)
    except (TypeError, ValueError):
        raise PlanError("Choose a comment in this plan") from None
    if wanted < 1:
        raise PlanError("Choose a comment in this plan")
    path = plan_path(root, number)
    if not path.is_file():
        raise PlanError("Plan not found")
    try:
        raw = path.read_bytes().decode("utf-8").replace("\r\n", "\n")
    except UnicodeDecodeError:
        raise PlanError("This plan file is not UTF-8 text") from None
    meta, _, comments = _parse(raw)
    meta = _normalized_meta(meta, number)
    comment = _find_comment(comments, wanted)
    ranges = comment_line_ranges(raw)
    start_line, end_line = ranges.get(wanted, (1, 1))
    rel = f"{PLANS_DIR}/{number}.md"
    return {
        "number": number,
        "path": rel,
        "ref": f"{rel}#comment-{wanted}",
        "title": meta["title"],
        "n": wanted,
        "author": str(comment.get("author") or "you"),
        "agent": str(comment.get("agent") or ""),
        "created": str(comment.get("created") or ""),
        "body": str(comment.get("body") or ""),
        "start_line": start_line,
        "end_line": end_line,
    }


def _parent_number(value: Any) -> str | None:
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    return normalize_number(value)


def _clean_related(value: Any, own_number: str = "") -> list[str]:
    """Read-time cleanup for ``related:``; skips malformed, self, and duplicate refs."""
    if not isinstance(value, list):
        return []
    seen: list[str] = []
    for item in value:
        try:
            ref = normalize_number(item)
        except PlanError:
            continue
        if ref == own_number or ref in seen:
            continue
        seen.append(ref)
    return seen


def _validate_related(value: Any, number: str) -> list[str]:
    if value is None:
        return []
    if not isinstance(value, list):
        raise PlanError("related must be a list of plan numbers")
    seen: list[str] = []
    for item in value:
        ref = normalize_number(item)
        if ref == number:
            raise PlanError("A plan cannot be related to itself.")
        if ref not in seen:
            seen.append(ref)
    return seen


def _normalized_meta(meta: dict[str, Any], number: str) -> dict[str, Any]:
    status = meta.get("status") if meta.get("status") in STATUSES else "open"
    priority = str(meta.get("priority") or "").upper()
    kind = str(meta.get("type") or "").strip().lower()
    if "parent" in meta:
        try:
            meta = {**meta, "parent": _parent_number(meta["parent"])}
        except PlanError:
            # Keep a malformed reference from an external edit available to repair.
            pass
    return {
        **meta,
        "number": number,
        "title": _clean_title(meta.get("title")) or number,
        "type": kind if kind in TYPES else DEFAULT_TYPE,
        "status": status,
        "priority": priority if priority in PRIORITIES else "P1",
        "created": str(meta.get("created") or ""),
        "updated": str(meta.get("updated") or meta.get("created") or ""),
        "related": _clean_related(meta.get("related"), number),
        "scenes": _clean_scenes(meta.get("scenes")),
        "threads": _clean_threads(meta.get("threads")),
        "resolution": str(meta.get("resolution") or ""),
    }


def _read(root: Path, number: str) -> tuple[dict[str, Any], str, list[dict[str, Any]], str]:
    path = plan_path(root, number)
    if not path.is_file():
        raise PlanError("Plan not found")
    try:
        raw_bytes = path.read_bytes()
    except FileNotFoundError:
        raise PlanError("Plan not found") from None
    try:
        raw = raw_bytes.decode("utf-8")
    except UnicodeDecodeError:
        raise PlanError("This plan file is not UTF-8 text") from None
    # A plan edited by hand on Windows has \r\n line endings.
    meta, description, comments = _parse(raw.replace("\r\n", "\n"))
    return _normalized_meta(meta, number), description, comments, _digest(raw_bytes)


def _write(root: Path, meta: dict[str, Any], description: str, comments: list[dict[str, Any]]) -> None:
    path = plan_path(root, meta["number"])
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_text(path, _render(meta, description, comments))


def _step_spans(text: str) -> list[dict[str, Any]]:
    """The checklist steps in Markdown, in order, with where each box's mark is.

    Task items inside code blocks and HTML comments are text, not steps.
    """
    masked = _HTML_COMMENT_RE.sub(lambda m: re.sub(r"[^\n]", " ", m.group(0)), text)
    rows: list[dict[str, Any]] = []
    fence = ""
    open_step = False
    offset = 0
    for line in masked.split("\n"):
        start, offset = offset, offset + len(line) + 1
        mark = _FENCE_RE.match(line)
        if fence:
            if mark and mark.group(1)[0] == fence[0] and len(mark.group(1)) >= len(fence) and not mark.group(2).strip():
                fence = ""
            continue
        if mark:
            fence, open_step = mark.group(1), False
            continue
        step = _STEP_RE.match(line)
        if step:
            rows.append({"checked": step.group(1) != " ", "text": step.group(2), "at": start + step.start(1)})
            open_step = True
        elif _STEP_BREAK_RE.match(line):
            open_step = False
        elif open_step:
            rows[-1]["text"] += "\n" + line.strip()
    return rows


def checklist(description: str) -> list[dict[str, Any]]:
    """A plan's steps: whether each is done, its text and its time guess.

    ``minutes`` is None for a step without a guess: nothing is made up for it.
    """
    steps = []
    for row in _step_spans(description):
        time = _STEP_TIME_RE.search(row["text"])
        minutes = round(float(time.group(1) or 0) * 60 + int(time.group(2) or 0)) if time else 0
        text = row["text"]
        if time and minutes:
            text = (text[:time.start()].rstrip() + text[time.end():]).strip()
        steps.append({"checked": row["checked"], "text": text, "minutes": minutes or None})
    return steps


def _view(root: Path, meta: dict[str, Any], description: str, comments: list[dict[str, Any]], digest: str) -> dict[str, Any]:
    meta = dict(meta)
    parent = meta.pop("parent", None)
    if parent is not None:
        try:
            meta["parent"] = _parent_number(parent)
        except PlanError:
            meta["parent_error"] = "Invalid parent reference"
    return {
        **meta,
        "priority_label": PRIORITY_LABELS[meta["priority"]],
        "type_label": meta["type"].title(),
        "description": description,
        "steps": checklist(description),
        "comments": comments,
        "comment_count": len(comments),
        "path": f"{PLANS_DIR}/{meta['number']}.md",
        "hash": digest,
    }


# --- Public API ----------------------------------------------------------------

def _plan_files(root: Path) -> list[tuple[int, Path]]:
    folder = Path(root) / PLANS_DIR
    if not folder.is_dir():
        return []
    rows = []
    for path in folder.glob("*.md"):
        match = _NUMBER_RE.fullmatch(path.stem)
        if match and path.stem == f"PL-{int(match.group(1))}":
            rows.append((int(match.group(1)), path))
    return sorted(rows)


def _adopt_cases(root: Path) -> None:
    """Move ``cases/CS-1001.md`` files from before the rename to ``plans/``.

    A case keeps its number unless a plan already has it. Only the ``number:``
    line changes. A file that cannot be moved stays where it is.
    """
    folder = Path(root) / "cases"
    if not folder.is_dir():
        return
    with _lock(root):
        for path in sorted(folder.glob("CS-*.md")):
            match = re.fullmatch(r"CS-([1-9][0-9]{0,8})", path.stem)
            if not match:
                continue
            try:
                raw = path.read_bytes().decode("utf-8")
                front = FRONTMATTER_RE.match(raw)
                if not front or not re.search(r"^number:", front.group(0), re.MULTILINE):
                    continue
                number = int(match.group(1))
                taken = [n for n, _ in _plan_files(root)]
                if number in taken:
                    others = [int(p.stem[3:]) for p in folder.glob("CS-*.md") if p.stem[3:].isdigit()]
                    number = max([*taken, *_trashed_numbers(root), *others]) + 1
                head = re.sub(r"^number:.*$", f"number: PL-{number}", front.group(0), count=1, flags=re.MULTILINE)
                target = plan_path(root, number)
                target.parent.mkdir(parents=True, exist_ok=True)
                atomic_write_text(target, head + raw[front.end():])
                path.unlink()
            except (OSError, UnicodeDecodeError):
                continue
        try:
            folder.rmdir()  # only when nothing else is in it
        except OSError:
            pass


def _trashed_numbers(root: Path) -> list[int]:
    numbers = []
    trash = Path(root) / ".proseview" / "trash"
    # Cases deleted before cases were renamed plans keep their numbers retired too.
    for path in [*trash.glob(f"*/{PLANS_DIR}/PL-*.md"), *trash.glob("*/cases/CS-*.md")]:
        match = re.fullmatch(r"(?:PL|CS)-([0-9]{1,9})", path.stem, re.IGNORECASE)
        if match:
            numbers.append(int(match.group(1)))
    return numbers


def list_plans(root: Path) -> dict[str, Any]:
    """Every readable plan, most recently updated first.

    A file that cannot be parsed is reported in ``errors`` rather than hiding
    the other plans.
    """
    _adopt_cases(root)
    plans: list[dict[str, Any]] = []
    errors: list[dict[str, str]] = []
    for _, path in _plan_files(root):
        try:
            meta, description, comments, digest = _read(root, path.stem)
        except PlanError as exc:
            errors.append({"path": f"{PLANS_DIR}/{path.name}", "error": str(exc)})
            continue
        view = _view(root, meta, description, comments, digest)
        view["search_text"] = "\n".join([meta["number"], meta["title"], description, meta["resolution"],
                                         *meta["scenes"], *(c["body"] for c in comments)])
        last = comments[-1] if comments else None
        view["latest_comment"] = {k: last.get(k, "") for k in ("n", "author", "agent", "created")} if last else None
        view.pop("comments")
        plans.append(view)
    plans.sort(key=lambda c: (c["updated"], c["number"]), reverse=True)
    return {"plans": plans, "errors": errors}


def get_plan(root: Path, number: Any) -> dict[str, Any]:
    number = normalize_number(number)
    return _view(root, *_read(root, number))


def _clean_type(value: Any) -> str:
    kind = str(value or DEFAULT_TYPE).strip().lower()
    if kind not in TYPES:
        raise PlanError("Choose Idea, Revision or Research")
    return kind


def _validate_parent(root: Path, number: str, value: Any, previous: Any = None) -> None:
    """Check a changed relationship under the book's plan write lock."""
    if type(value) is type(previous) and value == previous:
        return
    parent = _parent_number(value)
    if parent is None:
        return
    try:
        old_parent = _parent_number(previous)
    except PlanError:
        raise PlanError("Remove the invalid parent link before adding a parent.") from None
    if parent == old_parent:
        return
    if old_parent is not None:
        raise PlanError(f"{number} is already a subplan of {old_parent}. Detach it first.")
    if parent == number:
        raise PlanError("A plan cannot be its own parent.")
    try:
        parent_meta, _, _, _ = _read(root, parent)
    except PlanError:
        raise PlanError(f"Parent plan {parent} is missing or unreadable.") from None
    if (above := parent_meta.get("parent")) is not None:
        try:
            above = _parent_number(above)
        except PlanError:
            raise PlanError(f"{parent} has an invalid parent link. Detach it first.") from None
        raise PlanError(f"{parent} is already a subplan of {above}.")
    for _, path in _plan_files(root):
        try:
            other, _, _, _ = _read(root, path.stem)
        except PlanError:
            continue
        if other.get("parent") == number:
            raise PlanError(f"{number} already has subplans and cannot have a parent.")


def create_plan(root: Path, data: dict[str, Any]) -> dict[str, Any]:
    title = _clean_title(data.get("title"))
    if not title:
        raise PlanError("Give the plan a title")
    kind = _clean_type(data.get("type"))
    priority = str(data.get("priority") or "P1").upper()
    if priority not in PRIORITIES:
        raise PlanError("Choose P0, P1 or P2")
    _adopt_cases(root)
    with _lock(root):
        taken = [n for n, _ in _plan_files(root)] + _trashed_numbers(root)
        number = f"PL-{max([FIRST_NUMBER - 1, *taken]) + 1}"
        parent = _parent_number(data.get("parent"))
        _validate_parent(root, number, parent)
        related = _validate_related(data.get("related"), number)
        stamp = _now()
        meta = {
            "number": number, "title": title, "type": kind, "status": "open", "priority": priority,
            "created": stamp, "updated": stamp, "parent": parent, "related": related,
            "scenes": _clean_scenes(data.get("scenes")),
            "threads": _clean_threads(data.get("threads")),
            "resolution": "", "last_comment": 0,
        }
        description = str(data.get("description") or "").strip()
        _write(root, meta, description, [])
        return get_plan(root, number)


def save_plan(root: Path, data: dict[str, Any]) -> dict[str, Any]:
    """Update a plan's fields. Refuses to overwrite a newer version."""
    number = normalize_number(data.get("number"))
    with _lock(root):
        meta, description, comments, digest = _read(root, number)
        if data.get("hash") != digest:
            raise PlanError("This plan changed since you opened it. Reload it before saving.")
        if "title" in data:
            title = _clean_title(data["title"])
            if not title:
                raise PlanError("Give the plan a title")
            meta["title"] = title
        if "type" in data:
            meta["type"] = _clean_type(data["type"])
        if "status" in data:
            if data["status"] not in STATUSES:
                raise PlanError("Choose open or closed")
            meta["status"] = data["status"]
        if "priority" in data:
            priority = str(data["priority"] or "").upper()
            if priority not in PRIORITIES:
                raise PlanError("Choose P0, P1 or P2")
            meta["priority"] = priority
        if "resolution" in data:
            meta["resolution"] = str(data["resolution"] or "").strip()
        if "scenes" in data:
            meta["scenes"] = _clean_scenes(data["scenes"])
        if "threads" in data:
            meta["threads"] = _clean_threads(data["threads"])
        if "parent" in data:
            parent = _parent_number(data["parent"])
            _validate_parent(root, number, parent, meta.get("parent"))
            meta["parent"] = parent
        if "related" in data:
            meta["related"] = _validate_related(data["related"], number)
        if "description" in data:
            description = str(data["description"] or "").strip()
        meta["updated"] = _now()
        _write(root, meta, description, comments)
        return get_plan(root, number)


def tick_step(root: Path, data: dict[str, Any]) -> dict[str, Any]:
    """Tick or untick one checklist step.

    Changes only that box and the ``updated`` line, so a file the writer
    formatted by hand stays as they wrote it. Like a comment change it takes no
    ``hash``: it re-reads the file under the lock and refuses when the step at
    ``index`` is no longer the one the writer clicked.
    """
    number = normalize_number(data.get("number"))
    index = data.get("index")
    checked = data.get("checked")
    if type(index) is not int or index < 0 or type(checked) is not bool:
        raise PlanError("Choose a step in this plan's checklist")
    with _lock(root):
        meta, description, _, _ = _read(root, number)
        steps = checklist(description)
        if index >= len(steps) or steps[index]["text"] != data.get("text"):
            raise PlanError("This checklist changed since you opened it. Reload the plan and try again.")
        if steps[index]["checked"] == checked:
            return get_plan(root, number)
        path = plan_path(root, number)
        raw = path.read_bytes().decode("utf-8").replace("\r\n", "\n")
        front = FRONTMATTER_RE.match(raw)
        head, body = raw[:front.end()], raw[front.end():]
        first_comment = _MARKER_RE.search(body)
        spans = _step_spans(body[:first_comment.start()] if first_comment else body)
        at = spans[index]["at"]
        body = body[:at] + ("x" if checked else " ") + body[at + 1:]
        head = re.sub(r"^updated:.*$", f"updated: '{_now()}'", head, count=1, flags=re.MULTILINE)
        # atomic_write_text() puts Windows line endings back.
        atomic_write_text(path, head + body)
        return get_plan(root, number)


def get_plan_source(root: Path, number: Any) -> dict[str, Any]:
    """A plan file's Markdown as written, for editing it whole."""
    number = normalize_number(number)
    path = plan_path(root, number)
    if not path.is_file():
        raise PlanError("Plan not found")
    raw = path.read_bytes()
    try:
        source = raw.decode("utf-8")
    except UnicodeDecodeError:
        raise PlanError("This plan file is not UTF-8 text") from None
    return {"number": number, "path": f"{PLANS_DIR}/{number}.md", "source": source, "hash": _digest(raw)}


def save_plan_source(root: Path, data: dict[str, Any]) -> dict[str, Any]:
    """Replace a plan file with Markdown the writer edited whole.

    Refuses a newer file, and Markdown that would no longer read as a plan,
    so a slip in the frontmatter never leaves a broken plan behind.
    """
    number = normalize_number(data.get("number"))
    source = data.get("source")
    if not isinstance(source, str) or not source.strip():
        raise PlanError("The plan file can't be empty")
    with _lock(root):
        previous = get_plan_source(root, number)
        if previous["hash"] != data.get("hash"):
            raise PlanError("This plan changed since you opened it. Reload it before saving.")
        try:
            old_meta, _, _ = _parse(previous["source"])
        except PlanError:
            old_meta = {}
        try:
            meta, _, _ = _parse(source)
            _validate_parent(root, number, meta.get("parent"), old_meta.get("parent"))
            if "related" in meta:
                _validate_related(meta["related"], number)
        except PlanError as exc:
            raise PlanError(f"Not saved: {exc}") from None
        atomic_write_text(plan_path(root, number), source.rstrip("\n") + "\n")
        return get_plan(root, number)


def _next_comment_number(meta: dict[str, Any], comments: list[dict[str, Any]]) -> int:
    try:
        last = int(meta.get("last_comment") or 0)
    except (TypeError, ValueError):
        last = 0
    return max([last, *(c["n"] for c in comments)]) + 1


# Comment changes take no ``hash``, unlike save_plan(), on purpose: each one
# re-reads the file under the lock and changes only its own comment, so it
# cannot overwrite a newer edit to anything else in the plan. An edit or
# delete may send ``expected`` (the text the writer opened) so a comment
# changed elsewhere since is not silently replaced.

def add_comment(root: Path, data: dict[str, Any]) -> dict[str, Any]:
    """Append a progress note, written by the author or kept from an agent reply."""
    number = normalize_number(data.get("number"))
    text = str(data.get("text") or "").strip()
    if not text:
        raise PlanError("Write a comment")
    if len(text) > COMMENT_MAX:
        raise PlanError("This comment is too long")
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
            # A kept reply ties its conversation to the plan.
            meta["threads"] = _clean_threads(meta["threads"] + [
                {"agent": agent, "thread_id": comment["source"], "title": data.get("thread_title")}])
        meta["last_comment"] = n
        meta["updated"] = comment["created"]
        _write(root, meta, description, comments)
        return get_plan(root, number)


def _check_expected(comment: dict[str, Any], data: dict[str, Any]) -> None:
    expected = data.get("expected")
    if expected is not None and str(expected).strip() != comment["body"].strip():
        raise PlanError("This comment changed since you opened it. Reload the plan and try again.")


def _find_comment(comments: list[dict[str, Any]], n: Any) -> dict[str, Any]:
    try:
        wanted = int(n)
    except (TypeError, ValueError):
        raise PlanError("Choose a comment in this plan") from None
    comment = next((c for c in comments if c["n"] == wanted), None)
    if comment is None:
        raise PlanError("Choose a comment in this plan")
    return comment


def edit_comment(root: Path, data: dict[str, Any]) -> dict[str, Any]:
    number = normalize_number(data.get("number"))
    text = str(data.get("text") or "").strip()
    if not text:
        raise PlanError("Write a comment")
    if len(text) > COMMENT_MAX:
        raise PlanError("This comment is too long")
    with _lock(root):
        meta, description, comments, _ = _read(root, number)
        comment = _find_comment(comments, data.get("n"))
        _check_expected(comment, data)
        comment["body"] = text
        comment["updated"] = meta["updated"] = _now()
        _write(root, meta, description, comments)
        return get_plan(root, number)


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
        return get_plan(root, number)


def delete_plan(root: Path, data: dict[str, Any]) -> dict[str, Any]:
    """Move a plan file to Proseview's trash; its number stays retired.

    A broken file can be deleted too, so a stale ``hash`` is only checked
    when one is given.
    """
    number = normalize_number(data.get("number"))
    root = Path(root)
    with _lock(root):
        source = plan_path(root, number)
        if not source.is_file():
            raise PlanError("Plan not found")
        if data.get("hash") and _digest(source.read_bytes()) != data.get("hash"):
            raise PlanError("This plan changed since you opened it. Reload it before deleting.")
        resolved = root.resolve()
        internal = resolved / ".proseview"
        trash = internal / "trash"
        if internal.is_symlink() or trash.is_symlink():
            raise PlanError("Proseview Trash must not be a symlink")
        stamp = datetime.now(tz=timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        destination = trash / f"{stamp}-{uuid.uuid4().hex[:8]}" / PLANS_DIR / source.name
        destination.parent.mkdir(parents=True, exist_ok=False)
        source.rename(destination)
        return {"number": number, "path": f"{PLANS_DIR}/{source.name}",
                "trash_path": destination.relative_to(resolved).as_posix()}
