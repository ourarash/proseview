"""Find and replace across the book.

Three steps, so nothing is written that the writer has not seen:

* :func:`preview` lists every match, file by file, with a little context and
  a fingerprint of each file as it was read.
* :func:`apply` replaces only the matches the writer kept ticked, and only in
  files whose fingerprint still matches: a file changed since the preview is
  reported as a conflict and left alone. Each file is backed up first, as a
  save is, so scene history can restore it.
* :func:`undo` puts every file of one replace back, unless it has changed
  again since.

Matching is literal (no regular expressions). Frontmatter is left out unless
asked for, so ``title:`` and ``pov:`` fields change only on purpose; TODO and
NOTE comments are searched, since a renamed character is renamed there too.
"""

from __future__ import annotations

import re
import threading
import uuid
from collections import OrderedDict
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .config import Config
from .repo import (
    atomic_write_text,
    build_sidebar_tree,
    file_fingerprint,
    read_repo_text,
    record_file_backup,
    require_utf8_file,
    resolve_visible_repository_path,
    sidebar_files,
)

#: Matches shown in a preview, across all files. Apply re-finds matches itself,
#: so the cap limits what is listed, never what is checked.
MAX_PREVIEW_MATCHES = 2000
#: Characters of context shown on each side of a match.
CONTEXT_CHARS = 48
#: Replaces that can still be undone, newest kept.
MAX_UNDO = 10

MARKDOWN_SUFFIXES = (".md", ".markdown")
BACKUP_SOURCE = "Find and replace"
UNDO_BACKUP_SOURCE = "Undo find and replace"

_LOCK = threading.Lock()
_UNDO: OrderedDict[str, list[tuple[Path, str, str, str]]] = OrderedDict()


class ReplaceError(ValueError):
    """A request that cannot be carried out, with a reason to show."""


@dataclass(frozen=True)
class ReplaceOptions:
    find: str
    replace: str = ""
    match_case: bool = True
    whole_word: bool = True
    preserve_case: bool = False
    include_frontmatter: bool = False
    #: ``"scenes"`` for the manuscript only, ``"all"`` for every Markdown file
    #: the sidebar lists (story bible, notes, plans) as well.
    scope: str = "scenes"
    #: For ``"scene"`` and ``"chapter"``: the scene the writer has open, as
    #: its scene path; the chapter is that scene's folder.
    within: str = ""

    @classmethod
    def from_body(cls, body: dict[str, Any]) -> "ReplaceOptions":
        find = body.get("find")
        if not isinstance(find, str) or not find.strip():
            raise ReplaceError("Type what to find.")
        if "\n" in find:
            raise ReplaceError("Find works within a line; leave out line breaks.")
        replace = body.get("replace", "")
        if not isinstance(replace, str):
            raise ReplaceError("replace must be text")
        scope = str(body.get("scope") or "scenes")
        if scope not in {"scenes", "all", "scene", "chapter"}:
            raise ReplaceError("scope must be 'scenes', 'all', 'scene' or 'chapter'")
        within = str(body.get("within") or "").strip().strip("/")
        if scope in {"scene", "chapter"} and not within:
            raise ReplaceError("Open a scene to replace within it or its chapter.")
        return cls(
            find=find,
            replace=replace,
            match_case=bool(body.get("match_case", True)),
            whole_word=bool(body.get("whole_word", True)),
            preserve_case=bool(body.get("preserve_case", False)),
            include_frontmatter=bool(body.get("include_frontmatter", False)),
            scope=scope,
            within=within,
        )


def compile_pattern(opts: ReplaceOptions) -> re.Pattern[str]:
    pattern = re.escape(opts.find)
    if opts.whole_word:
        # Lookarounds rather than \b, so a phrase that starts or ends with
        # punctuation ("Mr." or "-ish") still matches as a whole.
        pattern = rf"(?<!\w){pattern}(?!\w)"
    return re.compile(pattern, 0 if opts.match_case else re.IGNORECASE)


