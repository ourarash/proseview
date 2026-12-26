"""AGENTS.md: no window.confirm()/alert()/prompt() in the page's own scripts."""

from __future__ import annotations

import re
from pathlib import Path

ASSETS = Path(__file__).resolve().parents[1] / "proseview" / "templates" / "assets"
NATIVE = re.compile(r"(?<![\w.$])(?:window\.)?(?:alert|confirm|prompt)\s*\(")


def test_scripts_use_inline_confirms_and_toasts_not_native_dialogs():
    found = []
    for path in sorted([*ASSETS.glob("js/*.js"), *ASSETS.glob("lazy/*.js")]):
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            code = line.split("//", 1)[0]
            if NATIVE.search(code):
                found.append(f"{path.relative_to(ASSETS)}:{number}: {line.strip()}")
    assert found == []
