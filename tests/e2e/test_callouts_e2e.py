"""Browser tests for callouts (``> [!letter] Title``) in the scene view.

A callout reads as a framed box with its title and its type's colour for the
current theme, apart from the TODO and note comments beside it; in edit mode
its type and title can be changed, the toolbar makes one, and a save writes
the Markdown back with only the edited lines changed.

Opt-in, like the rest of the browser tier: ``pytest -m e2e_browser``.
"""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Iterator

import pytest

pytest.importorskip("playwright.sync_api", reason="pip install -e '.[e2e]'")

from playwright.sync_api import Page, expect  # noqa: E402

from .conftest import REPO_ROOT, ProseviewServer, _start_server, _stop_server  # noqa: E402

pytestmark = pytest.mark.e2e_browser

DEMO = REPO_ROOT / "fixtures" / "demo-book"
SCENE_REL = "ch01%2F04-letter.md"
BODY = """She found the letter folded inside the atlas.

> [!letter] A letter, undated
> Mara, if you are reading this,
> the boat has gone without me.
>
> — T.

<!-- TODO: check the boat's name -->

> Every harbour keeps one ghost.

> [!NOTE]
> An untitled box.

Her phone buzzed twice on the table.
"""
SCENE = "---\ntitle: The Letter\n---\n\n" + BODY
COLOURS = """
callouts:
  letter:
    background:
      graphite-light: "#f7f1e6"
      graphite-dark: "#2e2a24"
"""


@pytest.fixture
def callout_server(tmp_path: Path, agent_bin: Path, fake_home: Path) -> Iterator[ProseviewServer]:
    root = tmp_path / "alice"
    shutil.copytree(DEMO, root, ignore=shutil.ignore_patterns("exports", ".proseview"))
    with (root / ".proseview.yaml").open("a", encoding="utf-8") as config:
        config.write(COLOURS)
    (root / "manuscript" / "ch01" / "04-letter.md").write_text(SCENE, encoding="utf-8")
    server = _start_server(root, agent_bin, fake_home)
    try:
        yield server
    finally:
        _stop_server(server)


def _open(page: Page, server: ProseviewServer, theme: str = "graphite-light") -> None:
    page.goto(server.url(f"/#/scene/{SCENE_REL}"), wait_until="load")
    page.wait_for_function("() => !!window._PM")
    page.evaluate("(theme) => selectTheme(theme)", theme)
    page.wait_for_selector("#sceneProseHost .ProseMirror .pv-callout")


def _scene(server: ProseviewServer) -> Path:
    return server.root / "manuscript" / "ch01" / "04-letter.md"


@pytest.mark.parametrize(("theme", "colour", "note"), [
    ("graphite-light", "rgb(247, 241, 230)", "rgb(242, 242, 240)"),
    ("graphite-dark", "rgb(46, 42, 36)", "rgb(34, 43, 48)"),
])
def test_a_callout_reads_as_a_box_in_its_themes_colour(
    page: Page, callout_server: ProseviewServer, theme: str, colour: str, note: str,
):
    _open(page, callout_server, theme)
    prose = page.locator("#sceneProseHost .ProseMirror")
    letter = prose.locator('.pv-callout[data-callout="letter"]')
    expect(letter.locator(".pv-callout-title")).to_have_text("A letter, undated")
    expect(letter).to_contain_text("Mara, if you are reading this, the boat has gone without me.")
    assert letter.evaluate("el => getComputedStyle(el).backgroundColor") == colour
    # GitHub's types bring the theme's own colour, with nothing in the config.
    untitled = prose.locator('.pv-callout[data-callout="note"]')
    assert untitled.evaluate("el => getComputedStyle(el).backgroundColor") == note
    # No title: nothing printed for the type, and the title line takes no room.
    expect(untitled.locator(".pv-callout-title")).to_be_hidden()
    expect(untitled.locator(".pv-callout-type")).to_be_hidden()
    expect(untitled.locator("p:not(.pv-callout-title)")).to_have_text("An untitled box.")
    # The quotation and the TODO are still themselves, not boxes.
    expect(prose.locator("blockquote p")).to_have_text("Every harbour keeps one ghost.")
    expect(prose.locator(".pm-annotation-todo")).to_have_count(1)
    assert "[!" not in prose.inner_text()


def test_editing_a_callout_saves_only_the_changed_lines(page: Page, callout_server: ProseviewServer):
    _open(page, callout_server)
    page.click("#sceneEditBtn")
    page.wait_for_function("() => window._pmEditMode === true")
    prose = page.locator("#sceneProseHost .ProseMirror")
    letter = prose.locator('.pv-callout[data-callout="letter"]')

    letter.locator("p", has_text="— T.").click()
    page.keyboard.press("End")
    page.keyboard.type(" Burn this.")
    kind = letter.get_by_label("Callout type")
    expect(kind).to_have_value("letter")
    # Focused, the field empties so the browser offers every type, not
    # just those matching "letter"; leaving it empty keeps the type.
    kind.focus()
    expect(kind).to_have_value("")
    expect(kind).to_have_attribute("placeholder", "letter")
    assert page.locator("#calloutTypeOptions option").evaluate_all("els => els.map(e => e.value)") == [
        "note", "tip", "important", "warning", "caution", "letter",
    ]
    kind.blur()
    expect(kind).to_have_value("letter")
    kind.fill("note-to-self")
    kind.press("Enter")
    expect(prose.locator('.pv-callout[data-callout="note-to-self"]')).to_have_count(1)
    page.keyboard.press("ControlOrMeta+s")

    page.wait_for_function("() => window._pmEditMode === false")
    assert _scene(callout_server).read_text(encoding="utf-8") == SCENE.replace(
        "[!letter]", "[!note-to-self]").replace("> — T.", "> — T. Burn this.")


