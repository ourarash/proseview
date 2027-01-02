"""New scene after this: the sidebar popover, the renames, and Undo."""

from __future__ import annotations

import re
import shutil
from pathlib import Path
from typing import Iterator

import pytest

pytest.importorskip("playwright.sync_api", reason="pip install -e '.[e2e]'")

from playwright.sync_api import Page, expect  # noqa: E402

from .conftest import (  # noqa: E402
    REPO_ROOT,
    ProseviewServer,
    _close_open_pages,
    _start_server,
    _stop_server,
)

pytestmark = pytest.mark.e2e_browser

DEMO = REPO_ROOT / "fixtures" / "demo-book"


@pytest.fixture
def book(tmp_path: Path, agent_bin: Path, fake_home: Path) -> Iterator[tuple[Path, ProseviewServer]]:
    root = tmp_path / "alice"
    shutil.copytree(DEMO, root, ignore=shutil.ignore_patterns("exports", ".proseview"))
    (root / "manuscript" / "ch07" / "epilogue.md").write_text("---\ntitle: Epilogue\n---\n\nThe end.\n", encoding="utf-8")
    (root / "templates").mkdir()
    (root / "templates" / "scene.md").write_text("---\nstatus: idea\n---\n\nBegin {{title}}.\n", encoding="utf-8")
    server = _start_server(root, agent_bin, fake_home)
    try:
        yield root, server
    finally:
        _close_open_pages()
        _stop_server(server)


def _open_popover(page: Page, scene: str) -> None:
    page.locator(f'#sidebarTree .file-link[data-scene-path="{scene}"]').click(button="right")
    page.locator('#sidebarContextMenu [data-action="new-scene-after"]').click()
    expect(page.locator(".pv-new-scene")).to_be_visible()


def test_new_scene_after_renames_and_undo_restores(page: Page, book):
    root, server = book
    ch07 = root / "manuscript" / "ch07"
    page.goto(server.url("/"), wait_until="load")
    page.evaluate("() => setSidebarOpen(true)")
    page.locator('#sidebarTree .dir-toggle[data-path="manuscript/ch07"]').click()

    _open_popover(page, "ch07/01-a-mad-tea-party.md")
    pop = page.locator(".pv-new-scene")
    pop.locator(".pv-cd-name").fill("The Dormouse Wakes")
    expect(pop.locator('.pv-chapter-row.is-new[data-name="02-the-dormouse-wakes.md"]')).to_have_count(1)
    expect(pop.locator('.pv-chapter-row[data-from="02-a-raven-and-a-writing-desk.md"][data-name="03-a-raven-and-a-writing-desk.md"]')).to_have_count(1)
    # Escape closes it without changing anything.
    page.keyboard.press("Escape")
    expect(pop).to_have_count(0)
    assert sorted(p.name for p in ch07.iterdir())[1] == "02-a-raven-and-a-writing-desk.md"

    _open_popover(page, "ch07/01-a-mad-tea-party.md")
    pop.locator(".pv-cd-name").fill("The Dormouse Wakes")
    expect(pop.locator('.pv-chapter-row.is-new[data-name="02-the-dormouse-wakes.md"]')).to_have_count(1)
    pop.get_by_role("button", name="Add scene").click()
    toast = page.locator("#sidebarFileToast")
    expect(toast).to_contain_text("Added “The Dormouse Wakes”. Renamed 2 files.")
    assert "02-the-dormouse-wakes.md" in page.evaluate("() => decodeURIComponent(location.hash)")
    assert sorted(p.name for p in ch07.iterdir()) == [
        "01-a-mad-tea-party.md", "02-the-dormouse-wakes.md", "03-a-raven-and-a-writing-desk.md",
        "04-the-treacle-well.md", "epilogue.md"]

    toast.locator(".sidebar-toast-action", has_text="Undo").click()
    expect(toast).to_contain_text("Undone")
    assert sorted(p.name for p in ch07.iterdir()) == [
        "01-a-mad-tea-party.md", "02-a-raven-and-a-writing-desk.md", "03-the-treacle-well.md", "epilogue.md"]


