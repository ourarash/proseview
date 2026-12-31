"""Obsidian's Markdown extensions for books, navigation, renames, and counts.

A vault's scenes and notes carry ``[[wikilinks]]``, ``![[embeds]]``,
``==highlights==``, and ``%%comments%%``. None of them is CommonMark, so an
export previously printed them as typed. This module provides the shared
Python rules for:

- rewriting Obsidian syntax for exports (:func:`plain_obsidian`),
- resolving link targets with the vault's duplicate-name order
  (:func:`build_vault_index`, :func:`resolve_obsidian_target`),
- warning about multi-line ``%%`` comments that would print in exports
  (:func:`find_multiline_percent_comments`, :func:`multiline_comment_findings`),
- stripping ``%%comments%%`` and link brackets for word counts and Analysis
  (:func:`strip_obsidian_for_prose`),
- planning and applying link updates on file or folder renames
  (:func:`plan_link_renames`, :func:`apply_link_renames`), and
- listing where a file appears across scenes (:func:`find_backlinks_and_mentions`).

The browser mirrors the parsing, resolution, and rendering rules in
``templates/assets/js/14-obsidian.js``; ``tests/test_obsidian_js.py`` checks
both implementations against the same cases. ``> [!note]`` callouts are left
as written; :mod:`proseview.callouts` turns them into boxes.
"""

from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import Any

# Per-file alias cache keyed by (abs_path, mtime_ns, size) so repeated page
# loads stat files without re-reading every Markdown file in the vault.
_ALIAS_CACHE: dict[tuple[str, int, int], list[str]] = {}
_ALIAS_CACHE_MAX = 2048
_INDEX_CACHE: dict[str, tuple[tuple[tuple[str, int, int], ...], dict[str, Any]]] = {}
_INDEX_CACHE_MAX = 16

IMAGE_SUFFIXES = frozenset({".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg", ".avif"})

_FENCE_RE = re.compile(r"^\s*(```|~~~)")
_EMBED_RE = re.compile(r"!\[\[([^\[\]\n]+?)\]\]")
_WIKILINK_RE = re.compile(r"\[\[([^\[\]\n]+?)\]\]")
_HIGHLIGHT_RE = re.compile(r"(?<!=)==(?=\S)(.+?)(?<=\S)==(?!=)")
_CODE_SPAN_RE = re.compile(r"(`+)(.+?)\1")
_TASK_RE = re.compile(r"^(\s*(?:[-+*]|\d+[.)])\s+)\[([ xX])\](\s+)")
_HEADING_RE = re.compile(r"^\s{0,3}#{1,6}\s+(.*?)\s*#*\s*$")

_GENERIC_MENTION_NAMES = frozenset({
    "readme", "index", "notes", "note", "outline", "todo", "tasks",
    "draft", "chapter", "scene", "summary", "log", "journal", "home",
    "main", "overview", "misc", "other", "untitled",
})


def _link_text(inner: str) -> str:
    """``target#heading|alias`` -> what Obsidian displays."""
    target, _, alias = inner.partition("|")
    if alias.strip():
        return alias.strip()
    page, _, heading = target.partition("#")
    page = page.strip()
    heading = heading.strip().lstrip("^")
    return f"{page} > {heading}" if page and heading else (page or heading)


def split_wikilink(inner: str) -> dict[str, str]:
    """Split ``target#heading|alias`` into ``target``, ``heading``, ``alias``, ``display``."""
    target_part, has_pipe, alias_part = inner.partition("|")
    alias = alias_part.strip() if has_pipe else ""
    page_part, has_hash, heading_part = target_part.partition("#")
    page = page_part.strip()
    heading = heading_part.strip() if has_hash else ""
    clean_heading = heading.lstrip("^")
    if alias:
        display = alias
    elif page and clean_heading:
        display = f"{page} > {clean_heading}"
    else:
        display = page or clean_heading
    return {
        "raw": inner,
        "target": page,
        "heading": heading,
        "alias": alias,
        "display": display,
    }


def _strip_frontmatter(text: str) -> tuple[str, str]:
    """Return ``(frontmatter_inner, body)`` for Markdown text."""
    lines = text.split("\n")
    if lines and lines[0].strip() == "---":
        for idx in range(1, len(lines)):
            if lines[idx].strip() in {"---", "..."}:
                return "\n".join(lines[1:idx]), "\n".join(lines[idx + 1:])
    return "", text


