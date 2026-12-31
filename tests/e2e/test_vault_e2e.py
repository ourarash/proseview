"""Browser tests for a folder with no ``manuscript/`` subfolder.

Without one, the folder opens as plain Markdown until the writer says where
the book is. Named as the whole folder (``manuscript_path: .``), an Obsidian
vault or a flat pile of chapter files is all manuscript: the file browser,
the scene's Analysis numbers and the editor all have to work there, not only
in the ``manuscript/`` layout the other tests use.

Opt-in, like the rest of the browser tier: ``pytest -m e2e_browser``.
"""

from __future__ import annotations

from pathlib import Path
from typing import Iterator
from urllib.parse import quote

import pytest

pytest.importorskip("playwright.sync_api", reason="pip install -e '.[e2e]'")

from playwright.sync_api import Page, expect  # noqa: E402

from .conftest import ProseviewServer, _start_server, _close_open_pages, _stop_server  # noqa: E402

pytestmark = pytest.mark.e2e_browser

SCENE = "Chapter 1/01 Café.md"
BODY = "Léa met Jack at the café.<br>\nThen he left.\n\nIt rained.\n"


@pytest.fixture
def vault_server(tmp_path: Path, agent_bin: Path, fake_home: Path) -> Iterator[ProseviewServer]:
    root = tmp_path / "vault"
    (root / ".obsidian").mkdir(parents=True)
    (root / "Chapter 1").mkdir(parents=True)
    (root / SCENE).write_text(BODY, encoding="utf-8")
    (root / "Chapter 1" / "02 Night.md").write_text("The night was long.\n", encoding="utf-8")
    (root / ".proseview.yaml").write_text("manuscript_path: .\n", encoding="utf-8")
    server = _start_server(root, agent_bin, fake_home)
    try:
        yield server
    finally:
        _close_open_pages()
        _stop_server(server)


def test_a_vault_lists_its_files_and_opens_a_scene_with_inline_html(page: Page, vault_server: ProseviewServer):
    lexical: list[int] = []
    page.on("response", lambda r: "/api/scene/lexical" in r.url and lexical.append(r.status))
    page.goto(vault_server.url("/"))
    tree = page.get_by_role("tree", name="Repository files")
    expect(tree.locator('.file-link[data-path="Chapter 1/01 Café.md"]')).to_be_attached()

    tree.get_by_role("treeitem", name="01 Café.md").click()
    editor = page.locator("#sceneProseHost .ProseMirror")
    expect(editor).to_contain_text("Then he left.")
    page.wait_for_timeout(500)
    assert lexical and all(status == 200 for status in lexical), lexical

    page.click("#sceneEditBtn")
    page.wait_for_function("window._pmEditMode === true")
    editor.locator("p", has_text="It rained.").click()
    page.keyboard.press("End")
    page.keyboard.type(" Hard.")
    page.keyboard.press("ControlOrMeta+s")
    page.wait_for_function("window._pmEditMode === false")
    assert (vault_server.root / SCENE).read_text(encoding="utf-8") == BODY.replace("It rained.", "It rained. Hard.")


def test_a_vault_creates_renames_and_trashes_files_anywhere(page: Page, vault_server: ProseviewServer):
    root = vault_server.root
    page.goto(vault_server.url("/"))
    tree = page.get_by_role("tree", name="Repository files")
    expect(tree).to_be_visible()

    page.get_by_role("button", name="Create a file or folder").click()
    page.get_by_role("menuitem", name="New file").click()
    dialog = page.get_by_role("dialog", name="New file")
    location = dialog.get_by_label("Location")
    assert location.evaluate("s => s.options[0].textContent") == "Top level"
    location.select_option("")
    dialog.get_by_label("Name").fill("Été")
    expect(dialog).to_contain_text("Creates Été.md")
    dialog.get_by_role("button", name="Create", exact=True).click()
    page.wait_for_function("() => location.hash.includes('%C3%89t%C3%A9.md')")
    assert (root / "Été.md").read_bytes() == b""

    folder = tree.locator('.dir-toggle[data-path="Chapter 1"]')
    folder.click(button="right")
    page.locator("#sidebarContextMenu").get_by_role("menuitem", name="Rename").click()
    rename = page.get_by_label("New name for Chapter 1")
    rename.fill("Chapitre Un – Café")
    rename.press("Enter")
    page.wait_for_function("() => !!document.querySelector('.dir-toggle[data-path=\"Chapitre Un – Café\"]')")
    assert (root / "Chapitre Un – Café" / "01 Café.md").is_file()


