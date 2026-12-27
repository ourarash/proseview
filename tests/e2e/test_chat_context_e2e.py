"""What a chat says it is about is what it sends.

The composer footer names the document the agent is told about. These tests
read that line and the request the next question sends, in each place a chat
starts or continues, and check that the two agree.
"""
import json
import re

import pytest

pytest.importorskip("playwright.sync_api")

from .conftest import SCENE_REL
from .test_browser_e2e import open_scene, wait_for_discuss_answer
from .test_highlight_card_e2e import _group_idle

pytestmark = pytest.mark.e2e_browser

NEXT_SCENE_REL = "ch01/02-walk.md"


def _answer_text(agent):
    return "Fake Agy reply:" if agent == "agy" else "Fake answer"


def shown(page):
    """The document the footer names, and whether it is labelled as left behind."""
    text = page.evaluate("() => document.querySelector('#discussPromptContextTrigger .discuss-sees-name')?.textContent || ''")
    m = re.match(r"^(Last (?:scene|file): )?(.*)$", text)
    return m.group(2), bool(m.group(1))


def sent(page, agent, question, count):
    """Ask a question and return the document its request carried."""
    with page.expect_request(lambda r: r.method == "POST" and r.url.endswith("/questions")) as req:
        page.fill("#discussInput", question)
        page.press("#discussInput", "Enter")
    page.wait_for_function(f"document.querySelectorAll('.discuss-message.assistant').length >= {count}")
    wait_for_discuss_answer(page, _answer_text(agent))
    page.wait_for_function("() => !_discussSnapshot.active_request_id && !_discussSnapshot.active_turn_id")
    return json.loads(req.value.post_data)["document"]


def start(page, server, agent, rel=SCENE_REL):
    open_scene(page, server, rel)
    page.evaluate("(agent) => showDiscussAgentTab(agent)", agent)
    page.wait_for_function("document.querySelector('#discussConnection').innerText.startsWith('Live')")


def check(page, agent, question, count, path, kind="scene", away=False):
    name, left = shown(page)
    assert (name, left) == (path, away)
    doc = sent(page, agent, question, count)
    assert doc == {"kind": kind, "path": path}
    # The footer still names the same document after the turn.
    assert shown(page) == (path, away)


@pytest.mark.parametrize("agent", ["codex", "claude", "agy"])
def test_chat_context_follows_scene_file_and_overview(page, server, agent):
    start(page, server, agent)
    check(page, agent, "First on the opening.", 1, SCENE_REL)

    # Moving to the next scene moves the chat with it.
    page.evaluate("navigateScene(1)")
    page.wait_for_function("rel => paths[curIdx] === rel", arg=NEXT_SCENE_REL)
    check(page, agent, "Now the walk.", 2, NEXT_SCENE_REL)

    # Back on the overview the chat keeps the last scene, and says so.
    page.evaluate("closeSceneModal()")
    page.wait_for_function("() => !document.documentElement.dataset.view")
    check(page, agent, "And from the overview.", 3, NEXT_SCENE_REL, away=True)

    # A file other than a scene is the chat's document while it is open.
    (server.root / "plans").mkdir(exist_ok=True)
    (server.root / "plans" / "research.md").write_text("# Research\n\nA note.\n", encoding="utf-8")
    page.goto(f"{server.base_url}/#/file/plans%2Fresearch.md")
    page.wait_for_selector("#filePreviewBody", state="visible")
    page.wait_for_function("() => !document.querySelector('#discussPanel').hidden")
    check(page, agent, "And the note.", 4, "plans/research.md", kind="file")


