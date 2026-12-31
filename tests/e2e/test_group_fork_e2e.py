"""Fork setup and the shared second-opinion workflow through real HTTP transports."""
import json

import pytest

expect = pytest.importorskip('playwright.sync_api').expect
from .conftest import SCENE_REL
from .test_browser_e2e import open_scene
from .test_btw_e2e import _open_discuss_agent
from .test_highlight_card_e2e import _group_idle

pytestmark = pytest.mark.e2e_browser


def open_send_menu(page):
    if page.locator('#discussSendMenu').is_hidden():
        page.locator('#discussSendMoreBtn').click()
    page.locator('#discussSendMenu').wait_for(state='visible')


def answer(page, agent):
    _open_discuss_agent(page, agent)
    page.locator('#discussInput').fill('Please discuss the quiet ending.')
    page.locator('#discussInput').press('Enter')
    page.wait_for_function('() => !_discussSnapshot.active_request_id && !_discussSnapshot.active_turn_id && _discussSnapshot.messages.some(m => m.role === "assistant")')
    page.locator('#discussGroupFork:not([disabled])').wait_for(state='attached')


@pytest.mark.parametrize('agent', ['codex', 'claude', 'agy'])
def test_manual_fork_preserves_source_and_routes_untagged_group_messages(page, server, agent):
    open_scene(page, server, SCENE_REL)
    answer(page, agent)
    original_count = page.evaluate('_discussSnapshot.messages.length')
    source_thread = page.evaluate('_discussSnapshot.thread_id')
    posts = []
    page.on('request', lambda req: posts.append(req.post_data_json) if req.url.endswith('/api/discuss/group-run') and req.method == 'POST' else None)
    open_send_menu(page)
    page.locator('#discussGroupFork').click()
    setup = page.locator('#discussGroupForkDialog')
    setup.locator('#groupForkConfirm:not([disabled])').wait_for()
    assert setup.get_by_text('None — I’ll direct it', exact=True).get_attribute('aria-pressed') == 'true'
    assert setup.get_by_label('Original assistant provider').input_value() == agent
    assert setup.locator('[data-preset="editorial_critique"]').count() == 0
    setup.locator('#groupForkConfirm').click()
    pane = page.locator('#sceneGroupPane')
    pane.wait_for(state='visible')
    page.wait_for_function('() => _groupActiveSession?.managed && !_groupActiveSession.busy')
    transfer = pane.locator('.group-transferred-context')
    assert transfer.count() == 1
    assert not transfer.evaluate('el=>el.open')
    assert transfer.locator('summary').first.inner_text() == 'Context transferred'
    assert transfer.evaluate('el=>el.parentElement.firstElementChild===el')
    assert pane.locator('.group-runtime-notice').count() == 0
    assert 'private reasoning' not in pane.inner_text()
    if agent == 'agy':
        transfer.locator(':scope > summary').click()
        expect(transfer).to_contain_text('Started a new session with transferred context.')
        assert 'thread/fork' not in transfer.inner_text()
        transfer.locator('.group-transfer-technical > summary').click()
        expect(transfer).to_contain_text('thread/fork')
        transfer.locator(':scope > summary').click()
    assert all(t['inherited'] for t in page.evaluate('_groupActiveSession.turns'))
    assert not [p for p in posts if p.get('action') in ('submit', 'preset')]
    pane.locator('#groupInput').fill('Tell me more about the ending.')
    pane.locator('#groupSendBtn').click()
    _group_idle(page)
    assert any(not t.get('inherited') and t['role'] == 'critic' for t in page.evaluate('_groupActiveSession.turns'))
    assert transfer.count() == 1 and not transfer.evaluate('el=>el.open')
    assert pane.locator('.group-runtime-notice').count() == 0
    pane.locator('#groupInput').fill('Remember the previous Group reply and continue.')
    pane.locator('#groupSendBtn').click()
    _group_idle(page)
    if agent == 'claude':
        rows = [json.loads(line) for line in (server.home / 'fake-claude-received.jsonl').read_text().splitlines()]
        child_calls = [r for r in rows if r.get('method') == 'query' and 'Tell me more about the ending.' in r.get('prompt', '')]
        assert child_calls and child_calls[-1]['session_id'] != child_calls[-1]['resume']
        later = [r for r in rows if r.get('method') == 'query' and 'Remember the previous Group reply' in r.get('prompt', '')]
        assert later[-1]['session_id'] == child_calls[-1]['session_id']
    source_chat = pane.get_by_role('button', name='Source chat ↗', exact=True)
    source_chat.hover()
    expect(page.locator('.info-tooltip:not([hidden])')).to_have_text('Open the chat that started this Group')
    source_chat.click()
    page.wait_for_function('() => !!_discussConversationId && !_discussSnapshot.active_request_id && !document.querySelector("#discussLog").hidden')
    assert page.evaluate('_discussSnapshot.messages.length') == original_count
    assert page.evaluate('_discussSnapshot.thread_id') == source_thread
    page.locator('#discussSendMoreBtn[data-has-group="true"]').wait_for()
    open_send_menu(page)
    page.locator('#discussForkGroupLink').wait_for(state='visible')
    page.locator('#discussForkGroupLink').click()
    pane.wait_for(state='visible')
    group_id = page.evaluate('_groupActiveSession.id')
    page.reload()
    open_scene(page, server, SCENE_REL)
    page.evaluate("showScenePanelTab('group')")
    page.wait_for_function('id => _groupActiveSession?.id === id && _groupActiveSession?.managed && !!_groupActiveSession.source', arg=group_id)
    pane.get_by_role('button', name='Source chat ↗', exact=True).wait_for()
    assert transfer.count() == 1 and not transfer.evaluate('el=>el.open')
    assert pane.locator('.group-runtime-notice').count() == 0