def replacement_for(matched: str, opts: ReplaceOptions) -> str:
    """The text that replaces *matched*: as typed, or shaped like the match."""
    replace = opts.replace
    if not opts.preserve_case or not replace:
        return replace
    letters = [c for c in matched if c.isalpha()]
    if len(letters) > 1 and all(c.isupper() for c in letters):
        return replace.upper()
    if letters and letters[0].isupper():
        return replace[0].upper() + replace[1:]
    if letters and all(c.islower() for c in letters):
        return replace[0].lower() + replace[1:]
    return replace


def frontmatter_end(raw: str) -> int:
    """Offset just past a leading ``---`` frontmatter block, or 0 without one."""
    if not raw.startswith("---"):
        return 0
    first_break = raw.find("\n")
    if first_break < 0 or raw[:first_break].strip() != "---":
        return 0
    offset = first_break + 1
    while offset < len(raw):
        line_end = raw.find("\n", offset)
        line_end = len(raw) if line_end < 0 else line_end
        if raw[offset:line_end].strip() in {"---", "..."}:
            return min(len(raw), line_end + 1)
        offset = line_end + 1
    return 0  # never closed: not frontmatter


#: Where a link or image points: ``](assets/alice.png)``, ``[1]: https://…``
#: and HTML ``src``/``href`` values. Text there is an address, not prose, and
#: replacing in it would break the link.
_LINK_TARGET_RES = (
    re.compile(r"\]\(([^)\n]*)\)"),
    re.compile(r"^ {0,3}\[[^\]\n]+\]:[ \t]*(\S+)", re.MULTILINE),
    re.compile(r"""\b(?:src|href)\s*=\s*("[^"\n]*"|'[^'\n]*')""", re.IGNORECASE),
)


def _link_targets(raw: str) -> list[tuple[int, int]]:
    return [m.span(1) for regex in _LINK_TARGET_RES for m in regex.finditer(raw)]


def find_matches(raw: str, opts: ReplaceOptions) -> list[re.Match[str]]:
    start = 0 if opts.include_frontmatter else frontmatter_end(raw)
    protected = _link_targets(raw)
    return [
        m for m in compile_pattern(opts).finditer(raw, start)
        if m.end() > m.start()
        and not any(lo < m.end() and m.start() < hi for lo, hi in protected)
    ]


def _context(raw: str, match: re.Match[str]) -> tuple[str, str]:
    def tidy(text: str) -> str:
        return re.sub(r"\s+", " ", text)

    before = raw[max(0, match.start() - CONTEXT_CHARS):match.start()]
    after = raw[match.end():match.end() + CONTEXT_CHARS]
    # Stop at a paragraph break: text from another paragraph is not context.
    if "\n\n" in before:
        before = before.rsplit("\n\n", 1)[1]
    if "\n\n" in after:
        after = after.split("\n\n", 1)[0]
    return tidy(before).lstrip(), tidy(after).rstrip()


def candidate_files(root: Path, cfg: Config, scope: str, within: str = "") -> list[tuple[str, str | None]]:
    """``(repo path, scene path or None)`` for every file a replace may touch.

    The sidebar's own listing, so a replace reaches exactly the files the
    writer can open, in the order they appear there.
    """
    files = sidebar_files(build_sidebar_tree(root, cfg))
    out: list[tuple[str, str | None]] = []
    for path, scene_path in files.items():
        if not path.lower().endswith(MARKDOWN_SUFFIXES):
            continue
        if scope in {"scenes", "scene", "chapter"} and scene_path is None:
            continue
        if scope == "scene" and scene_path != within:
            continue
        if scope == "chapter":
            folder = within.rsplit("/", 1)[0] + "/" if "/" in within else ""
            if not folder or not scene_path.startswith(folder) or "/" in scene_path[len(folder):]:
                continue
        out.append((path, scene_path))
    return out


def _resolve(root: Path, rel: str) -> Path:
    target = resolve_visible_repository_path(root, rel)
    if target.is_symlink() or not target.is_file():
        raise ReplaceError(f"{rel} is not a file Proseview can change")
    return target


