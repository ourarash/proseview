"""Wheel text zoom through the live reading and diff views."""

from __future__ import annotations

import re
from base64 import b64decode
from pathlib import Path
from urllib.parse import quote

import pytest

pytest.importorskip("playwright.sync_api", reason="pip install -e '.[e2e]'")

from playwright.sync_api import Locator, Page, expect  # noqa: E402

from .conftest import (  # noqa: E402
    LARGE_SCENE_REL,
    SCENE_REL,
    ProseviewServer,
    _build_repo,
    _start_server,
    _stop_server,
)
from .test_browser_e2e import wait_for_settled_answers  # noqa: E402
from .test_btw_e2e import _open_discuss_agent  # noqa: E402
from .test_diff_e2e import _create_history_backup, _open_history_tab  # noqa: E402
from .test_plans_e2e import _open_plans  # noqa: E402
from .test_reading_room_e2e import _seed_issue  # noqa: E402

pytestmark = pytest.mark.e2e_browser

SCENE = "#sceneProseHost .ProseMirror"
NOTE = "story-bible/zoom-note.md"
YAML = "story-bible/zoom-data.yaml"
LONG_YAML = "story-bible/zoom-long-data.yaml"
TABLE_SCENE = "ch03/99-harbor-schedule.md"
SIZE_KEY = "proseview-modal-font-size"
ENABLED_KEY = "proseview-wheel-font-zoom"


@pytest.fixture(scope="module")
def zoom_server(tmp_path_factory: pytest.TempPathFactory, agent_bin: Path, fake_home: Path):
    root = _build_repo(tmp_path_factory.mktemp("wheel-zoom") / "novel")
    paragraphs = [f"Paragraph {i}. " + "She watched the boats clear the harbor. " * 16 for i in range(30)]
    (root / NOTE).write_text("# Harbor notes\n\n" + "\n\n".join(paragraphs) + "\n", encoding="utf-8")
    (root / YAML).write_text("harbor: open\nships: 3\n", encoding="utf-8")
    rows = [f"key_{i}: {i}" for i in range(400)]
    rows.insert(180, "wrapped: " + " ".join(f"segment{i}" for i in range(240)))
    (root / LONG_YAML).write_text("\n".join(rows) + "\n", encoding="utf-8")
    (root / "plain.txt").write_text("".join(f"Row {i}. The signal is steady.\n" for i in range(230)), encoding="utf-8")
    (root / "raw.md").write_text("The <i>first</i> boat is leaving.\n", encoding="utf-8")
    (root / "diagram.md").write_text("```mermaid\ngraph TD\n  A[Harbor] --> B[Sea]\n```\n", encoding="utf-8")
    (root / "marker.svg").write_text('<svg xmlns="http://www.w3.org/2000/svg" width="20" height="20"/>', encoding="utf-8")
    (root / "manuscript" / TABLE_SCENE).write_text(
        "# Harbor schedule\n\n| Boat | Time |\n| --- | --- |\n| Ferry | Noon |\n",
        encoding="utf-8",
    )
    cards = root / "story-bible" / "index-cards"
    cards.mkdir()
    for index in range(45):
        (cards / f"note-{index:02}.txt").write_text(f"Index card {index}.\n", encoding="utf-8")
    # The demo's HTML-leading scene references this image when exported.
    (root / "manuscript/ch01/king.png").write_bytes(b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
    ))
    server = _start_server(root, agent_bin, fake_home)
    try:
        yield server
    finally:
        _stop_server(server)


def init_browser(page: Page, platform: str = "MacIntel", *, enabled: bool = True) -> None:
    page.add_init_script(f"""Object.defineProperty(Navigator.prototype, 'platform', {{get: () => {platform!r}}});
        if ({str(enabled).lower()}) localStorage.setItem({ENABLED_KEY!r}, 'true');""")


def open_view(page: Page, server: ProseviewServer, view: str, path: str, wait_for: str):
    page.goto(server.url(f"/#/{view}/{quote(path, safe='')}"))
    page.locator(wait_for).first.wait_for(state="visible")


def wheel_events(target: Locator, *events: dict) -> list[bool]:
    """Dispatch a sequence in one turn and report cancellation for each event."""
    return target.evaluate("""(element, events) => events.map(options => {
        const event = new WheelEvent('wheel', {
            bubbles: true, cancelable: true, metaKey: true, deltaY: -3, deltaMode: 1, ...options,
        });
        element.dispatchEvent(event);
        return event.defaultPrevented;
    })""", events)


def appearance_switch(page: Page) -> Locator:
    page.locator("#activitySettingsBtn").click()
    page.locator("#settingsTabAppearance").click()
    return page.get_by_role("switch", name="Mouse wheel text zoom")


def hover_zoom(page: Page, target: Locator, size: int, modifier: str = "Meta") -> None:
    target.hover()
    page.keyboard.down(modifier)
    try:
        page.mouse.wheel(0, -90)
        expect(page.locator("#wheelFontZoomFeedback")).to_have_text(f"{size}px")
    finally:
        page.keyboard.up(modifier)


def test_opt_in_is_immediate_and_survives_reload(page: Page, zoom_server: ProseviewServer):
    init_browser(page, enabled=False)
    open_view(page, zoom_server, "scene", SCENE_REL, SCENE)
    prose = page.locator(SCENE)
    assert wheel_events(prose, {}) == [False]
    expect(page.locator("#modalFontSize")).to_have_value("18")

    toggle = appearance_switch(page)
    expect(toggle).not_to_be_checked()
    expect(page.locator("#settingWheelFontZoomHint")).to_contain_text("Hold ⌘")
    toggle.press("Space")
    expect(toggle).to_be_checked()
    page.get_by_role("button", name="Close settings").click()
    assert wheel_events(prose, {}, {"deltaY": 3}, {}) == [True, True, True]
    expect(page.locator("#modalFontSize")).to_have_value("19")
    expect(page.locator("#wheelFontZoomFeedback")).to_have_text("19px")
    expect(page.locator("#wheelFontZoomStatus")).to_have_text("Text size 19 pixels")

    page.reload()
    expect(prose).to_be_visible()
    assert page.evaluate(f"localStorage.getItem({SIZE_KEY!r})") == "19"
    toggle = appearance_switch(page)
    expect(toggle).to_be_checked()
    toggle.press("Space")
    expect(toggle).not_to_be_checked()
    page.get_by_role("button", name="Close settings").click()
    assert wheel_events(prose, {}) == [False]
    expect(page.locator("#modalFontSize")).to_have_value("19")


