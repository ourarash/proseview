import pytest

from proseview import plans
from proseview.plans import PlanError


def test_create_assigns_increasing_numbers(tmp_path):
    first = plans.create_plan(tmp_path, {"title": "Chapter 3 pacing", "priority": "p0"})
    second = plans.create_plan(tmp_path, {"title": "Mara's arc"})
    assert first["number"] == "PL-1001"
    assert first["priority"] == "P0" and first["priority_label"] == "High"
    assert second["number"] == "PL-1002" and second["priority"] == "P1"
    assert (tmp_path / "plans" / "PL-1001.md").is_file()


def test_file_is_readable_markdown(tmp_path):
    plans.create_plan(tmp_path, {"title": "Chapter 3 pacing", "description": "Tighten the middle.",
                                 "scenes": ["manuscript/03/02.md", "../escape.md", "manuscript/03/02.md"]})
    raw = (tmp_path / "plans" / "PL-1001.md").read_text(encoding="utf-8")
    assert raw.startswith("---\nnumber: PL-1001\ntitle: Chapter 3 pacing\n")
    assert "\n# Chapter 3 pacing\n\nTighten the middle.\n\n## Progress\n" in raw
    plan = plans.get_plan(tmp_path, "pl-1001")
    assert plan["scenes"] == ["manuscript/03/02.md"]
    assert plan["description"] == "Tighten the middle."


def test_comments_round_trip_with_headings_in_agent_text(tmp_path):
    plans.create_plan(tmp_path, {"title": "Pacing"})
    plans.add_comment(tmp_path, {"number": "PL-1001", "text": "Cut the haggling."})
    reply = "## Suggestion\n\n### Move the glance\n\nEarlier is better (really).\n\n[//]: # (plan-comment n=9)"
    plan = plans.add_comment(tmp_path, {"number": "PL-1001", "text": reply, "agent": "claude", "model": "m1 (fast)",
                                        "source": "thread 1"})
    assert [c["n"] for c in plan["comments"]] == [1, 2]
    first, second = plan["comments"]
    assert first["author"] == "you" and first["body"] == "Cut the haggling."
    assert second["author"] == "agent" and second["agent"] == "claude" and second["model"] == "m1 (fast)" and second["source"] == "thread 1"
    assert second["body"].startswith("## Suggestion\n\n### Move the glance")
    assert "plan-comment" not in second["body"]
    raw = (tmp_path / "plans" / "PL-1001.md").read_text(encoding="utf-8")
    assert "### 2 · Claude · " in raw
    assert "\n[//]: # (plan-comment n=2 author=agent created=" in raw


def test_deleted_comment_number_is_not_reused(tmp_path):
    plans.create_plan(tmp_path, {"title": "Pacing"})
    for text in ("one", "two"):
        plans.add_comment(tmp_path, {"number": "PL-1001", "text": text})
    plans.delete_comment(tmp_path, {"number": "PL-1001", "n": 2})
    plan = plans.add_comment(tmp_path, {"number": "PL-1001", "text": "three"})
    assert [c["n"] for c in plan["comments"]] == [1, 3]


def test_edit_comment(tmp_path):
    plans.create_plan(tmp_path, {"title": "Pacing"})
    plans.add_comment(tmp_path, {"number": "PL-1001", "text": "draft"})
    plan = plans.edit_comment(tmp_path, {"number": "PL-1001", "n": 1, "text": "final"})
    assert plan["comments"][0]["body"] == "final" and plan["comments"][0]["updated"]
    with pytest.raises(PlanError):
        plans.edit_comment(tmp_path, {"number": "PL-1001", "n": 7, "text": "x"})


def test_save_refuses_stale_hash_and_validates(tmp_path):
    plan = plans.create_plan(tmp_path, {"title": "Pacing"})
    saved = plans.save_plan(tmp_path, {"number": "PL-1001", "hash": plan["hash"], "status": "closed",
                                       "priority": "P2", "resolution": "Done.", "title": "Pacing pass"})
    assert saved["status"] == "closed" and saved["priority"] == "P2" and saved["resolution"] == "Done."
    assert "\n# Pacing pass\n" in (tmp_path / "plans" / "PL-1001.md").read_text(encoding="utf-8")
    with pytest.raises(PlanError, match="changed"):
        plans.save_plan(tmp_path, {"number": "PL-1001", "hash": plan["hash"], "title": "x"})
    with pytest.raises(PlanError):
        plans.save_plan(tmp_path, {"number": "PL-1001", "hash": saved["hash"], "priority": "P9"})


