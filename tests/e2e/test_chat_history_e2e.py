"""History drop-down, archive, fork and edit-and-resend, without native dialogs."""
import pytest

pytest.importorskip('playwright.sync_api')
from playwright.sync_api import expect

from .test_browser_e2e import open_scene, wait_for_discuss_answer

pytestmark = pytest.mark.e2e_browser


def _answer_text(agent):
    return 'Fake Agy reply:' if agent == 'agy' else 'Fake answer'


def _ask(page, agent, question, count):
    page.fill('#discussInput', question)
    page.press('#discussInput', 'Enter')
    page.wait_for_function(f"document.querySelectorAll('.discuss-message.assistant').length >= {count}")
    wait_for_discuss_answer(page, _answer_text(agent))


def _start(page, server, agent):
    open_scene(page, server)
    page.evaluate('(agent) => showDiscussAgentTab(agent)', agent)
    page.wait_for_function("document.querySelector('#discussConnection').innerText.startsWith('Live')")
    page.evaluate("() => { window.confirm = () => { throw new Error('Unexpected native confirmation'); }; }")


@pytest.mark.parametrize('agent', ['codex', 'claude', 'agy'])
def test_archive_confirms_in_a_drop_down_and_can_be_restored_or_removed(page, server, agent):
    _start(page, server, agent)
    question = 'Keep this earlier discussion'
    _ask(page, agent, question, 1)

    archive = page.locator('#discussArchive')
    expect(archive).to_be_enabled()
    archive.click()
    confirm = page.locator('#discussArchiveConfirm')
    expect(confirm).to_be_visible()
    # Escape and Cancel both leave the conversation alone.
    page.keyboard.press('Escape')
    expect(confirm).to_be_hidden()
    assert page.evaluate("document.activeElement.id") == 'discussArchive'
    archive.click()
    page.locator('#discussArchiveCancel').click()
    expect(confirm).to_be_hidden()
    expect(page.locator('#discussLog')).to_contain_text(question)

    archive.click()
    page.locator('#discussArchiveConfirmButton').click()
    expect(confirm).to_be_hidden()
    expect(page.locator('#discussLog')).not_to_contain_text(question)
    expect(archive).to_be_disabled()

    page.locator('#discussHistory').click()
    expect(page.locator('.discuss-history-row').filter(has_text=question)).to_have_count(0)
    toggle = page.locator('#discussHistoryArchivedToggle')
    expect(toggle).to_have_text('Archived · 1')
    toggle.click()
    archived = page.locator('.discuss-history-row').filter(has_text=question)
    expect(archived).to_be_visible()
    archived.hover()
    archived.get_by_role('button', name='Restore conversation').click()
    expect(toggle).to_be_hidden()
    restored = page.locator('.discuss-history-row').filter(has_text=question)
    expect(restored).to_be_visible()

    # Removing takes it off Proseview's list after an inline confirmation.
    restored.hover()
    restored.get_by_role('button', name='Archive').click()
    page.locator('.discuss-history-inline').get_by_role('button', name='Archive').click()
    toggle.click()
    archived.hover()
    archived.get_by_role('button', name='Remove from history').click()
    inline = page.locator('.discuss-history-inline')
    expect(inline).to_contain_text('keeps its own copy')
    page.keyboard.press('Escape')
    expect(inline).to_have_count(0)
    expect(page.locator('#discussHistoryMenu')).to_be_visible()
    archived.hover()
    archived.get_by_role('button', name='Remove from history').click()
    page.route('**/history/*/remove', lambda route: route.fulfill(status=400, json={'ok': False, 'error': 'Removal unavailable; please retry.'}))
    inline.get_by_role('button', name='Remove').click()
    expect(page.locator('#discussHistoryStatus')).to_contain_text('Removal unavailable')
    expect(inline.get_by_role('button', name='Remove')).to_be_enabled()
    page.unroute('**/history/*/remove')
    inline.get_by_role('button', name='Remove').click()
    expect(page.locator('.discuss-history-row').filter(has_text=question)).to_have_count(0)


