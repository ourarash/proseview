"""Turning a TODO into a plan: wrapped TODOs, frontmatter TODOs and undo."""

from __future__ import annotations

from pathlib import Path

import pytest

from proseview import plans
from proseview.server import todo_to_plan, undo_todo_to_plan, _TodoNotFound


def _scene(root: Path, text: str) -> Path:
    path = root / "ch01" / "01-arrival.md"
    path.parent.mkdir(parents=True)
    path.write_text(text, encoding="utf-8")
    return path


def test_a_todo_wrapped_over_lines_becomes_a_plan(tmp_path):
    text = ("The rain came.\n\n"
            "<!-- TODO: check Shadi's age\n     against the timeline -->\n\n"
            "She waited.\n")
    path = _scene(tmp_path, text)
    result = todo_to_plan(tmp_path, str(path), "ch01/01-arrival.md",
                          "check Shadi's age against the timeline", 3)
    assert result["plan"]["title"] == "check Shadi's age against the timeline"
    assert path.read_text(encoding="utf-8") == "The rain came.\n\nShe waited.\n"
    undo_todo_to_plan(tmp_path, result["undo"])
    assert path.read_text(encoding="utf-8") == text
    assert plans.list_plans(tmp_path)["plans"] == []


def test_a_todo_inside_prose_leaves_the_prose(tmp_path):
    path = _scene(tmp_path, "She waited <!-- TODO: say\nfor whom --> at the door.\n")
    todo_to_plan(tmp_path, str(path), "ch01/01-arrival.md", "say for whom", 1)
    assert path.read_text(encoding="utf-8") == "She waited at the door.\n"


def test_the_todo_nearest_its_line_goes(tmp_path):
    path = _scene(tmp_path, "<!-- TODO: fix -->\n\nOne.\n\nTwo.\n\n<!-- TODO: fix -->\n")
    todo_to_plan(tmp_path, str(path), "ch01/01-arrival.md", "fix", 7)
    assert path.read_text(encoding="utf-8") == "<!-- TODO: fix -->\n\nOne.\n\nTwo.\n"


def test_a_frontmatter_todo_becomes_a_plan(tmp_path):
    path = _scene(tmp_path, "---\ntitle: Arrival\ntodos:\n  - tighten the ending\n---\n\nText.\n")
    todo_to_plan(tmp_path, str(path), "ch01/01-arrival.md", "tighten the ending", None, "frontmatter")
    assert "tighten the ending" not in path.read_text(encoding="utf-8")


def test_a_missing_todo_keeps_the_scene_and_makes_no_plan(tmp_path):
    text = "Nothing to do here.\n"
    path = _scene(tmp_path, text)
    with pytest.raises(_TodoNotFound) as info:
        todo_to_plan(tmp_path, str(path), "ch01/01-arrival.md", "gone", 1)
    assert "<!--" not in str(info.value) and "\\" not in str(info.value)
    assert path.read_text(encoding="utf-8") == text
    assert plans.list_plans(tmp_path)["plans"] == []


def test_undo_refuses_after_the_scene_changed(tmp_path):
    path = _scene(tmp_path, "<!-- TODO: fix -->\nText.\n")
    result = todo_to_plan(tmp_path, str(path), "ch01/01-arrival.md", "fix", 1)
    path.write_text("Edited.\n", encoding="utf-8")
    with pytest.raises(ValueError):
        undo_todo_to_plan(tmp_path, result["undo"])
    assert len(plans.list_plans(tmp_path)["plans"]) == 1


def test_obsidian_tasks_are_read_but_not_ticked_ones_or_code():
    from proseview.scenes import scan_todos
    txt = ("She waited.\n\n"
           "- [ ] check   the train times #todo\n"
           "- [x] already done\n"
           "* [ ] ask Amir\n\n"
           "```\n- [ ] not a task\n```\n"
           "<!-- - [ ] nor this -->\n")
    todos = [t for t in scan_todos({}, txt, 2) if t["source"] == "task"]
    assert [(t["text"], t["line"]) for t in todos] == [("check the train times #todo", 5), ("ask Amir", 7)]


def test_a_plan_from_an_obsidian_task_ticks_it_and_undo_unticks_it(tmp_path):
    text = "She waited.\n\n- [ ] check the train times\n- [ ] ask Amir\n"
    path = _scene(tmp_path, text)
    result = todo_to_plan(tmp_path, str(path), "ch01/01-arrival.md", "ask Amir", 4, source="task")
    number = result["plan"]["number"]
    assert path.read_text(encoding="utf-8") == f"She waited.\n\n- [ ] check the train times\n- [x] ask Amir ({number})\n"
    undo_todo_to_plan(tmp_path, result["undo"])
    assert path.read_text(encoding="utf-8") == text


def test_a_missing_obsidian_task_keeps_no_plan(tmp_path):
    path = _scene(tmp_path, "- [x] ask Amir\n")
    with pytest.raises(_TodoNotFound):
        todo_to_plan(tmp_path, str(path), "ch01/01-arrival.md", "ask Amir", 1, source="task")
    assert plans.list_plans(tmp_path)["plans"] == []