def parse_frontmatter_aliases(text: str) -> list[str]:
    """Extract Obsidian ``aliases`` (or ``alias``) list from YAML frontmatter."""
    header, _ = _strip_frontmatter(text)
    if not header:
        return []
    aliases: list[str] = []
    try:
        import yaml

        data = yaml.safe_load(header)
    except Exception:
        return []
    if not isinstance(data, dict):
        return []
    raw = data.get("aliases")
    if raw is None:
        raw = data.get("alias")
    if isinstance(raw, str):
        items = [part.strip() for part in raw.split(",")]
    elif isinstance(raw, list):
        items = [str(part).strip() for part in raw if isinstance(part, (str, int, float))]
    else:
        return []
    seen: set[str] = set()
    for item in items:
        if item and item.lower() not in seen:
            seen.add(item.lower())
            aliases.append(item)
    return aliases


def _source_rel(root: Path | None, source: Path | str | None) -> str:
    if source is None:
        return ""
    if isinstance(source, str):
        return source.replace("\\", "/").lstrip("/")
    if root is None:
        return ""
    try:
        return source.resolve().relative_to(root.resolve()).as_posix()
    except (OSError, ValueError):
        return ""


def _parent_dir(rel_path: str) -> str:
    normalized = rel_path.replace("\\", "/").strip("/")
    if "/" not in normalized:
        return ""
    return normalized.rsplit("/", 1)[0]


def _pick_best(candidates: list[str], source_rel: str) -> str | None:
    """Apply duplicate-name order: same folder first, then shortest path, then sorted."""
    if not candidates:
        return None
    source_dir = _parent_dir(source_rel)
    unique = sorted(set(candidates))
    if source_dir:
        same_folder = [p for p in unique if _parent_dir(p) == source_dir]
        if same_folder:
            return min(same_folder, key=lambda p: (len(p), p.lower(), p))
    return min(unique, key=lambda p: (len(p), p.lower(), p))


def _read_aliases_cached(path: Path, st_mtime_ns: int, st_size: int) -> list[str]:
    key = (str(path), st_mtime_ns, st_size)
    cached = _ALIAS_CACHE.get(key)
    if cached is not None:
        return cached
    try:
        head = path.read_text(encoding="utf-8", errors="replace")[:8192]
    except OSError:
        head = ""
    aliases = parse_frontmatter_aliases(head) if head.startswith("---") else []
    if len(_ALIAS_CACHE) >= _ALIAS_CACHE_MAX:
        _ALIAS_CACHE.pop(next(iter(_ALIAS_CACHE)))
    _ALIAS_CACHE[key] = aliases
    return aliases


def build_vault_index(root: Path, *, allowed_paths: set[str] | None = None) -> dict[str, Any]:
    """Build a name and alias index for all visible files in *root*.

    Dot folders and dotfiles are ignored. When *allowed_paths* is given (e.g.
    for published static snapshots), only those relative paths are included.
    Unchanged files reuse a cached alias map keyed by ``(path, mtime_ns, size)``.
    """
    resolved = root.resolve()
    files: list[str] = []
    aliases_map: dict[str, list[str]] = {}
    by_rel: dict[str, str] = {}
    by_stem: dict[str, list[str]] = {}
    by_name: dict[str, list[str]] = {}
    by_alias: dict[str, list[str]] = {}

    if not resolved.is_dir():
        return {
            "files": files,
            "aliases": aliases_map,
            "by_rel": by_rel,
            "by_stem": by_stem,
            "by_name": by_name,
            "by_alias": by_alias,
        }

    fingerprint_items: list[tuple[str, int, int]] = []
    entries: list[tuple[Path, str, int, int]] = []
    for path in sorted(resolved.rglob("*")):
        try:
            rel = path.relative_to(resolved)
        except ValueError:
            continue
        if any(part.startswith(".") for part in rel.parts):
            continue
        if not path.is_file() or path.is_symlink():
            continue
        rel_posix = rel.as_posix()
        if allowed_paths is not None and rel_posix not in allowed_paths:
            continue
        try:
            st = path.stat()
        except OSError:
            continue
        entries.append((path, rel_posix, st.st_mtime_ns, st.st_size))
        fingerprint_items.append((rel_posix, st.st_mtime_ns, st.st_size))

    cache_key = str(resolved)
    fingerprint = tuple(fingerprint_items)
    if allowed_paths is None:
        cached = _INDEX_CACHE.get(cache_key)
        if cached is not None and cached[0] == fingerprint:
            return cached[1]

    for path, rel_posix, mtime_ns, size in entries:
        files.append(rel_posix)
        by_rel[rel_posix.lower()] = rel_posix
        name_key = path.name.lower()
        by_name.setdefault(name_key, []).append(rel_posix)
        suffix = path.suffix.lower()
        if suffix in {".md", ".markdown"}:
            stem_key = path.stem.lower()
            by_stem.setdefault(stem_key, []).append(rel_posix)
            rel_no_ext = rel_posix[: -len(path.suffix)].lower()
            by_rel.setdefault(rel_no_ext, rel_posix)
            file_aliases = _read_aliases_cached(path, mtime_ns, size)
            if file_aliases:
                aliases_map[rel_posix] = file_aliases
                for alias in file_aliases:
                    by_alias.setdefault(alias.lower(), []).append(rel_posix)

    result = {
        "files": files,
        "aliases": aliases_map,
        "by_rel": by_rel,
        "by_stem": by_stem,
        "by_name": by_name,
        "by_alias": by_alias,
    }
    if allowed_paths is None:
        if len(_INDEX_CACHE) >= _INDEX_CACHE_MAX and cache_key not in _INDEX_CACHE:
            _INDEX_CACHE.pop(next(iter(_INDEX_CACHE)))
        _INDEX_CACHE[cache_key] = (fingerprint, result)
    return result


