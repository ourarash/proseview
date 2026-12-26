"""Arcs: the tab, a new arc, the line, and a what if from chat."""
import json
import re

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
    # The one create action is + New arc in the view's header, where + New plan sits on Plans.
    pill = page.locator("#tab-arcs .view-header").get_by_role("button", name="New arc")
    expect(pill).to_have_count(1)
    expect(root.get_by_role("button", name="+ Add your own arc")).to_have_count(0)
    pill.click()
    expect(form).to_be_visible()
    form.get_by_label("Top end").press("Escape")
    expect(pill).to_be_focused()


def test_select_a_scene_read_it_and_delete_inline(page, server):
    _seed(server)
    root = _arcs(page, server)
    expect(root.locator(".arcs-dots .arcs-dot")).to_have_count(3)
    expect(root.locator(".arcs-legend")).not_to_contain_text("left off")
    root.locator(".arcs-dots .arcs-dot", has=None).and_(page.locator(f'[data-key="dot:{ANNOTATED_SCENE_REL}"]')).click()
    expect(root.locator(".arcs-selected")).to_contain_text("Rena keeps Patel at a distance.")
    # The scene's text opens right there, without leaving the tab.
    expect(root.locator(".arcs-scene-text p").first).to_be_visible()
    # No step cards above the chart; one quiet line says what chat can do.
    expect(root.locator(".arcs-steps")).to_have_count(0)
    expect(root.locator(".arcs-chat-hint")).to_have_text("Disagree with a dot, or want to try a change? Ask in chat.")
    # Hovering a dot shows its name above the plot, joined to the dot by a leader line.
    root.locator(f'[data-key="dot:{LARGE_SCENE_REL}"]').hover()
    callout = root.locator(".arcs-callout")
    expect(callout).to_be_visible()
    expect(root.locator(".arcs-leader")).to_have_count(1)
    dot = root.locator(f'[data-key="dot:{LARGE_SCENE_REL}"]').bounding_box()
    assert callout.bounding_box()["y"] + callout.bounding_box()["height"] < dot["y"]
    box = callout.bounding_box()
    page.mouse.move(box["x"] + 20, box["y"] + box["height"] / 2, steps=6)
    page.wait_for_timeout(700)
    expect(callout).to_be_visible()
    page.mouse.move(0, 0)
    expect(callout).to_have_count(0)
    expect(root.locator(".arcs-selected")).to_contain_text("Closeness 30")
    root.locator(f'[data-key="dot:{LARGE_SCENE_REL}"]').click()
    expect(root.locator(".arcs-moved")).to_have_text("45 points closer than in " + root.locator(f'[data-key="dot:{ANNOTATED_SCENE_REL}"]').get_attribute("aria-label").split(",")[0])
    root.locator(f'[data-key="dot:{ANNOTATED_SCENE_REL}"]').click()
    expect(root.locator(".arcs-selected")).to_be_in_viewport()
    # Turning points are gone: there is nothing to mark.
    expect(root.get_by_role("button", name="Mark as turning point")).to_have_count(0)

    root.get_by_role("button", name="Delete arc").click()
    expect(root.get_by_role("button", name="Confirm delete")).to_be_focused()
    root.get_by_role("button", name="Cancel").click()
    expect(root.get_by_role("button", name="Delete arc")).to_be_focused()
    root.get_by_role("button", name="Delete arc").click()
    root.get_by_role("button", name="Confirm delete").click()
    expect(root).to_contain_text("No arcs yet")


def test_a_what_if_card_draws_on_the_arc_and_can_be_hidden(page, server):
    # A turning point saved by an earlier version is kept in the file, never shown.
    _seed(server, turns=[{"path": LARGE_SCENE_REL, "name": "They team up"}])
    root = _arcs(page, server)
    expect(root).not_to_contain_text("They team up")
    spec = {"arc": "pair", "title": "What if Patel lies", "verdict": "set up",
            "facts": [{"k": "Touches", "v": "one line"}], "points": [{"path": LARGE_SCENE_REL, "value": 40}],
            "leadups": [{"from": {"draft": "Patel looked away.", "after": ANNOTATED_SCENE_REL}, "to": {"path": LARGE_SCENE_REL, "quote": "Long Haul"},
                         "what": "A doubt", "reason": "Rena sees him look away."}]}
    page.evaluate("""t => { const host = document.createElement('div'); host.id = 'wi'; document.getElementById('arcsRoot').prepend(host); mountArcsCard(t, host, 'whatif'); }""", json.dumps(spec))
    card = page.locator("#wi")
    expect(card.locator(".discuss-beatmap-badge")).to_have_text("set up")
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


