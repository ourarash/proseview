"""Updates replace the process between turns, keeping durable conversations."""

from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path

import pytest

from proseview.codex_app_server import CodexAppServer, CodexProtocolError
from proseview.codex_installation import installation_signature
from proseview.discuss import DiscussManager

from .test_codex_app_server import _runnable


_SERVER = '''#!/usr/bin/env python3
import json, pathlib, sys, threading, time
VERSION = "v1"
base = pathlib.Path(__file__).parent
if "generate-json-schema" in sys.argv:
    out = pathlib.Path(sys.argv[sys.argv.index("--out") + 1]) / "v2"
    out.mkdir(parents=True)
    for name, body in {
        "ThreadStartParams.json": {}, "ThreadReadParams.json": {"includeTurns": True},
        "TurnStartParams.json": {"readableRoots": True} if VERSION == "v2" else {},
        "TurnInterruptParams.json": {}, "CommandRequestApproval.json": {},
    }.items():
        (out / name).write_text(json.dumps(body))
    raise SystemExit
store = base / "history.json"
threads = json.loads(store.read_text()) if store.exists() else {}
loaded = set()
lock = threading.Lock()
def send(message):
    with lock:
        print(json.dumps(message), flush=True)
def save():
    store.write_text(json.dumps(threads))
def finish(thread_id, turn):
    while (base / ("hold-" + thread_id)).exists():
        time.sleep(.01)
    turn["status"] = "completed"
    answer = {"type": "agentMessage", "id": "a-" + turn["id"], "phase": "final_answer", "text": "Answer " + turn["id"]}
    turn["items"].append(answer)
    save()
    send({"method": "item/completed", "params": {"threadId": thread_id, "turnId": turn["id"], "item": answer}})
    send({"method": "turn/completed", "params": {"threadId": thread_id, "turn": turn}})
def held_rpc(request_id):
    while (base / "hold-rpc").exists():
        time.sleep(.01)
    send({"id": request_id, "result": {"ok": True}})
for line in sys.stdin:
    msg = json.loads(line)
    method, p = msg.get("method"), msg.get("params", {})
    if method:
        with (base / "requests.jsonl").open("a") as f:
            f.write(json.dumps({"version": VERSION, "method": method, "params": p}) + "\\n")
    if method == "initialized" or not method:
        continue
    result = {}
    if method == "initialize":
        if VERSION == "v2":
            send({"method": "configWarning", "params": {"message": "Updated installation notice"}})
        result = {"userAgent": "fake/" + VERSION}
    elif method == "account/read":
        result = {"account": None if (base / "bad-auth").exists() else {"type": "apiKey"}, "requiresOpenaiAuth": True}
    elif method == "model/list":
        result = {"data": [{"id": "fake", "model": "fake", "displayName": "Fake", "isDefault": True}], "default": {"model": "fake", "effort": "medium"}}
    elif method == "config/read":
        result = {"config": {"model": "fake", "model_reasoning_effort": "medium"}}
    elif method == "thread/start":
        tid = "thread-" + str(len(threads) + 1)
        threads[tid] = {"id": tid, "turns": []}
        loaded.add(tid)
        save()
        result = {"thread": threads[tid]}
    elif method in ("thread/read", "thread/resume"):
        tid = p["threadId"]
        if tid not in threads:
            send({"id": msg["id"], "error": {"code": -32004, "message": "thread not found"}})
            continue
        if method == "thread/resume":
            loaded.add(tid)
        result = {"thread": threads[tid]}
    elif method == "turn/start":
        tid = p["threadId"]
        if tid not in loaded:
            send({"id": msg["id"], "error": {"code": -32000, "message": "thread not loaded"}})
            continue
        turn = {"id": "turn-" + str(len(threads[tid]["turns"]) + 1), "status": "inProgress", "items": [{"type": "userMessage", "content": p.get("input", [])}]}
        threads[tid]["turns"].append(turn)
        save()
        if not (base / "hold-turn-ack").exists():
            send({"id": msg["id"], "result": {"turn": turn}})
        send({"method": "turn/started", "params": {"threadId": tid, "turn": turn}})
        threading.Thread(target=finish, args=(tid, turn), daemon=True).start()
        continue
    elif method == "test/hold":
        threading.Thread(target=held_rpc, args=(msg["id"],), daemon=True).start()
        continue
    elif method == "test/approval":
        send({"id": 900, "method": "item/fileChange/requestApproval", "params": {"threadId": "thread-1", "turnId": "turn-1", "itemId": "edit-1"}})
    elif method == "test/resolve":
        send({"method": "serverRequest/resolved", "params": {"threadId": "thread-1", "requestId": 900}})
    send({"id": msg["id"], "result": result})
'''


