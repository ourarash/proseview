"""Playwright browser tests for the Source Control sidebar."""

from __future__ import annotations

import os
import re
import stat
import subprocess
import sys
from pathlib import Path

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import expect

from .test_browser_e2e import _track_event_sources

pytestmark = pytest.mark.e2e_browser


def _git(args: list[str], cwd: Path) -> None:
    env = {
        **os.environ,
        "GIT_AUTHOR_NAME": "Test Writer",
        "GIT_AUTHOR_EMAIL": "writer@example.com",
        "GIT_COMMITTER_NAME": "Test Writer",
        "GIT_COMMITTER_EMAIL": "writer@example.com",
        "GIT_TERMINAL_PROMPT": "0",
    }
    subprocess.run(["git", *args], cwd=cwd, env=env, check=True, capture_output=True)


def _init_git_server(server) -> Path:
    root = server.root
    if not (root / ".git").exists():
        _git(["init", "-q", "-b", "main"], root)
        _git(["config", "user.name", "Test Writer"], root)
        _git(["config", "user.email", "writer@example.com"], root)
        gi = root / ".gitignore"
        if not gi.exists():
            gi.write_text(".proseview/\n", encoding="utf-8")
        _git(["add", "."], root)
        _git(["commit", "-q", "-m", "Seed e2e book"], root)
        server.restart()
    return root


def _open_sc(page, server):
    page.set_viewport_size({"width": 1360, "height": 860})
    page.goto(f"{server.base_url}#/tab/overview", wait_until="load")
    btn = page.locator("#activitySourceControlBtn")
    expect(btn).to_be_visible()
    btn.click()
    expect(page.locator("#sidebarSourceControl")).to_be_visible()


def test_source_control_reviews_and_stages_the_selection(page, server):
    root = _init_git_server(server)
    for number in range(1, 5):
        (root / f"selection-{number}.md").write_text(f"Draft {number}.\n", encoding="utf-8")

    _open_sc(page, server)
    changes = page.locator('.git-sc-section[data-kind="changes"]')
    first = changes.get_by_role("checkbox", name="Select selection-1.md")
    third = changes.locator('[data-path="selection-3.md"] .git-sc-row-main')
    first.check()
    third.click(modifiers=["Meta" if sys.platform == "darwin" else "Control"])
    expect(changes.locator(".git-sc-selection")).to_contain_text("2 selected")

    third.focus()
    page.evaluate("async () => { await refreshSourceControl(); }")
    expect(first).to_be_checked()
    expect(third).to_be_focused()
    changes.get_by_role("button", name="Review 2 files").click()
    expect(page.locator("#diffModalTitle")).to_have_text("selection-1.md")
    expect(page.locator("#diffFileLabel")).to_have_text("File 1 of 2")
    page.locator("#diffNextFile").click()
    expect(page.locator("#diffModalTitle")).to_have_text("selection-3.md")
    expect(page.locator("#diffNextFile")).to_be_disabled()

    third.press("Shift+F10")
    page.get_by_role("menuitem", name="Stage 2 files").click()
    staged = page.locator('.git-sc-section[data-kind="staged"]')
    expect(staged.locator(".git-sc-row")).to_have_count(2)
    expect(changes.locator(".git-sc-row")).to_have_count(2)
    heading = staged.locator(".git-sc-section-title")
    heading.click()
    expect(heading).to_have_attribute("aria-expanded", "false")
    page.evaluate("async () => { await refreshSourceControl(); }")
    expect(staged.locator(".git-sc-list")).to_be_hidden()
    expect(heading).to_contain_text("2")
    heading.click()

    staged.get_by_role("checkbox").first.press("ControlOrMeta+a")
    expect(staged.locator(".git-sc-selection")).to_contain_text("2 selected")
    expect(changes.locator(".git-sc-selection")).to_be_hidden()
    staged.get_by_role("button", name="Unstage 2").click()
    expect(changes.locator(".git-sc-row")).to_have_count(4)
    expect(staged).to_have_count(0)

    first.check()
    third.click(modifiers=["Shift"])
    expect(changes.locator(".git-sc-selection")).to_contain_text("3 selected")
    third.press("Escape")
    expect(changes.locator(".git-sc-selection")).to_be_hidden()
    expect(page.locator("#diff-panel")).to_be_visible()


def test_source_control_confirms_batch_discard_and_reselects_failure(page, server):
    root = _init_git_server(server)
    edited, deleted, stale = [root / f"batch-{kind}.md" for kind in ("edited", "deleted", "stale")]
    for file in (edited, deleted, stale):
        file.write_text("Original.\n", encoding="utf-8")
    _git(["add", edited.name, deleted.name, stale.name], root)
    _git(["commit", "-qm", "Add batch examples"], root)
    edited.write_text("Edited draft.\n", encoding="utf-8")
    deleted.unlink()
    stale.write_text("Changed on disk.\n", encoding="utf-8")
    new = root / "batch-new.md"
    new.write_text("New draft.\n", encoding="utf-8")

    _open_sc(page, server)
    page.set_viewport_size({"width": 420, "height": 860})
    page.evaluate("() => { selectTheme('graphite-dark'); setSidebarMode('source-control', {open: true}); }")
    page.locator(".git-sc-row-select").first.press("ControlOrMeta+a")
    page.locator(".git-sc-selection").get_by_role("button", name="Discard…").click()
    popover = page.locator(".pv-confirm-popover")
    expect(popover).to_contain_text("Discard edits in 2 files.")
    expect(popover).to_contain_text("Restore 1 deleted file.")
    expect(popover).to_contain_text("Move 1 new file to Trash.")
    assert edited.read_text(encoding="utf-8") == "Edited draft.\n"
    popover.get_by_role("button", name="Cancel").click()
    expect(popover).to_have_count(0)
    expect(page.locator(".git-sc-selection")).to_contain_text("4 selected")
    page.locator(".git-sc-selection").get_by_role("button", name="Discard…").click()

    def change_status_before_discard(route):
        stale.unlink()
        route.continue_()

    page.route("**/api/git/discard", change_status_before_discard, times=1)
    popover.get_by_role("button", name="Discard changes").click()
    expect(page.locator("#scFeedback")).to_contain_text("3 of 4 completed.")
    expect(page.locator("#scFeedback")).to_contain_text("Git status changed.")
    expect(page.locator(".git-sc-row")).to_have_count(1)
    expect(page.get_by_role("checkbox", name="Select batch-stale.md")).to_be_checked()
    assert edited.read_text(encoding="utf-8") == deleted.read_text(encoding="utf-8") == "Original.\n"
    assert not stale.exists() and not new.exists()
    assert next((root / ".proseview" / "trash").rglob(new.name)).read_text(encoding="utf-8") == "New draft.\n"
    page.locator(".git-sc-row-main").press("Escape")
    expect(page.locator(".git-sc-selection")).to_be_hidden()
    expect(page.locator("#sidebarSourceControl")).to_be_visible()


