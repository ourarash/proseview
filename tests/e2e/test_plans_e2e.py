"""The Plans tab, a plan's own page, and keeping an agent reply in a plan."""
import re

import pytest

pytest.importorskip('playwright.sync_api')
from playwright.sync_api import expect

from proseview import plans

from .test_browser_e2e import open_scene, wait_for_discuss_answer

pytestmark = pytest.mark.e2e_browser


def _open_plans(page, server):
    page.goto(f"{server.base_url}#/tab/tasks", wait_until="load")
    # Plans opens from the activity bar; Tasks keeps only TODOs and notes.
    expect(page.locator('#tab-tasks')).not_to_contain_text('New plan')
    page.locator('#activityBar [data-tab="plans"]').click()
    expect(page).to_have_url(re.compile(r"#/tab/plans$"))
    page.wait_for_selector('#plansRoot .plan-toolbar', state='attached')


def _submit_key(page):
    return 'Meta+Enter' if page.evaluate('navigator.platform').startswith('Mac') else 'Control+Enter'


def test_add_edit_and_detach_subplans(page, server):
    parent = plans.create_plan(server.root, {'title': 'Plant the tarts before the trial'})
    existing = plans.create_plan(server.root, {'title': 'Check when the tarts were baked', 'type': 'research'})
    plans.save_plan(server.root, {'number': existing['number'], 'hash': existing['hash'], 'status': 'closed'})
    other = plans.create_plan(server.root, {'title': 'Another parent'})
    plans.create_plan(server.root, {'title': 'Already linked', 'parent': other['number']})

    page.goto(f"{server.base_url}#/plan/{parent['number']}")
    root = page.locator('#planPageRoot')
    card = root.get_by_role('region', name='Subplans')
    expect(card).to_contain_text('No subplans yet.')
    add = card.get_by_role('button', name='Add existing plan')
    add.click()
    picker = page.get_by_role('dialog', name='Add an existing subplan')
    choice = picker.get_by_role('option')
    expect(choice).to_have_count(1)
    expect(choice).to_contain_text(existing['title'])
    page.keyboard.press('Escape')
    expect(add).to_be_focused()
    add.click()
    choice.click()
    expect(add).to_be_focused()
    expect(card).to_contain_text('1 of 1 closed')
    expect(root.get_by_label('Plan status')).to_have_value('open')

    status = card.locator('[data-plan-control="status"]')
    status.click()
    card.get_by_role('option', name='Open').click()
    expect(card).to_contain_text('0 of 1 closed')
    expect(status).to_be_focused()

    card.get_by_role('button', name='+ New subplan').click()
    form = page.locator('#planCreate')
    expect(form).to_contain_text(parent['title'])
    form.get_by_role('button', name='← Parent plan').click()
    expect(card).to_be_visible()
    card.get_by_role('button', name='+ New subplan').click()
    form.get_by_role('textbox', name='Title', exact=True).fill('Show the tarts on the table')
    form.get_by_role('button', name='Create plan').click()
    child_of = root.get_by_role('group', name='Child of')
    expect(child_of).to_contain_text(parent['title'])
    expect(card).to_have_count(0)
    child_of.get_by_role('link').click()
    expect(card).to_contain_text('0 of 2 closed')
    card.get_by_role('link', name=existing['title']).click()
    child_of.get_by_role('button', name='Detach from parent').click()
    expect(child_of.get_by_role('button', name='+ Add parent')).to_be_visible()
    expect(card).to_contain_text('No subplans yet.')
    assert 'parent' not in plans.get_plan(server.root, existing['number'])
    root.get_by_role('button', name=f"Undo unlink {parent['title']}").click()
    expect(child_of).to_contain_text(parent['title'])
    expect(card).to_have_count(0)
    assert plans.get_plan(server.root, existing['number'])['parent'] == parent['number']


def test_pick_a_parent_from_the_child_plan(page, server):
    child = plans.create_plan(server.root, {'title': 'Show the tray of tarts'})
    parent = plans.create_plan(server.root, {'title': 'Plant the tarts before the trial'})
    plans.save_plan(server.root, {'number': parent['number'], 'hash': parent['hash'], 'status': 'closed'})
    plans.create_plan(server.root, {'title': 'Already a subplan', 'parent': parent['number']})
    other = plans.create_plan(server.root, {'title': 'Check the trial evidence'})

    page.goto(f"{server.base_url}#/plan/{child['number']}")
    root = page.locator('#planPageRoot')
    child_of = root.get_by_role('group', name='Child of')
    add = child_of.get_by_role('button', name='+ Add parent')
    draft = root.get_by_label('New comment')
    draft.fill('Leave this draft alone.')
    add.click()
    picker = page.get_by_role('dialog', name='Add a parent plan')
    expect(picker.get_by_role('option')).to_have_count(2)
    expect(picker.get_by_role('option', name=re.compile(other['title']))).to_be_visible()
    page.keyboard.press('Escape')
    expect(add).to_be_focused()
    add.click()
    root.get_by_role('heading', name=child['title']).click()
    expect(picker).to_have_count(0)
    add.click()
    search = picker.get_by_role('searchbox', name='Find a parent plan')
    search.fill(parent['number'])
    expect(picker.get_by_role('option')).to_have_count(1)
    search.press('ArrowDown')
    page.keyboard.press('Enter')
    parent_link = child_of.get_by_role('link', name=re.compile(parent['title']))
    expect(parent_link).to_be_focused()
    expect(picker).to_have_count(0)
    expect(draft).to_have_value('Leave this draft alone.')
    assert plans.get_plan(server.root, child['number'])['parent'] == parent['number']

    root.get_by_role('button', name='Add comment').click()
    expect(root.locator('.plan-comment')).to_contain_text('Leave this draft alone.')
    parent_link.click()
    expect(root.get_by_role('region', name='Subplans')).to_contain_text(child['title'])
    expect(root.get_by_role('button', name='+ Add parent')).to_have_count(0)


def test_subplan_filters_orphans_and_invalid_links(page, server):
    parent = plans.create_plan(server.root, {'title': 'Plan the trial'})
    parent = plans.save_plan(server.root, {'number': parent['number'], 'hash': parent['hash'], 'status': 'closed'})
    opened = plans.create_plan(server.root, {'title': 'Show the tarts', 'parent': parent['number']})
    closed = plans.create_plan(server.root, {'title': 'Check the timing', 'parent': parent['number']})
    plans.save_plan(server.root, {'number': closed['number'], 'hash': closed['hash'], 'status': 'closed'})
    extra = plans.create_plan(server.root, {'title': 'An external second level'})
    extra_path = server.root / extra['path']
    raw = extra_path.read_text().replace('status: open\n', f"status: open\nparent: {opened['number']}\n")
    extra_path.write_text(raw)

    _open_plans(page, server)
    root = page.locator('#plansRoot')
    rows = root.locator('.plan-list-row')
    parent_row = rows.filter(has_text=parent['title'])
    child_row = rows.filter(has_text=opened['title'])
    invalid_row = rows.filter(has_text=extra['title'])
    expect(rows).to_have_count(4)
    expect(parent_row).to_contain_text('2 subplans · 1 closed')
    expect(child_row).to_have_class(re.compile(r'\bis-subplan\b'))
    expect(invalid_row).to_contain_text('invalid nesting')
    expect(invalid_row).not_to_have_class(re.compile(r'\bis-subplan\b'))
    assert extra_path.read_text() == raw

    root.get_by_role('button', name='Open 2').click()
    expect(rows).to_have_count(3)
    expect(parent_row).to_have_class(re.compile(r'\bis-parent-context\b'))
    expect(parent_row).to_contain_text('2 subplans · 1 closed')
    root.get_by_role('searchbox', name='Search plans').fill('Show the tarts')
    expect(rows).to_have_count(2)
    expect(rows.nth(0)).to_contain_text(parent['title'])
    expect(rows.nth(1)).to_contain_text(opened['title'])

    child_row.get_by_role('link', name=opened['title']).click()
    child_of = page.locator('#planPageRoot').get_by_role('group', name='Child of')
    expect(child_of).to_contain_text(parent['title'])
    moved = plans.delete_plan(server.root, {'number': parent['number'], 'hash': parent['hash']})
    expect(child_of).to_contain_text(f"{parent['number']} · missing", timeout=10_000)
    page.locator('#planPageRoot').get_by_role('button', name='← Plans').click()
    expect(child_row).to_contain_text(f"Child of {parent['number']} (missing)")
    (server.root / moved['trash_path']).rename(server.root / parent['path'])
    expect(child_row).to_have_class(re.compile(r'\bis-subplan\b'), timeout=10_000)
    assert plans.get_plan(server.root, opened['number'])['parent'] == parent['number']


def test_subplan_disk_updates_keep_plan_drafts(page, server):
    parent = plans.create_plan(server.root, {'title': 'The Queen’s table'})
    child = plans.create_plan(server.root, {'title': 'Add the tray of tarts'})
    path = server.root / child['path']
    page.goto(f"{server.base_url}#/plan/{parent['number']}")
    root = page.locator('#planPageRoot')
    card = root.get_by_role('region', name='Subplans')
    expect(card).to_contain_text('No subplans yet.')

    composer = root.get_by_role('textbox', name='New comment')
    composer.fill('A comment in progress')
    path.write_text(path.read_text().replace('status: open\n', f"status: open\nparent: {parent['number']}\n"))
    expect(card).to_contain_text(child['title'], timeout=10_000)
    expect(composer).to_have_value('A comment in progress')
    expect(composer).to_be_focused()
    root.get_by_role('button', name='Add comment').click()
    expect(root.locator('.plan-comment')).to_contain_text('A comment in progress')

    root.get_by_role('button', name='Edit plan description').click()
    description = root.locator('#planNotes textarea')
    description.fill('Description draft')
    path.write_text(path.read_text().replace('status: open\n', 'status: closed\n'))
    expect(card).to_contain_text('1 of 1 closed', timeout=10_000)
    expect(description).to_have_value('Description draft')
    expect(description).to_be_focused()
    description.press(_submit_key(page))
    expect(root.locator('.plan-description')).to_contain_text('Description draft')