@pytest.mark.parametrize("agent", ["codex", "claude", "agy"])
def test_chat_context_for_new_and_reopened_conversations(page, server, agent):
    start(page, server, agent)
    check(page, agent, "Keep this earlier discussion.", 1, SCENE_REL)

    # A new conversation started on another scene is about that scene.
    page.evaluate("navigateScene(1)")
    page.wait_for_function("rel => paths[curIdx] === rel", arg=NEXT_SCENE_REL)
    page.locator("#discussNewConversation").click()
    confirm = page.locator("#discussNewConversationDialog button", has_text=re.compile("^(Start|New)"))
    if confirm.count():
        confirm.first.click()
    page.wait_for_function("() => !_discussSnapshot || !_discussSnapshot.messages.length")
    check(page, agent, "A fresh question.", 1, NEXT_SCENE_REL)

    # Reopening the earlier conversation from History keeps the chat on the
    # scene that is open, not the scene that conversation began on.
    page.locator("#discussHistory").click()
    page.locator(".discuss-history-row").filter(has_text="Keep this earlier discussion").first.click()
    page.wait_for_function("() => _discussSnapshot && _discussSnapshot.messages.some(m => (m.text || '').includes('Keep this earlier'))")
    count = page.evaluate("document.querySelectorAll('.discuss-message.assistant').length") + 1
    check(page, agent, "Back to the earlier one.", count, NEXT_SCENE_REL)


def group_shown(page):
    text = page.evaluate("() => document.querySelector('#sceneGroupPane .discuss-sees')?.textContent || ''")
    m = re.match(r"^(Last scene: )?(.*)$", text)
    return m.group(2), bool(m.group(1))


def group_sent(page, message):
    with page.expect_request(lambda r: r.method == "POST" and r.url.endswith("/group-run")
                             and '"submit"' in (r.post_data or "") and message in (r.post_data or "")) as req:
        page.locator("#groupInput").fill(message)
        page.locator("#groupSendBtn").click()
    _group_idle(page)
    return json.loads(req.value.post_data)["scene"]


def test_group_context_follows_the_open_scene(page, server):
    open_scene(page, server, SCENE_REL)
    page.evaluate("showScenePanelTab('group')")
    page.locator("#groupInput").wait_for()
    assert group_shown(page) == (SCENE_REL, False)
    assert group_sent(page, "On the opening.") == SCENE_REL

    page.evaluate("navigateScene(1)")
    page.wait_for_function("rel => paths[curIdx] === rel", arg=NEXT_SCENE_REL)
    page.wait_for_function("rel => document.querySelector('#sceneGroupPane .discuss-sees')?.dataset.scene === rel", arg=NEXT_SCENE_REL)
    assert group_shown(page) == (NEXT_SCENE_REL, False)
    assert group_sent(page, "On the walk.") == NEXT_SCENE_REL

    # The Group needs a scene: on the overview its tab steps aside rather
    # than run quietly on the scene that was left.
    page.evaluate("closeSceneModal()")
    page.wait_for_function("() => !document.documentElement.dataset.view")
    assert page.evaluate("document.querySelector('#sceneGroupPane').hidden")


def test_global_chat_on_a_plan_page_says_what_it_sends(page, server):
    open_scene(page, server)
    page.evaluate("""() => fetch('/api/plans/create', {method: 'POST', headers: pvHeaders(),
        body: JSON.stringify({title: 'Fix the annotated scene', scenes: ['ch01/03-annotated.md']})})""")
    page.evaluate("() => showDiscussAgentTab('codex')")
    page.wait_for_function("document.querySelector('#discussConnection').innerText.startsWith('Live')")
    check(page, "codex", "Before the plan.", 1, SCENE_REL)
    page.goto(f"{server.base_url}#/plan/PL-1001", wait_until="load")
    page.reload(wait_until="load")
    page.locator('#planPageRoot').get_by_role('button', name='Plan chat').click()
    switch = page.get_by_role('group', name='Conversation scope')
    switch.get_by_role('button', name=re.compile('^Global')).click()
    page.wait_for_function("() => _discussSnapshot && _discussSnapshot.messages.some(m => (m.text || '').includes('Before the plan'))")
    page.locator('#discussInput').fill('')
    count = page.evaluate("document.querySelectorAll('.discuss-message.assistant').length") + 1
    name, away = shown(page)
    doc = sent(page, "codex", "On the plan page, globally.", count)
    assert doc["path"] == name, (name, away, doc)


def test_a_chat_started_on_the_overview_names_what_it_sends(page, server):
    page.goto(server.base_url, wait_until="load")
    page.evaluate("() => showDiscussAgentTab('codex')")
    page.wait_for_function("document.querySelector('#discussConnection').innerText.startsWith('Live')")
    name, away = shown(page)
    doc = sent(page, "codex", "From the overview.", 1)
    assert doc["path"] == name


# A chat opened on a story view starts with that view, not with the scene the
# dock was last on, which is often the first scene of the book.