@pytest.mark.parametrize("platform", ["Win32", "Linux x86_64"])
def test_ctrl_wheel_claims_first_pixel_and_keeps_zoom_at_limits(page: Page, zoom_server: ProseviewServer, platform: str):
    init_browser(page, platform)
    open_view(page, zoom_server, "scene", SCENE_REL, SCENE)
    scene_content = page.locator("#sceneModal .modal-content")
    ctrl = {"ctrlKey": True, "metaKey": False}
    assert wheel_events(scene_content, {}, ctrl | {"deltaY": 0, "deltaX": 60}, ctrl | {"shiftKey": True}) == [False] * 3
    page.keyboard.press("Control")
    assert wheel_events(scene_content, ctrl | {"deltaMode": 0, "deltaY": -15}) == [True]
    expect(page.locator("#modalFontSize")).to_have_value("18")
    page.keyboard.press("Control")
    assert wheel_events(scene_content, ctrl | {"deltaMode": 0, "deltaY": -15}, ctrl | {"deltaMode": 0, "deltaY": -30}) == [True, True]
    expect(page.locator("#modalFontSize")).to_have_value("19")

    page.evaluate("updateFontSize(35)")
    assert wheel_events(scene_content, ctrl | {"deltaMode": 0, "deltaY": -2000}, ctrl) == [True, True]
    expect(page.locator("#modalFontSize")).to_have_value("36")
    expect(page.locator("#wheelFontZoomFeedback")).to_have_text("36px (max)")
    page.evaluate("updateFontSize(12)")
    assert wheel_events(scene_content, ctrl | {"deltaY": 3}) == [True]
    expect(page.locator("#wheelFontZoomFeedback")).to_have_text("12px (min)")
    assert wheel_events(page.locator("#sceneModal .modal-header"), ctrl) == [False]


def test_diagonal_events_keep_the_opening_gestures_owner(page: Page, zoom_server: ProseviewServer):
    init_browser(page, "Win32")
    open_view(page, zoom_server, "scene", SCENE_REL, SCENE)
    prose = page.locator(SCENE)
    vertical = {"ctrlKey": True, "metaKey": False, "deltaMode": 0, "deltaY": -45}
    diagonal = vertical | {"deltaX": 100, "deltaY": -90}
    assert wheel_events(prose, diagonal, vertical) == [False, False]
    expect(page.locator("#modalFontSize")).to_have_value("18")

    page.keyboard.press("Control")
    assert wheel_events(prose, vertical, diagonal, vertical) == [True, True, True]
    expect(page.locator("#modalFontSize")).to_have_value("20")


@pytest.mark.parametrize("view,path,panel,body,chrome", [
    ("file", NOTE, "#file-preview-panel", "#filePreviewBody", (".file-preview-toolbar", "#fileEditBar")),
    ("book", SCENE_REL, "#book-panel", "#bookBody", (".book-header", "#bookIntro", "#bookNav")),
])
def test_reading_margins_zoom_and_leave_panel_controls_to_the_browser(page, zoom_server, view, path, panel, body, chrome):
    init_browser(page, "Win32")
    open_view(page, zoom_server, view, path, body)
    page.evaluate("setSidebarOpen(false)")
    # Hit-test both gutters to make sure the events target the pane, outside
    # the centered column, rather than a descendant of the text body.
    assert page.locator(panel).evaluate("""(pane, bodySelector) => {
        const outer = pane.getBoundingClientRect();
        const inner = pane.querySelector(bodySelector).getBoundingClientRect();
        const y = inner.top + 40;
        return [(outer.left + inner.left) / 2, (inner.right + outer.right) / 2].map(x => {
            const target = document.elementFromPoint(x, y);
            if (target !== pane) throw new Error('Expected to hit the reading margin');
            return !target.dispatchEvent(new WheelEvent('wheel', {
                ctrlKey: true, bubbles: true, cancelable: true, deltaMode: 1, deltaY: -3,
            }));
        });
    }""", body) == [True, True]
    ctrl = {"ctrlKey": True, "metaKey": False}
    for selector in chrome:
        assert wheel_events(page.locator(selector), ctrl) == [False]
    expect(page.locator(f"#{view}FontSize")).to_have_value("20")


def test_noncancelable_opening_event_keeps_gesture_with_the_browser(page: Page, zoom_server: ProseviewServer):
    init_browser(page)
    open_view(page, zoom_server, "scene", SCENE_REL, SCENE)
    prose = page.locator(SCENE)
    assert wheel_events(prose, {"cancelable": False}, {}) == [False, False]
    expect(page.locator("#modalFontSize")).to_have_value("18")
    page.keyboard.press("Meta")
    assert wheel_events(prose, {}, {"cancelable": False}, {}) == [True, False, False]
    expect(page.locator("#modalFontSize")).to_have_value("19")


def test_mac_momentum_and_pinch_stay_native(page: Page, zoom_server: ProseviewServer):
    init_browser(page)
    open_view(page, zoom_server, "scene", SCENE_REL, SCENE)
    prose = page.locator(SCENE)
    assert wheel_events(prose, {"ctrlKey": True, "metaKey": False}, {"metaKey": False}, {}, {}) == [False] * 4
    expect(page.locator("#modalFontSize")).to_have_value("18")
    page.wait_for_timeout(320)  # Let the momentum heuristic's quiet period expire.
    assert wheel_events(prose, {}) == [True]
    expect(page.locator("#modalFontSize")).to_have_value("19")