def test_the_toolbar_wraps_a_paragraph_in_a_callout_with_a_title(page: Page, callout_server: ProseviewServer):
    _open(page, callout_server)
    page.click("#sceneEditBtn")
    page.wait_for_function("() => window._pmEditMode === true")
    prose = page.locator("#sceneProseHost .ProseMirror")

    prose.locator("p", has_text="Her phone buzzed").click(click_count=3)
    page.get_by_role("button", name="Callout", exact=True).click()
    box = prose.locator(".pv-callout").last
    expect(box.locator(".pv-callout-title")).to_have_class("pv-callout-title is-empty")
    page.keyboard.type("Jonah, 11:42 pm")
    page.keyboard.press("ControlOrMeta+s")

    page.wait_for_function("() => window._pmEditMode === false")
    assert _scene(callout_server).read_text(encoding="utf-8") == SCENE.replace(
        "Her phone buzzed twice on the table.\n", "> [!note] Jonah, 11:42 pm\n> Her phone buzzed twice on the table.\n")


def test_insert_and_edit_an_email_inline(page: Page, callout_server: ProseviewServer):
    page.set_viewport_size({"width": 950, "height": 760})
    _open(page, callout_server, "graphite-dark")
    page.click("#sceneEditBtn")
    page.wait_for_function("() => window._pmEditMode === true")
    prose = page.locator("#sceneProseHost .ProseMirror")
    prose.locator("p", has_text="Her phone buzzed").click(click_count=3)
    page.locator("#sceneEditFormat").get_by_role("button", name="Insert email").click()
    email = prose.locator('.pv-callout[data-callout="email"]')
    header = email.locator(".pv-email-header")
    expect(header.locator(".pv-email-label")).to_have_text(["Subject:", "From:", "To:"])
    expect(email.locator(".pv-callout-title")).to_be_hidden()
    page.keyboard.type("The spare key")
    page.keyboard.press("ArrowDown")
    page.keyboard.type("Lena Ortiz")
    page.keyboard.press("ArrowDown")
    page.keyboard.type("Sam Reed")
    page.keyboard.press("Shift+Enter")
    page.keyboard.type("Date: March 3")
    expect(header.locator(".pv-email-label")).to_have_text(["Subject:", "From:", "To:", "Date:"])
    expect(header.locator(".pv-email-subject")).to_have_text("The spare key")
    page.keyboard.press("ControlOrMeta+s")
    page.wait_for_function("() => window._pmEditMode === false")
    expected = "> [!email]\n> Subject: The spare key\\\n> From: Lena Ortiz\\\n> To: Sam Reed\\\n> Date: March 3\n>\n> Her phone buzzed twice on the table.\n"
    assert _scene(callout_server).read_text(encoding="utf-8") == SCENE.replace("Her phone buzzed twice on the table.\n", expected)
    page.reload()
    expect(header).to_contain_text("Lena Ortiz")
    expect(header.locator(".pv-email-subject-label")).to_have_css("display", "inline-block")
    expect(header.locator(".pv-email-subject")).to_have_text("The spare key")
    assert header.evaluate("""el => {
        const label = el.querySelector('.pv-email-subject-label');
        const subject = el.querySelector('.pv-email-subject');
        const labelBox = label.getBoundingClientRect();
        const subjectBox = subject.getBoundingClientRect();
        return labelBox.right <= subjectBox.left && labelBox.top < subjectBox.bottom
            && subjectBox.top < labelBox.bottom
            && parseFloat(getComputedStyle(subject).fontSize) > parseFloat(getComputedStyle(label).fontSize);
    }""")
    expect(email.locator("p").last).to_have_text("Her phone buzzed twice on the table.")


def test_insert_a_blank_email_from_the_edit_bar(page: Page, callout_server: ProseviewServer):
    page.set_viewport_size({"width": 390, "height": 780})
    _open(page, callout_server)
    page.click("#sceneEditBtn")
    prose = page.locator("#sceneProseHost .ProseMirror")
    prose.locator("p", has_text="Her phone buzzed").click()
    page.locator("#sceneEditEmailBtn").click()
    email = prose.locator('.pv-callout[data-callout="email"]')
    expect(email.locator(".pv-email-header")).to_be_visible()
    assert "Her phone buzzed" not in email.inner_text()
    body = email.locator(".pv-callout-body > p").last
    body.click()
    page.keyboard.type("The spare key is under the blue pot.")
    expect(page.locator("#sceneEditBar").get_by_role("button", name="Save", exact=True)).to_be_in_viewport()
    page.keyboard.press("ControlOrMeta+s")
    page.wait_for_function("() => window._pmEditMode === false")
    expect(email).to_contain_text("The spare key is under the blue pot.")


