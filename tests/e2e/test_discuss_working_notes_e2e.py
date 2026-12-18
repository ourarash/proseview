"""Interim agent updates stay accessible without filling the chat with cards."""

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import expect

from .test_browser_e2e import open_scene
from .test_btw_e2e import _open_discuss_agent

pytestmark = pytest.mark.e2e_browser


def _open_isolated_chat(page, server, agent):
    frozen = False

    def snapshot(route):
        if frozen:
            route.fulfill(json={})
        else:
            route.fulfill(response=route.fetch())

    # Drain initial snapshot responses through the route handler before
    # seeding renderer state. Later refreshes must not overwrite that state.
    page.route("**/api/discuss/conversations/*/snapshot", snapshot)
    open_scene(page, server)
    _open_discuss_agent(page, agent)
    frozen = True
    page.evaluate("_discussEventSource.close(); clearTimeout(_discussRefreshTimer)")


@pytest.mark.parametrize("agent", ["codex", "claude"])
def test_working_notes_fold_together_and_keep_their_state(page, server, agent):
    _open_isolated_chat(page, server, agent)
    page.evaluate("""() => {
        Object.assign(_discussSnapshot, {
            messages: [
                {role: 'user', text: 'Polish this passage.', client_request_id: 'q1'},
                {role: 'assistant', phase: 'thought', turn_id: 't1', text: "I'll check the passage in context."},
                {role: 'assistant', phase: 'commentary', turn_id: 't1', text: 'The slower kiss already carries the relief.'}
            ],
            activities: [], tasks: [], queue: [], notices: [],
            active_turn_id: 't1', active_request_id: null, last_turn: null
        });
        renderDiscussSnapshot();
    }""")
    notes = page.locator("#discussLog .discuss-working-notes")
    expect(notes).to_have_count(1)
    expect(notes.locator("summary")).to_have_text("Working notes · 2")
    expect(notes.locator(".discuss-working-notes-body")).to_be_hidden()
    expect(page.locator("#discussLog .is-thought")).to_have_count(0)
    expect(page.locator("#discussLog .chat-message-card")).to_have_count(1)

    # Native disclosure keyboard behavior, with ordinary text instead of
    # warning-colored cards, repeated headers and forced italics.
    notes.locator("summary").focus()
    page.keyboard.press("Enter")
    expect(notes.locator(".discuss-working-notes-body")).to_be_visible()
    expect(notes.locator(".discuss-working-note")).to_have_count(2)
    expect(notes).to_contain_text("I'll check the passage in context.")
    assert notes.locator("p").first.evaluate("el => getComputedStyle(el).fontStyle") == "normal"
    expect(notes.locator(".chat-message-header")).to_have_count(0)

    # Completion and subsequent snapshot renders preserve both expansion and
    # keyboard focus. An explicit answer remains visible even while active.
    page.evaluate("""() => {
        _discussSnapshot.messages.push({
            role: 'assistant', phase: 'final_answer', turn_id: 't1', text: 'Cut the countdown sentence.'
        });
        _discussSnapshot.activities = [{id: 'read', kind: 'commandExecution', turn_id: 't1', status: 'completed', command: 'cat scene.md'}];
        renderDiscussSnapshot();
    }""")
    expect(page.locator("#discussLog .chat-message-card.assistant")).to_contain_text("Cut the countdown sentence.")
    assert notes.evaluate("el => el.open")
    expect(notes.locator("summary")).to_be_focused()
    page.evaluate("""() => {
        _discussReviewedTurn = 't1';
        _discussSnapshot.active_turn_id = null;
        _discussSnapshot.last_turn = {turn_id: 't1', status: 'completed', duration_ms: 88000};
        renderDiscussSnapshot();
    }""")
    assert notes.evaluate("el => el.open")
    expect(page.locator("#discussLog .chat-message-card.assistant")).to_contain_text("Cut the countdown sentence.")

    notes.locator("summary").click()
    page.evaluate("renderDiscussSnapshot()")
    assert not notes.evaluate("el => el.open")


def test_restored_notes_stay_with_their_exchange_and_stopped_answers_stay_visible(page, server):
    _open_isolated_chat(page, server, "codex")
    page.evaluate("""() => {
        _discussSnapshot.messages = [
            {role: 'user', text: 'First question'},
            {role: 'assistant', phase: 'thought', text: 'First working note'},
            {role: 'assistant', phase: 'final_answer', text: 'First answer'},
            {role: 'user', text: 'Second question'},
            {role: 'assistant', phase: 'thought', text: 'Second working note'},
            {role: 'assistant', phase: 'final_answer', turn_id: 't2', stopped: 'safeguards', text: 'Stopped answer'},
            {role: 'assistant', phase: 'final_answer', turn_id: 't2', text: 'Continued answer'}
        ];
        renderDiscussSnapshot();
    }""")
    notes = page.locator("#discussLog .discuss-working-notes")
    expect(notes).to_have_count(2)
    expect(page.locator("#discussLog .chat-message-card.assistant")).to_have_count(3)
    expect(page.locator("#discussLog .is-stopped")).to_be_visible()
    notes.nth(0).locator("summary").click()
    page.evaluate("renderDiscussSnapshot()")
    assert notes.nth(0).evaluate("el => el.open")
    assert not notes.nth(1).evaluate("el => el.open")
    expect(notes.nth(0)).to_contain_text("First working note")
    expect(notes.nth(1).locator(".discuss-working-notes-body")).to_be_hidden()
