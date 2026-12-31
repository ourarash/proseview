"""Claude Agent SDK transport for Prosview's Discuss feature.

This is the sibling of :mod:`proseview.codex_app_server`. It presents the same
synchronous surface that :class:`~proseview.discuss.DiscussManager` already
drives — ``start``, ``request``, ``respond``, ``close`` — so the manager needs
no branching on which agent is in use, and it emits its own notification shape
that :func:`sanitize_claude_message` translates into Prosview's event
vocabulary.

Three things differ structurally from the Codex transport, and each is the
reason for a piece of machinery below:

* **One session per conversation.** ``codex app-server`` multiplexes many
  threads over one process; a ``ClaudeSDKClient`` is a single session. This
  class therefore owns a pool keyed by thread id, with bounded size and
  least-recently-used eviction.
* **Async underneath, threads above.** The SDK is asyncio; ``DiscussManager``
  is threads and queues. One event loop runs on a private thread and every
  public method bridges to it, while inbound notifications are handed to a
  dispatcher thread so manager callbacks can safely re-enter this class.
* **Claude's own permissions, plus two rules.** Claude loads the writer's
  settings as the Claude Code extension does and asks, through
  ``can_use_tool``, exactly where the extension would. A ``PreToolUse`` hook,
  which runs before those permissions, adds Prosview's two rules: an edit goes
  through Prosview so it can be reviewed after the turn, and a reading pass
  makes no edit at all.
"""

from __future__ import annotations

import asyncio
import json
import os
import queue
import re
import shutil
import subprocess
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Callable

from .local_skills import claude_skill_dirs, skill_prompt_text, skills_list_result

# Approval requests reuse Codex's method names on purpose: they name the same
# domain event, and DiscussManager's approval UI already understands them.
APPROVAL_METHODS = {
    "command": "item/commandExecution/requestApproval",
    "fileChange": "item/fileChange/requestApproval",
}
APPROVAL_DECISIONS = ["accept", "acceptForSession", "decline", "cancel"]

#: Tools that change the manuscript. A writing turn routes every one of them
#: through Prosview (which keeps the text for the review); a reading pass
#: refuses them.
WRITE_TOOLS = ["Write", "Edit", "NotebookEdit"]

#: SDK-internal plumbing, not writer-facing actions. ``StructuredOutput`` is how
#: the CLI delivers a JSON result when an output schema is set, so gating it
#: would stall every selection action behind an approval nobody can explain.
#: These are never shown as activity and never reach the approval UI.
INTERNAL_TOOLS = frozenset({"StructuredOutput"})

#: Why a reply stopped early: Claude's safety classifier ended it
#: (``stop_reason == "refusal"``). Carried on the message so Discuss can keep
#: the partial reply as part of the answer and say what happened.
SAFEGUARDS_STOP = "safeguards"

#: An expired or missing Claude Code login. The CLI words it for its own
#: terminal ("Failed to authenticate: OAuth session expired..."), which reads
#: like a Proseview fault to a writer; what they need is the one fix.
LOGIN_COMMAND = "claude auth login"
LOGIN_EXPIRED = "Your Claude login has expired. Log in, then ask again."
_AUTH_FAILURE_MARKERS = (
    "failed to authenticate",
    "oauth session expired",
    "oauth token has expired",
    "invalid api key",
    "please run /login",
)

MAX_SESSIONS = 8
APPROVAL_TIMEOUT = 600.0
DEFAULT_REQUEST_TIMEOUT = 15.0
TURN_START_TIMEOUT = 60.0

#: Reasoning effort the SDK accepts, weakest first. The CLI's model list says
#: which rungs each model takes; the fallback roster offers all of them.
EFFORT_LADDER = ("low", "medium", "high", "xhigh", "max")

#: The fallback roster, used when the CLI cannot be asked for its own (its
#: initialize response lists models; see ``ClaudeAgentClient._live_models``).
#: Aliases rather than dated ids: an alias keeps meaning the current model,
#: which is what a writer picking "Opus" means.
MODEL_CATALOG = (
    {
        "id": "opus",
        "displayName": "Opus",
        "description": "Most capable. Long continuity sweeps and structural reads.",
        "defaultReasoningEffort": "high",
    },
    {
        "id": "sonnet",
        "displayName": "Sonnet",
        "description": "Balanced speed and depth. A good standing choice for line work.",
        "defaultReasoningEffort": "medium",
    },
    {
        "id": "fable",
        "displayName": "Fable",
        "description": "Tuned for prose and voice.",
        "defaultReasoningEffort": "medium",
    },
    {
        "id": "haiku",
        "displayName": "Haiku",
        "description": "Fastest and cheapest. Quick lookups and small rewrites.",
        "defaultReasoningEffort": "low",
    },
)

_CLI_PATH_PICKED = False
_CLI_PATH: str | None = None


def _cli_version_tuple(text: str) -> tuple[int, ...] | None:
    """``"2.1.321 (Claude Code)"`` -> ``(2, 1, 321)``; None when unreadable."""
    match = re.match(r"\s*(\d+)\.(\d+)\.(\d+)", text or "")
    return tuple(int(part) for part in match.groups()) if match else None


def _run_cli_probe(command: list[str], *, timeout: float) -> subprocess.CompletedProcess[str]:
    # Even --help/auth status can briefly put /dev/tty into raw mode. Concurrent
    # probes can then restore each other's raw settings and leave Ctrl+C broken.
    # Pipes alone do not prevent the CLI from opening its controlling terminal.
    return subprocess.run(
        command, stdin=subprocess.DEVNULL, capture_output=True, text=True,
        timeout=timeout, start_new_session=os.name != "nt",
    )


def _installed_cli_version(path: str) -> str:
    return _run_cli_probe([path, "--version"], timeout=10).stdout


def _bundled_cli_version() -> str:
    from claude_agent_sdk._cli_version import __cli_version__

    return __cli_version__


#: Where Claude Code's installers put ``claude``. An app started from the Dock
#: gets a short PATH without ``~/.local/bin``, so these are tried after PATH.
CLI_INSTALL_LOCATIONS: tuple[str, ...] = (
    "~/.local/bin/claude",
    "~/.claude/local/claude",
    "/opt/homebrew/bin/claude",
    "/usr/local/bin/claude",
)


def find_installed_cli() -> str | None:
    """The writer's ``claude``: on PATH, else in a standard install location."""
    found = shutil.which("claude")
    if found:
        return found
    for location in CLI_INSTALL_LOCATIONS:
        path = os.path.expanduser(location)
        if os.path.isfile(path) and os.access(path, os.X_OK):
            return path
    return None


def pick_cli_path() -> str | None:
    """The writer's installed ``claude`` when it is newer than the SDK's own copy.

    A newer CLI can reach models the bundled one cannot yet, so Prosview uses
    it; otherwise (older, missing, or a version it cannot read) the SDK's
    bundled CLI runs. Decided once per process.
    """
    global _CLI_PATH_PICKED, _CLI_PATH
    if _CLI_PATH_PICKED:
        return _CLI_PATH
    _CLI_PATH_PICKED = True
    _CLI_PATH = None
    installed = find_installed_cli()
    if not installed:
        return None
    try:
        installed_version = _cli_version_tuple(_installed_cli_version(installed))
        bundled_version = _cli_version_tuple(_bundled_cli_version())
    except Exception:
        return None
    if installed_version and bundled_version and installed_version > bundled_version:
        _CLI_PATH = installed
    return _CLI_PATH


EFFORT_DESCRIPTIONS = {
    "low": "Fast answers with little deliberation",
    "medium": "Everyday balance of speed and depth",
    "high": "Deeper reasoning for tangled questions",
    "xhigh": "Extended reasoning for hard problems",
    "max": "Maximum reasoning depth",
}


class ClaudeError(RuntimeError):
    pass


class ClaudeUnavailableError(ClaudeError):
    pass


class ClaudeAuthError(ClaudeError):
    pass


class ClaudeProtocolError(ClaudeError):
    pass


class ClaudeRequestError(ClaudeError):
    def __init__(self, message: str, *, code: int | None = None) -> None:
        super().__init__(message)
        self.code = code


def _bounded(value: Any, limit: int = 524_288) -> str:
    text = str(value or "")
    return text if len(text) <= limit else text[:limit] + "\n… output truncated by Prosview …"