def compact_vault_index(index: dict[str, Any]) -> dict[str, Any]:
    """Small JSON payload sent to the browser: ``files`` and ``aliases``."""
    return {
        "files": index.get("files", []),
        "aliases": index.get("aliases", {}),
    }


def resolve_obsidian_target_with_kind(
    target: str,
    index: dict[str, Any] | None,
    source_rel: str = "",
    *,
    is_embed: bool = False,
) -> tuple[str | None, str]:
    """Like :func:`resolve_obsidian_target`, also returning ``'path'|'name'|'stem'|'alias'|''``."""
    if not index:
        return None, ""
    raw = str(target or "").replace("\\", "/").strip()
    is_explicit_path = raw.startswith("/") or "/" in raw.removeprefix("./")
    cleaned = raw
    if cleaned.startswith("./"):
        cleaned = cleaned[2:]
    if cleaned.startswith("/"):
        cleaned = cleaned.lstrip("/")
    if not cleaned:
        return (source_rel, "path") if source_rel else (None, "")

    key = cleaned.lower()
    by_rel = index.get("by_rel", {})
    if is_explicit_path:
        if key in by_rel:
            return by_rel[key], "path"
        if not is_embed and not Path(cleaned).suffix and f"{key}.md" in by_rel:
            return by_rel[f"{key}.md"], "path"
        if source_rel:
            source_dir = _parent_dir(source_rel)
            if source_dir:
                rel_candidate = f"{source_dir}/{cleaned}".lower()
                if rel_candidate in by_rel:
                    return by_rel[rel_candidate], "path"
                if not is_embed and not Path(cleaned).suffix and f"{rel_candidate}.md" in by_rel:
                    return by_rel[f"{rel_candidate}.md"], "path"

    base = Path(cleaned).name.lower()
    by_name = index.get("by_name", {})
    if base in by_name:
        return _pick_best(by_name[base], source_rel), "name"

    if not is_embed:
        by_stem = index.get("by_stem", {})
        if base in by_stem:
            return _pick_best(by_stem[base], source_rel), "stem"
        if not Path(cleaned).suffix:
            md_candidates = by_name.get(f"{base}.md", []) + by_name.get(f"{base}.markdown", [])
            if md_candidates:
                return _pick_best(md_candidates, source_rel), "name"
        by_alias = index.get("by_alias", {})
        if key in by_alias:
            return _pick_best(by_alias[key], source_rel), "alias"
    return None, ""


def resolve_obsidian_target(
    target: str,
    index: dict[str, Any] | None,
    source_rel: str = "",
    *,
    is_embed: bool = False,
) -> str | None:
    """Resolve *target* against *index* using Obsidian's duplicate-name order.

    Order:
    1. Exact relative path (with or without ``.md`` for links).
    2. Matching file in the same folder as *source_rel*.
    3. Shortest relative path (sorted order on a tie).
    Aliases are checked for non-embed links when no path/filename matches.
    """
    resolved, _kind = resolve_obsidian_target_with_kind(target, index, source_rel, is_embed=is_embed)
    return resolved


