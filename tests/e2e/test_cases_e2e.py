"""The Cases tab, a case's own page, and keeping an agent reply in a case."""
import re

import pytest

pytest.importorskip('playwright.sync_api')
from playwright.sync_api import expect

from .test_browser_e2e import open_scene, wait_for_discuss_answer

pytestmark = pytest.mark.e2e_browser


def _open_cases(page, server):
    page.goto(f"{server.base_url}#/tab/tasks", wait_until="load")
    # Cases is its own tab; Tasks keeps only TODOs and notes.
    expect(page.locator('#tab-tasks')).not_to_contain_text('New case')
    page.locator('.tab-nav').get_by_role('button', name='Cases').click()
    expect(page).to_have_url(re.compile(r"#/tab/cases$"))
    page.wait_for_selector('#casesRoot .case-toolbar')


def _submit_key(page):
    return 'Meta+Enter' if page.evaluate('navigator.platform').startswith('Mac') else 'Control+Enter'


def test_create_work_on_and_close_a_case(page, server):
    _open_cases(page, server)
    root = page.locator('#casesRoot')
    expect(root).to_contain_text('No cases yet')

    # New case is its own page; Escape goes back to the list.
    root.get_by_role('button', name='New case').click()
    expect(root.get_by_role('heading', name='New case')).to_be_visible()
    expect(page.locator('.tab-nav')).to_be_hidden()
    expect(page.locator('#exportOpenBtn')).to_be_hidden()
    page.keyboard.type('Chapter 1 pacing')
    page.keyboard.press('Escape')
    expect(root.locator('#caseCreate')).to_have_count(0)
    expect(page.locator('.tab-nav')).to_be_visible()
    root.get_by_role('button', name='New case').click()
    expect(root.get_by_label('Title', exact=True)).to_have_value('')
    page.keyboard.type('Chapter 1 pacing')
    root.get_by_label('Description').fill('The middle drags.')
    root.locator('#caseCreate select[name=priority]').select_option('P0')
    page.keyboard.press(_submit_key(page))

    # The new case opens on a page of its own, with its own link.
    expect(page).to_have_url(re.compile(r"#/case/CS-1001$"))
    list_root, root = root, page.locator('#casePageRoot')
    expect(page.locator('#tab-cases')).to_be_hidden()
    # The section tabs step aside on a case page, and come back on the dashboard.
    expect(page.locator('.tab-nav')).to_be_hidden()
    expect(page.locator('#bookOpenBtn')).to_be_hidden()
    expect(page.locator('#exportOpenBtn')).to_be_hidden()
    ticket = root.locator('.case-ticket')
    expect(ticket.locator('.case-breadcrumb')).to_contain_text('CS-1001')
    expect(ticket.get_by_role('heading', level=1)).to_have_text('Chapter 1 pacing')
    expect(ticket.get_by_label('Case priority')).to_have_value('P0')
    expect(ticket.locator('.case-description')).to_contain_text('The middle drags.')

    composer = root.get_by_label('New comment')
    composer.fill('Cut the second **haggling** exchange.')
    root.get_by_role('button', name='Add comment').click()
    expect(root.locator('.case-comment')).to_contain_text('Cut the second haggling exchange.')
    expect(root.locator('.case-count-pill')).to_have_text('1')
    expect(root.get_by_label('New comment')).to_be_focused()

    # Edit, then delete asks inline first.
    comment = root.locator('.case-comment').first
    comment.get_by_role('button', name='Edit comment #1').click()
    editor = comment.get_by_label('Edit comment #1')
    expect(editor).to_be_focused()
    editor.fill('Cut both haggling exchanges.')
    page.keyboard.press(_submit_key(page))
    expect(root.locator('.case-comment')).to_contain_text('Cut both haggling exchanges.')
    comment.get_by_role('button', name='Edit comment #1').click()
    comment.get_by_role('button', name='Delete').click()
    expect(comment.get_by_role('button', name='Confirm delete')).to_be_visible()
    comment.get_by_role('button', name='Cancel').click()
    expect(root.locator('.case-comment')).to_have_count(1)

    # Rename from the pencil; status closes the case.
    root.get_by_role('button', name='Edit case title').click()
    title = root.get_by_label('Case title')
    title.fill('Chapter 1 middle')
    page.keyboard.press('Enter')
    expect(ticket.get_by_role('heading', level=1)).to_have_text('Chapter 1 middle')
    root.get_by_label('Case status').select_option('closed')
    expect(root.locator('#caseMetadataStatus')).to_have_text('Saved')

    raw = (server.root / 'cases' / 'CS-1001.md').read_text(encoding='utf-8')
    assert 'status: closed' in raw and 'priority: P0' in raw
    assert '\n# Chapter 1 middle\n' in raw and 'Cut both haggling exchanges.' in raw

    # A refresh stays on the case; Back returns to the dashboard.
    page.reload(wait_until='load')
    expect(ticket.get_by_role('heading', level=1)).to_have_text('Chapter 1 middle')
    page.go_back()
    expect(page).to_have_url(re.compile(r"#/tab/cases$"))
    expect(page.locator('.tab-nav')).to_be_visible()
    expect(page.locator('#bookOpenBtn')).to_be_visible()
    page.go_forward()
    expect(ticket.get_by_role('heading', level=1)).to_have_text('Chapter 1 middle')

    # The list: status pills count and filter; search reads comments.
    root.get_by_role('button', name='← Cases').click()
    root = list_root
    rows = root.locator('.case-list-row')
    expect(rows).to_have_count(1)
    root.get_by_role('button', name='Open 0').click()
    expect(root).to_contain_text('No cases match these filters.')
    root.get_by_role('button', name='All statuses 1').click()
    root.get_by_label('Search cases').fill('haggling')
    expect(rows).to_have_count(1)
    root.get_by_label('Search cases').fill('nothing like this')
    expect(rows).to_have_count(0)

    # Delete asks inline first, then moves the file to Proseview's trash.
    root.get_by_label('Search cases').fill('')
    root.get_by_role('link', name='Open CS-1001').click()
    case_page = page.locator('#casePageRoot')
    delete = case_page.get_by_role('button', name='Delete', exact=True)
    delete.click()
    confirm = case_page.get_by_role('button', name='Confirm delete')
    expect(confirm).to_be_focused()
    page.keyboard.press('Escape')
    expect(delete).to_be_visible()
    delete.click()
    confirm.click()
    expect(page).to_have_url(re.compile(r"#/tab/cases$"))
    expect(root).to_contain_text('No cases yet')
    assert not (server.root / 'cases' / 'CS-1001.md').exists()
    assert list((server.root / '.proseview' / 'trash').glob('*/cases/CS-1001.md'))