def test_source_control_fetch_updates_upstream_without_pulling(page, server, tmp_path):
    root = _init_git_server(server)
    remote = tmp_path / "upstream.git"
    other = tmp_path / "other"
    _git(["init", "--bare", "-qb", "main", str(remote)], tmp_path)
    _git(["remote", "add", "origin", str(remote)], root)
    _git(["push", "-qu", "origin", "main"], root)
    _git(["clone", "-q", str(remote), str(other)], tmp_path)
    (other / "fetched.md").write_text("Remote book note.\n", encoding="utf-8")
    _git(["add", "fetched.md"], other)
    _git(["commit", "-qm", "Add remote note"], other)
    _git(["push", "-q"], other)

    _open_sc(page, server)
    fetch = page.get_by_role("button", name="Fetch", exact=True)
    expect(fetch).to_be_visible()
    expect(page.locator("#scSyncNote")).to_be_hidden()
    fetch.click()
    expect(page.locator("#scSyncNote")).to_contain_text("Behind origin/main by 1")
    assert not (root / "fetched.md").exists()


def test_source_control_commit_draft_persists_and_commits(page, server):
    root = _init_git_server(server)
    opening = server.scene_path()
    opening.write_text(opening.read_text(encoding="utf-8") + "\nDraft line.\n", encoding="utf-8")

    _open_sc(page, server)
    expect(page.locator("#activityScBadge")).to_have_text("1")
    expect(page.locator("#scCommitBtn")).to_contain_text("Commit all (1)")

    # Half-written commit message survives a page reload (sessionStorage)
    msg_box = page.locator("#scCommitMsg")
    msg_box.fill("Half written message")
    page.reload(wait_until="load")
    expect(page.locator("#sidebarSourceControl")).to_be_visible()
    expect(page.locator("#scCommitMsg")).to_have_value("Half written message")

    # Placeholder stays short enough not to clip at default sidebar width
    assert len(page.locator("#scCommitMsg").get_attribute("placeholder") or "") <= 24

    page.locator("#scCommitBtn").click()
    expect(page.locator("#scLists")).to_contain_text("No uncommitted changes.")
    expect(page.locator("#scCommitMsg")).to_have_value("")


def test_source_control_failed_commit_refreshes_panel_and_shows_full_hook_error(page, server):
    root = _init_git_server(server)
    opening = server.scene_path()
    opening.write_text(opening.read_text(encoding="utf-8") + "\nHook test edit.\n", encoding="utf-8")

    hook = root / ".git" / "hooks" / "pre-commit"
    hook.write_text("#!/bin/sh\necho 'Hook line one' >&2\necho 'Hook line two' >&2\nexit 1\n", encoding="utf-8")
    hook.chmod(hook.stat().st_mode | stat.S_IXUSR)

    try:
        _open_sc(page, server)
        expect(page.locator("#scCommitBtn")).to_contain_text("Commit all (1)")
        page.locator("#scCommitMsg").fill("Will be rejected")
        page.locator("#scCommitBtn").click()

        feedback = page.locator("#scFeedback")
        expect(feedback).to_be_visible()
        expect(feedback).to_contain_text("Hook line one")
        expect(feedback).to_contain_text("Hook line two")
        # Commit message is kept AND panel refreshed so staged state is accurate
        expect(page.locator("#scCommitMsg")).to_have_value("Will be rejected")
        expect(page.locator("#scLists")).to_contain_text("Staged Changes")
        expect(page.locator("#scCommitBtn")).to_contain_text("Commit staged (1)")
    finally:
        hook.unlink(missing_ok=True)


def test_source_control_discard_confirm_survives_focus_refresh(page, server):
    root = _init_git_server(server)
    opening = server.scene_path()
    original = opening.read_text(encoding="utf-8")
    opening.write_text(original + "\nTemporary edit.\n", encoding="utf-8")

    _open_sc(page, server)
    row = page.locator(".git-sc-row").first
    row.hover()
    discard_btn = row.locator(".git-sc-row-btn.is-danger")
    discard_btn.click()

    # Icon-only row button opens the anchored mini-popover (Option B)
    pop = page.locator(".pv-confirm-popover")
    expect(pop).to_be_visible()
    expect(pop).to_contain_text("Discard changes?")
    expect(pop).to_contain_text("Saves a backup in History first.")

    # Background refresh on window focus must NOT close the popover
    page.evaluate("() => window.dispatchEvent(new Event('focus'))")
    page.wait_for_timeout(450)
    expect(pop).to_be_visible()

    pop.get_by_role("button", name="Discard", exact=True).click()
    expect(pop).to_be_hidden()
    expect(page.locator("#scLists")).to_contain_text("No uncommitted changes.")
    assert opening.read_text(encoding="utf-8") == original
    assert any((root / ".proseview" / "backups").rglob("*.json"))


def test_source_control_diff_modal_uses_armed_pill_without_double_ring(page, server):
    root = _init_git_server(server)
    opening = server.scene_path()
    original = opening.read_text(encoding="utf-8")
    opening.write_text(original + "\nModal discard edit.\n", encoding="utf-8")

    _open_sc(page, server)
    page.locator(".git-sc-row-main").first.click()
    overlay = page.locator("#diff-panel")
    expect(overlay).to_be_visible()

    discard_btn = overlay.locator("#diffModalCustomActions .git-sc-diff-btn.is-danger")
    discard_btn.click()
    expect(discard_btn).to_have_text("Confirm discard")
    # A refresh behind it leaves the question standing.
    page.evaluate("() => currentDiffReopen()")
    expect(discard_btn).to_have_text("Confirm discard")
    assert "pv-confirm-armed" in (discard_btn.get_attribute("class") or "")
    assert "pv-confirm-pointer" in (discard_btn.get_attribute("class") or "")
    assert discard_btn.evaluate("el => getComputedStyle(el).outlineStyle") == "none"

    discard_btn.click()
    expect(overlay).to_be_hidden()
    expect(page.locator("#scLists")).to_contain_text("No uncommitted changes.")
    assert opening.read_text(encoding="utf-8") == original


