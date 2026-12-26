"""The right utility dock pushes the page aside; it never covers it."""

import pytest

pytest.importorskip("playwright.sync_api")

from .test_browser_e2e import open_scene, open_discuss

pytestmark = pytest.mark.e2e_browser

OVERLAP = """() => {
    const dock = document.querySelector('#discussPanel').getBoundingClientRect();
    const body = document.body.getBoundingClientRect();
    return {bodyRight: body.right, dockLeft: dock.left, open: document.body.classList.contains('discuss-open')};
}"""


@pytest.mark.parametrize("width", [1000, 1200, 1600])
@pytest.mark.parametrize("files_open", [True, False])
@pytest.mark.parametrize("pinned", [False, True])
def test_dock_never_covers_the_page(page, server, width, files_open, pinned):
    page.set_viewport_size({"width": width, "height": 800})
    if pinned:
        page.add_init_script("localStorage.setItem('proseview_plan_pinned', 'PL-0001')")
    page.goto(server.base_url)
    page.wait_for_function("() => typeof setSidebarOpen === 'function'")
    page.evaluate(f"setSidebarOpen({'true' if files_open else 'false'})")
    open_discuss(page)
    for where in ("overview", "scene"):
        if where == "scene":
            open_scene(page, server)
            if not page.evaluate("document.body.classList.contains('discuss-open')"):
                open_discuss(page)
        m = page.evaluate(OVERLAP)
        assert m["open"], where
        assert m["bodyRight"] <= m["dockLeft"] + 1, (where, m)


@pytest.mark.parametrize("width", [1100, 1200, 1300])
def test_scene_title_and_close_fit_beside_both_panes(page, server, width):
    """With Files and the side panel open, the title keeps room to be read,
    Close stays inside the scene pane, and Search waits in Tools."""
    page.set_viewport_size({"width": width, "height": 800})
    page.goto(server.base_url)
    page.wait_for_function("() => typeof setSidebarOpen === 'function'")
    page.evaluate("setSidebarOpen(true)")
    open_scene(page, server)
    if not page.evaluate("document.body.classList.contains('discuss-open')"):
        open_discuss(page)
    m = page.evaluate("""() => {
        const header = document.querySelector('#sceneModal .modal-header').getBoundingClientRect();
        const close = document.querySelector('#sceneModal .modal-close').getBoundingClientRect();
        const title = document.getElementById('modalTitle').getBoundingClientRect();
        return {headerRight: header.right, closeRight: close.right, title: title.width};
    }""")
    assert m["closeRight"] <= m["headerRight"] + 1, m
    assert m["title"] >= 60, m
    search = page.locator("#sceneModal button[aria-label='Search files']")
    if not search.is_visible():
        page.locator("#sceneMoreBtn").click()
        assert page.locator("#sceneMoreMenu .scene-toolbar-compact-action", has_text="Search files").is_visible()


def test_the_side_panel_drags_as_narrow_as_you_like_and_comes_back(page, server):
    """No 340px floor: dragged right it narrows to the last width that still
    shows its tabs, keeps the handle in reach, nothing runs off its edge, and
    the width survives a reload and drags back out."""
    page.set_viewport_size({"width": 1400, "height": 800})
    open_scene(page, server)
    open_discuss(page)
    handle = page.locator("#discussResizeHandle")

    def drag_to(x):
        box = handle.bounding_box()
        y = box["y"] + 200
        page.mouse.move(box["x"] + box["width"] / 2, y)
        page.mouse.down()
        page.mouse.move(x, y, steps=8)
        page.mouse.up()

    def check_narrow():
        return page.evaluate("""() => {
            const panel = document.getElementById('discussPanel').getBoundingClientRect();
            const handle = document.getElementById('discussResizeHandle').getBoundingClientRect();
            const out = [...document.querySelectorAll('#discussPanel .utility-tab, #discussPanel button, #discussPanel select')]
                .filter(e => e.offsetParent && e.id !== 'discussResizeHandle')
                .filter(e => { const r = e.getBoundingClientRect(); return r.width > 0 && r.right > panel.right + 1; })
                .map(e => e.id || e.className);
            return {width: Math.round(panel.width), handleIn: handle.left >= 0 && handle.right <= innerWidth,
                    narrow: document.getElementById('discussPanel').classList.contains('is-narrow'), out};
        }""")

    drag_to(1399)
    m = check_narrow()
    assert m["width"] < 200, m
    assert m["narrow"] and m["handleIn"] and m["out"] == [], m
    for tab in ("history", "codex", "group"):
        page.evaluate(f"(DISCUSS_AGENTS.indexOf('{tab}') >= 0 ? showDiscussAgentTab : showScenePanelTab)('{tab}')")
        page.wait_for_timeout(300)
        assert check_narrow()["out"] == [], (tab, check_narrow())

    width = m["width"]
    page.reload()
    page.wait_for_selector("#discussPanel:not([hidden])")
    assert abs(page.evaluate("document.getElementById('discussPanel').getBoundingClientRect().width") - width) <= 2

    drag_to(900)
    m = check_narrow()
    assert m["width"] > 400 and not m["narrow"], m
