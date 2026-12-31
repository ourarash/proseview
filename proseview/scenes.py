"""Scene walking, dataclasses, filtering, sorting, and baseline resolution.

Operates one level up from :mod:`proseview.lexical`: takes a repo root,
discovers scenes under ``manuscript/``, and returns typed records
(:class:`SceneStats`, :class:`ChapterSummary`, :class:`BaselineStats`) that the
generator and later milestones consume.
"""

from __future__ import annotations

import json
import math
import re
import statistics
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ruamel.yaml import YAML
from ruamel.yaml.error import YAMLError

TODO_RE = re.compile(r'<!--\s*TODO\s*:(.*?)-->', re.DOTALL | re.IGNORECASE)
NOTE_RE = re.compile(r'<!--\s*NOTE(?:\[(\w+)\])?\s*:(.*?)-->', re.DOTALL | re.IGNORECASE)
# An Obsidian task: an unticked Markdown checkbox, "- [ ] call the bank".
TASK_RE = re.compile(r'^[ \t]*[-*+][ \t]+\[ \][ \t]+(\S.*?)[ \t]*$', re.MULTILINE)
BOOKMARK_RE = re.compile(r'<!--\s*BOOKMARK(?:\s*:(.*?))?\s*-->', re.DOTALL | re.IGNORECASE)

from .config import Config
from .repo import CONTEXT_SKIP_DIRS, read_repo_text
from .lexical import (
    FRONTMATTER_RE,
    KEYWORD_STOPWORDS,
    analyze_style_shape,
    build_content_stopwords,
    calculate_lexical_stats,
    count_words,
    lexical_tokens,
    prose_only,
    paragraph_blocks,
    LexicalStats,
)


@dataclass
class SceneStats:
    path: Path
    chapter: str
    title: str
    status: str
    text: str
    words: int
    paragraphs: int
    headings: int
    characters: int
    reading_minutes: int
    lexical_tokens: int
    lexical_types: int
    ttr: float
    mattr: float
    mtld: float
    avg_sentence_words: float
    sent_len_stdev: float
    dialogue_pct: float
    avg_paragraph_words: float
    short_paragraph_pct: float
    questions_per_1k: float
    italics_per_1k: float
    first_person_per_1k: float
    passive_per_1k: float
    crutch_per_1k: float
    sensory_density: float
    energy_score: float
    repetition_score: float
    repetition_examples: tuple[str, ...]
    top_dialogue_words: tuple[str, ...]
    flavor_words: tuple[str, ...]
    location: str
    frontmatter: dict[str, object]
    todos: list
    notes: list
    txt_line_offset: int
    #: The frontmatter exactly as written, between its ``---`` lines, or None
    #: when the file has none. Shown and edited above the scene's prose.
    frontmatter_text: str | None = None
    #: The ``chapter:`` value as written, when another folder says the same:
    #: ``chapter`` then names the folder too. Empty otherwise.
    chapter_shared: str = ""
    #: Scalar label read from ``cfg.story.label_field`` (first item when a list).
    label: str = ""
    #: True when the frontmatter field was written as a YAML list.
    label_is_list: bool = False
    book_index: int | None = None
    chapter_id: str = ""
    chapter_title: str = ""
    part: str = ""


@dataclass(frozen=True)
class SpineScene:
    path: Path
    chapter_id: str
    chapter_title: str
    folder: str
    part: str
    book_index: int
    frontmatter: dict[str, object]
    body: str
    raw: str


@dataclass(frozen=True)
class BaselineStats:
    label: str
    scene_count: int
    words: int
    lexical: LexicalStats
    scene_mattr_median: float
    scene_mtld_median: float


@dataclass(frozen=True)
class ChapterSummary:
    chapter: str
    scene_count: int
    words: int
    lexical: LexicalStats
    scene_mattr_median: float
    scene_mtld_median: float
    dialogue_pct: float
    avg_sentence_words: float
    short_paragraph_pct: float


