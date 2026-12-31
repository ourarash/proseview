"""Planned scenes added from the Overview cards (proseview.scene_plan)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml

from proseview import browser
from proseview.config import Config
from proseview.scene_plan import plan_scene


def _scene(path: Path, fm: str, body: str = "Some prose.\n") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"---\n{fm}\n---\n\n{body}", encoding="utf-8")


@pytest.fixture
def root(tmp_path: Path) -> Path:
    (tmp_path / ".proseview.yaml").write_text("story:\n  thread_field: timeline\n", encoding="utf-8")
    ch = tmp_path / "manuscript" / "ch03"
    _scene(ch / "01-inbox.md", "chapter: 3\nscene: 1\ntitle: Inbox\ntimeline: current\nstatus: draft")
    _scene(ch / "02-twelve-minutes.md", "chapter: 3\nscene: 2\ntitle: Twelve Minutes\ntimeline: current\nstatus: draft")
    _scene(ch / "03-grace.md", "chapter: 3\nscene: 3\ntitle: Grace\ntimeline: past\nstatus: draft")
    return tmp_path


def _fm(path: Path) -> dict:
    return yaml.safe_load(path.read_text(encoding="utf-8").split("---")[1])


def test_middle_scene_takes_the_next_number_and_shifts_the_rest(root: Path):
    result = plan_scene(root, Config.load(root), "ch03/01-inbox.md", "The Call")
    assert result["scene_path"] == "ch03/02-the-call.md"
    assert result["path"] == "manuscript/ch03/02-the-call.md"
    names = sorted(p.name for p in (root / "manuscript" / "ch03").iterdir())
    assert names == ["01-inbox.md", "02-the-call.md", "03-twelve-minutes.md", "04-grace.md"]
    created = root / "manuscript" / "ch03" / "02-the-call.md"
    # The book's scene: numbers match its file numbers, so they move too.
    assert _fm(created) == {"chapter": 3, "scene": 2, "title": "The Call", "status": "sketch", "timeline": "current"}
    assert _fm(root / "manuscript" / "ch03" / "03-twelve-minutes.md")["scene"] == 3
    assert _fm(root / "manuscript" / "ch03" / "04-grace.md")["scene"] == 4
    assert created.read_text(encoding="utf-8").endswith("\n# The Call\n")


def test_plan_keeps_a_zero_padded_chapter_label(root: Path):
    source = root / "manuscript" / "ch03" / "01-inbox.md"
    source.write_text(source.read_text(encoding="utf-8").replace("chapter: 3", "chapter: 03"), encoding="utf-8")
    result = plan_scene(root, Config.load(root), "ch03/01-inbox.md", "The Door")
    assert _fm(root / result["path"])["chapter"] == "03"


def test_storyline_is_copied_only_when_both_neighbours_share_it(root: Path):
    result = plan_scene(root, Config.load(root), "ch03/02-twelve-minutes.md", "Between Lines")
    assert "timeline" not in _fm(root / result["path"])


def test_scene_at_the_end_takes_the_next_number(root: Path):
    result = plan_scene(root, Config.load(root), "ch03/03-grace.md", "Silence")
    assert result["scene_path"] == "ch03/04-silence.md"
    fm = _fm(root / "manuscript" / "ch03" / "04-silence.md")
    assert fm["scene"] == 4 and fm["timeline"] == "past"


def test_rejects_empty_titles_and_unknown_scenes(root: Path):
    with pytest.raises(ValueError):
        plan_scene(root, Config.load(root), "ch03/01-inbox.md", "   ")
    with pytest.raises(FileNotFoundError):
        plan_scene(root, Config.load(root), "ch03/../../outside.md", "X")


def test_endpoint_creates_the_scene(tmp_path: Path, monkeypatch):
    book = tmp_path / "novel"
    book.mkdir()
    monkeypatch.setattr(browser, "ROOT", book)
    monkeypatch.setattr(browser, "_handler_class", None)
    monkeypatch.setattr(browser, "_cache", {"html": None, "analysis": None})
    monkeypatch.setattr(browser, "_events", [])
    browser.seed(book)
    reply = browser.request(
        "POST", "/api/scenes/plan",
        json.dumps({"after": "ch01/01-first-scene.md", "title": "Next"}).encode("utf-8"),
        {"Content-Type": "application/json", "X-Proseview-Session": browser.SESSION, "Origin": "https://example.org"},
    )
    assert reply["status"] == 201, reply["body"]
    assert json.loads(reply["body"])["scene_path"] == "ch01/02-next.md"
    assert (book / "manuscript" / "ch01" / "02-next.md").is_file()


def test_a_scene_after_one_without_a_number_is_refused(root: Path):
    ch = root / "manuscript" / "ch03"
    _scene(ch / "prologue.md", "title: Prologue")
    before = sorted(p.name for p in ch.iterdir())
    with pytest.raises(ValueError, match="ch03 has unnumbered scenes, so a scene can't go after prologue.md"):
        plan_scene(root, Config.load(root), "ch03/prologue.md", "The Storm")
    assert sorted(p.name for p in ch.iterdir()) == before


TEMPLATE_LIKE_ARIS = """---
chapter:
title:
summary: # optional; 1-2 short sentences
characters: # block list, one "  - Name" per line
timeline: # optional; current | past
status: draft # draft | sketch | final
---

