"""Typewriter scrolling follows writing without disturbing text selection."""

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import expect

from .conftest import LARGE_SCENE_REL
from .test_browser_e2e import enter_edit_mode, open_scene, open_scene_appearance

pytestmark = pytest.mark.e2e_browser

SCROLLER = "#sceneModal .modal-content"


def _settle(page):
    page.evaluate("() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))")


def _ready(page, server, enabled=True):
    page.add_init_script(f"""if (localStorage.getItem('proseview-typewriter') === null)
        localStorage.setItem('proseview-typewriter', '{int(enabled)}');""")
    open_scene(page, server, LARGE_SCENE_REL)
    enter_edit_mode(page)
    # Let the reading anchor finish restoring after entering edit mode.
    page.wait_for_timeout(350)
    page.evaluate("""() => {
        let pos;
        _pmView.state.doc.forEach((node, offset, index) => {
            if (index === 18) pos = offset + 1;
        });
        window.__typingPos = pos;
        _pmView.dispatch(_pmView.state.tr
            .setSelection(window._PM.TextSelection.create(_pmView.state.doc, pos))
            .setMeta('pointer', true));
        _pmView.focus();
        _pmView.nodeDOM(_pmView.state.selection.$from.before(1))
            .scrollIntoView({block: 'center', behavior: 'instant'});
        document.querySelector('#sceneModal .modal-content')
            .scrollBy({top: -80, behavior: 'instant'});
    }""")
    _settle(page)


def _scroll(page):
    return page.locator(SCROLLER).evaluate("el => el.scrollTop")


def test_typewriter_keeps_keyboard_selection_and_formatting_still(page, server):
    _ready(page, server)
    before = _scroll(page)
    page.keyboard.press("Shift+ArrowDown")
    _settle(page)
    assert page.evaluate("!_pmView.state.selection.empty")
    assert abs(_scroll(page) - before) <= 1
    expect(page.locator('#typewriterLineHighlight')).to_be_hidden()

    page.keyboard.press("ControlOrMeta+b")
    _settle(page)
    assert page.locator("#sceneProseHost strong").count() > 0
    assert abs(_scroll(page) - before) <= 1
    expect(page.locator('#typewriterLineHighlight')).to_be_hidden()
    page.keyboard.type("Replacement text")
    _settle(page)
    _assert_centered(page)


def test_typewriter_does_not_move_during_mouse_selection(page, server):
    _ready(page, server)
    points = page.evaluate("""() => {
        const a = _pmView.coordsAtPos(__typingPos);
        const b = _pmView.coordsAtPos(__typingPos + 80);
        return {x: a.left + 1, y: (a.top + a.bottom) / 2,
            endX: b.left, endY: (b.top + b.bottom) / 2};
    }""")
    before = _scroll(page)
    page.mouse.move(points["x"], points["y"])
    page.mouse.down()
    # A slow drag outlasts the editor's short-lived pointer metadata.
    for step in range(1, 7):
        page.wait_for_timeout(75)
        page.mouse.move(points["x"] + (points["endX"] - points["x"]) * step / 6,
                        points["y"] + (points["endY"] - points["y"]) * step / 6)
        _settle(page)
        assert abs(_scroll(page) - before) <= 1
    page.mouse.up()
    _settle(page)
    assert page.evaluate("!_pmView.state.selection.empty")
    assert abs(_scroll(page) - before) <= 1


def test_typewriter_cancels_pending_follow_when_pointer_goes_down(page, server):
    _ready(page, server)
    before = _scroll(page)
    page.evaluate("""() => {
        _pmView.dispatch(_pmView.state.tr.insertText('x'));
        _pmView.dom.dispatchEvent(new PointerEvent('pointerdown', {bubbles: true, button: 0}));
    }""")
    _settle(page)
    assert abs(_scroll(page) - before) <= 1
    expect(page.locator('#typewriterLineHighlight')).to_be_hidden()
    page.evaluate("document.dispatchEvent(new PointerEvent('pointerup', {bubbles: true}))")
    page.keyboard.press("Enter")
    page.keyboard.type("y")
    _settle(page)
    _assert_centered(page)


def _assert_centered(page):
    delta = page.evaluate("""() => {
        const caret = _pmView.coordsAtPos(_pmView.state.selection.head);
        const box = document.querySelector('#sceneModal .modal-content').getBoundingClientRect();
        return (caret.top + caret.bottom) / 2 - (box.top + box.height * 0.42);
    }""")
    assert abs(delta) <= 2
    expect(page.locator('#typewriterLineHighlight')).to_be_visible()
    assert page.evaluate("""() => {
        const caret = _pmView.coordsAtPos(_pmView.state.selection.head);
        const guide = document.getElementById('typewriterLineHighlight').getBoundingClientRect();
        return Math.abs((caret.top + caret.bottom) / 2 - (guide.top + guide.bottom) / 2) <= 2;
    }""")


