"""A diff written the way a manuscript is marked up.

The patch tables in :mod:`proseview.server` compare lines, which suits code:
one line of prose is a whole paragraph, so an edited word shows the paragraph
twice. This view compares paragraphs and then words, and prints each edited
paragraph once with the cut words struck and the new ones beside them (or old
and new side by side in split mode).

Paragraph breaks are marked alongside word edits when a passage is split or
joined. Other spacing and wrapping changes are visible in the raw view.
"""

from __future__ import annotations

from collections import Counter, defaultdict
import difflib
from html import escape
from itertools import accumulate
import re
from typing import Collection, Iterator, NamedTuple

#: Unchanged words between two edits that are too few to read as unchanged:
#: "she |knew the| name |of|" is one edit, not two around "name".
_ISLAND_WORDS = 2
#: How much two paragraphs share before one counts as an edit of the other.
_SAME_PARAGRAPH = 0.4
#: An isolated replacement can be anchored by a shared phrase.
_SHARED_PHRASE_WORDS = 5
#: Regrouping edited paragraphs requires stronger evidence than pairing two.
_REFLOW_SIMILARITY = 0.5

_FRONTMATTER = re.compile(r"\A---[ \t]*\n(.*?)(?:\n|(?<=\n))(?:---|\.\.\.)[ \t]*(?:\n|\Z)", re.S)
_FENCE = re.compile(r" {0,3}(`{3,}|~{3,})")
#: A line that starts its own block, or sits in one, keeps its line break.
_OWN_LINE = re.compile(r"\s*(?:[-*+] |\d+[.)] |>|#{1,6} |\||<)| {4}|\t")
#: Words, with dashes splitting "them—all" into two.
_WORD = re.compile(r"[^\s\u2014\u2013]+[\u2014\u2013]*\s*|[\u2014\u2013]+\s*")
_EMPHASIS = re.compile(r"(?<![\w*\\])(\*{1,3}|_{1,2})(?=\S)([^*_<\n]+?)(?<=\S)\1(?![\w*])")


class _Span(NamedTuple):
    """A paragraph and the lines it takes up, ``start`` to before ``end``."""

    text: str
    start: int
    end: int


def _spans(text: str) -> list[_Span]:
    """Blocks between blank lines, with soft line breaks joined.

    A fenced block stays whole and keeps its lines.
    """
    out: list[_Span] = []
    block: list[str] = []
    fence = ""
    first = at = 0

    def close(end: int) -> None:
        if block:
            out.append(_Span("\n".join(block), first, end))
            block.clear()

    for at, line in enumerate(text.split("\n")):
        if not block:
            first = at
        opened = _FENCE.match(line)
        if fence:
            block.append(line)
            if opened and opened[1].startswith(fence) and not line.strip(" `~"):
                fence = ""
                close(at + 1)
            continue
        if opened:
            close(at)
            first = at
            fence = opened[1]
            block.append(line)
        elif not line.strip():
            close(at)
        elif block and not _OWN_LINE.match(line) and not re.search(r"(?:  |\\)$", block[-1]) and not block[-1].lstrip().startswith("#"):
            block[-1] = f"{block[-1].rstrip()} {line.strip()}"
        else:
            block.append(line)
    close(at + 1)
    return out


def _paragraphs(text: str) -> list[str]:
    return [span.text for span in _spans(text)]


def _key(paragraph: str) -> str:
    return " ".join(paragraph.split())


def _count(tokens: list[str]) -> int:
    return sum(1 for token in tokens if re.search(r"\w", token))


def _mark(tag: str, text: str) -> str:
    """Wrap *text*, leaving its trailing space outside the coloured part."""
    core = text.rstrip()
    return f"<{tag}>{escape(core)}</{tag}>{text[len(core):]}" if core else ""


