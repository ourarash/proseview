"""Links across scenes: the Links tab and "Elsewhere in the book" beside a scene."""
import json
import re

import pytest

pytest.importorskip('playwright.sync_api')
from playwright.sync_api import expect

from .test_browser_e2e import open_scene
from .test_info_tooltips_e2e import assert_readable

pytestmark = pytest.mark.e2e_browser

OPENING, WALK = "ch01/01-opening.md", "ch01/02-walk.md"
LINK = {"id": "safe", "what": "The stuck safe", "source": "agent",
        "setup": {"path": OPENING, "quote": "stared at the safe"},
        "payoff": {"path": WALK, "quote": "The river did not care about a broken safe"}}


def _seed(server):
    path = server.root / ".proseview" / "setup_links.json"
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps({"schema_version": 1, "scenes": {}, "links": [LINK], "dismissed": [], "updated_at": ""}))
    return path


def _links(page, server):
    page.goto(f"{server.base_url}#/tab/links", wait_until="load")
    page.wait_for_selector(".setup-links-panel .setup-links-bar")
    return page.locator("#linksRoot")


def _quote(root, text):
    return root.locator(".links-quote", has_text=text)


def _beats(page, server, rel):
    open_scene(page, server, rel)
    page.evaluate("() => showScenePanelTab('beats')")
    host = page.locator("#sceneBeatMapPane .setup-links-scene")
    expect(host).to_contain_text("Elsewhere in the book")
    return host


def test_nothing_loads_until_the_tab_opens(page, server):
    asked = []
    page.on("request", lambda r: asked.append(r.url) if "setup-links" in r.url else None)
    page.goto(f"{server.base_url}#/tab/timeline", wait_until="load")
    page.wait_for_selector(".story-map")
    assert asked == []
    page.locator("#activityBar").get_by_role("button", name="Links").click()
    expect(page.locator("#linksRoot")).to_contain_text("Find what one scene sets up")


def test_find_links_and_open_one_side_by_side(page, server):
    root = _links(page, server)
    root.get_by_role("button", name="Find links").click()
    expect(root).to_contain_text("1 link · 5 scenes read", timeout=30000)
    expect(root.locator(".links-arrow")).to_have_count(1)

    # Pointing at one end lights the other and the arrow between them.
    _quote(root, "stared at the safe").hover()
    expect(root.locator(".links-quote.is-on")).to_have_count(2)
    for text in ("Echo", "88% confidence", "Rena stares at the safe, and the river ignores it."):
        expect(root.locator(".links-why")).to_contain_text(text)
    expect(root.locator(".links-arrow.is-echo")).to_have_count(1)
    expect(root.locator(".links-arrow text")).to_be_visible()
    expect(root.locator(".links-arrow text")).to_have_text("88%")

    _quote(root, "stared at the safe").focus()
    page.keyboard.press("Enter")
    page.keyboard.press("Enter")
    expect(root.locator('[data-end="setup"] mark')).to_have_text("stared at the safe")
    expect(root.locator('[data-end="setup"]')).to_contain_text("First")
    expect(root.locator(".links-why-open")).to_contain_text("Rena stares at the safe")
    expect(root.locator('[data-end="payoff"] mark')).to_have_text("The river did not care about a broken safe")
    expect(root.locator(".links-arrow")).to_have_count(1)
    expect(root.get_by_role("button", name="← Links")).to_be_focused()
    # Each side is the whole scene, opened at the linked words.
    expect(root.locator('[data-end="setup"]')).to_contain_text("We open on time")
    for mark in root.locator("mark").all():
        expect(mark).to_be_in_viewport()

    page.keyboard.press("Escape")
    expect(_quote(root, "stared at the safe")).to_be_focused()
    _quote(root, "broken safe").click()
    root.get_by_role("button", name="Side by side").click()
    root.get_by_role("button", name="Go to this quote in Walk to the Pier").click()
    expect(page).to_have_url(re.compile("02-walk"))