@pytest.mark.parametrize("view,path,paragraphs", [
    ("scene", LARGE_SCENE_REL, f"{SCENE} > p"),
    ("file", NOTE, "#filePreviewBody .repo-markdown-preview > p"),
    ("book", LARGE_SCENE_REL, f'.book-scene[data-path="{LARGE_SCENE_REL}"] .book-prose > p'),
])
def test_zoom_preserves_the_visible_paragraph(page: Page, zoom_server: ProseviewServer, view: str, path: str, paragraphs: str):
    init_browser(page)
    open_view(page, zoom_server, view, path, paragraphs)
    if view == "scene":
        page.locator("#sceneEditBtn").click()
        expect(page.locator(SCENE)).to_have_attribute("contenteditable", "true")
    block = page.locator(paragraphs).nth(12)
    # Disable browser anchoring and put a specific paragraph at the top of
    # the reading area, well past any header or document introduction.
    result = page.evaluate("""({view, path, paragraphs}) => {
        // Reopen and zoom in the same turn, while Book's opening scroll is pending.
        if (view === 'book') openBookView(path, {route: false, focus: false, returning: true});
        const el = document.querySelectorAll(paragraphs)[12];
        const scene = document.querySelector('#sceneModal .modal-content');
        const scroller = view === 'scene' ? scene : window;
        const top = view === 'scene' ? scene.getBoundingClientRect().top :
            document.querySelector(view === 'book' ? '.book-header' : '.file-preview-toolbar').getBoundingClientRect().bottom;
        (scroller === window ? document.scrollingElement : scroller).style.overflowAnchor = 'none';
        scroller.scrollBy({top: el.getBoundingClientRect().top - top + 8, behavior: 'instant'});
        const before = el.getBoundingClientRect().top;
        const canceled = Array.from({length: 5}, () => !el.dispatchEvent(new WheelEvent('wheel', {
            bubbles: true, cancelable: true, metaKey: true, deltaY: -3, deltaMode: 1,
        })));
        return {before, canceled};
    }""", {"view": view, "path": path, "paragraphs": paragraphs})
    assert result["canceled"] == [True] * 5
    expect(page.locator("#modalFontSize")).to_have_value("23")
    if view == "book":
        page.evaluate("() => new Promise(resolve => setTimeout(resolve, 200))")
    assert block.evaluate("el => el.getBoundingClientRect().top") == pytest.approx(result["before"], abs=3)


def test_file_zoom_uses_page_scroll_with_small_internal_overflow(page: Page, zoom_server: ProseviewServer):
    init_browser(page)
    paragraphs = "#filePreviewBody .repo-markdown-preview > p"
    open_view(page, zoom_server, "file", NOTE, paragraphs)
    block = page.locator(paragraphs).nth(12)
    before = block.evaluate("""el => {
        // Simulate a one-pixel scrollHeight discrepancy without giving the
        // file text body a height constraint. The page still owns scrolling.
        const body = el.closest('#filePreviewBody');
        Object.defineProperty(body, 'scrollHeight', {get: () => body.clientHeight + 1});
        const header = document.querySelector('.file-preview-toolbar');
        document.scrollingElement.style.overflowAnchor = 'none';
        window.scrollBy({top: el.getBoundingClientRect().top - header.getBoundingClientRect().bottom + 8, behavior: 'instant'});
        return {top: el.getBoundingClientRect().top, scroll: window.scrollY};
    }""")
    assert wheel_events(block, {}, {}, {}, {}, {}) == [True] * 5
    assert page.evaluate("window.scrollY") > before["scroll"]
    assert block.evaluate("el => el.getBoundingClientRect().top") == pytest.approx(before["top"], abs=3)


def test_scene_zoom_anchors_below_the_pinned_toolbar(page: Page, zoom_server: ProseviewServer):
    init_browser(page)
    paragraphs = f"{SCENE} > p"
    open_view(page, zoom_server, "scene", LARGE_SCENE_REL, paragraphs)
    page.evaluate("setSceneToolbarMode('pinned')")
    visible = page.locator(paragraphs).nth(12)
    before = visible.evaluate("""el => {
        const scroll = el.closest('.modal-content');
        const header = scroll.querySelector('.modal-header');
        const above = el.previousElementSibling;
        const bottom = header.getBoundingClientRect().bottom;
        scroll.scrollBy({top: above.getBoundingClientRect().bottom - bottom + 8, behavior: 'instant'});
        return {top: el.getBoundingClientRect().top, aboveBottom: above.getBoundingClientRect().bottom,
            headerBottom: header.getBoundingClientRect().bottom, viewportTop: scroll.getBoundingClientRect().top};
    }""")
    assert before["viewportTop"] < before["aboveBottom"] < before["headerBottom"] < before["top"]
    assert wheel_events(visible, {}, {}, {}, {}, {}) == [True] * 5
    expect(page.locator("#modalFontSize")).to_have_value("23")
    assert visible.evaluate("el => el.getBoundingClientRect().top") == pytest.approx(before["top"], abs=3)


@pytest.mark.parametrize("edit", [False, True], ids=["preview", "editor"])
def test_wheel_preserves_position_within_a_wrapped_line_in_long_yaml(page: Page, zoom_server: ProseviewServer, edit: bool):
    init_browser(page)
    open_view(page, zoom_server, "file", LONG_YAML, ".yaml-file-view pre")
    if edit:
        page.locator("#filePreviewEditBtn").click()
        expect(page.locator(".yaml-edit textarea")).to_be_focused()
    value = page.locator("#filePreviewBody pre .fm-string", has_text="segment150")
    before = value.evaluate("""el => {
        const node = el.firstChild;
        const range = document.createRange();
        const rowTop = offset => {
            range.setStart(node, offset);
            range.setEnd(node, offset + 1);
            return range.getBoundingClientRect().top;
        };
        let offset = node.data.indexOf('segment150');
        const top = rowTop(offset);
        while (offset > 0 && rowTop(offset - 1) === top) offset--;
        const header = document.querySelector('.file-preview-toolbar');
        document.scrollingElement.style.overflowAnchor = 'none';
        window.scrollBy({top: top - header.getBoundingClientRect().bottom + 3, behavior: 'instant'});
        return {offset, top: rowTop(offset), scroll: window.scrollY};
    }""")
    assert before["offset"] > 0
    target = page.locator(".yaml-edit textarea") if edit else value
    assert wheel_events(target, {}, {}, {}, {}, {}) == [True] * 5
    expect(page.locator("#fileFontSize")).to_have_value("23")
    assert page.evaluate("window.scrollY") > before["scroll"]
    assert value.evaluate("""(el, offset) => {
        const range = document.createRange();
        range.setStart(el.firstChild, offset);
        range.setEnd(el.firstChild, offset + 1);
        return range.getBoundingClientRect().top;
    }""", before["offset"]) == pytest.approx(before["top"], abs=3)


