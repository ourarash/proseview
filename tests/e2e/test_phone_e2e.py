"""Browser tests for the phone layout that ``proseview --remote`` serves.

Runs the demo book in an emulated Android phone (Pixel 7: touch, narrow) and
checks:

- the home shows Continue reading and the chapters, not the scene table
- a tap on a paragraph only marks it and shows the + TODO / Note pill; the
  pill opens the sheet, and Add puts the TODO above that paragraph on disk,
  including a paragraph that opens with Markdown formatting
- Quick edit saved without changes leaves a scene and a note byte for byte
- a Quick edit draft survives a reload and is still checked against the
  file's original mtime, so a change made on the Mac meanwhile raises the
  conflict sheet instead of being overwritten
- with the connection gone, Save keeps the text and shows the "Mac asleep"
  banner; Retry reconnects without a reload and the draft keeps its mtime
- Ask opens the chat with only the Codex, Claude and Agy tabs, and Return
  in the chat box adds a line instead of sending

Opt-in, like the rest of the browser tier: ``pytest -m e2e_browser``.
"""

from __future__ import annotations

import json
import re
import os
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Iterator

import pytest

pytest.importorskip("playwright.sync_api", reason="pip install -e '.[e2e]'")

from playwright.sync_api import Browser, Page, expect  # noqa: E402

from .conftest import REPO_ROOT, ProseviewServer, _install_esm_cache, _start_server, _stop_server  # noqa: E402

pytestmark = pytest.mark.e2e_browser

DEMO = REPO_ROOT / "fixtures" / "demo-book"
SCENE = "ch01/01-down-the-rabbit-hole.md"
NOTE = "story-bible/characters/alice.md"
FORMATTED = "*Later,* she counted the boats again, twice."


@pytest.fixture
def book_server(tmp_path: Path, agent_bin: Path, fake_home: Path) -> Iterator[ProseviewServer]:
    root = tmp_path / "alice"
    shutil.copytree(DEMO, root, ignore=shutil.ignore_patterns("exports", ".proseview"))
    scene = root / "manuscript" / SCENE
    scene.write_text(scene.read_text(encoding="utf-8").rstrip("\n") + "\n\n" + FORMATTED + "\n", encoding="utf-8")
    server = _start_server(root, agent_bin, fake_home)
    try:
        yield server
    finally:
        _stop_server(server)
        # The home is shared by every browser test in this worker, and Cover
        # is remembered there: a covered phone must not cover the next test.
        subprocess.run([sys.executable, "-c",
                        "from proseview.privacy import clear_password, covered_path, settings_path;"
                        "clear_password(); covered_path().unlink(missing_ok=True); settings_path().unlink(missing_ok=True)"],
                       env=server.env, check=True)


#: Playwright's "Pixel 7", written out: the browser fixture already owns
#: the Playwright instance, so its device list is not reachable here.
PIXEL_7 = {
    "viewport": {"width": 412, "height": 839},
    "device_scale_factor": 2.625,
    "is_mobile": True,
    "has_touch": True,
    "user_agent": ("Mozilla/5.0 (Linux; Android 14; Pixel 7) AppleWebKit/537.36 "
                   "(KHTML, like Gecko) Chrome/131.0.0.0 Mobile Safari/537.36"),
}


@pytest.fixture
def phone(browser: Browser, request: pytest.FixtureRequest) -> Iterator[Page]:
    marker = request.node.get_closest_marker("allow_js_errors")
    allowed = tuple(marker.args) if marker else ()
    context = browser.new_context(**PIXEL_7, service_workers="block")
    page = context.new_page()
    _install_esm_cache(page)
    errors: list[str] = []
    page.on("pageerror", lambda exc: errors.append(str(exc)) if not any(a in str(exc) for a in allowed) else None)
    try:
        yield page
    finally:
        context.close()
    assert not errors, "uncaught JavaScript errors:\n" + "\n".join(errors)


def open_home(page: Page, server: ProseviewServer) -> None:
    page.goto(server.url("/"))
    expect(page.locator("html")).to_have_class("pv-phone")
    expect(page.locator("#tab-overview .progress-card")).to_be_visible()


def open_scene(page: Page, rel: str = SCENE) -> None:
    page.evaluate("p => openSceneModal(p)", rel)
    expect(page.locator("#pvSceneBar")).to_be_visible()
    expect(page.locator("#sceneProseHost p").first).to_be_visible()


