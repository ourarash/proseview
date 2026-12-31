"""Tests for :mod:`proseview.source_control` and ``/api/git/*`` routes."""

from __future__ import annotations

import json
import os
import shutil
import stat
import subprocess
import sys
import threading
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from proseview.config import Config  # noqa: E402
from proseview.generator import build_dashboard  # noqa: E402
from proseview.server import _make_handler, render_review_diff, render_scene_diff_html, take_review_change  # noqa: E402
from proseview.source_control import (  # noqa: E402
    SmartCommitPreview,
    _run_git_sc,
    git_commit,
    git_commit_paths,
    git_diff,
    git_discard,
    git_discard_paths,
    git_fetch,
    git_push,
    git_smart_commit_context,
    git_stage,
    git_stage_change,
    git_status,
    git_unstage,
    git_unstage_change,
    resolve_git_path,
)

FIXTURE = REPO_ROOT / "fixtures" / "demo-repo"


def _git(cmd: list[str], cwd: Path, *, env_extra: dict[str, str] | None = None) -> subprocess.CompletedProcess:
    env = {
        **os.environ,
        "GIT_AUTHOR_NAME": "Test Writer",
        "GIT_AUTHOR_EMAIL": "writer@example.com",
        "GIT_COMMITTER_NAME": "Test Writer",
        "GIT_COMMITTER_EMAIL": "writer@example.com",
        "GIT_TERMINAL_PROMPT": "0",
    }
    if env_extra:
        env.update(env_extra)
    return subprocess.run(
        ["git", *cmd],
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )


@pytest.fixture
def book(tmp_path: Path) -> Path:
    repo = tmp_path / "book"
    shutil.copytree(FIXTURE, repo)
    _git(["init", "-q", "-b", "main"], repo)
    _git(["config", "user.name", "Test Writer"], repo)
    _git(["config", "user.email", "writer@example.com"], repo)
    _git(["add", "."], repo)
    _git(["commit", "-q", "-m", "initial"], repo)
    return repo


def test_clean_repo_status(book: Path):
    st = git_status(book, Config.load(book))
    assert st["ok"] is True
    assert st["is_git_repo"] is True
    assert st["branch"] == "main"
    assert st["unborn"] is False
    assert st["upstream"] == ""
    assert st["ahead"] == 0
    assert st["behind"] == 0
    assert st["in_progress"] is None
    assert st["staged"] == []
    assert st["changes"] == []
    assert st["count"] == 0


def test_non_git_repo_and_static_snapshot_hide_sc(tmp_path: Path):
    plain = tmp_path / "plain"
    shutil.copytree(FIXTURE, plain)
    st = git_status(plain, Config.load(plain))
    assert st == {"ok": True, "is_git_repo": False}

    html_plain = build_dashboard(plain, Config.load(plain))
    assert "id=\"activitySourceControlBtn\"" not in html_plain
    assert "const IS_GIT_REPO = false;" in html_plain

    _git(["init", "-q", "-b", "main"], plain)
    _git(["add", "."], plain)
    _git(["commit", "-q", "-m", "init"], plain)
    html_git = build_dashboard(plain, Config.load(plain))
    assert "id=\"activitySourceControlBtn\"" in html_git
    assert "const IS_GIT_REPO = true;" in html_git

    html_snap = build_dashboard(plain, Config.load(plain), static_snapshot="demo")
    assert "id=\"activitySourceControlBtn\"" not in html_snap
    assert "const IS_GIT_REPO = false;" in html_snap


