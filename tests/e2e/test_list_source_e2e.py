"""List margin ranges open exact, highlighted source including nested items."""
import pytest

pytest.importorskip('playwright.sync_api')
from playwright.sync_api import expect

from .test_browser_e2e import open_scene

pytestmark = pytest.mark.e2e_browser

LIST = ('- Parent *one* with wrapped\n'
        '  text and [a link](note.md).\n'
        '  - Child **two**\n'
        '    - Grandchild `code`\n'
        '  - Child three\n'
        '- Parent four\n\n'
        '  A second paragraph in this item.\n'
        '  - Another nested child')
ORDERED = '1. Numbered parent\n   - Nested bullet\n     - Deeper *bullet*\n2. Next parent'
BEFORE = 'Before the list with **formatting**.'
AFTER = 'After the lists with **formatting**.'


@pytest.fixture
def list_scene(repo):
    prefix = '---\ntitle: List source\n---\n\n# List source\n\n'
    prefix += '\n' * (93-prefix.count('\n'))
    raw = prefix + BEFORE + '\n\n' + LIST + '\n\n' + ORDERED + '\n\n' + AFTER + '\n'
    path = repo/'manuscript/ch01/01-opening.md'
    path.write_text(raw)
    return path, raw


def gutter_for(page, raw, text):
    line = raw[:raw.index(text)].count('\n')+1
    return page.get_by_role('button',name=f'Inspect Markdown source at line {line}',exact=True)


def assert_source(page, raw, text):
    panel = page.get_by_role('region',name='List Markdown source')
    expect(panel).to_be_visible()
    expect(panel.locator('code')).to_have_attribute('data-syntax-state','ready')
    page.wait_for_function('!_sceneWrap.busy')
    assert panel.locator('code').text_content() == text
    first = raw[:raw.index(text)].count('\n')+1
    assert panel.locator('.source-editor-line-number').all_text_contents() == [
        str(first+i) for i in range(len(text.splitlines()))]
    # Lists keep their structure and are edited through the existing scene editor.
    expect(panel.get_by_role('button',name='Rewrap this paragraph')).to_have_count(0)
    expect(panel.get_by_role('button',name='Save paragraph')).to_have_count(0)
    return panel


@pytest.mark.parametrize('marker',['-','*','+'])
def test_bullet_range_opens_the_full_nested_list_with_syntax_and_file_lines(page,list_scene,server,marker):
    path,raw = list_scene
    text = LIST.replace('- ',marker+' ')
    raw = raw.replace(LIST,text)
    path.write_text(raw)
    server.restart()
    open_scene(page,server)
    gutter = gutter_for(page,raw,text)
    gutter.click()
    panel = assert_source(page,raw,text)
    expect(panel.locator('.syntax-emphasis:not(.syntax-punctuation)')).to_have_text('one')
    expect(panel.locator('.syntax-strong:not(.syntax-punctuation)')).to_have_text('two')
    expect(panel.locator('.syntax-code')).to_have_text('code')
    expect(panel.locator('.syntax-url')).to_have_text('note.md')
    lines = gutter.locator('.source-wrap-line').evaluate_all('(els) => els.map(el => el.dataset.sourceLine)')
    assert lines == [panel.locator('.source-editor-line-number').first.text_content(),
                     panel.locator('.source-editor-line-number').last.text_content()]
    expect(gutter).to_be_focused()
    assert path.read_text() == raw


def test_nested_bullets_in_a_numbered_list_open_with_keyboard_and_keep_focus(page,list_scene,server):
    path,raw = list_scene
    open_scene(page,server)
    gutter = gutter_for(page,raw,ORDERED)
    gutter.focus()
    gutter.press('Enter')
    panel = assert_source(page,raw,ORDERED)
    expect(panel.locator('.syntax-emphasis:not(.syntax-punctuation)')).to_have_text('bullet')
    expect(gutter).to_have_attribute('aria-expanded','true')
    expect(gutter).to_be_focused()
    page.keyboard.press('Escape')
    expect(panel).to_have_count(0)
    expect(gutter).to_be_focused()
    expect(page.locator('#sceneModal')).to_be_visible()
    gutter.press('Space')
    assert_source(page,raw,ORDERED)
    gutter.click()
    expect(panel).to_have_count(0)
    assert path.read_text() == raw


@pytest.mark.parametrize('width,zoom,style',[(1500,1,'range'),(390,1,'range'),(1200,2,'first')])
def test_list_source_remains_reachable_with_panes_narrow_width_and_zoom(page,list_scene,server,tmp_path,width,zoom,style):
    path,raw = list_scene
    page.set_viewport_size({'width':width,'height':850})
    open_scene(page,server)
    page.evaluate("""({zoom,style}) => {
        selectTheme('graphite-dark'); setSceneToolbarMode('pinned');
        setSourceLineNumberStyle(style); document.body.style.zoom=String(zoom);
        if (innerWidth > 1300) {setSidebarOpen(true); openDiscuss(document.querySelector('#utilityTabCodex'));}
    }""",{'zoom':zoom,'style':style})
    gutter_for(page,raw,LIST).click()
    panel = assert_source(page,raw,LIST)
    assert panel.evaluate('el => el.scrollWidth <= el.clientWidth')
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
    head = panel.locator('.source-wrap-detail-head').bounding_box()
    assert head and head['y'] >= 0 and head['y']+head['height'] <= 850
    panel.screenshot(path=tmp_path/'nested-list-source.png')
    assert path.read_text() == raw


def test_switching_between_list_and_paragraph_ranges_preserves_paragraph_editing(page,list_scene,server):
    path,raw = list_scene
    open_scene(page,server)
    gutter_for(page,raw,LIST).click()
    assert_source(page,raw,LIST)
    gutter_for(page,raw,AFTER).click()
    expect(page.get_by_role('region',name='List Markdown source')).to_have_count(0)
    page.get_by_role('button',name='Edit paragraph Markdown',exact=True).click()
    field=page.get_by_role('textbox',name='Paragraph Markdown',exact=True)
    field.fill('Keep this unsaved paragraph.')
    gutter_for(page,raw,LIST).click()
    dialog=page.get_by_role('dialog',name='Unsaved changes')
    expect(dialog).to_be_visible()
    dialog.get_by_role('button',name='Cancel',exact=True).click()
    expect(field).to_have_value('Keep this unsaved paragraph.')
    gutter_for(page,raw,LIST).click()
    dialog.get_by_role('button',name='Discard',exact=True).click()
    assert_source(page,raw,LIST)
    assert path.read_text() == raw