def test_create_work_on_and_close_a_plan(page, server):
    _open_plans(page, server)
    root = page.locator('#plansRoot')
    expect(root).to_contain_text('No plans yet')
    # Nothing to search or sort yet.
    expect(root.locator('.plan-toolbar')).to_be_hidden()

    # New plan is its own page; Escape goes back to the list.
    root.get_by_role('button', name='New plan').click()
    expect(root.get_by_role('heading', name='New plan')).to_be_visible()
    expect(page.locator('#activityBar')).to_be_visible()
    expect(page.locator('#exportOpenBtn')).to_be_hidden()
    page.keyboard.type('Chapter 1 pacing')
    page.keyboard.press('Escape')
    expect(root.locator('#planCreate')).to_have_count(0)
    expect(page.locator('#activityBar')).to_be_visible()
    root.get_by_role('button', name='New plan').click()
    expect(root.get_by_label('Title', exact=True)).to_have_value('')
    page.keyboard.type('Chapter 1 pacing')
    root.get_by_label('Description').fill('The middle drags.')
    root.locator('#planCreate select[name=priority]').select_option('P0')
    page.keyboard.press(_submit_key(page))

    # The new plan opens on a page of its own, with its own link.
    expect(page).to_have_url(re.compile(r"#/plan/PL-1001$"))
    list_root, root = root, page.locator('#planPageRoot')
    expect(page.locator('#tab-plans')).to_be_hidden()
    # The book's own buttons step aside on a plan page; the activity bar stays.
    expect(page.locator('#activityBar')).to_be_visible()
    expect(page.locator('#bookOpenBtn')).to_be_hidden()
    expect(page.locator('#exportOpenBtn')).to_be_hidden()
    ticket = root.locator('.plan-ticket')
    expect(ticket.locator('.plan-breadcrumb')).to_contain_text('PL-1001')
    expect(ticket.get_by_role('heading', level=1)).to_have_text('Chapter 1 pacing')
    expect(ticket.get_by_label('Plan priority')).to_have_value('P0')
    expect(ticket.locator('.plan-description')).to_contain_text('The middle drags.')

    composer = root.get_by_label('New comment')
    composer.fill('Cut the second **haggling** exchange.')
    root.get_by_role('button', name='Add comment').click()
    expect(root.locator('.plan-comment')).to_contain_text('Cut the second haggling exchange.')
    expect(root.get_by_role('region', name='Comments').locator('.plan-count-pill')).to_have_text('1')
    expect(root.get_by_label('New comment')).to_be_focused()

    # Edit, then delete asks inline first.
    comment = root.locator('.plan-comment').first
    comment.get_by_role('button', name='Edit comment #1').click()
    editor = comment.get_by_label('Edit comment #1')
    expect(editor).to_be_focused()
    editor.fill('Cut both haggling exchanges.')
    page.keyboard.press(_submit_key(page))
    expect(root.locator('.plan-comment')).to_contain_text('Cut both haggling exchanges.')
    comment.get_by_role('button', name='Edit comment #1').click()
    comment.get_by_role('button', name='Delete').click()
    expect(comment.get_by_role('button', name='Confirm delete')).to_be_visible()
    comment.get_by_role('button', name='Cancel', exact=True).click()
    expect(root.locator('.plan-comment')).to_have_count(1)

    # Rename from the pencil; status closes the plan.
    root.get_by_role('button', name='Edit plan title').click()
    title = root.get_by_label('Plan title')
    title.fill('Chapter 1 middle')
    page.keyboard.press('Enter')
    expect(ticket.get_by_role('heading', level=1)).to_have_text('Chapter 1 middle')
    root.get_by_label('Plan status').select_option('closed')
    expect(root.locator('#planMetadataStatus')).to_have_text('Saved')

    raw = (server.root / 'plans' / 'PL-1001.md').read_text(encoding='utf-8')
    assert 'status: closed' in raw and 'priority: P0' in raw
    assert '\n# Chapter 1 middle\n' in raw and 'Cut both haggling exchanges.' in raw

    # A refresh stays on the plan; Back returns to the dashboard.
    page.reload(wait_until='load')
    expect(ticket.get_by_role('heading', level=1)).to_have_text('Chapter 1 middle')
    page.go_back()
    expect(page).to_have_url(re.compile(r"#/tab/plans$"))
    expect(page.locator('#activityBar')).to_be_visible()
    expect(page.locator('#bookOpenBtn')).to_be_visible()
    page.go_forward()
    expect(ticket.get_by_role('heading', level=1)).to_have_text('Chapter 1 middle')

    # The list: status pills count and filter; search reads comments.
    root.get_by_role('button', name='← Plans').click()
    root = list_root
    rows = root.locator('.plan-list-row')
    expect(rows).to_have_count(1)
    root.get_by_role('button', name='Open 0').click()
    expect(root).to_contain_text('No plans match these filters.')
    root.get_by_role('button', name='All statuses 1').click()
    root.get_by_label('Search plans').fill('haggling')
    expect(rows).to_have_count(1)
    root.get_by_label('Search plans').fill('nothing like this')
    expect(rows).to_have_count(0)

    # Delete asks inline first, then moves the file to Proseview's trash.
    root.get_by_label('Search plans').fill('')
    root.get_by_role('link', name='Open PL-1001').click()
    plan_page = page.locator('#planPageRoot')
    delete = plan_page.get_by_role('button', name='Delete', exact=True)
    delete.click()
    confirm = plan_page.get_by_role('button', name='Confirm delete')
    expect(confirm).to_be_focused()
    page.keyboard.press('Escape')
    expect(delete).to_be_visible()
    delete.click()
    confirm.click()
    expect(page).to_have_url(re.compile(r"#/tab/plans$"))
    expect(root).to_contain_text('No plans yet')
    assert not (server.root / 'plans' / 'PL-1001.md').exists()
    assert list((server.root / '.proseview' / 'trash').glob('*/plans/PL-1001.md'))


def test_copy_an_agent_reply_to_a_new_plan(page, server):
    open_scene(page, server)
    page.evaluate("(agent) => showDiscussAgentTab(agent)", 'codex')
    page.wait_for_function("document.querySelector('#discussConnection').innerText.startsWith('Live')")
    page.fill('#discussInput', 'How is the pacing?')
    page.press('#discussInput', 'Enter')
    wait_for_discuss_answer(page, 'Fake answer')

    reply = page.locator('.discuss-message.assistant').first
    reply.hover()
    reply.get_by_role('button', name='Copy to plan').click()
    picker = page.get_by_role('dialog', name='Copy reply to a plan')
    expect(picker).to_be_visible()
    page.keyboard.press('Escape')
    expect(picker).to_have_count(0)

    reply.hover()
    reply.get_by_role('button', name='Copy to plan').click()
    picker.get_by_label('Find an open plan').fill('Pacing notes')
    picker.get_by_role('option', name='New plan: Pacing notes').click()
    expect(picker).to_have_count(0)

    # The picker closes as the plan is being written.
    plan = server.root / 'plans' / 'PL-1001.md'
    for _ in range(100):
        if plan.exists() and 'Fake answer' in plan.read_text(encoding='utf-8'):
            break
        page.wait_for_timeout(50)
    raw = plan.read_text(encoding='utf-8')
    assert 'title: Pacing notes' in raw
    assert 'author=agent' in raw and 'agent=codex' in raw and 'Fake answer' in raw

    # The reply's conversation is now one of the plan's chats, and opens from there.
    original = page.evaluate('() => _discussSnapshot.thread_id')
    page.locator('#discussFork').click()
    page.wait_for_function('(id) => _discussSnapshot && _discussSnapshot.thread_id !== id', arg=original)
    _open_plans(page, server)
    # The plan number is a link to the plan's own page.
    number = page.locator('#plansRoot .plan-list-row', has_text='Pacing notes').get_by_role('link', name='Open PL-1001')
    expect(number).to_have_attribute('href', '#/plan/PL-1001')
    number.click()
    chat = page.locator('#planPageRoot').get_by_role('group', name='Conversations').get_by_role('button', name='Codex How is the pacing?')
    expect(chat).to_be_visible()
    chat.click()
    page.wait_for_function('(id) => _discussSnapshot && _discussSnapshot.thread_id === id', arg=original)

    # The small unlink control removes the plan reference, not the conversation.
    plan_page = page.locator('#planPageRoot')
    plan_page.get_by_role('button', name='Unlink How is the pacing?').click()
    expect(plan_page.get_by_role('group', name='Conversations')).to_have_count(0)
    page.wait_for_function('(id) => _discussSnapshot && _discussSnapshot.thread_id === id', arg=original)
    from proseview import plans as plan_store
    assert plan_store.get_plan(server.root, 'PL-1001')['threads'] == []
    plan_page.get_by_role('button', name='Undo unlink How is the pacing?').click()
    expect(chat).to_be_visible()
    assert plan_store.get_plan(server.root, 'PL-1001')['threads'][0]['thread_id'] == original


def test_new_plan_for_a_scene_from_the_file_tree_and_scene_tools(page, server):
    page.goto(f"{server.base_url}#/tab/overview", wait_until="load")
    row = page.locator('#sidebarTree [data-scene-path]').first
    scene = row.get_attribute('data-scene-path')
    row.dispatch_event('contextmenu', {'clientX': 120, 'clientY': 120})
    page.get_by_role('menuitem', name='New plan for this scene').click()
    # The quick pop-up, with the scene linked: an idea by default, a
    # revision here, the first line as its title.
    quick = page.get_by_role('dialog', name='New plan')
    expect(quick).to_be_visible()
    expect(page).to_have_url(re.compile(r"#/tab/overview$"))
    quick.get_by_role('button', name='Revision').click()
    quick.get_by_label('Plan text').fill('Opening drags\nCut the second paragraph.')
    quick.get_by_role('button', name='Create plan').click()
    expect(quick).to_have_count(0)
    raw = (server.root / 'plans' / 'PL-1001.md').read_text(encoding='utf-8')
    assert scene in raw and 'title: Opening drags' in raw and 'type: revision' in raw
    assert 'Cut the second paragraph.' in raw

    # From an open scene, Scene tools has the same action, and More details
    # opens the full New plan page with what was typed.
    open_scene(page, server)
    current = page.evaluate('() => paths[curIdx]')
    page.locator('#sceneMoreBtn').click()
    page.locator('#modalNewPlanBtn').click()
    quick = page.get_by_role('dialog', name='New plan')
    quick.get_by_label('Plan text').fill('Another idea')
    quick.get_by_role('button', name='More details').click()
    expect(page).to_have_url(re.compile(r"#/tab/plans$"))
    expect(page.locator('#sceneModal')).to_be_hidden()
    form = page.locator('#planCreate')
    expect(form.get_by_label('Unlink ' + current)).to_be_visible()
    expect(form.get_by_label('Title', exact=True)).to_have_value('Another idea')
    expect(form.get_by_label('Plan type')).to_have_value('idea')