def test_status_covers_modified_new_deleted_renamed_binary_mm_and_new_folder(book: Path):
    cfg = Config.load(book)

    # Modified scene
    opening = book / "manuscript" / "ch01" / "01-opening.md"
    opening.write_text(opening.read_text(encoding="utf-8") + "\nA new line.\n", encoding="utf-8")

    # Deleted file
    to_delete = next((book / "manuscript").rglob("*.md"))
    if to_delete == opening:
        to_delete = sorted((book / "manuscript").rglob("*.md"))[1]
    del_rel = to_delete.relative_to(book).as_posix()
    to_delete.unlink()

    # Seed both notes.md and old-name.md before making uncommitted changes
    mm_file = book / "notes.md"
    mm_file.write_text("v1\n", encoding="utf-8")
    ren_src = book / "old-name.md"
    ren_src.write_text("line one\nline two\nline three\nline four\nline five\nbeta\n", encoding="utf-8")
    _git(["add", "notes.md", "old-name.md"], book)
    _git(["commit", "-q", "-m", "add notes and old-name"], book)

    # Staged + modified again (MM)
    mm_file.write_text("v2\n", encoding="utf-8")
    _git(["add", "notes.md"], book)
    mm_file.write_text("v3\n", encoding="utf-8")

    # Staged rename with small edit (keeps similarity well above 50%)
    ren_dst = book / "new-name.md"
    _git(["mv", "old-name.md", "new-name.md"], book)
    ren_dst.write_text("line one\nline two\nline three\nline four\nline five\nbeta changed\n", encoding="utf-8")
    _git(["add", "new-name.md"], book)

    # Binary file
    img = book / "cover.bin"
    img.write_bytes(b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDRbinary")

    # New chapter folder with two untracked scenes
    new_ch = book / "manuscript" / "ch99"
    new_ch.mkdir(parents=True)
    (new_ch / "01-a.md").write_text("# A\n\nFirst scene.\n", encoding="utf-8")
    (new_ch / "02-b.md").write_text("# B\n\nSecond scene.\n", encoding="utf-8")

    st = git_status(book, cfg)
    assert st["ok"] is True

    staged_map = {r["path"]: r for r in st["staged"]}
    change_map = {r["path"]: r for r in st["changes"]}

    assert "manuscript/ch01/01-opening.md" in change_map
    assert change_map["manuscript/ch01/01-opening.md"]["status"] == "M"
    assert change_map["manuscript/ch01/01-opening.md"]["scene_path"] == "ch01/01-opening.md"

    assert change_map[del_rel]["status"] == "D"
    assert change_map[del_rel]["openable"] is False

    # MM appears in both Staged Changes and Changes
    assert staged_map["notes.md"]["status"] == "M"
    assert change_map["notes.md"]["status"] == "M"

    # Staged rename carries orig_path and diffs HEAD:old-name.md vs :new-name.md
    assert staged_map["new-name.md"]["status"] == "R"
    assert staged_map["new-name.md"]["orig_path"] == "old-name.md"
    ren_diff = git_diff(book, cfg, "new-name.md", staged=True, render_diff=render_scene_diff_html)
    assert ren_diff["ok"] is True
    assert ren_diff["binary"] is False
    assert "beta" in ren_diff["diff_html"] and "changed" in ren_diff["diff_html"]
    assert "unchanged lines" in ren_diff["diff_html"]

    # MM diff compares staged (v2) vs working (v3), and HEAD (v1) vs staged (v2)
    mm_work = git_diff(book, cfg, "notes.md", staged=False, render_diff=render_scene_diff_html)
    assert "v2" in mm_work["diff_html"] and "v3" in mm_work["diff_html"]
    mm_stg = git_diff(book, cfg, "notes.md", staged=True, render_diff=render_scene_diff_html)
    assert "v1" in mm_stg["diff_html"] and "v2" in mm_stg["diff_html"]
    plan_diff = git_diff(book, cfg, "notes.md", against_head=True, render_diff=render_scene_diff_html)
    assert "v1" in plan_diff["diff_html"] and "v3" in plan_diff["diff_html"]
    assert "v2" not in plan_diff["diff_html"]

    # Binary file shows Binary file changed notice
    bin_diff = git_diff(book, cfg, "cover.bin", staged=False, render_diff=render_scene_diff_html)
    assert bin_diff["ok"] is True
    assert bin_diff["binary"] is True
    assert "Binary file changed" in bin_diff["diff_html"]

    # New chapter folder lists each file individually (--untracked-files=all)
    assert "manuscript/ch99/01-a.md" in change_map
    assert "manuscript/ch99/02-b.md" in change_map
    assert change_map["manuscript/ch99/01-a.md"]["status"] == "U"
    assert change_map["manuscript/ch99/02-b.md"]["status"] == "U"

    # Untracked diff shows added lines; deleted diff shows removed lines
    new_diff = git_diff(book, cfg, "manuscript/ch99/01-a.md", staged=False, render_diff=render_scene_diff_html)
    assert "First scene." in new_diff["diff_html"]
    assert "diff_add" in new_diff["diff_html"]
    del_diff = git_diff(book, cfg, del_rel, staged=False, render_diff=render_scene_diff_html)
    assert "diff_sub" in del_diff["diff_html"]


def test_unborn_head_diff_stage_unstage_and_commit(tmp_path: Path):
    repo = tmp_path / "fresh"
    repo.mkdir()
    _git(["init", "-q", "-b", "main"], repo)
    _git(["config", "user.name", "Test Writer"], repo)
    _git(["config", "user.email", "writer@example.com"], repo)
    (repo / "ch1.md").write_text("Once upon a time.\n", encoding="utf-8")

    cfg = Config.load(repo)
    st = git_status(repo, cfg)
    assert st["unborn"] is True
    assert st["count"] == 1
    assert st["changes"][0]["status"] == "U"

    assert git_stage(repo, ["ch1.md"])["ok"] is True
    diff = git_diff(repo, cfg, "ch1.md", staged=True, render_diff=render_scene_diff_html)
    assert diff["ok"] is True
    assert "Once upon a time." in diff["diff_html"]

    assert git_unstage(repo, ["ch1.md"])["ok"] is True
    assert git_status(repo, cfg)["staged"] == []

    res = git_commit(repo, cfg, "First draft")
    assert res["ok"] is True and res["committed"] is True
    assert git_status(repo, cfg)["count"] == 0


def test_commit_staged_vs_commit_all_excludes_proseview(tmp_path: Path):
    repo = tmp_path / "noignore"
    repo.mkdir()
    _git(["init", "-q", "-b", "main"], repo)
    _git(["config", "user.name", "Test Writer"], repo)
    _git(["config", "user.email", "writer@example.com"], repo)
    (repo / "a.md").write_text("A1\n", encoding="utf-8")
    (repo / "b.md").write_text("B1\n", encoding="utf-8")
    _git(["add", "a.md", "b.md"], repo)
    _git(["commit", "-q", "-m", "seed"], repo)

    # Deliberately NO .gitignore ignoring .proseview/
    pv_dir = repo / ".proseview" / "backups"
    pv_dir.mkdir(parents=True)
    (pv_dir / "snap.json").write_text("{}", encoding="utf-8")

    (repo / "a.md").write_text("A2\n", encoding="utf-8")
    (repo / "b.md").write_text("B2\n", encoding="utf-8")

    cfg = Config.load(repo)
    st = git_status(repo, cfg)
    assert {r["path"] for r in st["changes"]} == {"a.md", "b.md"}

    # Stage only a.md -> Commit only commits a.md
    assert git_stage(repo, ["a.md"])["ok"] is True
    assert git_commit(repo, cfg, "Update A")["ok"] is True
    st_after = git_status(repo, cfg)
    assert [r["path"] for r in st_after["changes"]] == ["b.md"]

    # Commit all commits b.md but leaves .proseview/ out
    assert git_commit(repo, cfg, "Update B")["ok"] is True
    committed = _git(["ls-tree", "-r", "--name-only", "HEAD"], repo).stdout.splitlines()
    assert "a.md" in committed
    assert "b.md" in committed
    assert not any(p.startswith(".proseview") for p in committed)

    # Now add a .gitignore that ignores .proseview/ — Commit all must still succeed
    (repo / ".gitignore").write_text(".proseview/\n", encoding="utf-8")
    (pv_dir / "snap2.json").write_text("{}", encoding="utf-8")
    (repo / "c.md").write_text("C1\n", encoding="utf-8")
    assert git_commit(repo, cfg, "Add gitignore and C")["ok"] is True
    committed2 = _git(["ls-tree", "-r", "--name-only", "HEAD"], repo).stdout.splitlines()
    assert ".gitignore" in committed2
    assert "c.md" in committed2
    assert not any(p.startswith(".proseview") for p in committed2)


def test_discard_text_deleted_binary_and_untracked_root_file(book: Path):
    cfg = Config.load(book)

    # 1. Modified tracked text file -> backup in .proseview/backups/ before restoring
    opening = book / "manuscript" / "ch01" / "01-opening.md"
    original_text = opening.read_text(encoding="utf-8")
    opening.write_text(original_text + "\nDRAFT TO DISCARD\n", encoding="utf-8")
    res_txt = git_discard(book, cfg, "manuscript/ch01/01-opening.md")
    assert res_txt["ok"] is True and res_txt["action"] == "restored"
    assert res_txt.get("backup_path", "").startswith(".proseview/backups/")
    assert (book / res_txt["backup_path"]).is_file()
    backup_json = json.loads((book / res_txt["backup_path"]).read_text(encoding="utf-8"))
    assert "DRAFT TO DISCARD" in backup_json["content"]
    assert opening.read_text(encoding="utf-8") == original_text

    # 2. Deleted tracked file -> restored without backup error
    opening.unlink()
    res_del = git_discard(book, cfg, "manuscript/ch01/01-opening.md")
    assert res_del["ok"] is True and res_del["action"] == "restored"
    assert opening.read_text(encoding="utf-8") == original_text

    # 3. Binary modified file -> copy saved to .proseview/trash/ before restoring
    bin_path = book / "cover.bin"
    bin_v1 = b"\x00\x01\x02v1"
    bin_v2 = b"\x00\x01\x02v2-edited"
    bin_path.write_bytes(bin_v1)
    _git(["add", "cover.bin"], book)
    _git(["commit", "-q", "-m", "add binary"], book)
    bin_path.write_bytes(bin_v2)
    res_bin = git_discard(book, cfg, "cover.bin")
    assert res_bin["ok"] is True and res_bin["action"] == "restored"
    assert res_bin.get("trash_path", "").startswith(".proseview/trash/")
    assert (book / res_bin["trash_path"]).read_bytes() == bin_v2
    assert bin_path.read_bytes() == bin_v1

    # 4. Untracked file at repo root (outside repo_tab.folders) -> moved to .proseview/trash/
    scratch = book / "root-scratch.md"
    scratch.write_text("scratch idea\n", encoding="utf-8")
    res_unt = git_discard(book, cfg, "root-scratch.md")
    assert res_unt["ok"] is True and res_unt["action"] == "trashed"
    assert not scratch.exists()
    assert (book / res_unt["trash_path"]).read_text(encoding="utf-8") == "scratch idea\n"


def test_merge_and_rebase_in_progress_block_writes(book: Path):
    cfg = Config.load(book)
    (book / "x.md").write_text("x\n", encoding="utf-8")
    git_dir = book / ".git"
    (git_dir / "MERGE_HEAD").write_text("0" * 40 + "\n", encoding="utf-8")

    st = git_status(book, cfg)
    assert st["in_progress"] == "merge"
    assert "merge" in git_stage(book, ["x.md"])["error"].lower()
    assert "merge" in git_unstage(book, ["x.md"])["error"].lower()
    assert "merge" in git_discard(book, cfg, "x.md")["error"].lower()
    assert "merge" in git_commit(book, cfg, "blocked")["error"].lower()
    assert "merge" in git_push(book)["error"].lower()

    (git_dir / "MERGE_HEAD").unlink()
    (git_dir / "rebase-merge").mkdir()
    assert git_status(book, cfg)["in_progress"] == "rebase"
    assert "rebase" in git_commit(book, cfg, "blocked")["error"].lower()


def test_hook_failure_and_missing_user_email_return_plain_errors(book: Path):
    cfg = Config.load(book)
    (book / "h.md").write_text("hello\n", encoding="utf-8")

    # Failing pre-commit hook
    hook = book / ".git" / "hooks" / "pre-commit"
    hook.write_text("#!/bin/sh\necho 'error: hook rejected' >&2\nexit 1\n", encoding="utf-8")
    hook.chmod(hook.stat().st_mode | stat.S_IXUSR)
    res = git_commit(book, cfg, "try commit")
    assert res["ok"] is False
    assert "hook rejected" in res["error"]
    hook.unlink()

    # Missing user.email (with useConfigOnly so Git doesn't synthesize one from $USER@host)
    _git(["config", "--unset", "user.email"], book)
    _git(["config", "user.useConfigOnly", "true"], book)
    clean_env = {
        k: v for k, v in os.environ.items()
        if k not in {"GIT_COMMITTER_EMAIL", "GIT_AUTHOR_EMAIL", "EMAIL"}
    }
    clean_env["GIT_CONFIG_GLOBAL"] = "/dev/null"
    clean_env["GIT_CONFIG_NOSYSTEM"] = "1"
    with patch.dict(os.environ, clean_env, clear=True):
        res_email = git_commit(book, cfg, "no email")
        assert res_email["ok"] is False
        assert "email" in res_email["error"].lower()


def test_commit_hooks_can_still_use_wildcards(book: Path):
    """Literal pathspecs protect Discard, but must not leak into hooks."""
    (book / "h.md").write_text("hello\n", encoding="utf-8")
    hook = book / ".git" / "hooks" / "pre-commit"
    hook.write_text(
        "#!/bin/sh\necho \"checked: $(git diff --cached --name-only -- '*.md')\" >&2\nexit 1\n",
        encoding="utf-8",
    )
    hook.chmod(hook.stat().st_mode | stat.S_IXUSR)
    res = git_commit(book, Config.load(book), "try commit")
    assert res["ok"] is False
    assert "checked: h.md" in res["error"]


def test_rows_put_writing_first_and_name_plans(book: Path):
    cfg = Config.load(book)
    scene = next(p for p in sorted((book / cfg.manuscript_subdir).rglob("*.md")) if p.name != "README.md")
    scene.write_text(scene.read_text(encoding="utf-8") + "\nMore.\n", encoding="utf-8")
    (book / ".gitignore").write_text(".proseview/\n", encoding="utf-8")
    plans_dir = book / "plans"
    plans_dir.mkdir(exist_ok=True)
    (plans_dir / "PL-1001.md").write_text(
        "---\nnumber: PL-1001\ntitle: Fix the ending\n---\nBody.\n", encoding="utf-8")
    (plans_dir / "PL-1002.md").write_text("not a readable plan\n", encoding="utf-8")

    rows = git_status(book, cfg)["changes"]
    by_path = {r["path"]: r for r in rows}
    assert rows[0]["scene_path"]
    assert rows[0]["folder"] == scene.parent.name
    assert [r["path"] for r in rows[1:3]] == ["plans/PL-1001.md", "plans/PL-1002.md"]
    assert rows[-1]["path"] == ".gitignore"
    assert by_path["plans/PL-1001.md"]["title"] == "PL-1001 Fix the ending"
    assert by_path["plans/PL-1001.md"]["folder"] == ""
    assert by_path["plans/PL-1002.md"]["title"] == "PL-1002.md"
    assert by_path["plans/PL-1002.md"]["folder"] == "plans"


def test_timeout_prevents_hanging(book: Path):
    with patch("proseview.source_control.subprocess.run", side_effect=subprocess.TimeoutExpired(["git"], 15)):
        code, _out, err = _run_git_sc(book, ["status"])
    assert code == 124
    assert b"timed out" in err.lower()


def test_push_ahead_behind_no_upstream_and_commit_and_push_failure(tmp_path: Path):
    remote = tmp_path / "remote.git"
    _git(["init", "--bare", "-q", "-b", "main", str(remote)], tmp_path)

    book = tmp_path / "writer"
    book.mkdir()
    _git(["init", "-q", "-b", "main"], book)
    _git(["config", "user.name", "Test Writer"], book)
    _git(["config", "user.email", "writer@example.com"], book)
    (book / "s.md").write_text("one\n", encoding="utf-8")
    _git(["add", "s.md"], book)
    _git(["commit", "-q", "-m", "one"], book)
    cfg = Config.load(book)

    # No upstream
    assert git_status(book, cfg)["upstream"] == ""
    assert git_push(book)["ok"] is False

    # Add upstream and push
    _git(["remote", "add", "origin", str(remote)], book)
    _git(["push", "-q", "-u", "origin", "main"], book)

    # Commit & Push succeeds
    (book / "s.md").write_text("two\n", encoding="utf-8")
    res_cp = git_commit(book, cfg, "two", push=True)
    assert res_cp == {"ok": True, "committed": True, "pushed": True}
    assert git_status(book, cfg)["ahead"] == 0

    # Simulate remote moving ahead (other clone pushes)
    other = tmp_path / "other"
    _git(["clone", "-q", str(remote), str(other)], tmp_path)
    _git(["config", "user.name", "Other"], other)
    _git(["config", "user.email", "other@example.com"], other)
    (other / "s.md").write_text("remote-change\n", encoding="utf-8")
    _git(["add", "s.md"], other)
    _git(["commit", "-q", "-m", "remote"], other)
    _git(["push", "-q"], other)

    # Commit & Push when push is rejected keeps the commit and reports push_error
    (book / "local.md").write_text("local-change\n", encoding="utf-8")
    res_fail = git_commit(book, cfg, "local commit", push=True)
    assert res_fail["ok"] is True
    assert res_fail["committed"] is True
    assert res_fail["pushed"] is False
    assert res_fail["push_error"]
    st = git_status(book, cfg)
    assert st["ahead"] == 1
    assert st["count"] == 0

    # Fetch refreshes the upstream without integrating it or touching edits.
    head = _git(["rev-parse", "HEAD"], book).stdout
    (book / "s.md").write_text("another draft\n", encoding="utf-8")
    assert git_fetch(book) == {"ok": True}
    st_behind = git_status(book, cfg)
    assert st_behind["behind"] >= 1
    assert st_behind["has_remote"] and st_behind["ahead"] == 1
    assert _git(["rev-parse", "HEAD"], book).stdout == head
    assert (book / "s.md").read_text(encoding="utf-8") == "another draft\n"


def test_discard_selection_checks_confirmed_status_and_keeps_other_files(book: Path):
    cfg = Config.load(book)
    scene = "manuscript/ch01/01-opening.md"
    opening = book / scene
    original = opening.read_text(encoding="utf-8")
    staged = original + "\nStaged edits.\n"
    opening.write_text(staged, encoding="utf-8")
    _git(["add", "--", scene], book)
    draft = staged + "\nUnstaged edits.\n"
    opening.write_text(draft, encoding="utf-8")
    (book / "new.md").write_text("New draft.\n", encoding="utf-8")
    (book / "unselected.md").write_text("Keep this.\n", encoding="utf-8")

    result = git_discard_paths(book, cfg, [
        {"path": scene, "status": "M"},
        {"path": ".gitignore", "status": "M"},
        {"path": "new.md", "status": "U"},
        {"path": "unselected.md", "status": "M"},
    ])
    restored, clean, trashed, stale = result["results"]
    assert not result["ok"]
    assert restored["ok"] and opening.read_text(encoding="utf-8") == staged
    backup = json.loads((book / restored["backup_path"]).read_text(encoding="utf-8"))
    assert backup["content"] == draft
    assert not clean["ok"] and not stale["ok"]
    assert trashed["ok"] and not (book / "new.md").exists()
    assert (book / trashed["trash_path"]).read_text(encoding="utf-8") == "New draft.\n"
    assert (book / "unselected.md").read_text(encoding="utf-8") == "Keep this.\n"
    assert [row["path"] for row in git_status(book, cfg)["staged"]] == [scene]


def test_path_traversal_and_proseview_refused(book: Path):
    cfg = Config.load(book)
    for bad in ("../escape.md", "/etc/passwd", ".git/config", ".proseview/backups/x.json", "sub/../../out"):
        with pytest.raises((ValueError, PermissionError)):
            resolve_git_path(book, bad)
        with pytest.raises((ValueError, PermissionError)):
            git_diff(book, cfg, bad, render_diff=render_scene_diff_html)
        with pytest.raises((ValueError, PermissionError)):
            git_stage(book, [bad])
        with pytest.raises((ValueError, PermissionError)):
            git_discard(book, cfg, bad)


def test_smudge_filter_diffs_committed_and_staged_as_text(tmp_path: Path):
    """Equivalent to git-crypt: stored blobs are XOR/binary-prefixed, while
    ``cat-file --filters`` decodes both ``HEAD:<path>`` and ``:<path>``."""
    repo = tmp_path / "cryptbook"
    repo.mkdir()
    _git(["init", "-q", "-b", "main"], repo)
    _git(["config", "user.name", "Test Writer"], repo)
    _git(["config", "user.email", "writer@example.com"], repo)

    filter_py = tmp_path / "crypt_filter.py"
    filter_py.write_text(
        "import sys\n"
        "MAGIC = b'\\x00GITCRYPT\\x00'\n"
        "data = sys.stdin.buffer.read()\n"
        "mode = sys.argv[1]\n"
        "if mode == 'clean':\n"
        "    sys.stdout.buffer.write(MAGIC + data[::-1])\n"
        "else:\n"
        "    sys.stdout.buffer.write(data[len(MAGIC):][::-1] if data.startswith(MAGIC) else data)\n",
        encoding="utf-8",
    )
    py_exe = sys.executable.replace("\\", "/")
    flt_path = str(filter_py).replace("\\", "/")
    _git(["config", "filter.fake-crypt.clean", f'"{py_exe}" "{flt_path}" clean'], repo)
    _git(["config", "filter.fake-crypt.smudge", f'"{py_exe}" "{flt_path}" smudge'], repo)
    _git(["config", "filter.fake-crypt.required", "true"], repo)
    (repo / ".gitattributes").write_text("secret.md filter=fake-crypt\n", encoding="utf-8")

    secret = repo / "secret.md"
    secret.write_text("Chapter One\nThe vault was locked.\n", encoding="utf-8")
    _git(["add", ".gitattributes", "secret.md"], repo)
    _git(["commit", "-q", "-m", "secret v1"], repo)

    # Verify stored blob really starts with \x00GITCRYPT (raw is binary/encrypted)
    raw_blob = subprocess.run(
        ["git", "cat-file", "-p", "HEAD:secret.md"], cwd=repo, capture_output=True, check=True
    ).stdout
    assert raw_blob.startswith(b"\x00GITCRYPT")

    # Stage v2, modify working tree to v3
    secret.write_text("Chapter One\nThe vault was opened.\n", encoding="utf-8")
    _git(["add", "secret.md"], repo)
    secret.write_text("Chapter One\nThe vault was empty.\n", encoding="utf-8")

    cfg = Config.load(repo)
    staged_diff = git_diff(repo, cfg, "secret.md", staged=True, render_diff=render_scene_diff_html)
    assert staged_diff["ok"] is True and staged_diff["binary"] is False
    assert "locked" in staged_diff["diff_html"] and "opened" in staged_diff["diff_html"]

    work_diff = git_diff(repo, cfg, "secret.md", staged=False, render_diff=render_scene_diff_html)
    assert work_diff["ok"] is True and work_diff["binary"] is False
    assert "opened" in work_diff["diff_html"] and "empty" in work_diff["diff_html"]

    preview = git_diff(repo, cfg, "secret.md", render_diff=lambda *args: render_review_diff("secret.md", *args))
    result = git_stage_change(repo, "secret.md", preview["stage_key"], lambda old, new: take_review_change(
        old, new, disk_is_old=True, view=preview["view"], change="0", key=preview["key"],
    ))
    assert result["ok"]
    assert _git(["cat-file", "--filters", ":secret.md"], repo).stdout == secret.read_text()


def test_stage_change_preserves_index_bytes_and_rejects_a_stale_diff(book: Path):
    path = "stage[1].md"
    file = book / path
    indexed = b"\xef\xbb\xbf---\r\ntitle: Before\r\n---\r\n\r\nFirst draft.\r\n\r\nSecond draft.\n"
    file.write_bytes(indexed)
    _git(["add", "--", path], book)
    worktree = indexed.replace(b"Before", b"After").replace(b"Second draft", b"Second revision")
    file.write_bytes(worktree)
    cfg = Config.load(book)

    def preview():
        return git_diff(book, cfg, path, render_diff=lambda *args: render_review_diff(path, *args))

    before = preview()

    def stage_title(diff):
        return git_stage_change(book, path, diff["stage_key"], lambda old, new: take_review_change(
            old, new, disk_is_old=True, view=diff["view"], change="f:title", key=diff["key"],
        ))

    lock = book / ".git" / "index.lock"
    lock.touch()
    try:
        blocked = stage_title(before)
        assert not blocked["ok"] and "updating the index" in blocked["error"]
        assert lock.exists()
    finally:
        lock.unlink()

    assert stage_title(before)["ok"]
    assert file.read_bytes() == worktree
    shown = subprocess.check_output(["git", "show", f":{path}"], cwd=book)
    assert shown == indexed.replace(b"Before", b"After")
    assert stage_title(before)["conflict"]
    current = preview()
    file.write_bytes(worktree + b"\nTyped elsewhere.\n")
    assert stage_title(current)["conflict"]
    assert subprocess.check_output(["git", "show", f":{path}"], cwd=book) == shown


def test_unstage_change_preserves_a_staged_rename_and_later_worktree_edits(book: Path):
    old, new = "before[1].md", "after[1].md"
    committed = "---\ntitle: Before\n---\n\nThe notebook was red.\n\n" + "An unchanged paragraph about the notebook.\n" * 10
    (book / old).write_text(committed, encoding="utf-8")
    _git(["add", "--", old], book)
    _git(["commit", "-qm", "Add notebook"], book)
    _git(["mv", "--", old, new], book)
    staged = committed.replace("title: Before", "title: After").replace("was red", "was blue")
    file = book / new
    file.write_text(staged, encoding="utf-8")
    _git(["add", "--", new], book)
    cfg = Config.load(book)

    diff = git_diff(book, cfg, new, staged=True, render_diff=lambda *args: render_review_diff(new, *args))
    assert diff["orig_path"] == old
    working = staged.replace("was blue", "was green") + "\nA later note.\n"
    file.write_text(working, encoding="utf-8")

    def unstage_title():
        return git_unstage_change(book, new, diff["unstage_key"], lambda indexed, head: take_review_change(
            indexed, head, disk_is_old=False, view=diff["view"], change="f:title", key=diff["key"],
        ))

    assert unstage_title()["ok"]
    assert unstage_title()["conflict"]
    assert file.read_text(encoding="utf-8") == working
    assert _git(["show", f":{new}"], book).stdout == staged.replace("title: After", "title: Before")
    renamed = next(row for row in git_status(book, cfg)["staged"] if row["path"] == new)
    assert renamed["status"] == "R" and renamed["orig_path"] == old

def test_http_git_endpoints_roundtrip(book: Path):
    import queue
    from proseview.discuss import DiscussManager

    token = "test-session-token"
    handler_cls = _make_handler(
        get_html=lambda: "<html></html>",
        get_analysis_json=lambda part="": b"{}",
        invalidate=lambda kind="content", changed_paths=(): None,
        subscribe=lambda: queue.Queue(),
        unsubscribe=lambda q: None,
        publish_event=lambda ev: None,
        repo_root=str(book),
        discuss_manager=DiscussManager(book),
        session_token=token,
    )
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler_cls)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        def req(method: str, path: str, body: dict | None = None) -> dict:
            data = json.dumps(body).encode("utf-8") if body is not None else None
            r = urllib.request.Request(
                f"http://127.0.0.1:{port}{path}",
                data=data,
                method=method,
                headers={"X-Proseview-Session": token, "Content-Type": "application/json"},
            )
            with urllib.request.urlopen(r, timeout=10) as resp:
                return json.loads(resp.read().decode("utf-8"))

        opening = book / "manuscript" / "ch01" / "01-opening.md"
        opening.write_text(opening.read_text(encoding="utf-8") + "\nHTTP edit.\n", encoding="utf-8")

        st = req("GET", "/api/git/status")
        assert st["ok"] is True and st["count"] == 1

        diff = req("GET", "/api/git/diff?path=manuscript/ch01/01-opening.md&staged=0&mode=inline&context=changes")
        assert diff["ok"] is True and "HTTP edit." in diff["diff_html"]

        assert req("POST", "/api/git/stage", {"paths": ["manuscript/ch01/01-opening.md"]})["ok"] is True
        assert req("POST", "/api/git/unstage", {"all": True})["ok"] is True
        assert req("POST", "/api/git/commit", {"message": "via http", "push": False})["ok"] is True
        assert req("GET", "/api/git/status")["count"] == 0

        # Safe root dotfiles like .gitignore are openable and readable via /repo-file
        gi = book / ".gitignore"
        gi.write_text(".proseview/\n*.tmp\n", encoding="utf-8")
        st_gi = req("GET", "/api/git/status")
        gi_row = next(r for r in st_gi["changes"] if r["path"] == ".gitignore")
        assert gi_row["openable"] is True
        rf = req("GET", "/repo-file?path=.gitignore")
        assert rf["ok"] is True and rf["node"]["is_text"] is True
        assert ".proseview/" in rf["node"]["body"]
    finally:
        server.shutdown()
        server.server_close()