def _word_diff(old: str, new: str) -> tuple[str, str, str, int, int]:
    """``(merged, old side, new side, words added, words cut)`` as HTML."""
    a, b = _WORD.findall(old), _WORD.findall(new)
    ops = difflib.SequenceMatcher(None, [w.strip() for w in a], [w.strip() for w in b], autojunk=False).get_opcodes()
    added = sum(_count(b[j1:j2]) for tag, _i1, _i2, j1, j2 in ops if tag != "equal")
    cut = sum(_count(a[i1:i2]) for tag, i1, i2, _j1, _j2 in ops if tag != "equal")
    runs: list[list] = []
    for index, (tag, i1, i2, j1, j2) in enumerate(ops):
        same = tag == "equal" and not (0 < index < len(ops) - 1 and i2 - i1 <= _ISLAND_WORDS)
        if runs and not same and not runs[-1][0]:
            runs[-1][2], runs[-1][4] = i2, j2
        else:
            runs.append([same, i1, i2, j1, j2])
    merged: list[str] = []
    left: list[str] = []
    right: list[str] = []

    def add(piece: str) -> None:
        # The last word of a paragraph has no space after it, so an edit that
        # follows it in the merged text would run into it.
        if piece and merged and not merged[-1][-1:].isspace():
            merged.append(" ")
        if piece:
            merged.append(piece)

    for same, i1, i2, j1, j2 in runs:
        before, after = "".join(a[i1:i2]), "".join(b[j1:j2])
        if same:
            if merged and not merged[-1].endswith(("\u2014", "\u2013", "\u2014</ins>", "\u2013</ins>", "\u2014</del>")):
                add(escape(after))
            else:
                merged.append(escape(after))
            left.append(escape(before))
            right.append(escape(after))
            continue
        old_html, new_html = _mark("del", before), _mark("ins", after)
        if merged and merged[-1].endswith(("\u2014", "\u2013")):
            merged.append(old_html or new_html)
            if old_html and new_html:
                add(new_html)
        else:
            add(old_html)
            add(new_html)
        left.append(old_html)
        right.append(new_html)
    return "".join(merged), "".join(left), "".join(right), added, cut


def _alike(a: Counter, b: Counter) -> bool:
    total = sum(a.values()) + sum(b.values())
    return bool(total) and 2 * sum((a & b).values()) / total >= _SAME_PARAGRAPH


class _Block(NamedTuple):
    """One step through both versions.

    ``same`` and both kinds of reflow can cover multiple paragraphs, ``edit``
    one on each side. A ``cut`` has no new paragraph, so ``j1`` is where it would go.
    """

    kind: str
    i1: int
    i2: int
    j1: int
    j2: int


def _reflow_key(span: _Span) -> str:
    # A paragraph break can change how Markdown blocks render, even when
    # their words are the same. Only combine ordinary prose paragraphs.
    if "\n" in span.text or _OWN_LINE.match(span.text) or _FENCE.match(span.text):
        return ""
    if re.fullmatch(r"\s*([-*_])\s*(?:\1\s*){2,}", span.text):
        return ""
    return _key(span.text)


def _reflow_end(old: list[str], new: list[str], i: int, j: int) -> tuple[int, int] | None:
    """Find the first shared paragraph end after matching from these starts."""
    before, after = old[i], new[j]
    while before and after:
        if before == after:
            return i + 1, j + 1
        if before.startswith(after + " ") and j + 1 < len(new):
            before = before[len(after) + 1:]
            j += 1
            after = new[j]
        elif after.startswith(before + " ") and i + 1 < len(old):
            after = after[len(before) + 1:]
            i += 1
            before = old[i]
        else:
            break
    return None


def _exact_reflows(old: list[_Span], new: list[_Span], i1: int, i2: int, j1: int, j2: int) -> Iterator[_Block]:
    """Anchor regrouped prose whose wording is unchanged."""
    before = [_reflow_key(p) for p in old[i1:i2]]
    after = [_reflow_key(p) for p in new[j1:j2]]
    starts: dict[str, list[int]] = defaultdict(list)
    for j, text in enumerate(after):
        if text:
            starts[text.split(" ", 1)[0]].append(j)
    i = next_j = 0
    while i < len(before):
        for j in starts.get(before[i].split(" ", 1)[0], ()):
            if j < next_j:
                continue
            end = _reflow_end(before, after, i, j)
            if end and end != (i + 1, j + 1):
                yield _Block("reflow", i1 + i, i1 + end[0], j1 + j, j1 + end[1])
                i, next_j = end
                break
        else:
            i += 1


def _paragraph_word_indices(spans: list[_Span]) -> tuple[list[str], list[int], list[int]]:
    words: list[str] = []
    paragraphs: list[int] = []
    lengths: list[int] = []
    for index, span in enumerate(spans):
        tokens = [word.rstrip() for word in _WORD.findall(_reflow_key(span))]
        words.extend(tokens)
        paragraphs.extend([index] * len(tokens))
        lengths.append(len(tokens))
    return words, paragraphs, lengths