def test_update_reads_the_arc_shown_and_reports_its_end(page, server):
    """The Update run, with the test agents: it asks about the arc on screen
    and ends in a state the writer can read, never a stuck progress bar."""
    _seed(server)
    root = _arcs(page, server)
    with page.expect_request(lambda r: r.method == "POST" and r.url.endswith("/api/arcs/run")) as req:
        root.locator('[data-key="update"]').click()
    assert json.loads(req.value.post_data)["id"] == "pair"
    # The run ends, by finishing or by saying in plain words what failed.
    expect(root.locator('.links-run')).to_have_count(0, timeout=90_000)
    expect(root).to_contain_text(re.compile(r"Reading stopped: Claude|scenes? read|0 scenes to read"))
    text = root.inner_text()
    assert "Traceback" not in text and "Error:" not in text
    expect(root.locator('[data-key="update"]')).to_be_visible()


def test_copy_to_plan_starts_a_plan_with_the_chart_then_adds_to_it(page, server):
    _seed(server)
    root = _arcs(page, server)
    root.get_by_role("button", name="Copy to plan").click()
    target = root.get_by_label("Plan")
    expect(target).to_have_value("new")

    # A new plan is named in the Plans tab's own New plan form, with a title
    # suggested from the arc and selected so typing replaces it.
    root.get_by_role("button", name="Name the plan\u2026").click()
    form = page.locator("#planCreate")
    expect(form).to_be_visible()
    title = form.get_by_label("Title")
    expect(title).to_be_focused()
    expect(title).to_have_value(re.compile(r"^Patel.*: closeness$"))
    assert page.evaluate("() => { const t = document.activeElement; return t.selectionStart === 0 && t.selectionEnd === t.value.length; }")
    expect(form.locator(".plan-chip")).not_to_have_count(0)
    expect(form).to_contain_text("goes in as the plan\u2019s first comment")
    # Cancel makes nothing and goes back to Arcs.
    form.get_by_role("button", name="Cancel").click()
    expect(page).to_have_url(re.compile(r"#/tab/arcs$"))
    assert not (server.root / "plans" / "PL-1001.md").exists()

    root.get_by_role("button", name="Copy to plan").click()
    root.get_by_role("button", name="Name the plan\u2026").click()
    expect(title).to_be_focused()
    page.keyboard.type("Make them closer sooner")
    page.keyboard.press("Meta+Enter" if page.evaluate("navigator.platform").startswith("Mac") else "Control+Enter")
    expect(page).to_have_url(re.compile(r"#/plan/PL-1001/comment-\d+$"))
    n = re.search(r"comment-(\d+)$", page.url).group(1)
    expect(page.locator(f"#plan-comment-{n} .arcs-plan .arcs-chart")).to_be_visible()
    text = (server.root / "plans" / "PL-1001.md").read_text()
    assert "Make them closer sooner" in text
    assert text.split("## Arc: ")[0].count("Patel") <= 2  # the description is left empty
    assert "```proseview:arc\n" in text and "| 1 |" in text and "| 2 |" in text
    root = _arcs(page, server)

    # The plan just made now holds its scenes, so it is picked next time, and
    # the second copy goes after what the plan already says.
    root.get_by_role("button", name="Copy to plan").click()
    expect(target).to_have_value("PL-1001")
    root.get_by_role("button", name="Copy", exact=True).click()
    expect(root.locator(".arcs-copy")).to_contain_text("Added as a comment on PL-1001")
    assert (server.root / "plans" / "PL-1001.md").read_text().count("## Arc: ") == 2

    # Escape closes the row and puts focus back on its button.
    root.get_by_role("button", name="Done").click()
    root.get_by_role("button", name="Copy to plan").click()
    target.press("Escape")
    expect(root.locator(".arcs-copy")).to_have_count(0)
    expect(root.get_by_role("button", name="Copy to plan")).to_be_focused()

    # The message stays until dismissed, and the plan's name is a link that
    # opens the plan at the arc just added, with its chart drawn.
    root.get_by_role("button", name="Copy to plan").click()
    root.get_by_role("button", name="Copy", exact=True).click()
    link = root.get_by_role("link", name="PL-1001")
    expect(link).to_be_visible()
    page.wait_for_timeout(3000)
    expect(link).to_be_visible()
    link.click()
    expect(page).to_have_url(re.compile(r"#/plan/PL-1001/comment-\d+$"))
    n = re.search(r"comment-(\d+)$", page.url).group(1)
    plan = page.locator(f"#plan-comment-{n} .arcs-plan")
    expect(plan).to_be_in_viewport()
    # The plan draws the arc as Arcs does: the same chart, dots with
    # tooltips, and a click that opens the scene card with its text.
    expect(plan.locator(".arcs-chart .arcs-line")).to_have_count(1)
    dot = plan.locator(f'[data-key="dot:{LARGE_SCENE_REL}"]')
    expect(dot).to_be_visible()
    dot.hover()
    expect(plan.locator(".arcs-callout")).to_be_visible()
    dot.click()
    expect(plan.locator(".arcs-selected")).to_contain_text("Closeness 75")
    expect(plan.locator(".arcs-moved")).to_contain_text("points closer than in")
    expect(plan.locator(".arcs-scene-text p").first).to_be_visible()
    expect(plan.get_by_role("button", name=re.compile("Go to|Open scene"))).to_be_visible()
    expect(page.locator("#planPageRoot pre", has_text="proseview:arc")).to_have_count(0)
    # The Arcs tab keeps its own picked dot and chat line.
    expect(page.locator("#planPageRoot .arcs-chat-hint")).to_have_count(0)


