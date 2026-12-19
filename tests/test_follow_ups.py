"""Optional predictions must never change or race their source conversation."""
from __future__ import annotations

import asyncio
import sys
import stat
from types import ModuleType, SimpleNamespace

import pytest

from proseview.discuss import DiscussManager, _Conversation
from proseview.follow_ups import clean_follow_up, claude_suggestion_transport


def setup_conversation(agent="codex", sample=None):
    conversation = _Conversation("chat-1", {"kind": "scene", "scene": "one.md"}, agent)
    conversation.thread_id = "thread-1"
    conversation.last_turn = {"turn_id": "turn-1", "status": "completed"}
    conversation.messages = [{"role": "user", "text": "Help me revise."}, {"role": "assistant", "text": "Try a quieter ending."}]
    calls = []

    def request(method, params, **kwargs):
        calls.append((method, params, kwargs))
        if sample:
            return sample(conversation)
        return {"sourceTurnId": "turn-1", "text": "Show me a quieter ending."}

    manager = DiscussManager.__new__(DiscussManager)
    manager._conversations = {conversation.id: conversation}
    manager._clients = {"codex": SimpleNamespace(capabilities={"thread_sample": True}, request=request)}
    manager._threads = {manager._thread_key(agent, "thread-1"): conversation}
    return manager, conversation, calls


def test_codex_samples_once_without_starting_a_turn_or_changing_history():
    manager, conversation, calls = setup_conversation()
    before = list(conversation.messages)
    suggestion = manager.follow_up(conversation.id, "turn-1")
    assert suggestion == {"thread_id": "thread-1", "turn_id": "turn-1", "text": "Show me a quieter ending."}
    assert manager.follow_up(conversation.id, "turn-1") == suggestion
    assert len(calls) == 1
    assert calls[0][0] == "thread/sample"
    assert calls[0][1]["expectedTurnId"] == "turn-1"
    assert calls[0][1]["disableMcp"] is True
    assert calls[0][1]["effort"] == "low"
    assert calls[0][2]["timeout"] == 8.0
    assert conversation.messages == before
    assert conversation.active_request_id is None


def test_fast_completion_keeps_the_source_id_before_turn_start_returns():
    manager, conversation, calls = setup_conversation()
    conversation.begin_turn()
    assert conversation.active_turn_id is None
    completed = conversation.finish_turn("completed", turn_id="fast-turn")
    assert completed["turn_id"] == "fast-turn"


@pytest.mark.parametrize("change", [
    {"active_turn_id": "turn-2"}, {"active_request_id": "new-request"},
    {"pending": [object()]}, {"last_turn": {"turn_id": "turn-1", "status": "failed"}},
    {"last_turn": {"turn_id": "turn-2", "status": "completed"}}, {"thread_id": None},
])
def test_no_sampling_while_busy_or_for_an_ineligible_reply(change):
    manager, conversation, calls = setup_conversation()
    for name, value in change.items():
        setattr(conversation, name, value)
    assert manager.follow_up(conversation.id, "turn-1") == {}
    assert calls == []


@pytest.mark.parametrize("change", ["turn", "thread", "disabled", "queued"])
def test_inflight_prediction_is_discarded_if_its_source_changes(change):
    def sample(conversation):
        if change == "turn":
            conversation.last_turn = {"turn_id": "turn-2", "status": "completed"}
        elif change == "thread":
            conversation.thread_id = "thread-2"
        elif change == "disabled":
            manager.follow_up(conversation.id, "", enabled=False)
        else:
            conversation.pending.append(object())
        return {"sourceTurnId": "turn-1", "text": "Old suggestion"}

    manager, conversation, calls = setup_conversation(sample=sample)
    assert manager.follow_up(conversation.id, "turn-1") == {}
    assert conversation.follow_up_suggestion == {}


@pytest.mark.parametrize("result", [None, {}, {"text": "Unbound"}, {"sourceTurnId": "other", "text": "Stale"},
                                         {"sourceTurnId": "turn-1", "text": None}])
def test_empty_bad_or_failed_samples_fail_quietly_and_do_not_retry(result):
    def sample(conversation):
        if result is None:
            raise RuntimeError("unsupported method")
        return result

    manager, conversation, calls = setup_conversation(sample=sample)
    assert manager.follow_up(conversation.id, "turn-1") == {}
    assert manager.follow_up(conversation.id, "turn-1") == {}
    assert len(calls) == 1
    assert len(conversation.messages) == 2


def test_unsupported_cli_and_other_agents_never_sample():
    manager, conversation, calls = setup_conversation()
    manager._clients["codex"].capabilities = {}
    assert manager.follow_up(conversation.id, "turn-1") == {}
    conversation.agent = "agy"
    assert manager.follow_up(conversation.id, "turn-1") == {}
    assert calls == []


