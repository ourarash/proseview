import pytest

from proseview.config import Config
from proseview.longform import index_spine, read_draft
from proseview.longform_edit import (
    IndexConflict, ObsidianRunning, _edit, before_file_change, create_scene, describe, edit_index,
)


@pytest.fixture
def draft_repo(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    monkeypatch.setattr("proseview.longform_edit.obsidian_running", lambda: False)
    folder = tmp_path / "Book"
    folder.mkdir()
    index = folder / "Index.md"
    index.write_bytes(
        b'---\r\nlongform:\r\n  format: scenes\r\n  scenes:\r\n    - "Opening" # keep\r\n'
        b'    - - Child\r\n      - Second child\r\n    - Ending\r\n  ignoredFiles: []\r\n'
        b'other: "keep this"\r\n---\r\n\r\nIndex body.\r\n'
    )
    for name in ("Opening", "Child", "Second child", "Ending", "Scratch"):
        (folder / f"{name}.md").write_text("Some prose.\n")
    return folder, index, Config(manuscript_path="Book", longform_index="Book/Index.md")


def test_saved_move_preserves_unrelated_bytes_and_checks_revision(tmp_path, draft_repo):
    _, index, cfg = draft_repo
    before = index.read_bytes()
    revision = describe(tmp_path, cfg)["revision"]
    edit_index(tmp_path, cfg, "move", "Opening", "Ending", revision)
    assert index.read_bytes() == before.replace(
        b'    - "Opening" # keep\r\n    - - Child\r\n      - Second child\r\n    - Ending\r\n',
        b'    - Ending\r\n    - "Opening" # keep\r\n    - - Child\r\n      - Second child\r\n',
    )
    with pytest.raises(IndexConflict):
        edit_index(tmp_path, cfg, "move", "Ending", "Opening", revision)


@pytest.mark.parametrize(("scene", "chapter", "expected"), [
    ("Child", "Ending", [("Opening", 0), ("Second child", 1), ("Ending", 0), ("Child", 1)]),
    ("Ending", "Opening", [("Opening", 0), ("Ending", 1), ("Child", 1), ("Second child", 1)]),
    ("Opening", "Ending", [("Ending", 0), ("Opening", 1), ("Child", 2), ("Second child", 2)]),
])
def test_move_into_chapter_preserves_scene_files_and_index_safeguards(tmp_path, draft_repo, scene, chapter, expected):
    folder, index, cfg = draft_repo
    before = index.read_bytes()
    scene_files = {path.name: path.read_bytes() for path in folder.glob("*.md") if path != index}
    revision = describe(tmp_path, cfg)["revision"]

    edit_index(tmp_path, cfg, "move_into_chapter", scene, chapter, revision)

    assert read_draft(tmp_path, cfg.longform_index).order() == expected
    assert {path.name: path.read_bytes() for path in folder.glob("*.md") if path != index} == scene_files
    updated = index.read_bytes()
    assert b'"Opening" # keep\r\n' in updated
    assert updated.split(b"  ignoredFiles:")[1] == before.split(b"  ignoredFiles:")[1]
    with pytest.raises(IndexConflict):
        edit_index(tmp_path, cfg, "move_into_chapter", scene, chapter, revision)
    assert index.read_bytes() == updated


def test_move_into_chapter_rejects_nested_destinations_and_flat_drafts(draft_repo):
    _, index, _ = draft_repo
    raw = index.read_bytes().decode()
    with pytest.raises(ValueError, match="top-level chapter"):
        _edit(raw, "move_into_chapter", "Ending", "Child")
    flat = raw.replace("    - - Child\r\n      - Second child\r\n", "    - Child\r\n    - Second child\r\n")
    with pytest.raises(ValueError, match="uses nested scenes"):
        _edit(flat, "move_into_chapter", "Child", "Ending")


def test_ignore_and_create_use_the_existing_index(tmp_path, draft_repo):
    folder, index, cfg = draft_repo
    edit_index(tmp_path, cfg, "ignore", "Scratch", "", describe(tmp_path, cfg)["revision"])
    assert b'ignoredFiles:\r\n    - "Scratch"\r\n' in index.read_bytes()
    result = create_scene(tmp_path, cfg, "After opening", after="Opening.md")
    assert result["scene_path"] == "After opening.md"
    assert (folder / result["scene_path"]).is_file()
    assert read_draft(tmp_path, cfg.longform_index).order()[:3] == [
        ("Opening", 0), ("After opening", 1), ("Child", 1)]


def test_create_keeps_the_file_if_sync_edits_the_index_during_the_wait(tmp_path, draft_repo, monkeypatch):
    folder, index, cfg = draft_repo
    monkeypatch.setattr("proseview.longform_edit.obsidian_running", lambda: True)

    def sync_during_wait(seconds):
        assert (folder / "New scene.md").is_file()
        index.write_bytes(index.read_bytes().replace(b"Index body.", b"External edit."))

    monkeypatch.setattr("proseview.longform_edit.time.sleep", sync_during_wait)
    result = create_scene(tmp_path, cfg, "New scene")
    assert result["unlisted"]
    assert b"External edit." in index.read_bytes()
    assert b"New scene" not in index.read_bytes()


def test_create_repeats_only_the_new_entry_notification_when_obsidian_is_running(tmp_path, draft_repo, monkeypatch):
    _, index, cfg = draft_repo
    monkeypatch.setattr("proseview.longform_edit.obsidian_running", lambda: True)
    monkeypatch.setattr("proseview.longform_edit.time.sleep", lambda seconds: None)
    result = create_scene(tmp_path, cfg, "Mira's scene")
    assert result["scene_path"] == "Mira's scene.md"
    assert b"'Mira''s scene'" in index.read_bytes()
    assert read_draft(tmp_path, cfg.longform_index).order()[-1] == ("Mira's scene", 1)


def test_rename_requires_quit_then_updates_and_rolls_back_on_failure(tmp_path, draft_repo, monkeypatch):
    folder, index, cfg = draft_repo
    before = index.read_bytes()
    monkeypatch.setattr("proseview.longform_edit.obsidian_running", lambda: True)
    with pytest.raises(ObsidianRunning), before_file_change(tmp_path, cfg, "Book/Child.md", "rename", target="New"):
        pytest.fail("mutation ran while Obsidian was open")
    assert index.read_bytes() == before

    monkeypatch.setattr("proseview.longform_edit.obsidian_running", lambda: False)
    with pytest.raises(OSError, match="rename failed"):
        with before_file_change(tmp_path, cfg, "Book/Child.md", "rename", target="New"):
            assert ("New", 1) in read_draft(tmp_path, cfg.longform_index).order()
            raise OSError("rename failed")
    assert index.read_bytes() == before
    with before_file_change(tmp_path, cfg, "Book/Child.md", "rename", target="New"):
        (folder / "Child.md").rename(folder / "New.md")
    assert b"- - New\r\n" in index.read_bytes()


def test_rollback_preserves_newer_external_edit(tmp_path, draft_repo, monkeypatch):
    _, index, cfg = draft_repo
    monkeypatch.setattr("proseview.longform_edit.obsidian_running", lambda: False)
    with pytest.raises(IndexConflict, match="changed externally"):
        with before_file_change(tmp_path, cfg, "Book/Child.md", "delete"):
            index.write_bytes(index.read_bytes().replace(b"Index body.", b"External edit."))
            raise OSError("trash failed")
    assert b"External edit." in index.read_bytes()


@pytest.mark.parametrize("action", ["move_into_chapter", "delete"])
def test_index_edit_refuses_to_merge_chapters_of_untouched_scenes(tmp_path, draft_repo, action):
    folder, index, cfg = draft_repo
    child = folder / "Child.md"
    child.write_text("---\nchapter: Interlude\n---\n\nSome prose.\n", encoding="utf-8")
    before = index.read_bytes()
    revision = describe(tmp_path, cfg)["revision"]

    with pytest.raises(ValueError, match="change the chapter assignment"):
        if action == "delete":
            with before_file_change(tmp_path, cfg, "Book/Child.md", "delete", expected=revision):
                pytest.fail("The file operation ran before the chapter check")
        else:
            edit_index(tmp_path, cfg, action, "Child", "Ending", revision)

    assert index.read_bytes() == before
    assert child.is_file()
    assert not (tmp_path / ".proseview" / "backups").exists()


def test_index_edit_allows_a_flat_chapter_to_get_a_new_first_scene(tmp_path, draft_repo):
    _, index, cfg = draft_repo
    source = index.read_bytes().replace(b"    - - Child\r\n      - Second child\r\n",
                                       b"    - Child\r\n    - Second child\r\n")
    index.write_bytes(source)
    edit_index(tmp_path, cfg, "move", "Ending", "", describe(tmp_path, cfg)["revision"])
    spine = index_spine(tmp_path, read_draft(tmp_path, cfg.longform_index))
    assert [scene.path.stem for scene in spine] == ["Ending", "Opening", "Child", "Second child"]
    assert len({scene.chapter_id for scene in spine}) == 1


def test_renaming_chapter_opener_keeps_its_children_in_the_renamed_chapter(tmp_path, draft_repo):
    folder, _, cfg = draft_repo
    revision = describe(tmp_path, cfg)["revision"]
    with before_file_change(tmp_path, cfg, "Book/Opening.md", "rename", target="New opening", expected=revision):
        (folder / "Opening.md").rename(folder / "New opening.md")

    spine = index_spine(tmp_path, read_draft(tmp_path, cfg.longform_index))
    assert [(scene.path.stem, scene.chapter_title) for scene in spine] == [
        ("New opening", "New opening"),
        ("Child", "New opening"),
        ("Second child", "New opening"),
        ("Ending", "Ending"),
    ]


def test_delete_promotes_nested_row_and_protects_chapter_structure(draft_repo):
    _, index, _ = draft_repo
    raw = index.read_bytes().decode()
    assert _edit(raw, "delete", "Child") == raw.replace(
        "    - - Child\r\n      - Second child\r\n",
        "    - - Second child\r\n",
    )
    with pytest.raises(ValueError, match="nested scenes"):
        _edit(raw, "delete", "Opening")
    with pytest.raises(ValueError, match="collapse"):
        _edit(_edit(raw, "delete", "Child"), "delete", "Second child")


def test_create_starts_from_the_template(tmp_path, draft_repo, monkeypatch):
    folder, _index, cfg = draft_repo
    monkeypatch.setattr("proseview.longform_edit.obsidian_running", lambda: False)
    template = tmp_path / "templates" / "scene.md"
    template.parent.mkdir()
    template.write_text("---\nstatus: idea\n---\n\nBegin {{title}}.\n", encoding="utf-8")
    result = create_scene(tmp_path, cfg, "The Feast", template="templates/scene.md")
    text = (folder / result["scene_path"]).read_text(encoding="utf-8")
    assert text == "---\nstatus: idea\ntitle: The Feast\n---\n\n# The Feast\n\nBegin The Feast.\n"