def preview(root: Path, cfg: Config, opts: ReplaceOptions) -> dict[str, Any]:
    root = root.resolve()
    files_out: list[dict[str, Any]] = []
    total = shown = 0
    for rel, scene_path in candidate_files(root, cfg, opts.scope, opts.within):
        try:
            target = _resolve(root, rel)
            raw = read_repo_text(target)
        except (OSError, ValueError):
            continue
        matches = find_matches(raw, opts)
        if not matches:
            continue
        total += len(matches)
        listed = []
        for match in matches:
            if shown >= MAX_PREVIEW_MATCHES:
                break
            before, after = _context(raw, match)
            listed.append({
                "start": match.start(),
                "line": raw.count("\n", 0, match.start()) + 1,
                "before": before,
                "match": match.group(0),
                "after": after,
                "replacement": replacement_for(match.group(0), opts),
            })
            shown += 1
        files_out.append({
            "path": rel,
            "scene_path": scene_path,
            "fingerprint": file_fingerprint(raw),
            "count": len(matches),
            "matches": listed,
        })
    return {
        "ok": True,
        "files": files_out,
        "total": total,
        "file_count": len(files_out),
        "truncated": shown < total,
    }


def apply(root: Path, cfg: Config, opts: ReplaceOptions, selections: Any) -> dict[str, Any]:
    """Replace the selected matches; see the module docstring.

    *selections* is ``[{"path", "fingerprint", "starts": [offset, ...]}]``,
    the offsets being the preview's ``start`` for each match kept.
    """
    if not isinstance(selections, list) or not selections:
        raise ReplaceError("Nothing is selected to replace.")
    root = root.resolve()
    allowed = {rel for rel, _scene in candidate_files(root, cfg, opts.scope, opts.within)}
    changed: list[dict[str, Any]] = []
    conflicts: list[str] = []
    undo_entries: list[tuple[Path, str, str, str]] = []
    with _LOCK:
        for item in selections:
            if not isinstance(item, dict):
                raise ReplaceError("each selection must be an object")
            rel = str(item.get("path") or "")
            starts = item.get("starts")
            if rel not in allowed:
                raise ReplaceError(f"{rel or 'A file'} is outside what this replace covers")
            if not isinstance(starts, list) or not starts:
                continue
            wanted = {int(s) for s in starts}
            target = _resolve(root, rel)
            raw = read_repo_text(target)
            if file_fingerprint(raw) != str(item.get("fingerprint") or ""):
                conflicts.append(rel)
                continue
            by_start = {m.start(): m for m in find_matches(raw, opts)}
            if not wanted <= set(by_start):
                conflicts.append(rel)
                continue
            require_utf8_file(target)
            pieces: list[str] = []
            last = 0
            for start in sorted(wanted):
                match = by_start[start]
                pieces.append(raw[last:match.start()])
                pieces.append(replacement_for(match.group(0), opts))
                last = match.end()
            pieces.append(raw[last:])
            new_raw = "".join(pieces)
            if new_raw == raw:
                continue
            record_file_backup(root, target, raw, BACKUP_SOURCE)
            atomic_write_text(target, new_raw)
            undo_entries.append((target, rel, raw, file_fingerprint(new_raw)))
            changed.append({"path": rel, "count": len(wanted)})

        undo_id = ""
        if undo_entries:
            undo_id = uuid.uuid4().hex[:12]
            _UNDO[undo_id] = undo_entries
            while len(_UNDO) > MAX_UNDO:
                _UNDO.popitem(last=False)
    return {
        "ok": True,
        "changed": changed,
        "replaced": sum(c["count"] for c in changed),
        "conflicts": conflicts,
        "undo_id": undo_id,
    }


def undo(root: Path, undo_id: str) -> dict[str, Any]:
    """Put back every file one replace changed, unless it has changed since."""
    root = root.resolve()
    with _LOCK:
        entries = _UNDO.pop(str(undo_id or ""), None)
        if entries is None:
            raise ReplaceError("That replace can no longer be undone.")
        restored: list[str] = []
        conflicts: list[str] = []
        for target, rel, old_raw, new_fingerprint in entries:
            try:
                current = read_repo_text(target)
            except OSError:
                conflicts.append(rel)
                continue
            if file_fingerprint(current) != new_fingerprint:
                conflicts.append(rel)
                continue
            record_file_backup(root, target, current, UNDO_BACKUP_SOURCE)
            atomic_write_text(target, old_raw)
            restored.append(rel)
    return {"ok": True, "restored": restored, "conflicts": conflicts}
