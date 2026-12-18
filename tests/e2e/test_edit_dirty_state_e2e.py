"""Discard warnings reflect changes that remain, including after undo/redo."""

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import expect

from .test_browser_e2e import append_to_paragraph, open_scene, select_prose

pytestmark = pytest.mark.e2e_browser

PARAGRAPH = "The loft smelled of cold coffee"


def _edit(page, server):
    open_scene(page, server)
    page.keyboard.press("e")
    page.wait_for_function("() => _pmEditMode")


def _expect_clean(page):
    expect(page.locator(".scene-edit-save")).to_be_disabled()
    assert not page.locator("#modalTitle").evaluate("el => el.classList.contains('is-modified')")
    assert page.evaluate("""() => {
        const event = new Event('beforeunload', {cancelable: true});
        window.dispatchEvent(event);
        return !event.defaultPrevented;
    }""")


@pytest.mark.parametrize("leave", ["escape", "navigate", "save"])
def test_undoing_all_edits_leaves_without_a_warning_or_write(page, server, leave):
    before = server.scene_path().read_text()
    writes = []
    page.on("request", lambda r: writes.append(r.url) if r.url.endswith("/save-scene") else None)
    _edit(page, server)
    append_to_paragraph(page, PARAGRAPH, " A temporary edit.")
    page.keyboard.press("ControlOrMeta+z")
    page.wait_for_function("() => !_pmView.state.doc.textContent.includes('A temporary edit.')")
    _expect_clean(page)
    if leave == "navigate":
        page.get_by_role("button", name="Close scene and return to dashboard").first.click()
        page.wait_for_function("() => document.documentElement.dataset.view !== 'scene'")
    else:
        page.keyboard.press("Escape" if leave == "escape" else "ControlOrMeta+s")
        page.wait_for_function("() => !_pmEditMode")
    expect(page.get_by_role("dialog", name="Unsaved changes")).to_have_count(0)
    assert writes == []
    assert server.scene_path().read_text() == before


def test_redo_restores_the_warning_when_it_restores_an_edit(page, server):
    _edit(page, server)
    append_to_paragraph(page, PARAGRAPH, " Redo this change.")
    page.keyboard.press("ControlOrMeta+z")
    _expect_clean(page)
    page.keyboard.press("ControlOrMeta+Shift+z")
    expect(page.locator(".scene-edit-save")).to_be_enabled()
    page.keyboard.press("Escape")
    expect(page.get_by_role("dialog", name="Unsaved changes")).to_be_visible()


def test_undoing_formatting_clears_the_warning(page, server):
    _edit(page, server)
    select_prose(page, PARAGRAPH)
    page.keyboard.press("ControlOrMeta+b")
    expect(page.locator("#sceneProseHost strong")).to_contain_text(PARAGRAPH)
    expect(page.locator(".scene-edit-save")).to_be_enabled()
    page.keyboard.press("ControlOrMeta+z")
    _expect_clean(page)


def test_undoing_prose_keeps_frontmatter_changes_guarded_until_restored(page, server):
    _edit(page, server)
    frontmatter = page.get_by_label("Frontmatter (YAML)")
    original = frontmatter.input_value()
    frontmatter.fill(original + "\nundo_check: still unsaved")
    append_to_paragraph(page, PARAGRAPH, " Undo only this prose.")
    page.keyboard.press("ControlOrMeta+z")
    expect(page.locator(".scene-edit-save")).to_be_enabled()
    page.keyboard.press("Escape")
    dialog = page.get_by_role("dialog", name="Unsaved changes")
    expect(dialog).to_be_visible()
    dialog.get_by_role("button", name="Cancel").click()
    frontmatter.fill(original)
    _expect_clean(page)


def test_undo_to_the_latest_save_is_clean_and_undo_past_it_is_dirty(page, server):
    _edit(page, server)
    append_to_paragraph(page, PARAGRAPH, " The saved addition.")
    page.evaluate("saveSceneEdit(null, false)")
    page.wait_for_function("() => !_pmSaveInFlight && !_pmDirty")
    # A second typing gesture gets its own undo group after the save.
    page.wait_for_timeout(550)
    append_to_paragraph(page, PARAGRAPH, " The unsaved addition.")
    page.keyboard.press("ControlOrMeta+z")
    _expect_clean(page)
    assert "The saved addition." in server.scene_path().read_text()
    page.keyboard.press("ControlOrMeta+z")
    expect(page.locator(".scene-edit-save")).to_be_enabled()
    page.keyboard.press("Escape")
    expect(page.get_by_role("dialog", name="Unsaved changes")).to_be_visible()


@pytest.mark.parametrize("change", ["undo", "frontmatter"])
def test_changes_during_a_pending_save_remain_guarded(page, server, change):
    _edit(page, server)
    frontmatter = page.get_by_label("Frontmatter (YAML)")
    original = frontmatter.input_value()
    if change == "undo":
        append_to_paragraph(page, PARAGRAPH, " Submitted addition.")
    else:
        frontmatter.fill(original + "\nundo_check: submitted")
    page.evaluate("""() => {
        const realFetch = window.fetch.bind(window);
        window.fetch = function(input, init) {
            if (input === '/save-scene') {
                return new Promise(resolve => {
                    window.__releaseSave = () => realFetch(input, init).then(resolve);
                });
            }
            return realFetch(input, init);
        };
        saveSceneEdit(null, false);
    }""")
    if change == "undo":
        page.keyboard.press("ControlOrMeta+z")
    else:
        frontmatter.fill(original + "\nundo_check: newest")
    assert page.evaluate("_pmDirty && _pmSaveInFlight")
    assert page.evaluate("cancelSceneEdit()") is False
    page.evaluate("__releaseSave()")
    page.wait_for_function("() => !_pmSaveInFlight")
    expect(page.locator(".scene-edit-save")).to_be_enabled()
    assert page.evaluate("_pmEditMode && _pmDirty")
    if change == "undo":
        assert "Submitted addition." in server.scene_path().read_text()
        page.keyboard.press("ControlOrMeta+Shift+z")
        _expect_clean(page)
    else:
        expect(frontmatter).to_have_value(original + "\nundo_check: newest")
        assert "undo_check: submitted" in server.scene_path().read_text()
        assert "undo_check: newest" not in server.scene_path().read_text()
