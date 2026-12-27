"""Build the website: the landing page, and Proseview in the browser at write/.

The Alice demo at demo/ is the same app on the sample book. It needs a static
copy of the book at demo/static/, written first by `proseview snapshot --demo`
(see .github/workflows/pages.yml): its ready-made exports answer Export, and
it opens in browsers that cannot run the app. Pyodide comes from its npm
package:

    npm install --prefix /tmp/pyodide pyodide@314.0.7
    python scripts/build_site.py --out _site --pyodide /tmp/pyodide/node_modules/pyodide

Everything the site loads is copied into it, so it depends on no CDN.
"""

from __future__ import annotations

import argparse
import html
import re
import shutil
import subprocess
import sys
import tempfile
import time
import tomllib
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SITE = REPO / "site"
PACKAGE = REPO / "proseview"
DEMO_BOOK = REPO / "fixtures" / "demo-book"
DEMO_TITLE = "Alice's Adventures in Wonderland · Proseview demo"
DEMO_DESCRIPTION = ("Try Proseview in your browser: a writing studio for Markdown novels. Read, search, plan, "
                    "edit and export Alice in Wonderland. Nothing to install.")

PYODIDE_FILES = ("pyodide.mjs", "pyodide.asm.mjs", "pyodide.asm.wasm", "python_stdlib.zip", "pyodide-lock.json")
#: Dependencies the browser cannot run: Typst makes PDFs and is a native binary.
NOT_IN_BROWSER = {"typst"}
#: README images, editorial art, and landing-page videos copied into the site.
LANDING_IMAGES = (
    "hero-bookplate.png", "hero-bookplate-dark.png", "ai-salon.png", "ai-salon-dark.png",
    "dashboard-card-dark.png", "dashboard-card-light.png",
    "write-a-scene.png", "write-a-scene-light.png",
    "plans-dark.png", "plans-light.png", "beat-diagram-dark.png", "beat-diagram-light.png",
    "beat-setups-dark.png", "beat-setups-light.png", "ai-switch-dark.png", "ai-switch-light.png",
    "search-palette-dark.png", "search-palette-light.png",
    "highlights-final-dark.png", "highlights-final-light.png",
    "export-preview.png", "export-preview-light.png",
    "storylines.png", "storylines-light.png",
    "beat-map.png", "beat-map-light.png",
    "beat-map-strip-dark.png", "beat-map-strip-light.png",
    "scene-image-menu-dark.png", "scene-image-menu-light.png",
    "demo-room.webm", "demo-room-light.webm",
    "demo-review.webm", "demo-review-light.webm",
    "demo-agents.webm", "demo-agents-light.webm",
    "demo-illustration.webm", "demo-illustration-light.webm",
    "demo-phone.webm", "demo-phone-light.webm",
    "demo-reading-room.webm", "demo-reading-room-light.webm",
    "demo-room.mp4", "demo-room-light.mp4",
    "demo-review.mp4", "demo-review-light.mp4",
    "demo-agents.mp4", "demo-agents-light.mp4",
    "demo-illustration.mp4", "demo-illustration-light.mp4",
    "demo-phone.mp4", "demo-phone-light.mp4",
    "demo-reading-room.mp4", "demo-reading-room-light.mp4",
)


