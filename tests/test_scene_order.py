"""New scene after this: renumbering a chapter folder (proseview.scene_order)."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from proseview import browser
from proseview.beatmap import beatmap_cache_path
from proseview.config import Config
from proseview.discuss import DiscussStateStore
from proseview.reentry import reentry_cache_path
from proseview.scene_order import (
    Conflict, NeedsNumbering, apply_insert, carry_renames, plan_insert, preview_insert, undo_insert,
)


def _scene(path: Path, fm: str, body: str = "Some prose.\n") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"---\n{fm}\n---\n\n{body}", encoding="utf-8")


def _names(root: Path, chapter: str = "ch08") -> list[str]:
    return sorted(p.name for p in (root / "manuscript" / chapter).iterdir())


@pytest.fixture
def root(tmp_path: Path) -> Path:
    ch = tmp_path / "manuscript" / "ch08"
    _scene(ch / "01-arrival.md", "scene: 1\ntitle: Arrival")
    _scene(ch / "02-the-market.md", "scene: 2\ntitle: The Market")
    _scene(ch / "03-shadis-friends.md", "scene: 3\ntitle: Shadi's Friends")
    _scene(ch / "04-the-letter.md", "scene: 4\ntitle: The Letter")
    _scene(ch / "05-night.md", "scene: 5\ntitle: Night", "See [[04-the-letter]] again.\n")
    _scene(tmp_path / "manuscript" / "ch09" / "01-dawn.md", "title: Dawn", "After [[05-night]].\n")
    return tmp_path


def _renames(plan) -> list[tuple[str, str]]:
    return [(o.name, n.name) for o, n in plan["renames"]]


# ── the planner ─────────────────────────────────────────────────────────────


def test_numbered_chapter_shifts_only_later_scenes(root: Path):
    plan = plan_insert(root, Config.load(root), "ch08/03-shadis-friends.md", "The Feast")
    assert plan["new_file"].name == "04-the-feast.md"
    assert _renames(plan) == [("04-the-letter.md", "05-the-letter.md"), ("05-night.md", "06-night.md")]
    assert {p.name: n for p, n in plan["scene_fix"].items()} == {"04-the-letter.md": (4, 5), "05-night.md": (5, 6)}


def test_a_gap_absorbs_the_shift(root: Path):
    ch = root / "manuscript" / "ch08"
    (ch / "05-night.md").rename(ch / "07-night.md")
    plan = plan_insert(root, Config.load(root), "ch08/03-shadis-friends.md", "The Feast")
    assert _renames(plan) == [("04-the-letter.md", "05-the-letter.md")]
    plan = plan_insert(root, Config.load(root), "ch08/04-the-letter.md", "Feast")
    assert _renames(plan) == [] and plan["new_file"].name == "05-feast.md"


def test_padding_keeps_each_files_width(tmp_path: Path):
    ch = tmp_path / "manuscript" / "ch01"
    for n in range(8, 11):
        _scene(ch / f"{n}-s{n}.md", f"title: S{n}")
    cfg = Config.load(tmp_path)
    (tmp_path / ".proseview.yaml").write_text("natural_sort: true\n", encoding="utf-8")
    cfg = Config.load(tmp_path)
    plan = plan_insert(tmp_path, cfg, "ch01/8-s8.md", "New")
    assert plan["new_file"].name == "9-new.md"
    assert _renames(plan) == [("9-s9.md", "10-s9.md"), ("10-s10.md", "11-s10.md")]


def test_mixed_chapter_leaves_unnumbered_files_alone(root: Path):
    _scene(root / "manuscript" / "ch08" / "epilogue.md", "title: Epilogue")
    plan = plan_insert(root, Config.load(root), "ch08/05-night.md", "Late")
    assert plan["new_file"].name == "06-late.md" and plan["renames"] == []


def test_unnumbered_scene_needs_numbering_first(root: Path):
    _scene(root / "manuscript" / "ch08" / "epilogue.md", "title: Epilogue")
    cfg = Config.load(root)
    with pytest.raises(NeedsNumbering, match="ch08 has unnumbered scenes, so a scene can't go after epilogue.md"):
        plan_insert(root, cfg, "ch08/epilogue.md", "Coda")
    plan = plan_insert(root, cfg, "ch08/epilogue.md", "Coda", number_chapter=True)
    assert _renames(plan) == [("epilogue.md", "06-epilogue.md")]
    assert plan["new_file"].name == "07-coda.md"


def test_numbering_a_chapter_renames_in_current_order(tmp_path: Path):
    ch = tmp_path / "manuscript" / "ch02"
    _scene(ch / "03-start.md", "title: Start")
    _scene(ch / "07-middle.md", "title: Middle")
    _scene(ch / "end.md", "title: End")
    plan = plan_insert(tmp_path, Config.load(tmp_path), "ch02/03-start.md", "Two", number_chapter=True)
    assert _renames(plan) == [("03-start.md", "01-start.md"), ("07-middle.md", "03-middle.md"), ("end.md", "04-end.md")]
    assert plan["new_file"].name == "02-two.md"


def test_collision_with_a_file_outside_the_spine_is_refused(root: Path):
    (root / "manuscript" / "ch08" / "06-night.md").mkdir()  # a folder in the way
    with pytest.raises(FileExistsError, match="06-night.md already exists"):
        plan_insert(root, Config.load(root), "ch08/03-shadis-friends.md", "The Feast")


def test_new_name_equal_to_a_moving_file_is_fine(root: Path):
    plan = plan_insert(root, Config.load(root), "ch08/03-shadis-friends.md", "The Letter")
    assert plan["new_file"].name == "04-the-letter.md"
    apply_insert(root, Config.load(root), "ch08/03-shadis-friends.md", "The Letter")
    assert "05-the-letter.md" in _names(root) and "04-the-letter.md" in _names(root)


# ── apply, links, mentions, undo ────────────────────────────────────────────


def test_apply_renames_rewrites_links_and_mentions_and_undo_restores(root: Path):
    notes = root / "story-bible" / "notes.md"
    notes.parent.mkdir()
    notes.write_text("The letter scene is ch08/04-the-letter.md; ch09/04-the-letter.md is not it.\n", encoding="utf-8")
    cfg = Config.load(root)
    plans = root / "plans"
    plans.mkdir()
    (plans / "PL-1.md").write_text("---\nnumber: PL-1\nscenes:\n- ch08/05-night.md\n---\n# Plan\n", encoding="utf-8")
    before = {p: p.read_bytes() for p in root.rglob("*.md")}
    preview = preview_insert(root, cfg, "ch08/03-shadis-friends.md", "The Feast")
    # One checkbox covers wikilinks, plans' scene lists and plain mentions.
    assert {m["path"]: m["count"] for m in preview["mentions"]} == {
        "manuscript/ch08/05-night.md": 1, "manuscript/ch09/01-dawn.md": 1,
        "plans/PL-1.md": 1, "story-bible/notes.md": 1}
    result = apply_insert(root, cfg, "ch08/03-shadis-friends.md", "The Feast",
                          expected_hashes=preview["expected_hashes"], mentions=[m["path"] for m in preview["mentions"]])
    assert "- ch08/06-night.md" in (plans / "PL-1.md").read_text(encoding="utf-8")
    assert _names(root) == ["01-arrival.md", "02-the-market.md", "03-shadis-friends.md",
                            "04-the-feast.md", "05-the-letter.md", "06-night.md"]
    night = (root / "manuscript" / "ch08" / "06-night.md").read_text(encoding="utf-8")
    assert "scene: 6" in night and "[[05-the-letter]]" in night
    assert "[[06-night]]" in (root / "manuscript" / "ch09" / "01-dawn.md").read_text(encoding="utf-8")
    assert notes.read_text(encoding="utf-8") == (
        "The letter scene is ch08/05-the-letter.md; ch09/04-the-letter.md is not it.\n")

    undo_insert(root, cfg, result["undo_id"])
    after = {p: p.read_bytes() for p in root.rglob("*.md")}
    assert after == before


def test_unchecked_leaves_the_writers_text_but_updates_scene_numbers(root: Path):
    notes = root / "notes.md"
    notes.write_text("See 05-night.md.\n", encoding="utf-8")
    cfg = Config.load(root)
    preview = preview_insert(root, cfg, "ch08/03-shadis-friends.md", "Feast")
    apply_insert(root, cfg, "ch08/03-shadis-friends.md", "Feast", expected_hashes=preview["expected_hashes"], mentions=[])
    assert notes.read_text(encoding="utf-8") == "See 05-night.md.\n"
    night = (root / "manuscript" / "ch08" / "06-night.md").read_text(encoding="utf-8")
    assert "[[04-the-letter]]" in night and "scene: 6" in night
    assert "[[05-night]]" in (root / "manuscript" / "ch09" / "01-dawn.md").read_text(encoding="utf-8")


def test_change_since_preview_is_refused(root: Path):
    cfg = Config.load(root)
    preview = preview_insert(root, cfg, "ch08/03-shadis-friends.md", "Feast")
    (root / "manuscript" / "ch08" / "04-the-letter.md").write_text("---\ntitle: Edited\n---\n", encoding="utf-8")
    with pytest.raises(Conflict, match="04-the-letter.md changed since the preview"):
        apply_insert(root, cfg, "ch08/03-shadis-friends.md", "Feast", expected_hashes=preview["expected_hashes"])
    assert _names(root)[3] == "04-the-letter.md"


def test_undo_refuses_after_the_new_scene_was_edited(root: Path):
    cfg = Config.load(root)
    result = apply_insert(root, cfg, "ch08/03-shadis-friends.md", "Feast")
    (root / result["path"]).write_text("Words.\n", encoding="utf-8")
    with pytest.raises(Conflict, match="was edited"):
        undo_insert(root, cfg, result["undo_id"])


# ── carrying per-scene data ─────────────────────────────────────────────────


def test_carry_renames_moves_every_store(tmp_path: Path):
    root = tmp_path
    ch = root / "manuscript" / "ch01"
    _scene(ch / "02-b.md", "title: B")
    _scene(ch / "03-c.md", "title: C")
    state = root / ".proseview"
    state.mkdir()
    (state / "setup_links.json").write_text(json.dumps({
        "schema_version": 1, "scenes": {"ch01/02-b.md": {"x": 1}, "ch01/03-c.md": {"x": 2}},
        "links": [{"setup": {"path": "ch01/02-b.md"}, "payoff": {"path": "ch01/03-c.md"}}],
    }), encoding="utf-8")
    (state / "arcs.json").write_text(json.dumps({"arcs": [{"scenes": {"ch01/02-b.md": {"value": 3}}}]}), encoding="utf-8")
    for rel in ("ch01/02-b.md", "ch01/03-c.md"):
        for cache in (beatmap_cache_path(root, rel), reentry_cache_path(root, rel)):
            cache.parent.mkdir(parents=True, exist_ok=True)
            cache.write_text(json.dumps({"scene_path": rel}), encoding="utf-8")
    plans = root / "plans"
    plans.mkdir()
    (plans / "PL-1.md").write_text("---\nnumber: PL-1\nscenes:\n- ch01/02-b.md\n- 'ch01/03-c.md'\n---\n# Plan\n\nch01/02-b.md stays in prose.\n",
                                   encoding="utf-8")
    store = DiscussStateStore(root, path=tmp_path / "discuss.json")
    key = hashlib.sha256(str(root.resolve()).encode("utf-8")).hexdigest()
    (tmp_path / "discuss.json").write_text(json.dumps({"version": 1, "repositories": {key: {"claude": {"threads": [
        {"thread_id": "t", "documents": [{"kind": "scene", "path": "ch01/02-b.md"}]}],
        "legacy_active": {"scene:ch01/03-c.md": "t"}}}}}), encoding="utf-8")

    pairs = [("manuscript/ch01/02-b.md", "manuscript/ch01/03-b.md"), ("manuscript/ch01/03-c.md", "manuscript/ch01/04-c.md")]
    counts = carry_renames(root, Config.load(root), pairs, discuss_state=store, dry_run=True)
    assert counts == {"links": 2, "arcs": 1, "beatmaps": 2, "reentry": 2, "plans": 1, "chats": 2}
    assert json.loads((state / "arcs.json").read_text())["arcs"][0]["scenes"] == {"ch01/02-b.md": {"value": 3}}

    carry_renames(root, Config.load(root), pairs, discuss_state=store)
    links = json.loads((state / "setup_links.json").read_text())
    assert links["scenes"] == {"ch01/03-b.md": {"x": 1}, "ch01/04-c.md": {"x": 2}}
    assert links["links"][0] == {"setup": {"path": "ch01/03-b.md"}, "payoff": {"path": "ch01/04-c.md"}}
    assert json.loads((state / "arcs.json").read_text())["arcs"][0]["scenes"] == {"ch01/03-b.md": {"value": 3}}
    assert json.loads(beatmap_cache_path(root, "ch01/04-c.md").read_text()) == {"scene_path": "ch01/04-c.md"}
    assert json.loads(beatmap_cache_path(root, "ch01/03-b.md").read_text()) == {"scene_path": "ch01/03-b.md"}
    assert not beatmap_cache_path(root, "ch01/02-b.md").exists()
    assert json.loads(reentry_cache_path(root, "ch01/04-c.md").read_text()) == {"scene_path": "ch01/04-c.md"}
    plan = (plans / "PL-1.md").read_text(encoding="utf-8")
    assert "- ch01/03-b.md\n- 'ch01/04-c.md'" in plan and "ch01/02-b.md stays in prose." in plan
    chats = json.loads((tmp_path / "discuss.json").read_text())["repositories"][key]["claude"]
    assert chats["threads"][0]["documents"] == [{"kind": "scene", "path": "ch01/03-b.md"}]
    assert chats["legacy_active"] == {"scene:ch01/04-c.md": "t"}


# ── the endpoints ───────────────────────────────────────────────────────────


@pytest.fixture
def served(root: Path, monkeypatch):
    monkeypatch.setattr(browser, "ROOT", root)
    monkeypatch.setattr(browser, "_handler_class", None)
    monkeypatch.setattr(browser, "_cache", {"html": None, "analysis": None})
    monkeypatch.setattr(browser, "_events", [])

    def post(path: str, body: dict) -> tuple[int, dict]:
        reply = browser.request("POST", path, json.dumps(body).encode("utf-8"), {
            "Content-Type": "application/json", "X-Proseview-Session": browser.SESSION, "Origin": "https://example.org"})
        return reply["status"], json.loads(reply["body"])
    return post


def test_endpoints_preview_apply_and_undo(root: Path, served):
    status, preview = served("/api/scenes/insert/preview", {"after": "ch08/03-shadis-friends.md", "title": "Feast"})
    assert status == 200, preview
    assert preview["new_path"] == "manuscript/ch08/04-feast.md"
    assert [r["to"] for r in preview["renames"]] == ["manuscript/ch08/05-the-letter.md", "manuscript/ch08/06-night.md"]
    assert preview["rows"] == [
        {"kind": "same", "name": "01-arrival.md", "title": "Arrival"},
        {"kind": "same", "name": "02-the-market.md", "title": "The Market"},
        {"kind": "after", "from": "03-shadis-friends.md", "name": "03-shadis-friends.md", "title": "Shadi's Friends"},
        {"kind": "new", "name": "04-feast.md", "title": "Feast"},
        {"kind": "rename", "from": "04-the-letter.md", "name": "05-the-letter.md", "scene": [4, 5], "title": "The Letter"},
        {"kind": "rename", "from": "05-night.md", "name": "06-night.md", "scene": [5, 6], "title": "Night"},
    ]
    status, result = served("/api/scenes/insert", {"after": "ch08/03-shadis-friends.md", "title": "Feast",
                                                    "expected_hashes": preview["expected_hashes"], "mentions": []})
    assert status == 201, result
    assert result["scene_path"] == "ch08/04-feast.md" and result["renamed"] == 2 and result["updated"] == 0
    status, again = served("/api/scenes/insert", {"after": "ch08/03-shadis-friends.md", "title": "Feast",
                                                   "expected_hashes": preview["expected_hashes"]})
    assert status == 409, again
    status, undone = served("/api/scenes/insert/undo", {"undo_id": result["undo_id"]})
    assert status == 200, undone
    assert _names(root)[3:] == ["04-the-letter.md", "05-night.md"]


def test_preview_reports_an_unnumbered_scene(root: Path, served):
    _scene(root / "manuscript" / "ch08" / "epilogue.md", "title: Epilogue")
    status, preview = served("/api/scenes/insert/preview", {"after": "ch08/epilogue.md", "title": "Coda"})
    assert status == 200 and preview["needs_numbering"] is True
    assert preview["message"] == "ch08 has unnumbered scenes, so a scene can't go after epilogue.md."
    status, preview = served("/api/scenes/insert/preview", {"after": "ch08/epilogue.md", "title": "Coda",
                                                            "number_chapter": True})
    assert status == 200 and preview["new_path"] == "manuscript/ch08/07-coda.md"


def test_sidebar_rename_carries_scene_data(root: Path, served):
    state = root / ".proseview"
    state.mkdir()
    (state / "arcs.json").write_text(json.dumps({"arcs": [{"scenes": {"ch08/05-night.md": {"value": 1}}}]}),
                                     encoding="utf-8")
    status, body = served("/api/files/rename", {"path": "manuscript/ch08/05-night.md", "name": "05-dark.md"})
    assert status == 200, body
    assert json.loads((state / "arcs.json").read_text())["arcs"][0]["scenes"] == {"ch08/05-dark.md": {"value": 1}}


# ── rename and delete dialogs ───────────────────────────────────────────────


def _plan_file(root: Path, scenes: list[str], body: str = "") -> Path:
    plan = root / "plans" / "PL-1.md"
    plan.parent.mkdir(exist_ok=True)
    plan.write_text("---\ntitle: Plan\nscenes:\n" + "".join(f"  - {s}\n" for s in scenes) + "---\n\n" + body,
                    encoding="utf-8")
    return plan


def test_rename_dialog_changes_only_ticked_files_and_undoes(root: Path, served):
    plan = _plan_file(root, ["ch08/04-the-letter.md"], "Read 04-the-letter first.\n")
    notes = root / "notes.md"
    notes.write_text("Also [[04-the-letter]].\n", encoding="utf-8")
    state = root / ".proseview"
    state.mkdir()
    (state / "arcs.json").write_text(json.dumps({"x": {"ch08/04-the-letter.md": 1}}), encoding="utf-8")
    status, preview = served("/api/files/rename/preview", {"path": "manuscript/ch08/04-the-letter.md", "name": "04-the-note"})
    assert status == 200, preview
    assert preview["rows"] == [{"kind": "rename", "from": "04-the-letter.md", "name": "04-the-note.md", "scene": None,
                                "title": "The Letter"}]
    counts = {m["path"]: m["count"] for m in preview["mentions"]}
    assert counts == {"manuscript/ch08/05-night.md": 1, "notes.md": 1, "plans/PL-1.md": 2}
    status, result = served("/api/files/rename", {"path": "manuscript/ch08/04-the-letter.md", "name": "04-the-note",
                                                  "expected_hashes": preview["expected_hashes"],
                                                  "mentions": ["plans/PL-1.md", "manuscript/ch08/05-night.md"]})
    assert status == 200, result
    assert result["path"] == "manuscript/ch08/04-the-note.md" and result["updated"] == 2 and result["undo_id"]
    assert "ch08/04-the-note.md" in plan.read_text() and "Read 04-the-note first." in plan.read_text()
    assert notes.read_text() == "Also [[04-the-letter]].\n"
    assert json.loads((state / "arcs.json").read_text()) == {"x": {"ch08/04-the-note.md": 1}}
    status, _ = served("/api/scenes/insert/undo", {"undo_id": result["undo_id"]})
    assert status == 200
    assert (root / "manuscript/ch08/04-the-letter.md").is_file()
    assert "ch08/04-the-letter.md" in plan.read_text()
    assert json.loads((state / "arcs.json").read_text()) == {"x": {"ch08/04-the-letter.md": 1}}


def test_folder_rename_dialog_lists_outside_files_and_undoes(root: Path, served):
    plan = _plan_file(root, ["ch08/04-the-letter.md"], "Draft in manuscript/ch08/05-night.md.\n")
    notes = root / "notes.md"
    notes.write_text("Also [[ch08/04-the-letter]] and ch08 itself.\n", encoding="utf-8")
    state = root / ".proseview"
    state.mkdir()
    (state / "arcs.json").write_text(json.dumps({"x": {"ch08/04-the-letter.md": 1}}), encoding="utf-8")
    status, preview = served("/api/files/rename/preview", {"path": "manuscript/ch08", "name": "ch08-market"})
    assert status == 200, preview
    assert preview["rows"] == [{"kind": "rename", "from": "ch08/", "name": "ch08-market/", "folder": True,
                                "title": "ch08/ \u2192 ch08-market/", "note": "5 files inside"}]
    counts = {m["path"]: m["count"] for m in preview["mentions"]}
    # 05-night.md links [[04-the-letter]] by name, inside the folder: unchanged.
    assert counts == {"notes.md": 1, "plans/PL-1.md": 2}
    status, result = served("/api/files/rename", {"path": "manuscript/ch08", "name": "ch08-market",
                                                  "expected_hashes": preview["expected_hashes"],
                                                  "mentions": ["plans/PL-1.md"]})
    assert status == 200, result
    assert result["kind"] == "folder" and result["path"] == "manuscript/ch08-market" and result["updated"] == 1
    assert "- ch08-market/04-the-letter.md" in plan.read_text()
    assert "manuscript/ch08-market/05-night.md" in plan.read_text()
    assert notes.read_text() == "Also [[ch08/04-the-letter]] and ch08 itself.\n"
    assert json.loads((state / "arcs.json").read_text()) == {"x": {"ch08-market/04-the-letter.md": 1}}
    status, _ = served("/api/scenes/insert/undo", {"undo_id": result["undo_id"]})
    assert status == 200
    assert (root / "manuscript/ch08/04-the-letter.md").is_file() and not (root / "manuscript/ch08-market").exists()
    assert "- ch08/04-the-letter.md" in plan.read_text()
    assert json.loads((state / "arcs.json").read_text()) == {"x": {"ch08/04-the-letter.md": 1}}


def test_rename_updates_the_scene_number_when_the_prefix_changes(root: Path, served):
    status, preview = served("/api/files/rename/preview", {"path": "manuscript/ch08/05-night.md", "name": "07-night.md"})
    assert preview["rows"][0]["scene"] == [5, 7]
    status, result = served("/api/files/rename", {"path": "manuscript/ch08/05-night.md", "name": "07-night.md",
                                                  "expected_hashes": preview["expected_hashes"], "mentions": []})
    assert status == 200, result
    assert "scene: 7" in (root / "manuscript/ch08/07-night.md").read_text()
    assert (root / "manuscript/ch09/01-dawn.md").read_text().endswith("After [[05-night]].\n")


def test_a_plain_word_name_is_a_mention_only_with_md(tmp_path: Path):
    from proseview.scene_order import preview_rename

    (tmp_path / "manuscript" / "ch01").mkdir(parents=True)
    _scene(tmp_path / "manuscript" / "ch01" / "epilogue.md", "title: Epilogue")
    (tmp_path / "notes.md").write_text("The epilogue is short. See epilogue.md.\n", encoding="utf-8")
    preview = preview_rename(tmp_path, Config.load(tmp_path), "manuscript/ch01/epilogue.md", "coda")
    assert [(m["path"], m["count"]) for m in preview["mentions"]] == [("notes.md", 1)]


def test_delete_dialog_removes_ticked_references_closes_the_gap_and_undoes(root: Path, served):
    plan = _plan_file(root, ["ch08/04-the-letter.md", "ch08/05-night.md"])
    other = root / "other.md"
    other.write_text("See [[04-the-letter|the letter]] and 04-the-letter.\n", encoding="utf-8")
    status, preview = served("/api/files/delete/preview", {"path": "manuscript/ch08/04-the-letter.md"})
    assert status == 200, preview
    assert preview["can_close_gap"] is True and preview["close_gap"] is False
    assert [r["kind"] for r in preview["rows"]] == ["same", "same", "same", "deleted", "same"]
    refs = {r["path"]: (r["removable"], r["plain"]) for r in preview["refs"]}
    assert refs == {"manuscript/ch08/05-night.md": (1, 0), "other.md": (1, 1), "plans/PL-1.md": (1, 0)}
    status, preview = served("/api/files/delete/preview", {"path": "manuscript/ch08/04-the-letter.md", "close_gap": True})
    assert preview["rows"][-1] == {"kind": "rename", "from": "05-night.md", "name": "04-night.md", "scene": [5, 4],
                                   "title": "Night"}
    assert {m["path"] for m in preview["mentions"]} == {"manuscript/ch09/01-dawn.md", "plans/PL-1.md"}
    status, result = served("/api/files/delete", {
        "path": "manuscript/ch08/04-the-letter.md", "dialog": True, "close_gap": True,
        "expected_hashes": preview["expected_hashes"], "remove_refs": ["other.md", "plans/PL-1.md"],
        "mentions": ["manuscript/ch09/01-dawn.md", "plans/PL-1.md"]})
    assert status == 200, result
    assert _names(root) == ["01-arrival.md", "02-the-market.md", "03-shadis-friends.md", "04-night.md"]
    assert other.read_text() == "See the letter and 04-the-letter.\n"
    assert "04-the-letter" not in plan.read_text() and "ch08/04-night.md" in plan.read_text()
    assert "[[04-night]]" in (root / "manuscript/ch09/01-dawn.md").read_text()
    assert "scene: 4" in (root / "manuscript/ch08/04-night.md").read_text()
    status, _ = served("/api/scenes/insert/undo", {"undo_id": result["undo_id"]})
    assert status == 200
    assert _names(root)[3:] == ["04-the-letter.md", "05-night.md"]
    assert other.read_text() == "See [[04-the-letter|the letter]] and 04-the-letter.\n"
    assert "ch08/04-the-letter.md" in plan.read_text()


def test_delete_dialog_unticked_leaves_every_file(root: Path, served):
    status, preview = served("/api/files/delete/preview", {"path": "manuscript/ch08/04-the-letter.md"})
    before = (root / "manuscript/ch08/05-night.md").read_text()
    status, result = served("/api/files/delete", {"path": "manuscript/ch08/04-the-letter.md", "dialog": True,
                                                  "expected_hashes": preview["expected_hashes"]})
    assert status == 200 and result["trash_path"].startswith(".proseview/trash/")
    assert (root / "manuscript/ch08/05-night.md").read_text() == before


# ── a chosen number and a template ──────────────────────────────────────────


def test_a_chosen_number_places_the_scene_there(root: Path):
    plan = plan_insert(root, Config.load(root), "ch08/03-shadis-friends.md", "Feast", number=2)
    assert plan["new_file"].name == "02-feast.md"
    assert _renames(plan) == [("02-the-market.md", "03-the-market.md"), ("03-shadis-friends.md", "04-shadis-friends.md"),
                              ("04-the-letter.md", "05-the-letter.md"), ("05-night.md", "06-night.md")]
    plan = plan_insert(root, Config.load(root), "ch08/03-shadis-friends.md", "Feast", number=1)
    assert plan["before"] is None and plan["new_file"].name == "01-feast.md"
    assert preview_insert(root, Config.load(root), "ch08/03-shadis-friends.md", "Feast", number=1)["rows"][0] == {
        "kind": "new", "name": "01-feast.md", "title": "Feast"}
    plan = plan_insert(root, Config.load(root), "ch08/03-shadis-friends.md", "Feast", number=6)
    assert plan["new_file"].name == "06-feast.md" and plan["renames"] == []
    with pytest.raises(ValueError, match="Pick a number from 01 to 06."):
        plan_insert(root, Config.load(root), "ch08/03-shadis-friends.md", "Feast", number=7)


def test_the_template_gives_body_and_keys_and_proseview_sets_its_own(root: Path):
    template = root / "templates" / "scene.md"
    template.parent.mkdir()
    template.write_text("---\nstatus: idea\npov: Nima\ntitle: x\n---\n\n# {{title}}\n\nWritten {{date:YYYY}}.\n",
                        encoding="utf-8")
    plan = plan_insert(root, Config.load(root), "ch08/03-shadis-friends.md", "The Feast", template="templates/scene.md")
    fm, body = plan["new_text"].split("---\n\n", 1)
    assert "status: idea" in fm and "pov: Nima" in fm and "title: The Feast" in fm and "scene: 4" in fm
    assert body.startswith("# The Feast\n\nWritten 2") and "{{" not in body
    template.write_text("Notes for {{title}}.\n", encoding="utf-8")
    plan = plan_insert(root, Config.load(root), "ch08/03-shadis-friends.md", "The Feast", template="templates/scene.md")
    assert plan["new_text"].endswith("# The Feast\n\nNotes for The Feast.\n")


def test_template_is_never_a_scene_when_the_manuscript_is_the_root(tmp_path: Path):
    from proseview.scenes import iter_scene_paths

    _scene(tmp_path / "ch01" / "01-a.md", "title: A")
    _scene(tmp_path / "templates" / "scene.md", "title: '{{title}}'")
    cfg = Config(manuscript_path=".")
    assert [p.relative_to(tmp_path).as_posix() for p in iter_scene_paths(tmp_path, cfg)] == ["ch01/01-a.md"]


def test_delete_closing_the_gap_keeps_links_to_the_scene_that_moves_up(tmp_path: Path):
    from proseview.scene_order import apply_delete, preview_delete

    ch = tmp_path / "manuscript" / "ch08"
    _scene(ch / "03-friends.md", "scene: 3\ntitle: Friends")
    _scene(ch / "04-scene.md", "scene: 4\ntitle: Going")
    _scene(ch / "05-scene.md", "scene: 5\ntitle: Staying")
    note = tmp_path / "note.md"
    note.write_text("Links [[04-scene]] and [[05-scene]].\n", encoding="utf-8")
    plan = _plan_file(tmp_path, ["ch08/04-scene.md", "ch08/05-scene.md"])
    cfg = Config.load(tmp_path)
    preview = preview_delete(tmp_path, cfg, "manuscript/ch08/04-scene.md", close_gap=True)
    apply_delete(tmp_path, cfg, "manuscript/ch08/04-scene.md", close_gap=True,
                 expected_hashes=preview["expected_hashes"], remove_refs=["note.md", "plans/PL-1.md"],
                 mentions=["note.md", "plans/PL-1.md"])
    assert note.read_text() == "Links 04-scene and [[04-scene]].\n"
    assert "scenes:\n  - ch08/04-scene.md\n---" in plan.read_text()
    assert "title: Staying" in (ch / "04-scene.md").read_text()


def test_a_file_with_another_extension_is_not_a_mention(root: Path):
    from proseview.scene_order import apply_insert, preview_insert

    notes = root / "notes.md"
    notes.write_text("See 04-the-letter.png and 04-the-letter.md.\n", encoding="utf-8")
    cfg = Config.load(root)
    preview = preview_insert(root, cfg, "ch08/03-shadis-friends.md", "Feast")
    apply_insert(root, cfg, "ch08/03-shadis-friends.md", "Feast", expected_hashes=preview["expected_hashes"],
                 mentions=["notes.md"])
    assert notes.read_text() == "See 04-the-letter.png and 05-the-letter.md.\n"


def _insert_after_03(root: Path, notes: Path) -> str:
    from proseview.scene_order import apply_insert, preview_insert

    cfg = Config.load(root)
    preview = preview_insert(root, cfg, "ch08/03-shadis-friends.md", "Feast")
    assert notes.relative_to(root).as_posix() in {m["path"] for m in preview["mentions"]}
    apply_insert(root, cfg, "ch08/03-shadis-friends.md", "Feast", expected_hashes=preview["expected_hashes"],
                 mentions=[notes.relative_to(root).as_posix()])
    return notes.read_text(encoding="utf-8")


def test_short_references_shift_with_an_insert(root: Path):
    notes = root / "notes.md"
    notes.write_text(
        "Why she is not at ch08/04. Before: ch08/03 and ch08/01.\n"
        "Across ch08/04-05, ch08/03-05 and ch08/01-02.\n"
        "Not ch09/01, not ch08/10, not ch08/04-the-letter.png.\n"
        "[ch08/04](http://localhost:7842/#/scene/ch08%2F04-the-letter.md)\n", encoding="utf-8")
    assert _insert_after_03(root, notes) == (
        "Why she is not at ch08/05. Before: ch08/03 and ch08/01.\n"
        "Across ch08/05-06, ch08/03-06 and ch08/01-02.\n"
        "Not ch09/01, not ch08/10, not ch08/04-the-letter.png.\n"
        "[ch08/05](http://localhost:7842/#/scene/ch08%2F05-the-letter.md)\n")


def test_short_references_in_a_frontmatter_note_keep_the_yaml(root: Path):
    scene = root / "manuscript" / "ch08" / "03-shadis-friends.md"
    scene.write_text("---\nscene: 3\ntitle: Shadi's Friends\nnote: >-\n  This is why she is not at ch08/04\n"
                     "  (see ch08/05).\n---\n\nProse.\n", encoding="utf-8")
    assert _insert_after_03(root, scene) == (
        "---\nscene: 3\ntitle: Shadi's Friends\nnote: >-\n  This is why she is not at ch08/05\n"
        "  (see ch08/06).\n---\n\nProse.\n")


def test_short_references_follow_a_delete_that_closes_the_gap(root: Path):
    from proseview.scene_order import apply_delete, preview_delete

    notes = root / "notes.md"
    notes.write_text("At ch08/05, across ch08/02-04, ch08/04-05 and ch08/01-03; ch08/09 stays.\n", encoding="utf-8")
    cfg = Config.load(root)
    preview = preview_delete(root, cfg, "manuscript/ch08/04-the-letter.md", close_gap=True)
    assert "notes.md" in {m["path"] for m in preview["mentions"]}
    apply_delete(root, cfg, "manuscript/ch08/04-the-letter.md", close_gap=True,
                 expected_hashes=preview["expected_hashes"], mentions=["notes.md"])
    # 05 moves up to 04; a range ending on the deleted 04 ends at 03.
    assert notes.read_text() == "At ch08/04, across ch08/02-03, ch08/04 and ch08/01-03; ch08/09 stays.\n"


def _git_book(root: Path) -> None:
    import subprocess

    def git(*args: str) -> None:
        subprocess.run(["git", *args], cwd=root, check=True, capture_output=True)

    git("init", "-q")
    git("-c", "user.name=T", "-c", "user.email=t@example.org", "add", "-A")
    git("-c", "user.name=T", "-c", "user.email=t@example.org", "commit", "-qm", "book")


def _status(root: Path) -> list[str]:
    import subprocess

    out = subprocess.run(["git", "status", "--porcelain", "--untracked-files=all"], cwd=root,
                         check=True, capture_output=True, text=True).stdout
    return sorted(line for line in out.splitlines() if line and ".proseview/" not in line)


def test_renumbering_in_a_git_book_is_staged_as_renames_and_undone(root: Path):
    from proseview.scene_order import apply_insert, preview_insert, undo_insert

    (root / "manuscript" / "ch08" / "notes-draft.md").write_text("untracked\n", encoding="utf-8")
    _git_book(root)
    (root / "manuscript" / "ch08" / "06-later.md").write_text("---\nscene: 6\n---\n\nNot committed.\n", encoding="utf-8")
    cfg = Config.load(root)
    preview = preview_insert(root, cfg, "ch08/03-shadis-friends.md", "Feast")
    assert preview["git_tracked"]
    result = apply_insert(root, cfg, "ch08/03-shadis-friends.md", "Feast", expected_hashes=preview["expected_hashes"],
                          git=True)
    assert result["git_failed"] == 0
    status = _status(root)
    # The chain 04→05→06 ends as clean renames; scene: numbers stay unstaged
    # edits; the untracked file is renamed plainly; the new scene is untracked.
    assert "RM manuscript/ch08/04-the-letter.md -> manuscript/ch08/05-the-letter.md" in status
    assert "RM manuscript/ch08/05-night.md -> manuscript/ch08/06-night.md" in status
    assert "?? manuscript/ch08/07-later.md" in status and "?? manuscript/ch08/04-feast.md" in status
    assert not any(".moving" in line for line in status)
    undo_insert(root, cfg, result["undo_id"])
    assert _status(root) == ["?? manuscript/ch08/06-later.md"]


def test_folder_rename_in_a_git_book_is_staged_as_renames(root: Path):
    from proseview.scene_order import apply_folder_rename, preview_folder_rename

    _git_book(root)
    cfg = Config.load(root)
    preview = preview_folder_rename(root, cfg, "manuscript/ch09", "ch09-dawn")
    apply_folder_rename(root, cfg, "manuscript/ch09", "ch09-dawn", expected_hashes=preview["expected_hashes"], mentions=[],
                        git=True)
    assert _status(root) == ["R  manuscript/ch09/01-dawn.md -> manuscript/ch09-dawn/01-dawn.md"]


def test_renames_are_plain_unless_asked_or_when_git_fails(root: Path, monkeypatch):
    from proseview import scene_order
    from proseview.scene_order import apply_insert, preview_insert, undo_insert

    _git_book(root)
    cfg = Config.load(root)
    preview = preview_insert(root, cfg, "ch08/03-shadis-friends.md", "Feast")
    result = apply_insert(root, cfg, "ch08/03-shadis-friends.md", "Feast", expected_hashes=preview["expected_hashes"])
    assert " D manuscript/ch08/04-the-letter.md" in _status(root)
    undo_insert(root, cfg, result["undo_id"])
    assert _status(root) == []
    # git can't run (a locked index, no git): a plain rename, and a count.
    real = scene_order._git
    monkeypatch.setattr(scene_order, "_git", lambda root, *args: None if args[0] == "mv" else real(root, *args))
    preview = preview_insert(root, cfg, "ch08/03-shadis-friends.md", "Feast")
    result = apply_insert(root, cfg, "ch08/03-shadis-friends.md", "Feast", expected_hashes=preview["expected_hashes"],
                          git=True)
    assert result["git_failed"] == 2
    assert _names(root) == ["01-arrival.md", "02-the-market.md", "03-shadis-friends.md", "04-feast.md",
                            "05-the-letter.md", "06-night.md"]


def _small_book(tmp_path: Path, files: dict[str, str]) -> Path:
    (tmp_path / "manuscript").mkdir()
    for rel, text in files.items():
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text(text, encoding="utf-8")
    return tmp_path


def test_number_only_names_match_only_with_md_or_a_path(tmp_path: Path):
    from proseview.scene_order import apply_insert, preview_insert

    root = _small_book(tmp_path, {"manuscript/ch01/01.md": "---\ntitle: A\n---\n\nx\n",
                                  "manuscript/ch01/02.md": "---\ntitle: B\n---\n\nx\n",
                                  "notes.md": "In ch 02 at 02:30, see 02.md and ch01/02.\n"})
    cfg = Config.load(root)
    preview = preview_insert(root, cfg, "ch01/01.md", "New")
    apply_insert(root, cfg, "ch01/01.md", "New", expected_hashes=preview["expected_hashes"], mentions=["notes.md"])
    assert (root / "notes.md").read_text() == "In ch 02 at 02:30, see 03.md and ch01/03.\n"


def test_date_named_files_are_not_scene_numbers(tmp_path: Path):
    from proseview.scene_order import NeedsNumbering, plan_insert

    root = _small_book(tmp_path, {"manuscript/2026-01-01-note.md": "x\n", "manuscript/2026-01-02-two.md": "x\n"})
    with pytest.raises(NeedsNumbering):
        plan_insert(root, Config.load(root), "2026-01-01-note.md", "New")


def test_short_references_into_a_subfolder_stay(root: Path):
    notes = root / "notes.md"
    notes.write_text("See ch08/04/sketches and ch08/04.\n", encoding="utf-8")
    assert _insert_after_03(root, notes) == "See ch08/04/sketches and ch08/05.\n"


def test_a_broken_link_at_a_new_name_is_refused_before_anything_moves(tmp_path: Path):
    import os
    from proseview.scene_order import preview_insert

    root = _small_book(tmp_path, {"manuscript/ch01/01-a.md": "x\n", "manuscript/ch01/02-b.md": "x\n"})
    os.symlink(tmp_path / "missing", root / "manuscript/ch01/02-new.md")
    with pytest.raises(FileExistsError, match="broken link"):
        preview_insert(root, Config.load(root), "ch01/01-a.md", "New")
    assert sorted(p.name for p in (root / "manuscript/ch01").iterdir()) == ["01-a.md", "02-b.md", "02-new.md"]


def test_delete_lists_short_references_to_the_deleted_scene(root: Path):
    from proseview.scene_order import preview_delete

    (root / "notes.md").write_text("She finds it in ch08/04.\nAcross ch08/02-04.\nLater, ch08/05.\n", encoding="utf-8")
    cfg = Config.load(root)
    found = preview_delete(root, cfg, "manuscript/ch08/04-the-letter.md", close_gap=True)["deleted_refs"]
    assert [(r["path"], r["line"]) for r in found] == [("notes.md", 1), ("notes.md", 2)]
    assert preview_delete(root, cfg, "manuscript/ch08/04-the-letter.md")["deleted_refs"] == []


def test_carry_renames_updates_group_chats_on_disk_memory_and_history(root: Path, tmp_path: Path):
    from types import SimpleNamespace

    from proseview.group_runtime import GroupRuntime
    from proseview.suggestions import GroupHistoryStore

    runtime = GroupRuntime(SimpleNamespace(root=root), directory=tmp_path / "group-runtime")
    runtime.history = GroupHistoryStore(root, path=tmp_path / "group-history.json")
    group = {
        "id": "grp-1", "scene": "ch08/04-the-letter.md", "revision": 1, "managed": True,
        "turns": [{"role": "user", "label": "Me (Writer)", "scene": "ch08/04-the-letter.md",
                   "text": "Check this.", "attachments": [{"kind": "file", "path": "manuscript/ch08/04-the-letter.md"}]}],
    }
    runtime.store.write("groups", "grp-1", group)
    runtime.store.write("reviews", "rev-1", {"id": "rev-1", "scene": "ch08/04-the-letter.md"})
    runtime.groups["grp-1"] = runtime.store.read("groups", "grp-1")
    runtime.history.save(group)

    pairs = [("manuscript/ch08/04-the-letter.md", "manuscript/ch08/05-the-letter.md")]
    cfg = Config.load(root)
    dry = carry_renames(root, cfg, pairs, group_runtime=runtime, dry_run=True, plans=False)
    assert dry["group chats"] > 0
    assert runtime.store.read("groups", "grp-1")["scene"] == "ch08/04-the-letter.md"
    assert runtime.groups["grp-1"]["scene"] == "ch08/04-the-letter.md"

    carry_renames(root, cfg, pairs, group_runtime=runtime, plans=False)
    disk = runtime.store.read("groups", "grp-1")
    assert disk["scene"] == "ch08/05-the-letter.md" and disk["revision"] == 2
    assert disk["turns"][0]["attachments"] == [{"kind": "file", "path": "manuscript/ch08/05-the-letter.md"}]
    assert runtime.groups["grp-1"]["scene"] == "ch08/05-the-letter.md"
    assert runtime.store.read("reviews", "rev-1")["scene"] == "ch08/05-the-letter.md"
    saved = runtime.history.get("grp-1")
    assert saved["scene"] == "ch08/05-the-letter.md"
    assert saved["turns"][0]["attachments"] == [{"kind": "file", "path": "manuscript/ch08/05-the-letter.md"}]


def test_missing_historical_group_attachments_do_not_break_mentions(root: Path):
    from proseview.discuss import ContextBuilder, ContextError

    builder = ContextBuilder(root)
    doc = {"kind": "scene", "path": "ch08/05-night.md"}
    mentions = [
        {"kind": "file", "path": "manuscript/ch08/08-perkinss-office.md"},
        {"kind": "file", "path": "manuscript/ch08/04-the-letter.md"},
        {"kind": "comment", "path": "plans/PL-9999.md#comment-1"},
    ]
    with pytest.raises(ContextError, match="mentioned path does not exist: 08-perkinss-office.md"):
        builder.build_mentions(doc, "Continue.", mentions=mentions)

    bundle = builder.build_mentions(doc, "Continue.", mentions=mentions, allow_missing_mentions=True)
    assert "manuscript/ch08/08-perkinss-office.md (no longer there: it was moved or deleted)" in bundle.prompt
    assert "plans/PL-9999.md#comment-1 (no longer there: it was moved or deleted)" in bundle.prompt
    assert "manuscript/ch08/04-the-letter.md" in bundle.prompt


def _chapters_book(tmp_path: Path) -> Path:
    root = tmp_path
    _scene(root / "manuscript" / "prologue" / "01-dawn.md", "title: Dawn")
    for number in (8, 9, 10):
        for scene in (1, 2):
            _scene(root / "manuscript" / f"ch{number:02d}" / f"{scene:02d}-s{number}-{scene}.md",
                   f"chapter: {number}\ntitle: S{number} {scene}" if number != 10 else f"chapter: Ten\ntitle: S{number} {scene}")
    (root / "templates").mkdir()
    (root / "templates" / "scene.md").write_text("---\nchapter:\ntitle:\ncharacters: # list\n---\n\n# Scene Title\n",
                                                  encoding="utf-8")
    (root / "notes.md").write_text(
        "See ch09/02 and ch09, [[ch10/01-s10-1]], manuscript/ch09/01-s9-1.md, ch08/01.\n"
        "[Open](http://localhost:7842/#/scene/ch10%2F02-s10-2.md); not ch099 or 00-prologue.\n", encoding="utf-8")
    return root


def test_new_chapter_moves_the_later_chapters_and_what_names_them(tmp_path: Path):
    from proseview.scene_order import apply_chapter_insert, preview_chapter_insert, undo_insert

    root = _chapters_book(tmp_path)
    cfg = Config.load(root)
    before = {p: p.read_text() for p in root.rglob("*.md")}
    preview = preview_chapter_insert(root, cfg, "manuscript/ch08", "")
    assert [(r["kind"], r.get("from"), r["name"]) for r in preview["rows"]] == [
        ("same", None, "ch08"), ("new", None, "ch09"),
        ("after", "ch09", "ch10"), ("after", "ch10", "ch11"), ("same", None, "prologue")]
    assert preview["rows"][2]["note"] == "2 scenes · chapter: 9 → 10"
    assert preview["rows"][3]["note"] == "2 scenes"
    assert [m["path"] for m in preview["mentions"]] == ["notes.md"]
    result = apply_chapter_insert(root, cfg, "manuscript/ch08", "",
                                  expected_hashes=preview["expected_hashes"], mentions=["notes.md"])
    assert sorted(p.name for p in (root / "manuscript").iterdir()) == ["ch08", "ch09", "ch10", "ch11", "prologue"]
    assert list((root / "manuscript/ch09").iterdir()) == []
    assert (root / "manuscript/ch10/01-s9-1.md").read_text().startswith("---\nchapter: 10\n")
    assert "chapter: Ten" in (root / "manuscript/ch11/01-s10-1.md").read_text()
    assert (root / "notes.md").read_text() == (
        "See ch10/02 and ch10, [[manuscript/ch11/01-s10-1]], manuscript/ch10/01-s9-1.md, ch08/01.\n"
        "[Open](http://localhost:7842/#/scene/ch11%2F02-s10-2.md); not ch099 or 00-prologue.\n")
    assert result["folder"] == "manuscript/ch09"
    undo_insert(root, cfg, result["undo_id"])
    assert {p: p.read_text() for p in root.rglob("*.md")} == before
    assert not (root / "manuscript" / "ch11").exists()


def test_new_chapter_after_an_unnumbered_folder_is_refused(tmp_path: Path):
    from proseview.scene_order import preview_chapter_insert

    root = _chapters_book(tmp_path)
    with pytest.raises(ValueError, match="has no number"):
        preview_chapter_insert(root, Config.load(root), "manuscript/prologue")


def test_new_chapter_in_a_git_book_stages_folder_renames(tmp_path: Path):
    from proseview.scene_order import apply_chapter_insert, preview_chapter_insert

    root = _chapters_book(tmp_path)
    _git_book(root)
    cfg = Config.load(root)
    preview = preview_chapter_insert(root, cfg, "manuscript/ch09", "Rain")
    assert preview["git_tracked"] and preview["new_folder"] == "ch10-rain"
    apply_chapter_insert(root, cfg, "manuscript/ch09", "Rain", expected_hashes=preview["expected_hashes"],
                         mentions=[], git=True)
    status = _status(root)
    assert "R  manuscript/ch10/02-s10-2.md -> manuscript/ch11/02-s10-2.md" in status
    assert (root / "manuscript/ch10-rain").is_dir()


def test_an_empty_chapter_counts_and_gets_its_first_scene(tmp_path: Path):
    from proseview.scene_order import apply_chapter_insert, apply_insert, preview_chapter_insert, preview_insert

    root = _chapters_book(tmp_path)
    cfg = Config.load(root)
    preview = preview_chapter_insert(root, cfg, "manuscript/ch08")
    apply_chapter_insert(root, cfg, "manuscript/ch08", expected_hashes=preview["expected_hashes"], mentions=[])
    # A chapter after the empty one moves it too.
    preview = preview_chapter_insert(root, cfg, "manuscript/ch08")
    assert [(r["kind"], r.get("from"), r["name"]) for r in preview["rows"]][:3] == [
        ("same", None, "ch08"), ("new", None, "ch09"), ("after", "ch09", "ch10")]
    scene = preview_insert(root, cfg, "ch09/", "The Storm", template="templates/scene.md")
    assert [(r["kind"], r["name"]) for r in scene["rows"]] == [("new", "01-the-storm.md")]
    assert scene["width"] == 2
    apply_insert(root, cfg, "ch09/", "The Storm", template="templates/scene.md",
                 expected_hashes=scene["expected_hashes"], mentions=[])
    assert (root / "manuscript/ch09/01-the-storm.md").read_text() == (
        "---\nchapter: 9\ntitle: The Storm\ncharacters: # list\n---\n\n# The Storm\n")