def test_home_is_the_overview_with_every_view_in_the_header(phone: Page, book_server: ProseviewServer):
    """Ari chose the laptop's Overview for the phone home (2026-12-25)."""
    open_home(phone, book_server)
    expect(phone.locator("#phoneHome")).to_be_hidden()
    expect(phone.locator("#reentryCard")).to_be_visible()
    expect(phone.locator("#overviewScenes")).to_be_visible()
    assert phone.evaluate("document.documentElement.scrollWidth") == phone.viewport_size["width"]
    # The header icons and the tab strip share one row.
    files = phone.locator("#sidebarOpenBtn").bounding_box()
    tab = phone.locator('.tab-nav [data-tab="overview"]').bounding_box()
    assert abs((files["y"] + files["height"] / 2) - (tab["y"] + tab["height"] / 2)) < 8
    phone.locator('.tab-nav [data-tab="tasks"]').tap()
    expect(phone.locator("#tab-tasks")).to_be_visible()

def test_a_tap_marks_a_paragraph_and_the_pill_adds_a_todo_above_it(phone: Page, book_server: ProseviewServer):
    open_home(phone, book_server)
    open_scene(phone)
    paragraph = phone.locator("#sceneProseHost p", has_text="she counted the boats again")
    paragraph.scroll_into_view_if_needed()
    paragraph.tap()
    expect(paragraph).to_have_class(re.compile(r"\bpv-tapped\b"))
    expect(phone.locator("#pvNoteSheet")).to_have_count(0)  # nothing opens on a tap
    phone.locator("#pvNotePill").tap()
    expect(phone.locator("#pvNoteSheet")).to_be_visible()
    expect(phone.locator("#pvNoteQuote")).to_contain_text("Later, she counted")
    phone.locator("#pvNoteText").fill("Which boats?")
    phone.locator("#pvNoteAdd").tap()
    expect(phone.locator("#pvNoteSheet")).to_be_hidden()
    lines = (book_server.root / "manuscript" / SCENE).read_text(encoding="utf-8").splitlines()
    assert lines[lines.index(FORMATTED) - 2] == "<!-- TODO: Which boats? -->"


def test_quick_edit_saved_unchanged_leaves_scene_and_note_byte_for_byte(phone: Page, book_server: ProseviewServer):
    scene = book_server.root / "manuscript" / SCENE
    note = book_server.root / NOTE
    note.write_bytes(b"---\nname: Alice\n---\n# Alice\n\nNo blank line after the frontmatter.\n")
    before = scene.read_bytes(), note.read_bytes()
    open_home(phone, book_server)
    open_scene(phone)
    phone.locator("#pvEditBtn").tap()
    phone.wait_for_function("document.getElementById('pvEditText').value.length > 100")
    phone.locator("#pvEditSave").tap()
    expect(phone.locator("#pvEditSheet")).to_be_hidden()
    phone.goto(book_server.url("/#/file/" + NOTE.replace("/", "%2F")))
    expect(phone.locator("#pvEditBtn")).to_be_visible()
    phone.locator("#pvEditBtn").tap()
    expect(phone.locator("#pvEditText")).to_have_value("# Alice\n\nNo blank line after the frontmatter.\n")
    phone.locator("#pvEditSave").tap()
    expect(phone.locator("#pvEditSheet")).to_be_hidden()
    assert (scene.read_bytes(), note.read_bytes()) == before


def test_a_draft_survives_a_reload_and_conflicts_with_a_change_on_the_mac(phone: Page, book_server: ProseviewServer):
    scene = book_server.root / "manuscript" / SCENE
    open_home(phone, book_server)
    open_scene(phone)
    phone.locator("#pvEditBtn").tap()
    phone.wait_for_function("document.getElementById('pvEditText').value.length > 100")
    phone.locator("#pvEditText").press("End")
    phone.locator("#pvEditText").type(" Written on the phone.")
    expect(phone.locator("#pvEditStatus")).to_have_text("Draft saved on this phone")

    # Edited on the Mac meanwhile.
    time.sleep(0.05)
    scene.write_text(scene.read_text(encoding="utf-8") + "\nWritten on the Mac.\n", encoding="utf-8")
    os.utime(scene, (time.time() + 5, time.time() + 5))

    phone.reload()
    open_scene(phone)
    phone.locator("#pvEditBtn").tap()
    expect(phone.locator("#pvEditStatus")).to_have_text("Your unsaved draft is back.")
    assert phone.locator("#pvEditText").input_value().endswith(" Written on the phone.")
    phone.locator("#pvEditSave").tap()
    expect(phone.locator("#pvConflictSheet")).to_be_visible()
    assert "Written on the Mac." in scene.read_text(encoding="utf-8")
    phone.get_by_role("button", name="Keep mine").tap()
    expect(phone.locator("#pvEditSheet")).to_be_hidden()
    text = scene.read_text(encoding="utf-8")
    assert "Written on the phone." in text and "Written on the Mac." not in text


