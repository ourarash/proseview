"""Physical source lines, safe Markdown colors, and short-line rewrapping."""

import pytest

pytest.importorskip('playwright.sync_api')
from playwright.sync_api import expect

from .test_browser_e2e import open_scene

pytestmark = pytest.mark.e2e_browser

SHORT = ('"Sure," I said, keeping a straight face. "That noise is from your old hard\n'
         'drive.\n'
         'I will put in an SSD, and you will never hear it again. Email your budget."')
MARKUP = 'Keep *these words*, **that phrase**, `inline code`, and [this link](note.md).'


@pytest.fixture
def source_display_scene(repo):
    prefix = '---\ntitle: Source display\n---\n\n# Source display\n\n'
    prefix += '\n' * (99 - prefix.count('\n'))
    raw = prefix + SHORT + '\n\n' + MARKUP + '\n'
    path = repo/'manuscript/ch01/01-opening.md'
    path.write_text(raw)
    return path, raw


def test_short_lines_can_be_rewrapped_and_undone(page, source_display_scene, server):
    path, raw = source_display_scene
    open_scene(page, server)
    page.locator('.source-wrap-gutter').first.click()
    expect(page.get_by_role('button', name='Rewrap this paragraph', exact=True)).to_be_enabled()
    assert page.locator('.source-editor-line-number').all_text_contents() == ['100','101','102']
    assert page.locator('.source-wrap-detail code').text_content() == SHORT
    page.get_by_role('button', name='Rewrap this paragraph', exact=True).click()
    expect(page.get_by_role('button', name='Undo paragraph change')).to_be_enabled()
    assert 'drive. I will put in an SSD' in path.read_text()
    assert MARKUP in path.read_text()
    assert page.locator('.source-editor-line-number').all_text_contents() == ['100','101','102']
    page.get_by_role('button', name='Undo paragraph change').click()
    expect(page.get_by_role('button', name='Rewrap this paragraph', exact=True)).to_be_enabled()
    assert path.read_text() == raw


@pytest.mark.parametrize('width,zoom', [(1500,1),(390,1),(1200,2)])
def test_physical_line_numbers_follow_visual_wrapping_in_view_and_editor(page, source_display_scene, server, tmp_path, width, zoom):
    page.set_viewport_size({'width':width,'height':850})
    open_scene(page, server)
    page.evaluate("zoom => { selectTheme('graphite-dark'); document.body.style.zoom=String(zoom); }",zoom)
    page.locator('.source-wrap-gutter').first.click()
    page.wait_for_function('!_sceneWrap.busy && !!_sceneWrap.result')
    page.evaluate('() => document.fonts.ready')
    box = page.locator('.source-wrap-column-box')
    assert box.locator('.source-editor-line-number').all_text_contents() == ['100','101','102']
    page.locator('.source-wrap-detail').screenshot(path=tmp_path/'source-view.png')
    assert_source_lines_fit(box)
    guide = box.evaluate("""el => {
        const field=el.querySelector('pre'), style=getComputedStyle(field);
        const canvas=document.createElement('canvas'), ctx=canvas.getContext('2d'); ctx.font=style.font;
        const scale=field.getBoundingClientRect().width/field.offsetWidth;
        const expected=(parseFloat(style.paddingLeft)+80*ctx.measureText('0').width)*scale;
        return {actual:el.querySelector('.source-editor-column-guide').getBoundingClientRect().left
            -field.getBoundingClientRect().left, expected, font:style.font, padding:style.paddingLeft,
            width:el.style.getPropertyValue('--source-editor-column')};
    }""")
    assert abs(guide['actual'] - guide['expected']) < 2, guide
    page.get_by_role('button', name='Edit paragraph Markdown', exact=True).click()
    field = page.get_by_role('textbox', name='Paragraph Markdown', exact=True)
    field.fill(SHORT + '\nAn additional source line.')
    assert box.locator('.source-editor-line-number').all_text_contents() == ['100','101','102','103']
    assert box.locator('.source-editor-highlight code').text_content() == field.input_value()
    assert_source_lines_fit(box)
    page.locator('.source-wrap-detail').screenshot(path=tmp_path/'source-lines.png')


def assert_source_lines_fit(box):
    # The 80-column guide is clipped when the available measure is narrower.
    # Source text still fits, with each physical number beside its first row.
    assert box.evaluate("""el => {
        const field=el.querySelector('textarea,pre'), panel=el.parentElement;
        return field.scrollWidth <= field.clientWidth && panel.scrollWidth <= panel.clientWidth;
    }""")
    alignment = box.evaluate("""el => {
        const code=el.querySelector('code'), text=code.firstChild;
        let offset=0;
        return code.textContent.split('\\n').map((line,index) => {
            const range=document.createRange(); range.setStart(text,offset); range.setEnd(text,offset+1);
            const top=range.getBoundingClientRect().top;
            offset+=line.length+1;
            return top-el.querySelectorAll('.source-editor-line-number')[index].getBoundingClientRect().top;
        });
    }""")
    assert max(alignment) - min(alignment) < 2, alignment


def test_syntax_colors_preserve_raw_source_and_update_while_editing(page, source_display_scene, server, tmp_path):
    path, raw = source_display_scene
    open_scene(page, server)
    page.evaluate("selectTheme('graphite-dark')")
    page.locator('.source-wrap-gutter').nth(1).click()
    page.wait_for_function('!_sceneWrap.busy && !!_sceneWrap.result')
    code = page.locator('.source-wrap-detail code')
    assert code.text_content() == MARKUP
    expect(code.locator('.syntax-emphasis:not(.syntax-punctuation)')).to_have_text('these words')
    expect(code.locator('.syntax-strong:not(.syntax-punctuation)')).to_have_text('that phrase')
    expect(code.locator('.syntax-code')).to_have_text('inline code')
    expect(code.locator('.syntax-url')).to_have_text('note.md')
    page.get_by_role('button', name='Edit paragraph Markdown', exact=True).click()
    field = page.get_by_role('textbox', name='Paragraph Markdown', exact=True)
    value = '**New words** and `new code` with <img src=x onerror="window.sourceInjected=1">.'
    field.fill(value)
    overlay = page.locator('.source-editor-highlight')
    assert overlay.text_content() == value
    expect(overlay.locator('.syntax-strong:not(.syntax-punctuation)')).to_have_text('New words')
    expect(overlay.locator('.syntax-code')).to_have_text('new code')
    expect(overlay.locator('img')).to_have_count(0)
    assert not page.evaluate('Boolean(window.sourceInjected)')
    assert path.read_text() == raw
    field.fill(MARKUP)
    page.locator('.source-wrap-detail').screenshot(path=tmp_path/'source-syntax.png')
