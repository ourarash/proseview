"""Browser tests for a highlight's suggestion card.

A click on a mark while reading opens a card under its line. Suggest asks the
agent once, outside the chat, and shows the rewrites in the card; Use puts
one in the scene and saves it, with an Undo; Discuss in chat hands the
passage over with an unsent starter. None of it moves the page.

Opt-in, like the rest of the browser tier: ``pytest -m e2e_browser``.
"""

from __future__ import annotations

import json
import re

import pytest

pytest.importorskip("playwright.sync_api", reason="pip install -e '.[e2e]'")

from playwright.sync_api import Page  # noqa: E402

from .conftest import ANNOTATED_SCENE_REL, SCENE_REL, ProseviewServer  # noqa: E402
from .test_browser_e2e import _scene_with_hits, _wait_until, open_scene, open_scene_analysis  # noqa: E402

pytestmark = pytest.mark.e2e_browser

PASS = "filter_verbs"


def _scroll_top(page: Page) -> float:
    return page.evaluate("() => document.querySelector('#sceneModal .modal-content').scrollTop")


def _unmoved(page: Page, top: float) -> bool:
    """The text is where it was, or as near as it can be: a shorter rewrite
    at the end of a scene shortens what there is to scroll."""
    end = page.evaluate("() => { const s = document.querySelector('#sceneModal .modal-content'); return s.scrollHeight - s.clientHeight; }")
    return abs(_scroll_top(page) - min(top, end)) <= 1


def _suggest_with(card, agent: str) -> None:
    """Asks one agent through the card's quiet Suggest menu."""
    card.get_by_role("button", name="Suggest", exact=True).click()
    card.page.get_by_role("menuitem", name=f"Suggest with {agent}").click()


def _float_card(page: Page) -> None:
    """Close the right pane, so a card floats by its mark instead of
    docking at the top of the Analysis pane."""
    if page.locator("#discussPanel").is_visible():
        page.locator("#sceneModal .discuss-open-btn").click()
    page.locator("#discussPanel").wait_for(state="hidden")


def _open_card(page: Page, server: ProseviewServer, *, floating: bool = False) -> tuple[str, str]:
    scene = _scene_with_hits(server, PASS)
    open_scene(page, server, scene)
    open_scene_analysis(page)
    page.click(f"#pass-row-{PASS}")
    if floating:
        _float_card(page)
    mark = page.locator("#sceneProseHost .hl-filter").first
    mark.wait_for(state="visible")
    # Bring a mark well into view before measuring, so nothing the card does
    # has a reason to scroll.
    mark.evaluate("el => el.scrollIntoView({block: 'center'})")
    word = mark.inner_text()
    mark.click()
    page.wait_for_selector("#hlSuggestCard:not([hidden])")
    return scene, word


def test_clicking_a_mark_opens_its_card_and_esc_closes_it(page: Page, server: ProseviewServer):
    _scene, _word = _open_card(page, server, floating=True)
    card = page.locator("#hlSuggestCard")
    assert card.locator(".hl-card-title strong").inner_text() == "Filter Verbs"
    # The explanation is folded behind "About <check>", so the card keeps
    # its size from mark to mark.
    assert card.locator(".hl-card-why").is_hidden()
    card.get_by_role("button", name="About filter verbs").click()
    assert "perceiving and thinking" in card.locator(".hl-card-why").inner_text()
    card.get_by_role("button", name="About filter verbs").click()
    assert card.locator(".hl-card-why").is_hidden()
    # Two quiet buttons on one row; no solid buttons until there are results.
    assert card.locator(".btn-primary").count() == 0
    suggest = card.get_by_role("button", name="Suggest", exact=True)
    suggest_y = suggest.bounding_box()["y"]
    assert abs(card.get_by_role("button", name="Discuss in chat").bounding_box()["y"] - suggest_y) < 2
    # Its menu lists the agents, moves with the arrow keys, and Esc closes
    # only the menu, giving focus back to Suggest.
    suggest.click()
    menu = page.get_by_role("menu", name="Suggest with")
    assert menu.is_visible()
    assert card.page.get_by_role("menuitem", name="Suggest with Codex").is_visible()
    assert page.evaluate("() => document.activeElement.getAttribute('role')") == "menuitem"
    first = page.evaluate("() => document.activeElement.dataset.agent")
    page.keyboard.press("ArrowDown")
    assert page.evaluate("() => document.activeElement.dataset.agent") != first
    page.keyboard.press("Escape")
    assert menu.count() == 0
    assert card.is_visible(), "Esc closed only the menu"
    assert page.evaluate("() => document.activeElement.classList.contains('hl-card-suggest')")
    # A click outside the menu (here, the card's title) closes it too.
    suggest.click()
    card.locator(".hl-card-title").click()
    assert menu.count() == 0
    assert card.is_visible()
    assert card.get_by_role("button", name="Discuss in chat").is_visible()

    # Under the mark's line, not over it.
    mark_box = page.locator("#sceneProseHost .hl-filter").first.bounding_box()
    assert card.bounding_box()["y"] >= mark_box["y"] + mark_box["height"] - 1

    page.keyboard.press("Escape")
    card.wait_for(state="hidden")


def test_suggest_use_and_undo_without_moving_the_page(page: Page, server: ProseviewServer):
    scene, word = _open_card(page, server)
    card = page.locator("#hlSuggestCard")
    top = _scroll_top(page)

    _suggest_with(card, "Codex")
    card.locator(".hl-card-option").first.wait_for()
    assert card.locator(".hl-card-option").count() == 3
    assert card.locator(".hl-card-option-why").first.inner_text().strip()
    # A rewrite asked for here is not a chat message.
    assert page.locator("#discussSelectionChip").is_hidden()
    assert _scroll_top(page) == top

    # A one-word mark is rewritten with its sentence, not on its own.
    received = (server.home / "fake-codex-received.jsonl").read_text(encoding="utf-8").splitlines()
    prompt = json.loads(received[-1])["params"]["input"][0]["text"]
    passage = prompt.split("MARKED PASSAGE\n<<<\n", 1)[1].split("\n>>>", 1)[0]
    assert word in passage and len(passage.split()) > 3 and passage.rstrip().endswith((".", "!", "?", "\u201d", '"'))
    assert f"The words the mark is on: \u201c{word}\u201d" in prompt

    choice = card.locator(".hl-card-option-text").first.inner_text()
    card.locator(".hl-card-use").first.click()
    _wait_until(lambda: "Applied ·" in card.locator(".hl-card-applied").inner_text(),
                message="the card did not say the rewrite was applied and saved")
    assert choice in page.locator("#sceneProseHost").inner_text()
    on_disk = (server.root / "manuscript" / scene).read_text(encoding="utf-8")
    assert choice in on_disk, "Use saves the scene"
    assert _unmoved(page, top)

    card.get_by_role("button", name="Undo").click()
    _wait_until(lambda: choice not in (server.root / "manuscript" / scene).read_text(encoding="utf-8"),
                message="Undo did not restore and save the original")
    assert choice not in page.locator("#sceneProseHost").inner_text()
    assert card.locator(".hl-card-use").count() == 3, "after Undo the options can be used again"
    assert _unmoved(page, top)


def test_the_card_shows_the_agent_working_until_the_options_arrive(page: Page, server: ProseviewServer):
    _open_card(page, server)
    card = page.locator("#hlSuggestCard")
    top = _scroll_top(page)
    with server.hold_codex_request("turn/start") as reached:
        _suggest_with(card, "Codex")
        _wait_until(reached.exists, message="the suggestion never reached the agent")
        card.locator(".hl-card-spinner").wait_for()
        assert "Asking Codex" in card.locator(".hl-card-wait").inner_text()
        assert card.get_by_role("button", name="Cancel").is_visible()
        _wait_until(lambda: card.locator(".hl-card-elapsed").inner_text() == "0:01",
                    message="the elapsed time did not count up")
    card.locator(".hl-card-option").first.wait_for()
    assert card.locator(".hl-card-spinner").count() == 0
    assert _scroll_top(page) == top


def test_discuss_in_chat_hands_over_the_passage_unsent(page: Page, server: ProseviewServer):
    _scene, word = _open_card(page, server)
    page.locator("#hlSuggestCard").get_by_role("button", name="Discuss in chat").click()
    page.wait_for_selector("#discussPanel:not([hidden])")
    _wait_until(lambda: "Filter Verbs" in page.locator("#discussInput").input_value(),
                message="the starter was not put in the box")
    assert page.locator("#discussInput").input_value().startswith("Proseview marked this with Filter Verbs")
    assert "Is it worth changing" in page.locator("#discussInput").input_value()
    assert page.locator("#hlSuggestCard").is_hidden()
    chip = page.locator("#discussSelectionChip")
    chip.wait_for(state="visible")
    assert word.lower() in chip.inner_text().lower()


def _received_turns(server: ProseviewServer) -> int:
    record = server.home / "fake-codex-received.jsonl"
    return len(record.read_text(encoding="utf-8").splitlines()) if record.exists() else 0


def _reopen(page: Page) -> None:
    """Leave the mark and come back to it: Esc and a click for a floating
    card, the arrows for the pane's card, which Esc does not close."""
    card = page.locator("#hlSuggestCard")
    if "is-docked" in (card.get_attribute("class") or ""):
        card.get_by_role("button", name=re.compile("Next")).click()
        card.get_by_role("button", name=re.compile("Previous")).click()
        return
    page.keyboard.press("Escape")
    card.wait_for(state="hidden")
    page.locator("#sceneProseHost .hl-filter").first.click()
    page.wait_for_selector("#hlSuggestCard:not([hidden])")


def test_suggestions_are_still_there_when_the_mark_is_clicked_again(page: Page, server: ProseviewServer):
    _open_card(page, server)
    card = page.locator("#hlSuggestCard")
    top = _scroll_top(page)
    _suggest_with(card, "Codex")
    card.locator(".hl-card-option").first.wait_for()
    assert _scroll_top(page) == top
    options = card.locator(".hl-card-option-text").all_inner_texts()
    asked = _received_turns(server)

    _reopen(page)
    assert card.locator(".hl-card-option-text").all_inner_texts() == options
    assert re.fullmatch(r"Suggested by Codex in 0:\d\d \u00b7 just now", card.locator(".hl-card-by").inner_text())
    assert "Now:" not in card.inner_text()
    assert _received_turns(server) == asked, "reopening shows what was asked, it does not ask again"

    # And after a reload in the same tab.
    page.reload(wait_until="load")
    page.wait_for_selector("#sceneProseHost .hl-filter")
    page.locator("#sceneProseHost .hl-filter").first.evaluate("el => el.scrollIntoView({block: 'center'})")
    page.locator("#sceneProseHost .hl-filter").first.click()
    card.locator(".hl-card-option").first.wait_for()
    assert card.locator(".hl-card-option-text").all_inner_texts() == options
    assert _received_turns(server) == asked


def test_try_again_asks_afresh(page: Page, server: ProseviewServer):
    _open_card(page, server)
    card = page.locator("#hlSuggestCard")
    top = _scroll_top(page)
    _suggest_with(card, "Codex")
    card.locator(".hl-card-option").first.wait_for()
    asked = _received_turns(server)

    with server.hold_codex_request("turn/start") as reached:
        card.get_by_role("button", name="Try again").click()
        _wait_until(reached.exists, message="Try again never reached the agent")
        card.locator(".hl-card-spinner").wait_for()
        assert card.locator(".hl-card-option").count() == 0
    card.locator(".hl-card-option").first.wait_for()
    assert _received_turns(server) == asked + 1
    assert card.locator(".hl-card-spinner").count() == 0
    assert _scroll_top(page) == top


def test_closing_the_card_mid_request_does_not_cancel_it(page: Page, server: ProseviewServer):
    _open_card(page, server, floating=True)
    card = page.locator("#hlSuggestCard")
    top = _scroll_top(page)
    with server.hold_codex_request("turn/start") as reached:
        _suggest_with(card, "Codex")
        _wait_until(reached.exists, message="the suggestion never reached the agent")
        _reopen(page)
        card.locator(".hl-card-spinner").wait_for()
        _wait_until(lambda: card.locator(".hl-card-elapsed").inner_text() in {"0:01", "0:02", "0:03"},
                    message="the clock did not keep counting from the first ask")
        page.keyboard.press("Escape")
        card.wait_for(state="hidden")
    # The answer lands while the card is closed, and is there on the next click.
    page.wait_for_timeout(500)
    page.locator("#sceneProseHost .hl-filter").first.click()
    card.locator(".hl-card-option").first.wait_for()
    assert card.locator(".hl-card-option").count() == 3
    assert _scroll_top(page) == top


def test_the_gear_opens_suggestion_settings_which_save_and_can_be_tried(page: Page, server: ProseviewServer):
    _open_card(page, server, floating=True)
    page.locator("#hlSuggestCard .hl-card-gear").click()
    page.wait_for_selector("#settingsDialog[open]")
    page.wait_for_selector("#settingsPanelSuggestions:not([hidden]) .suggestion-grid")
    assert page.locator("#settingsTabSuggestions").get_attribute("aria-selected") == "true"
    assert page.locator("#settingsPanelGeneral").is_hidden(), "the everyday settings are on their own tab"
    assert page.locator("#hlSuggestCard").is_hidden()
    assert page.locator("#settingsDialog").is_visible()

    claude_tools = page.locator('.suggestion-cell[data-agent="claude"] select[aria-label="claude tools"]')
    claude_tools.select_option("none")
    page.locator('#settingsPanelSuggestions select[aria-label="Context"]').select_option("scene")
    page.locator("#settingsPanelSuggestions .suggestion-prompts summary").click()
    echoes = page.locator('#settingsPanelSuggestions textarea[aria-label="Echoes prompt"]')
    echoes.fill("Keep the earlier word; change this one.")
    page.click("#settingsSaveBtn")
    _wait_until(lambda: "context: scene" in (server.root / ".proseview.yaml").read_text(encoding="utf-8")
                if (server.root / ".proseview.yaml").exists() else False,
                message="the book's suggestion settings were not saved")
    yaml_text = (server.root / ".proseview.yaml").read_text(encoding="utf-8")
    assert "echoes: Keep the earlier word; change this one." in yaml_text
    assert "tools" not in yaml_text, "tools belong to this computer, not the book"

    # Try it shows how a sample suggestion went.
    page.locator('.suggestion-cell[data-agent="codex"] button', has_text="Try it").click()
    result = page.locator('.suggestion-try-out[data-agent="codex"] dl')
    result.wait_for(timeout=20000)
    text = result.inner_text()
    for label in ("Model", "Instructions", "Tools", "MCP servers", "Time", "First option"):
        assert label in text

    # Still there after a reload.
    page.reload(wait_until="load")
    page.evaluate("openSuggestionSettings()")
    page.wait_for_selector("#settingsPanelSuggestions:not([hidden]) .suggestion-grid")
    assert page.locator('.suggestion-cell[data-agent="claude"] select[aria-label="claude tools"]').input_value() == "none"
    assert page.locator('#settingsPanelSuggestions select[aria-label="Context"]').input_value() == "scene"