def _wait_for(predicate, timeout=15):
    # A restart runs Codex twice (schema, then server); a busy runner needs time.
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(.01)
    raise AssertionError("condition was not reached")


@pytest.fixture
def installation(tmp_path, monkeypatch):
    monkeypatch.setattr(CodexAppServer, "UPDATE_POLL_INTERVAL", .02)
    monkeypatch.setattr(CodexAppServer, "UPDATE_SETTLE_SECONDS", .06)
    monkeypatch.setattr(CodexAppServer, "UPDATE_SETTLE_TIMEOUT", 2)
    binary = tmp_path / "codex"
    binary.write_text(_SERVER, encoding="utf-8")
    executable = _runnable(binary)

    def upgrade():
        binary.write_text(_SERVER.replace('VERSION = "v1"', 'VERSION = "v2"'), encoding="utf-8")
        if executable != binary:
            executable.write_text(executable.read_text() + "\r\nrem Updated\r\n")

    return executable, upgrade


@pytest.fixture
def connection(tmp_path, installation):
    executable, upgrade = installation
    messages, failures = [], []
    client = CodexAppServer(executable=str(executable), cwd=tmp_path,
                            on_message=messages.append, on_failure=failures.append, request_timeout=2)
    client.inspect_capabilities()
    client.start()
    try:
        yield client, upgrade, messages, failures
    finally:
        client.close()
    assert not client._watcher.is_alive()


def _start_turn(client, *, ephemeral=False, instructions="Keep the writer's context."):
    thread = client.request("thread/start", {"ephemeral": ephemeral, "developerInstructions": instructions})["thread"]["id"]
    client.request("turn/start", {"threadId": thread, "input": [{"type": "text", "text": "Remember this."}]})
    _wait_for(lambda: not client._active_threads and not client._in_flight)
    return thread


def test_idle_update_refreshes_capabilities_and_resumes_same_thread(connection, tmp_path):
    client, upgrade, messages, failures = connection
    thread = _start_turn(client)
    before = list(messages)
    pid = client._proc.pid
    assert client.capabilities["restricted_read_access"] is False

    upgrade()
    _wait_for(lambda: client.user_agent == "fake/v2")
    assert client._proc.pid != pid
    assert client.capabilities["restricted_read_access"] is True
    assert [m for m in messages if m.get("method") != "configWarning"] == before
    assert failures == []

    client.request("turn/start", {"threadId": thread, "input": [{"type": "text", "text": "Continue."}]})
    _wait_for(lambda: not client._active_threads and not client._in_flight)
    history = client.request("thread/read", {"threadId": thread})["thread"]
    assert history["id"] == thread
    assert len(history["turns"]) == 2
    requests = [json.loads(line) for line in (tmp_path / "requests.jsonl").read_text().splitlines()]
    resumes = [row for row in requests if row["method"] == "thread/resume"]
    assert len(resumes) == 1
    assert resumes[0]["version"] == "v2"
    assert resumes[0]["params"] == {"threadId": thread, "developerInstructions": "Keep the writer's context."}


@pytest.mark.parametrize("ephemeral", [False, True])
def test_update_waits_for_running_chat_or_background_turn(connection, tmp_path, ephemeral):
    client, upgrade, messages, failures = connection
    thread = client.request("thread/start", {"ephemeral": ephemeral})["thread"]["id"]
    hold = tmp_path / ("hold-" + thread)
    hold.touch()
    client.request("turn/start", {"threadId": thread, "input": []})
    pid = client._proc.pid
    upgrade()
    time.sleep(.18)
    assert client._proc.pid == pid
    assert not client.check_for_updates()
    hold.unlink()
    _wait_for(lambda: client.user_agent == "fake/v2")
    assert any(m.get("method") == "turn/completed" for m in messages)
    assert failures == []


def test_update_waits_for_in_flight_rpc(connection, tmp_path):
    client, upgrade, _messages, failures = connection
    hold = tmp_path / "hold-rpc"
    hold.touch()
    result = []
    worker = threading.Thread(target=lambda: result.append(client.request("test/hold", {})))
    worker.start()
    _wait_for(lambda: client._in_flight == 1)
    pid = client._proc.pid
    upgrade()
    time.sleep(.18)
    assert client._proc.pid == pid
    hold.unlink()
    worker.join(timeout=3)
    assert result == [{"ok": True}]
    _wait_for(lambda: client.user_agent == "fake/v2")
    assert failures == []


