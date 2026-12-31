"""Ghost follow-ups stay separate from drafts and respect ordinary keyboard input."""
import json

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import expect

from .test_browser_e2e import open_scene, wait_for_settled_answers
from .test_btw_e2e import _open_discuss_agent
from .test_discuss_working_notes_e2e import _open_isolated_chat

pytestmark = pytest.mark.e2e_browser
SUGGESTION = "Show me a quieter ending."


def _reply(route, page):
    body = route.request.post_data_json
    thread = page.evaluate("_discussSnapshot.thread_id")
    route.fulfill(json={"ok": True, "suggestion": {
        "text": SUGGESTION, "thread_id": thread, "turn_id": body.get("turn_id"),
    } if body.get("enabled") else {}})


@pytest.mark.parametrize("agent", ["codex", "claude"])
def test_ghost_tab_accepts_and_enter_sends_as_an_ordinary_message(page, server, agent):
    requests = []
    page.on("request", lambda request: requests.append(request.post_data_json)
            if request.method == "POST" and request.url.endswith("/questions") else None)
    if agent == "codex":
        # Run the whole HTTP -> native app-server sampling path for Codex.
        (server.home / "fake-codex-received.jsonl").unlink(missing_ok=True)
        marker = server.root / ".proseview" / "fake-follow-ups"
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.touch()
    else:
        page.route("**/api/discuss/conversations/*/follow-up", lambda route: _reply(route, page))
    open_scene(page, server)
    _open_discuss_agent(page, agent)
    page.fill("#discussInput", "Help me with the ending.")
    page.press("#discussInput", "Enter")
    wait_for_settled_answers(page, 1)
    ghost = page.locator("#discussFollowUp")
    expect(ghost).to_be_visible()
    expect(ghost).to_contain_text(SUGGESTION)
    expect(page.locator("#discussInput")).to_have_value("")
    page.press("#discussInput", "Enter")
    expect(ghost).to_be_visible()
    assert len(requests) == 1
    assert requests[0]["prompt_suggestions"] is True
    page.press("#discussInput", "Tab")
    expect(page.locator("#discussInput")).to_have_value(SUGGESTION)
    expect(page.locator("#discussInput")).to_be_focused()
    expect(ghost).to_be_hidden()
    assert len(requests) == 1
    page.press("#discussInput", "Enter")
    wait_for_settled_answers(page, 2)
    assert len(requests) == 2
    assert SUGGESTION in requests[-1]["question"]
    expect(ghost).to_be_visible()
    if agent == "codex":
        rows = [json.loads(line) for line in (server.home / "fake-codex-received.jsonl").read_text().splitlines()]
        assert len([row for row in rows if row.get("method") == "thread/sample"]) == 2
        assert len([row for row in rows if "turnId" in row]) == 2
    page.get_by_role("switch", name="Suggested follow-ups").click()
    page.fill("#discussInput", "Now give me another idea.")
    page.press("#discussInput", "Enter")
    wait_for_settled_answers(page, 3)
    assert requests[-1]["prompt_suggestions"] is False
    expect(ghost).to_be_hidden()


@pytest.mark.parametrize("agent", ["codex", "claude"])
def test_typing_temporarily_hides_the_ghost_and_clearing_restores_it(page, server, agent):
    _open_isolated_chat(page, server, agent)
    _seed_suggestion(page)
    ghost = page.locator("#discussFollowUp")
    composer = page.locator("#discussInput")
    expect(ghost).to_be_visible()
    for _ in range(2):
        composer.press_sequentially("My own idea")
        expect(composer).to_have_value("My own idea")
        expect(ghost).to_be_hidden()
        composer.press("ControlOrMeta+a")
        composer.press("Backspace")
        expect(composer).to_have_value("")
        expect(ghost).to_be_visible()
        expect(page.locator("#discussFollowUpText")).to_have_text(SUGGESTION)
        page.evaluate("renderDiscussSnapshot()")
        expect(ghost).to_be_visible()
    composer.press("Tab")
    expect(composer).to_have_value(SUGGESTION)
    expect(ghost).to_be_hidden()
    composer.press("ControlOrMeta+a")
    composer.press("Backspace")
    expect(ghost).to_be_visible()


