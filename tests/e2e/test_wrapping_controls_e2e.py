"""Rewrapping controls stay reachable and source display remains independent."""

import pytest

pytest.importorskip('playwright.sync_api')
from playwright.sync_api import expect

from .test_browser_e2e import open_scene
from .test_wrapping_e2e import BODY, RAW, wrapping_scene

pytestmark = pytest.mark.e2e_browser


@pytest.fixture
def long_wrapping_scene(wrapping_scene):
    wrapping_scene.write_text(RAW + '\n\n' + (BODY + '\n\n') * 30)
    return wrapping_scene


def assert_reachable(page, selector):
    result = page.locator(selector).evaluate("""el => {
        const r = el.getBoundingClientRect();
        const header = document.querySelector('#sceneModal .modal-header').getBoundingClientRect();
        const hit = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
        return {reachable:r.top >= header.bottom - 1 && r.bottom <= innerHeight
            && r.left >= 0 && r.right <= innerWidth && el.contains(hit), rect:r.toJSON(),
            header:header.toJSON(), hit:hit && hit.outerHTML.slice(0,150),
            strip:document.querySelector('#sceneWrappingStrip').getBoundingClientRect().toJSON()};
    }""")
    assert result['reachable'], (selector, result)


@pytest.mark.parametrize('width,height,zoom', [(1500,1000,1), (390,844,1), (1200,800,2)])
def test_preview_apply_and_undo_are_visible_from_mid_scene_without_toggling_source_breaks(
    page, long_wrapping_scene, server, tmp_path, width, height, zoom,
):
    page.set_viewport_size({'width':width, 'height':height})
    open_scene(page, server)
    before = long_wrapping_scene.read_bytes()
    settings = []
    page.on('request', lambda request: settings.append(request.post_data_json)
        if request.method == 'PATCH' and request.url.endswith('/api/settings') else None)
    page.evaluate("""zoom => {
        selectTheme('graphite-dark');
        setSceneToolbarMode('pinned');
        document.body.style.zoom = String(zoom);
        if (innerWidth > 1300 && zoom === 1) {
            setSidebarOpen(true);
            openDiscuss(document.querySelector('#utilityTabCodex'));
        }
        document.querySelector('#sceneModal .modal-content').scrollTop = 1650;
    }""", zoom)
    page.wait_for_function("document.querySelector('#sceneModal .modal-content').scrollTop > 1600")
    page.locator('#sceneMoreBtn').click()
    page.get_by_role('button', name='Preview Markdown line breaks…', exact=True).click()
    expect(page.locator('#sceneWrapApply')).to_be_enabled()
    assert_reachable(page, '#sceneWrapApply')
    assert_reachable(page, '#sceneWrapCancel')
    expect(page.locator('#sceneWrapWidth')).to_be_focused()
    expect(page.locator('#sceneWrappingStrip strong')).to_have_text('Preview Markdown line breaks')
    expect(page.get_by_text('Preview only. Apply to use these line breaks in your Markdown.', exact=True)).to_be_visible()
    assert not page.evaluate('sourceWrappingConfig.line_breaks')
    assert page.locator('#modalSourceBreaksBtn').get_attribute('aria-checked') == 'false'
    assert not any('source_line_breaks' in patch for patch in settings)
    assert long_wrapping_scene.read_bytes() == before
    page.screenshot(path=tmp_path/'wrapping-preview.png')

    page.locator('#sceneWrapApply').click()
    expect(page.locator('#sceneWrapUndo')).to_be_enabled()
    assert long_wrapping_scene.read_bytes() != before
    page.locator('#sceneModal .modal-content').evaluate('el => el.scrollTop += 600')
    page.screenshot(path=tmp_path/'wrapping-applied.png')
    assert_reachable(page, '#sceneWrapUndo')
    page.locator('#sceneWrapUndo').click()
    expect(page.locator('#sceneWrapPreview')).to_be_visible()
    assert long_wrapping_scene.read_bytes() == before


def test_source_line_breaks_switch_keeps_the_menu_open_and_saves_only_explicit_changes(page, wrapping_scene, server):
    open_scene(page, server)
    page.locator('#sceneMoreBtn').click()
    switch = page.get_by_role('switch', name='Source line breaks')
    switch.click()
    expect(switch).to_be_checked()
    expect(switch).to_be_focused()
    expect(page.locator('#sceneMoreMenu')).to_be_visible()
    switch.click()
    expect(switch).not_to_be_checked()
    expect(page.locator('#sceneMoreMenu')).to_be_visible()
    page.evaluate('() => _sourcePreferencesSave')
    assert 'source_line_breaks: false' in (server.root/'.proseview.yaml').read_text()
    assert wrapping_scene.read_text() == RAW
    page.keyboard.press('Escape')
    expect(page.locator('#sceneMoreMenu')).to_be_hidden()
    expect(page.locator('#sceneMoreBtn')).to_be_focused()


def test_toggling_source_breaks_preserves_an_open_preview_and_its_apply_action(page, wrapping_scene, server):
    open_scene(page, server)
    page.locator('#sceneMoreBtn').click()
    page.get_by_role('button', name='Preview Markdown line breaks…', exact=True).click()
    expect(page.locator('#sceneWrapApply')).to_be_enabled()
    page.locator('#sceneMoreBtn').click()
    switch = page.get_by_role('switch', name='Source line breaks')
    for checked in (True, False):
        switch.click()
        assert page.evaluate('_sceneWrap.mode') == 'preview'
        expect(page.locator('#sceneWrapApply')).to_be_enabled()
        expect(page.locator('#sceneMoreMenu')).to_be_visible()
        assert switch.get_attribute('aria-checked') == str(checked).lower()
    page.keyboard.press('Escape')
    page.locator('#sceneWrapCancel').click()
    assert not page.evaluate('sourceWrappingConfig.line_breaks')
    expect(page.locator('.source-wrap-mark')).to_have_count(0)
    assert wrapping_scene.read_text() == RAW