def test_typewriter_lamp_follows_the_email_subject_and_body(page: Page, callout_server: ProseviewServer):
    page.emulate_media(reduced_motion='reduce')
    _open(page, callout_server, 'graphite-dark')
    page.evaluate("setSceneToolbarMode('pinned')")
    page.locator('#sceneEditBtn').click()
    page.locator('#sceneAppearanceBtn').click()
    page.locator('#modalTypewriterLampBtn').click()
    page.keyboard.press('Escape')

    host = page.locator('#sceneProseHost')
    host.locator('p', has_text='Her phone buzzed').click()
    page.locator('#sceneEditEmailBtn').click()
    email = host.locator('.pv-callout[data-callout="email"]')
    beam = email.locator(':scope > .typewriter-lamp-layer .typewriter-lamp-beam')
    carriage = email.locator('.typewriter-lamp-carriage')
    expect(beam).to_be_visible()
    start = carriage.bounding_box()['x']
    page.keyboard.type('The spare key')
    expect(email.locator('.pv-email-subject')).to_have_text('The spare key')
    page.wait_for_function("""start => {
        const lamp = document.querySelector('[data-callout="email"] .typewriter-lamp-carriage');
        return lamp && lamp.getBoundingClientRect().left > start;
    }""", arg=start)

    email.locator('.pv-callout-body > p').last.click()
    page.keyboard.type('Under the blue pot.')
    expect(email).to_contain_text('Under the blue pot.')
    page.wait_for_function("""() => {
        const caret = _pmView.coordsAtPos(_pmView.state.selection.head);
        const lamp = document.querySelector('[data-callout="email"] .typewriter-lamp-carriage').getBoundingClientRect();
        return Math.abs(lamp.left + lamp.width / 2 - caret.left) < 2 && lamp.top >= caret.top;
    }""")

    host.locator('p', has_text='She found the letter').click()
    expect(host.locator(':scope > .typewriter-lamp-layer .typewriter-lamp-beam')).to_be_visible()
    expect(beam).to_have_count(0)
    page.keyboard.press('ControlOrMeta+s')
    page.wait_for_function('() => !_pmEditMode')
    expect(email.locator('.pv-email-subject')).to_have_text('The spare key')
    expect(email).to_contain_text('Under the blue pot.')


@pytest.mark.parametrize(("header", "width"), [
    ("> [!letter] A letter\n", 1250),
    ("> [!email]\n> From: Lena Ortiz\n> Subject: The spare key\n>\n", 390),
])
def test_callout_gutter_opens_its_source_and_wraps_only_the_body(page, callout_server, header, width):
    message = "I left it under the blue pot beside the back door. The cat keeps knocking the pot over, so please pick up the key before she gets out."
    front = "---\ntitle: The Letter\n---\n\nBefore the message.\n\n"
    after = "\n\nAfter the message.\n"
    source = header + "> " + message
    path = _scene(callout_server)
    path.write_text(front + source + after, encoding="utf-8")
    callout_server.restart()
    page.set_viewport_size({"width": width, "height": 800})
    _open(page, callout_server, "graphite-dark")

    box = page.locator("#sceneProseHost .pv-callout")
    gutter = box.locator(".source-wrap-gutter")
    first_line = front.count("\n") + 1
    expect(gutter).to_have_accessible_name(f"Inspect Markdown source at line {first_line}")
    expect(gutter.locator(".source-wrap-line").last).to_have_attribute("data-source-line", str(first_line + source.count("\n")))
    gutter.click()
    panel = page.get_by_role("region", name="Callout Markdown source")
    assert panel.locator("code").text_content() == source

    panel.get_by_role("button", name="Rewrap this callout").click()
    expect(panel.get_by_role("status")).to_have_text("Callout rewrapped · 0 words changed")
    wrapped = path.read_text(encoding="utf-8")
    wrapped_source = wrapped.removeprefix(front).removesuffix(after)
    assert wrapped == front + wrapped_source + after
    assert wrapped_source.startswith(header)
    assert all(row.startswith("> ") and len(row) <= 80 for row in wrapped_source[len(header):].splitlines())
    assert "\n> " in wrapped_source[len(header):]
    expect(gutter.locator(".source-wrap-line").last).to_have_attribute("data-source-line", str(first_line + wrapped_source.count("\n")))

    panel.get_by_role("button", name="Edit callout Markdown").press("Enter")
    editor = panel.get_by_role("textbox", name="Callout Markdown")
    edited = wrapped_source.replace("blue pot", "green pot")
    editor.fill(edited)
    panel.get_by_role("button", name="Save callout").click()
    expect(box).to_contain_text("green pot")
    assert path.read_text(encoding="utf-8") == front + edited + after
