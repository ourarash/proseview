"""The in-browser app (proseview.browser): a new book's first scene, and
requests answered from memory by the same handler the local server uses."""

from __future__ import annotations

import io
import shutil
import time
import json
import zipfile
from pathlib import Path

import pytest

from proseview import browser


@pytest.fixture
def book(tmp_path: Path, monkeypatch) -> Path:
    root = tmp_path / "my-novel"
    root.mkdir()
    monkeypatch.setattr(browser, "ROOT", root)
    monkeypatch.setattr(browser, "_handler_class", None)
    monkeypatch.setattr(browser, "_cache", {"html": None, "analysis": None})
    monkeypatch.setattr(browser, "_events", [])
    browser.seed(root)
    return root


def _post(path: str, data: dict) -> dict:
    return browser.request(
        "POST", path, json.dumps(data).encode("utf-8"),
        {"Content-Type": "application/json", "X-Proseview-Session": browser.SESSION, "Origin": "https://example.org"},
    )


def test_seed_starts_an_empty_book_and_leaves_a_used_one_alone(tmp_path: Path):
    browser.seed(tmp_path / "new")
    scene = tmp_path / "new" / "manuscript" / "ch01" / "01-first-scene.md"
    assert scene.read_text(encoding="utf-8") == browser.FIRST_SCENE

    used = tmp_path / "used"
    (used / "notes.md").parent.mkdir()
    (used / "notes.md").write_text("mine", encoding="utf-8")
    browser.seed(used)
    assert [p.name for p in used.iterdir()] == ["notes.md"]


def test_dashboard_and_data_come_from_the_book(book: Path):
    page = browser.request("GET", "/")
    assert page["status"] == 200
    assert b'id="repoSidebar"' in page["body"] and b"First scene" in page["body"]

    data = browser.request("GET", "/data.json")
    assert data["status"] == 200
    assert data["headers"]["Content-Type"].startswith("application/json")
    json.loads(data["body"])


def test_creating_a_file_saves_it_and_tells_the_page_to_reload(book: Path):
    reply = _post("/api/files/create", {"parent": "manuscript", "name": "ch02", "kind": "folder"})
    assert reply["status"] == 201, reply["body"]
    assert (book / "manuscript" / "ch02").is_dir()
    assert reply["events"] and "ch02" in reply["events"][0]
    # Events are handed over once.
    assert browser.request("GET", "/data.json")["events"] == []


def test_adding_repo_folder_endpoint(book: Path):
    (book / "source").mkdir()
    reply = _post("/api/files/add-folder", {"folder": "source"})
    assert reply["status"] == 200, reply["body"]
    data = json.loads(reply["body"])
    assert data["ok"] is True
    assert "source" in data["folders"]
    assert reply["events"] and ".proseview.yaml" in reply["events"][0]


def test_book_zip_holds_the_book_but_not_proseviews_working_files(book: Path):
    (book / ".proseview" / "backups").mkdir(parents=True)
    (book / ".proseview" / "backups" / "x.md").write_text("old", encoding="utf-8")

    reply = browser.request("GET", "/browser/book.zip")
    assert reply["status"] == 200 and reply["headers"]["Content-Type"] == "application/zip"
    names = zipfile.ZipFile(io.BytesIO(reply["body"])).namelist()
    assert names == ["my-novel/manuscript/ch01/01-first-scene.md"]


def test_an_epub_export_is_done_when_the_request_that_starts_it_returns(book: Path):
    reply = _post("/api/export/start", {"details": {"title": "My Novel", "author": "A. Writer", "format": "epub"}})
    assert reply["status"] == 202, reply["body"]
    job = json.loads(reply["body"])

    done = json.loads(browser.request("GET", f"/api/export/jobs/{job['id']}")["body"])
    assert done["state"] == "done", done
    (file,) = done["result"]["files"]
    assert file["path"].endswith(".epub") and (book / file["path"]).is_file()


def test_a_word_export_runs_in_the_browser_and_downloads(book: Path):
    reply = _post("/api/export/start", {"details": {"title": "My Novel", "author": "A. Writer", "format": "docx"}})
    assert reply["status"] == 202, reply["body"]
    job = json.loads(reply["body"])

    done = json.loads(browser.request("GET", f"/api/export/jobs/{job['id']}")["body"])
    assert done["state"] == "done", done
    (file,) = done["result"]["files"]
    assert file["path"].endswith(".docx") and file["checks"]["ready"], file
    download = browser.request("GET", f"/api/export/file?path={file['path']}")
    assert download["status"] == 200 and bytes(download["body"])[:2] == b"PK"


# ── The online demo: the same app on the Alice book ───────────────────────

DEMO_BOOK = Path(__file__).resolve().parent.parent / "fixtures" / "demo-book"


@pytest.fixture
def demo(tmp_path: Path, monkeypatch) -> Path:
    root = tmp_path / "demo-book"
    shutil.copytree(DEMO_BOOK, root, ignore=shutil.ignore_patterns("backups", "server.json"))
    monkeypatch.setattr(browser, "_cache", {"html": None, "analysis": None})
    monkeypatch.setattr(browser, "_events", [])
    monkeypatch.setattr(browser, "ROOT", browser.ROOT)
    monkeypatch.setattr(browser, "_handler_class", None)
    monkeypatch.setattr(browser, "_demo", False)
    browser.open_book(root, demo=True)
    return root