def _find_file(
    root: Path | None,
    name: str,
    *,
    source: Path | str | None = None,
    index: dict[str, Any] | None = None,
    is_embed: bool = False,
) -> Path | None:
    """Resolve *name* inside *root* with duplicate-name order."""
    if root is None and index is None:
        return None
    if index is None and root is not None:
        index = build_vault_index(root)
    rel = resolve_obsidian_target(name, index, _source_rel(root, source), is_embed=is_embed)
    if rel is None or root is None:
        return None
    found = root / rel
    return found if found.is_file() else None


def _embed(
    inner: str,
    root: Path | None,
    *,
    source: Path | str | None = None,
    index: dict[str, Any] | None = None,
) -> str:
    name = inner.partition("|")[0].partition("#")[0].strip()
    if Path(name).suffix.lower() not in IMAGE_SUFFIXES:
        return ""  # an embedded note or PDF has no place in a printed book
    if index is not None:
        rel = resolve_obsidian_target(name, index, _source_rel(root, source), is_embed=True)
        if rel is None:
            return ""
        return f"![](</{rel}>)"
    found = _find_file(root, name, source=source, is_embed=True)
    if found is None or root is None:
        return ""
    return f"![](</{found.relative_to(root).as_posix()}>)"


def _inline(
    line: str,
    root: Path | None,
    *,
    source: Path | str | None = None,
    index: dict[str, Any] | None = None,
) -> str:
    # Leave code spans as written.
    pieces: list[str] = []
    last = 0
    for match in _CODE_SPAN_RE.finditer(line):
        pieces.append(_rewrite(line[last:match.start()], root, source=source, index=index))
        pieces.append(match.group(0))
        last = match.end()
    pieces.append(_rewrite(line[last:], root, source=source, index=index))
    return "".join(pieces)


def _rewrite(
    text: str,
    root: Path | None,
    *,
    source: Path | str | None = None,
    index: dict[str, Any] | None = None,
) -> str:
    text = _EMBED_RE.sub(lambda m: _embed(m.group(1), root, source=source, index=index), text)
    text = _WIKILINK_RE.sub(lambda m: _link_text(m.group(1)), text)
    return _HIGHLIGHT_RE.sub(r"\1", text)


def _checkbox_glyphs(line: str) -> str:
    return _TASK_RE.sub(lambda m: f"{m.group(1)}{'☑' if m.group(2).lower() == 'x' else '☐'}{m.group(3)}", line)


def plain_obsidian(
    text: str,
    root: Path | None = None,
    *,
    source: Path | str | None = None,
    index: dict[str, Any] | None = None,
    checkboxes: bool = True,
) -> str:
    """*text* with Obsidian's extensions rewritten as plain Markdown.

    *root* is the vault, where ``![[picture.png]]`` is looked for. *source* is
    the path of the file being rendered, so same-folder files win on duplicate
    names. Fenced code is left alone; text without any of the syntax comes back
    unchanged.
    """
    has_checkbox = checkboxes and ("[ ]" in text or "[x]" in text or "[X]" in text)
    if "[[" not in text and "==" not in text and "%%" not in text and not has_checkbox:
        return text
    if index is None and root is not None and "![[" in text:
        index = build_vault_index(root)
    out: list[str] = []
    fenced = False
    commented = False
    for line in text.split("\n"):
        if not commented and _FENCE_RE.match(line):
            fenced = not fenced
            out.append(line)
            continue
        if fenced:
            out.append(line)
            continue
        if commented or "%%" in line:
            # Obsidian's comments are notes to self, hidden when reading,
            # and may run over several lines.
            kept, commented = _without_comments(line, commented)
            if not kept.strip():
                continue
            line = kept
        if checkboxes and ("[ ]" in line or "[x]" in line or "[X]" in line):
            line = _checkbox_glyphs(line)
        out.append(_inline(line, root, source=source, index=index))
    return "\n".join(out)


def _without_comments(line: str, commented: bool) -> tuple[str, bool]:
    """*line* without its ``%%...%%`` parts; whether a comment is still open.

    Inline comments close on their line. Only a line that is just ``%%``
    opens or closes one over several lines, so a stray ``%%`` in prose does
    not hide the rest of the book.
    """
    if line.strip() == "%%":
        return "", not commented
    if commented:
        return "", True
    pieces = line.split("%%")
    if len(pieces) % 2 == 0:
        # Unpaired: keep the last %% as typed.
        pieces[-2:] = [pieces[-2] + "%%" + pieces[-1]]
    return "".join(pieces[0::2]), False