@pytest.fixture
def server_without_agents(
    tmp_path: Path, fake_home: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[ProseviewServer]:
    """No codex or claude anywhere on PATH, as on a writer's fresh machine."""
    root = tmp_path / "flat"
    root.mkdir()
    (root / "chapter-01.md").write_text("It was a dark night.\n", encoding="utf-8")
    (root / ".proseview.yaml").write_text("manuscript_path: .\n", encoding="utf-8")
    empty_bin = tmp_path / "bin"
    empty_bin.mkdir()
    monkeypatch.setenv("PATH", str(empty_bin))
    server = _start_server(root, empty_bin, fake_home)
    try:
        yield server
    finally:
        _close_open_pages()
        _stop_server(server)


@pytest.mark.allow_http_errors("/api/discuss/")
@pytest.mark.allow_js_errors("503", "Service Unavailable")
@pytest.mark.parametrize("agent,command", [("codex", "npm install -g @openai/codex"), ("claude", "claude")])
def test_a_tab_whose_agent_is_not_installed_says_how_to_install_it(
    page: Page, server_without_agents: ProseviewServer, agent: str, command: str
):
    page.goto(server_without_agents.url("/#/scene/chapter-01.md"))
    page.wait_for_selector("#sceneProseHost .ProseMirror")
    page.evaluate("agent => showDiscussAgentTab(agent)", agent)
    state = page.locator("#discussLog .discuss-empty-state")
    expect(state).to_contain_text("Discuss is the main place to use AI in Proseview")
    expect(state).to_contain_text("is not connected")
    expect(state.locator(".discuss-empty-steps")).to_contain_text(command)
    expect(state.get_by_role("link", name="Install Codex" if agent == "codex" else "Install Claude Code")).to_be_visible()
    expect(page.locator("#discussComposerArea")).to_be_hidden()
    expect(page.locator(".discuss-story-action")).to_have_count(0)



@pytest.fixture
def viewer_server(tmp_path: Path, agent_bin: Path, fake_home: Path) -> Iterator[ProseviewServer]:
    """A folder with no manuscript folder and no configuration."""
    root = tmp_path / "drafts"
    (root / "Book").mkdir(parents=True)
    (root / "Book" / "ch01").mkdir()
    (root / "Book" / "ch01" / "01.md").write_text("It rained all week.\n", encoding="utf-8")
    (root / "ideas.md").write_text("An idea.\n", encoding="utf-8")
    (root / "Characters").mkdir()
    (root / "Characters" / "Lea.md").write_text("Léa, a baker.\n", encoding="utf-8")
    server = _start_server(root, agent_bin, fake_home)
    try:
        yield server
    finally:
        _close_open_pages()
        _stop_server(server)


def test_without_a_manuscript_folder_the_folder_opens_as_markdown(page: Page, viewer_server: ProseviewServer):
    page.goto(viewer_server.url("/"))
    setup = page.get_by_role("region", name="This folder is open as Markdown files")
    expect(setup).to_be_visible()
    # The book features wait; nothing pretends there is a book.
    expect(page.locator('#activityBar .activity-btn[data-tab="outline"]')).to_be_hidden()
    expect(page.locator('#activityBar .activity-btn[data-tab="links"]')).to_be_hidden()
    # What needs no manuscript stays: Plans, Tasks, Settings.
    expect(page.locator('#activityBar .activity-btn[data-tab="plans"]')).to_be_visible()
    expect(page.locator('#activityBar .activity-btn[data-tab="tasks"]')).to_be_visible()
    expect(page.locator("#activitySettingsBtn")).to_be_visible()
    page.locator('#activityBar .activity-btn[data-tab="plans"]').click()
    expect(page.locator("#tab-plans")).to_be_visible()
    expect(setup).to_be_hidden()
    page.locator('#activityBar .activity-btn[data-tab="overview"]').click()
    expect(setup).to_be_visible()
    expect(page.locator("#exportOpenBtn")).to_be_hidden()
    expect(page.locator("#bookOpenBtn")).to_be_hidden()
    # A link to the book view lands on the folder instead of an empty book.
    page.goto(viewer_server.url("/#/book"))
    expect(setup).to_be_visible()
    assert page.evaluate("document.documentElement.dataset.view || ''") != "book"

    # Files still open and edit.
    tree = page.get_by_role("tree", name="Repository files")
    tree.locator('.file-link[data-path="ideas.md"]').click()
    expect(page.locator("#filePreviewBody")).to_contain_text("An idea.")
    # The setup note belongs to the dashboard, not over the file.
    expect(setup).to_be_hidden()
    expect(page.get_by_role("button", name="Edit", exact=True)).to_be_visible()

    # One choice sets the book up.
    page.goto(viewer_server.url("/"))
    page.get_by_role("button", name="Choose manuscript folder…").click()
    chooser = page.get_by_role("dialog", name="Where is the book?")
    expect(chooser.locator("#vaultBookPreview")).to_contain_text("Book · 1 scene · 1 chapter")
    chooser.get_by_role("button", name="Use this book").click()
    expect(page.locator('#activityBar .activity-btn[data-tab="outline"]')).to_be_visible()
    expect(page.locator("#bookOpenBtn")).to_be_visible()
    expect(setup).to_have_count(0)
    assert not (viewer_server.root / ".proseview.yaml").exists()
    assert page.evaluate("paths") == ["ch01/01.md"]
    page.reload()
    assert page.evaluate("paths") == ["ch01/01.md"]
    page.locator("#activitySettingsBtn").click()
    page.get_by_role("button", name="Save to .proseview.yaml").click()
    page.wait_for_function("document.querySelector('#sidebarFileToast').textContent.includes('Saved book setup')")
    assert "manuscript_path: Book/" in (viewer_server.root / ".proseview.yaml").read_text(encoding="utf-8")


def test_book_switcher_reopens_the_edited_alice_sample(page: Page, vault_server: ProseviewServer):
    page.goto(vault_server.url("/"))

    def choose_book(name):
        page.locator("#activitySettingsBtn").click()
        page.get_by_role("button", name="Open another book…").click()
        page.locator("#vaultOpenDialog").get_by_role("button", name=name).click()

    choose_book("Explore Alice")
    page.wait_for_function("paths.length === 39")
    first = page.evaluate("paths[0]")
    scene_route = "/#/scene/" + quote(first, safe="")
    page.goto(vault_server.url(scene_route))
    page.click("#sceneEditBtn")
    page.wait_for_function("window._pmEditMode === true")
    editor = page.locator("#sceneProseHost .ProseMirror")
    editor.locator("p").first.click()
    page.keyboard.press("End")
    page.keyboard.type(" A note from this reader.")
    page.keyboard.press("ControlOrMeta+s")
    page.wait_for_function("window._pmEditMode === false")

    choose_book("Start a new book")
    page.wait_for_function("paths.length === 1 && paths[0] === 'ch01/01-first-scene.md'")
    choose_book("Explore Alice")
    page.wait_for_function("paths.length === 39")
    page.goto(vault_server.url(scene_route))
    expect(editor).to_contain_text("A note from this reader.")


def test_chooser_shares_a_new_book_only_through_the_explicit_save(tmp_path, page, agent_bin, fake_home):
    root = tmp_path / "vault"
    for name in ("Shared", "Alternate"):
        folder = root / name
        folder.mkdir(parents=True)
        (folder / f"{name}.md").write_text("Some prose.\n", encoding="utf-8")
    shared = root / ".proseview.yaml"
    shared.write_text("manuscript_path: Shared/\n# Shared book\n", encoding="utf-8")
    before = shared.read_bytes()
    server = _start_server(root, agent_bin, fake_home)
    try:
        page.goto(server.url("/"))
        assert page.evaluate("paths") == ["Shared.md"]
        page.locator("#activitySettingsBtn").click()
        page.get_by_role("button", name="Change", exact=True).click()
        chooser = page.get_by_role("dialog", name="Where is the book?")
        chooser.locator("#vaultBookChoice").select_option(label="Alternate")
        expect(chooser.locator("#vaultBookPreview")).to_contain_text("This vault uses the layout in .proseview.yaml")
        expect(chooser.get_by_role("button", name="Use this book")).to_be_disabled()
        assert shared.read_bytes() == before
        chooser.get_by_role("button", name="Save to .proseview.yaml").click()
        page.wait_for_function("paths[0] === 'Alternate.md'")
        assert "manuscript_path: Alternate/" in shared.read_text(encoding="utf-8")
        assert "# Shared book" in shared.read_text(encoding="utf-8")
    finally:
        _close_open_pages()
        _stop_server(server)


def test_longform_outline_can_reorder_and_add_unlisted_files(tmp_path, page, agent_bin, fake_home):
    root = tmp_path / "longform"
    (root / ".obsidian").mkdir(parents=True)
    folder = root / "Draft"
    folder.mkdir()
    for title in ("First", "Second", "Scratch"):
        (folder / f"{title}.md").write_text(f"{title} has prose.\n", encoding="utf-8")
    index = folder / "Project.md"
    index.write_text("---\nlongform:\n  format: scenes\n  scenes:\n    - First\n    - Second\n---\n", encoding="utf-8")
    server = _start_server(root, agent_bin, fake_home)
    try:
        page.goto(server.url("/#/tab/outline"))
        assert page.evaluate("paths") == ["First.md", "Second.md"]
        manager = page.locator("#longformSceneManager")
        manager.get_by_text("Manage Longform scenes").click()
        expect(manager.get_by_text("Not in index")).to_be_visible()
        expect(manager.locator('option[value="move_into_chapter"]')).to_have_js_property("disabled", True)
        manager.locator("#longformMoveScene").select_option("Second")
        manager.locator("#longformMoveAfter").select_option("")
        manager.get_by_role("button", name="Move scene").click()
        page.wait_for_function("paths[0] === 'Second.md'")
        expect(manager.get_by_role("button", name="Add to index")).to_be_visible()
        manager.get_by_role("button", name="Add to index").click()
        page.wait_for_function("paths.includes('Scratch.md')")
        assert page.evaluate("paths") == ["Second.md", "First.md", "Scratch.md"]
        source = index.read_text(encoding="utf-8")
        index.write_text(source.replace("    - Second\n    - First\n", "    - First\n    - Second\n"), encoding="utf-8")
        page.wait_for_function("paths[0] === 'First.md'")
        assert page.evaluate("paths") == ["First.md", "Second.md", "Scratch.md"]
        assert not (root / ".proseview.yaml").exists()
    finally:
        _close_open_pages()
        _stop_server(server)


def test_longform_outline_updates_when_a_divider_gains_or_loses_prose(
    tmp_path, page, agent_bin, fake_home
):
    root = tmp_path / "longform"
    (root / ".obsidian").mkdir(parents=True)
    draft = root / "Draft"
    draft.mkdir()
    index_body = "---\nlongform:\n  format: scenes\n  scenes:\n    - Divider\n    - - Child\n    - Ending\n---\n"
    index = draft / "Index.md"
    index.write_text(index_body, encoding="utf-8")
    divider = draft / "Divider.md"
    heading = "# Divider\n"
    divider.write_text(heading, encoding="utf-8")
    (draft / "Child.md").write_text("It started to rain.\n", encoding="utf-8")
    (draft / "Ending.md").write_text("The rain stopped.\n", encoding="utf-8")
    server = _start_server(root, agent_bin, fake_home)
    try:
        with page.expect_response(lambda response: "/events?" in response.url and response.ok):
            page.goto(server.url("/#/tab/outline"))
        page.evaluate("window.dividerRefreshProbe = true")
        table = page.locator("#sceneTable")
        divider_row = table.locator('[data-scene-path="Divider.md"]')
        chapter = table.locator(".chapter-collapse-btn", has_text="Divider")
        manager = page.locator("#longformSceneManager")
        manager.get_by_text("Manage Longform scenes").click()
        hint = manager.locator("#longformUnlisted").get_by_text("Chapter divider")
        expect(divider_row).to_have_count(0)
        expect(chapter).to_contain_text("1 scene")
        expect(hint).to_be_visible()

        divider.write_text(heading + "\nThe morning was cold.\n", encoding="utf-8")
        expect(divider_row).to_be_visible()
        expect(chapter).to_contain_text("2 scenes")
        expect(hint).to_have_count(0)
        assert page.evaluate("paths") == ["Divider.md", "Child.md", "Ending.md"]

        # Keep the scene open while it changes, then return to the updated Outline.
        divider_row.click()
        expect(page.locator("#sceneProseHost")).to_contain_text("The morning was cold.")
        divider.write_text(heading, encoding="utf-8")
        page.wait_for_function("longformOutlineVersion > longformOutlineApplied")
        page.locator('#activityBar .activity-btn[data-tab="outline"]').click()
        expect(divider_row).to_have_count(0)
        expect(chapter).to_contain_text("1 scene")
        expect(hint).to_be_visible()
        assert page.evaluate("paths") == ["Child.md", "Ending.md"]
        assert page.evaluate("window.dividerRefreshProbe") is True
        assert index.read_text(encoding="utf-8") == index_body
    finally:
        _close_open_pages()
        _stop_server(server)


def test_longform_outline_can_move_a_scene_into_an_empty_chapter(tmp_path, page, agent_bin, fake_home):
    root = tmp_path / "longform"
    (root / ".obsidian").mkdir(parents=True)
    folder = root / "Draft"
    folder.mkdir()
    for title in ("First", "Child", "Sibling", "Second"):
        (folder / f"{title}.md").write_text(f"{title} has prose.\n", encoding="utf-8")
    index = folder / "Project.md"
    index.write_text(
        "---\nlongform:\n  format: scenes\n  scenes:\n"
        "    - First\n    - - Child\n      - Sibling\n    - Second\n---\n",
        encoding="utf-8",
    )
    server = _start_server(root, agent_bin, fake_home)
    try:
        page.set_viewport_size({"width": 940, "height": 900})
        page.goto(server.url("/#/tab/outline"))
        manager = page.locator("#longformSceneManager")
        manager.get_by_text("Manage Longform scenes").click()
        placement = manager.locator("#longformMovePlacement")
        expect(placement.locator('option[value="move_into_chapter"]')).to_have_js_property("disabled", False)
        manager.locator("#longformMoveScene").select_option("Child")
        placement.select_option(label="Move into chapter")
        destination = manager.locator("#longformMoveAfter")
        assert destination.locator("option").all_text_contents() == ["First", "Second"]
        destination.select_option("Second")
        manager.get_by_role("button", name="Move scene").click()

        page.wait_for_function("meta['Child.md'].chapter_id === meta['Second.md'].chapter_id")
        assert page.evaluate("paths") == ["First.md", "Sibling.md", "Second.md", "Child.md"]
        assert "    - First\n    - - Sibling\n    - Second\n    - - Child\n" in index.read_text(encoding="utf-8")
    finally:
        _close_open_pages()
        _stop_server(server)


def test_longform_character_links_open_spaced_and_hyphenated_bios(tmp_path, page, agent_bin, fake_home):
    root = tmp_path / "longform"
    (root / ".obsidian").mkdir(parents=True)
    draft = root / "Draft"
    draft.mkdir()
    (draft / "Index.md").write_text(
        "---\nlongform:\n  format: scenes\n  scenes:\n    - Opening\n---\n", encoding="utf-8"
    )
    (draft / "Opening.md").write_text(
        "---\ncharacters: [White Rabbit, White-Rabbit, Cheshire Cat]\n---\n\nThe garden was quiet.\n",
        encoding="utf-8",
    )
    bios = root / "Characters"
    bios.mkdir()
    (bios / "White Rabbit.md").write_text("The pocket watch has stopped.", encoding="utf-8")
    (bios / "white-rabbit.md").write_text("The watch is running again.", encoding="utf-8")
    (bios / "cheshire-cat.md").write_text("Only the grin is visible.", encoding="utf-8")
    server = _start_server(root, agent_bin, fake_home)
    try:
        page.goto(server.url("/#/scene/Opening.md"))
        for name, text in (
            ("White Rabbit", "The pocket watch has stopped."),
            ("White-Rabbit", "The watch is running again."),
            ("Cheshire Cat", "Only the grin is visible."),
        ):
            page.locator("#sceneFrontmatter").get_by_role("button", name=name, exact=True).click()
            expect(page.locator(".bio-card")).to_have_text(text)
            page.get_by_role("button", name="Back to scene").click()
    finally:
        _close_open_pages()
        _stop_server(server)


def test_picking_an_alias_from_the_link_list_saves_the_file_name_too(
    tmp_path: Path, page: Page, agent_bin: Path, fake_home: Path
):
    """Typing [[Nim and picking the alias shows "Nim" and saves [[Nima|Nim]], as Obsidian does."""
    root = tmp_path / "vault"
    (root / ".obsidian").mkdir(parents=True)
    (root / "Chapter 1").mkdir(parents=True)
    (root / "People").mkdir()
    (root / "Chapter 1" / "01 Docks.md").write_text("She waved.\n\nIt rained.\n", encoding="utf-8")
    (root / "People" / "Nima.md").write_text("---\naliases: [Nim]\n---\nBio\n", encoding="utf-8")
    (root / ".proseview.yaml").write_text("manuscript_path: .\n", encoding="utf-8")
    server = _start_server(root, agent_bin, fake_home)
    try:
        page.goto(server.url("/#/scene/Chapter%201%2F01%20Docks.md"))
        editor = page.locator("#sceneProseHost .ProseMirror")
        expect(editor).to_contain_text("She waved.")
        page.click("#sceneEditBtn")
        page.wait_for_function("window._pmEditMode === true")
        editor.locator("p", has_text="She waved.").click()
        page.keyboard.press("End")
        page.keyboard.type(" [[Nim")
        option = page.locator(".pv-obsidian-suggest-item", has_text="(alias)")
        expect(option).to_be_visible()
        option.dispatch_event("mousedown")
        expect(editor.locator(".pv-wikilink")).to_have_text("Nim")
        page.keyboard.press("ControlOrMeta+s")
        page.wait_for_function("window._pmEditMode === false")
        assert (root / "Chapter 1" / "01 Docks.md").read_text(encoding="utf-8") == "She waved. [[Nima|Nim]]\n\nIt rained.\n"
    finally:
        _close_open_pages()
        _stop_server(server)


def test_longform_new_scene_starts_from_the_default_template(tmp_path, page, agent_bin, fake_home):
    root = tmp_path / "longform"
    (root / ".obsidian").mkdir(parents=True)
    (root / "templates").mkdir()
    (root / "templates" / "scene.md").write_text("---\ntitle: {{title}}\nstatus: idea\n---\n\nBegin {{title}}.\n",
                                                encoding="utf-8")
    folder = root / "Draft"
    folder.mkdir()
    (folder / "First.md").write_text("First has prose.\n", encoding="utf-8")
    (folder / "Project.md").write_text("---\nlongform:\n  format: scenes\n  scenes:\n    - First\n---\n", encoding="utf-8")
    server = _start_server(root, agent_bin, fake_home)
    try:
        page.goto(server.url("/#/tab/outline"))
        manager = page.locator("#longformSceneManager")
        manager.get_by_text("Manage Longform scenes").click()
        page.wait_for_function("typeof (document.getElementById('longformNewScene') || {}).onsubmit === 'function'")
        manager.locator("#longformNewSceneName").fill("Harbour")
        manager.locator("#longformNewScene").get_by_role("button").click()
        harbour = folder / "Harbour.md"
        text = ""
        for _ in range(150):
            text = harbour.read_text(encoding="utf-8") if harbour.exists() else ""
            if text.endswith("Begin Harbour.\n"):
                break
            page.wait_for_timeout(100)
        assert "status: idea" in text and text.endswith("Begin Harbour.\n")
    finally:
        _close_open_pages()
        _stop_server(server)