@pytest.mark.parametrize('agent', ['codex', 'claude', 'agy'])
def test_fork_opens_a_branch_and_keeps_the_original(page, server, agent):
    _start(page, server, agent)
    _ask(page, agent, 'First question about the opening', 1)
    _ask(page, agent, 'Second question about the ending', 2)

    # Fork from the first reply keeps only the first exchange.
    first_reply = page.locator('.discuss-message.assistant').first
    first_reply.hover()
    first_reply.get_by_role('button', name='Fork from here').click()
    page.wait_for_function("document.querySelectorAll('.discuss-message.user').length === 1")
    expect(page.locator('#discussLog')).to_contain_text('First question about the opening')
    expect(page.locator('#discussLog')).not_to_contain_text('Second question about the ending')

    _ask(page, agent, 'A different direction', 2)
    page.locator('#discussHistory').click()
    rows = page.locator('.discuss-history-row')
    expect(rows.filter(has_text='First question about the opening · fork')).to_have_count(1)
    original = rows.filter(has_text='First question about the opening').filter(has_not_text='· fork')
    expect(original).to_have_count(1)
    original.locator('.discuss-history-open').click()
    expect(page.locator('#discussLog')).to_contain_text('Second question about the ending')

    # The header fork copies the whole conversation.
    page.locator('#discussFork').click()
    page.wait_for_function("document.querySelectorAll('.discuss-message.user').length === 2")
    expect(page.locator('#discussLog')).to_contain_text('Second question about the ending')


@pytest.mark.parametrize('agent', ['codex', 'claude', 'agy'])
def test_editing_the_last_message_resends_it(page, server, agent):
    _start(page, server, agent)
    _ask(page, agent, 'First question about the opening', 1)
    _ask(page, agent, 'Second question with a typo', 2)

    users = page.locator('.discuss-message.user')
    expect(users.first.get_by_role('button', name='Edit message')).to_have_count(0)
    last = users.last
    last.hover()
    last.get_by_role('button', name='Edit message').click()
    editor = last.locator('textarea')
    expect(editor).to_be_focused()
    expect(editor).to_have_value('Second question with a typo')
    page.keyboard.press('Escape')
    expect(page.locator('.discuss-message-edit')).to_have_count(0)
    expect(page.locator('#discussLog')).to_contain_text('Second question with a typo')

    users.last.hover()
    users.last.get_by_role('button', name='Edit message').click()
    page.locator('.discuss-message-edit textarea').fill('Second question, fixed')
    page.locator('.discuss-message-edit textarea').press('ControlOrMeta+Enter')
    page.wait_for_function(
        "() => [...document.querySelectorAll('.discuss-message.user')].map(n => n.innerText).join('\\n').includes('Second question, fixed')"
    )
    page.wait_for_function("document.querySelectorAll('.discuss-message.assistant').length === 2")
    expect(page.locator('#discussLog')).not_to_contain_text('Second question with a typo')
    expect(users).to_have_count(2)

    # The original wording is archived, not lost.
    page.locator('#discussHistory').click()
    page.locator('#discussHistoryArchivedToggle').click()
    expect(page.locator('.discuss-history-row')).to_have_count(1)


@pytest.mark.parametrize('agent', ['codex', 'claude', 'agy'])
def test_history_search_finds_a_conversation_and_escape_closes_it(page, server, agent):
    _start(page, server, agent)
    _ask(page, agent, 'Lighthouse keeper question', 1)
    page.locator('#discussNewConversation').click()
    start = page.locator('#discussNewConversationDialog button', has_text='Start')
    if start.count():
        start.first.click()
    page.wait_for_function("() => !_discussSnapshot || !_discussSnapshot.messages.length")
    _ask(page, agent, 'Orchard ending question', 1)

    page.locator('#discussHistory').click()
    search = page.locator('#discussHistorySearch')
    expect(search).to_be_focused()
    rows = page.locator('.discuss-history-row')
    expect(rows.filter(has_text='Lighthouse keeper')).to_have_count(1)
    search.fill('lighthouse')
    expect(rows.filter(has_text='Lighthouse keeper')).to_have_count(1)
    expect(rows.filter(has_text='Orchard ending')).to_have_count(0)
    search.fill('no such words here')
    expect(rows).to_have_count(0)
    expect(page.locator('#discussHistoryMenu')).to_contain_text('No')
    page.keyboard.press('Escape')
    expect(page.locator('#discussHistoryMenu')).to_be_hidden()
    expect(page.locator('#discussHistory')).to_be_focused()