def test_unnumbered_scene_offers_to_number_the_chapter(page: Page, book):
    root, server = book
    page.goto(server.url("/"), wait_until="load")
    page.evaluate("() => setSidebarOpen(true)")
    page.locator('#sidebarTree .dir-toggle[data-path="manuscript/ch07"]').click()
    _open_popover(page, "ch07/epilogue.md")
    pop = page.locator(".pv-new-scene")
    pop.locator(".pv-cd-name").fill("Coda")
    expect(pop).to_contain_text("ch07 has unnumbered scenes, so a scene can't go after epilogue.md.")
    expect(pop.get_by_role("button", name="Add scene")).to_be_disabled()
    pop.get_by_role("button", name="Number this chapter").click()
    expect(pop.locator('.pv-chapter-row[data-from="epilogue.md"][data-name="04-epilogue.md"]')).to_have_count(1)
    expect(pop.get_by_role("button", name="Number and add scene")).to_be_enabled()


def test_only_checked_files_get_the_new_names(page: Page, book):
    root, server = book
    (root / "notes-a.md").write_text("See 02-a-raven-and-a-writing-desk.\n", encoding="utf-8")
    (root / "notes-b.md").write_text("Then 03-the-treacle-well.\n", encoding="utf-8")
    page.goto(server.url("/"), wait_until="load")
    page.evaluate("() => setSidebarOpen(true)")
    page.locator('#sidebarTree .dir-toggle[data-path="manuscript/ch07"]').click()
    _open_popover(page, "ch07/01-a-mad-tea-party.md")
    pop = page.locator(".pv-new-scene")
    pop.locator(".pv-cd-name").fill("The Dormouse Wakes")
    every = pop.locator(".pv-new-scene-all input")
    expect(pop.locator(".pv-cd-files .pv-cd-colcount")).to_have_text("2 in 2 files")
    pop.locator(".pv-new-scene-files li", has_text="notes-b").locator("input").uncheck()
    expect(pop.locator(".pv-cd-files .pv-cd-colcount")).to_have_text("1 in 1 file")
    assert every.evaluate("el => el.indeterminate")
    # A mixed top box selects every file, then clears them all.
    every.click()
    expect(pop.locator(".pv-cd-files .pv-cd-colcount")).to_have_text("2 in 2 files")
    every.uncheck()
    expect(pop.locator(".pv-cd-files .pv-cd-colcount")).to_have_text("0 in 0 files")
    every.check()
    pop.locator(".pv-new-scene-files li", has_text="notes-b").locator("input").uncheck()
    pop.get_by_role("button", name="Add scene").click()
    expect(page.locator("#sidebarFileToast")).to_contain_text("Added “The Dormouse Wakes”.")
    assert (root / "notes-a.md").read_text(encoding="utf-8") == "See 03-a-raven-and-a-writing-desk.\n"
    assert (root / "notes-b.md").read_text(encoding="utf-8") == "Then 03-the-treacle-well.\n"


def _menu(page: Page, scene: str, action: str) -> None:
    page.locator(f'#sidebarTree .file-link[data-scene-path="{scene}"]').click(button="right")
    page.locator(f'#sidebarContextMenu [data-action="{action}"]').click()