def test_hovering_suggested_by_names_the_model(page: Page, server: ProseviewServer):
    _open_card(page, server)
    card = page.locator("#hlSuggestCard")
    _suggest_with(card, "Codex")
    card.locator(".hl-card-option").first.wait_for()
    title = card.locator(".hl-card-by").get_attribute("title") or ""
    assert title.strip(), "the model is named on hover"



def test_settings_can_be_made_wider_and_keep_that_width(page: Page, server: ProseviewServer):
    page.set_viewport_size({"width": 1400, "height": 900})
    open_scene(page, server)
    page.evaluate("openSuggestionSettings()")
    dialog = page.locator("#settingsDialog")
    before = dialog.bounding_box()["width"]
    assert before >= 900, "Settings opens wider than it used to"

    handle = page.locator("#settingsDialog .settings-resize").bounding_box()
    x, y = handle["x"] + handle["width"] / 2, handle["y"] + 40
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x + 60, y, steps=4)
    page.mouse.up()
    after = dialog.bounding_box()["width"]
    assert after > before + 100

    page.reload(wait_until="load")
    page.evaluate("openSuggestionSettings()")
    assert abs(page.locator("#settingsDialog").bounding_box()["width"] - after) < 2, "the width is remembered"

    page.locator("#settingsDialog .settings-resize").dblclick()
    assert abs(page.locator("#settingsDialog").bounding_box()["width"] - before) < 2, "double-click restores it"


def test_settings_never_outgrow_a_narrow_window(page: Page, server: ProseviewServer):
    page.set_viewport_size({"width": 700, "height": 900})
    open_scene(page, server)
    page.evaluate("setSettingsWidth(1600, true); openSuggestionSettings()")
    for tab in ("#settingsTabSuggestions", "#settingsTabGeneral"):
        page.click(tab)
        box = page.locator("#settingsDialog").bounding_box()
        assert box["x"] >= 0 and box["x"] + box["width"] <= 700, tab


def test_both_agents_can_be_asked_and_keep_their_own_answers(page: Page, server: ProseviewServer):
    _open_card(page, server)
    card = page.locator("#hlSuggestCard")
    top = _scroll_top(page)
    card.get_by_role("button", name="Suggest", exact=True).click()
    assert card.page.get_by_role("menuitem", name="Suggest with Codex").is_visible()
    assert card.page.get_by_role("menuitem", name="Suggest with Claude").is_visible()
    page.keyboard.press("Escape")

    with server.hold_codex_request("turn/start") as reached:
        _suggest_with(card, "Codex")
        _wait_until(reached.exists, message="Codex was never asked")
        # Claude can be asked while Codex is still working.
        _suggest_with(card, "Claude")
        card.locator('.hl-card-group[data-agent="codex"] .hl-card-spinner').wait_for()
        card.locator('.hl-card-group[data-agent="claude"] .hl-card-by').wait_for(timeout=20000)
        assert "Suggested by Claude in" in card.locator('.hl-card-group[data-agent="claude"] .hl-card-by').inner_text()
    card.locator('.hl-card-group[data-agent="codex"] .hl-card-by').wait_for()
    assert card.locator(".hl-card-group").count() == 2
    assert card.locator(".hl-card-again").count() == 2, "each answer has its own Try again"
    # Agents already asked drop out of the Suggest menu.
    suggest = card.get_by_role("button", name="Suggest", exact=True)
    if suggest.count():
        suggest.click()
        assert page.get_by_role("menuitem", name="Suggest with Codex").count() == 0
        assert page.get_by_role("menuitem", name="Suggest with Claude").count() == 0
        page.keyboard.press("Escape")
    assert _scroll_top(page) == top

    # Both are still there when the mark is clicked again.
    _reopen(page)
    assert card.locator(".hl-card-group").count() == 2


def _apply_first_option(page: Page, server: ProseviewServer) -> tuple[str, str, str]:
    # Short enough that the scene scrolls well past a line either way, so
    # "the text did not move" is not decided by where scrolling ends.
    page.set_viewport_size({"width": 1500, "height": 800})
    scene, _word = _open_card(page, server)
    card = page.locator("#hlSuggestCard")
    original = page.evaluate("_hlCard.text")
    _suggest_with(card, "Codex")
    card.locator(".hl-card-option").first.wait_for()
    choice = card.locator(".hl-card-option-text").first.inner_text()
    card.locator(".hl-card-use").first.click()
    _wait_until(lambda: "Applied ·" in card.locator(".hl-card-applied").inner_text(),
                message="the rewrite was not applied and saved")
    # The pane's card stays; moving on to the next mark leaves this one.
    card.get_by_role("button", name=re.compile("Next")).click()
    _wait_until(lambda: card.locator(".hl-card-applied").count() == 0, message="the card stayed on the applied mark")
    page.wait_for_timeout(300)  # the short scroll to the next mark, if any
    return scene, original, choice


def _scene_text(server: ProseviewServer, scene: str) -> str:
    return (server.root / "manuscript" / scene).read_text(encoding="utf-8")


def test_applied_text_stays_clickable_and_can_be_restored(page: Page, server: ProseviewServer):
    scene, original, choice = _apply_first_option(page, server)
    top = _scroll_top(page)
    applied = page.locator("#sceneProseHost .hl-applied")
    applied.first.wait_for()
    assert choice.lower() in applied.first.inner_text().lower()

    applied.first.click()
    card = page.locator("#hlSuggestCard")
    card.wait_for()
    assert "Suggestion applied" in card.inner_text()
    assert original in card.locator(".hl-card-was").inner_text()
    assert card.get_by_role("button", name="Use instead").count() == 2, "the other options are offered"

    card.get_by_role("button", name="Restore original").click()
    _wait_until(lambda: choice not in _scene_text(server, scene), message="Restore did not save the original")
    assert page.locator("#sceneProseHost .hl-applied").count() == 0
    assert _scroll_top(page) == top


def test_use_instead_swaps_to_another_option(page: Page, server: ProseviewServer):
    scene, _original, choice = _apply_first_option(page, server)
    page.locator("#sceneProseHost .hl-applied").first.click()
    card = page.locator("#hlSuggestCard")
    other = card.locator(".hl-card-options .hl-card-option-text").first.inner_text()
    card.get_by_role("button", name="Use instead").first.click()
    _wait_until(lambda: other in _scene_text(server, scene) and choice not in _scene_text(server, scene),
                message="the other option was not put in and saved")
    assert other.lower() in page.locator("#sceneProseHost .hl-applied").first.inner_text().lower()


def test_cmd_z_while_reading_undoes_the_last_suggestion(page: Page, server: ProseviewServer):
    scene, original, choice = _apply_first_option(page, server)
    page.locator("#sceneProseHost .hl-applied").first.wait_for()
    top = _scroll_top(page)
    page.keyboard.press("ControlOrMeta+z")
    _wait_until(lambda: choice not in _scene_text(server, scene), message="Cmd+Z did not undo the suggestion")
    _wait_until(lambda: "Undone" in page.locator("#sidebarFileToast").inner_text(),
                message="no Undone note")
    assert page.locator("#sceneProseHost .hl-applied").count() == 0
    # Back in reading mode the text is where it was (the edit in between
    # holds the reading position for a few frames).
    _wait_until(lambda: _scroll_top(page) == top, message="the text moved")


def test_done_stops_marking_the_suggestion(page: Page, server: ProseviewServer):
    scene, _original, choice = _apply_first_option(page, server)
    page.locator("#sceneProseHost .hl-applied").first.click()
    page.locator("#hlSuggestCard").get_by_role("button", name="Done").click()
    _wait_until(lambda: page.locator("#sceneProseHost .hl-applied").count() == 0)
    assert choice in _scene_text(server, scene), "Done keeps the text"


def test_history_names_the_suggestion(page: Page, server: ProseviewServer):
    scene, _original, _choice = _apply_first_option(page, server)
    history = server.get_json(f"/api/scene/history?path=manuscript/{scene}")
    sources = [row["source"] for row in history.get("history") or history.get("backups") or []]
    assert "Suggestion: Filter Verbs (Codex)" in sources



def test_no_keep_as_is_and_marks_have_no_hover_card(page: Page, server: ProseviewServer):
    """The click card is a mark's only card; nothing appears on hover."""
    _open_card(page, server, floating=True)
    card = page.locator("#hlSuggestCard")
    assert card.get_by_role("button", name="Keep as is").count() == 0, "x closes the card"
    card.get_by_role("button", name="Close").click()
    mark = page.locator("#sceneProseHost .hl-filter").first
    mark.hover()
    page.wait_for_timeout(300)
    assert page.locator(".hl-custom-tooltip").count() == 0
    assert page.locator("#sceneProseHost [data-hl-title], #sceneProseHost [data-hl-desc]").count() == 0


def test_echoes_are_numbered_and_light_their_partners(page: Page, server: ProseviewServer):
    from .test_browser_e2e import _scene_with_hits, open_scene_analysis as analysis

    scene = _scene_with_hits(server, "echoes")
    open_scene(page, server, scene)
    analysis(page)
    page.click("#pass-row-echoes")
    marks = page.locator("#sceneProseHost .hl-echo")
    marks.first.wait_for()
    groups = page.evaluate("""() => {
        const out = {};
        document.querySelectorAll('#sceneProseHost .hl-echo[data-hl-group]').forEach(el => {
            (out[el.dataset.hlGroup] = out[el.dataset.hlGroup] || []).push(el.classList.contains('is-first'));
        });
        return out;
    }""")
    assert groups and all(len(v) >= 2 and v[0] and not any(v[1:]) for v in groups.values()), groups
    shown = int(page.locator("#pass-row-echoes .scene-pass-count").inner_text())
    assert shown == len(groups), "the row counts echoes, not words"
    assert page.locator("#sceneProseHost .hl-echo-count").count() == marks.count()
    # Each word says which word of its echo it is and how many it has: 1/3, 2/3, 3/3.
    places = page.evaluate("""() => {
        const badges = [...document.querySelectorAll('#sceneProseHost .hl-echo-count')];
        const out = {};
        document.querySelectorAll('#sceneProseHost .hl-echo[data-hl-group]').forEach(el => {
            const badge = badges.find(b => el.compareDocumentPosition(b) & Node.DOCUMENT_POSITION_FOLLOWING);
            (out[el.dataset.hlGroup] = out[el.dataset.hlGroup] || []).push(badge.textContent);
        });
        return out;
    }""")
    for group_id, texts in places.items():
        n = len(texts)
        assert texts == [f"{k}/{n}" for k in range(1, n + 1)], (group_id, texts)
    # The number never wraps away from its word.
    assert page.locator("#sceneProseHost .hl-echo-count").first.evaluate("b => getComputedStyle(b).whiteSpace") == "nowrap"
    group = next(iter(groups))
    first = page.locator(f'#sceneProseHost [data-hl-group="{group}"]').first
    first.evaluate("el => el.scrollIntoView({block: 'center'})")
    tint = first.evaluate("el => getComputedStyle(el).backgroundColor")
    first.hover()
    assert page.locator(f'#sceneProseHost [data-hl-group="{group}"].is-partner').count() == len(groups[group])
    # Partners take their own colour, not the echo tint.
    lit = first.evaluate("el => getComputedStyle(el).backgroundColor")
    assert lit != tint
    assert lit == page.evaluate("""() => { const p = document.createElement('span');
        p.style.background = 'var(--hl-echo-partner-bg)'; document.body.appendChild(p);
        const c = getComputedStyle(p).backgroundColor; p.remove(); return c; }""")
    first.click()
    page.wait_for_selector("#hlSuggestCard:not([hidden])")
    echo_note = page.locator("#hlSuggestCard .hl-card-note").inner_text()
    assert f"1 of {len(groups[group])} in this echo \u00b7 " in echo_note, echo_note


def test_a_repeated_word_lights_its_other_uses(page: Page, server: ProseviewServer):
    from .test_browser_e2e import _scene_with_hits, open_scene_analysis as analysis

    scene = _scene_with_hits(server, "repeats")
    open_scene(page, server, scene)
    analysis(page)
    page.click("#pass-row-repeats")
    marks = page.locator("#sceneProseHost [data-hl-repeat]")
    marks.first.wait_for()
    group = marks.first.get_attribute("data-hl-repeat")
    same = page.locator(f'#sceneProseHost [data-hl-repeat="{group}"]')
    assert same.count() >= 2
    tint = marks.first.evaluate("el => getComputedStyle(el).backgroundColor")
    marks.first.evaluate("el => el.scrollIntoView({block: 'center'})")
    marks.first.hover()
    assert page.locator(f'#sceneProseHost [data-hl-repeat="{group}"].is-partner').count() == same.count()
    assert page.locator("#sceneProseHost .is-partner").count() == same.count(), "other words stay as they were"
    assert marks.first.evaluate("el => getComputedStyle(el).backgroundColor") != tint
    page.mouse.move(5, 5)
    assert page.locator("#sceneProseHost .is-partner").count() == 0
    # Numbered as an echo's words are: its place among the word's uses, in reading order.
    places = page.evaluate("""() => {
        const badges = [...document.querySelectorAll('#sceneProseHost .hl-repeat-count')];
        const out = {};
        document.querySelectorAll('#sceneProseHost [data-hl-repeat]').forEach(el => {
            const badge = badges.find(b => el.compareDocumentPosition(b) & Node.DOCUMENT_POSITION_FOLLOWING);
            (out[el.dataset.hlRepeat] = out[el.dataset.hlRepeat] || []).push(badge.textContent);
        });
        return out;
    }""")
    for word, texts in places.items():
        n = len(texts)
        assert texts == [f"{k}/{n}" for k in range(1, n + 1)], (word, texts)
    # The card says it in words, with the paragraph's count.
    marks.first.click()
    page.wait_for_selector("#hlSuggestCard:not([hidden])")
    note = page.locator("#hlSuggestCard .hl-card-note").inner_text()
    assert re.search(rf"1 of {same.count()} in this scene \u00b7 \d+ in this paragraph", note), note


def test_todo_unstick_card_suggests_and_replaces_todo_with_prose(page: Page, server: ProseviewServer):
    open_scene(page, server, ANNOTATED_SCENE_REL)
    todo = page.locator("#sceneProseHost .pm-annotation-todo").first
    todo.wait_for()
    assert todo.locator(".pm-annotation-unstick").count() == 0
    todo.click()
    unstick_btn = page.locator("#sceneProseHost .pm-annotation-editing .pm-annotation-unstick").first
    unstick_btn.wait_for(state="visible")
    assert unstick_btn.inner_text() == "Suggest"
    assert "3 ways to write or bridge this TODO beat" in (unstick_btn.get_attribute("data-tip") or "")
    assert unstick_btn.inner_text() == "Suggest"
    assert "3 ways to write or bridge this TODO beat" in (unstick_btn.get_attribute("data-tip") or "")

    requests = []
    bridge_prose = "Elena caught the brass key before it rolled under the threshold and tried the lock."

    def handle(route):
        requests.append(json.loads(route.request.post_data or "{}"))
        route.fulfill(
            status=200,
            content_type="application/json",
            body=json.dumps({
                "ok": True,
                "agent": "codex",
                "original": requests[-1].get("text", ""),
                "original_glue_pct": 0.0,
                "alternatives": [
                    {"text": bridge_prose, "rationale": "Bridges the beat with concrete action.", "glue_pct": 25.0},
                    {"text": "She knelt beside the doorway, measuring the lock against her thumb.", "rationale": "Slower sensory beat.", "glue_pct": 22.0},
                    {"text": '"Wait," she whispered, though the corridor was empty.', "rationale": "Opens with voice.", "glue_pct": 20.0},
                ],
            }),
        )

    page.route("**/api/discuss/highlight-suggest", handle)
    unstick_btn.click()
    card = page.locator("#hlSuggestCard")
    card.wait_for(state="visible")
    assert "Suggest for TODO" in card.locator(".hl-card-title").inner_text()

    _suggest_with(card, "Codex")
    page.wait_for_selector("#hlSuggestCard .hl-card-option")
    assert len(requests) == 1
    assert requests[0]["pass"] == "todo_unstick"
    assert "[TODO:" in requests[0]["paragraph"]

    card.locator(".hl-card-use").first.click()
    _wait_until(lambda: bridge_prose in page.locator("#sceneProseHost").inner_text())
    _wait_until(lambda: page.locator("#hlSuggestCard .hl-card-applied").inner_text().startswith("Applied ·"))

    # Undo restores the original <!-- TODO: ... --> block.
    card.get_by_role("button", name="Undo").click()
    _wait_until(lambda: bridge_prose not in page.locator("#sceneProseHost").inner_text())
    assert page.locator("#sceneProseHost .pm-annotation-todo").count() >= 1