def open_login_terminal() -> None:
    """Open Terminal on the writer's Mac with ``claude auth login`` running.

    Logging in needs a browser and, when the browser cannot hand the code
    back, a terminal to paste it into, so this opens one rather than running
    the login out of sight. The script is fixed: nothing from the page reaches
    it.
    """
    import subprocess
    import sys

    if sys.platform != "darwin":
        raise ClaudeUnavailableError(f"Run {LOGIN_COMMAND} in a terminal to log in.")
    script = f'tell application "Terminal"\nactivate\ndo script "{LOGIN_COMMAND}"\nend tell'
    try:
        subprocess.Popen(  # noqa: S603
            ["osascript", "-e", script], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
        )
    except OSError as exc:
        raise ClaudeUnavailableError(f"Could not open Terminal. Run {LOGIN_COMMAND} there to log in.") from exc


def claude_logged_in() -> bool:
    """Whether Claude Code has a working login, by its own account."""
    import subprocess

    try:
        result = _run_cli_probe(["claude", "auth", "status", "--json"], timeout=15)
        return bool(json.loads(result.stdout).get("loggedIn"))
    except (OSError, subprocess.TimeoutExpired, ValueError, AttributeError):
        return False


def _is_auth_failure(text: Any) -> bool:
    lowered = str(text or "").lower()
    return any(marker in lowered for marker in _AUTH_FAILURE_MARKERS)


def _auth_failed_message(message: Any) -> bool:
    """Whether an SDK message is Claude Code reporting that login failed.

    The CLI delivers the failure as an assistant message flagged with
    ``error``; its text is the raw error, not an answer, so it must not land in
    the conversation as one.
    """
    if type(message).__name__ != "AssistantMessage":
        return False
    error = getattr(message, "error", None)
    if not error:
        return False
    if error == "authentication_failed":
        return True
    return any(
        _is_auth_failure(getattr(block, "text", ""))
        for block in getattr(message, "content", []) or []
    )


def _extract_claude_usage(
    raw: Any,
    *,
    cost_usd: Any = None,
    model_usage: Any = None,
    last_step_context_tokens: int = 0,
) -> dict[str, Any] | None:
    """Normalize Claude SDK token usage and API-equivalent cost."""
    data = raw if isinstance(raw, dict) else {}

    def _int(val: Any) -> int:
        try:
            n = int(val)
            return n if n >= 0 else 0
        except (TypeError, ValueError):
            return 0

    inp = _int(data.get("input_tokens"))
    cache_read = _int(data.get("cache_read_input_tokens"))
    cache_write = _int(data.get("cache_creation_input_tokens"))
    out = _int(data.get("output_tokens"))
    out_details = data.get("output_tokens_details")
    reasoning = _int(out_details.get("thinking_tokens")) if isinstance(out_details, dict) else 0
    ctx_window: int | None = None
    if isinstance(model_usage, dict):
        for entry in model_usage.values():
            if not isinstance(entry, dict):
                continue
            cw = _int(entry.get("contextWindow") or entry.get("context_window"))
            if cw > 0:
                ctx_window = cw
            if not any((inp, cache_read, cache_write, out)):
                inp += _int(entry.get("inputTokens") or entry.get("input_tokens"))
                cache_read += _int(entry.get("cacheReadInputTokens") or entry.get("cache_read_input_tokens"))
                cache_write += _int(entry.get("cacheCreationInputTokens") or entry.get("cache_creation_input_tokens"))
                out += _int(entry.get("outputTokens") or entry.get("output_tokens"))
    parsed_cost: float | None = None
    if cost_usd is not None:
        try:
            c = float(cost_usd)
            if c >= 0:
                parsed_cost = round(c, 6)
        except (TypeError, ValueError):
            pass
    if not any((inp, cache_read, cache_write, out, last_step_context_tokens)) and parsed_cost is None:
        return None
    context_tokens = last_step_context_tokens if last_step_context_tokens > 0 else (inp + cache_read + cache_write)
    result: dict[str, Any] = {
        "input_tokens": inp,
        "cache_read_tokens": cache_read,
        "cache_write_tokens": cache_write,
        "output_tokens": out,
        "reasoning_tokens": reasoning,
        "context_tokens": context_tokens,
        "estimated": False,
    }
    if ctx_window:
        result["context_window"] = ctx_window
    if parsed_cost is not None:
        result["cost_usd"] = parsed_cost
    return result


def sanitize_claude_message(message: dict[str, Any]) -> list[dict[str, Any]]:
    """Translate one Claude transport notification into Prosview events.

    The sibling of :func:`proseview.discuss.sanitize_agent_message`, emitting
    exactly the same vocabulary:

        progress.delta, response.delta, response.completed, plan.updated,
        turn.started, turn.completed, activity.updated, warning, error

    Raw thinking is dropped rather than forwarded, matching how the Codex
    translator refuses ``item/reasoning/textDelta``. Prosview shows progress,
    never the model's unedited reasoning.
    """
    method = str(message.get("method") or "")
    params = message.get("params") if isinstance(message.get("params"), dict) else {}
    common = {"thread_id": params.get("threadId"), "turn_id": params.get("turnId")}

    if method == "assistant/thinkingDelta":
        return []
    if method == "assistant/progress":
        return [{"type": "progress.delta", **common, "text": _bounded(params.get("text"))}]
    if method == "assistant/textDelta":
        return [{
            "type": "response.delta",
            **common,
            "item_id": params.get("itemId"),
            "text": _bounded(params.get("delta"), 65_536),
        }]
    if method == "assistant/message":
        event = {
            "type": "response.completed",
            **common,
            "item_id": params.get("itemId"),
            "phase": params.get("phase") or "final_answer",
            "text": _bounded(params.get("text"), 524_288),
        }
        if params.get("stopped") == SAFEGUARDS_STOP:
            event["stopped"] = SAFEGUARDS_STOP
        return [event]
    if method in {"turn/started", "turn/completed"}:
        event: dict[str, Any] = {
            "type": "turn.started" if method.endswith("started") else "turn.completed",
            "thread_id": params.get("threadId"),
            "turn_id": params.get("turnId"),
            "status": params.get("status"),
            "error": _bounded(params.get("error")),
        }
        if isinstance(params.get("usage"), dict):
            event["usage"] = dict(params["usage"])
        return [event]
    if method in {"tool/started", "tool/completed"}:
        tool = str(params.get("tool") or "")
        activity: dict[str, Any] = {
            "id": params.get("itemId"),
            "status": params.get("status") or ("inProgress" if method.endswith("started") else "completed"),
        }
        if not tool:
            # A completion knows the outcome, not the tool. Guessing a kind from
            # an empty name would relabel a finished command as a dynamic tool
            # call and lose the command with it.
            activity["output"] = _bounded(params.get("output"))
            return [{"type": "activity.updated", **common, "activity": activity}]
        activity["kind"] = _activity_kind(tool)
        if activity["kind"] == "commandExecution":
            activity.update(
                command=_bounded(params.get("command"), 4000),
                cwd=_bounded(params.get("cwd"), 2000),
                output=_bounded(params.get("output")),
            )
        elif activity["kind"] == "fileChange":
            activity["changes"] = [
                {"path": _bounded(row.get("path"), 2000), "kind": row.get("kind")}
                for row in (params.get("changes") or [])
                if isinstance(row, dict)
            ]
        elif activity["kind"] == "webSearch":
            activity["query"] = _bounded(params.get("query"), 4000)
        else:
            activity.update(
                tool=_bounded(tool, 1000),
                server=_bounded(params.get("server"), 1000),
                path=_bounded(params.get("path"), 2000),
                pattern=_bounded(params.get("pattern"), 1000),
            )
        return [{"type": "activity.updated", **common, "activity": activity}]
    if method == "warning":
        return [{"type": "warning", **common, "message": _bounded(params.get("message"))}]
    if method == "error":
        event = {"type": "error", **common, "message": _bounded(params.get("message"))}
        if params.get("command"):
            event["command"] = _bounded(params.get("command"), 1000)
        return [event]
    return []


def _activity_kind(tool: str) -> str:
    if tool == "Bash":
        return "commandExecution"
    if tool in {"Write", "Edit", "NotebookEdit"}:
        return "fileChange"
    if tool in {"WebSearch", "WebFetch"}:
        return "webSearch"
    if tool.startswith("mcp__"):
        return "mcpToolCall"
    return "dynamicToolCall"


