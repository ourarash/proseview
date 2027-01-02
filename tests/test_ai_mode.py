"""No-AI mode: every server route is AI or not, and AI routes are refused when off."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

from proseview import ai_mode
from proseview.discuss import DiscussManager

FIXTURE = Path(__file__).resolve().parent.parent / "fixtures" / "demo-repo"
SERVER = Path(__file__).resolve().parent.parent / "proseview" / "server.py"

# Every route literal in server.py, sorted by whether it belongs to an AI
# feature. A new route fails test_every_route_is_listed until it is added to
# one of these, so each feature has to decide.
AI_ROUTES = {
    '/api/git/smart-plan',
    '/ai/clients/heartbeat',
    '/ai/clients/register',
    '/ai/proposals',
    '/ai/proposals/',
    '/api/arcs',
    '/api/arcs/',
    '/api/arcs/copy-to-plan',
    '/api/arcs/edit',
    '/api/arcs/ends',
    '/api/arcs/run',
    '/api/arcs/scene',
    '/api/arcs/stop',
    '/api/discuss/',
    '/api/discuss/actions',
    '/api/discuss/agents',
    '/api/discuss/beatmap-settings',
    '/api/discuss/chat-images',
    '/api/discuss/chat-images/',
    '/api/discuss/claude/login',
    '/api/discuss/claude/login-status',
    '/api/discuss/compare-quote',
    '/api/discuss/conversations/([^/]+)/(snapshot|events)',
    '/api/discuss/conversations/([^/]+)/approvals/([^/]+)',
    '/api/discuss/conversations/([^/]+)/changes',
    '/api/discuss/conversations/([^/]+)/changes/apply',
    '/api/discuss/conversations/([^/]+)/context-preview',
    '/api/discuss/conversations/([^/]+)/follow-up',
    '/api/discuss/conversations/([^/]+)/fork',
    '/api/discuss/conversations/([^/]+)/history/([^/]+)/(open|rename|remove|export|archive|unarchive)',
    '/api/discuss/conversations/([^/]+)/history/list',
    '/api/discuss/conversations/([^/]+)/model',
    '/api/discuss/conversations/([^/]+)/new',
    '/api/discuss/conversations/([^/]+)/notices/([^/]+)/dismiss',
    '/api/discuss/conversations/([^/]+)/questions',
    '/api/discuss/conversations/([^/]+)/queue/([^/]+)/cancel',
    '/api/discuss/conversations/([^/]+)/queue/([^/]+)/send-now',
    '/api/discuss/conversations/([^/]+)/side-questions',
    '/api/discuss/conversations/([^/]+)/side-questions/([^/]+)/stop',
    '/api/discuss/conversations/([^/]+)/tasks/([^/]+)/findings/([^/]+)/decision',
    '/api/discuss/conversations/([^/]+)/tasks/([^/]+)/findings/([^/]+)/proposal',
    '/api/discuss/conversations/([^/]+)/tasks/([^/]+)/proposal',
    '/api/discuss/conversations/([^/]+)/tasks/([^/]+)/status',
    '/api/discuss/conversations/([^/]+)/tasks/clear',
    '/api/discuss/conversations/([^/]+)/turns/([^/]+)/stop',
    '/api/discuss/conversations/open',
    '/api/discuss/craft-context',
    '/api/discuss/discuss-settings',
    '/api/discuss/format_patch',
    '/api/discuss/group-chat-models',
    '/api/discuss/group-fork',
    '/api/discuss/group-history',
    '/api/discuss/group-moderator',
    '/api/discuss/group-progress',
    '/api/discuss/group-run',
    '/api/discuss/group-settings',
    '/api/discuss/group-stop',
    '/api/discuss/group-turn',
    '/api/discuss/highlight-suggest',
    '/api/discuss/models',
    '/api/discuss/scene-image-settings',
    '/api/discuss/skills',
    '/api/discuss/suggestion-settings',
    '/api/discuss/suggestion-try',
    '/api/reading-room/craft-example',
    '/api/reentry/generate',
    '/api/scene/beatmap',
    '/api/scene/beatmap/delete',
    '/api/scene/beatmap/generate',
    '/api/scene/beatmap/patch',
    '/api/scene/beatmap/status',
    '/api/scene/beatmap?',
    '/api/scene/image/cancel',
    '/api/scene/image/chat',
    '/api/scene/image/dismiss',
    '/api/scene/image/generate',
    '/api/scene/image/insert',
    '/api/scene/image/preview',
    '/api/scene/image/promote',
    '/api/scene/image/remove',
    '/api/scene/image/select',
    '/api/scene/image/status',
    '/api/setup-links',
    '/api/setup-links/',
    '/api/setup-links/edit',
    '/api/setup-links/passages',
    '/api/setup-links/run',
    '/api/setup-links/stop',
}

NOT_AI_ROUTES = {
    '/api/app-settings',
    '/api/backups',
    '/api/backups/stats',
    '/api/book/setup',
    '/api/book/setup/preview',
    '/api/book/setup/save',
    '/api/book/setup/share',
    '/api/books/open',
    '/api/longform/edit',
    '/api/longform/outline',
    '/api/longform/quit-check',
    '/api/longform/scenes',
    '/api/export/',
    '/api/export/cover',
    '/api/export/file',
    '/api/export/jobs/([0-9a-f]{32})',
    '/api/export/open',
    '/api/export/outline',
    '/api/export/pdf',
    '/api/export/preview',
    '/api/export/preview/([0-9a-f]{32})/((?:OEBPS|word)/[A-Za-z0-9._/-]+|page-\\d{3}\\.png)',
    '/api/export/reveal',
    '/api/export/selections',
    '/api/export/start',
    '/api/obsidian/backlinks',
    '/api/obsidian/index',
    '/api/obsidian/rename-plan',
    '/api/git/commit',
    '/api/git/commit-group',
    '/api/git/diff',
    '/api/diff/take',
    '/api/diff/undo',
    '/api/git/discard',
    '/api/git/fetch',
    '/api/git/push',
    '/api/git/stage',
    '/api/git/stage-change',
    '/api/git/status',
    '/api/git/unstage',
    '/api/git/unstage-change',
    '/api/files/add-folder',
    '/api/files/create',
    '/api/files/delete',
    '/api/files/rename',
    '/api/files/reveal',
    '/api/files/save',
    '/api/plans',
    '/api/plans/',
    '/api/plans/comment',
    '/api/plans/comment/delete',
    '/api/plans/comment/save',
    '/api/plans/create',
    '/api/plans/delete',
    '/api/plans/save',
    '/api/plans/source/save',
    '/api/plans/step',
    '/api/privacy',
    '/api/privacy/activity',
    '/api/privacy/idle',
    '/api/privacy/lock',
    '/api/privacy/password',
    '/api/privacy/unlock',
    '/api/read-aloud/audio',
    '/api/read-aloud/cancel',
    '/api/read-aloud/voices',
    '/api/reading-room/article',
    '/api/reading-room/forums',
    '/api/reading-room/image',
    '/api/reading-room/issue',
    '/api/reading-room/refresh',
    '/api/reading-room/saved',
    '/api/reading-room/settings',
    '/api/reading-room/writer-image',
    '/api/reentry?',
    '/api/remote',
    '/api/replace/apply',
    '/api/replace/preview',
    '/api/replace/undo',
    '/api/restart',
    '/api/scene/highlights?',
    '/api/scene/history',
    '/api/scene/history/diff?',
    '/api/scene/history/restore',
    '/api/scene/history?',
    '/api/scene/lexical?',
    '/api/scene/paragraph/write',
    '/api/scene/wrapping/preview',
    '/api/scene/wrapping/write',
    '/api/scenes/insert',
    '/api/scenes/insert/preview',
    '/api/scenes/insert/undo',
    '/api/chapters/insert',
    '/api/chapters/insert/preview',
    '/api/scenes/move',
    '/api/scenes/move/preview',
    '/api/files/rename/preview',
    '/api/files/delete/preview',
    '/api/scenes/plan',
    '/api/scenes/wrapping/apply',
    '/api/scenes/wrapping/catalog',
    '/api/scenes/wrapping/scan',
    '/api/scenes/wrapping/undo',
    '/api/session',
    '/api/settings',
    '/api/what-changed',
}


def _route_literals() -> set[str]:
    return set(re.findall(r'r?"(/(?:api|ai)/[^"]*)"', SERVER.read_text(encoding="utf-8")))


def _sample(literal: str) -> str:
    """A concrete path a route literal (or its regex) matches."""
    path = literal.rstrip("?")
    path = re.sub(r"\(\(\?:OEBPS\|word\)[^)]*\)\|page-\\d\{3\}\\\.png\)", "word/a.xml", path)
    path = path.replace("([0-9a-f]{32})", "0" * 32).replace("([^/]+)", "x")
    return re.sub(r"\(([a-z-]+)\|[^)]*\)", r"\1", path)


@pytest.fixture(autouse=True)
def state_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    return tmp_path / "state"


def test_every_route_is_listed():
    found = _route_literals()
    unlisted = found - AI_ROUTES - NOT_AI_ROUTES
    assert not unlisted, f"Say whether these routes are AI in tests/test_ai_mode.py: {sorted(unlisted)}"
    assert not AI_ROUTES & NOT_AI_ROUTES
    gone = (AI_ROUTES | NOT_AI_ROUTES) - found
    assert not gone, f"Routes no longer in server.py: {sorted(gone)}"


@pytest.mark.parametrize("literal", sorted(AI_ROUTES))
def test_ai_routes_are_classified_as_ai(literal):
    assert ai_mode.is_ai_route(_sample(literal))


@pytest.mark.parametrize("literal", sorted(NOT_AI_ROUTES))
def test_other_routes_are_not_ai(literal):
    assert not ai_mode.is_ai_route(_sample(literal))


def test_switch_is_saved_beside_privacy_settings_and_defaults_on(state_home: Path):
    assert ai_mode.ai_enabled() is True
    path = ai_mode.set_ai_enabled(False)
    assert path.parent == (state_home / "proseview")
    assert json.loads(path.read_text()) == {"ai": False}
    assert ai_mode.ai_enabled() is False
    ai_mode.set_ai_enabled(True)
    assert ai_mode.ai_enabled() is True
    with pytest.raises(ValueError):
        ai_mode.set_ai_enabled("no")  # type: ignore[arg-type]


@pytest.fixture
def server(monkeypatch: pytest.MonkeyPatch):
    from proseview.server import _make_handler

    spawned: list[object] = []
    looked_up: list[str] = []
    real_which = shutil.which

    def popen(*args, **kwargs):
        spawned.append(args[0] if args else kwargs.get("args"))
        raise AssertionError("no process may start with AI off")

    def which(name, *args, **kwargs):
        looked_up.append(name)
        return real_which(name, *args, **kwargs)

    monkeypatch.setattr(subprocess, "Popen", popen)
    monkeypatch.setattr(shutil, "which", which)
    manager = DiscussManager(FIXTURE)
    handler = _make_handler(
        lambda: '<!DOCTYPE html>\n<html lang="en"><body>prose</body></html>', lambda: b"{}",
        lambda *a, **k: None, lambda: None, lambda q: None, lambda payload: None,
        str(FIXTURE), manager, "token",
    )
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_address[1]}"

    def call(path: str, method: str = "GET", body: dict | None = None):
        data = None if body is None and method == "GET" else json.dumps(body or {}).encode()
        request = urllib.request.Request(
            base + path, data=data, method=method,
            headers={"Content-Type": "application/json", "X-Proseview-Session": "token"},
        )
        try:
            with urllib.request.urlopen(request, timeout=10) as response:
                raw = response.read()
                return response.status, json.loads(raw) if raw[:1] == b"{" else raw
        except urllib.error.HTTPError as exc:
            raw = exc.read() or b"{}"
            return exc.code, json.loads(raw) if raw[:1] == b"{" else raw

    call.spawned = spawned
    call.looked_up = looked_up
    call.manager = manager
    yield call
    httpd.shutdown()


@pytest.mark.parametrize("method", ["GET", "POST", "PATCH", "DELETE"])
def test_with_ai_off_every_ai_route_is_refused_and_nothing_starts(server, method):
    ai_mode.set_ai_enabled(False)
    for literal in sorted(AI_ROUTES):
        path = _sample(literal)
        if literal.endswith("?"):
            path += "?path=x.md"
        status, body = server(path, method)
        assert (status, body) == (403, {"ok": False, "error": "AI is off", "ai_off": True}), (method, path)
    assert server.spawned == []
    assert not {"codex", "claude", "agy"} & set(server.looked_up)


def test_with_ai_off_no_agent_is_probed(server):
    ai_mode.set_ai_enabled(False)
    agents = server.manager.agents()
    assert agents and not any(agent["available"] for agent in agents)
    assert server.looked_up == []


def test_with_ai_on_ai_routes_are_answered(server):
    status, body = server("/api/discuss/beatmap-settings")
    assert status == 200 and body["ok"] is True


def test_read_aloud_keeps_the_system_voice_but_drops_kokoro(server, monkeypatch):
    from proseview import speech

    probed: list[bool] = []
    monkeypatch.setattr(speech, "find_kokoro", lambda: probed.append(True))
    monkeypatch.setattr(speech.SpeechService, "_say_capabilities",
                        lambda self: {"available": True, "voices": [{"id": "Samantha"}]})
    ai_mode.set_ai_enabled(False)
    status, body = server("/api/read-aloud/voices")
    assert status == 200 and body["engines"]["kokoro"] == {"available": False, "voices": []}
    assert "say" in body["engines"] and probed == []
    status, body = server("/api/read-aloud/audio", "POST",
                          {"session": "a" * 32, "text": "Hello", "engine": "kokoro"})
    assert (status, body["error"]) == (403, "AI is off")


def test_app_settings_route_flips_the_switch(server, monkeypatch):
    assert server("/api/app-settings", "POST", {"ai": "off"})[0] == 400
    monkeypatch.setattr(server.manager, "any_busy", lambda: True)
    status, body = server("/api/app-settings", "POST", {"ai": False})
    assert status == 409 and body["busy"] is True
    assert ai_mode.ai_enabled() is True
    monkeypatch.setattr(server.manager, "any_busy", lambda: False)
    assert server("/api/app-settings", "POST", {"ai": False}) == (200, {"ok": True, "ai": False})
    assert ai_mode.ai_enabled() is False
    # Turning back on always works, AI off or not.
    assert server("/api/app-settings", "POST", {"ai": True}) == (200, {"ok": True, "ai": True})
    assert ai_mode.ai_enabled() is True


class _Alive:
    def __init__(self, uses_curator: bool = True) -> None:
        self.uses_curator = uses_curator

    def is_alive(self) -> bool:
        return True


def _links_running(mp):
    from proseview import setup_links
    mp.setattr(setup_links, "job_status", lambda root: {"active": True})


def _arcs_running(mp):
    from proseview import arcs
    mp.setattr(arcs, "job_status", lambda root: {"active": True})


def _beatmap_running(mp):
    from proseview import beatmap
    mp.setitem(beatmap._active_beatmap_jobs, "book:scene.md", {"agent": "claude"})


def _scene_image_running(mp):
    from proseview import scene_image
    mp.setitem(scene_image._active_image_jobs, "book:scene.md", {"active": True})


def _curator_running(mp):
    from proseview import reading_room
    reading_room.save_settings({"curator": "claude"})
    mp.setitem(reading_room._ACTIVE_BUILDS, Path("inspiration"), _Alive())


@pytest.mark.parametrize("start", [_links_running, _arcs_running, _beatmap_running,
                                   _scene_image_running, _curator_running])
def test_running_ai_jobs_keep_the_switch_on(server, monkeypatch, start):
    start(monkeypatch)
    status, body = server("/api/app-settings", "POST", {"ai": False})
    assert status == 409 and body["busy"] is True
    assert ai_mode.ai_enabled() is True


def test_a_rules_only_inspiration_build_does_not_keep_the_switch_on(server, monkeypatch):
    from proseview import reading_room
    reading_room.save_settings({"curator": "off"})
    monkeypatch.setitem(reading_room._ACTIVE_BUILDS, Path("inspiration"), _Alive(uses_curator=False))
    assert server("/api/app-settings", "POST", {"ai": False})[0] == 200


def test_a_curated_build_keeps_the_switch_on_after_the_curator_is_set_off(server, monkeypatch):
    from proseview import reading_room
    monkeypatch.setitem(reading_room._ACTIVE_BUILDS, Path("inspiration"), _Alive(uses_curator=True))
    reading_room.save_settings({"curator": "off"})
    status, body = server("/api/app-settings", "POST", {"ai": False})
    assert status == 409 and body["busy"] is True
    assert ai_mode.ai_enabled() is True


def test_reading_room_curator_is_off_without_forgetting_the_choice(state_home):
    from proseview import reading_room

    reading_room.save_settings({"curator": "claude"})
    ai_mode.set_ai_enabled(False)
    assert reading_room.load_settings()["curator"] == "off"
    reading_room.save_settings({"max_articles": 5})
    ai_mode.set_ai_enabled(True)
    assert reading_room.load_settings()["curator"] == "claude"


def test_page_is_marked_when_ai_is_off():
    from proseview.generator import build_dashboard

    def html_tag(page: str) -> str:
        return re.search(r"<html\b[^>]*>", page).group(0)

    assert 'data-ai="off"' not in html_tag(build_dashboard(FIXTURE))
    ai_mode.set_ai_enabled(False)
    assert 'data-ai="off"' in html_tag(build_dashboard(FIXTURE))