@pytest.mark.allow_js_errors("Failed to fetch")
def test_offline_keeps_the_text_and_retry_reconnects_without_a_reload(phone: Page, book_server: ProseviewServer):
    scene = book_server.root / "manuscript" / SCENE
    open_home(phone, book_server)
    open_scene(phone)
    phone.locator("#pvEditBtn").tap()
    phone.wait_for_function("document.getElementById('pvEditText').value.length > 100")
    phone.locator("#pvEditText").press("End")
    phone.locator("#pvEditText").type(" Offline words.")
    baseline = phone.evaluate("pvPhone.state.edit.mtime")
    phone.evaluate("window.__notReloaded = true")

    phone.context.set_offline(True)
    phone.locator("#pvEditSave").tap()
    expect(phone.locator("#pvOfflineBanner")).to_be_visible()
    expect(phone.locator("#pvEditStatus")).to_contain_text("kept on this phone")
    assert phone.locator("#pvEditText").input_value().endswith(" Offline words.")
    assert "Offline words." not in scene.read_text(encoding="utf-8")

    phone.context.set_offline(False)
    phone.locator("#pvOfflineRetry").tap()
    expect(phone.locator("#pvOfflineBanner")).to_be_hidden()
    assert phone.evaluate("window.__notReloaded") is True
    assert phone.locator("#pvEditText").input_value().endswith(" Offline words.")
    assert phone.evaluate("pvPhone.state.edit.mtime") == baseline
    stored = phone.evaluate(
        "JSON.parse(localStorage.getItem(Object.keys(localStorage).find(k => k.startsWith('proseview-phone-draft:'))))"
    )
    assert stored["mtime"] == baseline
    phone.locator("#pvEditSave").tap()
    expect(phone.locator("#pvEditSheet")).to_be_hidden()
    assert "Offline words." in scene.read_text(encoding="utf-8")


def test_ask_opens_the_chat_with_the_agent_tabs_and_return_adds_a_line(phone: Page, book_server: ProseviewServer):
    open_home(phone, book_server)
    open_scene(phone)
    expect(phone.locator("#sceneModal .discuss-open-btn")).to_be_visible()
    phone.locator("#pvAskBtn").tap()
    expect(phone.locator("#discussPanel")).to_be_visible()
    for tab in ("Codex", "Claude", "Agy", "Group"):
        expect(phone.locator(f"#utilityTab{tab}")).to_be_visible()
    for tab in ("Analysis", "History", "Beats"):
        expect(phone.locator(f"#utilityTab{tab}")).to_be_hidden()
    expect(phone.locator("#pvSceneBar")).to_be_hidden()
    box = phone.locator("#discussInput")
    assert box.evaluate("el => parseFloat(getComputedStyle(el).fontSize)") >= 16
    box.fill("First line")
    box.press("Enter")
    box.type("second line")
    assert box.input_value() == "First line\nsecond line"
    assert json.loads(phone.evaluate("JSON.stringify(document.querySelectorAll('#discussLog .discuss-message-user').length)")) == 0


def test_cover_hides_the_book_and_a_double_tap_uncovers_it(phone: Page, book_server: ProseviewServer):
    open_home(phone, book_server)
    phone.locator("#sidebarOpenBtn").tap()
    phone.locator("#pvCoverFiles").tap()
    expect(phone.locator("#privacyScreen")).to_be_visible()
    screen = phone.locator("#privacyScreen")
    screen.tap(position={"x": 200, "y": 400})
    screen.tap(position={"x": 200, "y": 400})
    expect(screen).to_be_hidden()
    expect(phone.locator("#tab-overview .progress-card")).to_be_visible()