def test_quick_plan_adds_an_idea_or_a_comment_to_a_plan(page, server):
    from proseview import plans as plan_store
    plan_store.create_plan(server.root, {"title": "Courtroom payoffs"})
    _open_plans(page, server)
    # Jot an idea: Enter saves it and the box stays ready.
    jot = page.get_by_label('Jot an idea')
    jot.fill('The Hatter met the Queen before')
    jot.press('Enter')
    row = page.locator('.plan-list-row[data-number="PL-1002"]')
    expect(row).to_have_attribute('data-type', 'idea')
    expect(jot).to_have_value('')
    expect(jot).to_be_focused()
    page.locator('.plan-type-pills').get_by_role('button', name=re.compile('^Ideas')).click()
    expect(page.locator('.plan-list-row')).to_have_count(1)
    row.get_by_role('button', name='Make it a revision').click()
    expect(page.locator('.plan-list-row')).to_have_count(0)
    assert plan_store.get_plan(server.root, 'PL-1002')['type'] == 'revision'

    # ⌘⇧P from anywhere; Add to a plan finds it with the dashboard's search.
    page.keyboard.press('Meta+Shift+P' if page.evaluate('navigator.platform').startswith('Mac') else 'Control+Shift+P')
    quick = page.locator('.plan-quick')
    quick.get_by_role('button', name='Add to a plan').click()
    expect(quick).to_have_attribute('aria-label', 'Add to a plan')
    page.get_by_label('Search plans').last.fill('court pay')
    expect(quick.locator('.plan-quick-item')).to_have_count(1)
    quick.get_by_label('Comment').fill('Use the key here.')
    page.keyboard.press(_submit_key(page))
    expect(quick).to_have_count(0)
    comments = plan_store.get_plan(server.root, 'PL-1001')['comments']
    assert comments and comments[-1]['body'] == 'Use the key here.'

    # Escape closes it and keeps what was typed for next time.
    page.keyboard.press('Meta+Shift+P' if page.evaluate('navigator.platform').startswith('Mac') else 'Control+Shift+P')
    quick = page.locator('.plan-quick')
    page.locator('.plan-quick-text').fill('half a thought')
    page.keyboard.press('Escape')
    expect(quick).to_have_count(0)
    page.keyboard.press('Meta+Shift+P' if page.evaluate('navigator.platform').startswith('Mac') else 'Control+Shift+P')
    expect(page.locator('.plan-quick-text')).to_have_value('half a thought')


def test_plan_chat_and_the_plan_global_switch(page, server):
    _open_plans(page, server)
    page.locator('#plansRoot').get_by_role('button', name='New plan').click()
    page.keyboard.type('Chapter 1 pacing')
    page.keyboard.press(_submit_key(page))
    expect(page).to_have_url(re.compile(r"#/plan/PL-1001$"))
    plan_page = page.locator('#planPageRoot')

    # A global conversation first, as anyone without plans would have.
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

    # Plan chat starts the plan's own conversation, which joins the plan.
    plan_page.get_by_role('button', name='Plan chat').click()
    expect(switch.get_by_role('button', name='Plan PL-1001')).to_have_attribute('aria-pressed', 'true')
    page.wait_for_function("(id) => _discussSnapshot && _discussSnapshot.thread_id !== id", arg=global_thread)
    expect(page.locator('#discussInput')).to_have_value('@plans/PL-1001.md ')
    page.locator('#discussInput').press('End')
    page.keyboard.type('Where does chapter 1 drag?')
    page.press('#discussInput', 'Enter')
    wait_for_discuss_answer(page, 'Fake answer')
    page.wait_for_function('() => _discussSnapshot && _discussSnapshot.thread_id')
    plan_thread = page.evaluate('() => _discussSnapshot.thread_id')
    assert plan_thread != global_thread
    expect(plan_page.get_by_role('group', name='Conversations')).to_contain_text('Where does chapter 1 drag?')
    expect(plan_page.get_by_role('group', name='Conversations')).not_to_contain_text('@plans')
    raw = (server.root / 'plans' / 'PL-1001.md').read_text(encoding='utf-8')
    assert plan_thread in raw and global_thread not in raw

    # In the plan's scope, History lists only its conversations.
    page.locator('#discussHistory').click()
    expect(page.locator('#discussHistoryList .discuss-history-open')).to_have_count(1)
    page.keyboard.press('Escape')

    # Global goes back to the conversation that was open before.
    switch.get_by_role('button', name='Global').click()
    page.wait_for_function("(id) => _discussSnapshot && _discussSnapshot.thread_id === id", arg=global_thread)
    expect(switch.get_by_role('button', name='Global')).to_have_attribute('aria-pressed', 'true')
    switch.get_by_role('button', name='Plan PL-1001').click()
    page.wait_for_function("(id) => _discussSnapshot && _discussSnapshot.thread_id === id", arg=plan_thread)

    # Opening a saved conversation from a blank plan chat does not file it here.
    page.evaluate("() => startDiscussConversation('codex')")
    page.wait_for_function('() => _discussSnapshot && !_discussSnapshot.thread_id')
    page.evaluate("(id) => openPlanThread('codex', id)", global_thread)
    page.wait_for_function("(id) => _discussSnapshot && _discussSnapshot.thread_id === id", arg=global_thread)
    page.wait_for_timeout(500)
    assert global_thread not in (server.root / 'plans' / 'PL-1001.md').read_text(encoding='utf-8')

    # Off the plan page the switch goes away and the chat is the usual one.
    plan_page.get_by_role('button', name='← Plans').click()
    expect(switch).to_be_hidden()


def test_plan_global_chat_opens_saved_group_conversations(page, server):
    plan = plans.create_plan(server.root, {'title': 'Chapter 1 pacing'})
    for id_, scene, question in [
        ('opening-group', 'ch01/01-opening.md', 'Check the opening.'),
        ('walk-group', 'ch01/02-walk.md', 'Check the walk.'),
    ]:
        turns = [{'role': 'user', 'text': question}]
        if id_ == 'opening-group':
            turns.extend([
                {'role': 'critic', 'seat': 1, 'agent': 'codex', 'model': 'test-model', 'text': 'Cut the first paragraph.'},
                {'role': 'critic', 'seat': 2, 'agent': 'claude', 'text': 'Keep the rabbit reveal.'},
            ])
        saved = server.post_json('/api/discuss/group-history', {'action': 'save', 'session': {
            'id': id_, 'scene': scene, 'title': question, 'turns': turns,
        }})
        assert saved.json()['ok']

    page.set_viewport_size({'width': 1280, 'height': 900})
    page.add_init_script("localStorage.setItem('proseview-theme', 'graphite-dark')")
    page.goto(f"{server.base_url}#/plan/{plan['number']}")
    page.get_by_role('heading', name=plan['title']).wait_for()
    files = page.locator('#activityFilesBtn')
    if files.get_attribute('aria-pressed') != 'true':
        files.click()
    page.locator('#dashboardAgentBtn').click()
    expect(files).to_have_attribute('aria-pressed', 'true')
    switch = page.get_by_role('group', name='Conversation scope')
    global_scope = switch.get_by_role('button', name='Global')
    plan_scope = switch.get_by_role('button', name=f"Plan {plan['number']}")
    group_tab = page.get_by_role('tab', name='Group', exact=True)
    group_pane = page.get_by_role('tabpanel', name='Group', exact=True)
    expect(global_scope).to_have_attribute('aria-pressed', 'true')
    expect(group_tab).to_be_visible()
    group_tab.press('Enter')
    expect(global_scope).to_have_attribute('aria-pressed', 'true')
    expect(group_pane.locator('.is-user')).to_contain_text('Check the walk.')
    group_pane.get_by_role('button', name='History', exact=True).click()
    history = group_pane.locator('.group-history-open')
    expect(history).to_have_count(2)
    history.filter(has_text='Check the opening.').click()
    expect(group_pane.locator('.is-user')).to_contain_text('Check the opening.')

    page.set_viewport_size({'width': 1120, 'height': 900})
    reply = group_pane.locator('.chat-message-card.assistant').first
    reply.hover()
    for label in ('Copy message', 'Fork from here', 'Copy to plan'):
        icon = reply.get_by_role('button', name=label)
        expect(icon).to_be_in_viewport()
        assert icon.bounding_box()['y'] > reply.bounding_box()['y'] + reply.bounding_box()['height'] - 36
    copy_to_plan = reply.get_by_role('button', name='Copy to plan')
    copy_to_plan.press('Enter')
    picker = page.get_by_role('dialog', name='Copy reply to a plan')
    expect(picker).to_be_visible()
    page.keyboard.press('Escape')
    expect(copy_to_plan).to_be_focused()
    copy_to_plan.click()
    with page.expect_response(re.compile(r'/api/plans/comment$'), timeout=5000) as saved_comment:
        picker.get_by_role('option', name=re.compile(plan['title'])).click()
    assert saved_comment.value.ok, saved_comment.value.text()
    expect(page.locator('#plan-comment-1')).to_contain_text('Cut the first paragraph.')
    comment = plans.get_plan(server.root, plan['number'])['comments'][0]
    assert comment['agent'] == 'codex' and comment['model'] == 'test-model'
    expect(global_scope).to_have_attribute('aria-pressed', 'true')

    plan_scope.click()
    expect(plan_scope).to_have_attribute('aria-pressed', 'true')
    expect(group_tab).to_be_hidden()
    expect(page.locator('#discussInput')).to_have_value(f"@{plan['path']} ")
    global_scope.click()
    group_tab.click()
    expect(group_pane.locator('.is-user')).to_contain_text('Check the opening.')

    reply.get_by_role('button', name='Fork from here').click()
    expect(group_pane.locator('.group-topic-title')).to_have_text('Fork of Check the opening.')
    expect(group_pane.locator('.chat-message-card.assistant')).to_have_count(1)
    expect(reply).to_contain_text('Cut the first paragraph.')
    group_pane.get_by_role('button', name='History', exact=True).click()
    expect(history).to_have_count(3)
    history.filter(has=page.get_by_text('Check the opening.', exact=True)).click()
    expect(group_pane.locator('.chat-message-card.assistant')).to_have_count(2)
    expect(group_pane.locator('.is-critic-2')).to_contain_text('Keep the rabbit reveal.')

    page.reload()
    expect(group_tab).to_have_attribute('aria-selected', 'true')
    expect(global_scope).to_have_attribute('aria-pressed', 'true')
    expect(group_pane.locator('.is-user')).to_contain_text('Check the opening.')

    page.locator('#planPageRoot').get_by_role('button', name='← Plans').click()
    expect(switch).to_be_hidden()
    expect(group_tab).to_be_visible()
    expect(group_pane.locator('.is-user')).to_contain_text('Check the opening.')