def test_source_control_diff_steps_through_changes_files_and_views(page, server):
    root = _init_git_server(server)
    opening = server.scene_path()
    body = opening.read_text(encoding="utf-8")
    # A second change far from the first, so there is something to step to.
    opening.write_text(body.replace("The ", "A *new* ", 1) + "\nLast added line.\n", encoding="utf-8")
    (root / "zz-notes.yaml").write_text("a:\n  b: 1\n", encoding="utf-8")

    _open_sc(page, server)
    page.locator(".git-sc-row-main").first.click()
    content = page.locator("#diffModalContent")
    expect(content.locator(".pd-inline")).to_be_visible()
    expect(page.locator("#diffWordCount")).to_contain_text("words")

    page.locator("#diffNextChange").click()
    expect(page.locator("#diffChangeLabel")).to_contain_text("1 of ")
    page.locator("#diffNextChange").click()
    expect(content.locator(".pd-change.is-current")).to_have_count(1)
    expect(page.locator("#diffChangeLabel")).to_contain_text("2 of ")

    page.locator("#diffToggleSideBySide").click()
    expect(content.locator(".pd-split .pd-sides")).to_contain_text("Before")
    page.locator("#diffRaw").check()
    expect(content.locator("table.diff")).to_be_visible()
    expect(page.locator("#diffChangeNav")).to_be_visible()
    page.locator("#diffRaw").uncheck()

    # YAML has only the code view, so there is no Raw switch to offer.
    while page.locator("#diffNextFile").is_enabled():
        page.locator("#diffNextFile").click()
    expect(page.locator("#diffModalTitle")).to_contain_text("zz-notes.yaml")
    expect(content.locator("table.diff")).to_be_visible()
    expect(page.locator("#diffRawControl")).to_be_hidden()

    # Two columns don't fit a phone: the same file opens inline.
    page.set_viewport_size({"width": 400, "height": 800})
    page.locator("#diffPrevFile").click()
    expect(content.locator(".pd-inline")).to_be_visible()
    expect(page.locator("#diffModeGroup")).to_be_hidden()


def _open_two_changes(page, server):
    """A scene with an edited, an added and a frontmatter change, diff open."""
    root = _init_git_server(server)
    opening = server.scene_path()
    body = opening.read_text(encoding="utf-8")
    opening.write_text(body.replace("The ", "A *new* ", 1) + "\nLast added line.\n", encoding="utf-8")
    _open_sc(page, server)
    page.locator(".git-sc-row-main").first.click()
    expect(page.locator("#diffModalContent .pd-act").first).to_be_visible()
    return root, opening, body


def test_source_control_diff_is_a_page_with_an_address(page, server):
    root, opening, _body = _open_two_changes(page, server)
    # It sits beside the file list, which marks the open file.
    expect(page.locator("#sidebarSourceControl")).to_be_visible()
    expect(page.locator(".git-sc-row.is-open")).to_have_count(1)
    expect(page.locator("#diffModalOverlay")).to_be_hidden()
    assert "#/diff/changes" in page.url

    page.reload(wait_until="load")
    expect(page.locator("#diffModalContent .pd-act").first).to_be_visible()
    expect(page.locator(".git-sc-row.is-open")).to_have_count(1)

    # A change on disk shows without reopening.
    opening.write_text(opening.read_text(encoding="utf-8") + "\nWritten elsewhere.\n", encoding="utf-8")
    expect(page.locator("#diffModalContent")).to_contain_text("Written elsewhere.", timeout=10000)

    # Committed while open: it says so rather than showing an old diff.
    _git(["commit", "-qam", "elsewhere"], root)
    page.evaluate("() => refreshSourceControl({force: true})")
    expect(page.locator("#diffModalContent")).to_contain_text("no uncommitted changes")

    page.locator(".diff-review .close-btn").click()
    expect(page.locator("#diff-panel")).to_be_hidden()
    expect(page.locator("#tab-overview")).to_be_visible()


def test_source_control_diff_restores_one_change_and_undoes_it(page, server):
    root, opening, body = _open_two_changes(page, server)
    edited = opening.read_text(encoding="utf-8")
    content = page.locator("#diffModalContent")

    content.locator(".is-add .pd-act").first.click()
    expect(page.locator("#sidebarFileToast")).to_contain_text("Restored.")
    expect(content).not_to_contain_text("Last added line.")
    # Only that paragraph went; the other edit is still there.
    assert opening.read_text(encoding="utf-8") == body.replace("The ", "A *new* ", 1)
    assert any((root / ".proseview" / "backups").rglob("*.json"))

    page.locator(".sidebar-toast-action").click()
    expect(content).to_contain_text("Last added line.")
    assert opening.read_text(encoding="utf-8") == edited

    # The file moved on after the diff was drawn: refuse, and redraw.
    page.evaluate("() => { currentDiffReopen = null; }")
    moved_on = edited + "\nTyped in another app.\n"
    opening.write_text(moved_on, encoding="utf-8")
    content.locator(".is-add .pd-act").first.click()
    expect(page.locator("#sidebarFileToast")).to_contain_text("nothing was replaced")
    assert opening.read_text(encoding="utf-8") == moved_on


