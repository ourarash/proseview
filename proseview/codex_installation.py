"""Cheap installation checks, including the binaries behind npm's launcher."""

from __future__ import annotations

import json
from pathlib import Path


InstallationSignature = tuple[tuple[str, str, int, int, int, int, int], ...]


def installation_signature(executable: str) -> InstallationSignature | None:
    """Notice replaced launchers, native binaries, helpers and package versions.

    npm's small JS launcher can stay identical while its native dependencies
    change. File identities and timestamps avoid reading large binaries or
    running another Codex process on every check. Missing optional paths are
    recorded too, so adding or removing a helper is observable.
    """
    launcher = Path(executable).absolute()
    try:
        resolved = launcher.resolve(strict=True)
        resolved.stat()
    except (OSError, RuntimeError):
        return None  # A package manager may be replacing the launcher.

    paths = {
        launcher, resolved,
        resolved.parent / "codex-code-mode-host",
        resolved.parent / "codex-code-mode-host.exe",
        resolved.parent / "codex-package.json",
    }
    # POSIX npm symlinks resolve to bin/codex.js. Windows npm launchers live
    # alongside node_modules instead; Homebrew/native binaries need no shim.
    roots = {
        resolved.parent.parent,
        launcher.parent / "node_modules" / "@openai" / "codex",
        launcher.parent.parent / "lib" / "node_modules" / "@openai" / "codex",
    }
    try:
        for root in roots:
            manifest = root / "package.json"
            try:
                package = json.loads(manifest.read_text(encoding="utf-8"))
            except (OSError, ValueError, UnicodeError):
                continue
            if not isinstance(package, dict) or package.get("name") != "@openai/codex":
                continue
            paths.add(manifest)
            vendors = [root / "vendor"]
            for dependency in (root / "node_modules" / "@openai").glob("codex-*"):
                paths.add(dependency / "package.json")
                vendors.append(dependency / "vendor")
            for vendor in vendors:
                for bin_dir in vendor.glob("*/bin"):
                    paths.update(bin_dir / name for name in (
                        "codex", "codex.exe", "codex-code-mode-host", "codex-code-mode-host.exe",
                    ))
    except OSError:
        return None

    signature = []
    for path in sorted(paths):
        try:
            target = path.resolve()
            stat = path.stat()
            stamp = (stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns)
        except (OSError, RuntimeError):
            target, stamp = path, (0, 0, 0, 0, 0)
        signature.append((str(path), str(target), *stamp))
    return tuple(signature)