class _Session:
    """One Claude session, standing in for one Codex thread."""

    def __init__(self, thread_id: str) -> None:
        self.thread_id = thread_id
        self.client: Any = None
        self.session_id: str = ""
        self.turn_id: str = ""
        self.drain: asyncio.Task[None] | None = None
        self.last_used = time.monotonic()
        self.busy = False
        # Captured at thread/start; the developer instructions live here rather
        # than on each turn, matching where the manager sends them.
        self.thread_params: dict[str, Any] = {}
        #: Whether this turn may change files. Per turn, not per session: the
        #: session's tool list is fixed when it connects, so a session whose
        #: first turn was a reading pass would otherwise never edit again.
        self.may_write = False
        #: True once a turn has run, so later turns resume the session rather
        #: than trying to name one that already exists.
        self.started = False
        #: Non-empty when this session was forked from a parent conversation.
        self.fork_from_session_id = ""
        self.forked = False
        self.prompt_suggestions = False
        self.suggestion_turn_id = ""
        #: What this session's live client was actually connected with. The
        #: model can be changed on a running session; the effort cannot, so a
        #: change to it has to be noticed here and reconnected.
        self.model = ""
        self.effort = ""
        #: Set per turn. When an output schema is in play the JSON — not the
        #: model's prose — is the final answer.
        self.expects_structured = False
        #: Tool-use ids belonging to internal plumbing, so their results are
        #: suppressed too. A result block carries no tool name of its own.
        self.internal_tool_ids: set[str] = set()