def test_group_model_controls_stay_together_as_the_dock_resizes(page, server):
    open_scene(page, server, SCENE_REL)
    answer(page, 'claude')
    open_send_menu(page)
    page.locator('#discussGroupFork').click()
    setup = page.locator('#discussGroupForkDialog')
    setup.get_by_role('button', name='3 agents', exact=True).click()
    setup.get_by_label('Second opinion provider').select_option('claude')
    setup.locator('#groupForkConfirm').click()

    toolbar = page.locator('.group-send-row')
    chips = toolbar.get_by_role('button', name='Model for ')
    expect(chips).to_have_count(3)
    claude_marks = toolbar.locator('.group-model-control > button .chat-agent-mark[data-agent="claude"]')
    expect(claude_marks).to_have_count(2)
    colors = claude_marks.evaluate_all('marks => marks.map(mark => getComputedStyle(mark).color)')
    assert len(set(colors)) == 2
    send = toolbar.get_by_role('button', name='Send', exact=True)
    for width in (700, 320):
        page.evaluate("width => document.documentElement.style.setProperty('--utility-dock-w', width + 'px')", width)
        boxes = [chip.bounding_box() for chip in chips.all()]
        row = toolbar.bounding_box()
        send_box = send.bounding_box()
        assert boxes[0]['y'] == boxes[1]['y'] == boxes[2]['y']
        assert row['x'] <= boxes[0]['x'] < boxes[1]['x'] < boxes[2]['x']
        assert boxes[2]['x'] + boxes[2]['width'] <= row['x'] + row['width'] + 1
        if width == 700:
            assert boxes[2]['x'] + boxes[2]['width'] < send_box['x']
        else:
            assert boxes[2]['y'] + boxes[2]['height'] < send_box['y']

    third = chips.last
    third.press('Enter')
    picker = page.get_by_role('dialog', name='Choose model for Third perspective')
    expect(picker).to_be_in_viewport()
    expect(picker.locator('.chat-agent-mark')).to_be_visible()
    expect(picker.get_by_role('radio', name='Follow Agy settings')).to_be_visible()
    page.keyboard.press('Escape')
    expect(picker).to_be_hidden()
    expect(third).to_be_focused()