@pytest.mark.parametrize("size", [(1280, 720), (1440, 800)])
def test_a_clicked_dot_shows_its_card_and_text_on_a_laptop_screen(page, server, size):
    page.set_viewport_size({"width": size[0], "height": size[1]})
    _seed(server)
    root = _arcs(page, server)
    root.locator(f'[data-key="dot:{LARGE_SCENE_REL}"]').click()
    card = root.locator(".arcs-selected")
    expect(card).to_be_visible()
    page.wait_for_timeout(600)
    # The card's heading and the first lines of the scene must be on screen,
    # not just a sliver of the card at the bottom.
    head = card.bounding_box()
    text = root.locator(".arcs-scene-text").bounding_box()
    assert head["y"] >= 0 and head["y"] < size[1] - 160, (head, size)
    assert text["y"] + 60 < size[1], (text, size)
    # Once the scene's text arrives the card grows; it is brought fully on
    # screen again, with the picked dot still in view above it.
    expect(root.locator(".arcs-scene-text p").first).to_be_visible()
    page.wait_for_timeout(900)
    card_box = card.bounding_box()
    assert card_box["y"] >= 0 and card_box["y"] + card_box["height"] <= size[1] + 1, (card_box, size)
    expect(root.locator(f'[data-key="dot:{LARGE_SCENE_REL}"]')).to_be_in_viewport()


def _seed_motive(server):
    arc = {"id": "motive", "a": "Patel", "b": "", "measure": "motive", "label": "Fear and desire", "lo": "fear", "hi": "desire",
           "shape": "one", "created": "",
           "scenes": {ANNOTATED_SCENE_REL: {"words": {"desire": {"text": "To be left alone", "quote": ""}}, "source": "agent"},
                      LARGE_SCENE_REL: {"words": {"desire": {"text": "To finish the haul", "quote": ""},
                                                  "fear": {"text": "Being found out", "quote": ""}}, "source": "agent"}}}
    path = server.root / ".proseview" / "arcs.json"
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps({"schema_version": 1, "arcs": [arc], "using": {}}))


