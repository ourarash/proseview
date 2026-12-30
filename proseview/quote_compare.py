"""Read-only passage comparisons against the current document."""
from __future__ import annotations

import difflib
import re

from markdown_it import MarkdownIt

from .scenes import split_frontmatter


def _blocks(markdown: str, line_offset: int = 0) -> list[dict]:
    _, body = split_frontmatter(markdown)
    frontmatter_lines = markdown[:len(markdown) - len(body)].count("\n")
    rows = []
    for token in MarkdownIt("commonmark", {"html": True}).parse(body):
        if token.type != "inline" or not token.map:
            continue
        text = "".join("\n" if child.type in {"softbreak", "hardbreak"} else child.content
                       if child.type in {"text", "code_inline"} else "" for child in token.children or []).strip()
        if text:
            rows.append({"text": text, "line": token.map[0] + frontmatter_lines + line_offset + 1,
                         "end_line": token.map[1] + frontmatter_lines + line_offset})
    return rows


def _normal(text: str) -> tuple[str, list[int]]:
    chars, offsets = [], []
    for match in re.finditer(r"\s+|\S", text):
        chars.append(" " if match.group().isspace() else match.group())
        offsets.append(match.start())
    return "".join(chars), offsets


def _locate(text: str, needle: str, rows: list[dict], line: int | None) -> tuple[int, int] | None:
    norm, offsets = _normal(text)
    query = _normal(needle.strip())[0]
    if not query:
        return None
    matches = []
    start = norm.find(query)
    while start >= 0:
        end = start + len(query)
        matches.append((offsets[start], offsets[end] if end < len(offsets) else len(text)))
        start = norm.find(query, start + 1)
    if len(matches) == 1:
        return matches[0]
    if line and matches:
        cited = [span for span in matches if any(row["start"] <= span[0] < row["end"]
                   and row["line"] <= line <= row["end_line"] for row in rows)]
        if len(cited) == 1:
            return cited[0]
    if matches:
        raise ValueError("This passage appears more than once. Open its source to choose the intended passage.")
    return None


def _document(markdown: str, line_offset: int = 0) -> tuple[str, list[dict]]:
    rows, parts, pos = _blocks(markdown, line_offset), [], 0
    for row in rows:
        row["start"] = pos
        row["end"] = pos + len(row["text"])
        parts.append(row["text"])
        pos = row["end"] + 2
    return "\n\n".join(parts), rows


def _map_live_span(saved: str, live: str, span: tuple[int, int]) -> tuple[int, int]:
    """Map the saved passage through unsaved edits, retaining surrounding text."""
    old_lines, new_lines = saved.splitlines(keepends=True), live.splitlines(keepends=True)
    old_offsets, new_offsets = [0], [0]
    for text in old_lines:
        old_offsets.append(old_offsets[-1] + len(text))
    for text in new_lines:
        new_offsets.append(new_offsets[-1] + len(text))
    opcodes = []
    for tag, a, b, c, d in difflib.SequenceMatcher(None, old_lines, new_lines, autojunk=False).get_opcodes():
        x, y, u, v = old_offsets[a], old_offsets[b], new_offsets[c], new_offsets[d]
        if tag == "replace":
            opcodes.extend((t, x + i, x + j, u + k, u + l) for t, i, j, k, l in
                           difflib.SequenceMatcher(None, saved[x:y], live[u:v], autojunk=False).get_opcodes())
        else:
            opcodes.append((tag, x, y, u, v))

    def boundary(pos: int, end: bool) -> int:
        for tag, a, b, c, d in opcodes:
            if a <= pos <= b:
                if tag == "equal":
                    return c + pos - a
                if pos == a:
                    return c
                if pos == b:
                    return d
                return d if end else c
        return len(live)
    return boundary(span[0], False), boundary(span[1], True)


def _blank_line_anchor(saved: str, rows: list[dict], line: int | None, end_line: int | None,
                       kind: str, live: str | None = None, live_line_offset: int = 0) -> tuple[dict, str] | None:
    """Anchor a blank body-line citation onto an adjacent block without guessing."""
    if not line or not rows or kind == "cut":
        return None
    end = end_line or line
    if line < 1 or end < line:
        return None
    if live is None:
        _, body = split_frontmatter(saved)
        frontmatter_lines = saved[:len(saved) - len(body)].count("\n")
        raw_lines = saved.splitlines()
        offset, min_line = 0, frontmatter_lines + 1
    else:
        raw_lines = live.splitlines()
        offset, min_line = live_line_offset, live_line_offset + 1
    max_line = offset + len(raw_lines)
    if line < min_line or end > max_line:
        return None
    if any(raw_lines[n - offset - 1].strip() for n in range(line, end + 1)):
        return None
    prev_row = max((row for row in rows if row["end_line"] < line), key=lambda row: row["end_line"], default=None)
    next_row = min((row for row in rows if row["line"] > end), key=lambda row: row["line"], default=None)
    if prev_row is not None and any(raw_lines[n - offset - 1].strip() for n in range(max(min_line, prev_row["end_line"] + 1), line)):
        prev_row = None
    if next_row is not None and any(raw_lines[n - offset - 1].strip() for n in range(end + 1, min(max_line + 1, next_row["line"]))):
        next_row = None
    if kind == "insert-before" and next_row is not None:
        return next_row, "insert-before"
    if prev_row is not None:
        return prev_row, "insert-after"
    if next_row is not None:
        return next_row, "insert-before"
    return None


