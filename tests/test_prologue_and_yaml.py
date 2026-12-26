"""A prologue keeps its name everywhere, and quoted frontmatter values lose their quotes."""
from pathlib import Path

import pytest

from proseview.book import SceneDocument, chapter_label, number_documents
from proseview.scenes import collect_scene_stats, parse_simple_yaml, special_chapter


@pytest.mark.parametrize("folder,name", [
    ("ch00-prolog", "Prologue"), ("prologue", "Prologue"), ("00_Prologue", "Prologue"),
    ("ch99-epilogue", "Epilogue"), ("epilog", "Epilogue"),
    ("ch01", ""), ("prologues-and-more", ""), ("", ""),
])
def test_special_chapter_names_only_prologue_and_epilogue_folders(folder, name):
    assert special_chapter(folder) == name


def test_chapter_label_names_a_prologue_whatever_the_numbering():
    for numbering in ("words", "numerals", "number"):
        assert chapter_label(0, numbering, "ch00-prolog") == "Prologue"
    assert chapter_label(1, "words", "ch01") == "Chapter One"


def _doc(chapter, folder):
    return SceneDocument(path=Path(folder) / "a.md", chapter=chapter, title="", markdown="", folder=folder)


def test_a_prologue_does_not_push_the_chapters_up_by_one():
    docs = number_documents([_doc("0", "ch00-prolog"), _doc("1", "ch01"), _doc("1", "ch01"), _doc("2", "ch02")])
    assert [d.chapter_number for d in docs] == [0, 1, 1, 2]
    assert chapter_label(docs[1].chapter_number, "words", docs[1].folder) == "Chapter One"


def test_scene_stats_call_a_numbered_prologue_by_its_name(tmp_path):
    (tmp_path / "manuscript" / "ch00-prolog").mkdir(parents=True)
    (tmp_path / "manuscript" / "ch01").mkdir()
    (tmp_path / "manuscript" / "ch00-prolog" / "a.md").write_text("---\nchapter: 0\n---\nOnce.\n", encoding="utf-8")
    (tmp_path / "manuscript" / "ch01" / "b.md").write_text("---\nchapter: 1\n---\nThen.\n", encoding="utf-8")
    stats = {s.path.as_posix() if hasattr(s.path, "as_posix") else str(s.path): s.chapter
             for s in collect_scene_stats(tmp_path, lexical=False)}
    chapters = sorted(stats.values())
    assert "Prologue" in chapters and "1" in chapters


def test_quoted_values_and_flow_lists():
    data = parse_simple_yaml(
        "title: \"Perkins's Office\"\n"
        "pov: 'Rena''s view'\n"
        "quote: \"She said \\\"no\\\".\"\n"
        "tags: [night, \"the docks\", 'rain']\n"
        "characters:\n  - \"Patel\"\n  - Rena\n"
        "plain: unquoted\n"
    )
    assert data["title"] == "Perkins's Office"
    assert data["pov"] == "Rena's view"
    assert data["quote"] == 'She said "no".'
    assert data["tags"] == ["night", "the docks", "rain"]
    assert data["characters"] == ["Patel", "Rena"]
    assert data["plain"] == "unquoted"


def test_a_vault_keeps_its_notes_folders_in_files(tmp_path):
    from proseview.config import Config
    from proseview.repo import build_sidebar_tree

    (tmp_path / ".obsidian").mkdir()
    for folder, name in (("Part One/Chapter 1", "01.md"), ("Characters", "Alice.md"), ("Daily", "2026-12-20.md")):
        (tmp_path / folder).mkdir(parents=True, exist_ok=True)
        (tmp_path / folder / name).write_text("Text.\n", encoding="utf-8")
    (tmp_path / "attachments").mkdir()
    (tmp_path / "attachments" / "a.png").write_bytes(b"x")
    (tmp_path / ".proseview.yaml").write_text("manuscript_path: Part One/\n", encoding="utf-8")
    names = [node["name"] for node in build_sidebar_tree(tmp_path, Config.load(tmp_path))]
    assert names[:3] == ["Part One", "Characters", "Daily"]
    assert "attachments" not in names

    # Outside a vault the default list stands.
    (tmp_path / ".obsidian").rmdir()
    names = [node["name"] for node in build_sidebar_tree(tmp_path, Config.load(tmp_path))]
    assert "Characters" not in names


def test_os_errors_reach_the_writer_in_plain_words(tmp_path):
    from proseview.server import plain_error

    path = tmp_path / "manuscript" / "ch01" / "01.md"
    assert plain_error(f"[Errno 13] Permission denied: '{path}'", tmp_path) == (
        "Proseview isn't allowed to change manuscript/ch01/01.md. Check the file's permissions.")
    assert plain_error("[Errno 2] No such file or directory: '/elsewhere/x.md'", tmp_path) == (
        "x.md isn't there any more. It may have been moved or deleted.")
    assert plain_error("[Errno 28] No space left on device", tmp_path) == (
        "The disk is full, so the file could not be saved.")
    # Messages already written for people are left alone.
    assert plain_error("Choose a scene first.", tmp_path) == "Choose a scene first."



def test_a_chapter_name_with_its_own_numeral_gets_no_second_label():
    from proseview.book import chapter_label
    assert chapter_label(1, "words", "ch01", "I. Down the Rabbit-Hole") == ""
    assert chapter_label(7, "numerals", "ch07", "7: The Storm") == ""
    assert chapter_label(1, "words", "ch01", "Down the Rabbit-Hole") == "Chapter One"
    assert chapter_label(1, "words", "ch01", "Ivy's Garden") == "Chapter One"
    assert chapter_label(0, "words", "ch00-prologue", "I. Before") == "Prologue"
