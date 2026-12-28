"""Footnotes in the scene editor and the Book view (``templates/assets/js/14-footnotes.js``).

Runs the editor's footnote rules, schema and serializer in Node against the
vendored ProseMirror, as tests/test_callout_editor.py does for callouts: the
same text holds notes for the editor as for :mod:`proseview.footnotes`, a
reference becomes a number and a note a block, and a save writes both back
exactly, also after an edit. Skipped without Node (CI installs it).
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest
from markdown_it import MarkdownIt

from proseview.footnotes import footnote_plugin

REPO_ROOT = Path(__file__).resolve().parents[1]
JS = REPO_ROOT / "proseview" / "templates" / "assets" / "js"
VENDOR = REPO_ROOT / "proseview" / "templates" / "vendor" / "pm"

SCRIPT = r"""
import { Schema } from '%(vendor)s/prosemirror-model.js';
import { schema as mdSchema, MarkdownParser, MarkdownSerializer,
         defaultMarkdownParser, defaultMarkdownSerializer } from '%(vendor)s/prosemirror-markdown.js';
import { readFileSync } from 'node:fs';

globalThis.window = {};
const load = (file, names) => new Function(readFileSync(file, 'utf8') + `\nreturn { ${names} };`)();
const F = load(%(footnotes)s, 'footnotePlugin, footnoteRefNodeSpec, footnoteDefNodeSpec, footnoteParserTokens, '
    + 'footnoteSerializerNodes, footnoteNumbers, nextFootnoteLabel, extractFootnoteDefinitions');
const L = load(%(lossless)s, 'markdownSourceBlocks, serializeKeepingSource, tokenizerKeepingInlineHtml');

defaultMarkdownParser.tokenizer.set({ html: true });
F.footnotePlugin(defaultMarkdownParser.tokenizer, { anyLabel: true });
const schema = new Schema({
    nodes: mdSchema.spec.nodes.addToEnd('annotation', { attrs: { raw: { default: '' } }, group: 'block', atom: true })
        .addToEnd('footnote_def', F.footnoteDefNodeSpec).addToEnd('footnote_ref', F.footnoteRefNodeSpec),
    marks: mdSchema.spec.marks,
});
const tokenizer = L.tokenizerKeepingInlineHtml(defaultMarkdownParser.tokenizer);
const parser = new MarkdownParser(schema, tokenizer, Object.assign({}, defaultMarkdownParser.tokens, F.footnoteParserTokens, {
    html_block: { node: 'annotation', getAttrs: tok => ({ raw: tok.content.trim() }) },
}));
const serializer = new MarkdownSerializer(Object.assign({}, defaultMarkdownSerializer.nodes, F.footnoteSerializerNodes, {
    annotation(state, node) { state.write(node.attrs.raw); state.closeBlock(node); },
}), defaultMarkdownSerializer.marks);

const { markdown, edit, extract } = JSON.parse(readFileSync(0, 'utf8'));
const out = {};
if (extract !== undefined) out.extracted = F.extractFootnoteDefinitions(extract);
if (markdown !== undefined) {
    let doc = parser.parse(markdown);
    out.tree = doc.toJSON();
    out.numbers = F.footnoteNumbers(doc);
    out.next = F.nextFootnoteLabel(doc);
    const saved = L.markdownSourceBlocks(tokenizer, markdown, doc, serializer);
    if (edit) {
        // Add words to the end of the first note.
        const top = [];
        let done = false;
        doc.forEach(node => {
            if (done || node.type.name !== 'footnote_def') { top.push(node); return; }
            done = true;
            const kids = [];
            node.forEach(child => kids.push(child));
            const last = kids[kids.length - 1];
            kids[kids.length - 1] = last.copy(last.content.addToEnd(schema.text(edit.append)));
            top.push(node.type.create(node.attrs, kids));
        });
        doc = doc.type.create(doc.attrs, top);
    }
    out.saved = L.serializeKeepingSource(saved, doc, serializer);
    out.fresh = serializer.serialize(doc);
}
process.stdout.write(JSON.stringify(out));
"""


def _run(tmp_path: Path, **payload: object) -> dict:
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node is not installed")
    script = tmp_path / "footnotes.mjs"
    script.write_text(SCRIPT % {
        "vendor": VENDOR.as_uri(),
        "footnotes": json.dumps(str(JS / "14-footnotes.js")),
        "lossless": json.dumps(str(JS / "12-lossless-markdown.js")),
    }, encoding="utf-8")
    proc = subprocess.run(
        [node, str(script)], input=json.dumps(payload), text=True, encoding="utf-8", capture_output=True, check=False,
    )
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout)


SCENE = """The harbour kept its ghost.[^ghost] The bell[^2] was never found.

She read it twice.[^ghost]

