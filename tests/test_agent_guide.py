from pathlib import Path

from proseview import agent_guide
from proseview.config import Config
from proseview.discuss import DiscussManager


def _book(tmp_path: Path, yaml: str = "", folder: str = "manuscript") -> Path:
    root = tmp_path / "novel"
    (root / folder / "ch01").mkdir(parents=True)
    (root / folder / "ch01" / "one.md").write_text("# One\n\nFirst scene.\n", encoding="utf-8")
    if yaml:
        (root / ".proseview.yaml").write_text(yaml, encoding="utf-8")
    return root


def _manager(root: Path) -> DiscussManager:
    return DiscussManager(root, client_factory=lambda *a, **k: None)


def test_the_guide_says_what_proseview_plans_and_subplans_are(tmp_path):
    root = _book(tmp_path)
    text = agent_guide.guide(root, Config.load(root))
    assert "writing studio for novels" in text
    assert "The book: Scenes are in `manuscript/`: each folder is a chapter and each .md file a scene, in name order." in text
    assert "`plans/PL-1001.md`" in text and "`idea`, `revision` or `research`" in text
    assert "edit an existing comment's body only when the writer explicitly asks" in text
    assert "Don't add, delete or renumber comments" in text
    assert "`## Checklist` heading" in text and "`(~30m)`" in text and "don't close it yourself" in text
    assert "`1. [ ] Draft the reply" in text and "`2. [ ]`" in text
    assert "`parent: PL-1002`" in text and "One level only" in text


def test_the_layout_follows_the_book_not_a_fixed_folder(tmp_path):
    root = _book(tmp_path, "manuscript_path: ./\n", folder=".")
    assert agent_guide.layout(root, Config.load(root)).startswith("Scenes are in the whole folder:")
    cfg = Config.load(root)
    parts = agent_guide.layout(root, cfg.with_overrides(parts=True, exclude_dirs=("Research",)))
    assert "Part / Chapter / Scene" in parts and "in number order" in parts and "`Research`" in parts
    assert agent_guide.layout(root, cfg.with_overrides(chapter_per_file=True)).startswith(
        "Chapters are in the whole folder: each .md file is a whole chapter")


def test_a_longform_book_gets_its_order_from_the_index(tmp_path):
    root = _book(tmp_path)
    cfg = Config.load(root).with_overrides(longform_index="Writing/Book/Index.md", longform_title="Draft 2")
    text = agent_guide.layout(root, cfg)
    assert "Obsidian Longform project \"Draft 2\"" in text and "`Writing/Book/Index.md`" in text
    assert "manuscript/" not in text


def test_a_folder_without_a_book_has_no_scenes(tmp_path):
    root = tmp_path / "notes"
    root.mkdir()
    (root / "a.md").write_text("Hello\n", encoding="utf-8")
    assert agent_guide.layout(root, Config.load(root)) == agent_guide.NO_BOOK


def test_the_guide_goes_on_top_of_todays_instructions(tmp_path):
    root = _book(tmp_path)
    manager = _manager(root)
    text = manager._effective_developer_instructions()
    # Today's rules come first, word for word; the guide only adds.
    assert text.startswith(DiscussManager.DEVELOPER_INSTRUCTIONS + "\n\n" + DiscussManager._links_note())
    assert agent_guide.PLANS in text and "The book: Scenes are in `manuscript/`" in text
    side = manager._side_thread_params("codex")["developerInstructions"]
    assert side.startswith(DiscussManager.SIDE_DEVELOPER_INSTRUCTIONS) and agent_guide.PLANS in side
    for instructions in (text, side):
        assert "> [!email]\n> Subject: The spare key\n> From: Lena Ortiz\n> To: Sam Reed\n>\n" in instructions


def test_a_custom_prompt_still_gets_the_guide(tmp_path):
    root = _book(tmp_path, "discuss:\n  developer_instructions: Mine.\n")
    text = _manager(root)._effective_developer_instructions()
    assert text.startswith("Mine.") and agent_guide.ABOUT in text
    assert agent_guide.CALLOUTS in text


def test_a_bad_config_leaves_out_the_layout_not_the_chat(tmp_path):
    root = _book(tmp_path)
    manager = _manager(root)
    (root / ".proseview.yaml").write_text("target_words: lots\n", encoding="utf-8")
    text = manager._guide_note()
    assert agent_guide.ABOUT in text and "The book:" not in text


def test_the_guide_asks_for_scene_paths_not_short_numbers(tmp_path):
    root = _book(tmp_path)
    text = agent_guide.guide(root, Config.load(root))
    assert "wherever you name a scene, in a reply, a plan's description, checklist or comment" in text
    assert "`manuscript/ch08/04-the-laptop.md`" in text
    assert "Never write short forms like `ch08/04`" in text and "ranges like `ch08/04-08`" in text
    assert "[ch08/03](...)" in text and "http://localhost:.../#/scene/..." in text
    # Every chat gets it, /btw side chats included.
    manager = _manager(root)
    assert "Never write short forms like `ch08/04`" in manager._effective_developer_instructions()