def test_drafting_momentum_todo_insertion_word_delta_and_sprint_timer(page: Page, server: ProseviewServer):
    open_scene(page, server, SCENE_REL)
    page.click("#sceneEditBtn")
    page.wait_for_function("window._pmEditMode === true")

    delta = page.locator("#sceneEditWordDelta")
    assert delta.inner_text() == "+0w"

    # Start and stop the 15-minute sprint timer.
    sprint = page.locator("#sceneSprintBtn")
    assert "15m" in sprint.inner_text()
    sprint.click()
    assert "is-running" in (sprint.get_attribute("class") or "")
    sprint.click()
    assert "15m" in sprint.inner_text()

    # Insert an inline TODO from the edit bar button and save it to return to prose.
    page.click("#sceneEditTodoBtn")
    inp = page.locator("#sceneProseHost .pm-annotation-editing .pm-annotation-edit-text")
    inp.wait_for(state="visible")
    inp.fill("Bridge the hallway transition here")
    inp.press("Enter")
    _wait_until(lambda: "Bridge the hallway transition here" in page.locator("#sceneProseHost").inner_text())

    # Typing prose updates the live session word delta.
    page.locator("#sceneProseHost .ProseMirror p").first.click()
    page.keyboard.type(" Extra drafting words here ")
    _wait_until(lambda: delta.inner_text() not in ("+0w", ""))
    assert delta.inner_text().startswith("+")
    page.click("#sceneEditBar .scene-edit-cancel")
    page.wait_for_function("window._pmEditMode === false")


def test_scene_edit_word_counts_toggle_format_between_exact_and_compact(page: Page, server: ProseviewServer):
    # The edit pill's scene / book total shows only with the word stats bar off.
    page.add_init_script("localStorage.setItem('proseview-word-stats-bar', 'off')")
    open_scene(page, server, SCENE_REL)
    page.click("#sceneEditBtn")
    page.wait_for_function("window._pmEditMode === true")

    total_el = page.locator("#sceneEditWordTotal")
    counts_btn = page.locator("#sceneEditWordCounts")
    total_el.wait_for(state="visible")

    # Format B (default): exact "X / Y"
    initial_text = total_el.inner_text()
    assert "/" in initial_text
    parts = [p.strip() for p in initial_text.split("/")]
    assert len(parts) == 2
    assert not parts[0].endswith("k")
    assert not parts[1].endswith("k")

    # Tooltip mentions session, scene and manuscript
    tip = counts_btn.get_attribute("data-tip")
    assert "in scene" in tip
    assert "in manuscript" in tip

    # Click toggles to Format A (compact)
    counts_btn.click()
    compact_text = total_el.inner_text()
    assert "/" in compact_text
    c_parts = [p.strip() for p in compact_text.split("/")]
    assert c_parts[1].endswith("k") or int(c_parts[1].replace(",", "")) < 1000

    # Click again toggles back to Format B
    counts_btn.click()
    assert total_el.inner_text() == initial_text

    page.click("#sceneEditBar .scene-edit-cancel")
    page.wait_for_function("window._pmEditMode === false")


def test_where_you_left_off_preview_and_overview_scene_cards_and_filters(page: Page, server: ProseviewServer):
    # Scene after the first shows "Where you left off" from the previous scene.
    open_scene(page, server, ANNOTATED_SCENE_REL)
    tail = page.locator("#scenePrevTail")
    tail.wait_for(state="visible")
    assert "Where you left off" in tail.locator(".scene-prev-tail-summary").inner_text()
    tail_box = tail.bounding_box()
    prose_box = page.locator("#sceneProseHost").bounding_box()
    assert abs(tail_box["width"] - prose_box["width"]) <= 1, f"Tail width {tail_box['width']} must match prose width {prose_box['width']}"
    assert abs(tail_box["x"] - prose_box["x"]) <= 1, f"Tail left {tail_box['x']} must be flush with prose left {prose_box['x']}"
    # Verify alignment also holds when the window is maximized / widened:
    page.set_viewport_size({"width": 2048, "height": 1080})
    page.wait_for_timeout(200)
    tail_box_wide = tail.bounding_box()
    prose_box_wide = page.locator("#sceneProseHost").bounding_box()
    assert abs(tail_box_wide["width"] - prose_box_wide["width"]) <= 1, f"Wide tail width {tail_box_wide['width']} must match prose width {prose_box_wide['width']}"
    assert abs(tail_box_wide["x"] - prose_box_wide["x"]) <= 1, f"Wide tail left {tail_box_wide['x']} must be flush with prose left {prose_box_wide['x']}"
    tail.locator(".scene-prev-tail-summary").click()
    assert len(tail.locator(".scene-prev-tail-para").all_inner_texts()) >= 1

    # Return to dashboard and switch the Overview scene list to Cards view + filters.
    page.evaluate("closeSceneModal()")
    page.locator('#activityBar [data-tab="outline"]').click()
    page.wait_for_selector("#sceneViewCardsBtn", state="visible")
    page.click("#sceneViewCardsBtn")
    grid = page.locator("#sceneCardsGrid")
    grid.wait_for(state="visible")
    assert grid.locator(".scene-overview-card").count() >= 2
    assert "Goal" in grid.inner_text()
    assert "Conflict" in grid.inner_text()

    page.select_option("#issueFilter", "stubs")
    visible_cards = page.evaluate(
        "() => [...document.querySelectorAll('#sceneCardsGrid .scene-overview-card')].filter(c => c.style.display !== 'none').length"
    )
    assert visible_cards >= 1
    page.select_option("#issueFilter", "all")
    page.click("#sceneViewTableBtn")
    assert page.locator("#sceneTable").is_visible()


def test_where_you_left_off_renders_blockquote(page: Page, server: ProseviewServer):
    open_scene(page, server, ANNOTATED_SCENE_REL)
    result = page.evaluate("""() => {
        const mdWithQuote = [
            'Earlier paragraph.',
            '',
            '> Nima,',
            '>',
            '> Congratulations, and thank you for inviting me.',
            '>',
            '> Please stop by my office when you get a chance.',
            '>',
            '> Professor Perkins, PhD',
            '',
            'I didn\\'t invite you, lady. Patel did.'
        ].join('\\n');

        const prevParas = _extractProseTailParagraphs(mdWithQuote);
        const host = document.createElement('div');
        host.id = 'testTailHost';
        document.body.appendChild(host);

        const details = document.createElement('details');
        const body = document.createElement('div');
        body.className = 'scene-prev-tail-body';
        prevParas.forEach(function(para) {
            if (typeof renderSafeMarkdown === 'function') {
                var block = document.createElement('div');
                renderSafeMarkdown(block, para);
                while (block.firstChild) {
                    var child = block.firstChild;
                    if (child.nodeType === 1) {
                        if (child.tagName === 'P') child.classList.add('scene-prev-tail-para');
                        child.querySelectorAll('p').forEach(function(pEl) {
                            pEl.classList.add('scene-prev-tail-para');
                        });
                    }
                    body.appendChild(child);
                }
            }
        });
        details.appendChild(body);
        host.appendChild(details);

        const bq = body.querySelector('blockquote');
        const bqParas = bq ? [...bq.querySelectorAll('p')].map(p => p.textContent) : [];
        const bodyText = body.textContent;
        const allParaClasses = [...body.querySelectorAll('p')].every(p => p.classList.contains('scene-prev-tail-para'));
        host.remove();

        // Also test markdown ending directly in a blockquote
        const mdEndingInQuote = [
            'Intro prose.',
            '',
            '> Final thought in a blockquote.'
        ].join('\\n');
        const endingQuoteParas = _extractProseTailParagraphs(mdEndingInQuote);

        return {
            prevParasCount: prevParas.length,
            hasBlockquote: !!bq,
            bqParas: bqParas,
            bodyText: bodyText,
            allParaClasses: allParaClasses,
            hasRawQuoteSyntax: bodyText.includes('> >') || bodyText.includes('> Nima'),
            endingQuoteParasCount: endingQuoteParas.length,
            endingQuoteIsRaw: endingQuoteParas[1] && endingQuoteParas[1].startsWith('>')
        };
    }""")
    assert result["prevParasCount"] == 2
    assert result["hasBlockquote"] is True
    assert "Congratulations, and thank you for inviting me." in result["bqParas"]
    assert result["hasRawQuoteSyntax"] is False
    assert result["allParaClasses"] is True
    assert result["endingQuoteParasCount"] == 2
    assert result["endingQuoteIsRaw"] is True


def test_where_you_left_off_formats_markdown_paragraphs_callouts_and_comments(page: Page, server: ProseviewServer):
    open_scene(page, server, ANNOTATED_SCENE_REL)
    result = page.evaluate("""() => {
        const prevPath = paths[curIdx - 1];
        const saved = contents[prevPath];
        try {
            // 1. Two Markdown paragraphs with inline formatting, comments, and trailing defs
            contents[prevPath] = [
                'Earlier line.',
                '',
                '<!-- NOTE: hugging comment --> She paused at the *threshold* with a **deep** breath.',
                '',
                'He answered softly. <!-- TODO: tighten beat --> *Not yet.*',
                '',
                '<!-- TODO: trailing comment -->',
                '[unused]: https://example.com',
            ].join('\\n');
            renderScenePrevTail(paths[curIdx]);
            const tail1 = document.getElementById('scenePrevTail');
            tail1.open = true;
            const body1 = tail1.querySelector('.scene-prev-tail-body');
            const paras1 = [...body1.querySelectorAll(':scope > p.scene-prev-tail-para')];
            const firstMarginBottom = paras1[0] ? parseFloat(getComputedStyle(paras1[0]).marginBottom) : 0;
            const lastMarginBottom = paras1[1] ? parseFloat(getComputedStyle(paras1[1]).marginBottom) : 0;
            const bodyFont = getComputedStyle(body1).fontFamily;
            const emCount = body1.querySelectorAll('em').length;
            const strongCount = body1.querySelectorAll('strong').length;
            const text1 = body1.textContent;

            // 2. Callout + blockquote should render cleanly without raw [!type] or Discuss click attrs
            contents[prevPath] = [
                'Opening line.',
                '',
                '> [!letter] A *letter*, undated',
                '> Mara, the boat has gone.',
                '>',
                '> — T.',
                '',
                '> Every harbour keeps one ghost.',
            ].join('\\n');
            renderScenePrevTail(paths[curIdx]);
            const tail2 = document.getElementById('scenePrevTail');
            tail2.open = true;
            const body2 = tail2.querySelector('.scene-prev-tail-body');
            const callout = body2.querySelector('.pv-callout[data-callout="letter"]');
            const calloutTitle = callout ? callout.querySelector('.pv-callout-title') : null;
            const calloutParas = callout ? [...callout.querySelectorAll('p.scene-prev-tail-para')].map(p => p.textContent) : [];
            const bq = body2.querySelector('blockquote');

            return {
                paraCount1: paras1.length,
                firstMarginBottom,
                lastMarginBottom,
                bodyFont,
                emCount,
                strongCount,
                hasCommentLeak: text1.includes('<!--') || text1.includes('TODO') || text1.includes('NOTE'),
                hasDefLeak: text1.includes('[unused]'),
                hasCallout: !!callout,
                calloutTitleText: calloutTitle ? calloutTitle.textContent : '',
                calloutTitleHasEm: !!(calloutTitle && calloutTitle.querySelector('em')),
                calloutParas,
                body2Text: body2.textContent,
                hasBlockquote: !!bq,
                bqHasDiscussClass: !!(bq && bq.classList.contains('discuss-clickable-quote')),
                bqHasButtonRole: !!(bq && bq.getAttribute('role') === 'button'),
            };
        } finally {
            contents[prevPath] = saved;
            renderScenePrevTail(paths[curIdx]);
        }
    }""")
    assert result["paraCount1"] == 2
    assert result["firstMarginBottom"] >= 12
    assert result["lastMarginBottom"] == 0
    assert result["emCount"] == 2
    assert result["strongCount"] == 1
    assert result["hasCommentLeak"] is False
    assert result["hasDefLeak"] is False
    assert result["hasCallout"] is True
    assert result["calloutTitleText"] == "A letter, undated"
    assert result["calloutTitleHasEm"] is True
    assert result["calloutParas"] == ["Mara, the boat has gone.", "— T."]
    assert "[!letter]" not in result["body2Text"]
    assert result["hasBlockquote"] is True
    assert result["bqHasDiscussClass"] is False
    assert result["bqHasButtonRole"] is False


@pytest.fixture(autouse=True)
def restore_group_library(request, server):
    if not (request.node.name.startswith("test_group_") or request.node.name.startswith("test_writers_group_")):
        yield
        return
    original = server.post_json("/api/discuss/group-settings", {}).json()["settings"]["library"]
    yield
    server.post_json("/api/discuss/group-settings", {"save": True, "library": original})


class _GroupCalls:
    """Observed server invitations, independent of the browser's polling cadence."""
    def __init__(self, page):
        self.page, self.rows = page, {}

    def snapshot(self):
        data = self.page.evaluate("""() => {
            const session = _groupSessionsByScene[_groupCurrentScenePath()];
            return session && session.runtime ? session.runtime : null;
        }""")
        if data:
            for step in data["steps"]:
                if step["state"] in ("queued", "cancelled"):
                    continue
                turns = data["turns"]
                end = next((i for i, turn in enumerate(turns) if turn.get("step_id") == step["id"] and turn["role"] == "critic"), len(turns))
                history = turns[:end]
                attachments = []
                for turn in history:
                    for item in turn.get("attachments", []):
                        if item not in attachments:
                            attachments.append(item)
                self.rows[step["id"]] = {"seat": step["seat"], "participants": data["participants"], "history": history, "attachments": attachments}
        return list(self.rows.values())

    def __iter__(self): return iter(self.snapshot())
    def __getitem__(self, index): return self.snapshot()[index]
    def __len__(self): return len(self.snapshot())
    def __eq__(self, other): return self.snapshot() == other