def test_literal_pathspecs_do_not_match_wildcards(tmp_path: Path):
    """P0 #1: discarding or staging `ch[1].md` must never touch `ch1.md`."""
    repo = tmp_path / "glob"
    repo.mkdir()
    _git(["init", "-q", "-b", "main"], repo)
    _git(["config", "user.name", "Test Writer"], repo)
    _git(["config", "user.email", "writer@example.com"], repo)
    bracket = repo / "ch[1].md"
    plain = repo / "ch1.md"
    bracket.write_text("bracket-v1\n", encoding="utf-8")
    plain.write_text("plain-v1\n", encoding="utf-8")
    _git(["add", "--", "ch[1].md", "ch1.md"], repo)
    _git(["commit", "-q", "-m", "seed"], repo)

    bracket.write_text("bracket-v2\n", encoding="utf-8")
    plain.write_text("plain-v2\n", encoding="utf-8")
    cfg = Config.load(repo)

    # Stage & unstage ch[1].md must not touch ch1.md
    assert git_stage(repo, ["ch[1].md"])["ok"] is True
    st = git_status(repo, cfg)
    assert [r["path"] for r in st["staged"]] == ["ch[1].md"]
    assert git_unstage(repo, ["ch[1].md"])["ok"] is True

    # Discard ch[1].md must restore ch[1].md and leave ch1.md edited
    res = git_discard(repo, cfg, "ch[1].md")
    assert res["ok"] is True
    assert bracket.read_text(encoding="utf-8") == "bracket-v1\n"
    assert plain.read_text(encoding="utf-8") == "plain-v2\n"