def strip_obsidian_for_prose(text: str) -> str:
    """Remove ``%%comments%%`` and unwrap ``[[links]]``/``==highlights==`` for counts.

    Preserves HTML comments so ``lexical.prose_only`` handles them separately.
    """
    if "[[" not in text and "==" not in text and "%%" not in text:
        return text
    out: list[str] = []
    fenced = False
    commented = False
    for line in text.split("\n"):
        if not commented and _FENCE_RE.match(line):
            fenced = not fenced
            out.append(line)
            continue
        if fenced:
            out.append(line)
            continue
        if commented or "%%" in line:
            kept, commented = _without_comments(line, commented)
            if not kept.strip():
                continue
            line = kept
        pieces: list[str] = []
        last = 0
        for match in _CODE_SPAN_RE.finditer(line):
            seg = line[last:match.start()]
            seg = _EMBED_RE.sub("", seg)
            seg = _WIKILINK_RE.sub(lambda m: _link_text(m.group(1)), seg)
            seg = _HIGHLIGHT_RE.sub(r"\1", seg)
            pieces.append(seg)
            pieces.append(match.group(0))
            last = match.end()
        seg = line[last:]
        seg = _EMBED_RE.sub("", seg)
        seg = _WIKILINK_RE.sub(lambda m: _link_text(m.group(1)), seg)
        seg = _HIGHLIGHT_RE.sub(r"\1", seg)
        pieces.append(seg)
        out.append("".join(pieces))
    return "\n".join(out)


def find_multiline_percent_comments(text: str) -> list[int]:
    """Return 1-based line numbers where a ``%%`` comment spans lines without standalone ``%%``.

    Matches the proposal rule: standalone ``%%`` lines open/close multi-line
    comments cleanly, whereas ``%%start ... end%%`` across lines is left as
    text and would print in exports.
    """
    if "%%" not in text:
        return []
    lines = text.split("\n")
    fenced = False
    commented = False
    unclosed_line: int | None = None
    found: list[int] = []
    for idx, line in enumerate(lines, start=1):
        if not commented and _FENCE_RE.match(line):
            fenced = not fenced
            continue
        if fenced:
            continue
        stripped = line.strip()
        if stripped == "%%":
            commented = not commented
            if commented:
                unclosed_line = None
            continue
        if commented:
            continue
        # Remove inline code spans before counting %% delimiters.
        cleaned = _CODE_SPAN_RE.sub(lambda m: " " * len(m.group(0)), line)
        count = cleaned.count("%%")
        if count % 2 == 1:
            if unclosed_line is None:
                unclosed_line = idx
            else:
                found.append(unclosed_line)
                unclosed_line = None
    return found


def multiline_comment_findings(book) -> list:
    """Return export check warning Findings for scenes with non-standalone multi-line ``%%`` comments."""
    from .epub_check import Finding

    findings: list[Finding] = []
    for scene in getattr(book, "scenes", ()):
        lines = find_multiline_percent_comments(getattr(scene, "markdown", "") or "")
        if not lines:
            continue
        line_label = ", ".join(str(n) for n in lines[:3])
        if len(lines) > 3:
            line_label += "…"
        plural = "s" if len(lines) != 1 else ""
        findings.append(Finding(
            "warning",
            f"“{scene.title}” has a %% comment across several lines (line{plural} {line_label}) "
            "without its own %% lines, so it may print in the book. Put %% on a line by itself "
            "before and after the note.",
            fix="scene",
            scene=scene.key,
            scene_title=scene.title,
        ))
    return findings