def test_a_search_says_what_it_is_doing(page, server):
    job = {"active": True, "stage": "check", "done": 1, "total": 4, "found": 1, "failed": 0, "error": "", "stopped": False,
           "doing": ["Comparing Opening Ledger with The Argument"], "recent": ["The stuck safe"]}
    answer = {"ok": True, "links": [], "read": 0, "pending": [], "again": 0, "unexplained": 0, "using": {"agent": "claude", "model": "", "effort": ""}, "updated_at": "", "job": job}
    page.route("**/api/setup-links", lambda route: route.fulfill(json=answer))
    root = _links(page, server)
    expect(root).to_contain_text("Comparing Opening Ledger with The Argument…")
    expect(root).to_contain_text("Just found: The stuck safe")
    status = root.get_by_text("Checking matches · 1 of 4 · 1 found")
    expect(status).to_have_css("animation-name", "links-sweep")
    page.emulate_media(reduced_motion="reduce")
    expect(status).to_have_css("animation-name", "none")
    expect(root.get_by_role("button", name="Stop")).to_be_visible()


def test_close_a_scene_and_show_one_scene(page, server):
    _seed(server)
    root = _links(page, server)
    head = root.get_by_role("button", name=re.compile("Opening Ledger"))
    expect(head).to_contain_text("Chapter 1 · Scene 1 · 1 link")
    expect(root.locator('.links-scene[data-side="payoff"]')).to_contain_text("Chapter 1 · Scene 2 · 1 link")
    head.click()
    expect(_quote(root, "stared at the safe")).to_have_count(0)
    expect(head).to_be_focused()
    # The arrow now leaves from the scene's name.
    expect(root.locator(".links-arrow")).to_have_count(1)
    root.get_by_label("Show", exact=True).select_option(WALK)
    expect(root.locator(".links-scene")).to_have_count(2)


def test_dismiss_a_link_and_undo_it(page, server):
    store = _seed(server)
    root = _links(page, server)
    _quote(root, "stared at the safe").click()
    root.get_by_role("button", name="Side by side").click()
    root.get_by_role("button", name="Not a link").click()
    expect(root).to_contain_text("Removed “The stuck safe”.")
    assert json.loads(store.read_text())["links"] == []
    root.get_by_role("button", name="Undo").click()
    expect(root.locator(".links-quote")).to_have_count(2)
    expect(root).not_to_contain_text("Removed")


def test_a_scene_shows_its_links_without_a_beat_map_and_takes_new_ones(page, server):
    store = _seed(server)
    host = _beats(page, server, WALK)
    expect(host).to_contain_text("← from Opening Ledger")

    host.get_by_role("button", name="Add a link").click()
    expect(host.get_by_label("What returns")).to_be_focused()
    card = page.locator("#sceneBeatMapPane .beatmap-empty-hero").bounding_box()
    assert card["y"] + card["height"] <= host.bounding_box()["y"]
    page.keyboard.press("Escape")
    expect(host.get_by_role("button", name="Add a link")).to_be_focused()
    expect(page.locator("#sceneModal")).to_be_visible()

    host.get_by_role("button", name="Add a link").click()
    host.get_by_label("What returns").fill("Loaned flour")
    host.get_by_label("Quote from this scene").fill("words that are not there")
    host.get_by_role("combobox", name="Other scene").select_option(OPENING)
    host.get_by_label("Quote from the other scene").fill("two mugs")
    page.keyboard.press("ControlOrMeta+Enter")
    # The form keeps what was typed when a quote is wrong.
    expect(host.get_by_role("alert")).to_contain_text("Walk to the Pier")
    expect(host.get_by_label("What returns")).to_have_value("Loaned flour")
    host.get_by_label("Quote from this scene").fill("loaned her flour in winter")
    host.get_by_role("button", name="Add link").click()
    expect(host).to_contain_text("Loaned flour")
    assert [x["source"] for x in json.loads(store.read_text())["links"]] == ["agent", "writer"]