def test_read_the_book_and_settings_are_trimmed_for_the_phone(phone: Page, book_server: ProseviewServer):
    open_home(phone, book_server)
    phone.locator("#bookOpenBtn").tap()
    expect(phone.locator("#bookWhere")).to_be_visible()
    for hidden in ("#bookViewSwitch", "#bookTitle", "#phoneHome"):
        expect(phone.locator(hidden)).to_be_hidden()
    box = phone.locator("#bookNav .book-nav-btn").first.bounding_box()
    assert box and box["height"] >= 44 and box["width"] >= 44
    phone.locator("#bookBackBtn").tap()
    phone.evaluate("openSettings()")
    expect(phone.locator("#settingsTabGeneral")).to_be_visible()
    expect(phone.locator("#settingsTabAppearance")).to_be_visible()
    for tab in ("Suggestions", "Group", "Beatmap", "Sceneimage", "Discuss"):
        expect(phone.locator(f"#settingsTab{tab}")).to_be_hidden()


def test_read_the_book_hides_todo_and_note_comments(phone: Page, book_server: ProseviewServer):
    scene = book_server.root / "manuscript" / SCENE
    scene.write_text(
        scene.read_text(encoding="utf-8") + "\n<!-- NOTE: hugging the paragraph -->\nRight under the note.\n",
        encoding="utf-8",
    )
    open_home(phone, book_server)
    phone.locator("#bookOpenBtn").tap()
    expect(phone.locator("#bookBody")).to_contain_text("Right under the note.")
    text = phone.locator("#bookBody").inner_text()
    assert "<!--" not in text and "hugging the paragraph" not in text


def test_cancel_while_quick_edit_is_opening_keeps_it_closed(phone: Page, book_server: ProseviewServer):
    open_home(phone, book_server)
    open_scene(phone)
    held = []
    phone.route("**/scene-data?*", lambda route: held.append(route))
    phone.locator("#pvEditBtn").tap()
    expect(phone.locator("#pvEditText")).to_be_disabled()
    expect(phone.locator("#pvEditSave")).to_be_disabled()
    phone.get_by_role("button", name="Cancel").tap()
    for route in held:
        route.continue_()
    phone.wait_for_timeout(500)
    expect(phone.locator("#pvEditSheet")).to_be_hidden()


@pytest.mark.allow_js_errors("Failed to fetch")
def test_cancel_right_after_typing_offline_keeps_the_latest_words(phone: Page, book_server: ProseviewServer):
    open_home(phone, book_server)
    open_scene(phone)
    phone.locator("#pvEditBtn").tap()
    phone.wait_for_function("document.getElementById('pvEditText').value.length > 100")
    phone.locator("#pvEditText").press("End")
    phone.locator("#pvEditText").type(" First.")
    expect(phone.locator("#pvEditStatus")).to_have_text("Draft saved on this phone")
    phone.get_by_role("button", name="Cancel").tap()
    phone.context.set_offline(True)
    phone.locator("#pvEditBtn").tap()
    expect(phone.locator("#pvEditStatus")).to_contain_text("cannot be reached")
    phone.locator("#pvEditText").press("End")
    phone.locator("#pvEditText").type(" Second.")
    phone.get_by_role("button", name="Cancel").tap()  # within the draft's 400 ms wait
    stored = phone.evaluate(
        "JSON.parse(localStorage.getItem(Object.keys(localStorage).find(k => k.startsWith('proseview-phone-draft:'))))"
    )
    assert stored["text"].endswith(" First. Second.")
    phone.context.set_offline(False)


def test_a_second_todo_right_after_the_first_does_not_conflict(phone: Page, book_server: ProseviewServer):
    open_home(phone, book_server)
    open_scene(phone)
    for text, needle in (("First", "she counted the boats again"), ("Second", "Alice was beginning")):
        paragraph = phone.locator("#sceneProseHost p", has_text=needle)
        paragraph.scroll_into_view_if_needed()
        paragraph.tap()
        phone.locator("#pvNotePill").tap()
        phone.locator("#pvNoteText").fill(text)
        phone.locator("#pvNoteAdd").tap()
        expect(phone.locator("#pvNoteSheet")).to_be_hidden()
    raw = (book_server.root / "manuscript" / SCENE).read_text(encoding="utf-8")
    assert "<!-- TODO: First -->" in raw and "<!-- TODO: Second -->" in raw


