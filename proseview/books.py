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
from itertools import count
from pathlib import Path
from tempfile import TemporaryDirectory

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


SAMPLE_TITLE = "Alice's Adventures in Wonderland"
# Only copy the manuscript and its sample data. Live state and backups can
# also be present under .proseview in a development checkout.
_SAMPLE_FILES = (
    "README.md", ".proseview.yaml", "manuscript/*/*.md", "plans/*.md",
    "story-bible/characters/*.md", "skills/*/SKILL.md", "skills/*/agents/*.yaml",
    ".proseview/arcs.json", ".proseview/setup_links.json", ".proseview/beatmaps/*.json",
)


def sample_book_path() -> Path:
    return default_new_book().parent / "Samples" / SAMPLE_TITLE


def open_sample_book() -> Path:
    """Create one editable copy and reopen it without replacing the writer's edits."""
    target = sample_book_path()
    if (target / "manuscript").is_dir():
        return target.resolve()
    if target.exists() or target.is_symlink():
        raise FileExistsError(f"The sample location already has files. Open or move that folder first: {target}")

    source = Path(__file__).with_name("sample_book")
    if not source.is_dir():
        # Editable installs use the same source that goes into the wheel.
        source = Path(__file__).resolve().parent.parent / "fixtures" / "demo-book"
    if not (source / "manuscript").is_dir():
        raise FileNotFoundError("The Alice sample is missing from this Proseview installation.")

    target.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".alice-", dir=target.parent) as temporary:
        copy = Path(temporary) / "book"
        for pattern in _SAMPLE_FILES:
            for file in source.glob(pattern):
                destination = copy / file.relative_to(source)
                destination.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(file, destination)
        config = copy / ".proseview.yaml"
        with config.open("a", encoding="utf-8") as stream:
            stream.write("\nexport:\n  title: \"Alice's Adventures in Wonderland\"\n")
        try:
            copy.rename(target)
        except OSError:
            if not (target / "manuscript").is_dir():
                raise
    return target.resolve()


def start_new_book() -> Path:
    """Claim an unused book folder before seeding its first scene."""
    default = default_new_book()
    default.parent.mkdir(parents=True, exist_ok=True)
    for number in count(1):
        root = default if number == 1 else default.with_name(f"{default.name} {number}")
        try:
            root.mkdir()
        except FileExistsError:
            continue
        seed_book(root)
        return root.resolve()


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
    sample = sample_book_path()
    return list(dict.fromkeys(
        ([recent] if recent is not None and recent != sample else [])
        + [vault for vault in obsidian_vaults() if vault != sample]
    ))


def select_book(value: str) -> Path | None:
    if value == "sample":
        return open_sample_book()
    if value == "new":
        return start_new_book()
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
              <style>
              :root{{color-scheme:light dark}}
              body{{font:1rem/1.45 system-ui;max-width:36rem;margin:8vh auto;padding:0 1.5rem}}
              form{{display:grid;gap:.75rem}}
              button{{font:inherit;text-align:left;padding:.65rem .85rem;border-radius:.5rem;cursor:pointer;
                background:Canvas;color:CanvasText;border:1px solid color-mix(in srgb,CanvasText 22%,Canvas)}}
              button:focus-visible{{outline:2px solid AccentColor;outline-offset:2px}}
              .sample-choice{{background:AccentColor;color:AccentColorText;border-color:AccentColor;font-weight:600}}
              .sample-description{{margin:0 .85rem .4rem;font-size:.95rem}}
              </style>
              <h1>Open a book</h1><p role="status">{escape(message)}</p>
              <form method="post"><input type="hidden" name="token" value="{token}">
              <button name="path" value="sample" class="sample-choice" aria-describedby="sample-description" autofocus>Explore Alice</button>
              <p class="sample-description" id="sample-description">An editable copy of Alice’s Adventures in Wonderland, with 39 scenes across 12 chapters.</p>
              <button name="path" value="">Open my book…</button>
              <button name="path" value="new">Start a new book</button>
              {"<h2>Your Obsidian vaults</h2>" if actions else ""}{actions}</form></html>"""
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
                self.render("Choose a book to continue.")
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