def test_yaml_preview_and_editor_scale_the_rendered_text(page: Page, zoom_server: ProseviewServer):
    init_browser(page)
    open_view(page, zoom_server, "file", YAML, ".yaml-file-view pre")
    yaml_preview = page.locator(".yaml-file-view pre")
    before = yaml_preview.evaluate("el => parseFloat(getComputedStyle(el).fontSize)")
    assert wheel_events(yaml_preview, {}) == [True]
    after = yaml_preview.evaluate("el => parseFloat(getComputedStyle(el).fontSize)")
    assert after > before

    page.locator("#filePreviewEditBtn").click()
    editor = page.locator(".yaml-edit textarea")
    expect(editor).to_be_visible()
    before = editor.evaluate("el => parseFloat(getComputedStyle(el).fontSize)")
    assert wheel_events(editor, {"deltaY": 3}) == [True]
    assert editor.evaluate("el => parseFloat(getComputedStyle(el).fontSize)") < before

    open_view(page, zoom_server, "file", NOTE, ".repo-markdown-preview")
    page.locator("#filePreviewEditBtn").click()
    editor = page.locator(".file-edit-host .ProseMirror")
    expect(editor).to_be_visible()
    before = editor.evaluate("el => parseFloat(getComputedStyle(el).fontSize)")
    assert wheel_events(editor, {}) == [True]
    assert editor.evaluate("el => parseFloat(getComputedStyle(el).fontSize)") > before


def test_plain_text_wheel_zoom_preserves_the_visible_line(page: Page, zoom_server: ProseviewServer):
    init_browser(page)
    open_view(page, zoom_server, "file", "plain.txt", ".repo-plain-text")
    preview = page.locator(".repo-plain-text")
    expect(preview).to_have_css("font-size", "13px")
    before, after = preview.evaluate("""pre => {
        const walker = document.createTreeWalker(pre, NodeFilter.SHOW_TEXT);
        let node = walker.nextNode();
        while (node && !node.data.includes('Row 140.')) node = walker.nextNode();
        const offset = node.data.indexOf('Row 140.');
        const marker = document.createRange();
        marker.setStart(node, offset);
        marker.setEnd(node, offset + 1);
        const header = document.querySelector('.file-preview-toolbar');
        document.scrollingElement.style.overflowAnchor = 'none';
        window.scrollBy({top: marker.getBoundingClientRect().top - header.getBoundingClientRect().bottom + 3, behavior: 'instant'});
        const before = marker.getBoundingClientRect().top;
        for (let i = 0; i < 4; i++) {
            pre.dispatchEvent(new WheelEvent('wheel', {bubbles: true, cancelable: true, metaKey: true, deltaMode: 1, deltaY: -3}));
        }
        return [before, marker.getBoundingClientRect().top];
    }""")
    expect(page.locator("#fileFontSize")).to_have_value("22")
    assert preview.evaluate("el => parseFloat(getComputedStyle(el).fontSize)") > 13
    assert after == pytest.approx(before, abs=3)


@pytest.mark.parametrize(("view", "path", "body"), [
    ("file", "plans/structure-notes.md", "#filePreviewBody"),
    ("scene", TABLE_SCENE, SCENE),
    ("book", TABLE_SCENE, "#bookBody .book-prose"),
])
def test_markdown_table_cells_follow_wheel_zoom(page: Page, zoom_server: ProseviewServer, view, path, body):
    init_browser(page)
    open_view(page, zoom_server, view, path, f"{body} .md-table-scroll")
    table = page.locator(f"{body} .md-table-scroll").first
    heading = table.get_by_role("columnheader").first
    cell = table.get_by_role("cell").first

    expect(heading).to_have_css("font-size", "12px")
    expect(cell).to_have_css("font-size", "13px")
    assert wheel_events(cell, {}, {}) == [True, True]
    assert heading.evaluate("el => parseFloat(getComputedStyle(el).fontSize)") > 12
    assert cell.evaluate("el => parseFloat(getComputedStyle(el).fontSize)") > 13
    assert wheel_events(heading, {"deltaY": 3}, {"deltaY": 3}) == [True, True]
    expect(heading).to_have_css("font-size", "12px")
    expect(cell).to_have_css("font-size", "13px")


def test_raw_markdown_file_wheel_zoom_preserves_draft_and_selection(page: Page, zoom_server: ProseviewServer):
    init_browser(page)
    open_view(page, zoom_server, "file", "raw.md", ".repo-markdown-preview")
    page.locator("#filePreviewEditBtn").click()
    source = page.locator(".file-edit-source")
    expect(source).to_have_css("font-size", "13.5px")
    draft = "The <i>first</i> boat is leaving.\n" * 35
    source.fill(draft)
    source.evaluate("el => el.setSelectionRange(4, 12)")
    assert wheel_events(source, {}, {}) == [True, True]
    expect(source).to_have_css("font-size", "15px")
    expect(source).to_be_focused()
    expect(source).to_have_value(draft)
    assert source.evaluate("el => [el.selectionStart, el.selectionEnd, el.scrollHeight - el.clientHeight]") == [4, 12, 0]
    assert (zoom_server.root / "raw.md").read_text(encoding="utf-8") == "The <i>first</i> boat is leaving.\n"


def test_scene_source_preview_and_editor_zoom_together(page: Page, zoom_server: ProseviewServer):
    init_browser(page)
    open_view(page, zoom_server, "scene", SCENE_REL, SCENE)
    page.locator(".source-wrap-gutter").first.click()
    page.wait_for_function("() => _sceneWrap.result && !_sceneWrap.busy")
    preview = page.get_by_role("button", name="Edit paragraph Markdown", exact=True)
    expect(preview).to_have_css("font-size", "13.5px")
    assert wheel_events(preview, {}) == [True]
    expect(preview).to_have_css("font-size", "14.25px")
    preview.press("Enter")
    editor = page.get_by_role("textbox", name="Paragraph Markdown", exact=True)
    draft = "The *first* boat is leaving.\nThe second will follow."
    editor.fill(draft)
    editor.evaluate("el => el.setSelectionRange(4, 11)")
    assert wheel_events(editor, {}) == [True]
    expect(editor).to_have_css("font-size", "15px")
    expect(page.locator(".source-editor-highlight")).to_have_css("font-size", "15px")
    expect(page.locator(".source-editor-line-numbers")).to_have_css("font-size", "15px")
    expect(editor).to_be_focused()
    expect(editor).to_have_value(draft)
    assert editor.evaluate("el => [el.selectionStart, el.selectionEnd]") == [4, 11]
    assert wheel_events(page.locator("#paragraphSourceMargin"), {}) == [False]


