"""Small synchronous JSON-RPC client for ``codex app-server``.

The app-server protocol is newline-delimited JSON over stdio.  Prosview keeps
the transport private to the local server and exposes only sanitized domain
events from :mod:`proseview.discuss` to browsers.
"""

from __future__ import annotations

import json
import os
import queue
import shutil
import subprocess
import tempfile
import threading
import time
from collections import deque
from pathlib import Path
from typing import Any, Callable

from .codex_installation import InstallationSignature, installation_signature


#: Requests whose ``approvalPolicy`` a managed workspace may refuse.
APPROVAL_POLICY_METHODS = frozenset({"thread/start", "thread/resume", "thread/fork", "turn/start"})
#: Order to fall back in when the requested policy is not allowed. Prosview
#: answers approval requests itself, so asking is better than failing.
APPROVAL_POLICY_FALLBACKS = ("on-request", "untrusted", "on-failure")



def _fallback_approval_policy(allowed: list[str]) -> str:
    for fallback in APPROVAL_POLICY_FALLBACKS:
        if fallback in allowed:
            return fallback
    return allowed[0]


class CodexError(RuntimeError):
    pass


class CodexUnavailableError(CodexError):
    pass


class CodexAuthError(CodexError):
    pass


class CodexProtocolError(CodexError):
    pass


class CodexRequestError(CodexError):
    def __init__(self, message: str, *, code: int | None = None) -> None:
        super().__init__(message)
        self.code = code