def _rewrite_link_target_for_rename(
    inner: str,
    *,
    is_embed: bool,
    renames: dict[str, str],
    is_dir: bool,
    source_rel: str,
    old_index: dict[str, Any],
) -> str | None:
    """If ``inner`` resolves to a key of *renames* (or inside it when *is_dir*), return updated inner.

    *renames* maps old repository paths to new ones. Several files renamed at
    once are looked up together, so ``04→05`` and ``05→06`` never chain.
    """
    target_part, has_pipe, alias_part = inner.partition("|")
    page_part, has_hash, heading_part = target_part.partition("#")
    raw_page = page_part.strip()
    if not raw_page:
        return None
    resolved, match_kind = resolve_obsidian_target_with_kind(raw_page, old_index, source_rel, is_embed=is_embed)
    if resolved is None or match_kind == "alias":
        # Links that matched via a frontmatter alias stay valid after rename.
        return None

    new_file_rel = None
    for old_rel, new_rel in renames.items():
        old_norm = old_rel.replace("\\", "/").strip("/")
        new_norm = new_rel.replace("\\", "/").strip("/")
        if resolved == old_norm:
            new_file_rel = new_norm
        elif is_dir and resolved.startswith(old_norm + "/"):
            new_file_rel = new_norm + resolved[len(old_norm):]
        if new_file_rel is not None:
            break
    if new_file_rel is None:
        return None

    new_file_path = Path(new_file_rel)
    raw_normalized = raw_page.replace("\\", "/").lstrip("./")
    had_ext = bool(Path(raw_normalized).suffix)
    had_slash = "/" in raw_normalized

    if had_slash:
        replacement_page = new_file_rel
        if not had_ext and new_file_path.suffix.lower() in {".md", ".markdown"}:
            replacement_page = new_file_rel[: -len(new_file_path.suffix)]
    else:
        replacement_page = new_file_path.name if had_ext else new_file_path.stem
        # Preserve Markdown extension if original link had it (e.g. [[old.md]]).
        if had_ext and not is_embed:
            replacement_page = new_file_path.name

    # Preserve original leading/trailing spaces inside page_part if minimal, else clean.
    rebuilt = replacement_page
    if has_hash:
        rebuilt += "#" + heading_part
    if has_pipe:
        rebuilt += "|" + alias_part
    return rebuilt if rebuilt != inner else None


def plan_link_renames(
    root: Path,
    old_rel: str,
    new_rel: str,
    *,
    is_dir: bool = False,
) -> list[dict[str, Any]]:
    """Compute wikilink and embed rewrites needed if *old_rel* is renamed to *new_rel*.

    Returns a list of ``{"path": rel, "count": n, "matches": [...], "updated": new_text}``
    entries without writing anything.
    """
    return plan_link_renames_many(root, {old_rel: new_rel}, is_dir=is_dir)


def plan_link_renames_many(
    root: Path,
    renames: dict[str, str],
    *,
    is_dir: bool = False,
) -> list[dict[str, Any]]:
    """:func:`plan_link_renames` for several files renamed at once (old → new)."""
    resolved_root = root.resolve()
    old_index = build_vault_index(resolved_root)
    changes: list[dict[str, Any]] = []

    for rel in old_index["files"]:
        if not rel.lower().endswith((".md", ".markdown")):
            continue
        file_path = resolved_root / rel
        try:
            text = file_path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        if "[[" not in text:
            continue

        lines = text.split("\n")
        new_lines: list[str] = []
        file_matches: list[dict[str, Any]] = []
        fenced = False

        for line_no, line in enumerate(lines, start=1):
            if _FENCE_RE.match(line):
                fenced = not fenced
                new_lines.append(line)
                continue
            if fenced or "[[" not in line:
                new_lines.append(line)
                continue

            # Walk non-code-span segments.
            out_parts: list[str] = []
            last = 0

            def _rewrite_segment(seg: str) -> str:
                def _sub_embed(match: re.Match[str]) -> str:
                    inner = match.group(1)
                    updated = _rewrite_link_target_for_rename(
                        inner,
                        is_embed=True,
                        renames=renames,
                        is_dir=is_dir,
                        source_rel=rel,
                        old_index=old_index,
                    )
                    if updated is None:
                        return match.group(0)
                    file_matches.append({"line": line_no, "before": match.group(0), "after": f"![[{updated}]]"})
                    return f"![[{updated}]]"

                def _sub_link(match: re.Match[str]) -> str:
                    inner = match.group(1)
                    updated = _rewrite_link_target_for_rename(
                        inner,
                        is_embed=False,
                        renames=renames,
                        is_dir=is_dir,
                        source_rel=rel,
                        old_index=old_index,
                    )
                    if updated is None:
                        return match.group(0)
                    file_matches.append({"line": line_no, "before": match.group(0), "after": f"[[{updated}]]"})
                    return f"[[{updated}]]"

                seg = _EMBED_RE.sub(_sub_embed, seg)
                return _WIKILINK_RE.sub(_sub_link, seg)

            for code_match in _CODE_SPAN_RE.finditer(line):
                out_parts.append(_rewrite_segment(line[last:code_match.start()]))
                out_parts.append(code_match.group(0))
                last = code_match.end()
            out_parts.append(_rewrite_segment(line[last:]))
            new_lines.append("".join(out_parts))

        if file_matches:
            before_hash = hashlib.sha256(text.encode("utf-8")).hexdigest()
            changes.append({
                "path": rel,
                "count": len(file_matches),
                "matches": file_matches,
                "before_hash": before_hash,
                "before_text": text,
                "updated": "\n".join(new_lines),
            })
    return changes