def test_the_chat_comes_back_after_the_mac_was_away(phone: Page, book_server: ProseviewServer):
    open_home(phone, book_server)
    open_scene(phone)
    phone.locator("#pvAskBtn").tap()
    expect(phone.locator("#discussPanel")).to_be_visible()
    phone.wait_for_function("typeof _discussEventSource !== 'undefined' && !!_discussEventSource")
    # The Mac sleeps: serve answers 502, and nothing else gets through.
    phone.route("**/api/discuss/conversations/*/events*", lambda route: route.fulfill(status=502, body=""))
    phone.route("**/api/privacy", lambda route: route.abort())
    # The stream may be between reconnects; either way, start a fresh one.
    phone.evaluate("if (_discussEventSource) _discussEventSource.close(); connectDiscussEvents()")
    expect(phone.locator("#pvOfflineBanner")).to_be_visible()
    expect(phone.locator("#discussSend")).not_to_have_text("Reload")
    phone.unroute("**/api/discuss/conversations/*/events*")
    phone.unroute("**/api/privacy")
    phone.locator("#pvOfflineRetry").tap()
    expect(phone.locator("#pvOfflineBanner")).to_be_hidden()
    phone.wait_for_function("!!_discussEventSource && _discussEventSource.readyState !== 2")
    expect(phone.locator("#discussSend")).not_to_have_text("Reload")


def test_the_password_box_has_unlock_and_a_double_tap_closes_it(phone: Page, book_server: ProseviewServer, fake_home: Path):
    open_home(phone, book_server)
    phone.locator("#sidebarOpenBtn").tap()
    phone.locator("#pvCoverFiles").tap()
    expect(phone.locator("#privacyScreen")).to_be_visible()
    # As if a password were set. The server's own state says there is none,
    # so what it sends back is made to say there is one.
    phone.evaluate(
        "() => { const follow = privacyFollowServer, show = privacySettingsShow;"
        " privacyFollowServer = p => follow(p && {...p, password: true});"
        " privacySettingsShow = s => show({...s, password: true});"
        " _privacyPassword = true; }"
    )
    screen = phone.locator("#privacyScreen")
    screen.tap(position={"x": 200, "y": 400})
    screen.tap(position={"x": 200, "y": 400})
    expect(phone.locator("#privacyPassword")).to_be_visible()
    expect(phone.locator("#pvUnlock")).to_be_visible()
    screen.tap(position={"x": 200, "y": 500})
    screen.tap(position={"x": 200, "y": 500})
    expect(phone.locator("#privacyPassword")).to_be_hidden()
    phone.evaluate("_privacyPassword = false; privacyToggle()")
    expect(screen).to_be_hidden()


def test_cover_is_in_the_menus_and_not_beside_daily_buttons(phone: Page, book_server: ProseviewServer):
    open_home(phone, book_server)
    phone.locator("#bookOpenBtn").tap()
    phone.locator("#bookAppearanceBtn").tap()
    phone.locator("#pvCoverBook").tap()
    expect(phone.locator("#privacyScreen")).to_be_visible()
    phone.evaluate("privacyToggle()")
    expect(phone.locator("#privacyScreen")).to_be_hidden()
    phone.locator("#bookBackBtn").tap()
    open_scene(phone)
    expect(phone.locator("#pvSceneBar")).not_to_contain_text("Cover")
    phone.locator("#sceneMoreBtn").tap()
    phone.locator("#pvCoverScene").tap()
    expect(phone.locator("#privacyScreen")).to_be_visible()
    phone.evaluate("privacyToggle()")
    expect(phone.locator("#pvCoverScene")).to_be_hidden()


def test_an_idle_laptop_does_not_cover_a_phone_in_use(phone: Page, browser: Browser, book_server: ProseviewServer):
    assert book_server.post_json("/api/privacy/idle", {"idle_minutes": 1}).json()["ok"]
    laptop_context = browser.new_context(viewport={"width": 1280, "height": 800}, service_workers="block")
    try:
        laptop = laptop_context.new_page()
        _install_esm_cache(laptop)
        laptop.goto(book_server.url("/"))
        laptop.wait_for_function("typeof _privacyIdleMinutes !== 'undefined' && _privacyIdleMinutes === 1")
        open_home(phone, book_server)
        phone.wait_for_function("_privacyIdleMinutes === 1")
        with phone.expect_response("**/api/privacy/activity"):
            phone.evaluate("privacyWriteLastActivity(Date.now(), true)")
        # The laptop has been idle for two minutes by its own clock.
        laptop.evaluate("_privacyLastActivity = Date.now() - 120000; localStorage.removeItem(PRIVACY_ACTIVITY_KEY)")
        with laptop.expect_response("**/api/privacy/lock"):
            laptop.evaluate("privacyCheckIdle()")
        laptop.wait_for_timeout(500)
        expect(laptop.locator("#privacyScreen")).to_be_hidden()
        expect(phone.locator("#privacyScreen")).to_be_hidden()
    finally:
        laptop_context.close()
        book_server.post_json("/api/privacy/idle", {"idle_minutes": 0})


