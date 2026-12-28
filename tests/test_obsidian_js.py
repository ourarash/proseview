"""Obsidian Markdown extensions: shared Python/JS parity, editor round-trip, renames, backlinks, and checks."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from proseview.book import Book, BookChapter, SceneDocument
from proseview.lexical import count_words, prose_only
from proseview.obsidian import (
    apply_link_renames,
    build_vault_index,
    compact_vault_index,
    find_backlinks_and_mentions,
    find_multiline_percent_comments,
    multiline_comment_findings,
    plain_obsidian,
    plan_link_renames,
    resolve_obsidian_target,
)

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
const O = load(%(obsidian)s, [
    'obsidianBuildIndex', 'obsidianResolveTarget', 'obsidianPlainText', 'obsidianPrepareMarkdown',
    'obsidianApplyHighlightsInElement', '_obsidianSuggestMatches',
    'obsidianMarkdownPlugin', 'obsidianWrapTokenizerForTables',
    'obsidianWikilinkNodeSpec', 'obsidianEmbedNodeSpec', 'obsidianCommentNodeSpec',
    'obsidianCommentBlockNodeSpec', 'taskCheckboxNodeSpec', 'highlightMarkSpec', 'strikethroughMarkSpec',
    'obsidianParserTokens', 'obsidianSerializerNodes', 'obsidianSerializerMarks',
].join(', '));
const L = load(%(lossless)s, 'markdownSourceBlocks, serializeKeepingSource, tokenizerKeepingInlineHtml');

defaultMarkdownParser.tokenizer.set({ html: true });
O.obsidianMarkdownPlugin(defaultMarkdownParser.tokenizer);
const schema = new Schema({
    nodes: mdSchema.spec.nodes
        .addToEnd('annotation', { attrs: { raw: { default: '' } }, group: 'block', atom: true })
        .addToEnd('raw_block', { attrs: { raw: { default: '' } }, group: 'block', atom: true })
        .addToEnd('obsidian_wikilink', O.obsidianWikilinkNodeSpec)
        .addToEnd('obsidian_embed', O.obsidianEmbedNodeSpec)
        .addToEnd('obsidian_comment', O.obsidianCommentNodeSpec)
        .addToEnd('obsidian_comment_block', O.obsidianCommentBlockNodeSpec)
        .addToEnd('task_checkbox', O.taskCheckboxNodeSpec),
    marks: mdSchema.spec.marks
        .addToEnd('highlight', O.highlightMarkSpec)
        .addToEnd('strikethrough', O.strikethroughMarkSpec),
});
const tokenizer = O.obsidianWrapTokenizerForTables(L.tokenizerKeepingInlineHtml(defaultMarkdownParser.tokenizer));
const parser = new MarkdownParser(schema, tokenizer, Object.assign({}, defaultMarkdownParser.tokens, O.obsidianParserTokens, {
    html_block: { node: 'annotation', getAttrs: tok => ({ raw: tok.content.trim() }) },
    table_raw: { node: 'raw_block', getAttrs: tok => ({ raw: tok.content }) },
}));
const serializer = new MarkdownSerializer(
    Object.assign({}, defaultMarkdownSerializer.nodes, O.obsidianSerializerNodes, {
        annotation(state, node) { state.write(node.attrs.raw); state.closeBlock(node); },
        raw_block(state, node) { state.write(node.attrs.raw); state.closeBlock(node); },
    }),
    Object.assign({}, defaultMarkdownSerializer.marks, O.obsidianSerializerMarks),
);

const payload = JSON.parse(readFileSync(0, 'utf8'));
const index = payload.index ? O.obsidianBuildIndex(payload.index.files, payload.index.aliases) : null;
const out = {};
if (payload.plain !== undefined) {
    out.plain = O.obsidianPlainText(payload.plain, index, payload.source || '');
}
if (payload.prepare !== undefined) {
    out.prepare = O.obsidianPrepareMarkdown(payload.prepare);
}
if (payload.suggest !== undefined) {
    window.obsidianVaultIndex = payload.index;
    window._obsidianIndexCache = null;
    out.suggest = O._obsidianSuggestMatches(payload.suggest).map(item => [item.label, item.insert]);
}
if (payload.resolve !== undefined) {
    out.resolved = payload.resolve.map(([t, src, isEmbed]) => O.obsidianResolveTarget(t, index, src, { isEmbed }));
}
if (payload.markdown !== undefined) {
    let doc = parser.parse(payload.markdown);
    out.tree = doc.toJSON();
    const saved = L.markdownSourceBlocks(tokenizer, payload.markdown, doc, serializer);
    if (payload.appendText) {
        const kids = [];
        doc.forEach(node => kids.push(node));
        const first = kids[0];
        kids[0] = first.copy(first.content.addToEnd(schema.text(payload.appendText)));
        doc = doc.type.create(doc.attrs, kids);
    }
    out.saved = L.serializeKeepingSource(saved, doc, serializer);
    out.fresh = serializer.serialize(doc);
}
process.stdout.write(JSON.stringify(out));
"""


