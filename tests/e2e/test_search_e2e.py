"""Search scopes and safe navigation through an unsaved writing session."""
from pathlib import Path

import pytest

pytest.importorskip('playwright.sync_api')
from playwright.sync_api import expect

from .conftest import (
    ANNOTATED_SCENE_REL, BARE_SCENE_REL, SCENE_REL, _close_open_pages, _start_server, _stop_server,
)
from .test_browser_e2e import (
    TYPED, _editor_text, _stage_unsaved_edit, open_dashboard, open_scene,
    search_for, search_groups, search_rows,
)

pytestmark = pytest.mark.e2e_browser


@pytest.fixture
def crowded_search_server(repo: Path, agent_bin: Path, fake_home: Path):
    (repo / '.proseview.yaml').write_text('target_words: 80000\n', encoding='utf-8')
    chapter = repo / 'manuscript' / 'ch04'
    chapter.mkdir(exist_ok=True)
    for index in range(35):
        (chapter / f'{index:02d}-orchard.md').write_text(
            f'---\ntitle: Orchard {index}\nchapter: 4\npov: Rena\n---\n\n'
            'Rena walked through the glass orchard before dawn.\n', encoding='utf-8',
        )
    server = _start_server(repo, agent_bin, fake_home)
    try:
        yield server
    finally:
        _close_open_pages()
        _stop_server(server)


def _choose_scope(page, label):
    page.get_by_role('group', name='Search scope').get_by_role('button', name=label, exact=True).click()


def _request_other_file(page):
    page.keyboard.press('ControlOrMeta+k')
    search_for(page, 'check_continuity')
    expect(search_rows(page).first).to_contain_text('check_continuity')
    page.keyboard.press('Enter')
    expect(page.get_by_role('button', name='Save and open', exact=True)).to_be_visible()


def test_prose_scope_finds_matches_that_metadata_crowds_out(page, crowded_search_server):
    open_dashboard(page, crowded_search_server)
    search_for(page, 'Rena')
    expect(search_rows(page)).to_have_count(30)
    assert 'IN PROSE' not in search_groups(page)

    _choose_scope(page, 'Prose')

    expect(search_rows(page)).to_have_count(30)
    assert search_groups(page) == ['IN PROSE']
    expect(page.locator('#searchBox')).to_have_value('Rena')
    expect(page.locator('.search-more')).to_be_visible()
    expect(page.get_by_role('button', name='Prose', exact=True)).to_have_attribute('aria-pressed', 'true')
    # Switching back keeps the query and restores the other result categories.
    _choose_scope(page, 'All')
    expect(page.locator('#searchResults .search-group-label').first).not_to_have_text('In prose')


@pytest.mark.parametrize(('scope', 'query', 'group'), [
    ('Scenes', 'Rena', 'SCENES'),
    ('Prose', 'slow algebra', 'IN PROSE'),
    ('Notes & TODOs', 'Tighten this opening', 'TODOS'),
    ('Notes & TODOs', 'should not know about the safe', 'NOTES'),
    ('Files', 'book-plan', 'FILES'),
])
def test_scope_filters_the_query_without_losing_it(page, shared_server, scope, query, group):
    open_dashboard(page, shared_server)
    search_for(page, query)
    _choose_scope(page, scope)
    expect(search_rows(page).first).to_be_visible()
    assert search_groups(page) == [group]
    expect(page.locator('#searchBox')).to_have_value(query)
    expect(page.locator('#searchBox')).to_be_focused()


def test_scenes_scope_matches_filename_suffixes_and_paths(page, shared_server):
    open_dashboard(page, shared_server)
    search_for(page, 'BARE.md')
    expect(search_rows(page)).to_have_count(1)
    assert search_groups(page) == ['FILES']

    _choose_scope(page, 'Scenes')
    expect(search_rows(page)).to_have_count(1)
    assert search_groups(page) == ['SCENES']
    expect(search_rows(page).first).to_contain_text(BARE_SCENE_REL)
    expect(search_rows(page).first.locator('.search-hit')).to_have_text('bare.md')

    page.locator('#searchBox').fill(BARE_SCENE_REL)
    expect(search_rows(page).first.locator('.search-hit')).to_have_text(BARE_SCENE_REL)
    search_rows(page).first.click()
    expect(page.locator('#modalTitle')).to_contain_text(BARE_SCENE_REL)


