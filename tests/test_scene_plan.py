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


def test_middle_scene_sorts_between_its_neighbours_without_renaming(root: Path):
    before = sorted(p.name for p in (root / "manuscript" / "ch03").iterdir())
    result = plan_scene(root, Config.load(root), "ch03/01-inbox.md", "The Call")
    assert result == {"scene_path": "ch03/01a-the-call.md", "path": "manuscript/ch03/01a-the-call.md"}
    names = sorted(p.name for p in (root / "manuscript" / "ch03").iterdir())
    assert names == ["01-inbox.md", "01a-the-call.md", *before[1:]]
    created = root / "manuscript" / "ch03" / "01a-the-call.md"
    # No scene number: it would repeat the next scene's.
    assert _fm(created) == {"chapter": 3, "title": "The Call", "status": "sketch", "timeline": "current"}
    assert created.read_text(encoding="utf-8").endswith("\n# The Call\n")


def test_plan_keeps_a_zero_padded_chapter_label(root: Path):
    source = root / "manuscript" / "ch03" / "01-inbox.md"
    source.write_text(source.read_text(encoding="utf-8").replace("chapter: 3", "chapter: 03"), encoding="utf-8")
    result = plan_scene(root, Config.load(root), "ch03/01-inbox.md", "The Door")
    assert _fm(root / result["path"])["chapter"] == "03"


def test_storyline_is_copied_only_when_both_neighbours_share_it(root: Path):
    plan_scene(root, Config.load(root), "ch03/02-twelve-minutes.md", "Between Lines")
    assert "timeline" not in _fm(root / "manuscript" / "ch03" / "02a-between-lines.md")


def test_scene_at_the_end_takes_the_next_number(root: Path):
    result = plan_scene(root, Config.load(root), "ch03/03-grace.md", "Silence")
    assert result["scene_path"] == "ch03/04-silence.md"
    fm = _fm(root / "manuscript" / "ch03" / "04-silence.md")
    assert fm["scene"] == 4 and fm["timeline"] == "past"


def test_a_scene_after_an_inserted_one_takes_the_next_letter(root: Path):
    cfg = Config.load(root)
    plan_scene(root, cfg, "ch03/01-inbox.md", "First")
    second = plan_scene(root, cfg, "ch03/01a-first.md", "Second")
    assert second["scene_path"] == "ch03/01b-second.md"
    # Directly after 01 there is no name left before 01a without renaming.
    with pytest.raises(ValueError, match="after 01a-first.md instead"):
        plan_scene(root, cfg, "ch03/01-inbox.md", "Third")


def test_refuses_when_no_name_fits_and_writes_nothing(root: Path):
    ch = root / "manuscript" / "ch03"
    _scene(ch / "05-a.md", "title: A")
    _scene(ch / "05a-b.md", "title: B")
    before = sorted(p.name for p in ch.iterdir())
    with pytest.raises(ValueError, match="No file name fits"):
        plan_scene(root, Config.load(root), "ch03/05-a.md", "Squeezed")
    assert sorted(p.name for p in ch.iterdir()) == before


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


def test_a_scene_after_one_without_a_number(root: Path):
    ch = root / "manuscript" / "ch03"
    _scene(ch / "prologue.md", "title: Prologue")
    cfg = Config.load(root)
    assert plan_scene(root, cfg, "ch03/prologue.md", "The Storm")["scene_path"] == "ch03/the-storm.md"
    # A title that sorts before it takes its name and a number.
    assert plan_scene(root, cfg, "ch03/prologue.md", "A Letter")["scene_path"] == "ch03/prologue2-a-letter.md"