def _run_js(tmp_path: Path, **payload: object) -> dict:
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node is not installed")
    script = tmp_path / "obsidian.mjs"
    script.write_text(SCRIPT % {
        "vendor": VENDOR.as_uri(),
        "obsidian": json.dumps(str(JS / "14-obsidian.js")),
        "lossless": json.dumps(str(JS / "12-lossless-markdown.js")),
    }, encoding="utf-8")
    proc = subprocess.run(
        [node, str(script)], input=json.dumps(payload), text=True, encoding="utf-8", capture_output=True, check=False,
    )
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout)


def test_python_and_js_plain_obsidian_agree(tmp_path: Path):
    (tmp_path / "Attachments").mkdir()
    (tmp_path / "Attachments" / "map.png").write_bytes(b"png")
    (tmp_path / "ch01").mkdir()
    (tmp_path / "ch01" / "map.png").write_bytes(b"png")
    index = build_vault_index(tmp_path)
    compact = compact_vault_index(index)
    sample = (
        "She called [[Nima]], [[Nima|her brother]], and [[Nima#Childhood]].\n"
        "Look at ==check this== and not == spaced ==.\n"
        "By dawn %%fix timetable%% the train left.\n"
        "Up 50%% today.\n\n"
        "%%\nHidden block\n```\nx\n```\n%%\n\n"
        "![[map.png|300]]\n"
        "- [ ] Open task\n"
        "- [x] Done task\n"
        "Use `[[code]] ==x==` here.\n"
        "```\n[[fence]]\n- [ ] raw\n```\n"
    )
    py_out = plain_obsidian(sample, tmp_path, source=tmp_path / "ch01" / "01.md", index=index)
    js_out = _run_js(tmp_path, plain=sample, index=compact, source="ch01/01.md")["plain"]
    assert js_out == py_out
    assert "![](</ch01/map.png>)" in py_out
    assert "- ☐ Open task" in py_out
    assert "- ☑ Done task" in py_out
    assert "fix timetable" not in py_out
    assert "Hidden block" not in py_out
    assert "Up 50%% today." in py_out


def test_duplicate_name_and_alias_resolution_matches_python_and_js(tmp_path: Path):
    (tmp_path / "ch01").mkdir()
    (tmp_path / "ch02").mkdir()
    (tmp_path / "deep" / "folder").mkdir(parents=True)
    (tmp_path / "ch01" / "notes.md").write_text("---\naliases: [Nim, Detective Rahimi]\n---\nHi\n", encoding="utf-8")
    (tmp_path / "ch02" / "notes.md").write_text("Other\n", encoding="utf-8")
    (tmp_path / "deep" / "folder" / "notes.md").write_text("Deep\n", encoding="utf-8")
    (tmp_path / "notes.md").write_text("Root\n", encoding="utf-8")
    (tmp_path / ".obsidian").mkdir()
    (tmp_path / ".obsidian" / "notes.md").write_text("Hidden\n", encoding="utf-8")

    index = build_vault_index(tmp_path)
    compact = compact_vault_index(index)
    cases = [
        ("ch02/notes", "ch01/01.md", False),
        ("notes", "ch01/01.md", False),
        ("notes", "elsewhere/01.md", False),
        ("Detective Rahimi", "ch02/01.md", False),
        ("notes.md", "ch02/01.md", False),
    ]
    py_res = [resolve_obsidian_target(t, index, src, is_embed=emb) for t, src, emb in cases]
    js_res = _run_js(tmp_path, resolve=cases, index=compact)["resolved"]
    assert js_res == py_res
    assert py_res == [
        "ch02/notes.md",
        "ch01/notes.md",
        "notes.md",
        "ch01/notes.md",
        "ch02/notes.md",
    ]


def test_scene_editor_round_trips_obsidian_syntax_losslessly(tmp_path: Path):
    md = (
        "She met [[Nima|her brother]] and ==checked== %%secret%% ~~old~~.\n\n"
        "![[map.png|300]]\n\n"
        "%%\n"
        "Cut this beat?\n"
        "%%\n\n"
        "- [ ] First item\n"
        "- [x] Second item\n\n"
        "| Name | Role |\n"
        "| --- | --- |\n"
        "| Nima | Brother |\n"
    )
    got = _run_js(tmp_path, markdown=md, appendText=" Later.")
    assert "[[Nima|her brother]]" in got["saved"]
    assert "==checked==" in got["saved"]
    assert "%%secret%%" in got["saved"]
    assert "~~old~~" in got["saved"]
    assert "![[map.png|300]]" in got["saved"]
    assert "- [ ] First item" in got["saved"]
    assert "- [x] Second item" in got["saved"]
    assert "| Nima | Brother |" in got["saved"]
    assert "\\[\\[" not in got["saved"]