def test_quick_edit_is_only_offered_for_markdown(phone: Page, book_server: ProseviewServer):
    (book_server.root / "story-bible" / "loose.txt").write_text("Plain text.\n", encoding="utf-8")
    open_home(phone, book_server)
    phone.goto(book_server.url("/#/file/story-bible%2Floose.txt"))
    expect(phone.locator("#pvEditBtn")).to_be_disabled()
    phone.goto(book_server.url("/#/file/" + NOTE.replace("/", "%2F")))
    expect(phone.locator("#pvEditBtn")).to_be_enabled()


def test_typing_while_save_is_pending_is_not_lost(phone: Page, book_server: ProseviewServer):
    open_home(phone, book_server)
    open_scene(phone)
    phone.locator("#pvEditBtn").tap()
    phone.wait_for_function("document.getElementById('pvEditText').value.length > 100")
    held = []
    phone.route("**/save-scene", lambda route: held.append(route))
    phone.locator("#pvEditText").press("End")
    phone.locator("#pvEditText").type(" Saved words.")
    phone.locator("#pvEditSave").tap()
    expect(phone.locator("#pvEditText")).to_have_attribute("readonly", "")
    phone.locator("#pvEditText").type(" Lost words?")
    assert not phone.locator("#pvEditText").input_value().endswith("Lost words?")
    phone.wait_for_function("1")
    for route in held:
        route.continue_()
    expect(phone.locator("#pvEditSheet")).to_be_hidden()
    phone.wait_for_timeout(600)  # past the draft wait: no stale draft comes back
    assert phone.evaluate("Object.keys(localStorage).filter(k => k.startsWith('proseview-phone-draft:')).length") == 0


def test_the_mac_shows_a_quiet_phone_icon_with_the_last_visit(browser: Browser, book_server: ProseviewServer):
    context = browser.new_context(viewport={"width": 1300, "height": 800}, service_workers="block")
    try:
        page = context.new_page()
        _install_esm_cache(page)
        page.goto(book_server.url("/"))
        badge = page.locator("#remoteBadge")
        expect(badge).to_be_hidden()  # not started with --remote
        page.evaluate(
            "document.documentElement.dataset.remoteUrl = 'https://mac.tail1234.ts.net';"
            "pvRemotePhones(0, {last_seen: null})"
        )
        expect(badge).to_be_visible()
        expect(page.locator(".remote-badge-dot")).to_be_hidden()
        badge.click()
        expect(page.locator("#remotePopoverStatus")).to_have_text("No phone yet")
        expect(page.locator("#remotePopoverUrl")).to_have_text("mac.tail1234.ts.net")
        page.evaluate("pvRemotePhones(1, {last_seen: Date.now() / 1000})")
        expect(page.locator(".remote-badge-dot")).to_be_visible()
        expect(page.locator("#remotePopoverStatus")).to_have_text("Phone connected now")
        page.evaluate("pvRemotePhones(0, {last_seen: Date.now() / 1000})")
        expect(page.locator("#remotePopoverStatus")).to_contain_text("Last phone visit today at")
        page.keyboard.press("Escape")
        expect(page.locator("#remotePopover")).to_be_hidden()
    finally:
        context.close()