def test_timed_out_turn_start_is_still_running_until_completion(connection, tmp_path):
    client, upgrade, _messages, failures = connection
    thread = client.request("thread/start", {})["thread"]["id"]
    hold = tmp_path / ("hold-" + thread)
    hold.touch()
    (tmp_path / "hold-turn-ack").touch()
    with pytest.raises(CodexProtocolError, match="timed out"):
        client.request("turn/start", {"threadId": thread, "input": []}, timeout=.05)
    pid = client._proc.pid
    upgrade()
    time.sleep(.18)
    assert client._proc.pid == pid
    hold.unlink()
    _wait_for(lambda: client.user_agent == "fake/v2")
    assert failures == []


def test_update_waits_for_completion_callback_to_finish(connection):
    client, upgrade, _messages, failures = connection
    handling, release = threading.Event(), threading.Event()

    def on_message(message):
        if message.get("method") == "turn/completed":
            handling.set()
            release.wait(timeout=3)

    client.on_message = on_message
    try:
        thread = client.request("thread/start", {})["thread"]["id"]
        client.request("turn/start", {"threadId": thread, "input": []})
        assert handling.wait(timeout=2)
        pid = client._proc.pid
        upgrade()
        time.sleep(.18)
        assert client._proc.pid == pid
    finally:
        release.set()
    _wait_for(lambda: client.user_agent == "fake/v2")
    assert failures == []


def test_startup_warning_does_not_deadlock_request_waiting_for_restart(connection):
    client, upgrade, messages, failures = connection
    inspecting, proceed = threading.Event(), threading.Event()
    consumer_lock = threading.Lock()
    original = client.inspect_capabilities

    def inspect():
        inspecting.set()
        proceed.wait(timeout=3)
        return original()

    def on_message(message):
        with consumer_lock:
            messages.append(message)

    client.inspect_capabilities = inspect
    client.on_message = on_message
    result = []

    def request():
        with consumer_lock:
            result.append(client.request("model/list", {}))

    upgrade()
    assert inspecting.wait(timeout=2)
    worker = threading.Thread(target=request, daemon=True)
    worker.start()
    _wait_for(consumer_lock.locked)
    proceed.set()
    worker.join(timeout=3)
    assert not worker.is_alive()
    assert result[0]["default"]["model"] == "fake"
    _wait_for(lambda: any(m.get("method") == "configWarning" for m in messages))
    assert failures == []


def test_update_waits_for_approval(connection):
    client, upgrade, _messages, failures = connection
    client.request("test/approval", {})
    _wait_for(lambda: 900 in client._server_requests)
    pid = client._proc.pid
    upgrade()
    time.sleep(.18)
    assert client._proc.pid == pid
    client.respond(900, {"decision": "decline"})
    _wait_for(lambda: client.user_agent == "fake/v2")
    assert failures == []


def test_expired_approval_does_not_prevent_idle_restart(connection):
    client, upgrade, _messages, failures = connection
    client.request("test/approval", {})
    _wait_for(lambda: 900 in client._server_requests)
    upgrade()
    time.sleep(.18)
    assert client.user_agent == "fake/v1"
    client.request("test/resolve", {})
    _wait_for(lambda: client.user_agent == "fake/v2")
    assert failures == []


def test_failed_restart_preserves_durable_history_and_can_be_retried(connection, tmp_path):
    client, upgrade, _messages, failures = connection
    thread = _start_turn(client)
    marker = tmp_path / "bad-auth"
    marker.touch()
    upgrade()
    _wait_for(lambda: not client.alive)
    assert failures == []
    assert len(json.loads((tmp_path / "history.json").read_text())[thread]["turns"]) == 1
    marker.unlink()
    client.start()
    client.request("thread/resume", {"threadId": thread})
    client.request("turn/start", {"threadId": thread, "input": []})
    _wait_for(lambda: not client._active_threads and not client._in_flight)
    assert len(client.request("thread/read", {"threadId": thread})["thread"]["turns"]) == 2


def test_update_keeps_new_ephemeral_thread_until_its_first_turn(connection):
    client, upgrade, _messages, failures = connection
    thread = client.request("thread/start", {"ephemeral": True})["thread"]["id"]
    pid = client._proc.pid
    upgrade()
    time.sleep(.18)
    assert client._proc.pid == pid
    client.request("turn/start", {"threadId": thread, "input": []})
    _wait_for(lambda: client.user_agent == "fake/v2")
    assert failures == []