def test_group_inherited_model_tracks_the_open_individual_conversation(page, server):
    open_scene(page, server, SCENE_REL)
    answer(page, 'codex')
    first_thread = page.evaluate('_discussSnapshot.thread_id')
    individual_chip = page.locator('#discussModelChip')
    individual_picker = page.locator('#discussModelPicker')
    individual_chip.click()
    with page.expect_response(lambda response: response.url.endswith('/model') and response.ok):
        individual_picker.locator('[data-discuss-model="gpt-5.6-luna"]').click()
    page.keyboard.press('Escape')
    expect(individual_picker).to_be_hidden()

    page.evaluate("showScenePanelTab('group')")
    pane = page.locator('#sceneGroupPane')
    chip = pane.get_by_role('button', name='Model for Story Editor')
    expect(chip).to_contain_text('GPT-5.6-Luna · high')

    page.evaluate("() => startDiscussConversation('codex')")
    answer(page, 'codex')
    individual_chip.click()
    with page.expect_response(lambda response: response.url.endswith('/model') and response.ok):
        individual_picker.locator('[data-discuss-model="gpt-5.6-sol"]').click()
    page.keyboard.press('Escape')
    expect(individual_picker).to_be_hidden()

    page.evaluate("showScenePanelTab('group')")
    expect(chip).to_contain_text('GPT-5.6-Sol · xhigh')

    page.evaluate("thread => openPlanThread('codex', thread)", first_thread)
    page.evaluate("showScenePanelTab('group')")
    expect(chip).to_contain_text('GPT-5.6-Luna · high')
    chip.click()
    picker = pane.get_by_role('dialog', name='Choose model for Story Editor')
    follow = picker.get_by_role('radio', name='Same as individual chat')
    expect(follow).to_contain_text('GPT-5.6-Luna · high')
    expect(follow).to_have_attribute('aria-checked', 'true')
    page.keyboard.press('Escape')
    expect(chip).to_be_focused()

    pane.locator('#groupInput').fill('@StoryEditor check the ending.')
    pane.locator('#groupSendBtn').click()
    _group_idle(page)
    reply = pane.locator('.group-turn-card.is-critic-1')
    expect(reply.locator('.group-turn-model')).to_have_text('gpt-5.6-luna')
    expect(reply.locator('.chat-message-name > .chat-agent-mark[data-agent="codex"]')).to_have_count(1)
    collapse = reply.get_by_role('button', name='Collapse message from Story Editor · Codex')
    collapse.click()
    expect(reply.get_by_role('button', name='Expand message from Story Editor · Codex')).to_be_visible()


def test_second_opinion_is_shared_and_starts_only_the_selected_workflow(page, server):
    open_scene(page, server, SCENE_REL)
    page.evaluate("showScenePanelTab('group')")
    pane = page.locator('#sceneGroupPane')
    flow = pane.locator('[data-preset="second_opinion"]')
    flow.wait_for()
    assert flow.is_disabled(), 'An empty Group has no answer to assess'
    answer(page, 'codex')
    open_send_menu(page)
    page.locator('#discussGroupFork').click()
    setup = page.locator('#discussGroupForkDialog')
    setup.locator('[data-preset="second_opinion"]').wait_for()
    setup.locator('[data-preset="second_opinion"]').click()
    assert setup.get_by_label('Include agent positions in Discussion for Second opinion & recap').is_checked()
    setup.locator('#groupForkConfirm').click()
    pane.wait_for(state='visible')
    _group_idle(page)
    page.wait_for_function('() => _groupActiveSession?.turns.filter(t => t.role === "invitation").length === 4 && !_groupActiveSession.busy')
    invitations = page.evaluate('_groupActiveSession.turns.filter(t => t.role === "invitation").map(t => t.seat)')
    assert invitations == [2, 3, 1, 3]
    assert pane.locator('.group-positions-card').count() == 1
    assert not pane.locator('.group-positions-card').evaluate('el => el.open')
    pane.locator('.group-positions-card > summary').click()
    assert pane.get_by_role('table', name='Recorded positions').count() == 1
    assert pane.locator('#groupContinueToFiveBtn').count() == 0
    pane.get_by_text('Conversation workflows', exact=True).click()
    assert pane.locator('[data-preset="second_opinion"]').count() == 1
    assert 'STANCE |' not in pane.inner_text()


def test_task_recap_keeps_revision_plan_with_optional_positions_table(page, server):
    open_scene(page, server, SCENE_REL)
    page.evaluate("showScenePanelTab('group')")
    pane = page.locator('#sceneGroupPane')
    pane.locator('[data-preset="editorial_critique"]').click()
    pane.get_by_label('Include agent positions in Discussion for Editorial critique').check()
    pane.locator('#groupStartPresetBtn').click()
    _group_idle(page)
    assert pane.get_by_text('Revision plan', exact=True).count() == 1
    assert pane.locator('.group-positions-card').count() == 1
    pane.get_by_text('Conversation workflows', exact=True).click()
    pane.locator('[data-preset="second_opinion"]').click()
    page.wait_for_function('() => _groupActiveSession?.presetId === "second_opinion" && _groupActiveSession.turns.filter(t => t.tag === "Recap").length === 2')
    _group_idle(page)
    assert pane.get_by_text('Revision plan', exact=True).count() == 1
    assert pane.locator('.group-positions-card').count() == 2
