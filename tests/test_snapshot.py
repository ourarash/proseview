"""A snapshot is the dashboard as static files: readable anywhere, editable nowhere.

It is what the hosted demo is built from, and what a writer would hand to a
beta reader. Both put it on someone else's machine, so it has to work without
a server and must not carry paths from the machine that built it.
"""

from __future__ import annotations

import json
import re
import shutil
from pathlib import Path

import pytest

from proseview.cli import main
from proseview.config import Config
from proseview.generator import build_dashboard
from proseview.snapshot import SnapshotError, write_snapshot

REPO_ROOT = Path(__file__).resolve().parents[1]
FIXTURE = REPO_ROOT / "fixtures" / "demo-repo"


def _novel(tmp_path: Path) -> Path:
    root = tmp_path / "my-novel"
    shutil.copytree(FIXTURE, root)
    return root


def _spellings(path: Path) -> set[str]:
    """A path as raw text, in a JSON string, and in the JS literal wrapping one."""
    raw = str(path)
    in_json = json.dumps(raw)[1:-1]
    return {raw, path.as_posix(), in_json, in_json.replace("\\", "\\\\")}


def _published_text(out: Path) -> dict[str, str]:
    return {
        str(path.relative_to(out)): path.read_text(encoding="utf-8")
        for path in out.rglob("*")
        if path.is_file() and path.suffix in {".html", ".json"}
    }


def test_a_snapshot_is_a_page_its_data_and_the_editor_modules(tmp_path: Path):
    out = tmp_path / "site"
    write_snapshot(_novel(tmp_path), out)

    for name in ("index.html", "analysis.json", "scene-lexical.json", "vendor/chart.js",
                 "vendor/pm/prosemirror-model.js"):
        assert (out / name).is_file(), f"snapshot is missing {name}"
    html = (out / "index.html").read_text(encoding="utf-8")
    assert "window.PROSEVIEW_STATIC = true" in html
    # Hosted under a project path such as /proseview/, a root-absolute URL
    # would leave the host and find nothing.
    assert 'src="/vendor/' not in html
    assert "from '/vendor/" not in html
    # The live app fetches the beat map on first use; a snapshot has no
    # server to fetch it from, so it carries the script inline.
    assert "window.loadSceneBeatMap = loadSceneBeatMap" in html


def test_a_snapshot_publishes_no_path_from_the_machine_that_built_it(tmp_path: Path):
    root = _novel(tmp_path)
    out = tmp_path / "site"
    write_snapshot(root, out)

    for name, text in _published_text(out).items():
        for spelling in _spellings(tmp_path) | _spellings(Path.home()):
            assert spelling not in text, f"{name} names a folder on the build machine: {spelling}"
    # The repository keeps its own name, so links between files still agree.
    # Separators stay native: Windows paths keep their backslashes.
    assert re.search(r"/my-novel(?:/|\\+)manuscript", (out / "index.html").read_text(encoding="utf-8"))


def test_a_snapshot_answers_the_lexical_read_for_every_scene(tmp_path: Path):
    root = _novel(tmp_path)
    out = tmp_path / "site"
    write_snapshot(root, out)

    cfg = Config.load(root)
    scenes = sorted(
        path.relative_to(root / cfg.manuscript_subdir).as_posix()
        for path in (root / cfg.manuscript_subdir).rglob("*.md")
    )
    lexical = json.loads((out / "scene-lexical.json").read_text(encoding="utf-8"))
    assert sorted(lexical) == scenes
    for row in lexical.values():
        assert row["ok"] is True
        assert set(row) == {"ok", "mattr", "mtld"}


def test_rebuilding_a_snapshot_replaces_the_previous_one(tmp_path: Path):
    root = _novel(tmp_path)
    out = tmp_path / "site"
    write_snapshot(root, out)
    (out / "stale.html").write_text("left over", encoding="utf-8")
    write_snapshot(root, out)
    assert not (out / "stale.html").exists()
    assert (out / "index.html").is_file()


