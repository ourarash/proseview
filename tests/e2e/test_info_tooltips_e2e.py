"""Info bubbles remain readable outside scrolling cards and modal dialogs."""

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import expect

from .test_browser_e2e import open_dashboard, open_scene

pytestmark = pytest.mark.e2e_browser


def assert_readable(page, mark):
    tip = page.locator('.info-tooltip')
    expect(tip).to_be_visible()
    expect(tip).to_have_text(mark.get_attribute('data-tip'))
    bounds = tip.evaluate("""el => {
        const r = el.getBoundingClientRect();
        const view = window.visualViewport;
        const left = view ? view.offsetLeft : 0;
        const top = view ? view.offsetTop : 0;
        const width = view ? view.width : innerWidth;
        const height = view ? view.height : innerHeight;
        // Hit-testing catches clipping and stacking, not just correct coordinates.
        return {rect: r.toJSON(), text: el.textContent, readable: r.left >= left + 7 && r.top >= top + 7
            && r.right <= left + width - 7 && r.bottom <= top + height - 7
            && el.scrollWidth <= el.clientWidth + 1
            && el.scrollHeight <= el.clientHeight + 1
            && [[r.left + 6, r.top + 6], [r.right - 6, r.bottom - 6]].every(
                ([x, y]) => document.elementFromPoint(x, y) === el),
            scroll: [el.scrollWidth, el.clientWidth, el.scrollHeight, el.clientHeight]};
    }""")
    assert bounds['readable'], bounds


@pytest.mark.parametrize('width,height,zoom', [
    (1500, 1000, 1), (1000, 600, 1), (390, 720, 1), (1000, 760, 2),
])
def test_info_tooltips_fit_settings_and_dashboard(page, shared_server, tmp_path, width, height, zoom):
    page.set_viewport_size({'width': width, 'height': height})
    open_dashboard(page, shared_server)
    page.evaluate("""zoom => {
        selectTheme('graphite-dark');
        document.body.style.zoom = String(zoom);
    }""", zoom)
    page.locator('#activitySettingsBtn:visible, #settingsOpenBtn:visible').first.click()

    for tab in ('General', 'Appearance'):
        page.locator('#settingsTab' + tab).click()
        if tab == 'General':
            page.locator('.settings-advanced > summary').click()
        marks = page.locator('#settingsPanel' + tab + ' .info-tip[data-tip]:visible')
        assert marks.count() > 0
        for mark in marks.all():
            mark.scroll_into_view_if_needed()
            mark.hover()
            assert_readable(page, mark)
            mark.focus()
            assert_readable(page, mark)
            page.keyboard.press('Escape')
            expect(page.locator('.info-tooltip')).to_be_hidden()
            expect(page.locator('#settingsDialog')).to_be_visible()
            expect(mark).to_be_focused()

    page.locator('#settingsTabGeneral').click()
    goal = page.locator('label[for="setting_target_words"] .info-tip')
    goal.hover()
    assert_readable(page, goal)
    page.screenshot(path=tmp_path / 'settings-tooltip.png')
    if width == 1500:
        for theme in ('light', 'dark', 'docsify', 'hopscotch', 'graphite-light', 'graphite-dark'):
            page.evaluate('theme => selectTheme(theme)', theme)
            goal.focus()
            assert_readable(page, goal)
    page.keyboard.press('Escape')
    page.keyboard.press('Escape')
    expect(page.locator('#settingsDialog')).to_be_hidden()

    for tab in ('overview', 'analysis'):
        page.locator('#activityBar [data-tab="' + tab + '"]:visible, .tab-nav [data-tab="' + tab + '"]:visible').first.click()
        # Opening a tab restores its scroll position for a quarter of a second.
        page.wait_for_timeout(300)
        if tab == 'analysis':
            page.wait_for_selector('#analysisContent:not([hidden])')
        for mark in page.locator('#tab-' + tab + ' .info-tip[data-tip]:visible').all():
            mark.scroll_into_view_if_needed()
            mark.hover()
            assert_readable(page, mark)


def test_info_tooltip_flips_and_dismisses_without_closing_scene(page, shared_server):
    open_scene(page, shared_server, rel='ch01/02-walk.md')
    # Both panes are open while checking a mark created after initial rendering.
    page.evaluate("""() => {
        setSidebarOpen(true);
        openDiscuss(document.querySelector('#utilityTabCodex'));
    }""")
    # The chat takes the focus when its conversation opens; go after it.
    page.wait_for_function("() => _discussConversationId && chatInputHasFocus(document.getElementById('discussInput'))")
    mark = page.locator('#scenePrevTail .info-tip')
    mark.scroll_into_view_if_needed()
    mark.focus()
    assert_readable(page, mark)
    page.keyboard.press('Escape')
    expect(page.locator('.info-tooltip')).to_be_hidden()
    expect(mark).to_be_focused()
    expect(page.locator('#sceneModal')).to_be_visible()

    page.evaluate('openSettings()')
    mark = page.locator('#settingsPanelGeneral .info-tip:visible').last
    mark.scroll_into_view_if_needed()
    # Scrolling puts the final Settings mark against the bottom of the scroll area.
    mark.hover()
    assert_readable(page, mark)
    page.locator('.settings-body').evaluate('el => el.scrollTop = el.scrollHeight')
    # The mark either follows its field or goes away once the field is clipped.
    if page.locator('.info-tooltip').is_visible():
        assert_readable(page, mark)
    page.locator('#settingsTabAppearance').click()
    expect(page.locator('.info-tooltip')).to_be_hidden()

    page.locator('#settingsTabGeneral').click()
    goal = page.locator('label[for="setting_target_words"] .info-tip')
    goal.focus()
    assert_readable(page, goal)
    page.locator('#setting_target_words').click()
    expect(page.locator('.info-tooltip')).to_be_hidden()