def test_hand_edits_survive(tmp_path):
    plans.create_plan(tmp_path, {"title": "Pacing"})
    plans.add_comment(tmp_path, {"number": "PL-1001", "text": "note"})
    path = tmp_path / "plans" / "PL-1001.md"
    path.write_text(path.read_text(encoding="utf-8").replace("## Progress", "More context, written by hand.\n\n## Progress"), encoding="utf-8")
    plan = plans.add_comment(tmp_path, {"number": "PL-1001", "text": "next"})
    assert plan["description"] == "More context, written by hand."
    assert [c["body"] for c in plan["comments"]] == ["note", "next"]


def test_list_sorts_by_update_and_reports_broken_files(tmp_path):
    plans.create_plan(tmp_path, {"title": "Old"})
    plans.create_plan(tmp_path, {"title": "New"})
    plans.add_comment(tmp_path, {"number": "PL-1001", "text": "bump keyword"})
    (tmp_path / "plans" / "PL-1003.md").write_text("no frontmatter", encoding="utf-8")
    (tmp_path / "plans" / "notes.md").write_text("ignored", encoding="utf-8")
    result = plans.list_plans(tmp_path)
    numbers = [c["number"] for c in result["plans"]]
    assert set(numbers) == {"PL-1001", "PL-1002"}
    assert "bump keyword" in next(c for c in result["plans"] if c["number"] == "PL-1001")["search_text"]
    assert result["errors"] == [{"path": "plans/PL-1003.md", "error": "This plan file has no frontmatter"}]
    # A broken file still holds its number.
    assert plans.create_plan(tmp_path, {"title": "Next"})["number"] == "PL-1004"


def test_invalid_references(tmp_path):
    for bad in ("", "PL-", "../x", "PL-12/../../x"):
        with pytest.raises(PlanError):
            plans.get_plan(tmp_path, bad)
    with pytest.raises(PlanError, match="not found"):
        plans.get_plan(tmp_path, "PL-1001")
    with pytest.raises(PlanError):
        plans.create_plan(tmp_path, {"title": "  "})


def test_kept_reply_links_its_conversation_once(tmp_path):
    plans.create_plan(tmp_path, {"title": "Pacing"})
    for text in ("one", "two"):
        plan = plans.add_comment(tmp_path, {"number": "PL-1001", "text": text, "agent": "Codex",
                                            "source": "t-1", "thread_title": "  How is the   pacing? "})
    assert plan["threads"] == [{"agent": "codex", "thread_id": "t-1", "title": "How is the pacing?"}]
    plan = plans.save_plan(tmp_path, {"number": "PL-1001", "hash": plan["hash"], "threads": []})
    assert plan["threads"] == []


def test_deleting_a_plan_moves_it_to_trash_and_retires_its_number(tmp_path):
    first = plans.create_plan(tmp_path, {"title": "Chapter 1 pacing"})
    second = plans.create_plan(tmp_path, {"title": "Rename the ferryman"})
    result = plans.delete_plan(tmp_path, {"number": second["number"], "hash": second["hash"]})
    assert not (tmp_path / "plans" / "PL-1002.md").exists()
    assert (tmp_path / result["trash_path"]).read_text(encoding="utf-8").count("Rename the ferryman")
    assert [c["number"] for c in plans.list_plans(tmp_path)["plans"]] == [first["number"]]
    assert plans.create_plan(tmp_path, {"title": "Next"})["number"] == "PL-1003"
    with pytest.raises(plans.PlanError):
        plans.delete_plan(tmp_path, {"number": "PL-1002"})


def test_deleting_a_changed_plan_asks_for_a_reload(tmp_path):
    plan = plans.create_plan(tmp_path, {"title": "Chapter 1 pacing"})
    plans.add_comment(tmp_path, {"number": plan["number"], "text": "Moved on."})
    with pytest.raises(plans.PlanError, match="changed since"):
        plans.delete_plan(tmp_path, {"number": plan["number"], "hash": plan["hash"]})
    assert (tmp_path / "plans" / "PL-1001.md").exists()


def test_a_plan_covers_scenes_chapters_or_the_whole_book(tmp_path):
    plan = plans.create_plan(tmp_path, {"title": "Scope", "scenes": ["ch01/", "ch02/01.md", "*", "../x", "/abs", "ch01/"]})
    assert plan["scenes"] == ["ch01/", "ch02/01.md", "*"]
    assert plans.get_plan(tmp_path, "PL-1001")["scenes"] == ["ch01/", "ch02/01.md", "*"]


