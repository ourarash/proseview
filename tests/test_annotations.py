"""Tests for the inline TODO / NOTE writers in :mod:`proseview.server`.

These six functions are the only code paths besides the scene editor that write
into a manuscript file, so the contract they have to hold is narrow but strict:

    - an annotation lands above the paragraph the selection came from
    - a selection that no longer matches raises instead of guessing a location
    - every write is atomic, so a failure mid-write cannot truncate the prose
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from proseview.scenes import BOOKMARK_RE, collect_scene_stats, scan_notes, scan_todos  # noqa: E402
from proseview.server import (  # noqa: E402
    _atomic_write_text,
    add_bookmark,
    add_note,
    delete_all_bookmarks,
    delete_bookmark,
    delete_note,
    delete_todo,
    edit_bookmark,
    edit_note,
    edit_todo,
    insert_todo,
)

SCENE = """\
---
title: Opening
---

# Opening

The harbour was empty when she arrived.

She counted the boats twice, and then a third time.

The tide went out without her.
"""

#: Lines of frontmatter + heading before the prose begins.
OFFSET = 5


@pytest.fixture()
def scene(tmp_path: Path) -> Path:
    path = tmp_path / "01-opening.md"
    path.write_text(SCENE, encoding="utf-8")
    return path


# ── Anchoring ────────────────────────────────────────────────────────────────

def test_todo_lands_above_the_paragraph_the_selection_came_from(scene: Path):
    insert_todo(str(scene), "counted the boats", OFFSET, "check the count")
    lines = scene.read_text(encoding="utf-8").splitlines()

    comment_idx = lines.index("<!-- TODO: check the count -->")
    paragraph_idx = next(i for i, ln in enumerate(lines) if "counted the boats" in ln)
    assert comment_idx < paragraph_idx
    # Nothing above the anchor paragraph moved.
    assert "The harbour was empty when she arrived." in lines[:comment_idx]


def test_note_lands_above_its_paragraph_and_carries_its_tag(scene: Path):
    add_note(str(scene), "The tide went out", OFFSET, "does this contradict ch03?", "continuity")
    lines = scene.read_text(encoding="utf-8").splitlines()

    comment_idx = lines.index("<!-- NOTE[continuity]: does this contradict ch03? -->")
    assert comment_idx < next(i for i, ln in enumerate(lines) if "The tide went out" in ln)


def test_untagged_note_omits_the_bracket(scene: Path):
    add_note(str(scene), "The tide went out", OFFSET, "reads well", "note")
    assert "<!-- NOTE: reads well -->" in scene.read_text(encoding="utf-8")


# ── Failing loudly rather than guessing ──────────────────────────────────────

def test_stale_selection_raises_instead_of_annotating_the_first_paragraph(scene: Path):
    """The regression this suite exists for.

    A selection that no longer appears in the file used to fall through to
    ``para_idx = 0``, silently planting the comment at the top of the scene.
    """
    before = scene.read_text(encoding="utf-8")

    with pytest.raises(ValueError, match="Could not find the selected passage"):
        insert_todo(str(scene), "a sentence that was edited away", OFFSET, "orphaned")

    assert scene.read_text(encoding="utf-8") == before


def test_stale_selection_raises_for_notes_too(scene: Path):
    before = scene.read_text(encoding="utf-8")

    with pytest.raises(ValueError, match="Could not find the selected passage"):
        add_note(str(scene), "not in this scene at all", OFFSET, "orphaned", "question")

    assert scene.read_text(encoding="utf-8") == before


@pytest.mark.parametrize("selection", ["", "   "])
def test_empty_selection_raises_rather_than_defaulting_to_the_top(scene: Path, selection: str):
    before = scene.read_text(encoding="utf-8")

    with pytest.raises(ValueError, match="No selected text to anchor to"):
        insert_todo(str(scene), selection, OFFSET, "no anchor")

    assert scene.read_text(encoding="utf-8") == before


def test_missing_file_raises_before_any_write(tmp_path: Path):
    with pytest.raises(FileNotFoundError):
        insert_todo(str(tmp_path / "nope.md"), "anything", 0, "x")


# ── Edit and delete ──────────────────────────────────────────────────────────

def test_edit_and_delete_round_trip_a_todo(scene: Path):
    insert_todo(str(scene), "counted the boats", OFFSET, "check the count")
    edit_todo(str(scene), "check the count", "verify the count")
    assert "<!-- TODO: verify the count -->" in scene.read_text(encoding="utf-8")

    delete_todo(str(scene), "verify the count")
    text = scene.read_text(encoding="utf-8")
    assert "TODO" not in text
    assert "\n\n\n" not in text, "deleting should collapse the blank line it leaves"


def test_edit_and_delete_round_trip_a_tagged_note(scene: Path):
    add_note(str(scene), "The tide went out", OFFSET, "check ch03", "continuity")
    edit_note(str(scene), "check ch03", "continuity", "checked, fine", "theme")
    assert "<!-- NOTE[theme]: checked, fine -->" in scene.read_text(encoding="utf-8")

    delete_note(str(scene), "checked, fine", "theme")
    assert "NOTE" not in scene.read_text(encoding="utf-8")


def test_editing_an_absent_annotation_raises(scene: Path):
    with pytest.raises(ValueError, match="TODO not found"):
        edit_todo(str(scene), "never written", "replacement")
    with pytest.raises(ValueError, match="Note not found"):
        delete_note(str(scene), "never written", "note")


# ── Atomicity ────────────────────────────────────────────────────────────────

def test_a_failed_write_leaves_the_original_file_intact(scene: Path, monkeypatch):
    """A write that dies partway must not truncate the prose.

    ``_atomic_write_text`` stages into a sibling temp file, so an exception
    raised before ``os.replace`` leaves the target byte-for-byte unchanged.
    """
    before = scene.read_text(encoding="utf-8")

    def boom(*_args, **_kwargs):
        raise OSError("disk full")

    monkeypatch.setattr("proseview.server.os.replace", boom)

    with pytest.raises(OSError, match="disk full"):
        insert_todo(str(scene), "counted the boats", OFFSET, "check the count")

    assert scene.read_text(encoding="utf-8") == before


def test_a_failed_write_leaves_no_temp_files_behind(scene: Path, monkeypatch):
    def boom(*_args, **_kwargs):
        raise OSError("disk full")

    monkeypatch.setattr("proseview.server.os.replace", boom)
    with pytest.raises(OSError):
        insert_todo(str(scene), "counted the boats", OFFSET, "check the count")

    assert list(scene.parent.glob("*.tmp")) == []


def test_atomic_write_replaces_contents_in_place(tmp_path: Path):
    target = tmp_path / "scene.md"
    target.write_text("old\n", encoding="utf-8")

    _atomic_write_text(target, "new\n")

    assert target.read_text(encoding="utf-8") == "new\n"
    assert list(tmp_path.glob("*.tmp")) == []


# ── Concurrent-edit guard ────────────────────────────────────────────────────

def test_a_scene_edited_since_the_page_loaded_refuses_the_annotation(scene: Path):
    """The other half of the atomic-write work.

    Annotations anchor to a paragraph the reader could see. If the scene changed
    in another editor since the page rendered it, that anchor may no longer mean
    what they selected, so the write is refused rather than guessed at.
    """
    from proseview.server import _FileConflictError

    stale = scene.stat().st_mtime - 5
    before = scene.read_text(encoding="utf-8")

    with pytest.raises(_FileConflictError, match="changed on disk"):
        insert_todo(str(scene), "counted the boats", OFFSET, "late", stale)

    assert scene.read_text(encoding="utf-8") == before


@pytest.mark.parametrize("call", [
    lambda p, mt: insert_todo(str(p), "counted the boats", OFFSET, "x", mt),
    lambda p, mt: edit_todo(str(p), "a", "b", mt),
    lambda p, mt: delete_todo(str(p), "a", mt),
    lambda p, mt: add_note(str(p), "counted the boats", OFFSET, "x", "note", mt),
    lambda p, mt: edit_note(str(p), "a", "note", "b", "note", mt),
    lambda p, mt: delete_note(str(p), "a", "note", mt),
    lambda p, mt: add_bookmark(str(p), "counted the boats", OFFSET, "", mt),
    lambda p, mt: edit_bookmark(str(p), "", "label", mt),
    lambda p, mt: delete_bookmark(str(p), "", mt),
    lambda p, mt: delete_all_bookmarks(str(p), mt),
])
def test_every_mutator_honours_the_guard(scene: Path, call):
    from proseview.server import _FileConflictError

    with pytest.raises(_FileConflictError):
        call(scene, scene.stat().st_mtime - 5)


def test_a_matching_mtime_lets_the_write_through(scene: Path):
    insert_todo(str(scene), "counted the boats", OFFSET, "fine", scene.stat().st_mtime)
    assert "<!-- TODO: fine -->" in scene.read_text(encoding="utf-8")


def test_omitting_the_mtime_keeps_the_old_unguarded_behaviour(scene: Path):
    """The CLI does not track page state, so the guard stays opt-in."""
    insert_todo(str(scene), "counted the boats", OFFSET, "cli")
    assert "<!-- TODO: cli -->" in scene.read_text(encoding="utf-8")


@pytest.mark.parametrize("raw, rendered", [
    ("*Later,* she counted the boats again.", "Later, she counted the boats again."),
    ("**Nobody** had told her about the [storm](notes.md) coming.", "Nobody had told her about the storm coming."),
])
def test_todo_anchors_on_a_paragraph_that_opens_with_markdown(tmp_path: Path, raw: str, rendered: str):
    path = tmp_path / "02-later.md"
    path.write_text(SCENE + "\n" + raw + "\n", encoding="utf-8")
    insert_todo(str(path), rendered, OFFSET, "tighten")
    lines = path.read_text(encoding="utf-8").splitlines()
    assert lines[lines.index(raw) - 2] == "<!-- TODO: tighten -->"


SHARED = "Alice counted the cards upon the table with careful attention, "
TWINS = f"""---
title: Cards
---

