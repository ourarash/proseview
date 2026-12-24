"""Selection, inline previews, guarded batches and Undo in the real browser."""
import shutil

import pytest

pytest.importorskip('playwright.sync_api')
from playwright.sync_api import expect

from proseview.wrapping import wrapping_equivalent
from .test_browser_e2e import open_scene, append_to_paragraph

pytestmark = pytest.mark.e2e_browser

A = 'ch01/01-opening.md'
B = 'ch01/02-companion.md'
C = 'ch02/01-return.md'
D = 'ch02/02-quiet.md'
E = 'ch02/03-letter.md'
PROSE = ('She left the *folded letter* beside the window and waited for the sound of footsteps '
         'to reach the quiet landing. Nobody came to the door, so she read the first page '
         'again and put it back exactly where she had found it.')


@pytest.fixture
def bulk_book(repo):
    shutil.rmtree(repo/'manuscript')
    files = {}
    for rel, title, body in [(A,'Opening',PROSE), (B,'Companion',PROSE + '\n\n```text\nKeep this exactly.\n```'),
                             (C,'Return',PROSE), (D,'Quiet','A short paragraph.'),
                             (E,'Letter',PROSE + '  \nKeep this hard break.')]:
        raw = '---\ntitle: ' + title + '\nchapter: ' + ('1' if rel.startswith('ch01') else '2') + '\n---\n\n# ' + title + '\n\n' + body + '\n'
        data = raw.replace('\n','\r\n').encode() if rel == C else raw.encode()
        path = repo/'manuscript'/rel; path.parent.mkdir(parents=True,exist_ok=True); path.write_bytes(data)
        files[rel] = data
    return files


def _open(page):
    page.locator('#sceneMoreBtn').click()
    page.get_by_role('button',name='Rewrap scenes…',exact=True).click()
    expect(page.locator('#bulkWrapList [data-bulk-scene]')).to_have_count(5)
    expect(page.locator('#bulkWrapScan')).to_be_enabled()
    return page.get_by_role('dialog',name='Rewrap scenes',exact=True)


def _all_and_scan(page):
    page.locator('#bulkWrapAll').click()
    page.locator('#bulkWrapScan').click()
    expect(page.locator('#bulkWrapApply')).to_be_enabled()


def test_chapter_selection_preview_subset_apply_and_durable_undo(page,bulk_book,server):
    open_scene(page,server)
    doc = page.evaluate('_pmView.state.doc.toJSON()')
    dialog = _open(page)
    expect(dialog).to_be_visible()
    expect(page.locator('[data-bulk-chapter="ch01"]')).to_be_checked()
    expect(page.locator('[data-bulk-chapter="ch02"]')).not_to_be_checked()
    page.locator('[data-bulk-scene="'+A+'"]').uncheck()
    assert page.locator('[data-bulk-chapter="ch01"]').evaluate('e => e.indeterminate')
    _all_and_scan(page)
    expect(page.locator('#bulkWrapStatus')).to_have_text('3 scenes · 3 paragraphs · 0 words changed')
    expect(page.locator('[data-bulk-scene="'+D+'"]').locator('..')).to_contain_text('Quiet')
    expect(page.locator('[data-bulk-scene-row="'+D+'"]')).to_contain_text('No changes')
    expect(page.locator('[data-bulk-scene-row="'+E+'"]')).to_contain_text('Kept as written')
    expect(page.locator('[data-bulk-scene="'+D+'"]').first).to_be_disabled()
    row = dialog.locator('[data-bulk-scene-row="'+A+'"]')
    row.locator('summary').click()
    expect(row.locator('.bulk-wrap-source code')).to_contain_text('*folded letter*')
    assert '\n' in row.locator('.bulk-wrap-source code').inner_text().strip()
    row.get_by_role('button',name='Current',exact=True).click()
    assert row.locator('.bulk-wrap-source code').inner_text().strip() == PROSE
    page.locator('[data-bulk-scene="'+B+'"]').uncheck()
    page.locator('#bulkWrapApply').click()
    expect(page.locator('#bulkWrapUndo')).to_be_enabled()
    expect(page.locator('#bulkWrapStatus')).to_have_text('Rewrapped 2 scenes · 0 words changed.')
    for rel in [A,C]:
        after = server.scene_path(rel).read_bytes()
        assert after != bulk_book[rel]
        assert wrapping_equivalent(bulk_book[rel].decode(),after.decode())
    assert server.scene_path(B).read_bytes() == bulk_book[B]
    assert page.evaluate('_pmView.state.doc.toJSON()') == doc
    page.locator('#bulkWrapClose').click()
    expect(dialog).to_be_hidden()
    _open(page)
    expect(page.locator('#bulkWrapPrevious')).to_have_text('Previous batch · 2 scenes · 80 columns')
    page.locator('#bulkWrapUndo').click()
    expect(page.locator('#bulkWrapStatus')).to_have_text('Restored the original wrapping in 2 scenes.')
    for rel, data in bulk_book.items():
        assert server.scene_path(rel).read_bytes() == data
    page.keyboard.press('Escape')
    expect(dialog).to_be_hidden()
    expect(page.locator('#sceneModal')).to_be_visible()