def test_copy_an_agent_reply_to_a_new_case(page, server):
    open_scene(page, server)
    page.evaluate("(agent) => showDiscussAgentTab(agent)", 'codex')
    page.wait_for_function("document.querySelector('#discussConnection').innerText.startsWith('Live')")
    page.fill('#discussInput', 'How is the pacing?')
    page.press('#discussInput', 'Enter')
    wait_for_discuss_answer(page, 'Fake answer')

    reply = page.locator('.discuss-message.assistant').first
    reply.hover()
    reply.get_by_role('button', name='Copy to case').click()
    picker = page.get_by_role('dialog', name='Copy reply to a case')
    expect(picker).to_be_visible()
    page.keyboard.press('Escape')
    expect(picker).to_have_count(0)

    reply.hover()
    reply.get_by_role('button', name='Copy to case').click()
    picker.get_by_label('Find an open case').fill('Pacing notes')
    picker.get_by_role('option', name='New case: Pacing notes').click()
    expect(picker).to_have_count(0)

    raw = (server.root / 'cases' / 'CS-1001.md').read_text(encoding='utf-8')
    assert 'title: Pacing notes' in raw
    assert 'author=agent' in raw and 'agent=codex' in raw and 'Fake answer' in raw

    # The reply's conversation is now one of the case's chats, and opens from there.
    original = page.evaluate('() => _discussSnapshot.thread_id')
    page.locator('#discussFork').click()
    page.wait_for_function('(id) => _discussSnapshot && _discussSnapshot.thread_id !== id', arg=original)
    _open_cases(page, server)
    # The case number is a link to the case's own page.
    number = page.locator('#casesRoot .case-list-row', has_text='Pacing notes').get_by_role('link', name='Open CS-1001')
    expect(number).to_have_attribute('href', '#/case/CS-1001')
    number.click()
    chat = page.locator('#casePageRoot').get_by_role('group', name='Chats').get_by_role('button', name='Codex How is the pacing?')
    expect(chat).to_be_visible()
    chat.click()
    page.wait_for_function('(id) => _discussSnapshot && _discussSnapshot.thread_id === id', arg=original)


def test_new_case_for_a_scene_from_the_file_tree_and_scene_tools(page, server):
    page.goto(f"{server.base_url}#/tab/overview", wait_until="load")
    row = page.locator('#sidebarTree [data-scene-path]').first
    scene = row.get_attribute('data-scene-path')
    row.dispatch_event('contextmenu', {'clientX': 120, 'clientY': 120})
    page.get_by_role('menuitem', name='New case for this scene').click()
    expect(page).to_have_url(re.compile(r"#/tab/cases$"))
    form = page.locator('#caseCreate')
    expect(form.get_by_role('group', name='Covers')).to_be_visible()
    form.get_by_label('Title', exact=True).fill('Opening drags')
    form.get_by_role('button', name='Create case').click()
    expect(page).to_have_url(re.compile(r"#/case/CS-1001$"))
    raw = (server.root / 'cases' / 'CS-1001.md').read_text(encoding='utf-8')
    assert scene in raw

    # From an open scene, Scene tools has the same action.
    open_scene(page, server)
    current = page.evaluate('() => paths[curIdx]')
    page.locator('#sceneMoreBtn').click()
    page.locator('#modalNewCaseBtn').click()
    expect(page).to_have_url(re.compile(r"#/tab/cases$"))
    expect(page.locator('#sceneModal')).to_be_hidden()
    expect(page.locator('#caseCreate').get_by_label('Unlink ' + current)).to_be_visible()