def _group_idle(page):
    page.wait_for_function("() => { const s = _groupSessionsByScene[_groupCurrentScenePath()]; return s && s.turns.length && !s.busy && !s.queue.length && !(s.outbox || []).length && !s.sendingOutbox && (!s.runtime || ['idle', 'review'].includes(s.runtime.status)); }")


def _open_group_settings(page: Page) -> None:
    page.locator("#activitySettingsBtn").click()
    page.locator("#settingsDialog").get_by_role("tab", name="Group", exact=True).click()
    page.wait_for_selector("#settingsPanelGroup:not([hidden]) .group-library-card")


def test_writers_group_previews_explicit_invitations_and_optional_recap(page: Page, server: ProseviewServer):
    requests, moderators = _GroupCalls(page), []
    page.on("request", lambda req: moderators.append(req.url) if req.url.endswith('/api/discuss/group-moderator') else None)
    open_scene(page, server, SCENE_REL)
    page.evaluate("showScenePanelTab('group')")
    pane = page.locator("#sceneGroupPane")
    _wait_until(lambda: pane.locator('.group-starter-card:not([data-preset="second_opinion"])').count() == 4)
    assert pane.locator('.group-starter-card[data-preset="deepen_and_layer"]').is_visible()
    pane.get_by_role("button", name="2 agents", exact=True).click()
    assert "Story Editor · Codex" in pane.locator("#groupHeaderSummary").inner_text()
    pane.locator("#groupSwapAgentsBtn").click()
    assert "Story Editor · Claude ↔ Voice Editor · Codex" in pane.locator("#groupHeaderSummary").inner_text()
    pane.get_by_role("combobox", name="Group participant 1", exact=True).select_option("voice-editor")
    assert pane.get_by_role("combobox", name="Group participant 2", exact=True).input_value() == "story-editor"
    pane.get_by_role("combobox", name="Group participant 1", exact=True).select_option("story-editor")
    pane.locator("#groupSwapAgentsBtn").click()
    assert "Story Editor · Codex ↔ Voice Editor · Claude" in pane.locator("#groupHeaderSummary").inner_text()
    pane.locator('.group-starter-card[data-preset="editorial_critique"]').click()
    preview = pane.locator("#groupPresetPreview")
    preview.wait_for()
    assert requests == []
    pane.get_by_role("combobox", name="Preset invitations", exact=True).select_option("3")
    pane.get_by_role("combobox", name="Preset recap", exact=True).select_option("2")
    assert preview.locator("li").count() == 3
    pane.locator("#groupStartPresetBtn").click()
    _group_idle(page)
    assert [r["seat"] for r in requests] == [1, 2, 1, 2]
    assert pane.locator(".group-preset-invitation").count() == 4
    assert pane.locator(".group-turn-card.is-critic-1").count() == 2
    assert pane.locator(".group-turn-card.is-critic-2").count() == 2
    assert pane.locator(".group-turn-tag").last.inner_text() == "Recap"
    assert pane.locator("#groupContinueToFiveBtn").is_visible()
    pane.locator("#groupInput").fill("@all What about the ending?")
    pane.locator("#groupSendBtn").click()
    _group_idle(page)
    assert [r["seat"] for r in requests] == [1, 2, 1, 2, 1, 2]
    assert pane.locator(".group-preset-invitation").count() == 4
    assert pane.locator("#groupPlanCard").count() == 0 and moderators == []
    pane.locator("#groupInput").fill("@Claude summarize the action items we all agreed on.")
    pane.locator("#groupSendBtn").click()
    _group_idle(page)
    assert [r["seat"] for r in requests][-1:] == [2]
    assert len(requests[-1]["history"]) == 12, "the complete shared thread reaches the ordinary agent"


def test_group_profiles_presets_and_snapshot_names_survive_reload(page: Page, server: ProseviewServer):
    open_scene(page, server, SCENE_REL)
    page.evaluate("showScenePanelTab('group')")
    pane = page.locator("#sceneGroupPane")
    pane.get_by_role("button", name="History", exact=True).wait_for()
    assert pane.get_by_role("button", name="Settings").count() == 0
    _open_group_settings(page)
    cards = page.locator("#groupSettingsBody .group-library-card")
    cards.nth(0).locator("summary").click()
    page.get_by_role("textbox", name="Profile 1 name", exact=True).fill("Plot & Stakes <b>")
    page.get_by_role("textbox", name="Profile 1 style", exact=True).fill("Curious and direct")
    cards.nth(3).locator("summary").click()
    page.get_by_role("combobox", name="Preset 1 invitations", exact=True).select_option("2")
    page.get_by_role("combobox", name="Preset 1 recap", exact=True).select_option("0")
    page.get_by_role("textbox", name="Preset 1 invitation 1", exact=True).fill("Look at the opening with fresh eyes.")
    assert "Moderator" not in page.locator("#settingsPanelGroup").inner_text()
    page.click("#settingsSaveBtn")
    _wait_until(lambda: page.locator("#settingsSaveBtn").inner_text() == "Saved")
    page.click("#settingsDialog .ledger-close")
    pane.locator("#groupInput").fill("continue")
    pane.locator("#groupSendBtn").click()
    _group_idle(page)
    user = pane.locator(".group-turn-card.is-user")
    assert user.locator(".chat-message-name").inner_text() == "Me"
    box = user.bounding_box()
    assert box["width"] < 200 and box["height"] < 90
    assert pane.locator(".is-critic-1 .chat-message-name").inner_text() == "Plot & Stakes <b> · Codex"
    assert pane.locator(".is-critic-1 .chat-message-name b").count() == 0
    # Settings edits do not rename an ongoing or saved conversation.
    _open_group_settings(page)
    profile = page.locator("#groupSettingsBody .group-library-card").first
    if profile.get_attribute("open") is None:
        profile.locator("summary").click()
    page.get_by_role("textbox", name="Profile 1 name", exact=True).fill("Renamed Editor")
    page.click("#settingsSaveBtn")
    _wait_until(lambda: page.locator("#settingsSaveBtn").inner_text() == "Saved")
    page.click("#settingsDialog .ledger-close")
    assert "Plot & Stakes <b> · Codex" in pane.inner_text()
    page.wait_for_function("() => !_groupSessionFor(_groupCurrentScenePath())._saving")
    page.reload()
    open_scene(page, server, SCENE_REL)
    page.evaluate("showScenePanelTab('group')")
    pane.locator(".is-critic-2 .chat-message-name").wait_for(timeout=20000)
    assert "Plot & Stakes <b> · Codex" in pane.inner_text()
    pane.locator("#groupResetBtn").click()
    pane.locator('.group-starter-card[data-preset="editorial_critique"]').click()
    assert pane.locator("#groupPresetPreview li").count() == 2
    assert "Look at the opening with fresh eyes." in pane.locator("#groupPresetPreview").inner_text()
    assert pane.get_by_role("combobox", name="Preset recap", exact=True).input_value() == "0"
    assert "Renamed Editor" in pane.locator("#groupHeaderSummary").inner_text()


@pytest.mark.parametrize("both_pass", [False, True])
def test_group_pass_is_quiet_and_does_not_cancel_the_next_invitation(page: Page, server: ProseviewServer, both_pass):
    requests = _GroupCalls(page)
    open_scene(page, server, SCENE_REL)
    page.evaluate("showScenePanelTab('group')")
    pane = page.locator("#sceneGroupPane")
    pane.get_by_role("button", name="2 agents", exact=True).click()
    pane.locator("#groupInput").fill("Anything to add? GROUP_PASS_CODEX" + (" GROUP_PASS_CLAUDE" if both_pass else ""))
    pane.locator("#groupSendBtn").click()
    _group_idle(page)
    assert [r["seat"] for r in requests] == [1, 2]
    assert requests[1]["history"][-1]["passed"] is True
    assert pane.locator(".is-critic-1").count() == 0
    assert pane.locator(".is-critic-2").count() == (0 if both_pass else 1)
    assert "[GROUP_PASS]" not in pane.inner_text()
    note = pane.locator('.group-pass-note')
    assert note.count() == 1
    assert note.inner_text() == ('Both editors had no additions.' if both_pass else 'Story Editor · Codex had no additions.')
    page.wait_for_function("() => !_groupSessionFor(_groupCurrentScenePath())._saving")
    page.reload()
    open_scene(page, server, SCENE_REL)
    page.evaluate("showScenePanelTab('group')")
    pane.locator(".is-user").wait_for(timeout=20000)
    assert pane.locator(".is-critic-1").count() == 0
    assert pane.locator('.group-pass-note').inner_text() == ('Both editors had no additions.' if both_pass else 'Story Editor · Codex had no additions.')


def test_group_settings_can_create_profiles_and_presets_and_preview_a_different_pair(page: Page, server: ProseviewServer, tmp_path):
    requests = _GroupCalls(page)
    open_scene(page, server, SCENE_REL)
    page.evaluate("showScenePanelTab('group')")
    pane = page.locator("#sceneGroupPane")
    _open_group_settings(page)
    page.get_by_role("button", name="+ Add profile", exact=True).click()
    page.get_by_role("textbox", name="Profile 4 name", exact=True).fill("First Reader")
    page.get_by_role("textbox", name="Profile 4 specialty", exact=True).fill("Reader expectations and unanswered questions")
    page.get_by_role("combobox", name="Profile 4 provider", exact=True).select_option("claude")
    profile_id = page.evaluate("_rm.library.profiles[3].id")
    preset_prefix = f"Preset {page.evaluate('_rm.library.presets.length + 1')}"
    page.get_by_role("button", name="+ Add preset", exact=True).click()
    page.get_by_role("textbox", name=f"{preset_prefix} name", exact=True).fill("Fresh reader discussion")
    page.get_by_role("combobox", name=f"{preset_prefix} room size", exact=True).select_option("2")
    page.get_by_role("combobox", name=f"{preset_prefix} participant 1", exact=True).select_option(profile_id)
    page.get_by_role("combobox", name=f"{preset_prefix} participant 2", exact=True).select_option("story-editor")
    page.get_by_role("combobox", name=f"{preset_prefix} invitations", exact=True).select_option("2")
    page.get_by_role("textbox", name=f"{preset_prefix} invitation 1", exact=True).fill("What questions would a new reader ask?")
    page.locator("#settingsDialog").screenshot(path=str(tmp_path / "group-settings.png"))
    page.click("#settingsSaveBtn")
    _wait_until(lambda: page.locator("#settingsSaveBtn").inner_text() == "Saved")
    page.click("#settingsDialog .ledger-close")
    pane.get_by_role("button", name="Fresh reader discussion 2 turns", exact=False).click()
    assert pane.get_by_role("combobox", name="Group participant 1", exact=True).input_value() == profile_id
    assert pane.get_by_role("combobox", name="Group participant 2", exact=True).input_value() == "story-editor"
    assert "@FirstReader, What questions would a new reader ask?" in pane.locator("#groupPresetPreview").inner_text()
    pane.screenshot(path=str(tmp_path / "group-preview.png"))
    assert requests == []
    pane.locator("#groupStartPresetBtn").click()
    _group_idle(page)
    assert [r["participants"][r["seat"] - 1]["agent"] for r in requests] == ["claude", "codex"]
    assert pane.locator(".is-critic-1 .chat-message-name").inner_text() == "First Reader · Claude"
    assert pane.locator(".is-critic-2 .chat-message-name").inner_text() == "Story Editor · Codex"
    pane.screenshot(path=str(tmp_path / "group-conversation.png"))


def test_group_legacy_plan_can_still_be_reopened_added_to_todo_and_applied(page: Page, server: ProseviewServer):
    response = server.post_json("/api/discuss/group-history", {"action": "save", "session": {
        "id": "legacy-plan", "scene": SCENE_REL, "title": "Earlier discussion", "turns": [{"role": "user", "text": "Review this scene."}],
        "plans": [{"after_turn": 1, "agent": "claude", "items": [
            {"title": "Cut the opening weather line", "line": "17", "original": "The weather was grey.", "replacement": "She had used the same four digits since spring.", "detail": "Open on the safe.", "proposed_by": "Critic 1", "accepted": True},
            {"title": "Keep the dialogue subtext clipped", "detail": "Let the pause carry the tension.", "proposed_by": "Critic 2", "accepted": False}],
            "open": [{"issue": "When to reveal the safe code", "critic1": "Here", "critic2": "Later"}]}]}})
    assert response.json()["ok"]
    open_scene(page, server, SCENE_REL)
    page.evaluate("showScenePanelTab('group')")
    plan = page.locator("#groupPlanCard")
    plan.wait_for(timeout=20000)
    assert plan.locator(".group-plan-item").count() == 2
    assert plan.locator('[data-consensus="agreed"] .group-plan-check').is_checked()
    assert not plan.locator('[data-consensus="suggested"] .group-plan-check').is_checked()
    plan.locator(".group-todo-btn").first.click()
    _wait_until(lambda: "<!-- TODO: Cut the opening weather line" in (server.root / "manuscript" / SCENE_REL).read_text())
    page.locator("#groupApplyBtn").click()
    _wait_until(lambda: page.locator("#utilityTabClaude").get_attribute("aria-selected") == "true")
    _wait_until(lambda: "Group revision plan" in page.locator("#discussLog").inner_text())