def test_rename_dialog_lists_files_and_undo_restores(page: Page, book):
    root, server = book
    notes = root / "notes-a.md"
    notes.write_text("See 02-a-raven-and-a-writing-desk.\n", encoding="utf-8")
    page.goto(server.url("/"), wait_until="load")
    page.evaluate("() => setSidebarOpen(true)")
    page.locator('#sidebarTree .dir-toggle[data-path="manuscript/ch07"]').click()
    _menu(page, "ch07/02-a-raven-and-a-writing-desk.md", "rename")
    box = page.locator(".sidebar-inline-rename")
    box.fill("02-the-raven.md")
    box.press("Enter")
    pop = page.locator(".pv-new-scene")
    expect(pop).to_contain_text("Rename “02-a-raven-and-a-writing-desk.md”")
    expect(pop.locator(".pv-cd-files .pv-cd-colcount")).to_have_text("1 in 1 file")
    pop.get_by_role("button", name="Rename", exact=True).click()
    toast = page.locator("#sidebarFileToast")
    expect(toast).to_contain_text("Renamed to manuscript/ch07/02-the-raven.md. Updated 1 other file.")
    assert notes.read_text(encoding="utf-8") == "See 02-the-raven.\n"
    toast.locator(".sidebar-toast-action", has_text="Undo").click()
    expect(toast).to_contain_text("has its old name again")
    assert notes.read_text(encoding="utf-8") == "See 02-a-raven-and-a-writing-desk.\n"
    assert (root / "manuscript/ch07/02-a-raven-and-a-writing-desk.md").is_file()


def test_delete_dialog_closes_the_gap_and_undo_brings_it_back(page: Page, book):
    root, server = book
    ch07 = root / "manuscript" / "ch07"
    page.goto(server.url("/"), wait_until="load")
    page.evaluate("() => setSidebarOpen(true)")
    page.locator('#sidebarTree .dir-toggle[data-path="manuscript/ch07"]').click()
    _menu(page, "ch07/02-a-raven-and-a-writing-desk.md", "delete")
    pop = page.locator(".pv-new-scene")
    expect(pop).to_contain_text("Delete “02-a-raven-and-a-writing-desk.md”")
    pop.get_by_text("Renumber the scenes after it").click()
    expect(pop.locator('.pv-chapter-row[data-from="03-the-treacle-well.md"][data-name="02-the-treacle-well.md"]')).to_have_count(1)
    pop.get_by_role("button", name="Move to trash").click()
    toast = page.locator("#sidebarFileToast")
    expect(toast).to_contain_text("to Proseview Trash. Renamed 1 file.")
    assert sorted(p.name for p in ch07.iterdir()) == ["01-a-mad-tea-party.md", "02-the-treacle-well.md", "epilogue.md"]
    toast.locator(".sidebar-toast-action", has_text="Undo").click()
    expect(toast).to_contain_text("is back")
    assert sorted(p.name for p in ch07.iterdir()) == [
        "01-a-mad-tea-party.md", "02-a-raven-and-a-writing-desk.md", "03-the-treacle-well.md", "epilogue.md"]


