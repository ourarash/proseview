"""Browser tests for Create / Rename / Delete on non-manuscript files and folders."""

from __future__ import annotations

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
    (root / "research").mkdir()
    (root / "research" / "notes.md").write_text("Background notes.\n", encoding="utf-8")
    (root / "plans").mkdir(exist_ok=True)
    (root / "plans" / "PL-1001.md").write_text("---\ntitle: Fix pacing\n---\n\nNote.\n", encoding="utf-8")
    (root / "story-bible" / "characters").mkdir(parents=True, exist_ok=True)
    (root / "story-bible" / "characters" / "alice.md").write_text("# Alice\n", encoding="utf-8")
    server = _start_server(root, agent_bin, fake_home)
    try:
        yield root, server
    finally:
        _close_open_pages()
        _stop_server(server)


@pytest.fixture
def nested_book(tmp_path: Path, agent_bin: Path, fake_home: Path) -> Iterator[tuple[Path, ProseviewServer]]:
    root = tmp_path / "nested"
    (root / "book" / "manuscript" / "ch01").mkdir(parents=True)
    (root / "book" / "manuscript" / "ch01" / "01-open.md").write_text("---\ntitle: Open\n---\n\nHello.\n", encoding="utf-8")
    (root / "notes").mkdir()
    (root / "notes" / "ideas.md").write_text("Ideas.\n", encoding="utf-8")
    (root / ".proseview.yaml").write_text("manuscript_path: book/manuscript\n", encoding="utf-8")
    server = _start_server(root, agent_bin, fake_home)
    try:
        yield root, server
    finally:
        _close_open_pages()
        _stop_server(server)


def test_non_manuscript_folder_create_rename_and_delete(page: Page, book):
    root, server = book
    page.goto(server.url("/"), wait_until="load")
    page.evaluate("() => setSidebarOpen(true)")
    tree = page.locator("#sidebarTree")
    menu = page.locator("#sidebarContextMenu")

    # Protected entries hide Rename and Delete.
    tree.locator('.dir-toggle[data-path="manuscript"]').click(button="right")
    expect(menu.locator('[data-action="new-file"]')).to_be_visible()
    expect(menu.locator('[data-action="rename"]')).to_have_count(0)
    expect(menu.locator('[data-action="delete"]')).to_have_count(0)
    page.keyboard.press("Escape")

    tree.locator('.file-link[data-path=".proseview.yaml"]').click(button="right")
    expect(menu.locator('[data-action="rename"]')).to_have_count(0)
    expect(menu.locator('[data-action="delete"]')).to_have_count(0)
    page.keyboard.press("Escape")

    # Non-manuscript folder offers Create, Rename, Delete.
    tree.locator('.dir-toggle[data-path="research"]').click(button="right")
    expect(menu.locator('[data-action="new-file"]')).to_be_visible()
    expect(menu.locator('[data-action="new-folder"]')).to_be_visible()
    expect(menu.locator('[data-action="rename"]')).to_be_visible()
    expect(menu.locator('[data-action="delete"]')).to_be_visible()

    menu.locator('[data-action="new-file"]').click()
    dialog = page.get_by_role("dialog", name="New file")
    options = dialog.get_by_label("Location").evaluate("s => Array.from(s.options, o => o.value)")
    assert "" in options and "research" in options
    dialog.get_by_label("Name").fill("sources")
    dialog.get_by_role("button", name="Create", exact=True).click()
    page.wait_for_function("() => decodeURIComponent(location.hash).includes('research/sources.md')")
    assert (root / "research" / "sources.md").is_file()

    # Rename non-manuscript top-level folder.
    tree.locator('.dir-toggle[data-path="research"]').click(button="right")
    menu.locator('[data-action="rename"]').click()
    rename_input = tree.locator(".sidebar-inline-rename")
    rename_input.fill("background")
    rename_input.press("Enter")
    expect(tree.locator('.dir-toggle[data-path="background"]')).to_be_visible()
    assert (root / "background" / "sources.md").is_file()
    assert not (root / "research").exists()

    # Delete non-manuscript top-level folder (inline two-step confirm).
    tree.locator('.dir-toggle[data-path="background"]').click(button="right")
    menu.locator('[data-action="delete"]').click()
    delete_btn = menu.locator('[data-action="delete"]')
    expect(delete_btn).to_contain_text("Move folder and contents to trash")
    delete_btn.click()
    expect(tree.locator('.dir-toggle[data-path="background"]')).to_have_count(0)
    assert not (root / "background").exists()
    assert list((root / ".proseview" / "trash").rglob("background/sources.md"))


