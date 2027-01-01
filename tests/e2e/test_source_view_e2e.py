"""Source defaults, persistence, margin alignment and the independent editor."""
import pytest

pytest.importorskip('playwright.sync_api')
from playwright.sync_api import expect

from .conftest import LARGE_SCENE_REL
from .test_browser_e2e import open_scene
from .test_paragraph_source_e2e import PARA, RAW, paragraph_scene, _source

pytestmark = pytest.mark.e2e_browser


def test_source_defaults_and_explicit_choices_survive_reload_and_restart(page,paragraph_scene,server):
    open_scene(page,server)
    expect(page.locator('#sceneWrappingStrip')).to_be_hidden()
    expect(page.locator('.source-wrap-gutter-range').first).to_be_visible()
    expect(page.locator('.source-wrap-mark')).to_have_count(0)
    page.locator('#sceneMoreBtn').click()
    tools = page.get_by_role('dialog',name='Scene tools')
    numbers = tools.get_by_role('combobox',name='Source line numbers')
    expect(numbers).to_have_value('range')
    expect(tools.get_by_role('switch',name='Source line breaks')).not_to_be_checked()
    numbers.select_option('first')
    tools.get_by_role('switch',name='Source line breaks').click()
    page.evaluate('() => _sourcePreferencesSave')
    settings = (server.root / '.proseview.yaml').read_text()
    assert 'source_line_number_style: first' in settings
    assert 'source_line_breaks: true' in settings
    page.reload()
    page.wait_for_function('() => !!_pmView && !_sceneWrap.busy')
    expect(page.locator('#sceneWrappingStrip')).to_be_visible()
    expect(page.locator('.source-wrap-gutter-range')).to_have_count(0)
    assert page.locator('.source-wrap-mark').count() > 0
    # Restart the process and remove browser preferences: the book is the authority.
    server.restart()
    page.evaluate('localStorage.clear()')
    open_scene(page,server)
    expect(page.locator('#sceneWrappingStrip')).to_be_visible()
    expect(page.locator('.source-wrap-gutter-range')).to_have_count(0)
    page.locator('#sceneMoreBtn').click()
    numbers.select_option('range')
    tools.get_by_role('switch',name='Source line breaks').click()
    page.evaluate('() => _sourcePreferencesSave')
    server.restart()
    page.evaluate('localStorage.clear()')
    open_scene(page,server)
    expect(page.locator('#sceneWrappingStrip')).to_be_hidden()
    expect(page.locator('.source-wrap-gutter-range').first).to_be_visible()
    expect(page.locator('.source-wrap-mark')).to_have_count(0)


def test_reading_position_survives_reload_with_source_view(page,server):
    open_scene(page,server,LARGE_SCENE_REL)
    page.wait_for_function('() => !_sceneWrap.busy')
    page.evaluate("setSourceLineBreaks(true);setSceneToolbarMode('pinned'); document.querySelector('#sceneModal .modal-content').scrollTop = 1650")
    page.evaluate('() => _sourcePreferencesSave')
    page.wait_for_function("() => Math.abs(document.querySelector('#sceneModal .modal-content').scrollTop - 1650) < 3")
    page.evaluate('saveActiveScrollPosition()')
    page.reload()
    page.wait_for_function("() => !!_pmView && !_sceneWrap.busy && Math.abs(document.querySelector('#sceneModal .modal-content').scrollTop - 1650) < 3")
    expect(page.locator('#sceneWrappingStrip')).to_be_visible()


def test_vertical_range_and_single_number_share_the_right_edge(page,paragraph_scene,server):
    open_scene(page,server)
    page.wait_for_function('() => !_sceneWrap.busy')
    single = page.locator('.source-wrap-gutter:not(.source-wrap-gutter-range)').first
    multiple = page.locator('.source-wrap-gutter-range').first
    expect(multiple.locator('.source-wrap-range-stem')).to_be_visible()
    def edge(locator):
        return locator.evaluate('''el => {
            const node = el.lastElementChild || el;
            return node.getBoundingClientRect().right;
        }''')
    assert abs(edge(single)-edge(multiple)) < 1