def test_case_chat_and_the_case_global_switch(page, server):
    _open_cases(page, server)
    page.locator('#casesRoot').get_by_role('button', name='New case').click()
    page.keyboard.type('Chapter 1 pacing')
    page.keyboard.press(_submit_key(page))
    expect(page).to_have_url(re.compile(r"#/case/CS-1001$"))
    case_page = page.locator('#casePageRoot')

    # A global conversation first, as anyone without cases would have.
    page.evaluate("() => toggleDashboardDiscuss()")
    page.wait_for_function("document.querySelector('#discussConnection').innerText.startsWith('Live')")
    page.fill('#discussInput', 'A global question')
    page.press('#discussInput', 'Enter')
    wait_for_discuss_answer(page, 'Fake answer')
    page.wait_for_function('() => _discussSnapshot && _discussSnapshot.thread_id')
    global_thread = page.evaluate('() => _discussSnapshot.thread_id')
    switch = page.get_by_role('group', name='Conversation scope')
    expect(switch).to_be_visible()
    expect(switch.get_by_role('button', name='Global')).to_have_attribute('aria-pressed', 'true')

    # Case chat starts the case's own conversation, which joins the case.
    case_page.get_by_role('button', name='Case chat').click()
    expect(switch.get_by_role('button', name='Case CS-1001')).to_have_attribute('aria-pressed', 'true')
    page.wait_for_function("(id) => _discussSnapshot && _discussSnapshot.thread_id !== id", arg=global_thread)
    expect(page.locator('#discussInput')).to_have_value('@cases/CS-1001.md ')
    page.locator('#discussInput').press('End')
    page.keyboard.type('Where does chapter 1 drag?')
    page.press('#discussInput', 'Enter')
    wait_for_discuss_answer(page, 'Fake answer')
    page.wait_for_function('() => _discussSnapshot && _discussSnapshot.thread_id')
    case_thread = page.evaluate('() => _discussSnapshot.thread_id')
    assert case_thread != global_thread
    expect(case_page.get_by_role('group', name='Chats')).to_contain_text('Where does chapter 1 drag?')
    expect(case_page.get_by_role('group', name='Chats')).not_to_contain_text('@cases')
    raw = (server.root / 'cases' / 'CS-1001.md').read_text(encoding='utf-8')
    assert case_thread in raw and global_thread not in raw

    # In the case's scope, History lists only its conversations.
    page.locator('#discussHistory').click()
    expect(page.locator('#discussHistoryList .discuss-history-open')).to_have_count(1)
    page.keyboard.press('Escape')

    # Global goes back to the conversation that was open before.
    switch.get_by_role('button', name='Global').click()
    page.wait_for_function("(id) => _discussSnapshot && _discussSnapshot.thread_id === id", arg=global_thread)
    expect(switch.get_by_role('button', name='Global')).to_have_attribute('aria-pressed', 'true')
    switch.get_by_role('button', name='Case CS-1001').click()
    page.wait_for_function("(id) => _discussSnapshot && _discussSnapshot.thread_id === id", arg=case_thread)

    # Opening a saved conversation from a blank case chat does not file it here.
    page.evaluate("() => startDiscussConversation('codex')")
    page.wait_for_function('() => _discussSnapshot && !_discussSnapshot.thread_id')
    page.evaluate("(id) => openCaseThread('codex', id)", global_thread)
    page.wait_for_function("(id) => _discussSnapshot && _discussSnapshot.thread_id === id", arg=global_thread)
    page.wait_for_timeout(500)
    assert global_thread not in (server.root / 'cases' / 'CS-1001.md').read_text(encoding='utf-8')

    # Off the case page the switch goes away and the chat is the usual one.
    case_page.get_by_role('button', name='← Cases').click()
    expect(switch).to_be_hidden()