def test_pin_a_plan_beside_a_scene(page, server):
    page.set_viewport_size({'width': 1600, 'height': 900})
    _open_plans(page, server)
    page.locator('#plansRoot').get_by_role('button', name='New plan').click()
    page.keyboard.type('Chapter 1 pacing')
    page.keyboard.press(_submit_key(page))
    expect(page).to_have_url(re.compile(r"#/plan/PL-1001$"))
    plan_page = page.locator('#planPageRoot')
    plan_page.get_by_role('button', name='Pin', exact=True).click()
    expect(plan_page.get_by_role('button', name='Unpin', exact=True)).to_have_attribute('aria-pressed', 'true')
    # It shows at once, beside the chat, without leaving the page.
    expect(page.get_by_role('region', name='Pinned plan PL-1001')).to_be_visible()
    expect(page).to_have_url(re.compile(r"#/plan/PL-1001$"))

    # Beside a scene, with the dock open, the plan sits in the side column.
    open_scene(page, server)
    page.evaluate("() => showDiscussAgentTab('codex')")
    pinned = page.get_by_role('region', name='Pinned plan PL-1001')
    expect(pinned).to_be_visible()
    expect(pinned).to_contain_text('Chapter 1 pacing')

    # A comment goes straight into the plan.
    note = pinned.get_by_role('textbox', name='New comment')
    note.fill('Trimmed the walk.')
    note.press(_submit_key(page))
    expect(pinned.locator('.plan-comment .plan-markdown')).to_contain_text('Trimmed the walk.')
    assert 'Trimmed the walk.' in (server.root / 'plans' / 'PL-1001.md').read_text(encoding='utf-8')

    # It is the full plan: edit and delete a comment, change the status.
    pinned.get_by_role('button', name='Edit comment #1').click()
    comments = pinned.get_by_role('region', name='Comments')
    comments.get_by_role('button', name='Delete', exact=True).click()
    comments.get_by_role('button', name='Confirm delete').click()
    expect(comments.locator('.plan-comment')).to_have_count(0)
    pinned.locator('select[name=status]').select_option('closed')
    expect(pinned.locator('.plan-status-pill')).to_have_class(re.compile(r'\bis-closed\b'))
    assert 'status: closed' in (server.root / 'plans' / 'PL-1001.md').read_text(encoding='utf-8')
    pinned.locator('select[name=status]').select_option('open')
    expect(pinned.locator('.plan-status-pill')).to_have_class(re.compile(r'\bis-open\b'))

    # The pinned plan is the plan at hand for the chat too.
    expect(page.get_by_role('group', name='Conversation scope')).to_be_visible()

    # A reply copied to the plan shows up in the pinned plan without a reload.
    _ask_and_wait_for_the_finished_reply(page)
    reply = page.locator('#discussLog .chat-message-card.assistant').last
    reply.hover()
    expect(reply.get_by_role('button', name='Copy to plan')).to_be_visible()
    reply.get_by_role('button', name='Copy to plan').click()
    page.get_by_role('dialog', name='Copy reply to a plan').get_by_role('option', name=re.compile('Chapter 1 pacing')).click()
    expect(pinned).to_contain_text('Fake answer')

    # So does an edit to the plan file on disk (an agent's, say).
    path = server.root / 'plans' / 'PL-1001.md'
    path.write_text(path.read_text(encoding='utf-8').replace('Chapter 1 pacing', 'Chapter 1 pace', 1), encoding='utf-8')
    expect(pinned.get_by_role('heading', name='Chapter 1 pace')).to_be_visible(timeout=10_000)
    page.fill('#discussInput', '')

    # It survives a reload, and Unpin takes it away.
    page.reload()
    page.wait_for_selector("#sceneProseHost .ProseMirror")
    page.evaluate("() => showDiscussAgentTab('codex')")
    expect(pinned).to_be_visible()
    # Its number opens the plan.
    pinned.get_by_role('link', name='Open PL-1001').click()
    expect(page).to_have_url(re.compile(r"#/plan/PL-1001$"))
    # The plan page takes the middle, in place of the scene.
    expect(page.locator('#sceneModal')).to_be_hidden()
    expect(page.locator('#planPageRoot').get_by_role('heading', name='Chapter 1 pace')).to_be_visible()
    expect(page.locator('#planPageRoot')).to_contain_text('Fake answer')
    page.go_back()
    expect(page.locator('#sceneModal')).to_be_visible()
    pinned.get_by_role('link', name='Open PL-1001').click()
    expect(page.locator('#sceneModal')).to_be_hidden()
    expect(pinned.get_by_role('button', name='Unpin PL-1001')).to_have_text('Unpin')
    pinned.get_by_role('button', name='Unpin PL-1001').click()
    expect(pinned).to_be_hidden()
    # The page's button follows.
    expect(page.locator('#planPageRoot').get_by_role('button', name='Pin', exact=True)).to_have_attribute('aria-pressed', 'false')


def test_closing_the_side_panel_unpins_the_plan(page, server):
    page.set_viewport_size({'width': 1600, 'height': 900})
    _open_plans(page, server)
    page.locator('#plansRoot').get_by_role('button', name='New plan').click()
    page.keyboard.type('Chapter 1 pacing')
    page.keyboard.press(_submit_key(page))
    plan_page = page.locator('#planPageRoot')
    plan_page.get_by_role('button', name='Pin', exact=True).click()
    pinned = page.get_by_role('region', name='Pinned plan PL-1001')
    expect(pinned).to_be_visible()
    expect(plan_page.get_by_role('button', name='Unpin', exact=True)).to_be_visible()
    page.evaluate("() => closeDiscuss()")
    expect(pinned).to_be_hidden()
    expect(plan_page.get_by_role('button', name='Pin', exact=True)).to_have_attribute('aria-pressed', 'false')
    assert page.evaluate("() => pinnedPlanNumber()") == ''
    # Reopening the panel does not bring it back.
    page.evaluate("() => showDiscussAgentTab('codex')")
    page.wait_for_timeout(300)
    expect(pinned).to_be_hidden()


def test_move_a_global_chat_into_a_plan(page, server):
    _open_plans(page, server)
    page.locator('#plansRoot').get_by_role('button', name='New plan').click()
    page.keyboard.type('Chapter 1 pacing')
    page.keyboard.press(_submit_key(page))
    expect(page).to_have_url(re.compile(r"#/plan/PL-1001$"))

    # Two global conversations: the first one moves into the plan.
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
    row.get_by_role('button', name='Move to plan').click()
    picker = page.get_by_role('dialog', name='Move conversation to a plan')
    expect(picker).to_be_visible()
    expect(page.locator('#discussHistoryMenu')).to_be_visible()
    picker.get_by_role('option', name=re.compile('Chapter 1 pacing')).click()
    expect(picker).to_be_hidden()

    # It leaves the global list and is listed under the plan.
    expect(rows).to_have_count(1)
    expect(rows).not_to_contain_text('Is the opening too slow?')
    assert moved in (server.root / 'plans' / 'PL-1001.md').read_text(encoding='utf-8')
    page.keyboard.press('Escape')
    page.goto(f"{server.base_url}#/plan/PL-1001")
    expect(page.locator('#planPageRoot').get_by_role('group', name='Conversations')).to_contain_text('Is the opening too slow?')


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
    for label in ('Rename', 'Move to plan', 'Export JSON', 'Archive'):
        row.get_by_role('button', name=label).hover()
        expect(tip).to_have_text(label)
        expect(tip).to_be_visible()
    page.keyboard.press('Escape')
    expect(tip).to_be_hidden()

def _ask_and_wait_for_the_finished_reply(page):
    page.fill('#discussInput', 'Is the opening too slow?')
    page.press('#discussInput', 'Enter')
    wait_for_discuss_answer(page, 'Fake answer')
    # The text shows while the turn is still streaming; the message actions
    # appear, and the log is drawn again, once the turn has finished.
    page.wait_for_function("() => !_discussSnapshot.active_request_id && !_discussSnapshot.active_turn_id")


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
    for label in ('Copy message', 'Fork from here', 'Copy to plan'):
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
    _open_plans(page, server)
    page.locator('#plansRoot').get_by_role('button', name='New plan').click()
    page.keyboard.type('Chapter 1 pacing')
    page.keyboard.press(_submit_key(page))
    plan_page = page.locator('#planPageRoot')
    plan_page.get_by_label('New comment').fill('Cut the haggling.')
    plan_page.get_by_label('New comment').press(_submit_key(page))
    expect(plan_page.locator('#plan-comment-1')).to_be_visible()
    clip = lambda: page.evaluate('navigator.clipboard.readText()')

    # The icon copies the relative path; the menu offers the other two.
    plan_page.get_by_role('button', name='Copy relative path of comment #1').click()
    page.wait_for_function("async () => (await navigator.clipboard.readText()) === 'plans/PL-1001.md#comment-1'")
    plan_page.get_by_role('button', name='Copy options for comment #1').click()
    menu = plan_page.get_by_role('menu', name='Copy comment #1')
    expect(menu.get_by_role('menuitem')).to_have_text(['Copy relative path', 'Copy absolute path', 'Copy URL'])
    expect(menu.get_by_role('menuitem').first).to_be_focused()
    page.keyboard.press('Escape')
    expect(menu).to_be_hidden()
    expect(plan_page.get_by_role('button', name='Copy options for comment #1')).to_be_focused()
    expect(page).to_have_url(re.compile(r"#/plan/PL-1001$"))

    plan_page.get_by_role('button', name='Copy options for comment #1').click()
    menu.get_by_role('menuitem', name='Copy absolute path').click()
    assert clip() == str((server.root / 'plans' / 'PL-1001.md').resolve()) + '#comment-1' or clip().endswith('/plans/PL-1001.md#comment-1')
    plan_page.get_by_role('button', name='Copy options for comment #1').click()
    menu.get_by_role('menuitem', name='Copy URL').click()
    url = clip()
    assert url.endswith('#/plan/PL-1001/comment-1')

    # The URL opens the plan at that comment.
    page.goto(f"{server.base_url}#/tab/plans")
    page.goto(url)
    expect(plan_page.locator('#plan-comment-1')).to_be_in_viewport()


def test_my_message_actions_sit_bottom_right(page, server):
    open_scene(page, server)
    page.evaluate("() => showDiscussAgentTab('codex')")
    page.wait_for_function("document.querySelector('#discussConnection').innerText.startsWith('Live')")
    _ask_and_wait_for_the_finished_reply(page)
    mine = page.locator('#discussLog .chat-message-card.user').last
    mine.hover()
    expect(mine.get_by_role('button', name='Edit message')).to_be_visible()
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