def test_typewriter_follows_typing_and_collapsed_keyboard_navigation(page, server):
    _ready(page, server)
    before = _scroll(page)
    page.keyboard.type("A steady line. ")
    _settle(page)
    assert abs(_scroll(page) - before) <= 1
    expect(page.locator('#typewriterLineHighlight')).to_be_visible()
    page.keyboard.press("Enter")
    _settle(page)
    _assert_centered(page)
    page.keyboard.press("ArrowDown")
    _settle(page)
    _assert_centered(page)


def test_typewriter_end_of_file_edit_and_save_stay_put(page, server):
    page.add_init_script("""if (localStorage.getItem('proseview-typewriter') === null)
        localStorage.setItem('proseview-typewriter', '1');""")
    open_scene(page, server, LARGE_SCENE_REL)

    # Read mode keeps the typewriter bottom room without showing the guide.
    expect(page.locator('#typewriterLineHighlight')).to_be_hidden()
    read_padding = page.evaluate(
        "() => parseFloat(getComputedStyle(document.getElementById('sceneProseHost')).paddingBottom)"
    )
    viewport_h = page.evaluate("() => window.innerHeight")
    assert abs(read_padding - viewport_h * 0.5) <= 2

    # Scroll so the last line sits well below the typewriter height, near the bottom.
    before_edit_y = page.evaluate("""() => {
        let lastEnd = null;
        _pmView.state.doc.forEach((node, offset) => {
            if (node.isTextblock) lastEnd = offset + 1 + node.content.size;
        });
        window.__lastEnd = lastEnd;
        const scroller = document.querySelector('#sceneModal .modal-content');
        const box = scroller.getBoundingClientRect();
        const coords = _pmView.coordsAtPos(lastEnd);
        const targetY = box.top + box.height * 0.78;
        scroller.scrollBy({top: (coords.top + coords.bottom) / 2 - targetY, behavior: 'instant'});
        return _pmView.coordsAtPos(lastEnd).top;
    }""")
    _settle(page)

    # Press E instead of locator.click() on the sticky toolbar button, which
    # Playwright scrolls into view before clicking.
    page.keyboard.press("e")
    page.wait_for_function("() => window._pmEditMode === true")
    page.wait_for_timeout(350)
    after_edit_y = page.evaluate("() => _pmView.coordsAtPos(window.__lastEnd).top")
    assert abs(after_edit_y - before_edit_y) <= 2
    before_edit = _scroll(page)

    # Click the end of the last line and type immediately: no jump even
    # before ProseMirror syncs selection or draws the line highlight.
    point = page.evaluate("""() => {
        const c = _pmView.coordsAtPos(window.__lastEnd);
        return {x: c.left + 2, y: (c.top + c.bottom) / 2};
    }""")
    page.mouse.click(point["x"], point["y"])
    page.keyboard.type(" OK")
    _settle(page)
    assert abs(_scroll(page) - before_edit) <= 2
    expect(page.locator('#typewriterLineHighlight')).to_be_visible()
    assert page.evaluate("""() => {
        let last = '';
        _pmView.state.doc.forEach((n) => { if (n.isTextblock) last = n.textContent; });
        return last.endsWith(' OK');
    }""")

    # Starting a new line moves that new line up to the typewriter height.
    page.keyboard.press("Enter")
    page.keyboard.type("Next line.")
    _settle(page)
    _assert_centered(page)
    before_save_y = page.evaluate("() => _pmView.coordsAtPos(_pmView.state.selection.head).top")

    # Saving and exiting Edit mode keeps the last line visually put instead of dropping down.
    page.keyboard.press("ControlOrMeta+s")
    page.wait_for_function("() => !_pmEditMode")
    page.wait_for_timeout(350)
    after_save_y = page.evaluate("""() => {
        let lastEnd = null;
        _pmView.state.doc.forEach((node, offset) => {
            if (node.isTextblock) lastEnd = offset + 1 + node.content.size;
        });
        return _pmView.coordsAtPos(lastEnd).top;
    }""")
    assert abs(after_save_y - before_save_y) <= 2
    expect(page.locator('#typewriterLineHighlight')).to_be_hidden()
    after_padding = page.evaluate(
        "() => parseFloat(getComputedStyle(document.getElementById('sceneProseHost')).paddingBottom)"
    )
    assert abs(after_padding - viewport_h * 0.5) <= 2

    # Turning typewriter scrolling off removes the extra read-mode room.
    page.evaluate("toggleTypewriterScrolling()")
    _settle(page)
    off_padding = page.evaluate(
        "() => parseFloat(getComputedStyle(document.getElementById('sceneProseHost')).paddingBottom)"
    )
    assert off_padding == 0