# Cards

{SHARED}and found one missing.

The Queen frowned.

{SHARED}and this time they were all there.

The Queen frowned.
"""


def test_the_whole_selection_picks_between_paragraphs_that_start_alike(tmp_path: Path):
    path = tmp_path / "cards.md"
    path.write_text(TWINS, encoding="utf-8")
    insert_todo(str(path), SHARED + "and this time they were all there.", OFFSET, "second")
    lines = path.read_text(encoding="utf-8").splitlines()
    assert lines[lines.index(SHARED + "and this time they were all there.") - 2] == "<!-- TODO: second -->"


def test_the_paragraph_line_picks_between_identical_paragraphs(tmp_path: Path):
    path = tmp_path / "cards.md"
    path.write_text(TWINS, encoding="utf-8")
    second_frown = [i for i, ln in enumerate(TWINS.splitlines()) if ln == "The Queen frowned."][1] + 1
    add_note(str(path), "The Queen frowned.", OFFSET, "which frown?", "note", paragraph_line=second_frown)
    lines = path.read_text(encoding="utf-8").splitlines()
    frowns = [i for i, ln in enumerate(lines) if ln == "The Queen frowned."]
    assert lines[frowns[1] - 2] == "<!-- NOTE: which frown? -->"
    assert lines[frowns[0] - 2] != "<!-- NOTE: which frown? -->"


def test_a_paragraph_line_that_no_longer_matches_is_refused(tmp_path: Path):
    from proseview.server import _AnnotationAnchorError

    path = tmp_path / "cards.md"
    path.write_text(TWINS, encoding="utf-8")
    with pytest.raises(_AnnotationAnchorError, match="moved"):
        insert_todo(str(path), "The Queen frowned.", OFFSET, "x", paragraph_line=1)
    assert path.read_text(encoding="utf-8") == TWINS


# ── Inline bookmarks ─────────────────────────────────────────────────────────

def test_bookmark_unlabeled_and_labeled_round_trip(scene: Path):
    line_one = add_bookmark(str(scene), "harbour was empty", OFFSET)
    lines = scene.read_text(encoding="utf-8").splitlines()
    assert lines[line_one - 1] == "<!-- BOOKMARK -->"
    assert line_one - 1 < next(i for i, ln in enumerate(lines) if "harbour was empty" in ln)

    # Second unlabeled bookmark on a different paragraph.
    line_two = add_bookmark(str(scene), "The tide went out", OFFSET)
    lines = scene.read_text(encoding="utf-8").splitlines()
    assert lines[line_two - 1] == "<!-- BOOKMARK -->"
    assert [i for i, ln in enumerate(lines) if ln == "<!-- BOOKMARK -->"] == [line_one - 1, line_two - 1]

    # Rename only the second bookmark using comment_line, leaving the first unlabeled.
    edit_bookmark(str(scene), "", "Closing beat", comment_line=line_two)
    lines = scene.read_text(encoding="utf-8").splitlines()
    assert lines[line_one - 1] == "<!-- BOOKMARK -->"
    assert lines[line_two - 1] == "<!-- BOOKMARK: Closing beat -->"

    # Delete only the first unlabeled bookmark by comment_line; labeled one stays.
    delete_bookmark(str(scene), "", comment_line=line_one)
    text = scene.read_text(encoding="utf-8")
    assert text.count("<!-- BOOKMARK -->") == 0
    assert "<!-- BOOKMARK: Closing beat -->" in text

    # Clear the label back to unlabeled, then remove it.
    lines = text.splitlines()
    labeled_line = lines.index("<!-- BOOKMARK: Closing beat -->") + 1
    edit_bookmark(str(scene), "Closing beat", "", comment_line=labeled_line)
    assert "<!-- BOOKMARK -->" in scene.read_text(encoding="utf-8")

    delete_bookmark(str(scene), "", comment_line=labeled_line)
    assert "BOOKMARK" not in scene.read_text(encoding="utf-8")


def test_bookmarks_do_not_leak_into_todos_notes_or_word_count(tmp_path: Path):
    man = tmp_path / "manuscript"
    man.mkdir()
    target = man / "01-opening.md"
    target.write_text(SCENE, encoding="utf-8")

    base_words = collect_scene_stats(tmp_path)[0].words
    assert base_words > 0

    add_bookmark(str(target), "counted the boats", OFFSET, "Revisit pacing here")
    raw = target.read_text(encoding="utf-8")

    matches = list(BOOKMARK_RE.finditer(raw))
    assert len(matches) == 1
    assert matches[0].group(1).strip() == "Revisit pacing here"

    assert scan_todos({}, raw) == []
    assert scan_notes({}, raw) == []
    assert collect_scene_stats(tmp_path)[0].words == base_words


def test_delete_all_bookmarks_preserves_todos_and_notes(scene: Path):
    insert_todo(str(scene), "counted the boats", OFFSET, "keep this todo")
    add_note(str(scene), "The tide went out", OFFSET, "keep this note", "continuity")
    add_bookmark(str(scene), "harbour was empty", OFFSET)
    add_bookmark(str(scene), "counted the boats", OFFSET, "Middle beat")
    add_bookmark(str(scene), "The tide went out", OFFSET, "Closing beat")

    removed = delete_all_bookmarks(str(scene))
    assert removed == 3
    after = scene.read_text(encoding="utf-8")
    assert "BOOKMARK" not in after
    assert "<!-- TODO: keep this todo -->" in after
    assert "<!-- NOTE[continuity]: keep this note -->" in after
    assert "\n\n\n" not in after
    assert delete_all_bookmarks(str(scene)) == 0

