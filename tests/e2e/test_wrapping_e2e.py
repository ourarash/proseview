"""Wrapping controls share the verified formatter and normal save guards."""
import pytest

pytest.importorskip('playwright.sync_api')
from playwright.sync_api import expect

from .test_browser_e2e import open_scene, append_to_paragraph

pytestmark = pytest.mark.e2e_browser

BODY = ('She left the *folded letter* beside the window and waited for the sound of footsteps '
        'to reach the quiet landing. Nobody came to the door, so she read the first page '
        'again and put it back exactly where she had found it.')
RAW = '---\ntitle: Opening\nchapter: 1\nscene: 1\n---\n\n# Opening\n\n' + BODY + '\n\nA short paragraph\nwith a source break.\n'


@pytest.fixture
def wrapping_scene(repo):
    path = repo / 'manuscript/ch01/01-opening.md'
    path.write_text(RAW)
    return path


def _inspect(page):
    if page.locator('#modalSourceBreaksBtn').get_attribute('aria-checked') != 'true':
        page.locator('#sceneMoreBtn').click()
        page.get_by_role('switch', name='Source line breaks').click()
    expect(page.locator('#sceneWrapSummary')).to_have_text('2 paragraphs to rewrap')


def test_read_preview_apply_and_undo_preserve_prose(page, wrapping_scene, server):
    open_scene(page, server)
    doc = page.evaluate('_pmView.state.doc.toJSON()')
    geometry = page.locator('#sceneProseHost .ProseMirror > p').evaluate_all('(els) => els.map(e => [e.offsetWidth,e.offsetHeight])')
    _inspect(page)
    assert geometry == page.locator('#sceneProseHost .ProseMirror > p').evaluate_all('(els) => els.map(e => [e.offsetWidth,e.offsetHeight])')
    expect(page.locator('.source-wrap-mark:not(.source-wrap-paragraph-end)')).to_have_count(1)
    expect(page.locator('.source-wrap-paragraph-end')).to_have_count(2)
    page.locator('.source-wrap-gutter').first.click()
    expect(page.get_by_role('region', name='Paragraph Markdown source')).to_be_visible()
    expect(page.locator('.source-wrap-detail code')).to_contain_text('*folded letter*')
    expect(page.get_by_role('button', name='Rewrapped', exact=True)).to_have_count(0)
    assert page.locator('.source-wrap-detail code').inner_text() == BODY
    page.get_by_role('button', name='Preview Markdown line breaks', exact=True).click()
    expect(page.get_by_role('button', name='Apply wrapping', exact=True)).to_be_enabled()
    assert page.evaluate('_pmView.state.doc.toJSON()') == doc
    page.get_by_role('button', name='Apply wrapping', exact=True).click()
    expect(page.locator('#sceneWrappingStrip')).to_contain_text('Wrapping applied')
    assert wrapping_scene.read_text() != RAW
    assert page.evaluate('_pmView.state.doc.toJSON()') == doc
    assert int(page.locator('#sceneProseHost .ProseMirror > p').last.get_attribute('data-line')) > 11
    page.locator('#sceneWrapUndo').click()
    expect(page.locator('#sceneWrapSummary')).to_have_text('2 paragraphs to rewrap')
    assert wrapping_scene.read_text() == RAW


def test_draft_wrapping_can_be_undone_and_saved(page, wrapping_scene, server):
    open_scene(page, server)
    page.keyboard.press('e')
    page.wait_for_function('() => _pmEditMode')
    page.evaluate("setSceneWrappingMode('preview')")
    expect(page.get_by_role('button', name='Apply to draft', exact=True)).to_be_enabled()
    page.get_by_role('button', name='Apply to draft', exact=True).click()
    expect(page.locator('.scene-edit-save')).to_be_enabled()
    assert wrapping_scene.read_text() == RAW
    page.locator('#sceneWrapUndo').click()
    expect(page.locator('.scene-edit-save')).to_be_disabled()
    page.locator('#sceneWrapPreview').click()
    expect(page.locator('#sceneWrapApply')).to_be_enabled()
    page.locator('#sceneWrapApply').click()
    page.keyboard.press('ControlOrMeta+s')
    page.wait_for_function('() => !_pmEditMode && !_pmSaveInFlight')
    assert BODY not in wrapping_scene.read_text()
    assert '*folded letter*' in wrapping_scene.read_text()
    assert 'A short paragraph with a source break.' in wrapping_scene.read_text()


def test_typing_invalidates_preview_and_retains_new_words(page, wrapping_scene, server):
    open_scene(page, server)
    page.keyboard.press('e')
    page.evaluate("setSceneWrappingMode('preview')")
    expect(page.locator('#sceneWrapApply')).to_be_enabled()
    append_to_paragraph(page, 'She left the', ' Keep this new sentence.')
    expect(page.locator('#sceneWrapPreview')).to_be_enabled()
    page.locator('#sceneWrapPreview').click()
    expect(page.locator('#sceneWrapApply')).to_be_enabled()
    page.locator('#sceneWrapApply').click()
    page.keyboard.press('ControlOrMeta+s')
    page.wait_for_function('() => !_pmEditMode')
    assert 'Keep this new sentence.' in wrapping_scene.read_text().replace('\n', ' ')


def test_phone_has_no_page_overflow_with_inline_source(page, wrapping_scene, server):
    page.set_viewport_size({'width':390,'height':844})
    open_scene(page, server)
    page.evaluate("setSceneWrappingMode('inspect')")
    expect(page.locator('#sceneWrapPreview')).to_be_enabled()
    page.locator('.source-wrap-gutter').first.click()
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')


def test_book_preference_wraps_only_edited_paragraphs_on_save(page, wrapping_scene, server):
    open_scene(page, server)
    page.evaluate("setSceneWrappingMode('preview')")
    expect(page.locator('#sceneWrapApply')).to_be_enabled()
    wrap_on_save = page.get_by_role('checkbox', name='Wrap Markdown on save for this book', exact=True)
    expect(wrap_on_save).to_have_accessible_description(
        'The scene editor wraps new and edited paragraphs at the selected width. '
        'Chat agents are asked to wrap the full scenes they edit.'
    )
    wrap_on_save.check()
    page.wait_for_function('() => _sceneWrap.automatic')
    page.locator('#sceneWrapWidth').select_option('72')
    page.wait_for_function('() => !_sceneWrap.setting && !_sceneWrap.busy')
    page.evaluate('() => _sourcePreferencesSave')
    assert 'wrap_width: 72' in (server.root / '.proseview.yaml').read_text()
    assert 'wrap_on_save: true' in (server.root / '.proseview.yaml').read_text()
    assert wrapping_scene.read_text() == RAW
    page.locator('#sceneWrapCancel').click()
    page.locator('#sceneWrapClose').click()
    page.keyboard.press('e')
    addition = ' A new sentence that makes this paragraph long enough to need deterministic source line wrapping on save.'
    append_to_paragraph(page, 'A short paragraph', addition)
    page.keyboard.press('ControlOrMeta+s')
    page.wait_for_function('() => !_pmEditMode && !_pmSaveInFlight')
    after = wrapping_scene.read_text()
    assert BODY in after  # Untouched overlong paragraph stays exactly as written.
    assert addition.strip() in after.replace('\n', ' ')
    assert addition.strip() not in after
    assert page.evaluate("contents[paths[curIdx]].replace(/\\s+/g,' ').includes('deterministic source')")