def test_prose_only_excludes_percent_comments_and_unwraps_links():
    text = "She called [[Nima|her brother]] ==twice== %%check the timetable%%.\n\n%%\nCut this whole scene?\n%%\n\nGone."
    cleaned = prose_only(text)
    assert "check the timetable" not in cleaned
    assert "Cut this whole scene" not in cleaned
    assert "her brother" in cleaned
    assert "twice" in cleaned
    assert count_words(cleaned) == 6


def test_multiline_percent_comment_export_warning(tmp_path: Path):
    text = "First line.\n%%start of note\nstill in note\nend%%\n\n%%\nSafe block\n%%\n"
    assert find_multiline_percent_comments(text) == [2]
    book = Book(
        title="Test",
        author="Author",
        language="en",
        identifier="test-book",
        kind="book",
        chapters=(BookChapter(
            number=1,
            title="Ch 1",
            scenes=(SceneDocument(path=tmp_path / "01.md", chapter="Ch 1", title="Opening", markdown=text, key="ch01/01"),),
        ),),
    )
    findings = multiline_comment_findings(book)
    assert len(findings) == 1
    assert findings[0].level == "warning"
    assert "Opening" in findings[0].message


def test_plan_and_apply_link_renames_for_file_and_folder(tmp_path: Path):
    (tmp_path / "chars").mkdir()
    (tmp_path / "manuscript" / "ch01").mkdir(parents=True)
    (tmp_path / "chars" / "Nima.md").write_text("# Nima\n", encoding="utf-8")
    (tmp_path / "chars" / "map.png").write_bytes(b"png")
    scene = tmp_path / "manuscript" / "ch01" / "01.md"
    scene.write_text(
        "[[Nima]] [[Nima.md]] [[chars/Nima]] [[Nima#Childhood]] [[Nima|her brother]]\n"
        "Use `[[Nima]]` in code.\n"
        "![[map.png|300]]\n",
        encoding="utf-8",
    )

    file_changes = plan_link_renames(tmp_path, "chars/Nima.md", "chars/Rahimi.md", is_dir=False)
    assert len(file_changes) == 1
    assert file_changes[0]["count"] == 5
    updated = file_changes[0]["updated"]
    assert "[[Rahimi]]" in updated
    assert "[[Rahimi.md]]" in updated
    assert "[[chars/Rahimi]]" in updated
    assert "[[Rahimi#Childhood]]" in updated
    assert "[[Rahimi|her brother]]" in updated
    assert "`[[Nima]]`" in updated

    folder_changes = plan_link_renames(tmp_path, "chars", "people", is_dir=True)
    assert len(folder_changes) == 1
    assert "[[people/Nima]]" in folder_changes[0]["updated"]
    apply_link_renames(tmp_path, file_changes)
    assert "[[Rahimi]]" in scene.read_text(encoding="utf-8")


def test_find_backlinks_and_mentions(tmp_path: Path):
    (tmp_path / "chars").mkdir()
    (tmp_path / "manuscript" / "ch01").mkdir(parents=True)
    (tmp_path / "chars" / "Nima.md").write_text("---\naliases: [Detective Rahimi]\n---\nBio\n", encoding="utf-8")
    (tmp_path / "manuscript" / "ch01" / "01.md").write_text(
        "---\ntitle: The Pier\n---\nShe waited for Detective Rahimi.\nShe called [[Nima]].\n%%Nima comment%%\n",
        encoding="utf-8",
    )
    items = find_backlinks_and_mentions(tmp_path, "chars/Nima.md")
    assert len(items) == 2
    assert items[0]["kind"] == "link"
    assert items[0]["title"] == "The Pier"
    assert items[1]["kind"] == "mention"
    assert "Detective Rahimi" in items[1]["text"]


def test_nested_tables_inside_callout_quote_and_list_round_trip(tmp_path: Path):
    md = (
        "> [!note] Cast\n"
        "> | Name | Role |\n"
        "> | --- | --- |\n"
        "> | Nima | Brother |\n\n"
        "> | A | B |\n"
        "> | --- | --- |\n"
        "> | 1 | 2 |\n\n"
        "- Item\n\n"
        "  | X | Y |\n"
        "  | --- | --- |\n"
        "  | 3 | 4 |\n"
    )
    got = _run_js(tmp_path, markdown=md)
    assert "raw_block" in json.dumps(got["tree"])
    assert "> >" not in got["saved"]
    assert "| Nima | Brother |" in got["saved"]
    assert "| 1 | 2 |" in got["saved"]
    assert "| 3 | 4 |" in got["saved"]


