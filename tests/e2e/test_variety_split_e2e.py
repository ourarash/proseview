"""The divider between the two word variety cards trades width between them."""
import pytest

pytest.importorskip("playwright.sync_api")

pytestmark = pytest.mark.e2e_browser


def _widths(page):
    return page.evaluate(
        """() => {
            const h = document.getElementById('varietySplitHandle');
            return [h.previousElementSibling, h.nextElementSibling]
                .map(el => Math.round(el.getBoundingClientRect().width));
        }"""
    )


def test_dragging_the_divider_resizes_both_cards_and_is_remembered(page, server):
    page.set_viewport_size({"width": 1600, "height": 1000})
    page.goto(server.base_url + "#/tab/analysis", wait_until="load")
    page.wait_for_selector("#analysisContent:not([hidden])")
    handle = page.locator("#varietySplitHandle")
    handle.scroll_into_view_if_needed()

    left, right = _widths(page)
    total = left + right
    box = handle.bounding_box()
    x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x - 200, y, steps=5)
    page.mouse.up()

    new_left, new_right = _widths(page)
    assert new_left < left - 150
    assert abs((new_left + new_right) - total) <= 2

    page.reload(wait_until="load")
    page.wait_for_selector("#analysisContent:not([hidden])")
    assert abs(_widths(page)[0] - new_left) <= 2

    # Neither card shrinks past its floor; double-click restores the default.
    handle.focus()
    page.keyboard.press("Home")
    assert _widths(page)[0] >= 280
    handle.dblclick()
    assert abs(_widths(page)[0] - left) <= 2


def test_the_chart_redraws_at_its_new_width_instead_of_stretching(page, server):
    page.set_viewport_size({"width": 1600, "height": 1000})
    page.goto(server.base_url + "#/tab/analysis", wait_until="load")
    page.wait_for_selector("#analysisContent:not([hidden])")
    handle = page.locator("#varietySplitHandle")
    handle.focus()
    page.keyboard.press("Home")
    # The canvas's own pixels follow its box, so nothing is stretched.
    page.wait_for_function(
        """() => {
            const c = document.getElementById('lexicalScatterChart');
            return c.width > 500 && Math.abs(c.width / devicePixelRatio - c.getBoundingClientRect().width) <= 2;
        }"""
    )


def test_overview_divider_resizes_progress_and_pick_up(page, server):
    page.set_viewport_size({"width": 1600, "height": 1000})
    page.goto(server.base_url, wait_until="load")
    handle = page.locator("#overviewSplitHandle")
    handle.wait_for(state="visible")
    widths = """() => {
        const h = document.getElementById('overviewSplitHandle');
        return [h.previousElementSibling, h.nextElementSibling]
            .map(el => Math.round(el.getBoundingClientRect().width));
    }"""
    left, right = page.evaluate(widths)
    handle.focus()
    page.keyboard.press("Shift+ArrowLeft")
    new_left, new_right = page.evaluate(widths)
    assert new_left < left and new_right > right
    assert abs((new_left + new_right) - (left + right)) <= 2