def test_group_mentions_pick_and_route_only_the_addressed_editors(page: Page, server: ProseviewServer):
    requests = _GroupCalls(page)
    open_scene(page, server, SCENE_REL)
    page.evaluate("showScenePanelTab('group')")
    pane = page.locator("#sceneGroupPane")
    pane.locator("#groupInput").fill("@VoiceEditr")
    pane.locator("#groupInput").press("ArrowLeft")
    pane.locator("#groupInput").press_sequentially("o")
    pane.locator("#groupInput").press("Tab")
    assert pane.locator("#groupInput").input_value() == "@VoiceEditor ", "completing a tag mid-word must replace its remaining suffix"
    pane.locator("#groupInput").fill("@")
    picker = pane.get_by_role("listbox", name="Mention an editor or project file")
    picker.wait_for(state="visible")
    assert "Story Editor" in picker.inner_text() and "Codex" in picker.inner_text()
    assert "Voice Editor" in picker.inner_text() and "Claude" in picker.inner_text()
    pane.locator("#groupInput").press("ArrowDown")
    pane.locator("#groupInput").press("Enter")
    assert pane.locator("#groupInput").input_value() == "@VoiceEditor "
    assert pane.locator(".group-turn-card").count() == 0, "selecting a tag must not send"
    assert pane.locator("#groupTargetSelect").input_value() == "critic2"
    assert not pane.locator("#groupTargetSelect").is_enabled()
    pane.locator("#groupInput").press_sequentially("What do you think about the voice?")
    pane.locator("#groupInput").press("Enter")
    _group_idle(page)
    assert [req['seat'] for req in requests] == [2]
    assert pane.locator(".group-turn-card.is-critic-1").count() == 0
    assert "@VoiceEditor" in pane.locator(".group-turn-card.is-user").inner_text()

    # Unique provider aliases work without opening the picker.
    pane.locator("#groupInput").fill("@Codex give me another take.")
    pane.locator("#groupSendBtn").click()
    _group_idle(page)
    assert [req['seat'] for req in requests] == [2, 1]

    # Mention order is speaking order, independent of the normal To selector.
    pane.locator("#groupInput").fill("@VoiceEditor and @StoryEditor: discuss this together.")
    pane.locator("#groupSendBtn").click()
    _group_idle(page)
    assert [req['seat'] for req in requests] == [2, 1, 2, 1]
    pane.locator("#groupInput").fill("Email me at someone@claude.example; this is not a mention.")
    assert pane.locator("#groupTargetSelect").is_enabled()
    assert pane.locator("#groupTargetSelect").input_value() == "critic1"
    pane.locator("#groupInput").fill("@")
    pane.locator("#groupInput").press("Escape")
    assert picker.is_hidden()
    assert pane.locator("#groupInput").input_value() == "@"
    _open_group_settings(page)
    page.locator("#groupSettingsBody .group-library-card").nth(0).locator("summary").click()
    page.locator("#groupSettingsBody .group-library-card").nth(1).locator("summary").click()
    page.get_by_role("textbox", name="Profile 1 name", exact=True).fill("Editor")
    page.get_by_role("textbox", name="Profile 2 name", exact=True).fill("Editor")
    page.get_by_role("combobox", name="Profile 2 provider", exact=True).select_option("codex")
    page.click("#settingsSaveBtn")
    _wait_until(lambda: page.locator("#settingsSaveBtn").inner_text() == "Saved")
    page.click("#settingsDialog .ledger-close")
    assert "Story Editor · Codex" in pane.inner_text(), "current participants are frozen"
    pane.locator("#groupResetBtn").click()
    pane.locator("#groupInput").fill("@Codex")
    assert picker.get_by_role("option").filter(has_text="Editor · Codex").count() == 2
    assert pane.locator("#groupTargetSelect").is_enabled(), "an ambiguous provider alias must not silently choose a seat"
    picker.get_by_role("option").filter(has_text="@Editor2").click()
    assert pane.locator("#groupInput").input_value() == "@Editor2 "
    pane.locator("#groupInput").press_sequentially("Please give me your view.")
    pane.locator("#groupSendBtn").click()
    _group_idle(page)
    assert [req['seat'] for req in requests] == [2, 1, 2, 1, 2]


def test_group_file_mentions_supply_reference_text_without_changing_editor_routing(page: Page, server: ProseviewServer):
    requests = _GroupCalls(page)
    open_scene(page, server, SCENE_REL)
    page.evaluate("showScenePanelTab('group')")
    pane = page.locator("#sceneGroupPane")
    pane.locator("#groupInput").fill("@Codex Compare this with @02-walk")
    picker = pane.get_by_role("listbox", name="Mention an editor or project file")
    picker.wait_for(state="visible")
    assert "manuscript/ch01/02-walk.md" in picker.inner_text()
    pane.locator("#groupInput").press("Enter")
    assert pane.locator("#groupInput").input_value() == "@Codex Compare this with @manuscript/ch01/02-walk.md "
    assert pane.locator("#groupTargetSelect").input_value() == "critic1"
    pane.locator("#groupInput").press("Enter")
    _group_idle(page)
    assert [req["seat"] for req in requests] == [1]
    assert requests[0]["attachments"] == [{"kind": "file", "path": "manuscript/ch01/02-walk.md"}]
    records = [json.loads(line) for line in (server.home / "fake-codex-received.jsonl").read_text().splitlines()]
    assert any(
        "Mentioned: manuscript/ch01/02-walk.md" in record["params"]["input"][0]["text"]
        for record in records if record.get("params", {}).get("input")
    )
    collision = page.evaluate('''() => {
        const original = _discussContextCandidateCache;
        _discussContextCandidateCache = discussContextCandidates().concat([{kind:'file',path:'StoryEditor.md',name:'StoryEditor.md'}]);
        try { return _groupMentionRecipients('@StoryEditor.md'); }
        finally { _discussContextCandidateCache = original; }
    }''')
    assert collision == [], "a filename that begins with an editor handle must not address that editor"
    # File-only messages retain the ordinary To setting and shared context.
    pane.locator("#groupInput").fill("Compare again with @manuscript/ch01/02-walk.md")
    assert pane.locator("#groupTargetSelect").is_enabled()
    assert pane.locator("#groupTargetSelect").input_value() == "critic1"
    pane.locator("#groupSendBtn").click()
    _group_idle(page)
    assert [req["seat"] for req in requests] == [1, 1]
    page.evaluate("attachSelectionToGroup('Quoted @scripts/check_continuity.py', null)")
    pane.locator("#groupInput").fill("Keep discussing the scene.")
    pane.locator("#groupSendBtn").click()
    _group_idle(page)
    assert requests[-1]["attachments"] == [{"kind": "file", "path": "manuscript/ch01/02-walk.md"}], "quoted selections must not add file reads"


@pytest.mark.parametrize("decision", ["Accept once", "Decline"])
def test_group_tools_show_approvals_in_the_group_and_leave_single_chat_separate(page: Page, server: ProseviewServer, decision):
    open_scene(page, server, SCENE_REL)
    page.evaluate("showScenePanelTab('group')")
    pane = page.locator("#sceneGroupPane")
    pane.locator("#groupInput").fill("@Codex REQUEST_APPROVAL inspect the project for this question.")
    pane.locator("#groupSendBtn").click()
    approvals = pane.locator("#groupLiveApprovals")
    approvals.get_by_role("heading", name="Approval required").wait_for(timeout=20000)
    assert "printf approved" in approvals.inner_text()
    assert page.locator("#utilityTabGroup").get_attribute("aria-selected") == "true"
    approvals.get_by_role("button", name=decision, exact=True).click()
    _group_idle(page)
    assert pane.locator(".group-turn-card.is-critic-1").count() == 1
    assert pane.locator(".group-turn-card.is-critic-2").count() == 0
    assert ("Approval resolved: accept" if decision == "Accept once" else "Approval resolved: decline") in pane.inner_text()
    page.click("#utilityTabCodex")
    page.wait_for_function("() => document.querySelector('#discussConnection').innerText.startsWith('Live')")
    assert "REQUEST_APPROVAL inspect" not in page.locator("#discussLog").inner_text()


def test_group_can_stop_while_a_tool_is_waiting_for_approval(page: Page, server: ProseviewServer):
    open_scene(page, server, SCENE_REL)
    page.evaluate("showScenePanelTab('group')")
    pane = page.locator("#sceneGroupPane")
    pane.locator("#groupInput").fill("@Codex REQUEST_APPROVAL inspect this scene.")
    pane.locator("#groupSendBtn").click()
    pane.locator("#groupLiveApprovals").get_by_role("heading", name="Approval required").wait_for(timeout=20000)
    pane.get_by_role("button", name="Stop", exact=True).click()
    _wait_until(lambda: pane.locator("#groupLiveApprovals").count() == 0)
    assert pane.locator("#groupSendBtn").is_visible()
    assert pane.locator(".group-turn-card.is-critic-1").count() == 0


def test_group_file_edits_can_be_undone_before_the_discussion_continues(page: Page, server: ProseviewServer):
    original = (server.root / "manuscript" / SCENE_REL).read_text()
    open_scene(page, server, SCENE_REL)
    page.evaluate("showScenePanelTab('group')")
    pane = page.locator("#sceneGroupPane")
    pane.locator("#groupInput").fill("@Codex SELECT_FILE_CHANGE make this edit.")
    pane.locator("#groupSendBtn").click()
    review = pane.locator(".group-tool-review")
    review.get_by_role("button", name="Expand view", exact=True).wait_for(timeout=20000)
    _group_idle(page)
    assert pane.locator("#groupSendBtn").inner_text() == "Send"
    assert pane.get_by_role("button", name="Continue discussion").count() == 0
    assert (server.root / "manuscript" / SCENE_REL).read_text() != original
    review.get_by_role("button", name="Expand view", exact=True).click()
    page.locator("#discussDiffModalContent .discuss-review-table").first.wait_for()
    page.get_by_role("button", name="Close diff viewer", exact=True).click()
    review.get_by_role("button", name="Undo all", exact=True).click()
    _wait_until(lambda: (server.root / "manuscript" / SCENE_REL).read_text() == original)
    _wait_until(lambda: review.count() == 0)
    _group_idle(page)


@pytest.mark.parametrize("agent", ["codex", "claude"])
def test_shared_chat_cards_keep_short_messages_compact(page: Page, server: ProseviewServer, agent):
    open_scene(page, server, SCENE_REL)
    page.evaluate("agent => showDiscussAgentTab(agent)", agent)
    page.wait_for_function("() => document.querySelector('#discussConnection').innerText.startsWith('Live')")
    page.locator("#discussInput").fill("continue")
    page.locator("#discussSend").click()
    _wait_until(lambda: page.locator("#discussLog > .discuss-message.assistant:not(.discuss-stream-draft)").count() > 0, timeout=20)
    user = page.locator("#discussLog > .chat-message-card.user").last
    reply = page.locator("#discussLog > .chat-message-card.assistant:not(.discuss-stream-draft)").last
    assert user.locator(".chat-message-name").inner_text() == "Me"
    assert reply.locator(".chat-message-name").inner_text() == agent.title()
    assert reply.get_by_role("button", name="Copy message", exact=True).count() == 1
    box = user.bounding_box()
    # One line of text plus the row under it that holds Edit and Copy.
    assert box["width"] < 200 and box["height"] < 125


def test_group_mentions_remain_highlighted_unbroken_and_edit_as_one_item(page: Page, server: ProseviewServer, tmp_path):
    open_scene(page, server, SCENE_REL)
    page.evaluate("showScenePanelTab('group')")
    pane = page.locator("#sceneGroupPane")
    text = "@StoryEditor compare this with @manuscript/ch01/02-walk.md please."
    input = pane.locator("#groupInput")
    input.fill(text)
    assert pane.locator(".group-input-mirror .discuss-mention").all_text_contents() == ["@StoryEditor", "@manuscript/ch01/02-walk.md"]
    # Both typed and picked mentions delete as a whole item.
    input.evaluate("el => el.setSelectionRange(13, 13)")
    input.press("Backspace")
    assert input.input_value() == "compare this with @manuscript/ch01/02-walk.md please."
    input.fill(text)
    end = text.index(" please.")
    input.evaluate("(el, end) => el.setSelectionRange(end, end)", end)
    input.press("Backspace")
    assert input.input_value() == "@StoryEditor compare this with  please."
    # Replacing part of a mention replaces the complete token.
    input.fill(text)
    input.evaluate("el => el.setSelectionRange(2, 4)")
    input.press_sequentially("Hello")
    assert input.input_value().startswith("Hello compare this")
    input.fill(text)
    pane.locator("#groupSendBtn").click()
    _group_idle(page)
    user = pane.locator(".is-user")
    chips = user.locator(".chat-mention")
    assert chips.all_text_contents() == ["@StoryEditor", "@manuscript/ch01/02-walk.md"]
    assert chips.evaluate_all("els => els.every(el => getComputedStyle(el).whiteSpace === 'nowrap' && getComputedStyle(el).userSelect === 'all')")
    assert chips.nth(1).get_attribute("title") == "manuscript/ch01/02-walk.md"
    pane.screenshot(path=str(tmp_path / "group-mention-chips.png"))
    page.context.grant_permissions(["clipboard-read", "clipboard-write"])
    user.get_by_role("button", name="Copy message", exact=True).click()
    assert page.evaluate("navigator.clipboard.readText()") == text
    page.wait_for_function("() => !_groupSessionFor(_groupCurrentScenePath())._saving")
    page.reload()
    open_scene(page, server, SCENE_REL)
    page.evaluate("showScenePanelTab('group')")
    pane.locator(".is-user .chat-mention").first.wait_for(timeout=20000)
    assert pane.locator(".is-user .chat-mention").all_text_contents() == ["@StoryEditor", "@manuscript/ch01/02-walk.md"]


def test_single_chat_file_mentions_keep_their_highlight_after_sending(page: Page, server: ProseviewServer):
    open_scene(page, server, SCENE_REL)
    page.evaluate("showDiscussAgentTab('codex')")
    page.wait_for_function("() => document.querySelector('#discussConnection').innerText.startsWith('Live')")
    text = "Compare with @manuscript/ch01/02-walk.md please."
    page.locator("#discussInput").fill(text)
    page.locator("#discussSend").click()
    user = page.locator("#discussLog > .chat-message-card.user").last
    user.locator(".chat-mention").wait_for()
    assert user.locator(".chat-mention").inner_text() == "@manuscript/ch01/02-walk.md"


@pytest.mark.parametrize("finish", ["Send follow-up", "Undo 1 change"])
def test_group_uses_the_large_chat_review_and_applies_its_per_change_choices(page: Page, server: ProseviewServer, tmp_path, finish):
    from .test_browser_e2e import OPENED_SECOND, CHANGED_SECOND, CHANGED_SENTENCE
    scene = server.root / "manuscript" / SCENE_REL
    open_scene(page, server, SCENE_REL)
    original_chat = page.evaluate("_discussConversationId")
    original_keep = page.evaluate("JSON.stringify(_discussReviewKeep)")
    page.evaluate("showScenePanelTab('group')")
    pane = page.locator("#sceneGroupPane")
    pane.locator("#groupInput").fill("SELECT_FILE_CHANGE make these edits, then discuss them together.")
    pane.locator("#groupSendBtn").click()
    review = pane.locator(".group-tool-review")
    expand = review.get_by_role("button", name="Expand view", exact=True)
    expand.wait_for(timeout=20000)
    _group_idle(page)
    assert pane.locator(".is-critic-2").count() == 1, "the next agent responds without a review gate"
    assert pane.locator("#groupSendBtn").inner_text() == "Send"
    assert review.locator(".discuss-review-block").count() == 0, "the card stays compact"
    expand.click()
    modal = page.locator("#discussDiffModalOverlay")
    modal.wait_for(state="visible")
    page.locator("#discussDiffModalContent table.diff-side-by-side").first.wait_for()
    assert modal.locator(".diff-modal").bounding_box()["width"] > pane.bounding_box()["width"]
    assert modal.locator(".diff-modal").evaluate("el => getComputedStyle(el).resize") == "both"
    assert page.locator("#discussDiffModalTitle").inner_text() == "manuscript/" + SCENE_REL
    group_id = page.evaluate("_groupSessionFor(_groupCurrentScenePath()).turns.find(t => t.review_pending).tool_conversation_id")
    assert page.evaluate("_currentDiscussReviewContext.conversationId") == group_id
    assert page.evaluate("_discussConversationId") == original_chat
    choices = page.locator("#discussDiffModalContent .discuss-review-choice input")
    assert choices.count() == 2
    choices.nth(1).uncheck()
    page.locator("#discussDiffToggleInline").click()
    page.locator("#discussDiffModalContent table.diff-inline").first.wait_for()
    assert not choices.nth(1).is_checked()
    page.locator("#discussDiffFontSize").fill("30")
    assert page.locator("#discussDiffModalContent table.diff").first.evaluate("el => getComputedStyle(el).fontSize") == "30px"
    modal.screenshot(path=str(tmp_path / "group-expanded-review.png"))
    page.get_by_role("button", name="Close diff viewer", exact=True).click()
    assert "Undoing 1 of 2" in review.inner_text()
    assert page.evaluate("JSON.stringify(_discussReviewKeep)") == original_keep
    # The same mode and choices return when expanding the Group card again.
    review.get_by_role("button", name="Expand view", exact=True).click()
    page.locator("#discussDiffModalContent table.diff-inline").first.wait_for()
    assert not choices.nth(1).is_checked()
    page.get_by_role("button", name="Close diff viewer", exact=True).click()
    if finish == "Send follow-up":
        pane.locator("#groupInput").fill("@VoiceEditor how does it read with the kept change?")
        pane.locator("#groupSendBtn").click()
    else:
        review.get_by_role("button", name=finish, exact=True).click()
    _wait_until(lambda: review.count() == 0)
    _group_idle(page)
    assert pane.locator(".is-critic-2").count() == (2 if finish == "Send follow-up" else 1)
    text = scene.read_text()
    assert CHANGED_SENTENCE in text and OPENED_SECOND in text and CHANGED_SECOND not in text
    assert pane.locator(".group-tool-review").count() == 0


