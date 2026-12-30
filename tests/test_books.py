"""Which book plain `proseview` opens, `proseview new`, and `proseview open`."""

from __future__ import annotations

from pathlib import Path

import pytest

from proseview import books, cli


@pytest.fixture(autouse=True)
def _own_state(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("USERPROFILE", str(tmp_path / "home"))
    (tmp_path / "home").mkdir()


@pytest.fixture
def served(monkeypatch):
    calls: list[Path] = []
    monkeypatch.setattr(cli, "serve", lambda root, **_: calls.append(root))
    return calls


def _book(path: Path) -> Path:
    (path / "manuscript" / "ch01").mkdir(parents=True)
    return path


def test_new_starts_a_book_in_documents_and_remembers_it(served):
    assert cli.main(["new", "--no-open"]) == 0
    book = Path.home() / "Documents" / "Proseview" / "MyNovel"
    assert (book / "manuscript" / "ch01" / "01-first-scene.md").read_text().startswith("---\ntitle: First scene")
    assert served == [book.resolve()]
    assert books.last_book() == book.resolve()


def test_new_never_writes_into_a_folder_that_has_files(tmp_path: Path, served):
    folder = tmp_path / "notes"
    folder.mkdir()
    (folder / "todo.txt").write_text("keep me")
    assert cli.main(["new", str(folder), "--no-serve"]) == 0
    assert sorted(p.name for p in folder.iterdir()) == ["todo.txt"]
    assert served == []


def test_plain_proseview_reopens_the_last_book(tmp_path: Path, monkeypatch, served):
    book = _book(tmp_path / "Novel")
    assert cli.main(["open", str(book), "--no-serve"]) == 0
    monkeypatch.chdir(Path.home())
    assert cli.main([]) == 0
    assert served == [book.resolve()]


def test_a_book_in_the_current_folder_wins_over_the_remembered_one(tmp_path: Path, monkeypatch, served):
    books.remember_book(_book(tmp_path / "Old"))
    here = _book(tmp_path / "Here")
    monkeypatch.chdir(here)
    assert cli.main([]) == 0
    assert served == [here.resolve()]


def test_a_folder_path_alone_opens_that_book(tmp_path: Path, served):
    book = _book(tmp_path / "My Book")
    assert cli.main([str(book), "--no-open"]) == 0
    assert served == [book.resolve()]
    assert books.last_book() == book.resolve()


def test_home_with_no_remembered_book_opens_the_browser_picker(tmp_path: Path, monkeypatch, served):
    chosen = _book(tmp_path / "Picked")
    monkeypatch.chdir(Path.home())
    ports = []
    monkeypatch.setattr(books, "choose_book_in_browser", lambda port: (ports.append(port) or chosen, port))
    assert cli.main([]) == 0
    assert served == [chosen.resolve()]
    assert len(ports) == 1


def test_a_cancelled_picker_explains_what_to_run(monkeypatch, served, capsys):
    monkeypatch.chdir(Path.home())
    monkeypatch.setattr(books, "choose_folder", lambda *a, **k: None)
    assert cli.main(["open"]) == 1
    assert "proseview open" in capsys.readouterr().err
    assert served == []


@pytest.mark.parametrize("action", ["sample", "", "new"])
def test_browser_picker_offers_the_sample_and_both_other_paths(tmp_path, monkeypatch, action):
    import re
    import threading
    from urllib.parse import urlencode
    from urllib.request import urlopen

    chosen = _book(tmp_path / "Browser choice")
    monkeypatch.setattr(books, "choose_folder", lambda: chosen)
    screens = []

    def open_browser(url):
        def submit():
            with urlopen(url, timeout=3) as page:
                screens.append(page.read().decode())
                token = re.search(r'name="token" value="([^"]+)"', screens[-1])[1]
            with urlopen(url, data=urlencode({"token": token, "path": action}).encode(), timeout=3) as page:
                screens.append(page.read().decode())
        threading.Thread(target=submit, daemon=True).start()

    monkeypatch.setattr("webbrowser.open", open_browser)
    root, port = books.choose_book_in_browser(0)
    expected = {"sample": books.sample_book_path(), "": chosen, "new": books.default_new_book()}
    assert root == expected[action].resolve()
    assert port > 0
    assert books.last_book() == root
    assert 'value="sample"' in screens[0] and 'autofocus' in screens[0]
    assert screens[0].index("Explore Alice") < screens[0].index("Open my book")
    assert "Start a new book" in screens[0]


def test_the_sample_is_an_editable_copy_that_survives_reopening():
    root = books.select_book("sample")
    from proseview.config import Config
    assert Config.load(root).export.title == books.SAMPLE_TITLE
    manuscript = root / "manuscript"
    scenes = sorted(manuscript.glob("*/*.md"))
    assert len(scenes) == 39
    assert len({scene.parent for scene in scenes}) == 12
    assert (root / "story-bible" / "characters" / "alice.md").is_file()
    assert (root / "plans" / "PL-1001.md").is_file()
    assert not (root / ".proseview" / "server.json").exists()
    note = "\n\nA reader added this sentence.\n"
    scenes[0].write_text(scenes[0].read_text(encoding="utf-8") + note, encoding="utf-8")
    books.remember_book(books.select_book("new"))

    assert books.select_book("sample") == root
    assert scenes[0].read_text(encoding="utf-8").endswith(note)


def test_starting_a_second_book_preserves_the_first():
    first = books.select_book("new")
    starter = first / "manuscript" / "ch01" / "01-first-scene.md"
    starter.write_text("A finished opening.", encoding="utf-8")
    second = books.select_book("new")
    assert first != second
    assert starter.read_text(encoding="utf-8") == "A finished opening."


def test_open_without_a_path_uses_the_picker(tmp_path: Path, monkeypatch, served):
    chosen = _book(tmp_path / "Picked")
    monkeypatch.setattr(books, "choose_folder", lambda *a, **k: chosen)
    assert cli.main(["open", "--no-open"]) == 0
    assert served == [chosen.resolve()]


def test_a_forgotten_book_that_was_deleted_is_not_reopened(tmp_path: Path, monkeypatch):
    book = _book(tmp_path / "Gone")
    books.remember_book(book)
    for path in sorted(book.rglob("*"), reverse=True):
        path.rmdir()
    book.rmdir()
    assert books.last_book() is None