def test_mermaid_renders_in_comments_and_the_pinned_plan(page, server):
    page.goto(server.base_url)
    page.evaluate("() => localStorage.setItem('proseview_plan_pinned', 'PL-1001')")
    _open_plans(page, server)
    page.locator('#plansRoot').get_by_role('button', name='New plan').click()
    page.keyboard.type('Tension')
    page.keyboard.press(_submit_key(page))
    plan_page = page.locator('#planPageRoot')
    plan_page.get_by_label('New comment').fill('Plan:\n\n```mermaid\nflowchart LR\n  A[Now] --> B[Plant goal]\n```')
    plan_page.get_by_label('New comment').press(_submit_key(page))
    expect(plan_page.locator('.plan-comment').get_by_role('img', name='Mermaid diagram')).to_be_visible(timeout=15_000)
    page.evaluate("() => showDiscussAgentTab('codex')")
    expect(page.locator('#planPinHost').get_by_role('img', name='Mermaid diagram')).to_be_visible(timeout=15_000)


def test_the_pinned_plan_can_grow_wide(page, server):
    page.set_viewport_size({'width': 1800, 'height': 900})
    page.goto(server.base_url)
    page.evaluate("() => localStorage.setItem('proseview_plan_pinned', 'PL-1001')")
    _open_plans(page, server)
    page.locator('#plansRoot').get_by_role('button', name='New plan').click()
    page.keyboard.type('Wide')
    page.keyboard.press(_submit_key(page))
    expect(page).to_have_url(re.compile(r"#/plan/PL-1001$"))
    open_scene(page, server)
    page.evaluate("() => showDiscussAgentTab('codex')")
    pinned = page.get_by_role('region', name='Pinned plan PL-1001')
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
    _open_plans(page, server)
    page.locator('#plansRoot').get_by_role('button', name='New plan').click()
    page.keyboard.type('Highlight')
    page.keyboard.press(_submit_key(page))
    plan_page = page.locator('#planPageRoot')
    plan_page.get_by_label('New comment').fill('## Plan\n\n- **bold** and `code`')
    plan_page.get_by_label('New comment').press(_submit_key(page))
    plan_page.get_by_role('button', name='Edit comment #1').click()
    field = plan_page.get_by_label('Edit comment #1')
    expect(field).to_be_focused()
    highlight = plan_page.locator('#plan-comment-1 .plan-md-highlight')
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
    _open_plans(page, server)
    page.locator('#plansRoot').get_by_role('button', name='New plan').click()
    page.keyboard.type('Delete me')
    page.keyboard.press(_submit_key(page))
    plan_page = page.locator('#planPageRoot')
    for text in ('Keep this one.', 'Remove this one.'):
        plan_page.get_by_label('New comment').fill(text)
        plan_page.get_by_label('New comment').press(_submit_key(page))
        expect(plan_page.locator('.plan-comment .plan-markdown').filter(has_text=text)).to_have_count(1)
    trash = plan_page.get_by_role('button', name='Delete comment #2')
    expect(trash.locator('svg')).to_have_count(1)
    # Escape and Cancel back out, with focus back on the icon.
    trash.click()
    expect(plan_page.get_by_role('button', name='Confirm delete comment #2')).to_be_focused()
    page.keyboard.press('Escape')
    expect(trash).to_be_focused()
    trash.click()
    plan_page.locator('#plan-comment-2').get_by_role('button', name='Cancel').click()
    expect(trash).to_be_visible()
    # Confirm deletes it.
    trash.click()
    plan_page.get_by_role('button', name='Confirm delete comment #2').click()
    expect(plan_page.locator('.plan-comment')).to_have_count(1)
    expect(plan_page).to_contain_text('Keep this one.')
    assert 'Remove this one.' not in (server.root / 'plans' / 'PL-1001.md').read_text(encoding='utf-8')


def test_clicking_outside_a_comment_leaves_edit_mode(page, server):
    _open_plans(page, server)
    page.locator('#plansRoot').get_by_role('button', name='New plan').click()
    page.keyboard.type('Outside')
    page.keyboard.press(_submit_key(page))
    plan_page = page.locator('#planPageRoot')
    plan_page.get_by_label('New comment').fill('First draft.')
    plan_page.get_by_label('New comment').press(_submit_key(page))
    title = plan_page.locator('.plan-title')

    # Unchanged: it just closes.
    plan_page.get_by_role('button', name='Edit comment #1').click()
    expect(plan_page.get_by_role('textbox', name='Edit comment #1')).to_be_visible()
    title.click()
    expect(plan_page.get_by_role('textbox', name='Edit comment #1')).to_have_count(0)

    # Changed: it is saved, not lost.
    plan_page.get_by_role('button', name='Edit comment #1').click()
    plan_page.get_by_role('textbox', name='Edit comment #1').fill('Second draft.')
    title.click()
    expect(plan_page.get_by_role('textbox', name='Edit comment #1')).to_have_count(0)
    expect(plan_page.locator('#plan-comment-1 .plan-markdown')).to_have_text('Second draft.')
    assert 'Second draft.' in (server.root / 'plans' / 'PL-1001.md').read_text(encoding='utf-8')

    # Clicks inside the comment keep it open.
    plan_page.get_by_role('button', name='Edit comment #1').click()
    plan_page.locator('#plan-comment-1 .plan-comment-meta').click()
    expect(plan_page.get_by_role('textbox', name='Edit comment #1')).to_be_visible()


def test_a_plan_can_cover_scenes_chapters_or_the_whole_book(page, server):
    _open_plans(page, server)
    page.locator('#plansRoot').get_by_role('button', name='New plan').click()
    page.keyboard.type('Scope')
    page.keyboard.press(_submit_key(page))
    plan_page = page.locator('#planPageRoot')
    plan_page.get_by_role('button', name='+ Add link').click()
    picker = plan_page.get_by_role('dialog', name='Link scenes, chapters or the book')
    # Two scenes in a row: the picker stays open.
    picker.get_by_role('option').filter(has_text='ch02').first.click()
    picker.get_by_role('option').filter(has_text='ch03').first.click()
    covers = plan_page.get_by_role('group', name='Covers')
    expect(covers.locator('.plan-resource')).to_have_count(2)
    # A chapter takes in its scenes already linked.
    plan_page.get_by_label('Find a scene or chapter').fill('ch02')
    picker.locator('.plan-picker-item.is-chapter').first.click()
    expect(covers.locator('.plan-resource')).to_have_count(2)
    expect(covers.locator('.plan-scope-chapter')).to_have_count(1)
    raw = (server.root / 'plans' / 'PL-1001.md').read_text(encoding='utf-8')
    assert '- ch02/' in raw
    # The whole book takes in everything.
    plan_page.get_by_label('Find a scene or chapter').fill('book')
    picker.get_by_role('option', name=re.compile('Whole book')).click()
    expect(covers.locator('.plan-resource')).to_have_count(1)
    expect(covers).to_contain_text('Whole book')
    assert "- '*'" in (server.root / 'plans' / 'PL-1001.md').read_text(encoding='utf-8')
    page.keyboard.press('Escape')
    expect(picker).to_have_count(0)
    expect(plan_page.get_by_role('button', name='+ Add link')).to_be_focused()

    # Unlink is visible without an edit mode and saves without clearing a draft.
    plan_page.get_by_label('New comment').fill('Keep this draft while changing links.')
    unlink = covers.get_by_role('button', name='Unlink Whole book')
    expect(unlink).to_be_visible()
    unlink.focus()
    page.keyboard.press('Enter')
    expect(covers).to_have_count(0)
    undo = plan_page.get_by_role('button', name='Undo unlink Whole book')
    expect(undo).to_be_focused()
    expect(plan_page.get_by_label('New comment')).to_have_value('Keep this draft while changing links.')
    assert plans.get_plan(server.root, 'PL-1001')['scenes'] == []
    undo.press('Enter')
    expect(covers).to_contain_text('Whole book')
    expect(undo).to_have_count(0)
    assert plans.get_plan(server.root, 'PL-1001')['scenes'] == ['*']


def test_undo_scene_unlinks_keeps_newer_links_and_link_order(page, server):
    original = ['ch01/01-opening.md', 'ch01/03-annotated.md']
    plan = plans.create_plan(server.root, {'title': 'Review the opening', 'scenes': original})
    page.goto(f"{server.base_url}#/plan/{plan['number']}")
    root = page.locator('#planPageRoot')
    scenes = root.get_by_role('group', name='Scenes')
    remove = scenes.get_by_role('button', name=re.compile('^Unlink '))
    expect(remove).to_have_count(2)
    remove.first.click()
    expect(remove).to_have_count(1)
    remove.click()
    expect(scenes).to_have_count(0)

    current = plans.get_plan(server.root, plan['number'])
    plans.save_plan(server.root, {'number': plan['number'], 'hash': current['hash'], 'scenes': ['ch03/']})
    undo = root.get_by_role('button', name=re.compile('^Undo unlink '))
    undo.click()
    expect(remove).to_have_count(1)
    undo.click()
    expect(remove).to_have_count(2)
    expect(undo).to_have_count(0)
    assert plans.get_plan(server.root, plan['number'])['scenes'] == [*original, 'ch03/']


def test_new_plan_for_a_chapter_from_the_file_tree(page, server):
    page.goto(f"{server.base_url}#/tab/overview", wait_until="load")
    folder = page.locator('#sidebarTree [data-path$="ch01"]').first
    folder.dispatch_event('contextmenu', {'clientX': 120, 'clientY': 120})
    page.get_by_role('menuitem', name='New plan for this chapter').click()
    expect(page.get_by_role('dialog', name='New plan').locator('.plan-quick-scope')).to_contain_text('Chapter 1')


def test_plans_for_the_open_scene_from_the_toolbar(page, server):
    from proseview import plans as plan_store
    page.goto(server.base_url, wait_until="load")
    scene = page.evaluate('() => paths[0]')
    chapter = scene.rsplit('/', 1)[0] + '/'
    other = page.evaluate('(c) => paths.find(p => !p.startsWith(c))', chapter)
    def make(title, scenes):
        plan_store.create_plan(server.root, {'title': title, 'scenes': scenes})
    make('Direct', [scene])
    make('Whole chapter', [chapter])
    make('Everything', ['*'])
    make('Elsewhere', [other])
    open_scene(page, server)
    button = page.locator('#scenePlansBtn')
    expect(button).to_be_visible()
    expect(page.locator('#scenePlansBadge')).to_have_count(0)
    expect(button).to_have_attribute('aria-label', '3 plans for this scene')
    button.click()
    menu = page.get_by_role('dialog', name='Plans for this scene')
    expect(page.get_by_label('Find a plan')).to_be_focused()
    expect(menu.locator('.scene-plans-item')).to_have_count(3)
    expect(menu).not_to_contain_text('Elsewhere')
    expect(menu.locator('.scene-plans-item').filter(has_text='Everything')).to_contain_text('Whole book')
    page.keyboard.type('chapter')
    expect(menu.locator('.scene-plans-item')).to_have_count(1)
    page.keyboard.press('Escape')
    expect(menu).to_be_hidden()
    expect(button).to_be_focused()
    button.click()
    page.keyboard.type('Direct')
    page.keyboard.press('Enter')
    expect(page).to_have_url(re.compile(r"#/plan/PL-1001$"))
    expect(page.locator('#sceneModal')).to_be_hidden()