def test_scope_can_be_chosen_by_keyboard_and_escape_dismisses_it(page, shared_server):
    open_dashboard(page, shared_server)
    page.keyboard.press('ControlOrMeta+k')
    expect(page.locator('#searchBox')).to_be_focused()
    page.get_by_role('button', name='Prose', exact=True).focus()
    page.keyboard.press('Enter')
    expect(page.locator('#searchBox')).to_be_focused()
    search_for(page, 'zz-no-prose-match')
    expect(page.locator('.search-empty-hint')).to_contain_text('No matches in Prose')
    page.locator('#searchScopes').get_by_role('button', name='Files', exact=True).focus()
    page.keyboard.press('Escape')
    expect(page.locator('#searchPalette')).to_be_hidden()


def test_search_finds_unsaved_prose_and_jumps_without_replacing_the_editor(page, server):
    before = _stage_unsaved_edit(page, server)
    page.evaluate('window.searchOriginalView = _pmView')
    page.keyboard.press('ControlOrMeta+k')
    search_for(page, TYPED.strip())
    _choose_scope(page, 'Prose')
    expect(search_rows(page).first).to_contain_text('Current draft')

    search_rows(page).first.click()

    expect(page.locator('#searchPalette')).to_be_hidden()
    assert page.evaluate('_pmView === window.searchOriginalView && _pmEditMode && _pmDirty')
    expect(page.locator('#sceneProseHost .para-flash')).to_contain_text(TYPED.strip())
    assert server.scene_path().read_text(encoding='utf-8') == before
    page.keyboard.press('ControlOrMeta+z')
    expect(page.locator('#sceneProseHost')).not_to_contain_text(TYPED.strip())


@pytest.mark.parametrize('destination', ['scene', 'file'])
def test_save_and_open_writes_the_draft_then_opens_the_chosen_result(page, server, destination):
    _stage_unsaved_edit(page, server)
    if destination == 'file':
        _request_other_file(page)
    else:
        page.keyboard.press('ControlOrMeta+k')
        search_for(page, '03-annotated')
        expect(search_rows(page).first).to_contain_text('03-annotated')
        page.keyboard.press('Enter')

    page.get_by_role('button', name='Save and open', exact=True).click()

    if destination == 'file':
        expect(page.locator('#filePreviewTitle')).to_have_text('scripts/check_continuity.py')
    else:
        expect(page.locator('#modalTitle')).to_contain_text(ANNOTATED_SCENE_REL)
    expect(page.locator('#searchPalette')).to_be_hidden()
    assert TYPED.strip() in server.scene_path().read_text(encoding='utf-8')


def test_keep_editing_cancels_the_destination_and_preserves_the_draft(page, server):
    before = _stage_unsaved_edit(page, server)
    _request_other_file(page)
    page.get_by_role('button', name='Keep editing', exact=True).click()
    expect(page.locator('#searchPalette')).to_be_hidden()
    assert page.evaluate('_pmEditMode && _pmDirty')
    assert TYPED.strip() in _editor_text(page)
    assert server.scene_path().read_text(encoding='utf-8') == before
    expect(page.locator('#sceneProseHost .ProseMirror')).to_be_focused()


def test_failed_save_keeps_the_result_and_draft_available_for_retry(page, server):
    before = _stage_unsaved_edit(page, server)
    _request_other_file(page)
    page.route('**/save-scene', lambda route: route.fulfill(json={'ok': False, 'error': 'Test save refusal'}))
    page.get_by_role('button', name='Save and open', exact=True).click()
    expect(page.locator('#searchNavigationWarning')).to_contain_text('save did not finish')
    expect(page.get_by_role('button', name='Save and open', exact=True)).to_be_enabled()
    assert page.evaluate('_pmEditMode && _pmDirty')
    assert TYPED.strip() in _editor_text(page)
    assert server.scene_path().read_text(encoding='utf-8') == before

    page.unroute('**/save-scene')
    page.get_by_role('button', name='Save and open', exact=True).click()
    expect(page.locator('#filePreviewTitle')).to_have_text('scripts/check_continuity.py')
    assert TYPED.strip() in server.scene_path().read_text(encoding='utf-8')