class CodexAppServer:
    UPDATE_POLL_INTERVAL = 1.0
    UPDATE_SETTLE_SECONDS = 1.0
    UPDATE_SETTLE_TIMEOUT = 15.0

    def __init__(
        self,
        *,
        executable: str | None = None,
        cwd: Path | str,
        on_message: Callable[[dict[str, Any]], None] | None = None,
        on_failure: Callable[[BaseException], None] | None = None,
        on_restart: Callable[[], None] | None = None,
        request_timeout: float = 15.0,
    ) -> None:
        self.executable = executable
        self.cwd = str(Path(cwd).resolve())
        self.on_message = on_message or (lambda _message: None)
        self.on_failure = on_failure or (lambda _error: None)
        self.on_restart = on_restart or (lambda: None)
        self.request_timeout = request_timeout
        self.user_agent = ""
        self.capabilities: dict[str, Any] = {}
        self._proc: subprocess.Popen[str] | None = None
        self._pending: dict[int, queue.Queue[dict[str, Any] | BaseException]] = {}
        self._pending_lock = threading.Lock()
        self._write_lock = threading.Lock()
        # Reentrant: an update restart holds it and then calls start().
        self._start_lock = threading.RLock()
        self._next_id = 1
        self._fatal: BaseException | None = None
        self._stderr: deque[str] = deque(maxlen=50)
        self._reader: threading.Thread | None = None
        self._stderr_reader: threading.Thread | None = None
        self._lifecycle_lock = threading.RLock()
        self._starting = False
        self._in_flight = 0
        self._callbacks_in_flight = 0
        self._startup_lock = threading.Lock()
        self._startup_messages: deque[dict[str, Any]] = deque()
        self._resume_lock = threading.Lock()
        self._active_threads: set[str] = set()
        self._prepared_ephemeral_threads: set[str] = set()
        self._server_requests: set[int | str] = set()
        self._resume_params: dict[str, dict[str, Any]] = {}
        self._needs_resume: set[str] = set()
        self._installation: InstallationSignature | None = None
        self._update_candidate: InstallationSignature | None = None
        self._update_seen_at = 0.0
        self._watch_stop = threading.Event()
        self._watcher: threading.Thread | None = None
        #: Approval policies a managed workspace allows, read once per
        #: app-server process. None means no limit (or not yet read).
        self._allowed_approval_policies: list[str] | None = None

    @property
    def alive(self) -> bool:
        return self._proc is not None and self._proc.poll() is None and self._fatal is None

    def start(self) -> None:
        with self._start_lock:
            if self.alive:
                return
            self._stop_process(notify_failure=False)
            executable = self.executable or shutil.which("codex")
            if not executable:
                raise CodexUnavailableError("Codex CLI is not installed or is not on PATH")
            signature = installation_signature(executable)
            self._fatal = None
            self._starting = True
            self._allowed_approval_policies = None
            try:
                self._proc = subprocess.Popen(
                    [executable, "app-server"],
                    cwd=self.cwd,
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    text=True,
                    encoding="utf-8",
                    bufsize=1,
                    # Stdio pipes do not detach /dev/tty. A background CLI
                    # can otherwise put the user's foreground terminal into
                    # raw mode, disabling echo and terminal-generated SIGINT.
                    start_new_session=os.name != "nt",
                )
            except OSError as exc:
                self._starting = False
                raise CodexUnavailableError(f"Could not start Codex app-server: {exc}") from exc
            self._reader = threading.Thread(target=self._read_loop, args=(self._proc,), name="proseview-codex-reader", daemon=True)
            self._stderr_reader = threading.Thread(target=self._stderr_loop, args=(self._proc,), name="proseview-codex-stderr", daemon=True)
            self._reader.start()
            self._stderr_reader.start()
            try:
                initialized = self.request(
                    "initialize",
                    {
                        "clientInfo": {"name": "proseview", "title": "Prosview", "version": "0.1.0"},
                        "capabilities": {"experimentalApi": bool(self.capabilities.get("thread_sample"))},
                    },
                )
                self.user_agent = str(initialized.get("userAgent") or "")
                self.notify("initialized", {})
                account = self.request("account/read", {"refreshToken": False})
                if account.get("requiresOpenaiAuth") and not account.get("account"):
                    raise CodexAuthError("Codex is not authenticated; sign in with `codex login` and try again")
            except BaseException as exc:
                # The caller reports bootstrap failures. During an idle
                # update, invoking a consumer here can deadlock a request
                # holding its domain lock while it waits for the restart.
                self._stop_process(notify_failure=False)
                self._fatal = exc
                raise
            finally:
                with self._startup_lock:
                    self._starting = False
                    startup_messages = list(self._startup_messages)
                    self._startup_messages.clear()
            self._installation = signature
            self._update_candidate = None
            # A restart from the watcher itself keeps that watcher, even when
            # close() has just asked it to stop.
            if threading.current_thread() is not self._watcher and (
                    self._watcher is None or not self._watcher.is_alive() or self._watch_stop.is_set()):
                self._watch_stop = threading.Event()
                self._watcher = threading.Thread(
                    target=self._watch_installation, args=(self._watch_stop,),
                    name="proseview-codex-updates", daemon=True,
                )
                self._watcher.start()
            if startup_messages:
                # Consumers may hold their own locks while waiting for this
                # restart. Don't block initialization's reader on those locks.
                threading.Thread(
                    target=self._deliver_startup_messages, args=(self._proc, startup_messages),
                    name="proseview-codex-startup-notices", daemon=True,
                ).start()

    def _deliver_startup_messages(self, proc: subprocess.Popen[str], messages: list[dict[str, Any]]) -> None:
        for message in messages:
            self._deliver_message(proc, message)

    def _watch_installation(self, stop: threading.Event) -> None:
        while not stop.wait(self.UPDATE_POLL_INTERVAL):
            try:
                self.check_for_updates()
            except (CodexError, OSError):
                # An incomplete/failed installation must not erase a thread.
                # Retry on the next check or normal connection attempt.
                self._stderr.append("Codex update restart failed; will retry when idle")

    def check_for_updates(self, *, wait: bool = False) -> bool:
        """Restart an updated installation only between turns and requests.

        The transport object and domain conversation stay intact. Codex's
        durable threads are resumed lazily, with the same IDs, on their next
        turn. Ephemeral threads cannot be resumed, so their first turn also
        counts as work in progress before turn/start has reached the server.
        """
        stop = self._watch_stop
        # start() takes the start lock and then, for "initialize", the
        # lifecycle lock. Taking them the other way round here, while another
        # thread was starting Codex, left both threads waiting for ever. A
        # start already under way makes the check moot until the next one.
        if not self._start_lock.acquire(blocking=False):
            return False
        try:
            return self._check_for_updates(stop, wait=wait)
        finally:
            self._start_lock.release()

    def _check_for_updates(self, stop: threading.Event, *, wait: bool) -> bool:
        with self._lifecycle_lock:
            if (stop.is_set() or self._starting or not self.alive or self._in_flight or self._callbacks_in_flight
                    or self._active_threads or self._prepared_ephemeral_threads or self._server_requests):
                return False
            deadline = time.monotonic() + self.UPDATE_SETTLE_TIMEOUT
            while True:
                executable = self.executable or shutil.which("codex")
                signature = installation_signature(executable) if executable else None
                if signature == self._installation:
                    self._update_candidate = None
                    return False
                now = time.monotonic()
                if signature is not None and signature != self._update_candidate:
                    self._update_candidate, self._update_seen_at = signature, now
                if signature is not None and now - self._update_seen_at >= self.UPDATE_SETTLE_SECONDS:
                    previous_capabilities = self.capabilities
                    try:
                        inspected = self.inspect_capabilities()
                    except BaseException:
                        self.capabilities = previous_capabilities
                        raise
                    if installation_signature(executable) == signature:
                        self.capabilities = dict(inspected)
                        break
                    # Installation changed again while its schema was read.
                    # Wait for a complete, stable installation before launch.
                    self.capabilities = previous_capabilities
                    self._update_candidate = None
                if not wait or self._watch_stop.is_set():
                    return False
                if now >= deadline:
                    raise CodexUnavailableError("Codex is still being updated; try again when installation finishes")
                time.sleep(min(0.1, self.UPDATE_POLL_INTERVAL))
            # close() may have run while the new installation was inspected.
            # Restarting then would leave Codex, and a new watcher, running.
            if stop.is_set():
                return False
            self._stop_process(notify_failure=False)
            self.start()
            if not inspected.get("stable_discuss_protocol"):
                self.probe_capabilities()
            self._needs_resume.update(self._resume_params)
            self.on_restart()
            return True

    def request(
        self,
        method: str,
        params: dict[str, Any] | None = None,
        *,
        timeout: float | None = None,
    ) -> dict[str, Any]:
        params = params or {}
        params = self._with_allowed_approval_policy(method, params)
        thread_id = str(params.get("threadId") or "")
        with self._lifecycle_lock:
            if not self._starting:
                self.check_for_updates(wait=True)
            self._in_flight += 1
            was_active = thread_id in self._active_threads
            if method == "turn/start" and thread_id:
                self._active_threads.add(thread_id)
                self._prepared_ephemeral_threads.discard(thread_id)
        try:
            if method in {"turn/start", "thread/sample"}:
                with self._resume_lock:
                    if thread_id in self._needs_resume:
                        self._request("thread/resume", dict(self._resume_params[thread_id]))
                        with self._lifecycle_lock:
                            self._needs_resume.discard(thread_id)
            try:
                result = self._request(method, params, timeout=timeout)
            except CodexRequestError as exc:
                retry = self._after_approval_policy_refusal(method, params, exc)
                if retry is None:
                    raise
                params = retry
                result = self._request(method, params, timeout=timeout)
            with self._lifecycle_lock:
                self._remember_thread(method, params, result)
            return result
        except BaseException as exc:
            # A timeout doesn't prove the turn failed to start. Keep waiting
            # for completion rather than killing a possibly running turn.
            if method == "turn/start" and not was_active and isinstance(exc, CodexRequestError):
                with self._lifecycle_lock:
                    self._active_threads.discard(thread_id)
            raise
        finally:
            with self._lifecycle_lock:
                self._in_flight -= 1

    def _with_allowed_approval_policy(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        """Swap a policy the workspace has already refused for an allowed one."""
        allowed = self._allowed_approval_policies
        policy = params.get("approvalPolicy")
        if method not in APPROVAL_POLICY_METHODS or not allowed or not isinstance(policy, str) or policy in allowed:
            return params
        return {**params, "approvalPolicy": _fallback_approval_policy(allowed)}

    def _after_approval_policy_refusal(
        self, method: str, params: dict[str, Any], exc: CodexRequestError
    ) -> dict[str, Any] | None:
        """Return params to retry with when Codex refused the approval policy.

        A managed Codex workspace can limit approval policies, and Codex then
        rejects a turn that asks for another. Background jobs ask for
        ``never``; where that is refused they retry with ``on-request``,
        whose requests Prosview declines for one-off turns, so the job still
        runs without prompting the writer. The allowed set is read once per
        app-server process so later requests skip the refusal.
        """
        policy = params.get("approvalPolicy")
        if method not in APPROVAL_POLICY_METHODS or not isinstance(policy, str):
            return None
        if "approval_policy" not in str(exc) or "allowed set" not in str(exc):
            return None
        allowed = self._allowed_approval_policies
        if not allowed:
            try:
                result = self._request("configRequirements/read", {}, timeout=5.0)
                requirements = result.get("requirements") if isinstance(result.get("requirements"), dict) else {}
                values = requirements.get("allowedApprovalPolicies")
                allowed = [value for value in values if isinstance(value, str)] if isinstance(values, list) else []
            except CodexError:
                allowed = []
            # Without a readable list, on-request is the policy a managed
            # workspace is most likely to allow.
            allowed = allowed or ["on-request"]
            self._allowed_approval_policies = allowed
        fallback = _fallback_approval_policy(allowed)
        if fallback == policy:
            return None
        return {**params, "approvalPolicy": fallback}

    def _remember_thread(self, method: str, params: dict[str, Any], result: dict[str, Any]) -> None:
        if method in {"thread/start", "thread/fork", "thread/resume"}:
            thread_id = str((result.get("thread") or {}).get("id") or "")
            if not thread_id:
                return
            if params.get("ephemeral"):
                self._prepared_ephemeral_threads.add(thread_id)
            else:
                resume = dict(self._resume_params.get(thread_id, {}))
                resume.update({key: value for key, value in params.items() if key in {
                    "cwd", "model", "modelProvider", "approvalPolicy", "approvalsReviewer", "sandbox",
                    "config", "baseInstructions", "developerInstructions", "personality", "serviceTier",
                }})
                resume["threadId"] = thread_id
                self._resume_params[thread_id] = resume
                self._needs_resume.discard(thread_id)
        elif method == "thread/unsubscribe":
            thread_id = str(params.get("threadId") or "")
            self._prepared_ephemeral_threads.discard(thread_id)
            self._resume_params.pop(thread_id, None)
            self._needs_resume.discard(thread_id)

    def _request(
        self,
        method: str,
        params: dict[str, Any] | None = None,
        *,
        timeout: float | None = None,
    ) -> dict[str, Any]:
        if method != "initialize" and not self.alive:
            if self._fatal is not None:
                raise self._fatal
            raise CodexUnavailableError("Codex app-server is not running")
        with self._pending_lock:
            request_id = self._next_id
            self._next_id += 1
            response_queue: queue.Queue[dict[str, Any] | BaseException] = queue.Queue(maxsize=1)
            self._pending[request_id] = response_queue
        try:
            self._send({"id": request_id, "method": method, "params": params or {}})
            try:
                response = response_queue.get(timeout=self.request_timeout if timeout is None else timeout)
            except queue.Empty as exc:
                if method == "thread/sample" and self.alive:
                    try:
                        self.request("thread/sample/cancel", {"requestId": request_id}, timeout=1.0)
                    except CodexError:
                        pass
                raise CodexProtocolError(f"Codex request timed out: {method}") from exc
            if isinstance(response, BaseException):
                raise response
            if isinstance(response.get("error"), dict):
                error = response["error"]
                raise CodexRequestError(str(error.get("message") or "Codex request failed"), code=error.get("code"))
            result = response.get("result")
            if result is None:
                return {}
            if not isinstance(result, dict):
                raise CodexProtocolError(f"Codex returned an invalid result for {method}")
            return result
        finally:
            with self._pending_lock:
                self._pending.pop(request_id, None)

    def notify(self, method: str, params: dict[str, Any] | None = None) -> None:
        self._send({"method": method, "params": params or {}})

    def respond(self, request_id: int | str, result: dict[str, Any]) -> None:
        self._send({"id": request_id, "result": result})
        with self._lifecycle_lock:
            self._server_requests.discard(request_id)

    def respond_error(self, request_id: int | str, message: str, code: int = -32601) -> None:
        self._send({"id": request_id, "error": {"code": code, "message": message}})
        with self._lifecycle_lock:
            self._server_requests.discard(request_id)

    def _send(self, message: dict[str, Any]) -> None:
        proc = self._proc
        if proc is None or proc.stdin is None or proc.poll() is not None:
            if self._fatal is not None:
                raise self._fatal
            raise CodexUnavailableError("Codex app-server is not running")
        line = json.dumps(message, separators=(",", ":")) + "\n"
        try:
            with self._write_lock:
                proc.stdin.write(line)
                proc.stdin.flush()
        except (BrokenPipeError, OSError) as exc:
            error = CodexProtocolError("Codex app-server connection closed")
            self._fail(error)
            raise error from exc

    def _read_loop(self, proc: subprocess.Popen[str]) -> None:
        if proc is None or proc.stdout is None:
            return
        try:
            for raw in proc.stdout:
                if self._proc is not proc:
                    return
                try:
                    message = json.loads(raw)
                except (ValueError, TypeError) as exc:
                    if self._proc is proc:
                        self._fail(CodexProtocolError("Codex app-server emitted invalid JSON"))
                    return
                if not isinstance(message, dict):
                    if self._proc is proc:
                        self._fail(CodexProtocolError("Codex app-server emitted an invalid message"))
                    return
                request_id = message.get("id")
                if request_id is not None and "method" not in message:
                    with self._pending_lock:
                        pending = self._pending.get(request_id)
                    if pending is not None:
                        try:
                            pending.put_nowait(message)
                        except queue.Full:
                            pass
                    continue
                with self._startup_lock:
                    if self._starting:
                        self._startup_messages.append(message)
                        continue
                self._deliver_message(proc, message)
        finally:
            if self._fatal is None and self._proc is proc:
                detail = "exited unexpectedly" if proc.poll() is not None else "connection closed unexpectedly"
                self._fail(CodexProtocolError(f"Codex app-server {detail}"))

    def _deliver_message(self, proc: subprocess.Popen[str], message: dict[str, Any]) -> None:
        method = message.get("method")
        params = message.get("params")
        thread_id = str(params.get("threadId") or "") if isinstance(params, dict) else ""
        with self._lifecycle_lock:
            if self._proc is not proc:
                return
            self._callbacks_in_flight += 1
            if method == "turn/started":
                self._active_threads.add(thread_id)
            elif method == "turn/completed":
                # The completion callback can wake the next queued turn. Clear
                # this turn first so it cannot later clear that newer one.
                self._active_threads.discard(thread_id)
            if message.get("id") is not None:
                self._server_requests.add(message["id"])
            if method == "serverRequest/resolved" and isinstance(params, dict):
                self._server_requests.discard(params.get("requestId"))
        try:
            self.on_message(message)
        except Exception:
            # A browser/domain consumer cannot be allowed to kill the transport.
            pass
        finally:
            with self._lifecycle_lock:
                self._callbacks_in_flight -= 1

    def _stderr_loop(self, proc: subprocess.Popen[str]) -> None:
        if proc is None or proc.stderr is None:
            return
        for raw in proc.stderr:
            # Diagnostics are deliberately bounded and never forwarded to the
            # browser. App-server must not write document bodies here, but we
            # still avoid persistent logging.
            self._stderr.append("Codex emitted stderr; content suppressed by Prosview")

    def _fail(self, error: BaseException) -> None:
        first_failure = self._fatal is None
        self._fatal = error
        with self._pending_lock:
            queues = list(self._pending.values())
        for pending in queues:
            try:
                pending.put_nowait(error)
            except queue.Full:
                pass
        if first_failure:
            try:
                self.on_failure(error)
            except Exception:
                pass

    def inspect_capabilities(self) -> dict[str, Any]:
        """Best-effort exact schema inspection for the installed CLI.

        Missing schema generation is not fatal: the stable methods are probed
        through normal requests. The result is diagnostics/capability data,
        never a version comparison.
        """
        executable = self.executable or shutil.which("codex")
        if not executable:
            return {}
        with tempfile.TemporaryDirectory(prefix="proseview-codex-schema-") as tmp:
            try:
                completed = subprocess.run(
                    [executable, "app-server", "generate-json-schema", "--out", tmp, "--experimental"],
                    cwd=self.cwd,
                    capture_output=True,
                    stdin=subprocess.DEVNULL,
                    start_new_session=os.name != "nt",
                    text=True,
                    encoding="utf-8",
                    timeout=10,
                    check=False,
                )
                if completed.returncode != 0 and "--experimental" in (completed.stderr or ""):
                    completed = subprocess.run(
                        [executable, "app-server", "generate-json-schema", "--out", tmp],
                        cwd=self.cwd, capture_output=True, stdin=subprocess.DEVNULL,
                        start_new_session=os.name != "nt", text=True, encoding="utf-8", timeout=10, check=False,
                    )
            except (OSError, subprocess.TimeoutExpired):
                return {}
            if completed.returncode != 0:
                return {}
            schema_files = list(Path(tmp).rglob("*.json"))
            if not schema_files:
                return {}
            schema_names = " ".join(path.name.lower() for path in schema_files)
            schema_chunks: list[str] = []
            remaining = 8 * 1024 * 1024
            for path in schema_files:
                if remaining <= 0:
                    break
                try:
                    chunk = path.read_text(encoding="utf-8")[:remaining]
                except OSError:
                    continue
                schema_chunks.append(chunk)
                remaining -= len(chunk.encode("utf-8"))
            schema_text = "".join(schema_chunks)
            normalized_text = schema_text.lower().replace("/", "").replace("_", "")
            required = {
                "thread start": ("threadstartparams", "threadstart"),
                "thread history": ("threadreadparams", "threadread"),
                "turn start": ("turnstartparams", "turnstart"),
                "turn interruption": ("turninterruptparams", "turninterrupt"),
                "approvals": ("requestapproval", "approvalrequest"),
            }
            missing = [
                label for label, signals in required.items()
                if not any(signal in schema_names.replace("_", "") or signal in normalized_text for signal in signals)
            ]
            if "includeturns" not in normalized_text:
                missing.append("thread history includeTurns")
            if missing:
                raise CodexProtocolError("Codex app-server protocol is unsupported (missing " + ", ".join(missing) + ")")

            allowed_decisions = {"accept", "acceptForSession", "decline", "cancel"}

            def response_decisions(filename: str) -> list[str]:
                target = next((path for path in schema_files if path.name == filename), None)
                if target is None:
                    return []
                try:
                    payload = json.loads(target.read_text(encoding="utf-8"))
                except (OSError, ValueError, TypeError):
                    return []
                found: set[str] = set()

                def visit(value: Any) -> None:
                    if isinstance(value, dict):
                        enum = value.get("enum")
                        if isinstance(enum, list):
                            found.update(str(item) for item in enum if str(item) in allowed_decisions)
                        for child in value.values():
                            visit(child)
                    elif isinstance(value, list):
                        for child in value:
                            visit(child)

                visit(payload)
                return [item for item in ("accept", "acceptForSession", "decline", "cancel") if item in found]

            command_decisions = response_decisions("CommandExecutionRequestApprovalResponse.json")
            file_decisions = response_decisions("FileChangeRequestApprovalResponse.json")
            permissions_supported = any(path.name == "PermissionsRequestApprovalResponse.json" for path in schema_files)
            # A server that keeps threads in pages deprecates hydrating one
            # whole; only it is asked for pages, so an older one keeps the
            # single read it has always answered.
            paginated_history = (
                any(path.name == "ThreadTurnsListParams.json" for path in schema_files)
                and "historymode" in normalized_text
            )
            self.capabilities = {
                "schema_generation": True,
                "reasoning_summary": '"summary"' in schema_text,
                "restricted_read_access": '"readableRoots"' in schema_text,
                "paginated_history": paginated_history,
                "turn_steer": "turnsteerparams" in normalized_text or "turnsteer" in schema_names.replace("_", ""),
                "thread_fork": "threadforkparams" in normalized_text or "threadfork" in schema_names.replace("_", ""),
                "thread_sample": any(path.name == "ThreadSampleParams.json" for path in schema_files),
                "stable_discuss_protocol": True,
                "approval_decisions": {
                    "command": command_decisions,
                    "network": command_decisions,
                    "fileChange": file_decisions,
                    "permissions": ["accept", "acceptForSession", "decline", "cancel"] if permissions_supported else [],
                },
            }
            return dict(self.capabilities)

    def probe_capabilities(self) -> dict[str, Any]:
        """Probe non-mutating stable methods when schema generation is absent.

        A not-found/invalid-params response proves the method exists. A JSON-RPC
        method-not-found response proves this CLI cannot safely host Discuss.
        Turn start and approvals are then exercised by normal user actions.
        """
        probes = (
            ("thread/read", {"threadId": "proseview-capability-probe", "includeTurns": True}),
            ("turn/interrupt", {"threadId": "proseview-capability-probe", "turnId": "proseview-capability-probe"}),
        )
        for method, params in probes:
            try:
                self.request(method, params)
            except CodexRequestError as exc:
                if exc.code == -32601 or "method not found" in str(exc).lower():
                    raise CodexProtocolError(f"Codex app-server protocol is unsupported (missing {method})") from exc
            except CodexProtocolError:
                raise
        self.capabilities["stable_discuss_protocol"] = True
        self.capabilities["schema_generation"] = False
        return dict(self.capabilities)

    def discard_ephemeral_thread(self, thread_id: str) -> None:
        self.request("thread/unsubscribe", {"threadId": thread_id}, timeout=5.0)

    def close(self) -> None:
        self._watch_stop.set()
        with self._lifecycle_lock:
            self._stop_process()
        if self._watcher is not None and self._watcher is not threading.current_thread():
            self._watcher.join(timeout=2)

    def _stop_process(self, *, notify_failure: bool = True) -> None:
        proc = self._proc
        self._proc = None
        if proc is None:
            return
        try:
            if proc.stdin:
                proc.stdin.close()
        except OSError:
            pass
        if proc.poll() is None:
            try:
                proc.terminate()
                proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=2)
        self._active_threads.clear()
        self._prepared_ephemeral_threads.clear()
        self._server_requests.clear()
        if notify_failure:
            self._fail(CodexUnavailableError("Codex app-server stopped"))