def test_fear_and_desire_draws_a_timeline_in_words(page, server):
    _seed_motive(server)
    root = _arcs(page, server)
    expect(root.locator(".arcs-tl")).to_be_visible()
    expect(root.locator(".arcs-tl-names")).to_contain_text("Desire")
    expect(root.locator(".arcs-tl-names")).to_contain_text("Fear")
    # One mark where each row says something; a gap where nothing on the page shows the fear.
    expect(root.locator(".arcs-tl-mark.is-desire")).to_have_count(2)
    expect(root.locator(".arcs-tl-mark.is-fear")).to_have_count(1)
    expect(root.locator(".arcs-tl-svg .arcs-tl-gap")).to_have_count(1)
    mark = root.get_by_role("button", name=re.compile("^Fear: Being found out"))
    mark.click()
    card = root.locator(".arcs-tl-card")
    expect(card).to_contain_text("Fear: Being found out")
    expect(card.locator(".arcs-scene-text p").first).to_be_visible()
    expect(card.get_by_role("button", name=re.compile("Go to|Open scene"))).to_be_visible()
    expect(root.get_by_role("button", name=re.compile("^Fear: Being found out"))).to_be_focused()
    # A single timeline: nothing below the line.
    root.get_by_label("Below the line").select_option("")
    expect(root.locator(".arcs-tl-mark.is-fear")).to_have_count(0)
    expect(root.locator(".arcs-tl-names")).not_to_contain_text("Fear")
    # Or fear above, on its own.
    root.get_by_label("Above the line").select_option("fear")
    expect(root.locator(".arcs-tl-mark")).to_have_count(1)


def test_the_new_arc_form_offers_fear_and_desire_without_ends(page, server):
    _seed(server)
    root = _arcs(page, server)
    page.locator('[data-key="new"]').click()
    root.get_by_label("The line measures").select_option("motive")
    expect(root.get_by_label("Top end")).to_have_count(0)
    expect(root.locator(".arcs-form")).to_contain_text("A timeline in words")
    expect(root.get_by_label("The line measures")).not_to_have_attribute("title", re.compile("."))


def _seed_many(server, extra=0):
    _seed(server)
    path = server.root / ".proseview" / "arcs.json"
    data = json.loads(path.read_text())
    pair = data["arcs"][0]
    data["arcs"].append({"id": "motive", "a": "Patel", "b": "", "measure": "motive", "label": "Fear and desire", "lo": "fear", "hi": "desire",
                         "shape": "one", "created": "", "scenes": {LARGE_SCENE_REL: {"words": {"fear": {"text": "Being found out", "quote": ""}}, "source": "agent"}}})
    for n in range(extra):
        data["arcs"].append({**pair, "id": f"x{n}", "label": f"Trust {n}", "measure": "custom", "lo": f"low {n}", "hi": f"high {n}"})
    path.write_text(json.dumps(data))


def test_arcs_are_tabs_with_a_picture_and_arrow_keys_move_between_them(page, server):
    _seed_many(server)
    root = _arcs(page, server)
    tabs = root.get_by_role("tab")
    expect(tabs).to_have_count(2)
    expect(root.get_by_label("Arc", exact=True)).to_have_count(0)
    expect(tabs.first).to_have_attribute("aria-selected", "true")
    expect(tabs.first.locator(".arcs-tab-line")).to_have_count(1)
    expect(tabs.nth(1).locator(".arcs-tab-bar.is-fear")).to_have_count(1)
    tabs.first.focus()
    page.keyboard.press("ArrowRight")
    expect(root.locator(".arcs-tl")).to_be_visible()
    expect(root.get_by_role("tab", selected=True)).to_contain_text("Fear and desire")
    expect(root.get_by_role("tab", selected=True)).to_be_focused()
    page.keyboard.press("ArrowRight")
    expect(root.locator(".arcs-chart")).to_be_visible()
    tabs.nth(1).click()
    expect(root.locator(".arcs-tl")).to_be_visible()


def test_past_six_arcs_the_rest_are_in_a_more_menu(page, server):
    _seed_many(server, extra=6)
    root = _arcs(page, server)
    expect(root.get_by_role("tab")).to_have_count(6)
    more = root.get_by_role("button", name="More (2)")
    more.click()
    expect(root.get_by_role("menuitem")).to_have_count(2)
    expect(root.get_by_role("menuitem").first).to_be_focused()
    page.keyboard.press("Escape")
    expect(root.get_by_role("menuitem")).to_have_count(0)
    expect(more).to_be_focused()
    more.click()
    page.mouse.click(5, 5)
    expect(root.get_by_role("menuitem")).to_have_count(0)
    more.click()
    root.get_by_role("menuitem").last.click()
    # The arc picked from More takes a tab so it shows which one is open.
    expect(root.get_by_role("tab", selected=True)).to_contain_text("Trust 5")
    expect(root.get_by_role("tab")).to_have_count(6)
