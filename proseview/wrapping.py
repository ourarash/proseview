"""Conservative, source-preserving reflow of ordinary Markdown paragraphs.

Only single inter-word spaces and soft newlines may exchange places. Everything
else, including inline syntax, is retained. Both a source check and a Markdown
token check must pass; uncertain paragraphs are left alone.
"""
from __future__ import annotations

import re
from bisect import bisect_left
from itertools import accumulate
from typing import Any

from markdown_it import MarkdownIt

from .callouts import callout_plugin


def validate_width(width: Any) -> int:
    if isinstance(width, bool) or not isinstance(width, int) or not 40 <= width <= 200:
        raise ValueError("Source wrap width must be an integer from 40 to 200")
    return width


def _parser() -> MarkdownIt:
    md = MarkdownIt("commonmark", {"html": True}).enable(["table", "strikethrough"])
    md.use(callout_plugin)
    return md


def _body_start(text: str) -> int:
    # Do not parse or serialize YAML. A malformed opening delimiter is treated
    # conservatively as an opaque document.
    if re.match(r"\ufeff?---(?:\r\n|\n|\r)", text):
        match = re.match(r"\ufeff?---[^\S\r\n]*\r?\n[\s\S]*?\r?\n(?:---|\.\.\.)[^\S\r\n]*(?:\r?\n|$)", text)
        return match.end() if match else len(text)
    return 1 if text.startswith("\ufeff") else 0


def _tokens_signature(tokens: list) -> tuple:
    out: list = []
    for token in tokens:
        if token.type in {"softbreak", "text"}:
            content = " " if token.type == "softbreak" else token.content
            if out and out[-1][0] == "text":
                out[-1] = ("text", out[-1][1] + content)
            else:
                out.append(("text", content))
        else:
            out.append((token.type, token.tag, token.nesting, token.markup,
                        tuple(sorted((token.attrs or {}).items())), token.info,
                        _tokens_signature(token.children) if token.children is not None else token.content))
    return tuple(out)


_QUOTE_PREFIX = re.compile(r"^(?:[ \t]{0,3}>[ \t]?)+")


def _paragraphs(tokens: list, rows: list[str]):
    """Ordinary paragraphs and direct callout body paragraphs with explicit quote prefixes."""
    callout_levels = []
    for i, token in enumerate(tokens):
        if token.type == "callout_open":
            callout_levels.append(token.level)
        elif token.type == "callout_close":
            callout_levels.pop()
        elif token.type == "paragraph_open" and token.map and not token.meta.get("keep_source_lines"):
            first, end = token.map
            if token.level == 0:
                yield first, end, tokens[i + 1], ""
            elif callout_levels and token.level == callout_levels[-1] + 1:
                prefix = _QUOTE_PREFIX.match(rows[first])
                if prefix and all(row.startswith(prefix[0]) for row in rows[first:end]):
                    yield first, end, tokens[i + 1], prefix[0]


def _flatten(source: str) -> str:
    return re.sub(r"\r\n|\r|\n", " ", source)


def _flat_source(source: str, tokens: list) -> str:
    rows = source.splitlines(keepends=True)
    for first, end, _, prefix in _paragraphs(tokens, rows):
        if prefix:
            for line in range(first + 1, end):
                rows[line] = rows[line][len(prefix):]
    return _flatten("".join(rows))


def wrapping_equivalent(before: str, after: str) -> bool:
    """True only for soft-break changes with identical inline source and AST."""
    if before == after:
        return True
    if _body_start(before) != _body_start(after):
        return False
    start = _body_start(before)
    if before[:start] != after[:start]:
        return False
    left, right = before[start:], after[start:]
    flat_equal = _flatten(left) == _flatten(right)
    if not flat_equal and ("[!" not in left or "[!" not in right):
        return False
    md = _parser()
    left_tokens, right_tokens = md.parse(left), md.parse(right)
    # Continuation quote markers belong to the callout. Other source syntax
    # stays literal while line endings can stand for single spaces.
    return ((flat_equal or _flat_source(left, left_tokens) == _flat_source(right, right_tokens))
            and _tokens_signature(left_tokens) == _tokens_signature(right_tokens))


def _protected(text: str) -> set[int]:
    """Whitespace inside code, bracketed links and escapes is indivisible."""
    protected: set[int] = set()
    i = 0
    while i < len(text):
        start = i
        if text[i] == "\\":
            i += 2
        elif text[i] == "`":
            run = re.match(r"`+", text[i:]).group()
            close = re.search(r"(?<!`)" + re.escape(run) + r"(?!`)", text[i + len(run):])
            i = i + len(run) + close.end() if close else len(text)
        elif text[i] in "[<":
            opening, closing = ("[", "]") if text[i] == "[" else ("<", ">")
            depth = 1
            i += 1
            while i < len(text) and depth:
                if text[i] == "\\":
                    i += 2
                    continue
                if text[i] == opening:
                    depth += 1
                elif text[i] == closing:
                    depth -= 1
                i += 1
            # Link destination/title or reference label following the label.
            if opening == "[" and i < len(text) and text[i] in "([":
                opening = text[i]
                closing = ")" if opening == "(" else "]"
                depth = 1
                quote = ""
                i += 1
                while i < len(text) and depth:
                    if text[i] == "\\":
                        i += 2
                        continue
                    if quote:
                        if text[i] == quote:
                            quote = ""
                    elif text[i] in "\"'":
                        quote = text[i]
                    elif text[i] == opening:
                        depth += 1
                    elif text[i] == closing:
                        depth -= 1
                    i += 1
        else:
            i += 1
            continue
        protected.update(range(start, min(i, len(text))))
    return protected