def test_group_combines_files_with_one_review_action(page: Page, server: ProseviewServer):
    open_scene(page, server, SCENE_REL)
    page.evaluate("showScenePanelTab('group')")
    pane = page.locator("#sceneGroupPane")
    pane.locator("#groupInput").fill("@Codex SELECT_FILE_CHANGE CHAIN_FILE_CHANGE MULTI_FILE_CHANGE")
    pane.locator("#groupSendBtn").click()
    review = pane.locator(".group-tool-review")
    _wait_until(lambda: review.locator(".discuss-review-file").count() == 2, timeout=20)
    _group_idle(page)
    assert review.locator(".discuss-review").count() == 1
    assert "2 files · 3 changes · saved" in review.inner_text()
    review.locator(".discuss-review-file").nth(1).get_by_role("button", name="Expand view", exact=True).click()
    page.locator("#discussDiffModalContent .discuss-review-choice input").uncheck()
    page.get_by_role("button", name="Close diff viewer", exact=True).click()
    review.get_by_role("button", name="Undo 1 change", exact=True).click()
    _wait_until(lambda: review.count() == 0)
    assert "A new ending for the walk." not in (server.root / "manuscript/ch01/02-walk.md").read_text()
    from .test_browser_e2e import CHANGED_SENTENCE, CHANGED_SECOND
    first = (server.root / "manuscript" / SCENE_REL).read_text()
    assert CHANGED_SENTENCE in first and CHANGED_SECOND in first


def test_group_looks_good_settles_the_review_before_continuing(page: Page, server: ProseviewServer):
    from .test_browser_e2e import CHANGED_SECOND, CHANGED_SENTENCE
    open_scene(page, server, SCENE_REL)
    page.evaluate("showScenePanelTab('group')")
    pane = page.locator("#sceneGroupPane")
    pane.locator("#groupInput").fill("@Codex SELECT_FILE_CHANGE make these edits.")
    pane.locator("#groupSendBtn").click()
    review = pane.locator(".group-tool-review")
    review.get_by_role("button", name="Looks good", exact=True).wait_for(timeout=20000)
    review.get_by_role("button", name="Looks good", exact=True).click()
    _wait_until(lambda: review.count() == 0)
    _group_idle(page)
    pane.locator("#groupInput").fill("Ready for a follow-up")
    assert pane.locator("#groupSendBtn").is_enabled()
    assert pane.locator("#groupSendBtn").inner_text() == "Send"
    text = (server.root / "manuscript" / SCENE_REL).read_text()
    assert CHANGED_SENTENCE in text and CHANGED_SECOND in text


def test_group_composer_has_context_skills_models_quick_send_and_saved_drafts(page: Page, server: ProseviewServer, tmp_path):
    open_scene(page, server, SCENE_REL)
    page.evaluate("localStorage.setItem('proseview-codex-favorite-instructions', JSON.stringify(['Continue', 'Polish this']))")
    page.evaluate("showScenePanelTab('group')")
    pane = page.locator("#sceneGroupPane")
    pane.get_by_role("button", name="Add people, files and folders", exact=True).click()
    picker = pane.get_by_role("listbox", name="Mention an editor or project file")
    picker.wait_for(state="visible")
    assert "Story Editor" in picker.inner_text() and "manuscript/ch01/02-walk.md" in picker.inner_text()
    input = pane.locator("#groupInput")
    input.press("Escape")
    input.fill("")
    page.evaluate("mentionInDiscuss('manuscript/ch01/02-walk.md')")
    assert input.input_value() == "@manuscript/ch01/02-walk.md "
    assert pane.is_visible()
    input.fill("")
    pane.get_by_role("combobox", name="Group message recipient", exact=True).select_option("critic2")
    page.evaluate("attachSelectionToGroup('The passage selected for this question.', null)")
    input.fill("Keep this unsent draft.")
    input.evaluate("el => { el.style.height = '140px'; el.dispatchEvent(new Event('input', {bubbles:true})); }")
    assert input.evaluate("el => getComputedStyle(el).resize") == "vertical"
    assert pane.locator(".discuss-sees").inner_text() == SCENE_REL
    assert pane.locator("#groupQuickSend").is_visible()
    assert pane.locator("#groupQuickSend button.discuss-preset-inline:enabled").count() == 0
    page.reload()
    open_scene(page, server, SCENE_REL)
    page.evaluate("showScenePanelTab('group')")
    input.wait_for()
    assert input.input_value() == "Keep this unsent draft."
    assert input.evaluate("el => el.style.height") == "140px"
    assert pane.locator("#groupTargetSelect").input_value() == "critic2"
    assert "The passage selected" in pane.locator("#groupSelectionChip").inner_text()
    pane.screenshot(path=str(tmp_path / "group-full-composer.png"))
    input.fill("")
    assert pane.locator("#groupQuickSend button.discuss-preset-inline:enabled").count() > 0
    pane.locator("#groupQuickSend button.discuss-preset-inline").first.click()
    _group_idle(page)
    assert pane.locator(".is-user").count() == 1
    assert pane.locator(".is-critic-2").count() == 1
    assert pane.locator("#groupSelectionChip").count() == 0, "selection clears once sent so follow-ups do not re-send it"
    assert pane.locator("#groupInput").get_attribute("placeholder") == "Message the group…"


def test_group_composer_models_apply_to_this_group_without_changing_profiles_or_single_chat(page: Page, server: ProseviewServer):
    requests = _GroupCalls(page)
    open_scene(page, server, SCENE_REL)
    page.evaluate("showScenePanelTab('group')")
    pane = page.locator("#sceneGroupPane")
    chip = pane.get_by_role("button", name=re.compile("^Model for Story Editor:"))
    chip.click()
    picker = pane.get_by_role("dialog", name="Choose model for Story Editor", exact=True)
    picker.get_by_role("radio", name=re.compile("GPT-5.6-Luna")).click()
    effort = picker.get_by_role("slider", name="Reasoning effort")
    assert effort.get_attribute("max") == "2", "one stop per level Luna offers, so no max"
    effort.focus()
    page.keyboard.press("End")
    assert effort.get_attribute("aria-valuetext") == "high"
    picker.get_by_role("button", name="Close model picker", exact=True).click()
    assert "GPT-5.6-Luna" in chip.inner_text() and "high" in chip.inner_text()
    assert page.evaluate("_groupSettings.library.profiles[0].model") == ""
    assert page.evaluate("(((_discussSnapshot || {}).model || {}).model) || ''") == ""
    pane.locator("#groupInput").fill("@StoryEditor use the selected model.")
    pane.locator("#groupSendBtn").click()
    _group_idle(page)
    assert requests[0]["participants"][0]["model"] == "gpt-5.6-luna"
    assert requests[0]["participants"][0]["effort"] == "high"
    assert pane.locator(".is-critic-1 .group-turn-model").inner_text() == "gpt-5.6-luna"
    page.wait_for_function("() => !_groupSessionFor(_groupCurrentScenePath())._saving")
    page.reload()
    open_scene(page, server, SCENE_REL)
    page.evaluate("showScenePanelTab('group')")
    pane.locator(".is-critic-1").wait_for()
    assert "GPT-5.6-Luna" in chip.inner_text()


def test_group_composer_skill_picker_sends_the_native_skill_to_the_selected_agent(page: Page, server: ProseviewServer):
    requests = _GroupCalls(page)
    open_scene(page, server, SCENE_REL)
    page.evaluate("showScenePanelTab('group')")
    pane = page.locator("#sceneGroupPane")
    pane.locator("#groupInput").fill("$")
    picker = pane.get_by_role("listbox", name="Mention an editor or project file")
    choice = picker.get_by_role("option").filter(has_text="$tighten-prose")
    choice.wait_for()
    choice.click()
    input = pane.locator("#groupInput")
    assert input.input_value() == "@StoryEditor $tighten-prose "
    assert pane.locator(".group-input-mirror .discuss-mention").all_text_contents() == ["@StoryEditor", "$tighten-prose"]
    input.press_sequentially("Keep the scene's voice.")
    pane.locator("#groupSendBtn").click()
    _group_idle(page)
    assert [req["seat"] for req in requests] == [1]
    assert "$tighten-prose" in requests[0]["history"][-1]["text"]
    records = [json.loads(line) for line in (server.home / "fake-codex-received.jsonl").read_text().splitlines()]
    assert any(any(item.get("type") == "skill" and item.get("name") == "tighten-prose" for item in row.get("params", {}).get("input", [])) for row in records)


def test_group_composer_queues_messages_while_agents_reply_and_can_remove_them(page: Page, server: ProseviewServer):
    requests = _GroupCalls(page)
    with server.hold_codex_request("turn/start") as reached:
        open_scene(page, server, SCENE_REL)
        page.evaluate("showScenePanelTab('group')")
        pane = page.locator("#sceneGroupPane")
        pane.locator("#groupInput").fill("@StoryEditor answer this first.")
        pane.locator("#groupSendBtn").click()
        _wait_until(reached.exists)
        pane.locator("#groupInput").fill("@VoiceEditor answer this next.")
        assert pane.locator("#groupSendBtn").inner_text() == "Queue"
        pane.locator("#groupSendBtn").click()
        pane.locator("#groupInput").fill("@StoryEditor remove this queued question.")
        pane.locator("#groupSendBtn").click()
        pane.get_by_role("button", name="Remove queued message 2", exact=True).click()
        _wait_until(lambda: pane.locator(".group-message-queue .discuss-queue-item").count() == 1)
    _group_idle(page)
    assert [req["seat"] for req in requests] == [1, 2]
    assert pane.locator(".is-user").count() == 2
    assert "answer this next" in pane.locator(".is-user").last.inner_text()
    assert pane.locator(".group-message-queue").count() == 0


def test_group_discussion_and_queued_messages_survive_reload_without_resending(page: Page, server: ProseviewServer):
    requests = _GroupCalls(page)
    with server.hold_codex_request("turn/start") as reached:
        open_scene(page, server, SCENE_REL)
        page.evaluate("showScenePanelTab('group')")
        pane = page.locator("#sceneGroupPane")
        pane.locator("#groupInput").fill("@StoryEditor first question.")
        pane.locator("#groupSendBtn").click()
        _wait_until(reached.exists)
        pane.locator("#groupInput").fill("@VoiceEditor keep this queued message.")
        pane.locator("#groupSendBtn").click()
        pane.get_by_role("button", name="Remove queued message 1", exact=True).wait_for()
        page.reload()
        open_scene(page, server, SCENE_REL)
        page.evaluate("showScenePanelTab('group')")
        pane.locator(".is-user").wait_for()
        assert "keep this queued message" in pane.locator(".group-message-queue").inner_text()
    _group_idle(page)
    assert [req["seat"] for req in requests] == [1, 2]
    assert pane.locator(".is-user").count() == 2
    assert pane.locator(".is-critic-1").count() == pane.locator(".is-critic-2").count() == 1


def test_diff_viewer_can_expand_a_patch_before_any_review_is_opened(page: Page, server: ProseviewServer):
    open_scene(page, server, SCENE_REL)
    page.evaluate("openDiscussDiffModal('--- a/scene.md\\n+++ b/scene.md\\n@@ -1 +1 @@\\n-Old sentence.\\n+New sentence.\\n')")
    page.locator("#discussDiffModalContent table.diff-side-by-side").wait_for()
    assert page.locator("#discussDiffModalTitle").inner_text() == "Review Changes"
    page.keyboard.press("Escape")
    assert page.locator("#discussDiffModalOverlay").is_hidden()


def test_group_preset_runs_remaining_invitations_after_reload(page: Page, server: ProseviewServer):
    with server.hold_codex_request("turn/start") as reached:
        open_scene(page, server, SCENE_REL)
        page.evaluate("showScenePanelTab('group')")
        pane = page.locator("#sceneGroupPane")
        pane.locator('.group-starter-card[data-preset="editorial_critique"]').click()
        pane.get_by_role("combobox", name="Preset invitations", exact=True).select_option("3")
        pane.get_by_role("combobox", name="Preset recap", exact=True).select_option("2")
        pane.locator("#groupStartPresetBtn").click()
        _wait_until(reached.exists)
        page.reload()
        open_scene(page, server, SCENE_REL)
        page.evaluate("showScenePanelTab('group')")
        pane.locator(".group-preset-invitation").first.wait_for()
    _group_idle(page)
    state = page.evaluate("_groupSessionFor(_groupCurrentScenePath()).runtime")
    assert [step["seat"] for step in state["steps"]] == [1, 2, 3, 2]
    assert all(step["state"] == "completed" for step in state["steps"])
    assert pane.locator(".group-preset-invitation").count() == 4
    assert pane.locator(".group-turn-tag").last.inner_text() == "Recap"


def test_group_review_and_queued_invitation_survive_server_restart(page: Page, server: ProseviewServer):
    scene = server.root / "manuscript" / SCENE_REL
    original = scene.read_text()
    open_scene(page, server, SCENE_REL)
    page.evaluate("showScenePanelTab('group')")
    pane = page.locator("#sceneGroupPane")
    pane.locator("#groupInput").fill("SELECT_FILE_CHANGE make these edits, then discuss them together.")
    pane.locator("#groupSendBtn").click()
    review = pane.locator(".group-tool-review")
    review.get_by_role("button", name="Expand view", exact=True).wait_for(timeout=20000)
    _group_idle(page)
    group_id = page.evaluate("_groupSessionFor(_groupCurrentScenePath()).id")
    review.get_by_role("button", name="Expand view", exact=True).click()
    page.locator("#discussDiffModalContent .discuss-review-choice input").nth(1).uncheck()
    page.get_by_role("button", name="Close diff viewer", exact=True).click()
    pane.locator("#groupInput").fill("Unsent draft preserved through restart")
    server.restart()
    page.reload()
    open_scene(page, server, SCENE_REL)
    page.evaluate("showScenePanelTab('group')")
    review.get_by_role("button", name="Expand view", exact=True).wait_for(timeout=20000)
    assert page.evaluate("_groupSessionFor(_groupCurrentScenePath()).id") == group_id
    assert pane.locator("#groupInput").input_value() == "Unsent draft preserved through restart"
    assert pane.locator(".is-critic-2").count() == 1
    review.get_by_role("button", name="Expand view", exact=True).click()
    page.locator("#discussDiffModalContent .discuss-review-table").first.wait_for()
    assert page.locator("#discussDiffModalContent .discuss-review-choice input").count() == 2
    assert not page.locator("#discussDiffModalContent .discuss-review-choice input").nth(1).is_checked()
    page.get_by_role("button", name="Close diff viewer", exact=True).click()
    review.get_by_role("button", name="Undo all", exact=True).click()
    _wait_until(lambda: scene.read_text() == original)
    _wait_until(lambda: review.count() == 0)
    _group_idle(page)
    assert pane.locator(".is-critic-1").count() == pane.locator(".is-critic-2").count() == 1