def _edited_reflows(old: list[_Span], new: list[_Span], i1: int, i2: int, j1: int, j2: int) -> Iterator[_Block]:
    """Find adjacent paragraphs linked by an ordered match of their words."""
    if i1 == i2 or j1 == j2 or (i2 - i1 == j2 - j1 == 1):
        return
    before, old_paragraphs, old_lengths = _paragraph_word_indices(old[i1:i2])
    after, new_paragraphs, new_lengths = _paragraph_word_indices(new[j1:j2])
    # On a large rewritten passage, anchor on distinctive words first.
    matcher = difflib.SequenceMatcher(None, before, after)
    links = Counter((old_paragraphs[a + offset], new_paragraphs[b + offset])
                    for a, b, size in matcher.get_matching_blocks() for offset in range(size))
    groups: list[tuple[_Block, int]] = []
    for (i, j), count in links.items():
        shorter = min(old_lengths[i], new_lengths[j])
        # A handful of substitutions can leave few anchors in a short fragment.
        if 2 * count < shorter and shorter - count > 3:
            continue
        if groups:
            previous, shared = groups[-1]
            # Branches from the same paragraph join only across adjacent prose.
            if i <= previous.i2 and j <= previous.j2 and (i < previous.i2 or j < previous.j2):
                groups[-1] = (previous._replace(i2=i + 1, j2=j + 1), shared + count)
                continue
        groups.append((_Block("reflow-edit", i, i + 1, j, j + 1), count))
    end_old = end_new = 0
    for (kind, a, b, c, d), shared in groups:
        if a < end_old or c < end_new or (b - a == d - c == 1):
            continue
        size = sum(old_lengths[a:b]) + sum(new_lengths[c:d])
        if 2 * shared >= _REFLOW_SIMILARITY * size:
            yield _Block(kind, i1 + a, i1 + b, j1 + c, j1 + d)
            end_old, end_new = b, d


def _reflows(old: list[_Span], new: list[_Span], i1: int, i2: int, j1: int, j2: int) -> Iterator[_Block]:
    i, j = i1, j1
    for block in _exact_reflows(old, new, i1, i2, j1, j2):
        yield from _edited_reflows(old, new, i, block.i1, j, block.j1)
        yield block
        i, j = block.i2, block.j2
    yield from _edited_reflows(old, new, i, i2, j, j2)


def _paragraph_edits(old: list[_Span], new: list[_Span], i1: int, i2: int, j1: int, j2: int) -> Iterator[_Block]:
    words_new = [Counter(p.text.split()) for p in new[j1:j2]]
    j = j1
    for i in range(i1, i2):
        words = Counter(old[i].text.split())
        match = next((k for k in range(j, j2) if _alike(words, words_new[k - j1])), None)
        if match is None and i2 - i1 == j2 - j1 == 1:
            # The surrounding paragraphs already constrain the location. A
            # retained phrase can identify this pair through a large rewrite.
            before = _reflow_key(old[i]).split()
            after = _reflow_key(new[j]).split()
            if min(len(before), len(after)) >= _SHARED_PHRASE_WORDS:
                anchor = difflib.SequenceMatcher(None, before, after, autojunk=False).find_longest_match()
                if anchor.size >= _SHARED_PHRASE_WORDS:
                    match = j
        if match is None:
            yield _Block("cut", i, i + 1, j, j)
            continue
        for k in range(j, match):
            yield _Block("add", i, i, k, k + 1)
        yield _Block("edit", i, i + 1, match, match + 1)
        j = match + 1
    for k in range(j, j2):
        yield _Block("add", i2, i2, k, k + 1)


def _word_offsets(paragraphs: list[str]) -> Iterator[int]:
    return accumulate((len(text.split()) for text in paragraphs), initial=0)


def _blocks(old: list[_Span], new: list[_Span]) -> Iterator[_Block]:
    before, after = [_key(p.text) for p in old], [_key(p.text) for p in new]
    if before != after and " ".join(before) == " ".join(after):
        # Identical prose can contain repeated paragraphs. Anchor those at
        # their word positions so a split doesn't match a later repetition.
        matcher = difflib.SequenceMatcher(None, list(zip(_word_offsets(before), before)),
                                          list(zip(_word_offsets(after), after)), autojunk=False)
    else:
        matcher = difflib.SequenceMatcher(None, before, after, autojunk=False)
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            yield _Block("same", i1, i2, j1, j2)
            continue
        i, j = i1, j1
        for reflow in _reflows(old, new, i1, i2, j1, j2):
            yield from _paragraph_edits(old, new, i, reflow.i1, j, reflow.j1)
            yield reflow
            i, j = reflow.i2, reflow.j2
        yield from _paragraph_edits(old, new, i, i2, j, j2)