def test_source_control_discards_selected_blocks_with_one_confirmation_and_undo(page, server):
    root = _init_git_server(server)
    opening = server.scene_path()
    path = opening.relative_to(root).as_posix()
    staged = opening.read_bytes().replace(b"cold coffee", b"hot tea", 1)
    opening.write_bytes(staged)
    _git(["add", "--", path], root)
    saved_index = subprocess.check_output(["git", "show", f":{path}"], cwd=root)
    edited = staged.replace(b"The loft", b"The cramped loft", 1)
    draft = edited + b"\nFirst discarded block.\n\nKeep this paragraph.\n\nLast discarded block.\n"
    expected = edited + b"\nKeep this paragraph.\n"
    draft = b"\xef\xbb\xbf" + draft.replace(b"\n", b"\r\n")
    expected = b"\xef\xbb\xbf" + expected.replace(b"\n", b"\r\n")
    opening.write_bytes(draft)
    backups = root / ".proseview" / "backups"
    existing_backups = set(backups.rglob("*.json"))

    _open_sc(page, server)
    page.locator(f'.git-sc-row[data-kind="changes"][data-path="{path}"] .git-sc-row-main').click()
    content = page.locator("#diffModalContent")
    additions = content.locator(".is-add .pd-index-select")
    expect(additions).to_have_count(3)
    additions.first.check()
    additions.last.check()
    discard = page.get_by_role("button", name="Discard selected…", exact=True)
    discard.press("Enter")
    popover = page.locator(".pv-confirm-popover")
    expect(popover).to_contain_text("Discard 2 selected changes?")
    page.keyboard.press("Escape")
    expect(popover).to_have_count(0)
    expect(discard).to_be_focused()
    expect(page.locator("#diffIndexSelection")).to_contain_text("2 selected")
    assert opening.read_bytes() == draft

    discard.click()
    with page.expect_response("**/api/diff/take") as response:
        popover.get_by_role("button", name="Discard changes", exact=True).click()
    assert len(response.value.request.post_data_json["changes"]) == 2
    undo_token = response.value.json()["undo"]
    expect(content.locator(".is-add")).to_have_count(1)
    assert opening.read_bytes() == expected
    assert subprocess.check_output(["git", "show", f":{path}"], cwd=root) == saved_index
    assert len(set(backups.rglob("*.json")) - existing_backups) == 1
    toast = page.locator("#sidebarFileToast")
    expect(toast).to_contain_text("Discarded 2 changes.")
    undo = toast.get_by_role("button", name="Undo", exact=True)
    expect(undo).to_have_count(1)

    # An intervening line-ending edit is still a file change, even though the
    # normalized prose is identical. Keep the undo available if the file matches again.
    reformatted = expected.replace(b"\r\n", b"\n")
    opening.write_bytes(reformatted)
    rejected = page.evaluate("undo => _diffPost('/api/diff/undo', {undo})", undo_token)
    assert rejected["conflict"] and opening.read_bytes() == reformatted
    opening.write_bytes(expected)

    undo.click()
    expect(content.locator(".is-add")).to_have_count(3)
    expect(toast).to_contain_text("Undone.")
    assert opening.read_bytes() == draft
    assert subprocess.check_output(["git", "show", f":{path}"], cwd=root) == saved_index


def test_source_control_stages_one_prose_block_and_focuses_the_next(page, server):
    root = _init_git_server(server)
    opening = server.scene_path()
    path = opening.relative_to(root).as_posix()
    original = opening.read_bytes()
    draft = original.replace(b"The loft", b"A *new* loft", 1) + b"\nLast added line.\n"
    opening.write_bytes(draft)
    next_file = root / "zz-next.md"
    next_file.write_text("The notebook was called Red.\n", encoding="utf-8")
    _git(["add", "zz-next.md"], root)
    _git(["commit", "-qm", "Add a notebook"], root)
    next_file.write_text("The notebook was called Blue.\n", encoding="utf-8")

    _open_sc(page, server)
    page.locator(f'.git-sc-row[data-kind="changes"][data-path="{path}"] .git-sc-row-main').click()
    content = page.locator("#diffModalContent")
    add = content.locator(".is-add").get_by_role("button", name="Stage this change")

    # A workspace refresh can overtake the reload that requested the next block's focus.
    page.evaluate("""() => {
        const show = _showDiffModal;
        window._showDiffModal = options => {
            show(options);
            if (options.indexActionAt != null) currentDiffReopen();
        };
    }""")
    content.locator(".is-edit").get_by_role("button", name="Stage this change").first.click()
    expect(content.locator(".is-edit")).to_have_count(0)
    expect(add).to_be_focused()
    expect(content.locator(".is-add.is-current")).to_contain_text("Last added line.")
    expect(page.locator(f'.git-sc-row[data-kind="staged"][data-path="{path}"]')).to_be_visible()
    expect(page.locator(f'.git-sc-row[data-kind="changes"][data-path="{path}"]')).to_be_visible()
    index_bytes = subprocess.check_output(["git", "show", f":{path}"], cwd=root)
    assert b"A *new*" in index_bytes and b"Last added line." not in index_bytes
    assert opening.read_bytes() == draft

    add.press("Enter")
    expect(page.locator(f'.git-sc-row[data-kind="changes"][data-path="{path}"]')).to_have_count(0)
    expect(page.locator("#diffModalTitle")).to_have_text("zz-next.md")
    expect(content.get_by_role("button", name="Stage this change")).to_be_focused()
    assert subprocess.check_output(["git", "show", f":{path}"], cwd=root) == draft
    assert opening.read_bytes() == draft


def test_source_control_unstages_one_prose_block_and_focuses_the_next(page, server):
    root = _init_git_server(server)
    opening = server.scene_path()
    path = opening.relative_to(root).as_posix()
    original = opening.read_bytes()
    staged = original.replace(b"The loft", b"A *new* loft", 1) + b"\nLast added line.\n"
    next_file = root / "zz-next.md"
    next_file.write_text("The notebook was called Red.\n", encoding="utf-8")
    _git(["add", "zz-next.md"], root)
    _git(["commit", "-qm", "Add a notebook"], root)
    opening.write_bytes(staged)
    next_file.write_text("The notebook was called Blue.\n", encoding="utf-8")
    _git(["add", "--", path, "zz-next.md"], root)
    working = staged.replace(b"cold coffee", b"cold tea", 1)
    opening.write_bytes(working)

    _open_sc(page, server)
    staged_row = page.locator(f'.git-sc-row[data-kind="staged"][data-path="{path}"]')
    staged_row.locator(".git-sc-row-main").click()
    page.locator("#diffToggleSideBySide").click()
    content = page.locator("#diffModalContent")
    expect(content.locator(".pd-split")).to_be_visible()
    added = content.locator(".is-add").get_by_role("button", name="Unstage this change")

    content.locator(".is-edit").get_by_role("button", name="Unstage this change").click()
    expect(content.locator(".is-edit")).to_have_count(0)
    expect(added).to_be_focused()
    expect(content.locator(".is-add.is-current")).to_contain_text("Last added line.")
    expect(staged_row).to_be_visible()
    expect(page.locator(f'.git-sc-row[data-kind="changes"][data-path="{path}"]')).to_be_visible()
    assert subprocess.check_output(["git", "show", f":{path}"], cwd=root) == original + b"\nLast added line.\n"
    assert opening.read_bytes() == working

    added.press("Enter")
    expect(staged_row).to_have_count(0)
    expect(page.locator("#diffModalTitle")).to_have_text("zz-next.md")
    expect(content.get_by_role("button", name="Unstage this change")).to_be_focused()
    assert subprocess.check_output(["git", "show", f":{path}"], cwd=root) == original
    assert opening.read_bytes() == working


