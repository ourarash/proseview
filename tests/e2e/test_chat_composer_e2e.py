"""Rich prompts and clipboard images reach the agent through every composer."""
import base64
import json

import pytest

pytest.importorskip("playwright.sync_api")

from .test_browser_e2e import _wait_until, open_scene
from .test_btw_e2e import _open_discuss_agent

pytestmark = pytest.mark.e2e_browser
PNG = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jK1sAAAAASUVORK5CYII="


def paste_png(editor):
    editor.evaluate("""(el, data) => {
        const transfer = new DataTransfer();
        transfer.items.add(new File([Uint8Array.from(atob(data), c => c.charCodeAt(0))], 'Clipboard.png', {type: 'image/png'}));
        el.dispatchEvent(new ClipboardEvent('paste', {clipboardData: transfer, bubbles: true, cancelable: true}));
    }""", PNG)


@pytest.mark.parametrize("chat", ["main", "group", "side"])
def test_formatted_prompt_and_pasted_image_are_sent_together(page, server, chat):
    open_scene(page, server)
    _open_discuss_agent(page, "codex")
    if chat == "group":
        page.evaluate("showScenePanelTab('group')")
        input_id, send_id = "groupInput", "groupSendBtn"
    elif chat == "side":
        page.evaluate("newBtwTab()")
        input_id, send_id = "btwInput", "btwSendBtn"
    else:
        input_id, send_id = "discussInput", "discussSend"
    box = page.locator("#" + input_id)
    composer = box.locator("..")
    editor = composer.locator(".chat-rich-content")
    editor.click()
    page.keyboard.insert_text("Check ")
    page.keyboard.press("ControlOrMeta+b")
    page.keyboard.insert_text("this image")
    page.keyboard.press("ControlOrMeta+b")
    page.keyboard.press("Shift+Enter")
    composer.get_by_role("button", name="Bulleted list", exact=True).click()
    page.keyboard.insert_text("First detail")
    page.keyboard.press("Shift+Enter")
    page.keyboard.insert_text("Second detail")
    assert editor.locator("strong").inner_text() == "this image"
    assert editor.locator("li").count() == 2
    held = []
    if chat == "group":
        page.route("**/api/discuss/chat-images", lambda route: held.append(route))
    paste_png(editor)
    if chat == "group":
        _wait_until(lambda: editor.locator(".chat-prompt-image").count() == 1 and len(held) == 1)
        page.evaluate("renderSceneGroupPane()")
        assert editor.locator(".chat-prompt-image").count() == 1
        held[0].continue_()
    page.wait_for_function("""id => {
        const el=document.getElementById(id);
        return el.value.includes('/api/discuss/chat-images/') && !el._chatRich.pending();
    }""", arg=input_id)
    preview = editor.locator(".chat-prompt-image img")
    page.wait_for_function("img => img.complete && img.naturalWidth > 0", arg=preview.element_handle())
    markdown = box.input_value()
    assert "**this image**" in markdown
    assert "First detail" in markdown and "Second detail" in markdown
    image_url = preview.get_attribute("src")
    assert page.request.get(server.base_url + image_url).body() == base64.b64decode(PNG)
    page.reload()
    page.wait_for_function("() => !!window._PM")
    if chat == "group":
        page.evaluate("showScenePanelTab('group')")
    else:
        _open_discuss_agent(page, "codex")
        if chat == "side":
            page.locator("#btwSplitPane").wait_for(state="visible")
    page.wait_for_function("id => document.getElementById(id)?.value.includes('/api/discuss/chat-images/')", arg=input_id)
    assert editor.locator("strong").inner_text() == "this image"
    assert editor.locator("li").count() == 2
    assert editor.locator(".chat-prompt-image img").get_attribute("src") == image_url
    page.locator("#" + send_id).click()
    log = server.home / "fake-codex-received.jsonl"
    def received_image():
        if not log.exists():
            return False
        return any(item.get("type") == "localImage"
                   for line in log.read_text().splitlines()
                   for item in json.loads(line).get("params", {}).get("input", []))
    _wait_until(received_image)
    # The composer empties when the answer to the send request arrives.
    _wait_until(lambda: box.input_value() == "")
    if chat == "side":
        assert page.locator("#btwTabPanel .btw-question-text strong").inner_text() == "this image"
        assert page.locator("#btwTabPanel .btw-question-text img").get_attribute("src") == image_url


