"""Playwright browser tests for the Source Control sidebar."""

from __future__ import annotations

import os
import stat
import subprocess
from pathlib import Path

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import expect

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
    overlay = page.locator("#diffModalOverlay")
    expect(overlay).to_be_visible()

    discard_btn = overlay.locator(".git-sc-diff-btn.is-danger")
    discard_btn.click()
    expect(discard_btn).to_have_text("Confirm discard")
    assert "pv-confirm-armed" in (discard_btn.get_attribute("class") or "")
    assert "pv-confirm-pointer" in (discard_btn.get_attribute("class") or "")
    assert discard_btn.evaluate("el => getComputedStyle(el).outlineStyle") == "none"

    discard_btn.click()
    expect(overlay).to_be_hidden()
    expect(page.locator("#scLists")).to_contain_text("No uncommitted changes.")
    assert opening.read_text(encoding="utf-8") == original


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
