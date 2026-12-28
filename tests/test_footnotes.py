"""Footnotes: the shared parser, and notes in every export.

PDF sets each note at the foot of its page (Typst's ``#footnote``), Word as
a real Word footnote, and EPUB as a pop-up note after the scene. Numbers run
through the whole book, in the order the text first refers to the notes.
"""

from __future__ import annotations

import re
import zipfile
from pathlib import Path

from markdown_it import MarkdownIt

from proseview.book_styles import load_style
from proseview.config import Config
from proseview.docx_check import structural_problems
from proseview.export import export_book, prepare_book
from proseview.footnotes import footnote_plugin
from proseview.pdf import PdfOptions, typst_source
from tests.test_epub import check_epub

FIRST = """The harbour kept its ghost.[^ghost] The bell[^bell] was never found.

She read it twice.[^ghost] A [^loose] end stays as typed.

[^ghost]: Every harbour keeps *one* ghost,
the old men said.

    The other ghosts are visitors.

[^bell]: Cast in 1801. See <https://example.com/bells>.

[^unused]: Nothing refers to this, so it never prints.
"""

SECOND = """A second scene with a note of its own.[^1]

[^1]: Numbered on from the first scene.
"""


def _parse(text: str):
    md = MarkdownIt("commonmark", {"html": True})
    footnote_plugin(md, collect=True)
    env: dict = {}
    tokens = md.parse(text, env)
    return md, tokens, env


def test_notes_are_lifted_out_and_numbered_by_first_reference():
    md, tokens, env = _parse(FIRST)
    notes = env["footnotes"]
    assert notes.order == ["ghost", "bell"]
    assert set(notes.defs) == {"ghost", "bell", "unused"}
    assert [t.type for t in notes.defs["ghost"]].count("paragraph_open") == 2
    html = md.renderer.render(tokens, md.options, env)
    assert "Nothing refers" not in html and "Every harbour" not in html
    assert html.count('href="#fn-1"') == 2 and html.count('id="fnref-1"') == 1
    assert "A [^loose] end" in html


def test_an_offset_numbers_on_from_earlier_scenes():
    md = MarkdownIt("commonmark")
    footnote_plugin(md, collect=True)
    env: dict = {"footnote_offset": 4}
    tokens = md.parse(SECOND, env)
    assert '<a href="#fn-5" id="fnref-5">5</a>' in md.renderer.render(tokens, md.options, env)


def test_a_definition_needs_its_colon_and_no_code_indent():
    for text in ("Text[^a].\n\n[^a] no colon\n", "Text[^a].\n\n    [^a]: code\n", "No notes at all.\n"):
        _, _, env = _parse(text)
        assert not env.get("footnotes") or not env["footnotes"].order, text


def test_a_lone_word_note_is_a_note_not_a_link_definition():
    # "[^1]: word" is also a CommonMark link reference definition.
    md, tokens, env = _parse("See[^1].\n\n[^1]: Ibid\n")
    assert env["footnotes"].order == ["1"]
    assert "Ibid" not in md.renderer.render(tokens, md.options, env)


def _novel(tmp_path: Path) -> Path:
    root = tmp_path / "novel"
    (root / "manuscript" / "ch01").mkdir(parents=True)
    (root / "manuscript" / "ch01" / "01-harbour.md").write_text(
        "---\ntitle: The Harbour\nchapter: The Harbour\n---\n\n" + FIRST, encoding="utf-8",
    )
    (root / "manuscript" / "ch01" / "02-dock.md").write_text(
        "---\ntitle: The Dock\nchapter: The Harbour\n---\n\n" + SECOND, encoding="utf-8",
    )
    (root / ".proseview.yaml").write_text("", encoding="utf-8")
    return root


def _export(tmp_path: Path, root: Path, fmt: str, **options):
    suffix = {"epub": "epub", "docx": "docx"}.get(fmt, "pdf")
    return export_book(root, Config.load(root), tmp_path / f"book.{suffix}", fmt=fmt, **options)