def test_claude_suggestion_arriving_while_typing_returns_after_deletion(page, server):
    page.route("**/api/discuss/conversations/*/follow-up", lambda route: route.fulfill(json={"suggestion": {}}))
    _open_isolated_chat(page, server, "claude")
    _seed_suggestion(page, text="")
    composer = page.locator("#discussInput")
    composer.press_sequentially("My own idea")
    # Claude's native late event is delivered through a fresh snapshot.
    _seed_suggestion(page)
    expect(composer).to_have_value("My own idea")
    expect(page.locator("#discussFollowUp")).to_be_hidden()
    composer.press("ControlOrMeta+a")
    composer.press("Backspace")
    expect(page.locator("#discussFollowUp")).to_be_visible()
    expect(page.locator("#discussFollowUpText")).to_have_text(SUGGESTION)


def _seed_suggestion(page, turn="suggestion-turn", text=SUGGESTION, answer="Try a quieter ending."):
    page.evaluate("""({turn, text, answer}) => {
        Object.assign(_discussSnapshot, {
            thread_id: 'suggestion-thread', messages: [
                {role: 'user', text: 'Help with the ending.'},
                {role: 'assistant', phase: 'final_answer', text: answer, turn_id: turn}
            ], last_turn: {turn_id: turn, status: 'completed'},
            active_request_id: null, active_turn_id: null, queue: [], approvals: [],
            follow_up_suggestion: text ? {thread_id: 'suggestion-thread', turn_id: turn, text} : {}
        });
        renderDiscussSnapshot();
    }""", {"turn": turn, "text": text, "answer": answer})


OPTION_ANSWER = "### 1. A quieter ending\n\nTrim the repeated explanation.\n\n### 2. A sharper entrance\n\nStart with the interruption."


@pytest.mark.parametrize("agent", ["codex", "claude"])
def test_selecting_then_deselecting_chat_options_restores_the_same_ghost(page, server, agent):
    _open_isolated_chat(page, server, agent)
    _seed_suggestion(page, answer=OPTION_ANSWER)
    ghost = page.locator("#discussFollowUp")
    composer = page.locator("#discussInput")
    first = page.locator("#discussLog").get_by_role("checkbox", name="Select item 1:", exact=False)
    second = page.locator("#discussLog").get_by_role("checkbox", name="Select item 2:", exact=False)
    expect(ghost).to_be_visible()
    for _ in range(2):
        first.check()
        expect(composer).to_have_value("Apply item 1.")
        expect(ghost).to_be_hidden()
        second.check()
        first.uncheck()
        expect(composer).to_have_value("Apply item 2.")
        expect(ghost).to_be_hidden()
        second.uncheck()
        expect(composer).to_have_value("")
        expect(ghost).to_be_visible()
        expect(page.locator("#discussFollowUpText")).to_have_text(SUGGESTION)
    page.press("#discussInput", "Tab")
    expect(composer).to_have_value(SUGGESTION)
    expect(ghost).to_be_hidden()


def test_prediction_arriving_while_a_chat_option_is_selected_is_kept(page, server):
    held = []
    page.route("**/api/discuss/conversations/*/follow-up", lambda route: held.append(route))
    _open_isolated_chat(page, server, "codex")
    with page.expect_request("**/api/discuss/conversations/*/follow-up"):
        _seed_suggestion(page, text="", answer=OPTION_ANSWER)
    choice = page.locator("#discussLog").get_by_role("checkbox", name="Select item 1:", exact=False)
    choice.check()
    expect(page.locator("#discussInput")).to_have_value("Apply item 1.")
    held[0].fulfill(json={"suggestion": {"thread_id": "suggestion-thread", "turn_id": "suggestion-turn", "text": SUGGESTION}})
    page.wait_for_function("_discussFollowUps.controller === null")
    expect(page.locator("#discussFollowUp")).to_be_hidden()
    choice.uncheck()
    expect(page.locator("#discussFollowUp")).to_be_visible()
    expect(page.locator("#discussFollowUpText")).to_have_text(SUGGESTION)