def test_deleting_in_the_pinned_plan_or_the_page_shows_in_the_other(page, server):
    page.set_viewport_size({'width': 1600, 'height': 900})
    _open_plans(page, server)
    page.locator('#plansRoot').get_by_role('button', name='New plan').click()
    page.keyboard.type('Both views')
    page.keyboard.press(_submit_key(page))
    plan_page = page.locator('#planPageRoot')
    for text in ('One.', 'Two.', 'Three.'):
        plan_page.get_by_label('New comment').fill(text)
        plan_page.get_by_label('New comment').press(_submit_key(page))
        expect(plan_page.locator('.plan-comment .plan-markdown').filter(has_text=text)).to_have_count(1)
    plan_page.get_by_role('button', name='Pin', exact=True).click()
    pinned = page.get_by_role('region', name='Pinned plan PL-1001')
    expect(pinned.locator('.plan-comment')).to_have_count(3)
    # From the pinned plan: the page follows.
    pinned.get_by_role('button', name='Delete comment #3').click()
    pinned.get_by_role('button', name='Confirm delete comment #3').click()
    expect(plan_page.locator('.plan-comment')).to_have_count(2)
    # From the page: the pinned plan follows.
    plan_page.get_by_role('button', name='Delete comment #2').click()
    plan_page.get_by_role('button', name='Confirm delete comment #2').click()
    expect(pinned.locator('.plan-comment')).to_have_count(1)
    # Deleting the plan itself unpins it and leaves the page.
    pinned.locator('.plan-delete-btn').click()
    pinned.locator('.plan-delete-btn').click()
    expect(page.get_by_role('region', name='Pinned plan PL-1001')).to_have_count(0)
    expect(page).to_have_url(re.compile(r"#/tab/plans$"))


def test_a_delete_in_another_window_shows_here(page, server):
    page.set_viewport_size({'width': 1600, 'height': 900})
    _open_plans(page, server)
    page.locator('#plansRoot').get_by_role('button', name='New plan').click()
    page.keyboard.type('Two windows')
    page.keyboard.press(_submit_key(page))
    plan_page = page.locator('#planPageRoot')
    for text in ('One.', 'Two.'):
        plan_page.get_by_label('New comment').fill(text)
        plan_page.get_by_label('New comment').press(_submit_key(page))
        expect(plan_page.locator('.plan-comment .plan-markdown').filter(has_text=text)).to_have_count(1)
    other = page.context.new_page()
    other.goto(f"{server.base_url}#/plan/PL-1001", wait_until='load')
    other_plan = other.locator('#planPageRoot')
    other_plan.get_by_role('button', name='Delete comment #2').click()
    other_plan.get_by_role('button', name='Confirm delete comment #2').click()
    expect(plan_page.locator('.plan-comment')).to_have_count(1, timeout=10_000)
    other_plan.locator('.plan-delete-btn').click()
    other_plan.locator('.plan-delete-btn').click()
    expect(page).to_have_url(re.compile(r"#/tab/plans$"), timeout=10_000)
    other.close()


def test_a_plan_file_opens_as_the_plan_with_a_markdown_switch(page, server):
    from proseview import plans as plan_store
    plan_store.create_plan(server.root, {'title': 'Tighten the opening'})
    page.goto(server.base_url, wait_until="load")
    # Opening the file from Files shows the plan page.
    page.evaluate("() => previewRepoFile('plans/PL-1001.md')")
    expect(page).to_have_url(re.compile(r"#/plan/PL-1001$"))
    root = page.locator('#planPageRoot')
    switch = root.get_by_role('group', name='Show this plan as')
    expect(switch.get_by_role('button', name='Plan')).to_have_attribute('aria-pressed', 'true')
    before = switch.bounding_box()
    toolbar = page.locator('.app-toolbar').bounding_box()

    # Markdown shows in the same page: the switch and the top bar stay put.
    switch.get_by_role('button', name='Markdown').click()
    expect(page).to_have_url(re.compile(r"#/plan/PL-1001/markdown$"))
    field = root.get_by_role('textbox', name='Markdown of PL-1001')
    expect(field).to_have_value(re.compile(r"^---\nnumber: PL-1001"))
    assert switch.bounding_box() == before
    assert page.locator('.app-toolbar').bounding_box() == toolbar
    expect(switch.get_by_role('button', name='Markdown')).to_have_attribute('aria-pressed', 'true')

    # Edit the file whole and save with the shortcut.
    text = field.input_value().replace('title: Tighten the opening', 'title: Tighten the first page')
    field.fill(text)
    field.press('Meta+s' if page.evaluate('navigator.platform').startswith('Mac') else 'Control+s')
    expect(root.locator('.plan-source-status')).to_have_text('Saved')
    assert 'title: Tighten the first page' in (server.root / 'plans' / 'PL-1001.md').read_text(encoding='utf-8')

    # Markdown that would break the plan is refused.
    field.fill('no frontmatter here')
    root.get_by_role('button', name='Save').click()
    expect(root.locator('.plan-source-status')).to_contain_text('Not saved')
    root.get_by_role('button', name='Revert').click()
    expect(field).to_have_value(re.compile('title: Tighten the first page'))

    # A reload keeps the Markdown; Plan goes back.
    page.reload(wait_until="load")
    expect(root.get_by_role('textbox', name='Markdown of PL-1001')).to_be_visible()
    switch.get_by_role('button', name='Plan').click()
    expect(page).to_have_url(re.compile(r"#/plan/PL-1001$"))
    expect(root.locator('.plan-title')).to_have_text('Tighten the first page')
    assert switch.bounding_box() == before

    # A link to the file opens the Markdown in the plan page.
    page.goto(f"{server.base_url}#/file/plans%2FPL-1001.md", wait_until="load")
    expect(page).to_have_url(re.compile(r"#/plan/PL-1001/markdown$"))

    # Other files in plans/ open in the file view.
    (server.root / 'plans' / 'notes.md').write_text('# Notes\n', encoding='utf-8')
    page.evaluate("() => previewRepoFile('plans/notes.md')")
    expect(page).to_have_url(re.compile(r"#/file/plans%2Fnotes\.md$"))


def test_a_plan_chat_is_about_the_plan_and_its_scenes(page, server):
    import json
    # The dock was last on another scene.
    open_scene(page, server)
    page.evaluate("""() => fetch('/api/plans/create', {method: 'POST', headers: pvHeaders(),
        body: JSON.stringify({title: 'Fix the annotated scene', scenes: ['ch01/03-annotated.md', 'ch01/']})})""")
    page.evaluate("() => showDiscussAgentTab('codex')")
    page.wait_for_function("document.querySelector('#discussConnection').innerText.startsWith('Live')")
    page.goto(f"{server.base_url}#/plan/PL-1001", wait_until="load")
    page.reload(wait_until="load")
    scene = page.evaluate("() => _bookBasePath('ch01/03-annotated.md') || 'ch01/03-annotated.md'")
    plan_page = page.locator('#planPageRoot')
    plan_page.get_by_role('button', name='Plan chat').click()
    switch = page.get_by_role('group', name='Conversation scope')
    expect(switch.get_by_role('button', name='Plan PL-1001')).to_have_attribute('aria-pressed', 'true')
    # The plan file and its linked scene go along; chapters are named in the plan.
    expect(page.locator('#discussInput')).to_have_value(f'@plans/PL-1001.md @{scene} ')
    # The chat says it is on the plan, not on the last scene.
    trigger = page.locator('#discussPromptContextTrigger')
    expect(trigger).to_contain_text('plans/PL-1001.md')
    expect(trigger).not_to_contain_text('Last scene')
    page.locator('#discussInput').press('End')
    page.keyboard.type('What is left?')
    with page.expect_request(re.compile(r"/questions$")) as request:
        page.press('#discussInput', 'Enter')
    body = json.loads(request.value.post_data)
    assert body['document'] == {'kind': 'file', 'path': 'plans/PL-1001.md'}
    assert [a.get('path') for a in body['attachments']][:2] == ['plans/PL-1001.md', scene]
    wait_for_discuss_answer(page, 'Fake answer')


def test_mentioning_a_plan_in_chat_shows_its_title(page, server):
    open_scene(page, server)
    for title in ('Tighten the lighthouse chapter', 'Fix the storm night timeline'):
        page.evaluate("""title => fetch('/api/plans/create', {method: 'POST', headers: pvHeaders(),
            body: JSON.stringify({title})})""", title)
    # The file tree is read when the page loads.
    page.reload(wait_until="load")
    page.evaluate("openDiscuss(document.querySelector('#utilityTabCodex'))")
    composer = page.locator('#discussInput')
    composer.press_sequentially('Look at @PL-')
    options = page.locator('#discussContextOptions')
    # The number alone says nothing, so each plan shows its title.
    expect(options.locator('.discuss-context-option', has_text='plans/PL-1001.md')).to_contain_text('Tighten the lighthouse chapter')
    expect(options.locator('.discuss-context-option', has_text='plans/PL-1002.md')).to_contain_text('Fix the storm night timeline')
    # A word of the title finds the plan too.
    composer.fill('Look at ')
    composer.press_sequentially('@lighthouse')
    expect(options.locator('.discuss-context-option')).to_have_count(1)
    composer.press('Enter')
    expect(composer).to_have_value('Look at @plans/PL-1001.md ')