_BREAK_ADDED = '<span class="pd-break is-add">Paragraph break added</span>'
_BREAK_REMOVED = '<span class="pd-break is-cut">Paragraph break removed</span>'


def _reflow_fragment(words: list[str], start: int, end: int, tag: str,
                     breaks: set[int], markers: dict[int, str]) -> str:
    """Render a word run, closing highlights before a break or marker."""
    pieces: list[str] = []
    for at in range(start + 1, end + 1):
        if at not in breaks and at not in markers:
            continue
        text = "".join(words[start:at])
        core = text.rstrip()
        pieces.append(_mark(tag, core) if tag else escape(core))
        if at in markers:
            pieces.extend((" ", markers[at]))
        pieces.append(text[len(core):])
        start = at
    tail = "".join(words[start:end])
    pieces.append(_mark(tag, tail) if tag else escape(tail))
    return "".join(pieces)


def _reflow_diff(old: list[_Span], new: list[_Span]) -> tuple[str, str, str, int, int]:
    a = _WORD.findall("\n\n".join(p.text for p in old))
    b = _WORD.findall("\n\n".join(p.text for p in new))
    before, after = [w.rstrip() for w in a], [w.rstrip() for w in b]
    ops = ([("equal", 0, len(a), 0, len(b))] if before == after else
           difflib.SequenceMatcher(None, before, after, autojunk=False).get_opcodes())
    old_breaks = {i for i, word in enumerate(a, 1) if "\n\n" in word}
    new_breaks = {i for i, word in enumerate(b, 1) if "\n\n" in word}
    removed, added = old_breaks.copy(), new_breaks.copy()
    for tag, i1, i2, j1, j2 in ops:
        if tag == "equal":
            # Either neighboring word can anchor an existing break.
            pairs = ((i, j1 + i - i1) for i in range(i1, i2 + 1))
        else:
            # If an entire phrase was revised around a break, match breaks
            # within that phrase in their reading order.
            pairs = zip(sorted(i for i in removed if i1 < i < i2), sorted(j for j in added if j1 < j < j2))
        for i, j in pairs:
            if i in removed and j in added:
                removed.remove(i)
                added.remove(j)

    old_markers = dict.fromkeys(removed, _BREAK_REMOVED)
    new_markers = dict.fromkeys(added, _BREAK_ADDED)
    # Inline reads in the suggested paragraph layout, even for cut prose.
    inline_old = [word.replace("\n\n", " ") for word in a]
    merged: list[str] = []
    left: list[str] = []
    right: list[str] = []
    plus = minus = 0
    for tag, i1, i2, j1, j2 in ops:
        old_tag, new_tag = ("", "") if tag == "equal" else ("del", "ins")
        left.append(_reflow_fragment(a, i1, i2, old_tag, old_breaks, old_markers))
        right.append(_reflow_fragment(b, j1, j2, new_tag, new_breaks, new_markers))
        if tag == "equal":
            markers = {j1 + i - i1: _BREAK_REMOVED for i in removed if i1 < i <= i2}
            merged.append(_reflow_fragment(b, j1, j2, "", new_breaks, new_markers | markers))
        else:
            minus += _count(a[i1:i2])
            plus += _count(b[j1:j2])
            merged.append(_reflow_fragment(inline_old, i1, i2, "del", set(), old_markers))
            merged.append(right[-1])

    inline: list[str] = []
    for piece in filter(None, merged):
        if inline:
            previous = inline[-1]
            if not previous[-1].isspace() and not previous.endswith(("—", "–", "—</ins>", "–</ins>", "—</del>", "–</del>")):
                inline.append(" ")
        inline.append(piece)
    return "".join(inline), "".join(left), "".join(right), plus, minus


def _style(cell: str) -> str:
    """Set emphasis and headings, keeping their marks but faint.

    Hiding a mark would hide the edit that added it.
    """
    faint = '<span class="pd-md">{}</span>'.format

    def emphasis(match: re.Match) -> str:
        mark = match[1]
        tag = "em" if len(mark) == 1 else "strong"
        inner = f"<em>{match[2]}</em>" if len(mark) == 3 else match[2]
        return f"<{tag}>{faint(mark)}{inner}{faint(mark)}</{tag}>"

    cell = _EMPHASIS.sub(emphasis, cell)
    return re.sub(r"\A((?:<(?:ins|del)>)?)(#{1,6})(?= )", lambda m: m[1] + faint(m[2]), cell)