def test_discard_keeps_copy_in_trash_when_max_backups_is_zero(book: Path):
    """P0 #2: when max_backups is 0, Discard still keeps a copy in trash."""
    cfg_file = book / ".proseview.yaml"
    existing_cfg = cfg_file.read_text(encoding="utf-8") if cfg_file.exists() else ""
    cfg_file.write_text(existing_cfg + "\nmax_backups: 0\n", encoding="utf-8")
    _git(["add", ".proseview.yaml"], book)
    _git(["commit", "-q", "-m", "disable backups"], book)

    opening = book / "manuscript" / "ch01" / "01-opening.md"
    original = opening.read_text(encoding="utf-8")
    opening.write_text(original + "\nKEEP ME IN TRASH\n", encoding="utf-8")

    res = git_discard(book, Config.load(book), "manuscript/ch01/01-opening.md")
    assert res["ok"] is True and res["action"] == "restored"
    assert "backup_path" not in res
    assert res.get("trash_path", "").startswith(".proseview/trash/")
    assert "KEEP ME IN TRASH" in (book / res["trash_path"]).read_text(encoding="utf-8")
    assert opening.read_text(encoding="utf-8") == original


def test_commit_unstages_proseview_staged_in_terminal(tmp_path: Path):
    """P1 #2: `.proseview/` staged outside Proseview is never committed."""
    repo = tmp_path / "staged_pv"
    repo.mkdir()
    _git(["init", "-q", "-b", "main"], repo)
    _git(["config", "user.name", "Test Writer"], repo)
    _git(["config", "user.email", "writer@example.com"], repo)
    (repo / "a.md").write_text("v1\n", encoding="utf-8")
    _git(["add", "a.md"], repo)
    _git(["commit", "-q", "-m", "seed"], repo)

    pv_file = repo / ".proseview" / "secret.json"
    pv_file.parent.mkdir(parents=True)
    pv_file.write_text('{"secret": true}\n', encoding="utf-8")
    _git(["add", "-f", ".proseview/secret.json"], repo)
    cfg = Config.load(repo)

    # When .proseview/ is the only staged file, refuse to commit it
    res_only = git_commit(repo, cfg, "should not commit internal")
    assert res_only["ok"] is False
    assert "nothing to commit" in res_only["error"].lower()

    # When staged alongside a real change, commit the real change only
    _git(["add", "-f", ".proseview/secret.json"], repo)
    (repo / "a.md").write_text("v2\n", encoding="utf-8")
    _git(["add", "a.md"], repo)
    res = git_commit(repo, cfg, "real edit")
    assert res["ok"] is True
    committed = _git(["ls-tree", "-r", "--name-only", "HEAD"], repo).stdout.splitlines()
    assert "a.md" in committed
    assert not any(p.startswith(".proseview") for p in committed)