def test_pin_a_case_beside_a_scene(page, server):
    page.set_viewport_size({'width': 1600, 'height': 900})
    _open_cases(page, server)
    page.locator('#casesRoot').get_by_role('button', name='New case').click()
    page.keyboard.type('Chapter 1 pacing')
    page.keyboard.press(_submit_key(page))
    expect(page).to_have_url(re.compile(r"#/case/CS-1001$"))
    case_page = page.locator('#casePageRoot')
    case_page.get_by_role('button', name='Pin').click()
    expect(case_page.get_by_role('button', name='Unpin')).to_have_attribute('aria-pressed', 'true')
    # It shows at once, beside the chat, without leaving the page.
    expect(page.get_by_role('region', name='Pinned case CS-1001')).to_be_visible()
    expect(page).to_have_url(re.compile(r"#/case/CS-1001$"))

    # Beside a scene, with the dock open, the case sits in the side column.
    open_scene(page, server)
    page.evaluate("() => showDiscussAgentTab('codex')")
    pinned = page.get_by_role('region', name='Pinned case CS-1001')
    expect(pinned).to_be_visible()
    expect(pinned).to_contain_text('Chapter 1 pacing')

    # A comment goes straight into the case.
    note = pinned.get_by_role('textbox', name='New comment')
    note.fill('Trimmed the walk.')
    note.press(_submit_key(page))
    expect(pinned.locator('.case-comment .case-markdown')).to_contain_text('Trimmed the walk.')
    assert 'Trimmed the walk.' in (server.root / 'cases' / 'CS-1001.md').read_text(encoding='utf-8')

    # It is the full case: edit and delete a comment, change the status.
    pinned.get_by_role('button', name='Edit comment #1').click()
    comments = pinned.get_by_role('region', name='Comments')
    comments.get_by_role('button', name='Delete', exact=True).click()
    comments.get_by_role('button', name='Confirm delete').click()
    expect(comments.locator('.case-comment')).to_have_count(0)
    pinned.locator('select[name=status]').select_option('closed')
    expect(pinned.locator('.case-status-pill')).to_have_class(re.compile(r'\bis-closed\b'))
    assert 'status: closed' in (server.root / 'cases' / 'CS-1001.md').read_text(encoding='utf-8')
    pinned.locator('select[name=status]').select_option('open')
    expect(pinned.locator('.case-status-pill')).to_have_class(re.compile(r'\bis-open\b'))

    # The pinned case is the case at hand for the chat too.
    expect(page.get_by_role('group', name='Conversation scope')).to_be_visible()

    # A reply copied to the case shows up in the pinned case without a reload.
    page.fill('#discussInput', 'Is the opening too slow?')
    page.press('#discussInput', 'Enter')
    wait_for_discuss_answer(page, 'Fake answer')
    reply = page.locator('#discussLog .chat-message-card.assistant').last
    reply.hover()
    reply.get_by_role('button', name='Copy to case').click()
    page.get_by_role('dialog', name='Copy reply to a case').get_by_role('option', name=re.compile('Chapter 1 pacing')).click()
    expect(pinned).to_contain_text('Fake answer')

    # So does an edit to the case file on disk (an agent's, say).
    path = server.root / 'cases' / 'CS-1001.md'
    path.write_text(path.read_text(encoding='utf-8').replace('Chapter 1 pacing', 'Chapter 1 pace', 1), encoding='utf-8')
    expect(pinned.get_by_role('heading', name='Chapter 1 pace')).to_be_visible(timeout=10_000)
    page.fill('#discussInput', '')

    # It survives a reload, and Unpin takes it away.
    page.reload()
    page.wait_for_selector("#sceneProseHost .ProseMirror")
    page.evaluate("() => showDiscussAgentTab('codex')")
    expect(pinned).to_be_visible()
    # Its number opens the case.
    pinned.get_by_role('link', name='Open CS-1001').click()
    expect(page).to_have_url(re.compile(r"#/case/CS-1001$"))
    # The case page takes the middle, in place of the scene.
    expect(page.locator('#sceneModal')).to_be_hidden()
    expect(page.locator('#casePageRoot').get_by_role('heading', name='Chapter 1 pace')).to_be_visible()
    expect(page.locator('#casePageRoot')).to_contain_text('Fake answer')
    page.go_back()
    expect(page.locator('#sceneModal')).to_be_visible()
    pinned.get_by_role('link', name='Open CS-1001').click()
    expect(page.locator('#sceneModal')).to_be_hidden()
    pinned.get_by_role('button', name='Unpin CS-1001').click()
    expect(pinned).to_be_hidden()