def test_dotted_column_guide_tracks_the_monospace_text_without_sideways_scroll(page,paragraph_scene,server):
    _source(page,server)
    page.get_by_role('button',name='Edit paragraph Markdown',exact=True).click()
    page.get_by_role('spinbutton',name='Source margin column').fill('72')
    page.evaluate('() => _sourcePreferencesSave')
    assert 'wrap_width: 72' in (server.root / '.proseview.yaml').read_text()
    geometry = page.locator('.source-wrap-column-box').evaluate('''box => {
        const field=box.querySelector('textarea'), guide=box.querySelector('.source-editor-column-guide');
        const style=getComputedStyle(field), canvas=document.createElement('canvas'), ctx=canvas.getContext('2d');
        ctx.font=style.font;
        return {actual:guide.getBoundingClientRect().left-field.getBoundingClientRect().left,
                expected:parseFloat(style.paddingLeft)+72*ctx.measureText('0').width};
    }''')
    assert abs(geometry['actual']-geometry['expected']) < 1
    box = page.locator('.source-wrap-column-box')
    before = box.locator('.source-editor-column-guide').bounding_box()['x']
    field = page.get_by_role('textbox',name='Paragraph Markdown',exact=True)
    field.evaluate('e => { e.scrollLeft=100; e.dispatchEvent(new Event("scroll")); }')
    after = box.locator('.source-editor-column-guide').bounding_box()['x']
    assert field.evaluate('e => e.scrollLeft') == 0
    assert abs(before-after) < 1


def test_outside_click_closes_preview_and_protects_unsaved_source(page,paragraph_scene,server):
    _source(page,server)
    page.locator('#modalTitle').click()
    expect(page.get_by_role('region',name='Paragraph Markdown source')).to_have_count(0)
    page.locator('.source-wrap-gutter').first.click()
    page.get_by_role('button',name='Edit paragraph Markdown',exact=True).click()
    field = page.get_by_role('textbox',name='Paragraph Markdown',exact=True)
    field.fill('Keep my unsaved source changes.')
    page.locator('#modalTitle').click()
    dialog = page.get_by_role('dialog',name='Unsaved changes')
    expect(dialog).to_be_visible()
    dialog.get_by_role('button',name='Cancel',exact=True).click()
    expect(field).to_have_value('Keep my unsaved source changes.')
    page.locator('#modalTitle').click()
    dialog.get_by_role('button',name='Discard',exact=True).click()
    expect(page.get_by_role('region',name='Paragraph Markdown source')).to_have_count(0)


def test_escape_closes_source_box_without_closing_scene(page,paragraph_scene,server):
    _source(page,server)
    page.keyboard.press('Escape')
    expect(page.get_by_role('region',name='Paragraph Markdown source')).to_have_count(0)
    expect(page.locator('#sceneModal')).to_be_visible()
    page.locator('.source-wrap-gutter').first.click()
    page.get_by_role('button',name='Edit paragraph Markdown',exact=True).press('Enter')
    field = page.get_by_role('textbox',name='Paragraph Markdown',exact=True)
    expect(field).to_be_focused()
    field.press('Escape')
    expect(page.get_by_role('region',name='Paragraph Markdown source')).to_have_count(0)
    expect(page.locator('#sceneModal')).to_be_visible()
    page.locator('.source-wrap-gutter').first.click()
    page.get_by_role('button',name='Edit paragraph Markdown',exact=True).click()
    field.fill('Keep this source draft after Escape.')
    field.press('Escape')
    dialog = page.get_by_role('dialog',name='Unsaved changes')
    expect(dialog).to_be_visible()
    dialog.get_by_role('button',name='Cancel',exact=True).click()
    expect(field).to_have_value('Keep this source draft after Escape.')
    field.press('Escape')
    dialog.get_by_role('button',name='Discard',exact=True).click()
    expect(page.get_by_role('region',name='Paragraph Markdown source')).to_have_count(0)
    expect(page.locator('#sceneModal')).to_be_visible()


def test_line_endings_include_nested_prose_and_paragraph_ends(page,repo,server):
    scene = server.scene_path()
    scene.write_text('# Source marks\n\nA paragraph\ncontinues here.\n\n'
                     '> A quote\n> continues here.\n\n'
                     '- A list item\n  continues here.\n\n'
                     'A hard break.  \nNext line.\n\n'
                     '```text\nline one\nline two\n```\n')
    server.restart()
    open_scene(page,server)
    doc = page.evaluate('_pmView.state.doc.toJSON()')
    before = scene.read_bytes()
    page.evaluate('setSourceLineBreaks(true)')
    expect(page.locator('.source-wrap-paragraph-end')).to_have_count(5)
    expect(page.locator('.source-wrap-mark:not(.source-wrap-paragraph-end)')).to_have_count(5)
    expect(page.locator('blockquote .source-wrap-paragraph-end')).to_have_count(1)
    expect(page.locator('li .source-wrap-paragraph-end')).to_have_count(1)
    assert page.evaluate('_pmView.state.doc.toJSON()') == doc
    assert scene.read_bytes() == before