def test_pdf_sets_each_note_at_the_foot_of_the_page(tmp_path: Path):
    book = prepare_book(_novel(tmp_path), Config.load(tmp_path / "novel"))
    source = typst_source(book, PdfOptions(layout="print", style=load_style("classic")))
    assert "#footnote[Every harbour keeps #emph[one] ghost, the old men said\\.\n\nThe other ghosts are visitors\\.]<pv-note-1>" in source
    assert "twice\\.#footnote(<pv-note-1>)" in source
    assert "#footnote[Numbered on from the first scene\\.]<pv-note-3>" in source
    assert "never prints" not in source
    assert "A \\[^loose\\] end" in source


def test_every_pdf_style_compiles_a_book_with_notes(tmp_path: Path):
    root = _novel(tmp_path)
    for style, fmt in (("classic", "pdf-print"), ("modern", "pdf-share"), ("manuscript", "pdf-share")):
        result = _export(tmp_path, root, fmt, style=style)
        assert result.path.read_bytes().startswith(b"%PDF"), style


def test_word_gets_real_footnotes(tmp_path: Path):
    result = _export(tmp_path, _novel(tmp_path), "docx")
    assert structural_problems(result.path) == []
    with zipfile.ZipFile(result.path) as archive:
        document = archive.read("word/document.xml").decode()
        notes = archive.read("word/footnotes.xml").decode()
        rels = archive.read("word/_rels/document.xml.rels").decode()
        note_rels = archive.read("word/_rels/footnotes.xml.rels").decode()
        types = archive.read("[Content_Types].xml").decode()
        styles = archive.read("word/styles.xml").decode()
    assert re.findall(r'<w:footnoteReference w:id="(\d+)"/>', document) == ["1", "2", "3"]
    # A second reference repeats the number, in the reference style.
    assert '<w:rStyle w:val="FootnoteReference"/></w:rPr><w:t>1</w:t>' in document
    assert notes.count("<w:footnoteRef/>") == 3 and 'w:type="separator"' in notes
    assert "The other ghosts are visitors." in notes and "never prints" not in notes
    # The note's web link lands, through the notes' own relationships.
    link = re.search(r'<w:hyperlink r:id="(rId\d+)"', notes).group(1)
    assert f'Id="{link}"' in note_rels and "example.com/bells" in note_rels
    assert "footnotes.xml" in rels and "wordprocessingml.footnotes+xml" in types
    assert 'w:styleId="FootnoteText"' in styles and 'w:styleId="FootnoteReference"' in styles


def test_a_book_without_notes_has_no_footnotes_part(tmp_path: Path):
    root = _novel(tmp_path)
    for scene in (root / "manuscript" / "ch01").glob("*.md"):
        scene.write_text("---\ntitle: Plain\n---\n\nNo notes here.\n", encoding="utf-8")
    result = _export(tmp_path, root, "docx")
    with zipfile.ZipFile(result.path) as archive:
        assert "word/footnotes.xml" not in archive.namelist()


def test_epub_links_each_note_both_ways(tmp_path: Path):
    result = _export(tmp_path, _novel(tmp_path), "epub")
    check_epub(result.path)
    with zipfile.ZipFile(result.path) as archive:
        chapter = next(archive.read(n).decode() for n in archive.namelist() if n.endswith("chapter-001.xhtml"))
    assert '<a href="#fn-1" id="fnref-1" epub:type="noteref" role="doc-noteref">1</a>' in chapter
    assert '<aside class="footnote" id="fn-1" epub:type="footnote" role="doc-footnote">' in chapter
    assert '<a class="footnote-back" href="#fnref-1" role="doc-backlink">1.</a> Every harbour' in chapter
    # The second scene numbers on from the first.
    assert 'id="fn-3"' in chapter and "Numbered on from" in chapter
    assert "never prints" not in chapter
    assert chapter.count('id="fnref-1"') == 1