def test_unpacking_a_book_keeps_each_files_date(tmp_path: Path):
    archive = tmp_path / "book.zip"
    with zipfile.ZipFile(archive, "w") as book:
        book.writestr(zipfile.ZipInfo("demo-book/manuscript/a.md", (2026, 12, 1, 9, 30, 0)), "Once.")
    browser.unpack_book(archive, tmp_path / "out")
    scene = tmp_path / "out" / "demo-book" / "manuscript" / "a.md"
    assert scene.read_text(encoding="utf-8") == "Once."
    assert time.localtime(scene.stat().st_mtime)[:5] == (2026, 12, 1, 9, 30)


def test_the_demo_chat_opens_with_a_sample_and_answers_honestly(demo: Path):
    opened = _post("/api/discuss/conversations/open", {"kind": "scene", "path": "ch01/01-down-the-rabbit-hole.md",
                                                      "agent": "claude"})
    assert opened["status"] == 200, opened["body"]
    snapshot = json.loads(opened["body"])["snapshot"]
    assert [m["role"] for m in snapshot["messages"]] == ["user", "assistant"]
    assert "Sample conversation" in snapshot["notices"][0]["message"]
    assert snapshot["connection"] == "Live"

    cid = snapshot["conversation_id"]
    asked = _post(f"/api/discuss/conversations/{cid}/questions",
                  {"client_request_id": "r1", "question": "Tighten the fall?"})
    assert asked["status"] == 202, asked["body"]
    event = json.loads(asked["events"][-1])
    assert event["proseview_discuss"] == cid and event["event"] == "snapshot"
    last = event["data"]["messages"][-1]
    assert last["role"] == "assistant" and "online demo" in last["text"]


def test_the_demo_says_plainly_what_needs_an_agent_or_the_web(demo: Path):
    for path in ("/api/setup-links/run", "/api/scene/beatmap/generate", "/api/arcs/run"):
        reply = _post(path, {})
        assert reply["status"] == 400
        assert "in the browser has no agent" in json.loads(reply["body"])["error"]
    feeds = _post("/api/reading-room/refresh", {})
    assert "from the web" in json.loads(feeds["body"])["error"]


def test_a_new_book_in_the_browser_says_plainly_what_needs_an_agent_or_the_web(book: Path):
    # Start a new book (site/write/) has no agent or web either: a plain
    # note, not a Python error the page cannot read.
    for path in ("/api/setup-links/run", "/api/arcs/run"):
        reply = _post(path, {})
        assert reply["status"] == 400
        assert "in the browser has no agent" in json.loads(reply["body"])["error"]
    feeds = _post("/api/reading-room/refresh", {})
    assert "from the web" in json.loads(feeds["body"])["error"]


def test_the_demo_shows_the_books_plans_and_saves_new_ones(demo: Path):
    listed = json.loads(browser.request("GET", "/api/plans")["body"])
    assert {p["number"] for p in listed["plans"]} >= {"PL-1001", "PL-1002", "PL-1003"}
    made = _post("/api/plans/create", {"title": "Try a plan", "scenes": ["ch01/01-down-the-rabbit-hole.md"]})
    assert made["status"] == 200, made["body"]
    assert (demo / "plans" / "PL-1004.md").is_file()


def test_a_new_file_shows_in_the_sidebar_without_a_reload(demo: Path):
    # Nothing watches the files in a browser, so a save that adds one says so
    # itself, with the new tree, as the installed app's watcher does.
    browser.request("GET", "/")
    made = _post("/api/plans/create", {"title": "Try a plan"})
    reloads = [json.loads(e) for e in made["events"] if e.startswith("{")]
    files = next(r["files"] for r in reloads if r.get("files"))
    assert files["added"] == ["plans/PL-1004.md"]
    plans = next(n for n in files["sidebar"] if n["path"] == "plans")
    assert "plans/PL-1004.md" in {c["path"] for c in plans["children"]}
    saved = _post("/api/plans/save", {"number": "PL-1004", "title": "Renamed"})
    assert not any('"files"' in e for e in saved["events"])


def test_the_demo_group_opens_with_a_sample_and_answers_honestly(demo: Path):
    listed = _post("/api/discuss/group-history", {"action": "list"})
    rows = json.loads(listed["body"])["sessions"]
    assert [row["id"] for row in rows] == ["demo-sample"]
    # No threads in a browser: a message is answered by the time it is accepted.
    sent = _post("/api/discuss/group-run", {"action": "submit", "group_id": "demo-sample", "request_id": "r1",
                                            "message_id": "m1", "seats": [1, 2], "text": "And the marmalade?"})
    group = json.loads(sent["body"])["group"]
    assert group["status"] == "idle"
    replies = [turn for turn in group["turns"] if turn["role"] == "critic"][-2:]
    assert all("no agent" in turn["text"] for turn in replies)