def test_the_files_button_opens_a_full_width_list_that_closes_on_a_pick(phone: Page, book_server: ProseviewServer):
    """The file list used to stay off-screen on a phone, and an open one
    pushed scenes off the right edge, so the phone zoomed the page out."""
    open_home(phone, book_server)
    phone.locator("#sidebarOpenBtn").tap()
    sidebar = phone.locator("#repoSidebar")
    expect(sidebar).to_be_visible()
    box = sidebar.bounding_box()
    assert box["x"] == 0 and box["width"] == phone.viewport_size["width"]
    folder = SCENE.split("/")[0]
    toggle = sidebar.locator(f'.dir-toggle[data-path="manuscript/{folder}"]')
    if toggle.get_attribute("aria-expanded") != "true":
        toggle.tap()
    row = sidebar.locator(f'.file-link[data-path="manuscript/{SCENE}"]')
    assert row.bounding_box()["height"] >= 44
    row.tap()
    expect(phone.locator("html")).to_have_attribute("data-view", "scene")
    expect(phone.locator("html")).to_have_attribute("data-sidebar", "closed")
    scene = phone.locator("#sceneModal .modal-content").bounding_box()
    assert scene["x"] == 0
    assert phone.evaluate("document.documentElement.scrollWidth") == phone.viewport_size["width"]


def test_leaving_a_scene_mid_edit_keeps_the_draft_and_closes_the_sheet(phone: Page, book_server: ProseviewServer):
    open_home(phone, book_server)
    open_scene(phone)
    phone.locator("#pvEditBtn").tap()
    phone.wait_for_function("document.getElementById('pvEditText').value.length > 100")
    phone.locator("#pvEditText").press("End")
    phone.locator("#pvEditText").type(" Kept words.")
    phone.evaluate("location.hash = '#/tab/tasks'")
    expect(phone.locator("#pvEditSheet")).to_be_hidden()
    open_scene(phone)
    phone.locator("#pvEditBtn").tap()
    expect(phone.locator("#pvEditText")).to_have_value(re.compile(r"Kept words\.$"))


def test_a_refresh_keeps_the_page_the_phone_is_on(phone: Page, book_server: ProseviewServer):
    plans = Path(book_server.root) / "plans"
    plans.mkdir(exist_ok=True)
    (plans / "PL-1001.md").write_text(
        "---\nnumber: PL-1001\ntitle: Chapter 3 pacing\nstatus: open\npriority: P1\n---\n# Chapter 3 pacing\n\nTighten the race.\n",
        encoding="utf-8",
    )
    open_home(phone, book_server)
    for route, panel in (("#/plan/PL-1001", "tab-plan"), ("#/tab/tasks", "tab-tasks"), ("#/tab/timeline", "tab-timeline")):
        phone.evaluate("r => { location.hash = r; }", route)
        expect(phone.locator(f"#{panel}")).to_be_visible()
        phone.reload()
        expect(phone.locator(f"#{panel}")).to_be_visible()
        assert phone.evaluate("location.hash") == route
    phone.evaluate("r => { location.hash = r; }", "#/scene/" + SCENE)
    expect(phone.locator("#pvSceneBar")).to_be_visible()
    phone.reload()
    expect(phone.locator("html")).to_have_attribute("data-view", "scene")


def test_desktop_view_on_a_phone_keeps_welcome_back_readable(browser: Browser, book_server: ProseviewServer):
    """Chrome's "Desktop site" is about 980px wide. An Analysis rule hid the
    Overview divider there, so Welcome back fell into its 18px track."""
    context = browser.new_context(viewport={"width": 980, "height": 1900}, has_touch=True, is_mobile=True)
    try:
        page = context.new_page()
        page.goto(book_server.url("/"))
        page.evaluate("setSidebarOpen(false)")
        expect(page.locator("#reentryCard")).to_be_visible()
        for width in (940, 980, 1100):
            page.set_viewport_size({"width": width, "height": 1900})
            for card in (".overview-desk-row .progress-card", "#reentryCard"):
                assert page.locator(card).bounding_box()["width"] >= 300, (width, card)
    finally:
        context.close()