def test_name_box_starts_with_the_number_and_a_template_is_used(page: Page, book):
    root, server = book
    page.goto(server.url("/"), wait_until="load")
    page.evaluate("() => setSidebarOpen(true)")
    page.locator('#sidebarTree .dir-toggle[data-path="manuscript/ch07"]').click()
    _open_popover(page, "ch07/01-a-mad-tea-party.md")
    pop = page.locator(".pv-new-scene")
    box = pop.locator(".pv-cd-name")
    number = pop.locator(".pv-cd-prefix")
    expect(number).to_have_value("02")
    expect(box).to_be_focused()
    expect(pop.locator(".pv-template-value")).to_have_text("templates/scene.md")
    # Typing changes the new row in place: the lists are not rebuilt.
    expect(pop.locator(".pv-chapter-row.is-new")).to_have_count(1)
    # A file slug typed as the title reads as words.
    box.type("the-mad-hatter")
    expect(pop.locator(".pv-chapter-row.is-new .pv-chapter-title")).to_have_text("The Mad Hatter")
    box.fill("")
    pop.locator(".pv-chapter-rows").evaluate("el => { el.dataset.kept = '1'; }")
    box.type("The Dormouse Wakes")
    expect(pop.locator('.pv-chapter-row.is-new[data-name="02-the-dormouse-wakes.md"]')).to_have_count(1)
    expect(pop.locator('.pv-chapter-rows[data-kept="1"]')).to_have_count(1)
    # Backspace at the start of the name goes into the number.
    box.press("Home")
    box.press("Backspace")
    expect(number).to_be_focused()
    number.fill("01")
    expect(pop.locator('.pv-chapter-row.is-new[data-name="01-the-dormouse-wakes.md"]')).to_have_count(1)
    expect(pop.locator(".pv-new-scene-title")).to_have_text("New scene at the start of VII. A Mad Tea-Party")
    number.fill("09")
    expect(pop).to_contain_text("Pick a number from 01 to 04.")
    # Typing in the name keeps Add scene off while the number is wrong.
    box.type("!")
    page.wait_for_timeout(600)
    expect(pop.get_by_role("button", name="Add scene")).to_be_disabled()
    box.press("Backspace")
    # Enter on a wrong number, then a fix: nothing is added until Enter again.
    number.fill("08")
    number.press("Enter")
    expect(pop).to_contain_text("Pick a number from 01 to 04.")
    number.fill("01")
    expect(pop.locator('.pv-chapter-row.is-new[data-name="01-the-dormouse-wakes.md"]')).to_have_count(1)
    page.wait_for_timeout(400)
    assert not (root / "manuscript/ch07/01-the-dormouse-wakes.md").exists()
    expect(pop).to_be_visible()
    # Escape in the template menu closes only the menu.
    pop.locator(".pv-template-btn").click()
    page.keyboard.press("Escape")
    expect(pop.locator(".pv-template-menu")).to_have_count(0)
    expect(pop).to_be_visible()
    # Enter right after a new number adds the scene there, not where the
    # last preview put it.
    number.fill("03")
    box.press("Enter")
    expect(page.locator("#sidebarFileToast")).to_contain_text("Added “The Dormouse Wakes”.")
    text = (root / "manuscript/ch07/03-the-dormouse-wakes.md").read_text(encoding="utf-8")
    assert "status: idea" in text and "title: The Dormouse Wakes" in text and text.endswith("Begin The Dormouse Wakes.\n")


def test_rename_in_git_too_stages_the_renames(page: Page, book):
    import subprocess

    root, server = book

    def git(*args: str) -> str:
        return subprocess.run(["git", "-c", "user.name=T", "-c", "user.email=t@example.org", *args], cwd=root,
                              check=True, capture_output=True, text=True).stdout

    git("init", "-q")
    git("add", "-A")
    git("commit", "-qm", "book")
    page.goto(server.url("/"), wait_until="load")
    page.evaluate("() => setSidebarOpen(true)")
    page.locator('#sidebarTree .dir-toggle[data-path="manuscript/ch07"]').click()
    _open_popover(page, "ch07/01-a-mad-tea-party.md")
    pop = page.locator(".pv-new-scene")
    option = pop.locator(".pv-cd-git input")
    expect(option).to_be_visible()
    expect(option).to_be_checked()
    pop.locator(".pv-cd-name").type("The Dormouse Wakes")
    pop.get_by_role("button", name="Add scene").click()
    expect(page.locator("#sidebarFileToast")).to_contain_text("Added “The Dormouse Wakes”.")
    status = git("status", "--porcelain")
    assert "manuscript/ch07/02-a-raven-and-a-writing-desk.md -> manuscript/ch07/03-a-raven-and-a-writing-desk.md" in status
    assert "?? manuscript/ch07/02-the-dormouse-wakes.md" in status


def test_delete_lists_short_references_to_the_deleted_scene(page: Page, book):
    root, server = book
    (root / "tea-notes.md").write_text("# Tea notes\n\nThe riddle is in ch07/02.\n", encoding="utf-8")
    page.goto(server.url("/"), wait_until="load")
    page.evaluate("() => setSidebarOpen(true)")
    page.locator('#sidebarTree .dir-toggle[data-path="manuscript/ch07"]').click()
    _menu(page, "ch07/02-a-raven-and-a-writing-desk.md", "delete")
    pop = page.locator(".pv-new-scene")
    expect(pop.locator(".pv-cd-deleted-refs")).to_have_count(0)
    pop.get_by_text("Renumber the scenes after it").click()
    refs = pop.locator(".pv-cd-deleted-refs")
    expect(refs).to_contain_text("Points to the scene you’re deleting")
    row = refs.locator(".pv-cd-ref-row")
    expect(row).to_have_count(1)
    expect(row).to_contain_text("The riddle is in ch07/02.")
    expect(row).to_contain_text("line 3")
    row.click()
    expect(pop).to_have_count(0)
    assert (root / "manuscript/ch07/02-a-raven-and-a-writing-desk.md").exists()
    expect(page.locator("body")).to_contain_text("The riddle is in ch07/02.")