def test_mentioning_a_plan_comment_in_chat(page, server):
    open_scene(page, server)
    page.evaluate("""async () => {
        await fetch('/api/plans/create', {method: 'POST', headers: pvHeaders(),
            body: JSON.stringify({title: 'Tighten the lighthouse chapter'})});
        await fetch('/api/plans/comment', {method: 'POST', headers: pvHeaders(),
            body: JSON.stringify({number: 'PL-1001', text: 'Trim the opening fog beat.'})});
        await fetch('/api/plans/comment', {method: 'POST', headers: pvHeaders(),
            body: JSON.stringify({number: 'PL-1001', text: 'Keep the bell warning.'})});
    }""")
    page.reload(wait_until="load")
    page.evaluate("openDiscuss(document.querySelector('#utilityTabCodex'))")
    composer = page.locator('#discussInput')
    composer.press_sequentially('Check @PL-1001#')
    options = page.locator('#discussContextOptions')
    expect(options.locator('.discuss-context-option')).to_have_count(2)
    expect(options.locator('.discuss-context-option', has_text='plans/PL-1001.md#comment-1')).to_contain_text('Trim the opening fog beat.')
    composer.press_sequentially('bell')
    expect(options.locator('.discuss-context-option')).to_have_count(1)
    composer.press('Enter')
    expect(composer).to_have_value('Check @plans/PL-1001.md#comment-2 ')
    expect(page.locator('#discussInputMirror .discuss-mention')).to_have_text(['@plans/PL-1001.md#comment-2'])

    # The plan page's Mention button inserts the comment reference directly.
    page.goto(f"{server.base_url}#/plan/PL-1001")
    plan_page = page.locator('#planPageRoot')
    expect(plan_page.locator('#plan-comment-1')).to_be_visible()
    plan_page.get_by_role('button', name='Mention comment #1 in chat').click()
    expect(composer).to_have_value(re.compile(r'@plans/PL-1001\.md#comment-1 '))


def test_dashboard_dropdowns_change_priority_type_and_status(page, server):
    _open_plans(page, server)
    root = page.locator('#plansRoot')

    # Seed one revision plan and one idea right from the dashboard.
    root.get_by_role('button', name='New plan').click()
    root.get_by_label('Title', exact=True).fill('Tighten harbor pacing')
    root.get_by_role('button', name='Create plan').click()
    expect(page).to_have_url(re.compile(r"#/plan/PL-1001$"))
    page.locator('#planPageRoot').get_by_role('button', name='← Plans').click()

    jot = root.get_by_label('Jot an idea')
    jot.fill('Maybe reveal the map earlier')
    jot.press('Enter')
    rev_row = root.locator('.plan-list-row[data-number="PL-1001"]')
    idea_row = root.locator('.plan-list-row[data-number="PL-1002"]')
    expect(rev_row).to_be_visible()
    expect(idea_row).to_be_visible()
    # An idea has a priority like any plan, P1 when jotted.
    expect(idea_row.locator('[data-plan-control="priority"]')).to_have_attribute('data-value', 'P1')

    # Priority dropdown: change P1 -> P0 with keyboard and verify focus returns.
    prio_btn = rev_row.locator('[data-plan-control="priority"]')
    expect(prio_btn).to_have_attribute('data-value', 'P1')
    prio_btn.click()
    prio_menu = page.locator('#plan-row-menu-priority-PL-1001')
    expect(prio_menu).to_be_visible()
    page.keyboard.press('Home')
    page.keyboard.press('Enter')
    expect(rev_row.locator('[data-plan-control="priority"]')).to_have_attribute('data-value', 'P0')
    expect(rev_row.locator('[data-plan-control="priority"]')).to_be_focused()

    # Escape closes without changing value and restores focus to the trigger.
    rev_row.locator('[data-plan-control="status"]').click()
    expect(page.locator('#plan-row-menu-status-PL-1001')).to_be_visible()
    page.keyboard.press('Escape')
    expect(page.locator('#plan-row-menu-status-PL-1001')).to_be_hidden()
    expect(rev_row.locator('[data-plan-control="status"]')).to_be_focused()
    expect(rev_row.locator('[data-plan-control="status"]')).to_have_attribute('data-value', 'open')

    # Click outside closes the open menu without changing status.
    rev_row.locator('[data-plan-control="status"]').click()
    expect(page.locator('#plan-row-menu-status-PL-1001')).to_be_visible()
    root.locator('.plans-page-header').click()
    expect(page.locator('#plan-row-menu-status-PL-1001')).to_be_hidden()

    # Type dropdown on an idea: switching Idea -> Research keeps its priority.
    idea_row.locator('[data-plan-control="type"]').click()
    type_menu = page.locator('#plan-row-menu-type-PL-1002')
    expect(type_menu).to_be_visible()
    type_menu.locator('[data-value="research"]').click()
    expect(idea_row.locator('[data-plan-control="type"]')).to_have_attribute('data-value', 'research')
    expect(idea_row.locator('[data-plan-control="priority"]')).to_have_attribute('data-value', 'P1')

    # Status dropdown: close PL-1001 and verify filter counts and disk persistence.
    rev_row.locator('[data-plan-control="status"]').click()
    page.locator('#plan-row-menu-status-PL-1001 [data-value="closed"]').click()
    expect(rev_row.locator('[data-plan-control="status"]')).to_have_attribute('data-value', 'closed')
    expect(root.get_by_role('button', name='Closed 1')).to_be_visible()
    expect(root.get_by_role('button', name='Open 1')).to_be_visible()

    pl1 = (server.root / 'plans' / 'PL-1001.md').read_text(encoding='utf-8')
    pl2 = (server.root / 'plans' / 'PL-1002.md').read_text(encoding='utf-8')
    assert 'priority: P0' in pl1 and 'status: closed' in pl1
    assert 'type: research' in pl2 and 'priority: P1' in pl2

    # Active filter hides updated row gracefully with an explanatory toast.
    root.get_by_role('button', name='Open 1').click()
    expect(idea_row).to_be_visible()
    idea_row.locator('[data-plan-control="status"]').click()
    page.locator('#plan-row-menu-status-PL-1002 [data-value="closed"]').click()
    expect(idea_row).to_have_count(0)
    expect(page.locator('#sidebarFileToast')).to_contain_text('hidden by current filter')


def test_plan_disk_change_defers_while_editing_and_flushes_or_applies(page, server):
    plan = plans.create_plan(server.root, {'title': 'Live reload safety'})
    plans.add_comment(server.root, {'number': plan['number'], 'text': 'Original comment one'})
    plans.add_comment(server.root, {'number': plan['number'], 'text': 'Second comment'})
    md = server.root / 'plans' / f"{plan['number']}.md"

    page.goto(f"{server.base_url}#/plan/{plan['number']}", wait_until='load')
    c1 = page.locator('#plan-comment-1')
    expect(c1).to_contain_text('Original comment one')

    # Draft in the comment composer defers redraw and shows the notice.
    composer = page.locator('#planComment textarea')
    composer.fill('my draft note')
    md.write_text(md.read_text(encoding='utf-8').replace('Original comment one', 'Edited comment one'), encoding='utf-8')
    page.evaluate("paths => plansFilesChanged(paths)", [f"plans/{plan['number']}.md"])

    notice = page.locator('#planDiskChangeNotice')
    expect(notice).to_be_visible()
    expect(c1).to_contain_text('Original comment one')
    expect(composer).to_have_value('my draft note')

    # Clearing the draft flushes the pending redraw automatically.
    composer.fill('')
    expect(c1).to_contain_text('Edited comment one')
    expect(notice).to_be_hidden()

    # Clicking Show latest refreshes while preserving a new comment draft.
    composer.fill('keep this draft')
    md.write_text(md.read_text(encoding='utf-8').replace('Edited comment one', 'Updated again'), encoding='utf-8')
    page.evaluate("paths => plansFilesChanged(paths)", [f"plans/{plan['number']}.md"])
    expect(notice).to_be_visible()
    notice.get_by_role('button', name='Show latest').click()
    expect(c1).to_contain_text('Updated again')
    expect(composer).to_have_value('keep this draft')
    expect(notice).to_be_hidden()

    # Editing comment #2 also defers redraw until Cancel or Show latest.
    composer.fill('')
    page.locator('#plan-comment-2 .plan-comment-edit').click()
    md.write_text(md.read_text(encoding='utf-8').replace('Updated again', 'Third version'), encoding='utf-8')
    page.evaluate("paths => plansFilesChanged(paths)", [f"plans/{plan['number']}.md"])
    expect(notice).to_be_visible()
    expect(c1).to_contain_text('Updated again')
    page.locator('.plan-comment-edit-form').get_by_role('button', name='Cancel').click()
    expect(c1).to_contain_text('Third version')
    expect(notice).to_be_hidden()

    # Bare null paths (from a coalesced SSE reload) refresh the open plan too.
    md.write_text(md.read_text(encoding='utf-8').replace('Third version', 'Coalesced version'), encoding='utf-8')
    page.evaluate("() => plansFilesChanged(null)")
    expect(c1).to_contain_text('Coalesced version')


def test_related_plans_link_two_way_unlink_undo_and_unified_toolbar(page, server):
    a = plans.create_plan(server.root, {'title': 'Tighten courtroom pacing'})
    b = plans.create_plan(server.root, {'title': 'Seed the tarts early'})
    c = plans.create_plan(server.root, {'title': 'Clarify the King voice'})

    page.goto(f"{server.base_url}#/plan/{a['number']}", wait_until='load')
    root = page.locator('#planPageRoot')
    related = root.get_by_role('group', name='Related')
    expect(related).to_be_visible()

    # Add two related plans from A; only A stores related: on disk.
    add = related.get_by_role('button', name='+ Add related plan')
    add.click()
    picker = page.get_by_role('dialog', name='Link a related plan')
    picker.get_by_role('option', name=re.compile(b['title'])).click()
    expect(related).to_contain_text(b['title'])
    add.click()
    picker.get_by_role('option', name=re.compile(c['title'])).click()
    expect(related).to_contain_text(c['title'])
    assert plans.get_plan(server.root, a['number'])['related'] == [b['number'], c['number']]
    assert plans.get_plan(server.root, b['number'])['related'] == []

    # Open B: A shows up automatically on the other side, and unlinking removes it from A.
    related.get_by_role('link', name=re.compile(b['title'])).click()
    expect(page).to_have_url(re.compile(rf"#/plan/{b['number']}$"))
    expect(related).to_contain_text(a['title'])
    related.get_by_role('button', name=f"Unlink related plan {a['title']}").click()
    expect(related).not_to_contain_text(a['title'])
    assert plans.get_plan(server.root, a['number'])['related'] == [c['number']]

    # Undo restores the link back on A.
    root.get_by_role('button', name=f"Undo unlink {a['title']}").click()
    expect(related).to_contain_text(a['title'])
    assert b['number'] in plans.get_plan(server.root, a['number'])['related']

    # Unified plan toolbar: title/path, compact search/chat, copy path, tools menu (Escape restores focus).
    expect(page.locator('#planToolbarDisplayTitle')).to_have_text(b['title'])
    expect(page.locator('#planToolbarPath')).to_have_text(f"plans/{b['number']}.md")
    expect(page.locator('#planCopyPathBtn')).to_be_visible()
    expect(page.locator('#dashboardSearchBtn .search-pill-label')).to_be_hidden()
    expect(page.locator('#dashboardAgentBtn .theme-toggle-label')).to_be_hidden()
    tools = page.locator('#planMoreBtn')
    expect(tools).to_be_visible()
    tools.click()
    expect(page.locator('#planMoreMenu')).to_be_visible()
    page.keyboard.press('Escape')
    expect(page.locator('#planMoreMenu')).to_be_hidden()
    expect(tools).to_be_focused()

    # Unified file toolbar: title/path + wrench tools icon with File actions + Workspace.
    page.goto(f"{server.base_url}#/file/README.md", wait_until='load')
    expect(page.locator('#filePreviewDisplayTitle')).to_have_text(re.compile(r'.+'))
    expect(page.locator('#filePreviewTitle')).to_have_text('README.md')
    file_tools = page.locator('#fileMoreBtn')
    expect(file_tools).to_be_visible()
    expect(file_tools).to_have_attribute('aria-label', 'File tools')
    file_tools.click()
    expect(page.locator('#fileMoreMenu')).to_contain_text('Find and replace')
    page.keyboard.press('Escape')
    expect(file_tools).to_be_focused()