def test_source_control_stages_and_unstages_selected_blocks(page, server):
    root = _init_git_server(server)
    opening = server.scene_path()
    path = opening.relative_to(root).as_posix()
    original = opening.read_bytes()
    first = b"\nThe first added paragraph.\n"
    second = b"\nThe second added paragraph.\n"
    draft = original.replace(b"The loft", b"The cramped loft", 1) + first + second
    opening.write_bytes(draft)

    _open_sc(page, server)
    changes_row = page.locator(f'.git-sc-row[data-kind="changes"][data-path="{path}"]')
    staged_row = page.locator(f'.git-sc-row[data-kind="staged"][data-path="{path}"]')
    changes_row.locator(".git-sc-row-main").click()
    content = page.locator("#diffModalContent")
    additions = content.locator('.is-add').get_by_role("checkbox", name=re.compile("Select change"))
    expect(additions).to_have_count(2)
    additions.first.check()
    additions.last.click(modifiers=["Shift"])
    expect(page.locator("#diffIndexSelection")).to_contain_text("2 selected")
    page.locator("#diffToggleSideBySide").click()
    expect(content.locator(".pd-split")).to_be_visible()
    expect(additions.first).to_be_checked()
    expect(additions.last).to_be_checked()

    with page.expect_request("**/api/git/stage-change") as request:
        page.get_by_role("button", name="Stage selected", exact=True).click()
    assert len(request.value.post_data_json["changes"]) == 2
    expect(content.locator(".is-add")).to_have_count(0)
    expect(page.locator("#diffIndexSelection")).to_be_hidden()
    assert subprocess.check_output(["git", "show", f":{path}"], cwd=root) == original + first + second
    assert opening.read_bytes() == draft

    content.get_by_role("button", name="Stage this change", exact=True).click()
    expect(changes_row).to_have_count(0)
    staged_row.locator(".git-sc-row-main").click()
    checkboxes = content.get_by_role("checkbox", name=re.compile("Select change"))
    expect(checkboxes).to_have_count(3)
    checkboxes.first.press("ControlOrMeta+a")
    expect(page.locator("#diffIndexSelection")).to_contain_text("3 selected")
    checkboxes.first.press("Escape")
    expect(page.locator("#diffIndexSelection")).to_be_hidden()
    expect(content.get_by_role("button", name="Unstage this change")).to_have_count(3)
    checkboxes.first.check()
    checkboxes.last.check()

    with page.expect_request("**/api/git/unstage-change") as request:
        page.get_by_role("button", name="Unstage selected", exact=True).click()
    assert len(request.value.post_data_json["changes"]) == 2
    expect(checkboxes).to_have_count(1)
    expect(content.locator(".is-add.is-current")).to_contain_text("The first added paragraph.")
    expect(content.get_by_role("button", name="Unstage this change")).to_be_focused()
    expect(changes_row).to_be_visible()
    assert subprocess.check_output(["git", "show", f":{path}"], cwd=root) == original + first
    assert opening.read_bytes() == draft


def test_source_control_edit_here_opens_the_paragraph_and_back_returns(page, server):
    _root, _opening, _body = _open_two_changes(page, server)
    page.locator("#diffModalContent .is-add").get_by_role("button", name="Edit here").click()
    expect(page.locator("#sceneEditBar")).to_be_visible(timeout=8000)
    page.wait_for_function("() => _pmView.state.selection.$head.parent.textContent === 'Last added line.'")
    page.evaluate("() => cancelSceneEdit()")

    page.go_back()
    expect(page.locator("#diffModalContent .is-add.is-current")).to_be_visible()


def test_source_control_diff_moves_on_after_staging(page, server):
    root, _opening, _body = _open_two_changes(page, server)
    (root / "zz-notes.yaml").write_text("a: 1\n", encoding="utf-8")
    page.evaluate("() => refreshSourceControl({force: true})")
    expect(page.locator("#diffFileLabel")).to_have_text("File 1 of 2")
    page.locator("#diff-panel").get_by_role("button", name="Stage", exact=True).click()
    expect(page.locator("#diffModalTitle")).to_contain_text("zz-notes.yaml")

    page.locator('.git-sc-row[data-kind="staged"] .git-sc-row-main').click()
    expect(page.locator("#diff-panel").get_by_role("button", name="Unstage", exact=True)).to_be_visible()
    expect(page.locator("#diffModalContent").get_by_role("button", name="Unstage this change").first).to_be_visible()


def test_source_control_opens_a_diff_in_a_new_tab_on_request(page, server):
    root = _init_git_server(server)
    (root / "a #1 50%.yaml").write_text("a: 1\n", encoding="utf-8")
    _open_sc(page, server)
    row = page.locator(".git-sc-row-main").first

    def in_menu():
        row.click(button="right")
        page.get_by_role("menuitem", name="Open changes in new tab").click()

    for open_it in (
        lambda: row.click(button="middle"),
        in_menu,
    ):
        with page.context.expect_page() as opened:
            open_it()
        tab = opened.value
        expect(tab.locator("#diffModalTitle")).to_contain_text("a #1 50%.yaml")
        expect(tab.locator("#diffModalContent table.diff")).to_be_visible()
        tab.close()
        # This tab stays where it was.
        expect(page.locator("#diff-panel")).to_be_hidden()
        expect(page.locator("#sidebarContextMenu")).to_be_hidden()

    row.click()
    expect(page.locator("#diff-panel")).to_be_visible()


def test_source_control_context_menu_gitignore_and_narrow_switch(page, server):
    root = _init_git_server(server)
    gi = root / ".gitignore"
    gi.write_text(gi.read_text(encoding="utf-8") + "*.tmp\n", encoding="utf-8")

    _open_sc(page, server)
    gi_row = page.locator(".git-sc-row").filter(has_text=".gitignore").first
    expect(gi_row).to_be_visible()

    # Right-click context menu & Escape restores focus
    main_btn = gi_row.locator(".git-sc-row-main")
    main_btn.click(button="right")
    menu = page.locator("#sidebarContextMenu")
    expect(menu).to_be_visible()
    menu_text = menu.inner_text()
    for label in ("Open changes", "Open file", "Stage changes", "Discard changes", "Copy path", "Copy relative path"):
        assert label in menu_text
    page.keyboard.press("Escape")
    expect(menu).to_be_hidden()
    expect(main_btn).to_be_focused()

    # Open .gitignore in file preview
    gi_row.hover()
    gi_row.locator(".git-sc-row-btn[aria-label^='Open ']").click()
    expect(page.locator("#filePreviewTitle")).to_contain_text(".gitignore")
    expect(page.locator("#filePreviewBody")).to_contain_text(".proseview/")

    # Phone / narrow width shows Files | Source Control switch
    page.set_viewport_size({"width": 520, "height": 860})
    expect(page.locator("html")).to_have_attribute("data-sidebar", "closed")
    page.evaluate("() => setSidebarMode('source-control', {open: true})")
    switch = page.locator("#sidebarModeSwitch")
    expect(switch).to_be_visible()
    switch.get_by_role("tab", name="Files").click()
    expect(page.locator("#sidebarTree")).to_be_visible()
    switch.get_by_role("tab", name="Source Control").click()
    expect(page.locator("#sidebarSourceControl")).to_be_visible()


