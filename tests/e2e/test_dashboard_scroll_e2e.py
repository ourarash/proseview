"""With the right dock open, the dashboard scrollbar sits beside the dock."""
import pytest

pytest.importorskip("playwright.sync_api")

pytestmark = pytest.mark.e2e_browser


def _state(page):
    return page.evaluate(
        """() => ({
            open: document.body.classList.contains('discuss-open'),
            bodyTop: document.body.scrollTop,
            bodyRight: document.body.getBoundingClientRect().right,
            bodyLeft: document.body.getBoundingClientRect().left,
            bodyScrolls: document.body.scrollHeight > document.body.clientHeight,
            windowY: window.scrollY,
            dockLeft: document.getElementById('discussPanel').getBoundingClientRect().left,
        })"""
    )


def test_dashboard_scrolls_beside_the_open_dock_and_keeps_its_place(page, server):
    # The Outline tab, since its scenes make it taller than the window.
    page.set_viewport_size({"width": 1440, "height": 420})
    page.goto(f"{server.base_url}#/tab/outline", wait_until="load")
    page.wait_for_selector("#dashboardAgentBtn")
    page.evaluate("window.scrollTo(0, 240)")

    page.locator("#dashboardAgentBtn").click()
    page.wait_for_selector("#discussPanel:not([hidden])")
    state = _state(page)
    # The body is the scroller, ending where the dock begins, so its bar
    # sits between the dashboard and the dock rather than past the dock.
    assert state["bodyScrolls"]
    assert abs(state["bodyRight"] - state["dockLeft"]) <= 1
    assert state["windowY"] == 0
    assert state["bodyTop"] == 240

    # Over the dashboard itself, wherever the bar and file browser leave it.
    page.mouse.move(state["bodyLeft"] + 200, 300)
    page.mouse.wheel(0, 200)
    page.wait_for_function("document.body.scrollTop > 300")
    assert page.evaluate("window.scrollY") == 0

    # A scene and back returns to the same place on the dashboard.
    before = page.evaluate("document.body.scrollTop")
    page.evaluate("openSceneModal(paths[0])")
    page.wait_for_selector("#sceneModal", state="visible")
    page.go_back()
    page.wait_for_function("!document.documentElement.dataset.view")
    page.wait_for_function("top => Math.abs(document.body.scrollTop - top) <= 1", arg=before)

    # Closing the dock hands the place back to the window, or its end when
    # the wider page is now too short to reach it.
    page.locator("#dashboardAgentBtn").click()
    page.wait_for_selector("#discussPanel", state="hidden")
    page.wait_for_function(
        "top => Math.abs(window.scrollY - Math.min(top, document.documentElement.scrollHeight - innerHeight)) <= 1", arg=before)
    assert page.evaluate("window.scrollY") > 0
    assert page.evaluate("document.body.scrollTop") == 0
