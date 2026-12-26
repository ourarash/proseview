"""Find and replace across the book (proseview/replace.py and its routes).

Covers:
- matching: whole words, case, preserved capitals, frontmatter left out
  unless asked, link and image paths never touched, TODO/NOTE text included
- scope: scenes only, or the notes the sidebar lists too
- apply changes only the ticked matches, backs each file up, and refuses a
  file changed since the preview
- undo puts every file back, unless it changed again
- the routes need the page session and tell the dashboard what changed
"""

from __future__ import annotations

import json
import sys
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from proseview import replace as book_replace  # noqa: E402
from proseview.config import Config  # noqa: E402
from proseview.replace import ReplaceError, ReplaceOptions, find_matches, replacement_for  # noqa: E402

SCENE_A = "manuscript/ch01/01-arrival.md"
SCENE_B = "manuscript/ch02/01-storm.md"
NOTE = "story-bible/will.md"


@pytest.fixture
def book(tmp_path: Path) -> Path:
    root = tmp_path / "book"
    (root / "manuscript" / "ch01").mkdir(parents=True)
    (root / "manuscript" / "ch02").mkdir(parents=True)
    (root / "story-bible").mkdir()
    (root / ".proseview.yaml").write_text("repo_tab:\n  folders: [story-bible]\n", encoding="utf-8")
    (root / SCENE_A).write_text(
        "---\ntitle: Will arrives\npov: Will\n---\n\n"
        "Will stepped off the train. Willow trees lined the road.\n\n"
        "![Will at the station](assets/Will.png) \"Will?\" she called.\n\n"
        "<!-- TODO: give Will a limp -->\n",
        encoding="utf-8",
    )
    (root / SCENE_B).write_text(
        "---\ntitle: Storm\n---\n\nThe storm will pass, WILL said. Will's coat was wet.\n",
        encoding="utf-8",
    )
    (root / NOTE).write_text("# Will\n\nWill is the hero.\n", encoding="utf-8")
    return root


def opts(**kw) -> ReplaceOptions:
    return ReplaceOptions(**{"find": "Will", "replace": "Bill", **kw})


def keep_all(preview: dict) -> list[dict]:
    return [
        {"path": f["path"], "fingerprint": f["fingerprint"], "starts": [m["start"] for m in f["matches"]]}
        for f in preview["files"]
    ]


def read(book: Path, rel: str) -> str:
    return (book / rel).read_text(encoding="utf-8")


def test_whole_word_and_case_and_links_and_frontmatter():
    raw = ("---\npov: Will\n---\n\nWill met Willow. ![Will](img/Will.png)\n\n[x]: https://x/Will\n"
           "<img src=\"Will.png\"> will WILL Will's\n<!-- NOTE: Will again -->\n")
    found = [m.group(0) for m in find_matches(raw, opts())]
    # Body "Will", the image's alt text, "Will's" and the NOTE: not "Willow",
    # not the frontmatter, not any link or image address, not other cases.
    assert found == ["Will", "Will", "Will", "Will"]
    assert len(find_matches(raw, opts(include_frontmatter=True))) == 5
    assert len(find_matches(raw, opts(match_case=False))) == 6
    assert len(find_matches(raw, opts(whole_word=False))) == 5  # Willow too


@pytest.mark.parametrize("matched, expected", [
    ("Will", "Bill"), ("WILL", "BILL"), ("will", "bill"), ("wILL", "Bill"),
])
def test_preserved_capitals(matched: str, expected: str):
    assert replacement_for(matched, opts(preserve_case=True, match_case=False)) == expected


def test_typed_replacement_is_used_as_is_without_preserve_case():
    assert replacement_for("WILL", opts(match_case=False)) == "Bill"


@pytest.mark.parametrize("body, says", [
    ({"find": ""}, "Type what to find"),
    ({"find": "a\nb"}, "line breaks"),
    ({"find": "x", "scope": "everywhere"}, "scope"),
])
def test_options_are_checked(body: dict, says: str):
    with pytest.raises(ReplaceError, match=says):
        ReplaceOptions.from_body(body)


def test_preview_lists_matches_by_file_in_scope(book: Path):
    cfg = Config.load(book)
    scenes_only = book_replace.preview(book, cfg, opts())
    assert [f["path"] for f in scenes_only["files"]] == [SCENE_A, SCENE_B]
    assert scenes_only["total"] == 5
    first = scenes_only["files"][0]["matches"][0]
    assert (first["line"], first["match"], first["replacement"]) == (6, "Will", "Bill")
    assert first["after"].startswith(" stepped off the train.")

    everything = book_replace.preview(book, cfg, opts(scope="all"))
    assert NOTE in [f["path"] for f in everything["files"]]
    assert everything["total"] == 7


def test_apply_replaces_only_kept_matches_and_backs_up(book: Path):
    cfg = Config.load(book)
    preview = book_replace.preview(book, cfg, opts())
    selections = keep_all(preview)
    # Untick the TODO in scene A.
    selections[0]["starts"] = selections[0]["starts"][:-1]
    result = book_replace.apply(book, cfg, opts(), selections)
    assert result["replaced"] == 4 and not result["conflicts"]
    a = read(book, SCENE_A)
    assert "Bill stepped off the train. Willow trees" in a
    assert "![Bill at the station](assets/Will.png)" in a
    assert "<!-- TODO: give Will a limp -->" in a
    assert "pov: Will" in a, "frontmatter is left alone"
    assert "Bill's coat" in read(book, SCENE_B) and "storm will pass, WILL" in read(book, SCENE_B)

    backups = list((book / ".proseview" / "backups").rglob("*.json"))
    assert len(backups) == 2
    assert {json.loads(b.read_text())["source"] for b in backups} == {"Find and replace"}


