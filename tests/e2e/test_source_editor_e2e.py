"""The shared syntax textarea works independently of the scene source panel."""
import pytest

pytest.importorskip('playwright.sync_api')
from playwright.sync_api import expect

from .test_browser_e2e import open_scene

pytestmark = pytest.mark.e2e_browser


def example(page, **options):
    index = page.locator('#sourceSyntaxExample .source-editor').count()
    page.evaluate("""options => {
        let host=document.getElementById('sourceSyntaxExample');
        if (!host) {
            host=document.createElement('section'); host.id='sourceSyntaxExample';
            host.style.cssText='position:fixed;z-index:1000;inset:80px 20px 20px;overflow:auto;background:var(--surface-card);padding:12px';
            document.body.appendChild(host);
        }
        window.exampleSourceEditor=SourceEditor.create(options);
        host.appendChild(exampleSourceEditor.element);
    }""", options)
    return page.locator('#sourceSyntaxExample .source-editor').nth(index)


def test_parser_loads_locally_on_demand_and_instances_work_outside_the_scene(page, server):
    requests = []
    page.on('request', lambda request: requests.append(request.url) if '/vendor/source-' in request.url else None)
    open_scene(page,server)
    assert requests == []
    first = example(page, value='***Nested `code`***\nNext physical line.', editable=True,
                    startLine=87, margin=80, label='Independent source')
    expect(first.locator('code')).to_have_attribute('data-syntax-state','ready')
    expect(first.locator('.syntax-code')).to_have_text('code')
    assert first.locator('.source-editor-line-number').all_text_contents() == ['87','88']
    assert not first.evaluate("el => !!el.closest('#sceneProseHost')")
    assert len(set(requests)) == 3
    assert all(url.startswith(server.url('/')) for url in requests)
    second = example(page, value='# Another editor\n\n- [x] task', editable=False, startLine=200)
    expect(second.locator('code')).to_have_attribute('data-syntax-state','ready')
    assert second.locator('.source-editor-line-number').all_text_contents() == ['200','201','202']
    expect(second.locator('.syntax-task')).to_have_text('[x]')
    expect(first.locator('textarea')).to_have_value('***Nested `code`***\nNext physical line.')
    assert len(requests) == 3


@pytest.mark.parametrize('theme',['graphite-dark','light'])
def test_native_selection_undo_and_composition_survive_live_highlighting(page,server,tmp_path,theme):
    open_scene(page,server)
    page.evaluate('theme => selectTheme(theme)',theme)
    original='Read **quiet _words_** and ``a ` b``.\nNext line.'
    box=example(page,value=original,editable=True,label='Independent source',startLine=1,margin=72)
    field=box.get_by_role('textbox',name='Independent source')
    expect(box.locator('code')).to_have_attribute('data-syntax-state','ready')
    field.focus()
    field.press('ControlOrMeta+End')
    page.keyboard.insert_text(' More words.')
    expected=original+' More words.'
    expect(field).to_have_value(expected)
    assert field.evaluate('el => el.selectionStart === el.value.length && el.selectionEnd === el.value.length')
    assert box.locator('code').text_content() == expected
    field.press('ControlOrMeta+z')
    expect(field).to_have_value(original)
    assert box.locator('code').text_content() == original
    assert box.locator('.source-editor-line-number').all_text_contents() == ['1','2']
    field.evaluate("""el => {
        el.dispatchEvent(new CompositionEvent('compositionstart',{bubbles:true,data:''}));
        const at=el.value.indexOf('words'); el.setRangeText('ことば',at,at+5,'end');
        el.dispatchEvent(new InputEvent('input',{bubbles:true,data:'ことば',isComposing:true,inputType:'insertCompositionText'}));
        window.compositionCaret=el.selectionStart;
        el.dispatchEvent(new CompositionEvent('compositionend',{bubbles:true,data:'ことば'}));
    }""")
    assert field.evaluate('el => el.selectionStart === window.compositionCaret')
    assert box.locator('code').text_content() == field.input_value()
    expect(box.locator('.syntax-strong.syntax-emphasis:not(.syntax-punctuation)')).to_have_text('ことば')
    assert box.locator('code').evaluate("el => getComputedStyle(el).font === getComputedStyle(el.closest('.source-editor').querySelector('textarea')).font")
    box.screenshot(path=tmp_path/f'shared-source-{theme}.png')


def test_pending_language_load_only_paints_the_latest_value(page,server):
    open_scene(page,server)
    page.evaluate("""() => SourceSyntax.registerLanguage('delayed-example', () => new Promise(resolve => {
        window.finishExampleLanguage=() => resolve({tokenize:text => text ? [{from:0,to:text.length,className:'syntax-code'}] : []});
    }))""")
    box=example(page,value='Old value',editable=True,language='delayed-example',lineNumbers=False,label='Delayed source')
    field=box.get_by_role('textbox',name='Delayed source')
    field.fill('Latest <img src=x onerror="window.syntaxInjected=1"> value')
    page.evaluate('() => { finishExampleLanguage(); return exampleSourceEditor.ready; }')
    expect(box.locator('code')).to_have_attribute('data-syntax-state','ready')
    assert box.locator('code').text_content() == field.input_value()
    expect(box.locator('img')).to_have_count(0)
    assert not page.evaluate('Boolean(window.syntaxInjected)')
    expect(box.locator('.source-editor-line-numbers')).to_have_count(0)
    expect(box.locator('.source-editor-column-guide')).to_have_count(0)
    page.evaluate('exampleSourceEditor.setMargin(72)')
    expect(box.locator('.source-editor-column-guide')).to_be_visible()
    page.evaluate('exampleSourceEditor.setMargin(null)')
    expect(box.locator('.source-editor-column-guide')).to_be_hidden()


@pytest.mark.allow_js_errors('net::ERR_FAILED')
def test_failed_parser_download_keeps_source_visible_and_editable(page,server):
    page.route('**/vendor/source-*.mjs',lambda route:route.abort())
    open_scene(page,server)
    box=example(page,value='**Keep this text**',editable=True,label='Fallback source')
    expect(box.locator('code')).to_have_attribute('data-syntax-state','plain')
    field=box.get_by_role('textbox',name='Fallback source')
    field.fill('Keep editing\nwithout a parser.')
    expect(box.locator('code')).to_have_attribute('data-syntax-state','plain')
    assert box.locator('code').text_content() == field.input_value()
    assert box.locator('.source-editor-line-number').all_text_contents() == ['1','2']


def test_destroy_cancels_pending_paints_and_removes_editor_listeners(page,server):
    open_scene(page,server)
    page.evaluate("""() => SourceSyntax.registerLanguage('disposed-example', () => new Promise(resolve => {
        window.finishDisposedLanguage=() => resolve({tokenize:text => [{from:0,to:text.length,className:'syntax-code'}]});
    }))""")
    box=example(page,value='Original',editable=True,language='disposed-example',label='Disposed source')
    page.evaluate('exampleSourceEditor.destroy()')
    field=box.get_by_role('textbox',name='Disposed source')
    field.fill('Changed after disposal')
    page.evaluate('() => { finishDisposedLanguage(); return exampleSourceEditor.ready; }')
    assert box.locator('code').text_content() == 'Original'
    expect(box.locator('.syntax-code')).to_have_count(0)
    assert page.evaluate('SourceEditor.get(exampleSourceEditor.element) === undefined')
