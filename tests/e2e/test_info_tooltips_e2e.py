"""Info bubbles remain readable outside scrolling cards and modal dialogs."""

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import expect

from .test_browser_e2e import enter_edit_mode, open_dashboard, open_scene

pytestmark = pytest.mark.e2e_browser


def assert_readable(page, mark):
    tip = page.locator('.info-tooltip')
    expect(tip).to_be_visible()
    # Its words, an opening line and then "- " bullets, as paragraphs and a list.
    lines = [line.strip() for line in mark.get_attribute('data-tip').split('\n') if line.strip()]
    shown = [t.strip() for t in tip.locator('.tip-p, .tip-list li').all_inner_texts()]
    assert shown == [line[2:] if line.startswith('- ') else line for line in lines], shown
    assert tip.locator('.tip-list li').count() == sum(line.startswith('- ') for line in lines)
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


def test_edit_toolbar_tooltips_show_on_hover_and_keyboard_focus(page, server):
    page.set_viewport_size({'width': 800, 'height': 900})
    page.add_init_script("localStorage.setItem('proseview-typewriter', '0')")
    open_scene(page, server)
    enter_edit_mode(page)
    page.keyboard.type('A')
    toolbar = page.locator('#sceneEditBar')
    tip = page.locator('.info-tooltip')
    expect(toolbar.locator('.scene-edit-save')).to_be_enabled()
    for selector, text in (
        ('#sceneEditWordCounts', 'click to toggle format'),
        ('#sceneEditTypewriterBtn', 'Typewriter scrolling: Off'),
        ('#sceneSprintBtn', '15-minute writing sprint'),
        ('#sceneEditTodoBtn', 'Insert an inline'),
        ('#sceneEditFootnoteBtn', 'Add a footnote'),
        ('.scene-edit-save', 'Save changes'),
        ('.scene-edit-cancel', 'Cancel editing'),
    ):
        toolbar.locator(selector).hover()
        expect(tip).to_be_visible()
        expect(tip).to_contain_text(text)

    toolbar.locator('#sceneEditWordCounts').focus()
    page.keyboard.press('Tab')
    typewriter = toolbar.locator('#sceneEditTypewriterBtn')
    expect(typewriter).to_be_focused()
    expect(tip).to_contain_text('Typewriter scrolling: Off')
    page.keyboard.press('Space')
    expect(typewriter).to_have_attribute('aria-checked', 'true')
    expect(tip).to_be_hidden()
    page.mouse.move(0, 0)
    typewriter.hover()
    expect(tip).to_contain_text('Typewriter scrolling: On')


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


def test_a_control_with_a_sentence_tip_uses_the_readable_bubble(page, shared_server):
    """Long tips are Proseview's own bubble at 13px, not the browser's small
    title tooltip, and they never catch the clicks meant for what is below."""
    page.set_viewport_size({'width': 1400, 'height': 900})
    open_dashboard(page, shared_server)
    button = page.locator('#sidebarCollapseAllBtn')
    assert button.get_attribute('title') is None
    button.hover()
    tip = page.locator('.info-tooltip')
    expect(tip).to_have_text(button.get_attribute('data-tip'))
    assert tip.evaluate("n => getComputedStyle(n).fontSize") == '13px'
    assert tip.evaluate("n => getComputedStyle(n).pointerEvents") == 'none'
    page.mouse.move(700, 450)
    expect(tip).to_be_hidden()
    # Keyboard focus shows it at once.
    button.focus()
    page.keyboard.press('Shift+Tab')
    page.keyboard.press('Tab')
    expect(tip).to_be_visible()


def test_a_control_with_a_plain_title_shows_the_same_bubble(page, shared_server):
    """One tooltip style: a title left on a control becomes the bubble the
    first time it is pointed at, and its words stay for screen readers."""
    page.set_viewport_size({'width': 1400, 'height': 900})
    open_dashboard(page, shared_server)
    button = page.locator('#exportOpenBtn')
    words = button.get_attribute('title')
    assert words
    button.hover()
    tip = page.locator('.info-tooltip')
    expect(tip).to_have_text(words)
    assert button.get_attribute('title') is None
    assert button.get_attribute('aria-description') == words
    assert tip.evaluate("n => getComputedStyle(n).fontSize") == '13px'



def test_outline_view_buttons_use_the_shared_bubble(page, shared_server):
    """Cards / Board / Grid once drew a CSS bubble that ran its bullets into
    one line and clipped off the card's left edge. They now use the shared
    bubble: shown at once on keyboard focus, inside the window."""
    page.set_viewport_size({'width': 1400, 'height': 900})
    page.goto(shared_server.url('/#/tab/outline'), wait_until='load')
    button = page.locator('#sceneViewTableBtn')
    assert button.evaluate("n => getComputedStyle(n, '::after').content") in ('none', 'normal')
    button.focus()
    page.keyboard.press('Tab')
    page.keyboard.press('Shift+Tab')
    tip = page.locator('.info-tooltip')
    expect(tip).to_be_visible()
    box = tip.bounding_box()
    assert box['x'] >= 0 and box['x'] + box['width'] <= 1400, box
    assert ' - ' not in tip.inner_text()