def test_temporary_launcher_removal_does_not_stop_old_process(connection, tmp_path):
    client, upgrade, _messages, failures = connection
    pid = client._proc.pid
    binary = Path(client.executable)
    moved = binary.with_suffix(".old")
    binary.rename(moved)
    time.sleep(.18)
    assert client._proc.pid == pid
    assert client.alive
    moved.rename(binary)
    upgrade()
    _wait_for(lambda: client.user_agent == "fake/v2")
    assert failures == []


def test_npm_launcher_detects_native_helper_update_without_changing_js(tmp_path):
    package = tmp_path / "node_modules" / "@openai" / "codex"
    (package / "bin").mkdir(parents=True)
    launcher = package / "bin" / "codex.js"
    launcher.write_text("unchanged launcher")
    (package / "package.json").write_text('{"name":"@openai/codex","version":"1"}')
    native = package / "node_modules" / "@openai" / "codex-darwin-arm64" / "vendor" / "aarch64-apple-darwin" / "bin"
    native.mkdir(parents=True)
    (native / "codex").write_text("native binary")
    helper = native / "codex-code-mode-host"
    helper.write_text("old helper")
    before = installation_signature(str(launcher))
    stat = helper.stat()
    replacement = helper.with_suffix(".new")
    replacement.write_text("new helper")
    os.utime(replacement, ns=(stat.st_atime_ns, stat.st_mtime_ns))
    replacement.replace(helper)
    assert installation_signature(str(launcher)) != before
    unchanged = installation_signature(str(launcher))
    (tmp_path / "scene.md").write_text("The writer keeps writing.")
    assert installation_signature(str(launcher)) == unchanged


@pytest.mark.skipif(os.name == "nt", reason="symlinks need additional Windows permissions")
def test_symlink_retarget_is_an_installation_update(tmp_path):
    first, second, launcher = (tmp_path / name for name in ("codex-1", "codex-2", "codex"))
    first.write_text("version 1")
    second.write_text("version 2")
    launcher.symlink_to(first)
    before = installation_signature(str(launcher))
    launcher.unlink()
    launcher.symlink_to(second)
    assert installation_signature(str(launcher)) != before


def test_manager_keeps_visible_messages_history_and_model_choice_after_update(tmp_path, installation, monkeypatch):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    executable, upgrade = installation
    import proseview.codex_app_server as transport
    original_which = transport.shutil.which
    monkeypatch.setattr(transport.shutil, "which", lambda name, *a, **kw: str(executable) if name == "codex" else original_which(name, *a, **kw))
    root = tmp_path / "novel"
    (root / "manuscript").mkdir(parents=True)
    (root / "manuscript" / "one.md").write_text("# One\n\nA scene.\n")
    manager = DiscussManager(root)
    try:
        cid = manager.open({"kind": "scene", "path": "one.md"})["conversation_id"]
        conversation = manager._get(cid)
        conversation.model_selection = {"model": "fake", "effort": "medium"}
        manager.submit(cid, client_request_id="first", question="Remember the opening.")
        _wait_for(lambda: len(manager.get_snapshot(cid)["messages"]) == 2 and not manager.any_busy())
        before = manager.get_snapshot(cid)
        client = manager._clients["codex"]
        manager.list_models()
        assert "codex" in manager._model_catalogs
        upgrade()
        _wait_for(lambda: client.user_agent == "fake/v2" and "codex" not in manager._model_catalogs)
        assert manager.get_snapshot(cid)["messages"] == before["messages"]
        assert manager.get_snapshot(cid)["thread_id"] == before["thread_id"]
        manager.submit(cid, client_request_id="second", question="Continue our discussion.")
        _wait_for(lambda: len(manager.get_snapshot(cid)["messages"]) == 4 and not manager.any_busy())
        after = manager.get_snapshot(cid)
        assert after["thread_id"] == before["thread_id"]
        assert [m["role"] for m in after["messages"]] == ["user", "assistant", "user", "assistant"]
        assert conversation.model_selection == {"model": "fake", "effort": "medium"}
        history = manager.list_conversations(cid)["conversations"]
        assert len(history) == 1
        assert history[0]["thread_id"] == before["thread_id"]
        requests = [json.loads(line) for line in (tmp_path / "requests.jsonl").read_text().splitlines()]
        assert len([r for r in requests if r["method"] == "thread/start"]) == 1
        assert len([r for r in requests if r["method"] == "thread/resume"]) == 1
        assert not any(n.get("kind") == "error" for n in after.get("notices", []))
    finally:
        manager.close()