def test_multiline_hook_error_and_plain_rejected_push_message(tmp_path: Path):
    """P1 #3 & P2 #5: full hook output, plain push guidance, 60s commit timeout."""
    from proseview.source_control import COMMIT_TIMEOUT_S

    assert COMMIT_TIMEOUT_S == 60.0

    remote = tmp_path / "remote.git"
    _git(["init", "--bare", "-q", "-b", "main", str(remote)], tmp_path)

    book = tmp_path / "writer"
    book.mkdir()
    _git(["init", "-q", "-b", "main"], book)
    _git(["config", "user.name", "Test Writer"], book)
    _git(["config", "user.email", "writer@example.com"], book)
    (book / "s.md").write_text("one\n", encoding="utf-8")
    _git(["add", "s.md"], book)
    _git(["commit", "-q", "-m", "one"], book)
    _git(["remote", "add", "origin", str(remote)], book)
    _git(["push", "-q", "-u", "origin", "main"], book)

    cfg = Config.load(book)

    # Multi-line failing pre-commit hook preserves all lines
    hook = book / ".git" / "hooks" / "pre-commit"
    hook.write_text("#!/bin/sh\necho 'First hook line' >&2\necho 'Second hook detail' >&2\nexit 1\n", encoding="utf-8")
    hook.chmod(hook.stat().st_mode | stat.S_IXUSR)
    (book / "s.md").write_text("two\n", encoding="utf-8")
    res_hook = git_commit(book, cfg, "hook fail")
    assert res_hook["ok"] is False
    assert "First hook line" in res_hook["error"]
    assert "Second hook detail" in res_hook["error"]
    hook.unlink()

    # Remote moves ahead -> push error explains to pull in plain words
    other = tmp_path / "other"
    _git(["clone", "-q", str(remote), str(other)], tmp_path)
    _git(["config", "user.name", "Other"], other)
    _git(["config", "user.email", "other@example.com"], other)
    (other / "s.md").write_text("remote\n", encoding="utf-8")
    _git(["add", "s.md"], other)
    _git(["commit", "-q", "-m", "remote"], other)
    _git(["push", "-q"], other)

    res_push = git_commit(book, cfg, "local", push=True)
    assert res_push["ok"] is True and res_push["pushed"] is False
    assert "pull in a terminal" in res_push["push_error"].lower()
    assert "failed to push some refs" not in res_push["push_error"].lower()