def scan_todos(fm: dict, txt: str, txt_line_offset: int = 0) -> list:
    """Return TODO items from frontmatter todos: list, inline <!-- TODO: -->,
    standalone Obsidian %% TODO: %% comments, and unticked - [ ] tasks.

    Each item: {text, line, paragraph_index, source}.

    ``line`` is 1-based and **file-relative** when ``txt_line_offset`` is
    supplied (the count of source-file lines stripped before ``txt``:
    frontmatter, leading H1, blanks). It is ``None`` for frontmatter
    todos, which have no line anchor. ``paragraph_index`` matches the
    ``paragraph_blocks(txt)`` index. Frontmatter todos use -1.
    """
    from .obsidian import iter_percent_comment_blocks, parse_comment_prefix

    fm_items: list = []
    body_items: list = []

    fm_todos = fm.get('todos', [])
    if isinstance(fm_todos, str):
        fm_todos = [fm_todos] if fm_todos.strip() else []
    elif not isinstance(fm_todos, list):
        fm_todos = []
    for item in fm_todos:
        text = str(item).strip()
        if text:
            fm_items.append({'text': text, 'line': None, 'paragraph_index': -1, 'source': 'frontmatter'})

    paras = paragraph_blocks(txt)
    para_offsets: list[int] = []
    pos = 0
    for para in paras:
        idx = txt.find(para, pos)
        if idx < 0:
            idx = pos
        para_offsets.append(idx)
        pos = idx + len(para)

    def _anchor_para(start: int, end: int) -> int:
        para_idx = max(0, len(paras) - 1) if paras else 0
        for i, offset in enumerate(para_offsets):
            para_end = offset + len(paras[i])
            if offset <= start < para_end:
                return i
            if offset > end:
                stripped_para = paras[i].strip()
                if not stripped_para.startswith('<!--') and not stripped_para.startswith('%%'):
                    return i
        return para_idx

    for match in TODO_RE.finditer(txt):
        todo_text = ' '.join(match.group(1).split())
        if not todo_text:
            continue
        line = txt[:match.start()].count('\n') + 1 + txt_line_offset
        body_items.append({'text': todo_text, 'line': line, 'paragraph_index': _anchor_para(match.start(), match.end()), 'source': 'inline'})

    for start, end, inner in iter_percent_comment_blocks(txt):
        kind, _tag, body = parse_comment_prefix(inner)
        if kind != 'todo':
            continue
        todo_text = ' '.join(body.split())
        if not todo_text:
            continue
        line = txt[:start].count('\n') + 1 + txt_line_offset
        body_items.append({'text': todo_text, 'line': line, 'paragraph_index': _anchor_para(start, end), 'source': 'inline'})

    # Obsidian-style tasks, "- [ ] ...", outside fenced code and comments.
    masked = re.sub(r'```.*?```|~~~.*?~~~|<!--.*?-->|%%.*?%%', lambda m: re.sub(r'[^\n]', ' ', m.group(0)), txt, flags=re.DOTALL)
    for match in TASK_RE.finditer(masked):
        task_text = ' '.join(match.group(1).split())
        if not task_text:
            continue
        line = txt[:match.start()].count('\n') + 1 + txt_line_offset
        para_idx = 0
        for i, offset in enumerate(para_offsets):
            if offset <= match.start() < offset + len(paras[i]):
                para_idx = i
                break
        body_items.append({'text': task_text, 'line': line, 'paragraph_index': para_idx, 'source': 'task'})

    body_items.sort(key=lambda item: item['line'] or 0)
    return fm_items + body_items


def scan_notes(fm: dict, txt: str, txt_line_offset: int = 0) -> list:
    """Return NOTE items from inline <!-- NOTE[tag]: --> and standalone
    Obsidian %% NOTE[tag]: %% comments.

    Plain comments (``<!-- ... -->`` and ``%% ... %%``) are intentionally
    excluded so commented-out prose never floods Tasks.

    Each item: {text, tag, line, paragraph_index, source}. ``line`` is
    file-relative when ``txt_line_offset`` is supplied; see
    :func:`scan_todos` for details. ``paragraph_index`` matches the
    ``paragraph_blocks(txt)`` index used by the highlights renderer.
    """
    from .obsidian import iter_percent_comment_blocks, parse_comment_prefix

    notes: list = []

    paras = paragraph_blocks(txt)
    para_offsets: list[int] = []
    pos = 0
    for para in paras:
        idx = txt.find(para, pos)
        if idx < 0:
            idx = pos
        para_offsets.append(idx)
        pos = idx + len(para)

    def _anchor_para(start: int, end: int) -> int:
        para_idx = max(0, len(paras) - 1) if paras else 0
        for i, offset in enumerate(para_offsets):
            para_end = offset + len(paras[i])
            if offset <= start < para_end:
                return i
            if offset > end:
                stripped_para = paras[i].strip()
                if not stripped_para.startswith('<!--') and not stripped_para.startswith('%%'):
                    return i
        return para_idx

    for match in NOTE_RE.finditer(txt):
        tag = (match.group(1) or 'note').strip().lower()
        note_text = ' '.join(match.group(2).split())
        if not note_text:
            continue
        line = txt[:match.start()].count('\n') + 1 + txt_line_offset
        notes.append({'text': note_text, 'tag': tag, 'line': line, 'paragraph_index': _anchor_para(match.start(), match.end()), 'source': 'inline'})

    for start, end, inner in iter_percent_comment_blocks(txt):
        kind, tag, body = parse_comment_prefix(inner)
        if kind != 'note':
            continue
        note_text = ' '.join(body.split())
        if not note_text:
            continue
        line = txt[:start].count('\n') + 1 + txt_line_offset
        notes.append({'text': note_text, 'tag': tag, 'line': line, 'paragraph_index': _anchor_para(start, end), 'source': 'inline'})

    notes.sort(key=lambda item: item['line'] or 0)
    return notes