def test_a_scene_link_opens_side_by_side(page, server):
    _seed(server)
    host = _beats(page, server, WALK)
    host.locator("summary").click()
    host.get_by_role("button", name="Side by side").click()
    expect(page).to_have_url(re.compile("#/tab/links$"))
    expect(page.locator("#linksRoot mark")).to_have_count(2)


@pytest.mark.parametrize("width", [1440, 760, 420])
def test_the_columns_stay_side_by_side_and_fit(page, server, width):
    _seed(server)
    page.set_viewport_size({"width": width, "height": 900})
    root = _links(page, server)
    left, right = (root.locator(f'.links-scene[data-side="{side}"]').bounding_box() for side in ("setup", "payoff"))
    assert left["x"] + left["width"] < right["x"] and abs(left["y"] - right["y"]) < 2
    assert root.evaluate("el => el.scrollWidth <= el.clientWidth + 1")
    _quote(root, "stared at the safe").click()
    root.get_by_role("button", name="Side by side").click()
    expect(root.locator("mark")).to_have_count(2)
    assert root.evaluate("el => el.scrollWidth <= el.clientWidth + 1")


def test_a_chat_changes_links_through_a_card(page, server):
    store = _seed(server)
    open_scene(page, server, OPENING)
    page.evaluate("() => openDiscuss()")
    page.get_by_role("tab", name="Claude").click()
    page.fill("#discussInput", "Tidy my links")
    page.locator("#discussSend").click()
    card = page.locator(".links-card")
    expect(card).to_contain_text("The stuck safe → The safe nobody can open", timeout=20000)
    expect(card).to_contain_text("We open on time")
    assert [x["what"] for x in json.loads(store.read_text())["links"]] == ["The stuck safe"]

    card.get_by_role("button", name="Apply").click()
    expect(card).to_contain_text("✓ Applied")
    assert [x["what"] for x in json.loads(store.read_text())["links"]] == ["The safe nobody can open", "The river"]
    card.get_by_role("button", name="Undo").click()
    expect(card.get_by_role("button", name="Apply")).to_be_visible()
    assert [x["what"] for x in json.loads(store.read_text())["links"]] == ["The stuck safe"]

    # After a reload the card still knows whether its changes are in place.
    card.get_by_role("button", name="Apply").click()
    expect(card).to_contain_text("✓ Applied")
    page.reload()
    page.evaluate("() => openDiscuss()")
    page.get_by_role("tab", name="Claude").click()
    expect(page.locator(".links-card")).to_contain_text("✓ Applied", timeout=20000)
    page.locator(".links-card").get_by_role("button", name="Open Links").click()
    expect(page.locator("#linksRoot")).to_contain_text("The river did not care")


def test_a_payoff_has_the_color_of_its_setup(page, server):
    store = _seed(server)
    saved = json.loads(store.read_text())
    saved["links"].append({"id": "back", "what": "The river", "source": "writer",
                           "setup": {"path": WALK, "quote": "The river did not care"}, "payoff": {"path": OPENING, "quote": "We open on time"}})
    store.write_text(json.dumps(saved))
    root = _links(page, server)
    expect(root.locator(".links-arrow")).to_have_count(2)
    color = "el => getComputedStyle(el).borderLeftColor"
    setups, payoffs = ([root.locator(f'.links-quote[data-side="{side}"][data-ids="{i}"]').evaluate(color) for i in ("safe", "back")]
                       for side in ("setup", "payoff"))
    assert setups == payoffs and setups[0] != setups[1]
    # A scene has one color, whichever column it is in.
    for path, own in zip((OPENING, WALK), setups):
        assert [card.evaluate(color) for card in root.locator(f'.links-scene[data-path="{path}"]').all()] == [own, own]