def test_unstage_rename_clears_both_paths(tmp_path: Path):
    """P2 #4: unstaging [new_path, orig_path] clears both sides of a rename."""
    repo = tmp_path / "ren"
    repo.mkdir()
    _git(["init", "-q", "-b", "main"], repo)
    _git(["config", "user.name", "Test Writer"], repo)
    _git(["config", "user.email", "writer@example.com"], repo)
    (repo / "old.md").write_text("line 1\nline 2\nline 3\nline 4\nline 5\n", encoding="utf-8")
    _git(["add", "old.md"], repo)
    _git(["commit", "-q", "-m", "seed"], repo)
    _git(["mv", "old.md", "new.md"], repo)

    cfg = Config.load(repo)
    st = git_status(repo, cfg)
    row = st["staged"][0]
    assert row["status"] == "R" and row["orig_path"] == "old.md"

    assert git_unstage(repo, [row["path"], row["orig_path"]])["ok"] is True
    assert git_status(repo, cfg)["staged"] == []


def test_smart_commit_context_and_modes(book: Path):
    cfg = Config.load(book)
    # Clean repo fails gracefully
    empty = git_smart_commit_context(book, cfg)
    assert empty["ok"] is False and "no uncommitted" in empty["error"].lower()

    # Dirty repo with modified, untracked, binary, and ignored .proseview/
    opening = book / "manuscript" / "ch01" / "01-opening.md"
    opening.write_text(opening.read_text(encoding="utf-8") + "\nExtra beat.\n", encoding="utf-8")
    new_note = book / "docs" / "notes.md"
    new_note.parent.mkdir(parents=True, exist_ok=True)
    new_note.write_text("# Notes\n\nA new note.\n", encoding="utf-8")
    bin_file = book / "cover.bin"
    bin_file.write_bytes(b"\x00\x01\x02\x03binary")
    pv_dir = book / ".proseview"
    pv_dir.mkdir(exist_ok=True)
    (pv_dir / "state.json").write_text("{}", encoding="utf-8")

    # staged_only with nothing staged
    st_empty = git_smart_commit_context(book, cfg, staged_only=True)
    assert st_empty["ok"] is False and "no staged" in st_empty["error"].lower()

    ctx = git_smart_commit_context(book, cfg, staged_only=False)
    assert ctx["ok"] is True
    paths = [f["path"] for f in ctx["files"]]
    assert "manuscript/ch01/01-opening.md" in paths
    assert "docs/notes.md" in paths
    assert "cover.bin" in paths
    assert not any(p.startswith(".proseview/") for p in paths)
    assert "binary file" in ctx["prompt_context"].lower()
    assert "--- /dev/null" in ctx["prompt_context"]

    # Stage only opening.md -> staged_only returns only opening.md
    assert git_stage(book, ["manuscript/ch01/01-opening.md"])["ok"] is True
    st_ctx = git_smart_commit_context(book, cfg, staged_only=True)
    assert st_ctx["ok"] is True
    assert [f["path"] for f in st_ctx["files"]] == ["manuscript/ch01/01-opening.md"]


