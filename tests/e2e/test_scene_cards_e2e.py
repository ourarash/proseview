"""Browser tests for the Overview scene cards as a place to plan: chapter
headings, the per-card menu (plans, a TODO, the planning note, status, a new
scene after this one) and adding a scene at the end of a chapter.

Opt-in, like the rest of the browser tier: ``pytest -m e2e_browser``.
"""

from __future__ import annotations

import re
import shutil
from pathlib import Path
from typing import Iterator

import pytest
import yaml

pytest.importorskip("playwright.sync_api", reason="pip install -e '.[e2e]'")

from playwright.sync_api import Page, expect  # noqa: E402

from proseview.plans import create_plan  # noqa: E402

from .conftest import (  # noqa: E402
    REPO_ROOT,
    ProseviewServer,
    _close_open_pages,
    _start_server,
    _stop_server,
)

pytestmark = pytest.mark.e2e_browser

DEMO = REPO_ROOT / "fixtures" / "demo-book"
SCENE_A = "ch01/01-down-the-rabbit-hole.md"


@pytest.fixture
def cards_server(tmp_path: Path, agent_bin: Path, fake_home: Path) -> Iterator[ProseviewServer]:
    root = tmp_path / "alice"
    # Without the sample plans, so the one made here is the scene's only plan.
    shutil.copytree(DEMO, root, ignore=shutil.ignore_patterns("exports", ".proseview", "PL-*.md"))
    create_plan(root, {"title": "Set up the key", "scenes": [SCENE_A]})
    server = _start_server(root, agent_bin, fake_home)
    try:
        yield server
    finally:
        _close_open_pages()
        _stop_server(server)


def _fm(path: Path) -> dict:
    return yaml.safe_load(path.read_text(encoding="utf-8").split("---")[1])


def _open_cards(page: Page, server: ProseviewServer) -> None:
    page.goto(server.url("/#/tab/outline"), wait_until="load")
    page.click("#sceneViewCardsBtn")
    expect(page.locator("#sceneCardsGrid .scene-cards-chapter")).to_have_count(12)


def test_card_menu_edits_frontmatter_and_keeps_focus(page: Page, cards_server: ProseviewServer):
    _open_cards(page, cards_server)
    scene_file = cards_server.root / "manuscript" / SCENE_A
    card = page.locator(f'.scene-overview-card[data-scene-path="{SCENE_A}"]')
    more = card.locator(".scene-card-more")

    # The linked plan shows on the card and in its menu.
    expect(card.locator(".scene-card-plans")).to_have_text("PL-1001")

    more.click()
    menu = page.locator("#sceneCardMenu")
    expect(menu).to_be_visible()
    expect(menu.locator(".scene-card-menu-plan")).to_contain_text("Set up the key")
    page.keyboard.press("Escape")
    expect(menu).to_be_hidden()
    expect(more).to_be_focused()

    # A TODO goes into the frontmatter's todos: list.
    more.click()
    page.get_by_role("button", name="Add a TODO…").click()
    expect(page.locator(".scene-card-prompt-input")).to_be_focused()
    page.keyboard.type("Plant the key earlier")
    page.keyboard.press("Enter")
    expect(card.locator(".todo-badge")).to_have_text("1 todo")
    assert _fm(scene_file)["todos"] == ["Plant the key earlier"]
    expect(card.locator(".scene-card-more")).to_be_focused()

    # Status, from the statuses the book uses plus sketch.
    card.locator(".scene-card-more").click()
    page.locator("#sceneCardMenu .scene-card-menu-status", has_text="sketch").click()
    expect(card.locator(".status-badge")).to_have_text("sketch")
    assert _fm(scene_file)["status"] == "sketch"

    # The planning note gets a row of its own.
    card.locator(".scene-card-more").click()
    page.get_by_role("button", name="Add a planning note").click()
    page.keyboard.type("Keep the label visible")
    page.keyboard.press("Enter")
    expect(card.locator(".scene-overview-card-note")).to_contain_text("Keep the label visible")
    fm = _fm(scene_file)
    assert fm["note"] == "Keep the label visible"
    assert fm["goal"] == "Alice wants something to happen"  # the rest is untouched


