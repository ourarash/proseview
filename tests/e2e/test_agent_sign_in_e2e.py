"""An agent that is installed but not signed in says so, in the dock and in Settings."""
import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import Error as PlaywrightError, expect

from .test_browser_e2e import open_scene

pytestmark = pytest.mark.e2e_browser

REASON = "Codex is not authenticated; sign in with `codex login` and try again"


@pytest.mark.parametrize("width", [1024, 1400, 375])
def test_a_sign_in_notice_leaves_the_dock_usable(page, server, width):
    page.set_viewport_size({"width": width, "height": 800})
    # The server's own answer says so: a state set from the page is put back
    # to "Live" by the next update from the server.
    page.route("**/api/discuss/conversations**", _unsigned)
    open_scene(page, server)
    page.evaluate("() => showDiscussAgentTab('codex')")
    page.wait_for_selector("#discussPanel:not([hidden])")
    note = page.locator("#discussConnectionNote")
    expect(note).to_be_visible()
    expect(note).to_have_text("Not signed in: " + REASON)
    # The header keeps one short line, and nothing in it is pushed away.
    assert page.evaluate("() => document.documentElement.scrollWidth <= window.innerWidth")
    for name in ("New conversation", "Conversation history"):
        button = page.locator("#discussPanel").get_by_role("button", name=name, exact=True)
        box = button.bounding_box()
        assert box and box["x"] >= 0 and box["x"] + box["width"] <= width, name
        hit = page.evaluate("([x, y]) => document.elementFromPoint(x, y)?.closest('button')?.getAttribute('aria-label')",
                            [box["x"] + box["width"] / 2, box["y"] + box["height"] / 2])
        assert hit == name


def _unsigned(route):
    """The server's answer, as it is when Codex refuses to start for sign-in."""
    try:
        _answer_unsigned(route)
    except PlaywrightError:
        # A request still in flight as the test's page closes has nowhere to go.
        pass


def _answer_unsigned(route):
    # The event stream never ends: fetching it here would hold the page open
    # past the test, so it goes through untouched.
    if "/events" in route.request.url:
        return route.continue_()
    response = route.fetch()
    try:
        body = response.json()
    except Exception:  # noqa: BLE001 - not JSON, pass it through
        return route.fulfill(response=response)

    def mark(node):
        if isinstance(node, dict):
            if "connection" in node and "messages" in node:
                node["connection"], node["unavailable_reason"] = "Unavailable", REASON
            for value in node.values():
                mark(value)
        elif isinstance(node, list):
            for value in node:
                mark(value)
    mark(body)
    route.fulfill(response=response, json=body)


def test_settings_says_not_signed_in_instead_of_installed(page, server):
    page.route("**/api/discuss/conversations**", _unsigned)
    open_scene(page, server)
    page.evaluate("() => showDiscussAgentTab('codex')")
    expect(page.locator("#discussConnectionNote")).to_have_text("Not signed in: " + REASON)
    page.evaluate("openSettings()")
    row = page.locator('#aiLocalNote li[data-agent="codex"]')
    expect(row).to_contain_text("Not signed in")
    assert row.get_attribute("title") == REASON
    expect(page.locator('#aiLocalNote li[data-agent="claude"]')).to_contain_text("Installed")