def test_conflicting_save_stays_on_the_draft_and_preserves_the_disk_version(page, server):
    before = _stage_unsaved_edit(page, server)
    _request_other_file(page)
    external = before + '\nAn external editor changed this scene.\n'
    server.scene_path().write_text(external, encoding='utf-8')
    page.get_by_role('button', name='Save and open', exact=True).click()
    expect(page.get_by_role('alertdialog', name='Scene changed on disk')).to_be_visible()
    assert page.evaluate('_pmEditMode && _pmDirty')
    assert TYPED.strip() in _editor_text(page)
    assert server.scene_path().read_text(encoding='utf-8') == external
    assert page.evaluate("document.documentElement.dataset.view") == 'scene'


def test_newer_edits_during_save_prevent_the_search_continuation(page, server):
    _stage_unsaved_edit(page, server)
    _request_other_file(page)
    held = []
    page.route('**/save-scene', lambda route: held.append(route))
    page.get_by_role('button', name='Save and open', exact=True).click()
    page.wait_for_function('_pmSaveInFlight')
    page.evaluate("_pmView.dispatch(_pmView.state.tr.insertText(' A later unsaved sentence.'))")
    assert held
    held[0].continue_()
    expect(page.locator('#searchNavigationWarning')).to_contain_text('newer edits')
    assert page.evaluate('_pmEditMode && _pmDirty')
    assert 'A later unsaved sentence.' in _editor_text(page)
    assert 'A later unsaved sentence.' not in server.scene_path().read_text(encoding='utf-8')
    assert TYPED.strip() in server.scene_path().read_text(encoding='utf-8')


def test_closing_search_cancels_the_continuation_of_an_inflight_save(page, server):
    _stage_unsaved_edit(page, server)
    _request_other_file(page)
    held = []
    page.route('**/save-scene', lambda route: held.append(route))
    page.get_by_role('button', name='Save and open', exact=True).click()
    page.wait_for_function('_pmSaveInFlight')
    page.keyboard.press('Escape')
    assert held
    held[0].continue_()
    page.wait_for_function('!_pmSaveInFlight')
    assert page.evaluate("document.documentElement.dataset.view") == 'scene'
    expect(page.locator('#modalTitle')).to_contain_text(SCENE_REL)
    assert TYPED.strip() in server.scene_path().read_text(encoding='utf-8')


def test_save_and_open_also_preserves_a_note_draft(page, server):
    open_dashboard(page, server)
    search_for(page, 'book-plan')
    expect(search_rows(page).first).to_contain_text('book-plan')
    page.keyboard.press('Enter')
    expect(page.locator('#filePreviewTitle')).to_have_text('plans/book-plan.md')
    page.locator('#filePreviewEditBtn').click()
    page.wait_for_function('fileEditActive() && (fileEdit.view || fileEdit.textarea)')
    page.evaluate("() => { if (fileEdit.view) fileEdit.view.focus(); else fileEdit.textarea.focus(); }")
    page.keyboard.insert_text('A note draft kept by search. ')
    page.wait_for_function('fileEdit.dirty')
    # Opening this same file must leave its editor and unsaved text intact.
    page.keyboard.press('ControlOrMeta+k')
    search_for(page, 'book-plan')
    expect(search_rows(page).first).to_contain_text('book-plan')
    page.keyboard.press('Enter')
    expect(page.locator('#searchPalette')).to_be_hidden()
    assert page.evaluate('fileEdit.dirty')
    page.keyboard.press('ControlOrMeta+k')
    search_for(page, '01-opening')
    expect(search_rows(page).first).to_contain_text('01-opening')
    page.keyboard.press('Enter')
    page.get_by_role('button', name='Save and open', exact=True).click()
    expect(page.locator('#modalTitle')).to_contain_text(SCENE_REL)
    assert 'A note draft kept by search.' in (server.root/'plans/book-plan.md').read_text(encoding='utf-8')