def test_move_a_global_chat_into_a_case(page, server):
    _open_cases(page, server)
    page.locator('#casesRoot').get_by_role('button', name='New case').click()
    page.keyboard.type('Chapter 1 pacing')
    page.keyboard.press(_submit_key(page))
    expect(page).to_have_url(re.compile(r"#/case/CS-1001$"))

    # Two global conversations: the first one moves into the case.
    open_scene(page, server)
    page.evaluate("() => showDiscussAgentTab('codex')")
    page.wait_for_function("document.querySelector('#discussConnection').innerText.startsWith('Live')")
    page.fill('#discussInput', 'Is the opening too slow?')
    page.press('#discussInput', 'Enter')
    wait_for_discuss_answer(page, 'Fake answer')
    page.wait_for_function('() => _discussSnapshot && _discussSnapshot.thread_id')
    moved = page.evaluate('() => _discussSnapshot.thread_id')
    # The answer's words arrive before its turn ends.
    page.wait_for_function("() => !_discussSnapshot.active_turn_id && !_discussSnapshot.active_request_id")
    page.evaluate("() => startDiscussConversation('codex')")
    page.fill('#discussInput', 'Another question')
    page.press('#discussInput', 'Enter')
    page.wait_for_function("(id) => _discussSnapshot && _discussSnapshot.thread_id && _discussSnapshot.thread_id !== id", arg=moved)

    page.locator('#discussHistory').click()
    rows = page.locator('#discussHistoryList .discuss-history-row')
    expect(rows).to_have_count(2)
    row = rows.filter(has_text='Is the opening too slow?')
    row.hover()
    row.get_by_role('button', name='Move to case').click()
    picker = page.get_by_role('dialog', name='Move conversation to a case')
    expect(picker).to_be_visible()
    expect(page.locator('#discussHistoryMenu')).to_be_visible()
    picker.get_by_role('option', name=re.compile('Chapter 1 pacing')).click()
    expect(picker).to_be_hidden()

    # It leaves the global list and is listed under the case.
    expect(rows).to_have_count(1)
    expect(rows).not_to_contain_text('Is the opening too slow?')
    assert moved in (server.root / 'cases' / 'CS-1001.md').read_text(encoding='utf-8')
    page.keyboard.press('Escape')
    page.goto(f"{server.base_url}#/case/CS-1001")
    expect(page.locator('#casePageRoot').get_by_role('group', name='Chats')).to_contain_text('Is the opening too slow?')


def test_history_icons_have_tooltips(page, server):
    open_scene(page, server)
    page.evaluate("() => showDiscussAgentTab('codex')")
    page.wait_for_function("document.querySelector('#discussConnection').innerText.startsWith('Live')")
    page.fill('#discussInput', 'Is the opening too slow?')
    page.press('#discussInput', 'Enter')
    wait_for_discuss_answer(page, 'Fake answer')
    page.locator('#discussHistory').click()
    row = page.locator('#discussHistoryList .discuss-history-row').first
    row.hover()
    tip = page.get_by_role('tooltip')
    for label in ('Rename', 'Move to case', 'Export JSON', 'Archive'):
        row.get_by_role('button', name=label).hover()
        expect(tip).to_have_text(label)
        expect(tip).to_be_visible()
    page.keyboard.press('Escape')
    expect(tip).to_be_hidden()


def test_reply_actions_sit_bottom_right_with_tooltips(page, server):
    open_scene(page, server)
    page.evaluate("() => showDiscussAgentTab('codex')")
    page.wait_for_function("document.querySelector('#discussConnection').innerText.startsWith('Live')")
    page.fill('#discussInput', 'Is the opening too slow?')
    page.press('#discussInput', 'Enter')
    wait_for_discuss_answer(page, 'Fake answer')
    reply = page.locator('#discussLog .chat-message-card.assistant').last
    reply.hover()
    card = reply.bounding_box()
    tip = page.get_by_role('tooltip')
    for label in ('Copy message', 'Fork from here', 'Copy to case'):
        button = reply.get_by_role('button', name=label)
        box = button.bounding_box()
        assert box['y'] + box['height'] > card['y'] + card['height'] - 16, label
        assert box['x'] + box['width'] > card['x'] + card['width'] - 110, label
        button.hover()
        expect(tip).to_be_visible()
    reply.get_by_role('button', name='Fork from here').hover()
    expect(tip).to_have_text('Fork from here')


def test_copy_a_comment_reference(page, server):
    page.context.grant_permissions(['clipboard-read', 'clipboard-write'])
    _open_cases(page, server)
    page.locator('#casesRoot').get_by_role('button', name='New case').click()
    page.keyboard.type('Chapter 1 pacing')
    page.keyboard.press(_submit_key(page))
    case_page = page.locator('#casePageRoot')
    case_page.get_by_label('New comment').fill('Cut the haggling.')
    case_page.get_by_label('New comment').press(_submit_key(page))
    expect(case_page.locator('#case-comment-1')).to_be_visible()
    clip = lambda: page.evaluate('navigator.clipboard.readText()')

    # The icon copies the relative path; the menu offers the other two.
    case_page.get_by_role('button', name='Copy relative path of comment #1').click()
    page.wait_for_function("async () => (await navigator.clipboard.readText()) === 'cases/CS-1001.md#comment-1'")
    case_page.get_by_role('button', name='Copy options for comment #1').click()
    menu = case_page.get_by_role('menu', name='Copy comment #1')
    expect(menu.get_by_role('menuitem')).to_have_text(['Copy relative path', 'Copy absolute path', 'Copy URL'])
    expect(menu.get_by_role('menuitem').first).to_be_focused()
    page.keyboard.press('Escape')
    expect(menu).to_be_hidden()
    expect(case_page.get_by_role('button', name='Copy options for comment #1')).to_be_focused()
    expect(page).to_have_url(re.compile(r"#/case/CS-1001$"))

    case_page.get_by_role('button', name='Copy options for comment #1').click()
    menu.get_by_role('menuitem', name='Copy absolute path').click()
    assert clip() == str((server.root / 'cases' / 'CS-1001.md').resolve()) + '#comment-1' or clip().endswith('/cases/CS-1001.md#comment-1')
    case_page.get_by_role('button', name='Copy options for comment #1').click()
    menu.get_by_role('menuitem', name='Copy URL').click()
    url = clip()
    assert url.endswith('#/case/CS-1001/comment-1')

    # The URL opens the case at that comment.
    page.goto(f"{server.base_url}#/tab/cases")
    page.goto(url)
    expect(case_page.locator('#case-comment-1')).to_be_in_viewport()