def _where(change: str, old_line: int, new_line: int) -> str:
    """What the page needs to act on a change: its id, and its line in each file."""
    return f' data-change="{escape(change)}" data-old-line="{old_line + 1}" data-new-line="{new_line + 1}"'


def _row(kind: str, cells: tuple[str, ...], source: str, where: str = "") -> str:
    css = f"pd-row {kind}"
    if _FENCE.match(source):
        css += " pd-code"
    else:
        cells = tuple(_style(cell) for cell in cells)
        if re.match(r"#{1,6} ", source):
            css += " pd-heading"
    return f'<div class="{css}"{where}>' + "".join(f'<p class="pd-cell" dir="auto">{cell}</p>' for cell in cells) + "</div>"


def _flat(value: object) -> list[str]:
    """A frontmatter value as the pieces a writer thinks of: one per list item."""
    if isinstance(value, dict):
        return [f"{key}: {', '.join(_flat(item))}" for key, item in value.items()]
    if isinstance(value, list):
        return [piece for item in value for piece in _flat(item)]
    # Lines wrapped inside the YAML are one sentence, so they are joined again.
    return ["\n".join(_paragraphs(str(value).strip()))] if str(value).strip() else []


def _fields(old: str, new: str) -> tuple[dict[str, str], dict[str, str]]:
    """Each side's top-level keys and their values as text."""
    import yaml

    try:
        # BaseLoader keeps dates and numbers exactly as they were typed.
        sides = [yaml.load(block, Loader=yaml.BaseLoader) or {} for block in (old, new)]
        if not all(isinstance(side, dict) for side in sides):
            raise ValueError("not a mapping")
        pieces = [{str(key): _flat(value) for key, value in side.items()} for side in sides]
    except (yaml.YAMLError, ValueError, RecursionError):
        # Half-written YAML still has a diff: the block as it stands.
        return {"frontmatter": old}, {"frontmatter": new}
    texts: tuple[dict[str, str], dict[str, str]] = ({}, {})
    for key in {**pieces[0], **pieces[1]}:
        values = [side.get(key) for side in pieces]
        parts = [part for value in values for part in value or []]
        # Names sit on one line; notes get a line each. The separator is its
        # own token, so adding an item never marks the one before it.
        short = all(len(part) <= 30 for part in parts)
        for text, value in zip(texts, values):
            if value is None:
                continue
            many = len(value) > 1 or any(len(v or []) > 1 for v in values)
            text[key] = " \u00b7 ".join(value) if short or not many else "\n".join(f"\u2022 {part}" for part in value)
    return texts


def _key_lines(block: str | None) -> dict[str, tuple[int, int]] | None:
    """The lines each top-level key takes up, counted from the block's first.

    None when the lines don't agree with the YAML, so nothing is ever moved
    on a guess.
    """
    import yaml

    if block is None:
        return None
    lines = block.split("\n")
    starts: list[tuple[str, int]] = []
    for at, line in enumerate(lines):
        match = re.match(r"""(?:"([^"]+)"|'([^']+)'|([^\s#:'"\-][^:]*?)):(?:\s|$)""", line)
        if match:
            starts.append((match[1] or match[2] or match[3], at))
    try:
        parsed = yaml.load(block, Loader=yaml.BaseLoader) or {}
    except (yaml.YAMLError, RecursionError):
        return None
    if not isinstance(parsed, dict) or [str(key) for key in parsed] != [key for key, _at in starts]:
        return None
    ranges: dict[str, tuple[int, int]] = {}
    for index, (key, at) in enumerate(starts):
        end = starts[index + 1][1] if index + 1 < len(starts) else len(lines)
        # Blank lines and comments above the next key belong to it.
        while end > at + 1 and (not lines[end - 1].strip() or lines[end - 1].startswith("#")):
            end -= 1
        ranges[key] = (at, end)
    return ranges