def test_new_scenes_go_between_cards_and_at_chapter_ends(page: Page, cards_server: ProseviewServer):
    _open_cards(page, cards_server)
    ch01 = cards_server.root / "manuscript" / "ch01"
    before = sorted(p.name for p in ch01.iterdir())

    page.locator(f'.scene-overview-card[data-scene-path="{SCENE_A}"] .scene-card-more').click()
    page.get_by_role("button", name="New scene after this…").click()
    # The scenes after it are renumbered, so the change is shown first.
    pop = page.locator(".pv-new-scene")
    expect(pop.locator(".pv-cd-name")).to_be_focused()
    page.keyboard.type("The Bottle")
    expect(pop.locator('.pv-chapter-row[data-from="02-down-down-down.md"][data-name="03-down-down-down.md"]')).to_have_count(1)
    expect(pop.locator('.pv-chapter-row.is-new[data-name="02-the-bottle.md"]')).to_have_count(1)
    page.keyboard.press("Enter")

    # The page comes back to the cards, at the new scene, typing its summary.
    page.wait_for_load_state("load")
    new_card = page.locator('.scene-overview-card[data-scene-path="ch01/02-the-bottle.md"]')
    expect(new_card).to_be_visible()
    expect(page.locator(".scene-card-field-input[data-field='summary']")).to_be_focused()
    page.keyboard.type("Alice finds a bottle.")
    page.keyboard.press("Enter")
    expect(new_card.locator(".scene-overview-card-summary")).to_contain_text("Alice finds a bottle.")

    assert sorted(p.name for p in ch01.iterdir()) == [
        before[0], "02-the-bottle.md", "03-down-down-down.md", "04-drink-me.md"]
    fm = _fm(ch01 / "02-the-bottle.md")
    assert fm["status"] == "sketch" and fm["chapter"] == "I. Down the Rabbit-Hole"
    assert fm["summary"] == "Alice finds a bottle."

    page.get_by_role("button", name="Add a scene at the end of II. The Pool of Tears").click()
    expect(page.locator(".scene-card-prompt-input")).to_be_focused()
    page.keyboard.type("Dry Again")
    page.keyboard.press("Enter")
    page.wait_for_load_state("load")
    expect(page.locator('.scene-overview-card[data-scene-path="ch02/04-dry-again.md"]')).to_be_visible()

    # Escape puts the heading button back without adding anything.
    add = page.get_by_role("button", name="Add a scene at the end of III. A Caucus-Race and a Long Tale")
    add.click()
    expect(page.locator(".scene-card-prompt-input")).to_be_focused()
    page.keyboard.type("Never mind")
    page.keyboard.press("Escape")
    expect(add).to_be_focused()
    assert len(list((cards_server.root / "manuscript" / "ch03").iterdir())) == 3


def test_filters_hide_empty_chapter_headings(page: Page, cards_server: ProseviewServer):
    _open_cards(page, cards_server)
    page.select_option("#issueFilter", "todos")
    shown = page.locator("#sceneCardsGrid .scene-cards-chapter:visible")
    cards = page.locator("#sceneCardsGrid .scene-overview-card:visible")
    assert 0 < shown.count() <= cards.count() < 12


def test_table_or_cards_survives_a_reload(page: Page, cards_server: ProseviewServer):
    _open_cards(page, cards_server)
    page.reload(wait_until="load")
    expect(page.locator("#sceneCardsGrid")).to_be_visible()
    expect(page.locator("#sceneViewCardsBtn")).to_have_attribute("aria-pressed", "true")
    page.click("#sceneViewTableBtn")
    page.reload(wait_until="load")
    expect(page.locator("#sceneTable")).to_be_visible()
    expect(page.locator("#sceneCardsGrid")).to_be_hidden()


def test_board_lays_chapters_out_as_columns(page: Page, cards_server: ProseviewServer):
    _open_cards(page, cards_server)
    page.click("#sceneViewBoardBtn")
    cols = page.locator("#sceneCardsGrid .scene-board-col")
    expect(cols).to_have_count(12)
    first = cols.first
    expect(first.locator(".scene-cards-chapter h3")).to_have_text("I. Down the Rabbit-Hole")
    expect(first.locator(".scene-overview-card")).to_have_count(3)
    # Adding a scene sits at the foot of the column.
    expect(first.locator(":scope > .scene-cards-add")).to_be_visible()
    expect(first.locator(".scene-overview-card-sub").first).to_be_hidden()
    # The card menu works here too, and the choice survives a reload.
    more = first.locator(".scene-card-more").first
    more.click()
    expect(page.locator("#sceneCardMenu")).to_be_visible()
    page.keyboard.press("Escape")
    expect(more).to_be_focused()
    page.reload(wait_until="load")
    expect(page.locator("#sceneCardsGrid .scene-board-col")).to_have_count(12)
    expect(page.locator("#sceneViewBoardBtn")).to_have_attribute("aria-pressed", "true")