@pytest.mark.parametrize("width", [1440, 800])
def test_home_end_and_horizontal_navigation_keep_the_current_line_still(page, server, width):
    page.set_viewport_size({"width": width, "height": 900})
    _ready(page, server)
    page.keyboard.press("ArrowDown")
    _settle(page)
    _assert_centered(page)
    # A manually positioned line must stay where the writer put it.
    page.locator(SCROLLER).evaluate("el => el.scrollBy({top: -55, behavior: 'instant'})")
    _settle(page)
    before = _line_position(page)
    for key in ["End", "Home", "ArrowRight", "ArrowRight", "ArrowLeft", "End", "Home"]:
        page.keyboard.press(key)
        _settle(page)
        after = _line_position(page)
        assert abs(after["scroll"] - before["scroll"]) <= 1, (key, before, after)
        assert abs(after["top"] - before["top"]) <= 1, (key, before, after)
        assert abs(after["height"] - before["height"]) <= 1, (key, before, after)
    page.keyboard.press("ArrowDown")
    _settle(page)
    _assert_centered(page)


def _line_position(page):
    return page.evaluate("""() => {
        const guide = document.getElementById('typewriterLineHighlight').getBoundingClientRect();
        const caret = _pmView.coordsAtPos(_pmView.state.selection.head);
        return {scroll: document.querySelector('#sceneModal .modal-content').scrollTop,
            top: guide.top, height: guide.height, head: _pmView.state.selection.head,
            caretTop: caret.top, caretBottom: caret.bottom};
    }""")


def test_home_end_keep_the_highlight_stable_across_inline_fonts(page, server):
    _ready(page, server)
    page.evaluate("""() => {
        const state = _pmView.state, start = state.selection.$head.start();
        const nodes = [state.schema.text('plain '),
            state.schema.text('code', [state.schema.marks.code.create()]), state.schema.text(' tail')];
        let tr = state.tr.replaceWith(start, state.selection.$head.end(), nodes);
        tr = tr.setSelection(_PM.TextSelection.create(tr.doc, start + 8)).setMeta('pointer', true);
        _pmView.dispatch(tr);
        _pmView.focus();
    }""")
    _settle(page)
    before = _line_position(page)
    for key in ["Home", "End", "Home", "ArrowRight"]:
        page.keyboard.press(key)
        _settle(page)
        after = _line_position(page)
        assert abs(after["scroll"] - before["scroll"]) <= 1, (key, before, after)
        assert abs(after["top"] - before["top"]) <= 1, (key, before, after)
        assert abs(after["height"] - before["height"]) <= 1, (key, before, after)


@pytest.mark.parametrize("key,direction", [("ArrowUp", -1), ("ArrowDown", 1)])
def test_vertical_navigation_from_a_wrapped_line_end_follows_the_new_line(page, server, key, direction):
    _ready(page, server)
    page.keyboard.press("ArrowDown")
    _settle(page)
    page.keyboard.press("End")
    _settle(page)
    before = _line_position(page)
    page.keyboard.press(key)
    _settle(page)
    after = _line_position(page)
    assert direction * ((after["top"] + after["scroll"]) - (before["top"] + before["scroll"])) > 1
    # coordsAtPos without affinity sees the next row at a soft wrap. Check
    # the displayed line itself against the typewriter's reading height.
    assert page.evaluate("""() => {
        const guide = document.getElementById('typewriterLineHighlight').getBoundingClientRect();
        const box = document.querySelector('#sceneModal .modal-content').getBoundingClientRect();
        return Math.abs((guide.top + guide.bottom) / 2 - (box.top + box.height * .42)) <= 2;
    }""")


def test_shift_home_end_select_within_the_line_without_scrolling(page, server):
    _ready(page, server)
    page.keyboard.press("ArrowDown")
    page.keyboard.press("Home")
    _settle(page)
    row_start = page.evaluate("_pmView.state.selection.head")
    for _ in range(5):
        page.keyboard.press("ArrowRight")
    _settle(page)
    middle = page.evaluate("_pmView.state.selection.head")
    before = _scroll(page)

    def selection():
        return page.evaluate("[_pmView.state.selection.anchor, _pmView.state.selection.head]")

    def same_scroll_and_no_line_guide():
        assert abs(_scroll(page) - before) <= 1
        expect(page.locator('#typewriterLineHighlight')).to_be_hidden()

    page.keyboard.press("Shift+End")
    _settle(page)
    anchor, row_end = selection()
    assert anchor == middle and row_end > middle
    # The end is on the row being written, not the start of the next one.
    assert page.evaluate("""([a, b]) => {
        const row = _pmView.coordsAtPos(a), end = _pmView.coordsAtPos(b, -1);
        return Math.max(row.top, end.top) < Math.min(row.bottom, end.bottom);
    }""", [middle, row_end])
    same_scroll_and_no_line_guide()

    page.keyboard.press("Shift+Home")
    _settle(page)
    assert selection() == [middle, row_start]
    same_scroll_and_no_line_guide()

    # From the start of the row, Shift+End then Shift+Home comes back to it,
    # even where the row ends at a soft wrap.
    page.keyboard.press("Home")
    page.keyboard.press("Shift+End")
    _settle(page)
    assert selection() == [row_start, row_end]
    page.keyboard.press("Shift+Home")
    _settle(page)
    assert selection() == [row_start, row_start]