_BLOCK_START = re.compile(r"^(?:[-+*>#|]|\d{1,9}[.)](?:\s|$)|[=~`]|<)")


def _reflow(source: str, width: int, newline: str) -> str:
    rows = source.splitlines()
    if not rows or any(row.startswith((" ", "\t")) or "\t" in row for row in rows):
        return source
    if any(re.search(r"(?: {2,}|\\)$", row) for row in rows):
        return source
    if any(row.endswith(" ") for row in rows[:-1]):
        return source
    protected_source = _protected(source)
    if any(c in "\r\n" and i in protected_source for i, c in enumerate(source)):
        return source
    flat = " ".join(rows)
    protected = _protected(flat)
    spaces = [m.start() for m in re.finditer(r"(?<=\S) (?=\S)", flat)
              if m.start() not in protected]
    out, start = [], 0
    while len(flat) - start > width:
        available = [pos for pos in spaces if start < pos <= start + width
                     and not _BLOCK_START.match(flat[pos + 1:])]
        if not available:
            # A long indivisible token may exceed the target.
            available = [pos for pos in spaces if pos > start
                         and not _BLOCK_START.match(flat[pos + 1:])]
            if not available:
                break
            cut = available[0]
        else:
            cut = available[-1]
        out.append(flat[start:cut])
        start = cut + 1
    out.append(flat[start:])
    suffix = re.search(r"(?:\r\n|\n|\r)$", source)
    return newline.join(out) + (suffix.group() if suffix else "")


def rewrap_markdown(text: str, width: int = 80, *, changed_from: str | None = None,
                    reflow_short_lines: bool = False) -> dict:
    """Preview reflow; explicit rewrapping may also tidy short source lines.

    *changed_from* limits automatic saves to edited blocks. Automatic saves
    retain the conservative default of leaving existing short lines alone.
    """
    validate_width(width)
    start = _body_start(text)
    body = text[start:]
    offset = len(re.findall(r"\r\n|\r|\n", text[:start]))
    lines = body.splitlines(keepends=True)
    newline = (re.search(r"\r\n|\r|\n", text) or ["\n"])[0]
    md = _parser()
    tokens = md.parse(body)
    old_sources: set[str] = set()
    if changed_from is not None:
        old_body = changed_from[_body_start(changed_from):]
        old_lines = old_body.splitlines(keepends=True)
        old_sources = {"".join(old_lines[first:end]) for first, end, _, _ in _paragraphs(md.parse(old_body), old_lines)}
    changes, paragraphs, skipped = [], [], 0
    shift = 0
    for first, end, inline, prefix in _paragraphs(tokens, lines):
        source = "".join(lines[first:end])
        overlong = any(len(row.rstrip("\r\n")) > width for row in lines[first:end])
        opaque = any(t.type in {"hardbreak", "html_inline"} for t in inline.children or [])
        # Preserve wiki embeds/links and dialect-specific layouts not modeled
        # by the CommonMark parser used for verification.
        opaque = opaque or "[[" in source or "==" in source
        after = source
        if (overlong or reflow_short_lines) and not opaque and (changed_from is None or source not in old_sources):
            plain = "".join(row[len(prefix):] for row in lines[first:end])
            candidate = _reflow(plain, max(1, width - len(prefix)), newline)
            if candidate != plain and wrapping_equivalent(plain, candidate):
                after = "".join(prefix + row for row in candidate.splitlines(keepends=True))
        if overlong and after == source and (changed_from is None or source not in old_sources):
            skipped += 1
        count = len(after.splitlines())
        paragraphs.append({"line": first + 1 + offset,
                           "end_line": end + offset,
                           "preview_line": first + shift + 1 + offset,
                           "before": source, "after": after,
                           "changed": after != source})
        if after != source:
            changes.append((first, end, after))
            shift += count - (end - first)
    shifts = [0] * (len(lines) + 1)
    original = lines.copy()
    for first, end, after in reversed(changes):
        shifts[end] += len(after.splitlines()) - (end - first)
        lines[first:end] = [after]
    content = text[:start] + "".join(lines)
    if not wrapping_equivalent(text, content):
        raise ValueError("Rewrapping would change Markdown structure; the document was left untouched")
    shifts = list(accumulate(shifts))
    updated = content[start:].splitlines(keepends=True)
    changed_lines = [first for first, _, _ in changes]
    callouts = []
    for token in tokens:
        if token.type != "callout_open" or token.level != 0 or not token.map:
            continue
        first, end = token.map
        while end > first and not original[end - 1].strip():
            end -= 1
        before = "".join(original[first:end])
        preview_first = first + shifts[first]
        after = "".join(updated[preview_first:end + shifts[end]])
        callouts.append({"line": first + offset + 1, "end_line": end + offset,
                         "preview_line": preview_first + offset + 1, "before": before,
                         "after": after, "changed": before != after,
                         "changed_paragraphs": bisect_left(changed_lines, end) - bisect_left(changed_lines, first)})
    return {"content": content, "changed_paragraphs": len(changes), "skipped_paragraphs": skipped,
            "paragraphs": paragraphs, "callouts": callouts, "width": width}