def _yaml_scalar(value: str) -> str:
    """*value* without the quotes YAML wraps around it.

    ``title: "Perkins's Office"`` is the title Perkins's Office: the quotes
    are how YAML lets a value hold an apostrophe or a colon, not part of it.
    """
    if len(value) >= 2 and value[0] == value[-1] == "'":
        return value[1:-1].replace("''", "'")
    if len(value) >= 2 and value[0] == value[-1] == '"':
        inner = value[1:-1]
        return inner.replace('\\"', '"').replace("\\\\", "\\")
    return value


def parse_simple_yaml(text: str) -> dict[str, object]:
    data: dict[str, object] = {}
    current_key = None
    for raw_line in text.splitlines():
        line = raw_line.rstrip()
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if line.lstrip().startswith("- ") and current_key:
            val = _yaml_scalar(line.lstrip()[2:].strip())
            if current_key not in data:
                data[current_key] = [val]
            elif isinstance(data[current_key], list):
                data[current_key].append(val)
            else:
                data[current_key] = [data[current_key], val]
            continue
        if raw_line[:1].isspace() and current_key:
            current = data.get(current_key)
            if isinstance(current, str):
                piece = line.strip()
                if piece:
                    data[current_key] = f"{current} {piece}"
                continue
        if ":" not in line:
            continue
        key, value = line.split(":", 1)
        key, value = key.strip(), value.strip()
        current_key = key
        if len(value) >= 2 and value[0] == "[" and value[-1] == "]":
            # A flow list, ``tags: [draft, ch2]``, as Obsidian writes them.
            data[key] = [_yaml_scalar(item.strip()) for item in value[1:-1].split(",") if item.strip()]
            continue
        data[key] = _yaml_scalar(value) if value else []
    return data


def frontmatter_text(text: str) -> str | None:
    """The frontmatter of *text* exactly as written, or None when it has none."""
    match = FRONTMATTER_RE.match(text)
    return match.group(1) if match else None


def replace_frontmatter(raw: str, text: str) -> str:
    """*raw* with its frontmatter replaced by *text*, exactly as typed.

    A file without frontmatter gets a block; blank *text* removes it. *text*
    must be YAML that reads as a mapping, or ValueError says where it is not,
    so a typo cannot quietly drop every field Proseview reads from it.
    """
    import yaml

    try:
        parsed = yaml.safe_load(text) if text.strip() else None
    except yaml.YAMLError as exc:
        mark = getattr(exc, "problem_mark", None)
        where = f" on line {mark.line + 1}" if mark is not None else ""
        problem = getattr(exc, "problem", None) or str(exc)
        raise ValueError(f"The frontmatter is not valid YAML{where}: {problem}") from None
    if parsed is not None and not isinstance(parsed, dict):
        raise ValueError("The frontmatter must be fields, one `name: value` per line")
    match = FRONTMATTER_RE.match(raw)
    body = raw[match.end():] if match else raw
    if not text.strip():
        return body.lstrip("\n")
    block = "---\n" + text.strip("\n") + "\n---\n"
    return block + body if match else block + "\n" + body


_PLAIN_YAML_SCALAR_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 _./()-]*$")
_YAML_RESERVED_WORDS = frozenset({"true", "false", "null", "yes", "no", "on", "off"})


def _format_yaml_scalar(value: str) -> str:
    clean = value.strip()
    if not clean:
        return ""
    if (
        _PLAIN_YAML_SCALAR_RE.match(clean)
        and clean.lower() not in _YAML_RESERVED_WORDS
        and ": " not in clean
        and " #" not in clean
    ):
        return clean
    return json.dumps(clean)