def test_git_commit_paths_preserves_unrelated_staged_and_dirty_files(book: Path):
    cfg = Config.load(book)

    opening = book / "manuscript" / "ch01" / "01-opening.md"
    opening.write_text(opening.read_text(encoding="utf-8") + "\nLine A.\n", encoding="utf-8")
    # Bracket filename tests literal pathspec handling
    bracket = book / "manuscript" / "ch01" / "ch[1].md"
    bracket.write_text("# Bracket\n\nSafe literal path.\n", encoding="utf-8")
    sibling = book / "manuscript" / "ch01" / "ch1.md"
    sibling.write_text("# Sibling\n\nMust stay dirty.\n", encoding="utf-8")
    other_staged = book / "notes.md"
    other_staged.write_text("# Staged elsewhere\n", encoding="utf-8")
    _git(["add", "notes.md"], book)

    # Commit a group containing modified + bracket untracked file only
    msg = "feat: revise opening and add bracket note\n\nKeep sibling and notes.md untouched.\n\nBREAKING CHANGE: No breaking change."
    res = git_commit_paths(
        book,
        cfg,
        ["manuscript/ch01/01-opening.md", "manuscript/ch01/ch[1].md"],
        msg,
    )
    assert res["ok"] is True and res["committed"] is True
    assert res["hash"] and res["subject"] == "feat: revise opening and add bracket note"

    # Full multi-line body preserved
    body = _git(["log", "-1", "--format=%B"], book).stdout
    assert "Keep sibling and notes.md untouched." in body
    assert "BREAKING CHANGE: No breaking change." in body

    # Committed files are gone from status; unrelated staged + dirty remain intact
    st = git_status(book, cfg)
    assert [r["path"] for r in st["staged"]] == ["notes.md"]
    assert [r["path"] for r in st["changes"]] == ["manuscript/ch01/ch1.md"]

    # Staged rename commits cleanly together
    _git(["mv", "manuscript/ch01/ch[1].md", "manuscript/ch01/ch-renamed.md"], book)
    res_ren = git_commit_paths(book, cfg, ["manuscript/ch01/ch-renamed.md"], "refactor: rename bracket file")
    assert res_ren["ok"] is True
    ren_files = _git(["show", "--name-status", "--format=", "HEAD"], book).stdout
    assert "ch[1].md" in ren_files and "ch-renamed.md" in ren_files

    # Still preserves unrelated staged notes.md and untracked ch1.md
    st2 = git_status(book, cfg)
    assert [r["path"] for r in st2["staged"]] == ["notes.md"]
    assert [r["path"] for r in st2["changes"]] == ["manuscript/ch01/ch1.md"]


def test_git_commit_paths_unborn_repo_and_hook_failure(tmp_path: Path):
    repo = tmp_path / "unborn"
    repo.mkdir()
    _git(["init", "-q", "-b", "main"], repo)
    _git(["config", "user.name", "Test Writer"], repo)
    _git(["config", "user.email", "writer@example.com"], repo)
    (repo / "a.md").write_text("alpha\n", encoding="utf-8")
    (repo / "b.md").write_text("beta\n", encoding="utf-8")
    _git(["add", "b.md"], repo)
    cfg = Config.load(repo)

    res = git_commit_paths(repo, cfg, ["a.md"], "feat: add alpha")
    assert res["ok"] is True and res["hash"]
    st = git_status(repo, cfg)
    assert [r["path"] for r in st["staged"]] == ["b.md"]

    # Pre-commit hook failure returns clean error and leaves b.md staged
    hook = repo / ".git" / "hooks" / "pre-commit"
    hook.write_text("#!/bin/sh\necho 'Blocked by hook' >&2\nexit 1\n", encoding="utf-8")
    hook.chmod(hook.stat().st_mode | stat.S_IXUSR)
    fail = git_commit_paths(repo, cfg, ["b.md"], "feat: add beta")
    assert fail["ok"] is False and "Blocked by hook" in fail["error"]
    assert [r["path"] for r in git_status(repo, cfg)["staged"]] == ["b.md"]


def test_smart_commit_preview_waits_for_whole_groups_and_checks_paths():
    preview = SmartCommitPreview({"draft/one.md", "draft/two.md"})
    first = {"message": 'Revision: Keep "{this}"\n\nFirst body.', "paths": ["draft/one.md", "other.md"]}
    second = {"paths": ["draft/one.md", "draft/two.md"], "message": "Correction: Fix the date"}
    text = json.dumps({"groups": [first, second]})
    first_end = text.index("}, {") + 1

    assert preview.feed(text[:10]) == []
    assert preview.feed(text[10:first_end - 1]) == []
    assert preview.feed(text[first_end - 1:first_end]) == [{
        "id": "grp-1", "paths": ["draft/one.md"],
        "subject": 'Revision: Keep "{this}"', "message": first["message"],
    }]
    assert preview.feed(text[first_end:]) == [{
        "id": "grp-2", "paths": ["draft/two.md"],
        "subject": second["message"], "message": second["message"],
    }]


