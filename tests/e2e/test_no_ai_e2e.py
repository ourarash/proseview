"""Browser test for no-AI mode (Settings > General > AI features).

With AI switched off, every tab and view opens without one request to an AI
route and without any AI control on screen.

Opt-in, like the rest of the browser tier: ``pytest -m e2e_browser``.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import pytest

pytest.importorskip("playwright.sync_api", reason="pip install -e '.[e2e]'")

from playwright.sync_api import Page  # noqa: E402

from .conftest import SCENE_REL, _start_server, _stop_server  # noqa: E402

pytestmark = pytest.mark.e2e_browser

AI_ROUTE = re.compile(
    r"/(api/discuss|ai/|api/setup-links|api/arcs|api/scene/beatmap|api/scene/image"
    r"|api/reentry/generate|api/reading-room/craft-example)"
)
AI_WORDS = re.compile(r"\b(Codex|Claude|Agy|Suggest\w*|Generate\w*|Catch me up|Beats|Group|Links|Arcs)\b")


def _state_file(home: Path) -> Path:
    if sys.platform == "darwin":
        return home / "Library" / "Application Support" / "Proseview" / "app-settings.json"
    return home / ".local" / "state" / "proseview" / "app-settings.json"


@pytest.fixture
def no_ai_server(repo: Path, agent_bin: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    # Its own home, so the switch never reaches the shared test home.
    monkeypatch.delenv("XDG_STATE_HOME", raising=False)
    home = tmp_path / "home"
    state = _state_file(home)
    state.parent.mkdir(parents=True)
    state.write_text(json.dumps({"ai": False}), encoding="utf-8")
    srv = _start_server(repo, agent_bin, home)
    try:
        yield srv
    finally:
        _stop_server(srv)


def _visible_ai_words(page: Page) -> list[str]:
    # The switch is the one place that names the AI features.
    text = page.evaluate(
        "() => { const row = document.getElementById('aiFeaturesRow');"
        " const hint = row && row.querySelector('.settings-hint');"
        " return document.body.innerText.replace(hint ? hint.innerText : '', ''); }"
    )
    return sorted(set(AI_WORDS.findall(text)))


def test_with_ai_off_no_view_asks_an_agent_or_shows_ai(page: Page, no_ai_server):
    requests: list[str] = []
    page.on("request", lambda r: AI_ROUTE.search(r.url) and requests.append(f"{r.method} {r.url}"))
    base = no_ai_server.base_url
    page.goto(base, wait_until="load")
    page.wait_for_function("() => !!window._PM")
    assert page.evaluate("document.documentElement.dataset.ai") == "off"
    seen: dict[str, list[str]] = {}
    for tab in ["overview", "outline", "analysis", "timeline", "tasks", "plans", "reading-room", "links", "arcs"]:
        page.evaluate(f"location.hash = '#/tab/{tab}'")
        page.wait_for_timeout(700)
        seen[tab] = _visible_ai_words(page)
    page.goto(f"{base}#/scene/{SCENE_REL}", wait_until="load")
    page.wait_for_selector("#sceneProseHost .ProseMirror")
    page.wait_for_timeout(700)
    seen["scene"] = _visible_ai_words(page)
    # A remembered or asked-for AI tab opens Analysis.
    page.evaluate("showDiscussAgentTab('codex')")
    page.wait_for_timeout(700)
    assert page.evaluate("!document.getElementById('sceneAnalysisPane').hidden")
    seen["dock"] = _visible_ai_words(page)
    # A and P do nothing with a selection.
    page.evaluate(
        "() => { const p = document.querySelector('#sceneProseHost p'); const r = document.createRange();"
        " r.selectNodeContents(p); getSelection().removeAllRanges(); getSelection().addRange(r); }"
    )
    page.locator("#sceneProseHost p").first.click(click_count=3)
    page.keyboard.press("a")
    page.keyboard.press("p")
    page.wait_for_timeout(400)
    page.evaluate("openSettings()")
    page.wait_for_timeout(500)
    seen["settings"] = _visible_ai_words(page)
    assert requests == []
    assert {view: words for view, words in seen.items() if words} == {}


def test_with_ai_off_the_highlight_card_explains_and_steps_without_asking(page: Page, no_ai_server):
    from .test_browser_e2e import _scene_with_hits, open_scene, open_scene_analysis

    requests: list[str] = []
    page.on("request", lambda r: AI_ROUTE.search(r.url) and requests.append(f"{r.method} {r.url}"))
    open_scene(page, no_ai_server, _scene_with_hits(no_ai_server, "filter_verbs"))
    open_scene_analysis(page)
    page.click("#pass-row-filter_verbs")
    # Turning the check on opens its card in the pane.
    card = page.locator("#hlSuggestCard")
    card.wait_for(state="visible")
    assert card.locator(".hl-card-title strong").inner_text() == "Filter Verbs"
    assert AI_WORDS.findall(card.inner_text()) == []
    # No button row is left behind, and the settings gear is hidden.
    assert card.locator(".hl-card-actions").count() == 0
    assert card.locator(".hl-card-gear").is_hidden()
    # The explanation still unfolds, and the arrows still step.
    about = card.get_by_role("button", name="About filter verbs")
    about.click()
    assert card.locator(".hl-card-why").is_visible()
    about.click()
    first = card.locator(".hl-card-pos").inner_text()
    card.focus()
    page.keyboard.press("ArrowRight")
    assert card.locator(".hl-card-pos").inner_text() != first
    # Nothing is left where the gear was.
    assert card.locator(".hl-card-divider").is_hidden()
    # In the pane, Esc leaves the card for the text; the card stays.
    page.keyboard.press("Escape")
    assert card.is_visible()
    assert not page.evaluate("() => document.getElementById('hlSuggestCard').contains(document.activeElement)")
    assert requests == []


@pytest.mark.parametrize("remembered", ["codex", "beats", "group"])
def test_with_ai_off_a_scene_keeps_its_panel_with_analysis_and_history(page: Page, no_ai_server, remembered):
    from .test_browser_e2e import open_scene

    base = no_ai_server.base_url
    page.goto(base, wait_until="load")
    # Left over from AI on: the panel open on an agent or Beats tab.
    page.evaluate(
        f"() => {{ localStorage.setItem('proseview-scene-panel-tab', '{remembered}');"
        " localStorage.setItem('proseview-discuss-agent', 'codex'); }"
    )
    open_scene(page, no_ai_server)
    toggle = page.locator("#sceneModal .discuss-open-btn")
    if page.locator("#discussPanel").is_hidden():
        toggle.click()
    tabs = page.locator(".utility-tab:visible")
    assert tabs.all_inner_texts() == ["Analysis", "History"]
    assert page.locator("#sceneAnalysisPane").is_visible()
    # The button closes and reopens it, on Analysis.
    toggle.click()
    assert page.locator("#discussPanel").is_hidden()
    toggle.click()
    assert page.locator("#sceneAnalysisPane").is_visible()


AI_OFF_TIP = "AI features are off. Turn them on in Settings > General."


def test_with_ai_off_a_quiet_icon_says_so_and_leads_to_the_switch(page: Page, no_ai_server):
    from .test_browser_e2e import open_scene

    base = no_ai_server.base_url
    page.goto(base, wait_until="load")
    icon = page.locator("#dashboardAiOffBtn")
    assert icon.is_visible()
    assert icon.get_attribute("data-tip") == AI_OFF_TIP
    assert icon.get_attribute("aria-label") == AI_OFF_TIP
    icon.focus()
    page.keyboard.press("Enter")
    page.wait_for_selector("#settingsDialog[open]")
    assert page.locator("#settingsPanelGeneral").is_visible()
    assert page.evaluate("document.activeElement.id") == "settingAiFeatures"
    # It shows the way back only: AI stays off.
    assert not page.locator("#settingAiFeatures").is_checked()
    page.evaluate("closeSettings()")
    open_scene(page, no_ai_server)
    # In a scene the activity bar's icon still says so; the scene toolbar's
    # own copy is for widths where the bar is hidden.
    assert page.locator("#dashboardAiOffBtn").is_visible()
    assert page.locator("#sceneAiOffBtn").get_attribute("title") == AI_OFF_TIP
    # Beat maps are written by an agent, so their strip button goes too.
    assert page.locator("#sceneBeatMapBtn").is_hidden()
    assert json.loads(_state_file(Path(no_ai_server.home)).read_text(encoding="utf-8")) == {"ai": False}


def test_with_ai_on_there_is_no_ai_off_icon(page: Page, server):
    from .test_browser_e2e import open_scene

    page.goto(server.base_url, wait_until="load")
    assert page.locator("#dashboardAiOffBtn").count() == 0
    open_scene(page, server)
    assert page.locator("#sceneAiOffBtn").count() == 0


def test_with_ai_off_the_card_still_docks_in_the_analysis_pane(page: Page, no_ai_server):
    from .test_browser_e2e import _scene_with_hits, open_scene, open_scene_analysis
    from .test_highlight_card_e2e import _docked_card_checks

    page.set_viewport_size({"width": 1400, "height": 640})
    open_scene(page, no_ai_server, _scene_with_hits(no_ai_server, "filter_verbs"))
    open_scene_analysis(page)
    _docked_card_checks(page)


def test_with_ai_off_a_phone_shows_the_icon_in_the_header(page: Page, no_ai_server):
    page.set_viewport_size({"width": 390, "height": 844})
    page.goto(no_ai_server.base_url, wait_until="load")
    icon = page.locator("#headerAiOffBtn")
    assert icon.is_visible()
    assert page.locator("#dashboardAiOffBtn").is_hidden()
    icon.click()
    page.wait_for_selector("#settingsDialog[open]")
    assert page.evaluate("document.activeElement.id") == "settingAiFeatures"


def test_with_ai_off_links_and_arcs_are_nowhere(page: Page, no_ai_server):
    base = no_ai_server.base_url
    page.goto(base, wait_until="load")
    assert page.locator("#activityBar [data-tab='links'], #activityBar [data-tab='arcs']").count() == 0
    assert page.locator(".around-card[data-around='links'], .around-card[data-around='arcs']").count() == 0
    # Old links fall back quietly to Overview.
    for tab in ("links", "arcs"):
        page.goto(f"{base}#/tab/{tab}", wait_until="load")
        page.wait_for_function("() => !!window._PM")
        assert page.evaluate("currentTab") == "overview"
    # Outline's Grid has no arc rows and no way to make one.
    page.goto(f"{base}#/tab/outline", wait_until="load")
    page.locator("#sceneViewGridBtn").click()
    grid = page.locator("#tab-outline .scene-grid")
    grid.wait_for()
    assert grid.get_attribute("aria-label") == "Storylines and characters by chapter"
    assert page.get_by_role("button", name="Make an arc").count() == 0
    assert "arc" not in (page.locator("#sceneViewGridBtn").get_attribute("data-tip") or "").lower()