QUOTE = '> The letter arrived on a rainy morning.\n>\n> The seal was still intact.'


@pytest.fixture
def scene_with_block_quote(repo):
    path = repo / 'manuscript/ch01/01-opening.md'
    prose = 'The postman waited at the door while she fetched a towel and found her glasses. ' * 3
    raw = f'---\ntitle: The letter\n---\n\n# The letter\n\n{prose.rstrip()}\n\n{QUOTE}\n\nShe read it twice.\n'
    path.write_text(raw)
    return path, raw


@pytest.mark.parametrize('width', [1500, 390])
def test_block_quote_source_range_and_inspector_follow_scene_wrapping(page, scene_with_block_quote, server, width):
    path, raw = scene_with_block_quote
    page.set_viewport_size({'width': width, 'height': 850})
    open_scene(page, server)
    page.evaluate("selectTheme('graphite-dark'); setSceneToolbarMode('pinned')")
    if width > 1000:
        page.evaluate("setSidebarOpen(true); openDiscuss(document.querySelector('#utilityTabCodex'))")
        page.wait_for_function("() => !_discussOpeningKey && document.querySelector('#discussComposerArea').contains(document.activeElement)")

    quote = page.locator('#sceneProseHost .ProseMirror > blockquote')
    gutter = quote.locator('.source-wrap-gutter')
    numbers = gutter.locator('.source-wrap-line')
    first = raw[:raw.index(QUOTE)].count('\n') + 1
    expect(numbers.first).to_have_attribute('data-source-line', str(first))
    expect(numbers.last).to_have_attribute('data-source-line', str(first + 2))
    expect(gutter).to_have_accessible_description(f'Ends at line {first + 2}')
    assert gutter.evaluate('''el => {
        const paragraph = document.querySelector('#sceneProseHost .source-wrap-paragraph > .source-wrap-gutter');
        return Math.abs(el.getBoundingClientRect().right - paragraph.getBoundingClientRect().right) <= 1;
    }''')

    gutter.focus()
    gutter.press('Enter')
    panel = page.get_by_role('region', name='Block quote Markdown source')
    expect(panel).to_be_visible()
    assert panel.locator('code').text_content() == QUOTE
    expect(panel.locator('.source-editor-line-number')).to_have_text([str(first + i) for i in range(3)])
    expect(gutter).to_be_focused()
    page.keyboard.press('Escape')
    expect(panel).to_have_count(0)

    page.locator('#sceneMoreBtn').click()
    page.get_by_role('button', name='Preview Markdown line breaks…', exact=True).click()
    apply = page.locator('#sceneWrapApply')
    expect(apply).to_be_enabled()
    assert path.read_text() == raw
    preview_first = int(numbers.first.get_attribute('data-source-line'))
    assert preview_first > first
    expect(numbers.last).to_have_attribute('data-source-line', str(preview_first + 2))
    apply.click()
    expect(page.locator('#sceneWrapUndo')).to_be_enabled()
    saved = path.read_text()
    assert saved[:saved.index(QUOTE)].count('\n') + 1 == preview_first
    expect(numbers.first).to_have_attribute('data-source-line', str(preview_first))
    expect(numbers.last).to_have_attribute('data-source-line', str(preview_first + 2))


def test_source_text_size_tracks_the_reading_text_without_losing_a_draft(page,paragraph_scene,server):
    _source(page,server)
    for size in (24,16):
        page.evaluate('n => updateFontSize(n)',size)
        prose = page.locator('#sceneProseHost .ProseMirror > p').first
        expect(page.locator('.source-wrap-detail code')).to_have_css('font-size',prose.evaluate("e => (parseFloat(getComputedStyle(e).fontSize)*.75)+'px'"))
    page.get_by_role('button',name='Edit paragraph Markdown',exact=True).click()
    field = page.get_by_role('textbox',name='Paragraph Markdown',exact=True)
    field.fill('Keep this draft at every reading size.')
    page.evaluate('updateFontSize(28)')
    expect(field).to_have_css('font-size','21px')
    expect(field).to_have_value('Keep this draft at every reading size.')
    assert page.evaluate('!_pmEditMode')