@pytest.mark.parametrize("route", ["#/plan/PL-1001", "#/tab/tasks", f"#/scene/{SCENE}"])
def test_a_slow_refresh_never_shows_overview_first(browser: Browser, book_server: ProseviewServer, route: str):
    """The page is megabytes, so a phone used to sit on Overview until the
    scripts at its end arrived and opened the plan."""
    (book_server.root / "plans").mkdir(exist_ok=True)
    (book_server.root / "plans" / "PL-1001.md").write_text(
        "---\nid: PL-1001\ntitle: A plan\nstatus: open\n---\n\nText.\n", encoding="utf-8")
    html = urllib.request.urlopen(book_server.url("/")).read()
    cut = html.index(b'<script id="proseview-data"')
    rest = threading.Event()

    class Slow(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path != "/":
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(html[:cut])
            self.wfile.flush()
            rest.wait(20)
            self.wfile.write(html[cut:])

        def log_message(self, *args):
            pass

    slow = ThreadingHTTPServer(("127.0.0.1", 0), Slow)
    threading.Thread(target=slow.serve_forever, daemon=True).start()
    context = browser.new_context(**PIXEL_7, service_workers="block")
    try:
        page = context.new_page()
        page.goto(f"http://127.0.0.1:{slow.server_address[1]}/{route}", wait_until="commit")
        expect(page.locator(".opening-view")).to_be_visible()
        expect(page.locator("#tab-overview")).to_be_hidden()
        rest.set()
        expect(page.locator("html")).not_to_have_attribute("data-opening", re.compile(".*"))
        expect(page.locator(".opening-view")).to_be_hidden()
        expect(page.locator("#tab-overview")).to_be_hidden()
    finally:
        rest.set()
        context.close()
        slow.shutdown()
        slow.server_close()


def test_settings_say_what_only_the_mac_can_do(phone: Page, book_server: ProseviewServer):
    open_home(phone, book_server)
    row = phone.locator("#restartProseviewRow")
    phone.evaluate("openSettings()")
    phone.evaluate("document.documentElement.dataset.remote = 'phone'")
    expect(row.locator("#restartProseviewBtn")).to_be_visible()
    privacy = phone.locator("#privacySettingsRow")
    expect(privacy.get_by_text("Change it on your Mac")).to_be_visible()
    expect(privacy.locator("#privacySetBtn")).to_be_hidden()


def test_plan_global_chat_shows_group_tab_on_phone(phone: Page, book_server: ProseviewServer):
    (book_server.root / "plans").mkdir(exist_ok=True)
    (book_server.root / "plans" / "PL-1001.md").write_text(
        "---\nnumber: PL-1001\ntitle: Mobile group plan\nstatus: open\n---\n\nPlan text.\n",
        encoding="utf-8",
    )
    saved = book_server.post_json("/api/discuss/group-history", {"action": "save", "session": {
        "id": "phone-group",
        "scene": SCENE,
        "title": "Phone group check",
        "turns": [
            {"role": "user", "text": "Check this on phone."},
            {"role": "critic", "seat": 1, "agent": "codex", "text": "Looks tight."},
        ],
    }})
    assert saved.json()["ok"]

    phone.add_init_script("localStorage.setItem('proseview-theme', 'graphite-dark')")
    phone.goto(book_server.url("/#/plan/PL-1001"))
    expect(phone.locator("html")).to_have_class("pv-phone")
    phone.get_by_role("heading", name="Mobile group plan").wait_for()
    phone.locator("#dashboardAgentBtn").tap()
    expect(phone.locator("#discussPanel")).to_be_visible()

    switch = phone.get_by_role("group", name="Conversation scope")
    global_scope = switch.get_by_role("button", name="Global")
    plan_scope = switch.get_by_role("button", name="Plan PL-1001")
    group_tab = phone.get_by_role("tab", name="Group", exact=True)
    group_pane = phone.get_by_role("tabpanel", name="Group", exact=True)

    expect(global_scope).to_have_attribute("aria-pressed", "true")
    expect(group_tab).to_be_visible()
    group_tab.tap()
    expect(group_pane).to_be_visible()
    expect(group_pane.locator(".is-user")).to_contain_text("Check this on phone.")
    expect(phone.locator("#utilityTabGroup")).to_have_attribute("aria-selected", "true")

    # Switching back to an agent tab and then Plan scope hides Group again.
    phone.locator("#utilityTabCodex").tap()
    expect(group_pane).to_be_hidden()
    plan_scope.tap()
    expect(plan_scope).to_have_attribute("aria-pressed", "true")
    expect(group_tab).to_be_hidden()

    # Dashboard also shows Group on mobile, matching desktop.
    phone.locator("#discussClose").tap()
    phone.goto(book_server.url("/#/tab/overview"))
    expect(phone.locator("#tab-overview .progress-card")).to_be_visible()
    phone.locator("#dashboardAgentBtn").tap()
    expect(phone.locator("#discussPanel")).to_be_visible()
    expect(group_tab).to_be_visible()
    group_tab.tap()
    expect(group_pane).to_be_visible()
    expect(group_pane.locator(".is-user")).to_contain_text("Check this on phone.")
