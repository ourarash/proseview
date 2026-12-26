"""Destructive actions name their target and confirm in place (24 Dec audit)."""

from __future__ import annotations

import pytest

pytest.importorskip("playwright.sync_api", reason="pip install -e '.[e2e]'")
from playwright.sync_api import expect  # noqa: E402

pytestmark = pytest.mark.e2e_browser


@pytest.fixture
def notes_server(tmp_path, agent_bin, fake_home):
    from .conftest import _start_server, _stop_server, _close_open_pages
    root = tmp_path / "book"
    for rel, text in {
        "manuscript/ch01/01-dock.md": "---\ntitle: Dock\n---\n\nThe very old lantern swung.\n",
        "manuscript/ch01/02-gate.md": "---\ntitle: Gate\n---\n\nA very quiet gate.\n",
        "notes/alice.md": "# Alice\n\nCurious.\n",
    }.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    (root / ".proseview.yaml").write_text("manuscript_subdir: manuscript\n", encoding="utf-8")
    server = _start_server(root, agent_bin, fake_home)
    try:
        yield server
    finally:
        _close_open_pages()
        _stop_server(server)


def _deletes(page):
    seen = []
    page.on("request", lambda r: seen.append(r.url) if r.method == "DELETE" else None)
    return seen


def test_history_follows_the_open_file_and_clear_asks_twice(page, notes_server):
    deletes = _deletes(page)
    page.goto(f"{notes_server.base_url}#/scene/ch01/01-dock.md", wait_until="load")
    page.wait_for_selector("#sceneProseHost .ProseMirror")
    page.evaluate("showScenePanelTab('history')")
    name = page.locator("#sceneHistoryTargetName")
    expect(name).to_have_text("01-dock.md")

    page.goto(f"{notes_server.base_url}#/file/notes/alice.md", wait_until="load")
    expect(name).to_have_text("alice.md")
    clear = page.locator("#sceneHistoryClearBtn")
    clear.click()
    expect(clear).to_have_text("Confirm clear history of alice.md")
    page.keyboard.press("Escape")
    expect(clear).to_have_text("Clear file history")
    assert deletes == []
    clear.click()
    clear.click()
    page.wait_for_function("() => document.getElementById('sceneHistoryClearBtn').textContent === 'Clear file history'")
    page.wait_for_timeout(300)
    assert len(deletes) == 1 and "notes%2Falice.md" in deletes[0], deletes

    # A hidden file keeps no history: nothing to clear.
    page.goto(f"{notes_server.base_url}#/file/.proseview.yaml", wait_until="load")
    expect(page.locator("#historyListContent")).to_contain_text("keeps no history")
    expect(clear).to_be_hidden()


def test_an_empty_replacement_says_delete_and_asks_twice(page, notes_server):
    page.goto(f"{notes_server.base_url}#/scene/ch01/01-dock.md", wait_until="load")
    page.wait_for_selector("#sceneProseHost .ProseMirror")
    page.evaluate("openBookReplace('')")
    page.fill("#replaceFind", "very")
    apply = page.locator("#replaceApplyBtn")
    expect(apply).to_have_text("Delete 2 matches")
    expect(page.locator("#replaceDeleteWarning")).to_be_visible()
    apply.click()
    expect(apply).to_have_text("Confirm delete 2 matches")
    manuscript = notes_server.root / "manuscript" / "ch01"
    assert "very" in (manuscript / "01-dock.md").read_text(encoding="utf-8")
    apply.click()
    expect(page.locator("#replaceStatus")).to_contain_text("Replaced 2 matches in 2 files")
    assert "very" not in (manuscript / "01-dock.md").read_text(encoding="utf-8")

    page.fill("#replaceFind", "lantern")
    page.fill("#replaceWith", "lamp")
    expect(apply).to_have_text("Replace 1 match")
    expect(page.locator("#replaceDeleteWarning")).to_be_hidden()


def test_clear_all_backups_asks_twice_in_place(page, notes_server):
    deletes = _deletes(page)
    page.goto(notes_server.base_url, wait_until="load")
    page.evaluate("openSettings()")
    page.evaluate("document.querySelector('#settingsPanelGeneral details.settings-advanced').open = true")
    button = page.locator('button[onclick="clearAllBackups(this)"]')
    button.scroll_into_view_if_needed()
    button.click()
    expect(button).to_have_text("Confirm: delete every backup")
    page.locator("#settingsPanelGeneral .settings-label").first.click()
    expect(button).to_have_text("Clear all backups…")
    assert deletes == []
    button.click()
    button.click()
    page.wait_for_timeout(300)
    assert any(url.endswith("/api/backups") for url in deletes), deletes


def test_an_update_to_proseview_asks_before_reloading_the_page(page, notes_server):
    """Proseview's own code changing (an update, or another session editing it)
    used to reload every open page at once; now it waits for the writer."""
    page.goto(f"{notes_server.base_url}#/scene/ch01/01-dock.md", wait_until="load")
    page.wait_for_selector("#sceneProseHost .ProseMirror")
    page.evaluate("window.__stillHere = true")
    # What the page does when the server says its scripts changed.
    page.evaluate("showAssetReloadBanner()")
    banner = page.locator("#assetReloadBanner")
    expect(banner).to_contain_text("Proseview was updated")
    page.wait_for_timeout(500)
    assert page.evaluate("window.__stillHere") is True
    expect(banner.get_by_role("button", name="Reload", exact=True)).to_be_visible()
