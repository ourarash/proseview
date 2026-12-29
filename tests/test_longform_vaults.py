from proseview.config import Config
from proseview.export import collect_scene_documents
from proseview.longform import discover_drafts, unlisted_paths
from proseview.scenes import load_spine
from proseview.vaults import candidates, preview, save_choice


def make_draft(root):
    folder = root / "Writing" / "Book"
    folder.mkdir(parents=True)
    (root / ".obsidian").mkdir()
    (folder / "Current draft.md").write_text(
        "---\nlongform:\n  format: scenes\n  title: Book\n  sceneFolder: /\n"
        "  scenes:\n    - Second\n    - - Child\n    - First\n"
        "  ignoredFiles: [Scratch*]\n---\n\nEditorial notes.\n",
        encoding="utf-8",
    )
    for name in ("First", "Second", "Child", "Unlisted", "Scratch 1"):
        (folder / f"{name}.md").write_text(f"# {name}\n\nThis is prose.\n", encoding="utf-8")
    return folder


def test_longform_auto_opens_and_reloads_in_index_order(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    folder = make_draft(tmp_path)
    cfg = Config.load(tmp_path)
    assert cfg.longform_index == "Writing/Book/Current draft.md"
    assert not (tmp_path / ".proseview.yaml").exists()
    assert [doc.path.name for doc in collect_scene_documents(tmp_path, cfg)] == ["Second.md", "Child.md", "First.md"]
    assert [doc.chapter_number for doc in collect_scene_documents(tmp_path, cfg)] == [1, 1, 2]
    drafts, errors = discover_drafts(tmp_path)
    assert not errors
    assert [path.name for path in unlisted_paths(drafts[0])] == ["Unlisted.md"]
    draft = folder / "Current draft.md"
    draft.write_text(draft.read_text().replace("    - Second", "    - First").replace("    - First\n  ignoredFiles", "    - Second\n  ignoredFiles"))
    assert [entry.path.name for entry in load_spine(tmp_path, Config.load(tmp_path))] == ["First.md", "Child.md", "Second.md"]


def test_longform_discovers_character_folders_without_saving_them(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    folder = make_draft(tmp_path)
    (tmp_path / "Characters").mkdir()
    cfg = Config.load(tmp_path)
    assert cfg.characters_dir == "Characters"
    assert candidates(tmp_path)["options"][0]["characters_path"] == "Characters"
    assert not (tmp_path / ".proseview.yaml").exists()

    cfg.with_overrides(daily_target=700).save(tmp_path)
    assert "characters_path" not in (tmp_path / ".proseview.yaml").read_text()

    (folder / "Characters").mkdir()
    assert Config.load(tmp_path).characters_dir == "Writing/Book/Characters"
    assert candidates(tmp_path)["options"][0]["characters_path"] == "Writing/Book/Characters"
    saved = save_choice(tmp_path, {"longform_index": cfg.longform_index})
    assert saved.characters_dir == "Writing/Book/Characters"


def test_longform_detection_honors_shared_and_local_character_paths(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    make_draft(tmp_path)
    (tmp_path / "Characters").mkdir()
    (tmp_path / ".proseview.yaml").write_text(
        "longform_index: Writing/Book/Current draft.md\ncharacters_path: story-bible/characters\n",
        encoding="utf-8",
    )

    cfg = Config.load(tmp_path)
    assert cfg.characters_dir == "story-bible/characters"
    assert candidates(tmp_path)["options"][0]["characters_path"] == "story-bible/characters"

    choice = {"longform_index": cfg.longform_index, "characters_path": "People"}
    shared = tmp_path / ".proseview.yaml"
    before = shared.read_bytes()
    save_choice(tmp_path, choice)
    assert Config.load(tmp_path).characters_dir == "story-bible/characters"
    assert shared.read_bytes() == before
    save_choice(tmp_path, choice, share=True)
    assert Config.load(tmp_path).characters_dir == "People"


def test_confirmed_choice_is_local_and_share_is_explicit(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    folder = make_draft(tmp_path)
    (folder / "Other draft.md").write_text("---\nlongform: {format: scenes, scenes: [First]}\n---\n")
    assert Config.load(tmp_path).book_setup_required
    settings = {"longform_index": "Writing/Book/Other draft.md"}
    assert preview(tmp_path, settings)["scene_count"] == 1
    save_choice(tmp_path, settings)
    cfg = Config.load(tmp_path)
    assert cfg.longform_index.endswith("Other draft.md")
    cfg.with_overrides(daily_target=700).save(tmp_path)
    assert "longform_index" not in (tmp_path / ".proseview.yaml").read_text()
    save_choice(tmp_path, settings, share=True)
    shared = tmp_path / ".proseview.yaml"
    before = shared.read_bytes()
    assert b"Other draft.md" in before
    other_choice = {"longform_index": "Writing/Book/Current draft.md"}
    save_choice(tmp_path, other_choice)
    assert shared.read_bytes() == before
    assert Config.load(tmp_path).longform_index.endswith("Other draft.md")
    save_choice(tmp_path, other_choice, share=True)
    assert Config.load(tmp_path).longform_index.endswith("Current draft.md")


def test_shared_manuscript_takes_precedence_over_a_remembered_draft(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    make_draft(tmp_path)
    folder = tmp_path / "Separate Book"
    folder.mkdir()
    (folder / "Opening.md").write_text("A separate book opens here.\n", encoding="utf-8")

    save_choice(tmp_path, {"longform_index": "Writing/Book/Current draft.md"})
    assert Config.load(tmp_path).longform_index == "Writing/Book/Current draft.md"

    (tmp_path / ".proseview.yaml").write_text("manuscript_path: Separate Book/\n", encoding="utf-8")
    cfg = Config.load(tmp_path)
    assert cfg.manuscript_subdir == "Separate Book"
    assert not cfg.longform_index
    assert [item.path.name for item in load_spine(tmp_path, cfg)] == ["Opening.md"]


def test_shared_options_win_without_discarding_a_local_layout(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    folder = tmp_path / "Book"
    for name in ("Chapter 1", "Notes", "Research"):
        directory = folder / name
        directory.mkdir(parents=True)
        (directory / f"{name}.md").write_text("Some prose.\n", encoding="utf-8")

    choice = {"manuscript_path": "Book", "exclude_dirs": ["Notes"], "natural_sort": True}
    save_choice(tmp_path, choice)
    shared = tmp_path / ".proseview.yaml"
    shared.write_text("exclude_dirs: [Research]\nnatural_sort: false\n", encoding="utf-8")

    cfg = Config.load(tmp_path)
    assert cfg.manuscript_subdir == "Book"
    assert cfg.exclude_dirs == ("Research",)
    assert not cfg.natural_sort
    assert {item.path.name for item in load_spine(tmp_path, cfg)} == {"Chapter 1.md", "Notes.md"}
    result = preview(tmp_path, choice)
    assert result["shared_options"] and not result["shared_layout"] and result["excluded"] == ["Research"]


def test_longform_export_accepts_a_vault_path_alias(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    root = tmp_path / "vault"
    make_draft(root)
    alias = tmp_path / "vault-alias"
    alias.symlink_to(root, target_is_directory=True)
    docs = collect_scene_documents(alias, Config.load(alias))
    assert docs[0].path.as_posix() == "Writing/Book/Second.md"


def test_folder_candidates_preview_resolved_membership(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    folder = tmp_path / "Writing" / "Novel"
    for name in ("Chapter 10", "Chapter 2", "Characters"):
        chapter = folder / name
        chapter.mkdir(parents=True)
        (chapter / "one.md").write_text("Something happens.", encoding="utf-8")
    options = candidates(tmp_path)["options"]
    assert options[0]["path"] == "Writing/Novel"
    data = preview(tmp_path, {"manuscript_path": "Writing/Novel", "exclude_dirs": ["Characters"], "natural_sort": True})
    assert (data["scene_count"], data["chapter_count"]) == (2, 2)
