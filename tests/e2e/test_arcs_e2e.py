"""Arcs: the tab, a new arc, the line, turns, and a what if from chat."""
import json

import pytest

pytest.importorskip('playwright.sync_api')
from playwright.sync_api import expect

from .conftest import ANNOTATED_SCENE_REL, LARGE_SCENE_REL

pytestmark = pytest.mark.e2e_browser


def _seed(server, turns=()):
    arc = {"id": "pair", "a": "Patel", "b": "Rena", "measure": "close", "label": "Closeness", "lo": "apart", "hi": "close",
           "shape": "one", "created": "", "turns": list(turns), "leadups": {}, "dismissed": [],
           "scenes": {ANNOTATED_SCENE_REL: {"value": 30, "confidence": 80, "reason": "Rena keeps Patel at a distance.", "quote": "", "source": "writer"},
                      LARGE_SCENE_REL: {"value": 75, "confidence": 80, "reason": "They work side by side.", "quote": "", "source": "writer"}}}
    path = server.root / ".proseview" / "arcs.json"
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps({"schema_version": 1, "arcs": [arc], "using": {}}))


def _arcs(page, server):
    page.goto(f"{server.base_url}#/tab/arcs", wait_until="load")
    page.wait_for_selector(".arcs-body > *")
    return page.locator("#arcsRoot")


def test_nothing_loads_until_the_tab_opens_and_pairs_are_suggested(page, server):
    asked = []
    page.on("request", lambda r: asked.append(r.url) if "arcs" in r.url else None)
    page.goto(f"{server.base_url}#/tab/timeline", wait_until="load")
    page.wait_for_selector(".story-map")
    assert asked == []
    page.locator("#activityBar").get_by_role("button", name="Arcs").click()
    root = page.locator("#arcsRoot")
    expect(root).to_contain_text("No arcs yet")
    expect(root.locator(".arcs-suggest", has_text="Patel and Rena")).to_contain_text("3 scenes")


def test_the_new_arc_form_closes_on_escape_and_keeps_focus(page, server):
    root = _arcs(page, server)
    root.locator(".arcs-suggest", has_text="Patel and Rena").get_by_role("button", name="Follow").click()
    form = root.locator(".arcs-form")
    expect(form.get_by_label("Top end")).to_have_value("close")
    form.get_by_label("The line measures").select_option("power")
    expect(form.get_by_label("Top end")).to_have_value("Patel has the upper hand")
    expect(form.get_by_label("Lines")).to_have_value("one")
    form.get_by_label("Agent").focus()
    form.get_by_label("Agent").select_option("codex")
    expect(form.get_by_label("Agent")).to_have_value("codex")
    expect(form.get_by_label("Agent")).to_be_focused()
    form.get_by_label("Top end").press("Escape")
    expect(form).to_have_count(0)
    expect(root).to_contain_text("No arcs yet")


def test_select_a_scene_mark_a_turn_and_delete_inline(page, server):
    _seed(server)
    root = _arcs(page, server)
    expect(root.locator(".arcs-dots .arcs-dot")).to_have_count(3)
    root.locator(".arcs-dots .arcs-dot", has=None).and_(page.locator(f'[data-key="dot:{ANNOTATED_SCENE_REL}"]')).click()
    expect(root.locator(".arcs-selected")).to_contain_text("Rena keeps Patel at a distance.")
    # The scene's text opens right there, without leaving the tab.
    expect(root.locator(".arcs-scene-text p").first).to_be_visible()
    root.get_by_role("button", name="Mark as turn").click()
    name = root.get_by_label("Name this turn")
    expect(name).to_be_focused()
    name.fill("She pulls away")
    name.press("Enter")
    expect(root.locator(".arcs-turns")).to_contain_text("She pulls away")
    expect(root.locator(".arcs-turn-label")).to_have_text("She pulls away")
    saved = json.loads((server.root / ".proseview" / "arcs.json").read_text())
    assert saved["arcs"][0]["turns"] == [{"path": ANNOTATED_SCENE_REL, "name": "She pulls away"}]

    root.get_by_role("button", name="Delete arc").click()
    expect(root.get_by_role("button", name="Confirm delete")).to_be_focused()
    root.get_by_role("button", name="Cancel").click()
    expect(root.get_by_role("button", name="Delete arc")).to_be_focused()
    root.get_by_role("button", name="Delete arc").click()
    root.get_by_role("button", name="Confirm delete").click()
    expect(root).to_contain_text("No arcs yet")