def test_git_commit_skill_and_smart_plan_routes(book: Path, monkeypatch):
    import queue
    import urllib.error
    from proseview.discuss import DiscussManager, action_instruction, _attach_skill_input
    from .transport_fakes import CodexFakeClient

    monkeypatch.setenv("XDG_STATE_HOME", str(book.parent / "state"))

    class SmartCommitFakeClient(CodexFakeClient):
        def __init__(self, callback, _agent=None):
            super().__init__(callback, agent="codex")
            self.reply_payload = {}
            self.preview_gate = None

        def request(self, method, params, *, timeout=None):
            if method == "turn/start" and params.get("outputSchema"):
                self.prompts.append(params["input"][0]["text"])
                tid = params["threadId"]
                turn_id = "turn-smart-1"
                text = json.dumps(self.reply_payload)
                gate = self.preview_gate
                def emit():
                    time.sleep(0.01)
                    deltas = [text[:16], text[16:-2]] if gate else [text[:16]]
                    for delta in deltas:
                        self.callback({
                            "method": "item/agentMessage/delta",
                            "params": {"threadId": tid, "turnId": turn_id, "delta": delta},
                        })
                    if gate:
                        gate.wait(5)
                    self.callback({
                        "method": "item/completed",
                        "params": {
                            "threadId": tid,
                            "turnId": turn_id,
                            "item": {"id": f"answer-{turn_id}", "type": "agentMessage", "phase": "final_answer", "text": text},
                        },
                    })
                    self.callback({
                        "method": "turn/completed",
                        "params": {"threadId": tid, "turn": {"id": turn_id, "status": "completed"}},
                    })
                threading.Thread(target=emit, daemon=True).start()
                return {"turn": {"id": turn_id, "status": "inProgress"}}
            return super().request(method, params, timeout=timeout)

    import time
    opening_path = "manuscript/ch01/01-opening.md"
    group_paths = [opening_path, *(f"plans/opening-note-{i}.md" for i in range(3))]
    opening_message = (
        "Expansion: Add Rena’s second attempt to open the safe\n\n"
        "In Opening Ledger, Rena tries the combination again before leaving for the shop. "
        "The safe still will not open."
    )
    fake_holder: dict[str, object] = {
        "reply_payload": {
            "groups": [{
                "paths": [*group_paths, "does/not/exist.md"],
                "message": opening_message,
            }]
        }
    }

    def make_client(callback, _agent=None):
        c = SmartCommitFakeClient(callback, _agent)
        c.reply_payload = fake_holder["reply_payload"]
        fake_holder["client"] = c
        return c

    dm = DiscussManager(book, client_factory=make_client)
    try:
        # Skill is exposed in list_skills() with scope Proseview and in discuss_settings()
        skills = dm.list_skills(agent="codex")
        gc_skill = next((s for s in skills if s["name"] == "git_commit"), None)
        assert gc_skill is not None
        assert gc_skill["path"] == "proseview:git_commit"
        assert gc_skill["scope"] == "Proseview"
        settings_ids = [s["id"] for s in dm.discuss_settings()["skills"]]
        assert "git_commit" in settings_ids

        # Leave a file outside the proposed group to exercise the fallback group.
        opening = book / opening_path
        opening.write_text(
            opening.read_text(encoding="utf-8")
            + "\nRena turned the dial once more. It stopped at the same notch. She left for the shop.\n",
            encoding="utf-8",
        )
        extra = book / "notes-extra.md"
        extra.write_text("Extra notes.\n", encoding="utf-8")
        for path in group_paths[1:]:
            (book / path).write_text("Notes for the opening scene.\n", encoding="utf-8")
        _git(["add", *group_paths], book)

        # Trigger plan via HTTP route /api/git/smart-plan and execute via /api/git/commit-group
        token = "test-smart-token"
        progress_events = []
        handler_cls = _make_handler(
            get_html=lambda: "<html></html>",
            get_analysis_json=lambda part="": b"{}",
            invalidate=lambda kind="content", changed_paths=(): None,
            subscribe=lambda: queue.Queue(),
            unsubscribe=lambda q: None,
            publish_event=progress_events.append,
            repo_root=str(book),
            discuss_manager=dm,
            session_token=token,
        )
        server = ThreadingHTTPServer(("127.0.0.1", 0), handler_cls)
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            def post(path: str, body: dict) -> tuple[int, dict]:
                req = urllib.request.Request(
                    f"http://127.0.0.1:{port}{path}",
                    data=json.dumps(body).encode("utf-8"),
                    headers={"Content-Type": "application/json", "X-Proseview-Session": token},
                    method="POST",
                )
                try:
                    with urllib.request.urlopen(req, timeout=10) as resp:
                        return resp.status, json.loads(resp.read().decode("utf-8"))
                except urllib.error.HTTPError as err:
                    return err.code, json.loads(err.read().decode("utf-8"))

            code, plan = post("/api/git/smart-plan", {
                "mode": "group", "agent": "codex", "client_request_id": "smart-request-1",
            })
            assert code == 200 and plan["ok"] is True
            assert progress_events == [
                {"type": "git:smart-progress", "request_id": "smart-request-1", "stage": stage}
                for stage in ("starting-agent", "planning", "receiving", "checking")
            ]
            assert len(plan["groups"]) == 2
            assert plan["groups"][0]["paths"] == group_paths
            assert plan["groups"][0]["subject"] == opening_message.splitlines()[0]
            assert plan["groups"][0]["message"] == opening_message
            assert plan["groups"][1]["paths"] == ["notes-extra.md"]
            assert "Smart Commit did not summarize these changes:\n\n- notes-extra.md" in plan["groups"][1]["message"]

            client = fake_holder["client"]
            gate = client.preview_gate = threading.Event()
            stream_request = urllib.request.Request(
                f"http://127.0.0.1:{port}/api/git/smart-plan",
                data=json.dumps({"mode": "group", "agent": "codex"}).encode("utf-8"),
                headers={
                    "Content-Type": "application/json", "X-Proseview-Session": token,
                    "Accept": "application/x-ndjson",
                },
                method="POST",
            )
            with urllib.request.urlopen(stream_request, timeout=3) as stream:
                try:
                    assert stream.headers.get_content_type() == "application/x-ndjson"
                    assert [json.loads(stream.readline())["stage"] for _ in range(3)] == [
                        "starting-agent", "planning", "receiving",
                    ]
                    assert json.loads(stream.readline()) == {
                        "type": "group", **plan["groups"][0],
                    }
                finally:
                    gate.set()
                    client.preview_gate = None
                assert json.loads(stream.readline()) == {"type": "progress", "stage": "checking"}
                assert json.loads(stream.readline()) == {"type": "result", "result": plan}

            staged_code, staged = post("/api/git/smart-plan", {"mode": "staged", "agent": "codex"})
            assert staged_code == 200 and staged["staged_only"] is True
            assert staged["groups"] == plan["groups"][:1]

            client.reply_payload = {"message": opening_message}
            draft_code, draft = post("/api/git/smart-plan", {"mode": "draft", "agent": "codex"})
            assert draft_code == 200 and draft["staged_only"] is True
            assert draft["message"] == opening_message

            assert len(client.prompts) == 4
            for prompt in client.prompts:
                for prefix in ("Revision:", "Correction:", "Draft:", "Expansion:"):
                    assert f"`{prefix}`" in prompt
                assert "Revision: Cut the repeated exchange in Chapter 4" in prompt
                assert "Correction: Remove the duplicate paragraph in Chapter 4" in prompt
                assert "why the change was made or what it affects" in prompt
                assert "Conventional Commit" not in prompt

            # Execute group 1 via /api/git/commit-group
            c_code, c_res = post("/api/git/commit-group", {
                "paths": plan["groups"][0]["paths"],
                "message": plan["groups"][0]["message"],
            })
            assert c_code == 200 and c_res["ok"] is True and c_res["hash"]
            assert _git(["log", "-1", "--format=%B"], book).stdout.strip() == opening_message
            assert [r["path"] for r in git_status(book, Config.load(book))["changes"]] == ["notes-extra.md"]

            custom_rule = "Use the author’s custom commit format for this book."
            dm.save_discuss_settings({"book": {"skill_prompts": {"git_commit": custom_rule}}})
            assert action_instruction(book, "git_commit") == custom_rule
            inp = [{"type": "text", "text": "Commit please"}]
            _attach_skill_input(inp, {"name": "git_commit", "path": "proseview:git_commit"}, root=book)
            assert custom_rule in inp[0]["text"]

            client.reply_payload = {"message": "docs: add extra notes\n\nSave the new notes for reference."}
            d_code, d_res = post("/api/git/smart-plan", {"mode": "draft", "agent": "codex"})
            assert d_code == 200 and d_res["ok"] is True
            assert d_res["staged_only"] is False
            assert d_res["message"].startswith("docs: add extra notes")
            assert custom_rule in client.prompts[-1]
        finally:
            server.shutdown()
            server.server_close()
    finally:
        dm.close()

    # AI-off server returns 400 cleanly
    no_ai_cls = _make_handler(
        get_html=lambda: "<html></html>",
        get_analysis_json=lambda part="": b"{}",
        invalidate=lambda kind="content", changed_paths=(): None,
        subscribe=lambda: queue.Queue(),
        unsubscribe=lambda q: None,
        publish_event=lambda ev: None,
        repo_root=str(book),
        discuss_manager=None,
        session_token="no-ai-token",
    )
    srv2 = ThreadingHTTPServer(("127.0.0.1", 0), no_ai_cls)
    port2 = srv2.server_address[1]
    t2 = threading.Thread(target=srv2.serve_forever, daemon=True)
    t2.start()
    try:
        req = urllib.request.Request(
            f"http://127.0.0.1:{port2}/api/git/smart-plan",
            data=json.dumps({"mode": "group"}).encode("utf-8"),
            headers={"Content-Type": "application/json", "X-Proseview-Session": "no-ai-token"},
            method="POST",
        )
        try:
            urllib.request.urlopen(req, timeout=10)
            assert False, "Expected 400 when AI is off"
        except urllib.error.HTTPError as err:
            assert err.code == 400
            payload = json.loads(err.read().decode("utf-8"))
            assert payload["ok"] is False and "off" in payload["error"].lower()
    finally:
        srv2.shutdown()
        srv2.server_close()