def test_source_control_hover_tooltips_show_for_row_icons_and_push(page, server):
    root = _init_git_server(server)
    remote = root.parent / f"{root.name}-remote.git"
    if not remote.exists():
        subprocess.run(["git", "init", "--bare", "-q", str(remote)], check=True, capture_output=True)
        _git(["remote", "add", "origin", str(remote)], root)
        _git(["push", "-q", "-u", "origin", "main"], root)

    # Create 1 unpushed local commit so Push (1↑) appears.
    notes = root / "plans" / "push-note.md"
    notes.parent.mkdir(parents=True, exist_ok=True)
    notes.write_text("Ahead commit.\n", encoding="utf-8")
    _git(["add", str(notes.relative_to(root))], root)
    _git(["commit", "-q", "-m", "Ahead commit"], root)

    # Modify 3 files so the middle row is surrounded on all four sides by controls.
    opening = server.scene_path()
    opening.write_text(opening.read_text(encoding="utf-8") + "\nEdit 1.\n", encoding="utf-8")
    extra_a = root / "plans" / "a-tip.md"
    extra_b = root / "plans" / "c-tip.md"
    extra_a.write_text("A\n", encoding="utf-8")
    extra_b.write_text("C\n", encoding="utf-8")
    _git(["add", "plans/a-tip.md", "plans/c-tip.md"], root)
    _git(["commit", "-q", "-m", "Add tip fixtures"], root)
    _git(["push", "-q", "origin", "main"], root)
    # One more local commit so ahead == 1 again.
    notes.write_text("Ahead commit 2.\n", encoding="utf-8")
    _git(["add", str(notes.relative_to(root))], root)
    _git(["commit", "-q", "-m", "Second ahead commit"], root)
    extra_a.write_text("A edited\n", encoding="utf-8")
    extra_b.write_text("C edited\n", encoding="utf-8")

    _open_sc(page, server)
    tip = page.locator(".info-tooltip")

    # Branch label is quiet, read-only, and explains itself on hover.
    branch_label = page.locator("#scBranchLabel")
    expect(branch_label).to_be_visible()
    expect(branch_label).to_contain_text("main")
    branch_label.hover()
    expect(tip).to_be_visible(timeout=2000)
    expect(tip).to_contain_text("Current Git branch: main")
    expect(tip).to_contain_text("Read-only")

    # Refresh button clarifies it is local git status only.
    refresh_btn = page.locator("#sidebarScRefreshBtn")
    expect(refresh_btn).to_be_visible()
    refresh_btn.hover()
    expect(tip).to_be_visible(timeout=2000)
    expect(tip).to_contain_text("Re-check local Git status on disk (git status)")
    expect(tip).to_contain_text("Does not fetch or pull")

    # Hover Push (1↑).
    push_btn = page.locator("#scPushBtn")
    expect(push_btn).to_be_visible()
    expect(push_btn).to_contain_text("Push (1")
    # It sits beside the branch, not on a row of its own.
    branch_box, push_box = branch_label.bounding_box(), push_btn.bounding_box()
    assert branch_box and push_box
    assert push_box["x"] > branch_box["x"] + branch_box["width"]
    assert abs((push_box["y"] + push_box["height"] / 2) - (branch_box["y"] + branch_box["height"] / 2)) < 3
    push_btn.hover()
    expect(tip).to_be_visible(timeout=2000)
    expect(tip).to_contain_text("1 local commit ahead of")

    # Hover the middle row's status badge and action icons (M, ↗, ↩, +).
    rows = page.locator(".git-sc-row")
    expect(rows).to_have_count(3)
    mid = rows.nth(1)
    mid.hover()
    mid.locator(".git-sc-row-status").hover()
    expect(tip).to_be_visible(timeout=2000)
    expect(tip).to_have_text("Modified — changed since last commit")

    mid.locator(".git-sc-row-btn[aria-label^='Open ']").hover()
    expect(tip).to_be_visible(timeout=2000)
    expect(tip).to_have_text("Open file in Proseview")

    mid.locator(".git-sc-row-btn.is-danger").hover()
    expect(tip).to_be_visible(timeout=2000)
    expect(tip).to_have_text("Discard changes (saves a backup in History first)")

    mid.locator(".git-sc-row-btn", has_text="+").hover()
    expect(tip).to_be_visible(timeout=2000)
    expect(tip).to_have_text("Stage file for next commit")