def update_frontmatter_scalar(raw: str, field_name: str, new_value: str) -> str:
    """Return *raw* with scalar *field_name* updated or removed in YAML frontmatter.

    Preserves existing frontmatter comments, key order, and unrelated fields.
    When *new_value* is blank, removes *field_name* (and drops the ``---``
    block if nothing remains). When the field is a list, only its first item
    (the one Proseview reads) is replaced or removed; the rest are kept.
    """
    import yaml

    clean = str(new_value or "").strip()
    formatted = f"{field_name}: {_format_yaml_scalar(clean)}" if clean else ""
    existing = frontmatter_text(raw)
    if existing is None or not existing.strip():
        return replace_frontmatter(raw, formatted)

    try:
        parsed = yaml.safe_load(existing)
    except yaml.YAMLError:
        parsed = None
    current = parsed.get(field_name) if isinstance(parsed, dict) else None

    key_re = re.compile(rf"^{re.escape(field_name)}\s*:")
    lines = existing.splitlines()
    out: list[str] = []
    found = False
    i = 0
    while i < len(lines):
        if key_re.match(lines[i]):
            found = True
            key_line = lines[i]
            i += 1
            # The field's value goes on until the next top-level key: indented
            # lines (block lists, folded text) and unindented "- item" lines.
            value_lines: list[str] = []
            while i < len(lines) and re.match(r"^(\s+\S|-(\s|$))", lines[i]):
                value_lines.append(lines[i])
                i += 1
            if isinstance(current, list):
                rest = [str(item).strip() for item in current[1:] if item is not None and str(item).strip()]
                items = ([clean] if clean else []) + rest
                if items:
                    quoted = [_format_yaml_scalar(item) for item in items]
                    if key_line.split(":", 1)[1].strip().startswith("["):
                        out.append(f"{field_name}: [{', '.join(quoted)}]")
                    else:
                        first = next((line for line in value_lines if line.lstrip().startswith("-")), "- ")
                        indent = first[: len(first) - len(first.lstrip())]
                        out.append(f"{field_name}:")
                        out.extend(f"{indent}- {item}" for item in quoted)
            elif formatted:
                out.append(formatted)
            continue
        out.append(lines[i])
        i += 1
    if not found and formatted:
        out.append(formatted)
    next_fm = "\n".join(out).strip("\n")
    return replace_frontmatter(raw, next_fm)


def split_frontmatter(text: str) -> tuple[dict[str, object], str]:
    match = FRONTMATTER_RE.match(text)
    if not match:
        return {}, text
    header = match.group(1)
    yaml = YAML(typ="base")
    yaml.version = (1, 2)
    try:
        parsed = yaml.load(header)
    except YAMLError:
        parsed = parse_simple_yaml(header)
    if not isinstance(parsed, dict):
        parsed = parse_simple_yaml(header)
    for key in ("pov", "characters", "where"):
        value = parsed.get(key)
        if isinstance(value, list):
            parsed[key] = [_property_link(item) for item in value]
        elif isinstance(value, str):
            parsed[key] = _property_link(value)
    return parsed, text[match.end():]


def _property_link(value: object) -> object:
    if isinstance(value, str):
        clean = value.strip()
        if clean.startswith("[[") and clean.endswith("]]"):
            from .obsidian import split_wikilink

            return split_wikilink(clean[2:-2])["target"]
    return value


def extract_scene_text(text: str) -> str:
    lines = text.splitlines()
    start = 0
    while start < len(lines) and not lines[start].strip():
        start += 1
    if start < len(lines) and lines[start].lstrip().startswith("# "):
        start += 1
    while start < len(lines) and not lines[start].strip():
        start += 1
    return "\n".join(lines[start:])


def scene_header(raw: str) -> str:
    """Everything in *raw* before the prose :func:`extract_scene_text` returns.

    The frontmatter, the title heading and the blank lines around them. Found
    by structure, never by searching for the prose: a scene's opening words can
    also appear in its frontmatter, and an empty scene has none to search for.
    """
    match = FRONTMATTER_RE.match(raw)
    end = match.end() if match else 0
    heading_seen = False
    for line in raw[end:].splitlines(keepends=True):
        if line.strip():
            if heading_seen or not line.lstrip().startswith("# "):
                break
            heading_seen = True
        end += len(line)
    return raw[:end]


def _unquote(value: str) -> str:
    """``"Day 87: First Results"`` without its quotes. A title with a colon
    has to be quoted in YAML, and the simple parser keeps the quotes."""
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        return value[1:-1]
    return value


def _is_scene(fm: dict[str, object]) -> bool:
    """False when frontmatter opts the file out with ``scene: false``."""
    raw = fm.get("scene")
    if raw is None:
        return True
    if isinstance(raw, bool):
        return raw
    return str(raw).strip().lower() not in {"false", "no", "off", "0"}


def resolve_manuscript_dir(root: Path, manuscript_subdir: str) -> Path:
    """Return the directory scenes are read from: ``root/<manuscript_path>``.

    ``manuscript_path: .`` makes the whole folder the manuscript. The folder
    may not exist: Proseview then has no scenes and opens the folder as plain
    Markdown (see :func:`manuscript_missing`), rather than guessing which of
    its files are the book.
    """
    subdir = manuscript_subdir.strip("/")
    if not subdir or subdir == ".":
        return root
    return root / subdir


def manuscript_missing(root: Path, manuscript_subdir: str) -> bool:
    """True when there is no manuscript folder, so the book features are off."""
    return not resolve_manuscript_dir(root, manuscript_subdir).is_dir()