def test_plans_and_characters_folders_show_warnings(page: Page, book):
    root, server = book
    page.goto(server.url("/"), wait_until="load")
    page.evaluate("() => setSidebarOpen(true)")
    tree = page.locator("#sidebarTree")
    menu = page.locator("#sidebarContextMenu")
    pop = page.locator(".pv-confirm-popover")

    # Delete warning for plans/.
    tree.locator('.dir-toggle[data-path="plans"]').click(button="right")
    menu.locator('[data-action="delete"]').click()
    expect(pop).to_be_visible()
    expect(pop).to_contain_text("Plans in plans/ will no longer appear in Plans")
    page.keyboard.press("Escape")
    expect(pop).to_have_count(0)
    assert (root / "plans").is_dir()

    # Delete warning for story-bible/ (ancestor of story-bible/characters/).
    tree.locator('.dir-toggle[data-path="story-bible"]').click(button="right")
    menu.locator('[data-action="delete"]').click()
    expect(pop).to_be_visible()
    expect(pop).to_contain_text("story-bible/characters/")
    page.keyboard.press("Escape")
    expect(pop).to_have_count(0)
    assert (root / "story-bible").is_dir()

    # Rename warning for plans/ opens the rename dialog with the warning.
    tree.locator('.dir-toggle[data-path="plans"]').click(button="right")
    menu.locator('[data-action="rename"]').click()
    rename_input = tree.locator(".sidebar-inline-rename")
    rename_input.fill("roadmap")
    rename_input.press("Enter")
    dlg = page.locator(".pv-new-scene")
    expect(dlg).to_be_visible()
    expect(dlg.locator(".pv-new-scene-note.is-warning")).to_contain_text("PL- numbers")
    page.keyboard.press("Escape")
    expect(dlg).to_have_count(0)
    assert (root / "plans").is_dir()

    # Rename story-bible/ offers to update characters_path and Undo reverts both.
    config_file = root / ".proseview.yaml"
    original_cfg = config_file.read_text(encoding="utf-8")
    tree.locator('.dir-toggle[data-path="story-bible"]').click(button="right")
    menu.locator('[data-action="rename"]').click()
    rename_input = tree.locator(".sidebar-inline-rename")
    rename_input.fill("bible")
    rename_input.press("Enter")
    expect(dlg).to_be_visible()
    chars_opt = dlg.locator("label.pv-cd-git", has_text="Update characters_path (bible/characters)")
    expect(chars_opt).to_be_visible()
    expect(chars_opt.locator("input")).to_be_checked()
    dlg.get_by_role("button", name="Rename", exact=True).click()
    expect(tree.locator('.dir-toggle[data-path="bible"]')).to_be_visible()
    assert "characters_path: bible/characters" in config_file.read_text(encoding="utf-8")
    toast = page.locator("#sidebarFileToast")
    toast.locator(".sidebar-toast-action", has_text="Undo").click()
    expect(tree.locator('.dir-toggle[data-path="story-bible"]')).to_be_visible()
    assert config_file.read_text(encoding="utf-8") == original_cfg


def test_nested_manuscript_ancestor_is_protected_in_ui(page: Page, nested_book):
    _root, server = nested_book
    page.goto(server.url("/"), wait_until="load")
    page.evaluate("() => setSidebarOpen(true)")
    tree = page.locator("#sidebarTree")
    menu = page.locator("#sidebarContextMenu")

    tree.locator('.dir-toggle[data-path="book"]').click(button="right")
    expect(menu.locator('[data-action="new-file"]')).to_be_visible()
    expect(menu.locator('[data-action="rename"]')).to_have_count(0)
    expect(menu.locator('[data-action="delete"]')).to_have_count(0)
    page.keyboard.press("Escape")

    tree.locator('.dir-toggle[data-path="notes"]').click(button="right")
    expect(menu.locator('[data-action="rename"]')).to_be_visible()
    expect(menu.locator('[data-action="delete"]')).to_be_visible()
