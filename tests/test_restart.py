"""Settings > Restart Proseview: the server starts itself again in place."""

from __future__ import annotations

import json
import shutil
import sys
import threading
import time
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

from proseview import server as server_mod
from proseview.discuss import DiscussManager, _OneOff
from proseview.remote import LAPTOP_ONLY_PATHS

FIXTURE = Path(__file__).resolve().parent.parent / "fixtures" / "demo-repo"


def _post(base: str, path: str, token: str) -> tuple[int, dict]:
    request = urllib.request.Request(
        base + path, data=b"{}",
        headers={"Content-Type": "application/json", "X-Proseview-Session": token},
    )
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            return response.status, json.loads(response.read())
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read() or b"{}")


@pytest.fixture
def handler_server():
    manager = DiscussManager(FIXTURE)
    handler = server_mod._make_handler(
        lambda: "<html></html>", lambda: b"{}",
        lambda *a, **k: None, lambda: None, lambda q: None, lambda e: None,
        str(FIXTURE), manager, "token",
    )
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield handler, manager, f"http://127.0.0.1:{httpd.server_address[1]}"
    httpd.shutdown()
    httpd.server_close()


def test_restart_is_unavailable_without_a_running_server(handler_server):
    _, _, base = handler_server
    status, body = _post(base, "/api/restart", "token")
    assert status == 404 and body["ok"] is False


def test_restart_needs_the_page_token(handler_server):
    handler, _, base = handler_server
    calls: list[int] = []
    handler.request_restart = staticmethod(lambda: calls.append(1))
    status, _ = _post(base, "/api/restart", "wrong")
    assert status == 403 and calls == []


def test_restart_is_refused_while_an_agent_is_working(handler_server):
    handler, manager, base = handler_server
    calls: list[int] = []
    handler.request_restart = staticmethod(lambda: calls.append(1))
    pending = _OneOff()
    manager._one_offs["x"] = pending
    status, body = _post(base, "/api/restart", "token")
    assert status == 409 and "agent" in body["error"] and calls == []

    pending.done.set()
    assert _post(base, "/api/restart", "token") == (200, {"ok": True})
    # The reply goes out first, so the page hears back before the server stops.
    deadline = time.monotonic() + 5
    while not calls and time.monotonic() < deadline:
        time.sleep(0.01)
    assert calls == [1]


def test_restart_works_from_the_phone_too():
    assert "/api/restart" not in LAPTOP_ONLY_PATHS


def test_restart_command_keeps_book_options_and_the_port_in_use(tmp_path: Path):
    argv = server_mod._restart_argv(tmp_path, 7844, 1.5, True)
    assert argv[:4] == [sys.executable, "-m", "proseview", "serve"]
    assert argv[argv.index("--root") + 1] == str(tmp_path.resolve())
    assert argv[argv.index("--port") + 1] == "7844"
    assert argv[argv.index("--interval") + 1] == "1.5"
    assert "--remote" in argv and "--open" not in argv
    assert "--remote" not in server_mod._restart_argv(tmp_path, 7843, 2.0, False)


def test_serve_shuts_down_cleanly_then_restarts_on_the_same_port(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    root = tmp_path / "book"
    shutil.copytree(FIXTURE, root, ignore=shutil.ignore_patterns("server.json"))
    restarted: list[list[str]] = []
    monkeypatch.setattr(server_mod, "_restart_process", restarted.append)
    thread = threading.Thread(target=server_mod.serve, args=(root,), kwargs={"port": 0}, daemon=True)
    thread.start()
    runtime = root / ".proseview" / "server.json"
    deadline = time.monotonic() + 20
    while not runtime.is_file() and time.monotonic() < deadline:
        time.sleep(0.05)
    info = json.loads(runtime.read_text(encoding="utf-8"))

    assert _post(info["url"], "/api/restart", info["session_token"]) == (200, {"ok": True})
    thread.join(timeout=20)
    assert not thread.is_alive()
    assert not runtime.exists()  # cleaned up exactly as on Ctrl-C
    assert len(restarted) == 1
    argv = restarted[0]
    assert argv[argv.index("--port") + 1] == str(info["port"])
    assert argv[argv.index("--root") + 1] == str(root.resolve())


def test_session_check_tells_an_old_page_when_a_new_run_answers(handler_server):
    _, _, base = handler_server

    def current(token: str) -> bool:
        url = base + "/api/session?token=" + token
        with urllib.request.urlopen(url, timeout=10) as response:
            body = json.loads(response.read())
            assert response.headers["Cache-Control"] == "no-store"
        assert set(body) == {"ok", "current"}  # never echoes the token
        return body["current"]

    assert current("token") is True  # the run that rendered the page
    assert current("older-run") is False  # a new run, so reload now
    assert current("") is False