def natural_path_key(path: Path):
    """Compare numeric runs within each path component, with a stable tie-break."""
    components = tuple(
        tuple((0, int(piece)) if piece.isdecimal() else (1, piece.casefold())
              for piece in re.split(r"(\d+)", part))
        for part in path.parts
    )
    return components, path.as_posix()


#: The template New scene starts from, relative to the book's root.
SCENE_TEMPLATE = "templates/scene.md"


def iter_scene_paths(manuscript_dir: Path, cfg: Config | None = None) -> list[Path]:
    """Find candidate Markdown files within the configured folder layout."""
    cfg = cfg or Config()
    excluded = set(cfg.exclude_dirs)
    # A book whose manuscript is its root keeps New scene's templates/ there;
    # templates/scene.md is never a scene.
    if (cfg.manuscript_subdir or ".").strip("/") in {"", "."}:
        excluded.add(SCENE_TEMPLATE.split("/")[0])
    paths: list[Path] = []

    def walk(folder: Path, depth: int) -> None:
        try:
            entries = tuple(folder.iterdir())
        except (FileNotFoundError, NotADirectoryError):
            return
        for path in entries:
            if path.name.startswith(".") or path.is_symlink():
                continue
            if path.is_dir():
                if (depth < (2 if cfg.parts else 1) and path.name not in CONTEXT_SKIP_DIRS
                        and path.relative_to(manuscript_dir).as_posix() not in excluded):
                    walk(path, depth + 1)
            elif path.suffix == ".md" and path.name.lower() != "readme.md" and path.is_file():
                paths.append(path)

    walk(manuscript_dir, 0)
    return sorted(paths, key=natural_path_key if cfg.natural_scene_order else None)


def load_spine(root: Path, cfg: Config) -> list[SpineScene]:
    """Resolve membership, chapter identity, and reading order together."""
    root = root.resolve()
    if cfg.book_setup_required:
        return []
    if cfg.longform_index:
        from .longform import index_spine, read_draft

        try:
            draft = read_draft(root, cfg.longform_index)
            return index_spine(root, draft, chapter_per_file=cfg.chapter_per_file)
        except (OSError, ValueError):
            return []
    manuscript = resolve_manuscript_dir(root, cfg.manuscript_subdir)
    loaded = []
    folder_chapters: dict[Path, str] = {}
    for path in iter_scene_paths(manuscript, cfg):
        try:
            raw = read_repo_text(path)
        except FileNotFoundError:
            continue
        fm, body = split_frontmatter(raw)
        if not _is_scene(fm):
            continue
        named = str(fm.get("chapter") or "").strip()
        if named:
            folder_chapters[path.parent] = named
        loaded.append((path, fm, body, raw, named))

    spine = []
    previous = None
    chapter_id = ""
    for index, (path, fm, body, raw, named) in enumerate(loaded):
        relative = path.relative_to(manuscript)
        part = relative.parts[0] if cfg.parts and len(relative.parts) == 3 else ""
        folder = path.parent.name if part else scene_chapter(path, manuscript)
        if cfg.chapter_per_file and len(relative.parts) == 1:
            title = named or path.stem
            group = relative
        else:
            title = named or folder_chapters.get(path.parent) or folder
            # Legacy exports use contiguous runs of the same chapter label.
            # Parts distinguish folders even when their chapter labels repeat.
            group = (path.parent, title) if cfg.parts else title
        if group != previous:
            chapter_id = relative.as_posix()
            previous = group
        spine.append(SpineScene(path, chapter_id, title, folder, part, index, fm, body, raw))
    return spine


def spine_scene_keys(root: Path, cfg: Config, spine: list[SpineScene] | None = None) -> dict[str, str]:
    """Map vault-relative paths to the manuscript-relative keys used in routes."""
    root = root.resolve()
    manuscript = resolve_manuscript_dir(root, cfg.manuscript_subdir)
    entries = load_spine(root, cfg) if spine is None else spine
    return {entry.path.relative_to(root).as_posix(): entry.path.relative_to(manuscript).as_posix()
            for entry in entries}


_SPECIAL_CHAPTER = re.compile(r"(?:^|[-_ ])(prolog|epilog)(?:ue)?(?:$|[-_ ])", re.IGNORECASE)
_BARE_NUMBER_LABEL = re.compile(r"(?:(?:chapter|ch)\.?\s*)?\d+", re.IGNORECASE)


def special_chapter(folder: str) -> str:
    """``Prologue`` or ``Epilogue`` for a folder named that way (``ch00-prolog``), else empty."""
    match = _SPECIAL_CHAPTER.search(folder or "")
    if not match:
        return ""
    return "Prologue" if match.group(1).lower() == "prolog" else "Epilogue"