def test_a_folder_that_is_not_a_snapshot_is_never_cleared(tmp_path: Path):
    """--out names a folder that gets emptied; it must be one this made."""
    root = _novel(tmp_path)
    out = tmp_path / "documents"
    out.mkdir()
    (out / "chapter-notes.md").write_text("keep me", encoding="utf-8")
    with pytest.raises(SnapshotError, match="not a Proseview snapshot"):
        write_snapshot(root, out)
    assert (out / "chapter-notes.md").read_text(encoding="utf-8") == "keep me"
    with pytest.raises(SnapshotError, match="inside the repository"):
        write_snapshot(root, root)


def test_a_plain_snapshot_offers_no_editing_and_a_demo_one_does(tmp_path: Path):
    """A copy for readers stays read-only; the hosted demo lets visitors edit.

    The demo's saves never leave the visitor's tab, so it can show edit mode
    without anywhere to write to.
    """
    root = _novel(tmp_path)
    write_snapshot(root, tmp_path / "readers")
    write_snapshot(root, tmp_path / "demo", demo=True)

    readers = (tmp_path / "readers" / "index.html").read_text(encoding="utf-8")
    demo = (tmp_path / "demo" / "index.html").read_text(encoding="utf-8")
    assert 'data-static-snapshot="read-only"' in readers
    assert "window.PROSEVIEW_STATIC_EDITS = false" in readers
    assert 'data-static-snapshot="demo"' in demo
    assert "window.PROSEVIEW_STATIC_EDITS = true" in demo


def test_a_snapshot_leaves_out_the_recent_changes_card(tmp_path: Path):
    """What the author touched this week is not something a reader of a
    published copy acts on; the author's own dashboard lists it."""
    root = _novel(tmp_path)
    # The card lists the week's edits, and the copied fixture keeps its old
    # file dates: a scene touched now gives it something to list.
    next((root / "manuscript").rglob("*.md")).touch()
    write_snapshot(root, tmp_path / "site")
    html = (tmp_path / "site" / "index.html").read_text(encoding="utf-8")
    assert "Pick up where you left off" not in html
    assert "Pick up where you left off" in build_dashboard(root, Config.load(root))


def test_a_snapshot_describes_itself_to_link_previews(tmp_path: Path):
    """A link to the demo posted anywhere unfurls with a title, a summary and
    a picture, instead of "Manuscript Dashboard" and nothing else."""
    root = _novel(tmp_path)
    out = tmp_path / "site"
    image = tmp_path / "shot.png"
    image.write_bytes(b"\x89PNG not really")
    write_snapshot(
        root, out,
        title="My Novel <draft>",
        description="A first look & a test.",
        site_url="https://example.org/novel",
        preview_image=image,
    )
    html = (out / "index.html").read_text(encoding="utf-8")
    assert "<title>My Novel &lt;draft&gt;</title>" in html
    assert '<meta property="og:title" content="My Novel &lt;draft&gt;">' in html
    assert '<meta name="description" content="A first look &amp; a test.">' in html
    assert '<meta property="og:description" content="A first look &amp; a test.">' in html
    assert '<meta property="og:url" content="https://example.org/novel/">' in html
    assert '<meta property="og:image" content="https://example.org/novel/preview.png">' in html
    assert '<meta name="twitter:card" content="summary_large_image">' in html
    assert (out / "preview.png").read_bytes() == image.read_bytes()


def test_a_snapshot_names_itself_without_being_told(tmp_path: Path):
    root = _novel(tmp_path)
    write_snapshot(root, tmp_path / "site")
    html = (tmp_path / "site" / "index.html").read_text(encoding="utf-8")
    assert "<title>my-novel · Proseview</title>" in html
    assert re.search(r'<meta name="description" content="my-novel: \d+ scenes, [\d,]+ words', html)
    assert "og:image" not in html and "og:url" not in html


def test_a_preview_image_needs_the_address_it_will_be_served_from(tmp_path: Path):
    image = tmp_path / "shot.png"
    image.write_bytes(b"\x89PNG")
    with pytest.raises(SnapshotError, match="site URL"):
        write_snapshot(_novel(tmp_path), tmp_path / "site", preview_image=image)


def test_the_served_dashboard_is_not_a_snapshot():
    html = build_dashboard(FIXTURE, Config.load(FIXTURE))
    assert "window.PROSEVIEW_STATIC = false" in html