def _frontmatter_rows(old: str | None, new: str | None, split: bool) -> list[str]:
    before, after = _fields(old or "", new or "")
    old_lines, new_lines = _key_lines(old), _key_lines(new)
    rows: list[str] = []
    for key in [*after, *(k for k in before if k not in after)]:
        if key in before and key in after and _key(before[key]) == _key(after[key]):
            continue
        merged, left, right, _added, _cut = _word_diff(before.get(key, ""), after.get(key, ""))
        # A key that came or went without a value has nothing else to show.
        if not merged:
            left = "<del>(empty)</del>" if key in before else ""
            right = "<ins>(empty)</ins>" if key in after else ""
            merged = left or right
        label = f'<span class="pd-key">{escape(key)}</span>'
        # Line 1 is the opening ---, so the block starts on the second line.
        where = (_where(f"f:{key}", old_lines.get(key, (0,))[0] + 1, new_lines.get(key, (0,))[0] + 1)
                 if old_lines is not None and new_lines is not None else "")
        if split:
            cells = [f'<div class="pd-field">{label}<span class="pd-value" dir="auto">{cell}</span></div>' if key in side
                     else '<div class="pd-field"></div>' for side, cell in ((before, left), (after, right))]
            rows.append(f'<div class="pd-field-row"{where}>' + "".join(cells) + "</div>")
            continue
        if re.fullmatch(r"<del>[^<]*</del> <ins>[^<]*</ins>", merged):
            merged = merged.replace("</del> <ins>", '</del> <span class="pd-to">\u2192</span> <ins>')
        rows.append(f'<div class="pd-field-row"{where}><div class="pd-field">{label}'
                    f'<span class="pd-value" dir="auto">{merged}</span></div></div>')
    return rows


def plain_text(text: str) -> str:
    """*text* as it is compared: no byte-order mark, one kind of line ending."""
    return text.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n")


class _Side(NamedTuple):
    """One version: its frontmatter, and its paragraphs by line of the file."""

    lines: list[str]
    frontmatter: str | None
    spans: list[_Span]
    fm_lines: int = 0


def _side(text: str) -> _Side:
    text = plain_text(text)
    match = _FRONTMATTER.match(text)
    offset = text[:match.end()].count("\n") if match else 0
    fm_lines = (offset + (0 if match[0].endswith("\n") else 1)) if match else 0
    spans = [_Span(span.text, span.start + offset, span.end + offset)
             for span in _spans(text[match.end():] if match else text)]
    return _Side(text.split("\n"), match[1] if match else None, spans, fm_lines)


def _overlaps(s1: int, e1: int, s2: int, e2: int) -> bool:
    return s1 < e1 and s2 < e2 and s1 < e2 and s2 < e1


def _overlap_block_ids(hunks: list, old_range: tuple[int, int], new_range: tuple[int, int]) -> list[int]:
    out: list[int] = []
    for block in hunks:
        b_start, b_end = block.before_start, block.before_start + len(block.before)
        a_start, a_end = block.after_start, block.after_start + len(block.after)
        if _overlaps(*old_range, b_start, b_end) or _overlaps(*new_range, a_start, a_end):
            out.append(block.index)
    return out


def _line_at(side: _Side, index: int) -> int:
    """The line of paragraph *index*, or of the last one when it is past the end."""
    if not side.spans:
        return max(0, len(side.lines) - 1)
    return side.spans[min(index, len(side.spans) - 1)].start


def _gap(side: _Side, index: int) -> list[str]:
    """The blank lines that set paragraph *index* apart in its own file."""
    here = side.spans[index]
    if index + 1 < len(side.spans):
        blank = side.lines[here.end:side.spans[index + 1].start]
    elif index:
        blank = side.lines[side.spans[index - 1].end:here.start]
    else:
        blank = []
    return blank or [""]


def take_change(source: str, target: str, change: str, *, source_is_old: bool) -> str:
    """Take one change identified by :func:`render_prose_diff`."""
    return take_changes(source, target, (change,), source_is_old=source_is_old)


def take_changes(source: str, target: str, changes: Collection[str], *, source_is_old: bool) -> str:
    """Take the selected changes from one pair of texts, using their original IDs."""
    src, dst = _side(source), _side(target)
    lines = list(dst.lines)
    fields = {change[2:] for change in changes if change.startswith("f:")}
    paragraphs = {change for change in changes if not change.startswith("f:")}
    if paragraphs:
        lines = _take_paragraphs(src, dst, paragraphs, source_is_old)
    if fields:
        replacement = _take_fields(src, dst, fields)
        size = len(dst.frontmatter.split("\n")) if dst.frontmatter else 0
        lines[1:1 + size] = replacement
    return "\n".join(lines)


