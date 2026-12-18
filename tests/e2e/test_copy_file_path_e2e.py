"""Copy the file being viewed, independently of the sidebar selection."""

from urllib.parse import quote, unquote, urlsplit

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import expect

from .conftest import SCENE_REL
from .test_browser_e2e import open_scene, open_discuss

pytestmark = pytest.mark.e2e_browser


@pytest.mark.parametrize("view", ["scene", "file"])
def test_toolbar_copies_relative_absolute_and_url_paths(page, server, view):
    relative = f"manuscript/{SCENE_REL}" if view == "scene" else "plans/research #1 café.md"
    route_path = SCENE_REL if view == "scene" else relative
    if view == "file":
        (server.root / relative).write_text("# Research\n\nA note.\n", encoding="utf-8")
    page.add_init_script("""Object.defineProperty(navigator, 'clipboard', {
        configurable: true,
        value: {writeText: text => {window.__copiedFilePath = text; return Promise.resolve();}}
    })""")
    page.goto(f"{server.base_url}/#/{view}/{quote(route_path, safe='')}")
    toolbar = page.locator("#sceneModal .modal-header" if view == "scene" else "#file-preview-panel .modal-header")
    main = toolbar.get_by_role("button", name="Copy relative path", exact=True)
    main.click()
    expect(page.locator("#sidebarFileToast")).to_have_text("Copied relative path.")
    assert page.evaluate("window.__copiedFilePath") == relative

    options = toolbar.get_by_role("button", name="Copy path options", exact=True)
    options.click()
    menu = toolbar.get_by_role("dialog", name="Copy file path")
    expect(menu).to_be_visible()
    menu.get_by_role("button", name="Copy absolute path", exact=True).click()
    expect(menu).to_be_hidden()
    expect(main).to_be_focused()
    assert page.evaluate("window.__copiedFilePath") == str((server.root / relative).resolve())

    options.click()
    menu.get_by_role("button", name="Copy URL", exact=True).click()
    copied_url = page.evaluate("window.__copiedFilePath")
    assert unquote(urlsplit(copied_url).fragment) == f"/{view}/{route_path}"
    assert copied_url.startswith(server.base_url)
    # Opening the copied address restores the same file, including spaces,
    # a literal hash, and Unicode in its filename.
    page.goto(copied_url)
    page.wait_for_selector("#sceneModal" if view == "scene" else "#filePreviewBody", state="visible")
    main.click()
    assert page.evaluate("window.__copiedFilePath") == relative

    options.click()
    options.press("Escape")
    expect(menu).to_be_hidden()
    expect(options).to_be_focused()

    if view == "scene":
        page.evaluate("navigateScene(1)")
        main.click()
        assert page.evaluate("window.__copiedFilePath") == "manuscript/ch01/02-walk.md"


@pytest.mark.parametrize("width,zoom", [(1024, 1), (1400, 2), (390, 1)])
def test_copy_control_fits_beside_the_dock(page, server, width, zoom):
    page.set_viewport_size({"width": width, "height": 800})
    open_scene(page, server)
    if width > 700:
        open_discuss(page)
    if zoom == 2:
        page.evaluate("document.body.style.zoom = '2'")
        page.wait_for_function("() => document.documentElement.dataset.cssZoom === 'true'")
    metrics = page.evaluate("""() => {
        const h = document.querySelector('#sceneModal .modal-header');
        return {width: h.clientWidth, scroll: h.scrollWidth,
            controls: Array.from(h.querySelectorAll('.modal-header-inner > *, .modal-header-controls > *'))
                .map(el => ({id: el.id || el.className, width: el.getBoundingClientRect().width}))};
    }""")
    assert metrics['scroll'] <= metrics['width'], metrics
    page.locator('#sceneCopyPathOptionsBtn').click()
    menu = page.locator('#sceneCopyPathMenu')
    expect(menu).to_be_visible()
    box = menu.bounding_box()
    assert box and box['x'] >= 0 and box['x'] + box['width'] <= width