def test_save_and_open_preserves_a_paragraph_source_draft(page, server):
    open_scene(page, server)
    page.locator('.source-wrap-gutter').first.click()
    page.get_by_role('button', name='Edit paragraph Markdown', exact=True).click()
    page.get_by_role('textbox', name='Paragraph Markdown', exact=True).fill('A paragraph source draft kept by search.')
    _request_other_file(page)
    page.get_by_role('button', name='Save and open', exact=True).click()
    expect(page.locator('#filePreviewTitle')).to_have_text('scripts/check_continuity.py')
    assert 'A paragraph source draft kept by search.' in server.scene_path().read_text(encoding='utf-8')


def test_a_note_keeps_new_typing_after_search_is_closed_during_save(page, server):
    open_dashboard(page, server)
    search_for(page, 'book-plan')
    expect(search_rows(page).first).to_contain_text('book-plan')
    page.keyboard.press('Enter')
    page.locator('#filePreviewEditBtn').click()
    page.wait_for_function('fileEdit.view || fileEdit.textarea')
    page.evaluate('() => { if (fileEdit.view) fileEdit.view.focus(); else fileEdit.textarea.focus(); }')
    page.keyboard.insert_text('An earlier note change. ')
    _request_other_file(page)
    held = []
    page.route('**/api/files/save', lambda route: held.append(route))
    page.get_by_role('button', name='Save and open', exact=True).click()
    page.wait_for_function('fileEdit.saving')
    page.keyboard.press('Escape')
    page.keyboard.insert_text('A later note change. ')
    assert held
    held[0].continue_()
    page.wait_for_function('!fileEdit.saving')
    assert page.evaluate("fileEditActive() && fileEdit.dirty && fileEditContent().includes('A later note change.')")
    note = server.root/'plans/book-plan.md'
    assert 'An earlier note change.' in note.read_text(encoding='utf-8')
    assert 'A later note change.' not in note.read_text(encoding='utf-8')
    page.unroute('**/api/files/save')
    page.keyboard.press('ControlOrMeta+s')
    page.wait_for_function('!fileEditActive()')
    assert 'A later note change.' in note.read_text(encoding='utf-8')


def test_saving_config_from_search_keeps_the_destination_across_reload(page, crowded_search_server):
    server = crowded_search_server
    open_dashboard(page, server)
    search_for(page, '.proseview.yaml')
    expect(search_rows(page).first).to_contain_text('.proseview.yaml')
    page.keyboard.press('Enter')
    expect(page.locator('#filePreviewTitle')).to_have_text('.proseview.yaml')
    page.locator('#filePreviewEditBtn').click()
    page.wait_for_function('fileEdit.textarea')
    field = page.locator('#filePreviewBody textarea')
    field.fill(field.input_value() + '\n# Kept by Save and open.\n')
    page.keyboard.press('ControlOrMeta+k')
    search_for(page, '01-opening')
    expect(search_rows(page).first).to_contain_text('01-opening')
    page.keyboard.press('Enter')
    page.get_by_role('button', name='Save and open', exact=True).click()
    expect(page.locator('#modalTitle')).to_contain_text(SCENE_REL)
    page.wait_for_load_state('load')
    expect(page.locator('#modalTitle')).to_contain_text(SCENE_REL)
    assert 'Kept by Save and open.' in (server.root/'.proseview.yaml').read_text(encoding='utf-8')


@pytest.mark.parametrize(('width', 'height', 'zoom'), [(512, 500, 1), (1024, 768, 2)])
def test_scopes_and_save_actions_fit_a_compact_workspace(page, server, width, height, zoom):
    page.set_viewport_size({'width': width, 'height': height})
    page.add_init_script("localStorage.setItem('proseview-theme', 'graphite-dark')")
    _stage_unsaved_edit(page, server)
    if zoom != 1:
        page.evaluate("document.body.style.zoom = '2'")
        page.wait_for_function("document.documentElement.dataset.cssZoom === 'true'")
    _request_other_file(page)
    for selector in ('#searchMenu', '#searchScopes', '.search-save-open', '.search-keep-editing'):
        box = page.locator(selector).bounding_box()
        assert box and box['x'] >= 0 and box['y'] >= 0
        assert box['x'] + box['width'] <= width + 1
        assert box['y'] + box['height'] <= height + 1
    page.get_by_role('button', name='Keep editing', exact=True).click()
    assert page.evaluate('_pmEditMode && _pmDirty')