def scene_chapter(path: Path, manuscript_dir: Path) -> str:
    """Default chapter label for a scene, when frontmatter does not name one.

    The chapter folder, so ``manuscript/ch01/01-opening.md`` groups under
    ``ch01``. Files directly in the manuscript fall back to its own name.
    """
    relative = path.relative_to(manuscript_dir)
    return relative.parts[0] if len(relative.parts) > 1 else manuscript_dir.name


#: Placeholder used when ``collect_scene_stats(lexical=False)`` skips the
#: MATTR/MTLD pass. Same shape as the real result, zeroed, so ``SceneStats``
#: keeps one field layout regardless of how it was built.
_EMPTY_LEXICAL = LexicalStats(tokens=0, types=0, ttr=0.0, mattr=0.0, mtld=0.0)


def _extract_scene_label(fm: object, label_field: str) -> tuple[str, bool]:
    """Return ``(scalar_label, is_list)`` for *label_field* in frontmatter."""
    if not isinstance(fm, dict):
        return "", False
    raw_val = fm.get(label_field)
    if isinstance(raw_val, str) and raw_val.strip().startswith("["):
        # parse_simple_yaml keeps a flow list (``label: [a, b]``) as text.
        import yaml

        try:
            raw_val = yaml.safe_load(raw_val)
        except yaml.YAMLError:
            pass
    if raw_val is None or isinstance(raw_val, bool):
        return "", False
    if isinstance(raw_val, (list, tuple)):
        items = [str(item).strip() for item in raw_val if item is not None and not isinstance(item, bool) and str(item).strip()]
        if not items:
            return "", False
        return items[0], True
    text = str(raw_val).strip()
    return text, False


def collect_scene_stats(
    root: Path,
    manuscript_subdir: str | Config = "manuscript",
    *,
    characters_dir: str = "story-bible/characters",
    lexical: bool = True,
    spine: list[SpineScene] | None = None,
) -> list[SceneStats]:
    """Index the manuscript, optionally skipping the MATTR/MTLD pass.

    With ``lexical=False`` the type-token measures come back zeroed. Only the
    Analysis tab reads them -- the scatter chart and the table's Variety column
    -- so a dashboard build skips them.

    The style pass always runs: the reading view's stat grid and the ``repeats``
    highlight pass are built from it, and both are wanted on every scene the
    reader opens.
    """
    if isinstance(manuscript_subdir, Config):
        cfg = manuscript_subdir
        characters_dir = cfg.characters_dir
    else:
        cfg = Config(manuscript_path=manuscript_subdir)
    root = root.resolve()
    label_field = cfg.story.label_field
    sw = build_content_stopwords(root, characters_dir)
    scenes: list[SceneStats] = []
    global_counts: Counter[str] = Counter()
    temp_scenes = []
    for entry in load_spine(root, cfg) if spine is None else spine:
        txt = extract_scene_text(entry.body)
        # Measured without the TODOs and notes; *txt* keeps them, because
        # their line anchors and the page itself need the scene as written.
        prose = prose_only(txt)
        # Contractions ("wasn't", "they're") and everyday words are never
        # what a scene is about, however rarely the rest of the book uses them.
        toks = [
            t for t in lexical_tokens(prose)
            if t not in sw and len(t) > 3 and t not in KEYWORD_STOPWORDS
            and "'" not in t and "\u2019" not in t
        ]
        global_counts.update(toks)
        # Lines in the original file before the extracted prose starts
        offset = scene_header(entry.raw).count("\n")
        temp_scenes.append((entry, txt, prose, toks, offset))

    for entry, txt, prose, toks, txt_line_offset in temp_scenes:
        p, fm = entry.path, entry.frontmatter
        words = count_words(prose)
        lex = calculate_lexical_stats(prose) if lexical else _EMPTY_LEXICAL
        st = analyze_style_shape(prose, sw)
        scene_counts = Counter(toks)
        distinctive = []
        for word, count in scene_counts.most_common(20):
            score = count / (global_counts[word] + 1)
            distinctive.append((word, score))
        flavor = tuple(w for w, _ in sorted(distinctive, key=lambda x: x[1], reverse=True)[:3])

        loc = str(fm.get("where", fm.get("location", p.parent.name))).strip()
        if not loc:
            loc = p.parent.name

        ch = entry.chapter_title
        # ``chapter: 0`` in a ch00-prolog folder is the prologue, not "Chapter 0".
        special = special_chapter(p.parent.name)
        if special and _BARE_NUMBER_LABEL.fullmatch(ch or p.parent.name):
            ch = special
        elif special and ch == p.parent.name:
            ch = special

        scene_label, label_is_list = _extract_scene_label(fm, label_field)

        scenes.append(SceneStats(
            p.relative_to(root), ch,
            _unquote(str(fm.get("title", p.stem.replace("-", " ").title())).strip()),
            str(fm.get("status", "unknown")).strip() or "unknown",
            txt, words, len(paragraph_blocks(prose)),
            sum(1 for l in prose.splitlines() if l.lstrip().startswith("#")),
            len(prose), max(1, math.ceil(words / 250)),
            lex.tokens, lex.types, lex.ttr, lex.mattr, lex.mtld,
            float(st["avg_sentence_words"]), float(st["sent_len_stdev"]), float(st["dialogue_pct"]),
            float(st["avg_paragraph_words"]), float(st["short_paragraph_pct"]),
            float(st["questions_per_1k"]), float(st["italics_per_1k"]),
            float(st["first_person_per_1k"]), float(st["passive_per_1k"]),
            float(st["crutch_per_1k"]), float(st["sensory_density"]),
            float(st["energy_score"]), float(st["repetition_score"]),
            st["repetition_examples"], st["top_dialogue"], flavor,
            loc, fm, scan_todos(fm, txt, txt_line_offset), scan_notes(fm, txt, txt_line_offset), txt_line_offset,
            frontmatter_text(entry.raw),
            label=scene_label,
            label_is_list=label_is_list,
            book_index=entry.book_index,
            chapter_id=entry.chapter_id,
            chapter_title=entry.chapter_title,
            part=entry.part,
        ))
    if not cfg.parts and not cfg.chapter_per_file and not cfg.longform_index:
        separate_shared_chapters(scenes)
    return scenes