def test_my_message_actions_sit_bottom_right(page, server):
    open_scene(page, server)
    page.evaluate("() => showDiscussAgentTab('codex')")
    page.wait_for_function("document.querySelector('#discussConnection').innerText.startsWith('Live')")
    page.fill('#discussInput', 'Is the opening too slow?')
    page.press('#discussInput', 'Enter')
    wait_for_discuss_answer(page, 'Fake answer')
    mine = page.locator('#discussLog .chat-message-card.user').last
    mine.hover()
    card = mine.bounding_box()
    tip = page.get_by_role('tooltip')
    for label in ('Copy message', 'Edit message'):
        button = mine.get_by_role('button', name=label)
        box = button.bounding_box()
        assert box['y'] + box['height'] > card['y'] + card['height'] - 14, label
        button.hover()
        expect(tip).to_be_visible()
    header = mine.locator('.chat-message-header').bounding_box()
    assert header['y'] + header['height'] <= box['y'], 'buttons overlap the header'


def test_mermaid_renders_in_comments_and_the_pinned_case(page, server):
    page.goto(server.base_url)
    page.evaluate("() => localStorage.setItem('proseview_case_pinned', 'CS-1001')")
    _open_cases(page, server)
    page.locator('#casesRoot').get_by_role('button', name='New case').click()
    page.keyboard.type('Tension')
    page.keyboard.press(_submit_key(page))
    case_page = page.locator('#casePageRoot')
    case_page.get_by_label('New comment').fill('Plan:\n\n```mermaid\nflowchart LR\n  A[Now] --> B[Plant goal]\n```')
    case_page.get_by_label('New comment').press(_submit_key(page))
    expect(case_page.locator('.case-comment').get_by_role('img', name='Mermaid diagram')).to_be_visible(timeout=15_000)
    page.evaluate("() => showDiscussAgentTab('codex')")
    expect(page.locator('#casePinHost').get_by_role('img', name='Mermaid diagram')).to_be_visible(timeout=15_000)


def test_the_pinned_case_can_grow_wide(page, server):
    page.set_viewport_size({'width': 1800, 'height': 900})
    page.goto(server.base_url)
    page.evaluate("() => localStorage.setItem('proseview_case_pinned', 'CS-1001')")
    _open_cases(page, server)
    page.locator('#casesRoot').get_by_role('button', name='New case').click()
    page.keyboard.type('Wide')
    page.keyboard.press(_submit_key(page))
    expect(page).to_have_url(re.compile(r"#/case/CS-1001$"))
    open_scene(page, server)
    page.evaluate("() => showDiscussAgentTab('codex')")
    pinned = page.get_by_role('region', name='Pinned case CS-1001')
    expect(pinned).to_be_visible()
    handle = page.locator('#btwResizeHandle')
    box = handle.bounding_box()
    page.mouse.move(box['x'] + 4, box['y'] + 200)
    page.mouse.down()
    page.mouse.move(box['x'] - 600, box['y'] + 200, steps=8)
    page.mouse.up()
    width = page.locator('#btwSplitPane').bounding_box()['width']
    assert width > 600, width
    # The chat keeps a usable width beside it.
    assert page.locator('#discussPanel .discuss-shell').bounding_box()['width'] >= 239


def test_editing_markdown_is_highlighted(page, server):
    _open_cases(page, server)
    page.locator('#casesRoot').get_by_role('button', name='New case').click()
    page.keyboard.type('Highlight')
    page.keyboard.press(_submit_key(page))
    case_page = page.locator('#casePageRoot')
    case_page.get_by_label('New comment').fill('## Plan\n\n- **bold** and `code`')
    case_page.get_by_label('New comment').press(_submit_key(page))
    case_page.get_by_role('button', name='Edit comment #1').click()
    field = case_page.get_by_label('Edit comment #1')
    expect(field).to_be_focused()
    highlight = case_page.locator('#case-comment-1 .case-md-highlight')
    expect(highlight.locator('.md-h')).to_have_text('## Plan')
    expect(highlight.locator('.md-s')).to_have_text('**bold**')
    expect(highlight.locator('.md-c')).to_have_text('`code`')
    # Typing repaints it, and the field and its colours stay lined up.
    page.keyboard.press('End')
    page.keyboard.type(' *now*')
    expect(highlight.locator('.md-e')).to_have_text('*now*')
    a, b = field.bounding_box(), highlight.bounding_box()
    assert (a['x'], a['y'], a['width']) == (b['x'], b['y'], b['width'])