def test_grid_rows_storylines_and_characters_by_chapter(page: Page, cards_server: ProseviewServer):
    _open_cards(page, cards_server)
    page.click("#sceneViewGridBtn")
    grid = page.locator("#sceneGridView .scene-grid")
    expect(grid).to_be_visible()
    expect(grid.locator(".scene-grid-colhead")).to_have_count(12)
    expect(page.locator("#issueFilter")).to_be_disabled()
    heads = grid.locator(".scene-grid-section-head")
    expect(heads.first).to_contain_text("Storylines")
    alice = grid.locator(".scene-grid-rowhead", has_text="Alice").first
    expect(alice).to_be_visible()
    # A chip opens its scene.
    grid.locator(".scene-grid-chip").first.click()
    expect(page.locator("#sceneModal")).to_be_visible()
    page.go_back()
    expect(grid.locator(".scene-grid-remove").first).to_be_visible()
    # Hiding a character row and adding it back, kept across a reload.
    rows_before = grid.locator(".scene-grid-rowhead").count()
    grid.locator(".scene-grid-remove").last.click()
    expect(grid.locator(".scene-grid-rowhead")).to_have_count(rows_before - 1)
    expect(page.locator(".scene-grid-add")).to_be_focused()
    page.reload(wait_until="load")
    expect(page.locator("#sceneGridView .scene-grid-rowhead")).to_have_count(rows_before - 1)
    expect(page.locator("#sceneViewGridBtn")).to_have_attribute("aria-pressed", "true")
    # Make an arc opens the Arcs tab's form with the character chosen.
    page.locator("#sceneGridView .scene-grid-rowhead", has_text="Alice").first.get_by_role("button", name="Make an arc").click()
    expect(page.locator(".arcs-form")).to_be_visible()
    expect(page.locator(".arcs-form select").first).to_have_value("Alice")
    page.goto(cards_server.base_url + "/#/tab/outline")
    page.click("#sceneViewTableBtn")
    expect(page.locator("#issueFilter")).to_be_enabled()


def test_grid_keeps_split_chapters_apart_and_follows_the_arcs(page: Page, cards_server: ProseviewServer):
    _open_cards(page, cards_server)
    page.click("#sceneViewGridBtn")
    grid = page.locator("#sceneGridView")
    expect(grid.locator(".scene-grid-colhead")).to_have_count(12)
    # The first and last scenes share a chapter name; each keeps its place.
    page.evaluate("""() => { meta[paths[0]].chapter = meta[paths[paths.length - 1]].chapter = 'Loose';
        window.proseviewGrid.render(document.getElementById('sceneGridView')); }""")
    names = grid.locator(".scene-grid-colname").all_inner_texts()
    assert names[0] == names[-1] == "Loose"
    page.evaluate("""() => window.proseviewGrid.setArcs([{id: 'a', name: 'Trust', scenes: [], turns: []}])""")
    expect(grid.locator(".scene-grid-rowhead", has_text="Trust")).to_be_visible()


def test_grid_that_will_not_load_can_be_tried_again(page: Page, cards_server: ProseviewServer):
    _open_cards(page, cards_server)
    page.route("**/assets/lazy/grid.js*", lambda r: r.abort())
    page.click("#sceneViewGridBtn")
    expect(page.locator("#sceneGridView")).to_contain_text("could not load")
    page.unroute("**/assets/lazy/grid.js*")
    page.click("#sceneViewGridBtn")
    expect(page.locator("#sceneGridView .scene-grid")).to_be_visible()


def test_todos_are_added_to_every_way_of_writing_the_list(page: Page, cards_server: ProseviewServer):
    _open_cards(page, cards_server)
    page.locator(".scene-card-more").first.click()
    expect(page.locator("#sceneCardMenu")).to_be_visible()
    add = lambda text: yaml.safe_load(page.evaluate("t => proseviewCardTools.appendTodo(t, 'New')", text))
    assert add("title: A\ntodos: []\nstatus: draft") == {"title": "A", "todos": ["New"], "status": "draft"}
    assert add("todos:\n  - one\n\n  # later\n  - two\n\nstatus: draft") == {"todos": ["one", "two", "New"], "status": "draft"}


def test_adding_a_scene_waits_for_unsaved_work(page: Page, cards_server: ProseviewServer):
    _open_cards(page, cards_server)
    page.evaluate("() => { fileEdit.dirty = true; }")
    page.get_by_role("button", name="Add a scene at the end of II. The Pool of Tears").click()
    expect(page.locator(".scene-card-prompt-input")).to_be_focused()
    page.keyboard.type("Dry Again")
    page.keyboard.press("Enter")
    expect(page.locator(".scene-card-prompt-error")).to_contain_text("Save or cancel")
    assert not (cards_server.root / "manuscript" / "ch02" / "04-dry-again.md").exists()
    page.evaluate("() => { fileEdit.dirty = false; }")


def test_the_first_menu_opens_even_if_its_card_is_redrawn_meanwhile(page: Page, cards_server: ProseviewServer):
    held = []
    page.route("**/assets/lazy/card-tools.js*", lambda r: held.append(r))
    _open_cards(page, cards_server)
    with page.expect_request("**/assets/lazy/card-tools.js*"):
        page.locator(".scene-card-more").first.click()
    page.evaluate("p => rerenderOverviewSceneCard(p)", SCENE_A)
    held[0].continue_()
    expect(page.locator("#sceneCardMenu")).to_be_visible()