def test_source_control_smart_plan_keeps_rows_readable_with_many_changes(page, server):
    root = _init_git_server(server)
    paths = [f"plans/change-{i:02}.md" for i in range(58)]
    for path in paths:
        (root / path).write_text("A draft change.\n", encoding="utf-8")
    groups = [
        {"message": f"Revise draft group {i + 1}", "paths": paths[i::6]}
        for i in range(6)
    ]
    pending = []

    def hold_plan(route):
        pending.append(route)

    page.route("**/api/git/smart-plan", hold_plan)
    page.add_init_script("localStorage.setItem('proseview-theme', 'graphite-dark')")
    _track_event_sources(page)
    _open_sc(page, server)

    page.locator("#scSmartBtn").click()
    card = page.locator("#scSmartCard")
    expect(card).to_contain_text("Grouping 58 changed files")
    expect(card.locator(".git-sc-smart-note")).to_be_in_viewport(ratio=1)
    expect(card.locator(".git-sc-smart-skel-group").nth(1)).to_be_in_viewport(ratio=1)
    status = card.locator("#scSmartProgress")
    expect(status).to_have_text("Reading file changes…")
    cancel = card.get_by_role("button", name="Cancel")
    cancel.focus()
    request_id = pending[0].request.post_data_json["client_request_id"]

    def publish_progress(stage, request_id=request_id):
        page.evaluate("""payload => {
            const source = window.__trackedEventSources.find(es => new URL(es.url).pathname === '/events');
            source.dispatchEvent(new MessageEvent('message', {data: JSON.stringify(payload)}));
        }""", {"type": "git:smart-progress", "request_id": request_id, "stage": stage})

    publish_progress("planning", "another-request")
    expect(status).to_have_text("Reading file changes…")
    publish_progress("planning")
    expect(status).to_have_text("Grouping related changes and drafting messages…")
    expect(cancel).to_be_focused()
    expect(card.locator("#scSmartElapsed")).not_to_have_text("0:00")
    publish_progress("receiving")
    expect(status).to_have_text("Receiving the agent's response…")
    publish_progress("checking")
    expect(status).to_have_text("Checking the proposed commits against the changed files…")
    pending.pop().fulfill(json={"ok": True, "groups": groups})

    page.set_viewport_size({"width": 950, "height": 580})
    expect(card).to_contain_text("Commit plan (6)")
    publish_progress("planning")
    expect(status).to_have_count(0)
    expect(page.locator("#scLists .git-sc-row").first).to_be_in_viewport(ratio=1)
    subjects = card.locator(".git-sc-plan-subject")
    expect(subjects).to_have_text([group["message"] for group in groups])
    expect(subjects.first).to_be_in_viewport(ratio=1)

    last_group = card.get_by_role("button", name=re.compile("Revise draft group 6"))
    last_group.scroll_into_view_if_needed()
    expect(subjects.last).to_be_in_viewport(ratio=1)
    last_group.press("Space")
    expect(last_group).to_be_focused()
    expect(last_group).to_have_attribute("aria-expanded", "true")
    expect(card.get_by_role("textbox", name="Commit message for group")).to_be_visible()

    include = card.get_by_role("checkbox", name="Include commit: Revise draft group 6")
    include.press("Space")
    expect(include).to_be_focused()
    expect(include).not_to_be_checked()
    expect(card.get_by_role("button", name="Commit 5", exact=True)).to_be_in_viewport(ratio=1)
    card.get_by_role("button", name="Cancel").click()
    expect(card).to_be_hidden()


def test_source_control_smart_plan_previews_groups_before_full_review(page, server):
    root = _init_git_server(server)
    opening_paths = [f"plans/opening-note-{i}.md" for i in (1, 2, 0, 3)]
    departure_paths = ["plans/departure-scene.md", "plans/departure-notes.md"]
    for path in [*opening_paths, *departure_paths]:
        (root / path).write_text("A draft change.\n", encoding="utf-8")
    mixed_path = opening_paths[-1]
    _git(["add", mixed_path], root)
    (root / mixed_path).write_text("A draft change.\n\nA paragraph added after staging.\n", encoding="utf-8")

    page.add_init_script("""(() => {
        const fetchJson = window.fetch;
        const encoder = new TextEncoder();
        window.fetch = (url, options) => {
            if (url !== '/api/git/smart-plan') return fetchJson(url, options);
            window.planAccept = options.headers.Accept;
            return Promise.resolve(new Response(new ReadableStream({
                start(controller) {
                    window.sendPlanEvent = (event) => {
                        const line = encoder.encode(JSON.stringify(event) + '\\n');
                        controller.enqueue(line.slice(0, 16));
                        controller.enqueue(line.slice(16));
                        if (event.type === 'result') controller.close();
                    };
                }
            }), {headers: {'Content-Type': 'application/x-ndjson; charset=utf-8'}}));
        };
    })()""")
    commits = []

    def hold_commit(route):
        commits.append(route.request.post_data_json)
        route.fulfill(json={"ok": True, "hash": "abc123"})

    page.route("**/api/git/commit-group", hold_commit)
    _open_sc(page, server)
    page.locator("#scSmartBtn").click()
    page.wait_for_function("() => !!window.sendPlanEvent")
    assert page.evaluate("window.planAccept") == "application/x-ndjson"

    card = page.locator("#scSmartCard")
    preview = card.get_by_role("region", name="Proposed commit groups")
    opening_title = "Revision: Rework the opening"
    departure_title = "Expansion: Add a beat to the departure"
    groups = [
        {
            "id": "grp-1", "paths": opening_paths,
            "message": f"{opening_title}\n\nBring the first encounter forward.\n\nKeep the scene notes in sync.",
        },
        {
            "id": "grp-2", "paths": departure_paths,
            "message": f"{departure_title}\n\nShow Nima pause at the gate before leaving.",
        },
    ]
    for group, title in zip(groups, [opening_title, departure_title]):
        page.evaluate("event => window.sendPlanEvent(event)", {
            "type": "group", "subject": title, **group,
        })
        box = preview.locator(".git-sc-plan-group", has_text=title)
        toggle = box.get_by_role("button", name=re.compile(title))
        expect(toggle).to_have_attribute("aria-expanded", "false")
        toggle.press("Enter")
        expect(toggle).to_have_attribute("aria-expanded", "true")
        message = box.get_by_role("textbox", name="Commit message for group")
        expect(message).to_be_visible()
        expect(message).to_have_value(group["message"])
        expect(message).not_to_be_editable()
        expect(box.locator(".git-sc-plan-file-path")).to_have_text(group["paths"])
        expect(card.get_by_role("checkbox")).to_have_count(0)
        expect(card.locator(".git-sc-smart-primary")).to_have_count(0)
    opening_toggle = preview.get_by_role("button", name=re.compile(opening_title))
    expect(opening_toggle).to_have_attribute("aria-expanded", "true")
    opening_file = preview.get_by_role("button", name=f"Open diff for {mixed_path}")
    opening_file.press("Enter")
    diff = page.locator("#diff-panel")
    expect(diff).to_be_visible()
    expect(page.locator("#diffModalContent .is-add")).to_contain_text(["A draft change.", "A paragraph added after staging."])
    expect(diff.get_by_role("button", name=re.compile("^(Stage|Unstage|Discard|Edit here)$"))).to_have_count(0)
    expect(diff.locator(".pd-act")).to_have_count(0)
    prev_file = diff.get_by_role("button", name="Previous file")
    next_file = diff.get_by_role("button", name="Next file")
    file_count = page.locator("#diffFileLabel")
    diff_title = page.locator("#diffModalTitle")
    expect(file_count).to_have_text("File 4 of 4")
    expect(next_file).to_be_disabled()
    prev_file.click()
    expect(file_count).to_have_text("File 3 of 4")
    expect(diff_title).to_have_text(Path(opening_paths[2]).name)
    next_file.click()
    expect(diff_title).to_have_text(Path(mixed_path).name)
    prev_file.click()
    last_opening_file = preview.get_by_role("button", name=f"Open diff for {opening_paths[2]}")
    diff.get_by_role("button", name="Back to commit plan").click()
    expect(diff).to_be_hidden()
    expect(opening_toggle).to_have_attribute("aria-expanded", "true")
    expect(last_opening_file).to_be_focused()
    expect(last_opening_file).to_be_in_viewport(ratio=1)
    opening_toggle.click()
    expect(opening_toggle).to_have_attribute("aria-expanded", "false")
    expect(card.locator(".git-sc-smart-skel-group")).to_be_visible()
    assert not commits

    page.set_viewport_size({"width": 550, "height": 800})
    expect(page.locator("html")).to_have_attribute("data-sidebar", "closed")
    page.evaluate("() => setSidebarMode('source-control', {open: true})")
    preview.get_by_role("button", name=f"Open diff for {departure_paths[0]}").click()
    expect(diff).to_be_visible()
    expect(page.locator("html")).to_have_attribute("data-sidebar", "closed")
    expect(file_count).to_have_text("File 1 of 2")
    expect(prev_file).to_be_disabled()
    page.evaluate("event => window.sendPlanEvent(event)", {"type": "result", "result": {"ok": True, "groups": [
        {**groups[0], "message": "Revision: Tighten the opening"},
        groups[1],
    ]}})
    expect(preview).to_have_count(0)
    expect(card).to_contain_text("Commit plan (2)")
    assert not commits
    next_file.click()
    expect(file_count).to_have_text("File 2 of 2")
    expect(diff_title).to_have_text(Path(departure_paths[1]).name)
    expect(next_file).to_be_disabled()
    page.go_back()
    expect(diff).to_be_hidden()
    expect(page.locator("html")).to_have_attribute("data-sidebar", "open")
    expect(card).to_contain_text("Revision: Tighten the opening")
    expect(card.get_by_role("button", name=re.compile(departure_title))).to_have_attribute("aria-expanded", "true")
    departure_file = card.get_by_role("button", name=f"Open diff for {departure_paths[1]}")
    expect(departure_file).to_be_focused()
    expect(departure_file).to_be_in_viewport(ratio=1)
    message = card.get_by_role("textbox", name="Commit message for group")
    expect(message).to_be_editable()
    revised_message = f"{departure_title}\n\nShow Nima look back at the gate before leaving."
    message.fill(revised_message)
    card.get_by_role("checkbox", name="Include commit: Revision: Tighten the opening").uncheck()
    card.get_by_role("button", name="Commit 1", exact=True).click()
    expect(card).to_contain_text("Committed locally")
    assert [(commit["paths"], commit["message"]) for commit in commits] == [(departure_paths, revised_message)]