def _take_paragraphs(src: _Side, dst: _Side, changes: set[str], source_is_old: bool) -> list[str]:
    old, new = (src, dst) if source_is_old else (dst, src)
    changed = [block for block in _blocks(old.spans, new.spans) if block.kind != "same"]
    if any(not change.isdigit() or int(change) >= len(changed) for change in changes):
        raise ValueError("That change is no longer there.")
    selected = {int(change) for change in changes}

    # Each entry records a source range and the target range it replaces,
    # or one unchanged target paragraph. Deletions contribute no entry.
    empty = range(0)
    paragraphs: list[tuple[range, range]] = []
    at = 0
    for index, block in enumerate(changed):
        source_range, target_range = (block.i1, block.i2), (block.j1, block.j2)
        if not source_is_old:
            source_range, target_range = target_range, source_range
        s1, s2 = source_range
        d1, d2 = target_range
        paragraphs.extend((empty, range(i, i + 1)) for i in range(at, d1))
        if index in selected:
            if s1 < s2:
                paragraphs.append((range(s1, s2), range(d1, d2)))
        else:
            paragraphs.extend((empty, range(i, i + 1)) for i in range(d1, d2))
        at = d2
    paragraphs.extend((empty, range(i, i + 1)) for i in range(at, len(dst.spans)))

    start = dst.spans[0].start if dst.spans else max(dst.fm_lines, len(dst.lines) - 1)
    end = dst.spans[-1].end if dst.spans else start
    lines = dst.lines[:start]
    last_target = max((i for i, (_, target) in enumerate(paragraphs) if target), default=-1)
    for i, (source, target) in enumerate(paragraphs):
        if i:
            prev_source, prev_target = paragraphs[i - 1]
            if not prev_target and prev_source:
                if not target and source and source.start == prev_source.stop:
                    lines.extend(src.lines[src.spans[prev_source.stop - 1].end:src.spans[source.start].start])
                else:
                    lines.extend(_gap(src, prev_source.stop - 1))
            elif source and i > last_target:
                lines.extend(_gap(src, source.start))
            elif prev_target and prev_target.stop < len(dst.spans):
                lines.extend(dst.lines[dst.spans[prev_target.stop - 1].end:dst.spans[prev_target.stop].start])
        side, span_range = (src, source) if source else (dst, target)
        lines.extend(side.lines[side.spans[span_range.start].start:side.spans[span_range.stop - 1].end])
    lines.extend(dst.lines[end:])
    return lines


def _take_fields(src: _Side, dst: _Side, keys: set[str]) -> list[str]:
    import yaml

    ranges_src = _key_lines(src.frontmatter)
    ranges_dst = _key_lines(dst.frontmatter)
    if ranges_src is None or ranges_dst is None or not keys <= (ranges_src.keys() | ranges_dst.keys()):
        raise ValueError("That change is no longer there.")
    block_src, block = (side.frontmatter.split("\n") if side.frontmatter else [] for side in (src, dst))
    edits = [(*ranges_dst[key], block_src[slice(*ranges_src[key])] if key in ranges_src else [])
             for key in keys if key in ranges_dst]
    insertions: dict[int, list[str]] = {}
    at = 0
    for key, (start, end) in ranges_src.items():
        if key in ranges_dst:
            at = ranges_dst[key][1]
        elif key in keys:
            insertions.setdefault(at, []).extend(block_src[start:end])
    edits.extend((at, at, lines) for at, lines in insertions.items())
    for start, end, replacement in sorted(edits, key=lambda edit: edit[:2], reverse=True):
        block[start:end] = replacement
    try:
        parsed = yaml.load("\n".join(block), Loader=yaml.BaseLoader) or {}
    except (yaml.YAMLError, RecursionError) as exc:
        raise ValueError("The selected frontmatter changes could not be combined safely.") from exc
    wanted = yaml.load("\n".join(block_src), Loader=yaml.BaseLoader) or {}
    if not isinstance(parsed, dict) or any(parsed.get(key) != wanted.get(key) for key in keys):
        raise ValueError("The frontmatter could not be put back safely. Edit it instead.")
    return block