def test_a_what_if_card_draws_on_the_arc_and_can_be_hidden(page, server):
    _seed(server, turns=[{"path": LARGE_SCENE_REL, "name": "They team up"}])
    root = _arcs(page, server)
    spec = {"arc": "pair", "turn": LARGE_SCENE_REL, "title": "What if Patel lies", "before": "thin", "verdict": "set up",
            "facts": [{"k": "Touches", "v": "one line"}], "points": [{"path": LARGE_SCENE_REL, "value": 40}],
            "leadups": [{"from": {"draft": "Patel looked away.", "after": ANNOTATED_SCENE_REL}, "to": {"path": LARGE_SCENE_REL, "quote": "Long Haul"},
                         "what": "A doubt", "reason": "Rena sees him look away."}]}
    page.evaluate("""t => { const host = document.createElement('div'); host.id = 'wi'; document.getElementById('arcsRoot').prepend(host); mountArcsCard(t, host, 'whatif'); }""", json.dumps(spec))
    card = page.locator("#wi")
    expect(card).to_contain_text("They team up: thin → set up")
    expect(card.locator(".arcs-draft")).to_contain_text("draft")
    card.get_by_role("button", name="Show on the arc").click()
    expect(root.locator(".arcs-whatif-banner")).to_contain_text("What if Patel lies")
    expect(root.locator(".arcs-line.is-whatif")).to_have_count(1)
    expect(card.get_by_role("button", name="Hide on the arc")).to_be_visible()
    root.locator(".arcs-whatif-banner").get_by_role("button", name="Hide").click()
    expect(root.locator(".arcs-line.is-whatif")).to_have_count(0)
    expect(card.get_by_role("button", name="Show on the arc")).to_be_visible()

    card.get_by_role("button", name="Add to a plan…").click()
    expect(card.get_by_label("Plan")).to_have_value("new")
    # A redraw while the plan is being saved must not bring the button back.
    held = []
    page.route("**/api/plans/create", lambda r: held.append(r))
    with page.expect_request("**/api/plans/create"):
        card.get_by_role("button", name="Add to plan").click()
    expect(card.get_by_role("button", name="Saving…")).to_be_disabled()
    root.locator(".arcs-dots .arcs-dot").first.click()
    expect(root.locator(".arcs-selected")).to_be_visible()
    expect(card.get_by_role("button", name="Saving…")).to_be_disabled()
    held[0].continue_()
    expect(card).to_contain_text("Created PL-")
    made = sorted((server.root / "plans").glob("PL-*.md"))[-1].read_text()
    assert "What if Patel lies" in made and "Draft line: “Patel looked away.”" in made


def test_dots_sit_on_the_line_on_a_narrow_page(page, server):
    _seed(server)
    page.set_viewport_size({"width": 420, "height": 800})
    root = _arcs(page, server)
    expect(root.locator(".arcs-dots .arcs-dot")).to_have_count(3)
    box = root.locator(".arcs-chart-wrap").bounding_box()
    # The box keeps the drawing's own shape, which follows the width, so the dots placed in % land on the line.
    view_w, view_h = root.locator(".arcs-chart").get_attribute("viewBox").split()[2:]
    assert abs(box["width"] / box["height"] - float(view_w) / float(view_h)) < 0.05


def test_a_scene_that_will_not_load_says_so_and_can_be_tried_again(page, server):
    _seed(server)
    root = _arcs(page, server)
    page.route("**/api/arcs/scene?*", lambda r: r.abort())
    root.locator(".arcs-dots").locator(f'[data-key="dot:{ANNOTATED_SCENE_REL}"]').click()
    expect(root.locator(".arcs-scene-text")).to_contain_text("Could not reach Proseview.")
    page.unroute("**/api/arcs/scene?*")
    root.locator(".arcs-scene-text").get_by_role("button", name="Try again").click()
    expect(root.locator(".arcs-scene-text p").first).to_be_visible()


def test_cards_that_arrive_together_share_one_request(page, server):
    _seed(server)
    page.goto(f"{server.base_url}#/tab/timeline", wait_until="load")
    page.wait_for_selector(".story-map")
    asked = []
    page.on("request", lambda r: asked.append(r.url) if r.url.endswith("/api/arcs") else None)
    patch = lambda v: json.dumps({"arc": "pair", "values": [{"path": LARGE_SCENE_REL, "value": v}]})
    page.evaluate("""ts => { ts.forEach((t, i) => { const host = document.createElement('div'); host.className = 'two'; document.body.prepend(host); mountArcsCard(t, host, 'patch'); }); }""", [patch(10), patch(20)])
    for i in range(2):
        expect(page.locator(".two").nth(i).get_by_role("button", name="Apply")).to_be_visible()
    assert len(asked) == 1
