"""The shared right dock remembers its width without saving temporary clamps."""
import pytest

pytest.importorskip("playwright.sync_api")
from .test_browser_e2e import open_scene
from .test_btw_e2e import _open_discuss_agent

pytestmark = pytest.mark.e2e_browser


def _width(page):
    return page.locator("#discussPanel").bounding_box()["width"]


def _expect_width(page, width):
    page.wait_for_function("width => Math.abs(document.getElementById('discussPanel').getBoundingClientRect().width - width) <= 1", arg=width, timeout=5000)


@pytest.mark.parametrize("interaction", ["drag", "keyboard"])
def test_right_dock_width_survives_refresh_and_switching_tabs(page, server, interaction):
    page.set_viewport_size({"width": 1600, "height": 1000})
    open_scene(page, server)
    _open_discuss_agent(page, "claude")
    handle = page.get_by_role("separator", name="Resize side panel")
    before = _width(page)
    if interaction == "drag":
        box = handle.bounding_box()
        x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
        page.mouse.move(x, y)
        page.mouse.down()
        page.mouse.move(x - 120, y, steps=5)
        page.mouse.up()
    else:
        handle.focus()
        for _ in range(4):
            page.keyboard.press("ArrowRight")
    preferred = _width(page)
    assert preferred > before + 60
    page.reload()
    _open_discuss_agent(page, "claude")
    _expect_width(page, preferred)
    _open_discuss_agent(page, "codex")
    _expect_width(page, preferred)
    page.evaluate("showScenePanelTab('analysis')")
    _expect_width(page, preferred)
    page.reload()
    page.evaluate("showScenePanelTab('analysis')")
    _expect_width(page, preferred)


def test_a_temporary_narrow_window_does_not_replace_the_preferred_dock_width(page, server):
    page.set_viewport_size({"width": 1600, "height": 1000})
    open_scene(page, server)
    _open_discuss_agent(page, "claude")
    page.get_by_role("separator", name="Resize side panel").press("End")
    preferred = _width(page)
    assert preferred > 500
    page.set_viewport_size({"width": 1000, "height": 1000})
    page.wait_for_function("document.getElementById('discussPanel').getBoundingClientRect().width <= 500")
    page.reload()
    _open_discuss_agent(page, "claude")
    assert _width(page) <= 500
    page.set_viewport_size({"width": 1600, "height": 1000})
    _expect_width(page, preferred)
    page.reload()
    _open_discuss_agent(page, "claude")
    _expect_width(page, preferred)
