"""Footnotes: ``[^label]`` in the text and ``[^label]: note`` below it.

The syntax GitHub, Obsidian, Pandoc and most Markdown editors read. A
definition starts a line with ``[^label]:``; its first paragraph may run on
over following lines, and further paragraphs are indented by four spaces::

    The harbour had kept its ghost for a century.[^1]

    [^1]: The *Mary Rose* went down off this coast in 1545.

        Her bell was never found.

A reference whose label has no definition is left as the text it is, and a
definition nobody refers to is not printed.

``footnote_plugin`` adds the rules to every markdown-it based renderer: the
definition becomes ``footnote_def_open`` / ``footnote_def_close`` around its
blocks, a reference a ``footnote_ref`` token with the label in ``meta``. With
``collect=True`` (the exports) the definitions are lifted out of the text into
``env["footnotes"]`` and each reference is numbered, so a renderer can put a
note at the foot of the page or the end of the chapter. The scene editor has
the same rules in JavaScript (``templates/assets/js/14-footnotes.js``), tested
against the same cases.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

#: ``[^label]:`` at the start of a line. A label is anything but spaces and ``]``.
DEF_RE = re.compile(r"\[\^([^\]\s]+)\]:")
#: ``[^label]`` in running text.
REF_RE = re.compile(r"\[\^([^\]\s]+)\]")


@dataclass
class Footnotes:
    """What one parse found: each definition's tokens and the references' order."""

    #: Labels defined in the text, as the block rule met them.
    labels: set[str] = field(default_factory=set)
    #: Each label's definition, as block tokens (the first definition wins).
    defs: dict[str, list] = field(default_factory=dict)
    #: Labels in the order they are first referred to; a note's number is its place here, plus the offset.
    order: list[str] = field(default_factory=list)
    #: Added to every number, so a book can count its notes across scenes.
    offset: int = 0

    def number(self, label: str) -> int:
        return self.order.index(label) + 1 + self.offset


def footnote_plugin(md, *, collect: bool = False) -> None:
    """Add footnote definitions and references to *md*.

    With *collect*, definitions are moved out of the token stream into
    ``env["footnotes"]`` (a :class:`Footnotes`) and references get their
    number in ``meta["n"]`` and ``meta["first"]`` on a label's first use.
    Pass ``env={"footnote_offset": n}`` to number from ``n + 1``.
    """
    md.block.ruler.before("reference", "footnote_def", _def_rule, {"alt": ["paragraph", "reference"]})
    md.inline.ruler.after("image", "footnote_ref", _ref_rule)
    if collect:
        md.core.ruler.after("inline", "footnote_collect", _collect_rule)
    md.add_render_rule("footnote_ref", _render_ref)
    md.add_render_rule("footnote_def_open", lambda *a: "")
    md.add_render_rule("footnote_def_close", lambda *a: "")


def _store(env: dict) -> Footnotes:
    notes = env.get("footnotes")
    if not isinstance(notes, Footnotes):
        notes = env["footnotes"] = Footnotes(offset=int(env.get("footnote_offset", 0) or 0))
    return notes


def _def_rule(state, start: int, end: int, silent: bool) -> bool:
    pos = state.bMarks[start] + state.tShift[start]
    maximum = state.eMarks[start]
    if state.sCount[start] - state.blkIndent >= 4:
        return False
    match = DEF_RE.match(state.src, pos, maximum)
    if not match:
        return False
    if silent:
        return True
    label = match.group(1)
    _store(state.env).labels.add(label)
    pos = match.end()

    token = state.push("footnote_def_open", "", 1)
    token.meta = {"label": label}
    token.map = [start, start]  # the end is set below

    old_bmark, old_tshift, old_scount = state.bMarks[start], state.tShift[start], state.sCount[start]
    old_parent = state.parentType
    after_colon = pos
    initial = offset = state.sCount[start] + pos - (state.bMarks[start] + state.tShift[start])
    while pos < maximum:
        ch = state.src[pos]
        if ch == "\t":
            offset += 4 - offset % 4
        elif ch == " ":
            offset += 1
        else:
            break
        pos += 1
    state.tShift[start] = pos - after_colon
    state.sCount[start] = offset - initial
    state.bMarks[start] = after_colon
    state.blkIndent += 4
    state.parentType = "footnote"
    if state.sCount[start] < state.blkIndent:
        state.sCount[start] += state.blkIndent

    state.md.block.tokenize(state, start, end)

    state.parentType = old_parent
    state.blkIndent -= 4
    state.tShift[start], state.sCount[start], state.bMarks[start] = old_tshift, old_scount, old_bmark
    token.map = [start, state.line]
    state.push("footnote_def_close", "", -1)
    return True


def _ref_rule(state, silent: bool) -> bool:
    if state.src[state.pos] != "[" or state.src[state.pos + 1:state.pos + 2] != "^":
        return False
    match = REF_RE.match(state.src, state.pos, state.posMax)
    if not match:
        return False
    notes = state.env.get("footnotes")
    if not isinstance(notes, Footnotes) or match.group(1) not in notes.labels:
        return False
    if not silent:
        token = state.push("footnote_ref", "", 0)
        token.meta = {"label": match.group(1)}
        token.content = match.group(0)
    state.pos = match.end()
    return True


def _collect_rule(state) -> None:
    notes = state.env.get("footnotes")
    if not isinstance(notes, Footnotes):
        return
    kept: list = []
    i = 0
    tokens = state.tokens
    while i < len(tokens):
        token = tokens[i]
        if token.type != "footnote_def_open":
            kept.append(token)
            i += 1
            continue
        depth, j = 0, i
        while j < len(tokens):
            if tokens[j].type == "footnote_def_open":
                depth += 1
            elif tokens[j].type == "footnote_def_close":
                depth -= 1
                if depth == 0:
                    break
            j += 1
        notes.defs.setdefault(token.meta["label"], _outdent(tokens[i + 1:j]))
        i = j + 1
    state.tokens = kept
    # Number the references in reading order: the text first, then any
    # reference made inside a note, after the notes that come before it.
    seen: set[str] = set()

    def number(children: list) -> None:
        for child in children:
            if child.type != "footnote_ref":
                continue
            label = child.meta["label"]
            if label not in notes.defs:
                # Defined only inside a list or quote that was dropped: keep the text.
                child.type, child.content = "text", child.content
                continue
            if label not in seen:
                seen.add(label)
                notes.order.append(label)
                child.meta["first"] = True
            child.meta["n"] = notes.number(label)

    for token in kept:
        if token.type == "inline":
            number(token.children or [])
    k = 0
    while k < len(notes.order):
        for token in notes.defs.get(notes.order[k], []):
            if token.type == "inline":
                number(token.children or [])
        k += 1


def _outdent(tokens: list) -> list:
    """A definition's blocks, levelled as if they stood on their own."""
    if not tokens:
        return tokens
    base = min(t.level for t in tokens)
    for token in tokens:
        token.level -= base
    return tokens


def _render_ref(self, tokens, idx, options, env) -> str:
    """HTML for a reference: a superscript number linking to its note."""
    token = tokens[idx]
    n = token.meta.get("n")
    if n is None:
        return token.content
    return ref_html(env.get("footnote_prefix", "fn"), n, bool(token.meta.get("first")), bool(env.get("footnote_epub3")))


def ref_html(prefix: str, n: int, first: bool, epub3: bool) -> str:
    ident = f' id="{prefix}ref-{n}"' if first else ""
    kind = ' epub:type="noteref" role="doc-noteref"' if epub3 else ""
    return f'<sup class="noteref"><a href="#{prefix}-{n}"{ident}{kind}>{n}</a></sup>'