def test_cards_keep_a_chapter_on_one_row_until_wrap_is_on(page: Page, cards_server: ProseviewServer):
    page.set_viewport_size({"width": 900, "height": 900})
    _open_cards(page, cards_server)
    wrap = page.locator("#sceneCardsWrapBtn")
    expect(wrap).to_be_visible()
    expect(wrap).to_have_attribute("aria-pressed", "false")
    body = page.locator(".scene-cards-lane-body").nth(3)  # four scenes
    tops = body.locator(".scene-overview-card").evaluate_all("cs => cs.map(c => Math.round(c.getBoundingClientRect().top))")
    assert len(set(tops)) == 1
    assert body.evaluate("b => b.scrollWidth > b.clientWidth")
    expect(body).to_have_class(re.compile(r"\bhas-more\b"))
    body.evaluate("b => { b.scrollLeft = b.scrollWidth; b.dispatchEvent(new Event('scroll')); }")
    expect(body).not_to_have_class(re.compile(r"\bhas-more\b"))
    wrap.click()
    expect(wrap).to_have_attribute("aria-pressed", "true")
    tops = body.locator(".scene-overview-card").evaluate_all("cs => cs.map(c => Math.round(c.getBoundingClientRect().top))")
    assert len(set(tops)) > 1
    page.reload(wait_until="load")
    expect(page.locator("#sceneCardsWrapBtn")).to_have_attribute("aria-pressed", "true")
    page.click("#sceneViewTableBtn")
    expect(page.locator("#sceneCardsWrapBtn")).to_be_hidden()


def test_overview_scenes_list_folds_chapters_and_opens_a_scene(page: Page, cards_server: ProseviewServer):
    page.goto(cards_server.url("/#/tab/overview"), wait_until="load")
    box = page.locator("#overviewScenes")
    chapters = box.locator(".ov-scenes-chapter")
    expect(chapters).to_have_count(12)
    # One chapter open (the one last edited), with "you stopped here" in it.
    expect(box.locator('.ov-scenes-chapter[aria-expanded="true"]')).to_have_count(1)
    expect(box.locator(".ov-scene.is-here")).to_have_count(1)
    expect(box.locator(".ov-scene:visible")).to_have_count(3)
    # Opening another chapter adds its rows; the page has no inner scroll box.
    chapters.nth(1).click()
    expect(chapters.nth(1)).to_have_attribute("aria-expanded", "true")
    assert box.evaluate("el => getComputedStyle(el).overflowY") == "visible"
    # / jumps to Find; matches show from every chapter; ↓ and Enter open one.
    page.locator("body").click(position={"x": 5, "y": 5})
    page.keyboard.press("/")
    expect(page.locator("#overviewScenesFind")).to_be_focused()
    page.keyboard.type("rabbit")
    expect(box.locator(".ov-scene:visible")).to_have_count(2)
    page.keyboard.press("ArrowDown")
    page.keyboard.press("Enter")
    expect(page.locator("#sceneModal")).to_be_visible()
    assert page.evaluate("document.documentElement.dataset.view") == "scene"
    # The TODOs filter keeps only scenes with an open TODO.
    page.go_back()
    box.locator("#overviewScenesFind").fill("")
    box.get_by_role("button", name="TODOs", exact=True).click()
    for row in box.locator(".ov-scene:visible").all():
        expect(row.locator(".ov-scenes-todo")).not_to_have_text("")
    box.get_by_role("button", name="Edit in Outline →").click()
    expect(page.locator("#tab-outline")).to_be_visible()


def test_undo_after_a_new_scene_from_the_cards_stays_on_the_cards(page: Page, cards_server: ProseviewServer):
    _open_cards(page, cards_server)
    ch01 = cards_server.root / "manuscript" / "ch01"
    before = sorted(p.name for p in ch01.iterdir())
    page.locator(f'.scene-overview-card[data-scene-path="{SCENE_A}"] .scene-card-more').click()
    page.get_by_role("button", name="New scene after this…").click()
    expect(page.locator(".pv-new-scene .pv-cd-name")).to_be_focused()
    # Enter at once: the scene is added when its preview comes back.
    page.keyboard.type("The Bottle")
    page.keyboard.press("Enter")
    page.wait_for_load_state("load")
    expect(page.locator('.scene-overview-card[data-scene-path="ch01/02-the-bottle.md"]')).to_be_visible()
    page.locator("#sidebarFileToast .sidebar-toast-action", has_text="Undo").click()
    expect(page.locator("#sidebarFileToast")).to_contain_text("Undone.")
    assert page.evaluate("location.hash") == "#/tab/outline"
    assert sorted(p.name for p in ch01.iterdir()) == before
