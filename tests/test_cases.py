import pytest

from proseview import cases
from proseview.cases import CaseError


def test_create_assigns_increasing_numbers(tmp_path):
    first = cases.create_case(tmp_path, {"title": "Chapter 3 pacing", "priority": "p0"})
    second = cases.create_case(tmp_path, {"title": "Mara's arc"})
    assert first["number"] == "CS-1001"
    assert first["priority"] == "P0" and first["priority_label"] == "High"
    assert second["number"] == "CS-1002" and second["priority"] == "P1"
    assert (tmp_path / "cases" / "CS-1001.md").is_file()


def test_file_is_readable_markdown(tmp_path):
    cases.create_case(tmp_path, {"title": "Chapter 3 pacing", "description": "Tighten the middle.",
                                 "scenes": ["manuscript/03/02.md", "../escape.md", "manuscript/03/02.md"]})
    raw = (tmp_path / "cases" / "CS-1001.md").read_text()
    assert raw.startswith("---\nnumber: CS-1001\ntitle: Chapter 3 pacing\n")
    assert "\n# Chapter 3 pacing\n\nTighten the middle.\n\n## Progress\n" in raw
    case = cases.get_case(tmp_path, "cs-1001")
    assert case["scenes"] == ["manuscript/03/02.md"]
    assert case["description"] == "Tighten the middle."


def test_comments_round_trip_with_headings_in_agent_text(tmp_path):
    cases.create_case(tmp_path, {"title": "Pacing"})
    cases.add_comment(tmp_path, {"number": "CS-1001", "text": "Cut the haggling."})
    reply = "## Suggestion\n\n### Move the glance\n\nEarlier is better (really).\n\n[//]: # (case-comment n=9)"
    case = cases.add_comment(tmp_path, {"number": "CS-1001", "text": reply, "agent": "claude", "model": "m1 (fast)",
                                        "source": "thread 1"})
    assert [c["n"] for c in case["comments"]] == [1, 2]
    first, second = case["comments"]
    assert first["author"] == "you" and first["body"] == "Cut the haggling."
    assert second["author"] == "agent" and second["agent"] == "claude" and second["model"] == "m1 (fast)" and second["source"] == "thread 1"
    assert second["body"].startswith("## Suggestion\n\n### Move the glance")
    assert "case-comment" not in second["body"]
    raw = (tmp_path / "cases" / "CS-1001.md").read_text()
    assert "### 2 · Claude · " in raw
    assert "\n[//]: # (case-comment n=2 author=agent created=" in raw


def test_deleted_comment_number_is_not_reused(tmp_path):
    cases.create_case(tmp_path, {"title": "Pacing"})
    for text in ("one", "two"):
        cases.add_comment(tmp_path, {"number": "CS-1001", "text": text})
    cases.delete_comment(tmp_path, {"number": "CS-1001", "n": 2})
    case = cases.add_comment(tmp_path, {"number": "CS-1001", "text": "three"})
    assert [c["n"] for c in case["comments"]] == [1, 3]


def test_edit_comment(tmp_path):
    cases.create_case(tmp_path, {"title": "Pacing"})
    cases.add_comment(tmp_path, {"number": "CS-1001", "text": "draft"})
    case = cases.edit_comment(tmp_path, {"number": "CS-1001", "n": 1, "text": "final"})
    assert case["comments"][0]["body"] == "final" and case["comments"][0]["updated"]
    with pytest.raises(CaseError):
        cases.edit_comment(tmp_path, {"number": "CS-1001", "n": 7, "text": "x"})


def test_save_refuses_stale_hash_and_validates(tmp_path):
    case = cases.create_case(tmp_path, {"title": "Pacing"})
    saved = cases.save_case(tmp_path, {"number": "CS-1001", "hash": case["hash"], "status": "closed",
                                       "priority": "P2", "resolution": "Done.", "title": "Pacing pass"})
    assert saved["status"] == "closed" and saved["priority"] == "P2" and saved["resolution"] == "Done."
    assert "\n# Pacing pass\n" in (tmp_path / "cases" / "CS-1001.md").read_text()
    with pytest.raises(CaseError, match="changed"):
        cases.save_case(tmp_path, {"number": "CS-1001", "hash": case["hash"], "title": "x"})
    with pytest.raises(CaseError):
        cases.save_case(tmp_path, {"number": "CS-1001", "hash": saved["hash"], "priority": "P9"})


def test_hand_edits_survive(tmp_path):
    cases.create_case(tmp_path, {"title": "Pacing"})
    cases.add_comment(tmp_path, {"number": "CS-1001", "text": "note"})
    path = tmp_path / "cases" / "CS-1001.md"
    path.write_text(path.read_text().replace("## Progress", "More context, written by hand.\n\n## Progress"))
    case = cases.add_comment(tmp_path, {"number": "CS-1001", "text": "next"})
    assert case["description"] == "More context, written by hand."
    assert [c["body"] for c in case["comments"]] == ["note", "next"]


