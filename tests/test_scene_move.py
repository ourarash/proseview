import subprocess
from pathlib import Path

import pytest

from proseview.config import Config
from proseview.scene_move import apply_scene_move, move_targets, preview_scene_move
from proseview.scene_order import undo_insert


def _scene(path: Path, fm: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"---\n{fm}\n---\n\nProse.\n", encoding="utf-8")


def _book(tmp_path: Path) -> Path:
    for ch, count in ((8, 4), (9, 3)):
        for n in range(1, count + 1):
            _scene(tmp_path / "manuscript" / f"ch{ch:02d}" / f"{n:02d}-s{ch}-{n}.md",
                   f"chapter: {ch}\nscene: {n}\ntitle: S{ch} {n}")
    (tmp_path / "notes.md").write_text(
        "Moved: ch08/02 and manuscript/ch08/02-s8-2.md and [[ch08/02-s8-2]].\n"
        "Later: ch08/03, ch08/02-04, ch08/01-02. Target: ch09/02, ch09/01-03.\n"
        "[Open](http://localhost:7842/#/scene/ch08%2F02-s8-2.md); ch08/10 stays.\n", encoding="utf-8")
    return tmp_path


def test_a_scene_moves_to_a_position_in_another_chapter(tmp_path: Path):
    root = _book(tmp_path)
    cfg = Config.load(root)
    before = {p: p.read_text() for p in root.rglob("*.md")}
    preview = preview_scene_move(root, cfg, "ch08/02-s8-2.md", "manuscript/ch09", number=2)
    assert preview["new_names"] == ["02-s8-2.md"] and preview["chapter"] == ["8", "9"]
    assert [(r["kind"], r.get("from"), r["name"]) for r in preview["rows_from"]] == [
        ("same", None, "01-s8-1.md"), ("deleted", None, "02-s8-2.md"),
        ("after", "03-s8-3.md", "02-s8-3.md"), ("after", "04-s8-4.md", "03-s8-4.md")]
    assert [(r["kind"], r.get("from"), r["name"]) for r in preview["rows_to"]] == [
        ("same", None, "01-s9-1.md"), ("new", None, "02-s8-2.md"),
        ("after", "02-s9-2.md", "03-s9-2.md"), ("after", "03-s9-3.md", "04-s9-3.md")]
    # A range the move splits names the same scenes at their new addresses.
    splits = preview["mentions"][0]["splits"]
    assert [(r["before"], r["after"]) for r in splits] == [
        ("ch08/02-04", "ch09/02, ch08/02-03"), ("ch08/01-02", "ch08/01, ch09/02")]
    result = apply_scene_move(root, cfg, "ch08/02-s8-2.md", "manuscript/ch09", number=2,
                              expected_hashes=preview["expected_hashes"], mentions=["notes.md"])
    assert result["path"] == "manuscript/ch09/02-s8-2.md"
    assert sorted(p.name for p in (root / "manuscript/ch08").iterdir()) == ["01-s8-1.md", "02-s8-3.md", "03-s8-4.md"]
    assert sorted(p.name for p in (root / "manuscript/ch09").iterdir()) == [
        "01-s9-1.md", "02-s8-2.md", "03-s9-2.md", "04-s9-3.md"]
    moved = (root / "manuscript/ch09/02-s8-2.md").read_text()
    assert moved.startswith("---\nchapter: 9\nscene: 2\n")
    assert (root / "manuscript/ch08/02-s8-3.md").read_text().startswith("---\nchapter: 8\nscene: 2\n")
    assert (root / "notes.md").read_text() == (
        "Moved: ch09/02 and manuscript/ch09/02-s8-2.md and [[manuscript/ch09/02-s8-2]].\n"
        "Later: ch08/02, ch09/02, ch08/02-03, ch08/01, ch09/02. Target: ch09/03, ch09/01-04.\n"
        "[Open](http://localhost:7842/#/scene/ch09%2F02-s8-2.md); ch08/10 stays.\n")
    undo_insert(root, cfg, result["undo_id"])
    assert {p: p.read_text() for p in root.rglob("*.md")} == before


