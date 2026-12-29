"""No-AI mode: one app-wide switch that turns every AI feature off.

The switch lives in the per-user state folder next to the privacy settings,
never in a book, so nothing a repository carries can turn AI back on. It is
read on every request, so flipping it needs no restart.

With AI off the server refuses every route listed here before any agent code
runs, and the page leaves the AI parts out. Saved AI results (chats, beat
maps, links, arcs) stay on disk untouched.
"""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from .discuss import _state_path

AI_OFF_ERROR = "AI is off"

#: Every route under these prefixes asks an agent or shows what one made.
AI_ROUTE_PREFIXES: tuple[str, ...] = (
    "/api/discuss",
    "/ai",
    "/api/setup-links",
    "/api/arcs",
    "/api/scene/beatmap",
    "/api/scene/image",
)

#: Single AI routes whose neighbours are not AI.
AI_ROUTES: frozenset[str] = frozenset({
    "/api/git/smart-plan",
    "/api/reentry/generate",
    "/api/reading-room/craft-example",
})


def settings_path() -> Path:
    return _state_path().with_name("app-settings.json")


def _read() -> dict[str, Any]:
    try:
        data = json.loads(settings_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def ai_enabled() -> bool:
    """True unless the writer has switched AI off on this computer."""
    return _read().get("ai", True) is not False


def set_ai_enabled(enabled: bool) -> Path:
    """Save the switch in the user folder, never in the book."""
    if not isinstance(enabled, bool):
        raise ValueError("ai must be true or false")
    data = _read()
    data["ai"] = enabled
    path = settings_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".app-settings-", suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(data, handle, indent=2)
            handle.write("\n")
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    return path


def is_ai_route(path: str) -> bool:
    """Whether *path* (with or without a query) belongs to an AI feature."""
    clean = urlparse(path).path.rstrip("/") or "/"
    if clean in AI_ROUTES:
        return True
    return any(clean == prefix or clean.startswith(prefix + "/") for prefix in AI_ROUTE_PREFIXES)
