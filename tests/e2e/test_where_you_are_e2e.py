"""From inside a scene, search and Find and replace start with where you are."""

from __future__ import annotations

import pytest

pytest.importorskip("playwright.sync_api", reason="pip install -e '.[e2e]'")
from playwright.sync_api import expect  # noqa: E402

pytestmark = pytest.mark.e2e_browser


@pytest.fixture
def lantern_server(tmp_path, agent_bin, fake_home):
    from .conftest import _start_server, _stop_server, _close_open_pages
    root = tmp_path / "book"
    (root / "manuscript").mkdir(parents=True)
    for chapter in ("ch01", "ch02"):
        for i in (1, 2):
            path = root / "manuscript" / chapter / f"0{i}-scene.md"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(f"---\ntitle: {chapter} scene {i}\n---\n\nA lantern hung in {chapter} scene {i}.\n",
                            encoding="utf-8")
    server = _start_server(root, agent_bin, fake_home)
    try:
        yield server
    finally:
        _close_open_pages()
        _stop_server(server)


def _open(page, server, rel):
    page.goto(f"{server.base_url}#/scene/{rel}", wait_until="load")
    page.wait_for_selector("#sceneModal", state="visible")
    page.wait_for_selector("#sceneProseHost .ProseMirror")


def test_search_from_a_scene_lists_it_then_its_chapter_first(page, lantern_server):
    _open(page, lantern_server, "ch02/02-scene.md")
    page.evaluate("focusSearch()")
    expect(page.locator("#searchPaletteTitle")).to_have_text("Search the book")
    page.keyboard.type("lantern")
    prose = page.locator("#searchPalette .search-row").filter(has_text="lantern hung")
    expect(prose).to_have_count(4)
    order = [t.split("·")[0].strip() for t in prose.locator(".search-row-secondary").all_inner_texts()]
    assert order == ["ch02/02-scene.md", "ch02/01-scene.md", "ch01/01-scene.md", "ch01/02-scene.md"], order


def test_find_and_replace_from_a_scene_offers_that_scene_and_chapter(page, lantern_server):
    _open(page, lantern_server, "ch02/02-scene.md")
    page.evaluate("openBookReplace('')")
    scope = page.locator("#replaceScope")
    expect(scope).to_have_value("scenes")
    assert scope.locator("option").all_inner_texts() == ["All scenes", "Scenes and notes", "This scene", "This chapter"]
    page.fill("#replaceFind", "lantern")
    page.fill("#replaceWith", "lamp")
    scope.select_option("chapter")
    expect(page.locator("#replaceResults")).to_contain_text("ch02/01-scene.md")
    expect(page.locator("#replaceApplyBtn")).to_be_enabled()
    expect(page.locator("#replaceResults")).not_to_contain_text("ch01")
    page.locator("#replaceApplyBtn").click()
    root = lantern_server.root / "manuscript"
    expect(page.locator("#replaceStatus")).to_contain_text("Replaced 2 matches in 2 files")
    assert "lamp" in (root / "ch02" / "01-scene.md").read_text(encoding="utf-8")
    assert "lantern" in (root / "ch01" / "01-scene.md").read_text(encoding="utf-8")
    page.keyboard.press("Escape")
    # From Overview there is no scene to stay within.
    page.evaluate("closeSceneModal({home: true})")
    page.evaluate("openBookReplace('')")
    assert scope.locator("option").all_inner_texts() == ["All scenes", "Scenes and notes"]