def test_a_scene_goes_to_the_end_and_can_leave_the_gap(tmp_path: Path):
    root = _book(tmp_path)
    cfg = Config.load(root)
    preview = preview_scene_move(root, cfg, "ch08/02-s8-2.md", "manuscript/ch09", close_gap=False)
    assert preview["new_names"] == ["04-s8-2.md"] and preview["renamed"] == 0
    apply_scene_move(root, cfg, "ch08/02-s8-2.md", "manuscript/ch09", close_gap=False,
                     expected_hashes=preview["expected_hashes"], mentions=[])
    assert sorted(p.name for p in (root / "manuscript/ch08").iterdir()) == ["01-s8-1.md", "03-s8-3.md", "04-s8-4.md"]
    assert "ch08/02" in (root / "notes.md").read_text()


def test_move_targets_and_refusals(tmp_path: Path):
    root = _book(tmp_path)
    _scene(root / "manuscript" / "prologue" / "dawn.md", "title: Dawn")
    cfg = Config.load(root)
    assert [t["name"] for t in move_targets(root, cfg, "ch08/02-s8-2.md")] == ["ch09", "prologue"]
    with pytest.raises(ValueError, match="without numbers"):
        preview_scene_move(root, cfg, "ch08/02-s8-2.md", "manuscript/prologue")
    with pytest.raises(ValueError, match="Pick a number from 01 to 04"):
        preview_scene_move(root, cfg, "ch08/02-s8-2.md", "manuscript/ch09", number=9)
    with pytest.raises(ValueError, match="already in that chapter"):
        preview_scene_move(root, cfg, "ch08/02-s8-2.md", "manuscript/ch08")


def test_a_chapter_title_in_chapter_follows_the_scene(tmp_path: Path):
    for folder, title in (("ch01", "I. Down the Rabbit-Hole"), ("ch02", "II. The Pool of Tears")):
        for n in (1, 2):
            _scene(tmp_path / "manuscript" / folder / f"{n:02d}-{folder}-{n}.md", f"title: T{n}\nchapter: {title}")
    cfg = Config.load(tmp_path)
    preview = preview_scene_move(tmp_path, cfg, "ch01/02-ch01-2.md", "manuscript/ch02")
    assert preview["chapter"] == ["I. Down the Rabbit-Hole", "II. The Pool of Tears"]
    apply_scene_move(tmp_path, cfg, "ch01/02-ch01-2.md", "manuscript/ch02", expected_hashes=preview["expected_hashes"])
    assert "chapter: II. The Pool of Tears" in (tmp_path / "manuscript/ch02/03-ch01-2.md").read_text()


def test_a_scene_can_move_into_an_empty_chapter(tmp_path: Path):
    root = _book(tmp_path)
    (root / "manuscript" / "ch10").mkdir()
    cfg = Config.load(root)
    assert "ch10" in [t["name"] for t in move_targets(root, cfg, "ch08/02-s8-2.md")]
    preview = preview_scene_move(root, cfg, "ch08/02-s8-2.md", "manuscript/ch10")
    assert preview["new_names"] == ["01-s8-2.md"] and preview["chapter"] == ["8", "10"]


def test_an_unnumbered_scene_moves_as_it_is(tmp_path: Path):
    _scene(tmp_path / "manuscript" / "one" / "dawn.md", "title: Dawn")
    _scene(tmp_path / "manuscript" / "two" / "night.md", "title: Night")
    cfg = Config.load(tmp_path)
    preview = preview_scene_move(tmp_path, cfg, "one/dawn.md", "manuscript/two")
    apply_scene_move(tmp_path, cfg, "one/dawn.md", "manuscript/two", expected_hashes=preview["expected_hashes"])
    assert (tmp_path / "manuscript/two/dawn.md").is_file()


