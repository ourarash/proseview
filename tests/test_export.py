"""Tests for :mod:`proseview.export`.

Covers:
- scenes are collected in reading order, with dashboard title/chapter fallbacks
- a real EPUB is produced by the built-in writer

The built-in EPUB writer's markup, selections, and the CLI flags have their
own tests in ``test_epub.py`` and ``test_book.py``.
"""

from __future__ import annotations

import sys
import zipfile
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from proseview.config import Config  # noqa: E402
from proseview.export import (  # noqa: E402
    ExportError,
    candidate_appendix_folders,
    collect_appendix_documents,
    collect_scene_documents,
    export_epub,
    scene_count_summary,
)

FIXTURE = REPO_ROOT / "fixtures" / "demo-repo"


def _repo(tmp_path: Path) -> Path:
    chapter_one = tmp_path / "manuscript" / "ch01"
    chapter_two = tmp_path / "manuscript" / "ch02"
    chapter_one.mkdir(parents=True)
    chapter_two.mkdir(parents=True)
    (chapter_one / "01-opening.md").write_text(
        "---\ntitle: The Opening\nchapter: Chapter One\n---\n\n# The Opening\n\nRena opened the shop.\n",
        encoding="utf-8",
    )
    # No frontmatter: the title falls back to the filename, and the scene
    # joins the chapter its folder's other scenes name.
    (chapter_one / "02-second-scene.md").write_text("Lowe arrived late.\n", encoding="utf-8")
    (chapter_two / "01-after.md").write_text(
        "---\ntitle: After\nchapter: Chapter Two\n---\n\n# After\n\nThe ledger balanced.\n",
        encoding="utf-8",
    )
    (chapter_one / "README.md").write_text("not a scene\n", encoding="utf-8")
    return tmp_path


def test_scenes_are_collected_in_reading_order_with_dashboard_fallbacks(tmp_path: Path):
    documents = collect_scene_documents(_repo(tmp_path), Config())

    # The untitled scene falls back to its stem exactly as the scene table does,
    # numeric prefix and all.
    assert [d.title for d in documents] == ["The Opening", "02 Second Scene", "After"]
    assert [d.chapter for d in documents] == ["Chapter One", "Chapter One", "Chapter Two"]
    # The README is not a scene, and the duplicated H1 is stripped from the body.
    assert all("not a scene" not in d.markdown for d in documents)
    assert documents[0].markdown == "Rena opened the shop."


def test_a_folder_with_no_markdown_fails_clearly(tmp_path: Path):
    """Without a manuscript folder the error says how to name one."""
    with pytest.raises(ExportError, match="There is no manuscript folder .* manuscript_path"):
        collect_scene_documents(tmp_path, Config())

    (tmp_path / "manuscript").mkdir()
    with pytest.raises(ExportError, match="No scenes found"):
        collect_scene_documents(tmp_path, Config())


def test_export_reads_a_flat_folder_that_is_its_own_manuscript(tmp_path: Path):
    (tmp_path / "one.md").write_text("---\ntitle: One\n---\n\n# One\n\nProse.\n", encoding="utf-8")

    documents = collect_scene_documents(tmp_path, Config(manuscript_path="./"))

    assert [d.title for d in documents] == ["One"]


def test_files_marked_not_a_scene_are_left_out_as_the_dashboard_leaves_them(tmp_path: Path):
    root = _repo(tmp_path)
    (root / "manuscript" / "ch02" / "00-notes.md").write_text(
        "---\nscene: false\n---\n\nWorking notes.\n", encoding="utf-8",
    )

    documents = collect_scene_documents(root, Config())

    assert all("Working notes" not in d.markdown for d in documents)


def test_unknown_epub_version_is_rejected_before_shelling_out(tmp_path: Path):
    with pytest.raises(ExportError, match="Unknown EPUB version"):
        export_epub(_repo(tmp_path), Config(), tmp_path / "out.epub", epub_version="epub9")


def test_summary_counts_scenes_chapters_and_words(tmp_path: Path):
    summary = scene_count_summary(collect_scene_documents(_repo(tmp_path), Config()))
    assert summary.startswith("3 scenes across 2 chapters, ")


def test_summary_does_not_say_one_scenes(tmp_path: Path):
    documents = collect_scene_documents(_repo(tmp_path), Config())[:1]
    assert scene_count_summary(documents) == "1 scene across 1 chapter, 4 words"


def _with_plans(tmp_path: Path) -> Path:
    root = _repo(tmp_path)
    plans = root / "plans"
    plans.mkdir()
    (plans / "book-plan.md").write_text(
        "---\nstatus: draft\n---\n\n# Book Plan\n\nThe spine of the story.\n\n## Beats\n\nOne, two.\n",
        encoding="utf-8",
    )
    (plans / "backlog.md").write_text("Loose ends to chase.\n", encoding="utf-8")
    (plans / "README.md").write_text("skip me\n", encoding="utf-8")
    (plans / "done").mkdir()
    (plans / "done" / "archived.md").write_text("archived, not part of the book\n", encoding="utf-8")
    return root


