"""Replace a paragraph or callout without serializing its surroundings."""
from __future__ import annotations

import re

from .wrapping import _body_start, _parser, _tokens_signature, wrapping_equivalent


def normalized(text: str) -> str:
    return text.replace("\r\n", "\n").replace("\r", "\n")


def paragraph_text(text: str) -> str:
    """Remove one terminating line ending, retaining spaces and hard breaks."""
    text = normalized(text)
    return text[:-1] if text.endswith("\n") else text


def _source_blocks(tokens: list, rows: list[str]):
    for index, token in enumerate(tokens):
        if token.level != 0 or not token.map or token.type not in {"paragraph_open", "callout_open"}:
            continue
        first, end = token.map
        closing = token.type.replace("_open", "_close")
        stop = next(i + 1 for i in range(index + 1, len(tokens)) if tokens[i].type == closing and tokens[i].level == 0)
        while end > first and not rows[end - 1].strip():
            end -= 1
        yield index, stop, first, end, token.type


def replace_paragraph(raw: str, line: int, expected: str, replacement: str,
                      *, formatting_only: bool = False) -> dict:
    """*line* is one-based in the entire file, including frontmatter.

    Both parsers' surrounding blocks must stay identical. A full-scene revision
    check belongs to the writer, before this surgical operation is attempted.
    """
    if isinstance(line, bool) or not isinstance(line, int) or line < 1:
        raise ValueError("A valid paragraph source line is required")
    if not isinstance(expected, str) or not isinstance(replacement, str):
        raise ValueError("The original and replacement paragraph source are required")
    start = _body_start(raw)
    body = raw[start:]
    prefix_lines = len(re.findall(r"\r\n|\n|\r", raw[:start]))
    md = _parser()
    tokens = md.parse(body)
    rows = body.splitlines(keepends=True)
    matches = [block for block in _source_blocks(tokens, rows) if prefix_lines + block[2] + 1 == line]
    if len(matches) != 1:
        raise ValueError("This source line no longer identifies a paragraph or callout. Reopen its preview.")
    index, stop, first, end, kind = matches[0]
    label = "callout" if kind == "callout_open" else "paragraph"
    before = "".join(rows[first:end])
    if paragraph_text(before) != paragraph_text(expected):
        raise ValueError(f"The {label} changed. Reopen its preview before saving.")
    text = paragraph_text(replacement)
    if not text.strip() or re.search(r"(?:^|\n)[ \t]*(?:\n|$)", text):
        raise ValueError(f"Keep this source as one {label}. Use Edit mode to change the scene structure.")
    isolated = md.parse(text)
    new_rows = text.splitlines()
    if list(_source_blocks(isolated, new_rows)) != [(0, len(isolated), 0, len(new_rows), kind)]:
        raise ValueError(f"Keep this source as one {label}. Use Edit mode to change the scene structure.")
    newline = (re.search(r"\r\n|\n|\r", before) or re.search(r"\r\n|\n|\r", raw) or ["\n"])[0]
    suffix = (re.search(r"(?:\r\n|\n|\r)$", before) or [""])[0]
    after = text.replace("\n", newline) + suffix
    if formatting_only and not wrapping_equivalent(before, after):
        raise ValueError("Rewrapping must preserve the prose and Markdown structure")
    lo = start + sum(len(row) for row in rows[:first])
    hi = lo + len(before)
    content = raw[:lo] + after + raw[hi:]
    now = md.parse(content[start:])
    now_rows = content[start:].splitlines(keepends=True)
    next_block = next((block for block in _source_blocks(now, now_rows) if block[0] == index), None)
    if (not next_block or next_block[2:] != (first, first + len(new_rows), kind)
            or _tokens_signature(tokens[:index] + tokens[stop:]) != _tokens_signature(now[:index] + now[next_block[1]:])):
        raise ValueError(f"That source would affect Markdown outside this {label}; nothing was saved")
    return {"content": content, "before": before, "after": after, "kind": label}
