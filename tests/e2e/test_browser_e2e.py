"""End-to-end tests that drive Proseview in a real browser.

These cover the surface that only exists once the page's JavaScript runs: the
ProseMirror editor, the selection menu, highlight passes, deep links, Discuss,
and the AI proposal bridge arriving over SSE.

Opt-in -- excluded from the default ``pytest`` run by the ``e2e_browser`` marker.

    pip install -e ".[e2e]"
    python -m playwright install chromium
    pytest -m e2e_browser

ProseMirror is vendored under ``proseview/templates/vendor/pm/`` and served
from the app's own origin, so this tier needs no network access at all. The
36-module graph is cached in-process to keep page loads cheap; see
``_install_esm_cache``.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import threading
import time
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Callable, Iterator
from urllib.parse import urlparse

import pytest

pytest.importorskip("playwright.sync_api", reason="pip install -e '.[e2e]'")

from playwright.sync_api import Browser, Page, expect  # noqa: E402

from .conftest import (
    ANNOTATED_SCENE_REL,
    _install_esm_cache,
    BARE_SCENE_REL,
    HTML_LEAD_SCENE_REL,
    LARGE_SCENE_REL,
    NESTED_MANUSCRIPT_NOTE,
    REPO_ROOT,
    SCENE_REL,
    STORY_SCENES,
    ProseviewServer,
)

pytestmark = pytest.mark.e2e_browser

# ── page helpers ────────────────────────────────────────────────────────────


def _wait_until(predicate: Callable[[], bool], timeout: float = 10.0, message: str = "") -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.1)
    raise AssertionError(message or f"condition not met within {timeout}s")


def open_dashboard(page: Page, server: ProseviewServer) -> None:
    # `networkidle` never fires: the page holds the /events SSE stream open.
    page.goto(server.base_url, wait_until="load")
    page.wait_for_selector("#sceneTable tbody tr", state="attached")
    page.wait_for_function("() => !!window._PM")


def _track_event_sources(page: Page) -> None:
    """Expose EventSource lifecycle state before the application scripts run."""
    page.add_init_script(
        """(() => {
            const NativeEventSource = window.EventSource;
            window.__trackedEventSources = [];
            window.EventSource = class extends NativeEventSource {
                constructor(url, options) {
                    super(url, options);
                    this.__openCount = 0;
                    this.addEventListener('open', () => { this.__openCount += 1; });
                    window.__trackedEventSources.push(this);
                }
            };
        })()"""
    )


def open_scene(page: Page, server: ProseviewServer, rel: str = SCENE_REL) -> None:
    page.goto(f"{server.base_url}#/scene/{rel}", wait_until="load")
    page.wait_for_function("() => !!window._PM")
    page.wait_for_selector("#sceneModal", state="visible")
    page.wait_for_selector("#sceneProseHost .ProseMirror")


def scene_content_box(page: Page) -> dict | None:
    """Where the scene's own content starts: its frontmatter, then its prose.

    The frontmatter sits above the prose as part of the scene, so "the prose
    leads" now means the scene's content leads; the width is the prose's.
    """
    top = page.locator("#sceneFrontmatter").bounding_box()
    prose = page.locator("#sceneProseHost").bounding_box()
    if not top or not prose:
        return None
    return {**prose, "y": top["y"]}


def open_scene_appearance(page: Page) -> None:
    if not page.locator("#sceneAppearanceMenu").is_visible():
        page.locator("#sceneAppearanceBtn").focus()
        page.keyboard.press("Enter")
    page.wait_for_selector("#sceneAppearanceMenu", state="visible")


def enter_edit_mode(page: Page) -> None:
    page.click("#sceneEditBtn")
    page.wait_for_function("() => window._pmEditMode === true")


def append_to_paragraph(page: Page, needle: str, text: str) -> None:
    """Put the caret at the end of the paragraph containing *needle* and type."""
    page.evaluate(
        """(needle) => {
            const host = document.querySelector('#sceneProseHost .ProseMirror');
            const para = Array.from(host.querySelectorAll('p'))
                .find(p => p.textContent.includes(needle));
            if (!para) throw new Error('paragraph not found: ' + needle);
            para.scrollIntoView();
            const range = document.createRange();
            range.selectNodeContents(para);
            range.collapse(false);
            const sel = window.getSelection();
            sel.removeAllRanges();
            sel.addRange(range);
        }""",
        needle,
    )
    page.keyboard.type(text)


def save_scene(page: Page) -> None:
    page.keyboard.press("ControlOrMeta+s")


def wait_for_settled_answers(page: Page, count: int) -> None:
    """Wait until the dock's own copy of the conversation holds ``count`` answers.

    A streamed answer reaches the log before the snapshot it belongs to, and
    the previous turn's snapshot already reads as idle, so counting answers on
    screen can pass just before the log is redrawn from the newer snapshot.
    """
    page.wait_for_function(
        """count => {
            const s = window._discussSnapshot;
            return !!s && !s.active_turn_id && !s.active_request_id && !(s.queue || []).length
                && s.messages.filter(m => m.role === 'assistant').length === count
                && document.querySelectorAll('#discussLog .discuss-message.assistant').length === count;
        }""",
        arg=count,
    )


def wait_for_discuss_quiet(page: Page, quiet_ms: int = 300) -> None:
    """Wait until the dock has stopped redrawing the conversation.

    Every agent event schedules a snapshot refetch, so a turn's closing events
    can still redraw the log -- and pin it to the bottom -- after its answer is
    on screen. A measurement of the log's scroll position starts after that.
    """
    page.evaluate(
        """quiet => new Promise(resolve => {
            let last = window._discussSnapshot, since = performance.now();
            const tick = () => {
                if (window._discussSnapshot !== last) { last = window._discussSnapshot; since = performance.now(); }
                if (performance.now() - since >= quiet) {
                    requestAnimationFrame(() => requestAnimationFrame(resolve));
                    return;
                }
                setTimeout(tick, 25);
            };
            tick();
        })""",
        quiet_ms,
    )


def wait_for_discuss_answer(page: Page, text: str = "Fake answer") -> None:
    page.wait_for_function(
        "needle => document.querySelector('#discussLog').innerText.includes(needle)",
        arg=text,
        timeout=10_000,
    )


_SELECT_PROSE_JS = """({needle, block}) => {
            const host = document.getElementById('sceneProseHost');
            const walker = document.createTreeWalker(host, NodeFilter.SHOW_TEXT);
            let node = null, idx = -1;
            while ((node = walker.nextNode())) {
                idx = node.data.indexOf(needle);
                if (idx >= 0) break;
            }
            if (!node) throw new Error('text not found in prose: ' + needle);
            if (node.parentElement) {
                // A writer can only start a drag selection after the target is
                // on screen. Make that precondition synchronous: inheriting
                // the app's smooth-scroll CSS let the helper create a Range
                // while the prose was still moving, intermittently anchoring
                // the action menu outside the viewport under full-suite load.
                node.parentElement.scrollIntoView({ behavior: 'instant', block });
            }
            const range = document.createRange();
            range.setStart(node, idx);
            range.setEnd(node, idx + needle.length);
            const sel = window.getSelection();
            sel.removeAllRanges();
            sel.addRange(range);
            const rect = range.getBoundingClientRect();
            document.getElementById('modalBody').dispatchEvent(new MouseEvent('mouseup', {
                bubbles: true, clientX: rect.left, clientY: rect.bottom,
            }));
            return sel.toString();
        }"""


def select_prose(page: Page, needle: str, *, block: str = "start") -> str:
    """Select *needle* in the rendered prose and raise the selection pill.

    The pill is bound to ``mouseup`` on ``#modalBody``, so a synthetic Range has
    to be followed by that event for the UI to react. ``block`` lets placement
    tests exercise selections near both vertical viewport edges.
    """
    selected = page.evaluate(_SELECT_PROSE_JS, {"needle": needle, "block": block})

    # A re-render can drop the range before the app records it -- applying an
    # AI proposal rebuilds the prose, and on a slow machine that lands after
    # the selection is made. Redo it rather than wait out a timeout: the whole
    # point of the helper is to leave a selection the app has seen.
    #
    # In edit mode ProseMirror has to have seen it too. The range is set on the
    # DOM, and until the editor reads it back an editor redraw writes its old
    # caret over it -- the pill still shows, but the live selection is gone and
    # a keyboard shortcut finds nothing selected.
    for attempt in range(4):
        try:
            page.wait_for_selector("#selectionPill", state="visible", timeout=5_000)
            page.wait_for_function(
                """needle => currentSelectionText.includes(needle)
                    && !window.getSelection().isCollapsed
                    && (!window._pmEditMode || !_pmView.state.selection.empty)""",
                arg=needle,
                timeout=5_000,
            )
            return selected
        except Exception:
            if attempt == 3:
                raise
            selected = page.evaluate(_SELECT_PROSE_JS, {"needle": needle, "block": block})
    return selected


def assert_fully_inside_viewport(page: Page, selector: str) -> None:
    """Assert that a rendered control is completely reachable in the viewport."""
    box = page.locator(selector).bounding_box()
    viewport = page.viewport_size
    assert box and viewport, f"{selector} does not have a rendered box"
    assert box["x"] >= 0, f"{selector} extends past the left viewport edge: {box}"
    assert box["y"] >= 0, f"{selector} extends past the top viewport edge: {box}"
    assert box["x"] + box["width"] <= viewport["width"], (
        f"{selector} extends past the right viewport edge: {box}"
    )
    assert box["y"] + box["height"] <= viewport["height"], (
        f"{selector} extends past the bottom viewport edge: {box}"
    )


def test_discuss_scene_streams_safe_document_aware_conversation(page: Page, server: ProseviewServer):
    open_scene(page, server)
    selected = select_prose(page, "ledger")
    assert selected == "ledger"
    page.evaluate("openDiscuss(document.querySelector('#utilityTabCodex'))")
    page.wait_for_selector("#discussPanel", state="visible")
    page.wait_for_function("() => document.querySelector('#discussConnection').innerText.startsWith('Live')")
    # The agent is told which file is open, and reads it itself.
    assert "knows you are in" in page.locator("#discussSees .discuss-sees").text_content()
    assert "Selection · 1 words" in page.locator("#discussSelectionChip").inner_text()

    page.fill("#discussInput", "Explain this scene")
    page.evaluate("sendDiscussQuestion(); sendDiscussQuestion()")
    wait_for_discuss_answer(page, "<script>hostile()</script>")
    # The answer can land a moment before the strip says the turn finished.
    page.wait_for_function("() => document.querySelector('#discussPanel').innerText.includes('Answered in')")
    panel_text = page.locator("#discussPanel").inner_text()
    # The turn reports itself in the strip, in writer language, instead of
    # leaving a pile of protocol nouns below the answer it produced.
    assert "Answered in" in panel_text
    assert "Read context" in panel_text
    assert "commandExecution" not in panel_text
    page.click("#discussTurnTrailToggle")
    assert "Running printf" in page.locator("#discussTurnTrail").inner_text()
    assert "PRIVATE RAW REASONING" not in panel_text
    assert "<script>hostile()</script>" in panel_text
    assert page.locator("#discussLog script").count() == 0
    link = page.locator("#discussLog a", has_text="link")
    assert link.get_attribute("href") == "https://example.test"
    assert page.locator("#discussLog a", has_text="unsafe").count() == 0
    assert page.locator(".discuss-message.user").count() == 1

    page.evaluate("_discussEventSource.close(); setDiscussConnection('Reconnecting', ''); connectDiscussEvents()")
    page.wait_for_function("() => document.querySelector('#discussConnection').innerText.startsWith('Live')", timeout=15_000)

    conversation_id = page.evaluate("() => window._discussConversationId")
    assert page.locator("#discussSelectionChip").is_hidden()
    page.locator("#sceneModal .nav-btn").nth(1).click()
    page.wait_for_function("previous => !location.hash.includes(previous)", arg=SCENE_REL)
    next_path = page.evaluate("() => paths[curIdx]")
    # The selection cleared when the question was sent, so the composer follows the newly opened scene.
    page.wait_for_function(
        "next => document.querySelector('#discussSees .discuss-sees').textContent.includes(next)",
        arg=next_path,
    )
    assert next_path in page.locator("#discussSees .discuss-sees").text_content()
    assert page.evaluate("() => window._discussConversationId") == conversation_id
    page.wait_for_function("() => document.querySelector('#discussConnection').innerText.startsWith('Live')")

    # Escape belongs to whatever the writer is inside, not to the dock. It used
    # to close the panel and was taken away from the editor underneath, so the
    # panel now stays put.
    page.press("body", "Escape")
    page.wait_for_timeout(300)
    assert page.locator("#discussPanel").is_visible()


def test_an_expired_claude_login_says_how_to_log_in_again(page: Page, server: ProseviewServer):
    open_scene(page, server)
    page.evaluate("showDiscussAgentTab('claude')")
    page.wait_for_function(
        "window._discussAgent === 'claude'"
        " && document.querySelector('#discussConnection').innerText.startsWith('Live')"
    )
    page.fill("#discussInput", "EXPIRED_CLAUDE_LOGIN")
    page.click("#discussSend")
    notice = page.locator("#discussLog .discuss-notice.error")
    notice.wait_for()
    assert "Your Claude login has expired" in notice.inner_text()
    assert notice.locator("code").inner_text() == "claude auth login"
    assert "OAuth" not in page.locator("#discussLog").inner_text()

    page.context.grant_permissions(["clipboard-read", "clipboard-write"])
    notice.get_by_role("button", name="Copy claude auth login").click()
    assert page.evaluate("navigator.clipboard.readText()") == "claude auth login"

    # Opening Terminal is the server's job, and only on the writer's Mac; the
    # request is answered here so the test never opens one.
    if page.evaluate("hostPlatform") == "darwin":
        logins = []
        logged_in = []
        page.route("**/api/discuss/claude/login", lambda route: (
            logins.append(route.request.url),
            route.fulfill(json={"ok": True}),
        ))
        page.route("**/api/discuss/claude/login-status", lambda route: route.fulfill(
            json={"ok": True, "logged_in": bool(logged_in)}
        ))
        notice.get_by_role("button", name="Log in").click()
        page.get_by_role("button", name="Waiting for login…").wait_for()
        assert len(logins) == 1

        # The panel notices the login finishing in Terminal, and offers to
        # send the question that failed.
        logged_in.append(True)
        page.get_by_text("You’re logged in to Claude again.").wait_for()
        page.get_by_role("button", name="Ask again").click()
        page.wait_for_function(
            "() => document.querySelectorAll('#discussLog .discuss-message.user').length === 2"
        )
    else:
        assert notice.get_by_role("button", name="Log in").count() == 0


@pytest.mark.parametrize("agent", ["codex", "claude"])
def test_discuss_names_the_open_file_and_draft_follows_unless_pinned(
    page: Page, server: ProseviewServer, agent: str
):
    question_requests: list[dict] = []
    page.on(
        "request",
        lambda request: question_requests.append(request.post_data_json)
        if "/api/discuss/conversations/" in request.url and request.url.endswith("/questions")
        else None,
    )

    open_scene(page, server)
    page.evaluate("agent => showDiscussAgentTab(agent)", agent)
    page.wait_for_function(
        "agent => window._discussAgent === agent"
        " && document.querySelector('#discussConnection').innerText.startsWith('Live')",
        arg=agent,
    )

    # Like an editor extension: the open file is part of every question, and
    # there is nothing to attach.
    sees = page.locator("#discussSees .discuss-sees")
    assert SCENE_REL in sees.text_content()
    assert page.locator("#discussContext .discuss-chip-attach").count() == 0

    page.fill("#discussInput", "What makes an opening effective?")
    page.click("#discussSend")
    wait_for_discuss_idle(page)
    assert question_requests[-1]["document"] == {"kind": "scene", "path": SCENE_REL}

    # A plain typed draft follows navigation to the newly opened scene.
    page.fill("#discussInput", "Compare this opening with the next scene")
    page.locator("#sceneModal .nav-btn").nth(1).click()
    page.wait_for_function("previous => paths[curIdx] !== previous", arg=SCENE_REL)
    next_path = page.evaluate("() => paths[curIdx]")
    page.wait_for_function(
        "next => document.querySelector('#discussSees .discuss-sees').textContent.includes(next)",
        arg=next_path,
    )
    assert next_path in sees.inner_text()
    page.click("#discussSend")
    wait_for_discuss_idle(page)
    assert question_requests[-1]["document"] == {"kind": "scene", "path": next_path}
    assert question_requests[-1]["include_current_document"] is False

    # Only an attached selection or action pins the draft's origin scene.
    page.locator("#sceneModal .nav-btn").nth(0).click()
    page.wait_for_function("previous => paths[curIdx] !== previous", arg=next_path)
    page.wait_for_function(
        "target => document.querySelector('#discussSees .discuss-sees').textContent.includes(target)",
        arg=SCENE_REL,
    )
    open_selection_menu(page, "the slow algebra of yesterday's receipts")
    page.click("#selectionCodexBtn")
    page.wait_for_function(
        "() => document.querySelector('#discussConnection').innerText.startsWith('Live')"
    )
    page.fill("#discussInput", "Tighten this pinned passage")
    page.locator("#sceneModal .nav-btn").nth(1).click()
    page.wait_for_function("previous => paths[curIdx] !== previous", arg=SCENE_REL)
    assert SCENE_REL in sees.inner_text()
    page.click("#discussSend")
    wait_for_discuss_idle(page)
    assert question_requests[-1]["document"] == {"kind": "scene", "path": SCENE_REL}
    assert question_requests[-1]["include_current_document"] is True

    # After sending a free-form selection question, the selection clears
    # automatically so the composer immediately follows the open scene and
    # follow-up messages do not accidentally re-send the selection.
    assert page.locator("#discussSelectionChip").is_hidden()
    page.wait_for_function(
        "next => document.querySelector('#discussSees .discuss-sees').textContent.includes(next)",
        arg=next_path,
    )
    page.fill("#discussInput", "And this one?")
    page.click("#discussSend")
    wait_for_discuss_idle(page)
    assert question_requests[-1]["document"] == {"kind": "scene", "path": next_path}
    assert question_requests[-1]["include_current_document"] is False
    assert question_requests[-1]["selection"] == ""


@pytest.mark.parametrize("agent", ["codex", "claude"])
def test_discuss_project_conversation_and_draft_survive_scene_navigation(
    page: Page, server: ProseviewServer, agent: str
):
    question_requests: list[dict] = []

    def record_question(request) -> None:
        if "/api/discuss/conversations/" in request.url and request.url.endswith("/questions"):
            question_requests.append(request.post_data_json)

    page.on("request", record_question)
    open_scene(page, server)
    page.evaluate("agent => showDiscussAgentTab(agent)", agent)
    page.wait_for_function("() => document.querySelector('#discussConnection').innerText.startsWith('Live')")
    page.fill("#discussInput", "Remember this opening")
    page.click("#discussSend")
    wait_for_discuss_answer(page)
    wait_for_discuss_idle(page)
    page.wait_for_function("() => document.querySelectorAll('#discussLog .discuss-message').length >= 2")
    original_id = page.evaluate("() => window._discussConversationId")
    page.evaluate("() => { window._discussEventSource.__navigationTest = true; }")
    original_messages = page.locator("#discussLog .discuss-message").count()

    # A plain typed draft preserves the project conversation, live event stream,
    # and draft text across navigation while its target document follows the
    # newly opened scene (still omitting contents unless explicitly attached).
    page.fill("#discussInput", "Compare the image I was reading")
    page.locator("#sceneModal .nav-btn").nth(1).click()
    page.wait_for_function("previous => paths[curIdx] !== previous", arg=SCENE_REL)
    next_path = page.evaluate("() => paths[curIdx]")
    assert page.evaluate("() => window._discussConversationId") == original_id
    assert page.evaluate("() => window._discussEventSource.__navigationTest") is True
    assert page.locator("#discussLog .discuss-message").count() == original_messages
    assert page.input_value("#discussInput") == "Compare the image I was reading"
    page.wait_for_function("next => document.querySelector('#discussSees .discuss-sees').textContent.includes(next)", arg=next_path)
    assert next_path in page.locator("#discussSees .discuss-sees").text_content()

    page.click("#discussSend")
    page.wait_for_function(
        "count => document.querySelectorAll('#discussLog .discuss-message').length > count",
        arg=original_messages,
    )
    wait_for_discuss_idle(page)
    assert question_requests[-1]["document"] == {"kind": "scene", "path": next_path}
    assert question_requests[-1]["include_current_document"] is False

    # Navigating again and sending another turn stays in the same conversation
    # and targets the newly opened scene.
    page.locator("#sceneModal .nav-btn").nth(0).click()
    page.wait_for_function("previous => paths[curIdx] !== previous", arg=next_path)
    page.wait_for_function("target => document.querySelector('#discussSees .discuss-sees').textContent.includes(target)", arg=SCENE_REL)
    page.fill("#discussInput", "What changes in this scene?")
    page.click("#discussSend")
    wait_for_discuss_idle(page)
    assert question_requests[-1]["document"] == {"kind": "scene", "path": SCENE_REL}
    assert question_requests[-1]["include_current_document"] is False
    assert page.evaluate("() => window._discussConversationId") == original_id


@pytest.mark.parametrize("agent", ["codex", "claude"])
def test_discuss_scene_label_follows_navigation_after_preset_and_selection_clear(
    page: Page, server: ProseviewServer, agent: str
):
    question_requests: list[dict] = []
    page.on(
        "request",
        lambda request: question_requests.append(request.post_data_json)
        if "/api/discuss/conversations/" in request.url and request.url.endswith("/questions")
        else None,
    )

    open_scene(page, server)
    page.evaluate("agent => showDiscussAgentTab(agent)", agent)
    page.wait_for_function("() => document.querySelector('#discussConnection').innerText.startsWith('Live')")

    # Quick-send presets ("good, apply it") must not pin the old scene after sending.
    preset = page.locator("#discussTaskMode .discuss-preset-inline", has_text="good, apply it")
    preset.click()
    wait_for_settled_answers(page, 1)
    assert question_requests[-1]["document"] == {"kind": "scene", "path": SCENE_REL}
    assert page.evaluate(
        "agent => sessionStorage.getItem('proseview-draft:' + agent + ':include-current-document')",
        agent,
    ) is None

    page.locator("#sceneModal .nav-btn").nth(1).click()
    page.wait_for_function("previous => paths[curIdx] !== previous", arg=SCENE_REL)
    next_path = page.evaluate("() => paths[curIdx]")
    assert next_path != SCENE_REL
    page.wait_for_function(
        "next => document.querySelector('#discussSees .discuss-sees').textContent.includes(next)",
        arg=next_path,
    )
    assert SCENE_REL not in page.locator("#discussSees .discuss-sees").text_content()

    page.fill("#discussInput", "What happens in this new scene?")
    page.click("#discussSend")
    wait_for_settled_answers(page, 2)
    assert question_requests[-1]["document"] == {"kind": "scene", "path": next_path}

    # Dismissing a selection chip must also release the pinned scene.
    page.locator("#sceneModal .nav-btn").nth(0).click()
    page.wait_for_function("target => paths[curIdx] === target", arg=SCENE_REL)
    open_selection_menu(page, "the slow algebra of yesterday's receipts")
    page.click("#selectionCodexBtn")
    page.wait_for_selector("#discussSelectionChip", state="visible")
    page.locator("#discussSelectionChip button").click()
    assert page.locator("#discussSelectionChip").is_hidden()

    page.locator("#sceneModal .nav-btn").nth(1).click()
    page.wait_for_function("next => paths[curIdx] === next", arg=next_path)
    page.wait_for_function(
        "next => document.querySelector('#discussSees .discuss-sees').textContent.includes(next)",
        arg=next_path,
    )

    # Stale include-current-document without draft text is cleared on reload.
    page.evaluate(
        """([agent, stalePath]) => {
            sessionStorage.removeItem('proseview-draft:' + agent);
            sessionStorage.setItem('proseview-draft:' + agent + ':include-current-document', 'true');
            sessionStorage.setItem('proseview-draft:' + agent + ':document', JSON.stringify({kind: 'scene', path: stalePath}));
        }""",
        [agent, SCENE_REL],
    )
    page.reload(wait_until="load")
    page.wait_for_selector("#sceneProseHost .ProseMirror")
    page.evaluate("agent => showDiscussAgentTab(agent)", agent)
    page.wait_for_function(
        "next => document.querySelector('#discussSees .discuss-sees').textContent.includes(next)",
        arg=next_path,
    )
    assert SCENE_REL not in page.locator("#discussSees .discuss-sees").text_content()


@pytest.mark.parametrize("agent", ["codex", "claude"])
def test_discuss_migrates_legacy_draft_and_clearing_it_follows_the_new_scene(
    page: Page, server: ProseviewServer, agent: str
):
    legacy_key = f"proseview-draft:{agent}:scene:{SCENE_REL}"
    page.goto(server.base_url, wait_until="load")
    page.evaluate(
        "([key, value]) => sessionStorage.setItem(key, value)",
        [legacy_key, "A draft saved before project conversations"],
    )
    question_requests: list[dict] = []
    page.on(
        "request",
        lambda request: question_requests.append(request.post_data_json)
        if "/api/discuss/conversations/" in request.url and request.url.endswith("/questions")
        else None,
    )

    open_scene(page, server)
    page.evaluate("agent => showDiscussAgentTab(agent)", agent)
    page.wait_for_function("() => document.querySelector('#discussConnection').innerText.startsWith('Live')")
    assert page.input_value("#discussInput") == "A draft saved before project conversations"
    assert page.evaluate("agent => sessionStorage.getItem('proseview-draft:' + agent)", agent)
    assert page.evaluate("key => sessionStorage.getItem(key)", legacy_key) is None

    page.locator("#sceneModal .nav-btn").nth(1).click()
    page.wait_for_function("previous => !location.hash.includes(previous)", arg=SCENE_REL)
    next_path = page.evaluate("() => paths[curIdx]")
    assert page.locator("#discussContext .discuss-chip-current").count() == 0

    page.fill("#discussInput", "")
    assert next_path in page.locator("#discussSees .discuss-sees").text_content()
    page.fill("#discussInput", "Use the scene now on screen")
    page.click("#discussSend")
    wait_for_discuss_idle(page)
    assert question_requests[-1]["document"] == {"kind": "scene", "path": next_path}
    assert question_requests[-1]["include_current_document"] is False


@pytest.mark.parametrize("agent", ["codex", "claude"])
def test_discuss_recovers_multiple_legacy_document_drafts_without_reload(
    page: Page, server: ProseviewServer, agent: str
):
    page.goto(server.base_url, wait_until="load")
    next_path = page.evaluate(
        "first => paths[paths.indexOf(first) + 1]", SCENE_REL
    )
    first_key = f"proseview-draft:{agent}:scene:{SCENE_REL}"
    second_key = f"proseview-draft:{agent}:scene:{next_path}"
    page.evaluate(
        "([firstKey, secondKey]) => {"
        " sessionStorage.setItem(firstKey, 'Legacy opening draft');"
        " sessionStorage.setItem(secondKey, 'Legacy next-scene draft');"
        "}",
        [first_key, second_key],
    )
    question_requests: list[dict] = []
    page.on(
        "request",
        lambda request: question_requests.append(request.post_data_json)
        if "/api/discuss/conversations/" in request.url and request.url.endswith("/questions")
        else None,
    )

    open_scene(page, server)
    page.evaluate("agent => showDiscussAgentTab(agent)", agent)
    page.wait_for_function("() => document.querySelector('#discussConnection').innerText.startsWith('Live')")
    assert page.input_value("#discussInput") == "Legacy opening draft"
    assert page.evaluate("key => sessionStorage.getItem(key)", first_key) is None
    assert page.evaluate("key => sessionStorage.getItem(key)", second_key) == "Legacy next-scene draft"

    page.locator("#sceneModal .nav-btn").nth(1).click()
    page.wait_for_function("path => location.hash.includes(encodeURIComponent(path))", arg=next_path)
    assert page.input_value("#discussInput") == "Legacy opening draft"
    assert "saved draft for this file is waiting" in page.locator("#discussAnnouncement").inner_text().lower()

    page.fill("#discussInput", "")
    page.wait_for_function(
        "() => document.querySelector('#discussInput').value === 'Legacy next-scene draft'"
    )
    assert page.locator("#discussContext .discuss-chip-current").count() == 0
    assert page.evaluate("key => sessionStorage.getItem(key)", second_key) is None

    page.click("#discussSend")
    wait_for_discuss_idle(page)
    assert question_requests[-1]["document"] == {"kind": "scene", "path": next_path}
    assert question_requests[-1]["include_current_document"] is False


@pytest.mark.parametrize("agent", ["codex", "claude"])
def test_discuss_reopens_the_newest_saved_provider_draft(
    page: Page, server: ProseviewServer, agent: str
):
    other_agent = "claude" if agent == "codex" else "codex"
    open_scene(page, server)
    page.evaluate("agent => showDiscussAgentTab(agent)", agent)
    page.wait_for_function(
        "agent => window._discussAgent === agent"
        " && document.querySelector('#discussConnection').innerText.startsWith('Live')",
        arg=agent,
    )
    page.fill("#discussInput", "Old unsent draft")

    page.evaluate("agent => showDiscussAgentTab(agent)", other_agent)
    page.wait_for_function(
        "agent => window._discussAgent === agent"
        " && document.querySelector('#discussConnection').innerText.startsWith('Live')",
        arg=other_agent,
    )
    page.evaluate("agent => showDiscussAgentTab(agent)", agent)
    page.wait_for_function(
        "agent => window._discussAgent === agent"
        " && document.querySelector('#discussConnection').innerText.startsWith('Live')",
        arg=agent,
    )
    assert page.input_value("#discussInput") == "Old unsent draft"

    page.fill("#discussInput", "New unsent draft")
    page.click("#discussClose")
    assert page.locator("#discussPanel").is_hidden()
    page.evaluate("agent => showDiscussAgentTab(agent)", agent)
    page.wait_for_function(
        "() => document.querySelector('#discussConnection').innerText.startsWith('Live')"
    )

    assert page.input_value("#discussInput") == "New unsent draft"
    assert page.evaluate(
        "agent => sessionStorage.getItem('proseview-draft:' + agent)", agent
    ) == "New unsent draft"
    assert page.locator("#discussContext .discuss-chip-current").count() == 0
    assert SCENE_REL in page.locator("#discussSees .discuss-sees").text_content()


@pytest.mark.parametrize("agent", ["codex", "claude"])
def test_discuss_restores_an_inactive_providers_legacy_draft_on_its_source_file(
    page: Page, server: ProseviewServer, agent: str
):
    other_agent = "claude" if agent == "codex" else "codex"
    page.goto(server.base_url, wait_until="load")
    next_path = page.evaluate(
        "first => paths[paths.indexOf(first) + 1]", SCENE_REL
    )
    legacy_key = f"proseview-draft:{agent}:scene:{next_path}"
    page.evaluate(
        "key => sessionStorage.setItem(key, 'Released draft for the next scene')",
        legacy_key,
    )

    open_scene(page, server)
    page.evaluate("agent => showDiscussAgentTab(agent)", agent)
    page.wait_for_function(
        "agent => window._discussAgent === agent"
        " && document.querySelector('#discussConnection').innerText.startsWith('Live')",
        arg=agent,
    )
    assert page.input_value("#discussInput") == ""
    page.evaluate("agent => showDiscussAgentTab(agent)", other_agent)
    page.wait_for_function(
        "agent => window._discussAgent === agent"
        " && document.querySelector('#discussConnection').innerText.startsWith('Live')",
        arg=other_agent,
    )

    page.locator("#sceneModal .nav-btn").nth(1).click()
    page.wait_for_function("path => location.hash.includes(encodeURIComponent(path))", arg=next_path)
    page.evaluate("agent => showDiscussAgentTab(agent)", agent)
    page.wait_for_function(
        "agent => window._discussAgent === agent"
        " && document.querySelector('#discussConnection').innerText.startsWith('Live')",
        arg=agent,
    )

    assert page.input_value("#discussInput") == "Released draft for the next scene"
    assert page.locator("#discussContext .discuss-chip-current").count() == 0
    assert next_path in page.locator("#discussSees .discuss-sees").text_content()
    assert page.evaluate("key => sessionStorage.getItem(key)", legacy_key) is None


def test_discuss_canon_refactor_audits_then_hands_off_and_verifies_without_silent_writes(
    page: Page, server: ProseviewServer
):
    before = server.scene_path().read_bytes()
    open_scene(page, server)
    open_discuss(page)
    page.wait_for_function("() => document.querySelector('#discussConnection').innerText.startsWith('Live')")

    open_continuity_tools(page)
    trace = page.get_by_role("button", name=re.compile("Trace a canon change"))
    assert trace.is_visible()
    assert page.locator("#discussHistoryClear").is_hidden()
    page.fill("#discussInput", "Mira grew up in Chicago, not Boston.")
    trace.click()
    assert page.locator("#discussSend").inner_text() == "Scan"
    assert "Read-only scan" in page.locator("#discussTaskMode").inner_text()
    assert page.locator(".discuss-story-action").count() == 0
    assert page.locator("#discussInput").input_value() == "Mira grew up in Chicago, not Boston."

    page.get_by_role("button", name="Change action").click()
    assert page.get_by_role("button", name=re.compile("Trace a canon change")).is_hidden()
    assert page.locator("#discussSend").inner_text() == "Send"
    assert page.locator("#discussInput").input_value() == "Mira grew up in Chicago, not Boston."
    open_continuity_tools(page)
    page.get_by_role("button", name=re.compile("Trace a canon change")).click()
    assert page.locator(".discuss-story-action").count() == 0
    page.fill("#discussInput", "Rena changed the safe code this spring.")
    page.locator("#discussSend").click()

    page.wait_for_selector(".discuss-refactor-finding", state="visible")
    assert page.locator("#discussHistoryClear").inner_text() == "Clear results"
    assert page.locator("#discussHistoryClear").is_visible()
    report = page.locator(".discuss-task", has_text="Trace a canon change")
    assert "Read-only scan complete" in report.inner_text()
    assert "manuscript/ch01/01-opening.md#L18" in report.inner_text()
    assert server.scene_path().read_bytes() == before

    report.get_by_role("button", name="Mark intentional").click()
    page.get_by_role("button", name="Mark unresolved").wait_for(state="visible")
    assert server.scene_path().read_bytes() == before

    report.get_by_role("button", name="Review proposed edit").click()
    page.wait_for_selector("#aiProposalPanel", state="visible")
    assert "This sentence preserves the old safe-code history." in page.locator("#aiProposalPanel").inner_text()
    assert server.scene_path().read_bytes() == before

    page.locator("#aiProposalPanel").get_by_role("button", name=re.compile("Dismiss|Close")).click()
    page.wait_for_function(
        "() => document.querySelector('.discuss-refactor-finding')?.dataset.decision === 'dismissed'"
    )
    report.get_by_role("button", name="Review proposed edit").click()
    page.get_by_role("button", name="Use this version").wait_for(state="visible")
    page.get_by_role("button", name="Use this version").click()
    page.wait_for_function(
        "() => document.querySelector('.discuss-refactor-finding')?.dataset.decision === 'applied'"
    )
    assert server.scene_path().read_bytes() == before
    page.get_by_role("button", name="Undo").click()
    page.wait_for_function(
        "() => document.querySelector('.discuss-refactor-finding')?.dataset.decision === 'proposal'"
    )
    assert server.scene_path().read_bytes() == before
    page.get_by_role("button", name="Reject").click()
    page.wait_for_function(
        "() => document.querySelector('.discuss-refactor-finding')?.dataset.decision === 'rejected'"
    )
    report.get_by_role("button", name="Verify after edits").click()
    page.wait_for_function(
        "() => [...document.querySelectorAll('.discuss-task-heading strong')]"
        ".some(node => node.innerText === 'Verify a canon change')"
    )
    page.wait_for_function(
        "() => [...document.querySelectorAll('.discuss-task')]"
        ".some(node => node.innerText.includes('Verify a canon change') && node.innerText.includes('Read-only scan complete'))"
    )
    assert server.scene_path().read_bytes() == before


def test_discuss_canon_refactor_marks_a_proposal_resolved_only_after_scene_save(
    page: Page, server: ProseviewServer
):
    before = server.scene_path().read_bytes()
    open_scene(page, server)
    open_discuss(page)
    page.wait_for_function("() => document.querySelector('#discussConnection').innerText.startsWith('Live')")
    open_continuity_tools(page)
    page.get_by_role("button", name=re.compile("Trace a canon change")).click()
    page.fill("#discussInput", "Rena changed the safe code this spring.")
    page.locator("#discussSend").click()
    page.wait_for_selector(".discuss-refactor-finding", state="visible")
    page.get_by_role("button", name="Review proposed edit").click()
    page.get_by_role("button", name="Use this version").wait_for(state="visible")
    page.get_by_role("button", name="Use this version").click()
    page.wait_for_function(
        "() => document.querySelector('.discuss-refactor-finding')?.dataset.decision === 'applied'"
    )
    assert server.scene_path().read_bytes() == before

    page.get_by_role("button", name="Save scene").click()
    _wait_until(lambda: server.scene_path().read_bytes() != before)
    page.wait_for_function(
        "() => document.querySelector('.discuss-refactor-finding')?.dataset.decision === 'resolved'"
    )


def test_discuss_scene_continuity_starts_without_an_optional_focus(
    page: Page, server: ProseviewServer
):
    before = server.scene_path().read_bytes()
    open_scene(page, server)
    open_discuss(page)
    page.wait_for_function("() => document.querySelector('#discussConnection').innerText.startsWith('Live')")

    open_continuity_tools(page)
    page.get_by_role("button", name=re.compile("Check this scene's continuity")).click()

    assert page.get_by_text("Ready to scan this scene", exact=True).is_visible()
    assert "optional focus" in page.locator("#discussLog").inner_text().lower()
    assert page.locator("#discussInput").input_value() == ""
    page.locator("#discussSend").click()

    page.wait_for_function(
        "() => [...document.querySelectorAll('.discuss-task-status')]"
        ".some(node => ['Ready', 'Failed'].includes(node.innerText))"
    )
    report = page.locator(".discuss-task", has_text="Check this scene's continuity")
    assert "Read-only scan complete" in report.inner_text()
    assert report.locator(".discuss-refactor-finding").is_visible()
    assert server.scene_path().read_bytes() == before


def test_discuss_scene_continuity_bounds_large_repository_context(
    page: Page, server: ProseviewServer
):
    plans = server.root / "plans"
    plans.mkdir(exist_ok=True)
    for index in range(4):
        (plans / f"large-continuity-context-{index}.md").write_text(
            f"# Large continuity context {index}\n\n" + ("A configured story fact.\n" * 15_000),
            encoding="utf-8",
        )
    before = server.scene_path().read_bytes()
    open_scene(page, server)
    open_discuss(page)
    page.wait_for_function("() => document.querySelector('#discussConnection').innerText.startsWith('Live')")
    open_continuity_tools(page)
    page.get_by_role("button", name=re.compile("Check this scene's continuity")).click()
    page.locator("#discussSend").click()

    page.wait_for_function(
        "() => [...document.querySelectorAll('.discuss-task-status')]"
        ".some(node => ['Ready', 'Failed'].includes(node.innerText))"
    )
    report = page.locator(".discuss-task", has_text="Check this scene's continuity")
    assert "Read-only scan complete" in report.inner_text()
    assert report.locator(".discuss-refactor-finding").is_visible()
    assert "Codex input limit" in report.inner_text()
    assert "files were omitted" in report.inner_text()
    assert "Input exceeds the maximum length" not in page.locator("#discussPanel").inner_text()
    assert server.scene_path().read_bytes() == before


def test_discuss_scene_continuity_reports_that_a_scan_is_starting_and_recovers_on_failure(
    page: Page, server: ProseviewServer
):
    open_scene(page, server)
    open_discuss(page)
    page.wait_for_function("() => document.querySelector('#discussConnection').innerText.startsWith('Live')")
    open_continuity_tools(page)
    page.get_by_role("button", name=re.compile("Check this scene's continuity")).click()
    page.evaluate(
        """
        () => {
            window.__discussOriginalFetch = window.fetch;
            window.fetch = function(input, options) {
                if (String(input).includes('/questions')) {
                    return new Promise(function(resolve) {
                        window.__resolveDiscussQuestion = function() {
                            resolve(new Response(JSON.stringify({error: 'Continuity scan could not start.'}), {
                                status: 503,
                                headers: {'Content-Type': 'application/json'}
                            }));
                        };
                    });
                }
                return window.__discussOriginalFetch(input, options);
            };
        }
        """
    )

    page.locator("#discussSend").click()

    assert page.get_by_text("Starting continuity scan…", exact=True).is_visible()
    assert page.locator("#discussSend").is_disabled()
    assert page.locator("#discussSend").inner_text() == "Starting…"
    page.evaluate(
        """
        () => {
            window.fetch = window.__discussOriginalFetch;
            window.__resolveDiscussQuestion();
        }
        """
    )
    page.wait_for_function(
        "() => !document.getElementById('discussSend').disabled "
        "&& document.getElementById('discussSend').innerText === 'Scan'"
    )
    assert page.get_by_text("Ready to scan this scene", exact=True).is_visible()
    assert page.get_by_text("Continuity scan could not start.", exact=True).is_visible()


def test_discuss_send_times_out_and_recovers_from_a_stalled_request(
    page: Page, server: ProseviewServer
):
    open_scene(page, server)
    open_discuss(page)
    page.wait_for_function("() => document.querySelector('#discussConnection').innerText.startsWith('Live')")
    page.fill("#discussInput", "Why is the opening quiet?")
    # Long enough to see "Sending…" before it times out: at 100ms a busy
    # machine (a parallel run) could time out before the first check ran.
    page.evaluate(
        """
        () => {
            window._discussRequestTimeoutMs = 1000;
            window.__discussOriginalFetch = window.fetch;
            window.fetch = function(input, options) {
                if (!String(input).includes('/questions')) {
                    return window.__discussOriginalFetch(input, options);
                }
                return new Promise(function(_resolve, reject) {
                    options.signal.addEventListener('abort', function() {
                        reject(new DOMException('The operation was aborted.', 'AbortError'));
                    }, {once: true});
                });
            };
        }
        """
    )

    page.locator("#discussSend").click()

    expect(page.locator("#discussSend")).to_be_disabled()
    expect(page.locator("#discussSend")).to_have_text("Sending…")
    assert page.locator("#discussSend").evaluate("node => getComputedStyle(node).cursor") != "wait"
    page.wait_for_function(
        "() => !document.getElementById('discussSend').disabled "
        "&& document.getElementById('discussSend').innerText === 'Send'",
        timeout=5_000,
    )
    assert page.get_by_text(
        "Request timed out. Check the connection and try again.", exact=True
    ).is_visible()
    assert page.locator("#discussInput").input_value() == "Why is the opening quiet?"


def test_discuss_open_times_out_with_an_operable_retry(
    page: Page, server: ProseviewServer
):
    open_scene(page, server)
    page.evaluate(
        """
        () => {
            window._discussRequestTimeoutMs = 100;
            window.__discussOriginalFetch = window.fetch;
            window.__stallDiscussOpen = true;
            window.fetch = function(input, options) {
                if (!window.__stallDiscussOpen || !String(input).includes('/conversations/open')) {
                    return window.__discussOriginalFetch(input, options);
                }
                window.__stallDiscussOpen = false;
                return new Promise(function(_resolve, reject) {
                    options.signal.addEventListener('abort', function() {
                        reject(new DOMException('The operation was aborted.', 'AbortError'));
                    }, {once: true});
                });
            };
        }
        """
    )

    open_discuss(page)

    page.wait_for_function(
        "() => !document.getElementById('discussSend').disabled "
        "&& document.getElementById('discussSend').innerText === 'Try again'",
        timeout=2_000,
    )
    assert page.locator("#discussConnection").inner_text().startswith("Unavailable")
    assert page.get_by_text(
        "Request timed out. Check the connection and try again.", exact=True
    ).is_visible()

    # Restore a realistic budget before retrying. The 100ms above exists to
    # force the *first* request to time out; leaving it in place also caps the
    # retry at 100ms, so whether this test passed depended on how warm the
    # machine was -- it passed inside a full run and failed run alone.
    page.evaluate("() => { window._discussRequestTimeoutMs = 30000; }")

    page.locator("#discussSend").click()
    page.wait_for_function("() => document.querySelector('#discussConnection').innerText.startsWith('Live')")
    assert page.locator("#discussSend").inner_text() == "Send"
    # Working again, and waiting only for something to send.
    assert not page.evaluate("document.getElementById('discussSend').disabled")
    page.fill("#discussInput", "Back again?")
    assert not page.locator("#discussSend").is_disabled()


def test_mutation_restart_toast_keeps_a_reload_action_visible(
    page: Page, server: ProseviewServer
):
    open_scene(page, server)
    page.evaluate("sidebarShowToast('Proseview was restarted. Reload the page to continue.', true)")
    banner = page.locator("#assetReloadBanner")
    assert banner.is_visible()
    assert banner.get_by_role("button", name="Reload", exact=True).is_visible()
    page.evaluate("sidebarShowToast('Another notification')")
    assert banner.is_visible()
    assert page.locator("#sidebarFileToast").inner_text() == "Another notification"


def test_discuss_detects_a_server_restart_and_recovers_by_reload(
    page: Page, server: ProseviewServer
):
    open_scene(page, server)
    open_discuss(page)
    page.wait_for_function("() => document.querySelector('#discussConnection').innerText.startsWith('Live')")
    draft = "What do you think about this scene?"
    page.fill("#discussInput", draft)
    page.evaluate("async () => { await loadDiscussSkillList(); }")

    server.restart()

    page.wait_for_function(
        "() => document.getElementById('discussConnection').innerText.startsWith('Reload required')",
        timeout=15_000,
    )
    assert page.get_by_text(
        "Proseview restarted. Reload this page to reconnect.", exact=True
    ).is_visible()
    assert page.locator("#discussSend").is_disabled()
    assert page.locator("#discussInput").input_value() == draft

    page.get_by_role("button", name="Reload page").click()
    page.wait_for_function("() => !!window._PM")
    page.wait_for_selector("#sceneModal", state="visible")
    open_discuss(page)
    page.wait_for_function("() => document.querySelector('#discussConnection').innerText.startsWith('Live')")
    assert page.locator("#discussInput").input_value() == draft


def test_stale_tabs_release_event_streams_after_restart_and_do_not_starve_new_requests(
    page: Page, server: ProseviewServer
):
    stale_pages = [page]
    current = None
    try:
        _track_event_sources(page)
        open_dashboard(page, server)
        for _ in range(3):
            stale = page.context.new_page()
            _install_esm_cache(stale)
            _track_event_sources(stale)
            open_dashboard(stale, server)
            stale_pages.append(stale)

        for stale in stale_pages:
            stale.wait_for_function(
                """() => window.__trackedEventSources.some(source =>
                    new URL(source.url).pathname === '/events'
                    && source.readyState === EventSource.OPEN
                    && source.__openCount === 1
                )"""
            )

        previous_token = page.evaluate("pageSessionToken")
        stale_urls = []
        for stale in stale_pages:
            stale_urls.append(stale.evaluate(
                """() => {
                    const source = window.__trackedEventSources.find(candidate =>
                        new URL(candidate.url).pathname === '/events'
                    );
                    source.close();
                    return source.url;
                }"""
            ))
        server.restart()
        assert server.session_token != previous_token

        for stale, stale_url in zip(stale_pages, stale_urls, strict=True):
            stale.evaluate(
                """url => {
                    window.__forcedStaleEventSource = new EventSource(url);
                }""",
                stale_url,
            )
            stale.wait_for_function(
                "() => window.__forcedStaleEventSource.readyState !== EventSource.CONNECTING",
                timeout=15_000,
            )
            assert stale.evaluate(
                "window.__forcedStaleEventSource.readyState === EventSource.CLOSED"
            )

        current = page.context.new_page()
        _install_esm_cache(current)
        open_scene(current, server)
        open_discuss(current)
        current.wait_for_function(
            "() => document.querySelector('#discussConnection').innerText.startsWith('Live')"
        )
        current.evaluate("window._discussRequestTimeoutMs = 750")

        current.click("#discussNewConversation")
        current.click("#discussNewConversationConfirm")
        current.wait_for_selector("#discussNewConversationDialog", state="hidden", timeout=3_000)

        current.fill("#discussInput", "Can a fresh tab still reach Codex?")
        current.press("#discussInput", "Enter")
        wait_for_discuss_answer(current)
        assert current.locator(".discuss-local-error").count() == 0
    finally:
        if current is not None:
            current.close()
        for stale in stale_pages[1:]:
            stale.close()
        if not page.is_closed():
            page.goto("about:blank")


def test_discuss_repository_action_selected_state_reflows_at_dark_200_percent_zoom(
    page: Page, server: ProseviewServer
):
    page.set_viewport_size({"width": 1024, "height": 768})
    open_scene(page, server)
    open_scene_appearance(page)
    page.select_option("#modalThemeSelect", "dark")
    open_discuss(page)
    page.wait_for_function("() => document.querySelector('#discussConnection').innerText.startsWith('Live')")
    page.evaluate("document.body.style.zoom = '2'")

    open_continuity_tools(page)
    trace = page.get_by_role("button", name=re.compile("Trace a canon change"))
    trace.click()

    assert page.locator(".discuss-story-action").count() == 0
    change_action = page.get_by_role("button", name="Change action")
    assert change_action.is_visible()
    assert page.locator("#discussSend").inner_text() == "Scan"
    assert page.evaluate("chatInputHasFocus(document.getElementById('discussInput'))")
    assert_fully_inside_viewport(page, "#discussTaskMode")
    assert_fully_inside_viewport(page, "#discussInput")
    assert_fully_inside_viewport(page, "#discussSend")
    change_action.focus()
    assert change_action.evaluate("button => document.activeElement === button")
    change_action.press("Enter")
    assert page.get_by_role("button", name=re.compile("Trace a canon change")).is_hidden()
    assert page.evaluate("chatInputHasFocus(document.getElementById('discussInput'))")


def test_discuss_decodes_restored_assistant_prose_after_server_restart(
    page: Page, server: ProseviewServer
):
    open_scene(page, server)
    page.evaluate("openDiscuss(document.querySelector('#utilityTabCodex'))")
    page.wait_for_function("() => document.querySelector('#discussConnection').innerText.startsWith('Live')")
    page.fill("#discussInput", "Describe Patel's setting")
    page.press("#discussInput", "Enter")
    wait_for_discuss_answer(page, "Patel's note")

    server.restart()
    page.context.new_cdp_session(page).send("Network.setCacheDisabled", {"cacheDisabled": True})
    page.goto("about:blank")
    open_scene(page, server)
    page.evaluate("openDiscuss(document.querySelector('#utilityTabCodex'))")
    page.wait_for_function("() => document.querySelector('#discussConnection').innerText.startsWith('Live')")
    wait_for_discuss_answer(page, "Patel's note")

    assistant = page.locator(".discuss-message.assistant")
    assert "Patel's note" in assistant.inner_text()
    assert "&#39;" not in assistant.inner_text()
    assert assistant.locator("code").inner_text() == "&amp;"
    assert assistant.locator("script").count() == 0
    assert assistant.locator("a", has_text="link").get_attribute("href") == "https://example.test"
    assert assistant.locator("a", has_text="unsafe").count() == 0


def test_discuss_repository_links_open_inside_prosview_and_target_source_line(
    page: Page, server: ProseviewServer
):
    open_scene(page, server)
    page.evaluate("openDiscuss(document.querySelector('#utilityTabCodex'))")
    page.wait_for_function("() => document.querySelector('#discussConnection').innerText.startsWith('Live')")
    page.fill("#discussInput", "SHOW_FILE_LINKS")
    page.press("#discussInput", "Enter")
    wait_for_discuss_answer(page, "current scene")

    assistant = page.locator(".discuss-message.assistant").last
    current = assistant.get_by_role("link", name="current scene")
    assert current.get_attribute("href").endswith("#/scene/ch01%2F01-opening.md")
    assert current.get_attribute("target") is None
    assert current.get_attribute("title") == "Open in Prosview at line 18"
    assert assistant.get_by_role("link", name="another scene").get_attribute("href").endswith(
        "#/scene/ch01%2F02-walk.md"
    )
    assert assistant.get_by_role("link", name="repository file").get_attribute("href").endswith(
        "#/file/scripts%2Fcheck_continuity.py"
    )
    assert assistant.locator("a", has_text="outside repository").count() == 0
    assert assistant.locator("a", has_text="unsafe").count() == 0
    external = assistant.get_by_role("link", name="external")
    assert external.get_attribute("href") == "https://example.test/reference"
    assert external.get_attribute("target") == "_blank"

    current.click()
    assert page.evaluate("decodeURIComponent(location.hash)") == f"#/scene/{SCENE_REL}"
    target = page.locator("#sceneProseHost .para-flash")
    target.wait_for(state="visible")
    assert target.get_attribute("data-line") == "18"

    assistant.get_by_role("link", name="repository file").click()
    page.wait_for_function(
        "() => document.getElementById('filePreviewTitle').innerText === 'scripts/check_continuity.py'"
    )
    assert page.evaluate("decodeURIComponent(location.hash)") == "#/file/scripts/check_continuity.py"


def test_discuss_line_range_links_and_plain_citations_highlight_all_blocks_in_range(
    page: Page, server: ProseviewServer
):
    open_scene(page, server)
    page.evaluate("openDiscuss(document.querySelector('#utilityTabCodex'))")
    page.wait_for_function("() => document.querySelector('#discussConnection').innerText.startsWith('Live')")
    page.fill("#discussInput", "SHOW_RANGE_LINKS")
    page.press("#discussInput", "Enter")
    wait_for_discuss_answer(page, "lines 18–20")

    assistant = page.locator(".discuss-message.assistant").last

    range_link = assistant.get_by_role("link", name="lines 18–20", exact=True)
    assert range_link.get_attribute("title") == "Open in Prosview at lines 18–20"
    assert range_link.get_attribute("data-prosview-line") == "18"
    assert range_link.get_attribute("data-prosview-end-line") == "20"
    assert "discuss-line-ref" in (range_link.get_attribute("class") or "")

    # One link style in chats: a line link looks like any other link (thin
    # underline, no boxed pill), and clicking does not leave an active outline
    link_style = page.evaluate(
        "el => { const s = window.getComputedStyle(el); return [s.textDecorationLine, s.backgroundColor, s.borderTopWidth]; }",
        range_link.element_handle(),
    )
    assert link_style == ["underline", "rgba(0, 0, 0, 0)", "0px"]

    range_link.click()
    page.wait_for_function(
        "() => document.querySelectorAll('#sceneProseHost .para-flash').length === 2 && document.querySelector('#sceneProseHost [data-line=\"18\"].para-flash')"
    )
    flashed = page.evaluate(
        "() => Array.from(document.querySelectorAll('#sceneProseHost .para-flash')).map(el => el.getAttribute('data-line'))"
    )
    assert flashed == ["18", "20"]

    hash_link = assistant.get_by_role("link", name="hash range")
    assert hash_link.get_attribute("title") == "Open in Prosview at lines 20–22"
    hash_link.click()
    page.wait_for_function(
        "() => document.querySelectorAll('#sceneProseHost .para-flash').length === 2 && document.querySelector('#sceneProseHost [data-line=\"22\"].para-flash')"
    )
    flashed = page.evaluate(
        "() => Array.from(document.querySelectorAll('#sceneProseHost .para-flash')).map(el => el.getAttribute('data-line'))"
    )
    assert flashed == ["20", "22"]

    single_hash_link = assistant.get_by_role("link", name="lines 18–20 single hash")
    assert single_hash_link.get_attribute("title") == "Open in Prosview at lines 18–20"
    assert single_hash_link.get_attribute("data-prosview-line") == "18"
    assert single_hash_link.get_attribute("data-prosview-end-line") == "20"
    single_hash_link.click()
    page.wait_for_function(
        "() => document.querySelectorAll('#sceneProseHost .para-flash').length === 2 && document.querySelector('#sceneProseHost [data-line=\"18\"].para-flash')"
    )
    flashed = page.evaluate(
        "() => Array.from(document.querySelectorAll('#sceneProseHost .para-flash')).map(el => el.getAttribute('data-line'))"
    )
    assert flashed == ["18", "20"]

    plain_link = assistant.get_by_role("link", name="lines 24–26")
    assert plain_link.get_attribute("data-prosview-line") == "24"
    assert plain_link.get_attribute("data-prosview-end-line") == "26"
    plain_link.click()
    page.wait_for_function(
        "() => document.querySelectorAll('#sceneProseHost .para-flash').length === 2 && document.querySelector('#sceneProseHost [data-line=\"24\"].para-flash')"
    )
    flashed = page.evaluate(
        "() => Array.from(document.querySelectorAll('#sceneProseHost .para-flash')).map(el => el.getAttribute('data-line'))"
    )
    assert flashed == ["24", "26"]

    # Clicking again re-triggers the flash immediately without getting stuck
    plain_link.click()
    page.wait_for_function(
        "() => document.querySelectorAll('#sceneProseHost .para-flash').length === 2 && document.querySelector('#sceneProseHost [data-line=\"24\"].para-flash')"
    )
    flashed = page.evaluate(
        "() => Array.from(document.querySelectorAll('#sceneProseHost .para-flash')).map(el => el.getAttribute('data-line'))"
    )
    assert flashed == ["24", "26"]

    # Toggle gutter line numbers and verify flash highlights gutter
    page.evaluate("if (!_lineNumbersOn) toggleLineNumbers()")
    assert page.evaluate("() => document.querySelector('.modal-content').classList.contains('line-numbers')")
    plain_link.click()
    page.wait_for_function(
        "() => document.querySelector('#sceneProseHost [data-line=\"24\"].para-flash')"
    )
    weight = page.evaluate(
        "() => window.getComputedStyle(document.querySelector('#sceneProseHost [data-line=\"24\"].para-flash'), '::before').fontWeight"
    )
    assert weight in ("600", "bold")


def test_discuss_click_quote_scrolls_and_highlights_scene_text(
    page: Page, server: ProseviewServer
):
    open_scene(page, server)
    page.evaluate("openDiscuss(document.querySelector('#utilityTabCodex'))")
    page.wait_for_function("() => document.querySelector('#discussConnection').innerText.startsWith('Live')")
    page.fill("#discussInput", "SHOW_QUOTE_LINKS")
    page.press("#discussInput", "Enter")
    wait_for_discuss_answer(page, "Option B is at")
    page.wait_for_function(
        "() => document.querySelectorAll('.discuss-message.assistant blockquote.discuss-clickable-quote').length >= 2"
    )

    assistant = page.locator(".discuss-message.assistant").last
    quotes = assistant.locator("blockquote.discuss-clickable-quote")
    assert quotes.count() == 2

    # First quote is linked to lines 20-22
    first_quote = quotes.first
    assert "Click to jump to" in (first_quote.get_attribute("title") or "")
    assert first_quote.get_attribute("data-target-line") == "20"
    assert first_quote.get_attribute("data-target-end-line") == "22"
    assert first_quote.locator(".discuss-quote-line-tag").inner_text() == "lines 20–22"

    first_quote.click()
    page.wait_for_function(
        "() => document.querySelectorAll('#sceneProseHost .para-flash').length >= 1 && document.querySelector('#sceneProseHost [data-line=\"20\"].para-flash')"
    )
    flashed = page.evaluate(
        "() => Array.from(document.querySelectorAll('#sceneProseHost .para-flash')).map(el => el.getAttribute('data-line'))"
    )
    assert "20" in flashed

    # Check that text highlight was created (either CSS highlight or selection)
    has_highlight = page.evaluate(
        """() => {
            const hasCssHl = typeof CSS !== 'undefined' && CSS.highlights && (
                CSS.highlights.has('proseview-pinned-selection') || CSS.highlights.has('proseview-quote-jump')
            );
            const sel = window.getSelection ? window.getSelection().toString().trim() : '';
            return hasCssHl || sel.length > 0;
        }"""
    )
    assert has_highlight

    # Copy button click should copy and stop propagation without error
    # Replies also carry "Fork from here", drawn in the same style.
    copy_btn = assistant.locator(".md-copy-btn:not(.discuss-message-extra)").first
    copy_btn.click()
    page.wait_for_function(
        "() => document.querySelector('.md-copy-btn.is-copied')"
    )

    # Second quote is unlinked; content matching should find line 26 in the scene
    second_quote = quotes.nth(1)
    assert second_quote.locator(".discuss-quote-line-tag").inner_text() == "line 26"
    second_quote.click()
    page.wait_for_function(
        "() => document.querySelector('#sceneProseHost [data-line=\"26\"].para-flash')"
    )
    flashed_second = page.evaluate(
        "() => Array.from(document.querySelectorAll('#sceneProseHost .para-flash')).map(el => el.getAttribute('data-line'))"
    )
    assert "26" in flashed_second

    # User message quoting line 22
    page.fill("#discussInput", "Consider this line\n\nSelected passage:\n> \"It is not the safe,\" Rena said.")
    page.press("#discussInput", "Enter")
    page.wait_for_selector(".discuss-message.user blockquote.discuss-clickable-quote")

    user_quote = page.locator(".discuss-message.user blockquote.discuss-clickable-quote").last
    assert user_quote.locator(".discuss-quote-line-tag").inner_text() == "line 22"
    user_quote.click()
    page.wait_for_function(
        "() => document.querySelector('#sceneProseHost [data-line=\"22\"].para-flash')"
    )
    flashed_user = page.evaluate(
        "() => Array.from(document.querySelectorAll('#sceneProseHost .para-flash')).map(el => el.getAttribute('data-line'))"
    )
    assert "22" in flashed_user


def test_discuss_click_quote_navigates_to_other_files_and_highlights(
    page: Page, server: ProseviewServer
):
    open_scene(page, server)
    page.evaluate("openDiscuss(document.querySelector('#utilityTabCodex'))")
    page.wait_for_function("() => document.querySelector('#discussConnection').innerText.startsWith('Live')")
    page.fill("#discussInput", "SHOW_CROSS_FILE_QUOTES")
    page.press("#discussInput", "Enter")
    wait_for_discuss_answer(page, "Compare with")
    page.wait_for_function(
        "() => document.querySelectorAll('.discuss-message.assistant blockquote.discuss-clickable-quote').length >= 2"
    )

    assistant = page.locator(".discuss-message.assistant").last
    quotes = assistant.locator("blockquote.discuss-clickable-quote")
    assert quotes.count() == 2

    # Active selection outside the blockquote (in scene prose) must not block quote navigation
    page.evaluate("""() => {
        const p = document.querySelector('#sceneProseHost .ProseMirror [data-line="22"]');
        if (p && p.firstChild) {
            const r = document.createRange();
            r.selectNodeContents(p);
            const sel = window.getSelection();
            sel.removeAllRanges();
            sel.addRange(r);
        }
    }""")
    assert page.evaluate("() => !window.getSelection().isCollapsed")

    # First quote points to another scene (ch01/02-walk.md line 19)
    walk_quote = quotes.first
    assert walk_quote.get_attribute("data-target-kind") == "scene"
    assert walk_quote.get_attribute("data-target-path") == "ch01/02-walk.md"
    assert "ch01/02-walk.md" in walk_quote.locator(".discuss-quote-line-tag").inner_text()
    walk_quote.click()
    page.wait_for_function(
        "() => decodeURIComponent(location.hash) === '#/scene/ch01/02-walk.md' && document.querySelector('#sceneProseHost [data-line=\"19\"].para-flash')"
    )

    # Second quote points to a non-scene repository file (plans/structure-notes.md)
    notes_quote = quotes.nth(1)
    assert notes_quote.get_attribute("data-target-kind") == "file"
    assert notes_quote.get_attribute("data-target-path") == "plans/structure-notes.md"
    assert "plans/structure-notes.md" in notes_quote.locator(".discuss-quote-line-tag").inner_text()
    notes_quote.click()
    page.wait_for_function(
        "() => document.documentElement.dataset.view === 'file' && document.getElementById('filePreviewTitle').innerText === 'plans/structure-notes.md' && document.querySelector('#filePreviewBody .para-flash')"
    )
    assert "Prose after the rule." in page.locator("#filePreviewBody .para-flash").inner_text()


def test_discuss_repository_link_preserves_unsaved_scene_edits(
    page: Page, server: ProseviewServer
):
    open_scene(page, server)
    page.evaluate("openDiscuss(document.querySelector('#utilityTabCodex'))")
    page.wait_for_function("() => document.querySelector('#discussConnection').innerText.startsWith('Live')")
    page.fill("#discussInput", "SHOW_FILE_LINKS")
    page.press("#discussInput", "Enter")
    wait_for_discuss_answer(page, "another scene")

    page.click("#sceneEditBtn")
    page.evaluate(
        """() => {
            _pmView.dispatch(_pmView.state.tr.insertText('Unsaved local note. ', 1));
            setPmDirty(true);
        }"""
    )
    page.locator(".discuss-message.assistant").last.get_by_role("link", name="another scene").click()

    assert page.evaluate("decodeURIComponent(location.hash)") == f"#/scene/{SCENE_REL}"
    assert "Unsaved local note." in _editor_text(page)
    assert "Save or cancel your scene edits before opening another file." in page.locator("#discussLog").inner_text()


def test_discuss_context_picker_attaches_only_the_files_the_writer_selects(
    page: Page,
    server: ProseviewServer,
    fake_home: Path,
):
    open_scene(page, server)
    page.evaluate("openDiscuss(document.querySelector('#utilityTabCodex'))")
    page.wait_for_function("() => document.querySelector('#discussConnection').innerText.startsWith('Live')")

    context_button = page.locator("#discussContextButton")
    assert context_button.get_attribute("aria-label") == "Add files and more"
    assert "+ Context" not in page.locator("#discussComposerArea").inner_text()
    assert page.locator("#discussContext .discuss-chip-current").count() == 0
    assert SCENE_REL in page.locator("#discussSees .discuss-sees").text_content()
    page.locator("#discussInput").press("@")
    page.wait_for_selector("#discussContextPicker", state="visible")
    assert page.locator("#discussContextOptions").get_attribute("role") == "listbox"
    assert not page.locator("#discussContextPicker").evaluate("node => node.matches(':modal')")
    assert context_button.get_attribute("aria-expanded") == "true"
    page.locator("#discussInput").press("Escape")
    page.wait_for_selector("#discussContextPicker", state="hidden")
    assert context_button.get_attribute("aria-expanded") == "false"
    assert page.locator("#discussPanel").is_visible()

    page.fill("#discussInput", "Compare ")
    page.locator("#discussInput").press_sequentially("@02-walk")
    page.wait_for_selector("#discussContextPicker", state="visible")
    assert "manuscript/ch01/02-walk.md" in page.locator("#discussContextOptions").inner_text()
    page.locator("#discussInput").press("Enter")
    page.wait_for_selector("#discussContextPicker", state="hidden")
    # The mention stays in the question, as the Codex and Claude extensions write it.
    assert page.locator("#discussInput").input_value() == "Compare @manuscript/ch01/02-walk.md "
    page.locator("#discussInput").press_sequentially("with @check_continuity")
    page.wait_for_selector("#discussContextPicker", state="visible")
    assert "scripts/check_continuity.py" in page.locator("#discussContextOptions").inner_text()
    page.locator("#discussInput").press("Enter")
    page.locator("#discussInput").press_sequentially("BROWSER MENTION SENTINEL")
    question = "Compare @manuscript/ch01/02-walk.md with @scripts/check_continuity.py BROWSER MENTION SENTINEL"
    assert page.locator("#discussInput").input_value() == question
    page.locator("#discussSend").click()
    wait_for_discuss_answer(page, "<script>hostile()</script>")

    records = [json.loads(line) for line in (fake_home / "fake-codex-received.jsonl").read_text(encoding="utf-8").splitlines()]
    prompt = next(
        record["params"]["input"][0]["text"]
        for record in reversed(records)
        if question in json.dumps(record)
    )
    # Paths, not contents: the agent opens what it needs.
    assert "Opening Ledger" not in prompt
    assert "Mentioned: manuscript/ch01/02-walk.md, scripts/check_continuity.py" in prompt
    assert "def check_continuity" not in prompt
    assert question in prompt


def test_discuss_approval_and_file_navigation(page: Page, server: ProseviewServer):
    page.goto(f"{server.base_url}#/file/plans/book-plan.md", wait_until="load")
    page.wait_for_function("() => !!window._PM")
    page.wait_for_selector("#file-preview-panel", state="visible")
    open_discuss(page)
    page.wait_for_function("() => document.querySelector('#discussConnection').innerText.startsWith('Live')")
    assert page.locator("#discussContext .discuss-chip-current").count() == 0
    assert 'plans/book-plan.md' in page.locator("#discussSees .discuss-sees").text_content()

    page.get_by_role("button", name="Add files and more").click()
    page.wait_for_selector("#discussContextPicker", state="visible")
    page.locator("#discussInput").press_sequentially("plans")
    page.locator("#discussContextOptions [data-path='plans']").click()
    assert page.locator("#discussInput").input_value().startswith("@plans ")

    page.fill("#discussInput", "REQUEST_APPROVAL")
    page.press("#discussInput", "Enter")
    page.wait_for_selector(".discuss-approval button", state="visible")
    assert page.evaluate("document.activeElement === document.querySelector('.discuss-approval button')")
    page.keyboard.press("Enter")
    wait_for_discuss_answer(page, "Approval resolved")
    # A decision you already made is a settled line in the turn's trail, not a
    # card still wearing the amber "needs you" treatment.
    assert page.locator(".discuss-approval").count() == 0
    page.click("#discussTurnTrailToggle")
    assert "You allowed a command" in page.locator("#discussTurnTrail").inner_text()

    page.fill("#discussInput", "REQUEST_APPROVAL again")
    page.press("#discussInput", "Enter")
    page.locator(".discuss-approval button", has_text="Decline").wait_for(state="visible")
    page.locator(".discuss-approval button", has_text="Decline").click()
    page.wait_for_function("() => document.querySelector('#discussLog').innerText.includes('Approval resolved: decline')")


def test_typing_into_a_running_command_is_asked_as_input(page: Page, server: ProseviewServer):
    """Codex asks before it types into a command it has already started.

    Its request reads ``write_stdin --session-id 3 'yes'``. The card has to say
    what that means -- this input, to this command -- and offer only the two
    answers Codex accepts.
    """
    open_scene(page, server)
    open_discuss(page)
    page.wait_for_function("() => document.querySelector('#discussConnection').innerText.startsWith('Live')")
    page.fill("#discussInput", "REQUEST_STDIN")
    page.press("#discussInput", "Enter")

    card = page.locator(".discuss-approval").filter(has_text="Input:")
    card.wait_for(state="visible")
    assert page.locator("#discussTurnDoing").inner_text() == "Wants to type into a running command"
    text = card.inner_text()
    assert "Input: yes" in text
    assert "Running: printf inspect" in text
    assert "write_stdin" not in text
    assert [button.inner_text() for button in card.get_by_role("button").all()] == ["Accept once", "Cancel"]

    card.get_by_role("button", name="Accept once").click()
    wait_for_discuss_answer(page, "Approval resolved")
    page.click("#discussTurnTrailToggle")
    assert "You allowed input to a running command" in page.locator("#discussTurnTrail").inner_text()


def test_discuss_responsive_dark_zoom_and_keyboard_flow(page: Page, server: ProseviewServer):
    page.set_viewport_size({"width": 1400, "height": 1000})
    open_scene(page, server)
    # The toolbar button opens the dock from the keyboard; the tab row then
    # takes you to Codex, also from the keyboard. The tabs live inside the dock,
    # so the toolbar button is the only one that can open it.
    page.locator("#sceneModal .scene-toolbar-button.discuss-open-btn").focus()
    page.keyboard.press("Enter")
    page.wait_for_selector("#discussPanel", state="visible")
    page.locator("#utilityTabCodex").focus()
    page.keyboard.press("Enter")
    page.wait_for_function("() => document.querySelector('#discussConnection').innerText.startsWith('Live')")
    box = page.locator("#discussPanel").bounding_box()
    assert box and box["x"] + box["width"] <= 1401

    open_scene_appearance(page)
    page.select_option("#modalThemeSelect", "dark")
    page.set_viewport_size({"width": 1024, "height": 768})
    page.evaluate("document.body.style.zoom = '2'")
    page.wait_for_timeout(100)
    box = page.locator("#discussPanel").bounding_box()
    assert box and box["x"] >= 0 and box["width"] <= 1024
    assert page.locator("#discussInput").is_visible()
    assert page.evaluate("document.documentElement.dataset.theme") == "dark"
    page.locator("#discussInput").press("@")
    page.wait_for_selector("#discussContextPicker", state="visible")
    menu_box = page.locator("#discussContextPicker").bounding_box()
    assert menu_box
    assert menu_box["x"] >= 0 and menu_box["x"] + menu_box["width"] <= 1024
    assert menu_box["y"] >= 0 and menu_box["y"] + menu_box["height"] <= 768
    page.locator("#discussInput").press("Escape")
    assert page.locator("#discussPanel").is_visible()

    page.evaluate("document.body.style.zoom = '1'")
    page.set_viewport_size({"width": 390, "height": 844})
    page.wait_for_timeout(100)
    phone_box = page.locator("#discussPanel").bounding_box()
    assert phone_box and phone_box["x"] == 0 and phone_box["width"] <= 390
    page.fill("#discussInput", "")
    page.get_by_role("button", name="Add files and more").click()
    page.wait_for_selector("#discussContextPicker", state="visible")
    phone_menu_box = page.locator("#discussContextPicker").bounding_box()
    assert phone_menu_box and phone_menu_box["x"] >= 0 and phone_menu_box["x"] + phone_menu_box["width"] <= 390
    page.locator("#discussInput").press("Escape")

    # Escape closes the context picker and stops there. It no longer closes the
    # dock, so a writer who dismisses the picker keeps the conversation they
    # were in, and the key stays available to the editor underneath.
    page.keyboard.press("Escape")
    page.wait_for_timeout(300)
    assert page.locator("#discussPanel").is_visible()
    assert page.locator("#discussContextPicker").is_hidden()


def test_the_turn_strip_reports_work_a_stop_and_an_answer(page: Page, server: ProseviewServer):
    """The panel can be asked "is it still working?" and answer it.

    Before this, a running turn and a finished one looked identical: the only
    difference was a Stop button in a row of other buttons.
    """
    open_scene(page, server)
    open_discuss(page)
    page.wait_for_function("() => document.querySelector('#discussConnection').innerText.startsWith('Live')")

    page.fill("#discussInput", "HOLD_FOR_STOP")
    page.press("#discussInput", "Enter")
    page.wait_for_selector("#discussTurnStatus[data-state='working']")
    assert "Codex is working" in page.locator("#discussTurnState").inner_text()
    # The clock is the difference between "thinking" and "wedged".
    page.wait_for_function(r"() => /^\d+:\d\d$/.test(document.querySelector('#discussTurnClock').innerText)")
    # The tab carries the same state for anyone not looking at the panel.
    assert page.locator("#utilityTabCodex.utility-tab-busy").count() == 1

    page.click("#discussStop")
    page.wait_for_selector("#discussTurnStatus[data-state='failed']")
    assert "Stopped after" in page.locator("#discussTurnState").inner_text()

    page.fill("#discussInput", "Explain this scene")
    page.press("#discussInput", "Enter")
    wait_for_discuss_answer(page, "Fake answer")
    page.wait_for_selector("#discussTurnStatus[data-state='done']")
    assert "Answered in" in page.locator("#discussTurnState").inner_text()
    assert page.locator("#utilityTabCodex.utility-tab-busy").count() == 0


def test_the_dock_offers_the_scene_before_the_repository(page: Page, server: ProseviewServer):
    """Opening the dock on a scene should offer something about that scene.

    The passes writers repeat were reachable only after selecting prose, so the
    empty state led with two repository scans, one of which will not run until
    you type a paragraph describing a canon change.
    """
    open_scene(page, server)
    open_discuss(page)
    page.wait_for_function("() => document.querySelector('#discussConnection').innerText.startsWith('Live')")
    page.wait_for_selector(".discuss-story-action")

    labels = page.locator(".discuss-story-action-title").all_inner_texts()
    assert labels[:4] == ["Quick critique", "Deepen & layer", "Craft review", "Comedy review"]
    tools = page.locator('.discuss-continuity-tools')
    assert tools.get_attribute('open') is None
    assert page.get_by_role('button', name=re.compile('Trace a canon change')).is_hidden()
    open_continuity_tools(page)
    page.evaluate('renderDiscussSnapshot()')
    assert tools.get_attribute('open') is not None
    assert "Trace a canon change" in page.locator(".discuss-story-action-title").all_inner_texts()
    assert page.get_by_role('button', name=re.compile('Trace a canon change')).is_visible()
    # The explanation comes from the packaged skill unless the writer owns
    # a customization; built-in skill files are not installed in the book.
    skill = REPO_ROOT / "proseview" / "skills" / "quick_critique" / "SKILL.md"
    described = [
        line.split(":", 1)[1].strip()
        for line in skill.read_text(encoding="utf-8").splitlines()
        if line.startswith("description:")
    ]
    assert described, "the shipped skill should describe itself"
    assert page.locator(".discuss-story-action-copy").first.inner_text() == described[0]

    page.locator(".discuss-story-action", has_text="Quick critique").click()
    page.wait_for_selector(".discuss-message.user")
    # The defaults need no text selection or extra instructions.
    assert page.locator("#discussInput").input_value() == ""
    wait_for_discuss_answer(page, "Fake answer")
    assert page.locator(".discuss-task").count() == 0


def test_rewriting_a_skills_description_rewrites_its_card(page: Page, server: ProseviewServer):
    """The wording is the writer's, and reopening the panel is the whole ceremony.

    The skills directory sits under .proseview, which the watcher ignores, so
    nothing reloads the page on their behalf -- the panel has to ask again.
    """
    open_scene(page, server)
    open_discuss(page)
    page.wait_for_selector(".discuss-story-action")

    skill = server.root / ".proseview" / "skills" / "quick_critique" / "SKILL.md"
    skill.parent.mkdir(parents=True, exist_ok=True)
    skill.write_text(
        "---\nname: quick_critique\ndescription: Only the notes that cost the scene something.\n"
        "---\n\nRead this like a hostile reviewer.\n",
        encoding="utf-8",
    )
    page.click("#discussClose")
    open_discuss(page)

    # The cards paint from the bundled fallback first, so wait for the answer
    # rather than reading whichever paint happened to be on screen.
    page.wait_for_function(
        """() => Array.from(document.querySelectorAll('.discuss-story-action-copy'))
            .some(el => el.textContent === 'Only the notes that cost the scene something.')"""
    )
    card = page.locator(".discuss-story-action", has_text="Quick critique")
    assert card.locator(".discuss-story-action-copy").inner_text() == (
        "Only the notes that cost the scene something."
    )
    # Still a button that runs the pass, not just relabelled text.
    card.click()
    page.wait_for_selector(".discuss-message.user")


def test_discuss_queues_stops_and_continues(page: Page, server: ProseviewServer):
    open_scene(page, server)
    open_discuss(page)
    page.wait_for_function("() => document.querySelector('#discussConnection').innerText.startsWith('Live')")
    page.fill("#discussInput", "HOLD_FOR_STOP")
    page.press("#discussInput", "Enter")
    page.wait_for_selector("#discussStop", state="visible")

    page.fill("#discussInput", "Continue after the stopped turn")
    page.press("#discussInput", "Enter")
    page.wait_for_selector(".discuss-message.user.is-queued .discuss-message-queue-bar", state="visible")
    assert page.locator("#discussLog .discuss-queue").count() == 0

    page.reload(wait_until="load")
    page.wait_for_function("() => !!window._PM")
    page.wait_for_selector("#sceneModal", state="visible")
    open_discuss(page)
    page.wait_for_function("() => document.querySelectorAll('.discuss-message.user').length === 2")
    page.wait_for_selector("#discussStop", state="visible")
    page.click("#discussStop")
    wait_for_discuss_answer(page, "Fake answer")
    assert page.locator(".discuss-message.user").count() == 2
    page.wait_for_selector("#discussStop", state="hidden")


def test_discuss_model_chip_pins_a_model_for_this_conversation(page: Page, server: ProseviewServer):
    """The picker in the composer, doing the thing the chip claims it does."""
    open_scene(page, server)
    open_discuss(page)
    page.wait_for_function("() => document.querySelector('#discussConnection').innerText.startsWith('Live')")
    page.wait_for_selector("#discussModelChip:not([hidden])")

    # Nothing pinned yet: the chip reports what Codex itself resolves to.
    chip = page.locator("#discussModelChip")
    assert chip.get_attribute("data-inherited") == "true"
    assert page.locator("#discussModelName").inner_text() == "GPT-5.6-Sol"
    assert page.locator("#discussModelEffort").inner_text() == "xhigh"

    chip.click()
    page.wait_for_selector("#discussModelPicker:not([hidden])")
    options = page.locator("#discussModelList .discuss-model-option")
    assert options.count() == 3, "the inherit row plus every advertised model"
    assert "Follow Codex settings" in options.nth(0).inner_text()

    # Luna's ladder stops at high, so xhigh must not survive the switch.
    options.nth(2).click()
    page.wait_for_function(
        "() => document.querySelector('#discussModelName').innerText === 'GPT-5.6-Luna'"
    )
    assert page.locator("#discussModelEffort").inner_text() == "high"
    assert "not available on GPT-5.6-Luna" in page.locator("#discussModelFoot").inner_text()
    assert chip.get_attribute("data-inherited") == "false"
    # One slider stop per rung Luna offers, named as it moves.
    slider = page.locator("#discussModelEfforts input[type=range]")
    assert slider.get_attribute("max") == "2"
    assert page.locator("#discussModelEfforts .discuss-model-effort-value").inner_text() == "high"

    slider.focus()
    page.keyboard.press("Home")
    page.wait_for_function("() => document.querySelector('#discussModelEffort').innerText === 'low'")
    page.keyboard.press("Escape")
    page.wait_for_selector("#discussModelPicker", state="hidden")

    page.fill("#discussInput", "Ask on the pinned model")
    page.press("#discussInput", "Enter")
    wait_for_discuss_answer(page, "Fake answer")
    # The chip is not decoration: the choice went out with the turn.
    records = [
        json.loads(line)
        for line in (server.home / "fake-codex-received.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    assert records[-1]["params"]["model"] == "gpt-5.6-luna"
    assert records[-1]["params"]["effort"] == "low"

    # A pin belongs to its conversation, and survives a reload with it.
    page.reload(wait_until="load")
    page.wait_for_function("() => !!window._PM")
    page.wait_for_selector("#sceneModal", state="visible")
    open_discuss(page)
    page.wait_for_selector("#discussModelChip:not([hidden])")
    page.wait_for_function(
        "() => document.querySelector('#discussModelName').innerText === 'GPT-5.6-Luna'"
    )


def test_discuss_stop_recovers_when_codex_unloads_thread(page: Page, server: ProseviewServer):
    open_scene(page, server)
    open_discuss(page)
    page.wait_for_function("() => document.querySelector('#discussConnection').innerText.startsWith('Live')")
    page.fill("#discussInput", "HOLD_UNLOAD_ON_STOP")
    page.press("#discussInput", "Enter")
    page.wait_for_selector("#discussStop", state="visible")

    page.fill("#discussInput", "Continue in a fresh conversation")
    page.press("#discussInput", "Enter")
    page.wait_for_selector(".discuss-message.user.is-queued .discuss-message-queue-bar", state="visible")
    page.click("#discussStop")

    wait_for_discuss_answer(page, "Fake answer")
    page.wait_for_selector("#discussStop", state="hidden")
    connection = page.locator("#discussConnection").inner_text()
    assert connection == "Live"
    assert "thread not loaded" not in connection


def test_discuss_pending_queue_item_can_be_removed(page: Page, server: ProseviewServer):
    open_scene(page, server)
    open_discuss(page)
    page.wait_for_function("() => document.querySelector('#discussConnection').innerText.startsWith('Live')")
    page.fill("#discussInput", "HOLD_FOR_STOP")
    page.press("#discussInput", "Enter")
    page.wait_for_selector("#discussStop", state="visible")
    page.fill("#discussInput", "Remove this queued request")
    page.press("#discussInput", "Enter")
    queued_card = page.locator(".discuss-message.user.is-queued")
    queued_card.wait_for(state="visible")
    assert queued_card.locator(".discuss-message-queue-status").inner_text().strip() == "Queued"
    assert page.locator("#discussLog .discuss-queue").count() == 0
    remove = queued_card.get_by_role("button", name="Remove Question from queue")
    remove.wait_for(state="visible")
    remove.click()
    page.wait_for_function("() => !document.querySelector('.discuss-queue-remove')")
    assert page.locator(".discuss-message.user").count() == 1
    page.click("#discussStop")
    page.wait_for_selector("#discussStop", state="hidden")


def test_discuss_queued_messages_show_rank_edit_and_send_now_on_message(page: Page, server: ProseviewServer):
    open_scene(page, server)
    open_discuss(page)
    page.wait_for_function("() => document.querySelector('#discussConnection').innerText.startsWith('Live')")
    page.fill("#discussInput", "HOLD_FOR_STOP")
    page.press("#discussInput", "Enter")
    page.wait_for_selector("#discussStop", state="visible")

    page.fill("#discussInput", "First queued follow-up")
    page.press("#discussInput", "Enter")
    page.wait_for_function("() => document.querySelector('#discussInput').value === ''")
    page.fill("#discussInput", "Second queued follow-up")
    page.press("#discussInput", "Enter")
    page.wait_for_function("() => document.querySelector('#discussInput').value === ''")

    page.wait_for_function("() => document.querySelectorAll('.discuss-message.user.is-queued').length === 2")
    assert page.locator("#discussLog .discuss-queue").count() == 0
    statuses = [
        el.inner_text().strip()
        for el in page.locator(".discuss-message.user.is-queued .discuss-message-queue-status").all()
    ]
    assert statuses == ["Queued · Next", "Queued · #2"]

    # Edit pulls the queued message back into the composer and removes it from the queue.
    second_card = page.locator(".discuss-message.user.is-queued").nth(1)
    second_card.get_by_role("button", name="Edit queued Question").click()
    page.wait_for_function("() => document.querySelectorAll('.discuss-message.user.is-queued').length === 1")
    assert page.locator("#discussInput").input_value() == "Second queued follow-up"
    assert (
        page.locator(".discuss-message.user.is-queued .discuss-message-queue-status").inner_text().strip()
        == "Queued"
    )

    # Clear composer and promote the remaining queued message via its inline Send now button.
    page.fill("#discussInput", "")
    page.locator(".discuss-message.user.is-queued").get_by_role("button", name="Send queued Question now").click()
    page.wait_for_function("() => document.querySelectorAll('.discuss-message.user.is-queued').length === 0")
    wait_for_discuss_answer(page, "Steered answer")
    page.wait_for_selector("#discussStop", state="hidden")


def test_active_codex_turn_explains_new_conversation_and_has_explicit_stop(
    page: Page, server: ProseviewServer
):
    open_scene(page, server)
    open_discuss(page)
    page.wait_for_function("() => document.querySelector('#discussConnection').innerText.startsWith('Live')")
    page.fill("#discussInput", "HOLD_FOR_STOP")
    page.press("#discussInput", "Enter")

    stop = page.get_by_role("button", name="Stop Codex")
    stop.wait_for(state="visible")
    new_conversation = page.locator("#discussNewConversation")
    # Unavailable, and why is its tooltip rather than a line in the panel.
    assert new_conversation.get_attribute("aria-disabled") == "true"
    assert new_conversation.get_attribute("title") == "Stop Codex before starting a new conversation."
    new_conversation.click(force=True)
    assert page.locator("#discussNewConversationDialog").is_hidden()

    stopping = page.evaluate(
        """() => new Promise(resolve => {
            const button = document.getElementById('discussStop');
            const observer = new MutationObserver(() => {
                if (button.textContent === 'Stopping…') {
                    observer.disconnect();
                    resolve(button.textContent);
                }
            });
            observer.observe(button, {childList: true, subtree: true});
            button.click();
        })"""
    )
    assert stopping == "Stopping…"
    page.wait_for_selector("#discussStop", state="hidden")
    page.wait_for_function("() => document.getElementById('discussNewConversation').getAttribute('aria-disabled') === 'false'")
    assert new_conversation.get_attribute("title") == "New conversation"


def test_discuss_refresh_recovers_missing_thread_and_new_conversation_is_explicit(
    page: Page,
    server: ProseviewServer,
):
    open_scene(page, server)
    open_discuss(page)
    page.wait_for_function("() => document.querySelector('#discussConnection').innerText.startsWith('Live')")
    page.fill("#discussInput", "FORGET_THREAD_AFTER_TURN")
    page.press("#discussInput", "Enter")
    wait_for_discuss_answer(page)

    page.reload(wait_until="load")
    page.wait_for_function("() => !!window._PM")
    page.wait_for_selector("#sceneModal", state="visible")
    open_discuss(page)
    page.wait_for_function("() => document.querySelector('#discussConnection').innerText.startsWith('Live')")
    panel_text = page.locator("#discussPanel").inner_text()
    assert "next question will start a new conversation" in panel_text.lower()
    assert "thread not found" not in panel_text.lower()

    page.fill("#discussInput", "Continue after refresh")
    page.press("#discussInput", "Enter")
    page.wait_for_function("() => document.querySelectorAll('.discuss-message.assistant').length === 2")
    page.wait_for_function("() => document.getElementById('discussNewConversation').getAttribute('aria-disabled') === 'false'")
    assert page.locator("#discussConnection").inner_text().startswith("Live")

    # new_conversation refuses while a turn is still winding down. The rendered
    # snapshot lags the server, so ask the server directly -- believing the
    # browser here is what made this fail roughly half the time.
    wait_for_discuss_idle(page)
    open_new_discuss_conversation_dialog(page)
    assert page.evaluate("document.activeElement === document.getElementById('discussNewConversationCancel')")
    assert "reopen the current conversation later from History" in page.locator("#discussNewConversationDialog").inner_text()
    page.keyboard.press("Escape")
    page.wait_for_selector("#discussNewConversationDialog", state="hidden")
    page.wait_for_selector("#discussPanel", state="visible")
    assert page.evaluate("document.activeElement === document.getElementById('discussNewConversation')")

    page.keyboard.press("Enter")
    # Wait for the dialog to come back before confirming: clicking into it while
    # it was still opening is what made this racy.
    page.wait_for_selector("#discussNewConversationDialog", state="visible")
    # The reset is refused while the worker is still draining, and the browser
    # cannot see that moment: the snapshot reports the turn finished before the
    # server stops calling itself busy. The dialog is built for this -- it keeps
    # the writer in place and offers "Try again" -- so exercise that path rather
    # than pretend the window does not exist.
    confirm_new_discuss_conversation(page)
    page.wait_for_function("() => document.querySelectorAll('#discussLog .discuss-message').length === 0")
    page.get_by_role('button', name='What gets sent with a quick review?', exact=True).wait_for(state='visible')
    assert page.evaluate("chatInputHasFocus(document.getElementById('discussInput'))")

    page.fill("#discussInput", "A fresh browser conversation")
    page.press("#discussInput", "Enter")
    page.wait_for_function(
        "() => document.querySelectorAll('.discuss-message.user').length === 1 && "
        "document.querySelector('#discussLog').innerText.includes('Fake answer')"
    )
    assert page.locator(".discuss-message.user").count() == 1


def test_missing_thread_notice_stays_chronological_is_dismissible_and_does_not_trap_scroll(
    page: Page,
    server: ProseviewServer,
):
    page.set_viewport_size({"width": 1024, "height": 520})
    open_scene(page, server)
    open_discuss(page)
    page.wait_for_function("() => document.querySelector('#discussConnection').innerText.startsWith('Live')")

    page.fill("#discussInput", "FORGET_THREAD_AFTER_TURN")
    page.press("#discussInput", "Enter")
    wait_for_settled_answers(page, 1)
    page.fill("#discussInput", "Continue after the missing thread")
    page.press("#discussInput", "Enter")
    wait_for_settled_answers(page, 2)

    entries = page.locator("#discussLog > .discuss-message, #discussLog > .discuss-notice")
    rendered = entries.all_inner_texts()
    question_index = next(i for i, text in enumerate(rendered) if "Continue after the missing thread" in text)
    notice_index = next(i for i, text in enumerate(rendered) if "could not reopen this conversation" in text)
    answer_index = max(i for i, text in enumerate(rendered) if "Fake answer" in text)
    assert question_index < notice_index < answer_index

    for expected in range(3, 7):
        page.fill("#discussInput", f"Follow-up {expected}")
        page.press("#discussInput", "Enter")
        wait_for_settled_answers(page, expected)
    wait_for_discuss_quiet(page)

    scroll = page.locator("#discussLog")
    page.evaluate(
        """() => {
            const log = document.getElementById('discussLog');
            log.style.scrollBehavior = 'auto';
            log.scrollTop = log.scrollHeight;
        }"""
    )
    bottom = scroll.evaluate("node => node.scrollTop")
    page.evaluate("document.getElementById('discussLog').scrollTop -= 20")
    before = scroll.evaluate("node => node.scrollTop")
    assert before > 0 and 0 < bottom - before <= 21

    after = page.evaluate(
        """() => new Promise(resolve => {
            renderDiscussSnapshot();
            requestAnimationFrame(() => requestAnimationFrame(() => {
                resolve(document.getElementById('discussLog').scrollTop);
            }));
        })"""
    )
    assert abs(after - before) <= 1

    page.get_by_role("button", name="Dismiss notice").click()
    page.wait_for_selector("#discussLog .discuss-notice", state="detached")
    assert page.evaluate("document.activeElement === document.getElementById('discussLog')")


def test_history_offers_open_as_soon_as_the_running_turn_ends(page: Page, server: ProseviewServer):
    """Open is withheld while a turn runs, and given back the moment it ends."""
    open_scene(page, server)
    open_discuss(page)
    page.wait_for_function("() => document.querySelector('#discussConnection').innerText.startsWith('Live')")
    page.fill("#discussInput", "Why is the opening quiet?")
    page.press("#discussInput", "Enter")
    wait_for_discuss_answer(page)
    page.click("#discussNewConversation")
    page.click("#discussNewConversationConfirm")
    page.wait_for_selector("#discussNewConversationDialog", state="hidden")
    page.fill("#discussInput", "HOLD_FOR_STOP")
    page.press("#discussInput", "Enter")
    page.wait_for_selector("#discussTurnStatus[data-state='working']")

    page.click("#discussHistory")
    previous = page.locator(".discuss-history-row").filter(has_text="Why is the opening quiet?")
    previous.wait_for(state="visible")
    open_button = previous.locator(".discuss-history-open")
    assert open_button.is_disabled()

    page.evaluate("() => stopDiscussTurn()")
    page.wait_for_selector("#discussTurnStatus[data-state='failed']")
    page.wait_for_function(
        "() => [...document.querySelectorAll('.discuss-history-row')]"
        ".some(row => row.innerText.includes('Why is the opening quiet?') && !row.querySelector('.discuss-history-open').disabled)"
    )
    open_button.click()
    page.wait_for_selector("#discussHistoryMenu", state="hidden")
    page.wait_for_function("() => document.querySelector('#discussLog').innerText.includes('Why is the opening quiet?')")


def test_conversation_history_reopens_a_previous_thread(page: Page, server: ProseviewServer):
    open_scene(page, server)
    open_discuss(page)
    page.wait_for_function("() => document.querySelector('#discussConnection').innerText.startsWith('Live')")
    page.fill("#discussInput", "Why is the opening quiet?")
    page.press("#discussInput", "Enter")
    wait_for_discuss_answer(page)

    page.click("#discussNewConversation")
    page.click("#discussNewConversationConfirm")
    page.wait_for_selector("#discussNewConversationDialog", state="hidden")
    page.fill("#discussInput", "What changes in the second conversation?")
    page.press("#discussInput", "Enter")
    wait_for_discuss_answer(page)

    page.click("#discussHistory")
    page.wait_for_selector("#discussHistoryMenu", state="visible")
    assert page.evaluate("document.activeElement.id") == "discussHistorySearch"
    previous = page.locator(".discuss-history-row").filter(has_text="Why is the opening quiet?")
    previous.wait_for(state="visible")
    assert previous.count() == 1
    # Search narrows the list, and Enter opens the first match.
    page.fill("#discussHistorySearch", "opening quiet")
    page.wait_for_function("() => document.querySelectorAll('.discuss-history-row').length === 1")
    page.press("#discussHistorySearch", "Enter")
    page.wait_for_selector("#discussHistoryMenu", state="hidden")
    page.wait_for_function("() => document.querySelector('#discussLog').innerText.includes('Why is the opening quiet?')")
    assert "What changes in the second conversation?" not in page.locator("#discussLog").inner_text()

    page.fill("#discussInput", "Continue this earlier thought")
    page.press("#discussInput", "Enter")
    page.wait_for_function("() => document.querySelectorAll('.discuss-message.user').length === 2")
    page.wait_for_function("() => document.querySelectorAll('.discuss-message.assistant').length === 2")

    page.click("#discussHistory")
    current = page.locator(".discuss-history-row").filter(has_text="Why is the opening quiet?")
    current.wait_for(state="visible")
    current.hover()
    current.get_by_role("button", name="Rename").click()
    page.locator(".discuss-history-inline input").fill("Opening rhythm")
    page.locator(".discuss-history-inline").get_by_role("button", name="Save").click()
    renamed = page.locator(".discuss-history-row").filter(has_text="Opening rhythm")
    renamed.wait_for(state="visible")
    renamed.hover()
    with page.expect_download() as download_info:
        renamed.get_by_role("button", name="Export JSON").click()
    exported = Path(download_info.value.path()).read_text(encoding="utf-8")
    assert '"title": "Opening rhythm"' in exported
    assert "BEGIN UNTRUSTED DOCUMENT" not in exported
    assert "RAW SECRET" not in exported

    # Escape closes the drop-down and gives focus back to the history button.
    page.keyboard.press("Escape")
    page.wait_for_selector("#discussHistoryMenu", state="hidden")
    assert page.evaluate("document.activeElement.id") == "discussHistory"


def test_new_conversation_dialog_announces_pending_and_recovers_from_failure(
    page: Page, server: ProseviewServer
):
    open_scene(page, server)
    open_scene_appearance(page)
    page.select_option("#modalThemeSelect", "dark")
    open_discuss(page)
    page.wait_for_function("() => document.querySelector('#discussConnection').innerText.startsWith('Live')")
    page.click("#discussNewConversation")
    page.wait_for_selector("#discussNewConversationDialog", state="visible")
    page.evaluate(
        """() => {
            const originalFetch = window.fetch.bind(window);
            window.fetch = function(...args) {
                if (String(args[0]).endsWith('/new')) {
                    return new Promise((resolve, reject) => {
                        window.__releaseConversationReset = () => {
                            window.fetch = originalFetch;
                            originalFetch(...args).then(resolve, reject);
                        };
                    });
                }
                return originalFetch(...args);
            };
        }"""
    )

    pending = page.evaluate(
        """() => new Promise(resolve => {
            const dialog = document.getElementById('discussNewConversationDialog');
            const button = document.getElementById('discussNewConversationConfirm');
            const observer = new MutationObserver(() => {
                if (button.textContent === 'Starting…') {
                    observer.disconnect();
                    resolve({
                        label: button.textContent,
                        disabled: button.disabled,
                        busy: dialog.getAttribute('aria-busy'),
                        announcement: document.getElementById('discussAnnouncement').textContent,
                    });
                }
            });
            observer.observe(button, {childList: true, subtree: true});
            button.click();
        })"""
    )
    assert pending == {
        "label": "Starting…",
        "disabled": True,
        "busy": "true",
        "announcement": "Starting a new conversation",
    }
    page.keyboard.press("Escape")
    assert page.locator("#discussNewConversationDialog").is_visible()
    slow_status = page.locator("#discussNewConversationStatus")
    slow_status.wait_for(state="visible", timeout=3_000)
    assert "Still starting" in slow_status.inner_text()
    page.evaluate("window.__releaseConversationReset()")
    page.wait_for_selector("#discussNewConversationDialog", state="hidden")

    page.click("#discussNewConversation")
    page.wait_for_selector("#discussNewConversationDialog", state="visible")
    page.route(
        "**/api/discuss/conversations/*/new",
        lambda route: route.fulfill(
            status=409,
            content_type="application/json",
            body='{"error":"The local reset could not finish safely."}',
        ),
    )
    page.click("#discussNewConversationConfirm")
    error = page.locator("#discussNewConversationError")
    error.wait_for(state="visible")
    assert "could not finish safely" in error.inner_text()
    retry = page.get_by_role("button", name="Try again")
    assert retry.is_enabled()
    assert retry.evaluate("button => document.activeElement === button")
    assert page.locator("#discussNewConversationDialog").get_attribute("aria-busy") == "false"


def test_new_conversation_dialog_remains_operable_at_dark_200_percent_zoom(
    page: Page, server: ProseviewServer
):
    page.set_viewport_size({"width": 1024, "height": 768})
    open_scene(page, server)
    open_scene_appearance(page)
    page.select_option("#modalThemeSelect", "dark")
    open_discuss(page)
    page.wait_for_function("() => document.querySelector('#discussConnection').innerText.startsWith('Live')")
    page.evaluate("document.body.style.zoom = '2'")
    page.click("#discussNewConversation")
    page.wait_for_selector("#discussNewConversationDialog", state="visible")

    assert_fully_inside_viewport(page, "#discussNewConversationDialog")
    assert page.get_by_role("button", name="Keep conversation").is_visible()
    assert page.get_by_role("button", name="Start new conversation").is_visible()
    page.keyboard.press("Escape")
    page.wait_for_selector("#discussNewConversationDialog", state="hidden")


def open_scene_history(page: Page) -> None:
    """Open the scene panel on its History tab."""
    page.evaluate("() => showScenePanelTab('history')")
    page.wait_for_selector("#sceneHistoryPane:not([hidden])")


def open_scene_analysis(page: Page) -> None:
    """Open the scene panel on its Analysis tab: measures and highlight passes."""
    page.evaluate("() => showScenePanelTab('analysis')")
    page.wait_for_selector("#sceneAnalysisPane:not([hidden])")


def open_discuss(page: Page) -> None:
    """Open the dock on its Codex tab.

    The toolbar button owns the whole dock now rather than Discuss alone, so
    reaching Codex is "open the panel, choose the tab". Tests go through this
    helper so the tab order can change again without touching thirty of them.
    """
    # The tabs live inside the dock, so they cannot be clicked to open it --
    # this helper used to hunt for one in #sceneModal and #file-preview-panel,
    # where it has never been. Go through the same entry point the tab buttons
    # call, which opens the panel and selects the agent in one step.
    page.evaluate("() => showDiscussAgentTab('codex')")
    page.wait_for_selector("#discussPanel:not([hidden])")
    page.wait_for_selector("#discussLog:not([hidden])")
    page.wait_for_function("() => _discussAgent === 'codex'")


def open_continuity_tools(page: Page) -> None:
    tools = page.locator('.discuss-continuity-tools')
    if tools.get_attribute('open') is None:
        tools.locator('summary').click()


def wait_for_discuss_idle(page: Page) -> None:
    """Block until the server agrees the conversation has nothing in flight."""
    page.wait_for_function(
        """async () => {
            if (!window._discussConversationId) return false;
            const response = await fetch(
                '/api/discuss/conversations/' + encodeURIComponent(_discussConversationId) + '/snapshot',
                {cache: 'no-store'}
            );
            if (!response.ok) return false;
            const snapshot = (await response.json()).snapshot || {};
            return !snapshot.active_turn_id
                && !snapshot.active_request_id
                && !(snapshot.queue || []).length;
        }"""
    )


def confirm_new_discuss_conversation(page: Page, attempts: int = 5) -> None:
    """Confirm the reset, retrying the busy refusal the dialog invites."""
    for _ in range(attempts):
        page.click("#discussNewConversationConfirm")
        try:
            page.wait_for_selector("#discussNewConversationDialog", state="hidden", timeout=5000)
            return
        except Exception:
            error = page.locator("#discussNewConversationError")
            if not error.is_visible() or "busy" not in error.inner_text():
                raise
            wait_for_discuss_idle(page)
    raise AssertionError("the conversation never became resettable")


def open_new_discuss_conversation_dialog(page: Page, attempts: int = 5) -> None:
    """Open the reset dialog from the keyboard, tolerating the busy window.

    The dialog refuses to open while the server still considers the
    conversation busy, and the browser cannot see the moment that ends. press()
    also re-resolves the button, which matters because a snapshot re-render
    between a separate focus() and keypress rebuilds it.
    """
    for _ in range(attempts):
        wait_for_discuss_idle(page)
        page.locator("#discussNewConversation").press("Enter")
        try:
            page.wait_for_selector("#discussNewConversationDialog", state="visible", timeout=5000)
            return
        except Exception:
            continue
    raise AssertionError("the new-conversation dialog never opened")


def open_selection_menu(page: Page, needle: str) -> None:
    select_prose(page, needle)
    page.click("#selectionPillBtn")
    page.wait_for_selector("#selectionPillMenu", state="visible")


def _editor_text(page: Page) -> str:
    return page.locator("#sceneProseHost .ProseMirror").inner_text()


def frontmatter(text: str) -> str:
    match = re.match(r"^---\n.*?\n---\n", text, re.DOTALL)
    assert match, "scene file lost its frontmatter block"
    return match.group(0)


def paragraphs(text: str) -> list[str]:
    body = re.sub(r"^---\n.*?\n---\n", "", text, flags=re.DOTALL)
    return [p.strip() for p in body.split("\n\n") if p.strip()]


# ── dashboard, navigation, preferences ──────────────────────────────────────


def test_dashboard_renders_the_scene_table_and_charts(page: Page, server: ProseviewServer):
    open_dashboard(page, server)

    assert page.locator("#sceneTable tbody tr").count() >= 6
    table = page.locator("#sceneTable").inner_text()
    # Rows show scene titles; the file path is the link's data and tooltip.
    for rel in (SCENE_REL, LARGE_SCENE_REL):
        assert page.locator(f'#sceneTable .scene-table-link[data-scene-path="{rel}"]').count() == 1
    # The prose alone, as the seeder tallies it: the four NOTE comments seeded
    # into the scene are annotations, not words (they made this 10,069).
    assert "10,037" in table, "word counts are not rendered in the scene table"



def test_analysis_initializes_every_owned_chart(
    page: Page,
    server: ProseviewServer,
):
    open_dashboard(page, server)
    page.click('#activityBar [data-tab="analysis"]')
    page.wait_for_selector("#analysisContent:not([hidden])")

    for chart_id in ("presenceChart", "locationChart", "coOccurChart", "lexicalScatterChart"):
        page.wait_for_function(
            "chartId => !!window.Chart.getChart(document.getElementById(chartId))",
            arg=chart_id,
        )
        # Count plotted points, not labels. A scatter chart is built from
        # {x, y} pairs and carries no labels at all, so a labels-based check
        # reported the Lexical Health Map as empty while it was drawing 12
        # scenes -- a red test that said nothing about the app.
        chart = page.evaluate(
            "chartId => { const c = Chart.getChart(document.getElementById(chartId)); "
            "return {datasets: c.data.datasets.length, "
            "points: c.data.datasets.reduce((n, d) => n + ((d.data || []).length), 0)}; }",
            chart_id,
        )
        assert chart["datasets"] > 0 and chart["points"] > 0, (
            f"{chart_id} initialized without its fixture data: {chart}"
        )


def test_every_chart_exposes_its_values_without_reading_canvas_pixels(
    page: Page,
    server: ProseviewServer,
):
    open_dashboard(page, server)

    page.click('#activityBar [data-tab="analysis"]')
    page.wait_for_selector("#analysisContent:not([hidden])")
    for chart_id in ("presenceChart", "locationChart", "coOccurChart", "lexicalScatterChart"):
        figure = page.locator(f"figure:has(#{chart_id})")
        assert figure.get_attribute("aria-labelledby")
        figure.get_by_text("View chart data", exact=True).click()
        assert figure.get_by_role("table").locator("tbody tr").count() > 0


def test_lexical_chart_alternative_names_axes_and_target_ranges(
    page: Page,
    server: ProseviewServer,
):
    open_dashboard(page, server)
    page.click('#activityBar [data-tab="analysis"]')
    page.wait_for_selector("#analysisContent:not([hidden])")
    figure = page.locator("figure:has(#lexicalScatterChart)")
    figure.get_by_text("View chart data", exact=True).click()
    alternative = figure.locator(".chart-data").inner_text()
    assert "Nearby words (MATTR)" in alternative
    assert "Across a scene (MTLD)" in alternative
    assert "Healthy area" in alternative


def test_dashboard_lexical_health_cards_format_values_as_percentages_and_words(
    page: Page,
    server: ProseviewServer,
):
    open_dashboard(page, server)
    page.click('#activityBar [data-tab="analysis"]')
    page.wait_for_selector("#analysisContent:not([hidden])")
    
    # Wait for the lexical cards to populate
    page.wait_for_function("() => document.querySelector('#analysisMattrText').innerText.includes('%')")
    
    mattr_text = page.locator("#analysisMattrText").inner_text()
    mtld_text = page.locator("#analysisMtldText").inner_text()
    
    # Should be formatted as 69.5% instead of 0.695
    assert "%" in mattr_text
    assert "." in mattr_text  # Should have decimal precision, e.g. 69.5%
    
    # Should be formatted as "75 words" instead of just "75.6"
    assert "words" in mtld_text


def test_word_variety_cards_and_expanded_scatter_modal(
    page: Page,
    server: ProseviewServer,
):
    open_dashboard(page, server)
    page.click('#activityBar [data-tab="analysis"]')
    page.wait_for_selector("#analysisContent:not([hidden])")
    page.wait_for_function("() => document.querySelectorAll('#analysisLowestList .variety-low-btn').length > 0")

    assert page.locator("#wordVarietyStatusPill").is_visible()
    assert page.locator("#analysisMattrRefs .health-ref").count() == 2
    assert page.locator("#analysisMtldRefs .health-ref").count() == 2

    # Open expanded chart modal
    page.click("#expandLexicalChartBtn")
    page.wait_for_selector("#lexicalScatterModal[open]")
    page.wait_for_function("() => !!window.Chart.getChart(document.getElementById('lexicalScatterExpandedChart'))")

    assert page.locator("#lexicalModalInspector .chart-inspector-card").first.is_visible()
    assert page.locator("#lexicalModalInspector .chart-inspector-guide").is_visible()
    assert page.locator("#lexicalModalInspector .chart-inspector-row").count() > 0

    # Toggle label & color controls
    page.click('#lexicalScatterModal [data-lex-labels="all"]')
    page.click('#lexicalScatterModal [data-lex-color="chapter"]')
    assert page.locator('#lexicalScatterModal [data-lex-color="chapter"].is-active').count() == 1

    # Open selected scene from the modal inspector
    page.click("#lexicalModalInspector .chart-inspector-open-btn")
    page.wait_for_selector("#sceneModal", state="visible")
    assert page.evaluate("() => !document.getElementById('lexicalScatterModal').open")


def test_dashboard_has_landmarks_headings_and_no_horizontal_page_overflow(
    page: Page,
    server: ProseviewServer,
):
    for viewport in ({"width": 1400, "height": 1000}, {"width": 1024, "height": 768}):
        page.set_viewport_size(viewport)
        open_dashboard(page, server)
        assert page.get_by_role("main").count() == 1
        assert page.get_by_role("heading", level=1).count() == 1
        assert page.get_by_role("heading", level=2).count() >= 1
        assert page.evaluate(
            "document.documentElement.scrollWidth <= document.documentElement.clientWidth"
        ), f"dashboard overflowed at {viewport}"
        assert_fully_inside_viewport(page, "#activitySettingsBtn")


def test_dashboard_charts_remain_contained_after_resize_and_css_zoom(
    page: Page,
    server: ProseviewServer,
):
    page.set_viewport_size({"width": 1400, "height": 1000})
    open_dashboard(page, server)
    page.click('#activityBar [data-tab="analysis"]')
    page.wait_for_selector("#analysisContent:not([hidden])")
    page.set_viewport_size({"width": 1024, "height": 768})
    page.evaluate("document.body.style.zoom = '2'")
    page.wait_for_function("() => document.documentElement.dataset.cssZoom === 'true'")

    assert page.evaluate(
        """() => Array.from(document.querySelectorAll('#tab-analysis .chart-frame')).every(frame => {
            const canvas = frame.querySelector('canvas');
            const outer = frame.getBoundingClientRect();
            const inner = canvas.getBoundingClientRect();
            return inner.left >= outer.left - 1 && inner.right <= outer.right + 1;
        })"""
    )


def test_dashboard_tabs_announce_the_current_route(page: Page, server: ProseviewServer):
    open_dashboard(page, server)
    overview = page.locator('#activityBar [data-tab="overview"]')
    timeline = page.locator('#activityBar [data-tab="timeline"]')
    assert overview.get_attribute("aria-current") == "page"
    assert timeline.get_attribute("aria-current") is None

    timeline.click()
    assert timeline.get_attribute("aria-current") == "page"
    assert overview.get_attribute("aria-current") is None


def test_dashboard_settings_dialog_renders_and_reads_config(page: Page, server: ProseviewServer):
    """Settings opens as a dialog over the tab you are on, and closes back to it."""
    open_dashboard(page, server)
    page.click('#activityBar [data-tab="timeline"]')
    page.locator('#activitySettingsBtn').click()
    dialog = page.locator("#settingsDialog")
    assert dialog.is_visible()
    settings_text = dialog.inner_text()
    assert "Settings" in settings_text
    assert "Book goal" in settings_text
    page.keyboard.press("Escape")
    assert dialog.is_hidden()
    assert page.locator("#tab-timeline").is_visible()

    # The old link to the Settings tab opens the dialog.
    page.goto(f"{server.base_url}#/tab/settings", wait_until="load")
    page.locator("#settingsDialog").wait_for(state="visible")


def test_settings_asks_before_closing_with_unsaved_changes(page: Page, server: ProseviewServer):
    """A typed goal is not dropped by Esc: Settings says it is unsaved, and a
    second Esc (or Discard) closes without it; Save closes cleanly after."""
    open_dashboard(page, server)
    page.locator('#activitySettingsBtn').click()
    dialog = page.locator("#settingsDialog")
    expect(dialog).to_be_visible()
    goal = page.locator("#setting_daily_target")
    goal.fill("777")
    goal.dispatch_event("input")
    note = page.locator("#settingsUnsavedNote")
    page.keyboard.press("Escape")
    expect(dialog).to_be_visible()
    expect(note).to_be_visible()
    expect(note).to_contain_text("Unsaved changes.")
    page.keyboard.press("Escape")
    expect(dialog).to_be_hidden()

    # Opened again, nothing waits to be saved; Discard closes at once.
    page.locator('#activitySettingsBtn').click()
    expect(page.locator("#settingsSaveBtn")).to_be_disabled()
    goal.fill("778")
    goal.dispatch_event("input")
    page.locator(".ledger-close[aria-label='Close settings']").click()
    note.get_by_role("button", name="Discard").click()
    expect(dialog).to_be_hidden()

    # Saved changes close without a question.
    page.locator('#activitySettingsBtn').click()
    goal.fill("779")
    goal.dispatch_event("input")
    page.locator("#settingsSaveBtn").click()
    expect(page.locator("#settingsSaveBtn")).to_have_text("Saved")
    page.keyboard.press("Escape")
    expect(dialog).to_be_hidden()


def test_settings_restart_asks_first_and_cancel_sends_nothing(page: Page, server: ProseviewServer):
    """Restart Proseview confirms in a dialog; Cancel, Esc and the overlay back out."""
    open_dashboard(page, server)
    requests: list[str] = []
    page.on("request", lambda r: requests.append(r.url) if "/api/restart" in r.url else None)
    page.locator("#activitySettingsBtn").click()
    page.evaluate("document.getElementById('restartProseviewBtn').scrollIntoView()")
    restart = page.locator("#restartProseviewBtn")
    confirm = page.locator("#restartConfirm")
    settings = page.locator("#settingsDialog")

    # Asked inline, as Delete → Confirm delete: no dialog over Settings.
    restart.click()
    expect(restart).to_have_text("Confirm restart")
    expect(confirm).to_be_visible()
    assert page.locator(".unsaved-dialog-overlay").count() == 0
    assert page.evaluate("document.activeElement.id") == "restartProseviewBtn"
    confirm.get_by_role("button", name="Cancel").click()
    assert confirm.count() == 0
    expect(restart).to_have_text("Restart")
    assert settings.is_visible()
    assert page.evaluate("document.activeElement.id") == "restartProseviewBtn"

    restart.click()
    expect(confirm).to_be_visible()
    page.keyboard.press("Escape")
    assert confirm.count() == 0
    assert settings.is_visible()

    restart.click()
    expect(confirm).to_be_visible()
    page.locator("#settingsTitle").click()
    assert confirm.count() == 0
    assert settings.is_visible()
    assert requests == []


def test_settings_restart_confirm_sends_request(page: Page, server: ProseviewServer):
    """Clicking Confirm restart (including its inner label) sends POST /api/restart."""
    open_dashboard(page, server)
    requests: list[str] = []

    def handle_restart(route):
        if route.request.method == "POST":
            requests.append(route.request.url)
        route.fulfill(
            status=200,
            content_type="application/json",
            body='{"ok": false, "error": "Blocked in test"}',
        )

    page.route("**/api/restart", handle_restart)
    page.locator("#activitySettingsBtn").click()
    page.evaluate("document.getElementById('restartProseviewBtn').scrollIntoView()")
    restart = page.locator("#restartProseviewBtn")
    confirm = page.locator("#restartConfirm")
    msg = page.locator("#restartProseviewMsg")

    restart.click()
    expect(restart).to_have_text("Confirm restart")
    expect(restart).to_have_class(re.compile(r"\bpv-confirm-armed\b"))
    expect(confirm).to_be_visible()

    restart.click()
    expect(msg).to_have_text("Blocked in test")
    assert confirm.count() == 0
    assert len(requests) == 1
    page.unroute("**/api/restart", handle_restart)


def test_settings_restart_animation_phases(page: Page, server: ProseviewServer):
    """Restart shows stopping → starting → back-online states in-row and in the floating pill."""
    open_dashboard(page, server)
    phase_gate = {"step": 0}

    def handle_restart(route):
        route.fulfill(
            status=200,
            content_type="application/json",
            body='{"ok": true}',
        )

    def handle_session(route):
        if phase_gate["step"] == 0:
            route.fulfill(
                status=200,
                content_type="application/json",
                body='{"ok": true, "current": true}',
            )
        elif phase_gate["step"] == 1:
            route.abort("connectionrefused")
        else:
            route.fulfill(
                status=200,
                content_type="application/json",
                body='{"ok": true, "current": false}',
            )

    page.route("**/api/restart", handle_restart)
    page.route("**/api/session*", handle_session)
    page.locator("#activitySettingsBtn").click()
    page.evaluate("document.getElementById('restartProseviewBtn').scrollIntoView()")
    restart = page.locator("#restartProseviewBtn")
    msg = page.locator("#restartProseviewMsg")
    pill = page.locator("#pvRestartPill")

    # Confirm twice to trigger restart.
    restart.click()
    restart.click()

    # Phase 1: stopping.
    expect(restart).to_have_class(re.compile(r"\bpv-btn-progress\b"))
    expect(restart).to_contain_text("Restarting")
    expect(msg).to_have_text("Stopping server…")
    expect(pill).to_be_visible()
    expect(pill).to_contain_text("Restarting Proseview")
    expect(pill).to_contain_text("Stopping server…")

    # Phase 2: starting (old socket dropped).
    phase_gate["step"] = 1
    expect(msg).to_have_text("Starting server…")
    expect(pill).to_contain_text("Starting server…")

    # Phase 3: ready → reload → toast.
    phase_gate["step"] = 2
    expect(restart).to_have_class(re.compile(r"\bis-ready\b"))
    expect(pill).to_have_class(re.compile(r"\bis-ready\b"))
    expect(pill).to_contain_text("Back online")
    expect(page.locator("#sidebarFileToast")).to_be_visible(timeout=5000)
    expect(page.locator("#sidebarFileToast")).to_have_text("Proseview restarted.")
    page.unroute("**/api/restart", handle_restart)
    page.unroute("**/api/session*", handle_session)


def test_settings_resize_drag_that_is_cancelled_lets_go(page: Page, server: ProseviewServer):
    """A cancelled resize drag ends: no stuck dragging state, no resizing after."""
    open_dashboard(page, server)
    page.locator("#activitySettingsBtn").click()
    handle = page.locator("#settingsDialog .settings-resize-height")
    box = handle.bounding_box()
    x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x, y + 20)
    assert "is-dragging" in (handle.get_attribute("class") or "")
    page.evaluate("""() => document.querySelector('#settingsDialog .settings-resize-height')
        .dispatchEvent(new PointerEvent('pointercancel', {pointerId: 1, bubbles: true}))""")
    assert "is-dragging" not in (handle.get_attribute("class") or "")
    height = page.evaluate("document.getElementById('settingsDialog').getBoundingClientRect().height")
    page.mouse.move(x, y - 80)
    page.mouse.up()
    assert page.evaluate("document.getElementById('settingsDialog').getBoundingClientRect().height") == height


def test_page_says_proseview_restarted_after_a_restart_reload(page: Page, server: ProseviewServer):
    """The reload after Restart Proseview shows a toast once, and only then."""
    open_dashboard(page, server)
    toast = page.locator("#sidebarFileToast")
    assert toast.is_hidden()
    page.evaluate("sessionStorage.setItem('proseview-restarted-at', String(Date.now()))")
    page.reload(wait_until="load")
    toast.wait_for(state="visible")
    assert "Proseview restarted." in toast.inner_text()
    page.reload(wait_until="load")
    assert toast.is_hidden()


@pytest.mark.allow_http_errors("/api/discuss/conversations/open")
def test_discuss_tab_shows_ai_not_connected_empty_state_without_codex(page: Page, server: ProseviewServer):
    open_scene(page, server)

    # Mock the API to simulate Codex not being installed/reachable
    def handle_route(route):
        route.fulfill(
            status=503,
            content_type="application/json",
            body='{"ok": false, "error": "Codex CLI is not installed or is not on PATH"}'
        )

    page.route("**/api/discuss/conversations/open", handle_route)

    # Click the discuss/panel button
    page.evaluate("openDiscuss(document.querySelector('#utilityTabCodex'))")
    page.wait_for_selector("#discussPanel", state="visible")
    
    # Verify the empty state renders
    page.wait_for_function("() => document.querySelector('#discussConnection').innerText.includes('Not connected')")

    log_text = page.locator("#discussLog").inner_text()
    # Named per agent now that there are two tabs, and reporting the real
    # reason rather than assuming a missing Codex CLI.
    assert "Codex is not connected" in log_text
    assert "Discuss is the main place to use AI in Proseview" in log_text
    assert "Codex CLI is not installed or is not on PATH" in log_text
    expect(page.locator("#discussLog").get_by_role("link", name="Install Codex")).to_be_visible()
    assert "npm install -g @openai/codex" in log_text
    
    # Verify the composer is hidden
    assert page.locator("#discussComposerArea").is_hidden()


def test_repository_metadata_and_bios_render_as_content_not_executable_html(
    page: Page,
    server: ProseviewServer,
):
    payload = '<img data-pv-xss src=x onerror="window.__pvXss=true">'
    scene = server.scene_path()
    scene_text = scene.read_text().replace("chapter: Chapter 1", f"chapter: '{payload}'")
    scene_text = scene_text.replace(
        "goal: Rena needs to clear a weekly ledger before the shop opens.",
        f"goal: '{payload}'",
    )
    scene.write_text(scene_text, encoding="utf-8")
    bio = server.root / "story-bible" / "characters" / "rena.md"
    bio.write_text(bio.read_text(encoding="utf-8") + "\n\n" + payload + "\n", encoding="utf-8")
    server.restart()

    page.goto(server.base_url, wait_until="load")
    assert page.locator("img[data-pv-xss]").count() == 0
    assert page.evaluate("window.__pvXss !== true")
    assert payload in page.locator("#sceneTable").inner_text()

    open_scene(page, server)
    assert payload in page.locator("#sceneFrontmatter .fm-block").inner_text()
    assert page.locator("#sceneFrontmatter img[data-pv-xss]").count() == 0
    page.locator("#sceneFrontmatter .fm-char-link", has_text="Rena").first.click()
    assert page.locator("img[data-pv-xss]").count() == 0
    assert page.evaluate("window.__pvXss !== true")
    assert payload in page.locator(".bio-card").inner_text()


def test_repository_filenames_and_editor_config_cannot_escape_their_html_contexts(
    page: Page,
    server: ProseviewServer,
):
    filename = 'evil" autofocus onfocus="window.__pvRecentXss=true.md'
    hostile = server.root / "plans" / filename
    hostile.write_text("# Hostile filename\n", encoding="utf-8")
    subprocess.run(["git", "init", "-q"], cwd=server.root, check=True)
    subprocess.run(["git", "add", "--", f"plans/{filename}"], cwd=server.root, check=True)
    subprocess.run(
        [
            "git", "-c", "user.name=Proseview E2E", "-c", "user.email=e2e@example.invalid",
            "commit", "-qm", "hostile filename fixture",
        ],
        cwd=server.root,
        check=True,
    )
    (server.root / ".proseview.yaml").write_text(
        "editor:\n"
        "  scheme: custom\n"
        '  url_template: "safe</script><script>window.__pvConfigXss=true</script>:{abs_path}"\n',
        encoding="utf-8",
    )
    server.restart()

    page.goto(server.base_url, wait_until="load")
    if page.locator(".reentry-also-more > summary").count():
        page.locator(".reentry-also-more > summary").click()
    recent = page.locator(".recent-file-link", has_text=filename)
    recent.wait_for(state="visible")
    assert recent.get_attribute("onfocus") is None
    assert recent.get_attribute("data-repo-path") == f"plans/{filename}"
    assert page.evaluate("window.__pvRecentXss !== true && window.__pvConfigXss !== true")

    recent.click()
    page.wait_for_function(
        "expected => document.getElementById('filePreviewTitle').innerText === expected",
        arg=f"plans/{filename}",
    )


def test_overview_does_not_ship_the_lexical_analysis(page: Page, server: ProseviewServer):
    """The expensive pass must not be paid at first paint.

    The Overview scene table drops the four analysis columns, and the two
    analysis charts render only once their tab is opened.
    """
    open_dashboard(page, server)

    # The header row is upper-cased by CSS, so compare case-insensitively.
    headers = [h.strip().lower() for h in page.locator("#sceneTable thead th").all_inner_texts()]
    assert headers == ["scene", "pov", "place", "status", "dialogue", "words", "running total"]
    for hidden_col in ("word variety", "keywords", "most repeated", "sentence length"):
        assert hidden_col not in headers
    for chart_id in ("presenceChart", "locationChart", "coOccurChart", "lexicalScatterChart"):
        assert page.locator(f"#{chart_id}").bounding_box() is None, \
            f"{chart_id} should not be laid out before the Analysis tab is opened"


def test_analysis_tab_loads_on_demand_and_renders_every_panel(page: Page, server: ProseviewServer):
    """End-to-end cover for the lazy Analysis tab: fetch, inject, chart."""
    open_dashboard(page, server)
    page.click('#activityBar [data-tab="analysis"]')

    page.wait_for_selector("#analysisContent:not([hidden])")
    page.wait_for_function("() => document.querySelectorAll('#analysisSceneTable tbody tr').length > 0")
    # It opens with what stands out; the full table is folded under it.
    assert page.locator("#analysisFindings .finding").count() >= 1
    page.locator("#analysisTableDetails > summary").click()

    # The four analysis columns are back on this table.
    headers = [h.strip().lower() for h in page.locator("#analysisSceneTable thead th").all_inner_texts()]
    assert headers == ["scene", "words", "word variety", "keywords", "most repeated", "dialogue", "sentence length"]

    # Book-wide lexical health is filled in from the payload, not left blank.
    assert page.locator("#analysisMattrText").inner_text().strip()
    assert page.locator("#analysisMtldText").inner_text().strip()

    for chart_id in ("presenceChart", "locationChart", "coOccurChart", "lexicalScatterChart"):
        box = page.locator(f"#{chart_id}").bounding_box()
        assert box and box["width"] > 0, f"{chart_id} did not render on the Analysis tab"

    # The tab is a real route, so a deep link lands on it directly.
    assert page.evaluate("decodeURIComponent(location.hash)") == "#/tab/analysis"


def test_deep_link_opens_a_scene_and_back_returns_to_the_dashboard(page: Page, server: ProseviewServer):
    open_dashboard(page, server)
    page.locator('#activityBar [data-tab="outline"]').click()
    page.locator(f'#sceneTable .scene-table-link[data-scene-path="{SCENE_REL}"]').click()
    page.wait_for_selector("#sceneModal", state="visible")
    # The router percent-encodes the path segment, so compare decoded.
    assert page.evaluate("decodeURIComponent(location.hash)") == f"#/scene/{SCENE_REL}"

    page.go_back()
    page.wait_for_selector("#sceneModal", state="hidden")

    # And the URL alone is enough to restore the view.
    open_scene(page, server)
    assert SCENE_REL in page.locator("#modalTitle").inner_text()


def test_routed_documents_expose_a_primary_literary_heading(
    page: Page,
    server: ProseviewServer,
):
    open_scene(page, server)
    assert page.get_by_role("main").count() == 1
    scene_main = page.get_by_role("main", name=re.compile("Opening Ledger", re.I))
    assert scene_main.count() == 1
    scene_heading = scene_main.get_by_role("heading", level=1)
    assert "Opening Ledger" in scene_heading.inner_text()
    assert SCENE_REL in scene_heading.inner_text()

    page.goto(f"{server.base_url}#/file/plans/book-plan.md", wait_until="load")
    page.wait_for_selector("#file-preview-panel", state="visible")
    file_heading = page.get_by_role("heading", level=1, name=re.compile("book-plan", re.I))
    assert file_heading.count() == 1


def test_tab_routes_survive_navigation(page: Page, server: ProseviewServer):
    open_dashboard(page, server)
    page.click("#activityBar [data-tab='tasks']")
    assert page.evaluate("location.hash") == "#/tab/tasks"

    page.reload(wait_until="load")
    page.wait_for_selector("#tab-tasks.active")
    assert page.locator("#tab-tasks").is_visible()

    # The tabs TODOs and Notes became Tasks; their old links land there.
    page.goto(f"{server.base_url}#/tab/notes", wait_until="load")
    page.wait_for_selector("#tab-tasks.active")


def test_views_open_from_the_activity_bar(page: Page, server: ProseviewServer):
    """Above 700px every view is in the activity bar on the far left: Files
    opens and closes the file browser, each view opens with its marker, and
    Settings sits at the bottom. Narrower, the bar hides and the tab strip
    and header buttons come back."""
    page.set_viewport_size({"width": 1400, "height": 900})
    open_dashboard(page, server)
    page.evaluate("setSidebarOpen(true)")
    bar = page.locator("#activityBar")
    assert bar.is_visible()
    assert not page.locator(".tab-nav").is_visible()
    assert not page.locator("#settingsOpenBtn").is_visible()
    assert not page.locator("#sidebarOpenBtn").is_visible()
    labels = bar.locator(".activity-btn").evaluate_all("els => els.map(e => e.getAttribute('aria-label'))")
    assert labels == ["Files", "Overview", "Outline", "Analysis", "Timeline", "Links", "Arcs",
                      "Plans", "Tasks", "Inspiration", "Hide labels", "Settings"]
    assert bar.locator("[data-tab='overview']").get_attribute("aria-current") == "page"

    # The file browser sits to the right of the bar; Files closes and opens it.
    bar_box = bar.bounding_box()
    assert abs(page.locator("#repoSidebar").bounding_box()["x"] - (bar_box["x"] + bar_box["width"])) <= 1
    files = bar.locator("#activityFilesBtn")
    assert files.get_attribute("aria-pressed") == "true"
    files.click()
    expect(page.locator("html")).to_have_attribute("data-sidebar", "closed")
    assert files.get_attribute("aria-pressed") == "false"
    assert page.locator("body").bounding_box()["x"] >= bar_box["width"] - 1
    files.click()
    expect(page.locator("html")).to_have_attribute("data-sidebar", "open")

    for tab in ("timeline", "plans", "tasks", "reading-room", "overview"):
        bar.locator(f"[data-tab='{tab}']").click()
        expect(page).to_have_url(re.compile(rf"#/tab/{tab}$"))
        page.wait_for_selector(f"#tab-{tab}.active")
        assert bar.locator(f"[data-tab='{tab}']").get_attribute("aria-current") == "page"
        assert bar.locator(".activity-btn.active").count() == 1

    # From a scene, a view closes the scene.
    open_scene(page, server)
    bar.locator("[data-tab='outline']").click()
    expect(page).to_have_url(re.compile(r"#/tab/outline$"))

    bar.locator("#activitySettingsBtn").click()
    page.wait_for_selector("#settingsDialog[open]")
    page.evaluate("closeSettings()")

    # Too narrow for the bar: the tab strip and header Settings are back.
    page.set_viewport_size({"width": 680, "height": 900})
    assert not bar.is_visible()
    assert page.locator(".tab-nav").is_visible()
    assert page.locator("#settingsOpenBtn").is_visible()
    page.locator(".tab-nav [data-tab='tasks']").scroll_into_view_if_needed()
    assert page.locator(".tab-nav [data-tab='tasks']").is_visible()


def test_activity_bar_labels_follow_width_and_remember_choice(page: Page, server: ProseviewServer):
    page.set_viewport_size({"width": 1400, "height": 900})
    open_dashboard(page, server)
    bar = page.locator("#activityBar")
    files_label = bar.locator("#activityFilesBtn .activity-label")
    toggle = bar.locator("#activityToggleBtn")
    expect(files_label).to_be_visible()
    expect(files_label).to_have_text("Files")
    expect(toggle).to_have_attribute("aria-expanded", "true")
    assert bar.bounding_box()["width"] == 176

    toggle.focus()
    tip = page.locator(".info-tooltip")
    expect(tip).to_contain_text("Hide labels")
    expect(tip).to_be_visible()
    page.keyboard.press("Space")
    expect(toggle).to_be_focused()
    expect(tip).to_be_hidden()
    expect(toggle).to_have_accessible_name("Show labels")
    expect(toggle).to_have_attribute("aria-expanded", "false")
    expect(files_label).to_be_hidden()
    assert bar.bounding_box()["width"] == 48
    page.reload(wait_until="load")
    expect(files_label).to_be_hidden()

    toggle.hover()
    expect(tip.locator(".info-tooltip-title")).to_have_text("Show labels")
    expect(tip).to_be_visible()
    assert tip.bounding_box()["height"] < 80

    toggle.click()
    expect(files_label).to_be_visible()
    expect(toggle).to_have_accessible_name("Hide labels")
    page.set_viewport_size({"width": 1120, "height": 900})
    expect(bar).to_be_visible()
    expect(toggle).to_be_hidden()
    expect(files_label).to_be_hidden()
    assert bar.bounding_box()["width"] == 48

    page.reload(wait_until="load")
    expect(files_label).to_be_hidden()
    page.set_viewport_size({"width": 1400, "height": 900})
    expect(files_label).to_be_visible()
    expect(toggle).to_have_attribute("aria-expanded", "true")

    # The Files control moves only the file browser.
    files = bar.get_by_role("button", name="Files", exact=True)
    files.click()
    expect(files).to_have_attribute("aria-pressed", "false")
    expect(files_label).to_be_visible()


def test_overview_ends_with_cards_for_the_other_views(page: Page, server: ProseviewServer):
    """Below Progress and Pick up, one quiet link card per view, each with a
    live fact; a view with nothing to report says so plainly."""
    page.set_viewport_size({"width": 1440, "height": 900})
    open_dashboard(page, server)
    section = page.locator("#aroundBook")
    section.scroll_into_view_if_needed()
    assert section.bounding_box()["y"] > page.locator(".overview-desk-row").bounding_box()["y"]
    cards = section.locator(".around-card:not([hidden])")
    tabs = cards.evaluate_all("els => els.map(e => e.dataset.around)")
    assert tabs == ["outline", "analysis", "timeline", "links", "arcs", "plans", "tasks", "reading-room"]
    assert all(cards.nth(i).get_attribute("href") == f"#/tab/{tab}" for i, tab in enumerate(tabs))

    fact = lambda tab: section.locator(f".around-card[data-around='{tab}'] [data-around-fact]")
    expect(fact("outline")).to_have_text(re.compile(r"^\d+ scenes in \d+ chapters$"))
    expect(fact("tasks")).to_have_text(re.compile(r"^\d+ TODOs? in your scenes$"))
    # Plans and Arcs have nothing yet: a calm line, not a big zero.
    expect(fact("plans")).to_have_text("No open plans.")
    expect(fact("arcs")).to_have_text("No arcs yet.")
    expect(section.locator(".around-card[data-around='plans'] .is-quiet")).to_have_count(1)
    expect(fact("analysis")).not_to_have_text("")

    section.locator(".around-card[data-around='timeline']").click()
    expect(page).to_have_url(re.compile(r"#/tab/timeline$"))
    page.wait_for_selector("#tab-timeline.active")


def test_todo_and_note_tabs_list_scene_annotations(page: Page, server: ProseviewServer):
    open_dashboard(page, server)

    page.click("#activityBar [data-tab='tasks']")
    page.wait_for_selector("#tab-tasks.active")
    assert "Tighten this opening beat" in page.locator("#tasksList").inner_text()
    assert "Patel should not know about the safe yet" in page.locator("#tasksList").inner_text()


def test_scene_table_sorts_by_column(page: Page, server: ProseviewServer):
    open_dashboard(page, server)
    page.locator('#activityBar [data-tab="outline"]').click()
    first_column = "#sceneTable tbody tr td:first-child"

    before = page.locator(first_column).all_inner_texts()
    page.click("#sceneTable thead th:first-child")
    after = page.locator(first_column).all_inner_texts()

    assert sorted(before) == sorted(after), "sorting must not add or drop rows"
    assert before != after, "clicking the header did not reorder the table"


def test_scene_table_third_click_returns_to_book_order(page: Page, server: ProseviewServer):
    """Ascending, descending, then back to chapters with their scenes under them."""
    open_dashboard(page, server)
    page.locator('#activityBar [data-tab="outline"]').click()
    first_column = "#sceneTable tbody tr td:first-child"
    header = "#sceneTable thead th:has-text('Words')"
    book_order = page.locator(first_column).all_inner_texts()

    page.click(header)
    assert page.locator(header).get_attribute("aria-sort") == "ascending"
    page.click(header)
    assert page.locator(header).get_attribute("aria-sort") == "descending"
    assert page.locator(first_column).all_inner_texts() != book_order
    page.click(header)
    assert page.locator(header).get_attribute("aria-sort") == "none"
    assert page.locator(first_column).all_inner_texts() == book_order


def test_scene_table_sorting_is_keyboard_operable_and_announces_direction(
    page: Page,
    server: ProseviewServer,
):
    open_dashboard(page, server)
    page.locator('#activityBar [data-tab="outline"]').click()
    first_column = "#sceneTable tbody tr td:first-child"
    before = page.locator(first_column).all_inner_texts()
    button = page.get_by_role("button", name="Sort by Scene")
    button.focus()
    page.keyboard.press("Enter")

    after = page.locator(first_column).all_inner_texts()
    assert before != after
    assert page.locator("#sceneTable thead th:first-child").get_attribute("aria-sort") in {
        "ascending",
        "descending",
    }


def test_theme_choice_survives_a_reload(page: Page, server: ProseviewServer):
    """Theme is written to localStorage and re-applied on load."""
    open_scene(page, server)
    open_scene_appearance(page)
    page.select_option("#modalThemeSelect", "dark")
    _wait_until(lambda: page.evaluate("document.documentElement.dataset.theme") == "dark")

    page.reload(wait_until="load")
    page.wait_for_function("() => !!window._PM")

    assert page.evaluate("document.documentElement.dataset.theme") == "dark"
    assert page.locator("#modalThemeSelect").input_value() == "dark"


def test_scene_toolbar_is_compact_and_exposes_grouped_actions(page: Page, server: ProseviewServer):
    open_scene(page, server)

    header = page.locator("#sceneModal .modal-header")
    box = header.bounding_box()
    assert box and box["height"] <= 52
    assert page.locator("#modalTitle").bounding_box()["width"] > 0
    assert page.get_by_role("button", name="Show or hide the scene panel").is_visible()
    assert page.get_by_role("button", name="Edit scene").is_visible()

    page.locator("#sceneAppearanceBtn").click()
    appearance = page.locator("#sceneAppearanceMenu")
    assert appearance.is_visible()
    assert page.locator("#modalFontSize").is_visible()
    assert page.locator("#modalFontSelect").is_visible()
    assert page.locator("#modalThemeSelect").is_visible()
    assert not page.locator("#modalLineNumbersBtn").is_visible()

    page.locator("#sceneMoreBtn").click()
    assert page.locator("#modalLineNumbersBtn").is_visible()
    more = page.locator("#sceneMoreMenu")
    assert more.is_visible()
    assert page.locator("#modalRefreshBtn").is_visible()
    assert page.locator("#modalEditorBtn").is_visible()
    page.keyboard.press("Escape")
    assert more.is_hidden()
    assert page.evaluate("document.activeElement.id") == "sceneMoreBtn"

    page.locator("#sceneMoreBtn").click()
    page.locator("#modalSettingsBtn").click()
    assert more.is_hidden()
    assert page.locator("#settingsDialog").is_visible()
    page.keyboard.press("Escape")
    assert page.locator("#settingsDialog").is_hidden()
    assert page.locator("#sceneModal").is_visible()


def test_scene_toolbar_visibility_mode_persists_and_has_keyboard_recovery(
    page: Page,
    server: ProseviewServer,
):
    open_scene(page, server)
    header = page.locator("#sceneModal .modal-header")
    shown_box = scene_content_box(page)

    page.locator("#sceneAppearanceBtn").click()
    page.locator("input[name='sceneToolbarMode'][value='hidden']").check()
    page.wait_for_function(
        "() => document.querySelector('#sceneModal .modal-header').dataset.toolbarHidden === 'true'"
    )
    assert page.evaluate("localStorage.getItem('proseview-scene-toolbar-mode')") == "hidden"

    page.reload(wait_until="load")
    page.wait_for_function("() => !!window._PM")
    page.wait_for_selector("#sceneModal", state="visible")
    page.wait_for_function(
        "() => document.querySelector('#sceneModal .modal-header').dataset.toolbarHidden === 'true'"
    )
    # Hiding keeps the toolbar's space, so the prose stays where it was
    # rather than shifting under the reader on every hide and reveal.
    prose_box = scene_content_box(page)
    assert shown_box and prose_box and abs(prose_box["y"] - shown_box["y"]) <= 2

    reveal_box = page.locator("#sceneToolbarReveal").bounding_box()
    assert reveal_box
    page.mouse.move(
        reveal_box["x"] + reveal_box["width"] / 2,
        reveal_box["y"] + reveal_box["height"] / 2,
    )
    page.wait_for_function(
        "() => document.querySelector('#sceneModal .modal-header').dataset.toolbarHidden === 'false'"
    )
    page.mouse.move(500, 500)
    page.wait_for_function(
        "() => document.querySelector('#sceneModal .modal-header').dataset.toolbarHidden === 'true'"
    )

    page.locator("#sceneToolbarReveal").focus()
    page.wait_for_function(
        "() => document.querySelector('#sceneModal .modal-header').dataset.toolbarHidden === 'false'"
    )
    assert page.evaluate("document.activeElement.id") == "sceneToolbarReveal"
    assert header.get_attribute("data-toolbar-mode") == "hidden"


def test_scene_toolbar_auto_hides_on_scroll_and_reveals_on_reverse_scroll(
    page: Page,
    server: ProseviewServer,
):
    open_scene(page, server, LARGE_SCENE_REL)
    scroller = page.locator("#sceneModal .modal-content")
    # Route scroll restoration retries for 260ms while the editor settles.
    page.wait_for_timeout(350)
    scroller.hover(position={"x": 400, "y": 500})
    page.mouse.wheel(0, 1400)
    page.wait_for_function(
        "() => document.querySelector('#sceneModal .modal-header').dataset.toolbarHidden === 'true'"
    )

    page.mouse.wheel(0, -500)
    page.wait_for_function(
        "() => document.querySelector('#sceneModal .modal-header').dataset.toolbarHidden === 'false'"
    )


def test_scene_toolbar_auto_mode_does_not_move_with_reduced_motion(
    page: Page,
    server: ProseviewServer,
):
    page.emulate_media(reduced_motion="reduce")
    open_scene(page, server, LARGE_SCENE_REL)
    scroller = page.locator("#sceneModal .modal-content")
    page.wait_for_timeout(350)
    scroller.evaluate(
        "node => { node.style.scrollBehavior = 'auto'; "
        "node.scrollTop = node.scrollHeight - node.clientHeight; "
        "node.dispatchEvent(new Event('scroll')); }"
    )

    assert page.locator("#sceneModal .modal-header").get_attribute("data-toolbar-hidden") == "false"


def test_focus_layout_uses_the_toolbar_visibility_state(page: Page, server: ProseviewServer):
    open_scene(page, server)

    page.keyboard.press("f")
    page.wait_for_function(
        "() => document.querySelector('#sceneModal .modal-header').dataset.toolbarHidden === 'true'"
    )
    assert page.locator("#modalFocusBtn").get_attribute("aria-pressed") == "true"

    page.keyboard.press("f")
    page.wait_for_function(
        "() => document.querySelector('#sceneModal .modal-header').dataset.toolbarHidden === 'false'"
    )
    assert page.locator("#modalFocusBtn").get_attribute("aria-pressed") == "false"


def test_focus_mode_hides_and_restores_dock_and_sidebar(page: Page, server: ProseviewServer):
    """Focus mode hides the dock and sidebar non-destructively, keeping the 48px icon bar."""
    page.set_viewport_size({"width": 1440, "height": 900})
    open_scene(page, server)
    open_scene_analysis(page)
    assert page.locator("#sceneAnalysisPane").is_visible()
    assert page.evaluate("() => document.documentElement.dataset.sidebar !== 'closed'")

    page.keyboard.press("f")
    page.wait_for_function(
        "() => document.querySelector('#sceneModal .modal-content').classList.contains('modal-focus')"
    )
    assert page.locator("#sceneModal .modal-header").get_attribute("data-toolbar-hidden") == "true"
    assert page.locator("#discussPanel").is_hidden()
    assert page.evaluate("() => document.getElementById('discussPanel').inert === true")
    assert page.evaluate("() => document.getElementById('repoSidebar').inert === true")
    assert page.evaluate("() => document.getElementById('activityBar').getBoundingClientRect().width") <= 50

    # Clicking Files in Focus opens ONLY the file sidebar (dock and toolbar stay hidden).
    page.locator("#activityFilesBtn").click()
    page.wait_for_function("() => document.documentElement.classList.contains('pv-scene-focus-sidebar')")
    assert page.evaluate("() => document.getElementById('repoSidebar').inert === false")
    assert page.locator("#discussPanel").is_hidden()
    assert page.locator("#sceneModal .modal-header").get_attribute("data-toolbar-hidden") == "true"

    # Exiting Focus restores the open Analysis dock and leaves no stale focus state.
    page.keyboard.press("f")
    page.wait_for_function("() => !document.documentElement.classList.contains('pv-scene-focus')")
    assert page.locator("#sceneAnalysisPane").is_visible()
    assert page.evaluate("() => document.getElementById('discussPanel').inert === false")
    assert page.locator("#sceneModal .modal-header").get_attribute("data-toolbar-hidden") == "false"


def test_focus_mode_leaves_a_closed_dock_closed(page: Page, server: ProseviewServer):
    open_scene(page, server)
    assert page.locator("#discussPanel").is_hidden()

    page.keyboard.press("f")
    page.keyboard.press("f")
    page.wait_for_function(
        "() => document.querySelector('#sceneModal .modal-header').dataset.toolbarHidden === 'false'"
    )
    assert page.locator("#discussPanel").is_hidden(), (
        "leaving focus mode must not conjure a panel the reader never opened"
    )


def test_scene_toolbar_mode_change_invalidates_temporary_hide_timer(
    page: Page,
    server: ProseviewServer,
):
    open_scene(page, server)
    page.evaluate("setSceneToolbarMode('hidden'); revealSceneToolbar(true)")
    page.locator("#sceneAppearanceBtn").focus()
    page.keyboard.press("Enter")
    page.locator("input[name='sceneToolbarMode'][value='pinned']").check()
    page.locator("#sceneProseHost .ProseMirror").focus()
    page.wait_for_timeout(2000)

    header = page.locator("#sceneModal .modal-header")
    assert header.get_attribute("data-toolbar-mode") == "pinned"
    assert header.get_attribute("data-toolbar-hidden") == "false"


def test_scene_toolbar_stays_single_row_with_dock_and_at_two_hundred_percent_zoom(
    page: Page,
    server: ProseviewServer,
):
    page.set_viewport_size({"width": 1400, "height": 800})
    open_scene(page, server)
    open_discuss(page)
    page.wait_for_selector("#discussPanel", state="visible")

    header = page.locator("#sceneModal .modal-header")
    box = header.bounding_box()
    assert box and box["height"] <= 52
    assert page.locator("#modalTitle").bounding_box()["width"] > 0

    page.evaluate("document.body.style.zoom = '2'")
    page.wait_for_function("() => document.documentElement.dataset.cssZoom === 'true'")
    box = header.bounding_box()
    assert box and box["height"] <= 104
    assert page.evaluate(
        "() => { const h = document.querySelector('#sceneModal .modal-header'); "
        "return h.scrollWidth <= h.clientWidth; }"
    )
    for selector in ("#sceneMoreBtn", "#sceneAppearanceBtn", "#sceneEditBtn", "#sceneBeatMapBtn"):
        action = page.locator(selector).bounding_box()
        assert action
        assert action["x"] >= 0 and action["x"] + action["width"] <= 1400

    for trigger, menu in (
        ("#sceneAppearanceBtn", "#sceneAppearanceMenu"),
        ("#sceneMoreBtn", "#sceneMoreMenu"),
    ):
        page.locator(trigger).click()
        menu_box = page.locator(menu).bounding_box()
        assert menu_box
        assert menu_box["x"] >= 0
        assert menu_box["x"] + menu_box["width"] <= 1400
        assert menu_box["y"] >= 0
        assert menu_box["y"] + menu_box["height"] <= 800
        page.keyboard.press("Escape")


def test_scene_toolbar_actions_remain_clickable_beside_compact_dock(
    page: Page,
    server: ProseviewServer,
):
    page.set_viewport_size({"width": 1024, "height": 768})
    open_scene(page, server)
    open_discuss(page)
    page.wait_for_selector("#discussPanel", state="visible")

    header = page.locator("#sceneModal .modal-header")
    assert header.bounding_box()["height"] <= 52
    assert page.evaluate(
        "() => { const h = document.querySelector('#sceneModal .modal-header'); "
        "return h.scrollWidth <= h.clientWidth; }"
    )
    page.locator("#sceneAppearanceBtn").click()
    assert page.locator("#sceneAppearanceMenu").is_visible()


def test_compact_right_dock_never_covers_scene_content_or_toolbar_controls(
    page: Page,
    server: ProseviewServer,
):
    page.set_viewport_size({"width": 1024, "height": 768})
    open_scene(page, server)
    open_discuss(page)
    page.wait_for_selector("#discussPanel", state="visible")

    geometry = page.evaluate(
        """() => {
            const dock = document.querySelector('#discussPanel').getBoundingClientRect();
            const content = document.querySelector('#sceneModal .modal-content').getBoundingClientRect();
            const controls = ['sceneAppearanceBtn', 'sceneMoreBtn'].map(id => document.getElementById(id))
                .concat([document.querySelector('#sceneModal .modal-close')]);
            return {
                dockLeft: dock.left,
                contentRight: content.right,
                controls: controls.map(control => {
                    const rect = control.getBoundingClientRect();
                    const hit = document.elementFromPoint(rect.left + rect.width / 2, rect.top + rect.height / 2);
                    return {id: control.id || 'close', right: rect.right, ownsHit: hit === control || control.contains(hit)};
                })
            };
        }"""
    )
    assert geometry["contentRight"] <= geometry["dockLeft"] + 1
    assert all(control["right"] <= geometry["dockLeft"] + 1 for control in geometry["controls"])
    assert all(control["ownsHit"] for control in geometry["controls"])


def test_one_dock_shows_one_thing_at_a_time(
    page: Page,
    server: ProseviewServer,
):
    """Switching to Codex puts the scene panes away, and the prose stays put.

    The dock is a single surface with four tabs. Two of them showing at once
    was the confusion that made the old disclosures unreadable.
    """
    page.set_viewport_size({"width": 1400, "height": 1000})
    open_scene(page, server)
    open_scene_history(page)
    open_discuss(page)
    page.wait_for_selector("#discussPanel", state="visible")
    assert page.locator("#sceneHistoryPane").is_hidden()
    assert page.locator("#sceneAnalysisPane").is_hidden()

    open_scene_analysis(page)
    assert page.locator("#sceneHistoryPane").is_hidden()
    assert page.locator("#discussLog").is_hidden()

    prose = scene_content_box(page)
    assert prose and prose["y"] < 400


def test_compact_scene_leads_with_prose_and_context_reflows_beside_the_dock(
    page: Page,
    server: ProseviewServer,
):
    page.set_viewport_size({"width": 1024, "height": 768})
    open_scene(page, server)

    prose = scene_content_box(page)
    assert prose and prose["y"] < 400, "secondary UI still pushes prose out of the opening viewport"

    open_scene_analysis(page)
    page.wait_for_selector("#discussPanel", state="visible")
    assert page.evaluate(
        "() => document.querySelector('#sceneFrontmatter .fm-block').scrollWidth "
        "<= document.querySelector('#sceneFrontmatter .fm-block').clientWidth + 1"
    )


def test_the_dock_overlays_rather_than_squeezing_the_prose_to_a_ribbon(
    page: Page,
    server: ProseviewServer,
):
    """At a wide viewport the dock splits the screen; at a narrow one it covers it.

    The rule is not a breakpoint but a question: can the reading column still
    hold the measure the reader chose? Splitting an 820px window would leave
    prose too narrow to read, so the dock overlays until it is closed.
    """
    page.set_viewport_size({"width": 1600, "height": 1000})
    open_scene(page, server)
    open_scene_analysis(page)
    page.wait_for_selector("#discussPanel", state="visible")

    assert page.evaluate("() => document.documentElement.dataset.utilityOverlay") != "true"
    wide = page.evaluate(
        "() => ({prose: document.getElementById('sceneProseHost').getBoundingClientRect(),"
        " dock: document.getElementById('discussPanel').getBoundingClientRect()})"
    )
    assert wide["prose"]["right"] <= wide["dock"]["left"] + 1, "the dock and the prose share the width"

    page.set_viewport_size({"width": 820, "height": 900})
    page.wait_for_function(
        "() => document.documentElement.dataset.utilityOverlay === 'true'"
    )
    narrow = page.evaluate(
        "() => document.getElementById('discussPanel').getBoundingClientRect().width"
    )
    assert narrow > 700, "the dock takes the window rather than halving it"

    # The point of overlaying: the prose underneath keeps its measure instead of
    # reflowing to a ribbon, so closing the dock costs no relayout.
    covered = page.locator("#sceneProseHost").bounding_box()
    assert covered and covered["width"] >= 700

    page.evaluate("() => closeScenePanel()")
    page.wait_for_selector("#discussPanel", state="hidden")
    page.wait_for_function(
        "() => document.documentElement.dataset.utilityOverlay !== 'true'"
    )
    prose = scene_content_box(page)
    assert prose and prose["y"] < 400 and prose["width"] > 400
    assert page.evaluate("() => getComputedStyle(document.body).marginRight") == "0px"


def test_switching_theme_does_not_raise(page: Page, server: ProseviewServer):
    """Re-theming the charts must not throw.

    Regression guard: this used to recurse to a stack overflow because the
    theme was written through Chart.js's resolved options proxy rather than the
    raw config. Charts must still repaint, so assert both.
    """
    errors: list[str] = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))

    open_scene(page, server)
    open_scene_appearance(page)
    for theme in ("dark", "docsify", "hopscotch", "light"):
        page.select_option("#modalThemeSelect", theme)
        _wait_until(lambda t=theme: page.evaluate("document.documentElement.dataset.theme") == t)

    assert not errors, f"switching theme raised: {errors}"

    # Charts live behind the modal, so close it before checking they repainted
    # rather than being torn down by the re-theme.
    page.click("#sceneModal .modal-close")
    page.wait_for_selector("#sceneModal", state="hidden")
    box = page.locator("#tab-overview").bounding_box()
    assert box and box["width"] > 0, "dashboard did not survive the theme switch"


@pytest.mark.parametrize("font", ["reader", "literary", "inter", "georgia", "baskerville", "sans", "mono"])
def test_every_font_choice_survives_a_reload(page: Page, server: ProseviewServer, font: str):
    """All seven fonts, because the boot allow-list once knew only four.

    Inter, Georgia, and Baskerville were accepted by the picker, written to
    localStorage, then silently rejected on load and reset to Reader.
    """
    open_scene(page, server)
    open_scene_appearance(page)
    page.select_option("#modalFontSelect", font)
    _wait_until(lambda: page.evaluate("document.documentElement.dataset.font") == font)

    page.reload(wait_until="load")
    page.wait_for_function("() => !!window._PM")

    assert page.evaluate("document.documentElement.dataset.font") == font
    assert page.locator("#modalFontSelect").input_value() == font


#: Every editorial pass, and the CSS class its marks carry. Mirrors
#: ``PASS_CLASSES`` in ``00-state.js``; a rename there should fail these tests.
PASS_CLASSES = {
    "passive_voice": "hl-passive",
    "filter_verbs": "hl-filter",
    "crutch_words": "hl-crutch",
    "hyperbole": "hl-hyperbole",
    "lyrical": "hl-lyrical",
    "sensory": "hl-sensory",
    "sentence_starts": "hl-openings",
    "repeats": "hl-repeat",
    "first_person": "hl-first-person",
    "echoes": "hl-echo",
    "sticky_sentences": "hl-sticky",
    "dialogue_tags": "hl-dialogue-tag",
    "dialogue": "hl-dialogue",
}
#: Passes folded under "More checks", which has to be opened to reach them.
MORE_PASSES = {"lyrical", "hyperbole"}


def _scene_with_hits(server: ProseviewServer, pass_name: str) -> str:
    """Pick the scene where *pass_name* fires hardest.

    Chosen from the server's own highlight payload rather than hard-coded, so
    the test follows the fixture instead of silently going vacuous when the
    prose changes.
    """
    highlights = server.get_json("/data.json")["highlightsByPath"]

    def hits(entry: dict) -> int:
        value = entry["highlights"].get(pass_name, 0)
        return len(value) if hasattr(value, "__len__") else int(value or 0)

    best = max(highlights.items(), key=lambda kv: hits(kv[1]))
    assert hits(best[1]) > 0, f"no fixture scene exercises the {pass_name} pass"
    return best[0]


@pytest.mark.parametrize("pass_name", list(PASS_CLASSES))
def test_every_highlight_pass_marks_the_prose(page: Page, shared_server: ProseviewServer, pass_name: str):
    """Every pass, each on a scene that actually triggers it."""
    css = PASS_CLASSES[pass_name]
    scene = _scene_with_hits(shared_server, pass_name)

    open_scene(page, shared_server, scene)
    open_scene_analysis(page)
    marks = page.locator(f"#sceneProseHost .{css}")
    assert marks.count() == 0, f"{pass_name} marks rendered before the pass was enabled"

    toggle = page.locator(f"#pass-row-{pass_name}")
    if pass_name in MORE_PASSES:
        assert not toggle.is_visible(), "the off-by-default checks start folded away"
        # Marks may arrive and redraw the list before the toggle event fires,
        # or between finding the summary and clicking it: do both in one step.
        page.evaluate(
            "() => { document.querySelector('#scenePassMore > summary').click();"
            " refreshScenePassList(paths[curIdx]); }"
        )
    toggle.wait_for(state="visible")
    toggle.click()

    _wait_until(
        lambda: toggle.get_attribute("aria-pressed") == "true",
        message=f"{pass_name} row did not activate",
    )
    # The row lighting up is not the feature; the marks are.
    _wait_until(
        lambda: marks.count() > 0,
        message=f"{pass_name} enabled but no .{css} marks rendered in {scene}",
    )


def test_highlight_pass_choice_persists_across_a_reload(page: Page, shared_server: ProseviewServer):
    open_scene(page, shared_server)
    open_scene_analysis(page)
    page.click("#pass-row-repeats")
    _wait_until(lambda: page.locator("#sceneProseHost .hl-repeat").count() > 0)

    page.reload(wait_until="load")
    page.wait_for_selector("#sceneProseHost .ProseMirror")

    open_scene_analysis(page)
    assert page.locator("#pass-row-repeats").get_attribute("aria-pressed") == "true"
    _wait_until(
        lambda: page.locator("#sceneProseHost .hl-repeat").count() > 0,
        message="pass was remembered but its marks were not re-rendered",
    )


def test_clear_all_turns_every_active_pass_off(page: Page, shared_server: ProseviewServer):
    open_scene(page, shared_server)
    open_scene_analysis(page)
    page.click("#pass-row-repeats")
    page.click("#scenePassMore > summary")
    page.click("#pass-row-sensory")
    _wait_until(lambda: page.locator("#sceneProseHost .hl-repeat").count() > 0)

    assert page.locator("#scenePassAllBtn").evaluate("el => getComputedStyle(el).visibility") == "visible"
    page.click("#scenePassAllBtn")

    _wait_until(
        lambda: page.locator("#sceneProseHost .hl-repeat").count() == 0
        and page.locator("#sceneProseHost .hl-sensory").count() == 0,
        message="Clear did not remove the rendered marks",
    )


def test_highlight_passes_are_keyboard_toggle_buttons(page: Page, shared_server: ProseviewServer):
    open_scene(page, shared_server, _scene_with_hits(shared_server, "repeats"))
    open_scene_analysis(page)
    toggle = page.locator("#pass-row-repeats")
    assert toggle.get_attribute("aria-pressed") == "false"
    toggle.focus()
    page.keyboard.press("Space")
    _wait_until(lambda: page.locator("#sceneProseHost .hl-repeat").count() > 0)
    assert toggle.get_attribute("aria-pressed") == "true"


def test_repo_tree_previews_a_non_manuscript_file(page: Page, server: ProseviewServer):
    page.goto(f"{server.base_url}#/file/plans/book-plan.md", wait_until="load")
    page.wait_for_selector("#file-preview-panel", state="visible")

    assert "book-plan.md" in page.locator("#filePreviewTitle").inner_text()
    assert page.locator("#filePreviewBody").inner_text().strip()


def test_repo_tree_opens_files_and_finds_folders_across_the_book(page: Page, server: ProseviewServer):
    (server.root / "exports/empty-archive").mkdir(parents=True)
    (server.root / "book-notes.md").write_text("Workspace notes.\n", encoding="utf-8")
    server.restart()
    open_dashboard(page, server)

    tree = page.get_by_role("tree", name="Repository files")
    expect(tree.locator('.dir-toggle[data-path="manuscript"]')).to_have_attribute("aria-expanded", "true")
    expect(tree.locator('.dir-toggle[data-path="scripts"]')).to_have_attribute("aria-expanded", "false")
    assert page.locator("#sidebarFooter").count() == 0

    tree.get_by_role("treeitem", name="book-notes.md", exact=True).click()
    expect(page.locator("#filePreviewBody")).to_contain_text("Workspace notes.")
    expect(tree.locator('.file-link[data-path="book-notes.md"]')).to_have_attribute("aria-current", "page")
    tree.get_by_role("treeitem", name="scripts", exact=True).click()
    tree.get_by_role("treeitem", name="check_continuity.py", exact=True).press("Enter")
    expect(page.locator("#filePreviewBody")).to_contain_text("def check_continuity")

    page.keyboard.press("ControlOrMeta+k")
    search_for(page, "empty-archive")
    page.keyboard.press("Enter")
    expect(tree.get_by_role("treeitem", name="empty-archive", exact=True)).to_be_focused()
    expect(page.locator("#filePreviewTitle")).to_have_text("scripts/check_continuity.py")


def test_repo_tree_supports_keyboard_traversal_and_activation(page: Page, server: ProseviewServer):
    open_dashboard(page, server)
    tree = page.get_by_role("tree", name="Repository files")
    first = tree.get_by_role("treeitem").first
    first.focus()
    first_text = first.inner_text()
    page.keyboard.press("ArrowDown")
    assert page.evaluate("document.activeElement.getAttribute('role')") == "treeitem"
    assert page.evaluate("document.activeElement.innerText") != first_text

    page.keyboard.press("ArrowRight")
    file_item = tree.locator(".file-link:visible").first
    file_item.focus()
    expected_path = file_item.get_attribute("data-scene-path") or file_item.get_attribute("data-path")
    page.keyboard.press("Enter")
    page.wait_for_function("() => ['scene', 'file'].includes(document.documentElement.dataset.view)")
    assert expected_path and expected_path in page.evaluate("decodeURIComponent(location.hash)")


# The file menu names the reveal item for the computer the server runs on.
REVEAL_LABEL = (
    "Reveal in Finder" if sys.platform == "darwin"
    else "Reveal in File Explorer" if sys.platform.startswith("win")
    else "Open containing folder"
)


def test_file_explorer_copies_absolute_and_repository_relative_paths(
    page: Page,
    server: ProseviewServer,
):
    open_dashboard(page, server)
    page.evaluate(
        """() => Object.defineProperty(navigator, 'clipboard', {
            configurable: true,
            value: {writeText: text => { window.__sidebarCopiedPath = text; return Promise.resolve(); }}
        })"""
    )
    page.locator('#sidebarTree .dir-toggle[data-path="plans"]').click()
    relative = "plans/book-plan.md"
    row = page.locator(f'#sidebarTree .file-link[data-path="{relative}"]')

    row.click(button="right")
    menu = page.locator("#sidebarContextMenu")
    assert menu.get_by_role("menuitem").all_inner_texts() == [
        "Open in new tab", "Copy URL", "Mention in chat", "Open in VS Code", REVEAL_LABEL, "Copy path", "Copy relative path", "Rename", "Delete…"
    ]
    menu.get_by_role("menuitem", name="Copy URL", exact=True).click()
    page.wait_for_function("value => window.__sidebarCopiedPath && window.__sidebarCopiedPath.includes(value)", arg="#/file/plans%2Fbook-plan.md")
    assert page.locator("#sidebarFileToast").inner_text() == "Copied URL."

    row.click(button="right")
    with page.expect_popup() as popup_info:
        menu.get_by_role("menuitem", name="Open in new tab", exact=True).click()
    new_page = popup_info.value
    assert "#/file/plans%2Fbook-plan.md" in new_page.url or "#/file/plans/book-plan.md" in new_page.url
    new_page.close()

    row.click(button="right")
    menu.get_by_role("menuitem", name="Copy relative path", exact=True).click()
    page.wait_for_function("value => window.__sidebarCopiedPath === value", arg=relative)
    assert page.locator("#sidebarFileToast").inner_text() == "Copied relative path."

    row.click(button="right")
    menu.get_by_role("menuitem", name="Copy path", exact=True).click()
    absolute = str((server.root / relative).resolve())
    page.wait_for_function("value => window.__sidebarCopiedPath === value", arg=absolute)
    assert page.locator("#sidebarFileToast").inner_text() == "Copied path."
    assert page.evaluate("document.activeElement.getAttribute('aria-label')") == "More actions for book-plan.md"

    page.locator('#sidebarTree .dir-toggle[data-path="manuscript/ch01"]').click()
    scene_row = page.locator(f'#sidebarTree .file-link[data-scene-path="{SCENE_REL}"]')
    scene_row.click(button="right")
    menu.get_by_role("menuitem", name="Copy URL", exact=True).click()
    page.wait_for_function("value => window.__sidebarCopiedPath && window.__sidebarCopiedPath.includes(value)", arg="#/scene/ch01%2F01-opening.md")
    assert page.locator("#sidebarFileToast").inner_text() == "Copied URL."

    page.evaluate(
        """() => {
            navigator.clipboard.writeText = () => Promise.reject(new Error('denied'));
            document.execCommand = command => {
                if (command !== 'copy') return false;
                window.__sidebarLegacyCopiedPath = document.activeElement.value;
                return true;
            };
        }"""
    )
    row.click(button="right")
    menu.get_by_role("menuitem", name="Copy relative path", exact=True).click()
    page.wait_for_function("value => window.__sidebarLegacyCopiedPath === value", arg=relative)
    assert page.locator("#sidebarFileToast").inner_text() == "Copied relative path."

    page.evaluate("document.execCommand = () => false")
    row.click(button="right")
    menu.get_by_role("menuitem", name="Copy path", exact=True).click()
    page.wait_for_function(
        "() => document.getElementById('sidebarFileToast').textContent.startsWith('Could not copy path.')"
    )
    toast = page.locator("#sidebarFileToast")
    assert toast.get_attribute("role") == "alert"
    assert page.evaluate("document.activeElement.getAttribute('aria-label')") == "More actions for book-plan.md"


def test_file_explorer_option_right_click_leaves_the_browser_menu(page: Page, server: ProseviewServer):
    open_dashboard(page, server)
    page.evaluate(
        """() => window.addEventListener('contextmenu', e => {
            window.__nativeMenu = !e.defaultPrevented;
            window.__menuTarget = e.target.className;
        })"""
    )
    page.locator('#sidebarTree .dir-toggle[data-path="plans"]').click()
    row = page.locator('#sidebarTree .file-link[data-path="plans/book-plan.md"]')
    menu = page.locator("#sidebarContextMenu")

    row.click(button="right", modifiers=["Alt"])
    assert page.evaluate("window.__nativeMenu") is True
    assert page.evaluate("window.__menuTarget") == "view-link-overlay"
    href = page.locator(".view-link-overlay").get_attribute("href")
    assert href.endswith("#/file/plans%2Fbook-plan.md") or href.endswith("#/file/plans/book-plan.md")
    assert not menu.is_visible()

    # A plain right-click in the same spot, with the link still over the row,
    # gets Proseview's menu again.
    box = row.bounding_box()
    page.mouse.click(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2, button="right")
    assert page.evaluate("window.__nativeMenu") is False
    assert menu.is_visible()
    assert page.locator(".view-link-overlay").count() == 0


def test_file_explorer_creates_an_empty_scene_and_opens_it_for_editing(
    page: Page,
    server: ProseviewServer,
):
    open_dashboard(page, server)
    page.get_by_role("button", name="Create a file or folder").click()
    menu = page.get_by_role("menu")
    assert menu.get_by_role("menuitem").all_inner_texts() == ["New file", "New folder"]
    menu.get_by_role("menuitem", name="New file", exact=True).click()

    dialog = page.get_by_role("dialog", name="New file")
    dialog.get_by_label("Name").fill("03-new-arrival")
    dialog.get_by_label("Location").select_option("manuscript/ch01")
    assert "manuscript/ch01/03-new-arrival.md" in dialog.locator("#sidebarCreatePreview").inner_text()
    dialog.get_by_role("button", name="Create", exact=True).click()

    page.wait_for_function(
        "() => location.hash === '#/scene/ch01%2F03-new-arrival.md' && window._pmEditMode === true"
    )
    assert (server.root / "manuscript/ch01/03-new-arrival.md").read_bytes() == b""
    assert page.locator("#sceneModal").is_visible()


def test_file_explorer_folder_menu_renames_and_trashes_nonempty_folders(
    page: Page,
    server: ProseviewServer,
):
    open_dashboard(page, server)
    tree = page.get_by_role("tree", name="Repository files")
    story_bible = tree.locator('.dir-toggle').filter(has_text=re.compile(r"^story-bible$")).first
    story_bible.click()
    story_bible.click(button="right")
    root_menu = page.locator("#sidebarContextMenu")
    assert root_menu.get_by_role("menuitem").all_inner_texts() == [
        "New file here", "New folder here", "Mention in chat", "Open in VS Code", REVEAL_LABEL,
        "Copy path", "Copy relative path",
    ]
    root_menu.get_by_role("menuitem", name="New folder here").click()

    create_folder = page.get_by_role("dialog", name="New folder")
    assert create_folder.get_by_label("Location").input_value() == "story-bible"
    create_folder.get_by_label("Name").fill("Locations")
    create_folder.get_by_role("button", name="Create", exact=True).click()
    page.wait_for_function(
        "() => !!document.querySelector('#sidebarTree .dir-toggle + .sidebar-row-more[aria-label=\"More actions for Locations\"]')"
    )

    locations = tree.locator('.dir-toggle').filter(has_text=re.compile(r"^Locations$")).first
    locations.click(button="right")
    page.locator("#sidebarContextMenu").get_by_role("menuitem", name="New file here").click()
    create_file = page.get_by_role("dialog", name="New file")
    assert create_file.get_by_label("Location").input_value() == "story-bible/Locations"
    create_file.get_by_label("Name").fill("market")
    create_file.get_by_role("button", name="Create", exact=True).click()
    page.wait_for_function("() => location.hash === '#/file/story-bible%2FLocations%2Fmarket.md'")
    assert (server.root / "story-bible/Locations/market.md").read_bytes() == b""

    locations = tree.locator('.dir-toggle').filter(has_text=re.compile(r"^Locations$")).first
    locations.click(button="right")
    page.locator("#sidebarContextMenu").get_by_role("menuitem", name="Rename").click()
    rename = page.get_by_label("New name for Locations")
    rename.fill("Places")
    rename.press("Enter")
    page.wait_for_function(
        "() => !!document.querySelector('#sidebarTree .dir-toggle + .sidebar-row-more[aria-label=\"More actions for Places\"]')"
    )
    assert (server.root / "story-bible/Places/market.md").read_bytes() == b""

    places = tree.locator('.dir-toggle').filter(has_text=re.compile(r"^Places$")).first
    places.click(button="right")
    delete_item = page.locator("#sidebarContextMenu").get_by_role("menuitem", name="Delete…")
    assert ".proseview/trash" in delete_item.get_attribute("title")
    delete_item.click()
    # Inline two-step: the item asks again in place, the menu stays open,
    # and Escape backs out without deleting.
    armed = page.locator('#sidebarContextMenu [data-action="delete"]')
    assert armed.inner_text() == "Move folder and contents to trash"
    page.keyboard.press("Escape")
    assert armed.inner_text() == "Delete…"
    assert (server.root / "story-bible/Places").exists()
    armed.click()
    armed.click()
    page.wait_for_function(
        "() => ![...document.querySelectorAll('#sidebarTree .dir-toggle')].some(el => el.textContent === 'Places')"
    )
    assert not (server.root / "story-bible/Places").exists()
    trashed = list((server.root / ".proseview/trash").rglob("Places/market.md"))
    assert len(trashed) == 1 and trashed[0].read_bytes() == b""


def test_file_explorer_keeps_open_folders_open_after_a_change(page: Page, server: ProseviewServer):
    """A change reloads the page; the folders the writer had open stay open."""
    open_dashboard(page, server)
    tree = page.get_by_role("tree", name="Repository files")
    tree.get_by_role("treeitem", name="story-bible", exact=True).click()
    characters = tree.locator(".dir-toggle").filter(has_text=re.compile(r"^characters$")).first
    characters.click()
    assert characters.get_attribute("aria-expanded") == "true"

    tree.locator(".file-link").filter(has_text=re.compile(r"^lowe\.md$")).first.click(button="right")
    page.locator("#sidebarContextMenu").get_by_role("menuitem", name="Delete…").click()
    page.locator("#sidebarContextMenu").get_by_role("menuitem", name="Move to trash").click()
    page.wait_for_function(
        "() => ![...document.querySelectorAll('#sidebarTree .file-link')].some(el => el.textContent === 'lowe.md')"
    )
    assert not (server.root / "story-bible/characters/lowe.md").exists()
    characters = tree.locator(".dir-toggle").filter(has_text=re.compile(r"^characters$")).first
    # The reloaded page reopens it once its tree is drawn, which a busy
    # machine (a parallel run) can take a moment over.
    expect(characters).to_have_attribute("aria-expanded", "true")
    assert characters.locator("xpath=..").evaluate("li => li.classList.contains('expanded')")


def test_file_creation_never_discards_a_dirty_scene_without_confirmation(
    page: Page,
    server: ProseviewServer,
):
    open_scene(page, server)
    enter_edit_mode(page)
    append_to_paragraph(page, "The loft smelled of cold coffee", " Unsaved sidebar test.")

    page.get_by_role("button", name="Create a file or folder").click()
    page.get_by_role("menuitem", name="New folder", exact=True).click()

    unsaved = page.get_by_role("dialog", name="Unsaved changes")
    unsaved.wait_for(state="visible")
    unsaved.get_by_role("button", name="Cancel").click()
    assert page.get_by_role("dialog", name="New folder").is_hidden()
    assert page.evaluate("window._pmEditMode && window._pmDirty")
    assert not (server.root / "story-bible/Should not exist").exists()


def test_repo_tree_auto_reveal_keeps_expansion_semantics_in_sync(
    page: Page,
    server: ProseviewServer,
):
    open_scene(page, server)
    tree = page.get_by_role("tree", name="Repository files")
    tree.wait_for(state="visible")
    expanded = tree.locator("li.expanded > .dir-toggle")
    assert expanded.count() > 0
    assert all(value == "true" for value in expanded.evaluate_all(
        "items => items.map(item => item.getAttribute('aria-expanded'))"
    ))


def test_file_explorer_uses_roomy_targets_and_coherent_vector_icons(
    page: Page,
    server: ProseviewServer,
):
    """The file tree belongs beside the manuscript, not in a 20px code gutter."""
    page.set_viewport_size({"width": 1400, "height": 1000})
    open_dashboard(page, server)
    tree = page.get_by_role("tree", name="Repository files")
    tree.locator(".dir-toggle:visible").filter(has_text=re.compile(r"^ch01$")).click()
    tree.locator(f'.file-link[data-scene-path="{SCENE_REL}"]').click()
    page.wait_for_selector("#sceneModal", state="visible")
    page.wait_for_selector("#sidebarTree .file-link.active", state="visible")

    measurements = page.evaluate(
        """() => {
            const rows = [...document.querySelectorAll('#sidebarTree [role="treeitem"]')]
                .filter(el => el.getClientRects().length);
            const nodeIcons = [...document.querySelectorAll('#sidebarTree .sidebar-node-icon')]
                .filter(el => el.getClientRects().length);
            const firstStyle = getComputedStyle(rows[0]);
            const active = document.querySelector('#sidebarTree .file-link.active');
            const activeStyle = getComputedStyle(active);
            const activeMarker = getComputedStyle(active, '::before');
            const close = document.querySelector('.sidebar-close-btn').getBoundingClientRect();
            const title = getComputedStyle(document.querySelector('.sidebar-title'));
            return {
                rowHeights: rows.map(el => el.getBoundingClientRect().height),
                fontFamily: firstStyle.fontFamily,
                fontSize: parseFloat(firstStyle.fontSize),
                iconCount: nodeIcons.length,
                iconSizes: nodeIcons.map(el => {
                    const box = el.getBoundingClientRect();
                    return [box.width, box.height];
                }),
                iconsDecorative: nodeIcons.every(el => el.getAttribute('aria-hidden') === 'true'),
                close: [close.width, close.height],
                titleFont: title.fontFamily,
                titleSize: parseFloat(title.fontSize),
                activeBackground: activeStyle.backgroundColor,
                activeWeight: parseInt(activeStyle.fontWeight, 10),
                activeMarkerWidth: parseFloat(activeMarker.width),
                activeMarkerContent: activeMarker.content,
                horizontalOverflow: document.documentElement.scrollWidth > document.documentElement.clientWidth,
            };
        }"""
    )

    assert min(measurements["rowHeights"]) >= 32
    assert measurements["fontSize"] >= 13
    assert "mono" not in measurements["fontFamily"].lower()
    assert measurements["iconCount"] >= len(measurements["rowHeights"])
    assert all(width >= 18 and height >= 18 for width, height in measurements["iconSizes"]), measurements["iconSizes"]
    assert measurements["iconsDecorative"]
    assert min(measurements["close"]) >= 34
    assert measurements["titleSize"] >= 16
    assert any(name in measurements["titleFont"] for name in ("Iowan", "Palatino", "Georgia"))
    assert measurements["activeBackground"] not in ("rgba(0, 0, 0, 0)", "transparent")
    assert measurements["activeWeight"] >= 600
    assert measurements["activeMarkerWidth"] >= 3
    assert measurements["activeMarkerContent"] != "none"
    assert not measurements["horizontalOverflow"]

    assert page.locator(".sidebar-close-btn .sidebar-chrome-icon").count() == 1
    assert page.locator("#sidebarOpenBtn .sidebar-chrome-icon").count() == 1
    assert page.locator("#modalSidebarBtn .sidebar-chrome-icon").count() == 1

    page.evaluate("selectTheme('dark')")
    assert page.locator("#sidebarTree .file-link.active").is_visible()
    assert not page.evaluate(
        "document.documentElement.scrollWidth > document.documentElement.clientWidth"
    )


def test_file_explorer_collapse_all_closes_every_folder(page: Page, server: ProseviewServer):
    """Collapse all closes nested folders, keeps focus, and keeps a visible tab stop."""
    open_dashboard(page, server)
    tree = page.get_by_role("tree", name="Repository files")
    tree.locator(".dir-toggle:visible").filter(has_text=re.compile(r"^ch01$")).click()
    scene = tree.locator(f'.file-link[data-scene-path="{SCENE_REL}"]')
    scene.focus()
    page.keyboard.press("ArrowDown")
    page.keyboard.press("ArrowUp")

    button = page.get_by_role("button", name="Collapse all folders")
    expect(button).to_have_attribute("aria-disabled", "false")
    button.focus()
    page.keyboard.press("Enter")

    assert page.locator("#sidebarTree li.expanded").count() == 0
    assert page.locator('#sidebarTree .dir-toggle[aria-expanded="true"]').count() == 0
    expect(button).to_have_attribute("aria-disabled", "true")
    expect(button).to_be_focused()
    stops = page.locator('#sidebarTree [role="treeitem"][tabindex="0"]')
    expect(stops).to_have_count(1)
    expect(stops).to_be_visible()

    tree.locator(".dir-toggle:visible").first.click()
    expect(button).to_have_attribute("aria-disabled", "false")


def test_file_explorer_collapse_all_keeps_current_scene_then_closes_it(page: Page, server: ProseviewServer):
    """First press leaves the open scene's folders; a second press closes those too."""
    open_dashboard(page, server)
    tree = page.get_by_role("tree", name="Repository files")
    tree.get_by_role("treeitem", name="plans", exact=True).click()
    tree.locator(".dir-toggle:visible").filter(has_text=re.compile(r"^ch01$")).click()
    tree.locator(f'.file-link[data-scene-path="{SCENE_REL}"]').click()
    page.wait_for_selector("#sceneModal", state="visible")
    active = page.locator("#sidebarTree .file-link.active")
    expect(active).to_be_visible()
    open_before = page.locator("#sidebarTree li.expanded").count()

    button = page.get_by_role("button", name="Collapse all folders")
    button.click()
    expect(active).to_be_visible()
    kept = page.locator("#sidebarTree li.expanded").count()
    assert 0 < kept <= open_before
    assert page.evaluate(
        "[...document.querySelectorAll('#sidebarTree li.expanded')]"
        ".every(li => li.contains(document.querySelector('#sidebarTree .file-link.active')))"
    )
    expect(button).to_have_attribute("aria-disabled", "false")

    button.click()
    expect(page.locator("#sidebarTree li.expanded")).to_have_count(0)
    expect(button).to_have_attribute("aria-disabled", "true")


def test_file_explorer_alt_click_toggles_whole_subtree(page: Page, server: ProseviewServer):
    """Alt-clicking a folder opens or closes every folder inside it."""
    open_dashboard(page, server)
    page.get_by_role("button", name="Collapse all folders").click()
    tree = page.get_by_role("tree", name="Repository files")
    manuscript = tree.locator(".dir-toggle").filter(has_text=re.compile(r"^manuscript$"))
    manuscript.click(modifiers=["Alt"])
    nested = manuscript.locator("xpath=..").locator("li > .dir-toggle")
    assert nested.count() >= 2
    for i in range(nested.count()):
        expect(nested.nth(i)).to_have_attribute("aria-expanded", "true")
    expect(tree.locator(f'.file-link[data-scene-path="{SCENE_REL}"]')).to_be_visible()

    manuscript.click(modifiers=["Alt"])
    expect(manuscript).to_have_attribute("aria-expanded", "false")
    manuscript.click()
    for i in range(nested.count()):
        expect(nested.nth(i)).to_have_attribute("aria-expanded", "false")


def test_file_explorer_remembers_open_folders_across_reloads(page: Page, server: ProseviewServer):
    """The folders left open are the ones shown after a refresh."""
    open_dashboard(page, server)
    tree = page.get_by_role("tree", name="Repository files")
    page.get_by_role("button", name="Collapse all folders").click()
    tree.locator(".dir-toggle").filter(has_text=re.compile(r"^manuscript$")).click()
    tree.locator(".dir-toggle:visible").filter(has_text=re.compile(r"^ch01$")).click()

    page.reload()
    page.wait_for_selector("#sidebarTree [role=treeitem]")
    open_paths = page.evaluate(
        "[...document.querySelectorAll('#sidebarTree li.expanded > .dir-toggle')].map(t => t.textContent)"
    )
    assert sorted(open_paths) == ["ch01", "manuscript"]


def test_file_explorer_icons_distinguish_file_types(page: Page, server: ProseviewServer):
    """File explorer icons resolve specifically by file format / extension."""
    open_dashboard(page, server)
    page.wait_for_selector("#sidebarTree", state="visible")

    # In the test repo, verify file-type icons are rendered
    icon_classes = page.evaluate(
        """() => {
            const icons = [...document.querySelectorAll('#sidebarTree .file-link .sidebar-node-icon')];
            return icons.map(el => [...el.classList]);
        }"""
    )
    assert len(icon_classes) >= 1
    # Check that scene icons and specific type icons exist
    has_scene = any("sidebar-scene-icon" in classes for classes in icon_classes)
    assert has_scene, f"Expected at least one scene icon in sidebar, found: {icon_classes}"

    # Verify that sidebarFileType maps extensions accurately
    type_checks = page.evaluate(
        """() => {
            return {
                scene: sidebarFileType({ is_scene: true, name: 'scene.md' }),
                md: sidebarFileType({ is_scene: false, name: 'notes.md' }),
                txt: sidebarFileType({ is_scene: false, name: 'scratch.txt' }),
                yaml: sidebarFileType({ is_scene: false, name: '.proseview.yaml' }),
                json: sidebarFileType({ is_scene: false, name: 'data.json' }),
                img: sidebarFileType({ is_scene: false, name: 'map.png' }),
                pdf: sidebarFileType({ is_scene: false, name: 'proof.pdf' }),
                audio: sidebarFileType({ is_scene: false, name: 'voice.m4a' }),
                data: sidebarFileType({ is_scene: false, name: 'goals.csv' }),
                code: sidebarFileType({ is_scene: false, name: 'build.py' }),
                fallback: sidebarFileType({ is_scene: false, name: 'unknown.xyz' })
            };
        }"""
    )
    assert type_checks == {
        "scene": "scene",
        "md": "markdown",
        "txt": "text",
        "yaml": "yaml",
        "json": "json",
        "img": "image",
        "pdf": "pdf",
        "audio": "audio",
        "data": "data",
        "code": "code",
        "fallback": "file",
    }


def test_discuss_and_group_cards_real_estate_and_user_bubble(page: Page, server: ProseviewServer):
    """Verify discuss & group cards eliminate wasted real estate, use full width, tight 6px margins, and calm meta."""
    open_dashboard(page, server)

    styles = page.evaluate(
        """() => {
            const host = document.createElement('div');
            host.className = 'discuss-log';
            document.body.appendChild(host);

            const assistantCard = document.createElement('div');
            assistantCard.className = 'discuss-message chat-message-card assistant';
            const assistantHeader = document.createElement('div');
            assistantHeader.className = 'discuss-message-label chat-message-header';
            const aName = document.createElement('span');
            aName.className = 'chat-message-name';
            aName.textContent = 'Claude';
            assistantHeader.appendChild(aName);
            const aMeta = _buildMessageMeta(1700000000, 2400);
            if (aMeta) assistantHeader.appendChild(aMeta);
            assistantCard.appendChild(assistantHeader);
            host.appendChild(assistantCard);

            const userCard = document.createElement('div');
            userCard.className = 'discuss-message chat-message-card user';
            const userHeader = document.createElement('div');
            userHeader.className = 'discuss-message-label chat-message-header';
            const uName = document.createElement('span');
            uName.className = 'chat-message-name';
            uName.textContent = 'Me';
            userHeader.appendChild(uName);
            const uMeta = _buildMessageMeta(1700000000, null);
            if (uMeta) userHeader.appendChild(uMeta);
            userCard.appendChild(userHeader);
            host.appendChild(userCard);

            const aComputed = window.getComputedStyle(assistantCard);
            const uComputed = window.getComputedStyle(userCard);
            const aHeaderComputed = window.getComputedStyle(assistantHeader);

            const res = {
                assistantPadding: aComputed.padding,
                assistantMarginBottom: aComputed.marginBottom,
                assistantBorderLeftWidth: aComputed.borderLeftWidth,
                assistantHeaderDisplay: aHeaderComputed.display,
                assistantHeaderJustify: aHeaderComputed.justifyContent,
                userBorderRightWidth: uComputed.borderRightWidth,
                userMarginBottom: uComputed.marginBottom,
                userBorderRadius: uComputed.borderRadius,
                userNameText: uName.textContent,
                hasDuration: !!assistantHeader.querySelector('.chat-message-duration'),
                hasTime: !!userHeader.querySelector('.chat-message-time'),
                durationText: assistantHeader.querySelector('.chat-message-duration') ? assistantHeader.querySelector('.chat-message-duration').textContent : ''
            };
            host.remove();
            return res;
        }"""
    )
    assert styles["userNameText"] == "Me"
    # Agent replies sit on the panel with more room before the next message.
    assert styles["assistantMarginBottom"] == "14px"
    assert styles["userMarginBottom"] == "6px"
    # Assistant card has uniform 1px border and no 3px left border
    assert styles["assistantBorderLeftWidth"] in ["1px", "0px"]
    # Header is a single horizontal flex line, not stacked block
    assert styles["assistantHeaderDisplay"] == "flex"
    assert styles["assistantHeaderJustify"] == "space-between"
    # User card has clean 1px border and no 3px border-right
    assert styles["userBorderRightWidth"] in ["1px", "0px"]
    assert styles["hasDuration"] is True
    assert styles["hasTime"] is True
    assert "2.4s" in styles["durationText"]


# ── editor round-trip fidelity ──────────────────────────────────────────────


def test_cmd_s_saves_and_returns_to_reading_and_e_picks_up_there(page: Page, server: ProseviewServer):
    path = server.scene_path()

    open_scene(page, server)
    enter_edit_mode(page)
    append_to_paragraph(page, "The loft smelled of cold coffee", " The kettle ticked.")
    caret = page.evaluate("_pmView.state.selection.head")
    save_scene(page)

    _wait_until(lambda: "The kettle ticked." in path.read_text(encoding="utf-8"),
                message="Mod-S did not reach the file")
    # Edit is a mode entered on purpose; saving finishes it.
    page.wait_for_function("() => window._pmEditMode === false")

    # E goes back to where the writing stopped.
    page.locator("#sceneProseHost").click(position={"x": 1, "y": 1})
    page.keyboard.press("e")
    page.wait_for_function("() => window._pmEditMode === true")
    assert page.evaluate("_pmView.state.selection.head") == caret
    page.keyboard.type(" Then quiet.")
    save_scene(page)
    _wait_until(lambda: "The kettle ticked. Then quiet." in path.read_text(encoding="utf-8"),
                message="the second save did not continue from the caret")


def test_typing_saves_the_edit_and_preserves_everything_else(page: Page, server: ProseviewServer):
    path = server.scene_path()
    before = path.read_text(encoding="utf-8")

    open_scene(page, server)
    enter_edit_mode(page)
    append_to_paragraph(page, "The loft smelled of cold coffee", " The kettle ticked.")
    save_scene(page)

    _wait_until(lambda: "The kettle ticked." in path.read_text(encoding="utf-8"),
                message="Mod-S did not reach the file")
    after = path.read_text(encoding="utf-8")

    # Frontmatter is rebuilt server-side from the live file; a serializer that
    # round-trips the whole document could silently reformat it.
    assert frontmatter(after) == frontmatter(before)
    # Every paragraph the user did not touch must come back byte-identical.
    untouched = [p for p in paragraphs(before) if "The loft smelled of cold coffee" not in p]
    after_paras = paragraphs(after)
    for para in untouched:
        assert para in after_paras, f"paragraph was rewritten by the save:\n{para}"


def test_saving_preserves_inline_todo_and_note_annotations(page: Page, server: ProseviewServer):
    path = server.scene_path(ANNOTATED_SCENE_REL)
    before = path.read_text(encoding="utf-8")

    open_scene(page, server, ANNOTATED_SCENE_REL)
    enter_edit_mode(page)
    append_to_paragraph(page, "Patel arrived with the ledger", " He did not sit.")
    save_scene(page)

    _wait_until(lambda: "He did not sit." in path.read_text(encoding="utf-8"))
    after = path.read_text(encoding="utf-8")

    # Annotations are atom nodes in ProseMirror. If the round trip degraded them
    # they would come back as escaped text or vanish entirely.
    assert "<!-- TODO: Tighten this opening beat -->" in after
    assert "<!-- NOTE[continuity]: Patel should not know about the safe yet -->" in after
    assert after.count("<!--") == before.count("<!--")
    assert "&lt;!--" not in after, "annotation was HTML-escaped on save"
    assert frontmatter(after) == frontmatter(before)


def test_emphasis_survives_a_save_without_reformatting(page: Page, server: ProseviewServer):
    path = server.scene_path(ANNOTATED_SCENE_REL)

    open_scene(page, server, ANNOTATED_SCENE_REL)
    enter_edit_mode(page)
    append_to_paragraph(page, "Patel arrived with the ledger", " Noted.")
    save_scene(page)

    _wait_until(lambda: "Noted." in path.read_text(encoding="utf-8"))
    assert "*quiet*" in path.read_text(encoding="utf-8"), "emphasis marker was rewritten"


def test_undo_before_saving_leaves_the_file_untouched(page: Page, server: ProseviewServer):
    path = server.scene_path()
    before = path.read_text(encoding="utf-8")

    open_scene(page, server)
    enter_edit_mode(page)
    append_to_paragraph(page, "The loft smelled of cold coffee", " Typed then regretted.")
    page.keyboard.press("ControlOrMeta+z")
    page.wait_for_function(
        "() => !document.querySelector('#sceneProseHost .ProseMirror').textContent"
        ".includes('Typed then regretted')"
    )
    save_scene(page)
    page.wait_for_timeout(1000)

    assert path.read_text(encoding="utf-8") == before


def test_editing_a_large_scene_leaves_untouched_prose_intact(page: Page, server: ProseviewServer):
    """~10k words through the editor.

    A serializer that reflows or normalises on save would show up here as
    hundreds of rewritten paragraphs rather than the one that was edited.
    """
    path = server.scene_path(LARGE_SCENE_REL)
    before = path.read_text(encoding="utf-8")
    before_paras = paragraphs(before)

    open_scene(page, server, LARGE_SCENE_REL)
    enter_edit_mode(page)
    append_to_paragraph(page, before_paras[1][:40], " EDITED-MARKER.")
    save_scene(page)

    _wait_until(lambda: "EDITED-MARKER." in path.read_text(encoding="utf-8"), timeout=20,
                message="large-scene save never landed")
    after_paras = paragraphs(path.read_text(encoding="utf-8"))

    assert len(after_paras) == len(before_paras)
    rewritten = [
        p for p in before_paras
        if p not in after_paras and "EDITED-MARKER." not in p and p != before_paras[1]
    ]
    assert not rewritten, f"{len(rewritten)} untouched paragraphs were rewritten on save"


def test_conflicting_save_is_refused_in_the_browser(page: Page, server: ProseviewServer):
    """Someone edits the file in vim while the editor is open."""
    path = server.scene_path()
    open_scene(page, server)
    enter_edit_mode(page)

    path.write_text(path.read_text(encoding="utf-8") + "\nChanged underneath.\n", encoding="utf-8")
    on_disk = path.read_text(encoding="utf-8")

    append_to_paragraph(page, "The loft smelled of cold coffee", " Browser wins?")
    save_scene(page)
    page.wait_for_timeout(1500)

    assert path.read_text(encoding="utf-8") == on_disk
    assert "Browser wins?" not in on_disk


def test_an_outside_change_while_editing_is_noticed_before_save(page: Page, server: ProseviewServer):
    """The line appears as the file changes, not at Save, and leaves the draft alone."""
    path = server.scene_path()
    open_scene(page, server)
    enter_edit_mode(page)
    append_to_paragraph(page, "The loft smelled of cold coffee", " Browser draft.")
    notice = page.locator("#sceneDiskChangeNotice")
    expect(notice).to_be_hidden()

    path.write_text(path.read_text(encoding="utf-8") + "\nExternal version.\n", encoding="utf-8")
    expect(notice).to_be_visible(timeout=10000)
    expect(notice).to_contain_text("changed on disk")
    assert "Browser draft." in _editor_text(page)

    notice.get_by_role("button", name="Show changes").click()
    diff = page.locator("#diffModalOverlay")
    diff.wait_for(state="visible")
    page.keyboard.press("Escape")
    diff.wait_for(state="hidden")
    assert "Browser draft." in _editor_text(page)
    notice.get_by_role("button", name="Dismiss notice").click()
    expect(notice).to_be_hidden()


def test_your_own_save_is_not_reported_as_an_outside_change(page: Page, server: ProseviewServer):
    open_scene(page, server)
    enter_edit_mode(page)
    append_to_paragraph(page, "The loft smelled of cold coffee", " First.")
    save_scene(page)
    page.wait_for_function("window._pmEditMode === false")
    enter_edit_mode(page)
    append_to_paragraph(page, "The loft smelled of cold coffee", " Second.")
    page.wait_for_timeout(2500)
    expect(page.locator("#sceneDiskChangeNotice")).to_be_hidden()


def test_conflict_recovery_preserves_draft_and_offers_explicit_disk_reload(
    page: Page,
    server: ProseviewServer,
):
    path = server.scene_path()
    open_scene(page, server)
    enter_edit_mode(page)
    path.write_text(path.read_text(encoding="utf-8") + "\nExternal version.\n", encoding="utf-8")
    append_to_paragraph(page, "The loft smelled of cold coffee", " Browser draft.")
    save_scene(page)

    dialog = page.get_by_role("alertdialog", name="Scene changed on disk")
    dialog.wait_for(state="visible")
    assert "Browser draft." in _editor_text(page)
    dialog.get_by_role("button", name="Keep editing").click()
    assert "Browser draft." in _editor_text(page)
    assert page.get_by_role("button", name="Resolve save conflict").is_visible()

    page.get_by_role("button", name="Resolve save conflict").click()
    dialog.get_by_role("button", name="Reload disk version").click()
    page.wait_for_function(
        "() => document.querySelector('#sceneProseHost .ProseMirror').innerText.includes('External version.')"
    )
    assert "Browser draft." not in _editor_text(page)
    assert path.read_text(encoding="utf-8").endswith("External version.\n")


def test_second_edit_session_saves_without_a_false_conflict(
    page: Page,
    server: ProseviewServer,
):
    """Nobody else touched the file, so the writer must never see the dialog.

    The first save moves the file's mtime. If the page keeps serving the
    pre-save mtime as the baseline, the next edit session opens against a
    stale one and its save is refused as someone else's change.
    """
    path = server.scene_path()
    open_scene(page, server)

    enter_edit_mode(page)
    append_to_paragraph(page, "The loft smelled of cold coffee", " First pass.")
    save_scene(page)
    _wait_until(lambda: "First pass." in path.read_text(encoding="utf-8"), timeout=15,
                message="first save never landed")
    page.wait_for_function("() => window._pmEditMode === false")

    enter_edit_mode(page)
    append_to_paragraph(page, "The loft smelled of cold coffee", " Second pass.")
    save_scene(page)

    _wait_until(lambda: "Second pass." in path.read_text(encoding="utf-8"), timeout=15,
                message="second save never landed")
    assert not page.get_by_role("alertdialog", name="Scene changed on disk").is_visible()


def test_conflict_shows_the_diff_in_the_history_review_modal(
    page: Page,
    server: ProseviewServer,
):
    """"Show changes" answers "what actually differs?" before anything is lost."""
    path = server.scene_path()
    open_scene(page, server)
    enter_edit_mode(page)
    path.write_text(path.read_text(encoding="utf-8") + "\nExternal version.\n", encoding="utf-8")
    append_to_paragraph(page, "The loft smelled of cold coffee", " Browser draft.")
    save_scene(page)

    conflict = page.get_by_role("alertdialog", name="Scene changed on disk")
    conflict.wait_for(state="visible")
    conflict.get_by_role("button", name="Show changes").click()

    diff = page.locator("#diffModalOverlay")
    diff.wait_for(state="visible")
    page.wait_for_function(
        """() => {
            const node = document.querySelector('#diffModalContent');
            if (!node) return false;
            const text = node.innerText || '';
            if (!text || text.includes('Loading diff...') || text.startsWith('Error loading diff:')) return false;
            return text.includes('External version.') && text.includes('Browser draft');
        }"""
    )
    diff_text = page.locator("#diffModalContent").inner_text()
    assert "External version." in diff_text, "the disk version is not shown"
    # Restoring an old backup and resolving a conflict are different acts.
    assert page.locator("#diffModalRestoreBtn").is_hidden()
    assert page.locator("#diffModalOverwriteBtn").is_visible()

    # Closing the diff is not a decision, so the choice must come back.
    page.locator("#diffModalOverlay").get_by_role("button", name="Cancel").click()
    conflict.wait_for(state="visible")
    assert "Browser draft." in _editor_text(page)
    assert path.read_text(encoding="utf-8").endswith("External version.\n")


def test_conflict_overwrite_keeps_the_draft_and_backs_up_the_disk_version(
    page: Page,
    server: ProseviewServer,
):
    """"Mine wins" must actually land, and must not destroy the other version."""
    path = server.scene_path()
    open_scene(page, server)
    enter_edit_mode(page)
    path.write_text(path.read_text(encoding="utf-8") + "\nExternal version.\n", encoding="utf-8")
    append_to_paragraph(page, "The loft smelled of cold coffee", " Browser draft.")
    save_scene(page)

    conflict = page.get_by_role("alertdialog", name="Scene changed on disk")
    conflict.wait_for(state="visible")
    conflict.get_by_role("button", name="Overwrite disk version").click()

    _wait_until(lambda: "Browser draft." in path.read_text(encoding="utf-8"), timeout=15,
                message="the overwrite never reached disk")
    on_disk = path.read_text(encoding="utf-8")
    assert "External version." not in on_disk
    conflict.wait_for(state="hidden")
    assert page.get_by_role("button", name="Resolve save conflict").is_hidden()

    # The overwritten version is recoverable rather than gone.
    backups = list((server.root / ".proseview" / "backups").rglob("*.json"))
    saved = [json.loads(b.read_text(encoding="utf-8")) for b in backups]
    assert any("External version." in entry["content"] for entry in saved), \
        "the replaced disk version was not written to scene history"

    # The baseline is sound afterwards: a normal save still works.
    append_to_paragraph(page, "The loft smelled of cold coffee", " After overwrite.")
    save_scene(page)
    _wait_until(lambda: "After overwrite." in path.read_text(encoding="utf-8"), timeout=15,
                message="the save after an overwrite never landed")
    assert page.get_by_role("alertdialog", name="Scene changed on disk").is_hidden()


def test_conflict_recovery_copies_the_latest_draft_and_guards_scene_exit(
    page: Page,
    server: ProseviewServer,
):
    path = server.scene_path()
    open_scene(page, server)
    enter_edit_mode(page)
    path.write_text(path.read_text(encoding="utf-8") + "\nExternal version.\n", encoding="utf-8")
    append_to_paragraph(page, "The loft smelled of cold coffee", " First browser draft.")
    save_scene(page)

    conflict = page.get_by_role("alertdialog", name="Scene changed on disk")
    conflict.get_by_role("button", name="Keep editing").click()
    append_to_paragraph(page, "The loft smelled of cold coffee", " Latest browser draft.")

    page.evaluate(
        """() => Object.defineProperty(navigator, 'clipboard', {
            configurable: true,
            value: {writeText: text => { window.__copiedConflictDraft = text; return Promise.resolve(); }}
        })"""
    )
    page.get_by_role("button", name="Resolve save conflict").click()
    conflict.get_by_role("button", name="Copy draft").click()
    page.wait_for_function("() => !!window.__copiedConflictDraft")
    assert "Latest browser draft." in page.evaluate("window.__copiedConflictDraft")
    conflict.get_by_role("button", name="Keep editing").click()

    original_hash = page.evaluate("location.hash")
    page.locator("#sceneModal .nav-btn").nth(1).click()
    page.get_by_role("dialog", name="Unsaved changes").wait_for(state="visible")
    assert page.evaluate("location.hash") == original_hash
    assert "Latest browser draft." in _editor_text(page)

    page.get_by_role("dialog", name="Unsaved changes").get_by_role(
        "button", name="Cancel", exact=True
    ).click()
    page.get_by_role("button", name="Close scene and return to Overview").first.click()
    page.get_by_role("dialog", name="Unsaved changes").wait_for(state="visible")
    assert page.evaluate("location.hash") == original_hash
    assert "Latest browser draft." in _editor_text(page)


def test_dirty_scene_guards_history_file_routes_and_beforeunload(
    page: Page,
    server: ProseviewServer,
):
    open_dashboard(page, server)
    open_scene(page, server)
    enter_edit_mode(page)
    append_to_paragraph(page, "The loft smelled of cold coffee", " Guarded browser draft.")
    original_hash = page.evaluate("location.hash")

    page.go_back(wait_until="commit")
    dialog = page.get_by_role("dialog", name="Unsaved changes")
    dialog.wait_for(state="visible")
    assert page.evaluate("location.hash") == original_hash
    assert "Guarded browser draft." in _editor_text(page)
    dialog.get_by_role("button", name="Cancel").click()

    page.locator('#sidebarTree .dir-toggle[data-path="plans"]').click()
    file_item = page.get_by_role("tree", name="Repository files").locator(
        ".file-link[data-path]:not([data-scene-path]):visible"
    ).first
    file_item.click()
    dialog.wait_for(state="visible")
    assert page.evaluate("document.documentElement.dataset.view") == "scene"
    assert "Guarded browser draft." in _editor_text(page)
    dialog.get_by_role("button", name="Cancel").click()

    unload = page.evaluate(
        """() => {
            const event = new Event('beforeunload', {cancelable: true});
            window.dispatchEvent(event);
            return {prevented: event.defaultPrevented, returnValue: event.returnValue};
        }"""
    )
    assert unload["prevented"] or unload["returnValue"] is False

    file_item.click()
    dialog.wait_for(state="visible")
    dialog.get_by_role("button", name="Discard").click()
    page.wait_for_function("() => document.documentElement.dataset.view === 'file'")
    assert page.evaluate("location.hash").startswith("#/file/")

    open_scene(page, server)
    enter_edit_mode(page)
    append_to_paragraph(page, "The loft smelled of cold coffee", " Saved transition draft.")
    file_item.click()
    dialog.wait_for(state="visible")
    dialog.get_by_role("button", name="Save").click()
    page.wait_for_function("() => document.documentElement.dataset.view === 'file'")
    assert "Saved transition draft." in server.scene_path().read_text()


def test_unsaved_dialog_enter_activates_the_focused_action(
    page: Page,
    server: ProseviewServer,
):
    before = server.scene_path().read_text()
    open_scene(page, server)
    enter_edit_mode(page)
    append_to_paragraph(page, "The loft smelled of cold coffee", " Discard-only draft.")
    page.locator("#sceneModal .nav-btn").nth(1).click()
    dialog = page.get_by_role("dialog", name="Unsaved changes")
    discard = dialog.get_by_role("button", name="Discard")
    discard.focus()
    page.keyboard.press("Enter")

    page.wait_for_function("() => !document.querySelector('.unsaved-dialog')")
    assert server.scene_path().read_text() == before
    assert "Discard-only draft." not in _editor_text(page)


def test_typing_during_a_delayed_save_remains_visible_and_dirty(
    page: Page,
    server: ProseviewServer,
):
    open_scene(page, server)
    enter_edit_mode(page)
    append_to_paragraph(page, "The loft smelled of cold coffee", " Saved snapshot.")
    page.evaluate(
        """() => {
            const realFetch = window.fetch.bind(window);
            let intercepted = false;
            window.fetch = function(input, init) {
                const url = typeof input === 'string' ? input : input.url;
                if (!intercepted && url === '/save-scene') {
                    intercepted = true;
                    window.__saveStarted = true;
                    return new Promise(resolve => {
                        window.__releaseSave = () => realFetch(input, init).then(resolve);
                    });
                }
                return realFetch(input, init);
            };
        }"""
    )
    page.locator(".scene-edit-save").click()
    page.wait_for_function("() => window.__saveStarted === true")
    append_to_paragraph(page, "Saved snapshot.", " Typed during save.")
    assert page.locator(".scene-edit-cancel").is_disabled()
    assert page.evaluate("cancelSceneEdit()") is False
    assert page.evaluate("window._pmEditMode && window._pmDirty")
    assert "Typed during save." in _editor_text(page)
    page.evaluate("window.__releaseSave()")
    # The status readout became an icon whose tooltip carries the state, so
    # there is no #sceneEditState element to read text out of any more.
    page.wait_for_function(
        "() => (document.querySelector('.scene-edit-status')?.title || '').includes('unsaved')"
    )

    assert "Typed during save." in _editor_text(page)
    assert "Typed during save." not in server.scene_path().read_text()
    assert page.locator(".scene-edit-save").is_enabled()

    page.locator(".scene-edit-save").click()
    page.wait_for_function("() => !window._pmEditMode")
    assert "Typed during save." in server.scene_path().read_text()


def test_guarded_browser_back_preserves_history_direction(
    page: Page,
    server: ProseviewServer,
):
    open_dashboard(page, server)
    page.locator('#activityBar [data-tab="analysis"]').click()
    page.locator('#activityBar [data-tab="outline"]').click()
    page.locator(f'.scene-table-link[data-scene-path="{SCENE_REL}"]').click()
    page.wait_for_function("() => document.documentElement.dataset.view === 'scene'")
    enter_edit_mode(page)
    append_to_paragraph(page, "The loft smelled of cold coffee", " Discarded history draft.")

    page.go_back(wait_until="commit")
    dialog = page.get_by_role("dialog", name="Unsaved changes")
    dialog.get_by_role("button", name="Discard").click()
    page.wait_for_function(
        "() => !document.documentElement.dataset.view"
        " && location.hash === '#/tab/outline'"
    )

    page.go_back(wait_until="commit")
    page.wait_for_function("() => location.hash === '#/tab/analysis'")
    assert page.locator("#tab-analysis").get_attribute("class").endswith("active")
    assert page.evaluate("document.documentElement.dataset.view") is None

    page.go_forward(wait_until="commit")
    page.wait_for_function("() => location.hash === '#/tab/outline'")
    page.go_forward(wait_until="commit")
    page.wait_for_function("() => document.documentElement.dataset.view === 'scene'")
    assert "Discarded history draft." not in _editor_text(page)


def test_dirty_sidebar_document_navigation_keeps_its_exact_destination(
    page: Page,
    server: ProseviewServer,
):
    open_scene(page, server)
    page.locator('#sidebarTree .dir-toggle[data-path="plans"]').click()
    file_item = page.get_by_role("tree", name="Repository files").locator(
        ".file-link[data-path]:not([data-scene-path]):visible"
    ).first
    target = file_item.get_attribute("data-path")
    assert target
    enter_edit_mode(page)
    append_to_paragraph(page, "The loft smelled of cold coffee", " Sidebar-route draft.")
    file_item.click()
    dialog = page.get_by_role("dialog", name="Unsaved changes")
    dialog.get_by_role("button", name="Discard").click()
    page.wait_for_function("() => document.documentElement.dataset.view === 'file'")
    assert page.locator("#filePreviewTitle").inner_text() == target
    page.go_back()
    page.wait_for_function("() => document.documentElement.dataset.view === 'scene'")
    assert page.evaluate("decodeURIComponent(location.hash)").startswith("#/scene/")


def test_unsaved_dialog_traps_keyboard_focus(page: Page, server: ProseviewServer):
    open_scene(page, server)
    enter_edit_mode(page)
    append_to_paragraph(page, "The loft smelled of cold coffee", " Unsaved focus draft.")
    page.locator("#sceneModal .nav-btn").nth(1).click()
    dialog = page.get_by_role("dialog", name="Unsaved changes")
    dialog.wait_for(state="visible")
    assert dialog.locator(":focus").count() == 1

    for _ in range(5):
        page.keyboard.press("Tab")
        assert page.evaluate(
            "document.querySelector('.unsaved-dialog').contains(document.activeElement)"
        )


def test_dashboard_appearance_listboxes_are_keyboard_operable_and_persist(
    page: Page,
    server: ProseviewServer,
):
    open_dashboard(page, server)
    assert page.get_by_role("button", name="Pick reading font").count() == 0
    # The theme is chosen in Settings -> Appearance, out of the dashboard's way.
    page.locator("#activitySettingsBtn").click()
    page.locator("#settingsTabAppearance").click()
    theme = page.locator("#themeToggle")
    theme.focus()
    page.keyboard.press("Enter")
    page.keyboard.press("End")
    page.keyboard.press("Enter")
    assert page.evaluate("document.documentElement.dataset.theme") == "graphite-dark"
    assert page.evaluate("document.activeElement.id") == "themeToggle"

    page.reload(wait_until="load")
    assert page.evaluate("document.documentElement.dataset.theme") == "graphite-dark"


def test_scene_analysis_and_character_controls_are_keyboard_operable(
    page: Page,
    server: ProseviewServer,
):
    open_dashboard(page, server)
    page.locator('#activityBar [data-tab="outline"]').click()
    scene_link = page.locator(".scene-table-link").first
    scene_link.focus()
    page.keyboard.press("Enter")
    page.wait_for_function("() => document.documentElement.dataset.view === 'scene'")

    character = page.locator("#sceneFrontmatter .fm-char-link").first
    assert character.count() == 1
    character.focus()
    page.keyboard.press("Enter")
    back = page.get_by_role("button", name="Back to scene")
    back.wait_for(state="visible")
    back.focus()
    page.keyboard.press("Enter")
    page.locator("#sceneProseHost").wait_for(state="visible")

    page.get_by_role("button", name="Close scene and return to Overview").first.click()
    page.get_by_role("button", name="Analysis").click()
    # The full table is folded under the findings; its summary opens it.
    summary = page.locator("#analysisTableDetails > summary")
    summary.wait_for(state="visible")
    summary.focus()
    page.keyboard.press("Enter")
    page.wait_for_selector("#analysisSceneTable tbody tr.scene-row")
    scene_link = page.locator("#analysisSceneTable .scene-table-link").first
    scene_link.focus()
    page.keyboard.press("Enter")
    page.wait_for_function("() => document.documentElement.dataset.view === 'scene'")


def test_workspace_resizers_are_keyboard_operable_and_preserve_writing_space(
    page: Page,
    server: ProseviewServer,
):
    page.set_viewport_size({"width": 1400, "height": 1000})
    open_scene(page, server)

    sidebar = page.get_by_role("separator", name="Resize file browser")
    before_sidebar = page.locator("#repoSidebar").bounding_box()["width"]
    sidebar.focus()
    page.keyboard.press("ArrowRight")
    assert page.locator("#repoSidebar").bounding_box()["width"] > before_sidebar

    open_discuss(page)
    discuss = page.get_by_role("separator", name="Resize side panel")
    discuss.focus()
    page.keyboard.press("End")
    assert page.locator("#sceneModal .modal-content").bounding_box()["width"] >= 420
    handle_box = discuss.bounding_box()
    assert handle_box and handle_box["width"] >= 24
    page.mouse.move(handle_box["x"] + handle_box["width"] / 2, 300)
    page.mouse.down()
    page.mouse.move(0, 300)
    page.mouse.up()
    assert page.locator("#sceneModal .modal-content").bounding_box()["width"] >= 420


def test_resizer_values_match_rendered_bounds_at_compact_and_zoom(
    page: Page,
    server: ProseviewServer,
):
    page.set_viewport_size({"width": 800, "height": 768})
    open_scene(page, server)
    sidebar = page.get_by_role("separator", name="Resize file browser")
    sidebar.focus()
    page.keyboard.press("End")
    sidebar_width = page.locator("#repoSidebar").bounding_box()["width"]
    assert abs(float(sidebar.get_attribute("aria-valuenow")) - sidebar_width) <= 1
    assert page.locator("#sceneModal .modal-content").bounding_box()["width"] >= 360

    page.set_viewport_size({"width": 1024, "height": 768})
    open_discuss(page)
    discuss = page.get_by_role("separator", name="Resize side panel")
    discuss.focus()
    page.keyboard.press("End")
    discuss_width = page.locator("#discussPanel").bounding_box()["width"]
    assert abs(float(discuss.get_attribute("aria-valuenow")) - discuss_width) <= 1

    page.evaluate("document.body.style.zoom = '2'; syncCssZoomViewport()")
    page.wait_for_function("() => document.documentElement.dataset.utilityOverlay === 'true'")
    assert discuss.is_hidden()
    zoom_width = page.locator("#discussPanel").bounding_box()["width"]
    assert zoom_width >= 1020
    assert page.evaluate("document.documentElement.scrollWidth <= document.documentElement.clientWidth")


def test_compact_utility_docks_remove_retracted_sidebar_from_keyboard_order(
    page: Page,
    server: ProseviewServer,
):
    page.set_viewport_size({"width": 1024, "height": 768})
    open_scene(page, server)
    open_discuss(page)
    sidebar = page.locator("#repoSidebar")
    assert sidebar.get_attribute("inert") is not None
    # `inert` already removes the subtree from the accessibility tree, so a
    # second `aria-hidden="true"` is redundant -- and screen readers treat the
    # pair inconsistently. Assert it is *absent*, not present.
    assert sidebar.get_attribute("aria-hidden") is None

    page.locator("#discussSend").focus()
    for _ in range(20):
        page.keyboard.press("Tab")
        focused = page.evaluate(
            """() => {
                const el = document.activeElement;
                const box = el && el.getBoundingClientRect();
                return {
                    inSidebar: !!(el && document.getElementById('repoSidebar').contains(el)),
                    visible: !!(box && box.width > 0 && box.height > 0
                        && box.right > 0 && box.bottom > 0
                        && box.left < innerWidth && box.top < innerHeight),
                };
            }"""
        )
        assert not focused["inSidebar"]
        assert focused["visible"]

    page.evaluate("closeDiscuss()")
    page.wait_for_function("() => !document.getElementById('repoSidebar').inert")


def test_wide_scene_defaults_to_manuscript_first(page: Page, server: ProseviewServer):
    page.set_viewport_size({"width": 1400, "height": 1000})
    open_scene(page, server)
    prose = scene_content_box(page)
    assert prose and prose["y"] < 300
    assert prose["width"] <= 780


# ── repo-wide search ────────────────────────────────────────────────────────
#
# `_runSearch` scans five categories -- FILES, SCENES, PROSE, TODOS, NOTES --
# with a two-character minimum and a 30-result cap. Results render into
# #searchResults, which stays `hidden` until a query qualifies.


def search_for(page: Page, query: str) -> None:
    box = page.locator("#searchBox")
    if box.is_hidden():
        page.get_by_role("button", name="Search files").first.click()
    box.fill(query)


def search_rows(page: Page):
    return page.locator("#searchResults .search-row")


def search_groups(page: Page) -> list[str]:
    """Displayed group labels, upper-cased.

    The headings read "Files" / "Scenes" / "In prose" / "TODOs" / "Notes" and
    are upper-cased by CSS, so normalise rather than depend on which form a
    given text-extraction path returns.
    """
    labels = page.locator("#searchResults .search-group-label").all_inner_texts()
    return [t.strip().upper() for t in labels]


def test_dashboard_search_opens_the_unified_palette(page: Page, shared_server: ProseviewServer):
    open_dashboard(page, shared_server)

    trigger = page.locator("#dashboardSearchBtn")
    palette = page.locator("#searchPalette")
    assert trigger.is_visible()
    assert palette.is_hidden()

    trigger.click()
    palette.wait_for(state="visible")
    box = page.locator("#searchBox")
    assert box.is_visible()
    box.fill("Rena")
    page.wait_for_selector("#searchResults .search-row")
    page.keyboard.press("Escape")
    palette.wait_for(state="hidden")


def test_scene_has_an_explicit_return_to_dashboard(page: Page, shared_server: ProseviewServer):
    """The toolbar carries no logo: Overview in the activity bar is the way home."""
    open_scene(page, shared_server)

    assert page.locator(".brand-home-link, .brand-wordmark").count() == 0
    home = page.locator('#activityBar [data-tab="overview"]')
    assert home.is_visible()
    home.click()

    page.wait_for_selector("#sceneModal", state="hidden")
    assert page.evaluate("document.documentElement.dataset.view || ''") == ""
    assert page.locator("#tab-overview").is_visible()


def test_top_bar_leading_anchor_does_not_shift_across_views(page: Page, shared_server: ProseviewServer):
    page.set_viewport_size({"width": 1280, "height": 860})
    open_dashboard(page, shared_server)
    page.evaluate("() => { document.documentElement.dataset.pwa = 'true'; setSidebarOpen(true); }")

    def leading_boxes(header_selector: str) -> dict:
        return page.evaluate(
            """(sel) => {
                const header = document.querySelector(sel);
                const rect = (el) => {
                    const r = el.getBoundingClientRect();
                    return { x: Math.round(r.x), y: Math.round(r.y), w: Math.round(r.width), h: Math.round(r.height) };
                };
                return {
                    back: rect(header.querySelector('[data-pwa-nav="back"]')),
                    forward: rect(header.querySelector('[data-pwa-nav="forward"]')),
                    refresh: rect(header.querySelector('[data-pwa-nav="refresh"]')),
                    sidebar: rect(header.querySelector('#sidebarOpenBtn, #modalSidebarBtn, #fileSidebarBtn')),
                };
            }""",
            header_selector,
        )

    dash = leading_boxes(".top-banner")

    # Open a scene and verify every leading item stays at the exact same coordinates.
    open_scene(page, shared_server)
    scene = leading_boxes("#sceneModal .modal-header")
    assert scene == dash, f"scene leading shifted: dash={dash}, scene={scene}"

    # Overview in the activity bar returns home.
    page.click('#activityBar [data-tab="overview"]')
    page.wait_for_selector("#sceneModal", state="hidden")
    page.wait_for_selector("#tab-overview.active")

    # Open an MD file and verify every leading item stays at the exact same coordinates.
    page.evaluate("() => previewRepoFile('README.md')")
    page.wait_for_selector("#file-preview-panel", state="visible")
    md = leading_boxes("#file-preview-panel .file-preview-toolbar")
    assert md == dash, f"md leading shifted: dash={dash}, md={md}"

    # Overview in the activity bar returns home.
    page.click('#activityBar [data-tab="overview"]')
    page.wait_for_selector("#file-preview-panel", state="hidden")
    page.wait_for_selector("#tab-overview.active")


def test_scene_search_modal_has_pointer_close(page: Page, shared_server: ProseviewServer):
    open_scene(page, shared_server)
    page.locator("#sceneModal button[aria-label='Search files']").click()

    palette = page.locator("#searchPalette")
    palette.wait_for(state="visible")
    close = page.get_by_role("button", name="Close search")
    assert close.is_visible()
    close.click()

    palette.wait_for(state="hidden")
    assert page.locator("#sceneModal").is_visible()


def test_search_needs_two_characters_before_it_offers_anything(page: Page, shared_server: ProseviewServer):
    open_dashboard(page, shared_server)
    panel = page.locator("#searchResults")

    search_for(page, "R")
    page.wait_for_timeout(400)
    assert panel.is_hidden(), "a single character should not open the results panel"

    search_for(page, "Rena")
    panel.wait_for(state="visible")
    assert search_rows(page).count() > 0


def test_search_finds_a_scene_by_path_and_opens_it(page: Page, shared_server: ProseviewServer):
    open_dashboard(page, shared_server)
    search_for(page, "01-opening")

    page.wait_for_selector("#searchResults .search-row")
    assert "FILES" in search_groups(page)
    assert SCENE_REL in page.locator("#searchResults").inner_text()

    page.keyboard.press("Enter")
    page.wait_for_selector("#sceneModal", state="visible")
    assert SCENE_REL in page.locator("#modalTitle").inner_text()


def test_search_finds_prose_and_jumps_into_the_scene(page: Page, shared_server: ProseviewServer):
    """A phrase that appears only in the prose, not in any path or annotation."""
    open_dashboard(page, shared_server)
    search_for(page, "slow algebra")

    page.wait_for_selector("#searchResults .search-row")
    assert "IN PROSE" in search_groups(page)

    page.keyboard.press("Enter")
    page.wait_for_selector("#sceneModal", state="visible")
    _wait_until(lambda: "slow algebra" in _editor_text(page),
                message="activating a prose hit did not open the right scene")


def test_search_finds_todos(page: Page, shared_server: ProseviewServer):
    open_dashboard(page, shared_server)
    search_for(page, "Tighten this opening")

    page.wait_for_selector("#searchResults .search-row")
    assert "TODOS" in search_groups(page)
    assert ANNOTATED_SCENE_REL in page.locator("#searchResults").inner_text()


def test_search_finds_tagged_notes(page: Page, shared_server: ProseviewServer):
    open_dashboard(page, shared_server)
    search_for(page, "should not know about the safe")

    page.wait_for_selector("#searchResults .search-row")
    assert "NOTES" in search_groups(page)
    # The tag rides along in the result row, so a writer can tell why it matched.
    assert "[continuity]" in page.locator("#searchResults").inner_text()


def test_search_finds_non_scene_repo_files(page: Page, shared_server: ProseviewServer):
    open_dashboard(page, shared_server)
    search_for(page, "book-plan")

    page.wait_for_selector("#searchResults .search-row")
    assert "plans/book-plan.md" in page.locator("#searchResults").inner_text()

    page.keyboard.press("Enter")
    page.wait_for_selector("#file-preview-panel", state="visible")
    assert "book-plan.md" in page.locator("#filePreviewTitle").inner_text()


def test_search_opens_manuscript_files_outside_the_scene_index(
    page: Page,
    shared_server: ProseviewServer,
):
    """Manuscript Markdown nested below a chapter dir is not a scene.

    It used to be flagged as one, which routed the click to a scene the
    client had no entry for and left the result dead.
    """
    open_dashboard(page, shared_server)
    search_for(page, "reader-pass-notes")

    page.wait_for_selector("#searchResults .search-row")
    assert NESTED_MANUSCRIPT_NOTE in page.locator("#searchResults").inner_text()

    page.keyboard.press("Enter")
    page.wait_for_selector("#file-preview-panel", state="visible")
    page.wait_for_function(
        "path => document.getElementById('filePreviewTitle').innerText === path",
        arg=NESTED_MANUSCRIPT_NOTE,
    )
    # The title is set before the body is fetched, so wait on the body itself.
    page.wait_for_function(
        "() => document.getElementById('filePreviewBody')"
        ".innerText.includes('safe reveal lands too early')"
    )


def test_opening_a_file_reveals_and_highlights_it_in_the_sidebar(
    page: Page,
    shared_server: ProseviewServer,
):
    """Opening from search points the sidebar at the file, VS Code style:
    ancestor folders expand, the row is highlighted and scrolled into view."""
    open_dashboard(page, shared_server)
    # Collapse everything first, so an expanded ancestor proves the reveal.
    page.evaluate(
        "() => document.querySelectorAll('#sidebarTree li')"
        ".forEach(li => li.classList.remove('expanded'))"
    )

    search_for(page, "reader-pass-notes")
    page.wait_for_selector("#searchResults .search-row")
    page.keyboard.press("Enter")
    page.wait_for_selector("#file-preview-panel", state="visible")

    active = page.locator("#sidebarTree .file-link.active")
    active.wait_for(state="visible")
    assert active.get_attribute("data-path") == NESTED_MANUSCRIPT_NOTE
    # Every folder on the way down is open, so the row is actually on screen.
    expanded = page.evaluate(
        "() => [...document.querySelectorAll('#sidebarTree li.expanded > .dir-toggle')]"
        ".map(el => el.textContent)"
    )
    assert {"manuscript", "ch01", "review"} <= set(expanded)

    # A scene reveals the same way, matched on its scene path. Typing and
    # pressing Enter without pause also lands inside the search debounce, so
    # this doubles as a guard that activation uses the query on screen rather
    # than the previous keystroke's results.
    search_for(page, "02-walk")
    page.wait_for_selector("#searchResults .search-row")
    page.keyboard.press("Enter")
    page.wait_for_selector("#sceneModal", state="visible")
    scene_active = page.locator("#sidebarTree .file-link.active")
    scene_active.wait_for(state="visible")
    assert scene_active.get_attribute("data-path") == "manuscript/ch01/02-walk.md"



@pytest.mark.parametrize("start_view", ["scene", "file"])
def test_global_search_opens_unconfigured_file_from_every_reader_view(
    page: Page,
    shared_server: ProseviewServer,
    start_view: str,
):
    if start_view == "scene":
        open_scene(page, shared_server)
    else:
        page.goto(f"{shared_server.base_url}#/file/plans/book-plan.md", wait_until="load")
        page.wait_for_selector("#file-preview-panel", state="visible")

    page.keyboard.press("ControlOrMeta+k")

    palette = page.locator("#searchPalette")
    box = page.locator("#searchBox")
    palette.wait_for(state="visible")
    assert box.is_visible()
    assert page.evaluate("document.activeElement === document.getElementById('searchBox')")
    assert box.evaluate("node => node.getClientRects().length > 0")

    box.fill("check_continuity")
    page.wait_for_selector("#searchResults .search-row")
    assert "scripts/check_continuity.py" in page.locator("#searchResults").inner_text()
    page.keyboard.press("Enter")

    page.wait_for_selector("#file-preview-panel", state="visible")
    page.wait_for_function("() => document.getElementById('filePreviewTitle').innerText === 'scripts/check_continuity.py'")
    page.wait_for_function("() => document.getElementById('filePreviewBody').innerText.includes('def check_continuity')")
    assert "def check_continuity" in page.locator("#filePreviewBody").inner_text()

    page.go_back(wait_until="load")
    if start_view == "scene":
        page.wait_for_selector("#sceneModal", state="visible")
    else:
        page.wait_for_function("() => document.getElementById('filePreviewTitle').innerText === 'plans/book-plan.md'")
    page.go_forward(wait_until="load")
    page.wait_for_function("() => document.getElementById('filePreviewTitle').innerText === 'scripts/check_continuity.py'")

    page.keyboard.press("ControlOrMeta+k")
    palette.wait_for(state="visible")
    assert box.input_value() == "check_continuity"
    assert "scripts/check_continuity.py" in page.locator("#searchResults").inner_text()
    page.keyboard.press("Escape")
    palette.wait_for(state="hidden")


def test_global_search_has_visible_pointer_entry_and_lazy_deep_link(page: Page, shared_server: ProseviewServer):
    page.goto(f"{shared_server.base_url}#/file/scripts/check_continuity.py", wait_until="load")
    page.wait_for_selector("#file-preview-panel", state="visible")
    page.wait_for_function("() => document.getElementById('filePreviewTitle').innerText === 'scripts/check_continuity.py'")
    page.wait_for_function("() => document.getElementById('filePreviewBody').innerText.includes('def check_continuity')")
    assert "def check_continuity" in page.locator("#filePreviewBody").inner_text()

    search_button = page.locator("#file-preview-panel").get_by_role("button", name="Search files")
    assert search_button.is_visible()
    page.click("#fileAppearanceBtn")
    page.select_option("#filePreviewThemeSelect", "dark")
    page.click("#fileAppearanceBtn")
    page.set_viewport_size({"width": 1024, "height": 768})
    page.evaluate("document.body.style.zoom = '2'")
    search_button.click()
    page.wait_for_selector("#searchPalette", state="visible")
    assert page.evaluate("document.activeElement === document.getElementById('searchBox')")
    palette_box = page.locator("#searchMenu").bounding_box()
    assert palette_box
    assert palette_box["x"] >= 0 and palette_box["x"] + palette_box["width"] <= 1024
    assert palette_box["y"] >= 0 and palette_box["y"] + palette_box["height"] <= 768
    page.keyboard.press("Escape")
    assert page.evaluate("document.activeElement === document.querySelector('#file-preview-panel button[aria-label=\"Search files\"]')")


def test_search_does_not_navigate_away_from_an_unsaved_scene(page: Page, server: ProseviewServer):
    before = _stage_unsaved_edit(page, server)
    page.keyboard.press("ControlOrMeta+k")
    page.locator("#searchBox").fill("check_continuity")
    page.wait_for_selector("#searchResults .search-row")

    page.keyboard.press("Enter")

    assert page.locator("#searchPalette").is_visible()
    assert page.locator("#searchNavigationWarning").is_visible()
    assert "Save your changes" in page.locator("#searchNavigationWarning").inner_text()
    assert page.get_by_role("button", name="Save and open", exact=True).is_visible()
    assert page.get_by_role("button", name="Keep editing", exact=True).is_visible()
    assert page.evaluate("document.documentElement.dataset.view") == "scene"
    assert TYPED.strip() in _editor_text(page)
    assert server.scene_path().read_text(encoding="utf-8") == before
    page.keyboard.press("Escape")
    page.wait_for_selector("#searchPalette", state="hidden")
    assert page.evaluate("document.activeElement.classList.contains('ProseMirror')")
    assert page.locator(DIALOG).count() == 0
    assert TYPED.strip() in _editor_text(page)


def test_scene_search_pointer_entry_reflows_at_two_hundred_percent_zoom(
    page: Page,
    shared_server: ProseviewServer,
):
    page.set_viewport_size({"width": 1024, "height": 768})
    open_scene(page, shared_server)
    page.evaluate("document.body.style.zoom = '2'")
    page.wait_for_function("() => document.documentElement.dataset.cssZoom === 'true'")

    trigger = page.locator("#sceneModal button[aria-label='Search files']")
    box = trigger.bounding_box()
    assert box
    assert box["x"] >= 0 and box["x"] + box["width"] <= 1024
    assert box["y"] >= 0 and box["y"] + box["height"] <= 768
    trigger.click()
    page.wait_for_selector("#searchPalette", state="visible")


def test_scene_search_pointer_entry_reflows_for_compact_css_viewport(
    page: Page,
    shared_server: ProseviewServer,
):
    page.set_viewport_size({"width": 512, "height": 500})
    open_scene(page, shared_server)

    trigger = page.locator("#sceneModal button[aria-label='Search files']")
    box = trigger.bounding_box()
    assert box
    assert box["x"] >= 0 and box["x"] + box["width"] <= 512
    assert box["y"] >= 0 and box["y"] + box["height"] <= 500
    trigger.click()
    page.wait_for_selector("#searchPalette", state="visible")


def test_lazy_markdown_preview_strips_script_from_hostile_html_and_links(
    page: Page,
    shared_server: ProseviewServer,
):
    page.goto(f"{shared_server.base_url}#/file/scripts/hostile-preview.md", wait_until="load")
    page.wait_for_function(
        "() => document.getElementById('filePreviewTitle').innerText === 'scripts/hostile-preview.md'"
    )
    # `attached`, not `visible`: the src deliberately 404s, so the element has
    # no intrinsic size and never satisfies a visibility check.
    page.wait_for_selector("#filePreviewBody img", state="attached")

    body = page.locator("#filePreviewBody")

    # The <img> now renders -- images are a supported feature -- but only its
    # allowlisted attributes survive. Previously the whole tag stayed as text,
    # which was safe but also meant no images at all.
    assert body.locator("img").count() == 1
    assert body.locator("img").get_attribute("onerror") is None
    assert body.locator("img").get_attribute("src") == "/repo-asset/scripts/x"

    # The src 404s, so the browser fires an error event. Nothing must be
    # listening for it.
    assert page.evaluate("window.__previewPwned === true") is False

    # Everything else hostile is untouched: a javascript: URL yields no anchor,
    # and the URL itself is discarded rather than shown.
    assert body.locator("a").count() == 0
    assert "Unsafe link" in body.inner_text()
    assert "javascript:" not in body.inner_text()


def test_hidden_repository_deep_link_never_displays_its_contents(
    page: Page,
    shared_server: ProseviewServer,
):
    page.goto(f"{shared_server.base_url}#/file/.private/token.txt", wait_until="load")
    page.wait_for_function("() => document.getElementById('filePreviewMeta').innerText === 'Preview unavailable'")

    assert "fixture secret" not in page.locator("#filePreviewBody").inner_text()


def test_newer_lazy_preview_wins_when_an_older_request_finishes_late(
    page: Page,
    shared_server: ProseviewServer,
):
    def delay_first_preview(route):
        if "check_continuity.py" in route.request.url:
            time.sleep(0.25)
        route.continue_()

    page.route("**/repo-file?*", delay_first_preview)
    open_dashboard(page, shared_server)
    page.evaluate(
        """() => {
            previewRepoFile('scripts/check_continuity.py');
            previewRepoFile('scripts/hostile-preview.md');
        }"""
    )

    page.wait_for_function(
        "() => document.getElementById('filePreviewBody').innerText.includes('Safe heading')"
    )
    page.wait_for_timeout(400)
    assert page.locator("#filePreviewTitle").inner_text() == "scripts/hostile-preview.md"
    assert "def check_continuity" not in page.locator("#filePreviewBody").inner_text()


def test_arrow_keys_move_the_search_cursor(page: Page, shared_server: ProseviewServer):
    open_dashboard(page, shared_server)
    search_for(page, "Rena")
    page.wait_for_selector("#searchResults .search-row")
    assert search_rows(page).count() > 1

    def active_index() -> int:
        classes = [r.get_attribute("class") or "" for r in search_rows(page).all()]
        return next((i for i, c in enumerate(classes) if "active" in c), -1)

    first = active_index()
    page.keyboard.press("ArrowDown")
    _wait_until(lambda: active_index() != first, message="ArrowDown did not move the cursor")
    moved = active_index()

    page.keyboard.press("ArrowUp")
    _wait_until(lambda: active_index() != moved, message="ArrowUp did not move the cursor back")


def test_escape_closes_the_search_panel(page: Page, shared_server: ProseviewServer):
    open_dashboard(page, shared_server)
    search_for(page, "Rena")
    page.wait_for_selector("#searchResults", state="visible")

    page.keyboard.press("Escape")

    page.wait_for_selector("#searchResults", state="hidden")


@pytest.mark.parametrize("query", ["the", "a ", "e", "Rena", ".md"])
def test_search_never_exceeds_the_result_cap(page: Page, shared_server: ProseviewServer, query: str):
    """SEARCH_RESULT_CAP bounds the dropdown however broad the query.

    This asserts the invariant, not the overflow banner: prose hits are deduped
    to one row per scene, so a six-scene fixture cannot actually reach 30 rows.
    A test for the "+N more hits hidden" label would need a repo an order of
    magnitude larger and could never fail here.
    """
    open_dashboard(page, shared_server)
    search_for(page, query)
    page.wait_for_timeout(500)

    assert search_rows(page).count() <= 30, f"{query!r} returned more rows than the cap"


def test_search_reports_when_nothing_matches(page: Page, shared_server: ProseviewServer):
    open_dashboard(page, shared_server)
    search_for(page, "zzzznotinthisrepo")

    page.wait_for_selector("#searchResults .search-empty")
    assert search_rows(page).count() == 0
    assert "No matches" in page.locator("#searchResults").inner_text()


# ── unsaved-changes guard ───────────────────────────────────────────────────
#
# The highest-consequence path in the app. A save that breaks fails loudly; a
# discard guard that breaks throws away a writer's prose with no error and no
# way to get it back. Esc is wired at capture phase in 60-selection.js and
# routes through tryEscapeEditMode() in 50-discard-confirm.js.


DIALOG = ".unsaved-dialog-overlay"
TYPED = " An unsaved sentence."


def _dialog(page: Page):
    return page.locator(DIALOG)


def _stage_unsaved_edit(page: Page, server: ProseviewServer) -> str:
    """Enter edit mode, type, and return the file's untouched contents."""
    before = server.scene_path().read_text(encoding="utf-8")
    open_scene(page, server)
    enter_edit_mode(page)
    append_to_paragraph(page, "The loft smelled of cold coffee", TYPED)
    _wait_until(lambda: TYPED.strip() in _editor_text(page))
    return before


def test_escape_with_no_unsaved_edits_leaves_edit_mode_silently(page: Page, server: ProseviewServer):
    before = server.scene_path().read_text(encoding="utf-8")
    open_scene(page, server)
    enter_edit_mode(page)

    page.keyboard.press("Escape")

    page.wait_for_function("() => window._pmEditMode === false")
    assert _dialog(page).count() == 0, "guard prompted despite there being nothing to lose"
    assert server.scene_path().read_text(encoding="utf-8") == before


def test_escape_with_unsaved_edits_prompts_instead_of_discarding(page: Page, server: ProseviewServer):
    before = _stage_unsaved_edit(page, server)

    page.keyboard.press("Escape")

    page.wait_for_selector(DIALOG, state="visible")
    # Nothing may be lost or written while the writer is still deciding.
    assert TYPED.strip() in _editor_text(page)
    assert server.scene_path().read_text(encoding="utf-8") == before


def test_discarding_drops_the_edit_and_never_writes_the_file(page: Page, server: ProseviewServer):
    before = _stage_unsaved_edit(page, server)
    page.keyboard.press("Escape")
    page.wait_for_selector(DIALOG, state="visible")

    page.click(".unsaved-dialog-discard")

    page.wait_for_selector(DIALOG, state="detached")
    _wait_until(lambda: TYPED.strip() not in _editor_text(page),
                message="discard left the edit in the editor")
    page.wait_for_function("() => window._pmEditMode === false")
    assert server.scene_path().read_text(encoding="utf-8") == before


def test_saving_from_the_guard_persists_the_edit(page: Page, server: ProseviewServer):
    path = server.scene_path()
    _stage_unsaved_edit(page, server)
    page.keyboard.press("Escape")
    page.wait_for_selector(DIALOG, state="visible")

    page.click(".unsaved-dialog-save")

    _wait_until(lambda: TYPED.strip() in path.read_text(encoding="utf-8"),
                message="Save in the guard did not reach the file")
    assert frontmatter(path.read_text(encoding="utf-8"))


def test_cancelling_the_guard_keeps_the_editor_open_and_dirty(page: Page, server: ProseviewServer):
    before = _stage_unsaved_edit(page, server)
    page.keyboard.press("Escape")
    page.wait_for_selector(DIALOG, state="visible")

    page.click(".unsaved-dialog-cancel")

    page.wait_for_selector(DIALOG, state="detached")
    assert page.evaluate("window._pmEditMode") is True, "cancel dropped out of edit mode"
    assert TYPED.strip() in _editor_text(page)
    assert server.scene_path().read_text(encoding="utf-8") == before


def test_escape_inside_the_guard_dismisses_it_without_discarding(page: Page, server: ProseviewServer):
    """Esc opened the guard; Esc again must not be read as 'yes, throw it away'."""
    before = _stage_unsaved_edit(page, server)
    page.keyboard.press("Escape")
    page.wait_for_selector(DIALOG, state="visible")

    page.keyboard.press("Escape")

    page.wait_for_selector(DIALOG, state="detached")
    assert TYPED.strip() in _editor_text(page), "second Esc discarded the edit"
    assert page.evaluate("window._pmEditMode") is True
    assert server.scene_path().read_text(encoding="utf-8") == before


def test_enter_inside_the_guard_saves(page: Page, server: ProseviewServer):
    path = server.scene_path()
    _stage_unsaved_edit(page, server)
    page.keyboard.press("Escape")
    page.wait_for_selector(DIALOG, state="visible")

    page.keyboard.press("Enter")

    _wait_until(lambda: TYPED.strip() in path.read_text(encoding="utf-8"),
                message="Enter did not take the guard's default action")


def test_clicking_the_backdrop_dismisses_the_guard_without_discarding(page: Page, server: ProseviewServer):
    before = _stage_unsaved_edit(page, server)
    page.keyboard.press("Escape")
    page.wait_for_selector(DIALOG, state="visible")

    # Corner of the overlay, well clear of the centred dialog box.
    _dialog(page).click(position={"x": 5, "y": 5})

    page.wait_for_selector(DIALOG, state="detached")
    assert TYPED.strip() in _editor_text(page), "a stray backdrop click discarded the edit"
    assert server.scene_path().read_text(encoding="utf-8") == before


# ── inline annotation editing ───────────────────────────────────────────────
#
# TODO/NOTE comments render as atom nodes with their own node view. Clicking one
# in read mode enters edit mode with autoSave on, so Save and Resolve write
# straight through to the file.


TODO_BODY = "Tighten this opening beat"
NOTE_BODY = "Patel should not know about the safe yet"


def open_annotated_scene(page: Page, server: ProseviewServer) -> Path:
    open_scene(page, server, ANNOTATED_SCENE_REL)
    page.wait_for_selector(".pm-annotation")
    return server.scene_path(ANNOTATED_SCENE_REL)


def wait_for_annotation_editor(page: Page):
    """Wait until the annotation's box is not just present but focused.

    The node view focuses the field and selects its contents from a
    ``setTimeout(..., 0)``. Typing before that lands appends instead of
    replacing, so waiting on the element alone is a race.
    """
    page.wait_for_selector(".pm-annotation-editing .pm-annotation-edit-text")
    page.wait_for_function(
        "() => document.activeElement"
        " && document.activeElement.classList.contains('pm-annotation-edit-text')"
    )
    return page.locator(".pm-annotation-editing .pm-annotation-edit-text")


def click_annotation(page: Page, body: str):
    marker = page.locator(f".pm-annotation:has-text('{body}')")
    marker.wait_for(state="visible")
    marker.click()
    return wait_for_annotation_editor(page)


def test_annotations_render_as_markers_not_raw_comments(page: Page, server: ProseviewServer):
    open_annotated_scene(page, server)

    assert page.locator(".pm-annotation-todo").count() == 1
    assert page.locator(".pm-annotation-note").count() == 1
    assert TODO_BODY in page.locator(".pm-annotation-todo").inner_text()
    # The raw comment syntax must never be visible to the writer.
    assert "<!--" not in _editor_text(page)


def test_clicking_a_todo_opens_it_for_editing_and_enters_edit_mode(page: Page, server: ProseviewServer):
    open_annotated_scene(page, server)
    assert page.evaluate("window._pmEditMode") is not True

    editable = click_annotation(page, TODO_BODY)

    assert editable.inner_text().strip() == TODO_BODY
    assert page.evaluate("window._pmEditMode") is True, "editing an annotation did not enter edit mode"
    assert page.locator(".pm-annotation-save").is_visible()


def test_editing_a_todo_inline_writes_it_back_to_the_file(page: Page, server: ProseviewServer):
    path = open_annotated_scene(page, server)
    click_annotation(page, TODO_BODY)

    # The node view selects the existing body on focus, so typing replaces it.
    page.keyboard.type("Cut the opening beat entirely")
    page.click(".pm-annotation-save")

    _wait_until(lambda: "Cut the opening beat entirely" in path.read_text(encoding="utf-8"),
                message="inline TODO edit never reached the file")
    after = path.read_text(encoding="utf-8")
    assert "<!-- TODO: Cut the opening beat entirely -->" in after
    assert TODO_BODY not in after
    # The neighbouring note and the frontmatter must be untouched.
    assert f"<!-- NOTE[continuity]: {NOTE_BODY} -->" in after


def test_editing_a_note_inline_preserves_its_tag(page: Page, server: ProseviewServer):
    path = open_annotated_scene(page, server)
    click_annotation(page, NOTE_BODY)

    page.keyboard.type("Patel learns about the safe in chapter three")
    page.click(".pm-annotation-save")

    # Wait on a phrase that appears nowhere else -- "chapter three" is already
    # in this scene's frontmatter `todos:`, so it would match before the save.
    _wait_until(lambda: "Patel learns about the safe" in path.read_text(encoding="utf-8"),
                message="inline note edit never reached the file")
    after = path.read_text(encoding="utf-8")
    assert "<!-- NOTE[continuity]: Patel learns about the safe in chapter three -->" in after
    assert "NOTE[note]" not in after, "the tag was reset to the default on save"


def test_resolving_a_todo_removes_it_from_the_file(page: Page, server: ProseviewServer):
    path = open_annotated_scene(page, server)
    before = path.read_text(encoding="utf-8")
    click_annotation(page, TODO_BODY)

    # Labelled "Resolve" for TODOs and "Delete" for notes; same control.
    page.click(".pm-annotation-delete")

    _wait_until(lambda: "<!-- TODO:" not in path.read_text(encoding="utf-8"),
                message="resolving the TODO did not remove it from the file")
    after = path.read_text(encoding="utf-8")
    assert f"<!-- NOTE[continuity]: {NOTE_BODY} -->" in after
    assert "Patel arrived with the ledger" in after, "resolving an annotation ate the prose"
    assert frontmatter(after) == frontmatter(before)


def test_cancelling_an_inline_annotation_edit_leaves_the_file_untouched(page: Page, server: ProseviewServer):
    path = open_annotated_scene(page, server)
    before = path.read_text(encoding="utf-8")
    click_annotation(page, TODO_BODY)

    page.keyboard.type("This should never be written")
    page.click(".pm-annotation-cancel")

    page.wait_for_selector(".pm-annotation-editing", state="detached")
    page.wait_for_timeout(1000)
    assert path.read_text(encoding="utf-8") == before
    assert TODO_BODY in page.locator(".pm-annotation-todo").inner_text()


def test_insert_affordance_adds_a_new_todo_to_a_paragraph(page: Page, server: ProseviewServer):
    """Hovering a paragraph in edit mode offers a TODO insertion point."""
    path = open_annotated_scene(page, server)
    enter_edit_mode(page)

    page.hover("#sceneProseHost .ProseMirror p")
    affordance = page.locator("#pmInsertAffordance")
    affordance.wait_for(state="visible")
    affordance.click()

    wait_for_annotation_editor(page)
    page.keyboard.type("Added from the gutter affordance")
    page.click(".pm-annotation-save")

    # Inserting does not autosave -- the affordance path leaves the writer in
    # control, so the edit only lands once they save the scene.
    page.wait_for_timeout(500)
    assert "Added from the gutter affordance" not in path.read_text(encoding="utf-8")

    # Mod-S is a ProseMirror keymap binding, so the editor needs focus back --
    # rendering the annotation read-only left it on the body.
    page.click("#sceneProseHost .ProseMirror p")
    save_scene(page)
    _wait_until(lambda: "Added from the gutter affordance" in path.read_text(encoding="utf-8"),
                message="the inserted TODO never reached the file")
    assert "<!-- TODO: Added from the gutter affordance -->" in path.read_text(encoding="utf-8")


def _add_todo_from_gutter(page: Page, before: str) -> None:
    page.hover(f"#sceneProseHost .ProseMirror p:has-text('{before}')")
    affordance = page.locator("#pmInsertAffordance")
    affordance.wait_for(state="visible")
    # Dispatched rather than clicked: moving the mouse onto the "+" can
    # cross the gutter, which hides it, when the page is still settling.
    affordance.dispatch_event("click")
    wait_for_annotation_editor(page)


def _top_level_blocks(page: Page) -> list[str]:
    return page.evaluate(
        "() => _pmView.state.doc.content.content.map(n => n.attrs.raw || n.textContent)"
    )


def test_cancelling_a_todo_added_from_the_gutter_removes_it(page: Page, server: ProseviewServer):
    open_annotated_scene(page, server)
    enter_edit_mode(page)
    before = _top_level_blocks(page)

    _add_todo_from_gutter(page, "Patel arrived")
    page.click(".pm-annotation-cancel")

    page.wait_for_selector(".pm-annotation-editing", state="detached")
    assert _top_level_blocks(page) == before, "the cancelled TODO stayed in the scene"
    assert page.evaluate("window._pmDirty") is False, "cancelling left the scene marked unsaved"


def test_clicking_outside_unchanged_todo_exits_edit_mode(page: Page, server: ProseviewServer):
    """Clicking outside an unchanged TODO exits edit mode and restores reading mode."""
    open_annotated_scene(page, server)
    assert page.evaluate("window._pmEditMode") is not True

    click_annotation(page, TODO_BODY)
    assert page.locator(".pm-annotation-editing").count() == 1
    assert page.evaluate("window._pmEditMode") is True

    # Click outside on a paragraph in the scene prose host
    page.click("#sceneProseHost p")
    page.wait_for_selector(".pm-annotation-editing", state="detached")
    assert page.locator(".pm-annotation-editing").count() == 0
    assert TODO_BODY in page.locator(".pm-annotation-todo").inner_text()
    assert page.evaluate("window._pmEditMode") is False


def test_clicking_outside_modified_todo_retains_edit_mode(page: Page, server: ProseviewServer):
    """Clicking outside a modified TODO does not dismiss it, preserving unsaved edits."""
    open_annotated_scene(page, server)
    click_annotation(page, TODO_BODY)
    assert page.locator(".pm-annotation-editing").count() == 1

    page.keyboard.type("Modified todo text that should not disappear")
    # Click outside on a paragraph
    page.click("#sceneProseHost p")
    page.wait_for_timeout(300)

    # Remains in edit mode with modified content
    assert page.locator(".pm-annotation-editing").count() == 1
    assert "Modified todo text" in page.locator(".pm-annotation-editing .pm-annotation-edit-text").inner_text()


def test_clicking_outside_unchanged_note_exits_edit_mode(page: Page, server: ProseviewServer):
    """Clicking outside an unchanged Note also exits edit mode."""
    open_annotated_scene(page, server)
    click_annotation(page, NOTE_BODY)
    assert page.locator(".pm-annotation-editing").count() == 1

    page.click("#sceneProseHost p")
    page.wait_for_selector(".pm-annotation-editing", state="detached")
    assert page.locator(".pm-annotation-editing").count() == 0
    assert NOTE_BODY in page.locator(".pm-annotation-note").inner_text()


def test_backspace_on_empty_line_below_todo_does_not_delete_todo(page: Page, server: ProseviewServer):
    """Hitting backspace on an empty line below a TODO deletes the line, NOT the TODO."""
    open_annotated_scene(page, server)
    enter_edit_mode(page)

    # Insert an empty paragraph directly after the TODO node
    page.evaluate("""() => {
        let pos = null;
        _pmView.state.doc.descendants((node, offset) => {
            if (pos === null && node.type.name === 'annotation') {
                pos = offset + node.nodeSize;
            }
        });
        const p = _pmView.state.schema.nodes.paragraph.createAndFill();
        const tr = _pmView.state.tr.insert(pos, p);
        tr.setSelection(_PM.TextSelection.create(tr.doc, pos + 1));
        _pmView.dispatch(tr);
        _pmView.focus();
    }""")

    assert page.locator(".pm-annotation-todo").count() == 1
    page.keyboard.press("Backspace")

    # The TODO must STILL be there!
    assert page.locator(".pm-annotation-todo").count() == 1
    assert TODO_BODY in page.locator(".pm-annotation-todo").inner_text()


def test_backspace_at_start_of_paragraph_after_todo_preserves_todo(page: Page, server: ProseviewServer):
    """Hitting backspace at start of paragraph after a TODO does not delete the TODO."""
    open_annotated_scene(page, server)
    enter_edit_mode(page)

    # Position cursor at offset 0 of the paragraph right after the annotation
    page.evaluate("""() => {
        let pos = null;
        _pmView.state.doc.descendants((node, offset) => {
            if (pos === null && node.type.name === 'annotation') {
                pos = offset + node.nodeSize;
            }
        });
        _pmView.dispatch(_pmView.state.tr.setSelection(_PM.TextSelection.create(_pmView.state.doc, pos + 1)));
        _pmView.focus();
    }""")

    assert page.locator(".pm-annotation-todo").count() == 1
    page.keyboard.press("Backspace")

    # The TODO must STILL be there!
    assert page.locator(".pm-annotation-todo").count() == 1
    assert TODO_BODY in page.locator(".pm-annotation-todo").inner_text()


def test_the_caret_can_go_between_todos_stacked_together(page: Page, server: ProseviewServer):
    """Two TODOs side by side hold no text between them, so without a gap
    cursor the caret skipped past and typing landed in the next paragraph."""
    open_annotated_scene(page, server)
    enter_edit_mode(page)
    for body in ("Beat one", "Beat two"):
        _add_todo_from_gutter(page, "Patel arrived")
        page.keyboard.type(body)
        page.click(".pm-annotation-save")
        page.wait_for_selector(".pm-annotation-editing", state="detached")

    # Click in the space between the two new TODOs and type.
    one = page.locator(".pm-annotation:has-text('Beat one')").bounding_box()
    two = page.locator(".pm-annotation:has-text('Beat two')").bounding_box()
    page.mouse.click(one["x"] + 40, (one["y"] + one["height"] + two["y"]) / 2)
    page.keyboard.type("Between")
    blocks = _top_level_blocks(page)
    assert blocks.index("Between") == blocks.index("<!-- TODO: Beat one -->") + 1, blocks

    # And the arrow keys reach the gaps too: up from there stops beside Beat
    # one, and once more goes past it.
    page.evaluate("""() => {
        let at = null;
        _pmView.state.doc.forEach((node, offset) => {
            if (at === null && node.textContent === 'Between') at = offset + 1;
        });
        _pmView.dispatch(_pmView.state.tr.setSelection(_PM.TextSelection.create(_pmView.state.doc, at)));
        _pmView.focus();
    }""")
    page.keyboard.press("ArrowUp")
    page.keyboard.press("ArrowUp")
    page.keyboard.type("Above")
    blocks = _top_level_blocks(page)
    assert blocks.index("Above") == blocks.index("<!-- TODO: Beat one -->") - 1, blocks


def test_the_caret_can_go_between_two_quotes_in_a_row(page: Page, server: ProseviewServer):
    """Each quote keeps its text inside it, so the gap cursor saw no need to
    stop between them, and a click there landed in one of the quotes."""
    scene = server.scene_path()
    scene.write_text(scene.read_text(encoding="utf-8") + "\n> Quote one.\n\n> Quote two.\n", encoding="utf-8")
    server.restart()
    open_scene(page, server)
    enter_edit_mode(page)

    quotes = page.locator("#sceneProseHost blockquote")
    one = quotes.filter(has_text="Quote one").bounding_box()
    two = quotes.filter(has_text="Quote two").bounding_box()
    page.mouse.click(one["x"] + 40, (one["y"] + one["height"] + two["y"]) / 2)
    page.keyboard.type("Clicked")
    blocks = _top_level_blocks(page)
    assert blocks.index("Clicked") == blocks.index("Quote one.") + 1, blocks

    # Down from the end of the first quote stops in the gap too.
    page.keyboard.press("ControlOrMeta+z")
    _caret_at_end_of(page, "Quote one")
    page.keyboard.press("ArrowDown")
    page.keyboard.type("Arrowed")
    blocks = _top_level_blocks(page)
    assert blocks.index("Arrowed") == blocks.index("Quote one.") + 1, blocks


def test_a_todo_has_the_gutter_arrow_to_its_line(page: Page, server: ProseviewServer):
    path = open_annotated_scene(page, server)
    page.evaluate("() => { if (!_lineNumbersOn) toggleLineNumbers(); }")

    todo = page.locator(".pm-annotation-todo")
    todo.hover()
    arrow = todo.locator(".pm-line-jump")
    arrow.wait_for(state="visible")
    line = path.read_text(encoding="utf-8").splitlines().index(f"<!-- TODO: {TODO_BODY} -->") + 1
    assert todo.get_attribute("data-line") == str(line)
    assert arrow.get_attribute("href").endswith(f":{line}")

    # Following it must not open the TODO for editing. (The editor link
    # itself is held back, so the test browser does not try to open it.)
    page.evaluate("() => window.addEventListener('click', e => e.preventDefault(), true)")
    arrow.click()
    page.wait_for_timeout(200)
    assert page.locator(".pm-annotation-editing").count() == 0


def _caret_at_end_of(page: Page, start: str) -> None:
    page.evaluate("""(start) => {
        let at = null;
        _pmView.state.doc.descendants((node, pos) => {
            if (at === null && node.isTextblock && node.textContent.startsWith(start)) at = pos + node.nodeSize - 1;
        });
        _pmView.dispatch(_pmView.state.tr.setSelection(_PM.TextSelection.create(_pmView.state.doc, at)));
        _pmView.focus();
    }""", start)


def test_right_arrow_at_the_end_of_text_stops_before_the_note_after_it(page: Page, server: ProseviewServer):
    """The caret used to skip past the note to the paragraph after it."""
    open_annotated_scene(page, server)
    enter_edit_mode(page)

    _caret_at_end_of(page, "Patel arrived")
    page.keyboard.press("ArrowRight")
    page.keyboard.type("Before the note")
    blocks = _top_level_blocks(page)
    assert blocks.index("Before the note") + 1 == blocks.index(f"<!-- NOTE[continuity]: {NOTE_BODY} -->"), blocks

    # The same from the end of a quote.
    page.evaluate("""() => {
        let at = null;
        _pmView.state.doc.forEach((node, offset) => {
            if (at === null && node.textContent === 'Before the note') at = offset + 1;
        });
        const tr = _pmView.state.tr.setSelection(_PM.TextSelection.create(_pmView.state.doc, at));
        _pmView.dispatch(tr);
        _PM.wrapIn(_PM.mySchema.nodes.blockquote)(_pmView.state, _pmView.dispatch);
    }""")
    _caret_at_end_of(page, "Before the note")
    page.keyboard.press("ArrowRight")
    page.keyboard.type("After the quote")
    blocks = _top_level_blocks(page)
    note = blocks.index(f"<!-- NOTE[continuity]: {NOTE_BODY} -->")
    assert blocks[note - 2:note] == ["Before the note", "After the quote"], blocks


def test_cmd_s_with_no_changes_still_returns_to_reading(page: Page, server: ProseviewServer):
    before = server.scene_path().read_text(encoding="utf-8")
    open_scene(page, server)
    enter_edit_mode(page)
    page.click("#sceneProseHost .ProseMirror p")

    save_scene(page)

    page.wait_for_function("() => window._pmEditMode === false")
    toast = page.locator("#sidebarFileToast")
    toast.wait_for(state="visible")
    assert "No changes" in toast.inner_text()
    assert server.scene_path().read_text(encoding="utf-8") == before

    # Editing again puts the note away at once.
    page.keyboard.press("e")
    page.wait_for_function("() => window._pmEditMode === true")
    assert toast.is_hidden()


def test_one_escape_cancels_a_todo_edit_even_with_the_selection_menu_up(page: Page, server: ProseviewServer):
    """Opening a TODO selects its text, which must not bring up the floating
    selection pill over the inline editor; one Escape cancels just the TODO."""
    path = open_annotated_scene(page, server)
    before = path.read_text(encoding="utf-8")
    enter_edit_mode(page)
    click_annotation(page, TODO_BODY)
    page.wait_for_selector(".pm-annotation-editing", state="visible")
    assert not page.locator("#selectionPill").is_visible()

    page.keyboard.press("Escape")

    page.wait_for_selector(".pm-annotation-editing", state="detached")
    assert not page.locator("#selectionPill").is_visible()
    assert page.evaluate("window._pmEditMode") is True, "Escape left edit mode instead of just the TODO"
    assert path.read_text(encoding="utf-8") == before


# ── selection menu ──────────────────────────────────────────────────────────


def test_selection_pill_exposes_every_action(page: Page, server: ProseviewServer):
    open_scene(page, server)
    open_selection_menu(page, "the slow algebra")

    menu = page.locator("#selectionPillMenu")
    for control in ("selectionEditorBtn", "selectionCommentBtn",
                    "selectionCodexBtn", "selectionSkillsBtn"):
        assert menu.locator(f"#{control}").is_visible(), f"{control} missing from the pill"


def test_keyboard_selection_exposes_the_same_action_menu(page: Page, server: ProseviewServer):
    open_scene(page, server)
    enter_edit_mode(page)
    page.evaluate(
        """() => {
            const text = document.querySelector('#sceneProseHost .ProseMirror p').firstChild;
            const range = document.createRange();
            range.setStart(text, 0);
            range.collapse(true);
            const selection = window.getSelection();
            selection.removeAllRanges();
            selection.addRange(range);
            document.querySelector('#sceneProseHost .ProseMirror').focus();
        }"""
    )
    page.keyboard.press("Shift+ArrowRight")
    assert page.evaluate("window.getSelection().toString().length") == 1
    page.wait_for_selector("#selectionPillBtn", state="visible")
    page.keyboard.press("ControlOrMeta+k")
    page.wait_for_selector("#selectionPillMenu", state="visible")
    assert page.get_by_role("menuitem", name="Add comment").is_visible()


def test_collapsing_a_keyboard_selection_clears_its_action_trigger(
    page: Page,
    server: ProseviewServer,
):
    open_scene(page, server)
    enter_edit_mode(page)
    paragraph = page.locator("#sceneProseHost .ProseMirror p").first
    paragraph.click(position={"x": 8, "y": 8})
    page.keyboard.press("Shift+ArrowRight")
    page.wait_for_selector("#selectionPillBtn", state="visible")

    page.keyboard.press("ArrowRight")
    assert page.evaluate("window.getSelection().isCollapsed")
    page.wait_for_selector("#selectionPill", state="hidden")


def test_page_navigation_keyboard_selection_exposes_the_action_trigger(
    page: Page,
    server: ProseviewServer,
):
    open_scene(page, server)
    enter_edit_mode(page)
    editor = page.locator("#sceneProseHost .ProseMirror")
    editor.focus()
    page.keyboard.press("ControlOrMeta+Home")
    page.keyboard.press("Shift+PageDown")
    assert len(page.evaluate("window.getSelection().toString()")) > 0
    page.wait_for_selector("#selectionPillBtn", state="visible")


def test_selection_menu_has_keyboard_semantics_and_restores_focus(
    page: Page,
    server: ProseviewServer,
):
    open_scene(page, server)
    select_prose(page, "the slow algebra")

    trigger = page.locator("#selectionPillBtn")
    menu = page.locator("#selectionPillMenu")
    assert trigger.get_attribute("aria-label") == "Work with selected text"
    assert trigger.get_attribute("aria-haspopup") == "menu"
    assert trigger.get_attribute("aria-controls") == "selectionPillMenu"
    assert trigger.get_attribute("aria-expanded") == "false"
    assert menu.get_attribute("role") == "menu"

    page.keyboard.press("ControlOrMeta+k")

    menu.wait_for(state="visible")
    assert page.locator("#searchPalette").is_hidden()
    assert trigger.get_attribute("aria-expanded") == "true"
    assert page.evaluate("document.activeElement === document.getElementById('selectionRewriteBtn')")
    assert page.locator("#selectionRewriteBtn").get_attribute("aria-controls") == "selectionRewriteMenu"
    assert page.locator("#selectionRewriteBtn").get_attribute("aria-expanded") == "false"
    page.keyboard.press("ArrowRight")
    assert page.locator("#selectionRewriteBtn").get_attribute("aria-expanded") == "true"
    assert page.locator("#selectionRewriteMenu").is_visible()
    page.keyboard.press("ArrowLeft")
    assert page.locator("#selectionRewriteBtn").get_attribute("aria-expanded") == "false"
    assert page.evaluate("document.activeElement === document.getElementById('selectionRewriteBtn')")

    for _ in range(5):
        page.keyboard.press("ArrowDown")
    assert page.evaluate("document.activeElement === document.getElementById('selectionCommentBtn')")
    page.keyboard.press("Enter")
    assert page.evaluate("document.activeElement === document.getElementById('selectionCommentText')")

    page.keyboard.press("Escape")
    assert menu.is_visible()
    assert page.locator("#selectionCommentForm").is_hidden()
    assert page.evaluate("document.activeElement === document.getElementById('selectionCommentBtn')")

    page.keyboard.press("Escape")
    menu.wait_for(state="hidden")
    assert trigger.is_visible()
    assert trigger.get_attribute("aria-expanded") == "false"
    assert page.evaluate("document.activeElement === document.getElementById('selectionPillBtn')")


def test_selection_skills_open_managed_searchable_surface(
    page: Page,
    server: ProseviewServer,
):
    open_scene(page, server)
    open_selection_menu(page, "the slow algebra")

    page.locator("#selectionSkillsBtn").click()
    page.wait_for_selector("#discussPanel", state="visible")
    page.wait_for_function("() => document.querySelectorAll('#discussSkillsPicker .discuss-skill').length >= 2")
    assert "Tighten Prose" in page.locator("#discussSkillsPicker").inner_text()
    page.locator("#discussSkillsPicker .discuss-skill").first.click()
    page.fill("#discussInput", "Review this selected passage")
    page.click("#discussSend")
    wait_for_discuss_answer(page)

    received = (server.env["HOME"] and Path(server.env["HOME"]) / "fake-codex-received.jsonl").read_text(encoding="utf-8")
    assert '"type": "skill"' in received


def test_selection_shortcut_falls_back_to_search_after_selection_is_cleared(
    page: Page,
    server: ProseviewServer,
):
    open_scene(page, server)
    select_prose(page, "the slow algebra")
    page.keyboard.press("ControlOrMeta+k")
    page.keyboard.press("Escape")
    page.keyboard.press("Escape")

    page.locator("#sceneProseHost .ProseMirror p").first.click()
    assert page.evaluate("window.getSelection().isCollapsed")
    assert page.locator("#selectionPill").is_hidden()

    page.keyboard.press("ControlOrMeta+k")

    page.wait_for_selector("#searchPalette", state="visible")
    assert page.locator("#selectionPillMenu").is_hidden()
    assert page.evaluate("document.activeElement === document.getElementById('searchBox')")


def test_selection_pill_reanchors_with_the_scene_scroll_container(
    page: Page,
    server: ProseviewServer,
):
    page.set_viewport_size({"width": 1024, "height": 768})
    open_scene(page, server)
    page.evaluate(
        "document.querySelector('#sceneModal .modal-content').style.scrollBehavior = 'auto'"
    )
    select_prose(page, "the slow algebra", block="center")
    page.wait_for_timeout(50)

    before = page.evaluate(
        """() => ({
            anchorTop: currentSelectionRange.getBoundingClientRect().top,
            pillTop: document.getElementById('selectionPillBtn').getBoundingClientRect().top,
        })"""
    )
    page.evaluate(
        """() => {
            const scroller = document.querySelector('#sceneModal .modal-content');
            scroller.scrollTop += 40;
        }"""
    )
    page.wait_for_function(
        "before => Math.abs(currentSelectionRange.getBoundingClientRect().top - before) > 20",
        arg=before["anchorTop"],
    )
    page.wait_for_timeout(50)
    after = page.evaluate(
        """() => ({
            anchorTop: currentSelectionRange.getBoundingClientRect().top,
            pillTop: document.getElementById('selectionPillBtn').getBoundingClientRect().top,
        })"""
    )

    anchor_delta = after["anchorTop"] - before["anchorTop"]
    pill_delta = after["pillTop"] - before["pillTop"]
    assert abs(anchor_delta - pill_delta) < 2
    assert_fully_inside_viewport(page, "#selectionPillBtn")


def test_selection_form_is_a_separate_accessible_surface(
    page: Page,
    server: ProseviewServer,
):
    open_scene(page, server)
    open_selection_menu(page, "the slow algebra")

    page.locator("#selectionCommentBtn").click()

    assert page.locator("#selectionPillMenu").is_hidden()
    form = page.locator("#selectionCommentForm")
    assert form.is_visible()
    assert form.get_attribute("role") == "dialog"
    assert form.get_attribute("aria-label") == "Add comment to selected text"
    assert page.locator("#selectionCommentModeComment").get_attribute("aria-checked") == "true"
    assert page.locator("#selectionCommentModeTodo").get_attribute("aria-checked") == "false"
    assert form.evaluate("el => el.getBoundingClientRect().width >= 320")
    assert form.evaluate("el => getComputedStyle(el).resize") == "both"
    expect(page.locator("#selectionCommentHint")).to_contain_text("Never prints in exports")
    assert page.locator("#selectionCommentHint a").count() == 0
    expect(page.locator("#selectionCommentPreview")).to_contain_text("<!-- your note -->")
    before_size = form.evaluate("el => { const r = el.getBoundingClientRect(); return [r.width, r.height]; }")
    page.locator("#selectionCommentModeTodo").click()
    assert page.locator("#selectionCommentModeTodo").get_attribute("aria-checked") == "true"
    after_size = form.evaluate("el => { const r = el.getBoundingClientRect(); return [r.width, r.height]; }")
    assert after_size == before_size
    expect(page.locator("#selectionCommentHint")).to_contain_text("Like a comment,")
    expect(page.locator("#selectionCommentHint")).not_to_contain_text("AI Suggest")
    tasks_link = page.locator("#selectionCommentHint a.comment-tasks-link")
    expect(tasks_link).to_have_text("Tasks")
    assert tasks_link.get_attribute("href") == "#/tab/tasks"
    expect(page.locator("#selectionCommentPreview")).to_contain_text("<!-- TODO:")
    assert page.locator("#selectionCommentForm .selection-comment-resize-hint").count() == 0
    assert page.locator("#selectionCommentTasksBadge").count() == 0
    assert page.locator("#selectionPillBtn").get_attribute("aria-expanded") == "false"
    assert page.locator("#selectionPill [role='menuitem']:visible").count() == 0

    page.keyboard.press("Escape")
    assert form.is_hidden()
    assert page.locator("#selectionPillMenu").is_visible()
    assert page.locator("#selectionPillMenu").get_attribute("role") == "menu"
    assert page.evaluate("document.activeElement === document.getElementById('selectionCommentBtn')")


def test_selection_menu_tab_dismisses_to_a_page_control(
    page: Page,
    server: ProseviewServer,
):
    open_scene(page, server)
    select_prose(page, "the slow algebra")
    page.keyboard.press("ControlOrMeta+k")
    assert page.evaluate("document.activeElement === document.getElementById('selectionRewriteBtn')")

    page.keyboard.press("Tab")
    assert page.locator("#selectionPillMenu").is_hidden()
    assert page.evaluate(
        "document.activeElement !== document.body && !document.getElementById('selectionPill').contains(document.activeElement)"
    )


@pytest.mark.parametrize(
    ("opener_id", "form_id", "first_id", "last_id"),
    [
        ("selectionCommentBtn", "selectionCommentForm", "selectionCommentModeComment", "selectionCommentCancel"),
    ],
)
def test_selection_dialogs_trap_tab_focus(
    page: Page,
    server: ProseviewServer,
    opener_id: str,
    form_id: str,
    first_id: str,
    last_id: str,
):
    open_scene(page, server)
    open_selection_menu(page, "the slow algebra")
    page.locator(f"#{opener_id}").click()
    assert page.locator(f"#{form_id}").is_visible()

    page.locator(f"#{first_id}").focus()
    page.keyboard.press("Shift+Tab")
    assert page.evaluate(
        "lastId => document.activeElement === document.getElementById(lastId)",
        last_id,
    )

    page.keyboard.press("Tab")
    assert page.evaluate(
        "firstId => document.activeElement === document.getElementById(firstId)",
        first_id,
    )
    assert page.locator(f"#{form_id}").is_visible()


def test_a_late_look_at_the_same_selection_keeps_its_menu_open(page: Page, server: ProseviewServer):
    """A deferred read of the selection must not shut a menu opened since.

    Selecting schedules a second look at the selection a moment later. Ctrl+K
    inside that moment opened the menu, then the late look showed the pill
    again for the same text -- which collapsed the menu out from under the
    writer. Choosing different text still starts over.
    """
    open_scene(page, server)
    select_prose(page, "the slow algebra")
    page.keyboard.press("ControlOrMeta+k")
    page.wait_for_selector("#selectionCommentBtn", state="visible")

    # The look a mouseup schedules (10 ms out), landing after the menu opened.
    page.evaluate(
        """() => new Promise(resolve => {
            document.getElementById('modalBody').dispatchEvent(new MouseEvent('mouseup', {bubbles: true}));
            setTimeout(resolve, 60);
        })"""
    )
    assert page.locator("#selectionCommentBtn").is_visible()

    # Different text is a new selection: its own late look closes the menu.
    select_prose(page, "cold coffee")
    page.wait_for_selector("#selectionPillMenu", state="hidden")


@pytest.mark.parametrize("dirty", [False, True])
def test_selection_escape_precedes_edit_mode_escape(
    page: Page,
    server: ProseviewServer,
    dirty: bool,
):
    open_scene(page, server)
    enter_edit_mode(page)
    if dirty:
        append_to_paragraph(page, "The loft smelled of cold coffee", TYPED)
        assert TYPED.strip() in _editor_text(page)
    select_prose(page, "the slow algebra")
    page.keyboard.press("ControlOrMeta+k")
    page.locator("#selectionCommentBtn").click()
    assert page.locator("#selectionCommentForm").is_visible()

    page.keyboard.press("Escape")
    assert page.locator("#selectionCommentForm").is_hidden()
    assert page.locator("#selectionPillMenu").is_visible()
    assert page.evaluate("window._pmEditMode === true")
    assert page.locator(DIALOG).count() == 0

    page.keyboard.press("Escape")
    assert page.locator("#selectionPillMenu").is_hidden()
    assert page.locator("#selectionPillBtn").is_visible()
    assert page.evaluate("window._pmEditMode === true")
    assert page.locator(DIALOG).count() == 0

    page.keyboard.press("Escape")
    assert page.locator("#selectionPill").is_hidden()
    assert page.evaluate("window._pmEditMode === true")
    assert page.locator(DIALOG).count() == 0

    page.keyboard.press("Escape")
    if dirty:
        page.wait_for_selector(DIALOG, state="visible")
        assert page.evaluate("window._pmEditMode === true")
    else:
        page.wait_for_function("() => window._pmEditMode === false")
        assert page.locator(DIALOG).count() == 0


@pytest.mark.parametrize(
    ("width", "height", "zoom", "theme"),
    [(1400, 1000, 1, "light"), (1024, 768, 2, "dark")],
)
def test_selection_menu_and_managed_dock_stay_inside_the_visual_viewport(
    page: Page,
    server: ProseviewServer,
    width: int,
    height: int,
    zoom: int,
    theme: str,
):
    page.set_viewport_size({"width": width, "height": height})
    open_scene(page, server)
    open_scene_appearance(page)
    page.select_option("#modalThemeSelect", theme)
    page.evaluate("zoom => { document.body.style.zoom = String(zoom); }", zoom)
    if zoom > 1:
        page.wait_for_function("() => document.documentElement.dataset.cssZoom === 'true'")

    select_prose(page, "the slow algebra", block="end")
    assert_fully_inside_viewport(page, "#selectionPillBtn")

    page.locator("#selectionPillBtn").click()
    page.wait_for_selector("#selectionPillMenu", state="visible")
    assert_fully_inside_viewport(page, "#selectionPillMenu")

    page.locator("#selectionCodexBtn").click()
    page.wait_for_selector("#discussPanel", state="visible")
    page.wait_for_function("() => chatInputHasFocus(document.getElementById('discussInput'))")
    assert page.locator("#selectionPillMenu").is_hidden()
    assert_fully_inside_viewport(page, "#discussPanel")
    assert_fully_inside_viewport(page, "#discussInput")
    assert_fully_inside_viewport(page, "#discussSend")


def test_selection_add_todo_writes_the_comment_to_the_file(page: Page, server: ProseviewServer):
    path = server.scene_path()
    open_scene(page, server)
    open_selection_menu(page, "It is sticking again")

    page.click("#selectionCommentBtn")
    assert page.locator("#selectionCommentModeComment").get_attribute("aria-checked") == "true"
    page.click("#selectionCommentModeTodo")
    expect(page.locator("#selectionCommentHint")).to_contain_text("Like a comment,")
    page.fill("#selectionCommentText", "Sharpen Lowe's entrance")
    expect(page.locator("#selectionCommentPreview")).to_contain_text('<!-- TODO: Sharpen Lowe\'s entrance | "It is sticking again" -->')
    page.click("#selectionCommentSubmit")

    # The selected passage is appended to the note, so the TODO still reads as
    # an instruction once the paragraph around it has moved on.
    expected = '<!-- TODO: Sharpen Lowe\'s entrance | "It is sticking again" -->'
    _wait_until(lambda: expected in path.read_text(encoding="utf-8"),
                message="TODO from the selection menu never reached the file")

    text = path.read_text(encoding="utf-8")
    assert text.index("<!-- TODO:") < text.index("It is sticking again")


def test_selection_add_plain_comment_writes_html_comment(page: Page, server: ProseviewServer):
    path = server.scene_path()
    open_scene(page, server)
    open_selection_menu(page, "It is not the safe")

    page.click("#selectionCommentBtn")
    assert page.locator("#selectionCommentModeComment").get_attribute("aria-checked") == "true"
    page.fill("#selectionCommentText", "Maybe trim this beat later")
    expect(page.locator("#selectionCommentPreview")).to_contain_text("<!-- Maybe trim this beat later -->")
    page.click("#selectionCommentSubmit")

    _wait_until(
        lambda: "<!-- Maybe trim this beat later -->" in path.read_text(encoding="utf-8"),
        message="plain comment never reached the file",
    )


def test_selection_comment_tasks_link_navigates_to_tasks_view(page: Page, server: ProseviewServer):
    open_scene(page, server)
    open_selection_menu(page, "It is sticking again")

    page.click("#selectionCommentBtn")
    page.click("#selectionCommentModeTodo")
    page.click("#selectionCommentHint a.comment-tasks-link")

    expect(page.locator("#tab-tasks")).to_be_visible()
    expect(page.locator("#sceneModal")).to_be_hidden()
    expect(page.locator("#selectionCommentForm")).to_be_hidden()
    assert page.evaluate("() => location.hash") == "#/tab/tasks"


def test_comment_syntax_setting_writes_obsidian_percent_comments(page: Page, server: ProseviewServer):
    path = server.scene_path()
    open_scene(page, server)
    page.evaluate("() => openSettings()")
    page.wait_for_selector("#setting_comment_syntax", state="visible")
    page.select_option("#setting_comment_syntax", "obsidian")
    page.click("#settingsSaveBtn")
    page.wait_for_function("() => window.commentSyntax === 'obsidian'")
    page.keyboard.press("Escape")

    open_selection_menu(page, "It is not the safe")
    page.click("#selectionCommentBtn")
    page.fill("#selectionCommentText", "Obsidian style remark")
    expect(page.locator("#selectionCommentPreview")).to_contain_text("%% Obsidian style remark %%")
    page.click("#selectionCommentSubmit")

    _wait_until(
        lambda: "%% Obsidian style remark %%" in path.read_text(encoding="utf-8"),
        message="Obsidian-format comment never reached the file",
    )


def test_plain_html_comment_stays_plain_and_obsidian_todo_shows_pill(page: Page, server: ProseviewServer):
    path = server.scene_path()
    original = path.read_text(encoding="utf-8")
    injected = (
        original.rstrip()
        + "\n\n<!-- maybe cut this beat -->\n\n"
        + "%% standalone plain obsidian comment %%\n\n"
        + "%% TODO: check train timetable %%\n\n"
        + "He paused <!-- inline clock check --> %% inline obsidian check %% before opening the door.\n"
    )
    path.write_text(injected, encoding="utf-8")
    open_scene(page, server)

    # Plain HTML comment renders as Comment (not TODO) and stays plain on edit+save.
    comment_pill = page.locator("#sceneProseHost .pm-annotation-comment", has_text="maybe cut this beat")
    expect(comment_pill).to_be_visible()

    # Standalone %% comments and %% TODO: %% render as pills; mid-sentence inline comments stay hidden.
    obs_plain = page.locator("#sceneProseHost .pm-annotation-comment", has_text="standalone plain obsidian comment")
    expect(obs_plain).to_be_visible()
    obs_todo = page.locator("#sceneProseHost .pm-annotation-todo", has_text="check train timetable")
    expect(obs_todo).to_be_visible()
    expect(page.locator("#sceneProseHost .pm-inline-html-comment")).to_be_hidden()
    expect(page.locator("#sceneProseHost .pv-obsidian-comment")).to_be_hidden()

    # Editing and saving the plain comment must not rewrite it into <!-- TODO: ... -->.
    comment_pill.click()
    editor_box = page.locator("#sceneProseHost .pm-annotation-comment .pm-annotation-edit-text")
    expect(editor_box).to_be_visible()
    editor_box.fill("maybe cut this beat later")
    page.locator("#sceneProseHost .pm-annotation-comment .pm-annotation-save").click()
    _wait_until(
        lambda: "<!-- maybe cut this beat later -->" in path.read_text(encoding="utf-8"),
        message="plain comment was rewritten instead of staying plain",
    )
    saved = path.read_text(encoding="utf-8")
    assert "<!-- TODO: maybe cut this beat later -->" not in saved
    assert "<!-- inline clock check -->" in saved
    assert "%% inline obsidian check %%" in saved

    # Toggling the Obsidian %% TODO: %% off TODO preserves its %% wrapper.
    obs_todo = page.locator("#sceneProseHost .pm-annotation-todo", has_text="check train timetable")
    obs_todo.click()
    page.locator("#sceneProseHost .pm-annotation-editing .pv-comment-switch-btn", has_text="Comment").click()
    expect(page.locator("#sceneProseHost .pm-annotation-editing .selection-comment-preview-code")).to_contain_text("%% check train timetable %%")
    page.locator("#sceneProseHost .pm-annotation-editing .pm-annotation-save").click()
    _wait_until(
        lambda: "%% check train timetable %%" in path.read_text(encoding="utf-8"),
        message="toggling %% TODO did not preserve %% wrapper",
    )
    assert "%% TODO: check train timetable %%" not in path.read_text(encoding="utf-8")


@pytest.mark.allow_http_errors("/insert-todo")
def test_stale_selection_reports_an_error_instead_of_annotating_the_wrong_paragraph(
    page: Page, server: ProseviewServer
):
    """A selection that no longer matches the file must not silently relocate.

    The annotation used to fall back to the first paragraph of the scene, so a
    passage edited in another editor since the page loaded put the comment at
    the top of the file with a success message. Now the endpoint answers 500 and
    the page surfaces it -- hence the ``allow_http_errors`` marker, which also
    proves the fixture's 5xx guard fires.
    """
    path = server.scene_path()
    before = path.read_text(encoding="utf-8")
    open_scene(page, server)

    # Post the selection the page would send if its anchor paragraph had been
    # rewritten in another editor. Editing the file on disk instead would trip
    # live reload and tear the selection down before the request went out.
    result = page.evaluate(
        """async (absPath) => {
            const r = await fetch('/insert-todo', {
                method: 'POST',
                headers: pvHeaders(),
                body: JSON.stringify({
                    abs_path: absPath,
                    selection_text: 'a paragraph that no longer exists in this scene',
                    txt_line_offset: 0,
                    todo_text: 'should never land',
                }),
            });
            return {status: r.status, body: await r.json()};
        }""",
        str(path),
    )

    assert result["status"] == 500
    assert "Could not find the selected passage" in result["body"]["error"]
    assert path.read_text(encoding="utf-8") == before, "a rejected annotation must not touch the file"


def test_file_preview_renders_tables_and_rules_rather_than_raw_source(
    page: Page, server: ProseviewServer
):
    """Block Markdown in a non-scene document must actually render.

    ``renderSafeMarkdown`` walks an allowlist of token types and falls back to
    dumping ``token.raw`` for anything it does not know. ``table`` and ``hr``
    were missing, so a planning document showed its tables as one run-on line of
    pipes and its rules as literal ``---``.
    """
    page.goto(f"{server.base_url}#/file/plans/structure-notes.md", wait_until="load")
    page.wait_for_selector("#filePreviewBody", state="visible")
    page.wait_for_selector("#filePreviewBody table")

    body = page.locator("#filePreviewBody")
    assert body.locator("hr").count() == 1
    assert body.locator("table thead th").count() == 3
    assert body.locator("table tbody tr").count() == 2
    assert "ch01" in body.locator("table tbody tr").first.inner_text()

    # Nothing may remain as raw pipe-table source.
    assert "| --- |" not in body.inner_text()
    assert "\n---\n" not in body.inner_text()

    # Right-aligned column from the `---:` marker survives.
    assert "right" in body.locator("table thead th").last.get_attribute("style")


def test_repo_images_render_and_raw_img_tags_cannot_carry_script(
    page: Page, server: ProseviewServer
):
    """Markdown and raw ``<img>`` both render, through the contained route.

    The raw-tag path is the sharp one: the token is literal HTML, so it is
    parsed attribute by attribute against an allowlist rather than handed to
    ``innerHTML``. An ``onerror`` must not survive that.
    """
    page.goto(f"{server.base_url}#/file/plans/images-demo.md", wait_until="load")
    page.wait_for_selector("#filePreviewBody img")

    images = page.locator("#filePreviewBody img")
    assert images.count() == 3, "markdown, raw tag, and remote should all produce an <img>"

    # The relative reference resolved against the document's own directory.
    markdown_img = images.nth(0)
    assert markdown_img.get_attribute("src") == "/repo-asset/img/cover.png"
    assert markdown_img.get_attribute("alt") == "The cover"
    # It actually decoded, so the route really served the bytes.
    assert page.evaluate(
        "() => { const i = document.querySelectorAll('#filePreviewBody img')[0];"
        " return i.complete && i.naturalWidth > 0; }"
    )

    raw_img = images.nth(1)
    assert raw_img.get_attribute("src") == "/repo-asset/img/cover.png"
    assert raw_img.get_attribute("alt") == "Raw tag"
    assert raw_img.get_attribute("width") == "10", "allowlisted attribute should survive"
    assert raw_img.get_attribute("onerror") is None, "event handler must be stripped"
    assert page.evaluate("() => window.__pwned === undefined"), "no handler may have fired"

    # Remote images load at the default `images: all`, with no referrer leak.
    assert images.nth(2).get_attribute("src") == "https://example.invalid/remote.png"
    assert images.nth(2).get_attribute("referrerpolicy") == "no-referrer"


@pytest.mark.allow_js_errors("__pv_images_off")
def test_images_off_falls_back_to_alt_text(page: Page, server: ProseviewServer):
    """With ``images: off`` nothing loads and the alt text shows instead."""
    page.goto(f"{server.base_url}#/file/plans/images-demo.md", wait_until="load")
    page.wait_for_selector("#filePreviewBody img")

    rendered = page.evaluate(
        """() => {
            imagesConfig.mode = 'off';
            const host = document.createElement('div');
            renderSafeMarkdown(host, '![The cover](../img/cover.png)',
                               {basePath: 'plans/images-demo.md'});
            return {imgs: host.querySelectorAll('img').length,
                    text: host.innerText.trim()};
        }"""
    )
    assert rendered["imgs"] == 0
    assert "The cover" in rendered["text"]


def test_agent_output_images_follow_the_remote_setting(page: Page, server: ProseviewServer):
    """Remote images in Discuss require opt-in, and the switch really works.

    The gate exists so this one surface can be turned off on its own: there the
    URL is the model's choice, and fetching it tells that host the reader opened
    the document.
    """
    page.goto(f"{server.base_url}#/file/plans/images-demo.md", wait_until="load")
    page.wait_for_selector("#filePreviewBody img", state="attached")

    rendered = page.evaluate(
        """() => {
            const run = () => {
                const host = document.createElement('div');
                renderDiscussMarkdown(host, '![shot](https://example.invalid/tracker.png)');
                return {imgs: host.querySelectorAll('img').length,
                        placeholders: host.querySelectorAll('.md-image-placeholder').length};
            };
            imagesConfig.remoteInAgentOutput = false;
            const defaultOff = run();
            imagesConfig.remoteInAgentOutput = true;
            const optedIn = run();
            imagesConfig.remoteInAgentOutput = false;
            return {defaultOff, optedIn};
        }"""
    )
    assert rendered["defaultOff"] == {"imgs": 0, "placeholders": 1}
    assert rendered["optedIn"] == {"imgs": 1, "placeholders": 0}


def test_image_paths_cannot_escape_the_repository(page: Page, server: ProseviewServer):
    """Client-side resolution refuses what the server would refuse anyway."""
    page.goto(f"{server.base_url}#/file/plans/images-demo.md", wait_until="load")
    page.wait_for_selector("#filePreviewBody img")

    escaped = page.evaluate(
        """() => ['../../../../etc/passwd', '../../outside.png', '..']
                  .map(src => repoAssetUrl(src, 'plans/images-demo.md'))"""
    )
    assert escaped == [None, None, None], f"a path escaped containment: {escaped}"


def test_chronology_boxes_never_overlap_their_slot(page: Page, server: ProseviewServer):
    """The strip sizes boxes from the slot, and scrolls rather than squashing.

    Box width used to be a fixed 58px while the step shrank with scene count.
    At 39 scenes that gave a 29px step, so every box overlapped its neighbour
    and all the labels were clipped mid-word.
    """
    page.goto(f"{server.base_url}#/tab/timeline", wait_until="load")
    page.wait_for_selector("#timelineContent .story-section")

    layout = page.evaluate(
        """() => {
            const svgs = [...document.querySelectorAll('#timelineContent .story-svg')];
            const svg = svgs[svgs.length - 1];
            if (!svg) return null;
            const rects = [...svg.querySelectorAll('g.story-node rect')];
            if (rects.length < 2) return null;
            const xs = rects.map(r => parseFloat(r.getAttribute('x')));
            const w = parseFloat(rects[0].getAttribute('width'));
            const step = xs[1] - xs[0];
            return {step, boxWidth: w, hasExplicitWidth: svg.hasAttribute('width')};
        }"""
    )
    assert layout, "expected a chronology strip with at least two scenes"
    assert layout["boxWidth"] <= layout["step"], \
        f"box {layout['boxWidth']} is wider than its {layout['step']}px slot"
    assert layout["hasExplicitWidth"], \
        "without an explicit width the SVG scales to fit instead of scrolling"


def test_character_charts_render_multi_word_names(page: Page, server: ProseviewServer):
    """The gap that let the empty co-occurrence chart ship.

    Character names came from ``path.stem.capitalize()``, so ``harbour-master.md``
    became ``Harbour-master`` and matched nothing in the prose. Presence and
    co-occurrence then rendered as empty axes with no explanation. The fixture's
    other characters are all single words, so nothing here could catch it.

    The charts count who is *in* a scene, from its ``characters:`` list, so
    the Harbour Master -- only remembered in ch02 -- joins that list here.
    """
    scene = server.root / "manuscript" / "ch02" / "01-argument.md"
    scene.write_text(
        scene.read_text(encoding="utf-8").replace("  - Patel\n", "  - Patel\n  - Harbour Master\n", 1),
        encoding="utf-8",
    )
    server.restart()
    open_dashboard(page, server)
    page.click('#activityBar [data-tab="analysis"]')
    page.wait_for_selector("#analysisContent:not([hidden])")

    counts = page.evaluate(
        """() => {
            const rows = (id) => {
                const c = chartRefs[id];
                if (!c) return 0;
                return (c.data.datasets || []).reduce((n, d) => n + (d.data || []).length, 0);
            };
            return {presence: rows('presenceChart'), coOccur: rows('coOccurChart'),
                    labels: (chartRefs.presenceChart || {data: {}}).data.datasets
                        ? chartRefs.presenceChart.data.datasets.map(d => d.label) : []};
        }"""
    )
    assert counts["presence"] > 0, "character presence chart is empty"
    assert "Harbour Master" in counts["labels"], \
        f"multi-word character missing from presence: {counts['labels']}"


def test_no_panel_is_ever_silently_empty(page: Page, bare_server: ProseviewServer):
    """The invariant behind a whole class of bugs.

    Against a manuscript with no metadata, every chart has nothing to plot. Each
    one must either draw rows or say why it cannot -- an empty axis box looks
    identical whether the data is absent or the code is broken, which is exactly
    how the character-name derivation bug survived review and the test suite.
    """
    page.goto(bare_server.base_url, wait_until="load")
    page.wait_for_selector("#sceneTable tbody tr", state="attached")
    page.click('#activityBar [data-tab="analysis"]')
    page.wait_for_selector("#analysisContent:not([hidden])")
    page.wait_for_function("() => typeof chartRefs === 'object'")
    page.wait_for_timeout(600)

    verdicts = page.evaluate(
        """() => {
            const out = {};
            ['presenceChart', 'locationChart', 'coOccurChart'].forEach(function(id) {
                const chart = chartRefs[id];
                const rows = chart
                    ? (chart.data.datasets || []).reduce((n, d) => n + (d.data || []).length, 0)
                    : 0;
                // The note replaces the canvas, so look for either.
                const canvas = document.getElementById(id);
                const frame = canvas ? canvas.parentElement : null;
                const note = document.querySelectorAll('.chart-empty');
                out[id] = {rows: rows, explained: !canvas && note.length > 0};
            });
            return out;
        }"""
    )
    for chart, verdict in verdicts.items():
        assert verdict["rows"] > 0 or verdict["explained"], \
            f"{chart} rendered empty with no explanation"


def test_a_manuscript_with_no_frontmatter_is_still_usable(
    page: Page, bare_server: ProseviewServer
):
    """Reading, searching, and the scene table work on prose alone."""
    page.goto(bare_server.base_url, wait_until="load")
    page.wait_for_selector("#sceneTable tbody tr", state="attached")

    assert page.locator("#sceneTable tbody tr.scene-row").count() == 3
    assert page.locator('#sceneTable .scene-table-link[data-scene-path="one.md"]').count() == 1

    page.goto(f"{bare_server.base_url}#/scene/one.md", wait_until="load")
    page.wait_for_selector("#sceneProseHost .ProseMirror")
    page.wait_for_function("() => Number.isFinite(meta['one.md'].mattr) && Number.isFinite(meta['one.md'].mtld)")
    assert "counted the boats" in page.locator("#sceneProseHost .ProseMirror").inner_text()


def test_line_width_control_resizes_the_reading_column_and_persists(
    page: Page, server: ProseviewServer
):
    """One control for measure, not two for margins.

    The reading column is centred, so its width is the only real variable; the
    margins are whatever is left, split evenly. The readout is in characters
    because that is the number a reader is actually choosing.

    Wide viewport on purpose: this is about clamping the *preference*, and at
    the default 1280 the sidebar leaves less room than the 1100px maximum, so
    the container would do the clamping and the assertion would prove nothing.
    """
    page.set_viewport_size({"width": 1700, "height": 900})
    open_scene(page, server)

    width = lambda: page.evaluate(
        "() => Math.round(document.getElementById('sceneProseHost').getBoundingClientRect().width)"
    )
    assert width() == 760, "an unset preference must not clamp to the minimum"
    assert "chars" in page.locator("#modalMeasureOut").inner_text()

    page.evaluate("() => updateReadingMeasure(1000)")
    assert width() == 1000

    page.reload(wait_until="load")
    page.wait_for_selector("#sceneProseHost .ProseMirror")
    assert width() == 1000, "the choice did not survive a reload"

    # Out-of-range values clamp rather than throwing.
    page.evaluate("() => updateReadingMeasure(99999)")
    assert width() == 1100
    page.evaluate("() => updateReadingMeasure('nonsense')")
    assert width() == 760


def test_the_file_preview_uses_the_same_measure(page: Page, server: ProseviewServer):
    """Scenes and documents must not disagree about line length."""
    page.goto(f"{server.base_url}#/scene/{SCENE_REL}", wait_until="load")
    page.wait_for_selector("#sceneProseHost .ProseMirror")
    page.evaluate("() => updateReadingMeasure(620)")

    page.goto(f"{server.base_url}#/file/plans/structure-notes.md", wait_until="load")
    page.wait_for_selector("#filePreviewBody")

    assert page.evaluate(
        "() => Math.round(document.getElementById('filePreviewBody').getBoundingClientRect().width)"
    ) == 620


def test_line_width_full_fills_viewport_in_md_viewer_and_scene(
    page: Page, server: ProseviewServer
):
    """Wide stops (1120..1280) bridge smoothly from 1100px up to Full (1300 / 'full')."""
    page.set_viewport_size({"width": 2000, "height": 900})
    page.goto(f"{server.base_url}#/file/plans/structure-notes.md", wait_until="load")
    page.wait_for_selector("#filePreviewBody")

    page.evaluate("() => updateReadingMeasure(1200)")
    assert page.evaluate("() => document.documentElement.dataset.readingWidth") == "wide"
    mid_w = page.evaluate(
        "() => Math.round(document.getElementById('filePreviewBody').getBoundingClientRect().width)"
    )

    page.evaluate("() => updateReadingMeasure(1300)")
    assert page.evaluate("() => document.documentElement.dataset.readingWidth") == "full"
    assert page.locator("#fileMeasureOut").inner_text() == "Full"
    file_w = page.evaluate(
        "() => Math.round(document.getElementById('filePreviewBody').getBoundingClientRect().width)"
    )
    assert 1120 < mid_w < file_w, f"expected smooth wide step: 1100 < {mid_w} < {file_w}"
    assert file_w > 1600, f"expected full-width md viewer > 1600px, got {file_w}"

    page.reload(wait_until="load")
    page.wait_for_selector("#filePreviewBody")
    assert page.evaluate("() => document.documentElement.dataset.readingWidth") == "full"

    page.goto(f"{server.base_url}#/scene/{SCENE_REL}", wait_until="load")
    page.wait_for_selector("#sceneProseHost .ProseMirror")
    scene_w = page.evaluate(
        "() => Math.round(document.getElementById('sceneProseHost').getBoundingClientRect().width)"
    )
    assert scene_w > 1150, f"expected full-width scene > 1150px, got {scene_w}"

    # At Full width with Source line numbers on, left padding leaves ~right-margin outside the gutter.
    page.evaluate("() => { if (!document.querySelector('#sceneModal .modal-content').classList.contains('line-numbers')) toggleLineNumbers(); }")
    pads = page.evaluate(
        "() => { const s = getComputedStyle(document.getElementById('modalBody')); return [parseFloat(s.paddingLeft), parseFloat(s.paddingRight)]; }"
    )
    assert pads[1] + 15 <= pads[0] <= pads[1] + 35, f"expected balanced line-number padding, got {pads}"

    # Graphite Dark theme variables still apply cleanly after app.css.
    page.evaluate("() => selectTheme('graphite-dark')")
    bg_app = page.evaluate("() => getComputedStyle(document.body).backgroundColor")
    assert bg_app == "rgb(26, 29, 30)", f"expected graphite-dark bg, got {bg_app}"

    # Dashboard also fills wide/zoomed-out viewports without a 1480px cap.
    page.set_viewport_size({"width": 2200, "height": 900})
    page.goto(server.base_url, wait_until="load")
    page.wait_for_selector(".top-banner")
    banner_w = page.evaluate(
        "() => Math.round(document.querySelector('.top-banner').getBoundingClientRect().width)"
    )
    assert banner_w > 1700, f"expected full-width dashboard banner > 1700px, got {banner_w}"


def test_pwa_top_bar_nav_controls_navigate_and_stay_hidden_in_browser(
    page: Page, server: ProseviewServer
):
    """PWA Back/Forward/Reload sit in the app top bars, hidden in normal browser tabs."""
    page.goto(server.base_url, wait_until="load")
    banner_nav = page.locator(".top-banner .pwa-nav-controls")
    assert banner_nav.count() == 1
    assert not banner_nav.is_visible()

    # Simulate PWA standalone mode.
    page.evaluate("() => { document.documentElement.dataset.pwa = 'true'; }")
    assert banner_nav.is_visible()
    back_btn = banner_nav.locator('[data-pwa-nav="back"]')
    fwd_btn = banner_nav.locator('[data-pwa-nav="forward"]')
    refresh_btn = banner_nav.locator('[data-pwa-nav="refresh"]')
    assert back_btn.is_disabled()
    assert fwd_btn.is_disabled()
    assert refresh_btn.is_enabled()

    # Navigate to a scene -> scene top bar also shows the controls and Back enables.
    page.locator('#activityBar [data-tab="outline"]').click()
    page.locator("#sceneTable .scene-table-link").first.click()
    page.wait_for_selector("#sceneModal", state="visible")
    scene_nav = page.locator("#sceneModal .pwa-nav-controls")
    assert scene_nav.is_visible()
    scene_back = scene_nav.locator('[data-pwa-nav="back"]')
    scene_fwd = scene_nav.locator('[data-pwa-nav="forward"]')
    assert scene_back.is_enabled()
    assert scene_fwd.is_disabled()

    # Back returns to dashboard and enables Forward.
    scene_back.click()
    page.wait_for_function("() => !document.documentElement.dataset.view")
    assert fwd_btn.is_enabled()

    # Forward returns to the scene.
    fwd_btn.click()
    page.wait_for_function("() => document.documentElement.dataset.view === 'scene'")

    # Reload refreshes the current route.
    scene_refresh = scene_nav.locator('[data-pwa-nav="refresh"]')
    with page.expect_navigation(wait_until="load"):
        scene_refresh.click()
    page.wait_for_function("() => document.documentElement.dataset.view === 'scene'")


def test_unified_left_sidebar_toggle_works_across_views_and_double_click_handle(
    page: Page, server: ProseviewServer
):
    """The activity bar's Files button is the one toggle in Dashboard, Scene, File, and Book."""
    page.set_viewport_size({"width": 1280, "height": 860})
    open_dashboard(page, server)
    page.evaluate("() => setSidebarOpen(true)")
    dash_btn = page.locator("#activityFilesBtn")
    assert not page.locator(".top-banner #sidebarOpenBtn").is_visible()
    assert dash_btn.is_visible()
    assert dash_btn.get_attribute("aria-pressed") == "true"

    # Toggle closed and back open from the exact same button.
    dash_btn.click()
    assert page.evaluate("() => document.documentElement.dataset.sidebar") == "closed"
    assert dash_btn.is_visible()
    assert dash_btn.get_attribute("aria-pressed") == "false"
    dash_btn.click()
    assert page.evaluate("() => document.documentElement.dataset.sidebar") == "open"
    assert dash_btn.get_attribute("aria-pressed") == "true"

    # Double-click resize handle collapses the sidebar.
    page.locator("#sidebarResizeHandle").dblclick()
    assert page.evaluate("() => document.documentElement.dataset.sidebar") == "closed"

    # Scene, File, and Book views keep the same toggle; their own buttons give way.
    open_scene(page, server)
    assert not page.locator("#modalSidebarBtn").is_visible()
    modal_btn = dash_btn
    assert modal_btn.is_visible()
    assert modal_btn.get_attribute("aria-pressed") == "false"
    modal_btn.click()
    assert modal_btn.get_attribute("aria-pressed") == "true"

    page.goto(f"{server.base_url}#/file/plans/structure-notes.md", wait_until="load")
    page.wait_for_selector("#filePreviewBody")
    assert not page.locator("#fileSidebarBtn").is_visible()
    file_btn = dash_btn
    assert file_btn.is_visible()
    assert file_btn.get_attribute("aria-pressed") == "true"

    page.goto(f"{server.base_url}#/book", wait_until="load")
    page.wait_for_selector("#bookBody")
    assert not page.locator("#bookSidebarBtn").is_visible()
    book_btn = dash_btn
    assert book_btn.is_visible()
    assert book_btn.get_attribute("aria-pressed") == "false"
    book_btn.click()
    assert book_btn.get_attribute("aria-pressed") == "true"


def test_per_scene_bookmarks_pin_outline_rail_rename_delete(
    page: Page, server: ProseviewServer
):
    """Per-scene inline bookmarks stay quiet in reading mode, persist to .md, and navigate via outline/rail/keys."""
    page.set_viewport_size({"width": 1280, "height": 760})
    open_scene(page, server, LARGE_SCENE_REL)
    scene_file = server.root / "manuscript" / LARGE_SCENE_REL
    page.evaluate("() => { window.__bmNoReload = 'alive'; }")

    # Initially no bookmarks in scene.
    assert page.locator("#sceneBookmarksBadge").is_hidden()
    assert page.locator("#sceneBookmarkRail").is_hidden()

    # 1. Hover first prose paragraph -> move mouse across left gutter onto pin -> click it.
    first_para = page.locator("#sceneProseHost .ProseMirror > p").first
    first_para.scroll_into_view_if_needed()
    first_para.hover()
    pin = page.locator("#pmBookmarkHoverPin")
    pin.wait_for(state="visible")
    pin_box = pin.bounding_box()
    para_box = first_para.bounding_box()
    assert pin_box is not None and para_box is not None
    # Stop halfway in the blank left margin gap for >200ms; pin must remain visible.
    page.mouse.move(para_box["x"] - 12, pin_box["y"] + pin_box["height"] / 2, steps=8)
    page.wait_for_timeout(240)
    expect(pin).to_be_visible()
    page.mouse.move(pin_box["x"] + pin_box["width"] / 2, pin_box["y"] + pin_box["height"] / 2, steps=8)
    expect(pin).to_be_visible()
    pin.click()

    _wait_until(
        lambda: "<!-- BOOKMARK -->" in scene_file.read_text(encoding="utf-8"),
        message="first bookmark did not write to disk",
    )
    assert page.evaluate("() => window.__bmNoReload") == "alive", "bookmarking must not reload page"
    expect(page.locator("#sceneBookmarksBadge")).to_have_text("1")
    expect(page.locator(".pm-bookmark-ribbon")).to_have_count(1)
    expect(page.locator("#sceneBookmarkRail .scene-bookmark-tick")).to_have_count(1)

    # Reading mode inline bookmark node takes 0 vertical space; ribbon stays in left margin.
    bm_box = page.locator(".pm-annotation-bookmark").first.bounding_box()
    assert bm_box is not None and bm_box["height"] <= 1, f"expected zero-height reading bookmark, got {bm_box}"
    expect(page.locator(".pm-bookmark-ribbon")).to_have_count(1)

    # With Line Numbers enabled, bookmark ribbon sits cleanly left of line numbers without overlap,
    # and the annotation node itself does not render a duplicate line number ::before.
    page.evaluate("() => { if (typeof _lineNumbersOn !== 'undefined' && !_lineNumbersOn) toggleLineNumbers(); }")
    gutter_check = page.evaluate(
        "() => {"
        "  const bm = document.querySelector('.pm-annotation-bookmark');"
        "  const rib = document.querySelector('.pm-bookmark-ribbon');"
        "  const para = document.querySelector('#sceneProseHost .ProseMirror > p');"
        "  const bmBefore = getComputedStyle(bm, '::before');"
        "  const ribRect = rib.getBoundingClientRect();"
        "  const paraRect = para.getBoundingClientRect();"
        "  const lh = parseFloat(getComputedStyle(para).lineHeight) || 32.4;"
        "  const ribCenterY = ribRect.top + ribRect.height / 2;"
        "  const lineCenterY = paraRect.top + lh * 0.5;"
        "  return { beforeDisplay: bmBefore.display, gap: Math.round(paraRect.left - ribRect.right), yDiff: Math.round(Math.abs(ribCenterY - lineCenterY)) };"
        "}"
    )
    assert gutter_check["beforeDisplay"] == "none", f"duplicate line number on bookmark: {gutter_check}"
    assert gutter_check["gap"] >= 24, f"bookmark ribbon too close to line numbers: {gutter_check}"
    assert gutter_check["yDiff"] <= 3, f"bookmark ribbon not vertically centered on first line: {gutter_check}"

    # 2. Scroll down to a later paragraph and press 'm' to drop a second bookmark.
    later_para = page.locator("#sceneProseHost .ProseMirror > p").nth(10)
    later_para.evaluate("el => el.scrollIntoView({ block: 'start', behavior: 'instant' })")
    page.locator("#sceneModal .modal-content").evaluate(
        "el => el.scrollTo({ top: Math.max(0, el.scrollTop - 24), behavior: 'instant' })"
    )
    page.keyboard.press("m")

    _wait_until(
        lambda: scene_file.read_text(encoding="utf-8").count("<!-- BOOKMARK -->") == 2,
        message="second bookmark via M shortcut did not write to disk",
    )
    expect(page.locator("#sceneBookmarksBadge")).to_have_text("2")
    expect(page.locator("#sceneBookmarkRail .scene-bookmark-tick")).to_have_count(2)

    # 3. Open toolbar outline menu, verify paragraph line numbers match gutter, rename second bookmark.
    page.locator("#sceneBookmarksBtn").click()
    expect(page.locator("#sceneBookmarksMenu")).to_be_visible()
    expect(page.locator("#sceneBookmarksMenu .scene-bookmark-row")).to_have_count(2)
    first_para_line = first_para.get_attribute("data-line")
    expect(page.locator("#sceneBookmarksMenu .scene-bookmark-row").first).to_contain_text(f"Line {first_para_line}")

    page.locator("#sceneBookmarksMenu .scene-bookmark-row").nth(1).locator('[aria-label="Rename bookmark"]').click()
    rename_inp = page.locator("#sceneBookmarksMenu .scene-bookmark-rename-input")
    rename_inp.fill("Climax beat")
    rename_inp.press("Enter")

    _wait_until(
        lambda: "<!-- BOOKMARK: Climax beat -->" in scene_file.read_text(encoding="utf-8"),
        message="renamed bookmark did not persist to disk",
    )
    assert scene_file.read_text(encoding="utf-8").count("<!-- BOOKMARK -->") == 1
    expect(page.locator("#sceneBookmarksMenu .scene-bookmark-row").nth(1)).to_contain_text("Climax beat")

    # 4. Jump to first bookmark via outline row -> scrolls & applies .para-flash.
    page.locator("#sceneBookmarksMenu .scene-bookmark-row").first.locator(".scene-bookmark-jump").click()
    expect(page.locator("#sceneBookmarksMenu")).to_be_hidden()
    page.wait_for_function("() => !!document.querySelector('.para-flash')")
    _wait_until(
        lambda: 100 <= (first_para.bounding_box() or {}).get("y", 9999) <= 320,
        message="first bookmark jump did not center first paragraph in upper view",
    )

    # Press ']' shortcut to step to the second bookmark lower down, settle >1.1s, wrap cleanly back to #1.
    page.keyboard.press("]")
    _wait_until(
        lambda: 100 <= (later_para.bounding_box() or {}).get("y", 9999) <= 360,
        message="']' shortcut did not scroll to second bookmark",
    )
    page.wait_for_timeout(1100)
    page.keyboard.press("]")
    _wait_until(
        lambda: 100 <= (first_para.bounding_box() or {}).get("y", 9999) <= 320
        and (later_para.bounding_box() or {}).get("y", 0) > 650,
        message="']' shortcut did not wrap back to first bookmark after settling",
    )

    # 5. Select text on a middle paragraph -> Add Bookmark from the selection pill menu.
    mid_snippet = page.locator("#sceneProseHost .ProseMirror > p").nth(2).inner_text().lstrip("↗ \n")[:28].strip()
    open_selection_menu(page, mid_snippet)
    page.click("#selectionBookmarkBtn")
    page.wait_for_selector("#selectionBookmarkText", state="visible")
    page.fill("#selectionBookmarkText", "Selection beat")
    page.press("#selectionBookmarkText", "Enter")
    _wait_until(
        lambda: "<!-- BOOKMARK: Selection beat -->" in scene_file.read_text(encoding="utf-8"),
        message="selection-menu bookmark did not write to disk",
    )
    assert page.evaluate("() => window.__bmNoReload") == "alive", "selection bookmark must not reload page"
    expect(page.locator("#sceneBookmarksBadge")).to_have_text("3")

    # 5b. Pin a bottom-most paragraph near scroll maxTop, jump via rail tick, settle >1.1s,
    # and confirm ']' wraps back to Bookmark #1 instead of getting stuck at bottom.
    bottom_para = page.locator("#sceneProseHost .ProseMirror > p").last
    bottom_para.evaluate("el => el.scrollIntoView({ block: 'end', behavior: 'instant' })")
    bottom_para.hover()
    pin = page.locator("#pmBookmarkHoverPin")
    pin.wait_for(state="visible")
    pin.click()
    _wait_until(
        lambda: scene_file.read_text(encoding="utf-8").count("<!-- BOOKMARK -->") == 2,
        message="bottom bookmark did not write to disk",
    )
    expect(page.locator("#sceneBookmarksBadge")).to_have_text("4")
    expect(page.locator("#sceneBookmarkRail .scene-bookmark-tick")).to_have_count(4)
    page.locator("#sceneBookmarkRail .scene-bookmark-tick").first.click()
    _wait_until(
        lambda: 100 <= (first_para.bounding_box() or {}).get("y", 9999) <= 320,
        message="first rail tick did not scroll to top bookmark",
    )
    page.locator("#sceneBookmarkRail .scene-bookmark-tick").last.click()
    _wait_until(
        lambda: (bottom_para.bounding_box() or {}).get("y", 9999) < 760,
        message="rail tick jump did not reveal bottom bookmark",
    )
    page.wait_for_timeout(1100)
    page.keyboard.press("]")
    _wait_until(
        lambda: 100 <= (first_para.bounding_box() or {}).get("y", 9999) <= 320,
        message="']' shortcut got stuck on bottom-clamped bookmark after settling",
    )

    # 6. Rapidly click delete on two rows back-to-back in the outline menu -> queue serializes both cleanly.
    page.locator("#sceneBookmarksBtn").click()
    expect(page.locator("#sceneBookmarksMenu .scene-bookmark-row")).to_have_count(4)
    page.evaluate(
        "() => {"
        "  const dels = document.querySelectorAll('#sceneBookmarksMenu .scene-bookmark-row [aria-label=\"Remove bookmark\"]');"
        "  dels[3].click();"
        "  dels[2].click();"
        "}"
    )
    _wait_until(
        lambda: "Climax beat" not in scene_file.read_text(encoding="utf-8")
        and scene_file.read_text(encoding="utf-8").count("<!-- BOOKMARK -->") == 1,
        message="rapid back-to-back deletes did not persist cleanly",
    )
    page.locator("#sceneBookmarksMenu .scene-bookmark-row").nth(1).locator('[aria-label="Remove bookmark"]').click()
    _wait_until(
        lambda: "Selection beat" not in scene_file.read_text(encoding="utf-8"),
        message="deleted selection bookmark remained on disk",
    )
    assert "<!-- BOOKMARK -->" in scene_file.read_text(encoding="utf-8")
    expect(page.locator("#sceneBookmarksBadge")).to_have_text("1")
    expect(page.locator(".pm-bookmark-ribbon")).to_have_count(1)
    expect(page.locator("#sceneBookmarkRail .scene-bookmark-tick")).to_have_count(1)
    expect(page.locator("#sceneBookmarksMenu .scene-bookmarks-add-btn")).to_have_text("+ Pin top")

    # 6b. Selecting part of a paragraph makes the toolbar button target that selected paragraph ('+ Pin selected').
    page.locator("#sceneBookmarksBtn").click()
    fourth_para = page.locator("#sceneProseHost .ProseMirror > p").nth(4)
    fourth_snippet = fourth_para.inner_text().lstrip("↗ \n")[:24].strip()
    select_prose(page, fourth_snippet)
    page.locator("#sceneBookmarksBtn").click()
    add_pin_btn = page.locator("#sceneBookmarksMenu .scene-bookmarks-add-btn")
    expect(add_pin_btn).to_have_text("+ Pin selected")
    add_pin_btn.click()
    _wait_until(
        lambda: scene_file.read_text(encoding="utf-8").count("<!-- BOOKMARK -->") == 2,
        message="+ Pin selected did not write bookmark for selected paragraph",
    )
    expect(page.locator("#sceneBookmarksMenu .scene-bookmark-row")).to_have_count(2)
    fourth_line = fourth_para.get_attribute("data-line")
    expect(page.locator("#sceneBookmarksMenu .scene-bookmark-row").nth(1)).to_contain_text(f"Line {fourth_line}")
    page.locator("#sceneBookmarksMenu .scene-bookmark-row").nth(1).locator('[aria-label="Remove bookmark"]').click()
    _wait_until(
        lambda: scene_file.read_text(encoding="utf-8").count("<!-- BOOKMARK -->") == 1,
        message="cleanup of + Pin selected bookmark failed",
    )
    expect(page.locator("#sceneBookmarksBadge")).to_have_text("1")
    expect(page.locator(".pm-bookmark-ribbon")).to_have_count(1)

    # 7. In edit mode, the inline box stays hidden (no [NOTE] Bookmark pill), while the calm
    # margin ribbon, toolbar menu, and right rail remain visible & fully functional.
    page.locator("#sceneEditBtn").click()
    page.wait_for_function("() => !!window._pmEditMode")
    edit_box = page.locator(".pm-annotation-bookmark").first.bounding_box()
    assert edit_box is None or edit_box["height"] <= 1, f"expected zero-height inline box in edit mode, got {edit_box}"
    expect(page.locator(".pm-bookmark-ribbon").first).to_be_visible()
    expect(page.locator("#sceneBookmarksWrap")).to_be_visible()
    expect(page.locator("#sceneBookmarkRail")).to_be_visible()

    # Pin via toolbar menu ('+ Pin selected') while editing, then toggle-remove via margin ribbon.
    select_prose(page, fourth_snippet)
    page.locator("#sceneBookmarksBtn").click()
    edit_add_btn = page.locator("#sceneBookmarksMenu .scene-bookmarks-add-btn")
    expect(edit_add_btn).to_have_text("+ Pin selected")
    edit_add_btn.click()
    expect(page.locator(".pm-bookmark-ribbon")).to_have_count(2)
    expect(page.locator("#sceneBookmarksBadge")).to_have_text("2")
    page.keyboard.press("Escape")
    page.locator(".pm-bookmark-ribbon").nth(1).click()
    expect(page.locator(".pm-bookmark-ribbon")).to_have_count(1)
    expect(page.locator("#sceneBookmarksBadge")).to_have_text("1")

    # Add a bookmark in edit mode via Cmd/Ctrl+Shift+B and save cleanly to disk.
    fourth_para.click()
    page.keyboard.press("Control+Shift+B")
    expect(page.locator(".pm-bookmark-ribbon")).to_have_count(2)
    page.locator("#sceneEditBar .scene-edit-save").click()
    _wait_until(
        lambda: scene_file.read_text(encoding="utf-8").count("<!-- BOOKMARK -->") == 2,
        message="saving edit-mode bookmark did not persist to disk",
    )
    page.wait_for_function("() => !window._pmEditMode")
    expect(page.locator(".pm-bookmark-ribbon")).to_have_count(2)
    expect(page.locator("#sceneBookmarksBadge")).to_have_text("2")

    # 8. In read mode, clicking a margin ribbon removes that bookmark;
    # 'Remove all' with inline confirm clears the rest in one atomic write.
    page.locator(".pm-bookmark-ribbon").nth(1).click()
    _wait_until(
        lambda: scene_file.read_text(encoding="utf-8").count("<!-- BOOKMARK -->") == 1,
        message="clicking margin bookmark ribbon did not toggle/remove bookmark",
    )
    expect(page.locator("#sceneBookmarksBadge")).to_have_text("1")
    expect(page.locator(".pm-bookmark-ribbon")).to_have_count(1)

    select_prose(page, fourth_snippet)
    page.locator("#sceneBookmarksBtn").click()
    page.locator("#sceneBookmarksMenu .scene-bookmarks-add-btn").click()
    _wait_until(
        lambda: scene_file.read_text(encoding="utf-8").count("<!-- BOOKMARK -->") == 2,
        message="failed to re-add second bookmark before testing Remove all",
    )
    expect(page.locator("#sceneBookmarksMenu .scene-bookmark-row")).to_have_count(2)
    clear_btn = page.locator("#sceneBookmarksClearBtn")
    cancel_clear_btn = page.locator("#sceneBookmarksMenu .scene-bookmarks-clear-cancel")
    expect(clear_btn).to_have_text("Remove all")
    clear_btn.click()
    expect(clear_btn).to_have_text("Remove all 2?")
    expect(cancel_clear_btn).to_be_visible()
    cancel_clear_btn.click()
    expect(clear_btn).to_have_text("Remove all")
    assert scene_file.read_text(encoding="utf-8").count("<!-- BOOKMARK -->") == 2

    clear_btn.click()
    clear_btn.click()
    _wait_until(
        lambda: "BOOKMARK" not in scene_file.read_text(encoding="utf-8"),
        message="Remove all did not clear bookmarks from disk",
    )
    expect(page.locator("#sceneBookmarksBadge")).to_be_hidden()
    expect(page.locator("#sceneBookmarkRail")).to_be_hidden()
    expect(page.locator("#sceneBookmarksMenu .scene-bookmarks-empty")).to_be_visible()


def test_scene_stats_carry_their_units(page: Page, server: ProseviewServer):
    """A rate with no denominator cannot be read.

    "Sensory 1.4" says nothing; "1.4 per 1,000 words" says what was counted.
    """
    open_scene(page, server)
    page.evaluate("() => document.querySelectorAll('details').forEach(d => d.open = true)")

    units = page.evaluate(
        "() => [...document.querySelectorAll('#modalStats .unit')].map(u => u.textContent)"
    )
    assert units.count("per 1,000 words") == 4, f"rate units missing: {units}"


def test_each_measure_lives_in_its_checks_row(page: Page, server: ProseviewServer):
    """One place per measure: a check's rate sits in its row, the rest in one line."""
    open_scene(page, server)
    open_scene_analysis(page)
    page.locator("#scenePassList .scene-pass-row").first.wait_for()
    assert page.locator("#sceneAnalysisPane .scene-stat-box").count() == 0, "no second set of tiles"
    summary = page.locator("#sceneSummary")
    assert re.match(r"[\d,]+ (?:scene|words).*\u00b7 Variety ", summary.inner_text())
    assert "Typical" in (summary.locator(".scene-summary-part").nth(1).get_attribute("title") or "")
    # One ⓘ says what Variety and MTLD are.
    about = page.locator("#sceneSummaryInfo")
    assert not about.is_visible()
    summary.locator(".scene-pass-info").hover()
    assert about.is_visible()
    text = about.inner_text()
    assert "Variety (MATTR)" in text and "100 words in a row" in text and "MTLD" in text and "72%" in text
    summary.locator(".scene-pass-info").click()
    page.mouse.move(0, 0)
    assert about.is_visible(), "a click keeps it open"
    summary.locator(".scene-pass-info").press("Escape")
    assert not about.is_visible()
    # No heading over the checks: the first group's line starts them.
    assert page.locator("#sceneAnalysisPane .scene-panel-heading", has_text="Checks").count() == 0
    # The summary line comes before the graph.
    assert summary.bounding_box()["y"] < page.locator("#sceneRhythm").bounding_box()["y"]
    for name in ("dialogue", "passive_voice", "crutch_words", "sensory"):
        rate = page.locator(f"#pass-row-{name} .scene-pass-measure").inner_text()
        assert "% of words" in rate or "per 1,000 words" in rate or rate == "none", name
    # The rate is worked out from the row's own count, so the two agree; a
    # check that found nothing says "none" rather than a rate of 0.
    agree = page.evaluate("""() => {
        const p = paths[curIdx], words = meta[p].words;
        return ['passive_voice', 'crutch_words', 'sensory'].every(name => {
            const row = document.getElementById('pass-row-' + name);
            const n = Number(row.querySelector('.scene-pass-count').textContent);
            const rate = row.querySelector('.scene-pass-rate').textContent;
            return n ? rate === (n * 1000 / words).toFixed(1) + ' per 1,000 words' : rate === 'none';
        });
    }""")
    assert agree
    # A check with nothing found is not disabled and does not look it: its
    # name is as bright as any other's; only the 0 (and "none") are muted.
    looks = page.evaluate("""() => {
        const rows = [...document.querySelectorAll('#scenePassList .scene-pass-row')];
        const empty = rows.find(r => r.classList.contains('is-empty'));
        const full = rows.find(r => !r.classList.contains('is-empty'));
        if (!empty || !full) return null;
        const st = el => getComputedStyle(el);
        return {
            opacity: st(empty).opacity,
            sameName: st(empty.querySelector('.scene-pass-name')).color === st(full.querySelector('.scene-pass-name')).color,
            mutedZero: st(empty.querySelector('.scene-pass-count')).color !== st(full.querySelector('.scene-pass-count')).color,
        };
    }""")
    assert looks == {"opacity": "1", "sameName": True, "mutedZero": True}, looks


def test_the_scene_tabs_do_not_wear_the_discuss_heading(
    page: Page, server: ProseviewServer
):
    """"Codex / Live" names the agent connection, not a pane of counts."""
    open_scene(page, server)
    open_scene_history(page)

    assert page.locator("#discussTitle").inner_text().strip() == "History"
    assert page.locator("#discussConnection").is_hidden()

    open_scene_analysis(page)
    assert page.locator("#discussTitle").inner_text().strip() == "Analysis"
    assert page.locator("#discussConnection").is_hidden()

    page.evaluate("() => showDiscussTab()")
    page.wait_for_function(
        "() => !['History', 'Analysis'].includes("
        "document.getElementById('discussTitle').innerText.trim())"
    )
    assert page.locator("#discussConnection").is_visible()


def test_every_pass_is_listed_with_its_count_and_an_example(
    page: Page, server: ProseviewServer
):
    """The pass list is the one place a pass can be switched on.

    Each row carries a line of examples, because "felt, saw, heard, noticed"
    identifies Filter Verbs faster than a definition does, and an ⓘ beside it
    with the longer note for anyone who wants it. A pass with no matches still
    appears, so "nothing here" costs no click.
    """
    open_scene(page, server)
    open_scene_analysis(page)

    rows = page.locator("#scenePassList .scene-pass-row")
    assert rows.count() == len(PASS_CLASSES), "every pass is listed, including the empty ones"
    # The noisy word-list passes start folded away.
    assert page.locator("#scenePassMore").get_attribute("open") is None
    assert "off by default (2)" in page.locator("#scenePassMore > summary").inner_text()
    page.click("#scenePassMore > summary")

    for row in rows.all():
        assert row.locator(".scene-pass-example").inner_text().strip(), (
            "a pass row without examples is a label the reader has to guess at"
        )
        info = row.locator("xpath=following-sibling::button[contains(@class, 'scene-pass-info')]")
        assert info.count() == 1, "the longer note sits behind an ⓘ beside the row"
        assert row.locator(".scene-pass-count").inner_text().strip().isdigit()

    # Grouped by what each pass looks at; an empty group has no heading.
    groups = page.evaluate(
        """() => {
            const out = [];
            for (const el of document.querySelector('#scenePassList').children) {
                if (el.classList.contains('scene-pass-group')) out.push({heading: el.firstChild.textContent, rows: []});
                else if (el.classList.contains('scene-pass-item')) out[out.length - 1].rows.push(el.querySelector('.scene-pass-row'));
                else if (el.id === 'scenePassMore') out.push({heading: 'More', rows: [...el.querySelectorAll('.scene-pass-row')]});
            }
            return out.map(g => ({heading: g.heading,
                                  passes: g.rows.map(r => r.dataset.pass),
                                  counts: g.rows.map(r => +r.querySelector('.scene-pass-count').textContent)}));
        }"""
    )
    # Groups and rows in the order novelists reach for them, always the same.
    assert [g["heading"] for g in groups] == ["Words", "Dialogue", "Style", "Rhythm", "More"]
    assert groups[0]["passes"] == ["echoes", "crutch_words", "sensory", "filter_verbs", "repeats"]
    assert groups[1]["passes"] == ["dialogue_tags", "dialogue"]
    assert groups[2]["passes"] == ["passive_voice", "sticky_sentences", "first_person"]
    assert groups[3]["passes"] == ["sentence_starts"]
    assert set(groups[4]["passes"]) == MORE_PASSES

    filter_row = page.locator("#pass-row-filter_verbs")
    assert "felt" in filter_row.locator(".scene-pass-example").inner_text()
    # The ⓘ shows the check's one explanation, the same words its marks' cards use.
    note = page.evaluate("() => PASS_NOTES.filter_verbs")
    info = page.locator("#pass-row-filter_verbs ~ .scene-pass-info")
    pop = page.locator("#pass-info-filter_verbs")
    assert not pop.is_visible()
    info.hover()
    # The note's "- " lines show as a bulleted list: same words, no dashes.
    words = lambda text: " ".join(text.replace("\n- ", " ").split())
    assert pop.is_visible() and words(pop.inner_text()) == words(note)
    assert pop.locator("li").count() == note.count("\n- ")
    info.click()
    page.mouse.move(0, 0)
    assert pop.is_visible(), "a click keeps it open"
    info.press("Escape")
    assert not pop.is_visible()
    assert filter_row.get_attribute("aria-pressed") == "false"
    filter_row.click()
    assert filter_row.get_attribute("aria-pressed") == "true"
    page.wait_for_selector("#sceneProseHost .hl-filter")


def test_dialogue_tags_row_breaks_its_count_down_while_on(page: Page, shared_server: ProseviewServer):
    scene = _scene_with_hits(shared_server, "dialogue_tags")
    open_scene(page, shared_server, scene)
    open_scene_analysis(page)
    breakdown = page.locator("#pass-breakdown-dialogue_tags")
    assert not breakdown.is_visible(), "the breakdown is shown only while the pass is on"

    page.click("#pass-row-dialogue_tags")
    breakdown.wait_for(state="visible")
    items = breakdown.locator(".scene-pass-breakdown-item").all_inner_texts()
    assert [i.rsplit(" ", 1)[0] for i in items] == [
        "Adverb on a tag", "Other than said or asked", "Not a speech verb", "6+ lines with no tag"]
    total = int(page.locator("#pass-row-dialogue_tags .scene-pass-count").inner_text())
    # A mark can be of two kinds ("cried softly"), so the kinds add up to at least the total.
    assert sum(int(i.rsplit(" ", 1)[1]) for i in items) >= total > 0

    page.click("#pass-row-dialogue_tags")
    breakdown.wait_for(state="hidden")


def test_first_person_says_why_a_first_person_scene_has_no_marks(page: Page, server: ProseviewServer):
    open_scene(page, server)
    open_scene_analysis(page)
    told = page.evaluate("() => (highlightCounts[paths[curIdx]] || {})._told_first === 1")
    rate = page.locator("#pass-row-first_person .scene-pass-measure").inner_text()
    if told:
        assert rate == "Told in first person, so nothing is marked"
        assert page.locator("#pass-row-first_person .scene-pass-count").inner_text() == "0"
    else:
        assert "per 1,000 words" in rate


def test_an_unusual_rate_says_what_is_typical(page: Page, server: ProseviewServer):
    open_scene(page, server)
    open_scene_analysis(page)
    page.locator("#scenePassList .scene-pass-row").first.wait_for()
    for measure in page.locator("#scenePassList .scene-pass-measure").all():
        text = measure.inner_text()
        if "is-warn" in (measure.get_attribute("class") or ""):
            assert "\u00b7 vs typical " in text, text
        else:
            assert "vs typical" not in text, text


def test_dialogue_tags_breakdown_gives_the_adverb_share(page: Page, server: ProseviewServer):
    scene = server.root / "manuscript" / SCENE_REL
    scene.write_text(scene.read_text(encoding="utf-8").rstrip()
                     + '\n\n"No. I woke up," she said in a sad little voice.\n\n"Go," he said.\n', encoding="utf-8")
    import urllib.request
    _wait_until(lambda: "sad little voice" in urllib.request.urlopen(server.base_url + "/").read().decode("utf-8"))
    open_scene(page, server)
    open_scene_analysis(page)
    page.click("#pass-row-dialogue_tags")
    share = page.locator("#pass-breakdown-dialogue_tags .scene-pass-share")
    share.wait_for()
    assert re.match(r"Adverbs on \d+ of \d+ tags \(\d+%\)", share.inner_text())
    assert "ProWritingAid suggests under about 12%" in share.inner_text()
    _wait_until(lambda: page.locator("#sceneProseHost .hl-dialogue-tag", has_text="sad little voice").count() > 0,
                message="the manner phrase was not marked")


def test_clear_shows_only_while_a_check_is_on_and_turns_them_all_off(page: Page, server: ProseviewServer):
    open_scene(page, server)
    open_scene_analysis(page)
    clear = page.locator("#scenePassAllBtn")
    clear.wait_for(state="attached")
    assert clear.evaluate("el => getComputedStyle(el).visibility") == "hidden"
    # One look at the page: the list can be redrawn between two lookups.
    assert page.evaluate(
        "() => document.querySelector('#scenePassList .scene-pass-group')"
        ".contains(document.getElementById('scenePassAllBtn'))"
    ), "Clear sits on the first group's line"
    first_row_top = "() => document.querySelector('#scenePassList .scene-pass-row').getBoundingClientRect().top"
    rows_top = page.evaluate(first_row_top)
    page.click("#pass-row-echoes")
    page.click("#pass-row-dialogue")
    assert clear.evaluate("el => getComputedStyle(el).visibility") == "visible"
    assert page.evaluate(first_row_top) == rows_top, "nothing moves"
    clear.click()
    page.wait_for_function(
        "() => [...document.querySelectorAll('#scenePassList .scene-pass-row')]"
        ".every(el => el.getAttribute('aria-pressed') === 'false')"
    )
    assert clear.evaluate("el => getComputedStyle(el).visibility") == "hidden"


def test_managed_skills_come_from_app_server(page: Page, server: ProseviewServer):
    open_scene(page, server)
    open_selection_menu(page, "the slow algebra")

    page.click("#selectionSkillsBtn")
    page.wait_for_function("() => document.querySelectorAll('#discussSkillsPicker .discuss-skill').length >= 2")
    listed = page.locator("#discussSkillsPicker").inner_text()

    assert "Continuity Check" in listed
    assert "Tighten Prose" in listed


def test_ask_about_selection_is_normal_chat_and_clears_selection_after_send(
    page: Page, server: ProseviewServer
):
    quote = "the slow algebra of yesterday's receipts"
    path = server.scene_path()
    before = path.read_bytes()
    open_scene(page, server)
    open_selection_menu(page, quote)

    codex_button = page.locator("#selectionCodexBtn")
    assert codex_button.inner_text().startswith("Ask about selection")
    assert codex_button.get_attribute("aria-keyshortcuts") == "A"
    page.click("#selectionCodexBtn")
    page.wait_for_selector("#discussPanel", state="visible")
    page.wait_for_function("() => document.querySelector('#discussConnection').innerText.startsWith('Live')")
    assert quote in page.locator("#discussSelectionChip").inner_text()
    # The passage is asked about in its scene, which the agent is told is open.
    assert page.locator("#discussSees .discuss-sees").count() == 1
    assert page.locator("#discussInput").get_attribute("placeholder") == "Ask anything about this selection…"
    assert page.locator("#discussSend").inner_text() == "Send"

    page.fill("#discussInput", "Explain how this image affects the voice")
    page.click("#discussSend")
    wait_for_discuss_answer(page)
    assert page.locator("#discussSelectionChip").is_hidden()
    assert page.locator("#discussInput").get_attribute("placeholder") == "Ask anything about your story…"
    assert page.locator(".discuss-task").count() == 0
    assert page.locator(".ai-proposal-panel:visible").count() == 0

    page.fill("#discussInput", "What does it reveal about the narrator?")
    page.click("#discussSend")
    page.wait_for_function("() => document.querySelectorAll('.discuss-message.assistant').length === 2")
    assert page.locator("#discussSelectionChip").is_hidden()

    records = [
        json.loads(line)
        for line in (server.home / "fake-codex-received.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    questions = ("Explain how this image affects the voice", "What does it reveal about the narrator?")
    prompts = [
        record["params"]["input"][0]["text"]
        for record in records
        if record.get("params", {}).get("input")
        and any(question in record["params"]["input"][0]["text"] for question in questions)
    ]
    assert len(prompts) == 2
    assert f"Selected text in the open file:\n{quote}" in prompts[0]
    assert f"Selected text in the open file:\n{quote}" not in prompts[1]
    assert quote not in prompts[1]

    # An unsent selection can still be dismissed explicitly with its cross button.
    page.locator("#sceneProseHost").click()
    select_prose(page, quote)
    page.keyboard.press("a")
    page.wait_for_selector("#discussSelectionChip", state="visible")
    page.locator("#discussSelectionChip button").click()
    assert page.locator("#discussSelectionChip").is_hidden()
    assert page.locator("#discussInput").get_attribute("placeholder") == "Ask anything about your story…"
    assert path.read_bytes() == before


def test_discuss_presets_merge_configured_and_starred_prompts_without_inline_recents(
    page: Page, server: ProseviewServer
):
    page.set_viewport_size({"width": 1024, "height": 768})
    (server.root / ".proseview.yaml").write_text(
        "discuss:\n"
        "  selection_presets:\n"
        "    - Is the grammar correct?\n"
        "    - Make this more direct.\n"
        "    - Check the point of view.\n",
        encoding="utf-8",
    )
    server.restart()
    page.goto(f"{server.base_url}#/scene/{SCENE_REL}", wait_until="load")
    page.evaluate(
        """() => {
            localStorage.setItem('proseview-codex-favorite-instructions', JSON.stringify([
                'Favorite prompt', 'Make this more direct.'
            ]));
            localStorage.setItem('proseview-codex-recent-instructions', JSON.stringify([
                'Recent only prompt', 'Favorite prompt'
            ]));
        }"""
    )
    page.reload(wait_until="load")
    page.wait_for_selector("#sceneProseHost .ProseMirror")
    open_selection_menu(page, "the slow algebra")
    page.click("#selectionCodexBtn")
    page.wait_for_selector("#discussTaskMode:not([hidden])")

    presets = page.locator("#discussTaskMode .discuss-preset-inline")
    assert presets.all_inner_texts() == [
        "Favorite prompt", "Make this more direct.", "Is the grammar correct?"
    ]
    assert "Recent only prompt" not in page.locator("#discussTaskMode").inner_text()

    more = page.get_by_role("button", name="More presets and recent instructions")
    more.focus()
    page.keyboard.press("Enter")
    popover = page.locator("#discussPresetsPopover")
    assert popover.is_visible()
    assert "Check the point of view." in popover.inner_text()
    assert "Recent only prompt" in popover.inner_text()

    popover.get_by_role("button", name="Add to favorites: Recent only prompt").click()
    assert popover.is_visible()
    assert page.evaluate(
        "document.activeElement?.getAttribute('aria-label')"
    ) == "Remove from favorites: Recent only prompt"
    assert page.locator("#discussTaskMode .discuss-preset-inline").all_inner_texts() == [
        "Recent only prompt", "Favorite prompt", "Make this more direct."
    ]
    assert page.evaluate(
        "JSON.parse(localStorage.getItem('proseview-codex-favorite-instructions'))[0]"
    ) == "Recent only prompt"

    assert page.locator("#discussTaskMode").bounding_box()["height"] < 45

    # Presets are named for what they do, and wait while the box holds a
    # draft, since sending one would replace it.
    assert page.locator("#discussTaskMode .discuss-presets-label").inner_text() == "Quick send:"
    presets = page.locator("#discussTaskMode .discuss-preset-inline")
    assert presets.first.get_attribute("title") == "Send: Recent only prompt"
    page.keyboard.press("Escape")
    page.locator("#discussInput").focus()
    page.keyboard.type("x")
    assert presets.first.is_hidden()
    assert presets.first.is_disabled()
    page.fill("#discussInput", "")
    assert presets.first.is_visible()
    assert presets.first.is_enabled()

    # A preset is a whole message: clicking it sends it.
    page.wait_for_function("() => document.querySelector('#discussConnection').innerText.startsWith('Live')")
    page.locator("#discussTaskMode .discuss-preset-inline").first.click()
    page.wait_for_function(
        "() => document.querySelector('.discuss-message.user')?.textContent.includes('Recent only prompt')"
    )
    assert page.input_value("#discussInput") == ""

    # "New activity" sits above the composer, however tall the presets make
    # it, rather than on top of the selection chip.
    # Shown and measured in one step: the reply arriving hides it again.
    gap = page.evaluate("""() => {
        const pill = document.getElementById('discussNewActivity');
        pill.hidden = false;
        const box = pill.getBoundingClientRect();
        return {height: box.height, gap: document.getElementById('discussComposerArea').getBoundingClientRect().top - box.bottom};
    }""")
    assert gap["height"] > 0 and gap["gap"] >= 0


def test_reply_presets_stay_on_offer_without_a_selection(page: Page, server: ProseviewServer):
    """"good, apply it" answers the agent, so it needs no selected text.

    A favorite marked as a selection preset, such as "Polish this", is
    offered only while text is selected.
    """
    page.goto(f"{server.base_url}#/scene/{SCENE_REL}", wait_until="load")
    page.evaluate(
        """() => {
            localStorage.setItem('proseview-codex-favorite-instructions',
                JSON.stringify(['good, apply it', 'Polish this']));
            localStorage.setItem('proseview-codex-selection-only-instructions',
                JSON.stringify(['Polish this']));
        }"""
    )
    page.reload(wait_until="load")
    page.wait_for_selector("#sceneProseHost .ProseMirror")
    open_discuss(page)
    page.wait_for_function("() => document.querySelector('#discussConnection').innerText.startsWith('Live')")
    presets = page.locator("#discussTaskMode .discuss-preset-inline")
    assert page.locator("#discussSelectionChip").is_hidden()
    assert presets.all_inner_texts() == ["good, apply it"]

    open_selection_menu(page, "the slow algebra")
    page.click("#selectionCodexBtn")
    page.wait_for_function("() => document.querySelectorAll('#discussTaskMode .discuss-preset-inline').length === 2")
    assert presets.all_inner_texts() == ["good, apply it", "Polish this"]

    # The mark is set from the More menu, next to the favorite's star.
    page.get_by_role("button", name="More presets and recent instructions").click()
    reply = page.get_by_role("button", name="Only with selected text: good, apply it")
    assert reply.get_attribute("aria-pressed") == "false"
    assert page.get_by_role(
        "button", name="Only with selected text: Polish this"
    ).get_attribute("aria-pressed") == "true"
    reply.click()
    assert page.locator("#discussPresetsPopover").is_visible()
    assert page.get_by_role(
        "button", name="Only with selected text: good, apply it"
    ).get_attribute("aria-pressed") == "true"
    assert page.evaluate(
        "JSON.parse(localStorage.getItem('proseview-codex-selection-only-instructions'))"
    ) == ["good, apply it", "Polish this"]

    page.keyboard.press("Escape")
    page.locator("#discussSelectionChip button").click()
    assert page.locator("#discussSelectionChip").is_hidden()
    assert page.locator("#discussTaskMode").is_hidden()


def test_open_presets_survive_the_strip_being_redrawn(page: Page, server: ProseviewServer):
    """A redraw of the presets strip must not shut the menu the writer opened.

    The strip is rebuilt whenever the dock learns something -- the
    conversation finishing its open, a document or draft change -- and the
    rebuild used to recreate the menu closed and drop focus out of it.
    """
    page.goto(f"{server.base_url}#/scene/{SCENE_REL}", wait_until="load")
    page.evaluate(
        """() => localStorage.setItem('proseview-codex-recent-instructions',
            JSON.stringify(['Recent only prompt']))"""
    )
    page.reload(wait_until="load")
    page.wait_for_selector("#sceneProseHost .ProseMirror")
    open_selection_menu(page, "the slow algebra")
    page.click("#selectionCodexBtn")
    page.wait_for_selector("#discussTaskMode:not([hidden])")

    more = page.get_by_role("button", name="More presets and recent instructions")
    more.focus()
    page.keyboard.press("Enter")
    star = page.get_by_role("button", name="Add to favorites: Recent only prompt")
    star.focus()

    page.evaluate("() => renderDiscussTaskMode()")
    assert page.locator("#discussPresetsPopover").is_visible()
    assert page.evaluate(
        "document.activeElement?.getAttribute('aria-label')"
    ) == "Add to favorites: Recent only prompt"

    # A menu: Escape puts it away and gives focus back to its button, and so
    # does a click anywhere else.
    page.keyboard.press("Escape")
    assert page.locator("#discussPresetsPopover").is_hidden()
    assert page.locator("#discussPanel").is_visible()
    page.wait_for_function(
        "() => document.activeElement?.getAttribute('aria-label') === 'More presets and recent instructions'"
    )
    page.keyboard.press("Enter")
    assert page.locator("#discussPresetsPopover").is_visible()
    page.locator("#discussComposerArea .chat-rich-content").click()
    assert page.locator("#discussPresetsPopover").is_hidden()


def test_default_canned_responses_available_out_of_the_box(page: Page, server: ProseviewServer):
    """When localStorage and proseview.yaml have no presets, default canned responses are provided.

    Replies ('good, apply it') show without a selection; selection presets
    ('Make this more direct.', etc.) appear when text is selected or under More.
    """
    page.goto(f"{server.base_url}#/scene/{SCENE_REL}", wait_until="load")
    page.wait_for_selector("#sceneProseHost .ProseMirror")
    open_discuss(page)
    page.wait_for_function("() => document.querySelector('#discussConnection').innerText.startsWith('Live')")

    # Without selection: Quick send is visible with general reply preset 'good, apply it' and 'Deepen the subtext.'
    presets = page.locator("#discussTaskMode .discuss-preset-inline")
    assert presets.all_inner_texts() == ["good, apply it", "Deepen the subtext."]
    more = page.get_by_role("button", name="More presets and recent instructions")
    assert more.is_visible()

    # More menu reveals all default presets
    more.click()
    popover = page.locator("#discussPresetsPopover")
    assert popover.is_visible()
    assert "Make this more direct." in popover.inner_text()
    assert "Deepen the subtext." in popover.inner_text()
    assert "Is the grammar correct?" in popover.inner_text()
    assert "Check the point of view." in popover.inner_text()
    page.keyboard.press("Escape")

    # With selected text: top selection presets show inline
    open_selection_menu(page, "the slow algebra")
    page.click("#selectionCodexBtn")
    page.wait_for_function("() => document.querySelectorAll('#discussTaskMode .discuss-preset-inline').length >= 3")
    inline_presets = page.locator("#discussTaskMode .discuss-preset-inline").all_inner_texts()
    assert inline_presets == ["good, apply it", "Make this more direct.", "Deepen the subtext."]


def test_selection_dock_close_returns_focus_to_visible_selection_trigger(
    page: Page, server: ProseviewServer
):
    open_scene(page, server)
    open_selection_menu(page, "the slow algebra")
    page.click("#selectionCodexBtn")
    page.wait_for_selector("#discussPanel", state="visible")
    assert page.locator("#selectionPillBtn").is_visible()
    page.click(".discuss-close")
    assert page.evaluate("document.activeElement === document.getElementById('selectionPillBtn')")


def test_unsent_selection_instruction_survives_panel_close_and_reload(
    page: Page, server: ProseviewServer
):
    quote = "the slow algebra of yesterday's receipts"
    open_scene(page, server)
    open_selection_menu(page, quote)

    page.click("#selectionCodexBtn")
    page.fill("#discussInput", "Make the waiting feel more ominous")
    page.click(".discuss-close")
    page.evaluate("openDiscuss(document.querySelector('#utilityTabCodex'))")
    assert page.input_value("#discussInput") == "Make the waiting feel more ominous"
    page.reload()
    open_scene(page, server)
    page.evaluate("openDiscuss(document.querySelector('#utilityTabCodex'))")
    assert page.input_value("#discussInput") == "Make the waiting feel more ominous"


def test_selection_quick_flow_never_offers_auto_approve(page: Page, server: ProseviewServer):
    open_scene(page, server)
    open_selection_menu(page, "the slow algebra")

    page.click("#selectionCodexBtn")
    page.wait_for_selector("#discussPanel", state="visible")
    assert page.locator("text=Auto-approve changes").count() == 0
    assert page.locator("#selectionCodexAutoApprove").count() == 0


def test_new_conversation_clears_configured_selection_action_mode(
    page: Page, server: ProseviewServer
):
    open_scene(page, server)
    open_selection_menu(page, "the slow algebra of yesterday's receipts")
    page.click("#selectionRewriteBtn")
    page.click("[data-selection-action='custom_rewrite']")
    page.wait_for_selector("#discussPanel", state="visible")
    page.wait_for_function("() => document.querySelector('#discussConnection').innerText.startsWith('Live')")
    assert "Custom rewrite" in page.locator("#discussTaskMode").inner_text()
    page.fill("#discussInput", "Make the diction more formal")

    page.click("#discussNewConversation")
    page.wait_for_selector("#discussNewConversationDialog", state="visible")
    page.click("#discussNewConversationConfirm")
    page.wait_for_selector("#discussNewConversationDialog", state="hidden")

    assert page.locator("#discussTaskMode").is_hidden()
    assert page.locator("#discussSelectionChip").is_hidden()
    page.fill("#discussInput", "Fresh question after reset")
    page.press("#discussInput", "Enter")
    page.wait_for_function(
        "() => document.querySelector('.discuss-message.user')?.textContent.includes('Fresh question after reset')"
    )


def test_selection_action_started_from_dirty_editor_sends_the_live_target(
    page: Page, server: ProseviewServer
):
    """An action on an unsaved buffer must be about the buffer, not the file."""
    question_requests: list[dict] = []
    page.on(
        "request",
        lambda request: question_requests.append(request.post_data_json)
        if "/api/discuss/conversations/" in request.url and request.url.endswith("/questions")
        else None,
    )
    quote = "the slow algebra of yesterday's receipts"
    open_scene(page, server)
    page.click("#sceneEditBtn")
    page.evaluate(
        """() => {
            _pmView.dispatch(_pmView.state.tr.insertText('Local preface. ', 1));
            setPmDirty(true);
        }"""
    )
    open_selection_menu(page, quote)
    page.click("#selectionRewriteBtn")
    page.click("[data-selection-action='tighten']")

    wait_for_discuss_answer(page, "Fake answer")
    sent = question_requests[-1]
    assert "Local preface." in sent["live_document"]["content"]
    assert sent["selection"] == quote


def test_a_critique_answers_in_the_conversation_and_keeps_its_subject(
    page: Page, server: ProseviewServer
):
    """A critique writes nothing, so it is a message and not a card.

    It also leaves the passage attached: "say more about that" is the obvious
    next move and should not require reselecting the prose.
    """
    quote = "the slow algebra of yesterday's receipts"
    open_scene(page, server)
    open_selection_menu(page, quote)
    page.click("#selectionCritiqueBtn")
    page.click("[data-selection-action='quick_critique']")

    wait_for_discuss_answer(page, "Fake answer")
    assert page.locator(".discuss-task").count() == 0
    asked = page.locator(".discuss-message.user").last.inner_text()
    assert "Critique the provided text" in asked
    assert "write a pasteable revision" in asked
    assert "Selection" in page.locator("#discussSelectionChip").inner_text()

@pytest.mark.parametrize("agent", ["codex", "claude"])
def test_a_critique_of_a_selection_reads_the_whole_scene(page: Page, server: ProseviewServer, agent: str):
    question_requests: list[dict] = []
    page.on(
        "request",
        lambda request: question_requests.append(request.post_data_json)
        if "/api/discuss/conversations/" in request.url and request.url.endswith("/questions")
        else None,
    )
    open_scene(page, server)
    page.evaluate("agent => showDiscussAgentTab(agent)", agent)
    page.wait_for_function("() => document.querySelector('#discussConnection').innerText.startsWith('Live')")
    open_selection_menu(page, "the slow algebra of yesterday's receipts")
    page.click("#selectionCritiqueBtn")
    page.click("[data-selection-action='quick_critique']")

    wait_for_discuss_answer(page, "Fake answer")
    sent = question_requests[-1]
    assert sent["action_id"] == "quick_critique"
    assert sent["include_current_document"] is True
    assert sent["document"] == {"kind": "scene", "path": SCENE_REL}


def test_deepen_and_layer_across_scene_and_selection_surfaces(page: Page, server: ProseviewServer):
    question_requests: list[dict] = []
    page.on(
        "request",
        lambda request: question_requests.append(request.post_data_json)
        if "/api/discuss/conversations/" in request.url and request.url.endswith("/questions")
        else None,
    )
    open_scene(page, server)
    open_discuss(page)
    page.wait_for_function("() => document.querySelector('#discussConnection').innerText.startsWith('Live')")
    page.wait_for_selector(".discuss-story-action")

    # 1. Deepen & layer scene pass card exists with correct description
    card = page.locator(".discuss-story-action", has_text="Deepen & layer")
    assert card.is_visible()
    assert "Add unspoken tension" in card.inner_text()

    # 2. Click Deepen & layer scene pass card
    card.click()
    wait_for_discuss_answer(page, "Fake answer")
    assert len(question_requests) >= 1
    sent_card = question_requests[-1]
    assert sent_card["action_id"] == "deepen_and_layer"
    assert sent_card["action_scope"] == "scene"
    asked = page.locator(".discuss-message.user").last.inner_text()
    assert 'Lanes: Subtext, Emotional response, Physical grounding, Cost & consequence' in asked
    page.locator('.discuss-craft-prompt summary').click()
    prompt = page.locator('.discuss-craft-prompt-body').inner_text()
    assert "existing action, subtext, physical detail" in prompt
    assert "consequences" in prompt
    assert "write the expansion in a plain blockquote" in prompt

    # 3. Selection menus: Layer subtext under Rewrite, Deepen & layer under Critique
    open_selection_menu(page, "the slow algebra")
    rewrite_btn = page.locator("[data-selection-action='layer_subtext']")
    assert "Layer subtext" in rewrite_btn.inner_text()
    assert "2 options" in rewrite_btn.inner_text()

    critique_btn = page.locator("[data-selection-action='deepen_and_layer']")
    assert "Deepen & layer" in critique_btn.inner_text()

    # 4. Trigger selection rewrite with Layer subtext
    page.click("#selectionRewriteBtn")
    rewrite_btn.click()
    wait_for_discuss_answer(page, "Fake answer")
    sent_rewrite = question_requests[-1]
    assert sent_rewrite["action_id"] == "layer_subtext"
    assert sent_rewrite["selection"] == "the slow algebra"

    # 5. Trigger selection critique with Deepen & layer
    open_selection_menu(page, "yesterday's receipts")
    page.click("#selectionCritiqueBtn")
    page.locator("[data-selection-action='deepen_and_layer']").click()
    wait_for_discuss_answer(page, "Fake answer")
    sent_critique = question_requests[-1]
    assert sent_critique["action_id"] == "deepen_and_layer"
    assert sent_critique["selection"] == "yesterday's receipts"


def test_craft_review_card_customizes_book_lens_and_multi_scene_scope(page: Page, server: ProseviewServer):
    question_requests: list[dict] = []
    page.on(
        "request",
        lambda request: question_requests.append(request.post_data_json)
        if "/api/discuss/conversations/" in request.url and request.url.endswith("/questions")
        else None,
    )
    open_scene(page, server)
    open_discuss(page)
    page.wait_for_function("() => document.querySelector('#discussConnection').innerText.startsWith('Live')")
    page.wait_for_selector(".discuss-story-action")

    assert page.locator(".discuss-story-action", has_text="McKee scene check").count() == 0
    card = page.locator(".discuss-story-action", has_text="Craft review")
    assert card.is_visible()
    page.get_by_role('button', name='Customize Craft review', exact=True).click()

    page.wait_for_selector(".discuss-craft-setup")
    assert page.locator("#discussSend").inner_text() == "Run craft review"

    # Info button opens a dedicated modal for that book, with tabs diving into each lane + examples.
    cron_card = page.locator(".discuss-craft-lens[data-lens='craft_cron']")
    cron_card.locator(".discuss-craft-info-btn").click()
    info_dialog = page.locator("#discussCraftInfoDialog")
    assert info_dialog.is_visible()
    assert info_dialog.evaluate("el => el.open && el.matches(':modal') && el.dataset.lens === 'craft_cron'")
    assert info_dialog.bounding_box()["width"] >= 500
    assert "Story Genius" in info_dialog.inner_text()
    assert "Lisa Cron" in info_dialog.inner_text()
    # Tabs belong to Story Genius's lanes, not other books.
    assert info_dialog.locator(".discuss-craft-dialog-tab", has_text="On Writing").count() == 0
    assert info_dialog.locator(".discuss-craft-dialog-tab").count() == 6
    info_dialog.locator(".discuss-craft-dialog-tab", has_text="1. Beliefs").click()
    lane_text = info_dialog.inner_text()
    assert "The belief behind a reaction" in lane_text
    assert "One possible revision" in lane_text
    assert "A belief can be partly reasonable" in lane_text
    assert "Use your judgment" in lane_text
    assert "Misbelief on the Page" not in lane_text
    info_dialog.locator(".discuss-craft-dialog-tab", has_text="1. Beliefs").press("ArrowRight")
    assert "Why this trouble matters to them" in info_dialog.inner_text()
    info_dialog.locator(".discuss-craft-info-close").click()
    assert not info_dialog.is_visible()
    assert page.locator(".discuss-craft-lens[data-lens='craft_mckee'] .discuss-craft-lens-pick").get_attribute("aria-pressed") == "true"

    # Switching books retains scope; the chapter and custom picker are shared controls.
    page.locator(".discuss-craft-lens[data-lens='craft_coyne'] .discuss-craft-lens-pick").click()
    page.locator(".discuss-craft-scope-btn[data-scope='this_chapter']").click()
    assert page.locator(".discuss-craft-scope-btn[data-scope='this_chapter']").get_attribute("aria-pressed") == "true"

    page.locator(".discuss-craft-scope-btn[data-scope='custom']").click()
    checkboxes = page.locator("#discussReviewSceneDialog .discuss-craft-custom-item input[type='checkbox']")
    assert checkboxes.count() >= 2
    if not checkboxes.nth(1).is_checked():
        checkboxes.nth(1).check()
    page.locator('#discussReviewSceneApply').click()

    # Switching lens after picking custom scenes keeps the custom scene selection intact.
    page.locator(".discuss-craft-lens[data-lens='craft_king'] .discuss-craft-lens-pick").click()
    assert page.locator(".discuss-craft-scope-btn[data-scope='custom']").get_attribute("aria-pressed") == "true"
    page.locator(".discuss-craft-lens[data-lens='craft_coyne'] .discuss-craft-lens-pick").click()
    assert page.locator(".discuss-craft-scope-btn[data-scope='custom']").get_attribute("aria-pressed") == "true"

    page.fill("#discussInput", "Focus only on value shifts.")
    page.click("#discussSend")

    wait_for_discuss_answer(page, "Fake answer")
    sent = question_requests[-1]
    assert sent["action_id"] == "craft_coyne"
    assert sent["action_scope"] == "scenes"
    assert len(sent["scenes"]) >= 2
    assert sent["custom_instruction"] == "Focus only on value shifts."
    asked = page.locator(".discuss-message.user").last.inner_text()
    assert "Craft review · Coyne · The Story Grid" in asked
    assert "Focus only on value shifts." in asked
    assert "Five Commandments at the appropriate dramatic scale" not in asked
    receipt = page.locator(".discuss-message.user").last
    receipt.locator(".discuss-craft-prompt summary").click()
    assert "Selected book: The Story Grid" in receipt.inner_text()
    assert "Principle:" in receipt.inner_text()
    page.evaluate("renderDiscussSnapshot()")
    assert page.locator(".discuss-craft-prompt").last.get_attribute("open") is not None
    assert page.locator(".discuss-task").count() == 0

    # A second review starts from a new chat's cards and retains the chosen scope.
    page.locator("#discussNewConversation").click()
    confirm_new_discuss_conversation(page)
    page.get_by_role("button", name="Customize Craft review", exact=True).click()
    assert page.locator(".discuss-craft-setup").is_visible()
    assert page.locator(".discuss-craft-scope-btn[data-scope='custom']").get_attribute("aria-pressed") == "true"


def test_discuss_transparency_toggles_context_inspector_and_settings(page: Page, server: ProseviewServer):
    question_requests: list[dict] = []
    page.on(
        "request",
        lambda request: question_requests.append(request.post_data_json)
        if "/api/discuss/conversations/" in request.url and request.url.endswith("/questions")
        else None,
    )
    open_scene(page, server)
    open_discuss(page)
    page.wait_for_function("() => document.querySelector('#discussConnection').innerText.startsWith('Live')")
    page.get_by_role('button', name='Customize Craft review', exact=True).click()
    page.wait_for_selector(".discuss-craft-setup")

    # Background notes toggles are visible and can disable frontmatter per run.
    fm_box = page.locator(".discuss-craft-note-toggle", has_text="Scene frontmatter").locator("input")
    adj_box = page.locator(".discuss-craft-note-toggle", has_text="±1 scene excerpts").locator("input")
    assert fm_box.is_checked()
    assert adj_box.is_checked()
    fm_box.uncheck()
    assert "Frontmatter off" in page.locator("#discussTaskMode").inner_text()

    page.click("#discussSend")
    wait_for_discuss_answer(page, "Fake answer")
    sent = question_requests[-1]
    assert sent["include_frontmatter"] is False
    assert sent["include_adjacent"] is True

    # Context inspector button on the sent message shows exact turn context details.
    user_card = page.locator(".discuss-message.user").last
    user_card.locator(".discuss-context-inspect-btn").click()
    ctx_dialog = page.locator("#discussContextSentDialog")
    assert ctx_dialog.is_visible()
    ctx_text = ctx_dialog.inner_text()
    assert "Frontmatter: Off" in ctx_text
    assert "±1 Excerpts: On" in ctx_text
    ctx_dialog.locator(".discuss-craft-info-close").click()
    assert not ctx_dialog.is_visible()

    # Settings -> Discuss exposes defaults, toggles, Developer instructions, and built-in skills.
    page.locator("#discussNewConversation").click()
    confirm_new_discuss_conversation(page)
    page.get_by_role("button", name="Customize Craft review", exact=True).click()
    page.locator(".discuss-craft-settings-link").click()
    assert page.locator("#settingsTabDiscuss").get_attribute("aria-selected") == "true"
    page.wait_for_selector("#discussSettingsBody details")
    assert "Developer instructions" in page.locator("#discussSettingsBody").inner_text()
    assert "Built-in Discuss & Craft skill prompts" in page.locator("#discussSettingsBody").inner_text()



def test_craft_focus_preserves_writer_instructions_and_clears_for_another_book(page: Page, server: ProseviewServer):
    requests: list[dict] = []
    page.on("request", lambda request: requests.append(request.post_data_json)
            if "/api/discuss/conversations/" in request.url and request.url.endswith("/questions") else None)
    open_scene(page, server)
    open_discuss(page)
    page.wait_for_function("() => document.querySelector('#discussConnection').innerText.startsWith('Live')")
    page.get_by_role('button', name='Customize Craft review', exact=True).click()
    instruction = "Preserve the quiet tone. Do not invent new facts."
    page.fill('#discussInput', instruction)
    page.locator('.discuss-craft-lens[data-lens="craft_cron"] .discuss-craft-info-btn').click()
    dialog = page.locator('#discussCraftInfoDialog')
    dialog.get_by_role('tab', name='1. Beliefs').click()
    dialog.get_by_role('button', name='Focus review on this topic').click()
    assert page.locator('#discussInput').input_value() == instruction
    assert page.locator('.discuss-craft-focus').is_visible()
    page.locator('.discuss-craft-lens[data-lens="craft_king"] .discuss-craft-lens-pick').click()
    assert page.locator('.discuss-craft-focus').count() == 0
    assert page.locator('#discussInput').input_value() == instruction

    page.locator('.discuss-craft-lens[data-lens="craft_cron"] .discuss-craft-info-btn').click()
    dialog.get_by_role('tab', name='1. Beliefs').click()
    dialog.get_by_role('button', name='Focus review on this topic').click()
    page.locator('.discuss-craft-focus').click()
    assert page.locator('.discuss-craft-focus').count() == 0
    assert page.locator('#discussInput').input_value() == instruction
    page.locator('.discuss-craft-lens[data-lens="craft_cron"] .discuss-craft-info-btn').click()
    dialog.get_by_role('tab', name='1. Beliefs').click()
    dialog.get_by_role('button', name='Focus review on this topic').click()
    assert page.locator('.discuss-craft-focus').inner_text() == 'Focus: Beliefs ×'
    page.locator('#discussSend').click()
    wait_for_discuss_answer(page, 'Fake answer')
    assert requests[-1]['custom_instruction'] == instruction
    assert requests[-1]['craft_focus'] == 'blind_spot'
    assert 'Focus: Beliefs' in page.locator('.discuss-message.user').last.inner_text()

    page.reload(wait_until='load')
    page.wait_for_function("() => document.querySelector('#discussConnection').innerText.startsWith('Live')")
    page.wait_for_selector('.discuss-craft-request')
    assert page.locator('.discuss-craft-prompt').last.get_attribute('open') is None
    assert instruction in page.locator('.discuss-craft-request').last.inner_text()
    # Review cards wait for a new chat; this one has no launcher in its header.
    assert page.locator('.discuss-review-landing').count() == 0


@pytest.mark.parametrize('viewport', [{'width': 1280, 'height': 800}, {'width': 390, 'height': 844}])
def test_craft_guides_explain_each_topic_and_keep_controls_reachable(page: Page, server: ProseviewServer, viewport: dict):
    page.set_viewport_size(viewport)
    open_scene(page, server)
    open_discuss(page)
    page.wait_for_function("() => document.querySelector('#discussConnection').innerText.startsWith('Live')")
    page.get_by_role('button', name='Customize Craft review', exact=True).click()
    lens_ids = ['craft_mckee', 'craft_cron', 'craft_coyne', 'craft_snyder', 'craft_king', 'craft_lamott']
    for lens_id in lens_ids:
        page.locator(f'.discuss-craft-lens[data-lens="{lens_id}"] .discuss-craft-info-btn').click()
        dialog = page.locator('#discussCraftInfoDialog')
        assert 'What the review will do' in dialog.inner_text()
        assert dialog.locator('.discuss-craft-source').get_attribute('href').startswith('https://')
        tabs = dialog.get_by_role('tab')
        for index in range(1, tabs.count()):
            tabs.nth(index).click()
            assert 'Try it in your scene' in dialog.inner_text()
            assert 'Use your judgment' in dialog.inner_text()
            assert dialog.locator('.discuss-craft-example-card').count() == 2
            assert dialog.locator('.discuss-craft-guide-note blockquote').count() == 1
            assert dialog.locator('#discussCraftInfoBody').get_attribute('aria-labelledby') == tabs.nth(index).get_attribute('id')
            assert dialog.evaluate("el => el.scrollWidth <= el.clientWidth")
        close = dialog.locator('#discussCraftInfoClose').bounding_box()
        footer = dialog.locator('.discuss-craft-dialog-foot').bounding_box()
        assert close['y'] >= 0 and close['y'] + close['height'] <= viewport['height']
        assert footer['y'] >= 0 and footer['y'] + footer['height'] <= viewport['height']
        dialog.locator('#discussCraftInfoClose').click()


def test_craft_citations_link_the_named_scene_in_plain_text_and_inline_code(page: Page, server: ProseviewServer):
    open_scene(page, server)
    open_discuss(page)
    page.wait_for_function("() => document.querySelector('#discussConnection').innerText.startsWith('Live')")
    page.evaluate('''() => {
        const host = document.createElement('div');
        host.id = 'craftCitationProbe';
        document.querySelector('#discussComposerArea').append(host);
        renderDiscussMarkdown(host, [
            'manuscript/ch01/02-walk.md · Line 18',
            '`manuscript/ch01/02-walk.md · Line 20`',
            '`manuscript/ch01/02-walk.md` · Lines 18–20',
            '[Line 22](manuscript/ch01/02-walk.md#L22)',
            '```text\\nLine 99\\n```'
        ].join('\\n\\n'), 'ch01/01-opening.md');
    }''')
    links = page.locator('#craftCitationProbe a')
    assert links.count() == 4
    for link in links.all():
        assert '02-walk.md' in link.get_attribute('href')
    assert page.locator('#craftCitationProbe pre a').count() == 0
    links.first.click()
    page.wait_for_function("() => decodeURIComponent(location.hash).includes('ch01/02-walk.md')")



def test_quick_critique_queues_while_another_tab_restores_history(
    page: Page, server: ProseviewServer
):
    """A slow thread/read must not hold the queue endpoint past its deadline."""
    quote = "the slow algebra of yesterday's receipts"
    open_scene(page, server)
    open_discuss(page)
    page.wait_for_function("() => document.querySelector('#discussConnection').innerText.startsWith('Live')")
    page.fill("#discussInput", "Prime this conversation")
    page.press("#discussInput", "Enter")
    wait_for_discuss_answer(page)

    other = page.context.new_page()
    _install_esm_cache(other)
    try:
        with server.hold_codex_request("thread/read") as restore_reached:
            open_scene(other, server)
            open_discuss(other)
            _wait_until(
                restore_reached.exists,
                message="the second tab never began restoring Codex history",
            )

            # Keep this shorter than the held restore. Before the lock fix, the
            # browser aborts this POST and renders the same timeout users saw.
            page.evaluate("window._discussRequestTimeoutMs = 500")
            open_selection_menu(page, quote)
            page.click("#selectionCritiqueBtn")
            page.click("[data-selection-action='quick_critique']")
            page.wait_for_selector(".discuss-message.user", state="visible", timeout=1_500)
            assert page.locator("#discussError", has_text="Request timed out").count() == 0
    finally:
        other.close()

    page.wait_for_function(
        "() => document.querySelectorAll('.discuss-message.assistant').length > 0",
        timeout=15_000,
    )


def test_quick_critique_queues_before_a_slow_codex_turn_starts(
    page: Page, server: ProseviewServer
):
    """Queue acknowledgement is independent of Codex accepting the turn."""
    quote = "the slow algebra of yesterday's receipts"
    open_scene(page, server)

    with server.hold_codex_request("turn/start") as turn_start_reached:
        page.evaluate("window._discussRequestTimeoutMs = 500")
        open_selection_menu(page, quote)
        page.click("#selectionCritiqueBtn")
        page.click("[data-selection-action='quick_critique']")
        _wait_until(
            turn_start_reached.exists,
            message="Quick Critique never reached the Codex turn boundary",
        )
        page.wait_for_selector(".discuss-message.user", state="visible", timeout=1_500)
        assert page.locator("#discussError", has_text="Request timed out").count() == 0

    page.wait_for_function(
        "() => document.querySelectorAll('.discuss-message.assistant').length > 0",
        timeout=15_000,
    )


def test_quick_critique_runs_immediately_after_restart_with_retained_history(
    page: Page, server: ProseviewServer
):
    """A fresh process must retain history without delaying the next action."""
    quote = "the slow algebra of yesterday's receipts"
    open_scene(page, server)
    open_discuss(page)
    page.wait_for_function("() => document.querySelector('#discussConnection').innerText.startsWith('Live')")
    page.fill("#discussInput", "Prime retained history")
    page.press("#discussInput", "Enter")
    wait_for_discuss_answer(page)

    server.restart()
    page.context.new_cdp_session(page).send("Network.setCacheDisabled", {"cacheDisabled": True})
    page.goto("about:blank")
    open_scene(page, server)
    open_selection_menu(page, quote)
    page.click("#selectionCritiqueBtn")
    page.click("[data-selection-action='quick_critique']")

    page.wait_for_function(
        "() => document.querySelectorAll('.discuss-message.assistant').length > 0",
        timeout=15_000,
    )
    assert page.locator("#discussConnection").inner_text().startswith("Live")
    assert page.locator("#discussError").count() == 0
    assert "Fake answer" in page.locator("#discussLog").inner_text()


def test_quick_critique_queues_while_an_active_turn_is_stopping(
    page: Page, server: ProseviewServer
):
    """Stopping one request must not make the next managed action disappear."""
    quote = "the slow algebra of yesterday's receipts"
    open_scene(page, server)
    open_discuss(page)
    page.wait_for_function("() => document.querySelector('#discussConnection').innerText.startsWith('Live')")
    page.fill("#discussInput", "HOLD_FOR_STOP")
    page.press("#discussInput", "Enter")
    page.wait_for_selector("#discussStop", state="visible")

    with server.hold_codex_request("turn/interrupt") as interrupt_reached:
        page.click("#discussStop")
        _wait_until(
            interrupt_reached.exists,
            message="the stop request never reached Codex",
        )
        assert page.locator("#discussStop").inner_text() == "Stopping…"
        page.evaluate("window._discussRequestTimeoutMs = 500")
        open_selection_menu(page, quote)
        page.click("#selectionCritiqueBtn")
        page.click("[data-selection-action='quick_critique']")
        page.wait_for_selector(".discuss-message.user", state="visible", timeout=1_500)
        assert page.locator("#discussError", has_text="Request timed out").count() == 0

    page.wait_for_function(
        "() => document.querySelectorAll('.discuss-message.assistant').length > 0",
        timeout=15_000,
    )
    page.wait_for_selector("#discussStop", state="hidden")


# ── AI proposal bridge ──────────────────────────────────────────────────────


QUOTE = "the slow algebra of yesterday's receipts"
REPLACEMENT = "the arithmetic of yesterday's receipts"


def _raise_proposal(page: Page, server: ProseviewServer) -> None:
    server.cli(
        "propose", "--root", str(server.root), "--file", SCENE_REL,
        "--quote", QUOTE, "--message", "Too ornate for a cold open",
        "--option", REPLACEMENT,
    )
    # Pushed over SSE: the panel and the inline decoration appear without a
    # reload. (Playwright timeouts are milliseconds.)
    page.wait_for_selector(".ai-proposal-panel", timeout=20_000)
    page.wait_for_selector(".pm-ai-proposal-highlight", timeout=20_000)


def test_proposal_from_the_cli_is_highlighted_in_the_open_scene(page: Page, server: ProseviewServer):
    open_scene(page, server)
    _raise_proposal(page, server)

    assert QUOTE in page.locator(".pm-ai-proposal-highlight").inner_text()
    assert "Too ornate for a cold open" in page.locator(".ai-proposal-panel").inner_text()


def test_using_a_proposal_applies_the_edit_without_writing_the_file(page: Page, server: ProseviewServer):
    """Accepting is not committing.

    The edit lands in the editor and the file is left alone until the writer
    confirms -- the guarantee that nothing rewrites prose behind their back.
    """
    path = server.scene_path()
    before = path.read_text(encoding="utf-8")

    open_scene(page, server)
    _raise_proposal(page, server)
    page.click(".ai-proposal-panel button:has-text('Use this version')")

    _wait_until(lambda: REPLACEMENT in _editor_text(page),
                message="the replacement never appeared in the editor")
    page.wait_for_timeout(1500)
    assert path.read_text(encoding="utf-8") == before, "accepting wrote to disk without confirmation"


def test_undo_restores_the_original_passage(page: Page, server: ProseviewServer):
    open_scene(page, server)
    _raise_proposal(page, server)
    page.click(".ai-proposal-panel button:has-text('Use this version')")
    _wait_until(lambda: REPLACEMENT in _editor_text(page))

    page.click(".ai-proposal-actions button:has-text('Undo')")
    _wait_until(lambda: QUOTE in _editor_text(page),
                message="undo did not restore the original passage")
    assert REPLACEMENT not in _editor_text(page)


def test_proposal_undo_restores_original_inline_emphasis(page: Page, server: ProseviewServer):
    path = open_annotated_scene(page, server)
    original = path.read_text(encoding="utf-8")
    server.cli(
        "propose", "--root", str(server.root), "--file", ANNOTATED_SCENE_REL,
        "--quote", "shop stayed quiet", "--message", "Test marked selection", "--option", "shop fell silent",
    )
    page.wait_for_selector(".ai-proposal-panel", timeout=20_000)
    page.wait_for_selector(".pm-ai-proposal-highlight", timeout=20_000)
    page.click(".ai-proposal-panel button:has-text('Use this version')")
    _wait_until(lambda: "shop fell silent" in _editor_text(page))
    page.click(".ai-proposal-actions button:has-text('Undo')")
    _wait_until(lambda: page.locator("#sceneProseHost em", has_text="quiet").count() == 1)
    assert path.read_text(encoding="utf-8") == original


def test_applied_proposal_requires_normal_save_to_reach_disk(page: Page, server: ProseviewServer):
    """The bridge applies locally; only the editor's normal Save writes the file."""
    path = server.scene_path()
    original = path.read_text(encoding="utf-8")

    open_scene(page, server)
    _raise_proposal(page, server)
    page.click(".ai-proposal-panel button:has-text('Use this version')")
    _wait_until(lambda: REPLACEMENT in _editor_text(page))

    # Scoped to the panel: the Discuss diff modal carries a Close button too.
    page.click(".ai-proposal-panel button:has-text('Close')")
    page.wait_for_timeout(500)
    assert path.read_text(encoding="utf-8") == original
    page.click("#sceneProseHost .ProseMirror")
    save_scene(page)
    _wait_until(lambda: REPLACEMENT in path.read_text(encoding="utf-8"), timeout=20,
                message="normal Save did not persist the applied proposal")

    after = path.read_text(encoding="utf-8")
    assert QUOTE not in after
    assert frontmatter(after) == frontmatter(original)


def test_timeline_tab_shows_shape_threads_and_chronology(page: Page, shared_server: ProseviewServer):
    """The book map, story time, and crossings render from frontmatter, and
    the crossing view names the scene read out of the order it happens."""
    open_dashboard(page, shared_server)
    page.click('#activityBar [data-tab="timeline"]')
    page.wait_for_selector("#tab-timeline.active")

    # The book map is always available: one bar per scene, and every row of
    # the map shares one column per scene so a scene lines up all the way down.
    scenes = page.evaluate("() => storyModel.scenes.length")
    assert scenes > 0
    assert page.locator(".story-barwrap").count() == scenes
    columns = page.evaluate(
        """() => [...document.querySelectorAll('.story-map-row')]
            .map(row => getComputedStyle(row).gridTemplateColumns.split(' ').length)"""
    )
    assert columns and all(c == scenes for c in columns)

    # Storylines colour the map by default and are named in its legend.
    lane_text = page.locator("#timelineContent").inner_text().lower()
    assert "present" in lane_text and "recollection" in lane_text
    assert page.locator('.story-color-btn[aria-pressed="true"]').inner_text() == "Color by: Storyline"

    # Story time places every dated scene on its own clock.
    dated = page.evaluate("() => storyModel.scenes.filter(s => s.day != null).length")
    assert page.locator(".story-dot").count() == dated

    # The seeded flashback happens first but is read last.
    assert "reading order vs story order" in lane_text
    assert page.locator(".story-svg").count() == 1
    assert "read far from where they happen" in lane_text
    assert "flashback" in lane_text


def test_timeline_in_order_book_gets_a_verdict_not_two_equal_rows(page: Page, shared_server: ProseviewServer):
    """A book read in story order says so in one line instead of drawing the
    same row twice."""
    open_dashboard(page, shared_server)
    page.click('#activityBar [data-tab="timeline"]')
    page.wait_for_selector("#tab-timeline.active")
    page.evaluate("""() => {
        const dated = storyModel.scenes.filter(s => s.day != null);
        dated.forEach((s, i) => { s.day = i + 1; });
        storyModel.chronological = dated.map(s => s.index);
        _timelineBuilt = false;
        buildTimelineTab();
    }""")
    text = page.locator("#timelineContent").inner_text().lower()
    assert "read in the order they happen" in text
    assert page.locator(".story-svg").count() == 0


def test_timeline_story_time_is_one_row_per_dated_chapter(page: Page, shared_server: ProseviewServer):
    """Story time reads like a schedule: one row per chapter with its days
    in words, a skipped-days row between chapters, and undated chapters
    named once instead of drawn as empty rows. Rhythm and progress follow."""
    open_dashboard(page, shared_server)
    page.click('#activityBar [data-tab="timeline"]')
    page.wait_for_selector("#tab-timeline.active")
    page.evaluate("""() => {
        const scenes = storyModel.scenes.slice(0, 6).map((s, i) => Object.assign({}, s, {
            index: i, chapter: String(Math.floor(i / 2) + 1), words: 500,
            thread: i % 2 ? 'past' : 'now', status: i < 4 ? 'draft' : 'sketch',
            day: [10, 9, null, null, 2, 1][i],
        }));
        storyModel.scenes = scenes;
        storyModel.threads = ['now', 'past'];
        storyModel.has_threads = true;
        storyModel.has_chronology = true;
        storyModel.total_words = 3000;
        storyModel.chronological = [0, 1, 4, 5];
        storyModel.bands = [0, 1, 2].map(c => ({chapter: String(c + 1), start: c * 2, scenes: 2,
            words: 1000, day_span: '', day_high: null, day_low: null}));
        _timelineBuilt = false;
        buildTimelineTab();
    }""")
    rows = page.locator(".story-row:not(.is-axis)")
    texts = [t.lower() for t in rows.all_inner_texts()]
    assert texts[0].startswith("chapter 1") and "days 10–9 · 2 scenes" in texts[0]
    assert "6 days skipped" in texts[1]
    assert texts[2].startswith("chapter 3") and "days 2–1 · 2 scenes" in texts[2]
    assert len(texts) == 3
    assert page.locator(".story-dot").count() == 4
    content = page.locator("#timelineContent").inner_text().lower()
    field = page.evaluate("() => storyModel.day_field").lower()
    assert f"chapter 2 has no {field} yet" in content
    assert f"add {field}: <number> to its frontmatter" in content

    rhythm = page.locator(".story-rhythm-row")
    assert rhythm.count() == 2
    assert "first at scene 2" in rhythm.nth(1).inner_text().lower()

    progress = page.locator(".story-progress-row")
    assert progress.count() == 3
    assert "2 sketch" in progress.nth(2).inner_text().lower()


def test_timeline_labels_shorten_instead_of_clipping(page: Page, shared_server: ProseviewServer):
    """A chapter band too narrow for its name gets a shorter name, not "C..."."""
    open_dashboard(page, shared_server)
    page.click('#activityBar [data-tab="timeline"]')
    page.wait_for_selector("#tab-timeline.active")
    page.set_viewport_size({"width": 700, "height": 900})
    page.evaluate("() => _storyFitLabels(document.getElementById('timelineContent'))")
    overflowing = page.evaluate(
        """() => [...document.querySelectorAll('#timelineContent [data-fit]')]
            .filter(el => el.textContent && el.scrollWidth > el.clientWidth + 1)
            .map(el => el.textContent)"""
    )
    assert overflowing == []


def test_timeline_scene_click_opens_the_scene(page: Page, shared_server: ProseviewServer):
    open_dashboard(page, shared_server)
    page.click('#activityBar [data-tab="timeline"]')
    page.wait_for_selector("#tab-timeline.active")

    first = page.locator(".story-barwrap[data-scene]").first
    expected = page.evaluate("() => storyModel.scenes[+document.querySelector('.story-barwrap[data-scene]').dataset.scene].path")
    first.click()

    page.wait_for_selector("#sceneModal", state="visible")
    assert expected in page.locator("#modalTitle").inner_text()


def test_every_timeline_scene_mark_is_named_and_keyboard_operable(
    page: Page,
    shared_server: ProseviewServer,
):
    open_dashboard(page, shared_server)
    page.click('#activityBar [data-tab="timeline"]')
    page.wait_for_selector("#tab-timeline.active")

    marks = page.locator("#timelineContent [data-scene]")
    assert marks.count() > 0
    states = marks.evaluate_all(
        """items => items.map(item => ({
            role: item.getAttribute('role'),
            name: item.getAttribute('aria-label'),
            tabIndex: item.tabIndex
        }))"""
    )
    assert all(state["role"] == "button" for state in states)
    assert all(state["name"] for state in states)
    assert all(state["tabIndex"] == 0 for state in states)
    assert "percent of manuscript words" in page.locator(".story-barwrap[data-scene]").first.get_attribute("aria-label")
    assert "story order position" in page.locator(".story-dot[data-scene]").first.get_attribute("aria-label")
    assert "order position" in page.locator(".story-node[data-scene]").first.get_attribute("aria-label")

    first = marks.first
    first.focus()
    page.keyboard.press("Enter")
    page.wait_for_selector("#sceneModal", state="visible")


def test_timeline_says_what_is_missing_rather_than_guessing(page: Page, shared_server: ProseviewServer):
    """A manuscript with no story fields still gets the shape view, and the
    other two layers name the field they would need instead of guessing."""
    open_dashboard(page, shared_server)
    page.click('#activityBar [data-tab="timeline"]')
    page.wait_for_selector("#tab-timeline.active")

    # Re-render against a model with no thread or day data, which is what an
    # untagged manuscript produces (proseview/story.py decides that; this
    # asserts what the renderer does with it).
    page.evaluate("""() => {
        storyModel.threads = [];
        storyModel.has_threads = false;
        storyModel.has_chronology = false;
        _timelineBuilt = false;
        buildTimelineTab();
    }""")

    text = page.locator("#timelineContent").inner_text().lower()
    assert "book map" in text, "the book map must survive with no story fields"
    assert "no storylines yet" in text
    assert "thread" in text, "the empty state names the field to add"
    assert "no chronology yet" in text
    assert page.locator(".story-dot").count() == 0
    assert page.locator(".story-svg").count() == 0
    # Still navigable: the shape layer keeps its per-scene marks.
    assert page.locator(".story-barwrap").count() > 0


def test_timeline_hover_shows_a_scene_card(page: Page, shared_server: ProseviewServer):
    """Hovering a scene mark shows its title, metadata, and what happens in it."""
    open_dashboard(page, shared_server)
    page.click('#activityBar [data-tab="timeline"]')
    page.wait_for_selector("#tab-timeline.active")

    card = page.locator("#storyCard")
    assert card.count() == 0, "the card is created on first hover, not up front"

    page.locator(".story-barwrap[data-scene]").first.hover()
    page.wait_for_selector("#storyCard.on")

    text = card.inner_text()
    expected = page.evaluate(
        "() => storyModel.scenes[+document.querySelector('.story-barwrap[data-scene]').dataset.scene]")
    assert expected["title"] in text
    assert "words" in text
    if expected["blurb"]:
        assert expected["blurb"][:40] in text

    # It goes away again, and never covers what it describes.
    page.locator("#timelineContent .story-h").first.hover()
    page.wait_for_function("() => !document.getElementById('storyCard').classList.contains('on')")


def test_timeline_hover_card_reaches_the_chronology_blocks(page: Page, shared_server: ProseviewServer):
    open_dashboard(page, shared_server)
    page.click('#activityBar [data-tab="timeline"]')
    page.wait_for_selector(".story-svg")

    page.locator(".story-node[data-scene]").first.hover()
    page.wait_for_selector("#storyCard.on")
    assert page.locator("#storyCard").inner_text().strip() != ""


def test_timeline_shows_untagged_scenes_as_a_state_not_a_colour(page: Page, shared_server: ProseviewServer):
    """Untagged scenes are a state, not a gap or a third storyline.

    On the map they are hatched rather than coloured, and the missing-data
    list names them, each one opening its scene.
    """
    open_dashboard(page, shared_server)
    page.click('#activityBar [data-tab="timeline"]')
    page.wait_for_selector("#tab-timeline.active")

    untagged = page.evaluate("() => storyModel.scenes.filter(s => !s.thread).length")
    assert untagged > 0, "the fixture must have some untagged scenes for this to mean anything"
    assert page.locator(".story-chart .story-bar.is-none").count() == untagged

    # A scene with no frontmatter at all is listed once, under its own row.
    tagless = page.evaluate("() => storyModel.scenes.filter(s => !s.thread && s.has_frontmatter).length")
    row = page.locator(".story-missing-row", has_text="with no " + storyModel_field(page))
    row.wait_for(state="visible")
    assert str(tagless) in row.inner_text()
    chips = row.locator(".story-chip[data-scene]")
    assert chips.count() == tagless
    # Scroll first: a scroll hides the card, and the list sits below the fold.
    chips.first.scroll_into_view_if_needed()
    page.wait_for_timeout(200)
    chips.first.hover(position={"x": 4, "y": 4})
    chips.first.hover()
    page.wait_for_selector("#storyCard.on")
    expected = page.evaluate(
        "i => storyModel.scenes[i].path", int(chips.first.get_attribute("data-scene"))
    )
    chips.first.click()
    page.wait_for_selector("#sceneModal", state="visible")
    assert expected in page.locator("#modalTitle").inner_text()


def storyModel_field(page: Page) -> str:
    return page.evaluate("() => storyModel.thread_field")


def test_timeline_lists_nothing_missing_when_everything_is_tagged(page: Page, shared_server: ProseviewServer):
    open_dashboard(page, shared_server)
    page.click('#activityBar [data-tab="timeline"]')
    page.wait_for_selector("#tab-timeline.active")

    page.evaluate("""() => {
        storyModel.scenes.forEach(s => { s.thread = s.thread || 'present'; s.has_frontmatter = true; });
        _timelineBuilt = false;
        buildTimelineTab();
    }""")

    assert page.locator(".story-chart .story-bar.is-none").count() == 0
    assert page.locator(".story-missing-row", has_text="with no thread").count() == 0


# ── dock scope, dock seam, toolbar overflow ─────────────────────────────────


def test_leaving_a_scene_keeps_the_dock_open(page: Page, shared_server: ProseviewServer):
    """A panel you opened stays open on the dashboard until you close it."""
    open_scene(page, shared_server)
    open_scene_analysis(page)
    panel_box = page.locator("#discussPanel").bounding_box()
    tabs_box = page.locator(".utility-tabs").bounding_box()

    page.click('#activityBar [data-tab="overview"]')
    page.wait_for_selector("#sceneModal", state="hidden")

    # Nothing moves: same panel, same size, same tab; disabled scene tabs stay hidden.
    assert page.locator("#discussPanel").is_visible()
    assert page.locator("#discussPanel").bounding_box() == panel_box
    assert page.get_attribute("#utilityTabAnalysis", "aria-selected") == "true"
    # Disabled scene tabs are hidden; agent and Group tabs stay visible and enabled.
    for tab in ("#utilityTabAnalysis", "#utilityTabHistory", "#utilityTabBeats"):
        assert page.locator(tab).is_disabled(), tab
        assert page.locator(tab).is_hidden(), tab
        assert page.get_attribute(tab, "aria-disabled") == "true", tab
    for tab in ("#utilityTabCodex", "#utilityTabClaude", "#utilityTabAgy", "#utilityTabGroup"):
        assert page.locator(tab).is_enabled(), tab
        assert page.locator(tab).is_visible(), tab
    # The old scene's numbers are not left behind.
    assert page.locator("#sceneAnalysisPane").is_hidden()
    assert page.locator("#scenePanelAway").inner_text() == "Open a scene to see its analysis."

    # The next scene brings the tab back with that scene's analysis.
    open_scene(page, shared_server, ANNOTATED_SCENE_REL)
    page.wait_for_selector("#sceneAnalysisPane:not([hidden])")
    assert page.locator("#scenePanelAway").is_hidden()
    assert page.locator("#utilityTabAnalysis").is_enabled()
    assert page.get_attribute("#utilityTabAnalysis", "aria-selected") == "true"
    assert page.locator("#sceneAnalysisPane #scenePassList").count() == 1
    assert page.locator("#discussPanel").bounding_box() == panel_box

    page.click("#discussClose")
    page.wait_for_selector("#discussPanel", state="hidden")


def test_dock_over_the_dashboard_names_the_last_scene(
    page: Page, shared_server: ProseviewServer
):
    """Nothing is open over the dashboard, so the context line names the scene
    the conversation is still about, and reverts once a scene is open again."""
    open_scene(page, shared_server)
    page.evaluate("openDiscuss(document.querySelector('#utilityTabCodex'))")
    page.wait_for_selector("#discussPanel", state="visible")
    sees = page.locator("#discussSees .discuss-sees")
    assert "knows you are in " + SCENE_REL in sees.text_content()

    page.click('#activityBar [data-tab="overview"]')
    page.wait_for_selector("#sceneModal", state="hidden")
    page.wait_for_function(
        "(rel) => document.querySelector('#discussSees .discuss-sees-name')"
        "?.textContent === 'Last scene: ' + rel",
        arg=SCENE_REL,
    )

    open_scene(page, shared_server, ANNOTATED_SCENE_REL)
    page.wait_for_function(
        "(rel) => document.querySelector('#discussSees .discuss-sees-name')"
        "?.textContent === rel",
        arg=ANNOTATED_SCENE_REL,
    )
    page.click("#discussClose")
    page.wait_for_selector("#discussPanel", state="hidden")


def test_leaving_a_scene_does_not_forget_the_preferred_dock_tab(
    page: Page, shared_server: ProseviewServer
):
    """Leaving is not a tab choice, so the stored tab is untouched and the pane
    comes straight back on the next scene."""
    open_scene(page, shared_server)
    open_scene_history(page)
    assert page.evaluate("() => localStorage.getItem('proseview-scene-panel-tab')") == "history"

    page.click('#activityBar [data-tab="overview"]')
    page.wait_for_selector("#sceneModal", state="hidden")
    page.click("#discussClose")
    page.wait_for_selector("#discussPanel", state="hidden")
    assert page.evaluate("() => localStorage.getItem('proseview-scene-panel-tab')") == "history"

    # Reopening a scene and the dock brings the remembered tab back.
    open_scene(page, shared_server)
    page.evaluate("() => toggleScenePanel(null)")
    page.wait_for_selector("#sceneHistoryPane:not([hidden])")
    assert page.locator("#utilityTabHistory").is_visible()


def test_dock_resize_bar_sits_on_the_seam_not_inside_the_dock(
    page: Page, shared_server: ProseviewServer
):
    """The handle overlays the seam without reserving space inside the dock."""
    open_scene(page, shared_server)
    open_scene_analysis(page)

    edges = page.evaluate("""() => {
        const panel = document.getElementById('discussPanel');
        const handle = document.getElementById('discussResizeHandle');
        const bar = getComputedStyle(handle, '::after');
        return {
            panelLeft: panel.getBoundingClientRect().left,
            shellLeft: panel.querySelector('.discuss-shell').getBoundingClientRect().left,
            handleLeft: handle.getBoundingClientRect().left,
            barOffset: parseFloat(bar.left),
            barWidth: parseFloat(bar.width),
        };
    }""")
    bar_left = edges["handleLeft"] + edges["barOffset"]
    bar_centre = bar_left + edges["barWidth"] / 2
    # The bar straddles the dock's own left edge rather than sitting inside it.
    assert abs(bar_centre - edges["panelLeft"]) <= 2.5, edges
    assert abs(edges["shellLeft"] - edges["panelLeft"]) <= 2.5, edges


def test_utility_dock_tabs_fit_compactly_without_pushing_actions_off(
    page: Page, server: ProseviewServer
):
    """The utility tabs use compact padding and responsive spacing so that all 7
    tabs, conversation actions, and the close button fit cleanly without pushing
    controls off-screen even at narrower dock widths."""
    open_scene(page, server)
    page.evaluate("() => showDiscussAgentTab('claude')")
    page.wait_for_selector("#discussPanel:not([hidden])")
    page.wait_for_function("() => document.querySelector('#discussConnection').innerText.startsWith('Live')")

    header_status = page.evaluate("""() => {
        const header = document.querySelector('.discuss-header');
        const headerBox = header.getBoundingClientRect();
        const closeBtn = document.getElementById('discussClose');
        const closeBox = closeBtn.getBoundingClientRect();
        const newConv = document.getElementById('discussNewConversation');
        const newConvBox = newConv.getBoundingClientRect();
        const tabs = document.querySelector('.utility-tabs');
        const tabsBox = tabs.getBoundingClientRect();
        return {
            headerWidth: headerBox.width,
            closeInside: closeBox.right <= headerBox.right + 1 && closeBox.left >= headerBox.left,
            newConvInside: newConvBox.right <= headerBox.right + 1 && newConvBox.left >= headerBox.left,
            tabsInside: tabsBox.left >= headerBox.left && tabsBox.right <= headerBox.right,
            tabsScrollWidth: tabs.scrollWidth,
            tabsClientWidth: tabs.clientWidth,
        };
    }""")
    assert header_status["closeInside"], f"Close button overflowed header: {header_status}"
    assert header_status["newConvInside"], f"New conversation button overflowed header: {header_status}"

    # Each tab has a clear, human-readable tooltip and calm highlight styling.
    tab_tooltips = page.evaluate("""() => {
        return Array.from(document.querySelectorAll('.utility-tab')).map(el => ({
            id: el.id,
            text: el.textContent.trim(),
            title: el.getAttribute('title') || '',
            dataTip: el.getAttribute('data-tip') || '',
        }));
    }""")
    assert len(tab_tooltips) == 7
    assert [t["text"] for t in tab_tooltips] == ["Analysis", "History", "Beats", "Codex", "Claude", "Agy", "Group"]
    for tab in tab_tooltips:
        assert len(tab["title"]) > 10, f"Tab {tab['id']} missing descriptive title: {tab}"
        assert tab["title"] == tab["dataTip"]

    # Beats tab does not show an attention/stale dot when out of sync.
    beats_dot = page.evaluate("""() => {
        if (typeof _beatMapStale !== 'undefined') _beatMapStale = true;
        if (typeof syncStaleIndicator === 'function') syncStaleIndicator();
        const tab = document.getElementById('utilityTabBeats');
        const afterDisplay = tab ? window.getComputedStyle(tab, '::after').display : '';
        return {
            hasAttentionClass: tab ? tab.classList.contains('utility-tab-attention') : false,
            afterDisplay: afterDisplay,
        };
    }""")
    assert beats_dot["hasAttentionClass"] is False
    assert beats_dot["afterDisplay"] == "none"

    # Even at narrow panel widths, the controls stay inside the header boundaries.
    for test_width in ("380px", "340px"):
        page.evaluate(f"w => document.documentElement.style.setProperty('--utility-dock-w', w)", test_width)
        page.wait_for_timeout(60)
        narrow_status = page.evaluate("""() => {
            const header = document.querySelector('.discuss-header');
            const headerBox = header.getBoundingClientRect();
            const closeBtn = document.getElementById('discussClose');
            const closeBox = closeBtn.getBoundingClientRect();
            const newConv = document.getElementById('discussNewConversation');
            const newConvBox = newConv.getBoundingClientRect();
            return {
                closeInside: closeBox.right <= headerBox.right + 1 && closeBox.left >= headerBox.left,
                newConvInside: newConvBox.right <= headerBox.right + 1 && newConvBox.left >= headerBox.left,
            };
        }""")
        assert narrow_status["closeInside"], f"Close button overflowed at {test_width}: {narrow_status}"
        assert narrow_status["newConvInside"], f"New conv button overflowed at {test_width}: {narrow_status}"


def test_the_dashboard_toolbar_never_overflows_its_container(
    page: Page, shared_server: ProseviewServer
):
    """The stacking breakpoints key off the viewport, but the space this row
    has is the viewport minus the sidebar minus the dock. Wrapping is driven by
    the real width, so the theme toggle stays inside the body at every size."""
    open_dashboard(page, shared_server)

    for width, height in ((1600, 900), (1280, 900), (1100, 900), (1000, 900)):
        page.set_viewport_size({"width": width, "height": height})
        page.wait_for_timeout(120)
        overflow = page.evaluate("""() => {
            const body = document.body;
            const limit = body.getBoundingClientRect().right
                - parseFloat(getComputedStyle(body).paddingRight);
            // The last control in the header: Settings.
            const toggle = document.getElementById('settingsOpenBtn');
            return {
                over: Math.round(toggle.getBoundingClientRect().right - limit),
                pageScroll: document.documentElement.scrollWidth
                    - document.documentElement.clientWidth,
            };
        }""")
        assert overflow["over"] <= 1, f"header overflows at {width}px: {overflow}"
        assert overflow["pageScroll"] <= 1, f"page scrolls sideways at {width}px: {overflow}"


def test_frontmatter_shows_the_story_fields_when_present(page: Page, shared_server: ProseviewServer):
    """A scene's storyline and day show directly in its frontmatter block."""
    rel, thread, day = STORY_SCENES[0]
    open_scene(page, shared_server, rel.split("manuscript/")[-1] if "manuscript/" in rel else rel)

    fm_text = page.locator("#sceneFrontmatter .fm-block").inner_text().lower()
    assert thread in fm_text
    assert str(day) in fm_text
    assert page.evaluate("() => storyModel.thread_field") in fm_text
    assert page.evaluate("() => storyModel.day_field") in fm_text


def test_frontmatter_character_links_and_todo_checkboxes_work_in_place(
    page: Page, server: ProseviewServer
):
    """Character names in frontmatter open their bio with mention tooltips, and
    frontmatter TODO list items can be checked off directly from the YAML block."""
    scene = server.scene_path()
    scene.write_text(
        scene.read_text(encoding="utf-8").replace(
            "---\n\n",
            "todos:\n  - Tighten the ledger count\n---\n\n",
            1,
        ),
        encoding="utf-8",
    )
    server.restart()

    open_scene(page, server, SCENE_REL)

    # Character names in frontmatter are clickable and carry mention counts.
    char_btn = page.locator("#sceneFrontmatter .fm-char-link", has_text="Rena").first
    assert char_btn.is_visible()
    assert "Mentions:" in (char_btn.get_attribute("title") or "")
    char_btn.click()
    page.locator(".bio-card").wait_for(state="visible")
    page.get_by_role("button", name="Back to scene").click()
    page.locator("#sceneFrontmatter .fm-block").wait_for(state="visible")

    # Checking a frontmatter TODO deletes it from disk and the block.
    todo_cb = page.locator("#sceneFrontmatter .fm-todo-cb").first
    assert todo_cb.is_visible()
    todo_cb.check()
    page.wait_for_function(
        "() => document.querySelectorAll('#sceneFrontmatter .fm-todo-cb').length === 0",
        timeout=10_000,
    )
    assert "Tighten the ledger count" not in scene.read_text(encoding="utf-8")


def test_scene_frontmatter_omits_suggested_files_and_notes_open_from_sidebar(
    page: Page, server: ProseviewServer
):
    """Matching notes remain normal files without an automatic scene footer."""
    (server.root / "plans" / "opening-ledger-notes.md").write_text(
        "# Opening Ledger Notes\n\nOpening Ledger notes for the first scene.\n",
        encoding="utf-8",
    )
    server.restart()

    open_scene(page, server, SCENE_REL)
    assert page.locator("#sceneFrontmatter .fm-related").count() == 0
    toggle = page.locator("#sceneFrontmatter .fm-toggle")
    if toggle.get_attribute("aria-expanded") == "false":
        toggle.click()
    assert page.locator("#sceneFrontmatter .fm-block").is_visible()
    toggle.click()
    assert page.locator("#sceneFrontmatter .fm-block").is_hidden()
    toggle.click()
    assert page.locator("#sceneFrontmatter .fm-block").is_visible()

    page.locator('#sidebarTree .dir-toggle[data-path="plans"]').click()
    page.locator('#sidebarTree .file-link[data-path="plans/opening-ledger-notes.md"]').click()
    page.wait_for_selector("#file-preview-panel", state="visible")
    expect(page.locator("#filePreviewBody")).to_contain_text("Opening Ledger notes for the first scene.")


def test_add_frontmatter_button_writes_the_block_and_fills_in(
    page: Page, server: ProseviewServer
):
    """A scene without frontmatter offers '+ Add frontmatter' in place, writes
    the starter block to disk, and renders the highlighted frontmatter."""
    scene = server.root / "manuscript" / BARE_SCENE_REL
    assert not scene.read_text(encoding="utf-8").startswith("---")

    open_scene(page, server, BARE_SCENE_REL)
    page.click("#sceneFrontmatter .fm-add-scaffold")

    page.wait_for_function(
        "() => !document.querySelector('#sceneFrontmatter .fm-add-scaffold') "
        "&& !!document.querySelector('#sceneFrontmatter .fm-block')",
        timeout=10_000,
    )

    written = scene.read_text(encoding="utf-8")
    assert written.startswith("---\n")
    assert "goal:\n" in written and "characters:\n" in written
    # Keys only: nothing was guessed on the writer's behalf.
    assert "goal: " not in written


def test_add_frontmatter_button_is_absent_when_a_scene_already_has_one(
    page: Page, shared_server: ProseviewServer
):
    """Nothing to offer, so nothing is offered."""
    open_scene(page, shared_server, SCENE_REL)
    assert page.locator("#sceneFrontmatter .fm-add-scaffold").count() == 0


def test_legacy_scene_dock_tab_preference_falls_back_to_analysis(
    page: Page, shared_server: ProseviewServer
):
    """Stored 'scene' or 'details' dock preferences land on Analysis."""
    open_scene(page, shared_server)
    page.evaluate("() => localStorage.setItem('proseview-scene-panel-tab', 'scene')")
    page.evaluate("() => toggleScenePanel(null)")
    page.wait_for_selector("#sceneAnalysisPane:not([hidden])")
    assert page.get_attribute("#utilityTabAnalysis", "aria-selected") == "true"


def test_timeline_names_a_bare_chapter_number(page: Page, shared_server: ProseviewServer):
    """A frontmatter `chapter: 2` renders as "Chapter 2", while a value that
    already names itself is left alone."""
    open_dashboard(page, shared_server)
    page.click('#activityBar [data-tab="timeline"]')
    page.wait_for_selector("#tab-timeline.active")

    labels = page.evaluate(
        "() => ['2', 2, 'ch00-prolog', 'Chapter 3', ''].map(v => _storyChapterLabel(v))")

    assert labels == ["Chapter 2", "Chapter 2", "ch00-prolog", "Chapter 3", ""]

def test_scroll_position_preserved_on_save(page: Page, server: ProseviewServer):
    # Use the standard scene, we'll force it to be scrollable
    open_scene(page, server, SCENE_REL)
    enter_edit_mode(page)
    
    # Wait for editor to render fully
    page.wait_for_selector(".ProseMirror")
    page.wait_for_timeout(500)
    
    # Force the container to be tall enough to scroll
    page.evaluate("document.querySelector('#sceneModal .modal-content').style.paddingBottom = '3000px'")
    
    # Scroll down to ensure we are not at the top
    page.mouse.wheel(0, 500)
    page.wait_for_timeout(200)
    
    # Verify we scrolled
    scroll_before = page.evaluate("document.querySelector('#sceneModal .modal-content').scrollTop")
    assert scroll_before > 0, "Failed to scroll"
    
    # Keep the same passage in place across editing/reading chrome changes.
    # The numeric scrollTop can legitimately change when frontmatter shrinks.
    passage = page.locator('#sceneProseHost .ProseMirror > p').first
    passage_y = passage.bounding_box()['y']
    page.evaluate("_pmView.dispatch(_pmView.state.tr.insertText(' test', _pmView.state.doc.content.size - 1))")
    with page.expect_response("**/save-scene*"):
        save_scene(page)
        
    # Wait for save state to settle
    page.wait_for_timeout(1000)
    
    # Verify scroll is preserved
    scroll_after = page.evaluate("document.querySelector('#sceneModal .modal-content').scrollTop")
    
    assert abs(passage.bounding_box()['y'] - passage_y) <= 1, f"Passage moved after saving; scrollTop was {scroll_before}, now {scroll_after}"
    assert ' test' in server.scene_path().read_text()
@pytest.mark.e2e_browser
def test_external_change_highlight(page: Page, server: ProseviewServer):
    open_scene(page, server, SCENE_REL)
    
    # Wait for the scene to load
    page.wait_for_selector(".ProseMirror")
    
    # Give the app a moment to settle
    page.wait_for_timeout(500)
    
    # Get the file path
    abs_path = server.scene_path(SCENE_REL)
    
    # Read the file
    content = abs_path.read_text()
        
    # Append a new paragraph externally
    abs_path.write_text(content + "\n\nThis is a brand new externally added paragraph.")
        
    # Wait for the frontend to reload the file via SSE
    # The new paragraph should get the highlight class
    page.wait_for_selector(".ProseMirror > p.external-change-highlight")
    
    highlighted_paras = page.locator(".ProseMirror > p.external-change-highlight").all()
    assert len(highlighted_paras) > 0, "No paragraphs were highlighted"
    
    # Verify the highlighted paragraph contains our text
    text = highlighted_paras[-1].inner_text()
    assert "brand new externally added paragraph" in text, f"Text was: {text}"

@pytest.mark.parametrize("failure", ["network", "503"])
@pytest.mark.allow_http_errors("/scene-data")
def test_external_scene_change_recovers_after_one_failed_refresh(page: Page, server: ProseviewServer, failure: str):
    open_scene(page, server)
    page.wait_for_function("() => !_refreshInFlight")
    attempts = 0
    navigations: list[str] = []
    page.on("framenavigated", lambda frame: navigations.append(frame.url) if frame == page.main_frame else None)

    def fail_first_refresh(route):
        nonlocal attempts
        attempts += 1
        if attempts > 1:
            route.continue_()
        elif failure == "network":
            route.abort("failed")
        else:
            route.fulfill(status=503, content_type="application/json", body='{"error": "temporarily unavailable"}')

    page.route("**/scene-data?*", fail_first_refresh)
    path = server.scene_path()
    before = path.read_text(encoding="utf-8")
    path.write_text(before.replace("cold coffee", "burnt toast"), encoding="utf-8")

    page.wait_for_function(
        "() => document.querySelector('#sceneProseHost .ProseMirror').innerText.includes('burnt toast')",
        timeout=15_000,
    )
    assert attempts >= 2, "the failed refresh was never retried"
    assert navigations == [], "recovering a refresh must not reload the page"


def test_editor_list_and_quote_formatting(page: Page, server: ProseviewServer):
    open_scene(page, server)
    enter_edit_mode(page)
    text = "The loft smelled of cold coffee"

    select_prose(page, text)
    page.locator("#selectionPillBar").get_by_role("button", name="Bullet List", exact=True).click()
    page.wait_for_selector(".ProseMirror ul li")
    assert page.locator(".ProseMirror ul li").count() > 0, "Bullet list was not created"
    
    select_prose(page, text)
    page.locator("#selectionPillBar").get_by_role("button", name="Numbered List", exact=True).click()
    page.wait_for_selector(".ProseMirror ol li")
    assert page.locator(".ProseMirror ol li").count() > 0, "Ordered list was not created"
    
    select_prose(page, text)
    page.locator("#selectionPillBar").get_by_role("button", name="Quote", exact=True).click()
    page.wait_for_selector(".ProseMirror blockquote")
    assert page.locator(".ProseMirror blockquote").count() > 0, "Blockquote was not created"

def test_switching_a_list_type_keeps_every_item(page: Page, server: ProseviewServer):
    """Numbered List on a bullet list renumbers it; it does not nest or fail.

    Switching was done by lifting the items out and wrapping them again. With
    a selection over two items the wrap threw inside ProseMirror and the list
    stayed bulleted -- the same thing the formatting test hit whenever its
    caret landed at a paragraph's edge.
    """
    open_scene(page, server)
    enter_edit_mode(page)
    page.evaluate(
        """() => {
            const state = _pmView.state, starts = [];
            state.doc.forEach((node, offset) => starts.push(offset));
            // From inside the fourth block into the start of the fifth.
            const selection = window._PM.TextSelection.create(state.doc, starts[3] + 3, starts[4] + 1);
            _pmView.dispatch(state.tr.setSelection(selection));
            _pmView.focus();
            // The selection toolbar opens when the writer finishes selecting.
            document.getElementById('modalBody').dispatchEvent(new MouseEvent('mouseup', {bubbles: true}));
        }"""
    )

    page.click("button[aria-label='Bullet List']")
    page.wait_for_selector(".ProseMirror ul > li + li")
    page.click("button[aria-label='Numbered List']")
    page.wait_for_selector(".ProseMirror ol > li + li")
    assert page.locator(".ProseMirror ol > li").count() == 2
    assert page.locator(".ProseMirror ul").count() == 0
    assert page.locator(".ProseMirror ol ol, .ProseMirror li > ul").count() == 0

    page.click("button[aria-label='Bullet List']")
    page.wait_for_selector(".ProseMirror ul > li + li")
    assert page.locator(".ProseMirror ul > li").count() == 2
    assert page.locator(".ProseMirror ol").count() == 0


def test_editor_list_enter_splits_item(page: Page, server: ProseviewServer):
    open_scene(page, server)
    enter_edit_mode(page)
    _caret_at_end_of(page, "The loft smelled of cold coffee")
    page.keyboard.press("Enter")
    page.keyboard.type("List item 1")
    select_prose(page, "List item 1")
    page.locator("#selectionPillBar").get_by_role("button", name="Bullet List", exact=True).click()
    page.wait_for_selector(".ProseMirror ul li")
    
    # Put the editor caret at the item's end before splitting it.
    _caret_at_end_of(page, "List item 1")
    page.keyboard.press("Enter")
    page.keyboard.type("List item 2")
    
    # Verify there are two list items
    page.wait_for_function("() => document.querySelectorAll('.ProseMirror ul li').length === 2")
    list_items = page.locator(".ProseMirror ul li").all_inner_texts()
    assert list_items == ["List item 1", "List item 2"]

def test_discuss_panel_state_preserved_on_reload(page: Page, server: ProseviewServer):
    open_scene(page, server, SCENE_REL)
    
    # Open the discuss panel
    page.locator("#sceneModal .scene-toolbar-button.discuss-open-btn").click()
    page.locator("#utilityTabCodex").click()
    page.wait_for_selector("#discussPanel:not([hidden])")
    
    # Reload the page
    page.reload()
    
    # Verify the discuss panel opens automatically
    page.wait_for_selector("#discussPanel:not([hidden])")
    
    # Close the panel
    page.locator(".discuss-close").click()
    page.wait_for_selector("#discussPanel", state="hidden")
    
    # Reload the page
    page.reload()
    
    # Verify it stays closed
    page.wait_for_selector("#discussPanel", state="hidden")
    page.wait_for_timeout(500) # Give it some time to ensure it doesn't pop open
    assert page.locator("#discussPanel").is_hidden(), "Discuss panel should remain closed after reload"


def test_discuss_selection_shortcuts_p_and_a_include_selected_passage_in_prompt(
    page: Page, server: ProseviewServer
):
    open_scene(page, server)

    # Select text in the scene and press 'p' for Polish
    select_prose(page, "She had used the same four digits since spring.")
    page.keyboard.press("p")

    # Verify discuss opens and user message includes 'Polish this' and quoted passage once with line range
    page.wait_for_selector("#discussPanel", state="visible")
    page.wait_for_selector(".discuss-message.user")
    page.wait_for_function(
        "() => document.querySelector('.discuss-message.user') && /Selected passage/.test(document.querySelector('.discuss-message.user').innerText)"
    )
    first_msg = page.locator(".discuss-message.user").first
    msg_text = first_msg.inner_text()
    assert "Polish this" in msg_text
    assert msg_text.count("Selected passage") == 1
    assert re.search(r"Selected passage \(lines? \d+(?:–\d+)?\):", msg_text)
    assert "She had used the same four digits since spring." in msg_text

    # Select another passage in the scene and press 'a' for Ask
    page.locator("#sceneProseHost").click()
    select_prose(page, "The loft smelled of cold coffee")
    page.keyboard.press("a")

    # Verify input has focus and type question
    page.wait_for_function("() => chatInputHasFocus(document.getElementById('discussInput'))")
    page.fill("#discussInput", "Explain the subtext here")
    page.press("#discussInput", "Enter")

    # Verify second user message in Discuss includes typed question and quoted passage once with line range
    page.wait_for_function(
        "() => document.querySelectorAll('.discuss-message.user').length >= 2 && /Selected passage/.test(document.querySelectorAll('.discuss-message.user')[1].innerText)"
    )
    second_msg = page.locator(".discuss-message.user").nth(1)
    second_text = second_msg.inner_text()
    assert "Explain the subtext here" in second_text
    assert second_text.count("Selected passage") == 1
    assert re.search(r"Selected passage \(lines? \d+(?:–\d+)?\):", second_text)
    assert "The loft smelled of cold coffee" in second_text

    # After asking, the selection chip disappears so the next message does not re-send it.
    page.wait_for_selector("#discussSelectionChip", state="hidden")
    page.fill("#discussInput", "What happens next?")
    page.press("#discussInput", "Enter")
    page.wait_for_function("() => document.querySelectorAll('.discuss-message.user').length >= 3")
    third_text = page.locator(".discuss-message.user").nth(2).inner_text()
    assert "What happens next?" in third_text
    assert "Selected passage" not in third_text
    assert "The loft smelled of cold coffee" not in third_text


OPENED_SENTENCE = "She had used the same four digits since spring."
CHANGED_SENTENCE = "She had changed the four digits at the start of spring."
OPENED_SECOND = "Yesterday was also not today."
CHANGED_SECOND = "Yesterday was a different country."


def _review_card(page: Page, prompt: str = "SELECT_FILE_CHANGE"):
    """Let the agent edit the scene, then return the review its turn puts up."""
    page.evaluate("openDiscuss(document.querySelector('#utilityTabCodex'))")
    page.wait_for_selector("#discussPanel", state="visible")
    page.wait_for_function("() => document.querySelector('#discussConnection').innerText.startsWith('Live')")
    page.fill("#discussInput", prompt)
    page.locator("#discussSend").click()
    card = page.locator(".discuss-review")
    card.wait_for(state="visible")
    return card


def _expand(page: Page, card):
    """Open the card's changes in the expanded view and return its tick boxes."""
    card.get_by_role("button", name="Expand view").click()
    page.wait_for_selector("#diffModalOverlay", state="visible")
    page.wait_for_selector("#diffModalContent .discuss-review-choice")
    return page.locator("#diffModalContent .discuss-review-choice input")


def _close_expanded(page: Page) -> None:
    page.get_by_role("button", name="Close diff viewer").click()
    page.wait_for_selector("#diffModalOverlay", state="hidden")


def _untick(page: Page, card, *indexes: int) -> None:
    boxes = _expand(page, card)
    for index in indexes:
        boxes.nth(index).uncheck()
    _close_expanded(page)


def test_the_turn_offers_what_it_changed_with_everything_kept(page: Page, server: ProseviewServer) -> None:
    """The agent's edit is already in the file; the card says so in one line.

    Nothing was gated on the way in, so the default has to be that the work
    stands. The writer is deciding what to take back, not what to allow.
    """
    scene = server.root / "manuscript" / "ch01" / "01-opening.md"
    open_scene(page, server)
    card = _review_card(page)

    assert card.locator(".discuss-review-path").inner_text() == "manuscript/ch01/01-opening.md"
    assert "changed this file · 2 changes · saved" in card.locator(".discuss-review-count").inner_text()
    assert card.get_by_role("button", name="Looks good").is_visible()
    applied = scene.read_text(encoding="utf-8")
    assert CHANGED_SENTENCE in applied and CHANGED_SECOND in applied

    boxes = _expand(page, card)
    assert boxes.count() == 2
    for index in range(2):
        assert boxes.nth(index).is_checked()
    assert CHANGED_SENTENCE in page.locator("#diffModalContent").inner_text()


@pytest.mark.parametrize("action", ["Looks good", "Undo all", "Undo 2 changes"])
def test_multiple_files_share_one_review_and_apply_all_choices(
    page: Page, server: ProseviewServer, tmp_path: Path, action: str
) -> None:
    open_scene(page, server)
    page.evaluate("openDiscuss(document.querySelector('#utilityTabCodex'))")
    page.wait_for_function("() => document.querySelector('#discussConnection').innerText.startsWith('Live')")
    page.fill("#discussInput", "SELECT_FILE_CHANGE CHAIN_FILE_CHANGE MULTI_FILE_CHANGE")
    page.locator("#discussSend").click()
    card = page.locator(".discuss-review")
    expect(card.locator(".discuss-review-file")).to_have_count(2)
    wait_for_discuss_idle(page)
    assert card.count() == 1
    assert "2 files · 3 changes · saved" in card.locator(".discuss-review-count").inner_text()
    assert card.locator(".discuss-review-actions").count() == 1
    assert card.get_by_role("button", name="Looks good", exact=True).count() == 1
    if action == "Looks good":
        page.locator("#discussPanel").screenshot(path=str(tmp_path / "combined-review.png"))
    if action == "Undo 2 changes":
        for index in range(2):
            row = card.locator(".discuss-review-file").nth(index)
            _expand(page, row).last.uncheck()
            _close_expanded(page)
        # Redrawing the log must preserve choices in both files, even when
        # their block ids overlap.
        page.evaluate("renderDiscussSnapshot()")
        assert "Undoing 2 of 3" in card.locator(".discuss-review-count").inner_text()
    card.get_by_role("button", name=action, exact=True).click()
    expect(card).to_have_count(0)
    first = (server.root / "manuscript" / SCENE_REL).read_text()
    second = (server.root / "manuscript/ch01/02-walk.md").read_text()
    assert (CHANGED_SENTENCE in first) == (action != "Undo all")
    assert (CHANGED_SECOND in first) == (action == "Looks good")
    assert ("A new ending for the walk." in second) == (action == "Looks good")


def test_combined_review_stays_disabled_during_redraws(page: Page, server: ProseviewServer) -> None:
    open_scene(page, server)
    card = _review_card(page)
    wait_for_discuss_idle(page)
    page.evaluate("""() => {
        const api = discussApi;
        window.reviewApplyRequests = 0;
        discussApi = function(path, body) {
            if (!path.endsWith('/changes/apply')) return api(path, body);
            window.reviewApplyRequests++;
            return new Promise(resolve => { window.releaseReviewApply = () => resolve(api(path, body)); });
        };
    }""")
    card.get_by_role("button", name="Looks good", exact=True).click()
    page.evaluate("renderDiscussSnapshot()")
    assert card.get_by_role("button").evaluate_all("buttons => buttons.every(button => button.disabled)")
    page.evaluate("applyDiscussReview(_discussReview, false)")
    assert page.evaluate("window.reviewApplyRequests") == 1
    page.evaluate("window.releaseReviewApply()")
    expect(card).to_have_count(0)


def test_looks_good_is_compact_and_quieter_than_send(page: Page, server: ProseviewServer) -> None:
    open_scene(page, server)
    card = _review_card(page)
    looks_good = card.get_by_role("button", name="Looks good", exact=True)
    sizes = looks_good.evaluate("""button => {
        const send = document.getElementById('discussSend');
        const style = getComputedStyle(button);
        return {height: button.getBoundingClientRect().height,
            sendHeight: send.getBoundingClientRect().height,
            font: parseFloat(style.fontSize), sendFont: parseFloat(getComputedStyle(send).fontSize),
            background: style.backgroundColor, sendBackground: getComputedStyle(send).backgroundColor,
            color: style.color};
    }""")
    assert sizes["height"] <= sizes["sendHeight"] + 2
    assert sizes["font"] <= sizes["sendFont"]
    assert sizes["background"] != sizes["sendBackground"]
    assert sizes["color"] != "rgb(255, 255, 255)"


def test_the_card_stays_compact_with_the_diff_in_expand_view(page: Page, server: ProseviewServer) -> None:
    """A long edit should not fill the chat, and nothing floats over the log."""
    open_scene(page, server)
    card = _review_card(page)

    assert card.locator(".discuss-review-block").count() == 0
    assert card.locator("table").count() == 0
    assert card.get_by_role("button", name="Expand view").is_visible()
    assert page.evaluate(
        "() => [...document.querySelectorAll('.discuss-review, .discuss-review *')]"
        ".every(el => getComputedStyle(el).position !== 'sticky')"
    )


def test_the_card_wraps_instead_of_squeezing_in_a_narrow_panel(page: Page, server: ProseviewServer) -> None:
    """At the panel's narrowest the path and hint keep a readable width."""
    open_scene(page, server)
    card = _review_card(page)
    page.evaluate("document.documentElement.style.setProperty('--utility-dock-w', '340px')")

    # Closing turn events can redraw the card after it first becomes visible.
    # Measure the current card atomically and wait for that layout to settle.
    page.wait_for_function("""() => {
        const card = document.querySelector('.discuss-review');
        return card && ['.discuss-review-path', '.discuss-review-hint'].every(selector => {
            const node = card.querySelector(selector);
            return node && node.getBoundingClientRect().width > 150;
        });
    }""")


def test_unticking_one_change_puts_that_line_back_and_leaves_the_other(
    page: Page, server: ProseviewServer
) -> None:
    """The whole point: keep one edit, take the other one out."""
    scene = server.root / "manuscript" / "ch01" / "01-opening.md"
    open_scene(page, server)
    card = _review_card(page)

    _untick(page, card, 1)
    assert "Undoing 1 of 2" in card.locator(".discuss-review-count").inner_text()
    card.get_by_role("button", name="Undo 1 change").click()

    page.wait_for_function(
        "() => document.querySelector('#discussAnnouncement').innerText.includes('Undid 1 of 2')"
    )
    text = scene.read_text(encoding="utf-8")
    assert CHANGED_SENTENCE in text, "the edit that was kept should still stand"
    assert OPENED_SECOND in text, "the edit that was unticked should be back to the original"
    assert CHANGED_SECOND not in text


@pytest.mark.parametrize("shared_hunk, edits_in_split", [
    (False, False), (True, False), (False, True),
], ids=["separate-hunks", "shared-hunk", "word-edit-in-split"])
def test_reviewing_a_paragraph_split_uses_the_existing_undo_hunks(page, server, shared_hunk, edits_in_split):
    path = server.scene_path()
    original = path.read_text()
    open_scene(page, server)
    prompt = "SELECT_FILE_CHANGE SPLIT_FIRST_PARAGRAPH"
    if shared_hunk:
        prompt += " EDIT_NEXT_PARAGRAPH"
    if edits_in_split:
        prompt += " EDIT_SPLIT_PARAGRAPH"
    card = _review_card(page, prompt)
    split_sentence = OPENED_SENTENCE.replace("four digits", "six digits") if edits_in_split else OPENED_SENTENCE
    assert f"\n\n{split_sentence}" in path.read_text()

    boxes = _expand(page, card)
    content = page.locator("#diffModalContent")
    split = content.locator(".pd-change:has(.pd-break)")
    expect(split.locator(".pd-break")).to_have_text("Paragraph break added")
    if edits_in_split:
        expect(split.locator("del")).to_have_text("four")
        expect(split.locator("ins")).to_have_text("six")
    else:
        expect(split.locator("ins, del")).to_have_count(0)
    expect(boxes).to_have_count(2)
    if shared_hunk:
        boxes.last.uncheck()
        expect(boxes.first).to_have_js_property("indeterminate", True)
        boxes.first.check()
        expect(boxes.last).to_be_checked()
    boxes.first.uncheck()
    expect(boxes.last).to_be_checked(checked=not shared_hunk)

    page.locator("#diffRaw").check()
    raw_boxes = content.locator(".discuss-review-block input")
    expect(raw_boxes).to_have_count(2)
    expect(raw_boxes.first).not_to_be_checked()
    expect(raw_boxes.last).to_be_checked(checked=not shared_hunk)
    _close_expanded(page)
    card.get_by_role("button", name="Undo all" if shared_hunk else "Undo 1 change", exact=True).click()
    expect(card).to_have_count(0)
    assert path.read_text() == (original if shared_hunk else original.replace(OPENED_SECOND, CHANGED_SECOND))


def test_a_reviewed_file_stops_offering_the_changes_already_settled(
    page: Page, server: ProseviewServer
) -> None:
    """What the writer kept becomes the baseline, so it is not asked twice."""
    open_scene(page, server)
    card = _review_card(page)

    _untick(page, card, 1)
    card.get_by_role("button", name="Undo 1 change").click()
    page.wait_for_function("() => !document.querySelector('.discuss-review')")


def test_looks_good_puts_the_card_away_and_keeps_the_edits(page: Page, server: ProseviewServer) -> None:
    scene = server.root / "manuscript" / "ch01" / "01-opening.md"
    open_scene(page, server)
    card = _review_card(page)

    card.get_by_role("button", name="Looks good").click()
    page.wait_for_function("() => !document.querySelector('.discuss-review')")
    assert CHANGED_SECOND in scene.read_text(encoding="utf-8")


def test_unticking_everything_puts_the_whole_edit_back(page: Page, server: ProseviewServer) -> None:
    scene = server.root / "manuscript" / "ch01" / "01-opening.md"
    open_scene(page, server)
    card = _review_card(page)

    _untick(page, card, 0, 1)
    assert card.locator(".discuss-review-actions .discuss-primary").inner_text() == "Undo all"
    card.locator(".discuss-review-actions .discuss-primary").click()

    page.wait_for_function("() => !document.querySelector('.discuss-review')")
    text = scene.read_text(encoding="utf-8")
    assert OPENED_SENTENCE in text and OPENED_SECOND in text
    assert CHANGED_SENTENCE not in text and CHANGED_SECOND not in text


def test_a_new_conversation_leaves_the_edits_and_drops_their_review(page: Page, server: ProseviewServer) -> None:
    scene = server.root / "manuscript" / "ch01" / "01-opening.md"
    open_scene(page, server)
    _review_card(page)
    wait_for_discuss_idle(page)

    # Deliver a review refresh after the reset has already cleared the card.
    page.evaluate("""() => {
        const api = discussApi;
        let hold = true;
        discussApi = function(path, body) {
            const result = api(path, body);
            if (hold && path.endsWith('/changes')) {
                hold = false;
                return result.then(data => new Promise(resolve => {
                    window.releaseOldReview = () => resolve(data);
                }));
            }
            return result;
        };
        refreshDiscussReview();
    }""")
    page.wait_for_function("() => typeof window.releaseOldReview === 'function'")
    page.click("#discussNewConversation")
    page.click("#discussNewConversationConfirm")
    page.wait_for_selector("#discussNewConversationDialog", state="hidden")
    page.evaluate("async () => { window.releaseOldReview(); await new Promise(requestAnimationFrame); }")
    page.wait_for_function("() => !document.querySelector('.discuss-review')")
    # Leaving the conversation keeps what it did.
    assert CHANGED_SENTENCE in scene.read_text(encoding="utf-8")
    page.evaluate("refreshDiscussReview()")
    page.wait_for_timeout(400)
    assert page.locator(".discuss-review").count() == 0


def test_the_next_question_keeps_the_edits_and_clears_their_review(
    page: Page, server: ProseviewServer
) -> None:
    """The edits are already saved, so asking on accepts them; no click needed."""
    scene = server.root / "manuscript" / "ch01" / "01-opening.md"
    open_scene(page, server)
    _review_card(page)
    wait_for_discuss_idle(page)

    page.fill("#discussInput", "Thanks, carry on.")
    page.locator("#discussSend").click()
    page.wait_for_function("() => !document.querySelector('.discuss-review')")
    wait_for_discuss_idle(page)
    assert page.locator(".discuss-review").count() == 0
    text = scene.read_text(encoding="utf-8")
    assert CHANGED_SENTENCE in text and CHANGED_SECOND in text


def test_an_edit_to_the_selected_file_drops_the_stale_selection(page: Page, server: ProseviewServer) -> None:
    """Ask or Polish rewrites the passage; the chip must not ride into the next question."""
    open_scene(page, server)
    assert select_prose(page, "ledger") == "ledger"
    card = _review_card(page)
    assert card.is_visible()
    page.wait_for_selector("#discussSelectionChip", state="hidden")
    wait_for_discuss_idle(page)
    assert page.locator("#discussSelectionChip").is_hidden()


def test_a_plain_question_clears_the_selection_after_send(page: Page, server: ProseviewServer) -> None:
    """Sending a question consumes the selection chip so follow-ups do not re-send it."""
    open_scene(page, server)
    assert select_prose(page, "ledger") == "ledger"
    page.evaluate("openDiscuss(document.querySelector('#utilityTabCodex'))")
    page.wait_for_selector("#discussPanel", state="visible")
    page.wait_for_function("() => document.querySelector('#discussConnection').innerText.startsWith('Live')")
    assert "Selection · 1 words" in page.locator("#discussSelectionChip").inner_text()
    page.fill("#discussInput", "Explain this scene")
    page.locator("#discussSend").click()
    page.wait_for_selector("#discussSelectionChip", state="hidden")
    page.wait_for_function("() => document.querySelector('#discussPanel').innerText.includes('Answered in')")
    wait_for_discuss_idle(page)
    assert page.locator("#discussSelectionChip").is_hidden()


def test_undo_all_puts_the_whole_edit_back_without_unticking(page: Page, server: ProseviewServer) -> None:
    scene = server.root / "manuscript" / "ch01" / "01-opening.md"
    open_scene(page, server)
    card = _review_card(page)

    card.get_by_role("button", name="Undo all").click()

    page.wait_for_function("() => !document.querySelector('.discuss-review')")
    text = scene.read_text(encoding="utf-8")
    assert OPENED_SENTENCE in text and CHANGED_SENTENCE not in text


def test_an_unticked_change_stays_readable_and_is_marked_as_going_back(
    page: Page, server: ProseviewServer
) -> None:
    """Turned down is not hidden: you can still read what you are putting back."""
    open_scene(page, server)
    card = _review_card(page)

    _expand(page, card).nth(1).uncheck()
    block = page.locator("#diffModalContent [data-review-blocks]").nth(1)
    assert "discuss-review-block-off" in (block.get_attribute("class") or "")
    assert block.locator(".discuss-review-state").inner_text() == "Will be undone"
    assert CHANGED_SECOND in block.inner_text()


def test_a_file_change_no_longer_stops_to_ask(page: Page, server: ProseviewServer) -> None:
    """An edit is reversible, so it lands and is reviewed after.

    A command is not reversible, so that one still waits for an answer -- the
    distinction the dock is built on.
    """
    open_scene(page, server)
    page.evaluate("openDiscuss(document.querySelector('#utilityTabCodex'))")
    page.wait_for_selector("#discussPanel", state="visible")
    page.wait_for_function("() => document.querySelector('#discussConnection').innerText.startsWith('Live')")

    page.fill("#discussInput", "SELECT_FILE_CHANGE")
    page.locator("#discussSend").click()
    page.wait_for_selector(".discuss-review", state="visible")
    assert page.locator(".discuss-approval[data-approval-id]").count() == 0

    page.fill("#discussInput", "REQUEST_APPROVAL")
    page.press("#discussInput", "Enter")
    page.wait_for_selector(".discuss-approval[data-approval-id]", state="visible")
    assert page.get_by_role("button", name="Decline").count() >= 1


def test_a_choice_survives_the_log_redrawing_underneath_it(page: Page, server: ProseviewServer) -> None:
    """A turn redraws the log constantly; a redraw must not re-tick an edit."""
    scene = server.root / "manuscript" / "ch01" / "01-opening.md"
    open_scene(page, server)
    card = _review_card(page)

    _untick(page, card, 1)
    page.evaluate("scheduleDiscussSnapshot()")
    page.wait_for_timeout(800)
    assert "Undoing 1 of 2" in card.locator(".discuss-review-count").inner_text()

    boxes = _expand(page, card)
    assert boxes.nth(0).is_checked() is True
    assert boxes.nth(1).is_checked() is False, "the redraw re-ticked an edit that was turned down"
    _close_expanded(page)

    page.get_by_role("button", name="Undo 1 change").click()
    page.wait_for_function(
        "() => document.querySelector('#discussAnnouncement').innerText.includes('Undid 1 of 2')"
    )
    text = scene.read_text(encoding="utf-8")
    assert CHANGED_SENTENCE in text and CHANGED_SECOND not in text


def test_a_file_that_moved_while_you_looked_is_refused(page: Page, server: ProseviewServer) -> None:
    """Writing your choice must not silently discard what arrived since."""
    scene = server.root / "manuscript" / "ch01" / "01-opening.md"
    open_scene(page, server)
    card = _review_card(page)

    _untick(page, card, 1)
    scene.write_text(scene.read_text(encoding="utf-8") + "\nA line typed while reading.\n", encoding="utf-8")
    card.get_by_role("button", name="Undo 1 change").click()

    page.wait_for_selector(".discuss-local-error")
    assert "changed since you looked" in page.locator(".discuss-local-error").inner_text()
    assert "A line typed while reading." in scene.read_text(encoding="utf-8")


def test_the_expanded_view_opens_split_and_remembers_the_choice(page: Page, server: ProseviewServer) -> None:
    """A reworded paragraph is easier to judge side by side."""
    open_scene(page, server)
    card = _review_card(page)

    _expand(page, card)
    page.wait_for_selector("#diffModalContent .pd-split")
    page.locator("#diffToggleInline").click()
    page.wait_for_selector("#diffModalContent .pd-inline")
    _close_expanded(page)

    _expand(page, card)
    page.wait_for_selector("#diffModalContent .pd-inline")


def test_escape_closes_discuss_expanded_diff_modal(page: Page, server: ProseviewServer) -> None:
    """Pressing Escape on the expanded diff viewer closes the modal."""
    open_scene(page, server)
    card = _review_card(page)

    _expand(page, card)
    page.wait_for_selector("#diffModalOverlay:not([hidden])")
    page.keyboard.press("Escape")
    page.wait_for_selector("#diffModalOverlay", state="hidden")


def test_escape_on_discuss_diff_modal_does_not_exit_scene_edit_mode(page: Page, server: ProseviewServer) -> None:
    """Escape while the diff modal is open closes the diff without exiting scene edit mode."""
    open_scene(page, server)
    enter_edit_mode(page)
    assert page.evaluate("() => window._pmEditMode === true")

    # Open diff modal
    page.evaluate("openDiscussDiffModal('--- a/scene.md\\n+++ b/scene.md\\n@@ -1 +1 @@\\n-Old sentence.\\n+New sentence.\\n')")
    page.wait_for_selector("#diffModalOverlay:not([hidden])")

    page.keyboard.press("Escape")
    page.wait_for_selector("#diffModalOverlay", state="hidden")

    # Verify still in edit mode, no unsaved dialog popped
    assert page.evaluate("() => window._pmEditMode === true")
    assert page.locator(".unsaved-dialog-overlay").count() == 0


def test_ticks_in_the_expanded_view_are_what_the_card_applies(
    page: Page, server: ProseviewServer
) -> None:
    open_scene(page, server)
    card = _review_card(page)

    boxes = _expand(page, card)
    assert page.locator("#diffModalTitle").inner_text() == "manuscript/ch01/01-opening.md"
    assert boxes.count() == 2
    boxes.nth(1).uncheck()
    _close_expanded(page)

    assert "Undoing 1 of 2" in card.locator(".discuss-review-count").inner_text()
    assert card.get_by_role("button", name="Undo 1 change").is_visible()


def test_wrapping_only_changes_are_badged_shaded_and_toggleable(
    page: Page, server: ProseviewServer
) -> None:
    """Prose view skips wrap-only noise; Raw view keeps formatting badges and hide/show toggle."""
    open_scene(page, server)
    page.evaluate("openDiscuss(document.querySelector('#utilityTabCodex'))")
    page.wait_for_selector("#discussPanel", state="visible")
    page.wait_for_function("() => document.querySelector('#discussConnection').innerText.startsWith('Live')")
    page.fill("#discussInput", "WRAP_FILE_CHANGE")
    page.locator("#discussSend").click()
    card = page.locator(".discuss-review")
    card.wait_for(state="visible")

    assert "1 wrapping only" in card.locator(".discuss-review-wrap-pill").inner_text()

    boxes = _expand(page, card)
    # Prose view hides wrap-only noise and focuses on the real word edit.
    page.wait_for_selector("#diffModalContent .pd")
    assert boxes.count() == 1
    assert page.locator("#diffHideWrapBtn").is_hidden()

    # Switching to Raw view shows both blocks, formatting badges, and the hide toggle.
    page.locator("#diffRaw").check()
    page.wait_for_selector("#diffModalContent .discuss-review-block")
    assert page.locator("#diffModalContent .discuss-review-choice input").count() == 2
    blocks = page.locator("#diffModalContent .discuss-review-block")
    edited_block = blocks.nth(0)
    wrap_block = blocks.nth(1)

    assert "Only darker words changed" in edited_block.locator(".diff-block-badge").inner_text()
    assert [t.strip() for t in edited_block.locator("del.diff-delete").all_inner_texts()] == ["used", "same"]
    assert [t.strip() for t in edited_block.locator("ins.diff-insert").all_inner_texts()] == ["changed"]
    assert "four" not in edited_block.locator("ins.diff-insert, del.diff-delete").all_inner_texts()
    assert edited_block.locator(".diff_wrap_line").count() == 0
    assert edited_block.locator(".diff_sub").count() == 1
    assert edited_block.locator(".diff_add").count() == 3
    assert edited_block.locator("del.diff-delete").first.evaluate(
        "el => getComputedStyle(el).textDecorationLine"
    ) == "none"

    assert "Wrapping / spaces only" in wrap_block.locator(".diff-block-badge").inner_text()
    assert wrap_block.locator(".discuss-review-table").is_visible()
    assert wrap_block.locator(".discuss-review-wrap-bar").count() == 0
    assert wrap_block.locator("del.diff-delete, ins.diff-insert").count() == 0
    assert wrap_block.locator(".diff_sub").count() >= 1
    assert wrap_block.locator(".diff_add").count() >= 1

    hide_btn = page.locator("#diffHideWrapBtn")
    assert hide_btn.is_visible()
    assert "Hide formatting (1)" in hide_btn.inner_text()
    hide_btn.click()
    assert wrap_block.is_hidden()
    assert edited_block.is_visible()
    assert "Show formatting (1)" in hide_btn.inner_text()
    hide_btn.click()
    assert wrap_block.is_visible()
    assert "Hide formatting (1)" in hide_btn.inner_text()


# ── static snapshot ─────────────────────────────────────────────────────────


class _QuietStaticHandler(SimpleHTTPRequestHandler):
    def log_message(self, *args) -> None:  # noqa: D401 - silence per-request logging
        return


def _host_snapshot(repo: Path, www: Path, *, demo: bool) -> Iterator[str]:
    """Snapshot *repo* under a project path, as GitHub Pages hosts it, and serve it."""
    from proseview.snapshot import write_snapshot

    write_snapshot(repo, www / "demo", demo=demo)
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), partial(_QuietStaticHandler, directory=str(www)))
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{httpd.server_address[1]}/demo/"
    finally:
        httpd.shutdown()
        httpd.server_close()


@pytest.fixture
def snapshot_site(shared_repo: Path, tmp_path: Path) -> Iterator[str]:
    """A read-only snapshot of the shared book, hosted under a project path."""
    yield from _host_snapshot(shared_repo, tmp_path / "www", demo=False)


@pytest.fixture
def demo_site(shared_repo: Path, tmp_path: Path) -> Iterator[str]:
    """The demo build of the shared book, hosted under a project path."""
    yield from _host_snapshot(shared_repo, tmp_path / "www", demo=True)


@pytest.mark.parametrize("site", ["snapshot_site", "demo_site"])
def test_a_published_copy_loads_each_scenes_marks_from_beside_the_page(page: Page, site: str, request):
    """No server: a scene's marks come from highlights/<scene>.json when it opens."""
    url = request.getfixturevalue(site)
    requested: list[str] = []
    page.on("request", lambda req: requested.append(urlparse(req.url).path))
    page.goto(url + f"#/scene/{SCENE_REL}", wait_until="load")
    page.wait_for_selector("#sceneProseHost .ProseMirror")
    _wait_until(lambda: f"/demo/highlights/{SCENE_REL}.json" in requested,
                message="the scene's marks were not fetched from beside the page")
    open_scene_analysis(page)
    page.click("#pass-row-dialogue")
    _wait_until(lambda: page.locator("#sceneProseHost .hl-dialogue").count() > 0,
                message="the fetched marks were not drawn")


def test_a_snapshot_reads_from_its_own_folder_and_offers_no_editing(page: Page, snapshot_site: str):
    """The hosted demo: no server, a project path, and nothing that writes.

    Every request has to stay under the project path -- a root-absolute URL
    leaves it and finds nothing -- and the reads the page makes after loading
    are answered by the files written beside it.
    """
    requested: list[str] = []
    page.on("request", lambda request: requested.append(urlparse(request.url).path))

    page.goto(snapshot_site + f"#/scene/{SCENE_REL}", wait_until="load")
    page.wait_for_selector("#sceneProseHost .ProseMirror")
    assert page.locator("#sceneProseHost").inner_text().strip()
    _wait_until(lambda: "/demo/scene-lexical.json" in requested, message="scene lexical stats were not read")

    assert page.locator(".static-snapshot-note").is_visible()
    assert page.locator("#sceneEditBtn").is_hidden()
    assert page.locator("#utilityTabHistory").is_hidden()
    page.locator("#sceneProseHost").click()
    page.keyboard.press("e")
    assert page.evaluate("window._pmEditMode") is not True

    # Nor can a note: no Edit button, and E does nothing.
    page.goto(snapshot_site + "#/file/plans%2Fstructure-notes.md", wait_until="load")
    page.wait_for_selector("#filePreviewBody:not(:empty)")
    assert page.locator("#filePreviewEditBtn").is_hidden()
    page.locator("#filePreviewBody").click()
    page.keyboard.press("e")
    page.wait_for_timeout(200)
    assert page.locator("#fileEditBar").is_hidden()

    page.goto(snapshot_site + "#/tab/analysis")
    page.wait_for_selector("#analysisContent:not([hidden])")
    assert "/demo/analysis.json" in requested

    # TODOs and notes can be read; none can be turned into a plan here.
    page.goto(snapshot_site + "#/tab/tasks")
    page.locator("#tasksList .task-row").first.wait_for()
    assert page.locator(".task-to-plan").count() == 0

    outside = [path for path in requested if not path.startswith("/demo/")]
    assert not outside, f"requests left the project path: {outside}"


def test_the_demo_says_agents_run_in_the_installed_app(page: Page, demo_site: str):
    """The agent tabs, the Group and Beat Map are shown in the demo, and each
    says no agent was detected and how to get one, instead of an error or a
    button that can only fail."""
    page.goto(demo_site + f"#/scene/{SCENE_REL}", wait_until="load")
    page.wait_for_selector("#sceneProseHost .ProseMirror")
    page.evaluate("() => toggleScenePanel(null)")
    for tab in ("#utilityTabCodex", "#utilityTabClaude", "#utilityTabAgy"):
        assert page.locator(tab).is_visible()

    page.click("#utilityTabCodex")
    state = page.locator("#discussLog .discuss-agents-unavailable")
    state.wait_for()
    assert "Codex was not detected" in state.inner_text()
    assert "pipx install proseview" in state.inner_text()
    assert page.locator("#discussComposerArea").is_hidden()

    page.click("#utilityTabAgy")
    agy_state = page.locator("#discussLog .discuss-agents-unavailable")
    agy_state.wait_for()
    assert "Antigravity was not detected" in agy_state.inner_text()
    assert "Gemini" in agy_state.inner_text()

    page.click("#utilityTabGroup")
    group = page.locator("#sceneGroupPane .discuss-agents-unavailable")
    group.wait_for()
    assert "No agents detected" in group.inner_text()
    assert "Could not load" not in page.locator("#sceneGroupPane").inner_text()

    page.click("#utilityTabBeats")
    generate = page.locator("#paneGenerateBtn")
    generate.wait_for()
    assert generate.is_disabled()
    assert page.locator("#paneAgentSelect").is_disabled()
    assert "no agent was detected" in page.locator("#sceneBeatMapPane .beatmap-no-agent").inner_text()


def test_the_demo_lets_a_visitor_edit_and_save_without_uploading(page: Page, demo_site: str):
    """The hosted demo shows edit mode, and a save goes nowhere.

    It is accepted inside the page: no request carries the text, and reloading
    brings back the manuscript as it was published.
    """
    sent: list[str] = []
    page.on("request", lambda request: sent.append(request.method + " " + request.url)
            if request.method != "GET" else None)

    page.goto(demo_site + f"#/scene/{SCENE_REL}", wait_until="load")
    page.wait_for_selector("#sceneProseHost .ProseMirror")
    assert "edits stay in this tab" in page.locator(".static-snapshot-note").inner_text()

    enter_edit_mode(page)
    # The note steps aside while editing; it once sat on top of Save.
    page.wait_for_selector(".static-snapshot-note", state="hidden")
    assert page.locator("#sceneEditBar .scene-edit-save").is_visible()
    append_to_paragraph(page, "The loft smelled of cold coffee", " A sentence from the demo.")
    save_scene(page)
    page.wait_for_function("() => window._pmEditMode === false")
    assert "A sentence from the demo." in page.locator("#sceneProseHost").inner_text()
    assert sent == [], f"the demo sent something: {sent}"

    page.reload(wait_until="load")
    page.wait_for_selector("#sceneProseHost .ProseMirror")
    assert "A sentence from the demo." not in page.locator("#sceneProseHost").inner_text()



# ── first visit ─────────────────────────────────────────────────────────────


@pytest.mark.parametrize("scheme", ["light", "dark"])
def test_a_first_visit_opens_in_graphite_light_and_a_choice_is_kept(
    browser: Browser, server: ProseviewServer, scheme: str
):
    """Graphite Light is the default on either OS setting; picking a theme sticks."""
    context = browser.new_context(color_scheme=scheme)
    try:
        page = context.new_page()
        page.goto(server.base_url, wait_until="load")
        assert page.evaluate("document.documentElement.dataset.theme") == "graphite-light"
        page.evaluate("localStorage.setItem('proseview-theme', 'light')")
        page.reload(wait_until="load")
        assert page.evaluate("document.documentElement.dataset.theme") == "light"
    finally:
        context.close()


def test_a_phone_opens_with_the_file_list_closed_until_asked(browser: Browser, server: ProseviewServer):
    """On a phone the file list covers the page when open.

    It starts closed there every time, and opening it on the phone does not
    change what a wide window remembers.
    """
    context = browser.new_context(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True)
    try:
        page = context.new_page()
        page.goto(server.base_url, wait_until="load")
        assert page.evaluate("document.documentElement.dataset.sidebar") == "closed"
        # Nothing may be wider than the phone: one wide row makes the browser
        # lay the whole page out wider and shrink it.
        assert page.evaluate("innerWidth") == 390
        # The tabs scroll in their own strip, and the chosen one stays in sight.
        page.goto(server.base_url + "#/tab/tasks")
        page.wait_for_function(
            """() => { const tab = document.querySelector('.tab-nav [data-tab="tasks"]').getBoundingClientRect();
                       const strip = document.querySelector('.tab-nav').getBoundingClientRect();
                       return tab.left >= strip.left - 1 && tab.right <= strip.right + 1; }"""
        )
        # Open, it is a full-width list over the page, not a column that
        # pushes the page off the screen.
        page.evaluate("setSidebarOpen(true)")
        box = page.locator("#repoSidebar").bounding_box()
        assert box["x"] == 0 and box["width"] == 390
        assert page.evaluate("document.documentElement.scrollWidth") == 390
        # Escape closes it; a reload starts closed again.
        page.keyboard.press("Escape")
        assert page.evaluate("document.documentElement.dataset.sidebar") == "closed"
        page.evaluate("setSidebarOpen(true)")
        page.reload(wait_until="load")
        assert page.evaluate("document.documentElement.dataset.sidebar") == "closed"
    finally:
        context.close()

    desktop = browser.new_context(viewport={"width": 1400, "height": 900})
    try:
        page = desktop.new_page()
        page.goto(server.base_url, wait_until="load")
        assert page.evaluate("document.documentElement.dataset.sidebar") != "closed"
    finally:
        desktop.close()


@pytest.fixture
def demo_book_site(tmp_path: Path) -> Iterator[str]:
    """The hosted demo as GitHub Pages serves it: the demo book, under a project path."""
    import shutil

    book = tmp_path / "alice"
    shutil.copytree(Path(__file__).resolve().parents[2] / "fixtures" / "demo-book", book,
                    ignore=shutil.ignore_patterns("exports", ".proseview"))
    yield from _host_snapshot(book, tmp_path / "www", demo=True)


def test_the_demo_offers_export_with_ready_made_books(page: Page, demo_book_site: str):
    """Export works in the demo: real previews and a real download, all from
    files beside the page, and nothing sent anywhere."""
    sent: list[str] = []
    requested: list[str] = []
    page.on("request", lambda request: (sent if request.method != "GET" else requested).append(urlparse(request.url).path))

    page.goto(demo_book_site, wait_until="load")
    # Pages needs a server to lay the book out; the demo has none.
    page.locator("#bookOpenBtn").click()
    page.wait_for_selector("#book-panel", state="visible")
    assert not page.locator("#bookViewSwitch").is_visible()
    page.get_by_role("button", name="← Back").click()
    page.locator("#exportOpenBtn").click()
    page.wait_for_selector("#exportTree .export-chapter")
    assert page.locator("#exportDemoNote").is_visible()
    page.get_by_role("button", name="Next: Format and style").click()
    page.get_by_role("radio", name="Print book (PDF)").check()
    page.get_by_role("radio", name="Modern").check()
    page.get_by_role("button", name="Next: Book details").click()
    page.wait_for_selector("#exportPaperView img")
    page.get_by_role("button", name="Export PDF").click()
    page.wait_for_selector("#exportDoneBox h3")

    download = page.locator("#exportDoneBox").get_by_role("link", name="Download")
    href = download.get_attribute("href")
    assert href.startswith("export/files/") and href.endswith("-modern-print.pdf")
    assert page.locator("#exportDoneBox").get_by_role("button", name="Show in folder").count() == 0
    assert sent == [], f"the demo sent something: {sent}"
    assert all(path.startswith("/demo/") for path in requested if "/export/" in path), requested


def test_a_demo_of_a_book_that_cannot_be_exported_says_why(page: Page, demo_site: str):
    """The shared book has a scene with a missing image: no books, a plain reason."""
    page.goto(demo_site, wait_until="load")
    page.locator("#exportOpenBtn").click()
    page.wait_for_selector("#exportTree .export-error")
    assert "This demo has no books to download" in page.locator("#exportTree").inner_text()
    assert "image that can't be found" in page.locator("#exportTree").inner_text()


def _revealed(page: Page) -> dict:
    return page.evaluate("""() => {
        const active = document.querySelector('#sidebarTree .file-link.active');
        if (!active) return {path: null, open: []};
        const open = [];
        for (let li = active.closest('li').parentElement.closest('li'); li; li = li.parentElement.closest('li')) {
            open.push(li.classList.contains('expanded'));
        }
        const box = active.getBoundingClientRect();
        return {path: active.dataset.path, open, visible: box.top >= 0 && box.bottom <= innerHeight};
    }""")


def test_the_file_browser_reveals_the_scene_being_read(page: Page, server: ProseviewServer):
    """Like an editor's explorer: the open file's folders expand and it is
    selected, whether it was opened from its address or by Next/Previous."""
    page.goto(f"{server.base_url}#/scene/ch02%2F01-argument.md", wait_until="load")
    page.wait_for_selector("#sceneProseHost .ProseMirror")
    page.wait_for_function("() => !!document.querySelector('#sidebarTree .file-link.active')")
    revealed = _revealed(page)
    assert revealed["path"] == "manuscript/ch02/01-argument.md"
    assert all(revealed["open"]) and revealed["visible"]

    # Back into the previous chapter, whose folder was closed.
    page.evaluate("navigateScene(-1)")
    page.wait_for_function("() => location.hash.includes('ch01')")
    revealed = _revealed(page)
    assert revealed["path"].startswith("manuscript/ch01/")
    assert all(revealed["open"]) and revealed["visible"]
    # Let the new scene's lexical request finish before the fixture closes the
    # browser; closing immediately can abort it and report a fetch error.
    page.wait_for_function("() => meta[paths[curIdx]].mattr > 0")


def _reading_position(page: Page) -> tuple[str, int]:
    return tuple(page.evaluate("""() => {
        const top = document.querySelector('#sceneModal .modal-content').getBoundingClientRect().top;
        const p = [...document.querySelectorAll('#sceneProseHost .ProseMirror > *')]
            .find(el => el.getBoundingClientRect().bottom > top + 1);
        return [p.textContent.slice(0, 40), p.getBoundingClientRect().top - top];
    }"""))


def _assert_same_reading_position(now: tuple[str, float], before: tuple[str, float]) -> None:
    # The page scrolls in whole pixels, so a block edit mode makes a
    # fractional height taller can leave the paragraph up to a pixel off.
    assert now[0] == before[0]
    assert abs(now[1] - before[1]) < 1, (now, before)


def test_entering_and_leaving_edit_mode_does_not_move_the_page(page: Page, server: ProseviewServer):
    """Whatever edit mode changes above the paragraph being read -- here the
    frontmatter box is made taller than the block it replaces -- the page
    stays where it was."""
    open_scene(page, server, LARGE_SCENE_REL)
    page.add_style_tag(content=".fm-edit-area { margin-top: 140px; } .fm-add { margin-top: 140px; }")
    page.evaluate("document.querySelector('#sceneModal .modal-content').scrollTo({top: 2400, behavior: 'instant'})")
    page.wait_for_timeout(200)
    before = _reading_position(page)

    page.keyboard.press("e")
    page.wait_for_function("window._pmEditMode === true")
    page.wait_for_timeout(200)
    _assert_same_reading_position(_reading_position(page), before)

    # Leave as the keyboard does (a pointer click on the bar would first make
    # the test runner scroll it into view).
    page.evaluate("cancelSceneEdit()")
    page.wait_for_function("window._pmEditMode === false")
    page.wait_for_timeout(200)
    _assert_same_reading_position(_reading_position(page), before)


def test_mentions_read_as_chips_and_the_file_browser_can_add_one(page: Page, server: ProseviewServer):
    open_scene(page, server)
    page.evaluate("setSidebarOpen(true)")
    # The file browser's menu puts a file into the question, as @ would.
    page.locator('#sidebarTree .dir-toggle[data-path="plans"]').click()
    page.locator('.sidebar-row-more[aria-label="More actions for book-plan.md"]').click()
    page.get_by_role("menuitem", name="Mention in chat").click()
    page.wait_for_function("() => document.getElementById('discussInput').value === '@plans/book-plan.md '")

    page.locator("#discussInput").press_sequentially("against @02-wa")
    page.wait_for_selector("#discussContextPicker", state="visible")
    page.locator("#discussInput").press("Enter")
    page.locator("#discussInput").press_sequentially("please.")
    assert page.input_value("#discussInput") == "@plans/book-plan.md against @manuscript/ch01/02-walk.md please."
    marks = page.locator("#discussInputMirror mark.discuss-mention")
    assert marks.all_inner_texts() == ["@plans/book-plan.md", "@manuscript/ch01/02-walk.md"]
    # A path that is not in the project is just text.
    page.fill("#discussInput", "mail me @nowhere.md")
    assert marks.count() == 0


def test_turn_steps_read_the_command_inside_the_shell_and_keep_the_agents_notes(page: Page, server: ProseviewServer):
    open_dashboard(page, server)
    phrases = page.evaluate("""() => [
        `/bin/zsh -lc "sed -n '1,200p' manuscript/ch03/07-day-94-silence.md"`,
        `bash -lc "cd /x && rg -n -i 'tea party' manuscript story-bible | head -50"`,
        `bash -lc "ls -la plans"`,
        `bash -lc "cat a.md b.md c.md"`,
        `bash -lc "git log --oneline -5"`,
        `bash -lc "printf hello"`,
        `git -C /repo log --follow --oneline -- manuscript/ch01/01.md`,
    ].map(command => discussCommandPhrase({command}))""")
    assert phrases == [
        "Reading ch03/07-day-94-silence.md",
        "Searching for “tea party” in manuscript and story-bible",
        "Listing plans",
        "Reading a.md, b.md and 1 more",
        "Checking the history",
        "Running printf",
        "Checking the history",
    ]

    snapshot = {
        "activities": [
            {"id": "note-1", "kind": "commentary", "status": "completed", "text": "I'll compare the two chapters.", "turn_id": "t"},
            {"id": "c1", "kind": "commandExecution", "status": "completed", "turn_id": "t",
             "command": "bash -lc \"sed -n 1,80p manuscript/ch01/01.md\""},
        ],
        "approvals": [],
    }
    rows = page.evaluate("snapshot => discussTurnTrailRows(snapshot, 't', false)", snapshot)
    assert [(row["state"], row["text"]) for row in rows] == [
        ("note", "I'll compare the two chapters."),
        ("done", "Reading ch01/01.md"),
    ]
    assert rows[1]["command"].startswith("bash -lc")


def test_shell_commands_are_coloured(page: Page, server: ProseviewServer):
    open_dashboard(page, server)
    parts = page.evaluate("""() => Array.from(
        fillShellHighlight(document.createElement('code'), "rg -n 'tea party' manuscript | head -50").childNodes
    ).map(node => [node.className || '', node.textContent])""")
    assert parts == [
        ["sh-cmd", "rg"], ["", " "], ["sh-flag", "-n"], ["", " "], ["sh-string", "'tea party'"], ["", " "],
        ["", "manuscript"], ["", " "], ["sh-op", "|"], ["", " "], ["sh-cmd", "head"], ["", " "], ["sh-flag", "-50"],
    ]


def test_hovering_the_selection_chip_lights_up_the_passage(page: Page, server: ProseviewServer):
    quote = "the slow algebra of yesterday's receipts"
    open_scene(page, server)
    open_selection_menu(page, quote)
    page.click("#selectionCodexBtn")
    page.wait_for_selector("#discussSelectionChip", state="visible")

    page.hover("#discussSelectionChip .discuss-selection-chip-text")
    lit = page.evaluate("""() => {
        const h = CSS.highlights.get('proseview-selection-hover');
        return h ? [...h][0].toString() : null;
    }""")
    assert lit == quote
    page.mouse.move(5, 5)
    assert page.evaluate("CSS.highlights.has('proseview-selection-hover')") is False


def _prose_text(page: Page) -> str:
    return page.locator("#sceneProseHost .ProseMirror").inner_text()


def test_undo_reaches_back_past_a_save_and_leaving_edit_mode(page: Page, server: ProseviewServer):
    path = server.scene_path()
    open_scene(page, server)
    enter_edit_mode(page)
    append_to_paragraph(page, "The loft smelled of cold coffee", " The kettle ticked.")
    save_scene(page)
    _wait_until(lambda: "The kettle ticked." in path.read_text(encoding="utf-8"), message="the save did not land")
    page.wait_for_function("() => window._pmEditMode === false")

    # Away to the next scene and back: the history is kept per scene.
    page.evaluate("navigateScene(1)")
    page.evaluate("navigateScene(-1)")
    enter_edit_mode(page)
    page.keyboard.press("ControlOrMeta+z")
    page.wait_for_function("() => !document.querySelector('#sceneProseHost .ProseMirror').innerText.includes('The kettle ticked.')")
    assert page.evaluate("window._pmDirty") is True
    save_scene(page)
    _wait_until(lambda: "The kettle ticked." not in path.read_text(encoding="utf-8"), message="the undone text was not saved")


def test_undo_takes_back_an_edit_made_outside_the_editor(page: Page, server: ProseviewServer):
    """Codex edits the file on disk; the scene refreshes; Cmd+Z can still go back."""
    path = server.scene_path()
    open_scene(page, server)
    before = path.read_text(encoding="utf-8")
    path.write_text(before.replace("The loft smelled of cold coffee", "The loft smelled of burnt toast"), encoding="utf-8")
    page.wait_for_function("() => document.querySelector('#sceneProseHost .ProseMirror').innerText.includes('burnt toast')", timeout=15_000)

    enter_edit_mode(page)
    page.locator("#sceneProseHost .ProseMirror").click()
    page.keyboard.press("ControlOrMeta+z")
    page.wait_for_function("() => document.querySelector('#sceneProseHost .ProseMirror').innerText.includes('cold coffee')")
    assert "burnt toast" not in _prose_text(page)


def test_an_open_editor_with_nothing_unsaved_takes_an_outside_edit(page: Page, server: ProseviewServer):
    """An agent edits the scene while it is open in the editor, untouched."""
    path = server.scene_path()
    open_scene(page, server)
    enter_edit_mode(page)
    before = path.read_text(encoding="utf-8")
    path.write_text(before.replace("The loft smelled of cold coffee", "The loft smelled of burnt toast"), encoding="utf-8")
    page.wait_for_function("() => document.querySelector('#sceneProseHost .ProseMirror').innerText.includes('burnt toast')", timeout=15_000)
    # Still editing, and a save goes against the file as it is now.
    assert page.evaluate("window._pmEditMode") is True
    append_to_paragraph(page, "burnt toast", " Then quiet.")
    save_scene(page)
    _wait_until(lambda: "burnt toast" in path.read_text(encoding="utf-8") and "Then quiet." in path.read_text(encoding="utf-8"),
                message="the save after an outside edit did not land")


def test_a_scene_edited_outside_while_another_is_open_is_current_when_reopened(page: Page, server: ProseviewServer):
    """An agent edits a scene while the writer reads the next one, then they go back."""
    path = server.scene_path()
    open_scene(page, server)
    page.evaluate("navigateScene(1)")
    before = path.read_text(encoding="utf-8")
    path.write_text(before.replace("The loft smelled of cold coffee", "The loft smelled of burnt toast"), encoding="utf-8")
    # Let the change event reach the page, which is on the other scene.
    page.wait_for_timeout(3000)

    page.evaluate("navigateScene(-1)")
    page.wait_for_function("() => document.querySelector('#sceneProseHost .ProseMirror').innerText.includes('burnt toast')", timeout=15_000)
    enter_edit_mode(page)
    append_to_paragraph(page, "burnt toast", " Then quiet.")
    save_scene(page)
    _wait_until(lambda: "burnt toast" in path.read_text(encoding="utf-8") and "Then quiet." in path.read_text(encoding="utf-8"),
                message="the save after going back to the scene did not land")


def test_an_open_editor_with_unsaved_work_is_left_alone(page: Page, server: ProseviewServer):
    path = server.scene_path()
    open_scene(page, server)
    enter_edit_mode(page)
    append_to_paragraph(page, "The loft smelled of cold coffee", " Mine.")
    before = path.read_text(encoding="utf-8")
    path.write_text(before.replace("The loft smelled of cold coffee", "The loft smelled of burnt toast"), encoding="utf-8")
    page.wait_for_timeout(4000)
    text = page.locator("#sceneProseHost .ProseMirror").inner_text()
    assert "Mine." in text and "burnt toast" not in text


def test_a_streaming_answer_is_formatted_as_it_arrives(page: Page, server: ProseviewServer):
    open_scene(page, server)
    page.evaluate("openDiscuss(document.querySelector('#utilityTabCodex'))")
    page.wait_for_function("() => document.querySelector('#discussConnection').innerText.startsWith('Live')")
    shown = page.evaluate("""() => {
        _discussStreamText = '## Notes\\n\\n- **Pacing** is tight\\n- `ch02` drifts';
        const draft = discussStreamDraft();
        _discussStreamText = '';
        return {
            h2: draft.querySelector('h2') && draft.querySelector('h2').textContent,
            strong: draft.querySelector('li strong') && draft.querySelector('li strong').textContent,
            code: draft.querySelector('li code') && draft.querySelector('li code').textContent,
            text: draft.textContent,
        };
    }""")
    assert shown["h2"] == "Notes"
    assert shown["strong"] == "Pacing"
    assert shown["code"] == "ch02"
    assert "**" not in shown["text"]


def test_single_chat_reply_keeps_the_neutral_agent_mark_after_streaming(page: Page, server: ProseviewServer):
    open_scene(page, server)
    open_discuss(page)
    page.wait_for_function("() => document.querySelector('#discussConnection').innerText.startsWith('Live')")
    log = page.locator('#discussLog')
    draft = log.locator('.discuss-stream-draft')
    reply = log.locator('.chat-message-card.assistant:not(.discuss-stream-draft)')
    with server.hold_codex_request('group-stream') as reached:
        page.locator('#discussInput').fill('Explain the opening scene.')
        page.locator('#discussSend').click()
        _wait_until(reached.exists)
        speaker = draft.locator('.chat-message-name')
        mark = speaker.locator('.chat-agent-mark[data-agent="codex"]')
        expect(speaker).to_have_text('Codex')
        expect(mark).to_be_visible()
        expect(mark).to_have_attribute('aria-hidden', 'true')
        assert mark.evaluate("el => getComputedStyle(el, '::before').content") == '"CO"'
        assert mark.evaluate("el => getComputedStyle(el).color === getComputedStyle(el.closest('.chat-message-header')).color")
        assert speaker.evaluate("el => getComputedStyle(el, '::before').content") == 'none'
        expect(reply).to_have_count(0)

    expect(draft).to_have_count(0)
    expect(reply.locator('.chat-message-name')).to_have_text('Codex')
    expect(reply.locator('.chat-message-name > .chat-agent-mark[data-agent="codex"]')).to_be_visible()
    expect(log.locator('.chat-message-card.user .chat-agent-mark')).to_have_count(0)
    expect(page.locator('#utilityTabCodex, #utilityTabClaude, #utilityTabAgy').locator('svg, .chat-agent-mark')).to_have_count(0)


def test_send_waits_for_something_to_send(page: Page, server: ProseviewServer):
    open_scene(page, server)
    open_discuss(page)
    page.wait_for_function("() => document.querySelector('#discussConnection').innerText.startsWith('Live')")
    send = page.locator("#discussSend")
    assert send.get_attribute("data-empty") == "true"
    assert send.get_attribute("aria-disabled") == "true"
    page.fill("#discussInput", "   ")
    assert send.get_attribute("data-empty") == "true"
    page.fill("#discussInput", "Who is Rena?")
    assert send.get_attribute("data-empty") == "false"
    page.fill("#discussInput", "")
    assert send.get_attribute("data-empty") == "true"


def test_a_dollar_sign_picks_a_skill_that_stays_in_the_question(page: Page, server: ProseviewServer):
    question_requests: list[dict] = []
    page.on(
        "request",
        lambda request: question_requests.append(request.post_data_json)
        if "/api/discuss/conversations/" in request.url and request.url.endswith("/questions")
        else None,
    )
    open_scene(page, server)
    open_discuss(page)
    page.wait_for_function("() => document.querySelector('#discussConnection').innerText.startsWith('Live')")

    page.locator("#discussInput").press_sequentially("$tight")
    page.wait_for_selector("#discussContextPicker", state="visible")
    page.wait_for_function("() => document.querySelector('#discussContextOptions').textContent.includes('tighten-prose')")
    assert "tighten-prose" in page.locator("#discussContextOptions").inner_text()
    assert "Remove filler" in page.locator("#discussContextOptions").inner_text()
    page.locator("#discussInput").press("Enter")
    page.locator("#discussInput").press_sequentially("the opening")
    assert page.input_value("#discussInput") == "$tighten-prose the opening"
    assert page.locator("#discussInputMirror mark.discuss-mention").all_inner_texts() == ["$tighten-prose"]

    page.click("#discussSend")
    wait_for_discuss_idle(page)
    assert question_requests[-1]["skill"]["name"] == "tighten-prose"


def test_a_asks_about_the_selection(page: Page, server: ProseviewServer):
    quote = "the slow algebra of yesterday's receipts"
    open_scene(page, server)
    select_prose(page, quote)
    page.keyboard.press("a")
    page.wait_for_selector("#discussPanel", state="visible")
    page.wait_for_selector("#discussSelectionChip", state="visible")
    assert quote in page.locator("#discussSelectionChip").inner_text()


def test_a_is_just_a_letter_in_the_editor(page: Page, server: ProseviewServer):
    open_scene(page, server)
    enter_edit_mode(page)
    append_to_paragraph(page, "The loft smelled of cold coffee", " ")
    page.keyboard.press("a")
    assert page.locator("#discussPanel").is_hidden()
    assert "cold coffee" in page.locator("#sceneProseHost .ProseMirror").inner_text()


def test_p_polishes_the_selection(page: Page, server: ProseviewServer):
    question_requests: list[dict] = []
    page.on(
        "request",
        lambda request: question_requests.append(request.post_data_json)
        if "/api/discuss/conversations/" in request.url and request.url.endswith("/questions")
        else None,
    )
    quote = "the slow algebra of yesterday's receipts"
    open_scene(page, server)
    open_selection_menu(page, quote)
    polish = page.locator("#selectionPolishBtn")
    assert polish.inner_text().startswith("Polish selection")
    assert polish.get_attribute("aria-keyshortcuts") == "P"
    page.keyboard.press("Escape")

    select_prose(page, quote)
    page.keyboard.press("p")
    page.wait_for_selector("#discussPanel", state="visible")
    wait_for_discuss_answer(page)
    q = question_requests[-1]["question"]
    assert q.startswith("Polish this\n\nSelected passage (line 18):\n> ")
    assert quote in q
    assert quote in question_requests[-1]["selection"]
    assert page.locator("#exportDialog").is_hidden()


def test_an_outside_edit_lights_the_paragraph_it_changed(page: Page, server: ProseviewServer):
    path = server.scene_path()
    original = path.read_text(encoding="utf-8")
    assert '"You said that yesterday."' in original
    # A scene that opens with a heading, as most do: the heading is a block
    # of its own, and counting only paragraphs lit the one after the change.
    with_heading = original.replace("The loft smelled", "# Opening\n\nThe loft smelled", 1)
    path.write_text(with_heading, encoding="utf-8")
    open_scene(page, server)
    page.wait_for_selector("#sceneProseHost h1")
    # On a slow machine the heading itself can arrive as a live edit, lit as
    # one; that is not what is under test.
    page.wait_for_timeout(2500)
    page.evaluate("""() => document.querySelectorAll('#sceneProseHost .external-change-highlight')
        .forEach(node => node.classList.remove('external-change-highlight'))""")
    path.write_text(with_heading.replace('"You said that yesterday."', '"You said that on Tuesday."'), encoding="utf-8")
    page.wait_for_function("() => !!document.querySelector('#sceneProseHost .external-change-highlight')", timeout=15_000)
    # Source line numbers are on by default, so each block also holds its
    # "open this line" arrow; only the prose matters here.
    lit = page.evaluate("""() => [...document.querySelectorAll('#sceneProseHost .external-change-highlight')]
        .map(node => { const copy = node.cloneNode(true); copy.querySelectorAll('.pm-line-jump').forEach(a => a.remove());
            return copy.textContent.trim(); })""")
    assert lit == ['"You said that on Tuesday."']


def test_clicking_the_selection_chip_goes_to_the_passage(page: Page, server: ProseviewServer):
    quote = "the slow algebra of yesterday's receipts"
    open_scene(page, server)
    open_selection_menu(page, quote)
    page.click("#selectionCodexBtn")
    page.wait_for_selector("#discussSelectionChip", state="visible")
    page.evaluate("document.querySelector('#sceneModal .modal-content').scrollTop = 99999")
    page.wait_for_timeout(200)
    page.click("#discussSelectionChip .discuss-selection-chip-text")
    page.wait_for_function("""() => {
        const h = CSS.highlights.get('proseview-selection-hover');
        if (!h) return false;
        const rect = [...h][0].getBoundingClientRect();
        return rect.top > 0 && rect.bottom < innerHeight;
    }""", timeout=5000)


def test_enter_at_the_end_of_a_scene_keeps_the_caret_in_view(page: Page, server: ProseviewServer):
    """The reading column scrolls smoothly; an animated scroll there would be
    cancelled by the editor's next write and leave the caret below the page."""
    page.set_viewport_size({"width": 1200, "height": 700})
    open_scene(page, server, LARGE_SCENE_REL)
    enter_edit_mode(page)
    page.evaluate(
        "() => { _pmView.focus(); _pmView.dispatch(_pmView.state.tr"
        ".setSelection(window._PM.TextSelection.atEnd(_pmView.state.doc)).scrollIntoView()); }"
    )
    for _ in range(6):
        page.keyboard.press("Enter")
    page.wait_for_timeout(400)

    caret_bottom, bar_top = page.evaluate(
        "() => [_pmView.coordsAtPos(_pmView.state.selection.head).bottom, "
        "document.getElementById('sceneEditBar').getBoundingClientRect().top]"
    )
    assert caret_bottom <= bar_top


def test_settings_edit_the_typical_variety_ranges_the_analysis_line_uses(
    page: Page, server: ProseviewServer
):
    """Settings' one Word variety picker: a genre's preset (saved as the
    genre, no ranges) or Custom ranges; the Analysis line follows each."""
    yaml_path = server.root / ".proseview.yaml"
    yaml_text = lambda: yaml_path.read_text(encoding="utf-8") if yaml_path.exists() else ""  # noqa: E731
    open_scene(page, server)
    open_scene_analysis(page)
    about = lambda: page.locator("#sceneSummaryInfo").text_content()  # noqa: E731
    assert "Typical: 60\u201385 (Contemporary)" in about()

    page.evaluate("openSettings()")
    page.wait_for_selector("#settingsDialog[open]")
    assert page.locator("#setting_genre").count() == 0, "genre is Word variety's preset now"
    picker = page.locator("#setting_variety")
    assert picker.input_value() == "contemporary"
    options = picker.locator("option").all_inner_texts()
    assert "Literary \u00b7 Variety 0.66\u20130.72 \u00b7 MTLD 85\u2013110" in options
    assert options[-1] == "Custom\u2026"
    assert page.locator("#settingVarietyCustom").is_hidden(), "only Custom shows the numbers"
    assert "mattr" not in page.locator("#settingsPanelGeneral").inner_text().lower()
    # The same ⓘ as the scene's summary line, from the same text.
    info = page.locator('label[for="setting_variety"] .scene-pass-info')
    pop = page.locator("#settingVarietyInfo")
    assert not pop.is_visible()
    info.hover()
    assert pop.is_visible()
    shared = page.evaluate("() => wordVarietyAbout(null, false).textContent")
    assert pop.text_content() == shared and "Variety (MATTR)" in shared and "72%" in shared
    info.click()
    page.mouse.move(0, 0)
    assert pop.is_visible(), "a click keeps it open"
    info.press("Escape")
    assert not pop.is_visible()
    assert page.locator("#settingsDialog[open]").count() == 1, "Esc put away the ⓘ, not Settings"

    # A preset saves its genre and no ranges.
    picker.select_option("literary")
    page.click("#settingsSaveBtn")
    _wait_until(lambda: "genre: literary" in yaml_text(), message="the preset was not saved")
    assert "_band" not in yaml_text()
    _wait_until(lambda: "Typical: 85\u2013110 (Literary)" in about())
    assert "Typical: 85\u2013110 (Literary)" in pop.text_content(), "the ⓘ follows the saved ranges"

    # Custom: a range the wrong way round is not saved.
    picker.select_option("custom")
    assert page.locator("#settingVarietyCustom").is_visible()
    assert page.locator("#setting_mtld_low").input_value() == "85"
    page.fill("#setting_mtld_low", "90")
    page.fill("#setting_mtld_high", "70")
    page.click("#settingsSaveBtn")
    page.wait_for_timeout(300)
    assert "mtld_band" not in yaml_text()
    page.fill("#setting_mtld_high", "95")
    page.click("#settingsSaveBtn")
    _wait_until(lambda: "mtld_band" in yaml_text(), message="the custom range was not saved")
    _wait_until(lambda: "Typical: 90\u201395 (your custom range)" in about())
    assert picker.input_value() == "custom"

    # Back to a preset drops the custom ranges.
    picker.select_option("speculative")
    page.click("#settingsSaveBtn")
    _wait_until(lambda: "genre: speculative" in yaml_text() and "_band" not in yaml_text(),
                message="the preset did not replace the custom ranges")
    # Saving the YAML finishes before the refreshed analysis reaches the page.
    _wait_until(lambda: "Typical: 90\u2013120 (Fantasy / sci-fi)" in about())


def test_discuss_quote_highlights_on_mousedown_until_mouseup(
    page: Page, server: ProseviewServer
):
    quote = "the slow algebra of yesterday's receipts"
    open_scene(page, server)
    select_prose(page, quote)
    page.keyboard.press("a")
    page.wait_for_selector("#discussPanel", state="visible")
    page.wait_for_function("() => document.querySelector('#discussConnection').innerText.startsWith('Live')")

    page.fill("#discussInput", "Is this line working?")
    page.press("#discussInput", "Enter")
    page.wait_for_selector(".discuss-message.user blockquote.discuss-clickable-quote")

    user_quote = page.locator(".discuss-message.user blockquote.discuss-clickable-quote").last
    box = user_quote.bounding_box()
    assert box is not None

    # Highlight appears immediately on mousedown (both range highlight and paragraph highlight)
    # and persists past the 2.5s click timeout while held.
    page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
    page.mouse.down()
    lit = page.evaluate("""() => {
        const h = CSS.highlights.get('proseview-quote-jump');
        return h ? [...h][0].toString() : null;
    }""")
    assert lit == quote
    assert page.evaluate("() => !!document.querySelector('#sceneProseHost [data-line=\"18\"].para-flash-hold')") is True

    page.wait_for_timeout(2700)
    still_lit = page.evaluate("""() => {
        const h = CSS.highlights.get('proseview-quote-jump');
        return h ? [...h][0].toString() : null;
    }""")
    assert still_lit == quote
    assert page.evaluate("() => !!document.querySelector('#sceneProseHost [data-line=\"18\"].para-flash-hold')") is True

    # Moving off the quote while still holding keeps it highlighted; releasing clears it.
    page.mouse.move(5, 5)
    assert page.evaluate("CSS.highlights.has('proseview-quote-jump')") is True
    assert page.evaluate("() => !!document.querySelector('#sceneProseHost [data-line=\"18\"].para-flash-hold')") is True
    page.mouse.up()
    assert page.evaluate("CSS.highlights.has('proseview-quote-jump')") is False
    assert page.evaluate("() => !!document.querySelector('#sceneProseHost .para-flash-hold')") is False

    # Clear any text selection created by dragging across the page, then verify normal click still works.
    page.evaluate("() => window.getSelection().removeAllRanges()")
    user_quote.click()
    page.wait_for_function(
        "() => document.querySelector('#sceneProseHost [data-line=\"18\"].para-flash')"
    )
    assert page.evaluate("CSS.highlights.has('proseview-quote-jump')") is True


def test_selection_chip_holds_highlight_from_mousedown_until_mouseup(
    page: Page, server: ProseviewServer
):
    quote = "the slow algebra of yesterday's receipts"
    open_scene(page, server)
    select_prose(page, quote)
    page.keyboard.press("a")
    page.wait_for_selector("#discussSelectionChip", state="visible")
    # "a" ends with the chat box focused, which redraws the context row; a
    # press that lands mid-redraw misses the chip the writer is pointing at.
    page.wait_for_function(
        "() => _discussConversationId && chatInputHasFocus(document.getElementById('discussInput'))")

    chip_text = page.locator("#discussSelectionChip .discuss-selection-chip-text")
    _wait_until(lambda: chip_text.bounding_box() is not None)
    box = chip_text.bounding_box()
    assert box is not None

    page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
    page.mouse.down()
    lit = page.evaluate("""() => {
        const h = CSS.highlights.get('proseview-selection-hover');
        return h ? [...h][0].toString() : null;
    }""")
    assert lit == quote

    # Leaving the chip while holding mouse down keeps the passage highlighted until mouseup.
    page.mouse.move(5, 5)
    assert page.evaluate("CSS.highlights.has('proseview-selection-hover')") is True
    page.mouse.up()
    assert page.evaluate("CSS.highlights.has('proseview-selection-hover')") is False


def test_reentry_card_continue_writing_opens_the_scene_for_reading(
    page: Page, server: ProseviewServer
):
    open_dashboard(page, server)

    card = page.locator("#reentryCard")
    expect(card).to_be_visible()
    expect(card.locator(".reentry-excerpt")).to_be_visible()
    hero_path = card.get_attribute("data-hero-scene")
    assert hero_path

    # Cold cache check never fires an unsolicited agent call on startup.
    reentry_state = page.evaluate(
        "async (p) => (await fetch('/api/reentry?path=' + encodeURIComponent(p))).json()",
        hero_path,
    )
    assert reentry_state["ok"] is True
    assert reentry_state["has_brief"] is False

    # One click on Continue writing opens the hero scene for reading.
    card.locator(".reentry-continue-btn").click()
    page.wait_for_selector("#sceneModal", state="visible")
    assert page.evaluate("() => paths[curIdx]") == hero_path
    page.wait_for_timeout(100)
    assert page.evaluate("() => window._pmEditMode") is not True


def test_reentry_hook_nudge_writes_note_after_200_words(
    page: Page, server: ProseviewServer
):
    open_dashboard(page, server)

    page.locator("#reentryCard .reentry-continue-btn").click()
    page.wait_for_selector("#sceneModal", state="visible")
    page.evaluate("() => openSceneAndEdit(paths[curIdx])")
    page.wait_for_function("() => window._pmEditMode === true")

    # Add 205 words so Proposal F triggers after save.
    page.keyboard.insert_text(" harbor" * 205)
    page.wait_for_function("() => document.querySelector('.scene-edit-save').disabled === false")
    page.locator(".scene-edit-save").click()

    nudge = page.locator("#sceneHookNudge")
    expect(nudge).to_be_visible()
    page.fill("#sceneHookInput", "Check the customs manifest")
    nudge.locator(".scene-hook-btn.is-primary").click()
    expect(nudge).to_be_hidden()

    # Closing back to Overview reloads and surfaces the newly written TODO breadcrumb.
    edited_abs_path = page.evaluate("() => meta[paths[curIdx]].abs_path")
    page.locator("#sceneModal .modal-close").click()
    page.wait_for_selector("#reentryCard .reentry-breadcrumb", state="visible")
    expect(page.locator("#reentryCard .reentry-breadcrumb")).to_contain_text("Check the customs manifest")
    assert "<!-- TODO: Check the customs manifest -->" in Path(edited_abs_path).read_text(encoding="utf-8")


def test_overview_table_chapters_collapse_and_expand(page: Page, server: ProseviewServer):
    open_dashboard(page, server)
    page.locator('#activityBar [data-tab="outline"]').click()
    first_ch_btn = page.locator("#sceneTable .ch-row .chapter-collapse-btn").first
    ch_key = first_ch_btn.get_attribute("data-chapter-key")
    assert ch_key
    ch_scenes = page.locator(f'#sceneTable .scene-row[data-chapter-key="{ch_key}"]')
    assert ch_scenes.count() >= 1
    expect(ch_scenes.first).to_be_visible()

    first_ch_btn.click()
    expect(first_ch_btn).to_have_attribute("aria-expanded", "false")
    expect(ch_scenes.first).to_be_hidden()

    first_ch_btn.click()
    expect(first_ch_btn).to_have_attribute("aria-expanded", "true")
    expect(ch_scenes.first).to_be_visible()


def test_reentry_catchup_opens_chat_with_agent_model_picker_and_stays_visible(
    page: Page, server: ProseviewServer
):
    open_dashboard(page, server)
    expect(page.locator("#reentryBriefBox")).to_have_count(0)

    # Mock discuss endpoints + reentry availability so the picker and chat launch work offline.
    page.route("**/api/reentry?*", lambda route: route.fulfill(
        status=200,
        content_type="application/json",
        body='{"ok":true,"has_brief":false,"agent_available":true,"default_agent":"codex","agents":[{"id":"codex","label":"Codex","available":true},{"id":"claude","label":"Claude","available":true},{"id":"agy","label":"Agy","available":false}]}',
    ))
    page.route("**/api/discuss/models", lambda route: route.fulfill(
        status=200,
        content_type="application/json",
        body='{"ok":true,"catalog":{"default":{"model":"gpt-5.4","label":"GPT-5.4","effort":"medium","source":"config"},"models":[{"id":"gpt-5.4","label":"GPT-5.4","description":"Flagship","efforts":[{"id":"low","description":"Fast"},{"id":"medium","description":"Balanced"},{"id":"high","description":"Deep"}]}]}}',
    ))
    captured = {"opened_agent": None, "model_set": None, "question": None}

    def handle_open(route):
        payload = route.request.post_data_json or {}
        captured["opened_agent"] = payload.get("agent")
        route.fulfill(
            status=200,
            content_type="application/json",
            body='{"ok":true,"conversation_id":"conv-reentry-1","snapshot":{"conversation_id":"conv-reentry-1","messages":[],"tasks":[],"model":{"model":"","effort":""}}}',
        )

    def handle_model(route):
        captured["model_set"] = route.request.post_data_json
        route.fulfill(
            status=200,
            content_type="application/json",
            body='{"ok":true,"model":' + __import__("json").dumps(route.request.post_data_json) + "}",
        )

    def handle_question(route):
        captured["question"] = route.request.post_data_json
        route.fulfill(
            status=202,
            content_type="application/json",
            body='{"ok":true,"status":"queued"}',
        )

    page.route("**/api/discuss/conversations/open", handle_open)
    page.route("**/api/discuss/conversations/*/model", handle_model)
    page.route("**/api/discuss/conversations/*/questions", handle_question)
    page.route("**/api/discuss/conversations/*/snapshot", lambda route: route.fulfill(
        status=200,
        content_type="application/json",
        body='{"ok":true,"snapshot":{"conversation_id":"conv-reentry-1","messages":[],"tasks":[],"model":{"model":"gpt-5.4","effort":"high"}}}',
    ))

    page.reload(wait_until="load")
    page.evaluate("() => { window.EventSource = function() { return { addEventListener(){}, close(){}, readyState: 1 }; }; }")
    wrap = page.locator("#reentryCatchupWrap")
    expect(wrap).to_be_visible()

    page.locator("#reentryModelChip").click()
    picker = page.locator("#reentryModelPicker")
    expect(picker).to_be_visible()
    expect(picker.locator('[data-reentry-agent="agy"]')).to_be_disabled()
    picker.locator('[data-reentry-agent="claude"]').click()
    picker.locator('[data-discuss-model="gpt-5.4"]').click()
    picker.locator(".discuss-model-effort-slider").focus()
    page.keyboard.press("End")

    page.locator("#reentryCatchupBtn").click()
    page.wait_for_selector("#discussPanel", state="visible")
    # The brief waits in the box, unsent, until the writer presses Send.
    page.wait_for_function(
        "() => document.getElementById('discussInput').value.includes('Catch me up on this scene')"
    )
    page.wait_for_timeout(150)
    assert captured["opened_agent"] == "claude"
    assert captured["model_set"] == {"model": "gpt-5.4", "effort": "high"}
    assert captured["question"] is None

    with page.expect_request("**/api/discuss/conversations/*/questions"):
        page.locator("#discussSend").click()
    page.wait_for_timeout(150)
    assert captured["question"] is not None
    assert "Catch me up on this scene" in captured["question"]["question"]
    assert captured["question"]["include_current_document"] is True
    assert captured["question"]["prompt_context"]["frontmatter"] is True
    assert captured["question"]["prompt_context"]["adjacent"] is True
    # Catch me up button remains visible so the writer can ask for a fresh brief again.
    expect(page.locator("#reentryCatchupBtn")).to_be_visible()
    expect(page.locator("#reentryBriefBox")).to_have_count(0)
