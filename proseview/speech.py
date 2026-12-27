"""Optional macOS ``say`` synthesis, isolated from the server and manuscript.

Paragraph WAVs live only in a temporary directory for the duration of a
request. Cancellation records the session before terminating its processes,
so a late prefetch request cannot restart a stopped reading session.
"""
from __future__ import annotations

from collections import OrderedDict
from io import BytesIO
import os
import platform
from pathlib import Path
import queue
import re
import subprocess
import sys
import tempfile
import threading
import time
import wave

MAX_TEXT = 4000
MAX_AUDIO = 16 * 1024 * 1024
SYNTHESIS_TIMEOUT = 20
KOKORO_TIMEOUT = 60
# Stop lets Kokoro finish the paragraph it is on, so the warm model survives;
# only a paragraph still running this long after Stop restarts the worker.
KOKORO_CANCEL_GRACE = 10
# Per engine, so queued Kokoro paragraphs never crowd out a quick `say`.
MAX_PENDING = 4


class SpeechError(RuntimeError):
    def __init__(self, message: str, status: int = 503):
        super().__init__(message)
        self.status = status


def find_say() -> str | None:
    # Never search PATH or invoke a Mac command on Windows/Linux.
    path = "/usr/bin/say"
    return path if sys.platform == "darwin" and os.access(path, os.X_OK) else None


def find_kokoro() -> tuple[str, Path] | None:
    """Find an existing MLX installation and model; never install or download."""
    if sys.platform != "darwin" or platform.machine().lower() != "arm64":
        return None
    # The fallback is the usual local install; PROSEVIEW_KOKORO_PYTHON overrides
    # it. Capabilities are cached per run on purpose: Settings > Restart rescans.
    python = Path(os.environ.get("PROSEVIEW_KOKORO_PYTHON") or
                  Path.home() / "github/kokoro-tts/.venv/bin/python").expanduser()
    if not python.is_file() or not os.access(python, os.X_OK):
        return None
    configured = os.environ.get("PROSEVIEW_KOKORO_MODEL")
    cache = Path(os.environ.get("HF_HUB_CACHE") or
                 Path(os.environ.get("HF_HOME") or Path.home() / ".cache/huggingface") / "hub")
    candidates = ([Path(configured).expanduser()] if configured else
                  sorted((cache / "models--mlx-community--Kokoro-82M-bf16/snapshots").glob("*"), reverse=True))
    for model in candidates:
        if (model / "config.json").is_file() and any(model.glob("*.safetensors")) and (model / "voices").is_dir():
            return str(python), model.resolve()
    return None