def apply_link_renames(
    root: Path,
    changes: list[dict[str, Any]],
    *,
    expected_hashes: dict[str, str] | None = None,
) -> list[str]:
    """Write precomputed link rename changes with conflict checks, backups, and atomic writes."""
    from .repo import atomic_write_text, record_file_backup

    resolved_root = root.resolve()
    # First verify every target still matches its expected hash before mutating anything.
    verified: list[tuple[str, Path, str, str]] = []
    for item in changes:
        rel = str(item["path"])
        target = (resolved_root / rel).resolve()
        if not target.is_relative_to(resolved_root) or target.is_symlink() or not target.is_file():
            continue
        current_text = target.read_text(encoding="utf-8")
        current_hash = hashlib.sha256(current_text.encode("utf-8")).hexdigest()
        expected = (
            expected_hashes.get(str(item.get("orig_path") or rel))
            if expected_hashes else None
        ) or item.get("before_hash")
        if expected and current_hash != expected:
            raise RuntimeError(f"{rel} changed since the rename preview was shown")
        verified.append((rel, target, current_text, str(item["updated"])))

    updated_paths: list[str] = []
    for rel, target, current_text, updated_text in verified:
        record_file_backup(resolved_root, target, current_text, "Before Obsidian Rename")
        atomic_write_text(target, updated_text)
        updated_paths.append(rel)
    return updated_paths


def find_backlinks_and_mentions(
    root: Path,
    target_rel: str,
    *,
    manuscript_subdir: str = "manuscript",
    scenes_only: bool = True,
    scene_paths: dict[str, str] | None = None,
) -> list[dict[str, Any]]:
    """Return a plain list of scenes (or files) that link to or mention *target_rel*.

    Linked hits come first, followed by whole-word unlinked mentions matching
    the file's stem or frontmatter ``aliases``. Generic filenames and very
    short names are skipped for unlinked mentions to keep the list quiet.
    """
    resolved_root = root.resolve()
    index = build_vault_index(resolved_root)
    norm_target = target_rel.replace("\\", "/").strip("/")
    target_path = Path(norm_target)
    if target_path.suffix.lower() not in {".md", ".markdown"}:
        return []

    raw_names = [target_path.stem] + list(index["aliases"].get(norm_target, []))
    mention_terms: list[str] = []
    seen_terms: set[str] = set()
    for name in raw_names:
        cleaned = name.strip()
        lower = cleaned.lower()
        if not cleaned or len(cleaned) < 3 or lower in _GENERIC_MENTION_NAMES or lower in seen_terms:
            continue
        seen_terms.add(lower)
        mention_terms.append(cleaned)

    mention_re = (
        re.compile(r"\b(?:" + "|".join(re.escape(t) for t in mention_terms) + r")\b", re.IGNORECASE)
        if mention_terms else None
    )

    subdir = manuscript_subdir.strip("/")
    scene_prefix = "" if subdir in {"", "."} else subdir + "/"

    linked: list[dict[str, Any]] = []
    mentions: list[dict[str, Any]] = []

    for rel in index["files"]:
        if rel == norm_target or not rel.lower().endswith((".md", ".markdown")):
            continue
        if scenes_only and scene_paths is not None:
            if rel not in scene_paths:
                continue
        elif scenes_only:
            if not rel.startswith(scene_prefix):
                continue
            inner = rel[len(scene_prefix):]
            parts = Path(inner).parts
            if len(parts) < 1 or len(parts) > 2 or parts[-1].startswith(".") or parts[-1].lower() == "readme.md":
                continue
        file_path = resolved_root / rel
        try:
            text = file_path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        header, body = _strip_frontmatter(text)
        body_offset = header.count("\n") + (2 if header or text.startswith("---\n") else 0)
        # Compute accurate 1-based line offset for body.
        prefix_text = text[: len(text) - len(body)]
        start_line = prefix_text.count("\n") + 1

        # Extract a friendly title if present in frontmatter.
        title = Path(rel).stem.replace("-", " ").replace("_", " ")
        title_match = re.search(r'^title:\s*["\']?(.+?)["\']?\s*$', header, re.MULTILINE) if header else None
        if title_match:
            title = title_match.group(1).strip()

        fenced = False
        commented = False
        for offset, line in enumerate(body.split("\n")):
            if not commented and _FENCE_RE.match(line):
                fenced = not fenced
                continue
            if fenced:
                continue
            if commented or "%%" in line:
                kept, commented = _without_comments(line, commented)
                if not kept.strip():
                    continue
                scan_line = kept
            else:
                scan_line = line
            stripped = scan_line.strip()
            if not stripped:
                continue
            line_no = start_line + offset

            has_link = False
            if "[[" in scan_line:
                for match in _WIKILINK_RE.finditer(scan_line):
                    # Skip embeds ![[...]].
                    if match.start() > 0 and scan_line[match.start() - 1] == "!":
                        continue
                    parts = split_wikilink(match.group(1))
                    if resolve_obsidian_target(parts["target"], index, rel, is_embed=False) == norm_target:
                        has_link = True
                        break
            if has_link:
                linked.append({
                    "path": rel,
                    "scene_path": rel[len(scene_prefix):] if rel.startswith(scene_prefix) else "",
                    "title": title,
                    "line": line_no,
                    "text": stripped[:220],
                    "kind": "link",
                })
                continue

            if mention_re and mention_re.search(scan_line):
                # Skip heading-only lines that just mirror the file name? Keep them; writers expect chapter hits.
                mentions.append({
                    "path": rel,
                    "scene_path": rel[len(scene_prefix):] if rel.startswith(scene_prefix) else "",
                    "title": title,
                    "line": line_no,
                    "text": stripped[:220],
                    "kind": "mention",
                })

    return linked + mentions