def test_new_chapter_after_moves_the_later_chapters_and_undo_restores(page: Page, book):
    root, server = book
    manuscript = root / "manuscript"
    chapters = sorted(p.name for p in manuscript.iterdir())
    last = chapters[-1]
    middle = chapters[-2]
    page.goto(server.url("/"), wait_until="load")
    page.evaluate("() => setSidebarOpen(true)")
    page.locator(f'#sidebarTree .dir-toggle[data-path="manuscript/{middle}"]').click(button="right")
    page.locator('#sidebarContextMenu [data-action="new-chapter-after"]').click()
    pop = page.locator(".pv-new-scene")
    expect(pop).to_contain_text(f"New chapter after “{middle}”")
    expect(pop.locator(f'.pv-chapter-row.is-after[data-from="{last}"]')).to_have_count(1)
    expect(pop.locator(".pv-cd-name")).to_have_count(1)
    expect(pop.locator(".pv-template-btn")).to_have_count(0)
    name = pop.locator(".pv-cd-name")
    expect(name).to_be_focused()
    name.type("Tea Time")
    expect(pop.locator(".pv-chapter-row.is-new .pv-chapter-title")).to_have_text("Tea Time")
    pop.get_by_role("button", name="Add chapter").click()
    toast = page.locator("#sidebarFileToast")
    expect(toast).to_contain_text("Renamed 1 chapter")
    new = [p for p in manuscript.iterdir() if p.name.endswith("tea-time")]
    assert len(new) == 1 and list(new[0].iterdir()) == []
    toast.locator(".sidebar-toast-action", has_text="Undo").click()
    expect(toast).to_contain_text("old names again")
    assert sorted(p.name for p in manuscript.iterdir()) == chapters


def test_an_empty_chapter_gets_its_first_scene_from_the_template(page: Page, book):
    root, server = book
    page.goto(server.url("/"), wait_until="load")
    page.evaluate("() => setSidebarOpen(true)")
    page.evaluate("() => sidebarApi('/api/files/create', {parent: 'manuscript', name: 'ch13', kind: 'folder'})")
    page.reload(wait_until="load")
    page.evaluate("() => setSidebarOpen(true)")
    page.locator('#sidebarTree .dir-toggle[data-path="manuscript/ch13"]').click(button="right")
    menu = page.locator("#sidebarContextMenu")
    expect(menu.locator('[data-action="new-chapter-after"]')).to_have_count(1)
    menu.locator('[data-action="new-scene-here"]').click()
    pop = page.locator(".pv-new-scene")
    expect(pop.locator('.pv-cd-prefix')).to_have_value("01")
    pop.locator(".pv-cd-name").fill("The Verdict")
    expect(pop.locator('.pv-chapter-row.is-new[data-name="01-the-verdict.md"]')).to_have_count(1)
    pop.get_by_role("button", name="Add scene").click()
    expect(page).to_have_url(re.compile("ch13%2F01-the-verdict.md"))
    text = (root / "manuscript" / "ch13" / "01-the-verdict.md").read_text(encoding="utf-8")
    assert "title: The Verdict" in text and "Begin The Verdict." in text