def test_round_trip_keeps_typed_progress_heading_and_marker_lines():
    meta = {"number": "PL-1001", "title": "T", "status": "open", "priority": "P1"}
    description = "Intro\n\n## Progress\n\nmine\n\n[//]: # (plan-comment n=9)\nafter"
    comments = [{"n": 1, "author": "you", "created": "2026-01-01T00:00",
                 "body": "### Plan\nbody\n[//]: # (plan-comment n=2)\ninline [//]: # (plan-comment ok"}]
    _, parsed_description, parsed_comments = plans._parse(plans._render(meta, description, comments))
    assert parsed_description == "Intro\n\n## Progress\n\nmine\n\n[//]: # (plan comment n=9)\nafter"
    assert len(parsed_comments) == 1
    assert parsed_comments[0]["body"] == "### Plan\nbody\n[//]: # (plan comment n=2)\ninline [//]: # (plan-comment ok"


def test_comment_without_generated_heading_keeps_its_first_heading():
    raw = ("---\ntitle: T\n---\n# T\n\n## Progress\n\n[//]: # (plan-comment n=1 author=you)\n"
           "### My own heading\n\ntext\n")
    _, _, comments = plans._parse(raw)
    assert comments[0]["body"] == "### My own heading\n\ntext"


def test_comment_edit_and_delete_refuse_a_comment_changed_since_opened(tmp_path):
    plans.create_plan(tmp_path, {"title": "Pacing"})
    plans.add_comment(tmp_path, {"number": "PL-1001", "text": "First"})
    plans.edit_comment(tmp_path, {"number": "PL-1001", "n": 1, "text": "Tab one", "expected": "First"})
    with pytest.raises(PlanError, match="changed since you opened it"):
        plans.edit_comment(tmp_path, {"number": "PL-1001", "n": 1, "text": "Tab two", "expected": "First"})
    with pytest.raises(PlanError, match="changed since you opened it"):
        plans.delete_comment(tmp_path, {"number": "PL-1001", "n": 1, "expected": "First"})
    plan = plans.delete_comment(tmp_path, {"number": "PL-1001", "n": 1, "expected": "Tab one"})
    assert plan["comments"] == []


def test_cases_deleted_before_the_rename_keep_their_numbers(tmp_path):
    old = tmp_path / ".proseview" / "trash" / "20261222T000000Z-x" / "cases"
    old.mkdir(parents=True)
    (old / "CS-1001.md").write_text("---\nnumber: CS-1001\n---\n", encoding="utf-8")
    assert plans.create_plan(tmp_path, {"title": "Next"})["number"] == "PL-1002"


def test_old_case_comment_markers_still_read(tmp_path):
    plan = plans.create_plan(tmp_path, {"title": "Pacing"})
    plans.add_comment(tmp_path, {"number": plan["number"], "text": "First"})
    path = tmp_path / "plans" / "PL-1001.md"
    path.write_text(path.read_text(encoding="utf-8").replace("(plan-comment", "(case-comment"), encoding="utf-8")
    assert [c["body"] for c in plans.get_plan(tmp_path, "PL-1001")["comments"]] == ["First"]


def _case(root, number, title):
    folder = root / "cases"
    folder.mkdir(exist_ok=True)
    (folder / f"CS-{number}.md").write_text(
        f"---\nnumber: CS-{number}\ntitle: {title}\nstatus: open\n---\n\n# {title}\n\nWhy it matters.\n", encoding="utf-8")


def test_cases_from_before_the_rename_become_plans(tmp_path):
    _case(tmp_path, 1001, "Pacing")
    _case(tmp_path, 1002, "Ending")
    (tmp_path / "plans").mkdir()
    (tmp_path / "plans" / "PL-1001.md").write_text("---\nnumber: PL-1001\ntitle: Kept\n---\n", encoding="utf-8")
    (tmp_path / "plans" / "outline.md").write_text("my own notes", encoding="utf-8")
    found = {p["number"]: (p["title"], p["description"]) for p in plans.list_plans(tmp_path)["plans"]}
    # A number a plan already has is not taken over.
    assert found == {"PL-1001": ("Kept", ""), "PL-1002": ("Ending", "Why it matters."), "PL-1003": ("Pacing", "Why it matters.")}
    assert "number: PL-1003" in (tmp_path / "plans" / "PL-1003.md").read_text(encoding="utf-8")
    assert not (tmp_path / "cases").exists()
    assert (tmp_path / "plans" / "outline.md").read_text(encoding="utf-8") == "my own notes"


def test_a_cases_folder_of_the_writers_own_is_left_alone(tmp_path):
    _case(tmp_path, 1001, "Pacing")
    (tmp_path / "cases" / "murder.md").write_text("notes", encoding="utf-8")
    (tmp_path / "cases" / "CS-1002.md").write_text("no frontmatter", encoding="utf-8")
    assert plans.create_plan(tmp_path, {"title": "Next"})["number"] == "PL-1002"
    assert sorted(p.name for p in (tmp_path / "cases").iterdir()) == ["CS-1002.md", "murder.md"]