_COMMENT_TODO_RE = re.compile(r"^TODO\s*:\s*([\s\S]*)$", re.IGNORECASE)
_COMMENT_NOTE_TAG_RE = re.compile(r"^NOTE\[(\w+)\]\s*:\s*([\s\S]*)$", re.IGNORECASE)
_COMMENT_NOTE_RE = re.compile(r"^NOTE\s*:\s*([\s\S]*)$", re.IGNORECASE)


def parse_comment_prefix(inner: str) -> tuple[str, str, str]:
    """Classify the inner text of a comment block.

    Returns ``(kind, tag, body)`` where ``kind`` is ``'todo'``, ``'note'``,
    or ``'comment'``. Plain comments return ``('comment', '', stripped)``.
    """
    text = str(inner or "").strip()
    m = _COMMENT_TODO_RE.match(text)
    if m:
        return "todo", "todo", m.group(1).strip()
    m = _COMMENT_NOTE_TAG_RE.match(text)
    if m:
        return "note", m.group(1).strip().lower(), m.group(2).strip()
    m = _COMMENT_NOTE_RE.match(text)
    if m:
        return "note", "note", m.group(1).strip()
    return "comment", "", text


def iter_percent_comment_blocks(text: str):
    """Yield ``(start_offset, end_offset, inner_text)`` for standalone ``%%`` comments.

    Matches both:
    - multi-line blocks bounded by standalone ``%%`` lines, and
    - single-line standalone comments (``%% ... %%`` with no inner ``%%``),

    strictly outside fenced code blocks. Mid-sentence ``%%...%%`` comments are
    intentionally skipped so inline hidden words never become block tasks.
    """
    if "%%" not in text:
        return
    lines = text.splitlines(keepends=True)
    offsets: list[int] = []
    pos = 0
    for line in lines:
        offsets.append(pos)
        pos += len(line)

    fenced = False
    i = 0
    while i < len(lines):
        line = lines[i]
        stripped = line.strip()
        if _FENCE_RE.match(line):
            fenced = not fenced
            i += 1
            continue
        if fenced:
            i += 1
            continue
        if stripped == "%%":
            j = i + 1
            found = False
            while j < len(lines):
                if lines[j].strip() == "%%":
                    found = True
                    break
                j += 1
            if found:
                start = offsets[i]
                end = offsets[j] + len(lines[j])
                inner = "".join(lines[i + 1:j]).strip()
                yield start, end, inner
                i = j + 1
                continue
        elif (
            len(stripped) >= 4
            and stripped.startswith("%%")
            and stripped.endswith("%%")
            and stripped.find("%%", 2) == len(stripped) - 2
        ):
            start = offsets[i]
            end = offsets[i] + len(line)
            inner = stripped[2:-2].strip()
            yield start, end, inner
        i += 1