def test_source_control_commit_and_push_two_phases_and_manual_refresh_progress(page, server):
    """Commit & Push shows Committing… -> Pushing… -> Pushed, and manual refresh spins -> checks."""
    _init_git_server(server)
    opening = server.scene_path()
    opening.write_text(opening.read_text(encoding="utf-8") + "\nPhase test edit.\n", encoding="utf-8")

    _open_sc(page, server)

    # 1. Manual refresh icon spins, flashes green check, then restores cleanly.
    status_gate = {"release": False}
    seen_manual = []

    def handle_status(route):
        if len(seen_manual) == 0 and not status_gate["release"]:
            seen_manual.append(route)
            return
        route.continue_()

    page.route("**/api/git/status", handle_status)
    refresh_btn = page.locator("#sidebarScRefreshBtn")
    refresh_btn.click()
    expect(refresh_btn).to_have_class(re.compile(r"\bpv-btn-progress\b"))
    expect(refresh_btn).to_have_class(re.compile(r"\bis-icon-only\b"))
    expect(refresh_btn).to_have_class(re.compile(r"\bis-spinning\b"))
    status_gate["release"] = True
    seen_manual.pop().continue_()
    expect(refresh_btn).to_have_class(re.compile(r"\bis-ready\b"))
    expect(refresh_btn.locator(".pv-prog-check")).to_be_visible()
    page.unroute("**/api/git/status", handle_status)
    expect(refresh_btn).not_to_have_class(re.compile(r"\bpv-btn-progress\b"), timeout=3000)

    # 2. Commit & Push runs two distinct phases: Committing… -> Pushing… -> Pushed.
    held_commit = []
    held_push = []
    commit_payloads = []

    def handle_commit(route):
        commit_payloads.append(route.request.post_data_json)
        held_commit.append(route)

    def handle_push(route):
        held_push.append(route)

    page.route("**/api/git/commit", handle_commit)
    page.route("**/api/git/push", handle_push)

    commit_btn = page.locator("#scCommitBtn")
    page.locator("#scCommitMsg").fill("Two phase commit")
    page.locator("#scCommitMenuBtn").click()
    page.locator("#scCommitMenu [data-sc-commit-mode='commit-push']").click()

    expect(commit_btn).to_have_class(re.compile(r"\bpv-btn-progress\b"))
    expect(commit_btn).to_contain_text("Committing…")
    expect(commit_btn.locator(".pv-prog-spinner")).to_be_visible()
    for _ in range(100):
        if held_commit:
            break
        page.wait_for_timeout(20)
    assert commit_payloads and commit_payloads[0]["push"] is False
    held_commit.pop().fulfill(
        status=200,
        content_type="application/json",
        body='{"ok": true, "committed": true, "pushed": false}',
    )

    expect(commit_btn).to_contain_text("Pushing…")
    expect(commit_btn.locator(".pv-prog-spinner")).to_be_visible()
    for _ in range(100):
        if held_push:
            break
        page.wait_for_timeout(20)
    held_push.pop().fulfill(
        status=200,
        content_type="application/json",
        body='{"ok": true}',
    )

    expect(commit_btn).to_have_class(re.compile(r"\bis-ready\b"))
    expect(commit_btn).to_contain_text("Pushed")
    expect(commit_btn.locator(".pv-prog-check")).to_be_visible()
    page.unroute("**/api/git/commit", handle_commit)
    page.unroute("**/api/git/push", handle_push)