def test_clearing_an_edited_option_draft_restores_the_ghost(page, server):
    _open_isolated_chat(page, server, "claude")
    _seed_suggestion(page, answer=OPTION_ANSWER)
    choice = page.locator("#discussLog").get_by_role("checkbox", name="Select item 1:", exact=False)
    choice.check()
    composer = page.locator("#discussInput")
    composer.press("End")
    composer.press_sequentially(" Keep the final line.")
    choice.uncheck()
    expect(page.locator("#discussFollowUp")).to_be_hidden()
    composer.fill("")
    expect(page.locator("#discussFollowUp")).to_be_visible()


def test_sending_a_selected_option_dismisses_the_old_ghost_before_the_next_snapshot(page, server):
    sent = []

    def accepted(route):
        sent.append(route.request.post_data_json)
        route.fulfill(json={"ok": True})

    page.route("**/api/discuss/conversations/*/questions", accepted)
    _open_isolated_chat(page, server, "claude")
    _seed_suggestion(page, answer=OPTION_ANSWER)
    page.locator("#discussLog").get_by_role("checkbox", name="Select item 1:", exact=False).check()
    page.press("#discussInput", "Enter")
    expect(page.locator("#discussInput")).to_have_value("")
    assert len(sent) == 1
    assert sent[0]["question"].startswith("Apply item 1.")
    expect(page.locator("#discussFollowUp")).to_be_hidden()


def test_toggle_is_compact_persistent_and_separate_for_each_agent(page, server):
    _open_isolated_chat(page, server, "codex")
    _seed_suggestion(page)
    toggle = page.get_by_role("switch", name="Suggested follow-ups")
    expect(toggle).to_be_checked()
    assert toggle.bounding_box()["width"] <= 28
    toggle.click()
    expect(toggle).not_to_be_checked()
    expect(page.locator("#discussFollowUp")).to_be_hidden()
    assert page.evaluate("localStorage.getItem('proseview-follow-ups-codex')") == "off"
    page.evaluate("_discussAgent = 'claude'; syncDiscussFollowUp()")
    expect(toggle).to_be_checked()
    page.evaluate("_discussAgent = 'codex'; syncDiscussFollowUp()")
    expect(toggle).not_to_be_checked()
    toggle.click()
    expect(page.locator("#discussFollowUp")).to_be_visible()
    page.reload()
    _open_discuss_agent(page, "codex")
    expect(toggle).to_be_checked()
    toggle.click()
    page.reload()
    _open_discuss_agent(page, "codex")
    expect(toggle).not_to_be_checked()
    page.evaluate("_discussAgent = 'agy'; syncDiscussFollowUp()")
    expect(page.locator("#discussFollowUpToggle")).to_be_hidden()


def test_claude_follow_up_toggle_shows_the_current_state_in_its_tooltip(page, server):
    page.set_viewport_size({'width': 1040, 'height': 700})
    open_scene(page, server)
    page.evaluate("setSidebarOpen(true); document.documentElement.style.setProperty('--utility-dock-w', '320px')")
    _open_discuss_agent(page, 'claude')
    toggle = page.get_by_role('switch', name='Suggested follow-ups')
    tooltip = page.locator('.info-tooltip')

    toggle.hover()
    expect(tooltip).to_be_visible()
    expect(tooltip).to_contain_text('Suggested follow-ups on')
    toggle.click()
    expect(toggle).not_to_be_checked()
    expect(tooltip).to_be_hidden()

    page.mouse.move(0, 0)
    toggle.hover()
    expect(tooltip).to_be_visible()
    expect(tooltip).to_contain_text('Suggested follow-ups off')
    page.keyboard.press('Escape')
    expect(tooltip).to_be_hidden()

    page.locator('#discussContextButton').focus()
    page.keyboard.press('Tab')
    expect(toggle).to_be_focused()
    expect(tooltip).to_be_visible()
    expect(tooltip).to_contain_text('Suggested follow-ups off')
    page.keyboard.press('Space')
    expect(toggle).to_be_checked()
    expect(tooltip).to_be_hidden()


