"""Which book plain ``proseview`` opens, and how a new one starts.

A writer who installed Proseview with the one-line installer should never have
to type a path: the last book they opened is remembered, ``proseview open``
shows the system's folder picker, and ``proseview new`` starts a book with its
first scene.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

#: The scene a new book starts with: enough to show where writing happens and
#: how the rest of the book grows.
FIRST_SCENE = """\
---
title: First scene
status: drafting
---

This is the first scene of your book—start typing right here, or select everything and replace it with your opening line. Press **Cmd/Ctrl+S** to save (and **E** anytime to switch between reading and writing).

A few things you can try right away:

- **Add scenes and chapters** with **+** in the Files sidebar on the left (`manuscript/ch01/` is a chapter, and each Markdown file inside it is a scene).
- **Check your prose locally** with the **Analysis** side panel (top-right) for repetition, filter verbs, passive voice, and sentence rhythm.
- **Export anytime** from the **…** menu to EPUB or Word (`.docx`), or keep your full Markdown folder as plain files on your computer.
"""


def default_new_book() -> Path:
    return Path.home() / "Documents" / "Proseview" / "MyNovel"


def _books_file() -> Path:
    from .discuss import _state_path

    return _state_path().with_name("books.json")


def last_book() -> Path | None:
    """The book opened most recently, if it still exists."""
    try:
        data = json.loads(_books_file().read_text(encoding="utf-8"))
        path = Path(data["last"]).expanduser()
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return path if path.is_dir() else None


def remember_book(path: Path) -> None:
    target = _books_file()
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps({"last": str(path.resolve())}) + "\n", encoding="utf-8")
    except OSError:
        pass  # Remembering is a convenience; the book still opens.


def looks_like_book(path: Path) -> bool:
    return (path / ".proseview.yaml").is_file() or (path / "manuscript").is_dir() or (path / ".obsidian").is_dir()


def obsidian_vaults() -> list[Path]:
    if sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    elif os.name == "nt":
        base = Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming")
    else:
        base = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    try:
        registry = json.loads((base / "obsidian" / "obsidian.json").read_text(encoding="utf-8-sig"))
        records = registry.get("vaults", {})
    except (OSError, ValueError, AttributeError):
        return []
    if not isinstance(records, dict):
        return []
    paths = set()
    for record in records.values():
        if not isinstance(record, dict) or not isinstance(record.get("path"), str):
            continue
        path = Path(record["path"]).expanduser()
        if path.is_absolute() and path.is_dir():
            paths.add(path.resolve())
    return sorted(paths, key=lambda path: (path.name.casefold(), str(path)))


def available_books() -> list[Path]:
    recent = last_book()
    return list(dict.fromkeys(([recent] if recent is not None else []) + obsidian_vaults()))


def select_book(value: str) -> Path | None:
    if not value:
        return choose_folder()
    root = Path(value).resolve()
    if root not in available_books():
        raise ValueError("Choose a listed vault or use Open folder.")
    return root


def choose_book_in_browser(port: int) -> tuple[Path, int] | None:
    """Open the first-run chooser without starting a server against a default directory."""
    from html import escape
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    from secrets import token_urlsafe
    import threading
    from urllib.parse import parse_qs
    import webbrowser

    token = token_urlsafe()
    result: list[Path] = []

    class Picker(BaseHTTPRequestHandler):
        def render(self, message: str = "", status: int = 200) -> None:
            actions = "".join(
                f'<button name="path" value="{escape(str(path), quote=True)}">{escape(path.name)}</button>'
                for path in available_books()
            )
            html = f"""<!doctype html><html lang="en"><meta charset="utf-8">
              <meta name="viewport" content="width=device-width">
              <title>Open a book · Proseview</title>
              <style>body{{font:1rem system-ui;max-width:36rem;margin:8vh auto;padding:0 1.5rem;
              color-scheme:light dark}} form{{display:grid;gap:.75rem}} button{{font:inherit;padding:.55rem}}</style>
              <h1>Open a book</h1><p role="status">{escape(message)}</p>
              <form method="post"><input type="hidden" name="token" value="{token}">
              {"<h2>Your Obsidian vaults</h2>" if actions else ""}{actions}
              <button name="path" value="">Open folder…</button></form></html>"""
            data = html.encode()
            self.send_response(status)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            if self.headers.get("Host") not in {f"localhost:{local_port}", f"127.0.0.1:{local_port}"}:
                self.send_error(403)
                return
            self.render()

        def do_POST(self):
            try:
                length = int(self.headers.get("Content-Length", 0))
                if self.headers.get("Host") not in {f"localhost:{local_port}", f"127.0.0.1:{local_port}"} or not 0 < length <= 8192:
                    self.send_error(403)
                    return
                form = parse_qs(self.rfile.read(length).decode(), keep_blank_values=True)
                if form.get("token") != [token]:
                    self.send_error(403)
                    return
                selected = select_book(form.get("path", [""])[0])
            except (ValueError, OSError) as exc:
                self.render(str(exc), 400)
                return
            if selected is None:
                self.render("Choose a vault or open a folder.")
                return
            result.append(selected)
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(b'<!doctype html><title>Opening Proseview</title><p>Opening the book...</p><script>setTimeout(function retry(){fetch("/").then(function(r){return r.text()}).then(function(t){if(t.includes("proseview-data"))location.replace("/");else setTimeout(retry,400)}).catch(function(){setTimeout(retry,400)})},500)</script>')
            threading.Thread(target=server.shutdown, daemon=True).start()

    import errno

    try:
        picker = ThreadingHTTPServer(("localhost", port), Picker)
    except OSError as exc:
        if exc.errno != errno.EADDRINUSE:
            raise
        picker = ThreadingHTTPServer(("localhost", 0), Picker)
    with picker as server:
        local_port = server.server_address[1]
        url = f"http://localhost:{local_port}/"
        print(f"Choose a book at {url}", flush=True)
        webbrowser.open(url)
        server.serve_forever()
    if result:
        remember_book(result[0])
        return result[0], local_port
    return None


def seed_book(root: Path) -> bool:
    """Give an empty or missing folder its first chapter and scene.

    Returns False, writing nothing, when the folder already has files: those
    are the writer's, and a new book never lands on top of them.
    """
    if root.is_dir() and any(root.iterdir()):
        return False
    scene = root / "manuscript" / "ch01" / "01-first-scene.md"
    scene.parent.mkdir(parents=True, exist_ok=True)
    scene.write_text(FIRST_SCENE, encoding="utf-8")
    return True


def default_root(cwd: Path | None = None) -> Path | None:
    """The book plain ``proseview`` opens, or None to ask.

    A book in the current folder wins, so running Proseview inside one works
    as it always has. Otherwise the remembered book; with none, the current
    folder as before, except a home folder, which is never a book.
    """
    cwd = (cwd or Path.cwd()).resolve()
    if looks_like_book(cwd):
        return cwd
    remembered = last_book()
    if remembered is not None:
        return remembered
    if cwd == Path.home().resolve():
        return None
    return cwd


def choose_folder(prompt: str = "Choose your book's folder") -> Path | None:
    """Show the system's folder picker. None if cancelled or unavailable."""
    if sys.platform == "darwin":
        script = f'POSIX path of (choose folder with prompt {json.dumps(prompt)})'
        command = ["osascript", "-e", script]
    elif os.name == "nt":
        script = (
            "Add-Type -AssemblyName System.Windows.Forms;"
            "$d = New-Object System.Windows.Forms.FolderBrowserDialog;"
            f"$d.Description = {json.dumps(prompt)};"
            "if ($d.ShowDialog() -eq 'OK') { $d.SelectedPath }"
        )
        command = ["powershell", "-NoProfile", "-STA", "-Command", script]
    elif shutil.which("zenity"):
        command = ["zenity", "--file-selection", "--directory", f"--title={prompt}"]
    elif shutil.which("kdialog"):
        command = ["kdialog", "--getexistingdirectory", str(Path.home()), "--title", prompt]
    else:
        return None
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=600)
    except (OSError, subprocess.SubprocessError):
        return None
    chosen = result.stdout.strip()
    if result.returncode != 0 or not chosen:
        return None
    path = Path(chosen).expanduser()
    return path if path.is_dir() else None
