"""A paragraph's source can be saved in reading mode without rewriting peers."""
import pytest

pytest.importorskip('playwright.sync_api')
from playwright.sync_api import expect

from .test_browser_e2e import open_scene

PARA = ('She left the *folded letter* beside the window and waited for the sound of footsteps '
        'to reach the quiet landing. Nobody came to the door, so she read the first page '
        'again and put it back exactly where she had found it.')
RAW = '---\ntitle: Source\nchapter: 1\n---\n\n# Source\n\n' + PARA + '\n\n<!-- NOTE: keep this -->\n\n' + PARA + '\n\nA short paragraph\nwith a source break.\n'


@pytest.fixture
def paragraph_scene(repo):
    path = repo/'manuscript/ch01/01-opening.md'
    path.write_text(RAW)
    return path


def _source(page,server,index=0):
    open_scene(page,server)
    page.locator('.source-wrap-gutter').nth(index).click()
    expect(page.get_by_role('region',name='Paragraph Markdown source')).to_be_visible()
    expect(page.get_by_role('button',name='Rewrap this paragraph',exact=True)).to_be_enabled()


pytestmark = pytest.mark.e2e_browser


def test_rewrap_only_one_of_two_identical_paragraphs(page,paragraph_scene,server):
    _source(page,server,index=1)
    page.get_by_role('button',name='Rewrap this paragraph',exact=True).click()
    expect(page.get_by_role('button',name='Undo paragraph change')).to_be_enabled()
    before,tail = RAW.rsplit(PARA,1)
    current = paragraph_scene.read_text()
    assert current.startswith(before)
    assert current.endswith(tail)
    assert current.count(PARA) == 1
    assert page.evaluate('!_pmEditMode')
    page.get_by_role('button',name='Undo paragraph change').click()
    expect(page.get_by_role('button',name='Rewrap this paragraph',exact=True)).to_be_enabled()
    assert paragraph_scene.read_text() == RAW


def test_raw_words_markup_and_manual_wrap_save_outside_edit_mode(page,paragraph_scene,server):
    _source(page,server,index=1)
    page.get_by_role('button',name='Edit paragraph Markdown',exact=True).click()
    field = page.get_by_role('textbox',name='Paragraph Markdown',exact=True)
    text = 'She kept the **opened letter**\nbeside the window with `inline code`.'
    field.fill(text)
    assert page.evaluate('!_pmEditMode')
    assert paragraph_scene.read_text() == RAW
    page.get_by_role('button',name='Save paragraph',exact=True).click()
    expect(field).to_have_count(0)
    assert paragraph_scene.read_text() == RAW.rsplit(PARA,1)[0] + text + RAW.rsplit(PARA,1)[1]
    expect(page.locator('#sceneProseHost strong')).to_have_text('opened letter')
    page.get_by_role('button',name='Undo paragraph change').click()
    expect(page.locator('#sceneProseHost strong')).to_have_count(0)
    assert paragraph_scene.read_text() == RAW


def test_cancel_and_invalid_blocks_keep_the_file(page,paragraph_scene,server):
    _source(page,server)
    page.get_by_role('button',name='Edit paragraph Markdown',exact=True).click()
    field = page.get_by_role('textbox',name='Paragraph Markdown',exact=True)
    field.fill('# A heading\n\nA second paragraph.')
    expect(page.get_by_role('button',name='Save paragraph',exact=True)).to_be_disabled()
    expect(page.locator('#paragraphSourceStatus')).to_contain_text('one paragraph')
    page.locator('#paragraphSourceCancel').click()
    expect(field).to_have_count(0)
    assert paragraph_scene.read_text() == RAW


def test_draft_survives_external_change_and_save_conflict(page,paragraph_scene,server):
    _source(page,server)
    page.get_by_role('button',name='Edit paragraph Markdown',exact=True).click()
    field = page.get_by_role('textbox',name='Paragraph Markdown',exact=True)
    field.fill('Keep this independent source draft.')
    external = RAW + '\nNew prose saved in another editor.\n'
    paragraph_scene.write_text(external)
    # The watcher refresh is allowed to run; it must leave the textarea intact.
    page.wait_for_function('() => !!_scenesChangedOnDisk[paths[curIdx]]')
    expect(field).to_have_value('Keep this independent source draft.')
    page.get_by_role('button',name='Save paragraph',exact=True).click()
    expect(page.locator('#paragraphSourceStatus')).to_contain_text('changed on disk')
    expect(field).to_have_value('Keep this independent source draft.')
    assert paragraph_scene.read_text() == external


def test_source_draft_navigation_can_cancel_discard_or_save(page,paragraph_scene,server):
    _source(page,server)
    page.get_by_role('button',name='Edit paragraph Markdown',exact=True).click()
    field = page.get_by_role('textbox',name='Paragraph Markdown',exact=True)
    field.fill('A paragraph changed in source view.')
    page.get_by_role('button',name='Close scene and return to dashboard',exact=True).first.click()
    dialog = page.get_by_role('dialog',name='Unsaved changes')
    expect(dialog).to_be_visible()
    dialog.get_by_role('button',name='Cancel',exact=True).click()
    expect(field).to_have_value('A paragraph changed in source view.')
    page.get_by_role('button',name='Close scene and return to dashboard',exact=True).first.click()
    dialog.get_by_role('button',name='Save',exact=True).click()
    expect(page.locator('#sceneModal')).not_to_be_visible()
    assert 'A paragraph changed in source view.' in paragraph_scene.read_text()


def test_wrap_draft_and_margin_guide_preserve_keyboard_save(page,paragraph_scene,server):
    _source(page,server)
    page.get_by_role('button',name='Edit paragraph Markdown',exact=True).click()
    field = page.get_by_role('textbox',name='Paragraph Markdown',exact=True)
    page.get_by_role('spinbutton',name='Source margin column').fill('72')
    page.get_by_role('button',name='Wrap text',exact=True).click()
    expect(page.get_by_role('button',name='Save paragraph',exact=True)).to_be_enabled()
    assert max(map(len,field.input_value().splitlines())) <= 72
    assert paragraph_scene.read_text() == RAW
    field.focus()
    page.keyboard.press('ControlOrMeta+s')
    expect(field).to_have_count(0)
    assert paragraph_scene.read_text().count(PARA) == 1
    assert page.evaluate('!_pmEditMode')
