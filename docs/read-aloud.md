# Read aloud

Choose **Settings → Appearance → Read aloud**, or open a scene and use
**Aa → Read aloud**, to select an engine and voice, change the speed, or play
a short sample. Both locations share the same saved choices. The speaker button starts, pauses, and resumes reading;
Escape stops it too. In scene reading mode, click a paragraph, then press **R**
to read from that paragraph through the rest of the scene. A soft highlight
stays while the mouse is held down, then fades on release. Scrolling keeps your chosen starting
point; clicking another paragraph moves it and stops current playback.
Press **R** again to pause, then **R** to resume where you left off. The speaker
button does the same. **Escape** stops playback and clears the paused position;
the next start uses your chosen paragraph again.

A selection reads only the selected prose. While editing, the speaker button
starts at the caret's sentence. With no paragraph chosen, reading falls back
to the paragraph on screen. Editorial annotations, pictures, and code are skipped.

Browser speech is the default on every platform. On Windows and Linux it
continues to work without any native speech tools. Static exports also use
browser speech. Native options appear only when the Proseview server finds
an existing installation; unavailable saved choices fall back to the browser.
Engine and voice choices are remembered separately in this browser.

## macOS (`say`)

On a Mac, **Engine → macOS (say)** uses `/usr/bin/say` and its installed voices
to generate paragraph WAVs. Playback happens in the browser, including when
the reader is on another device. It does not play through the server Mac's
speakers.

To use the implicit defaults of a bare `say "text"` command, choose
**Engine → macOS (say)**, **Voice → System default**, and **Speed → 1.0×**.
Proseview then omits both the voice and speaking-rate flags and preserves
the voice's native sample rate. It still encodes WAV audio for the browser,
and splits reading into paragraphs. Selecting a named voice explicitly
overrides the default. Other speed settings request `175 × speed` words per
minute.

The paragraph being read is highlighted. Very long paragraphs are split into
smaller passages, and the next passage is prepared while the current one
plays. Stop, Escape, changing native speech settings, and leaving the scene
cancel playback and pending generation. Temporary audio is removed after
each response; the browser releases it after playback or cancellation.

## Kokoro MLX (optional)

On Apple Silicon, **Kokoro (local)** can reuse an existing `mlx-audio`
environment and a fully downloaded Kokoro model. Proseview installs no
packages or models, and the worker runs offline. The initial adapter supports
the locally available American and British English voices.

By default, Proseview looks for the interpreter at
`~/github/kokoro-tts/.venv/bin/python` and a downloaded
`mlx-community/Kokoro-82M-bf16` snapshot in the Hugging Face cache. To use
another installation, set these environment variables before starting
Proseview:

```bash
export PROSEVIEW_KOKORO_PYTHON="/absolute/path/to/kokoro/.venv/bin/python"
export PROSEVIEW_KOKORO_MODEL="/absolute/path/to/local/model/snapshot"
proseview --root /path/to/book
```

The environment needs `mlx-audio`, `misaki`, `numpy`, and the installed
`en_core_web_sm` spaCy model. A model snapshot needs its configuration,
weights, and local voice files. The normal Hugging Face cache environment
variables are respected. No Python or model path is saved in manuscript
configuration.

Restart Proseview after changing these environment variables or installing
the optional environment, model, or new system voices.

The first playback loads the model in a separate worker process; subsequent
paragraphs reuse it. The espeak fallback is disabled because the bundled
library can crash on macOS; unusual names may be skipped, as in the existing
Kokoro wrapper. A worker failure cannot terminate the Proseview server.
Canceling an in-progress Kokoro synthesis terminates that worker, so the next
Kokoro playback may need to load the model again. The idle worker exits when
Proseview closes.

## Failure recovery

If local synthesis or audio playback fails, Proseview cancels the session,
releases its audio, and continues with browser speech from the current
paragraph (or replays the sample). The engine picker shows Browser. Select
the local engine again to retry. If browser speech is also unavailable,
playback stops with a message; prose and edits are unaffected.

Synthesis has timeouts and a shared concurrency limit. A late audio response
cannot restart canceled playback. Audio is served with `Cache-Control:
no-store`; synthesis and cancellation use Proseview's authenticated requests.

## Checking an installed engine

The opt-in tests create real audio and measure generation and browser startup
latency without playing through the Mac's speakers:

```bash
PROSEVIEW_TEST_NATIVE_SPEECH=1 python -m pytest tests/test_speech.py -q -s
PROSEVIEW_TEST_NATIVE_SPEECH=1 python -m pytest tests/e2e/test_native_speech_e2e.py -m e2e_browser -q -s
```

The end-to-end harness uses a temporary home directory. Set the two Kokoro
environment variables above to exercise the existing installation in that
harness. Other tests cover missing engines, process exits, timeouts,
cancellation, stale responses, playback failures, and Windows fallback with
deterministic stubs.
