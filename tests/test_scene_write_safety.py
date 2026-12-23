"""A save or a note delete must never take frontmatter or prose with it."""
import os
import sys

import pytest

from proseview.scenes import collect_scene_stats, extract_scene_text, scene_header, split_frontmatter
from proseview.server import compose_scene_raw, delete_note, delete_todo, save_scene_content


@pytest.mark.parametrize("raw, content, expected", [
    ("---\nwhere: bar\n---\n# Opening\n\n", "First.", "---\nwhere: bar\n---\n# Opening\n\nFirst.\n"),
    ("---\nwhere: bar\n---\n# Opening", "First.", "---\nwhere: bar\n---\n# Opening\n\nFirst.\n"),
    ("---\ngoal:\n---\n", "First.", "---\ngoal:\n---\nFirst.\n"),
    ("", "First.", "First.\n"),
    ("---\nsummary: The door opened.\ngoal: x\n---\n# A\n\nThe door opened.\n", "The door closed.",
     "---\nsummary: The door opened.\ngoal: x\n---\n# A\n\nThe door closed.\n"),
    ("# Mara\n\nMara\n", "Mara ran.", "# Mara\n\nMara ran.\n"),
    ("\n\nPlain.\n", "Plainer.", "\n\nPlainer.\n"),
])
def test_save_keeps_everything_above_the_prose(raw, content, expected):
    assert compose_scene_raw(raw, content) == expected


@pytest.mark.parametrize("raw", [
    "---\na: b\n---\n\n# T\n\n# Second\n\nText\n", "# T\nText", "Text\n\nmore",
    "---\na: b\n---\nText\n", "\n# T\n\n",
])
def test_header_and_prose_split_the_file_at_the_same_place(raw):
    rest = raw[len(scene_header(raw)):]
    assert "\n".join(rest.splitlines()) == extract_scene_text(split_frontmatter(raw)[1])


def test_line_offset_ignores_frontmatter_that_repeats_the_opening(tmp_path):
    scene = tmp_path / "manuscript" / "ch01" / "01-a.md"
    scene.parent.mkdir(parents=True)
    scene.write_text("---\nsummary: The door opened.\n---\n# A\n\nThe door opened.\n", encoding="utf-8")
    result = collect_scene_stats(tmp_path)
    scenes = result[0] if isinstance(result, tuple) else result
    assert scenes[0].txt_line_offset == 5


def test_deleting_an_inline_comment_keeps_the_prose_around_it(tmp_path):
    scene = tmp_path / "a.md"
    scene.write_text("# A\n\nShe ran. <!-- NOTE: check --> She fell.\n\nBye. <!-- TODO: fix -->\n", encoding="utf-8")
    delete_note(str(scene), "check", "note")
    delete_todo(str(scene), "fix")
    assert scene.read_text(encoding="utf-8") == "# A\n\nShe ran. She fell.\n\nBye.\n"


def test_deleting_a_comment_alone_in_a_list_item_removes_the_item(tmp_path):
    scene = tmp_path / "a.md"
    scene.write_text("- one\n- <!-- TODO: fix -->\n- two\n", encoding="utf-8")
    delete_todo(str(scene), "fix")
    assert scene.read_text(encoding="utf-8") == "- one\n- two\n"


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX file modes")
def test_save_keeps_the_file_mode(tmp_path):
    scene = tmp_path / "manuscript" / "a.md"
    scene.parent.mkdir()
    scene.write_text("Hello.\n", encoding="utf-8")
    os.chmod(scene, 0o664)
    save_scene_content(str(scene), "Bye.", scene.stat().st_mtime, str(tmp_path))
    assert scene.stat().st_mode & 0o777 == 0o664