def test_appendix_collects_top_level_markdown_only(tmp_path: Path):
    section = collect_appendix_documents(_with_plans(tmp_path), "plans", Config())

    assert section.label == "Plans"
    assert [title for title, _ in section.documents] == ["Backlog", "Book Plan"]
    # README skipped, nested archive folder untouched, frontmatter stripped.
    joined = "\n".join(body for _, body in section.documents)
    assert "skip me" not in joined
    assert "archived, not part of the book" not in joined
    assert "status: draft" not in joined
    assert "The spine of the story." in joined


def test_appendix_without_frontmatter_keeps_a_leading_rule(tmp_path: Path):
    root = _with_plans(tmp_path)
    (root / "plans" / "backlog.md").write_text("---\n\nA horizontal rule, not frontmatter.\n", encoding="utf-8")

    section = collect_appendix_documents(root, "plans", Config())
    backlog = dict(section.documents)["Backlog"]
    # A file opening with --- is ambiguous; only strip when it parses as frontmatter.
    assert "horizontal rule" in backlog


@pytest.mark.parametrize(
    "folder,message",
    [
        ("manuscript", "already the body"),
        ("does-not-exist", "does not exist"),
        ("../escape", "not a usable repository path"),
        (".hidden", "not a usable repository path"),
    ],
)
def test_appendix_rejects_unusable_folders(tmp_path: Path, folder: str, message: str):
    with pytest.raises(ExportError, match=message):
        collect_appendix_documents(_with_plans(tmp_path), folder, Config())


def test_candidate_appendix_folders_lists_what_you_can_append(tmp_path: Path):
    root = _with_plans(tmp_path)
    (root / ".hidden").mkdir()
    (root / ".hidden" / "secret.md").write_text("no\n", encoding="utf-8")
    (root / "empty-dir").mkdir()

    folders = candidate_appendix_folders(root, Config())

    assert ("plans", 2) in folders
    assert all(name not in {"manuscript", ".hidden", "empty-dir"} for name, _ in folders)


def test_appendix_reaches_the_epub(tmp_path: Path):
    root = _with_plans(tmp_path)
    output = export_epub(root, Config(), tmp_path / "out.epub", appendix_folders=["plans"])

    with zipfile.ZipFile(output) as book:
        text = b"".join(
            book.read(n) for n in book.namelist() if n.endswith(".xhtml")
        ).decode("utf-8")
    assert "The spine of the story." in text
    assert "Appendix: Plans" in text


def test_epub_export_produces_a_readable_book(tmp_path: Path):
    output = export_epub(
        _repo(tmp_path), Config(), tmp_path / "out" / "book.epub",
        title="A Novel", author="Ari",
    )

    assert output.is_file() and output.stat().st_size > 0
    with zipfile.ZipFile(output) as book:
        names = book.namelist()
        assert "mimetype" in names
        assert book.read("mimetype") == b"application/epub+zip"
        text = b"".join(book.read(n) for n in names if n.endswith((".xhtml", ".opf"))).decode("utf-8")
    assert "A Novel" in text
    assert "Rena opened the shop." in text


def test_a_selection_reaches_the_epub(tmp_path: Path):
    from proseview.config import ExportSelection

    output = export_epub(
        _repo(tmp_path), Config(), tmp_path / "part.epub",
        selection=ExportSelection(picks=(("chapter", "2"),)),
    )

    with zipfile.ZipFile(output) as book:
        text = b"".join(book.read(n) for n in book.namelist() if n.endswith(".xhtml")).decode("utf-8")
    assert "The ledger balanced." in text
    assert "Rena opened the shop." not in text


def test_demo_fixture_exports_end_to_end(tmp_path: Path):
    output = export_epub(FIXTURE, Config.load(FIXTURE), tmp_path / "demo.epub")
    assert output.is_file() and output.stat().st_size > 0


def test_a_scene_without_a_chapter_joins_its_folder_and_numbers_are_not_titles(tmp_path: Path):
    """``chapter: 7`` numbers the chapter; it is not printed as its name, and a
    scene in the same folder with no frontmatter stays in that chapter."""
    from proseview.book import chapter_title

    folder = tmp_path / "manuscript" / "ch07"
    folder.mkdir(parents=True)
    (folder / "01-a.md").write_text("Before any frontmatter.\n", encoding="utf-8")
    (folder / "02-b.md").write_text("---\nchapter: 7\n---\n\nThe rest.\n", encoding="utf-8")
    zero = tmp_path / "manuscript" / "ch00"
    zero.mkdir()
    (zero / "01-p.md").write_text("---\nchapter: 0\n---\n\nPrologue.\n", encoding="utf-8")

    documents = collect_scene_documents(tmp_path, Config())

    assert [d.chapter for d in documents] == ["0", "7", "7"]
    assert {chapter_title(d) for d in documents} == {""}