def render_prose_diff(
    old_raw: str, new_raw: str, mode: str = "inline", show_full: bool = False, *, review_blocks: bool = False
) -> str:
    """Render *old_raw* -> *new_raw* as marked-up prose."""
    split = mode == "side-by-side"
    old, new = _side(old_raw), _side(new_raw)
    whole = not "".join(old.lines).strip() or not "".join(new.lines).strip()
    hunks: list = []
    if review_blocks:
        from .hunks import changed_blocks

        hunks = changed_blocks(plain_text(old_raw), plain_text(new_raw))

    out: list[str] = []
    changes = added = cut = 0
    rows = _frontmatter_rows(old.frontmatter, new.frontmatter, split)
    if rows:
        changes += 1
        meta_attr = ""
        if review_blocks:
            fm_ids = _overlap_block_ids(hunks, (0, old.fm_lines), (0, new.fm_lines))
            if fm_ids:
                meta_attr = f' data-review-blocks="{",".join(map(str, fm_ids))}"'
        out.append(f'<div class="pd-meta pd-change"{meta_attr}>' + "".join(rows) + "</div>")

    blocks = list(_blocks(old.spans, new.spans))
    seen = 0
    for index, block in enumerate(blocks):
        kind = block.kind
        if kind == "same":
            shown = [_row("pd-same", (escape(p.text),) * (2 if split else 1), p.text) for p in new.spans[block.j1:block.j2]]
            lead = 1 if index else 0
            tail = 1 if index < len(blocks) - 1 else 0
            hidden = shown[lead:len(shown) - tail]
            if show_full or len(hidden) < 2:
                out.extend(shown)
                continue
            out.extend(shown[:lead])
            out.append(f'<details class="pd-fold"><summary>{len(hidden)} unchanged paragraphs</summary>'
                       + "".join(hidden) + "</details>")
            out.extend(shown[len(shown) - tail:] if tail else [])
            continue
        changes += 1
        # A whole new or deleted file is one change, and Discard covers it.
        where = "" if whole else _where(str(seen), _line_at(old, block.i1), _line_at(new, block.j1))
        if review_blocks and not whole:
            old_range = (old.spans[block.i1].start, old.spans[block.i2 - 1].end) if block.i2 > block.i1 else (0, 0)
            new_range = (new.spans[block.j1].start, new.spans[block.j2 - 1].end) if block.j2 > block.j1 else (0, 0)
            ids = _overlap_block_ids(hunks, old_range, new_range)
            if ids:
                where += f' data-review-blocks="{",".join(map(str, ids))}"'
        seen += 1
        if kind in ("edit", "reflow", "reflow-edit"):
            before, after = old.spans[block.i1].text, new.spans[block.j1].text
            if kind == "edit":
                merged, left, right, plus, minus = _word_diff(before, after)
            else:
                merged, left, right, plus, minus = _reflow_diff(old.spans[block.i1:block.i2], new.spans[block.j1:block.j2])
            added += plus
            cut += minus
            out.append(_row("pd-change is-edit", (left, right) if split else (merged,), after, where))
            continue
        value = new.spans[block.j1].text if kind == "add" else old.spans[block.i1].text
        tag = "ins" if kind == "add" else "del"
        # Each line is marked by itself so a list keeps its shape.
        marked = "\n".join(_mark(tag, line) for line in value.split("\n"))
        if kind == "add":
            added += _count(_WORD.findall(value))
            cells = ("", marked) if split else (marked,)
        else:
            cut += _count(_WORD.findall(value))
            cells = (marked, "") if split else (marked,)
        out.append(_row(f"pd-change is-{kind}", cells, value, where))

    if not changes:
        if old_raw == new_raw:
            return '<div class="pd pd-inline" data-changes="0"><p class="pd-note">No differences.</p></div>'
        spacing = "".join(old_raw.split()) == "".join(new_raw.split())
        what = ("Only spacing or line breaks changed. Every word is the same." if spacing
                else "Only the formatting or comments in the frontmatter changed.")
        return (f'<div class="pd pd-inline" data-changes="0"><p class="pd-note">{what} '
                '<button type="button" class="pd-raw-link" data-diff-raw>Show raw</button></p></div>')

    css = f"pd {'pd-split' if split else 'pd-inline'}{' pd-full' if show_full else ''}{' pd-whole' if whole else ''}"
    whole_attr = ""
    if review_blocks and whole and hunks:
        whole_attr = f' data-review-blocks="{",".join(str(b.index) for b in hunks)}"'
    head = ('<div class="pd-sides"><span data-diff-side="0">Before</span><span data-diff-side="1">After</span></div>'
            if split else "")
    breaks_only = ' data-breaks-only="true"' if not rows and all(b.kind in ("same", "reflow") for b in blocks) else ""
    return (f'<div class="{css}" data-changes="{changes}" data-added="{added}" data-cut="{cut}"{breaks_only}{whole_attr}>'
            f'{head}' + "".join(out) + "</div>")