# Scene Title

<!-- Write the scene here. -->
"""


def test_a_template_keeps_its_frontmatter_as_written_and_takes_the_title(tmp_path):
    from proseview.scene_order import apply_insert, preview_insert

    (tmp_path / ".proseview.yaml").write_text("story:\n  thread_field: timeline\n", encoding="utf-8")
    (tmp_path / "templates").mkdir()
    (tmp_path / "templates" / "scene.md").write_text(TEMPLATE_LIKE_ARIS, encoding="utf-8")
    ch = tmp_path / "manuscript" / "ch08"
    ch.mkdir(parents=True)
    for name, title in (("03-friends.md", "Friends"), ("04-proposal.md", "Proposal")):
        (ch / name).write_text(f"---\nchapter: 8\ntitle: {title}\ntimeline: past\n---\n\nx\n", encoding="utf-8")
    cfg = Config.load(tmp_path)
    preview = preview_insert(tmp_path, cfg, "ch08/03-friends.md", "the-laptop", template="templates/scene.md")
    assert [r["name"] for r in preview["rows"] if r["kind"] == "new"] == ["04-the-laptop.md"]
    result = apply_insert(tmp_path, cfg, "ch08/03-friends.md", "the-laptop", template="templates/scene.md",
                          expected_hashes=preview["expected_hashes"])
    assert (tmp_path / result["path"]).read_text(encoding="utf-8") == (
        "---\nchapter: 8\ntitle: The Laptop\nsummary: # optional; 1-2 short sentences\n"
        'characters: # block list, one "  - Name" per line\ntimeline: past\nstatus: draft # draft | sketch | final\n'
        "---\n\n# The Laptop\n\n<!-- Write the scene here. -->\n")


def test_typed_titles_and_template_headings():
    from proseview.scene_plan import new_scene_text, title_from_typed

    assert title_from_typed("the-laptop") == "The Laptop"
    assert title_from_typed("the_laptop.md") == "The Laptop"
    assert title_from_typed("The Laptop") == "The Laptop"
    assert title_from_typed("laptop") == "laptop"
    cfg = Config()
    named = new_scene_text(cfg, None, None, "Night", None, ({}, "# {{title}} (draft)\n", ""))
    assert named == "---\ntitle: Night\n---\n\n# Night (draft)\n"
    bare = new_scene_text(cfg, None, None, "Night", None, ({}, "Begin.\n", ""))
    assert bare.endswith("# Night\n\nBegin.\n")