def test_a_file_changed_since_the_preview_is_left_alone(book: Path):
    cfg = Config.load(book)
    preview = book_replace.preview(book, cfg, opts())
    (book / SCENE_B).write_text(read(book, SCENE_B) + "\nWill left.\n", encoding="utf-8")
    result = book_replace.apply(book, cfg, opts(), keep_all(preview))
    assert result["conflicts"] == [SCENE_B]
    assert [c["path"] for c in result["changed"]] == [SCENE_A]
    assert "Will's coat" in read(book, SCENE_B)


def test_a_replace_can_stay_within_the_open_scene_or_its_chapter(book: Path):
    cfg = Config.load(book)
    (book / "manuscript/ch01/02-road.md").write_text("---\ntitle: Road\n---\n\nWill walked.\n", encoding="utf-8")
    scenes = {rel: sp for rel, sp in book_replace.candidate_files(book, cfg, "scenes")}
    here = scenes[SCENE_A]
    only_scene = book_replace.preview(book, cfg, opts(scope="scene", within=here))
    assert [f["path"] for f in only_scene["files"]] == [SCENE_A]
    chapter = book_replace.preview(book, cfg, opts(scope="chapter", within=here))
    assert [f["path"] for f in chapter["files"]] == [SCENE_A, "manuscript/ch01/02-road.md"]
    # Apply keeps to the same files.
    storm = next(s for s in keep_all(book_replace.preview(book, cfg, opts())) if s["path"] == SCENE_B)
    with pytest.raises(ReplaceError, match="outside"):
        book_replace.apply(book, cfg, opts(scope="chapter", within=here), [storm])
    with pytest.raises(ReplaceError, match="Open a scene"):
        ReplaceOptions.from_body({"find": "Will", "scope": "chapter"})


def test_apply_refuses_files_outside_its_scope(book: Path):
    cfg = Config.load(book)
    preview = book_replace.preview(book, cfg, opts(scope="all"))
    note = next(s for s in keep_all(preview) if s["path"] == NOTE)
    with pytest.raises(ReplaceError, match="outside"):
        book_replace.apply(book, cfg, opts(scope="scenes"), [note])
    with pytest.raises(ReplaceError, match="outside"):
        book_replace.apply(book, cfg, opts(), [{"path": "../secrets.md", "fingerprint": "", "starts": [0]}])
    assert read(book, NOTE).count("Will") == 2


def test_undo_restores_unless_changed_again(book: Path):
    cfg = Config.load(book)
    before_a, before_b = read(book, SCENE_A), read(book, SCENE_B)
    result = book_replace.apply(book, cfg, opts(), keep_all(book_replace.preview(book, cfg, opts())))
    (book / SCENE_B).write_text(read(book, SCENE_B) + "\nMore.\n", encoding="utf-8")
    undone = book_replace.undo(book, result["undo_id"])
    assert undone == {"ok": True, "restored": [SCENE_A], "conflicts": [SCENE_B]}
    assert read(book, SCENE_A) == before_a
    assert read(book, SCENE_B) != before_b
    with pytest.raises(ReplaceError, match="no longer be undone"):
        book_replace.undo(book, result["undo_id"])


@pytest.fixture
def server(book: Path):
    from proseview.discuss import DiscussManager
    from proseview.server import _make_handler

    invalidated: list = []
    handler = _make_handler(
        lambda: "", lambda: b"{}", lambda *a, **k: invalidated.append(a), lambda: None, lambda q: None,
        lambda p: None, str(book), DiscussManager(book), "token",
    )
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_address[1]}"

    def post(path: str, body: dict, token: str = "token"):
        request = urllib.request.Request(
            base + path, data=json.dumps(body).encode(), method="POST",
            headers={"Content-Type": "application/json", "X-Proseview-Session": token},
        )
        try:
            with urllib.request.urlopen(request, timeout=10) as response:
                return response.status, json.loads(response.read())
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read())

    post.invalidated = invalidated
    yield post
    httpd.shutdown()


def test_routes_preview_apply_and_undo(server, book: Path):
    body = {"find": "Will", "replace": "Bill"}
    status, preview = server("/api/replace/preview", body)
    assert status == 200 and preview["total"] == 5
    assert not server.invalidated, "a preview changes nothing"

    status, result = server("/api/replace/apply", {**body, "selections": keep_all(preview)})
    assert status == 200 and result["replaced"] == 5
    assert server.invalidated[-1] == ("content", (SCENE_A, SCENE_B))

    status, undone = server("/api/replace/undo", {"undo_id": result["undo_id"]})
    assert status == 200 and undone["restored"] == [SCENE_A, SCENE_B]
    assert "Will stepped" in read(book, SCENE_A)


def test_routes_refuse_plainly(server, book: Path):
    assert server("/api/replace/preview", {"find": ""})[0] == 400
    code, data = server("/api/replace/apply", {"find": "Will", "selections": []})
    assert code == 400 and "Nothing is selected" in data["error"]
    code, _ = server("/api/replace/apply", {"find": "Will", "replace": "Bill", "selections": [
        {"path": SCENE_A, "fingerprint": "x", "starts": [0]}]}, token="nope")
    assert code == 403 and "Will stepped" in read(book, SCENE_A)