def test_group_restart_during_a_reply_requires_an_explicit_retry_or_skip(page: Page, server: ProseviewServer):
    with server.hold_codex_request("turn/start") as reached:
        open_scene(page, server, SCENE_REL)
        page.evaluate("showScenePanelTab('group')")
        pane = page.locator("#sceneGroupPane")
        pane.locator("#groupInput").fill("@StoryEditor answer this question.")
        pane.locator("#groupSendBtn").click()
        _wait_until(reached.exists)
        server.restart()
        page.reload()
        open_scene(page, server, SCENE_REL)
        page.evaluate("showScenePanelTab('group')")
        pane.get_by_role("button", name="Skip interrupted invitation", exact=True).wait_for(timeout=20000)
        assert pane.get_by_role("button", name="Retry interrupted invitation", exact=True).is_enabled()
        assert pane.locator(".is-critic-1").count() == 0
        pane.get_by_role("button", name="Skip interrupted invitation", exact=True).click()
    _group_idle(page)
    assert pane.locator(".is-user").count() == 1
    assert pane.locator(".is-critic-1").count() == 0
    assert page.evaluate("_groupSessionFor(_groupCurrentScenePath()).runtime.steps[0].state") == "cancelled"


def test_group_reload_retries_an_unconfirmed_send_without_duplicate_messages(page: Page, server: ProseviewServer):
    accepted = []
    def lose_ack(route):
        body = route.request.post_data_json
        if body.get("action") == "submit" and not accepted:
            response = route.fetch()
            assert response.ok
            accepted.append(body)
            route.abort()
        else:
            route.continue_()
    page.route("**/api/discuss/group-run", lose_ack)
    open_scene(page, server, SCENE_REL)
    page.evaluate("showScenePanelTab('group')")
    pane = page.locator("#sceneGroupPane")
    pane.locator("#groupInput").fill("@StoryEditor deliver this once.")
    pane.locator("#groupSendBtn").click()
    page.wait_for_function("() => { const s = _groupSessionFor(_groupCurrentScenePath()); return s.sendError || s.runtime; }")
    assert accepted
    page.reload()
    open_scene(page, server, SCENE_REL)
    page.evaluate("showScenePanelTab('group')")
    # The page looks idle until the reloaded discussion arrives.
    pane.locator(".is-critic-1").first.wait_for()
    _group_idle(page)
    assert pane.locator(".is-user").count() == pane.locator(".is-critic-1").count() == 1
    state = page.evaluate("_groupSessionFor(_groupCurrentScenePath()).runtime")
    assert len(state["steps"]) == 1 and accepted[0]["request_id"] in state["acknowledged_requests"]


def test_group_recovers_an_unsent_outbox_before_opening_an_older_group(page: Page, server: ProseviewServer):
    open_scene(page, server, SCENE_REL)
    page.evaluate("showScenePanelTab('group')")
    pane = page.locator("#sceneGroupPane")
    pane.locator("#groupInput").fill("@StoryEditor an older discussion.")
    pane.locator("#groupSendBtn").click()
    _group_idle(page)
    pane.locator("#groupResetBtn").click()
    def offline_submit(route):
        if route.request.post_data_json.get("action") == "submit":
            route.abort()
        else:
            route.continue_()
    page.route("**/api/discuss/group-run", offline_submit)
    pane.locator("#groupInput").fill("@VoiceEditor recover this new discussion.")
    pane.locator("#groupSendBtn").click()
    page.wait_for_function("() => !!_groupSessionFor(_groupCurrentScenePath()).sendError")
    new_id = page.evaluate("_groupSessionFor(_groupCurrentScenePath()).id")
    page.unroute("**/api/discuss/group-run", offline_submit)
    page.reload()
    open_scene(page, server, SCENE_REL)
    page.evaluate("showScenePanelTab('group')")
    # The page looks idle until the reloaded discussion arrives.
    pane.locator(".is-critic-2").first.wait_for()
    _group_idle(page)
    assert page.evaluate("_groupSessionFor(_groupCurrentScenePath()).id") == new_id
    assert pane.locator(".is-user").count() == pane.locator(".is-critic-2").count() == 1
    assert "recover this new discussion" in pane.locator(".is-user").inner_text()
    assert pane.locator(".is-critic-1").count() == 0


def _card_place(page: Page) -> str:
    return page.locator("#hlSuggestCard .hl-card-pos").inner_text()


def test_the_card_steps_through_a_checks_marks_in_reading_order(page: Page, server: ProseviewServer):
    # Short enough that some marks are off screen and stepping must scroll.
    page.set_viewport_size({"width": 1400, "height": 640})
    scene = _scene_with_hits(server, PASS)
    open_scene(page, server, scene)
    open_scene_analysis(page)
    page.click(f"#pass-row-{PASS}")
    marks = page.locator("#sceneProseHost .hl-filter")
    marks.first.wait_for(state="visible")
    keys = page.evaluate("""() => [...new Set([...document.querySelectorAll('#sceneProseHost [data-hl-key^="filter_verbs:"]')]
        .map(el => el.dataset.hlKey))]""")
    if len(keys) < 3:
        pytest.skip("the demo scene needs three filter verbs")
    # The pane's count stays a plain number while the check is on.
    assert page.locator(f"#pass-row-{PASS} .scene-pass-count").inner_text().strip().isdigit()
    # Floating, by its mark: the Analysis pane shows another tab.
    _float_card(page)
    page.evaluate("() => openFirstHighlightCard('filter_verbs')")
    card = page.locator("#hlSuggestCard")
    card.wait_for(state="visible")
    page.wait_for_timeout(300)  # the one short scroll to the first mark
    assert _card_place(page) == f"1 of {len(keys)}"
    assert card.get_by_role("button", name=re.compile("Previous")).is_disabled()
    ring = page.locator("#sceneProseHost .hl-current")
    assert ring.first.get_attribute("data-hl-key") == keys[0]

    # Stepping never moves the card: the arrow stays under the pointer and
    # only the ring (and, when needed, the text) moves.
    def rect():
        return card.evaluate("el => { const r = el.getBoundingClientRect(); return [r.left, r.top, r.width]; }")

    def visible_and_clear(key):
        return page.locator(f'#sceneProseHost [data-hl-key="{key}"]').first.evaluate("""el => {
            const r = el.getBoundingClientRect(), c = document.getElementById('hlSuggestCard').getBoundingClientRect();
            const b = document.querySelector('#sceneModal .modal-content').getBoundingClientRect();
            const under = r.top < c.bottom && r.bottom > c.top && r.left < c.right && r.right > c.left;
            return r.top >= b.top && r.bottom <= b.bottom && !under; }""")

    pinned = rect()
    next_on_screen = visible_and_clear(keys[1])
    before = _scroll_top(page)
    card.get_by_role("button", name=re.compile("Next")).click()
    assert _card_place(page) == f"2 of {len(keys)}"
    assert rect() == pinned
    assert ring.first.get_attribute("data-hl-key") == keys[1]
    assert page.locator("#sceneProseHost .hl-current").evaluate_all(
        f"els => els.every(el => el.dataset.hlKey === {json.dumps(keys[1])})")
    if next_on_screen:
        assert _scroll_top(page) == before, "the next mark was on screen, so nothing scrolls"
    # Focus stays on the arrow, so the arrow keys keep stepping.
    assert page.evaluate("() => document.activeElement.dataset.dir") == "next"
    page.keyboard.press("ArrowLeft")
    assert _card_place(page) == f"1 of {len(keys)}"
    page.keyboard.press("ArrowRight")
    assert _card_place(page) == f"2 of {len(keys)}"

    # To the end: > stops there and says so; nothing wraps. Each step keeps
    # the card where it is and its mark in view, out from under the card.
    scrolled = False
    for i in range(2, len(keys)):
        start_top = _scroll_top(page)
        page.keyboard.press("ArrowRight")
        page.wait_for_timeout(250)
        scrolled = scrolled or _scroll_top(page) != start_top
        assert rect() == pinned, f"the card moved on step {i + 1}"
        assert visible_and_clear(keys[i]), f"mark {i + 1} is off screen or under the card"
    page.keyboard.press("ArrowRight")
    assert _card_place(page) == f"{len(keys)} of {len(keys)}"
    assert card.get_by_role("button", name=re.compile("Next")).is_disabled()
    assert "Last filter verb in this scene" in card.locator(".hl-card-last").inner_text()
    assert rect() == pinned
    if not scrolled:
        pytest.fail("no step needed a scroll; the scene's marks all fit on screen")

    # The reader's own scroll lets the card follow its mark again.
    page.mouse.move(250, 120)
    page.mouse.wheel(0, -120)
    page.wait_for_timeout(250)
    assert rect() != pinned

    # Esc closes only the card, and the ring goes with it.
    page.keyboard.press("Escape")
    card.wait_for(state="hidden")
    assert page.locator("#sceneModal").is_visible()
    assert page.locator("#sceneProseHost .hl-current").count() == 0


def test_echoes_step_one_echo_at_a_time(page: Page, server: ProseviewServer):
    scene = _scene_with_hits(server, "echoes")
    open_scene(page, server, scene)
    open_scene_analysis(page)
    page.click("#pass-row-echoes")
    page.locator("#sceneProseHost .hl-echo").first.wait_for()
    shown = int(page.locator("#pass-row-echoes .scene-pass-count").inner_text())
    # Turning the check on filled the pane's card.
    page.wait_for_selector("#hlSuggestCard:not([hidden])")
    at = int(_card_place(page).split(" of ")[0])
    assert _card_place(page) == f"{at} of {shown}", "an echo is one step, as the row counts it"
    if at < shown:
        page.locator("#hlSuggestCard").get_by_role("button", name=re.compile("Next")).click()
        assert _card_place(page) == f"{at + 1} of {shown}"
        ring = page.locator("#sceneProseHost .hl-current").first
        assert "is-first" in (ring.get_attribute("class") or ""), "lands on the echo's first word"


def test_a_dragged_card_stays_where_it_was_put(page: Page, server: ProseviewServer):
    page.set_viewport_size({"width": 1400, "height": 640})
    scene = _scene_with_hits(server, PASS)
    open_scene(page, server, scene)
    open_scene_analysis(page)
    page.click(f"#pass-row-{PASS}")
    page.locator("#sceneProseHost .hl-filter").first.wait_for(state="visible")
    _float_card(page)
    page.evaluate("() => openFirstHighlightCard('filter_verbs')")
    card = page.locator("#hlSuggestCard")
    card.wait_for(state="visible")
    page.wait_for_timeout(300)
    if page.locator("#hlSuggestCard .hl-card-pos").count() == 0:
        pytest.skip("the scene needs two filter verbs")
    title = card.locator(".hl-card-title").bounding_box()
    sx, sy = title["x"] + 20, title["y"] + title["height"] / 2
    page.mouse.move(sx, sy)
    page.mouse.down()
    page.mouse.move(sx + 30, sy + 40, steps=4)
    page.mouse.move(140 + 20, 90, steps=4)
    page.mouse.up()

    def rect():
        return card.evaluate("el => { const r = el.getBoundingClientRect(); return [r.left, r.top]; }")

    placed = rect()
    assert placed[1] < 120, placed
    total = int(page.locator("#hlSuggestCard .hl-card-pos").inner_text().split(" of ")[1])
    for _ in range(min(total - 1, 6)):
        page.keyboard.press("ArrowRight") if page.evaluate(
            "() => document.getElementById('hlSuggestCard').contains(document.activeElement)") else \
            card.get_by_role("button", name=re.compile("Next")).click()
        page.wait_for_timeout(200)
        assert rect() == placed
    # The reader's own scroll leaves it there too.
    page.mouse.move(250, 400)
    page.mouse.wheel(0, -200)
    page.wait_for_timeout(200)
    assert rect() == placed
    # The next card opens there as well, until a double-click puts it back.
    page.keyboard.press("Escape")
    card.wait_for(state="hidden")
    page.evaluate("() => openFirstHighlightCard('filter_verbs')")
    card.wait_for(state="visible")
    page.wait_for_timeout(300)
    assert rect() == placed
    card.locator(".hl-card-title").dblclick()
    page.wait_for_timeout(100)
    assert rect() != placed
    mark = page.locator("#sceneProseHost .hl-current").first.bounding_box()
    box = card.bounding_box()
    assert box["y"] >= mark["y"] + mark["height"] - 1 or box["y"] + box["height"] <= mark["y"] + 1


def test_only_this_word_keeps_the_arrows_to_one_repeated_word(page: Page, server: ProseviewServer):
    scene = _scene_with_hits(server, "repeats")
    open_scene(page, server, scene)
    open_scene_analysis(page)
    page.click("#pass-row-repeats")
    page.locator("#sceneProseHost .hl-repeat").first.wait_for()
    # A word the scene uses at least three times, and its marks in order.
    groups = page.evaluate("""() => {
        const hits = highlightsByPath[paths[curIdx]].highlights.repeats;
        const out = {};
        const seen = new Set();
        document.querySelectorAll('#sceneProseHost [data-hl-key^="repeats:"]').forEach(el => {
            const key = el.dataset.hlKey;
            if (seen.has(key)) return;
            seen.add(key);
            const h = hits[Number(key.split(':')[1])];
            const g = h.group || h.text.toLowerCase();
            (out[g] = out[g] || []).push(key);
        });
        return out;
    }""")
    word, keys = max(groups.items(), key=lambda kv: len(kv[1]))
    if len(keys) < 3:
        pytest.skip("the demo scene needs a word repeated three times")
    total = sum(len(v) for v in groups.values())
    mark = page.locator(f'#sceneProseHost [data-hl-key="{keys[0]}"]').first
    mark.evaluate("el => el.scrollIntoView({block: 'center'})")
    mark.click()
    card = page.locator("#hlSuggestCard")
    card.wait_for(state="visible")
    only = card.locator(".hl-card-only")
    assert only.get_attribute("aria-pressed") == "false"
    assert card.locator(".hl-card-pos").inner_text().endswith(f" of {total}")

    only.click()
    assert card.locator(".hl-card-only").get_attribute("aria-pressed") == "true"
    assert card.locator(".hl-card-pos").inner_text() == f"1 of {len(keys)}"
    # Matches the small numbers after each use in the text and the card's note.
    assert f"1 of {len(keys)} in this scene" in card.locator(".hl-card-note").inner_text()
    card.get_by_role("button", name=re.compile("Next")).click()
    assert card.locator(".hl-card-pos").inner_text() == f"2 of {len(keys)}"
    assert page.locator("#sceneProseHost .hl-current").first.get_attribute("data-hl-key") == keys[1]
    for _ in range(len(keys)):
        page.keyboard.press("ArrowRight")
    assert card.locator(".hl-card-pos").inner_text() == f"{len(keys)} of {len(keys)}"
    assert card.locator(".hl-card-last").inner_text().startswith("Last \u201c")

    # Kept for the tab: the next card opens narrowed too, until it is turned off.
    mark.click()
    card.wait_for(state="visible")
    assert card.locator(".hl-card-only").get_attribute("aria-pressed") == "true"
    card.locator(".hl-card-only").click()
    assert card.locator(".hl-card-pos").inner_text().endswith(f" of {total}")