def test_batch_keeps_a_scene_changed_after_scan(page,bulk_book,server):
    open_scene(page,server)
    dialog = _open(page)
    _all_and_scan(page)
    newer = bulk_book[A] + b'\nNew prose from another editor.\n'
    server.scene_path(A).write_bytes(newer)
    page.locator('#bulkWrapApply').click()
    expect(page.locator('#bulkWrapDone')).to_be_enabled()
    expect(dialog.locator('[data-bulk-scene-row="'+A+'"]')).to_contain_text('Changed since the scan')
    assert server.scene_path(A).read_bytes() == newer
    page.locator('#bulkWrapUndo').click()
    expect(page.locator('#bulkWrapUndo')).to_be_hidden()
    assert server.scene_path(A).read_bytes() == newer
    assert server.scene_path(B).read_bytes() == bulk_book[B]
    assert server.scene_path(C).read_bytes() == bulk_book[C]


def test_unsaved_draft_is_excluded_and_stays_intact(page,bulk_book,server):
    open_scene(page,server)
    page.keyboard.press('e')
    append_to_paragraph(page,'She left the',' Keep this unsaved sentence.')
    dialog = _open(page)
    expect(page.locator('[data-bulk-scene="'+A+'"]').first).to_be_disabled()
    expect(dialog.locator('[data-bulk-scene-row="'+A+'"]')).to_contain_text('Unsaved draft')
    _all_and_scan(page)
    page.locator('#bulkWrapApply').click()
    expect(page.locator('#bulkWrapDone')).to_be_enabled()
    assert server.scene_path(A).read_bytes() == bulk_book[A]
    assert page.evaluate('_pmDirty && _pmView.state.doc.textContent.includes("Keep this unsaved sentence.")')


def test_width_invalidates_scan_and_phone_dialog_fits(page,bulk_book,server):
    page.set_viewport_size({'width':390,'height':844})
    open_scene(page,server)
    page.evaluate('openBulkWrapping()')
    expect(page.locator('#bulkWrapScan')).to_be_enabled()
    _all_and_scan(page)
    page.locator('#bulkWrapWidth').select_option('72')
    expect(page.locator('#bulkWrapApply')).to_be_hidden()
    expect(page.locator('#bulkWrapScan')).to_be_enabled()
    page.locator('#bulkWrapScan').click()
    expect(page.locator('#bulkWrapApply')).to_be_enabled()
    page.locator('.bulk-wrap-preview summary').first.click()
    dialog = page.locator('#bulkWrappingDialog')
    box = dialog.bounding_box()
    assert 0 <= box['x'] and box['x'] + box['width'] <= 390
    assert 0 <= box['y'] and box['y'] + box['height'] <= 844
    assert dialog.evaluate('e => e.scrollWidth <= e.clientWidth')


def test_undo_names_a_deleted_scene_after_reopening(page,bulk_book,server):
    open_scene(page,server)
    _open(page)
    _all_and_scan(page)
    page.locator('#bulkWrapApply').click()
    expect(page.locator('#bulkWrapDone')).to_be_enabled()
    page.locator('#bulkWrapClose').click()
    server.scene_path(B).unlink()
    page.evaluate('openBulkWrapping()')
    expect(page.locator('#bulkWrapList [data-bulk-scene]')).to_have_count(4)
    page.locator('#bulkWrapUndo').click()
    expect(page.locator('#bulkWrapDone')).to_be_enabled()
    expect(page.locator('[data-bulk-scene-row="'+B+'"]')).to_contain_text('No such file')
    assert not server.scene_path(B).exists()
    assert server.scene_path(A).read_bytes() == bulk_book[A]
    assert server.scene_path(C).read_bytes() == bulk_book[C]


def test_scene_list_shows_the_shared_skeleton_while_loading(page,bulk_book,server):
    open_scene(page,server)
    held = []
    page.route('**/api/scenes/wrapping/catalog', lambda route: held.append(route))
    page.locator('#sceneMoreBtn').click()
    page.get_by_role('button',name='Rewrap scenes…',exact=True).click()
    lst = page.locator('#bulkWrapList')
    expect(lst.locator('.reentry-skeleton')).to_be_visible()
    expect(lst).to_have_attribute('aria-busy','true')
    expect(lst.locator('.sr-only')).to_have_text('Loading scenes…')
    assert held
    page.unroute('**/api/scenes/wrapping/catalog')
    held[0].continue_()
    expect(lst.locator('[data-bulk-scene]')).to_have_count(5)
    expect(lst.locator('.reentry-skeleton')).to_have_count(0)
    assert lst.get_attribute('aria-busy') is None


def test_a_chapter_folder_in_files_rewraps_that_chapter(page,bulk_book,server):
    page.goto(server.base_url + '/#/tab/outline', wait_until='load')
    # Outline is for planning: rewrapping lives with the files.
    expect(page.locator('#tab-outline').get_by_role('button',name='Rewrap scenes…')).to_have_count(0)
    page.get_by_role('button',name='More actions for ch02',exact=True).click()
    page.get_by_role('menuitem',name='Rewrap this chapter…',exact=True).click()
    expect(page.get_by_role('dialog',name='Rewrap scenes',exact=True)).to_be_visible()
    expect(page.locator('#bulkWrapList [data-bulk-scene]')).to_have_count(5)
    expect(page.locator('#bulkWrapList [data-bulk-scene]:checked')).to_have_count(3)
    for rel in (C, D, E):
        expect(page.locator(f'#bulkWrapList [data-bulk-scene="{rel}"]')).to_be_checked()
