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
    expect(button).to_have_accessible_name("Typewriter scrolling")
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