def test_only_this_word_narrows_an_echo_to_its_own_words(page: Page, server: ProseviewServer):
    scene = _scene_with_hits(server, "echoes")
    open_scene(page, server, scene)
    open_scene_analysis(page)
    page.click("#pass-row-echoes")
    page.locator("#sceneProseHost .hl-echo").first.wait_for()
    card = page.locator("#hlSuggestCard")
    card.wait_for(state="visible")
    group = page.locator("#sceneProseHost .hl-current").first.get_attribute("data-hl-group")
    size = page.evaluate(f"""() => new Set([...document.querySelectorAll('#sceneProseHost [data-hl-group="{group}"]')]
        .map(el => el.dataset.hlKey)).size""")
    card.locator(".hl-card-only").click()
    assert card.locator(".hl-card-pos").inner_text() == f"1 of {size}"
    # Focus stays on the toggle, in the card, so the arrow keys step.
    page.keyboard.press("ArrowRight")
    assert card.locator(".hl-card-pos").inner_text() == f"2 of {size}"
    assert page.locator("#sceneProseHost .hl-current").first.get_attribute("data-hl-group") == group
    card.locator(".hl-card-only").click()


def _docked_card_checks(page: Page) -> None:
    """The Analysis pane's card, at the top of the pane, from the quiet card
    shown while no check is on, through two checks, back to the quiet card.
    Call with the pane open and no check on."""
    pane_js = "document.getElementById('sceneAnalysisPane')"
    slot = page.locator("#hlCardSlot")
    card = page.locator("#hlSuggestCard")
    row = page.locator(f"#pass-row-{PASS}")
    marks = page.locator("#sceneProseHost [data-hl-key]")

    def pane_top() -> float:
        return page.evaluate(f"() => {pane_js}.scrollTop")

    # With no check on, the slot shows "This scene": the summary line and
    # what stands out, nothing marked in the text, nothing scrolled.
    home = slot.locator(".hl-scene-home")
    home.wait_for(state="visible")
    assert page.evaluate(f"() => {pane_js}.firstElementChild.id") == "hlCardSlot"
    assert home.locator("#sceneSummary").is_visible(), "the summary line lives in the tab"
    _wait_until(lambda: home.locator('.hl-card-tab[data-pass="scene"][aria-selected="true"]').count() == 1,
                message="no This scene tab")
    assert 1 <= home.locator(".hl-scene-line, .hl-scene-quiet").count()
    assert home.locator(".hl-scene-standout .hl-scene-line").count() <= 3
    assert card.is_hidden()
    assert marks.count() == 0, "the overview turns no check on"
    assert _scroll_top(page) == 0, "opening the pane does not scroll the text"
    height = slot.bounding_box()["height"]
    assert page.evaluate("() => { const h = document.querySelector('#hlCardSlot .hl-scene-home'); return h.scrollHeight <= h.clientHeight; }"), \
        "the slot fits the tab"
    row_y = row.bounding_box()["y"]
    text_top = _scroll_top(page)

    # Turning a check on gives that check's card, in the same place at the
    # same height: nothing below moves, the text does not scroll, and focus
    # stays on the row.
    page.click(f"#pass-row-{PASS}")
    _wait_until(lambda: card.is_visible() and " of " in card.locator(".hl-card-pos").inner_text(),
                message="the check's card did not open")
    assert card.locator('.hl-card-tab[aria-selected="true"]').get_attribute("data-pass") == PASS
    assert card.locator(".hl-card-tab").first.get_attribute("data-pass") == "scene"
    assert home.is_hidden()
    assert slot.bounding_box()["height"] == height
    assert page.evaluate("() => { const c = document.getElementById('hlSuggestCard'); return c.scrollHeight <= c.clientHeight; }")
    assert row.bounding_box()["y"] == row_y
    assert _scroll_top(page) == text_top
    assert page.evaluate("() => document.activeElement.id") == f"pass-row-{PASS}"
    ring = page.locator("#sceneProseHost .hl-current").first
    visible = """el => { const r = el.getBoundingClientRect();
        const b = document.querySelector('#sceneModal .modal-content').getBoundingClientRect();
        return r.bottom > b.top && r.top < b.bottom; }"""
    any_visible = page.locator('#sceneProseHost [data-hl-key^="filter_verbs:"]').evaluate_all(
        f"els => els.some({visible})")
    if any_visible:
        assert ring.evaluate(visible), "the card starts on a mark already on screen"
    assert row.locator(".scene-pass-count").inner_text().strip().isdigit()

    # Stepping: neither the card nor the checks move, and the pane never scrolls.
    card_box = card.bounding_box()
    top1 = pane_top()
    total = int(card.locator(".hl-card-pos").inner_text().split(" of ")[1])
    for _ in range(min(total - 1, 3)):
        nxt = card.get_by_role("button", name=re.compile("Next"))
        if nxt.is_disabled():
            break
        nxt.click()
        page.wait_for_timeout(200)
        assert card.bounding_box() == card_box
        assert row.bounding_box()["y"] == row_y
        assert pane_top() == top1
        assert page.locator("#sceneProseHost .hl-current").first.evaluate(visible)
    where = card.locator(".hl-card-pos").inner_text()

    # A second check: a tab each, the new one selected, still nothing moves.
    # (A word two checks mark carries only one of them, so a check whose
    # marks all sit on filter verbs has no tab; the next one is tried.)
    text_top = _scroll_top(page)  # stepping may have scrolled to a mark
    candidates = page.evaluate("""() => [...document.querySelectorAll('#scenePassList .scene-pass-row')]
        .map(r => r.dataset.pass).filter(p => p !== 'filter_verbs' && p !== 'dialogue'
            && +document.querySelector(`#pass-row-${p} .scene-pass-count`).textContent > 0)""")
    other = None
    for name in candidates:
        if page.locator(f"#pass-row-{name}").is_hidden():
            continue
        page.click(f"#pass-row-{name}")
        page.wait_for_timeout(150)
        if card.locator(".hl-card-tab").count() == 3:
            other = name
            break
        page.click(f"#pass-row-{name}")
    assert other, "no second check gave a tab"
    assert card.locator('.hl-card-tab[aria-selected="true"]').get_attribute("data-pass") == other
    assert slot.bounding_box()["height"] == height
    assert row.bounding_box()["y"] == row_y
    assert _scroll_top(page) == text_top
    # "This scene" shows the overview again; the checks stay on.
    card.locator('.hl-card-tab[data-pass="scene"]').click()
    home.wait_for(state="visible")
    assert slot.bounding_box()["height"] == height
    assert home.locator(".hl-card-tab").count() == 3
    assert marks.count() > 0
    # The first check's tab comes back where it was.
    home.locator(f'.hl-card-tab[data-pass="{PASS}"]').click()
    assert card.locator('.hl-card-tab[aria-selected="true"]').get_attribute("data-pass") == PASS
    assert card.locator(".hl-card-pos").inner_text() == where
    page.click(f"#pass-row-{other}")
    _wait_until(lambda: card.locator(".hl-card-tab").count() == 2, message="the tab stayed")
    assert slot.bounding_box()["height"] == height

    # The last check off: back to "This scene" at the same height; nothing moves.
    page.click(f"#pass-row-{PASS}")
    home.wait_for(state="visible")
    assert home.locator('.hl-card-tab[aria-selected="true"]').get_attribute("data-pass") == "scene"
    assert home.locator(".hl-card-tab").count() == 1
    assert slot.bounding_box()["height"] == height
    assert row.bounding_box()["y"] == row_y
    assert marks.count() == 0
    # A line that stands out turns its check on and opens its tab, without
    # scrolling the text.
    line = home.locator(".hl-scene-standout .hl-scene-line").first
    if line.count():
        name = line.get_attribute("data-pass")
        top = _scroll_top(page)
        line.click()
        _wait_until(lambda: card.is_visible() and " of " in card.locator(".hl-card-pos").inner_text(),
                    message="the line did not open its check")
        assert card.locator('.hl-card-tab[aria-selected="true"]').get_attribute("data-pass") == name
        assert page.locator(f"#pass-row-{name}").get_attribute("aria-pressed") == "true"
        assert _scroll_top(page) == top
        assert slot.bounding_box()["height"] == height
        page.click(f"#pass-row-{name}")
        home.wait_for(state="visible")
    page.click(f"#pass-row-{PASS}")
    card.wait_for(state="visible")

    # With the pane closed, a mark's card floats by it, and nothing opens
    # the pane again.
    _float_card(page)
    page.evaluate("() => openFirstHighlightCard('filter_verbs')")
    card.wait_for(state="visible")
    assert page.evaluate("() => document.getElementById('hlSuggestCard').parentElement === document.body")
    assert page.locator("#sceneAnalysisPane").is_hidden()


def test_with_the_analysis_pane_open_the_card_docks_at_its_top(page: Page, server: ProseviewServer):
    page.set_viewport_size({"width": 1400, "height": 640})
    open_scene(page, server, _scene_with_hits(server, PASS))
    open_scene_analysis(page)
    _docked_card_checks(page)


def test_a_scene_with_no_marks_shows_just_its_summary(page: Page, server: ProseviewServer):
    scene = server.root / "manuscript" / "ch01" / "09-quiet.md"
    scene.write_text("---\ntitle: Quiet\n---\n\nRain.\n", encoding="utf-8")
    server.restart()
    open_scene(page, server, "ch01/09-quiet.md")
    open_scene_analysis(page)
    page.wait_for_timeout(400)
    counts = page.locator("#scenePassList .scene-pass-count").all_inner_texts()
    if any(c.strip() not in ("", "0") for c in counts):
        pytest.skip("the one-word scene still has a mark")
    # Just the summary line, at its own small height, and no tabs.
    assert page.locator("#hlCardSlot #sceneSummary").is_visible()
    assert page.locator("#hlCardSlot .hl-card-tab").count() == 0
    assert page.locator("#hlCardSlot").bounding_box()["height"] < 80
    assert page.locator("#hlSuggestCard").is_hidden()


def test_leans_on_opens_repeats_kept_to_that_word(page: Page, server: ProseviewServer):
    page.set_viewport_size({"width": 1400, "height": 760})
    open_scene(page, server, _scene_with_hits(server, "repeats"))
    open_scene_analysis(page)
    home = page.locator("#hlCardSlot .hl-scene-home")
    home.wait_for(state="visible")
    word = home.locator(".hl-scene-word").first
    try:
        word.wait_for(timeout=5000)  # drawn again once the scene's marks arrive
    except Exception:
        pass
    if not word.count():
        pytest.skip("the scene repeats no word")
    group = word.get_attribute("data-word")
    # Each word's number is its own uses in this scene: the N of the x/N on
    # its marks, and how many marks Repeats has for it.
    for w in home.locator(".hl-scene-word").all():
        g = w.get_attribute("data-word")
        shown = int(w.inner_text().split("\u00d7")[1])
        own = page.evaluate(f"""() => {{
            const hits = highlightsByPath[paths[curIdx]].highlights.repeats
                .filter(h => (h.group || h.text.toLowerCase()) === {g!r});
            return [hits.length, [...new Set(hits.map(h => String(h.note).split('/')[1]))]];
        }}""")
        assert own[0] == shown and own[1] == [str(shown)], (g, shown, own)
    height = page.locator("#hlCardSlot").bounding_box()["height"]
    top = _scroll_top(page)
    word.click()
    card = page.locator("#hlSuggestCard")
    _wait_until(lambda: card.is_visible() and " of " in card.locator(".hl-card-pos").inner_text(),
                message="the word did not open Repeats")
    assert card.locator('.hl-card-tab[aria-selected="true"]').get_attribute("data-pass") == "repeats"
    assert card.locator(".hl-card-only").get_attribute("aria-pressed") == "true"
    current = page.locator("#sceneProseHost .hl-current").first
    assert current.evaluate(f"""el => {{ const h = highlightsByPath[paths[curIdx]].highlights.repeats[+el.dataset.hlKey.split(':')[1]];
        return (h.group || h.text.toLowerCase()) === {group!r}; }}""")
    assert _scroll_top(page) == top or current.evaluate("el => el.getBoundingClientRect().top > 0")
    assert page.locator("#hlCardSlot").bounding_box()["height"] == height


def test_a_buttons_tip_waits_covers_no_control_and_stays_away_while_clicking(page: Page, server: ProseviewServer):
    """Short button tips: shown after a pause, never on another control, and
    not at all while the button is being clicked."""
    _open_card(page, server, floating=True)
    card = page.locator("#hlSuggestCard")
    nxt = card.get_by_role("button", name=re.compile("Next"))
    tip = page.locator(".info-tooltip")
    box = nxt.bounding_box()
    page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
    page.wait_for_timeout(350)
    assert tip.count() == 0 or tip.is_hidden(), "a button's tip waits longer than a pass"
    page.wait_for_timeout(600)
    if tip.count() and tip.is_visible():
        # Where it shows, it covers no other control in the card.
        t = tip.bounding_box()
        for other in card.locator("button").all():
            if other == nxt or not other.is_visible():
                continue
            o = other.bounding_box()
            overlap = (o["x"] < t["x"] + t["width"] and o["x"] + o["width"] > t["x"]
                       and o["y"] < t["y"] + t["height"] and o["y"] + o["height"] > t["y"])
            assert not overlap, f"the tip covers {other.get_attribute('aria-label') or other.inner_text()}"
        only = card.locator(".hl-card-only")
        if only.count() and only.is_visible():
            o = only.bounding_box()
            assert not (o["y"] < t["y"] + t["height"] and o["y"] + o["height"] > t["y"]
                        and o["x"] < t["x"] + t["width"] and o["x"] + o["width"] > t["x"])
    # Clicking it again and again shows no tip, even after a pause.
    page.mouse.down(); page.mouse.up()
    page.wait_for_timeout(100)
    nxt = card.get_by_role("button", name=re.compile("Next"))
    if nxt.is_enabled():
        page.mouse.down(); page.mouse.up()
    page.wait_for_timeout(1000)
    assert tip.count() == 0 or tip.is_hidden(), "a tip showed while clicking"


def test_a_checks_about_reads_as_a_line_and_bullets(page: Page, server: ProseviewServer):
    open_scene(page, server, _scene_with_hits(server, "echoes"))
    open_scene_analysis(page)
    info = page.locator("#pass-row-echoes ~ .scene-pass-info")
    info.hover()
    pop = page.locator("#pass-info-echoes")
    pop.wait_for(state="visible")
    assert pop.locator(".tip-p").first.inner_text() == "Marks words that come back within 50 words of each other."
    assert pop.locator(".tip-list li").count() >= 3
    assert pop.locator("script, img").count() == 0