def test_delete_a_comment_next_to_edit(page, server):
    _open_cases(page, server)
    page.locator('#casesRoot').get_by_role('button', name='New case').click()
    page.keyboard.type('Delete me')
    page.keyboard.press(_submit_key(page))
    case_page = page.locator('#casePageRoot')
    for text in ('Keep this one.', 'Remove this one.'):
        case_page.get_by_label('New comment').fill(text)
        case_page.get_by_label('New comment').press(_submit_key(page))
        expect(case_page.locator('.case-comment .case-markdown').filter(has_text=text)).to_have_count(1)
    trash = case_page.get_by_role('button', name='Delete comment #2')
    expect(trash.locator('svg')).to_have_count(1)
    # Escape and Cancel back out, with focus back on the icon.
    trash.click()
    expect(case_page.get_by_role('button', name='Confirm delete comment #2')).to_be_focused()
    page.keyboard.press('Escape')
    expect(trash).to_be_focused()
    trash.click()
    case_page.locator('#case-comment-2').get_by_role('button', name='Cancel').click()
    expect(trash).to_be_visible()
    # Confirm deletes it.
    trash.click()
    case_page.get_by_role('button', name='Confirm delete comment #2').click()
    expect(case_page.locator('.case-comment')).to_have_count(1)
    expect(case_page).to_contain_text('Keep this one.')
    assert 'Remove this one.' not in (server.root / 'cases' / 'CS-1001.md').read_text(encoding='utf-8')


def test_clicking_outside_a_comment_leaves_edit_mode(page, server):
    _open_cases(page, server)
    page.locator('#casesRoot').get_by_role('button', name='New case').click()
    page.keyboard.type('Outside')
    page.keyboard.press(_submit_key(page))
    case_page = page.locator('#casePageRoot')
    case_page.get_by_label('New comment').fill('First draft.')
    case_page.get_by_label('New comment').press(_submit_key(page))
    title = case_page.locator('.case-title')

    # Unchanged: it just closes.
    case_page.get_by_role('button', name='Edit comment #1').click()
    expect(case_page.get_by_role('textbox', name='Edit comment #1')).to_be_visible()
    title.click()
    expect(case_page.get_by_role('textbox', name='Edit comment #1')).to_have_count(0)

    # Changed: it is saved, not lost.
    case_page.get_by_role('button', name='Edit comment #1').click()
    case_page.get_by_role('textbox', name='Edit comment #1').fill('Second draft.')
    title.click()
    expect(case_page.get_by_role('textbox', name='Edit comment #1')).to_have_count(0)
    expect(case_page.locator('#case-comment-1 .case-markdown')).to_have_text('Second draft.')
    assert 'Second draft.' in (server.root / 'cases' / 'CS-1001.md').read_text(encoding='utf-8')

    # Clicks inside the comment keep it open.
    case_page.get_by_role('button', name='Edit comment #1').click()
    case_page.locator('#case-comment-1 .case-comment-meta').click()
    expect(case_page.get_by_role('textbox', name='Edit comment #1')).to_be_visible()


def test_a_case_can_cover_scenes_chapters_or_the_whole_book(page, server):
    _open_cases(page, server)
    page.locator('#casesRoot').get_by_role('button', name='New case').click()
    page.keyboard.type('Scope')
    page.keyboard.press(_submit_key(page))
    case_page = page.locator('#casePageRoot')
    case_page.get_by_role('button', name='+ Link scenes, chapters or book').click()
    picker = case_page.get_by_role('dialog', name='Link scenes, chapters or the book')
    # Two scenes in a row: the picker stays open.
    picker.get_by_role('option').filter(has_text='ch02').first.click()
    picker.get_by_role('option').filter(has_text='ch03').first.click()
    covers = case_page.get_by_role('group', name='Covers')
    expect(covers.locator('.case-chip')).to_have_count(2)
    # A chapter takes in its scenes already linked.
    case_page.get_by_label('Find a scene or chapter').fill('ch02')
    picker.locator('.case-picker-item.is-chapter').first.click()
    expect(covers.locator('.case-chip')).to_have_count(2)
    expect(covers.locator('.case-scope-chapter')).to_have_count(1)
    raw = (server.root / 'cases' / 'CS-1001.md').read_text(encoding='utf-8')
    assert '- ch02/' in raw
    # The whole book takes in everything.
    case_page.get_by_label('Find a scene or chapter').fill('book')
    picker.get_by_role('option', name=re.compile('Whole book')).click()
    expect(covers.locator('.case-chip')).to_have_count(1)
    expect(covers).to_contain_text('Whole book')
    assert "- '*'" in (server.root / 'cases' / 'CS-1001.md').read_text(encoding='utf-8')
    page.keyboard.press('Escape')
    expect(picker).to_have_count(0)