[^ghost]: Every harbour keeps *one* ghost,
the old men said.

    The other ghosts are visitors.

[^2]: Cast in 1801.
"""


def _types(nodes: list) -> list[str]:
    return [node["type"] for node in nodes]


def test_a_reference_is_a_number_and_a_note_is_a_block(tmp_path: Path):
    got = _run(tmp_path, markdown=SCENE)
    tree = got["tree"]["content"]
    assert _types(tree) == ["paragraph", "paragraph", "footnote_def", "footnote_def"]
    refs = [part for part in tree[0]["content"] if part["type"] == "footnote_ref"]
    assert [ref["attrs"]["label"] for ref in refs] == ["ghost", "2"]
    ghost = tree[2]
    assert ghost["attrs"] == {"label": "ghost"}
    assert _types(ghost["content"]) == ["paragraph", "paragraph"]
    # Numbered in the order the text first refers to them, as in the book.
    assert got["numbers"]["numbers"] == {"ghost": 1, "2": 2}
    assert got["numbers"]["notes"]["2"] == "Cast in 1801."
    assert got["next"] == "3"


def test_a_save_writes_the_notes_back_exactly(tmp_path: Path):
    got = _run(tmp_path, markdown=SCENE)
    assert got["saved"] == SCENE
    # Written afresh, a note keeps the four-space indent of its later paragraphs.
    fresh = got["fresh"]
    assert "[^ghost]: Every harbour keeps *one* ghost," in fresh
    assert "\n    The other ghosts are visitors." in fresh
    assert "ghost.[^ghost] The bell[^2]" in fresh


def test_an_edited_note_reads_back_as_the_same_note(tmp_path: Path):
    got = _run(tmp_path, markdown=SCENE, edit={"append": " Or so."})
    saved = got["saved"]
    assert "    The other ghosts are visitors. Or so." in saved
    again = _run(tmp_path, markdown=saved)
    assert _types(again["tree"]["content"]) == ["paragraph", "paragraph", "footnote_def", "footnote_def"]
    # The untouched blocks are as they were.
    assert saved.startswith("The harbour kept its ghost.[^ghost] The bell[^2] was never found.\n\nShe read it twice.[^ghost]\n\n")
    assert saved.endswith("[^2]: Cast in 1801.\n")


def test_a_reference_without_a_note_survives_a_save(tmp_path: Path):
    text = "A loose end.[^gone]\n"
    got = _run(tmp_path, markdown=text)
    assert _types(got["tree"]["content"][0]["content"]) == ["text", "footnote_ref"]
    assert got["fresh"] == text.rstrip("\n")
    assert got["saved"] == text


CASES = [
    SCENE,
    "[^a]: Before the text.\n\nText.[^a]\n",
    "Lazy[^n] note.\n\n[^n]: one\ntwo\n\nNot part of the note.\n",
    "Code `[^x]` and text[^x].\n\n[^x]: x\n",
    "    [^x]: indented code, not a note\n\nText[^x].\n",
    "> Quoted[^q].\n\n[^q]: note\n",
    "No notes [^here] at all.\n",
    "Two[^1][^2].\n\n[^1]: one\n[^2]: two\n",
]


def _python_notes(text: str) -> tuple[list[str], dict[str, str]]:
    md = MarkdownIt("commonmark", {"html": True})
    footnote_plugin(md, collect=True)
    env: dict = {}
    md.parse(text, env)
    notes = env.get("footnotes")
    if notes is None:
        return [], {}
    return notes.order, {label: " ".join(t.content for t in tokens if t.type == "inline") for label, tokens in notes.defs.items()}


@pytest.mark.parametrize("text", CASES)
def test_the_editor_and_the_exports_find_the_same_notes(tmp_path: Path, text: str):
    got = _run(tmp_path, markdown=text)
    defs: list[str] = []

    def walk(nodes: list) -> None:
        for node in nodes:
            if node["type"] == "footnote_def":
                defs.append(node["attrs"]["label"])
            walk(node.get("content", []))

    walk(got["tree"]["content"])
    order, notes = _python_notes(text)
    assert sorted(set(defs)) == sorted(notes)
    referenced = [label for label, _ in sorted(got["numbers"]["numbers"].items(), key=lambda kv: kv[1]) if label in notes]
    assert referenced == order


@pytest.mark.parametrize("text", CASES)
def test_the_book_view_takes_out_the_same_notes(tmp_path: Path, text: str):
    got = _run(tmp_path, extract=text)["extracted"]
    _, notes = _python_notes(text)
    assert sorted(got["notes"]) == sorted(notes)
    for label, body in got["notes"].items():
        assert " ".join(body.split()) == " ".join(notes[label].split())
    for label in notes:
        assert f"[^{label}]:" not in got["markdown"]