def test_the_snapshot_command_writes_the_site(tmp_path: Path, capsys):
    root = _novel(tmp_path)
    out = tmp_path / "public"
    assert main(["snapshot", "--root", str(root), "--out", str(out)]) == 0
    assert (out / "index.html").is_file()
    assert str(out) in capsys.readouterr().out
    assert main(["snapshot", "--root", str(root), "--out", str(out), "--demo"]) == 0
    assert 'data-static-snapshot="demo"' in (out / "index.html").read_text(encoding="utf-8")


def test_a_read_only_snapshot_offers_no_export(tmp_path: Path):
    """Export and note editing need the local server, so a copy for readers hides them."""
    root = _novel(tmp_path)
    write_snapshot(root, tmp_path / "site")
    page = (tmp_path / "site" / "index.html").read_text(encoding="utf-8")

    assert 'id="exportOpenBtn"' in page
    hidden = " ".join(re.findall(r"((?:html\[data-static-snapshot[^{]*,\s*)+[^{]*)\{\s*display: none !important;", page))
    for selector in ("#exportOpenBtn", "#modalExportSceneBtn", "#modalExportChapterBtn", "#exportDialog",
                     "#filePreviewEditBtn", "#fileEditBar"):
        assert f'html[data-static-snapshot="read-only"] {selector}' in hidden
    assert not (tmp_path / "site" / "export").exists()


def test_the_demo_ships_ready_made_books_for_its_export_dialog(tmp_path: Path):
    """The demo has no server, so every style and format is built in advance."""
    root = _novel(tmp_path)
    write_snapshot(root, tmp_path / "site", demo=True, title="The Shop · demo", book_author="Rena Patel")
    export = tmp_path / "site" / "export"

    index = json.loads((export / "files.json").read_text(encoding="utf-8"))
    assert set(index["files"]) == {
        f"{style}-{fmt}" for style in ("classic", "modern", "romance")
        for fmt in ("epub", "pdf-print", "pdf-share", "docx")
    } | {"manuscript-pdf-share", "manuscript-docx"}
    for entry in index["files"].values():
        assert (tmp_path / "site" / entry["path"]).stat().st_size == entry["size"] > 0
        assert entry["checks"]["headline"]
    assert index["files"]["classic-epub"]["name"] == "the-shop.epub"
    outline = json.loads((export / "outline.json").read_text(encoding="utf-8"))
    assert outline["demo"] is True and outline["details"]["author"] == "Rena Patel"
    preview = json.loads((export / "previews" / "classic-pdf-print.json").read_text(encoding="utf-8"))
    assert preview["token"] == "classic-pdf-print" and (export / "previews" / "classic-pdf-print" / "page-001.png").is_file()
    assert str(root) not in (export / "outline.json").read_text(encoding="utf-8")
    assert index["files"]["manuscript-docx"]["name"] == "the-shop-manuscript.docx"
    word = json.loads((export / "previews" / "manuscript-docx.json").read_text(encoding="utf-8"))
    assert word["format"] == "docx" and (export / "previews" / "manuscript-docx" / word["pages"][1]["href"]).is_file()


def test_a_snapshot_carries_marks_beside_the_page_not_in_it(tmp_path: Path):
    out = tmp_path / "site"
    write_snapshot(_novel(tmp_path), out)
    files = list((out / "highlights").rglob("*.json"))
    assert files and all(json.loads(f.read_text(encoding="utf-8"))["ok"] for f in files)
    html = (out / "index.html").read_text(encoding="utf-8")
    assert "\"paragraph_index\":" not in html, "no mark positions are inlined"


def test_only_the_served_dashboard_can_be_installed_as_an_app():
    """The manifest and service worker come from the local server, so a
    published copy, which has neither, must not point at them."""
    served = build_dashboard(FIXTURE, Config.load(FIXTURE))
    published = build_dashboard(FIXTURE, Config.load(FIXTURE), static_snapshot="read-only")
    assert '<link rel="manifest" href="manifest.webmanifest">' in served
    assert "serviceWorker" in served
    assert "manifest.webmanifest" not in published
    assert "serviceWorker" not in published