def test_an_unnumbered_scene_moves_into_a_numbered_chapter(tmp_path: Path):
    root = _book(tmp_path)
    _scene(root / "manuscript/ch08/dawn.md", "chapter: 8\ntitle: Dawn")
    cfg = Config.load(root)
    before = _snapshot(root)
    preview = preview_scene_move(root, cfg, "ch08/dawn.md", "manuscript/ch09", number=2)
    assert preview["new_names"] == ["02-dawn.md"]
    result = apply_scene_move(root, cfg, "ch08/dawn.md", "manuscript/ch09", number=2,
                              expected_hashes=preview["expected_hashes"])
    assert (root / "manuscript/ch09/02-dawn.md").read_text().startswith("---\nchapter: 9\ntitle: Dawn\n")
    assert (root / "manuscript/ch09/03-s9-2.md").is_file()
    undo_insert(root, cfg, result["undo_id"])
    assert _snapshot(root) == before


def test_a_move_in_a_git_book_is_staged_as_renames(tmp_path: Path):
    root = _book(tmp_path)
    for args in (["init", "-q"], ["add", "-A"], ["commit", "-qm", "book"]):
        subprocess.run(["git", "-c", "user.name=T", "-c", "user.email=t@example.org", *args], cwd=root, check=True,
                       capture_output=True)
    cfg = Config.load(root)
    preview = preview_scene_move(root, cfg, "ch08/04-s8-4.md", "manuscript/ch09", number=1)
    assert preview["git_tracked"]
    apply_scene_move(root, cfg, "ch08/04-s8-4.md", "manuscript/ch09", number=1,
                     expected_hashes=preview["expected_hashes"], mentions=[], git=True)
    status = subprocess.run(["git", "status", "--porcelain"], cwd=root, capture_output=True, text=True).stdout
    assert "manuscript/ch08/04-s8-4.md -> manuscript/ch09/01-s8-4.md" in status


def test_an_empty_chapter_sits_in_order_in_the_sidebar(tmp_path: Path):
    from proseview.repo import build_sidebar_tree

    root = _book(tmp_path)
    (root / "manuscript" / "ch085-storm").mkdir()
    (root / "manuscript" / "attachments").mkdir()
    tree = build_sidebar_tree(root, Config.load(root))
    manuscript = next(n for n in tree if n["name"] == "manuscript")
    assert [n["name"] for n in manuscript["children"]] == ["ch08", "ch085-storm", "ch09", "attachments"]


def _snapshot(root: Path) -> dict[str, bytes]:
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in sorted(root.rglob("*"))
            if p.is_file() and ".proseview" not in p.parts and ".git" not in p.parts}


def _single_refs_book(tmp_path: Path) -> Path:
    root = _book(tmp_path)
    (root / "notes.md").write_text(
        "See ch08/02, ch08/03, ch08/04, ch09/02 and [[ch08/04-s8-4]], manuscript/ch08/03-s8-3.md.\n"
        "Whole: ch08/03-04 moves as one. [Open](http://localhost:7842/#/scene/ch08%2F04-s8-4.md)\n",
        encoding="utf-8")
    return root