def separate_shared_chapters(scenes: list[SceneStats]) -> None:
    """Keep two chapter folders apart when their scenes say the same chapter.

    A chapter is a folder, and ``chapter:`` is its name. Grouping by the name
    alone silently merged, say, ``ch06/`` and ``ch06-legacy/`` when both said
    ``chapter: 6``: one chapter of twice the words in the table, the charts
    and the per-chapter goal. Such scenes get "Chapter 6 · ch06" and keep
    the name as written in ``chapter_shared``, so the dashboard can say so.
    """
    folders: dict[str, set[str]] = defaultdict(set)
    for scene in scenes:
        folders[scene.chapter].add(scene.path.parent.as_posix())
    for scene in scenes:
        if len(folders[scene.chapter]) < 2:
            continue
        name = scene.chapter
        label = f"Chapter {name}" if name.isdigit() else name
        scene.chapter_shared = name
        scene.chapter = f"{label} \u00b7 {scene.path.parent.name}"


def scene_mtld_median(scenes: list[SceneStats]) -> float:
    """The manuscript's own MTLD median.

    Computed per chapter and per baseline for a long time, and read by nothing:
    ``build_dashboard`` opened with ``del baseline``. It is the reference that
    needs no corpus, and the one that answers the question a writer revising
    actually has -- which scene is unlike the rest of my book.
    """
    vals = [s.mtld for s in scenes if s.mtld]
    return statistics.median(vals) if vals else 0.0


def scene_mattr_median(scenes: list[SceneStats]) -> float:
    vals = [s.mattr for s in scenes if s.mattr]
    return statistics.median(vals) if vals else 0.0


def goal_position(v: float, g: tuple[float, float]) -> str:
    if v < g[0]:
        return "below"
    return "above" if v > g[1] else "inside"


def scene_is_outlier(s: SceneStats, cfg: Config) -> bool:
    """True when a scene repeats its words more than the bands allow.

    Only *below* the band is a problem: the band is a floor, and a scene richer
    in words than it is fine. Flagging both sides put a Review badge on nearly
    every scene of a book written above the genre range. An empty scene has
    nothing to measure.
    """
    if s.words <= 0:
        return False
    return (goal_position(s.mattr, cfg.mattr_band) == "below"
            or goal_position(s.mtld, cfg.mtld_band) == "below")


def scene_severity(s: SceneStats, cfg: Config) -> float:
    """How far under the bands a scene sits; above them is not a problem."""
    sev = 0.0
    if s.mattr < cfg.mattr_band[0]:
        sev += cfg.mattr_band[0] - s.mattr
    if s.mtld < cfg.mtld_band[0]:
        sev += (cfg.mtld_band[0] - s.mtld) / 100
    return sev