@pytest.mark.parametrize("width", [1440, 420])
def test_the_slider_hides_less_sure_links(page, server, width):
    store = _seed(server)
    saved = json.loads(store.read_text())
    saved["links"] = [{**LINK, "confidence": 80}, {"id": "small", "what": "The river", "source": "agent", "confidence": 79, "kind": "echo",
                      "setup": {"path": OPENING, "quote": "We open on time"}, "payoff": {"path": WALK, "quote": "The river did not care"}}]
    store.write_text(json.dumps(saved))
    page.set_viewport_size({"width": width, "height": 900})
    root = _links(page, server)
    tip = root.locator(".links-least .info-tip")
    tip.focus()
    assert_readable(page, tip)
    expect(page.locator(".info-tooltip")).to_contain_text("If you cut the setup")
    slider = root.get_by_label("Lowest confidence to show")
    expect(slider).to_have_attribute("aria-valuetext", "Any confidence")
    slider.focus()
    page.keyboard.press("ArrowRight")
    expect(root).to_contain_text("80% or more")
    expect(root).to_contain_text("1 link shown")
    expect(root.locator(".links-arrow")).to_have_count(1)
    expect(_quote(root, "stared at the safe")).to_be_visible()
    expect(slider).to_be_focused()
    # Dragging back with the mouse keeps hold of the slider the whole way.
    box = slider.bounding_box()
    page.mouse.move(box["x"] + box["width"] - 8, box["y"] + box["height"] / 2)
    page.mouse.down()
    page.mouse.move(box["x"] + 4, box["y"] + box["height"] / 2, steps=5)
    expect(root.locator(".links-arrow")).to_have_count(2)
    page.mouse.up()
    expect(root).to_contain_text("Any confidence")
    echoes = root.get_by_role("button", name="Echoes 1")
    echoes.click()
    expect(echoes).to_have_attribute("aria-pressed", "true")
    expect(echoes).to_be_focused()
    expect(root.locator(".links-quote")).to_have_count(2)
    expect(_quote(root, "We open on time")).to_be_visible()


def test_choose_the_agent_and_effort_for_a_search(page, server):
    root = _links(page, server)
    expect(root.get_by_label("Agent")).to_have_value("claude")
    root.get_by_label("Agent").focus()
    root.get_by_label("Agent").select_option("codex")
    expect(root.get_by_label("Agent")).to_be_focused()
    root.get_by_label("Agent").select_option("claude")
    root.get_by_label("Effort").select_option("low")
    with page.expect_request("**/api/setup-links/run") as sent:
        root.get_by_role("button", name="Find links").click()
    assert sent.value.post_data_json["using"] == {"agent": "claude", "model": "", "effort": "low"}
    expect(root).to_contain_text("1 link · 5 scenes read", timeout=30000)
    saved = json.loads((server.root / ".proseview" / "setup_links.json").read_text())
    assert saved["using"]["effort"] == "low"


def test_selecting_a_quote_opens_its_other_scene_in_the_columns(page, server):
    _seed(server)
    root = _links(page, server)
    head = root.locator('.links-scene[data-side="payoff"] .links-scene-head')
    head.click()
    expect(root.locator(".links-quote")).to_have_count(1)
    setup = _quote(root, "stared at the safe")
    setup.click()
    # Both scenes are open in the columns, and the link stays lit.
    expect(root.locator(".links-quote.is-on")).to_have_count(2)
    expect(root.locator("mark")).to_have_count(0)
    expect(setup).to_have_attribute("aria-pressed", "true")
    expect(setup).to_be_focused()
    page.mouse.move(2, 2)
    expect(root.locator(".links-arrow.is-on")).to_have_count(1)
    page.keyboard.press("Escape")
    expect(root.locator(".is-on")).to_have_count(0)
    # The button, the quote again and the arrow all lead side by side.
    setup.click()
    root.get_by_role("button", name="Side by side").click()
    expect(root.locator("mark")).to_have_count(2)
    root.get_by_role("button", name="← Links").click()
    expect(setup).to_be_focused()
    page.keyboard.press("Enter")
    expect(root.locator("mark")).to_have_count(2)
    root.get_by_role("button", name="← Links").click()
    root.locator(".links-arrow .links-hit").dispatch_event("click")
    expect(root.locator("mark")).to_have_count(2)