def test_plan_page_wheel_zoom_scales_description_and_markdown(page: Page, server: ProseviewServer):
    init_browser(page)
    _open_plans(page, server)
    dashboard = page.locator("#plansRoot")
    dashboard.get_by_role("button", name="New plan").click()
    dashboard.get_by_label("Title", exact=True).fill("Harbor revisions")
    dashboard.get_by_label("Description", exact=True).fill("Clarify which boat is leaving.\n\n- Name the boat.")
    dashboard.get_by_role("button", name="Create plan").click()

    plan = page.locator("#planPageRoot")
    description = plan.locator(".plan-description .plan-markdown > p")
    item = plan.locator(".plan-description .plan-markdown li")
    expect(description).to_have_css("font-size", "16px")
    expect(item).to_have_css("font-size", "15.5px")
    title = plan.get_by_role("heading", name="Harbor revisions")
    assert wheel_events(title, {}) == [False]
    assert wheel_events(description, {}) == [True]
    assert wheel_events(item, {}) == [True]
    assert description.evaluate("el => parseFloat(getComputedStyle(el).fontSize)") > 16
    assert item.evaluate("el => parseFloat(getComputedStyle(el).fontSize)") > 15.5
    plan.get_by_role("button", name="Edit plan description").click()
    notes_field = plan.locator("#planNotes .plan-md-field")
    notes = notes_field.get_by_role("textbox", name="Description Markdown")
    before = notes.evaluate("el => parseFloat(getComputedStyle(el).fontSize)")
    assert wheel_events(notes, {}) == [True]
    assert notes.evaluate("el => parseFloat(getComputedStyle(el).fontSize)") > before
    expect(notes_field.locator(".plan-md-highlight")).to_have_css("font-size", notes.evaluate("el => getComputedStyle(el).fontSize"))
    plan.get_by_role("button", name="Cancel", exact=True).click()

    plan.get_by_role("button", name="Markdown", exact=True).click()
    source_field = plan.locator(".plan-source .plan-md-field")
    source = source_field.get_by_role("textbox", name="Markdown of PL-1001")
    expect(source).to_have_value(re.compile("Clarify which boat is leaving"))
    before = source.evaluate("el => parseFloat(getComputedStyle(el).fontSize)")
    assert wheel_events(source, {}) == [True]
    assert source.evaluate("el => parseFloat(getComputedStyle(el).fontSize)") > before
    expect(source_field.locator(".plan-md-highlight")).to_have_css("font-size", source.evaluate("el => getComputedStyle(el).fontSize"))
    expect(page.locator("#modalFontSize")).to_have_value("22")


def test_plan_comment_wheel_zoom_scales_reading_and_editing(page: Page, server: ProseviewServer):
    init_browser(page)
    _open_plans(page, server)
    dashboard = page.locator("#plansRoot")
    dashboard.get_by_role("button", name="New plan").click()
    dashboard.get_by_label("Title", exact=True).fill("Departure notes")
    dashboard.get_by_role("button", name="Create plan").click()

    plan = page.locator("#planPageRoot")
    body = (
        "## Itinerary\n\nThe tide is rising.\n\n- Check the ferry.\n\n"
        "| Boat | Time |\n| --- | --- |\n| Ferry | Noon |\n\n```text\nChannel 12\n```"
    )
    composer = plan.get_by_role("textbox", name="New comment")
    composer.fill(body)
    expect(composer).to_have_css("font-size", "13.5px")
    plan.get_by_role("button", name="Add comment").click()

    comment = plan.locator(".plan-comment-card")
    paragraph = comment.get_by_text("The tide is rising.")
    cell = comment.get_by_role("cell", name="Noon")
    code = comment.locator(".plan-markdown pre code")
    rendered = [
        comment.get_by_role("heading", name="Itinerary"), paragraph,
        comment.locator(".plan-markdown li"), comment.get_by_role("columnheader", name="Time"), cell, code,
    ]

    def font_size(target: Locator) -> float:
        return target.evaluate("el => parseFloat(getComputedStyle(el).fontSize)")

    before = [font_size(target) for target in rendered]
    cell.hover()
    page.keyboard.down("Meta")
    try:
        page.mouse.wheel(0, -90)
        expect(page.locator("#wheelFontZoomFeedback")).to_have_text("20px")
    finally:
        page.keyboard.up("Meta")
    for target, previous in zip(rendered, before):
        assert font_size(target) > previous
    assert wheel_events(code, {}) == [True]
    expect(page.locator("#modalFontSize")).to_have_value("21")

    draft = "The pilot is waiting."
    composer.fill(draft)
    before_size = font_size(composer)
    assert wheel_events(composer, {}) == [True]
    assert font_size(composer) > before_size
    expect(composer).to_have_value(draft)

    comment.get_by_role("button", name="Edit comment #1").click()
    editor = comment.locator(".plan-md-field").get_by_role("textbox", name="Edit comment #1")
    expect(editor).to_have_value(body)
    before_size = font_size(editor)
    assert wheel_events(editor, {}) == [True]
    assert font_size(editor) > before_size
    expect(editor).to_have_value(body)
    expect(comment.locator(".plan-md-highlight")).to_have_css("font-size", editor.evaluate("el => getComputedStyle(el).fontSize"))


def test_file_explorer_wheel_zoom_requires_focus_and_saves_its_own_size(page: Page, zoom_server: ProseviewServer):
    init_browser(page, "Linux x86_64")
    page.set_viewport_size({"width": 1440, "height": 780})
    open_view(page, zoom_server, "scene", SCENE_REL, SCENE)
    page.evaluate("setSidebarOpen(true)")
    _open_discuss_agent(page, "codex")
    page.locator("#discussInput").fill("Where does the scene open?")
    page.locator("#discussSend").click()
    wait_for_settled_answers(page, 1)

    tree = page.get_by_role("tree", name="Repository files")
    tree.get_by_role("treeitem", name="story-bible", exact=True).click()
    folder = tree.get_by_role("treeitem", name="index-cards")
    file = tree.get_by_role("treeitem", name="note-22.txt")
    chat = page.locator("#discussLog .chat-message-card.assistant p").first
    expect(chat).to_have_css("font-size", "16px")
    ctrl = {"metaKey": False, "ctrlKey": True}
    page.locator("#modalTitle").focus()
    expect(folder).to_have_css("font-size", "13px")
    assert wheel_events(folder, ctrl) == [True]
    assert wheel_events(page.locator(SCENE), ctrl) == [True]
    expect(folder).to_have_css("font-size", "13px")

    folder.click()
    expect(folder).to_be_focused()
    hover_zoom(page, file, 20, "Control")
    expect(folder).to_be_focused()
    assert file.evaluate("el => parseFloat(getComputedStyle(el).fontSize)") > 13

    before = file.evaluate("""el => {
        const tree = el.closest('#sidebarTree');
        tree.scrollTop += el.getBoundingClientRect().top - tree.getBoundingClientRect().top + 4;
        return el.getBoundingClientRect().top;
    }""")
    assert wheel_events(file, *([ctrl] * 16)) == [True] * 16
    expect(file).to_have_css("font-size", "26px")
    assert file.evaluate("el => el.getBoundingClientRect().top") == pytest.approx(before, abs=2)
    assert file.evaluate("""el => {
        const row = el.getBoundingClientRect();
        const more = el.parentElement.querySelector('.sidebar-row-more').getBoundingClientRect();
        return Math.abs((row.top + row.height / 2) - (more.top + more.height / 2));
    }""") < 1
    expect(chat).to_have_css("font-size", "16px")
    expect(page.locator("#modalFontSize")).to_have_value("19")
    assert wheel_events(file, {"metaKey": False}) == [False]

    page.reload()
    expect(file).to_have_css("font-size", "26px")
    expect(page.locator("#modalFontSize")).to_have_value("19")


