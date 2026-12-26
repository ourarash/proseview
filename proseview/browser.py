"""Proseview in a web browser, with no server: the "Start a new book" page.

The site runs this module in Pyodide, in a Web Worker. Each request the page
makes is fed through the same handler the local server uses, from memory
instead of a socket, so every route behaves as it does on a writer's own
computer. The book lives in ``/my-novel``, which the worker keeps in the
browser's own storage.

There are no threads or processes in a browser: git is simply absent, and an
export runs inside the request that starts it.
"""

from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path
from typing import Any

from .books import FIRST_SCENE, seed_book  # noqa: F401 - FIRST_SCENE is re-exported
from .config import Config
from .discuss import DiscussManager
from .export_dashboard import ExportJobs
from .generator import build_analysis_payload, build_dashboard
from .privacy import PrivacyLock
from .server import _make_handler

ROOT = Path("/my-novel")
SESSION = "browser"

_cache: dict[str, Any] = {"html": None, "analysis": None}
_events: list[str] = []


def seed(root: Path = ROOT) -> None:
    """Give an empty book its first chapter and scene."""
    seed_book(root)


def unpack_book(archive: Path | str, target: Path | str) -> None:
    """Unpack a zip of a book into *target*, keeping each file's date."""
    import os
    import time

    with zipfile.ZipFile(archive) as book:
        for info in book.infolist():
            path = Path(book.extract(info, target))
            stamp = time.mktime(info.date_time + (0, 0, -1))
            os.utime(path, (stamp, stamp))


def open_book(root: Path | str, *, demo: bool = False) -> None:
    """Serve the book at *root* instead of ``/my-novel``.

    The online demo runs the same server on the Alice book, unpacked into
    memory, so a visitor's changes last until they leave or reload the page.
    Its chat panel opens with a sample conversation (:mod:`.demo_chat`).
    """
    global ROOT, _handler_class, _demo
    ROOT = Path(root)
    _demo = demo
    _handler_class = None
    _cache["html"] = _cache["analysis"] = None
    _events.clear()
    _listed.clear()


def _get_html() -> str:
    if _cache["html"] is None:
        _cache["html"] = build_dashboard(ROOT, Config.load(ROOT), session_token=SESSION)
        if not _listed:
            _file_changes()
    return _cache["html"]


def _get_analysis_json(part: str = "") -> bytes:
    # One build serves every part here: the page takes what it needs.
    if _cache["analysis"] is None:
        _cache["analysis"] = json.dumps(build_analysis_payload(ROOT, Config.load(ROOT))).encode("utf-8")
    return _cache["analysis"]


#: The sidebar's files at the last change, to tell when one was added or
#: removed. The installed app's file watcher does this; here nothing watches.
_listed: list[dict[str, str | None]] = []


def _file_changes() -> dict[str, Any] | None:
    """Which sidebar files appeared or went, with the new tree, as the watcher says."""
    from .repo import build_sidebar_tree, sidebar_file_changes, sidebar_files

    try:
        sidebar = build_sidebar_tree(ROOT, Config.load(ROOT))
    except Exception:  # noqa: BLE001 -- a stale file list is never worth a failed save
        return None
    listed = sidebar_files(sidebar)
    before = _listed[0] if _listed else None
    _listed[:] = [listed]
    if before is None:
        return None
    change = sidebar_file_changes(before, listed)
    if not (change["added"] or change["removed"]):
        return None
    return {**change, "sidebar": sidebar}


def _invalidate(kind: str = "content", changed_paths: tuple[str, ...] = ()) -> None:
    _cache["html"] = _cache["analysis"] = None
    if kind == "content" and changed_paths:
        payload: dict[str, Any] = {"type": "reload", "paths": list(changed_paths)}
        files = _file_changes()
        if files:
            payload["files"] = files
        _events.append(json.dumps(payload))
    else:
        _events.append("reload" if kind == "content" else f"reload:{kind}")


def _publish(payload: dict[str, Any]) -> None:
    _events.append(json.dumps(payload))


_handler_class = None
_demo = False


def _discuss_event(conversation_id: str, event_type: str, data: dict[str, Any]) -> None:
    """An event for one conversation's stream; the page routes it there."""
    _events.append(json.dumps({"proseview_discuss": conversation_id, "event": event_type, "data": data}))


def _discuss_manager() -> DiscussManager:
    if _demo:
        from .demo_chat import DemoDiscussManager

        return DemoDiscussManager(ROOT, _discuss_event)
    return DiscussManager(ROOT)


def _browser_refusal(method: str, path: str) -> str:
    """What the page answers, instead of its handler, to a request for work
    that needs an agent or the web: a browser can start neither, in the demo
    or in a book of the visitor's own."""
    from .demo_chat import AGENT_RUNS, FEED_RUNS, NO_AGENT, NO_FEEDS

    if method != "POST":
        return ""
    return NO_AGENT if path in AGENT_RUNS else NO_FEEDS if path in FEED_RUNS else ""


def _handler():
    global _handler_class
    if _handler_class is None:
        bound = _make_handler(
            _get_html, _get_analysis_json, _invalidate,
            lambda: None, lambda q: None, _publish,
            str(ROOT), _discuss_manager(), SESSION,
            export_jobs=ExportJobs(on_written=_invalidate, inline=True),
            privacy=PrivacyLock(available=False),
        )

        class InMemory(bound):
            def setup(self) -> None:
                self.rfile = io.BytesIO(self.request)
                self.wfile = io.BytesIO()

            def finish(self) -> None:
                self.response = self.wfile.getvalue()

        _handler_class = InMemory
    return _handler_class


def book_zip(root: Path | None = None) -> bytes:
    """The book as a zip of its folder, to carry into the installed app."""
    root = ROOT if root is None else root
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(root.rglob("*")):
            relative = path.relative_to(root)
            # Proseview's own working files (backups, conversations) stay behind.
            if path.is_file() and relative.parts[0] != ".proseview":
                archive.write(path, Path(root.name) / relative)
    return buffer.getvalue()


def request(method: str, path: str, body: bytes = b"", headers: dict[str, str] | None = None) -> dict[str, Any]:
    """Answer one request from the page: status, headers, body and the
    live-reload events it caused."""
    refused = _browser_refusal(method, path.split("?")[0])
    if refused:
        response = {"status": 400, "headers": {"Content-Type": "application/json"},
                    "body": json.dumps({"ok": False, "error": refused}).encode("utf-8")}
    elif method == "GET" and path.split("?")[0] == "/browser/book.zip":
        data = book_zip(ROOT)
        response = {
            "status": 200,
            "headers": {
                "Content-Type": "application/zip",
                "Content-Disposition": 'attachment; filename="my-novel.zip"',
            },
            "body": data,
        }
    else:
        lines = [f"{method} {path} HTTP/1.1", "Host: localhost"]
        # The page and this handler are one program here, so the loopback
        # checks meant for a socket are answered as a local server would be.
        for key, value in (headers or {}).items():
            if key.lower() not in {"host", "origin", "content-length"}:
                lines.append(f"{key}: {value}")
        lines.append(f"Content-Length: {len(body)}")
        raw = ("\r\n".join(lines) + "\r\n\r\n").encode("latin-1") + body
        answer = _handler()(raw, ("127.0.0.1", 0), None).response
        head, _, payload = answer.partition(b"\r\n\r\n")
        status_line, *header_lines = head.decode("latin-1").split("\r\n")
        response = {
            "status": int(status_line.split()[1]),
            "headers": dict(line.split(": ", 1) for line in header_lines if ": " in line),
            "body": payload,
        }
    response["events"] = _events[:]
    _events.clear()
    return response
