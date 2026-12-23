"""Images explicitly pasted into chat prompts, kept with the book's chat state."""
from __future__ import annotations

import base64
import binascii
from pathlib import Path
import re
import uuid

from .scene_image import detect_image_format

MAX_IMAGE_BYTES = 5 * 1024 * 1024
MAX_PROMPT_IMAGES = 8
IMAGE_URL_PREFIX = "/api/discuss/chat-images/"
_IMAGE_NAME = re.compile(r"[a-f0-9]{32}\.(?:png|jpg|webp|gif)\Z")
_IMAGE_REFERENCE = re.compile(re.escape(IMAGE_URL_PREFIX) + r"([a-f0-9]{32}\.(?:png|jpg|webp|gif))\b")


def _directory(root: Path) -> Path:
    root = root.resolve()
    directory = root / ".proseview" / "chat-images"
    if not directory.resolve().is_relative_to(root):
        raise ValueError("The chat image folder must stay inside this book.")
    return directory


def image_path(root: Path, name: str) -> Path:
    if not _IMAGE_NAME.fullmatch(name):
        raise ValueError("Invalid chat image.")
    path = _directory(root) / name
    if path.is_symlink() or not path.is_file():
        raise ValueError("This pasted image is missing; paste it again.")
    if path.stat().st_size > MAX_IMAGE_BYTES:
        raise ValueError("Images must be 5 MB or smaller.")
    return path


def store_image(root: Path, data: str, name: str = "Pasted image") -> dict[str, str]:
    if not isinstance(data, str) or len(data) > (MAX_IMAGE_BYTES * 4 // 3 + 8):
        raise ValueError("Images must be 5 MB or smaller.")
    try:
        raw = base64.b64decode(data, validate=True)
    except (ValueError, binascii.Error) as exc:
        raise ValueError("The image did not arrive intact; paste it again.") from exc
    if not raw or len(raw) > MAX_IMAGE_BYTES:
        raise ValueError("Images must be 5 MB or smaller.")
    detected = detect_image_format(raw)
    if detected is None:
        raise ValueError("Paste a PNG, JPEG, GIF, or WebP image.")
    extension, mime = detected
    filename = uuid.uuid4().hex + extension
    directory = _directory(root)
    directory.mkdir(parents=True, exist_ok=True)
    try:
        with (directory / ".gitignore").open("x", encoding="utf-8") as ignore:
            ignore.write("*\n")
    except FileExistsError:
        pass
    with (directory / filename).open("xb") as stream:
        stream.write(raw)
    return {"url": IMAGE_URL_PREFIX + filename, "name": str(name or "Pasted image")[:160], "mime_type": mime}


def prompt_image_inputs(root: Path, prompt: str, *, recent: bool = False) -> list[dict[str, str]]:
    names = list(dict.fromkeys(_IMAGE_REFERENCE.findall(prompt)))
    if len(names) > MAX_PROMPT_IMAGES:
        if not recent:
            raise ValueError("Attach up to 8 images per message.")
        names = names[-MAX_PROMPT_IMAGES:]
    return [{"type": "localImage", "path": str(image_path(root, name))} for name in names]


def image_content(path: str | Path) -> tuple[str, str]:
    """Read validated local image bytes for providers using inline content blocks."""
    path = Path(path)
    if path.stat().st_size > MAX_IMAGE_BYTES:
        raise ValueError("Images must be 5 MB or smaller.")
    raw = path.read_bytes()
    detected = detect_image_format(raw)
    if detected is None:
        raise ValueError("The pasted image is no longer a supported image file.")
    return detected[1], base64.b64encode(raw).decode("ascii")