def test_pinned_plan_wheel_zoom_requires_focus_and_preserves_its_scroll(page: Page, server: ProseviewServer):
    init_browser(page)
    page.set_viewport_size({"width": 1600, "height": 900})
    _open_plans(page, server)
    dashboard = page.locator("#plansRoot")
    dashboard.get_by_role("button", name="New plan").click()
    dashboard.get_by_label("Title", exact=True).fill("Harbor departure")
    paragraphs = [f"Stop {i}. " + "Check the ferry schedule before leaving the harbor. " * 4 for i in range(18)]
    table = "| Boat | Time |\n| --- | --- |\n| Ferry | Noon |"
    dashboard.get_by_label("Description", exact=True).fill("\n\n".join([*paragraphs, table]))
    dashboard.get_by_role("button", name="Create plan").click()
    page.locator("#planPageRoot").get_by_role("button", name="Pin", exact=True).click()
    open_view(page, server, "scene", SCENE_REL, SCENE)
    _open_discuss_agent(page, "codex")

    pinned = page.get_by_role("region", name="Pinned plan PL-1001")
    paragraph = pinned.get_by_text(re.compile(r"^Stop 8\."))
    cell = pinned.get_by_role("cell", name="Noon")
    expect(paragraph).to_have_css("font-size", "14px")
    assert wheel_events(pinned.get_by_role("heading", name="Harbor departure"), {}) == [False]
    page.locator("#activityFilesBtn").focus()
    assert wheel_events(page.locator(SCENE), {}) == [True]
    assert wheel_events(paragraph, {}) == [True]
    expect(paragraph).to_have_css("font-size", "14px")
    expect(cell).to_have_css("font-size", "13px")

    paragraph.click()
    expect(pinned).to_be_focused()
    before = paragraph.evaluate("""el => {
        const pane = el.closest('.plan-pin');
        pane.scrollTop += el.getBoundingClientRect().top - pane.getBoundingClientRect().top - 6;
        return el.getBoundingClientRect().top;
    }""")
    hover_zoom(page, paragraph, 20)
    expect(pinned).to_be_focused()
    assert paragraph.evaluate("el => parseFloat(getComputedStyle(el).fontSize)") > 14
    assert cell.evaluate("el => parseFloat(getComputedStyle(el).fontSize)") > 13
    assert paragraph.evaluate("el => el.getBoundingClientRect().top") == pytest.approx(before, abs=3)
    expect(page.locator("#modalFontSize")).to_have_value("19")


def test_discuss_wheel_zoom_scales_transcript_body_and_quoted_passages(page: Page, server: ProseviewServer):
    init_browser(page)
    open_view(page, server, "scene", SCENE_REL, SCENE)
    _open_discuss_agent(page, "codex")
    composer = page.locator("#discussInput")
    composer.fill(
        "SHOW_QUOTE_LINKS\n\n## Departure\n\n| Boat | Time |\n| --- | --- |\n| Ferry | Noon |\n\n"
        "```text\nChannel 12\n```\n\n```mermaid\nflowchart LR\n  A[Dock] --> B[Ferry]\n```"
    )
    page.locator("#discussSend").click()
    wait_for_settled_answers(page, 1)

    log = page.locator("#discussLog")
    question = log.locator(".chat-message-card.user")
    answer = log.locator(".chat-message-card.assistant p").first
    passage = log.locator(".chat-message-card.assistant .md-copy-block blockquote p").first
    cell = question.get_by_role("cell", name="Noon")
    header = question.get_by_role("columnheader", name="Time")
    title = question.get_by_role("heading", name="Departure")
    code = question.locator("pre code").filter(has_text="Channel 12")
    diagram = question.locator(".md-mermaid-diagram")
    expect(diagram.locator("svg")).to_be_visible(timeout=15_000)
    diagram_font_size = diagram.evaluate("el => parseFloat(getComputedStyle(el).fontSize)")
    text = [cell, header, title, code, answer, passage]
    expect(cell).to_have_css("font-size", "13px")
    expect(passage).to_have_css("font-size", "16px")
    before = [item.evaluate("el => parseFloat(getComputedStyle(el).fontSize)") for item in text]
    assert wheel_events(question.locator(".chat-message-header"), {}) == [False]
    page.locator("#activityFilesBtn").focus()
    assert wheel_events(page.locator(SCENE), {}) == [True]
    assert wheel_events(cell, {}) == [True]
    assert [item.evaluate("el => parseFloat(getComputedStyle(el).fontSize)") for item in text] == before

    composer_size = composer.evaluate("el => getComputedStyle(el).fontSize")
    cell.click()
    expect(log).to_be_focused()
    hover_zoom(page, cell, 20)
    for item, previous in zip(text, before):
        assert item.evaluate("el => parseFloat(getComputedStyle(el).fontSize)") > previous
    assert diagram.evaluate("el => parseFloat(getComputedStyle(el).fontSize)") == pytest.approx(diagram_font_size)
    assert wheel_events(diagram, {}) == [True]
    expect(diagram).to_have_class("md-mermaid-diagram is-zoomed")
    assert wheel_events(code, {"deltaY": 3}, {"deltaY": 3}) == [True, True]
    hover_zoom(page, passage, 20)
    expect(composer).to_have_css("font-size", composer_size)
    expect(page.locator("#modalFontSize")).to_have_value("19")

    page.reload()
    _open_discuss_agent(page, "codex")
    wait_for_settled_answers(page, 1)
    assert cell.evaluate("el => parseFloat(getComputedStyle(el).fontSize)") > before[0]
    expect(page.locator("#modalFontSize")).to_have_value("19")