def test_new_case_for_a_chapter_from_the_file_tree(page, server):
    page.goto(f"{server.base_url}#/tab/overview", wait_until="load")
    folder = page.locator('#sidebarTree [data-path$="ch01"]').first
    folder.dispatch_event('contextmenu', {'clientX': 120, 'clientY': 120})
    page.get_by_role('menuitem', name='New case for this chapter').click()
    form = page.locator('#caseCreate')
    expect(form.get_by_role('group', name='Covers')).to_contain_text('Chapter 1')


def test_cases_for_the_open_scene_from_the_toolbar(page, server):
    from proseview import cases as case_store
    page.goto(server.base_url, wait_until="load")
    scene = page.evaluate('() => paths[0]')
    chapter = scene.rsplit('/', 1)[0] + '/'
    other = page.evaluate('(c) => paths.find(p => !p.startsWith(c))', chapter)
    def make(title, scenes):
        case_store.create_case(server.root, {'title': title, 'scenes': scenes})
    make('Direct', [scene])
    make('Whole chapter', [chapter])
    make('Everything', ['*'])
    make('Elsewhere', [other])
    open_scene(page, server)
    button = page.locator('#sceneCasesBtn')
    expect(button).to_be_visible()
    expect(page.locator('#sceneCasesBadge')).to_have_count(0)
    expect(button).to_have_attribute('aria-label', '3 cases for this scene')
    button.click()
    menu = page.get_by_role('dialog', name='Cases for this scene')
    expect(page.get_by_label('Find a case')).to_be_focused()
    expect(menu.locator('.scene-cases-item')).to_have_count(3)
    expect(menu).not_to_contain_text('Elsewhere')
    expect(menu.locator('.scene-cases-item').filter(has_text='Everything')).to_contain_text('Whole book')
    page.keyboard.type('chapter')
    expect(menu.locator('.scene-cases-item')).to_have_count(1)
    page.keyboard.press('Escape')
    expect(menu).to_be_hidden()
    expect(button).to_be_focused()
    button.click()
    page.keyboard.type('Direct')
    page.keyboard.press('Enter')
    expect(page).to_have_url(re.compile(r"#/case/CS-1001$"))
    expect(page.locator('#sceneModal')).to_be_hidden()


def test_deleting_in_the_pinned_case_or_the_page_shows_in_the_other(page, server):
    page.set_viewport_size({'width': 1600, 'height': 900})
    _open_cases(page, server)
    page.locator('#casesRoot').get_by_role('button', name='New case').click()
    page.keyboard.type('Both views')
    page.keyboard.press(_submit_key(page))
    case_page = page.locator('#casePageRoot')
    for text in ('One.', 'Two.', 'Three.'):
        case_page.get_by_label('New comment').fill(text)
        case_page.get_by_label('New comment').press(_submit_key(page))
        expect(case_page.locator('.case-comment .case-markdown').filter(has_text=text)).to_have_count(1)
    case_page.get_by_role('button', name='Pin', exact=True).click()
    pinned = page.get_by_role('region', name='Pinned case CS-1001')
    expect(pinned.locator('.case-comment')).to_have_count(3)
    # From the pinned case: the page follows.
    pinned.get_by_role('button', name='Delete comment #3').click()
    pinned.get_by_role('button', name='Confirm delete comment #3').click()
    expect(case_page.locator('.case-comment')).to_have_count(2)
    # From the page: the pinned case follows.
    case_page.get_by_role('button', name='Delete comment #2').click()
    case_page.get_by_role('button', name='Confirm delete comment #2').click()
    expect(pinned.locator('.case-comment')).to_have_count(1)
    # Deleting the case itself unpins it and leaves the page.
    pinned.locator('.case-delete-btn').click()
    pinned.locator('.case-delete-btn').click()
    expect(page.get_by_role('region', name='Pinned case CS-1001')).to_have_count(0)
    expect(page).to_have_url(re.compile(r"#/tab/cases$"))


def test_a_delete_in_another_window_shows_here(page, server):
    page.set_viewport_size({'width': 1600, 'height': 900})
    _open_cases(page, server)
    page.locator('#casesRoot').get_by_role('button', name='New case').click()
    page.keyboard.type('Two windows')
    page.keyboard.press(_submit_key(page))
    case_page = page.locator('#casePageRoot')
    for text in ('One.', 'Two.'):
        case_page.get_by_label('New comment').fill(text)
        case_page.get_by_label('New comment').press(_submit_key(page))
        expect(case_page.locator('.case-comment .case-markdown').filter(has_text=text)).to_have_count(1)
    other = page.context.new_page()
    other.goto(f"{server.base_url}#/case/CS-1001", wait_until='load')
    other_case = other.locator('#casePageRoot')
    other_case.get_by_role('button', name='Delete comment #2').click()
    other_case.get_by_role('button', name='Confirm delete comment #2').click()
    expect(case_page.locator('.case-comment')).to_have_count(1, timeout=10_000)
    other_case.locator('.case-delete-btn').click()
    other_case.locator('.case-delete-btn').click()
    expect(page).to_have_url(re.compile(r"#/tab/cases$"), timeout=10_000)
    other.close()