@pytest.mark.parametrize("reason", ["typing", "switch", "off"])
def test_late_prediction_waits_for_an_empty_draft_and_never_crosses_conversations(page, server, reason):
    held = []
    page.route("**/api/discuss/conversations/*/follow-up", lambda route: held.append(route)
               if route.request.post_data_json.get("enabled") else route.fulfill(json={"suggestion": {}}))
    _open_isolated_chat(page, server, "codex")
    with page.expect_request("**/api/discuss/conversations/*/follow-up"):
        _seed_suggestion(page, text="")
    expect(page.locator("#discussFollowUp")).to_be_hidden()
    assert len(held) == 1
    if reason == "typing":
        page.fill("#discussInput", "My draft")
    elif reason == "switch":
        page.evaluate("_discussConversationId = 'another-chat'; syncDiscussFollowUp()")
    else:
        page.get_by_role("switch", name="Suggested follow-ups").click()
    held[0].fulfill(json={"suggestion": {"thread_id": "suggestion-thread", "turn_id": "suggestion-turn", "text": SUGGESTION}})
    page.evaluate("syncDiscussFollowUp()")
    expect(page.locator("#discussFollowUp")).to_be_hidden()
    if reason == "typing":
        expect(page.locator("#discussInput")).to_have_value("My draft")
        page.fill("#discussInput", "")
        expect(page.locator("#discussFollowUp")).to_be_visible()
        expect(page.locator("#discussFollowUpText")).to_have_text(SUGGESTION)


def test_escape_shift_tab_and_composition_do_not_accept_or_send(page, server):
    _open_isolated_chat(page, server, "claude")
    _seed_suggestion(page)
    page.locator("#discussInput").focus()
    page.press("#discussInput", "Shift+Tab")
    expect(page.locator("#discussInput")).to_have_value("")
    page.press("#discussInput", "Escape")
    expect(page.locator("#discussFollowUp")).to_be_hidden()
    page.fill("#discussInput", "My own idea")
    page.fill("#discussInput", "")
    page.evaluate("renderDiscussSnapshot()")
    expect(page.locator("#discussFollowUp")).to_be_hidden()
    _seed_suggestion(page, turn="second-turn")
    page.locator("#discussInput").dispatch_event("compositionstart")
    page.locator("#discussInput").dispatch_event("keydown", {"key": "Tab", "isComposing": True})
    expect(page.locator("#discussInput")).to_have_value("")
    expect(page.locator("#discussFollowUp")).to_be_hidden()
    page.locator("#discussInput").dispatch_event("compositionend")
    expect(page.locator("#discussFollowUp")).to_be_visible()


@pytest.mark.parametrize("width", [800, 1440])
def test_ghost_layout_stays_inside_the_composer_in_light_and_dark(page, server, tmp_path, width):
    page.set_viewport_size({"width": width, "height": 900})
    _open_isolated_chat(page, server, "codex")
    text = "Could you show me a quieter version of the final paragraph, keeping Éva’s point of view and the details we discussed?"
    _seed_suggestion(page, text=text)
    for theme in ["light", "dark"]:
        page.evaluate("theme => selectTheme(theme)", theme)
        ghost = page.locator("#discussFollowUp")
        expect(ghost).to_be_visible()
        assert ghost.evaluate("el => el.scrollHeight <= el.clientHeight + 1")
        assert ghost.bounding_box()["x"] >= 0
        assert ghost.bounding_box()["x"] + ghost.bounding_box()["width"] <= width
        expect(page.locator('#discussTaskMode[data-mode="presets"]')).to_be_hidden()
        page.screenshot(path=str(tmp_path / f"follow-up-{width}-{theme}.png"))
    # A split dock can make the main composer much narrower. Keep the whole
    # prediction visible, including when resizing after it has already arrived.
    _seed_suggestion(page, turn="long-turn", text=(text + " " + text)[:240])
    page.locator(".discuss-input-wrap").evaluate("el => el.style.width = '240px'")
    page.wait_for_function("() => { const el = document.getElementById('discussFollowUp'); return el.scrollHeight <= el.clientHeight + 1; }")