def test_group_wheel_zoom_survives_rerenders_and_preserves_the_visible_paragraph(page: Page, server: ProseviewServer):
    init_browser(page)
    turns = [
        {"role": "critic", "agent": "codex", "seat": 1,
         "text": f"Exchange {i}. " + "Review the pacing at the harbor. " * 13}
        for i in range(23)
    ]
    saved = server.post_json("/api/discuss/group-history", {"action": "save", "session": {
        "id": "wheel-zoom-group", "scene": SCENE_REL, "title": "Harbor pacing", "turns": turns,
    }})
    assert saved.json()["ok"]
    open_view(page, server, "scene", SCENE_REL, SCENE)
    page.evaluate("showScenePanelTab('group')")
    body = page.locator("#groupBody")
    paragraph = body.get_by_text(turns[9]["text"].strip(), exact=True)
    expect(paragraph).to_be_visible()
    body.focus()
    page.evaluate("renderSceneGroupPane()")
    expect(body).to_be_focused()
    paragraph.scroll_into_view_if_needed()
    before_size = paragraph.evaluate("el => parseFloat(getComputedStyle(el).fontSize)")
    before_y = paragraph.evaluate("""el => {
        const pane = el.closest('#groupBody');
        pane.scrollTop += el.getBoundingClientRect().top - groupScrollViewportTop(pane) + 6;
        return el.getBoundingClientRect().top;
    }""")
    assert wheel_events(page.locator("#groupSendBtn"), {}) == [False]
    hover_zoom(page, paragraph, 20)
    assert paragraph.evaluate("el => parseFloat(getComputedStyle(el).fontSize)") > before_size
    page.evaluate("() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))")
    assert paragraph.evaluate("el => el.getBoundingClientRect().top") == pytest.approx(before_y, abs=3)
    expect(page.locator("#modalFontSize")).to_have_value("18")


def test_side_question_wheel_zoom_with_control_leaves_the_composers_alone(page: Page, server: ProseviewServer):
    init_browser(page, "Linux x86_64")
    page.set_viewport_size({"width": 1500, "height": 900})
    open_view(page, server, "scene", SCENE_REL, SCENE)
    _open_discuss_agent(page, "codex")
    composer = page.locator("#discussInput")
    composer.fill("Which boat leaves first?")
    composer.press("Enter")
    wait_for_settled_answers(page, 1)
    composer.fill("/btw When does the ferry depart?")
    composer.press("Enter")
    expect(page.locator(".btw-tab")).to_have_attribute("data-status", "completed")

    question = page.locator("#btwTabPanel .btw-question-text p")
    answer = page.locator("#btwTabPanel .btw-answer-card .discuss-message p").first
    main_answer = page.locator("#discussLog .chat-message-card.assistant p").first
    main_size = main_answer.evaluate("el => getComputedStyle(el).fontSize")
    expect(question).to_have_css("font-size", "12.5px")
    expect(answer).to_have_css("font-size", "13px")
    ctrl = {"metaKey": False, "ctrlKey": True}
    assert wheel_events(answer, {"metaKey": False}, {}) == [False, False]
    assert wheel_events(page.locator("#btwSendBtn"), ctrl) == [False]
    page.locator("#activityFilesBtn").focus()
    assert wheel_events(answer, ctrl) == [True]
    expect(answer).to_have_css("font-size", "13px")

    question.click()
    expect(page.locator("#btwTabPanel")).to_be_focused()
    hover_zoom(page, answer, 20, "Control")
    assert question.evaluate("el => parseFloat(getComputedStyle(el).fontSize)") > 12.5
    assert answer.evaluate("el => parseFloat(getComputedStyle(el).fontSize)") > 13
    expect(page.locator("#btwInput")).to_have_css("font-size", "12.5px")
    expect(main_answer).to_have_css("font-size", main_size)
    expect(page.locator("#modalFontSize")).to_have_value("18")


def test_inspiration_article_wheel_zoom_uses_the_reader_scale(page: Page, server: ProseviewServer):
    _seed_issue(server)
    init_browser(page)
    paragraphs = [f"Paragraph {i}. " + "The article considers how writers handle revision. " * 10 for i in range(35)]
    page.route("**/api/reading-room/article", lambda route: route.fulfill(json={"ok": True, "paragraphs": paragraphs}))
    page.goto(server.base_url)
    page.locator("#activityBar [data-tab='reading-room']").click()
    page.locator(".rr-lead-title .rr-article-link").click()
    reader = page.locator("#rrReaderDialog[open]")
    para = reader.locator(".rr-reader-para").nth(12)
    expect(para).to_have_css("font-size", "17px")
    before = para.evaluate("""el => {
        const scroll = el.closest('.rr-reader-body');
        scroll.style.overflowAnchor = 'none';
        scroll.scrollBy({top: el.getBoundingClientRect().top - scroll.getBoundingClientRect().top + 5, behavior: 'instant'});
        return el.getBoundingClientRect().top;
    }""")
    assert wheel_events(reader.locator(".rr-reader-head"), {}) == [False]
    assert wheel_events(para, {}, {}) == [True, True]
    expect(reader.get_by_role("slider", name="Inspiration text size")).to_have_value("110")
    expect(page.locator(".rr-masthead .rr-text-size-slider")).to_have_value("110")
    assert para.evaluate("el => parseFloat(getComputedStyle(el).fontSize)") == pytest.approx(18.7)
    assert para.evaluate("el => el.getBoundingClientRect().top") == pytest.approx(before, abs=3)
    assert page.evaluate("localStorage.getItem('proseview-rr-text-scale')") == "110"
    expect(page.locator("#modalFontSize")).to_have_value("18")


def test_wheel_leaves_images_and_nested_zoom_to_their_own_handlers(page: Page, zoom_server: ProseviewServer):
    init_browser(page)
    open_view(page, zoom_server, "file", "marker.svg", ".repo-image img")
    assert wheel_events(page.locator(".repo-image img"), {}) == [False]
    assert wheel_events(page.locator("#file-preview-panel"), {}) == [False]

    open_view(page, zoom_server, "file", "diagram.md", ".md-mermaid-diagram svg")
    diagram = page.locator(".md-mermaid-diagram")
    assert wheel_events(diagram, {}) == [True]
    expect(diagram).to_have_class("md-mermaid-diagram is-zoomed")
    expect(page.locator("#fileFontSize")).to_have_value("18")

    open_view(page, zoom_server, "book", SCENE_REL, ".book-prose")
    page.get_by_role("radio", name="Print layout").click()
    stage = page.locator("#bookPages.pdf-pages")
    expect(stage.locator("canvas").first).to_be_visible(timeout=20_000)
    assert wheel_events(page.locator("#book-panel"), {}) == [False]
    assert wheel_events(stage, {}) == [False]
    assert wheel_events(stage, {"ctrlKey": True, "metaKey": False}) == [True]
    expect(page.locator("#bookFontSize")).to_have_value("18")