def sent_body(page, question, count):
    with page.expect_request(lambda r: r.method == "POST" and r.url.endswith("/questions")) as req:
        page.fill("#discussInput", question)
        page.press("#discussInput", "Enter")
    page.wait_for_function(f"document.querySelectorAll('.discuss-message.assistant').length >= {count}")
    wait_for_discuss_answer(page, "Fake answer")
    page.wait_for_function("() => !_discussSnapshot.active_request_id && !_discussSnapshot.active_turn_id")
    return json.loads(req.value.post_data)


def footer(page):
    return page.evaluate("() => document.querySelector('#discussPromptContextTrigger .discuss-sees-name')?.textContent || ''")


@pytest.mark.parametrize("tab,name", [("outline", "Outline"), ("analysis", "Analysis"), ("timeline", "Timeline"), ("links", "Links")])
def test_a_chat_on_a_story_view_starts_with_that_view(page, server, tab, name):
    start(page, server, "codex")
    page.evaluate("closeSceneModal()")
    page.click(f'#activityBar [data-tab="{tab}"]')
    page.wait_for_function("t => document.querySelector('#tab-' + t).classList.contains('active')", arg=tab)
    page.wait_for_function("n => document.querySelector('#discussPromptContextTrigger .discuss-sees-name')?.textContent === n", arg=name)
    body = sent_body(page, "What stands out here?", 1)
    assert body["view"] == {"note": f"On the {name} view, not in a scene.", "has_document": False}
    # No scene's frontmatter, beat map or neighbours go along.
    assert not any(body["prompt_context"].values())
    # The server is shared, so this scene's chat can hold earlier tests'
    # questions. Read this question's own record.
    prompt = page.evaluate("""() => (_discussSnapshot.messages.filter(m => m.role === 'user'
        && m.text.trim() === 'What stands out here?').pop() || {}).context_sent || null""")
    full = json.dumps(prompt or {})
    assert f"Where the writer is: On the {name} view" in full and "Open file:" not in full

    # Overview still carries on about the scene the chat was last on.
    page.click('#activityBar [data-tab="overview"]')
    page.wait_for_function("rel => document.querySelector('#discussPromptContextTrigger .discuss-sees-name')?.textContent === 'Last scene: ' + rel", arg=SCENE_REL)


def test_a_chat_on_arcs_starts_with_the_arc_and_the_dot_picked(page, server):
    from .conftest import ANNOTATED_SCENE_REL, LARGE_SCENE_REL
    from .test_arcs_e2e import _seed
    _seed(server)
    start(page, server, "codex")
    page.evaluate("closeSceneModal()")
    page.click('#activityBar [data-tab="arcs"]')
    page.wait_for_selector(".arcs-body > *")
    page.wait_for_function("() => document.querySelector('#discussPromptContextTrigger .discuss-sees-name')?.textContent === 'Arc: Patel and Rena \u00b7 Closeness'")
    body = sent_body(page, "Where does this arc sag?", 1)
    assert body["view"]["has_document"] is False
    assert 'the arc "Patel and Rena \u00b7 Closeness" (id pair in .proseview/arcs.json' in body["view"]["note"]
    assert "No dot is picked." in body["view"]["note"]

    page.locator(f'[data-key="dot:{LARGE_SCENE_REL}"]').click()
    page.wait_for_function("rel => document.querySelector('#discussPromptContextTrigger .discuss-sees-name')?.textContent === 'Arc: Patel and Rena \u00b7 Closeness \u00b7 ' + rel", arg=LARGE_SCENE_REL)
    body = sent_body(page, "Why does this one sit high?", 2)
    assert body["document"] == {"kind": "scene", "path": LARGE_SCENE_REL}
    assert body["view"]["has_document"] is True
    assert LARGE_SCENE_REL in body["view"]["note"] and ANNOTATED_SCENE_REL not in body["view"]["note"]