def test_claude_late_event_is_cached_only_for_the_enabled_source_turn():
    manager, conversation, calls = setup_conversation(agent="claude")
    conversation.follow_up_enabled = True
    frame = {"method": "thread/promptSuggestion", "params": {"threadId": "thread-1", "turnId": "turn-1", "text": "Try that ending."}}
    manager._on_agent_message("claude", frame)
    assert manager.follow_up(conversation.id, "turn-1")["text"] == "Try that ending."
    manager.follow_up(conversation.id, "", enabled=False)
    manager._on_agent_message("claude", frame)
    assert conversation.follow_up_suggestion == {}
    conversation.follow_up_enabled = True
    conversation.active_turn_id = "turn-2"
    manager._on_agent_message("claude", frame)
    assert conversation.follow_up_suggestion == {}
    assert calls == []


@pytest.mark.parametrize("value", [None, "", "a\nb", "a\tb", "a" * 241, "```example```", "- a list", "1. a list"])
def test_follow_up_rejects_non_drafts(value):
    assert clean_follow_up(value) == ""


def test_follow_up_keeps_unicode_and_punctuation():
    assert clean_follow_up("  Could you make Éva’s ending quieter?  ") == "Could you make Éva’s ending quieter?"


def test_claude_transport_forwards_control_frames_and_captures_late_suggestion(monkeypatch):
    frames = [{"type": "control_request", "request_id": "approval-1"}, {"type": "assistant"},
              {"type": "result"}, {"type": "prompt_suggestion", "suggestion": "Make it quieter."}]
    module = ModuleType("claude_agent_sdk._internal.transport.subprocess_cli")

    class Transport:
        def __init__(self, *, prompt, options):
            assert prompt == ""
            assert options == "options"

        async def read_messages(self):
            for frame in frames:
                yield frame

    module.SubprocessCLITransport = Transport
    monkeypatch.setitem(sys.modules, module.__name__, module)
    seen = []
    transport = claude_suggestion_transport("options", seen.append)

    async def consume():
        return [frame async for frame in transport.read_messages()]

    assert asyncio.run(consume()) == frames[:3]
    assert seen == frames[2:]


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX CLI stub")
def test_real_sdk_keeps_reading_native_suggestions_after_result(tmp_path, monkeypatch):
    """Exercise the installed SDK's background reader, not just our wrapper."""
    sdk = pytest.importorskip("claude_agent_sdk")
    executable = tmp_path / "claude"
    executable.write_text('''#!/usr/bin/env python3
import json, sys, time
assert '--prompt-suggestions' in sys.argv
assert sys.argv[sys.argv.index('--permission-prompt-tool') + 1] == 'stdio'
def emit(value):
    print(json.dumps(value), flush=True)
for line in sys.stdin:
    message = json.loads(line)
    if message.get('type') == 'control_request':
        emit({'type': 'control_response', 'response': {'subtype': 'success', 'request_id': message['request_id'], 'response': {}}})
    elif message.get('type') == 'user':
        emit({'type': 'control_request', 'request_id': 'approval-1', 'request': {
              'subtype': 'can_use_tool', 'tool_name': 'Bash', 'input': {'command': 'true'}, 'tool_use_id': 'tool-1'}})
    elif message.get('type') == 'control_response':
        assert message['response']['response']['behavior'] == 'allow'
        emit({'type': 'result', 'subtype': 'success', 'duration_ms': 1, 'duration_api_ms': 1,
              'is_error': False, 'num_turns': 1, 'session_id': 'session-1', 'result': 'Done'})
        time.sleep(.05)
        emit({'type': 'prompt_suggestion', 'session_id': 'session-1', 'suggestion': 'Make it quieter.'})
''', encoding="utf-8")
    executable.chmod(executable.stat().st_mode | stat.S_IXUSR)
    monkeypatch.setenv("CLAUDE_AGENT_SDK_SKIP_VERSION_CHECK", "1")

    async def exercise():
        seen = []
        permissions = []
        arrived = asyncio.Event()

        def capture(frame):
            seen.append(frame)
            if frame["type"] == "prompt_suggestion":
                arrived.set()

        async def allow_tool(tool, tool_input, context):
            permissions.append((tool, tool_input))
            return sdk.PermissionResultAllow()

        options = sdk.ClaudeAgentOptions(cli_path=str(executable), extra_args={"prompt-suggestions": "true"}, can_use_tool=allow_tool)
        transport = claude_suggestion_transport(options, capture)
        async with sdk.ClaudeSDKClient(options=options, transport=transport) as client:
            await client.query("Help with the ending.")
            response = [message async for message in client.receive_response()]
            assert len(response) == 1 and type(response[0]).__name__ == "ResultMessage"
            await asyncio.wait_for(arrived.wait(), timeout=3)
            assert [frame["type"] for frame in seen] == ["result", "prompt_suggestion"]
            assert seen[-1]["suggestion"] == "Make it quieter."
            assert permissions == [("Bash", {"command": "true"})]

    asyncio.run(exercise())
