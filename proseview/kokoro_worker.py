"""Run only in an existing Kokoro MLX environment, never in Proseview's server.

One JSON request/response per line. Keep the model warm between paragraphs.
All optional imports and synthesis output stay off the protocol's stdout.
"""
from contextlib import redirect_stdout
import json
from pathlib import Path
import sys
import types
import wave


def main() -> None:
    protocol = sys.stdout
    model = None
    for line in sys.stdin:
        try:
            request = json.loads(line)
            with redirect_stdout(sys.stderr):
                if model is None:
                    # Some bundled espeak fallbacks crash on macOS. English
                    # Kokoro works without that optional native fallback.
                    stub = types.ModuleType("misaki.espeak")

                    class EspeakFallback:
                        def __init__(self, *args, **kwargs):
                            raise RuntimeError("espeak fallback is disabled")

                    stub.EspeakFallback = EspeakFallback
                    sys.modules["misaki.espeak"] = stub
                    import spacy
                    if not spacy.util.is_package("en_core_web_sm"):
                        raise RuntimeError("The local English language model is missing")
                    # The worker is offline: never let an optional G2P resource
                    # trigger a package download from inside a reading request.
                    def no_download(*args, **kwargs):
                        raise RuntimeError("Install Kokoro's language resources separately")
                    # `import spacy` already loads spacy.cli (spaCy imports
                    # spacy.cli.info at package import), so this attribute exists.
                    spacy.cli.download = no_download
                    import numpy as np
                    from mlx_audio.tts.utils import load_model
                    model = load_model(Path(sys.argv[1]))
                voice = request["voice"]
                chunks = [np.asarray(result.audio).reshape(-1) for result in model.generate(
                    text=request["text"], voice=voice, speed=request["rate"],
                    lang_code="b" if voice.startswith("b") else "a",
                )]
                if not chunks:
                    raise RuntimeError("No audio generated")
                audio = np.clip(np.concatenate(chunks), -1, 1)
                pcm = (audio * 32767).astype("<i2").tobytes()
                with wave.open(request["output"], "wb") as output:
                    output.setnchannels(1)
                    output.setsampwidth(2)
                    output.setframerate(model.sample_rate)
                    output.writeframes(pcm)
            response = {"ok": True}
        except Exception:
            response = {"ok": False}
        protocol.write(json.dumps(response) + "\n")
        protocol.flush()


if __name__ == "__main__":
    main()
