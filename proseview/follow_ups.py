"""Small, transient next-prompt suggestions; never conversation messages."""

import re
from dataclasses import replace

FOLLOW_UP_PROMPT = (
    "Predict one short next message this user would naturally type, in their voice, "
    "based on this conversation. Output only that message, at most 160 characters. "
    "Do not answer it, explain it, use tools, or suggest an unrelated task. "
    "If there is no clear useful continuation, output nothing."
)


def clean_follow_up(value: object) -> str:
    if not isinstance(value, str):
        return ""
    text = value.strip()
    if not text or len(text) > 240 or any(ord(c) < 32 for c in text):
        return ""
    if text.startswith(("```", "#", "- ", "* ")) or re.match(r"\d+[.)] ", text):
        return ""
    return text


def claude_suggestion_transport(options, on_message):
    """Intercept native frames before older Python SDKs discard their type.

    Keep the SDK's transport and control/approval handling intact. The one
    internal import is isolated here and capability-checked before opt-in.
    Its reader continues past ResultMessage while the session stays open.
    """
    from claude_agent_sdk._internal.transport.subprocess_cli import SubprocessCLITransport

    class SuggestionTransport(SubprocessCLITransport):
        async def read_messages(self):
            async for message in super().read_messages():
                if message.get("type") in {"result", "prompt_suggestion"}:
                    on_message(message)
                if message.get("type") != "prompt_suggestion":
                    yield message

    # ClaudeSDKClient normally prepares this copy before creating its own
    # transport. With a custom transport we must keep permission prompts on
    # the same SDK control channel, while leaving the client's options intact.
    transport_options = options
    if getattr(options, "can_use_tool", None):
        transport_options = replace(options, permission_prompt_tool_name="stdio")
    return SuggestionTransport(prompt="", options=transport_options)