def test_markdown_and_formatted_clipboard_text_render_in_the_prompt(page, server):
    open_scene(page, server)
    _open_discuss_agent(page, "codex")
    editor = page.locator("#discussComposerArea .chat-rich-content")
    editor.click()
    page.keyboard.type("**Bold** ")
    assert editor.locator("strong").inner_text() == "Bold"
    page.keyboard.press("ControlOrMeta+a")
    editor.evaluate("""el => {
        const transfer = new DataTransfer();
        transfer.setData('text/html', '<p><em>Italic</em> paragraph</p><ul><li>A bullet</li></ul>');
        transfer.setData('text/plain', 'Italic paragraph\\nA bullet');
        el.dispatchEvent(new ClipboardEvent('paste', {clipboardData: transfer, bubbles: true, cancelable: true}));
    }""")
    assert editor.locator("em").inner_text() == "Italic"
    assert editor.locator("li").inner_text() == "A bullet"
    assert "Italic" in page.locator("#discussInput").input_value()


def test_text_typed_while_a_message_is_being_sent_is_kept(page, server):
    open_scene(page, server)
    _open_discuss_agent(page, "codex")
    held = []
    page.route("**/questions", lambda route: held.append(route))
    page.fill("#discussInput", "First question")
    page.click("#discussSend")
    _wait_until(lambda: len(held) == 1)
    page.fill("#discussInput", "A second thought")
    with page.expect_response("**/questions"):
        held[0].continue_()
    page.wait_for_function("() => !document.getElementById('discussSend').disabled")
    assert page.input_value("#discussInput") == "A second thought"

    # Text added after the message being sent stays, without the sent part.
    page.click("#discussSend")
    _wait_until(lambda: len(held) == 2)
    page.fill("#discussInput", "A second thought and a third")
    with page.expect_response("**/questions"):
        held[1].continue_()
    page.wait_for_function("() => !document.getElementById('discussSend').disabled")
    assert page.input_value("#discussInput") == "and a third"


def test_pending_image_blocks_sending_and_can_be_removed(page, server):
    open_scene(page, server)
    _open_discuss_agent(page, "codex")
    editor = page.locator("#discussComposerArea .chat-rich-content")
    editor.click()
    page.keyboard.insert_text("Keep my draft.")
    held, questions = [], []
    page.route("**/api/discuss/chat-images", lambda route: held.append(route))
    page.on("request", lambda request: questions.append(request)
            if request.method == "POST" and request.url.endswith("/questions") else None)
    paste_png(editor)
    _wait_until(lambda: editor.locator(".chat-prompt-image").count() == 1 and bool(held))
    assert page.locator("#discussSend").get_attribute("aria-disabled") == "true"
    editor.press("Enter")
    assert not questions
    editor.get_by_role("button", name="Remove image", exact=True).click()
    with page.expect_response("**/api/discuss/chat-images"):
        held[0].continue_()
    assert editor.locator(".chat-prompt-image").count() == 0
    assert page.locator("#discussInput").input_value() == "Keep my draft."
    assert page.evaluate("chatInputReady(document.getElementById('discussInput'))")


def test_prompt_grows_with_content_and_keeps_a_manually_dragged_height(page, server):
    open_scene(page, server)
    _open_discuss_agent(page, "codex")
    editor = page.locator("#discussComposerArea .chat-rich-content")
    box = page.locator("#discussInput")
    editor.click()
    initial = box.bounding_box()["height"]
    page.keyboard.insert_text("First line")
    for _ in range(7):
        editor.press("Shift+Enter")
        page.keyboard.insert_text("Another paragraph")
    page.wait_for_function("height => document.getElementById('discussInput').offsetHeight > height + 20", arg=initial)
    rect = box.bounding_box()
    x, y = rect["x"] + rect["width"] / 3, rect["y"] + 1
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x, y + 35, steps=5)
    page.mouse.up()
    dragged = box.bounding_box()["height"]
    assert dragged < rect["height"] - 20
    editor.press("ControlOrMeta+End")
    editor.press("Shift+Enter")
    page.keyboard.insert_text("Keep the height I chose.")
    page.wait_for_function("() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))")
    assert abs(box.bounding_box()["height"] - dragged) < 2


def test_rich_prompt_keeps_history_drafts_and_file_mentions(page, server):
    open_scene(page, server)
    _open_discuss_agent(page, "codex")
    editor = page.locator("#discussComposerArea .chat-rich-content")
    box = page.locator("#discussInput")
    editor.click()
    page.keyboard.insert_text("An earlier prompt")
    editor.press("Enter")
    page.wait_for_function("() => !document.getElementById('discussInput').value")
    page.keyboard.insert_text("Keep this unsent draft")
    editor.press("ControlOrMeta+Home")
    editor.press("ArrowUp")
    assert box.input_value() == "An earlier prompt"
    editor.press("ArrowDown")
    assert box.input_value() == "Keep this unsent draft"
    editor.press("ControlOrMeta+a")
    editor.press("Backspace")
    page.keyboard.type("@manuscript/ch01/02")
    page.locator("#discussContextPicker").wait_for(state="visible")
    editor.press("Tab")
    page.keyboard.insert_text("check this")
    assert "@manuscript/ch01/02-walk.md check this" in box.input_value()
    assert editor.locator(".discuss-mention").count() >= 1