def test_plan_types_default_to_revision_and_ideas_have_no_priority(tmp_path):
    plain = plans.create_plan(tmp_path, {"title": "Chapter 3 pacing"})
    idea = plans.create_plan(tmp_path, {"title": "The Hatter met the Queen before", "type": "Idea", "priority": "P0"})
    assert plain["type"] == "revision" and plain["type_label"] == "Revision"
    assert idea["type"] == "idea"
    raw = (tmp_path / "plans" / f"{idea['number']}.md").read_text(encoding="utf-8")
    assert "type: idea\n" in raw and "priority:" not in raw
    with pytest.raises(PlanError):
        plans.create_plan(tmp_path, {"title": "x", "type": "bug"})


def test_a_plan_file_with_no_type_reads_as_a_revision(tmp_path):
    folder = tmp_path / "plans"
    folder.mkdir()
    (folder / "PL-1001.md").write_text("---\nnumber: PL-1001\ntitle: Old plan\nstatus: open\npriority: P2\n---\n# Old plan\n", encoding="utf-8")
    plan = plans.get_plan(tmp_path, "PL-1001")
    assert plan["type"] == "revision" and plan["priority"] == "P2"
    assert plans.list_plans(tmp_path)["plans"][0]["type"] == "revision"


def test_an_idea_becomes_a_revision_with_a_priority(tmp_path):
    idea = plans.create_plan(tmp_path, {"title": "Pay off the key", "type": "idea"})
    done = plans.save_plan(tmp_path, {"number": idea["number"], "hash": idea["hash"], "type": "revision", "priority": "P0"})
    assert done["type"] == "revision" and done["priority"] == "P0"
    raw = (tmp_path / "plans" / f"{idea['number']}.md").read_text(encoding="utf-8")
    assert "type: revision\n" in raw and "priority: P0\n" in raw
    with pytest.raises(PlanError):
        plans.save_plan(tmp_path, {"number": done["number"], "hash": done["hash"], "type": "nope"})


def test_a_plan_edited_with_windows_line_endings_keeps_its_comments(tmp_path):
    plans.create_plan(tmp_path, {"title": "Pacing"})
    plans.add_comment(tmp_path, {"number": "PL-1001", "text": "First"})
    path = tmp_path / "plans" / "PL-1001.md"
    edited = path.read_bytes().replace(b"## Progress", b"Written by hand.\n\n## Progress")
    path.write_bytes(edited.replace(b"\n", b"\r\n"))
    plan = plans.add_comment(tmp_path, {"number": "PL-1001", "text": "Second"})
    assert plan["description"] == "Written by hand."
    assert [c["body"] for c in plan["comments"]] == ["First", "Second"]
    raw = path.read_bytes()
    assert b"\r\n" in raw and b"\n" not in raw.replace(b"\r\n", b"")


def test_parse_and_resolve_comment_mention(tmp_path):
    assert plans.parse_comment_ref("plans/PL-1001.md#comment-3") == ("PL-1001", 3)
    assert plans.parse_comment_ref("plans/pl-42.md#comment-1") == ("PL-42", 1)
    assert plans.parse_comment_ref("plans/PL-1001.md#comment-0") is None
    assert plans.parse_comment_ref("plans/notes.md#comment-1") is None
    assert plans.parse_comment_ref("../plans/PL-1001.md#comment-1") is None

    plans.create_plan(tmp_path, {"title": "Pacing", "description": "Check Act II"})
    plans.add_comment(tmp_path, {"number": "PL-1001", "text": "Cut the detour.\nKeep the jar."})
    plans.add_comment(tmp_path, {"number": "PL-1001", "text": "Agreed.", "agent": "claude"})

    info = plans.resolve_comment_mention(tmp_path, "PL-1001", 1)
    assert info["ref"] == "plans/PL-1001.md#comment-1"
    assert info["title"] == "Pacing"
    assert info["author"] == "you"
    assert info["body"] == "Cut the detour.\nKeep the jar."
    lines = (tmp_path / "plans" / "PL-1001.md").read_text(encoding="utf-8").splitlines()
    chunk = lines[info["start_line"] - 1:info["end_line"]]
    assert chunk[0].startswith("[//]: # (plan-comment n=1 ")
    assert chunk[-1] == "Keep the jar."

    with pytest.raises(PlanError):
        plans.resolve_comment_mention(tmp_path, "PL-1001", 99)
