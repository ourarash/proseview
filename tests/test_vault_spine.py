from pathlib import Path

import pytest

from proseview.config import Config
from proseview.export import collect_scene_documents
from proseview.repo import build_sidebar_tree, sidebar_files
from proseview.scene_order import apply_insert
from proseview.scene_plan import plan_scene
from proseview.scenes import collect_scene_stats, load_spine, split_frontmatter


def write_scene(root, relative, frontmatter=""):
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    header = f"---\n{frontmatter}\n---\n\n" if frontmatter else ""
    path.write_text(header + "The scene opens here.\n", encoding="utf-8")


def test_parts_are_distinct_and_excluded_notes_stay_browsable(tmp_path):
    for path in (
        "Novel/Part 1/Chapter 1/02-opening.md",
        "Novel/Part 1/Chapter 1/10-later.md",
        "Novel/Part 2/Chapter 1/01-new-part.md",
        "Novel/Part 1/Notes/review.md",
    ):
        write_scene(tmp_path, path)
    cfg = Config(manuscript_path="Novel", parts=True, exclude_dirs=("Part 1/Notes",))
    spine = load_spine(tmp_path, cfg)
    assert [entry.path.name for entry in spine] == ["02-opening.md", "10-later.md", "01-new-part.md"]
    assert [entry.chapter_id for entry in spine] == [spine[0].chapter_id, spine[0].chapter_id, spine[2].chapter_id]
    assert spine[0].chapter_id != spine[2].chapter_id
    assert [doc.chapter_number for doc in collect_scene_documents(tmp_path, cfg)] == [1, 1, 2]
    assert [scene.path for scene in collect_scene_stats(tmp_path, cfg, lexical=False)] == [
        entry.path.relative_to(tmp_path) for entry in spine
    ]
    files = sidebar_files(build_sidebar_tree(tmp_path, cfg, spine=spine))
    assert files["Novel/Part 1/Notes/review.md"] is None
    assert files["Novel/Part 2/Chapter 1/01-new-part.md"] == "Part 2/Chapter 1/01-new-part.md"


def test_flat_books_keep_legacy_order_until_a_layout_is_selected(tmp_path):
    for name in ("Chapter 1.md", "Chapter 10.md", "Chapter 2.md"):
        write_scene(tmp_path, f"Book/{name}")
    cfg = Config(manuscript_path="Book")
    assert [entry.path.name for entry in load_spine(tmp_path, cfg)] == ["Chapter 1.md", "Chapter 10.md", "Chapter 2.md"]
    docs = collect_scene_documents(tmp_path, cfg.with_overrides(chapter_per_file=True))
    assert [(doc.path.name, doc.chapter_number) for doc in docs] == [
        ("Chapter 1.md", 1), ("Chapter 2.md", 2), ("Chapter 10.md", 3),
    ]


def test_natural_scene_insertion_uses_the_reading_order(tmp_path):
    write_scene(tmp_path, "Novel/Part 1/Chapter 1/Scene 2.md")
    write_scene(tmp_path, "Novel/Part 1/Chapter 1/Scene 10.md")
    cfg = Config(manuscript_path="Novel", parts=True)
    # The number is not at the start of the name, so the chapter is numbered
    # first, in its reading order.
    with pytest.raises(ValueError, match="unnumbered scenes"):
        plan_scene(tmp_path, cfg, "Part 1/Chapter 1/Scene 2.md", "Arrival")
    result = apply_insert(tmp_path, cfg, "Part 1/Chapter 1/Scene 2.md", "Arrival", number_chapter=True)
    assert [entry.path.relative_to(tmp_path).as_posix() for entry in load_spine(tmp_path, cfg)] == [
        "Novel/Part 1/Chapter 1/01-Scene 2.md", result["path"], "Novel/Part 1/Chapter 1/03-Scene 10.md",
    ]
    assert result["path"] == "Novel/Part 1/Chapter 1/02-arrival.md"


def test_yaml_properties_and_legacy_opt_out(tmp_path):
    metadata, body = split_frontmatter(
        '---\ntitle: No\nchapter: 01\npov: "[[Alice|Al]]"\n'
        'characters: ["[[Alice]]", "Rabbit, Jr."]\ntodos:\n---\n\nProse.\n'
    )
    assert metadata == {"title": "No", "chapter": "01", "pov": "Alice",
                        "characters": ["Alice", "Rabbit, Jr."], "todos": ""}
    assert body.strip() == "Prose."
    write_scene(tmp_path, "manuscript/ch01/note.md", "scene: false\ncharacters: [Alice")
    write_scene(tmp_path, "manuscript/ch01/scene.md")
    assert [entry.path.name for entry in load_spine(tmp_path, Config())] == ["scene.md"]