def test_phone_source_editor_fits_and_opens_at_the_clicked_text(page,paragraph_scene,server):
    page.set_viewport_size({'width':390,'height':844})
    _source(page,server)
    source = page.get_by_role('button',name='Edit paragraph Markdown',exact=True)
    source.click(position={'x':30,'y':20})
    field = page.get_by_role('textbox',name='Paragraph Markdown',exact=True)
    expect(field).to_be_focused()
    assert field.evaluate('e => e.selectionStart') < 10
    assert field.evaluate('e => e.scrollLeft') == 0
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')


@pytest.mark.parametrize('viewport_width',[1280,390])
def test_source_soft_wrap_is_display_only_and_keeps_short_source_lines(page,paragraph_scene,server,viewport_width):
    page.set_viewport_size({'width':viewport_width,'height':900})
    _source(page,server)
    source = page.get_by_role('button',name='Edit paragraph Markdown',exact=True)
    code = source.locator('code')
    expect(code).to_have_text(PARA,use_inner_text=False)
    assert source.evaluate('e => e.scrollWidth <= e.clientWidth + 1')
    # One source line occupies several visual rows when the box is too narrow.
    assert source.evaluate('e => e.clientHeight - 24 > parseFloat(getComputedStyle(e).lineHeight) * 1.5')
    assert paragraph_scene.read_text() == RAW
    source.click(position={'x':30,'y':20})
    field = page.get_by_role('textbox',name='Paragraph Markdown',exact=True)
    expect(field).to_have_value(PARA)
    expect(page.get_by_role('button',name='Save paragraph',exact=True)).to_be_disabled()
    assert field.evaluate('e => e.scrollWidth <= e.clientWidth + 1')
    # Even an unbroken URL must fit visually and save without inserted newlines.
    replacement = PARA + ' https://example.test/' + 'long-path-' * 35
    field.fill(replacement)
    assert field.evaluate('e => e.scrollWidth <= e.clientWidth + 1')
    assert paragraph_scene.read_text() == RAW
    page.get_by_role('button',name='Save paragraph',exact=True).click()
    expect(field).to_have_count(0)
    assert paragraph_scene.read_text() == RAW.replace(PARA,replacement,1)
    page.keyboard.press('Escape')
    page.locator('.source-wrap-gutter').last.click()
    short_source = 'A short paragraph\nwith a source break.'
    source = page.get_by_role('button',name='Edit paragraph Markdown',exact=True)
    assert source.locator('code').text_content() == short_source
    geometry = source.evaluate('e => ({height:e.clientHeight - 24,line:parseFloat(getComputedStyle(e).lineHeight)})')
    assert abs(geometry['height'] - 2*geometry['line']) < 1
    source.click(position={'x':30,'y':20})
    expect(field).to_have_value(short_source)
    expect(page.get_by_role('button',name='Save paragraph',exact=True)).to_be_disabled()


@pytest.fixture
def tall_paragraph_scene(repo):
    paragraph = ' '.join([PARA] * 16)
    raw = '# Growing source\n\n' + paragraph + '\n\nA short paragraph.\n'
    path = repo/'manuscript/ch01/01-opening.md'
    path.write_text(raw)
    return path,paragraph,raw


@pytest.mark.parametrize('viewport_width',[1280,390])
def test_source_box_grows_with_the_entire_paragraph_and_draft(page,tall_paragraph_scene,server,viewport_width):
    path,paragraph,raw = tall_paragraph_scene
    page.set_viewport_size({'width':viewport_width,'height':900})
    _source(page,server)
    source = page.get_by_role('button',name='Edit paragraph Markdown',exact=True)
    assert source.evaluate('e => e.clientHeight > 360 && e.scrollHeight <= e.clientHeight + 1')
    assert source.locator('code').text_content() == paragraph
    source.press('Enter')
    field = page.get_by_role('textbox',name='Paragraph Markdown',exact=True)
    expect(field).to_have_value(paragraph)
    assert field.evaluate('e => e.clientHeight > 420 && e.scrollHeight <= e.clientHeight + 1')
    initial = field.evaluate('e => e.clientHeight')
    growing = paragraph + '\n' + 'Some more words added to the paragraph. ' * 100
    field.fill(growing)
    assert field.evaluate('e => e.clientHeight') > initial
    page.evaluate('updateFontSize(28)')
    assert field.evaluate('e => e.scrollHeight <= e.clientHeight + 1')
    page.evaluate('updateReadingMeasure(480)')
    assert field.evaluate('e => e.scrollHeight <= e.clientHeight + 1')
    expect(field).to_have_value(growing)
    assert path.read_text() == raw
    field.fill(paragraph)
    page.get_by_role('button',name='Wrap text',exact=True).click()
    expect(page.get_by_role('button',name='Save paragraph',exact=True)).to_be_enabled()
    assert '\n' in field.input_value()
    assert field.evaluate('e => e.scrollHeight <= e.clientHeight + 1')
    assert path.read_text() == raw
    # Deleting text shrinks the box too; saving keeps only the explicit breaks.
    shortened = 'Short source\nwith a manual break.'
    field.fill(shortened)
    assert field.evaluate('e => e.clientHeight') < initial
    field.evaluate('e => e.scrollTop = 100')
    assert field.evaluate('e => e.scrollTop') == 0
    page.get_by_role('button',name='Save paragraph',exact=True).click()
    expect(field).to_have_count(0)
    assert path.read_text() == raw.replace(paragraph,shortened,1)