@pytest.mark.parametrize("width", [1440, 800])
def test_typewriter_toggle_is_visible_remembers_state_and_preserves_selection(page, server, width, tmp_path):
    page.set_viewport_size({"width": width, "height": 900})
    _ready(page, server, enabled=False)
    button = page.locator("#sceneEditTypewriterBtn")
    expect(button).to_be_visible()
    expect(button).to_have_attribute("aria-checked", "false")
    page.keyboard.press("Shift+ArrowDown")
    page.wait_for_function("() => !_pmView.state.selection.empty")
    _settle(page)
    selection = page.evaluate("({from: _pmView.state.selection.from, to: _pmView.state.selection.to})")
    before = _scroll(page)
    # Click where the control is already visible; locator.click() first
    # scrolls sticky controls into view, which would invalidate this check.
    box = button.bounding_box()
    assert 0 <= box["x"] < box["x"] + box["width"] <= width
    assert 0 <= box["y"] < box["y"] + box["height"] <= 900
    page.mouse.click(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
    expect(button).to_have_attribute("aria-checked", "true")
    expect(button).to_have_accessible_name("Keep line steady")
    _settle(page)
    assert abs(_scroll(page) - before) <= 1
    assert page.evaluate("({from: _pmView.state.selection.from, to: _pmView.state.selection.to})") == selection
    assert page.evaluate("_pmView.hasFocus()")
    expect(page.locator('#typewriterLineHighlight')).to_be_hidden()
    page.keyboard.press('ArrowRight')
    _settle(page)
    _assert_centered(page)
    page.screenshot(path=str(tmp_path / f"typewriter-{width}.png"))
    page.evaluate("selectTheme('dark')")
    _settle(page)
    page.screenshot(path=str(tmp_path / f"typewriter-{width}-dark.png"))

    page.reload()
    page.wait_for_function("() => !!window._PM && !!window._pmView")
    enter_edit_mode(page)
    expect(button).to_have_attribute("aria-checked", "true")
    button.focus()
    page.keyboard.press("Space")
    expect(button).to_have_attribute("aria-checked", "false")
    open_scene_appearance(page)
    expect(page.locator("#modalTypewriterBtn")).to_have_attribute("aria-checked", "false")
    page.locator("#modalTypewriterBtn").click()
    expect(page.locator("#modalTypewriterBtn")).to_have_attribute("aria-checked", "true")
    page.locator("#modalTypewriterBtn").click()
    expect(button).to_have_attribute("aria-checked", "false")
    page.reload()
    page.wait_for_function("() => !!window._PM && !!window._pmView")
    enter_edit_mode(page)
    expect(button).to_have_attribute("aria-checked", "false")


def test_typewriter_position_switches_between_center_and_bottom(page, server):
    _ready(page, server, enabled=True)
    page.locator("#sceneEditCenterOptionsBtn").click()
    pop = page.locator("#sceneCenterPopover")
    expect(pop).to_be_visible()
    bottom_radio = pop.get_by_role("radio", name="Bottom")
    center_radio = pop.get_by_role("radio", name="Center")
    expect(center_radio).to_be_checked()

    bottom_radio.click(force=True)
    page.wait_for_function("() => localStorage.getItem('proseview-typewriter-position') === 'bottom'")
    _settle(page)
    delta_bottom = page.evaluate("""() => {
        const caret = _pmView.coordsAtPos(_pmView.state.selection.head);
        const box = document.querySelector('#sceneModal .modal-content').getBoundingClientRect();
        const target = Math.max(box.height * 0.42, Math.min(box.height * 0.80, box.height - 92));
        return Math.abs((caret.top + caret.bottom) / 2 - (box.top + target));
    }""")
    assert delta_bottom <= 3

    page.reload()
    page.wait_for_function("() => !!window._PM && !!window._pmView")
    enter_edit_mode(page)
    page.locator("#sceneEditCenterOptionsBtn").click()
    expect(pop.get_by_role("radio", name="Bottom")).to_be_checked()
    pop.get_by_role("radio", name="Center").click(force=True)
    _settle(page)
    assert page.evaluate("() => localStorage.getItem('proseview-typewriter-position')") == "center"


def test_typewriter_line_tracks_wrapping_and_hides_when_focus_leaves(page, server):
    _ready(page, server)
    page.keyboard.press('ArrowDown')
    _settle(page)
    _assert_centered(page)
    before = page.evaluate('_pmView.state.doc.toJSON()')
    page.set_viewport_size({'width': 850, 'height': 1000})
    page.wait_for_function("""() => {
        const guide = document.getElementById('typewriterLineHighlight').getBoundingClientRect();
        const caret = _pmView.coordsAtPos(_pmView.state.selection.head);
        return Math.abs((caret.top + caret.bottom) / 2 - (guide.top + guide.bottom) / 2) <= 2;
    }""")
    assert page.evaluate('_pmView.state.doc.toJSON()') == before
    page.locator('#sceneEditTypewriterBtn').focus()
    expect(page.locator('#typewriterLineHighlight')).to_be_hidden()
    page.evaluate('_pmView.focus()')
    expect(page.locator('#typewriterLineHighlight')).to_be_visible()
    page.keyboard.press('Escape')
    page.wait_for_function('() => !_pmEditMode')
    expect(page.locator('#typewriterLineHighlight')).to_be_hidden()


def test_typewriter_lamp_tracks_caret_and_keeps_scrolling_preference(page, server):
    page.emulate_media(reduced_motion='reduce')
    _ready(page, server, enabled=False)
    opts_btn = page.locator('#sceneEditTypewriterOptionsBtn')
    opts_btn.click()
    pop = page.locator('#sceneTypewriterPopover')
    expect(pop).to_be_visible()
    lamp_toggle = pop.locator('#twPopoverPaperBtn')
    scroll_toggle = page.locator('#sceneEditTypewriterBtn')
    sound_toggle = pop.get_by_role('switch', name='Key sounds')
    carriage = page.locator('.typewriter-lamp-carriage')
    beam = page.locator('.typewriter-lamp-beam')
    expect(lamp_toggle).to_have_attribute('aria-checked', 'false')
    expect(sound_toggle).to_be_hidden()

    lamp_toggle.click()
    expect(carriage).to_be_visible()
    expect(scroll_toggle).to_have_attribute('aria-checked', 'false')
    expect(sound_toggle).to_have_attribute('aria-checked', 'false')
    page.keyboard.press('Escape')
    expect(opts_btn).to_be_focused()
    page.evaluate('_pmView.focus()')
    _settle(page)

    before = carriage.bounding_box()['x']
    page.keyboard.type('Test')
    _settle(page)
    assert carriage.bounding_box()['x'] > before
    assert page.evaluate("""() => {
        const caret = _pmView.coordsAtPos(_pmView.state.selection.head);
        const lamp = document.querySelector('.typewriter-lamp-carriage').getBoundingClientRect();
        return Math.abs(lamp.left + lamp.width / 2 - caret.left) < 2 && lamp.top >= caret.top;
    }""")

    scroll_toggle.click()
    expect(scroll_toggle).to_have_attribute('aria-checked', 'true')
    expect(carriage).to_be_visible()
    page.evaluate('_pmView.focus()')
    page.keyboard.press('Enter')
    _settle(page)
    assert page.evaluate("""() => {
        const box = document.querySelector('#sceneModal .modal-content').getBoundingClientRect();
        const caret = _pmView.coordsAtPos(_pmView.state.selection.head);
        return Math.abs((caret.top + caret.bottom) / 2 - (box.top + box.height * 0.42)) <= 2;
    }""")

    opts_btn.click()
    lamp_toggle.click()
    expect(carriage).to_be_hidden()
    expect(scroll_toggle).to_have_attribute('aria-checked', 'true')
    lamp_toggle.click()
    page.keyboard.press('Escape')
    page.evaluate('_pmView.focus()')
    page.keyboard.press('ControlOrMeta+s')
    page.wait_for_function('() => !_pmEditMode')
    expect(beam).to_be_hidden()
    expect(carriage).to_be_hidden()
    page.reload()
    page.wait_for_function('() => !!window._PM && !!window._pmView')
    expect(beam).to_be_hidden()
    expect(carriage).to_be_hidden()
    open_scene_appearance(page)
    expect(page.locator('#modalTypewriterLampBtn')).to_have_attribute('aria-checked', 'true')
    expect(page.locator('#modalTypewriterBtn')).to_have_attribute('aria-checked', 'true')


def test_typewriter_lamp_can_be_toggled_while_reading(page, server):
    open_scene(page, server, LARGE_SCENE_REL)
    page.evaluate("setSceneToolbarMode('pinned')")
    editor = page.locator('#sceneProseHost .ProseMirror')
    beam = page.locator('.typewriter-lamp-beam')
    carriage = page.locator('.typewriter-lamp-carriage')
    rail = page.locator('.typewriter-lamp-rail')
    lamp_toggle = page.get_by_role('switch', name='Typewriter mode')
    reading_font = editor.evaluate('el => getComputedStyle(el).fontFamily')
    expect(editor).to_have_attribute('contenteditable', 'false')
    expect(beam).to_be_hidden()

    open_scene_appearance(page)
    lamp_toggle.click()
    expect(lamp_toggle).to_have_attribute('aria-checked', 'true')
    expect(page.locator('#modalFontOverrideBadge')).to_be_visible()
    expect(page.locator('#modalFontSelect')).to_be_disabled()
    expect(editor).to_have_attribute('contenteditable', 'false')
    expect(beam).to_be_hidden()
    expect(carriage).to_be_hidden()
    expect(rail).to_be_hidden()
    paper_font = editor.evaluate('el => getComputedStyle(el).fontFamily')
    assert paper_font != reading_font
    page.keyboard.press('Escape')

    enter_edit_mode(page)
    expect(beam).to_be_visible()
    expect(carriage).to_be_visible()
    expect(rail).to_be_visible()
    assert editor.evaluate('el => getComputedStyle(el).fontFamily') == paper_font
    page.keyboard.press('Escape')
    expect(editor).to_have_attribute('contenteditable', 'false')
    expect(beam).to_be_hidden()
    expect(carriage).to_be_hidden()
    expect(rail).to_be_hidden()
    assert editor.evaluate('el => getComputedStyle(el).fontFamily') == paper_font

    open_scene_appearance(page)
    lamp_toggle.click()
    expect(beam).to_be_hidden()
    expect(page.locator('#modalFontOverrideBadge')).to_be_hidden()
    expect(page.locator('#modalFontSelect')).to_be_enabled()
    assert editor.evaluate('el => getComputedStyle(el).fontFamily') == reading_font


def test_typewriter_glow_sliders_remember_intensity_angle_and_reach(page, server):
    _ready(page, server, enabled=False)
    page.evaluate("selectTheme('graphite-dark')")
    page.locator('#sceneEditTypewriterOptionsBtn').click()
    pop = page.locator('#sceneTypewriterPopover')
    slider = pop.get_by_role('slider', name='Brightness')
    angle = pop.get_by_role('slider', name='Spread')
    reach = pop.get_by_role('slider', name='Reach')
    expect(slider).to_be_hidden()
    expect(angle).to_be_hidden()
    expect(reach).to_be_hidden()
    pop.locator('#twPopoverPaperBtn').click()
    expect(slider).to_have_value('60')
    expect(angle).to_have_value('150')
    expect(reach).to_have_value('100')
    beam = page.locator('.typewriter-lamp-beam')
    initial_opacity = float(beam.evaluate('el => getComputedStyle(el).opacity'))
    assert initial_opacity > 0

    angle.press('Home')
    expect(angle).to_have_attribute('aria-valuetext', '60 degrees')
    narrow_glow = beam.evaluate('el => getComputedStyle(el).backgroundImage')
    assert 'conic-gradient' in narrow_glow
    angle.press('End')
    expect(angle).to_have_attribute('aria-valuetext', '240 degrees')
    expect(page.locator('#modalTypewriterGlowAngleValue')).to_have_text('240°')
    wide_glow = beam.evaluate('el => getComputedStyle(el).backgroundImage')
    assert 'conic-gradient' in wide_glow and wide_glow != narrow_glow
    assert float(beam.evaluate('el => getComputedStyle(el).opacity')) == initial_opacity

    reach.press('Home')
    expect(reach).to_have_attribute('aria-valuetext', '40%')
    near_beam = beam.bounding_box()
    lamp = page.locator('.typewriter-lamp-carriage')
    lamp_position = lamp.bounding_box()
    reach.press('End')
    expect(reach).to_have_attribute('aria-valuetext', '200%')
    expect(page.locator('#modalTypewriterGlowReachValue')).to_have_text('200%')
    far_beam = beam.bounding_box()
    assert far_beam['width'] > near_beam['width'] and far_beam['height'] > near_beam['height']
    assert lamp.bounding_box() == lamp_position
    expect(angle).to_have_value('240')
    assert float(beam.evaluate('el => getComputedStyle(el).opacity')) == initial_opacity

    slider.press('End')
    expect(slider).to_have_attribute('aria-valuetext', '100%')
    assert float(beam.evaluate('el => getComputedStyle(el).opacity')) > initial_opacity
    slider.press('Home')
    expect(slider).to_have_attribute('aria-valuetext', 'Off')
    expect(page.locator('#modalTypewriterGlowValue')).to_have_text('Off')
    expect(beam).to_have_css('opacity', '0')
    expect(page.locator('.typewriter-lamp-carriage')).to_be_visible()
    assert 'Courier New' in page.locator('#sceneProseHost .ProseMirror').evaluate('el => getComputedStyle(el).fontFamily')

    page.reload()
    page.wait_for_function('() => !!window._PM && !!window._pmView')
    enter_edit_mode(page)
    page.locator('#sceneEditTypewriterOptionsBtn').click()
    expect(slider).to_have_value('0')
    expect(angle).to_have_value('240')
    expect(reach).to_have_value('200')
    expect(beam).to_have_css('opacity', '0')


def test_typewriter_glow_warmth_changes_color_at_constant_brightness(page, server):
    _ready(page, server, enabled=False)
    page.evaluate("selectTheme('graphite-dark')")
    page.locator('#sceneEditTypewriterOptionsBtn').click()
    pop = page.locator('#sceneTypewriterPopover')
    warmth = pop.get_by_role('slider', name='Warmth')
    expect(warmth).to_be_hidden()
    pop.locator('#twPopoverPaperBtn').click()
    expect(warmth).to_have_value('65')
    beam = page.locator('.typewriter-lamp-beam')
    expect(beam).to_be_visible()
    read_light = """el => {
        const ctx = document.createElement('canvas').getContext('2d');
        const style = getComputedStyle(el);
        const color = property => {
            ctx.fillStyle = style.getPropertyValue(property).trim();
            ctx.fillRect(0, 0, 1, 1);
            const rgb = Array.from(ctx.getImageData(0, 0, 1, 1).data).slice(0, 3);
            const linear = rgb.map(channel => {
                const srgb = channel / 255;
                return srgb <= 0.04045 ? srgb / 12.92 : ((srgb + 0.055) / 1.055) ** 2.4;
            });
            return { rgb, luminance: linear[0] * 0.2126 + linear[1] * 0.7152 + linear[2] * 0.0722 };
        };
        return { opacity: style.opacity, gradient: style.backgroundImage,
            beam: color('--glow-light'), core: color('--glow-core') };
    }"""
    warmth.press('Home')
    expect(warmth).to_have_attribute('aria-valuetext', 'Neutral')
    neutral = beam.evaluate(read_light)
    warmth.press('End')
    expect(warmth).to_have_attribute('aria-valuetext', 'Amber')
    expect(page.locator('#modalTypewriterGlowWarmthValue')).to_have_text('Amber')
    amber = beam.evaluate(read_light)
    assert 'conic-gradient' in neutral['gradient'] and amber['gradient'] != neutral['gradient']
    assert amber['opacity'] == neutral['opacity']
    for region in ('beam', 'core'):
        assert len(set(neutral[region]['rgb'])) == 1
        assert amber[region]['rgb'][0] > amber[region]['rgb'][2]
        assert abs(amber[region]['luminance'] - neutral[region]['luminance']) < 0.005

    page.reload()
    page.wait_for_function('() => !!window._PM && !!window._pmView')
    enter_edit_mode(page)
    page.locator('#sceneEditTypewriterOptionsBtn').click()
    expect(warmth).to_have_value('100')
    expect(pop.get_by_role('slider', name='Brightness')).to_have_value('60')


def test_typewriter_font_chips_and_lamp_presets_persist(page, server):
    _ready(page, server, enabled=False)
    page.locator('#sceneEditTypewriterOptionsBtn').click()
    pop = page.locator('#sceneTypewriterPopover')
    pop.locator('#twPopoverPaperBtn').click()

    pop.get_by_role('button', name='Slab').click()
    assert page.evaluate("() => localStorage.getItem('proseview-typewriter-font')") == 'slab'
    assert 'American Typewriter' in page.locator('#sceneProseHost .ProseMirror').evaluate('el => getComputedStyle(el).fontFamily')

    pop.get_by_role('button', name='Late').click()
    assert page.locator('#modalTypewriterGlow').input_value() == '42'
    assert page.locator('#modalTypewriterGlowWarmth').input_value() == '92'
    assert page.locator('#modalTypewriterGlowAngle').input_value() == '115'

    pop.get_by_role('button', name='Reset lamp').click()
    assert page.locator('#modalTypewriterGlow').input_value() == '60'
    assert page.locator('#modalTypewriterGlowWarmth').input_value() == '65'
    assert page.locator('#modalTypewriterGlowAngle').input_value() == '150'

    pop.get_by_role('button', name='Keep reading').click()
    open_scene_appearance(page)
    expect(page.locator('#modalFontOverrideBadge')).to_be_hidden()
    expect(page.locator('#modalFontSelect')).to_be_enabled()


def test_typewriter_popover_stays_in_viewport_at_200_percent_zoom(page, server):
    _ready(page, server, enabled=False)
    page.set_viewport_size({'width': 1280, 'height': 720})
    page.evaluate("""() => {
        document.body.style.zoom = '2';
        syncCssZoomViewport();
    }""")
    page.locator('#sceneEditTypewriterOptionsBtn').click()
    pop = page.locator('#sceneTypewriterPopover')
    pop.locator('#twPopoverPaperBtn').click()
    _settle(page)
    rect = pop.evaluate("""el => {
        const r = el.getBoundingClientRect();
        return { left: r.left, top: r.top, right: r.right, bottom: r.bottom,
                 width: r.width, scrollW: el.scrollWidth, clientW: el.clientWidth,
                 vw: window.innerWidth, vh: window.innerHeight };
    }""")
    assert rect['left'] >= 0, rect
    assert rect['top'] >= 0, rect
    assert rect['right'] <= rect['vw'] + 1, rect
    assert rect['bottom'] <= rect['vh'] + 1, rect
    assert rect['width'] >= 1000, rect
    assert rect['scrollW'] <= rect['clientW'] + 1, rect

    # Narrower viewport at 200% zoom collapses cleanly without horizontal clipping.
    page.set_viewport_size({'width': 900, 'height': 720})
    page.evaluate('syncCssZoomViewport()')
    _settle(page)
    narrow = pop.evaluate("""el => {
        const r = el.getBoundingClientRect();
        return { left: r.left, top: r.top, right: r.right, bottom: r.bottom,
                 width: r.width, scrollW: el.scrollWidth, clientW: el.clientWidth,
                 vw: window.innerWidth, vh: window.innerHeight,
                 isNarrow: el.classList.contains('is-narrow') };
    }""")
    assert narrow['isNarrow'], narrow
    assert narrow['left'] >= 0 and narrow['top'] >= 0, narrow
    assert narrow['right'] <= narrow['vw'] + 1 and narrow['bottom'] <= narrow['vh'] + 1, narrow
    assert narrow['width'] >= 800, narrow
    assert narrow['scrollW'] <= narrow['clientW'] + 1, narrow


def test_typewriter_popover_receives_keyboard_focus_from_appearance_menu(page, server):
    open_scene(page, server, LARGE_SCENE_REL)
    page.evaluate("setSceneToolbarMode('pinned')")
    open_scene_appearance(page)
    page.locator('#modalTypewriterSettingsBtn').click()
    pop = page.locator('#sceneTypewriterPopover')
    expect(pop).to_be_visible()
    expect(page.locator('#twPopoverPaperBtn')).to_be_focused()
    page.keyboard.press('Space')
    expect(page.locator('#twPopoverPaperBtn')).to_have_attribute('aria-checked', 'true')
    page.keyboard.press('Tab')
    assert page.evaluate("() => document.getElementById('sceneTypewriterPopover').contains(document.activeElement)")
    page.keyboard.press('Escape')
    expect(pop).to_be_hidden()
    expect(page.locator('#sceneAppearanceBtn')).to_be_focused()


def test_typewriter_mode_keeps_source_gutter_in_read_mode_when_line_numbers_on(page, server):
    open_scene(page, server, LARGE_SCENE_REL)
    page.evaluate("setSceneToolbarMode('pinned')")
    page.evaluate("() => { if (!_lineNumbersOn) toggleLineNumbers(); }")
    open_scene_appearance(page)
    page.get_by_role('switch', name='Typewriter mode').click()
    page.keyboard.press('Escape')
    gutter = page.locator('#sceneProseHost .source-wrap-gutter').first
    expect(gutter).to_be_visible()
    pad_left = page.locator('#modalBody').evaluate('el => parseFloat(getComputedStyle(el).paddingLeft) || 0')
    assert pad_left > 0

    enter_edit_mode(page)
    expect(gutter).to_be_hidden()
    assert page.locator('#modalBody').evaluate('el => parseFloat(getComputedStyle(el).paddingLeft) || 0') == 0


def test_typewriter_theme_paper_adds_grain_over_the_scene_surface(page, server):
    open_scene(page, server, LARGE_SCENE_REL)
    scroller = page.locator(SCROLLER)
    themes = ('light', 'dark', 'docsify', 'hopscotch', 'graphite-light', 'graphite-dark')
    surfaces = {}
    for theme in themes:
        page.evaluate('selectTheme', theme)
        surfaces[theme] = scroller.evaluate('el => getComputedStyle(el).backgroundColor')

    open_scene_appearance(page)
    page.get_by_role('switch', name='Typewriter mode').click()
    page.keyboard.press('Escape')
    expect(scroller).to_have_attribute('data-tw-paper', 'theme')
    for theme in themes:
        page.evaluate('selectTheme', theme)
        expect(scroller).to_have_css('background-color', surfaces[theme])
        assert 'repeating-linear-gradient' in scroller.evaluate('el => getComputedStyle(el).backgroundImage')