def test_list_sorts_by_update_and_reports_broken_files(tmp_path):
    cases.create_case(tmp_path, {"title": "Old"})
    cases.create_case(tmp_path, {"title": "New"})
    cases.add_comment(tmp_path, {"number": "CS-1001", "text": "bump keyword"})
    (tmp_path / "cases" / "CS-1003.md").write_text("no frontmatter")
    (tmp_path / "cases" / "notes.md").write_text("ignored")
    result = cases.list_cases(tmp_path)
    numbers = [c["number"] for c in result["cases"]]
    assert set(numbers) == {"CS-1001", "CS-1002"}
    assert "bump keyword" in next(c for c in result["cases"] if c["number"] == "CS-1001")["search_text"]
    assert result["errors"] == [{"path": "cases/CS-1003.md", "error": "This case file has no frontmatter"}]
    # A broken file still holds its number.
    assert cases.create_case(tmp_path, {"title": "Next"})["number"] == "CS-1004"


def test_invalid_references(tmp_path):
    for bad in ("", "CS-", "../x", "CS-12/../../x"):
        with pytest.raises(CaseError):
            cases.get_case(tmp_path, bad)
    with pytest.raises(CaseError, match="not found"):
        cases.get_case(tmp_path, "CS-1001")
    with pytest.raises(CaseError):
        cases.create_case(tmp_path, {"title": "  "})


def test_kept_reply_links_its_conversation_once(tmp_path):
    cases.create_case(tmp_path, {"title": "Pacing"})
    for text in ("one", "two"):
        case = cases.add_comment(tmp_path, {"number": "CS-1001", "text": text, "agent": "Codex",
                                            "source": "t-1", "thread_title": "  How is the   pacing? "})
    assert case["threads"] == [{"agent": "codex", "thread_id": "t-1", "title": "How is the pacing?"}]
    case = cases.save_case(tmp_path, {"number": "CS-1001", "hash": case["hash"], "threads": []})
    assert case["threads"] == []


def test_deleting_a_case_moves_it_to_trash_and_retires_its_number(tmp_path):
    first = cases.create_case(tmp_path, {"title": "Chapter 1 pacing"})
    second = cases.create_case(tmp_path, {"title": "Rename the ferryman"})
    result = cases.delete_case(tmp_path, {"number": second["number"], "hash": second["hash"]})
    assert not (tmp_path / "cases" / "CS-1002.md").exists()
    assert (tmp_path / result["trash_path"]).read_text(encoding="utf-8").count("Rename the ferryman")
    assert [c["number"] for c in cases.list_cases(tmp_path)["cases"]] == [first["number"]]
    assert cases.create_case(tmp_path, {"title": "Next"})["number"] == "CS-1003"
    with pytest.raises(cases.CaseError):
        cases.delete_case(tmp_path, {"number": "CS-1002"})


def test_deleting_a_changed_case_asks_for_a_reload(tmp_path):
    case = cases.create_case(tmp_path, {"title": "Chapter 1 pacing"})
    cases.add_comment(tmp_path, {"number": case["number"], "text": "Moved on."})
    with pytest.raises(cases.CaseError, match="changed since"):
        cases.delete_case(tmp_path, {"number": case["number"], "hash": case["hash"]})
    assert (tmp_path / "cases" / "CS-1001.md").exists()


def test_a_case_covers_scenes_chapters_or_the_whole_book(tmp_path):
    case = cases.create_case(tmp_path, {"title": "Scope", "scenes": ["ch01/", "ch02/01.md", "*", "../x", "/abs", "ch01/"]})
    assert case["scenes"] == ["ch01/", "ch02/01.md", "*"]
    assert cases.get_case(tmp_path, "CS-1001")["scenes"] == ["ch01/", "ch02/01.md", "*"]


def test_round_trip_keeps_typed_progress_heading_and_marker_lines():
    meta = {"number": "CS-1001", "title": "T", "status": "open", "priority": "P1"}
    description = "Intro\n\n## Progress\n\nmine\n\n[//]: # (case-comment n=9)\nafter"
    comments = [{"n": 1, "author": "you", "created": "2026-01-01T00:00",
                 "body": "### Plan\nbody\n[//]: # (case-comment n=2)\ninline [//]: # (case-comment ok"}]
    _, parsed_description, parsed_comments = cases._parse(cases._render(meta, description, comments))
    assert parsed_description == "Intro\n\n## Progress\n\nmine\n\n[//]: # (case comment n=9)\nafter"
    assert len(parsed_comments) == 1
    assert parsed_comments[0]["body"] == "### Plan\nbody\n[//]: # (case comment n=2)\ninline [//]: # (case-comment ok"


def test_comment_without_generated_heading_keeps_its_first_heading():
    raw = ("---\ntitle: T\n---\n# T\n\n## Progress\n\n[//]: # (case-comment n=1 author=you)\n"
           "### My own heading\n\ntext\n")
    _, _, comments = cases._parse(raw)
    assert comments[0]["body"] == "### My own heading\n\ntext"


def test_comment_edit_and_delete_refuse_a_comment_changed_since_opened(tmp_path):
    cases.create_case(tmp_path, {"title": "Pacing"})
    cases.add_comment(tmp_path, {"number": "CS-1001", "text": "First"})
    cases.edit_comment(tmp_path, {"number": "CS-1001", "n": 1, "text": "Tab one", "expected": "First"})
    with pytest.raises(CaseError, match="changed since you opened it"):
        cases.edit_comment(tmp_path, {"number": "CS-1001", "n": 1, "text": "Tab two", "expected": "First"})
    with pytest.raises(CaseError, match="changed since you opened it"):
        cases.delete_comment(tmp_path, {"number": "CS-1001", "n": 1, "expected": "First"})
    case = cases.delete_comment(tmp_path, {"number": "CS-1001", "n": 1, "expected": "Tab one"})
    assert case["comments"] == []