class SpeechService:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._voices_lock = threading.Lock()
        self._voices: list[dict[str, str]] | None = None
        self._active: dict[str, set[subprocess.Popen]] = {}
        self._pending = {"say": 0, "kokoro": 0}
        self._canceled: OrderedDict[str, float] = OrderedDict()
        self._closed = False
        self._kokoro_config: tuple[str, Path] | None = None
        self._kokoro_capabilities: dict | None = None
        self._kokoro_lock = threading.Lock()
        self._kokoro_process: subprocess.Popen | None = None
        self._kokoro_output: queue.Queue = queue.Queue()
        self._kokoro_session: str | None = None  # whose paragraph the worker is on

    def _say_capabilities(self) -> dict:
        executable = find_say()
        if not executable:
            return {"available": False, "voices": []}
        with self._voices_lock:
            if self._voices is None:
                try:
                    result = subprocess.run([executable, "-v", "?"], capture_output=True,
                                            text=True, encoding="utf-8", timeout=3, check=True)
                    self._voices = []
                    for line in result.stdout.splitlines():
                        match = re.match(r"^(.*?)\s+([a-z]{2,3}[_-][\w-]+)\s+#", line)
                        if match:
                            name, language = match.groups()
                            self._voices.append({"id": name.strip(), "name": name.strip(),
                                                 "lang": language.replace("_", "-")})
                except (OSError, subprocess.SubprocessError, UnicodeError):
                    return {"available": False, "voices": []}
            return {"available": True, "voices": list(self._voices)}

    def _kokoro_info(self) -> dict:
        with self._voices_lock:
            if self._kokoro_capabilities is not None:
                return self._kokoro_capabilities
            config = find_kokoro()
            available = False
            if config:
                try:
                    probe = subprocess.run([config[0], "-c",
                        "from importlib.util import find_spec; import sys; "
                        "sys.exit(not all(find_spec(n) for n in "
                        "('mlx_audio', 'misaki', 'en_core_web_sm', 'numpy')))"],
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=3)
                    available = probe.returncode == 0
                except (OSError, subprocess.SubprocessError):
                    pass
            voices = []
            if available and config:
                self._kokoro_config = config
                for file in sorted((config[1] / "voices").glob("*.safetensors")):
                    if re.fullmatch(r"[ab][fm]_[a-z]+", file.stem):
                        voices.append({"id": file.stem, "name": file.stem.split("_", 1)[1].title(),
                                       "lang": "en-GB" if file.stem.startswith("b") else "en-US"})
            self._kokoro_capabilities = {"available": bool(voices), "voices": voices}
            return self._kokoro_capabilities

    def capabilities(self, *, kokoro: bool = True) -> dict:
        """The voices on offer; ``kokoro=False`` leaves the neural voice out unprobed."""
        kokoro_info = self._kokoro_info() if kokoro else {"available": False, "voices": []}
        return {"ok": True, "engines": {"say": self._say_capabilities(), "kokoro": kokoro_info}}

    @staticmethod
    def _session(value: object) -> str:
        if not isinstance(value, str) or not re.fullmatch(r"[a-zA-Z0-9-]{16,80}", value):
            raise SpeechError("Invalid reading session.", 400)
        return value

    def cancel(self, session: object) -> None:
        key = self._session(session)
        with self._lock:
            self._canceled[key] = time.monotonic()
            self._canceled.move_to_end(key)
            while len(self._canceled) > 256:
                self._canceled.popitem(last=False)
            processes = list(self._active.get(key, ()))
        for process in processes:
            self._terminate(process)

    @staticmethod
    def _terminate(process: subprocess.Popen) -> None:
        try:
            process.terminate()
            process.wait(timeout=0.5)
        except subprocess.TimeoutExpired:
            try:
                process.kill()
                process.wait(timeout=1)
            except (OSError, subprocess.SubprocessError):
                pass
        except OSError:
            pass  # Already finished or canceled by another request.

    def synthesize(self, session: object, text: object, voice: object = "", rate: object = 1,
                   engine: object = "say") -> tuple[bytes, int]:
        key = self._session(session)
        if not isinstance(text, str) or not text.strip() or len(text) > MAX_TEXT or "\x00" in text:
            raise SpeechError(f"Read between 1 and {MAX_TEXT} characters at a time.", 400)
        try:
            encoded_text = text.encode("utf-8")
        except UnicodeError as exc:
            raise SpeechError("Reading text must contain valid Unicode.", 400) from exc
        if not isinstance(rate, (float, int)) or isinstance(rate, bool) or not 0.5 <= rate <= 2:
            raise SpeechError("Reading speed must be between 0.5 and 2.", 400)
        if not isinstance(voice, str):
            raise SpeechError("Invalid reading voice.", 400)
        if engine not in ("say", "kokoro"):
            raise SpeechError("Unknown speech engine.", 400)
        capabilities = self._say_capabilities() if engine == "say" else self._kokoro_info()
        if not capabilities["available"]:
            raise SpeechError("This speech engine is unavailable. Use browser speech.")
        if voice and voice not in {v["id"] for v in capabilities["voices"]}:
            raise SpeechError("That voice is unavailable. Choose another voice.", 400)
        with self._lock:
            now = time.monotonic()
            while self._canceled and now - next(iter(self._canceled.values())) > 120:
                self._canceled.popitem(last=False)
            if self._closed or key in self._canceled:
                raise SpeechError("Reading canceled.", 409)
            # Bound concurrent work across tabs, including processes starting up.
            if self._pending[engine] >= MAX_PENDING:
                raise SpeechError("Speech generation is busy. Use browser speech.", 429)
            self._pending[engine] += 1
        process = None
        started = time.perf_counter()
        try:
            with tempfile.TemporaryDirectory(prefix="proseview-speech-") as folder:
                output = Path(folder) / "paragraph.wav"
                if engine == "kokoro":
                    self._synthesize_kokoro(key, text, voice or "af_heart", rate, output)
                else:
                    executable = find_say()
                    if not executable:
                        raise SpeechError("macOS speech is unavailable. Use browser speech.")
                    # A blank voice at 1x must leave speech selection and rate
                    # to `say`, just like a bare Terminal invocation. Keep the
                    # voice's native sample rate while encoding browser-safe PCM.
                    command = [executable, "-o", str(output),
                               "--file-format=WAVE", "--data-format=LEI16"]
                    if rate != 1:
                        command.extend(["-r", str(round(175 * rate))])
                    if voice:
                        command.extend(["-v", voice])
                    with self._lock:
                        if self._closed or key in self._canceled:
                            raise SpeechError("Reading canceled.", 409)
                        process = subprocess.Popen(command, stdin=subprocess.PIPE,
                                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                        self._active.setdefault(key, set()).add(process)
                    try:
                        # No shell or command-line prose: punctuation stays plain input.
                        process.communicate(encoded_text, timeout=SYNTHESIS_TIMEOUT)
                    except subprocess.TimeoutExpired as exc:
                        self._terminate(process)
                        process.communicate()
                        raise SpeechError("Speech generation took too long. Use browser speech.", 504) from exc
                with self._lock:
                    if self._closed or key in self._canceled:
                        raise SpeechError("Reading canceled.", 409)
                if process is not None and process.returncode != 0:
                    raise SpeechError("Speech generation failed. Use browser speech.")
                if not output.is_file() or not 44 < output.stat().st_size <= MAX_AUDIO:
                    raise SpeechError("The speech engine returned no usable audio. Use browser speech.")
                audio = output.read_bytes()
                try:
                    with wave.open(BytesIO(audio)) as wav:
                        if wav.getnframes() < 1 or wav.getcomptype() != "NONE":
                            raise wave.Error("empty audio")
                except (wave.Error, EOFError) as exc:
                    raise SpeechError("The speech engine returned invalid audio. Use browser speech.") from exc
                return audio, round((time.perf_counter() - started) * 1000)
        except OSError as exc:
            raise SpeechError("Speech generation could not start. Use browser speech.") from exc
        finally:
            with self._lock:
                self._pending[engine] -= 1
                processes = self._active.get(key)
                if processes is not None:
                    processes.discard(process)
                    if not processes:
                        del self._active[key]

    def _synthesize_kokoro(self, key: str, text: str, voice: str, rate: float, output: Path) -> None:
        import json
        with self._kokoro_lock:
            with self._lock:
                if self._closed or key in self._canceled:
                    raise SpeechError("Reading canceled.", 409)
                process = self._kokoro_process
                if process is None or process.poll() is not None:
                    assert self._kokoro_config is not None
                    python, model = self._kokoro_config
                    environment = dict(os.environ, HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1")
                    process = subprocess.Popen(
                        [python, "-u", str(Path(__file__).with_name("kokoro_worker.py")), str(model)],
                        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                        text=True, encoding="utf-8", env=environment,
                    )
                    self._kokoro_process = process
                    messages: queue.Queue = queue.Queue()
                    self._kokoro_output = messages

                    def read_messages(worker=process, destination=messages):
                        try:
                            for line in worker.stdout:
                                destination.put(line)
                        finally:
                            destination.put(None)

                    threading.Thread(target=read_messages, daemon=True).start()
                # The worker is shared and warm, so it is not one of this
                # session's processes: Stop must not kill it (see below).
                self._kokoro_session = key
            try:
                process.stdin.write(json.dumps({"text": text, "voice": voice, "rate": rate,
                                                "output": str(output)}) + "\n")
                process.stdin.flush()
                deadline = time.monotonic() + KOKORO_TIMEOUT
                while True:
                    try:
                        line = self._kokoro_output.get(timeout=0.1)
                        break
                    except queue.Empty:
                        now = time.monotonic()
                        with self._lock:
                            canceled_at = self._canceled.get(key)
                            closed = self._closed
                        if closed:
                            raise SpeechError("Reading canceled.", 409)
                        if canceled_at is not None and now - canceled_at > KOKORO_CANCEL_GRACE:
                            self._terminate(process)
                            raise SpeechError("Reading canceled.", 409)
                        if now > deadline:
                            raise queue.Empty
                if line is None:
                    # The worker quit. It may not have been reaped yet (on
                    # Windows its pipe closes first), so forget it here, or
                    # the next reading would write to a dead pipe.
                    self._terminate(process)
                    with self._lock:
                        if self._kokoro_process is process:
                            self._kokoro_process = None
                    raise SpeechError("Kokoro could not create this audio. Use browser speech.")
                if not json.loads(line).get("ok"):
                    raise SpeechError("Kokoro could not create this audio. Use browser speech.")
            except (OSError, ValueError, queue.Empty) as exc:
                self._terminate(process)
                raise SpeechError("Kokoro stopped or took too long. Use browser speech.") from exc
            finally:
                with self._lock:
                    self._kokoro_session = None

    def close(self) -> None:
        with self._lock:
            self._closed = True
            processes = {process for group in self._active.values() for process in group}
            if self._kokoro_process is not None:
                processes.add(self._kokoro_process)
        for process in processes:
            self._terminate(process)