def test_scene_editor_wheel_and_appearance_with_both_panes_open(page: Page, zoom_server: ProseviewServer):
    page.set_viewport_size({"width": 1280, "height": 800})
    init_browser(page)
    open_view(page, zoom_server, "scene", SCENE_REL, SCENE)
    page.evaluate("setSidebarOpen(true); showScenePanelTab('analysis'); setSceneToolbarMode('pinned'); selectTheme('graphite-dark')")
    expect(page.get_by_role("navigation", name="Repository files")).to_be_in_viewport()
    expect(page.locator("#discussPanel")).to_be_in_viewport()
    page.locator("#sceneEditBtn").click()
    editor = page.locator(SCENE)
    expect(editor).to_have_attribute("contenteditable", "true")
    editor.locator("p").first.hover()
    page.keyboard.down("Meta")
    try:
        page.mouse.wheel(0, -80)
        expect(page.locator("#modalFontSize")).to_have_value("19")
        expect(page.locator("#wheelFontZoomFeedback")).to_be_visible()
    finally:
        page.keyboard.up("Meta")

    page.evaluate("selectTheme('light')")
    page.locator("#sceneAppearanceBtn").focus()
    page.keyboard.press("Enter")
    menu = page.locator("#sceneAppearanceMenu")
    expect(menu.locator(".text-size-value")).to_have_text("19px")
    menu.get_by_role("button", name="Reset", exact=True).click()
    expect(menu.locator(".text-size-value")).to_have_text("18px")


def test_size_readout_slider_and_reset_share_the_same_preference(page: Page, zoom_server: ProseviewServer):
    init_browser(page)
    open_view(page, zoom_server, "book", SCENE_REL, ".book-prose")
    assert wheel_events(page.locator(".book-prose").first, {}) == [True]
    page.locator("#bookAppearanceBtn").click()
    menu = page.locator("#bookAppearanceMenu")
    slider = menu.get_by_role("slider", name="Text size")
    slider_width = slider.evaluate("el => el.getBoundingClientRect().width")
    expect(menu.locator(".text-size-value")).to_have_text("19px")
    slider.fill("24")
    expect(menu.locator(".text-size-value")).to_have_text("24px")
    assert page.locator(".text-size-value").all_text_contents() == ["24px"] * 3
    menu.get_by_role("button", name="Reset", exact=True).press("Enter")
    expect(slider).to_be_focused()
    assert slider.evaluate("el => el.getBoundingClientRect().width") == slider_width
    expect(menu.get_by_role("button", name="Reset", exact=True)).to_have_count(0)
    assert page.locator(".text-size-value").all_text_contents() == ["18px"] * 3
    assert page.evaluate(f"localStorage.getItem({SIZE_KEY!r})") == "18"


def test_history_diff_wheel_zoom_stays_in_sync_across_prose_split_and_raw(page: Page, server: ProseviewServer):
    init_browser(page)
    _create_history_backup(page, server)
    _open_history_tab(page)
    page.locator("#historyListContent .history-item").first.click()
    diff = page.locator("#diff-panel #diffModalContent")
    prose = diff.locator(".pd-cell").first
    expect(prose).to_have_css("font-size", "18px")
    assert wheel_events(prose, {}) == [True]
    expect(prose).to_have_css("font-size", "19px")
    assert wheel_events(page.locator("#diff-panel .card-header"), {}) == [False]

    page.locator("#diffToggleSideBySide").click()
    split = diff.locator(".pd-split .pd-cell").first
    expect(split).to_have_css("font-size", "19px")
    page.locator("#diffRaw").check()
    raw = diff.locator("table.diff :is(td.diff_add, td.diff_sub)").first
    expect(raw).to_have_css("font-size", "19px")
    assert wheel_events(raw, {}) == [True]
    expect(raw).to_have_css("font-size", "20px")
    expect(page.locator("#modalFontSize")).to_have_value("20")
    assert page.evaluate(f"localStorage.getItem({SIZE_KEY!r})") == "20"


def test_conflict_diff_wheel_zoom_keeps_the_visible_change_in_place(page: Page, zoom_server: ProseviewServer):
    init_browser(page)
    open_view(page, zoom_server, "scene", LARGE_SCENE_REL, SCENE)
    path = zoom_server.scene_path(LARGE_SCENE_REL)
    draft = path.read_text(encoding="utf-8").replace(" the ", " the old ")
    page.evaluate("([path, draft]) => openConflictDiffModal(path, draft)", [str(path), draft])
    change = page.locator("#diffModalOverlay #diffModalContent .pd-row.pd-change").nth(12)
    before = change.evaluate("""el => {
        const scroll = el.closest('.diff-modal-content');
        scroll.style.overflowAnchor = 'none';
        scroll.scrollBy({top: el.getBoundingClientRect().top - scroll.getBoundingClientRect().top + 6, behavior: 'instant'});
        return el.getBoundingClientRect().top;
    }""")
    assert wheel_events(change, {}, {}, {}, {}, {}) == [True] * 5
    expect(change).to_have_css("font-size", "23px")
    expect(page.locator("#diffModalOverlay #wheelFontZoomFeedback")).to_have_text("23px")
    assert change.evaluate("el => el.getBoundingClientRect().top") == pytest.approx(before, abs=3)


def test_expanded_chat_diff_wheel_zoom_uses_its_text_size_slider(page: Page, zoom_server: ProseviewServer):
    init_browser(page)
    open_view(page, zoom_server, "scene", SCENE_REL, SCENE)
    patch = "--- a/scene.md\n+++ b/scene.md\n@@ -1 +1 @@\n-Old sentence.\n+New sentence.\n"
    page.evaluate("patch => openDiscussDiffModal(patch)", patch)
    overlay = page.locator("#diffModalOverlay")
    cell = overlay.locator("table.diff td.diff_add").first
    expect(cell).to_have_css("font-size", "18px")
    assert wheel_events(cell, {}) == [True]
    expect(cell).to_have_css("font-size", "19px")
    expect(overlay.get_by_role("slider", name="Text size")).to_have_value("19")
    expect(overlay.locator("#wheelFontZoomFeedback")).to_have_text("19px")
    page.locator("#diffToggleInline").click()
    expect(overlay.locator("table.diff-inline td.diff_add")).to_have_css("font-size", "19px")
