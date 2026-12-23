from pathlib import Path

from proseview.local_skills import (
    agy_skill_dirs,
    claude_skill_dirs,
    skill_prompt_text,
    skills_list_result,
)


def _skill(root: Path, folder: str, name: str, body: str = "Do the thing.") -> Path:
    path = root / folder / "SKILL.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"---\nname: {name}\ndescription: \"About {name}\"\n---\n\n{body}\n", encoding="utf-8")
    return path


def test_claude_lists_its_own_and_shared_personal_skills(tmp_path):
    home, book = tmp_path / "home", tmp_path / "book"
    _skill(home / ".claude" / "skills", "plain", "plain-english")
    _skill(home / ".codex" / "skills", "plain", "plain-english", body="older copy")
    _skill(home / ".codex" / "skills", "review", "scene-review")
    _skill(home / ".codex" / "skills" / ".system", "hidden", "hidden")
    _skill(book / ".agents" / "skills", "local", "book-skill")

    result = skills_list_result([str(book)], lambda cwd: claude_skill_dirs(cwd, home))
    rows = {row["name"]: row for row in result["data"][0]["skills"]}

    assert result["data"][0]["cwd"] == str(book)
    assert set(rows) == {"plain-english", "scene-review", "book-skill"}
    assert rows["plain-english"]["scope"] == "Claude"
    assert rows["plain-english"]["description"] == "About plain-english"
    assert all(row["enabled"] for row in rows.values())


def test_agy_reads_antigravity_and_shared_folders(tmp_path):
    home, book = tmp_path / "home", tmp_path / "book"
    _skill(home / ".gemini" / "config" / "skills", "a", "agy-only")
    _skill(home / ".agents" / "skills", "b", "shared")

    names = [row["name"] for row in skills_list_result([str(book)], lambda cwd: agy_skill_dirs(cwd, home))["data"][0]["skills"]]

    assert names == ["agy-only", "shared"]


def test_skill_items_become_prompt_text(tmp_path):
    path = _skill(tmp_path / ".claude" / "skills", "plain", "plain-english", body="Lead with the answer.")

    text = skill_prompt_text([
        {"type": "text", "text": "hello"},
        {"type": "skill", "name": "plain-english", "path": str(path)},
        {"type": "skill", "name": "bad", "path": str(tmp_path / "notes.md")},
    ])

    assert "BEGIN SKILL (plain-english)\nLead with the answer.\nEND SKILL" in text
    assert str(path.parent) in text
    assert "bad" not in text
    assert "description" not in text


def test_skill_text_is_read_only_from_skill_folders(tmp_path):
    home, book = tmp_path / "home", tmp_path / "book"
    listed = _skill(home / ".claude" / "skills", "plain", "plain-english", body="LISTED")
    shared = _skill(book / ".agents" / "skills", "local", "book-skill", body="SHARED")
    stray = _skill(book / "manuscript", "notes", "stray", body="STRAY")
    deeper = _skill(home / ".claude" / "skills" / "plain" / "nested", "x", "deep", body="DEEP")
    sneaky = str(home / ".claude" / "skills" / ".." / ".." / "notes" / "SKILL.md")
    _skill(home, "notes", "sneaky", body="SNEAKY")

    def text(path, dirs=None):
        return skill_prompt_text([{"type": "skill", "name": "s", "path": str(path)}], dirs)

    assert "LISTED" in text(listed) and "SHARED" in text(shared)
    for path in (stray, deeper, sneaky, "plain/SKILL.md"):
        assert text(path) == ""
    # Given the agent's own folders, only those count.
    agy = agy_skill_dirs(book, home)
    assert text(listed, agy) == "" and "SHARED" in text(shared, agy)
    assert "LISTED" in text(listed, claude_skill_dirs(book, home))


def test_extra_skills_attach_alongside_the_first():
    from proseview.discuss import _attach_skill_input

    turn_input = [{"type": "text", "text": "hi"}]
    _attach_skill_input(turn_input, {
        "name": "a", "path": "/s/a/SKILL.md",
        "also": [{"name": "b", "path": "/s/b/SKILL.md"}],
    })

    assert turn_input[1:] == [
        {"type": "skill", "name": "a", "path": "/s/a/SKILL.md"},
        {"type": "skill", "name": "b", "path": "/s/b/SKILL.md"},
    ]


def test_validated_skill_checks_every_extra(monkeypatch):
    import pytest

    from proseview.discuss import ContextError, DiscussManager

    manager = DiscussManager.__new__(DiscussManager)
    rows = [{"name": n, "path": f"/s/{n}/SKILL.md"} for n in ("a", "b")]
    monkeypatch.setattr(manager, "list_skills", lambda agent=None: rows, raising=False)

    chosen = manager._validated_skill({**rows[0], "also": [rows[1], rows[0], rows[1]]})
    assert chosen == {**rows[0], "also": [rows[1]]}
    with pytest.raises(ContextError):
        manager._validated_skill({**rows[0], "also": [{"name": "b", "path": "/elsewhere"}]})