def revision_signal(s: SceneStats, cfg: Config) -> str:
    m_p, l_p = goal_position(s.mattr, cfg.mattr_band), goal_position(s.mtld, cfg.mtld_band)
    p = []
    if s.words and m_p == "below":
        p.append(f"Words repeat close together (local variety {s.mattr:.3f}, under {cfg.mattr_band[0]:.2f})")

    if s.words and l_p == "below":
        p.append(f"The scene keeps returning to the same words (variety {s.mtld:.0f}, under {cfg.mtld_band[0]:.0f})")

    if s.dialogue_pct > 45:
        p.append(f"High dialogue ({int(s.dialogue_pct)}%)")
    if s.avg_sentence_words < 8:
        p.append(f"Short sentences (Avg {s.avg_sentence_words} words)")
    if s.short_paragraph_pct > 65:
        p.append(f"Many short paragraphs ({int(s.short_paragraph_pct)}%)")
    if s.repetition_examples:
        p.append(f"Top repeated words: {', '.join(s.repetition_examples)}")
    return " • ".join(p)


def chapter_summaries(scenes: list[SceneStats]) -> list[ChapterSummary]:
    grouped: dict[str, list[SceneStats]] = defaultdict(list)
    for s in scenes:
        grouped[s.chapter_id or s.chapter].append(s)
    summaries = []
    for ch_scenes in grouped.values():
        ch = ch_scenes[0].chapter
        txt = "\n".join(s.text for s in ch_scenes)
        lex = calculate_lexical_stats(txt)
        m_vals = [s.mattr for s in ch_scenes]
        l_vals = [s.mtld for s in ch_scenes]
        summaries.append(ChapterSummary(
            ch, len(ch_scenes), sum(s.words for s in ch_scenes), lex,
            statistics.median(m_vals), statistics.median(l_vals),
            sum(s.dialogue_pct for s in ch_scenes) / len(ch_scenes),
            sum(s.avg_sentence_words for s in ch_scenes) / len(ch_scenes),
            sum(s.short_paragraph_pct for s in ch_scenes) / len(ch_scenes),
        ))
    return summaries


def resolve_baseline(baseline: str, scenes: list[SceneStats], root: Path) -> BaselineStats | None:
    val = baseline.strip().lower()
    if not val or val == "none":
        return None
    sel: list[SceneStats] = []
    label = baseline
    if val in {"auto", "ch01"}:
        sel = [s for s in scenes if s.chapter == "Chapter 1"]
        label = "Chapter 1"
    elif val.startswith("chapter:"):
        raw = baseline.split(":", 1)[1].strip()
        sel = [s for s in scenes if raw.lower() in s.chapter.lower()]
        label = raw
    else:
        cand = (root / baseline).resolve() if not Path(baseline).is_absolute() else Path(baseline)
        sel = [s for s in scenes if (root / s.path).resolve() == cand or s.path.as_posix() == baseline]
        label = str(baseline)
    if not sel:
        return None
    txt = "\n".join(s.text for s in sel)
    return BaselineStats(
        label, len(sel), sum(s.words for s in sel),
        calculate_lexical_stats(txt),
        statistics.median([s.mattr for s in sel]),
        statistics.median([s.mtld for s in sel]),
    )


def filter_scenes(scenes: list[SceneStats], focus: str, cfg: Config) -> list[SceneStats]:
    if not focus or focus.lower() == "all":
        return scenes
    terms = [t.strip().lower() for t in focus.split(",")]
    filtered: list[SceneStats] = []
    for s in scenes:
        for t in terms:
            if t == "outliers" and scene_is_outlier(s, cfg):
                filtered.append(s)
                break
            if t == "low" and (goal_position(s.mattr, cfg.mattr_band) == "below"
                               or goal_position(s.mtld, cfg.mtld_band) == "below"):
                filtered.append(s)
                break
            if t == "high" and (goal_position(s.mattr, cfg.mattr_band) == "above"
                                or goal_position(s.mtld, cfg.mtld_band) == "above"):
                filtered.append(s)
                break
            if t.startswith("chapter:") and t.split(":", 1)[1].strip() in s.chapter.lower():
                filtered.append(s)
                break
            if t.startswith("path:") and t.split(":", 1)[1].strip() in s.path.as_posix().lower():
                filtered.append(s)
                break
    return filtered


def sort_scenes(scenes: list[SceneStats], key: str, rev: bool,
                cfg: Config | None = None) -> list[SceneStats]:
    funcs: dict[str, Any] = {
        # Posix so ordering and search behave the same on every platform.
        "path": lambda s: (s.book_index is None, s.book_index, s.path.as_posix()),
        "chapter": lambda s: (s.book_index is None, s.book_index, s.chapter, s.path.as_posix()),
        "words": lambda s: s.words,
        "mattr": lambda s: s.mattr,
        "mtld": lambda s: s.mtld,
        "dialogue": lambda s: s.dialogue_pct,
    }
    if key == "severity":
        if cfg is None:
            raise ValueError("sort_scenes(key='severity') requires cfg")
        return sorted(scenes, key=lambda s: scene_severity(s, cfg), reverse=rev)
    return sorted(scenes, key=funcs.get(key, funcs["path"]), reverse=rev)
