"""Replace one explicit paragraph span without serializing its surroundings."""
from __future__ import annotations

import re

from .wrapping import _body_start, _parser, _tokens_signature, wrapping_equivalent


def normalized(text: str) -> str:
    return text.replace("\r\n", "\n").replace("\r", "\n")


def paragraph_text(text: str) -> str:
    """Remove one terminating line ending, retaining spaces and hard breaks."""
    text = normalized(text)
    return text[:-1] if text.endswith("\n") else text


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
    matches = [(i, t) for i, t in enumerate(tokens)
               if t.type == "paragraph_open" and t.level == 0 and t.map
               and prefix_lines + t.map[0] + 1 == line]
    if len(matches) != 1:
        raise ValueError("This source line no longer identifies an ordinary paragraph. Reopen its preview.")
    index, token = matches[0]
    rows = body.splitlines(keepends=True)
    first, end = token.map
    before = "".join(rows[first:end])
    if paragraph_text(before) != paragraph_text(expected):
        raise ValueError("The paragraph changed. Reopen its preview before saving.")
    text = paragraph_text(replacement)
    if not text.strip() or re.search(r"(?:^|\n)[ \t]*(?:\n|$)", text):
        raise ValueError("Keep this source as one paragraph. Use Edit mode to add or remove paragraphs.")
    isolated = md.parse(text)
    if ([t.type for t in isolated] != ["paragraph_open", "inline", "paragraph_close"]
            or isolated[0].map != [0, len(text.splitlines())]):
        raise ValueError("Keep this source as one paragraph. Lists, headings and other blocks belong in Edit mode.")
    newline = (re.search(r"\r\n|\n|\r", before) or re.search(r"\r\n|\n|\r", raw) or ["\n"])[0]
    suffix = (re.search(r"(?:\r\n|\n|\r)$", before) or [""])[0]
    after = text.replace("\n", newline) + suffix
    if formatting_only and not wrapping_equivalent(before, after):
        raise ValueError("Rewrapping must preserve the prose and Markdown structure")
    lo = start + sum(len(row) for row in rows[:first])
    hi = lo + len(before)
    content = raw[:lo] + after + raw[hi:]
    now = md.parse(content[start:])
    if (len(now) != len(tokens) or now[index].type != "paragraph_open" or now[index].level != 0
            or _tokens_signature(tokens[:index] + tokens[index + 3:])
            != _tokens_signature(now[:index] + now[index + 3:])):
        raise ValueError("That source would affect Markdown outside this paragraph; nothing was saved")
    return {"content": content, "before": before, "after": after}