class ClaudeAgentClient:
    """Drive Claude Code through ``claude-agent-sdk`` behind Codex's interface."""

    #: This transport's own translator into Prosview's event vocabulary.
    translate = staticmethod(sanitize_claude_message)

    def __init__(
        self,
        *,
        cwd: Path | str,
        on_message: Callable[[dict[str, Any]], None] | None = None,
        on_failure: Callable[[BaseException], None] | None = None,
        request_timeout: float = DEFAULT_REQUEST_TIMEOUT,
        max_sessions: int = MAX_SESSIONS,
        options_factory: Callable[..., Any] | None = None,
        client_factory: Callable[[Any], Any] | None = None,
        session_reader: Callable[[str, str], Any] | None = None,
        session_forker: Callable[[str, str, str | None], str] | None = None,
    ) -> None:
        self.cwd = str(Path(cwd).resolve())
        self.on_message = on_message or (lambda _message: None)
        self.on_failure = on_failure or (lambda _error: None)
        self.request_timeout = request_timeout
        self.max_sessions = max_sessions
        self.user_agent = ""
        self.capabilities: dict[str, Any] = {}
        # Injection seams so tests can drive the transport without a live CLI.
        self._options_factory = options_factory
        self._client_factory = client_factory
        self._session_reader = session_reader
        self._session_forker = session_forker

        self._loop: asyncio.AbstractEventLoop | None = None
        self._loop_thread: threading.Thread | None = None
        self._dispatch_thread: threading.Thread | None = None
        self._outbound: queue.Queue[dict[str, Any] | None] = queue.Queue()
        self._sessions: dict[str, _Session] = {}
        self._approvals: dict[str, asyncio.Future[dict[str, Any]]] = {}
        self._session_grants: dict[str, set[str]] = {}
        self._lock = threading.Lock()
        self._start_lock = threading.Lock()
        self._fatal: BaseException | None = None
        self._closed = False
        self._model_probe: tuple[float, list[dict[str, Any]], dict[str, str]] | None = None

    # --- lifecycle ---------------------------------------------------------

    @property
    def alive(self) -> bool:
        return self._loop is not None and not self._closed and self._fatal is None

    def start(self) -> None:
        with self._start_lock:
            if self.alive:
                return
            if self._closed:
                raise ClaudeUnavailableError("Claude client is closed")
            self._fatal = None
            ready = threading.Event()

            def run_loop() -> None:
                loop = asyncio.new_event_loop()
                self._loop = loop
                asyncio.set_event_loop(loop)
                ready.set()
                try:
                    loop.run_forever()
                finally:
                    loop.close()

            self._loop_thread = threading.Thread(target=run_loop, name="proseview-claude-loop", daemon=True)
            self._loop_thread.start()
            if not ready.wait(timeout=10):
                raise ClaudeUnavailableError("Claude client event loop failed to start")

            self._dispatch_thread = threading.Thread(
                target=self._dispatch_loop, name="proseview-claude-dispatch", daemon=True
            )
            self._dispatch_thread.start()

    def _dispatch_loop(self) -> None:
        """Deliver notifications on a thread of their own.

        Manager callbacks re-enter this class (an approval decision calls
        ``respond``), so they must never run on the event loop thread.
        """
        while True:
            message = self._outbound.get()
            if message is None:
                return
            try:
                self.on_message(message)
            except Exception:
                # A domain consumer must not be able to kill the transport.
                continue

    def _emit(self, method: str, params: dict[str, Any]) -> None:
        self._outbound.put({"method": method, "params": params})

    def _submit(self, coro: Any, timeout: float) -> Any:
        loop = self._loop
        if loop is None or self._closed:
            if self._fatal is not None:
                raise self._fatal
            raise ClaudeUnavailableError("Claude client is not running")
        future = asyncio.run_coroutine_threadsafe(coro, loop)
        try:
            return future.result(timeout=timeout)
        except TimeoutError as exc:
            future.cancel()
            raise ClaudeProtocolError("Claude request timed out") from exc

    def _fail(self, error: BaseException) -> None:
        first = self._fatal is None
        self._fatal = error
        if first:
            try:
                self.on_failure(error)
            except Exception:
                pass

    # --- capability gating -------------------------------------------------

    def inspect_capabilities(self) -> dict[str, Any]:
        """Refuse an SDK or CLI that cannot host Discuss.

        Claude Code has no schema-generation equivalent to Codex's, so this
        checks that the SDK exposes the surfaces Discuss depends on. Failing at
        startup is the point: the alternative is failing mid-question with the
        writer's request already in flight.
        """
        try:
            import claude_agent_sdk as sdk
        except ImportError as exc:
            raise ClaudeUnavailableError(
                "claude-agent-sdk is not installed. To use Claude, run "
                "pipx inject proseview claude-agent-sdk "
                '(or install Proseview with pipx install "proseview[claude]")'
            ) from exc
        if not find_installed_cli():
            raise ClaudeUnavailableError("Claude Code CLI is not installed or is not on PATH")

        required = {
            "session pooling": ("ClaudeSDKClient",),
            "structured output": ("ClaudeAgentOptions",),
            "approval hooks": ("HookMatcher",),
            "history read-back": ("get_session_messages", "list_sessions"),
        }
        missing = [
            label for label, names in required.items()
            if not all(hasattr(sdk, name) for name in names)
        ]
        if missing:
            raise ClaudeProtocolError(
                "claude-agent-sdk is unsupported (missing " + ", ".join(missing) + ")"
            )
        if "output_format" not in getattr(sdk.ClaudeAgentOptions, "__annotations__", {}):
            raise ClaudeProtocolError(
                "claude-agent-sdk is unsupported (missing structured output support)"
            )

        self.user_agent = f"claude-agent-sdk/{getattr(sdk, '__version__', 'unknown')}"
        self.capabilities = {
            "schema_generation": False,
            # Thinking is summarised into progress rather than forwarded raw.
            "reasoning_summary": True,
            "restricted_read_access": True,
            "thread_fork": True,
            "prompt_suggestions": self._supports_prompt_suggestions(sdk),
            "stable_discuss_protocol": True,
            "approval_decisions": {
                "command": list(APPROVAL_DECISIONS),
                "network": list(APPROVAL_DECISIONS),
                "fileChange": list(APPROVAL_DECISIONS),
                # Codex's whole-root permission grant has no Claude analogue.
                "permissions": [],
            },
        }
        return dict(self.capabilities)

    @staticmethod
    def _supports_prompt_suggestions(sdk: Any) -> bool:
        try:
            from dataclasses import is_dataclass
            from inspect import signature
            from claude_agent_sdk._internal.transport.subprocess_cli import SubprocessCLITransport

            if (not callable(getattr(SubprocessCLITransport, "read_messages", None))
                    or not is_dataclass(sdk.ClaudeAgentOptions)
                    or not {"extra_args", "permission_prompt_tool_name"}.issubset(sdk.ClaudeAgentOptions.__annotations__)
                    or "transport" not in signature(sdk.ClaudeSDKClient).parameters
                    or not {"prompt", "options"}.issubset(signature(SubprocessCLITransport).parameters)):
                return False
            bundled = Path(sdk.__file__).parent / "_bundled" / ("claude.exe" if os.name == "nt" else "claude")
            executable = pick_cli_path() or str(bundled)
            result = _run_cli_probe([executable, "--help"], timeout=5)
            return result.returncode == 0 and "--prompt-suggestions" in result.stdout
        except (ImportError, AttributeError, TypeError, ValueError, OSError, subprocess.TimeoutExpired):
            return False

    def probe_capabilities(self) -> dict[str, Any]:
        """Nothing further to probe: inspection is authoritative for this SDK."""
        self.capabilities.setdefault("stable_discuss_protocol", True)
        return dict(self.capabilities)

    # --- request dispatch --------------------------------------------------

    def request(
        self,
        method: str,
        params: dict[str, Any] | None = None,
        *,
        timeout: float | None = None,
    ) -> dict[str, Any]:
        if not self.alive:
            if self._fatal is not None:
                raise self._fatal
            raise ClaudeUnavailableError("Claude client is not running")
        params = params or {}
        handlers = {
            "thread/start": self._handle_thread_start,
            "thread/fork": self._handle_thread_fork,
            "turn/start": self._handle_turn_start,
            "turn/interrupt": self._handle_turn_interrupt,
            "thread/read": self._handle_thread_read,
            "thread/resume": self._handle_thread_resume,
            "skills/list": self._handle_skills_list,
            "model/list": self._handle_model_list,
        }
        handler = handlers.get(method)
        if handler is None:
            raise ClaudeRequestError(f"method not found: {method}", code=-32601)
        budget = timeout if timeout is not None else self.request_timeout
        if method == "turn/start":
            budget = max(budget, TURN_START_TIMEOUT)
        return handler(params, budget)

    def _handle_thread_start(self, params: dict[str, Any], timeout: float) -> dict[str, Any]:
        # The SDK lets us name the session, so the thread id Prosview persists
        # *is* the session id. Without that the id means nothing after a
        # restart and every reopened conversation looks lost.
        thread_id = str(uuid.uuid4())
        session = _Session(thread_id)
        session.thread_params = dict(params)
        with self._lock:
            self._sessions[thread_id] = session
            self._evict_idle_locked()
        return {"thread": {"id": thread_id}}

    def _handle_thread_fork(self, params: dict[str, Any], timeout: float) -> dict[str, Any]:
        """Fork an existing Claude session into an isolated read-only branch.

        With ``copyTranscript`` the branch is a conversation of its own: its
        transcript is copied into a new session file at once (through
        ``lastTurnId``, inclusive, when given), so its id is a real session id
        that reopens after a restart like any other.
        """
        parent_thread_id = str(params.get("threadId") or "").strip()
        if not parent_thread_id:
            raise ClaudeRequestError("thread not found", code=-32004)
        if params.get("copyTranscript") and not params.get("ephemeral"):
            return self._fork_persistent(parent_thread_id, params, timeout)
        with self._lock:
            parent = self._sessions.get(parent_thread_id)
            has_in_memory = bool(parent and parent.started)
            resume_id = (parent.session_id if parent and parent.session_id else "") or parent_thread_id
        if not has_in_memory:
            # Verify the parent thread actually exists in Claude's store before
            # promising a fork; otherwise the caller falls back to seeded context.
            read_result = self._submit(self._read_session(parent_thread_id), timeout=timeout)
            if not read_result.get("turns"):
                raise ClaudeRequestError("thread not found", code=-32004)
        thread_id = str(uuid.uuid4())
        session = _Session(thread_id)
        session.thread_params = dict(params)
        session.fork_from_session_id = resume_id
        session.forked = True
        session.started = True
        with self._lock:
            self._sessions[thread_id] = session
            self._evict_idle_locked()
        return {"thread": {"id": thread_id, "forkedFrom": parent_thread_id}}

    def _fork_persistent(self, parent_thread_id: str, params: dict[str, Any], timeout: float) -> dict[str, Any]:
        with self._lock:
            parent = self._sessions.get(parent_thread_id)
            source_id = (parent.session_id if parent and parent.forked and parent.session_id else "") or parent_thread_id
        rows = self._submit(self._session_rows(source_id), timeout=timeout)
        # A turn starts at each of the writer's messages, as _read_session reads it.
        def is_prompt(row: Any) -> bool:
            payload = getattr(row, "message", None) or {}
            role = payload.get("role") if isinstance(payload, dict) else getattr(row, "type", "")
            return role == "user" and bool(self._session_message_text(payload))

        starts = [index for index, row in enumerate(rows) if is_prompt(row)]
        if not starts:
            raise ClaudeRequestError("thread not found", code=-32004)
        up_to: str | None = None
        last_turn_id = str(params.get("lastTurnId") or "")
        if last_turn_id:
            ids = [str(getattr(rows[index], "uuid", "") or "") for index in starts]
            if last_turn_id not in ids:
                raise ClaudeRequestError("turn not found in this conversation", code=-32602)
            following = ids.index(last_turn_id) + 1
            if following < len(starts):
                up_to = str(getattr(rows[starts[following] - 1], "uuid", "") or "") or None
        if self._session_forker is not None:
            thread_id = self._session_forker(source_id, self.cwd, up_to)
        else:
            import claude_agent_sdk as sdk

            thread_id = sdk.fork_session(source_id, directory=self.cwd, up_to_message_id=up_to).session_id
        session = _Session(str(thread_id))
        session.thread_params = {key: value for key, value in params.items() if key not in {"threadId", "lastTurnId", "copyTranscript"}}
        session.started = True
        with self._lock:
            self._sessions[session.thread_id] = session
            self._evict_idle_locked()
        return {"thread": {"id": session.thread_id, "forkedFrom": parent_thread_id}}

    async def _session_rows(self, session_id: str) -> list[Any]:
        if self._session_reader is not None:
            rows = self._session_reader(session_id, self.cwd)
        else:
            import claude_agent_sdk as sdk

            try:
                rows = sdk.get_session_messages(session_id, directory=self.cwd)
            except Exception:
                rows = []
        if asyncio.iscoroutine(rows):
            rows = await rows
        return list(rows or [])

    def _handle_turn_start(self, params: dict[str, Any], timeout: float) -> dict[str, Any]:
        thread_id = str(params.get("threadId") or "")
        with self._lock:
            session = self._sessions.get(thread_id)
        if session is None:
            raise ClaudeRequestError("thread not found", code=-32004)

        prompt_parts = [
            str(item.get("text") or "")
            for item in (params.get("input") or [])
            if isinstance(item, dict) and item.get("type") == "text"
        ]
        prompt_parts.append(skill_prompt_text(params.get("input") or []))
        prompt = "\n\n".join(part for part in prompt_parts if part)
        if not prompt:
            raise ClaudeRequestError("turn input is empty", code=-32602)

        turn_id = uuid.uuid4().hex
        self._submit(
            self._start_turn(session, turn_id, prompt, params),
            timeout=timeout,
        )
        return {"turn": {"id": turn_id}}

    def _handle_turn_interrupt(self, params: dict[str, Any], timeout: float) -> dict[str, Any]:
        thread_id = str(params.get("threadId") or "")
        with self._lock:
            session = self._sessions.get(thread_id)
        if session is None:
            raise ClaudeRequestError("thread not found", code=-32004)
        self._submit(self._interrupt(session), timeout=timeout)
        return {}

    def _handle_thread_resume(self, params: dict[str, Any], timeout: float) -> dict[str, Any]:
        thread_id = str(params.get("threadId") or "")
        with self._lock:
            session = self._sessions.get(thread_id)
            if session is not None:
                session.thread_params.update(params)
                return {"thread": {"id": thread_id}}
        return self._handle_thread_read(params, timeout)

    def _handle_thread_read(self, params: dict[str, Any], timeout: float) -> dict[str, Any]:
        """Read a conversation, adopting one this process has never seen.

        Sessions live in the SDK's own store, so a thread started before a
        restart is still readable. Adopting it here is what lets the history
        pane reopen a conversation instead of reporting it lost.
        """
        thread_id = str(params.get("threadId") or "")
        if not thread_id:
            raise ClaudeRequestError("thread not found", code=-32004)
        result = self._submit(self._read_session(thread_id), timeout=timeout)
        if not result.get("turns"):
            raise ClaudeRequestError("thread not found", code=-32004)
        with self._lock:
            session = self._sessions.get(thread_id)
            if session is None:
                session = _Session(thread_id)
                session.thread_params = dict(params)
                self._sessions[thread_id] = session
                self._evict_idle_locked()
            # It exists in the store, so the next turn resumes rather than
            # trying to claim an id that is already taken.
            session.started = True
        return result

    def _handle_model_list(self, params: dict[str, Any], timeout: float) -> dict[str, Any]:
        """Publish the roster in the shape Codex's ``model/list`` uses.

        Answering the default here as well as the catalog is the difference
        between the two transports: Codex keeps its resolved configuration
        behind a second call, while this one already knows what an unpinned
        turn will run as.
        """
        defaults = self.user_model_defaults()
        catalog, cli_default = self._live_models(timeout)
        if not defaults["model"] and cli_default["model"]:
            defaults.update(cli_default, source="Claude Code default")
        catalog = catalog or [dict(row, efforts=EFFORT_LADDER) for row in MODEL_CATALOG]
        rows = [
            {
                **{key: value for key, value in row.items() if key != "efforts"},
                "supportedReasoningEfforts": [
                    {"reasoningEffort": effort, "description": EFFORT_DESCRIPTIONS[effort]}
                    for effort in row["efforts"]
                ],
                "isDefault": row["id"] == (defaults.get("model") or ""),
            }
            for row in catalog
        ]
        return {"data": rows, "default": defaults}

    #: How long the CLI's own roster is trusted before asking again. Asking
    #: starts a CLI process, and the roster changes with a CLI update, not by
    #: the minute.
    MODEL_PROBE_TTL = 600.0

    def _live_models(self, timeout: float) -> tuple[list[dict[str, Any]], dict[str, str]]:
        """The roster and reported default from Claude Code's initialize response.

        Empty when the CLI cannot be asked or lists nothing usable; the caller
        then falls back to ``MODEL_CATALOG``. A failure is remembered for the
        same TTL so a broken CLI is not restarted on every picker refresh.
        """
        cached = self._model_probe
        if cached is not None and time.monotonic() - cached[0] < self.MODEL_PROBE_TTL:
            return cached[1], cached[2]
        try:
            info = self._submit(self._server_info(), timeout)
        except Exception:  # noqa: BLE001 - the fallback roster covers any failure
            info = None
        rows, default = self._model_rows(info.get("models") if isinstance(info, dict) else None)
        self._model_probe = (time.monotonic(), rows, default)
        return rows, default

    async def _server_info(self) -> Any:
        """Connect a throwaway session long enough to read the initialize response."""
        options: dict[str, Any] = {"cwd": self.cwd, "setting_sources": ["user", "project", "local"]}
        if self._options_factory is not None:
            built = self._options_factory(**options)
        else:
            from claude_agent_sdk import ClaudeAgentOptions

            cli_path = pick_cli_path()
            if cli_path:
                options["cli_path"] = cli_path
            built = ClaudeAgentOptions(**options)
        if self._client_factory is not None:
            client = self._client_factory(built)
        else:
            from claude_agent_sdk import ClaudeSDKClient

            client = ClaudeSDKClient(options=built)
        if not callable(getattr(client, "get_server_info", None)):
            return None
        await client.connect()
        try:
            return await client.get_server_info()
        finally:
            await client.disconnect()

    @staticmethod
    def _model_rows(models: Any) -> tuple[list[dict[str, Any]], dict[str, str]]:
        """Use the CLI's default row to describe the picker's existing follow option."""
        fallback_effort = {row["id"]: row["defaultReasoningEffort"] for row in MODEL_CATALOG}
        rows: list[dict[str, Any]] = []
        resolved_default = ""
        resolved_labels: dict[str, str] = {}
        seen: set[str] = set()
        for raw in models if isinstance(models, list) else []:
            if not isinstance(raw, dict):
                continue
            model_id = str(raw.get("value") or "").strip()
            if not model_id or model_id in seen:
                continue
            seen.add(model_id)
            resolved = str(raw.get("resolvedModel") or "").strip()
            if model_id.lower() == "default":
                resolved_default = resolved
                continue
            levels = raw.get("supportedEffortLevels")
            if raw.get("supportsEffort") is False:
                efforts: tuple[str, ...] = ()
            elif isinstance(levels, list):
                efforts = tuple(effort for effort in EFFORT_LADDER if effort in levels)
            else:
                efforts = EFFORT_LADDER
            label = str(raw.get("displayName") or model_id)
            resolved_labels.setdefault(resolved or model_id, label)
            family = next((name for name in fallback_effort if name in (resolved or model_id).lower()), "")
            rows.append({
                "id": model_id,
                "displayName": label,
                "description": str(raw.get("description") or ""),
                "defaultReasoningEffort": fallback_effort.get(family, "medium"),
                "efforts": efforts,
            })
        return rows, {"model": resolved_default, "label": resolved_labels.get(resolved_default, resolved_default)}

    def user_model_defaults(self) -> dict[str, str]:
        """Read the writer's configured model and effort.

        The session loads this file itself; Prosview reads these two keys so
        the model picker can say what "Default" means and pass it on.
        """
        path = Path(
            os.environ.get("CLAUDE_CONFIG_DIR") or (Path.home() / ".claude")
        ) / "settings.json"
        try:
            shown = "~/" + str(path.relative_to(Path.home()))
        except ValueError:
            shown = str(path)
        source = f"Claude Code settings ({shown})"
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError, TypeError):
            return {"model": "", "effort": "", "source": source}
        if not isinstance(data, dict):
            return {"model": "", "effort": "", "source": source}
        model = str(data.get("model") or "").strip()
        if len(model) > 120 or not re.fullmatch(r"[A-Za-z0-9._:@/+-]*", model):
            model = ""
        effort = str(data.get("effortLevel") or "").strip().lower()
        if effort not in EFFORT_LADDER:
            effort = ""
        return {"model": model, "effort": effort, "source": source}

    def _handle_skills_list(self, params: dict[str, Any], timeout: float) -> dict[str, Any]:
        cwds = [str(c) for c in (params.get("cwds") or [self.cwd]) if str(c)]
        return skills_list_result(cwds, claude_skill_dirs)

    # --- session pool ------------------------------------------------------

    def _evict_idle_locked(self) -> None:
        if len(self._sessions) <= self.max_sessions:
            return
        idle = sorted(
            (s for s in self._sessions.values() if not s.busy),
            key=lambda s: s.last_used,
        )
        while len(self._sessions) > self.max_sessions and idle:
            victim = idle.pop(0)
            self._sessions.pop(victim.thread_id, None)
            if victim.client is not None and self._loop is not None:
                asyncio.run_coroutine_threadsafe(self._disconnect(victim), self._loop)

    def discard_ephemeral_thread(self, thread_id: str) -> None:
        """Release a finished/cancelled temporary fork and all its aliases."""
        with self._lock:
            session = self._sessions.get(thread_id)
            if session is None or not session.thread_params.get("ephemeral"):
                return
            for key, value in list(self._sessions.items()):
                if value is session:
                    self._sessions.pop(key, None)
        self._submit(self._disconnect(session), timeout=5.0)

    async def _disconnect(self, session: _Session) -> None:
        client = session.client
        session.client = None
        if client is None:
            return
        try:
            await client.disconnect()
        except Exception:
            pass

    def turn_model(self, params: dict[str, Any]) -> dict[str, str]:
        """Resolve what one turn should run as.

        A turn that names nothing falls back to the writer's own configuration
        rather than to the SDK's built-in default, so "Default" in the picker
        means what they configured.
        """
        defaults = self.user_model_defaults()
        model = str(params.get("model") or "").strip() or defaults["model"]
        effort = str(params.get("effort") or "").strip().lower() or defaults["effort"]
        return {"model": model, "effort": effort if effort in EFFORT_LADDER else ""}

    def _supports_effort(self) -> bool:
        """Whether the installed SDK takes an effort level.

        An older SDK rejects the keyword outright, and losing the effort
        setting is a far better outcome than failing every turn.
        """
        if self._options_factory is not None:
            return True
        try:
            from claude_agent_sdk import ClaudeAgentOptions
        except ImportError:  # pragma: no cover - inspection already refused this
            return False
        return "effort" in getattr(ClaudeAgentOptions, "__annotations__", {})

    def _build_options(self, params: dict[str, Any], session: _Session) -> Any:
        async def pre_tool_use(input_data: dict[str, Any], tool_use_id: Any, context: Any):
            return await self._gate_tool(session, input_data)

        async def can_use_tool(tool: str, tool_input: dict[str, Any], context: Any):
            return await self._permission_prompt(session, tool, tool_input)

        effective_cwd = str(params.get("cwd") or session.thread_params.get("cwd") or self.cwd)
        options: dict[str, Any] = {
            "cwd": effective_cwd,
            # Claude here is Claude as the Claude Code extension runs it: the
            # writer's settings (user, project, local) with their permission
            # rules, CLAUDE.md, skills and MCP servers, all its own tools, and
            # its own system prompt. Where it would ask, it asks in the panel
            # (can_use_tool below). Prosview adds two things only, at the
            # PreToolUse gate: edits go to the review, and a reading pass makes
            # none.
            "setting_sources": ["user", "project", "local"],
            "include_partial_messages": True,
            "can_use_tool": can_use_tool,
        }
        selection = self.turn_model(params)
        if selection["model"]:
            options["model"] = selection["model"]
        if selection["effort"] and self._supports_effort():
            options["effort"] = selection["effort"]
        instructions = params.get("developerInstructions") or session.thread_params.get(
            "developerInstructions"
        )
        custom_system = params.get("systemPrompt") or session.thread_params.get("systemPrompt")
        if isinstance(custom_system, str) and custom_system.strip():
            system_prompt: Any = custom_system.strip()
            if instructions:
                system_prompt = f"{system_prompt}\n\n{instructions}"
            options["system_prompt"] = system_prompt
        else:
            system_prompt_dict: dict[str, Any] = {"type": "preset", "preset": "claude_code"}
            if instructions:
                system_prompt_dict["append"] = str(instructions)
            options["system_prompt"] = system_prompt_dict
        schema = params.get("outputSchema")
        if schema:
            options["output_format"] = {"type": "json_schema", "schema": schema}
        if session.fork_from_session_id:
            options["resume"] = session.fork_from_session_id
            options["fork_session"] = True
        elif session.started:
            options["resume"] = (session.session_id or session.thread_id) if session.forked else session.thread_id
        else:
            options["session_id"] = session.thread_id
        # Explicit isolation controls (used by both ephemeral turns like /btw
        # or suggestions and non-ephemeral Reading Room chats): enforce
        # allowlists, setting sources, and strict MCP config whenever supplied.
        is_ephemeral = bool(session.thread_params.get("ephemeral"))
        explicit_tools = params.get("tools") if "tools" in params else session.thread_params.get("tools")
        explicit_sources = params.get("settingSources") if "settingSources" in params else session.thread_params.get("settingSources")
        explicit_mcp = params.get("mcpServers") if "mcpServers" in params else session.thread_params.get("mcpServers")
        if is_ephemeral or explicit_tools is not None:
            raw_tools = [str(t) for t in (explicit_tools or [])]
            allow_write = bool(session.thread_params.get("allowWrite") if is_ephemeral else params.get("mayWrite", session.may_write))
            tools = raw_tools if allow_write else [t for t in raw_tools if t not in WRITE_TOOLS]
            options["tools"] = tools
            options["allowed_tools"] = list(tools)
            if is_ephemeral:
                options["max_turns"] = 12 if tools else 3
        if isinstance(explicit_sources, list):
            options["setting_sources"] = [str(x) for x in explicit_sources]
        if is_ephemeral or isinstance(explicit_mcp, dict):
            extra_args = dict(options.get("extra_args") or {})
            if is_ephemeral:
                extra_args["no-session-persistence"] = None
            extra_args["strict-mcp-config"] = None
            options["mcp_servers"] = dict(explicit_mcp or {})
            options["extra_args"] = extra_args
        if self.capabilities.get("prompt_suggestions"):
            options.setdefault("extra_args", {})["prompt-suggestions"] = "true" if session.prompt_suggestions else "false"
        if self._options_factory is not None:
            return self._options_factory(hooks={"PreToolUse": [pre_tool_use]}, **options)

        from claude_agent_sdk import ClaudeAgentOptions, HookMatcher, PermissionResultAllow, PermissionResultDeny

        async def can_use_tool_sdk(tool: str, tool_input: dict[str, Any], context: Any):
            verdict = await can_use_tool(tool, tool_input, context)
            if verdict.get("behavior") == "allow":
                return PermissionResultAllow()
            return PermissionResultDeny(message=verdict.get("message") or "The writer declined this action.")

        options["can_use_tool"] = can_use_tool_sdk

        options["hooks"] = {"PreToolUse": [HookMatcher(matcher=None, hooks=[pre_tool_use])]}
        cli_path = pick_cli_path()
        if cli_path:
            options["cli_path"] = cli_path
        return ClaudeAgentOptions(**options)

    async def _ensure_session_client(self, session: _Session, params: dict[str, Any]) -> Any:
        if session.client is not None:
            return session.client
        options = self._build_options(params, session)
        if self._client_factory is not None:
            client = self._client_factory(options)
        else:
            from claude_agent_sdk import ClaudeSDKClient

            transport = None
            if session.prompt_suggestions:
                from .follow_ups import claude_suggestion_transport

                transport = claude_suggestion_transport(options, lambda message: self._on_suggestion_frame(session, message))
            if transport is None:
                client = ClaudeSDKClient(options=options)
            else:
                client = ClaudeSDKClient(options=options, transport=transport)
        await client.connect()
        session.client = client
        return client

    # --- turn execution ----------------------------------------------------

    async def _apply_model_change(self, session: _Session, params: dict[str, Any]) -> None:
        """Bring a live session in line with this turn's model and effort.

        The two settings are not equally cheap. ``set_model`` changes a running
        session in place, so switching model keeps the conversation's context.
        Effort is fixed when the session connects, so a change to it has to
        reconnect -- which resumes the same session id, and so is invisible
        apart from the reconnect itself.
        """
        selection = self.turn_model(params)
        if session.client is None:
            session.model = selection["model"]
            session.effort = selection["effort"]
            return
        if selection["effort"] != session.effort:
            await self._disconnect(session)
            session.model = selection["model"]
            session.effort = selection["effort"]
            return
        if selection["model"] != session.model:
            try:
                await session.client.set_model(selection["model"] or None)
            except Exception as exc:  # noqa: BLE001
                # An SDK without live switching must not cost the writer their
                # conversation; reconnecting applies the choice the slow way.
                self._emit("error", {
                    "threadId": session.thread_id,
                    "message": _bounded(f"Reconnecting to change model: {exc}", 500),
                })
                await self._disconnect(session)
            session.model = selection["model"]

    async def _start_turn(
        self, session: _Session, turn_id: str, prompt: str, params: dict[str, Any]
    ) -> None:
        image_blocks = []
        for item in params.get("input") or []:
            if isinstance(item, dict) and item.get("type") == "localImage":
                from .chat_images import image_content
                mime, data = image_content(item["path"])
                image_blocks.append({"type": "image", "source": {"type": "base64", "media_type": mime, "data": data}})
        # A fork's logical bootstrap id and persisted provider id can alias
        # the same live client. Route this turn's events to the requested id.
        session.thread_id = str(params.get("threadId") or session.thread_id)
        suggestions = bool(params.get("promptSuggestions") and self.capabilities.get("prompt_suggestions")
                           and not session.thread_params.get("ephemeral") and not params.get("outputSchema"))
        if session.prompt_suggestions != suggestions:
            await self._disconnect(session)
            session.prompt_suggestions = suggestions
        session.suggestion_turn_id = ""
        await self._apply_model_change(session, params)
        client = await self._ensure_session_client(session, params)
        session.turn_id = turn_id
        session.may_write = bool(params.get("mayWrite"))
        session.expects_structured = bool(params.get("outputSchema"))
        session.internal_tool_ids = set()
        session.started = True
        session.busy = True
        session.last_used = time.monotonic()
        self._emit("turn/started", {"threadId": session.thread_id, "turnId": turn_id})
        if image_blocks:
            async def user_message():
                yield {"type": "user", "message": {"role": "user", "content": [*image_blocks, {"type": "text", "text": prompt}]},
                       "parent_tool_use_id": None, "session_id": "default"}
            await client.query(user_message())
        else:
            await client.query(prompt)
        session.drain = asyncio.ensure_future(self._drain(session, turn_id, client))

    def _on_suggestion_frame(self, session: _Session, message: dict[str, Any]) -> None:
        if message.get("type") == "result":
            session.suggestion_turn_id = session.turn_id if not message.get("is_error") else ""
            return
        if not session.prompt_suggestions or not session.suggestion_turn_id:
            return
        from .follow_ups import clean_follow_up

        text = clean_follow_up(message.get("suggestion"))
        if text:
            self._emit("thread/promptSuggestion", {
                "threadId": session.thread_id, "turnId": session.suggestion_turn_id, "text": text,
            })

    async def _drain(self, session: _Session, turn_id: str, client: Any) -> None:
        """Pump one turn's messages into the dispatcher queue."""
        thread_id = session.thread_id
        common = {"threadId": thread_id, "turnId": turn_id}
        status = "completed"
        error_text = ""
        auth_failed = False
        turn_usage: dict[str, Any] | None = None
        last_step_context_tokens = 0
        try:
            async for message in client.receive_response():
                if _auth_failed_message(message):
                    auth_failed = True
                    continue
                msg_type = type(message).__name__
                if msg_type == "AssistantMessage":
                    step_usage = getattr(message, "usage", None)
                    if isinstance(step_usage, dict):
                        try:
                            step_ctx = (
                                int(step_usage.get("input_tokens") or 0)
                                + int(step_usage.get("cache_read_input_tokens") or 0)
                                + int(step_usage.get("cache_creation_input_tokens") or 0)
                            )
                            if step_ctx > 0:
                                last_step_context_tokens = step_ctx
                        except (TypeError, ValueError):
                            pass
                for method, params in self._translate_sdk_message(
                    message,
                    common,
                    structured=session.expects_structured,
                    internal_ids=session.internal_tool_ids,
                ):
                    self._emit(method, params)
                session_id = getattr(message, "session_id", None)
                if session_id:
                    session.session_id = str(session_id)
                if msg_type == "ResultMessage":
                    if session.forked and session.session_id:
                        # The source is used exactly once. Reconnects must
                        # resume the child's history, including its first turn.
                        session.fork_from_session_id = ""
                        with self._lock:
                            self._sessions[session.session_id] = session
                    if session.expects_structured:
                        payload = self._structured_payload(message)
                        if payload:
                            self._emit("assistant/message", {**common, "text": payload})
                    turn_usage = _extract_claude_usage(
                        getattr(message, "usage", None),
                        cost_usd=getattr(message, "total_cost_usd", None),
                        model_usage=getattr(message, "model_usage", None),
                        last_step_context_tokens=last_step_context_tokens,
                    )
                    status, error_text = self._turn_outcome(message)
        except Exception as exc:  # noqa: BLE001
            status = "failed"
            error_text = str(exc)
            if not _is_auth_failure(error_text):
                self._emit("error", {**common, "message": _bounded(str(exc), 4000)})
        finally:
            if status == "failed" and (auth_failed or _is_auth_failure(error_text)):
                error_text = LOGIN_EXPIRED
                self._emit("error", {**common, "message": LOGIN_EXPIRED, "command": LOGIN_COMMAND})
                # The CLI behind this session gave up on its login. The next
                # turn starts a fresh one, which reads the login made since.
                await self._disconnect(session)
            elif session.thread_params.get("ephemeral"):
                await self._disconnect(session)
            session.busy = False
            session.turn_id = ""
            session.last_used = time.monotonic()
            done_params: dict[str, Any] = {**common, "status": status, "error": error_text}
            if turn_usage:
                done_params["usage"] = turn_usage
            self._emit("turn/completed", done_params)

    @staticmethod
    def _turn_outcome(message: Any) -> tuple[str, str]:
        """Classify a terminating ResultMessage.

        An interrupted turn arrives as ``error_during_execution`` with
        ``terminal_reason='aborted_streaming'``. That is a writer-initiated
        stop, not a failure, and must not surface as an error in the UI.
        """
        terminal = str(getattr(message, "terminal_reason", "") or "")
        subtype = str(getattr(message, "subtype", "") or "")
        if terminal == "aborted_streaming":
            return "interrupted", ""
        if getattr(message, "is_error", False) or subtype.startswith("error"):
            # Claude Code reports some failures -- an exhausted plan, an API
            # error -- with subtype "success", the reason in ``result`` and no
            # ``errors``. The subtype says nothing then, and once reached the
            # writer as the whole explanation.
            errors = getattr(message, "errors", None) or []
            status = getattr(message, "api_error_status", None)
            detail = (
                "; ".join(str(item) for item in errors)
                or str(getattr(message, "result", "") or "").strip()
                or (subtype if subtype not in {"", "success"} else "")
                or (f"Claude's service answered with an error (HTTP {status})." if status else "")
                or "Claude stopped with an error and gave no reason."
            )
            return "failed", _bounded(detail, 4000)
        return "completed", ""

    @staticmethod
    def _structured_payload(message: Any) -> str:
        """Extract the JSON a schema-bound turn was asked to produce."""
        structured = getattr(message, "structured_output", None)
        if structured is not None:
            if isinstance(structured, str):
                return structured
            try:
                return json.dumps(structured, ensure_ascii=False)
            except (TypeError, ValueError):
                return ""
        return str(getattr(message, "result", "") or "")

    def _translate_sdk_message(
        self,
        message: Any,
        common: dict[str, Any],
        *,
        structured: bool = False,
        internal_ids: set[str] | None = None,
    ) -> list[tuple[str, dict[str, Any]]]:
        """Map one SDK message onto this transport's notification shape."""
        name = type(message).__name__
        internal_ids = internal_ids if internal_ids is not None else set()
        out: list[tuple[str, dict[str, Any]]] = []

        if name == "AssistantMessage":
            blocks = list(getattr(message, "content", []) or [])
            has_tool = any(type(b).__name__ == "ToolUseBlock" for b in blocks)
            for block in blocks:
                block_name = type(block).__name__
                if block_name == "ThinkingBlock":
                    # Never forward raw reasoning; the translator drops it too.
                    out.append(("assistant/thinkingDelta", dict(common)))
                    # ...but silence is its own failure. A fixed heartbeat says
                    # the model is working without saying what it is thinking.
                    out.append(("assistant/progress", {**common, "text": "Thinking\n"}))
                elif block_name == "TextBlock":
                    if structured:
                        # Prose alongside a schema-bound turn is commentary. The
                        # answer arrives as structured output; treating this as
                        # the final message would fail the manager's validator.
                        continue
                    # Claude's safeguards can stop a reply partway through. What
                    # it wrote is still the answer the writer asked for; Claude
                    # Code then continues once in a second reply. Neither half
                    # is a passing thought, and the stop must not hide the first.
                    stopped = getattr(message, "stop_reason", None) == "refusal"
                    phase = "thought" if has_tool and not stopped else "final_answer"
                    params = {
                        **common,
                        "itemId": getattr(message, "uuid", None),
                        "text": getattr(block, "text", ""),
                        "phase": phase,
                    }
                    if stopped:
                        params["stopped"] = SAFEGUARDS_STOP
                    out.append(("assistant/message", params))
                elif block_name == "ToolUseBlock":
                    tool = getattr(block, "name", "")
                    if tool in INTERNAL_TOOLS:
                        internal_ids.add(str(getattr(block, "id", "")))
                        continue
                    tool_input = getattr(block, "input", {}) or {}
                    out.append((
                        "tool/started",
                        {
                            **common,
                            "itemId": getattr(block, "id", None),
                            "tool": tool,
                            "command": tool_input.get("command"),
                            "cwd": tool_input.get("cwd") or self.cwd,
                            "query": tool_input.get("query") or tool_input.get("url"),
                            # What a Read, Grep or Glob looked at, so the step
                            # can name it as Codex's do.
                            "path": tool_input.get("file_path") or tool_input.get("notebook_path")
                            or tool_input.get("path"),
                            "pattern": tool_input.get("pattern"),
                            "changes": [{"path": tool_input.get("file_path"), "kind": "modify"}]
                            if tool_input.get("file_path")
                            else [],
                        },
                    ))
        elif name == "UserMessage":
            for block in getattr(message, "content", []) or []:
                if type(block).__name__ == "ToolResultBlock":
                    if str(getattr(block, "tool_use_id", "")) in internal_ids:
                        continue
                    out.append((
                        "tool/completed",
                        {
                            **common,
                            "itemId": getattr(block, "tool_use_id", None),
                            "tool": "",
                            "output": _bounded(getattr(block, "content", "")),
                            "status": "failed" if getattr(block, "is_error", False) else "completed",
                        },
                    ))
        elif name == "StreamEvent" and not structured:
            delta = self._stream_text(message)
            if delta:
                out.append(("assistant/textDelta", {**common, "delta": delta}))
        return out

    @staticmethod
    def _stream_text(message: Any) -> str:
        event = getattr(message, "event", None) or {}
        if not isinstance(event, dict) or event.get("type") != "content_block_delta":
            return ""
        delta = event.get("delta") or {}
        if isinstance(delta, dict) and delta.get("type") == "text_delta":
            return str(delta.get("text") or "")
        return ""

    async def _interrupt(self, session: _Session) -> None:
        client = session.client
        if client is None:
            return
        await client.interrupt()

    async def _read_session(self, session_id: str) -> dict[str, Any]:
        with self._lock:
            session = self._sessions.get(session_id)
            if session and session.forked and session.session_id:
                session_id = session.session_id
        if self._session_reader is not None:
            messages = self._session_reader(session_id, self.cwd)
        else:
            import claude_agent_sdk as sdk

            try:
                messages = sdk.get_session_messages(session_id, directory=self.cwd)
            except Exception:
                # An id the store has never heard of is a missing thread, not a
                # broken transport; the caller turns this into "not found".
                messages = []
        if asyncio.iscoroutine(messages):
            messages = await messages
        # Shaped the way DiscussManager already parses history: a turn is a
        # user message plus the answers that followed it. The manager's restore
        # path is deliberately strict, so meeting its structure here is what
        # makes a Claude conversation reopenable at all.
        turns: list[dict[str, Any]] = []
        current: dict[str, Any] | None = None
        for row in messages or []:
            payload = getattr(row, "message", None) or {}
            role = payload.get("role") if isinstance(payload, dict) else getattr(row, "type", "")
            text = self._session_message_text(payload)
            if not text:
                continue
            if role == "user":
                current = {
                    "id": str(getattr(row, "uuid", "") or f"turn-{len(turns) + 1}"),
                    "items": [{
                        "type": "userMessage",
                        "content": [{"type": "text", "text": text}],
                    }],
                }
                turns.append(current)
            elif role == "assistant" and current is not None:
                item = {
                    "type": "agentMessage",
                    "phase": "final_answer",
                    "text": _bounded(text, 524_288),
                }
                if isinstance(payload, dict) and payload.get("model"):
                    item["model"] = str(payload["model"])
                if isinstance(payload, dict) and payload.get("stop_reason") == "refusal":
                    item["stopped"] = SAFEGUARDS_STOP
                if isinstance(payload, dict) and isinstance(payload.get("usage"), dict):
                    restored_usage = _extract_claude_usage(payload["usage"])
                    if restored_usage:
                        item["usage"] = restored_usage
                current["items"].append(item)
        return {"thread": {"id": session_id, "turns": turns}, "turns": turns}

    @staticmethod
    def _session_message_text(payload: Any) -> str:
        if not isinstance(payload, dict):
            return ""
        content = payload.get("content")
        if isinstance(content, str):
            return content
        parts: list[str] = []
        for block in content or []:
            if isinstance(block, dict) and block.get("type") == "text":
                parts.append(str(block.get("text") or ""))
        return "".join(parts)

    # --- approvals ---------------------------------------------------------

    async def _gate_tool(self, session: _Session, input_data: dict[str, Any]) -> dict[str, Any]:
        """Prosview's two rules, before Claude's own permissions are consulted.

        An edit goes through Prosview, which keeps the file's text for the
        review after the turn (and a reading pass makes no edit at all).
        Everything else gets no decision here: Claude's permission rules
        decide, and ask through ``can_use_tool`` when they would ask.
        """
        tool = str(input_data.get("tool_name") or "")
        tool_input = input_data.get("tool_input") or {}
        explicit_tools = session.thread_params.get("tools")
        if isinstance(explicit_tools, list) and not session.thread_params.get("ephemeral"):
            if tool not in explicit_tools:
                return self._hook_decision("deny", "Tools are turned off for this Inspiration conversation.")
        if tool in WRITE_TOOLS:
            if not session.may_write:
                return self._hook_decision("deny", "This is a reading pass; it does not change files.")
            verdict = await self._ask_writer(session, tool, tool_input, input_data.get("tool_use_id"), input_data.get("cwd"))
            return self._hook_decision(verdict["behavior"], verdict.get("message", ""))
        return {}

    async def _permission_prompt(self, session: _Session, tool: str, tool_input: dict[str, Any]) -> dict[str, Any]:
        """Claude would ask here; the writer answers in the panel."""
        if tool in INTERNAL_TOOLS:
            return {"behavior": "allow"}
        explicit_tools = session.thread_params.get("tools")
        if isinstance(explicit_tools, list) and not session.thread_params.get("ephemeral"):
            if tool in explicit_tools:
                return {"behavior": "allow"}
            return {"behavior": "deny", "message": "Tools are turned off for this Inspiration conversation."}
        # A one-off request has no panel to ask in: the tools it was given
        # are allowed, and nothing else.
        if session.thread_params.get("ephemeral"):
            if tool in (session.thread_params.get("tools") or []) or tool.startswith("mcp__"):
                return {"behavior": "allow"}
            return {"behavior": "deny", "message": "A suggestion may only read."}
        return await self._ask_writer(session, tool, tool_input, None, None)

    async def _ask_writer(
        self, session: _Session, tool: str, tool_input: dict[str, Any], tool_use_id: Any, cwd: Any
    ) -> dict[str, Any]:
        granted = self._session_grants.get(session.thread_id) or set()
        if tool in granted:
            return {"behavior": "allow"}

        kind = "fileChange" if _activity_kind(tool) == "fileChange" else "command"
        request_id = uuid.uuid4().hex
        loop = self._loop
        if loop is None:
            return {"behavior": "deny", "message": "Prosview is not connected."}
        future: asyncio.Future[dict[str, Any]] = loop.create_future()
        self._approvals[request_id] = future

        params: dict[str, Any] = {
            "threadId": session.thread_id,
            "turnId": session.turn_id,
            "itemId": tool_use_id,
            "reason": f"Claude wants to use {tool}.",
            "tool": tool,
            "cwd": str(cwd or self.cwd),
            "availableDecisions": list(APPROVAL_DECISIONS),
        }
        if kind == "command":
            # Say what the tool would do, not just its name.
            detail = (
                tool_input.get("command")
                or (f"Search the web for “{tool_input.get('query')}”" if tool == "WebSearch" and tool_input.get("query") else "")
                or (f"Open {tool_input.get('url')}" if tool == "WebFetch" and tool_input.get("url") else "")
                or (f"Start a helper agent: {tool_input.get('description')}" if tool in {"Task", "Agent"} and tool_input.get("description") else "")
                or tool
            )
            params["command"] = _bounded(detail, 4000)
        else:
            params["changes"] = [{"path": tool_input.get("file_path"), "kind": "modify"}]
            params["command"] = _bounded(f"{tool} {tool_input.get('file_path') or ''}".strip(), 4000)

        self._outbound.put({"id": request_id, "method": APPROVAL_METHODS[kind], "params": params})
        try:
            result = await asyncio.wait_for(future, timeout=APPROVAL_TIMEOUT)
        except (TimeoutError, asyncio.CancelledError):
            return {"behavior": "deny", "message": "Prosview did not receive an approval in time."}
        finally:
            self._approvals.pop(request_id, None)

        decision = str(result.get("decision") or "decline")
        if decision == "acceptForSession":
            self._session_grants.setdefault(session.thread_id, set()).add(tool)
            return {"behavior": "allow"}
        if decision == "accept":
            return {"behavior": "allow"}
        return {"behavior": "deny", "message": "The writer declined this action."}

    @staticmethod
    def _hook_decision(decision: str, reason: str = "") -> dict[str, Any]:
        output: dict[str, Any] = {"hookEventName": "PreToolUse", "permissionDecision": decision}
        if reason:
            output["permissionDecisionReason"] = reason
        return {"hookSpecificOutput": output}

    def respond(self, request_id: int | str, result: dict[str, Any]) -> None:
        key = str(request_id)
        future = self._approvals.get(key)
        loop = self._loop
        if future is None or loop is None:
            raise ClaudeRequestError("approval is no longer pending")
        loop.call_soon_threadsafe(lambda: None if future.done() else future.set_result(result))

    def respond_error(self, request_id: int | str, message: str, code: int = -32601) -> None:
        key = str(request_id)
        future = self._approvals.get(key)
        loop = self._loop
        if future is None or loop is None:
            return
        loop.call_soon_threadsafe(
            lambda: None if future.done() else future.set_result({"decision": "decline"})
        )

    def notify(self, method: str, params: dict[str, Any] | None = None) -> None:
        # The SDK has no unsolicited-notification channel; nothing to send.
        return None

    # --- shutdown ----------------------------------------------------------

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        loop = self._loop
        if loop is not None:
            # Release anyone still waiting on a writer decision. Abandoning the
            # future instead would leave the gate coroutine — and the turn it is
            # holding — pending forever.
            for request_id, future in list(self._approvals.items()):
                self._approvals.pop(request_id, None)
                loop.call_soon_threadsafe(
                    lambda f=future: None if f.done() else f.set_result({"decision": "decline"})
                )
            with self._lock:
                sessions = list(self._sessions.values())
                self._sessions.clear()
            for session in sessions:
                try:
                    asyncio.run_coroutine_threadsafe(self._disconnect(session), loop).result(timeout=5)
                except Exception:
                    pass
            loop.call_soon_threadsafe(loop.stop)
        self._outbound.put(None)
        self._loop = None
        self._fail(ClaudeUnavailableError("Claude client stopped"))