def _norm_token(text: str) -> str:
    return (text.replace("\u2018", "'").replace("\u2019", "'").replace("\u2032", "'")
                .replace("\u201c", '"').replace("\u201d", '"').replace("\u2033", '"'))


def _ratio(a: str, b: str) -> float:
    return difflib.SequenceMatcher(None, _normal(a)[0], _normal(b)[0], autojunk=False).ratio()


def _starts_mid_sentence(text: str) -> bool:
    for ch in text:
        if ch.isalpha():
            return ch.islower()
    return False


def _ends_mid_sentence(text: str) -> bool:
    stripped = text.rstrip()
    return bool(stripped) and stripped[-1] not in ".!?…\"'”’)]"


def _narrow_subspan(text: str, quote: str, *, sliced_start: bool = False,
                    sliced_end: bool = False) -> tuple[int, int] | None:
    """Trim unmatched outer text when *quote* clearly targets an interior slice."""
    src_tokens = list(re.finditer(r"\S+", text))
    q_tokens = list(re.finditer(r"\S+", quote.strip()))
    if not src_tokens or not q_tokens:
        return None
    sm = difflib.SequenceMatcher(
        None,
        [_norm_token(t.group()) for t in src_tokens],
        [_norm_token(t.group()) for t in q_tokens],
        autojunk=False,
    )
    blocks = [b for b in sm.get_matching_blocks() if b.size > 0]
    if not blocks:
        return None
    first_b, last_b = blocks[0], blocks[-1]
    min_start = 2 if sliced_start else 3
    min_end = 2 if sliced_end else 3
    can_trim_start = first_b.b == 0 and first_b.a > 0 and first_b.size >= min_start
    can_trim_end = (last_b.b + last_b.size == len(q_tokens)
                    and last_b.a + last_b.size < len(src_tokens)
                    and last_b.size >= min_end)
    trim_start = can_trim_start if sliced_start else (can_trim_start and (_starts_mid_sentence(quote) or can_trim_end))
    trim_end = can_trim_end if sliced_end else (can_trim_end and (_ends_mid_sentence(quote) or trim_start))
    if not trim_start and not trim_end:
        return None
    new_start = src_tokens[first_b.a].start() if trim_start else 0
    new_end = src_tokens[last_b.a + last_b.size - 1].end() if trim_end else len(text)
    if new_start >= new_end:
        return None
    if not sliced_start and not sliced_end:
        full_ratio = _ratio(text, quote)
        narrow_ratio = _ratio(text[new_start:new_end], quote)
        if narrow_ratio < 0.70 or narrow_ratio <= full_ratio + 0.10:
            return None
    return new_start, new_end


def _narrow_paragraph_span(row: dict, quote: str, line: int | None, end_line: int | None) -> tuple[int, int]:
    """Narrow a whole-paragraph line fallback to the cited lines or matching sub-span."""
    text = row["text"]
    base_ratio = _ratio(text, quote)
    raw_lines = text.split("\n")
    cand_a: tuple[int, int] | None = None
    if line and row["end_line"] > row["line"] and len(raw_lines) == row["end_line"] - row["line"] + 1:
        c_start = max(row["line"], line)
        c_end = min(row["end_line"], end_line or line)
        if (c_start, c_end) != (row["line"], row["end_line"]):
            offsets = [0]
            for part in raw_lines:
                offsets.append(offsets[-1] + len(part) + 1)
            slice_start = offsets[c_start - row["line"]]
            slice_end = offsets[c_end - row["line"] + 1] - 1
            sub = _narrow_subspan(
                text[slice_start:slice_end],
                quote,
                sliced_start=c_start > row["line"],
                sliced_end=c_end < row["end_line"],
            )
            a_start, a_end = (slice_start + sub[0], slice_start + sub[1]) if sub else (slice_start, slice_end)
            a_ratio = _ratio(text[a_start:a_end], quote)
            explicit_range = end_line is not None and end_line > line
            if (explicit_range and a_ratio >= base_ratio) or (a_ratio >= 0.55 and a_ratio > base_ratio):
                cand_a = (a_start, a_end)
    cand_b = _narrow_subspan(text, quote)
    best: tuple[int, int] = (0, len(text))
    best_ratio = base_ratio
    if cand_a is not None:
        a_ratio = _ratio(text[cand_a[0]:cand_a[1]], quote)
        best, best_ratio = cand_a, a_ratio
    if cand_b is not None:
        b_ratio = _ratio(text[cand_b[0]:cand_b[1]], quote)
        if b_ratio > best_ratio:
            best = cand_b
    return row["start"] + best[0], row["start"] + best[1]