def test_checklist_ticks_counts_and_closes(page, server):
    plan = plans.create_plan(server.root, {'title': 'Plant the tarts', 'description':
        'Give them a line.\n\n## Checklist\n\n- [x] Add the tray (~15m)\n\n- [ ] Draft the reply (~30m)\n  - Keep it a glance.\n\n'
        '- [ ] Check the Timeline (~1h)\n\n- [ ] Reread it'})
    path = server.root / plan['path']
    page.goto(f"{server.base_url}#/plan/{plan['number']}")
    root = page.locator('#planPageRoot')
    count = root.locator('.plan-steps-count')
    steps = root.locator('li.plan-step')
    numbers = steps.locator('.plan-step-number')
    expect(count).to_have_text('1 of 4 done · 3 left · about 1.5 h')
    expect(numbers).to_have_count(0)
    expect(steps.nth(1)).to_have_attribute('aria-current', 'step')
    expect(steps.nth(1).locator('.plan-step-body')).not_to_contain_text('~30m')
    expect(steps.nth(1).locator('.plan-step-time')).to_have_text('~30m')
    draft = root.get_by_label('New comment')
    draft.fill('Leave this draft alone.')

    box = root.get_by_role('checkbox', name='Draft the reply')
    box.focus()
    page.keyboard.press('Space')
    expect(count).to_have_text('2 of 4 done · 2 left · about 1 h')
    expect(steps.nth(2)).to_have_attribute('aria-current', 'step')
    expect(root.locator('li.is-next')).to_have_count(1)
    # Quick clicks all reach the file, and nothing is redrawn under the writer.
    root.get_by_role('checkbox', name='Check the Timeline').click()
    root.get_by_role('checkbox', name='Reread it').click()
    expect(count).to_have_text('All 4 done')
    expect(numbers).to_have_count(0)
    expect(root.locator('.plan-steps-done')).to_be_visible()
    for _ in range(50):
        if '- [ ]' not in path.read_text():
            break
        page.wait_for_timeout(100)
    assert path.read_text().count('- [x]') == 4 and '(~30m)' in path.read_text()
    expect(draft).to_have_value('Leave this draft alone.')

    root.get_by_role('button', name='Close plan').click()
    expect(root.get_by_label('Plan status')).to_have_value('closed')
    expect(root.locator('.plan-steps-done')).to_have_count(0)
    expect(draft).to_have_value('Leave this draft alone.')
    assert plans.get_plan(server.root, plan['number'])['status'] == 'closed'


def test_plan_checklist_numbers_follow_the_markdown_list_type(page, server):
    plan = plans.create_plan(server.root, {'title': 'Revise the opening', 'description':
        '## Ordered\n\n1. [x] Read the opening scene.\n2. [ ] Tighten the dialogue.\n3. [ ] Check the transition.\n\n'
        '## Bullets\n\n- [x] Confirm the first beat.\n- [ ] Review the second beat.\n\n'
        '## Continued\n\n7. [ ] Reread the ending.\n8. A reference note.\n9. [ ] Check the next scene.'})
    page.goto(f"{server.base_url}#/plan/{plan['number']}")
    root = page.locator('#planPageRoot')
    numbers = root.locator('.plan-step-number')
    expect(numbers).to_have_text(['1.', '2.', '3.', '7.', '9.'])
    expect(root.locator('ul.plan-steps .plan-step-number')).to_have_count(0)
    expect(root.get_by_role('checkbox', name='Confirm the first beat.')).to_be_checked()
    expect(root.get_by_role('checkbox', name='Check the next scene.')).to_have_accessible_description('Step 9')

    step = root.get_by_role('checkbox', name='Tighten the dialogue.')
    expect(step).to_have_accessible_description('Step 2')
    step.press('Space')
    expect(step).to_be_checked()
    expect(page.locator('#sidebarFileToast')).to_contain_text('Step done. Saved.')
    expect(numbers).to_have_text(['1.', '2.', '3.', '7.', '9.'])
    assert '2. [x] Tighten the dialogue.' in plans.get_plan(server.root, plan['number'])['description']


def test_ticking_a_step_says_it_saved_and_can_be_undone(page, server):
    plan = plans.create_plan(server.root, {'title': 'Plant the tarts', 'description': '- [ ] Add the tray\n- [ ] Draft the reply'})
    page.goto(f"{server.base_url}#/plan/{plan['number']}")
    root = page.locator('#planPageRoot')
    count = root.locator('.plan-steps-count')
    toast = page.locator('#sidebarFileToast')
    box = root.get_by_role('checkbox', name='Add the tray')

    def saved():
        return [s['checked'] for s in plans.get_plan(server.root, plan['number'])['steps']]
    box.click()
    expect(toast).to_contain_text('Step done. Saved.')
    assert saved() == [True, False]
    toast.get_by_role('button', name='Undo').click()
    expect(toast).to_have_text('Undone.')
    expect(box).not_to_be_checked()
    expect(box).to_be_focused()
    assert saved() == [False, False]
    # Undo still works once the plan has been redrawn.
    box.click()
    expect(toast).to_contain_text('Step done. Saved.')
    root.get_by_role('button', name='Edit plan description').click()
    root.get_by_role('button', name='Cancel').click()
    expect(count).to_have_text('1 of 2 done · 1 left')
    toast.get_by_role('button', name='Undo').click()
    expect(count).to_have_text('0 of 2 done · 2 left')
    assert saved() == [False, False]


def test_ticking_a_step_changed_on_disk_reloads_the_plan(page, server):
    plan = plans.create_plan(server.root, {'title': 'Plant the tarts', 'description': '- [ ] Add the tray\n- [ ] Draft the reply'})
    path = server.root / plan['path']
    page.goto(f"{server.base_url}#/plan/{plan['number']}")
    root = page.locator('#planPageRoot')
    expect(root.locator('.plan-steps-count')).to_have_text('0 of 2 done · 2 left')

    def edit_then_send(route):
        path.write_text(path.read_text().replace('- [ ] Add the tray', '- [ ] Ask the Queen\n- [ ] Add the tray'))
        route.continue_()
    page.route('**/api/plans/step', edit_then_send)
    root.get_by_role('checkbox', name='Add the tray').click()
    expect(root.locator('.plan-steps-count')).to_have_text('0 of 3 done · 3 left')
    assert '- [x]' not in path.read_text()


def test_plans_list_shows_the_next_step_and_what_is_left(page, server):
    plans.create_plan(server.root, {'title': 'Plant the tarts', 'description':
        'Why.\n\n- [x] Add the tray\n- [ ] Draft **the reply** (~30m)\n- [ ] Reread it'})
    plans.create_plan(server.root, {'title': 'Trim the fall', 'description': '- [x] Cut the aside'})
    plans.create_plan(server.root, {'title': 'A second grin', 'description': 'In the courtroom.'})
    _open_plans(page, server)
    row = page.locator('.plan-list-row', has_text='Plant the tarts')
    expect(row.locator('.plan-row-next')).to_have_text('Next:Draft the reply')
    expect(row.locator('.plan-row-steps')).to_have_text('2 of 3 steps left · about 30 min')
    done = page.locator('.plan-list-row', has_text='Trim the fall')
    expect(done).to_contain_text('Every step is done. Ready to close.')
    plain = page.locator('.plan-list-row', has_text='A second grin')
    expect(plain.locator('.plan-row-summary')).to_have_text('In the courtroom.')
    expect(plain.locator('.plan-row-steps')).to_have_count(0)


def test_links_to_files_added_after_the_page_loaded(page, server):
    """A link to a file an agent just made works with no reload, and never
    disturbs a comment being written."""
    scene = next((server.root / 'manuscript').rglob('*.md'))
    new_scene = scene.with_name('99-brand-new.md')
    link = new_scene.relative_to(server.root).as_posix()
    plan = plans.create_plan(server.root, {'title': 'Plant the tarts', 'description':
        f'- [ ] Follow [the next plan](plans/PL-1002.md)\n- [ ] Reread [the new scene]({link})\n- [ ] See [nothing](plans/PL-9999.md)'})
    page.goto(f"{server.base_url}#/plan/{plan['number']}")
    root = page.locator('#planPageRoot')
    links = root.locator('.plan-step-body a')
    expect(root.locator('li.plan-step')).to_have_count(3)
    expect(links).to_have_count(0)
    page.evaluate('window.__same = true')

    draft = root.get_by_label('New comment')
    draft.fill('Leave this draft alone.')
    assert plans.create_plan(server.root, {'title': 'The next plan'})['number'] == 'PL-1002'
    new_scene.write_text('---\ntitle: Brand new\n---\n\nA first line.\n\nA second line.\n', encoding='utf-8')
    page.wait_for_function('p => p.every(x => repoFileByPath[x])', arg=['plans/PL-1002.md', link])
    expect(draft).to_have_value('Leave this draft alone.')
    expect(root.locator('#planDiskChangeNotice')).to_be_hidden()
    draft.fill('')
    expect(links).to_have_text(['the next plan', 'the new scene'])

    links.nth(1).click()
    expect(page.locator('#sceneProseHost')).to_contain_text('A second line.')
    page.go_back()
    links.nth(0).click()
    expect(root.locator('.plan-title')).to_have_text('The next plan')
    assert page.evaluate('window.__same') is True