def test_highlight_with_italics_does_not_escape_asterisks(tmp_path: Path):
    md = "It was ==a *very* odd== thing.\n"
    got = _run_js(tmp_path, markdown=md, appendText=" Indeed.")
    assert "\\*" not in got["saved"]
    assert "==a *very* odd==" in got["saved"]


def test_rename_skips_alias_links_and_checks_hash_with_backup(tmp_path: Path):
    (tmp_path / "chars").mkdir()
    (tmp_path / "manuscript" / "ch01").mkdir(parents=True)
    (tmp_path / "chars" / "Nima.md").write_text("---\naliases: [Nim]\n---\nBio\n", encoding="utf-8")
    scene = tmp_path / "manuscript" / "ch01" / "01.md"
    scene.write_text("She saw [[Nima]] and [[Nim]].\n", encoding="utf-8")

    changes = plan_link_renames(tmp_path, "chars/Nima.md", "chars/Rahimi.md")
    assert len(changes) == 1
    assert changes[0]["count"] == 1
    assert "[[Rahimi]]" in changes[0]["updated"]
    assert "[[Nim]]" in changes[0]["updated"]

    with pytest.raises(RuntimeError, match="changed since"):
        apply_link_renames(tmp_path, changes, expected_hashes={"manuscript/ch01/01.md": "stale"})

    apply_link_renames(tmp_path, changes, expected_hashes={"manuscript/ch01/01.md": changes[0]["before_hash"]})
    assert "[[Rahimi]]" in scene.read_text(encoding="utf-8")
    backups = list((tmp_path / ".proseview" / "backups").rglob("*.json"))
    assert backups


def test_strip_markdown_for_offsets_unwraps_wikilinks():
    from proseview.highlights import strip_markdown_for_offsets

    assert strip_markdown_for_offsets("She met [[Nima|her brother]] and [[Harbor#Pier]].") == (
        "She met her brother and Harbor > Pier."
    )


def test_allowed_paths_filters_private_files_and_supports_root_scenes(tmp_path: Path):
    (tmp_path / "manuscript").mkdir()
    (tmp_path / "private").mkdir()
    (tmp_path / "manuscript" / "01.md").write_text("Mentions [[Nima]].\n", encoding="utf-8")
    (tmp_path / "chars").mkdir()
    (tmp_path / "chars" / "Nima.md").write_text("Bio\n", encoding="utf-8")
    (tmp_path / "private" / "secret.md").write_text("Secret\n", encoding="utf-8")

    snap = build_vault_index(tmp_path, allowed_paths={"manuscript/01.md", "chars/Nima.md"})
    assert "private/secret.md" not in snap["files"]

    items = find_backlinks_and_mentions(tmp_path, "chars/Nima.md")
    assert len(items) == 1
    assert items[0]["path"] == "manuscript/01.md"


def test_highlights_skip_multiline_percent_comment_blocks():
    from proseview.highlights import compute_scene_highlights, sentence_lengths

    text = "Opening line.\n\n%%\n\nHidden note sentence.\n\n%%\n\nClosing line."
    assert sentence_lengths(text) == [2, 2]
    payload = compute_scene_highlights(text)
    assert payload["total_words"] == 4 if "total_words" in payload else len(payload["paragraphs"]) == 5


def test_picking_an_alias_from_the_list_saves_the_file_name_too(tmp_path: Path):
    """Picking "Nim" saves [[Nima|Nim]], as Obsidian does; a typed [[Nim]] still opens Nima."""
    index = {"files": ["chars/Nima.md", "notes.md"], "aliases": {"chars/Nima.md": ["Nim"]}}
    out = _run_js(tmp_path, index=index, suggest="nim",
                  resolve=[["Nim", "notes.md", False], ["Nima|Nim", "notes.md", False]])
    assert ["Nim", "Nima|Nim"] in out["suggest"]
    assert ["Nima", "Nima"] in out["suggest"]
    assert out["resolved"][0] == "chars/Nima.md"

    # Two files called Nima: the alias row saves the path, like the name row.
    dup = {"files": ["chars/Nima.md", "old/Nima.md"], "aliases": {"chars/Nima.md": ["Nim"]}}
    out = _run_js(tmp_path, index=dup, suggest="nim")
    assert ["Nim", "chars/Nima|Nim"] in out["suggest"]

    # The editor shows "Nim" and writes the link back exactly.
    out = _run_js(tmp_path, markdown="She waved at [[Nima|Nim]].\n", appendText=" Then left.")
    link = out["tree"]["content"][0]["content"][1]
    assert link["type"] == "obsidian_wikilink" and link["attrs"]["raw"] == "Nima|Nim"
    assert out["saved"] == "She waved at [[Nima|Nim]]. Then left.\n"