def compare_passage(saved: str, quote: str, *, original: str = "", line: int | None = None,
                    end_line: int | None = None, live: str | None = None,
                    live_line_offset: int = 0, kind: str = "replace", prefer_line: bool = False) -> dict:
    """Resolve a quote or its Before passage, never a guessed nearby paragraph."""
    current, rows = _document(live if live is not None else saved, live_line_offset if live is not None else 0)
    span = None if prefer_line else _locate(current, original or quote, rows, line)
    if span is None and original:
        span = _locate(current, quote, rows, line)
    if span is None and live is not None and not prefer_line:
        baseline, saved_rows = _document(saved)
        previous = _locate(baseline, original or quote, saved_rows, line)
        if previous:
            span = _map_live_span(baseline, current, previous)
    if span is None:
        selected = [row for row in rows if line and row["line"] <= (end_line or line) and row["end_line"] >= line]
        if not selected:
            anchor = None if original or not quote.strip() else _blank_line_anchor(
                saved, rows, line, end_line, kind, live=live, live_line_offset=live_line_offset)
            if anchor is None:
                raise ValueError("Could not locate this passage in the current document. Open the source to check its citation.")
            selected, kind = [anchor[0]], anchor[1]
        candidate = "\n\n".join(row["text"] for row in selected)
        if original and difflib.SequenceMatcher(None, _normal(original)[0], _normal(candidate)[0], autojunk=False).ratio() < .55:
            raise ValueError("The cited passage has changed and its original text could not be located. Open the source to check it.")
        span = selected[0]["start"], selected[-1]["end"]
        if len(selected) == 1 and not original and kind == "replace" and quote.strip():
            span = _narrow_paragraph_span(selected[0], quote.strip(), line, end_line)
    start, end = span
    if kind == "insert-after" and current[end:].startswith("\n\n" + quote.strip()):
        end += 2 + len(quote.strip())
        kind = "replace"
        quote = current[start:end]
    elif kind == "insert-before" and current[:start].endswith(quote.strip() + "\n\n"):
        start -= len(quote.strip()) + 2
        kind = "replace"
        quote = current[start:end]
    source = current[start:end].strip()
    if not source:
        raise ValueError("The original passage is no longer present in the current document.")
    source_rows = [row for row in rows if row["start"] < end and row["end"] > start]
    first, last = source_rows[0]["line"], source_rows[-1]["end_line"]
    if len(source_rows) == 1:
        row = source_rows[0]
        if row["end_line"] > row["line"] and len(row["text"].split("\n")) == row["end_line"] - row["line"] + 1:
            rel_start = max(0, start - row["start"])
            rel_end = max(rel_start, min(len(row["text"]), end - row["start"]))
            first = row["line"] + row["text"][:rel_start].count("\n")
            last = row["line"] + row["text"][:rel_end].rstrip("\n").count("\n")
    replacement = quote.strip()
    if kind == "insert-after":
        replacement = source + "\n\n" + replacement
    elif kind == "insert-before":
        replacement += "\n\n" + source
    patch = "\n".join(difflib.unified_diff(source.splitlines(), replacement.splitlines(),
                                        fromfile="Current scene", tofile="Suggested text", lineterm=""))
    # The modal keeps the source file's line numbers, rather than restarting at 1.
    patch = re.sub(r"^@@ -(\d+)(,\d+)? \+(\d+)(,\d+)? @@", lambda m:
                   f"@@ -{int(m[1]) + first - 1}{m[2] or ''} +{int(m[3]) + first - 1}{m[4] or ''} @@", patch, flags=re.M)
    return {"before": source, "after": replacement, "line": first, "end_line": last, "operation": kind,
            "matches": [_normal(part.strip())[0] for part in re.split(r"\n\s*\n", source)]
                       == [_normal(part.strip())[0] for part in re.split(r"\n\s*\n", replacement)], "patch": patch}