def test_several_scenes_move_together_as_one_by_one_would(tmp_path: Path):
    together = _single_refs_book(tmp_path / "a")
    cfg = Config.load(together)
    before = _snapshot(together)
    preview = preview_scene_move(together, cfg, ["ch08/03-s8-3.md", "ch08/04-s8-4.md"], "manuscript/ch09", number=2)
    assert preview["new_names"] == ["02-s8-3.md", "03-s8-4.md"]
    assert [r["kind"] for r in preview["rows_to"]] == ["same", "new", "new", "after", "after"]
    assert all(m["splits"] == [] for m in preview["mentions"])
    result = apply_scene_move(together, cfg, ["ch08/03-s8-3.md", "ch08/04-s8-4.md"], "manuscript/ch09", number=2,
                              expected_hashes=preview["expected_hashes"], mentions=["notes.md"])
    assert result["moved"] == 2

    one_by_one = _single_refs_book(tmp_path / "b")
    cfg_b = Config.load(one_by_one)
    for scene, number in (("ch08/03-s8-3.md", 2), ("ch08/03-s8-4.md", 3)):
        step = preview_scene_move(one_by_one, cfg_b, scene, "manuscript/ch09", number=number)
        apply_scene_move(one_by_one, cfg_b, scene, "manuscript/ch09", number=number,
                         expected_hashes=step["expected_hashes"], mentions=["notes.md"])
    got, want = _snapshot(together), _snapshot(one_by_one)
    # The same files, names and frontmatter; the whole range moves in one go.
    assert sorted(got) == sorted(want)
    assert {k: v for k, v in got.items() if k != "notes.md"} == {k: v for k, v in want.items() if k != "notes.md"}
    assert got["notes.md"].decode() == (
        "See ch08/02, ch09/02, ch09/03, ch09/04 and [[manuscript/ch09/03-s8-4]], manuscript/ch09/02-s8-3.md.\n"
        "Whole: ch09/02-03 moves as one. [Open](http://localhost:7842/#/scene/ch09%2F03-s8-4.md)\n")
    assert got["notes.md"].decode().split("\n")[0] == want["notes.md"].decode().split("\n")[0]
    undo_insert(together, cfg, result["undo_id"])
    assert _snapshot(together) == before


def test_scenes_that_are_not_next_to_each_other_move_into_an_empty_chapter(tmp_path: Path):
    root = _book(tmp_path)
    (root / "manuscript" / "ch10").mkdir()
    cfg = Config.load(root)
    scenes = ["ch08/01-s8-1.md", "ch08/03-s8-3.md"]
    preview = preview_scene_move(root, cfg, scenes, "manuscript/ch10")
    assert preview["new_names"] == ["01-s8-1.md", "02-s8-3.md"]
    assert [s["checked"] for s in preview["scenes"]] == [True, False, True, False]
    apply_scene_move(root, cfg, scenes, "manuscript/ch10", expected_hashes=preview["expected_hashes"], mentions=[])
    assert sorted(p.name for p in (root / "manuscript/ch08").iterdir()) == ["01-s8-2.md", "02-s8-4.md"]
    assert (root / "manuscript/ch10/02-s8-3.md").read_text().startswith("---\nchapter: 10\nscene: 2\n")
    assert (root / "manuscript/ch08/02-s8-4.md").read_text().startswith("---\nchapter: 8\nscene: 2\n")


def test_several_scenes_in_a_git_book_are_staged_as_renames(tmp_path: Path):
    root = _book(tmp_path)
    for args in (["init", "-q"], ["add", "-A"], ["commit", "-qm", "book"]):
        subprocess.run(["git", "-c", "user.name=T", "-c", "user.email=t@example.org", *args], cwd=root, check=True,
                       capture_output=True)
    cfg = Config.load(root)
    scenes = ["ch08/02-s8-2.md", "ch08/04-s8-4.md"]
    preview = preview_scene_move(root, cfg, scenes, "manuscript/ch09", number=1)
    apply_scene_move(root, cfg, scenes, "manuscript/ch09", number=1, expected_hashes=preview["expected_hashes"],
                     mentions=[], git=True)
    status = subprocess.run(["git", "status", "--porcelain"], cwd=root, capture_output=True, text=True).stdout
    assert "manuscript/ch08/02-s8-2.md -> manuscript/ch09/01-s8-2.md" in status
    assert "manuscript/ch08/04-s8-4.md -> manuscript/ch09/02-s8-4.md" in status
    assert "manuscript/ch08/03-s8-3.md -> manuscript/ch08/02-s8-3.md" in status


def test_scenes_from_two_chapters_are_refused(tmp_path: Path):
    root = _book(tmp_path)
    with pytest.raises(ValueError, match="one chapter"):
        preview_scene_move(root, Config.load(root), ["ch08/01-s8-1.md", "ch09/01-s9-1.md"], "manuscript/ch09")