def test_move_to_chapter_renumbers_both_chapters_and_undo_restores(page: Page, book):
    root, server = book
    manuscript = root / "manuscript"
    before = {p: p.read_bytes() for p in manuscript.rglob("*.md")}
    page.goto(server.url("/"), wait_until="load")
    page.evaluate("() => setSidebarOpen(true)")
    page.locator('#sidebarTree .dir-toggle[data-path="manuscript/ch01"]').click()
    page.locator('#sidebarTree .file-link[data-scene-path="ch01/02-down-down-down.md"]').click(button="right")
    page.locator('#sidebarContextMenu [data-action="move-to-chapter"]').click()
    pop = page.locator(".pv-new-scene")
    expect(pop).to_contain_text("From ch01 to ch02")
    number = pop.locator(".pv-cd-prefix")
    expect(number).to_be_focused()
    number.fill("1")
    expect(pop.locator('.pv-chapter-row.is-new[data-name="01-down-down-down.md"]')).to_have_count(1)
    expect(pop.locator('.pv-chapter-row[data-from="03-drink-me.md"][data-name="02-drink-me.md"]')).to_have_count(1)
    # The chapter picker: Escape closes only the menu.
    pop.locator(".pv-template-btn").click()
    expect(pop.locator(".pv-template-menu")).to_contain_text("ch03")
    page.keyboard.press("Escape")
    expect(pop.locator(".pv-template-menu")).to_have_count(0)
    expect(pop).to_be_visible()
    pop.get_by_role("button", name="Move scene").click()
    toast = page.locator("#sidebarFileToast")
    expect(toast).to_contain_text("Moved")
    assert (manuscript / "ch02" / "01-down-down-down.md").is_file()
    assert (manuscript / "ch01" / "02-drink-me.md").is_file()
    toast.locator(".sidebar-toast-action", has_text="Undo").click()
    expect(toast).to_contain_text("back in its chapter")
    assert {p: p.read_bytes() for p in manuscript.rglob("*.md")} == before


def test_move_several_ticked_scenes_at_once_and_undo_restores(page: Page, book):
    root, server = book
    manuscript = root / "manuscript"
    (root / "story-bible" / "order.md").write_text("Fix ch01/02-03 later.\n", encoding="utf-8")
    before = {p: p.read_bytes() for p in root.rglob("*.md") if ".proseview" not in p.parts}
    page.goto(server.url("/"), wait_until="load")
    page.evaluate("() => setSidebarOpen(true)")
    page.locator('#sidebarTree .dir-toggle[data-path="manuscript/ch01"]').click()
    page.locator('#sidebarTree .file-link[data-scene-path="ch01/01-down-the-rabbit-hole.md"]').click(button="right")
    page.locator('#sidebarContextMenu [data-action="move-to-chapter"]').click()
    pop = page.locator(".pv-new-scene")
    expect(pop.locator(".pv-cd-prefix")).to_be_focused()
    pop.locator(".pv-cd-prefix").fill("1")
    pop.locator(".pv-cd-move-scenes label", has_text="03-drink-me.md").click()
    expect(pop).to_contain_text("Move 2 scenes to another chapter")
    # 02 stays in ch01 and 03 goes along: the range names both chapters now.
    expect(pop.locator(".pv-cd-split")).to_have_text("ch01/02-03 \u2192 ch01/01, ch02/02")
    expect(pop.locator('.pv-chapter-row.is-new[data-name="02-drink-me.md"]')).to_have_count(1)
    expect(pop.locator('.pv-chapter-row[data-from="02-down-down-down.md"][data-name="01-down-down-down.md"]')).to_have_count(1)
    pop.get_by_role("button", name="Move 2 scenes").click()
    toast = page.locator("#sidebarFileToast")
    expect(toast).to_contain_text("Moved 2 scenes to ch02")
    assert sorted(p.name for p in (manuscript / "ch01").iterdir()) == ["01-down-down-down.md"]
    assert (manuscript / "ch02" / "01-down-the-rabbit-hole.md").is_file()
    assert (manuscript / "ch02" / "05-a-french-mouse.md").is_file()
    assert (root / "story-bible" / "order.md").read_text(encoding="utf-8") == "Fix ch01/01, ch02/02 later.\n"
    toast.locator(".sidebar-toast-action", has_text="Undo").click()
    expect(toast).to_contain_text("back in their chapter")
    assert {p: p.read_bytes() for p in root.rglob("*.md") if ".proseview" not in p.parts} == before