@pytest.fixture
def gutter_bookmark_scene(repo):
    paragraph = PARA.replace('Nobody came','\nNobody came')
    raw = '# Source gutters\n\n<!-- BOOKMARK: First paragraph -->\n\n' + paragraph + '\n\n' + paragraph + '\n'
    path = repo/'manuscript/ch01/01-opening.md'
    path.write_text(raw)
    return path


@pytest.mark.parametrize('style',['range','first'])
@pytest.mark.parametrize('viewport_width',[1280,390])
def test_bookmarks_align_with_source_numbers_and_keep_separate_click_targets(page,gutter_bookmark_scene,server,style,viewport_width):
    page.set_viewport_size({'width':viewport_width,'height':900})
    open_scene(page,server)
    page.evaluate('style => setSourceLineNumberStyle(style)',style)
    # Both saved and hover icons follow the first number when text size changes.
    for size in (14,24,32):
        page.evaluate('size => updateFontSize(size)',size)
        page.wait_for_function('''() => {
            const pin = document.querySelector('.pm-annotation-bookmark .pm-bookmark-ribbon');
            const para = document.querySelector('#sceneProseHost .ProseMirror > p');
            const gutter = para.querySelector('.source-wrap-gutter');
            const number = gutter.querySelector('.source-wrap-line');
            const p=pin.getBoundingClientRect(), g=gutter.getBoundingClientRect(), n=number.getBoundingClientRect();
            return Math.abs(p.top+p.height/2-n.top-n.height/2)<1 && Math.abs(g.left-p.right-4)<1;
        }''')
        second = page.locator('#sceneProseHost .ProseMirror > p').nth(1)
        second.hover()
        hover = page.get_by_role('button',name='Bookmark this paragraph',exact=True)
        expect(hover).to_be_visible()
        coordinates = hover.evaluate('''pin => {
            const p=pin.getBoundingClientRect();
            const gutter=document.querySelectorAll('.source-wrap-gutter')[1];
            const g=gutter.getBoundingClientRect(), n=gutter.querySelector('.source-wrap-line').getBoundingClientRect();
            const icon=pin.querySelector('svg').getBoundingClientRect();
            return {vertical:Math.abs(p.top+p.height/2-n.top-n.height/2),gap:g.left-p.right,textGap:n.left-icon.right};
        }''')
        assert coordinates['vertical'] < 1
        assert abs(coordinates['gap']-4) < 1
        assert 8 <= coordinates['textGap'] <= 18
        assert hover.bounding_box()['x'] >= 0
    # Clicking the number still opens source, without adding a bookmark.
    page.locator('.source-wrap-gutter').nth(1).click()
    panel = page.get_by_role('region',name='Paragraph Markdown source')
    expect(panel).to_be_visible()
    panel.hover()
    expect(page.get_by_role('button',name='Bookmark this paragraph',exact=True)).to_be_hidden()
    assert gutter_bookmark_scene.read_text().count('<!-- BOOKMARK') == 1
    page.keyboard.press('Escape')
    page.locator('#sceneProseHost .ProseMirror > p').nth(1).hover()
    page.get_by_role('button',name='Bookmark this paragraph',exact=True).click()
    expect(page.locator('.pm-annotation-bookmark .pm-bookmark-ribbon')).to_have_count(2)
    assert gutter_bookmark_scene.read_text().count('<!-- BOOKMARK') == 2
