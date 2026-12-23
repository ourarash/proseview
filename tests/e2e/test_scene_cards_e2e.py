"""Browser tests for the Overview scene cards as a place to plan: chapter
headings, the per-card menu (cases, a TODO, the planning note, status, a new
scene after this one) and adding a scene at the end of a chapter.

Opt-in, like the rest of the browser tier: ``pytest -m e2e_browser``.
"""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Iterator

import pytest
import yaml

pytest.importorskip("playwright.sync_api", reason="pip install -e '.[e2e]'")

from playwright.sync_api import Page, expect  # noqa: E402

from proseview.cases import create_case  # noqa: E402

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
    shutil.copytree(DEMO, root, ignore=shutil.ignore_patterns("exports", ".proseview"))
    create_case(root, {"title": "Set up the key", "scenes": [SCENE_A]})
    server = _start_server(root, agent_bin, fake_home)
    try:
        yield server
    finally:
        _close_open_pages()
        _stop_server(server)


def _fm(path: Path) -> dict:
    return yaml.safe_load(path.read_text(encoding="utf-8").split("---")[1])


def _open_cards(page: Page, server: ProseviewServer) -> None:
    page.goto(server.url("/"), wait_until="load")
    page.click("#sceneViewCardsBtn")
    expect(page.locator("#sceneCardsGrid .scene-cards-chapter")).to_have_count(12)


def test_card_menu_edits_frontmatter_and_keeps_focus(page: Page, cards_server: ProseviewServer):
    _open_cards(page, cards_server)
    scene_file = cards_server.root / "manuscript" / SCENE_A
    card = page.locator(f'.scene-overview-card[data-scene-path="{SCENE_A}"]')
    more = card.locator(".scene-card-more")

    # The linked case shows on the card and in its menu.
    expect(card.locator(".scene-card-cases")).to_have_text("CS-1001")

    more.click()
    menu = page.locator("#sceneCardMenu")
    expect(menu).to_be_visible()
    expect(menu.locator(".scene-card-menu-case")).to_contain_text("Set up the key")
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
    expect(page.locator(".scene-card-prompt-input")).to_be_focused()
    page.keyboard.type("The Bottle")
    page.keyboard.press("Enter")

    # The page comes back to the cards, at the new scene, typing its summary.
    page.wait_for_load_state("load")
    new_card = page.locator('.scene-overview-card[data-scene-path="ch01/01a-the-bottle.md"]')
    expect(new_card).to_be_visible()
    expect(page.locator(".scene-card-field-input[data-field='summary']")).to_be_focused()
    page.keyboard.type("Alice finds a bottle.")
    page.keyboard.press("Enter")
    expect(new_card.locator(".scene-overview-card-summary")).to_contain_text("Alice finds a bottle.")

    assert sorted(p.name for p in ch01.iterdir()) == [before[0], "01a-the-bottle.md", *before[1:]]
    fm = _fm(ch01 / "01a-the-bottle.md")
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