def menu(page):
    """Open the footer's context menu and read what it says it sends."""
    page.click("#discussPromptContextTrigger")
    page.wait_for_selector("#discussPromptContextPicker:not([hidden])")
    got = page.evaluate("""() => ({
        title: document.querySelector('#discussPromptContextAuto strong')?.textContent || '',
        note: document.querySelector('#discussPromptContextAuto .discuss-prompt-context-auto-note')?.textContent || '',
        rows: [...document.querySelectorAll('#discussPromptContextList:not([hidden]) .discuss-prompt-context-row')]
            .map(r => r.querySelector('.discuss-prompt-context-title').firstChild.textContent),
    })""")
    page.keyboard.press("Escape")
    page.wait_for_selector("#discussPromptContextPicker", state="hidden")
    return got


@pytest.mark.parametrize("tab,name", [("outline", "Outline"), ("analysis", "Analysis"), ("timeline", "Timeline"), ("links", "Links")])
def test_the_context_menu_on_a_story_view_offers_no_scene(page, server, tab, name):
    start(page, server, "codex")
    page.evaluate("closeSceneModal()")
    page.click(f'#activityBar [data-tab="{tab}"]')
    page.wait_for_function("n => document.querySelector('#discussPromptContextTrigger .discuss-sees-name')?.textContent === n", arg=name)
    got = menu(page)
    assert got["title"] == name and SCENE_REL not in got["title"] + got["note"]
    assert got["rows"] == []
    # Overview and Tasks keep the last scene, and their menu is that scene's.
    for other in ("overview", "tasks"):
        page.click(f'#activityBar [data-tab="{other}"]')
        page.wait_for_function("rel => document.querySelector('#discussPromptContextTrigger .discuss-sees-name')?.textContent === 'Last scene: ' + rel", arg=SCENE_REL)
        got = menu(page)
        assert got["title"].endswith(SCENE_REL) and "Scene beat map" in got["rows"]


def test_the_context_menu_on_arcs_is_the_arc_then_the_dot(page, server):
    from .conftest import LARGE_SCENE_REL
    from .test_arcs_e2e import _seed
    _seed(server)
    start(page, server, "codex")
    page.evaluate("closeSceneModal()")
    page.click('#activityBar [data-tab="arcs"]')
    page.wait_for_selector(".arcs-body > *")
    page.wait_for_function("() => document.querySelector('#discussPromptContextTrigger .discuss-sees-name')?.textContent.startsWith('Arc: ')")
    got = menu(page)
    assert got["title"] == "Arc: Patel and Rena \u00b7 Closeness" and got["rows"] == []
    assert "Sends which arc you are on" in got["note"] and SCENE_REL not in got["note"]
    # Turning a scene extra on elsewhere doesn't leak into an Arcs question.
    page.evaluate("() => { const s = discussPromptContextState(); s.beatmap = s.frontmatter = s.adjacent = true; renderDiscussContext(); }")
    assert page.evaluate("() => document.querySelector('#discussPromptContextTrigger .discuss-sees-badge') === null")
    body = sent_body(page, "How does it move?", 1)
    assert not any(body["prompt_context"].values()) and body["view"]["has_document"] is False

    page.locator(f'[data-key="dot:{LARGE_SCENE_REL}"]').click()
    got = menu(page)
    assert got["title"] == "Arc: Patel and Rena \u00b7 Closeness \u00b7 " + LARGE_SCENE_REL
    assert "Scene beat map" in got["rows"]
    body = sent_body(page, "And this scene?", 2)
    assert body["document"]["path"] == LARGE_SCENE_REL and body["prompt_context"]["beatmap"] is True


def test_the_context_menu_on_a_plan_offers_only_the_plan_file(page, server):
    page.goto(f"{server.base_url}/", wait_until="load")
    page.evaluate("""() => fetch('/api/plans/create', {method: 'POST', headers: pvHeaders(),
        body: JSON.stringify({title: 'A plan', scenes: []})})""")
    page.evaluate("() => showDiscussAgentTab('codex')")
    page.wait_for_function("document.querySelector('#discussConnection').innerText.startsWith('Live')")
    page.goto(f"{server.base_url}#/plan/PL-1001", wait_until="load")
    page.reload(wait_until="load")
    page.locator('#planPageRoot').get_by_role('button', name='Plan chat').click()
    page.wait_for_function("() => (document.querySelector('#discussPromptContextTrigger .discuss-sees-name')?.textContent || '').includes('plans/PL-1001.md')")
    got = menu(page)
    assert got["title"].endswith("plans/PL-1001.md") and got["rows"] == ["Full file text"]