def _dependencies() -> list[str]:
    project = tomllib.loads((REPO / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    names = [re.split(r"[<>=!~ ;\[]", spec, maxsplit=1)[0] for spec in project["dependencies"]]
    return [spec for spec, name in zip(project["dependencies"], names) if name.lower() not in NOT_IN_BROWSER]


def _epub_fonts() -> set[str]:
    """Fonts an e-book embeds; the rest are for PDFs, which the browser cannot make."""
    fonts: set[str] = set()
    for style in (PACKAGE / "book_styles").glob("*/style.yaml"):
        for line in style.read_text(encoding="utf-8").splitlines():
            if line.startswith("epub_fonts:"):
                fonts.update(re.findall(r"[\w.-]+\.(?:ttf|otf)", line))
    return fonts


def _add_tree(archive: zipfile.ZipFile, folder: Path, prefix: str, skip) -> None:
    for path in sorted(folder.rglob("*")):
        relative = path.relative_to(folder)
        if path.is_file() and "__pycache__" not in relative.parts and not skip(relative):
            archive.write(path, f"{prefix}/{relative.as_posix()}" if prefix else relative.as_posix())


def build_app_zip(out: Path) -> None:
    """Proseview and its pure-Python dependencies, unpacked into /app by the worker."""
    fonts = _epub_fonts()

    def skip_package(relative: Path) -> bool:
        if relative.parts[:2] == ("templates", "vendor"):
            return True  # served as files next to the page
        return relative.parts[:2] == ("book_styles", "fonts") and relative.suffix in {".ttf", ".otf"} \
            and relative.name not in fonts

    def skip_dependency(relative: Path) -> bool:
        # Compiled speedups are for this machine, not the browser; each
        # package falls back to its pure-Python code without them.
        return relative.suffix in {".so", ".pyd"} or relative.parts[0].endswith(".dist-info") \
            or relative.parts[0] == "bin"

    with tempfile.TemporaryDirectory() as tmp:
        subprocess.run(
            [sys.executable, "-m", "pip", "install", "--quiet", "--no-compile", "--target", tmp, *_dependencies()],
            check=True,
        )
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
            _add_tree(archive, PACKAGE, "proseview", skip_package)
            _add_tree(archive, Path(tmp), "", skip_dependency)


def build_write(out: Path, pyodide: Path) -> None:
    out.mkdir(parents=True)
    for name in ("index.html", "worker.js", "sw.js", "frame.html"):
        shutil.copyfile(SITE / "write" / name, out / name)
    (out / "pyodide").mkdir()
    for name in PYODIDE_FILES:
        shutil.copyfile(pyodide / name, out / "pyodide" / name)
    # No PDFs in the browser, so no pdf.js either.
    shutil.copytree(PACKAGE / "templates" / "vendor", out / "vendor", ignore=shutil.ignore_patterns("pdfjs"))
    build_app_zip(out / "app.zip")


def _demo_book_files() -> list[Path]:
    """The sample book as the repository has it, with the agents' saved
    results in .proseview/: what git ignores, such as a local run's
    backups and conversations, stays out of the site."""
    try:
        listed = subprocess.run(["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard", "."], cwd=DEMO_BOOK, check=True,
                                capture_output=True).stdout.decode("utf-8").split("\0")
        return [DEMO_BOOK / name for name in listed if name and (DEMO_BOOK / name).is_file()]
    except (OSError, subprocess.CalledProcessError):
        return [path for path in sorted(DEMO_BOOK.rglob("*"))
                if path.is_file() and ".proseview" not in path.relative_to(DEMO_BOOK).parts]


def _committed_at(path: Path) -> float:
    try:
        stamp = subprocess.run(["git", "log", "-1", "--format=%ct", "--", path.name], cwd=path.parent,
                               check=True, capture_output=True, text=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        stamp = ""
    return float(stamp) if stamp else path.stat().st_mtime


FALLBACK_ONLY = ("<script>if (!/[?&]fallback\\b/.test(location.search))"
                 " location.replace('../' + location.hash);</script>")


def build_demo(out: Path, write: Path) -> None:
    """The Alice book on the app at *write*, around the static copy in out/static."""
    static = out / "static"
    if not (static / "index.html").is_file():
        raise SystemExit(f"{static} has no snapshot; write it first with `proseview snapshot --demo`")
    for child in out.iterdir():
        if child != static:
            shutil.rmtree(child) if child.is_dir() else child.unlink()
    # The static copy is for a browser the app could not start in (the page
    # sends it there with ?fallback). An old link or bookmark to it opens the
    # real demo instead.
    copy = (static / "index.html").read_text(encoding="utf-8")
    if FALLBACK_ONLY not in copy:
        copy = re.sub(r"<head([^>]*)>", lambda m: m.group(0) + FALLBACK_ONLY, copy, count=1)
        (static / "index.html").write_text(copy, encoding="utf-8")
    page = (SITE / "write" / "index.html").read_text(encoding="utf-8")
    page = page.replace('<meta name="proseview-book" content="write">', '<meta name="proseview-book" content="demo">', 1)
    page = re.sub(r"<title>.*?</title>", f"<title>{html.escape(DEMO_TITLE)}</title>", page, count=1)
    page = re.sub(r'<meta name="description" content="[^"]*">',
                  f'<meta name="description" content="{html.escape(DEMO_DESCRIPTION)}">', page, count=1)
    if "proseview-book\" content=\"demo" not in page:
        raise SystemExit("site/write/index.html has no proseview-book meta to mark the demo")
    # Link previews: the snapshot's tags, pointed one folder up.
    preview = re.findall(r'<meta (?:property="og:[^"]+"|name="twitter:[^"]+")[^>]*>',
                         (static / "index.html").read_text(encoding="utf-8"))
    page = page.replace("</head>", "".join(tag.replace("/demo/static/", "/demo/") for tag in preview) + "\n</head>", 1)
    (out / "index.html").write_text(page, encoding="utf-8")
    for name in ("worker.js", "sw.js", "frame.html"):
        shutil.copyfile(SITE / "write" / name, out / name)
    # The dashboard asks for vendor/ under its own address; pdf.js shows the
    # ready-made PDFs.
    shutil.copytree(PACKAGE / "templates" / "vendor", out / "vendor")
    if (static / "export").is_dir():
        shutil.copytree(static / "export", out / "export")
    for name in ("preview.png", "preview.jpg"):
        if (static / name).is_file():
            shutil.copyfile(static / name, out / name)
    with zipfile.ZipFile(out / "book.zip", "w", zipfile.ZIP_DEFLATED) as archive:
        for path in _demo_book_files():
            # Each file is dated by its last commit, not by the checkout, so
            # the Overview's "last wrote" and Recent changes read as a book's would.
            info = zipfile.ZipInfo(f"demo-book/{path.relative_to(DEMO_BOOK).as_posix()}",
                                   time.localtime(_committed_at(path))[:6])
            info.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(info, path.read_bytes())
    if not (write / "app.zip").is_file():
        raise SystemExit(f"{write} has no app.zip for the demo to run")


def build_landing(out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    for name in ("index.html", "landing.css", "install.sh"):
        shutil.copyfile(SITE / name, out / name)
    fonts_src = SITE / "fonts"
    if fonts_src.is_dir():
        shutil.copytree(fonts_src, out / "fonts", dirs_exist_ok=True)
    (out / "images").mkdir(exist_ok=True)
    for name in LANDING_IMAGES:
        shutil.copyfile(REPO / "docs" / "images" / name, out / "images" / name)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, required=True, help="Folder to write the site into.")
    parser.add_argument("--pyodide", type=Path, required=True, help="The unpacked pyodide npm package.")
    args = parser.parse_args(argv)
    missing = [name for name in PYODIDE_FILES if not (args.pyodide / name).is_file()]
    if missing:
        parser.error(f"{args.pyodide} is missing {', '.join(missing)}")
    if (args.out / "write").exists():
        shutil.rmtree(args.out / "write")
    build_landing(args.out)
    build_write(args.out / "write", args.pyodide)
    if (args.out / "demo" / "static").is_dir():
        build_demo(args.out / "demo", args.out / "write")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
