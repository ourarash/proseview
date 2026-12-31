"""The manuscript-style diff the review window shows for Markdown."""

import re

import pytest

from proseview.hunks import changed_blocks
from proseview.prose_diff import render_prose_diff
from proseview.server import _FileConflictError, render_review_diff, take_review_change, take_review_changes

SCENE = "---\ntitle: One\nstatus: drafted\n---\n\n" + "\n\n".join(
    f"Paragraph number {n} has its own words about place{n} and person{n}." for n in range(1, 9)
) + "\n"


def _marked(html: str, tag: str) -> list[str]:
    return [re.sub(r"<[^>]+>", "", part) for part in re.findall(rf"<{tag}>(.*?)</{tag}>", html, re.S)]


def test_an_edited_paragraph_is_printed_once_with_its_words_marked():
    html = render_prose_diff("She was quite pleased to see it.\n", "She was happy to see it.\n")
    assert _marked(html, "del") == ["quite pleased"]
    assert _marked(html, "ins") == ["happy"]
    assert html.count("to see it.") == 1
    assert 'data-added="1" data-cut="2"' in html


@pytest.mark.parametrize("mode", ["inline", "side-by-side"])
def test_a_shared_phrase_anchors_a_substantial_paragraph_rewrite(mode):
    lead = "Outside the frost had silvered every branch. Early sunlight glimmered through crooked shutters."
    shared = "At noon she heard the bells from across the river."
    cut = "Fog rolled over the furrows, swallowing footprints beside a sagging fence."
    added = "Bright pennants snapped overhead while vendors unloaded crates onto cobblestones."
    before, after = f"{lead} {shared} {cut}", f"{shared} {added}"
    html = render_prose_diff(before, after, mode)
    assert 'data-changes="1" data-added="10" data-cut="24"' in html
    assert _marked(html, "del") == [lead, cut]
    assert _marked(html, "ins") == [added]
    assert html.count(shared) == (2 if mode == "side-by-side" else 1)


def test_nearby_edits_read_as_one_phrase():
    html = render_prose_diff(
        "She found that she knew the name of nearly everything there.\n",
        "She found that she could name nearly everything there.\n",
    )
    assert _marked(html, "del") == ["knew the name of"]
    assert _marked(html, "ins") == ["could name"]


def test_words_added_at_the_end_keep_their_space():
    assert "home. <ins>Then slept.</ins>" in render_prose_diff("I ran home.\n", "I ran home. Then slept.\n")


def test_split_shows_each_side_and_leaves_a_blank_for_a_cut_paragraph():
    new = SCENE.replace("Paragraph number 4 has its own words about place4 and person4.\n\n", "")
    html = render_prose_diff(SCENE, new, "side-by-side")
    row = re.search(r'<div class="pd-row pd-change is-cut"[^>]*>(.*?)</div>', html, re.S)[1]
    cells = re.findall(r"<p[^>]*>(.*?)</p>", row, re.S)
    assert "place4" in cells[0] and cells[1] == ""
    assert "Before" in html and "After" in html


def test_unchanged_paragraphs_fold_unless_the_whole_file_is_shown():
    new = SCENE.replace("place8", "elsewhere")
    assert "6 unchanged paragraphs" in render_prose_diff(SCENE, new)
    assert "pd-fold" not in render_prose_diff(SCENE, new, show_full=True)


def test_frontmatter_edits_are_one_line_and_not_counted_as_words():
    html = render_prose_diff(SCENE, SCENE.replace("status: drafted", "status: revised\ncharacters:\n  - Al\n  - Bo"))
    assert '<span class="pd-key">status</span>' in html and "\u2192" in html
    assert "Al \u00b7 Bo" in html and "title" not in re.findall(r'pd-key">([^<]*)', html)
    assert 'data-changes="1" data-added="0" data-cut="0"' in html


def test_wrapped_frontmatter_reads_as_the_sentence_it_is():
    old = "---\nsummary: She builds the desk for\n  him, and he never\n  thanks her.\nnotes:\n  - {}\n  - Second long note about the garden gate.\n---\n\nx\n"
    new = old.replace("  him, and he never\n  thanks", "  him, and\n  he always thanks")
    first = "First long note about the garden wall."
    html = render_prose_diff(old.replace("{}", first), new.replace("{}", first))
    assert _marked(html, "del") == ["never"] and _marked(html, "ins") == ["always"]
    assert "the desk for him, and he" in html
    assert "notes" not in html  # it did not change


def test_adding_a_name_marks_only_that_name():
    old = "---\ncharacters:\n  - Al\n  - Bo\n---\n\nx\n"
    html = render_prose_diff(old, old.replace("  - Bo\n", "  - Bo\n  - Cy\n"))
    assert _marked(html, "del") == [] and _marked(html, "ins") == ["\u00b7 Cy"]


def test_split_puts_frontmatter_in_the_two_columns():
    html = render_prose_diff(SCENE, SCENE.replace("status: drafted", "status: revised\nwhere: Home"), "side-by-side")
    meta = html.split('class="pd-meta')[1].split('class="pd-row')[0]
    cells = re.findall(r'<div class="pd-field">(.*?)</div>', meta, re.S)
    assert len(cells) == 4 and "\u2192" not in meta
    assert "drafted" in cells[0] and "revised" not in cells[0]
    assert "revised" in cells[1] and "drafted" not in cells[1]
    assert cells[2] == "" and "Home" in cells[3]


def test_broken_frontmatter_still_shows_its_change():
    old = "---\ntitle: [One\nstatus: drafted\n---\n\nx\n"
    html = render_prose_diff(old, old.replace("drafted", "revised"))
    assert _marked(html, "del") == ["drafted"] and _marked(html, "ins") == ["revised"]


def test_emphasis_is_set_and_its_marks_stay():
    html = render_prose_diff("It was *not* so, he **said** then.\n", "It was *not* so, she **said** then.\n")
    assert '<em><span class="pd-md">*</span>not<span class="pd-md">*</span></em>' in html
    assert "<strong>" in html
    assert "<em>" not in render_prose_diff("a snake_case_name and 2 * 3 * 4 x\n", "a snake_case_name and 2 * 3 * 4 y\n")


def test_text_is_escaped():
    html = render_prose_diff("<script>a</script> & b\n", "<script>a</script> & c\n")
    assert "<script>" not in html and "&lt;script&gt;" in html


def test_a_change_with_no_words_in_it_says_so():
    wrapped = SCENE.replace("has its own words", "has its\nown words")
    assert "Only spacing or line breaks changed" in render_prose_diff(SCENE, wrapped)
    assert "Only spacing or line breaks changed" in render_prose_diff(SCENE, SCENE.replace("\n", "\r\n"))
    moved = SCENE.replace("title: One\nstatus: drafted", "status: drafted\ntitle: One")
    assert "Only the formatting or comments in the frontmatter changed" in render_prose_diff(SCENE, moved)
    assert "No differences" in render_prose_diff(SCENE, SCENE)


def test_code_blocks_keep_their_lines_and_symbols():
    html = render_prose_diff("```\na *b* c\n\nd\n```\n", "```\na *b* c\n\ne\n```\n")
    assert "pd-code" in html and "<em>" not in html and "a *b* c\n\n" in html


def test_only_markdown_gets_the_prose_view():
    old, new = "a:\n  b: 1\n", "a:\n    b: 1\n"
    shown = render_review_diff("notes.yaml", old, new)
    assert shown["markdown"] is False and "<table" in shown["diff_html"]
    assert 'class="pd ' in render_review_diff("scene.md", old, new)["diff_html"]
    raw = render_review_diff("scene.md", old, new, raw=True)
    assert raw["markdown"] is True and "<table" in raw["diff_html"]
    # The raw table opens straight away, even for a change that only rewraps.
    assert "source-wrap-history" not in render_review_diff("s.md", "one two\n", "one\ntwo\n", raw=True)["diff_html"]


def test_line_ending_changes_are_named_rather_than_shown_as_nothing():
    for mode in ("inline", "side-by-side"):
        html = render_review_diff("notes.yaml", "a: 1\n", "a: 1\r\n", mode)["diff_html"]
        assert "Only the line endings changed" in html


def _ids(html: str) -> list[str]:
    return re.findall(r'data-change="([^"]+)"', html)


@pytest.mark.parametrize("mode", ["inline", "side-by-side"])
@pytest.mark.parametrize("old, new, added, removed", [
    ("She ran. He stopped.", "She ran.\n\nHe stopped.", 1, 0),
    ("She ran.\n\nHe stopped.", "She ran. He stopped.", 0, 1),
    ("She ran.\n\nHe stopped. They waited.", "She ran. He stopped.\n\nThey waited.", 1, 1),
    ("She ran. He stopped.\n\nShe ran.\n\nHe stopped.", "She ran.\n\nHe stopped.\n\nShe ran.\n\nHe stopped.", 1, 0),
])
def test_paragraph_breaks_mark_the_boundaries_and_keep_word_counts_at_zero(mode, old, new, added, removed):
    html = render_prose_diff(old, new, mode, review_blocks=True)
    assert html.count("Paragraph break added") == added
    assert html.count("Paragraph break removed") == removed
    assert 'data-added="0" data-cut="0" data-breaks-only="true"' in html
    assert "<ins>" not in html and "<del>" not in html
    assert _ids(html) == ["0"]
    ids = ",".join(str(block.index) for block in changed_blocks(old, new))
    assert f'data-review-blocks="{ids}"' in html


@pytest.mark.parametrize("mode", ["inline", "side-by-side"])
@pytest.mark.parametrize("join", [False, True], ids=["split", "join"])
def test_paragraph_reflow_marks_only_the_changed_words_when_wording_also_changes(mode, join):
    original = "She tapped the glass. He listened for a rattle."
    revised = "She tapped the railing.\n\nHe waited for a rattle."
    old, new = (revised, original) if join else (original, revised)
    html = render_prose_diff(old, new, mode)
    assert f'Paragraph break {"removed" if join else "added"}' in html
    assert _marked(html, "del") == (["railing.", "waited"] if join else ["glass.", "listened"])
    assert _marked(html, "ins") == (["glass.", "listened"] if join else ["railing.", "waited"])
    assert 'data-added="2" data-cut="2"' in html
    assert 'data-breaks-only' not in html
    assert _ids(html) == ["0"]
    assert take_review_change(old, new, disk_is_old=True, view="prose", change="0",
                              key=render_review_diff("scene.md", old, new)["key"]) == new


def test_rewording_and_adding_a_separate_paragraph_remain_two_changes():
    old = "She tapped the glass. He listened for a rattle."
    new = "She tapped the railing. He listened for a rattle.\n\nRain darkened the lane."
    html = render_prose_diff(old, new)
    assert 'pd-break' not in html
    assert _ids(html) == ["0", "1"]
    assert _marked(html, "ins") == ["railing.", "Rain darkened the lane."]


def test_short_split_paragraphs_can_align_on_one_word_each():
    html = render_prose_diff("She ran. He stopped.", "She sprinted.\n\nHe hesitated.")
    assert "Paragraph break added" in html
    assert _marked(html, "del") == ["ran.", "stopped."]
    assert _marked(html, "ins") == ["sprinted.", "hesitated."]


@pytest.mark.parametrize("disk_is_old", [True, False])
def test_taking_a_paragraph_break_preserves_adjacent_edits_and_exact_blank_lines(disk_is_old):
    old = "Earlier.\n\nShe ran.\n\nHe stopped. They waited.\n\nThe door was green.\n"
    new = "Earlier.\n\nShe ran. He stopped.\n\n\nThey waited.\n\nThe door was red.\n"
    shown = render_review_diff("scene.md", old, new)
    assert 'data-added="1" data-cut="1"' in shown["diff_html"]
    assert "data-breaks-only" not in shown["diff_html"]
    disk, other = (old, new) if disk_is_old else (new, old)
    assert take_review_change(disk, other, disk_is_old=disk_is_old, view=shown["view"], change="0", key=shown["key"]) == (
        new.replace("red.", "green.") if disk_is_old else old.replace("green.", "red.")
    )


NEW = (
    SCENE.replace("status: drafted", "status: revised\nwhere: Home")
    .replace("place2 and", "somewhere and")
    .replace("Paragraph number 4 has its own words about place4 and person4.\n\n", "")
    .replace("Paragraph number 7", "An extra line nobody asked for, set between.\n\nParagraph number 7")
)


@pytest.mark.parametrize("raw", [False, True])
@pytest.mark.parametrize("disk_is_old", [False, True])
def test_taking_every_change_gives_the_other_version_exactly(raw, disk_is_old):
    disk, other = (SCENE, NEW) if disk_is_old else (NEW, SCENE)
    for _ in range(10):
        old, new = (disk, other) if disk_is_old else (other, disk)
        shown = render_review_diff("a.md", old, new, raw=raw)
        ids = _ids(shown["diff_html"])
        if not ids:
            break
        disk = take_review_change(
            disk, other, disk_is_old=disk_is_old, view=shown["view"], change=ids[-1], key=shown["key"]
        )
    assert disk == other


def test_taking_one_change_leaves_every_other_line_alone():
    shown = render_review_diff("a.md", SCENE, NEW)
    cut = re.search(r'is-cut" data-change="(\d+)"', shown["diff_html"])[1]
    out = take_review_change(NEW, SCENE, disk_is_old=False, view="prose", change=cut, key=shown["key"])
    before, after = NEW.split("\n"), out.split("\n")
    at = next(i for i, line in enumerate(after) if "number 4" in line)
    assert after[:at] + after[at + 2:] == before

    field = take_review_change(NEW, SCENE, disk_is_old=False, view="prose", change="f:status", key=shown["key"])
    assert field == NEW.replace("status: revised", "status: drafted")


@pytest.mark.parametrize("raw", [False, True])
@pytest.mark.parametrize("disk_is_old", [False, True])
def test_taking_all_selected_blocks_in_one_pass(raw, disk_is_old):
    shown = render_review_diff("a.md", SCENE, NEW, raw=raw)
    disk, other = (SCENE, NEW) if disk_is_old else (NEW, SCENE)
    ids = _ids(shown["diff_html"])
    assert take_review_changes(disk, other, disk_is_old=disk_is_old, view=shown["view"],
                               changes=ids, key=shown["key"]) == other


def test_taking_adjacent_cuts_and_fields_keeps_unselected_prose():
    old = "---\ntitle: One\n---\n\nLet this paragraph stay here.\n\nFirst deletion.\n\nSecond deletion.\n"
    new = "---\ntitle: One\nwhere: Home\nwhen: Today\n---\n\nLet this paragraph stay outside.\n"
    shown = render_review_diff("a.md", old, new)
    cuts = re.findall(r'is-cut" data-change="(\d+)"', shown["diff_html"])
    assert len(cuts) == 2
    assert take_review_changes(old, new, disk_is_old=True, view="prose",
                               changes=[*cuts, "f:when", "f:where"], key=shown["key"]) == new.replace("outside", "here")


def test_a_diff_drawn_before_the_file_changed_is_refused():
    key = render_review_diff("a.md", SCENE, NEW)["key"]
    with pytest.raises(_FileConflictError):
        take_review_change(NEW + "more\n", SCENE, disk_is_old=False, view="prose", change="0", key=key)
    with pytest.raises(ValueError):
        take_review_change(NEW, SCENE, disk_is_old=False, view="prose", change="99", key=key)


def test_frontmatter_whose_lines_cannot_be_trusted_offers_no_restore():
    twice = "---\ntitle: One\ntitle: Two\nstatus: drafted\n---\n\nx\n"
    assert _ids(render_prose_diff(twice, twice.replace("drafted", "revised"))) == []


def test_split_raw_puts_each_change_on_its_own_row():
    old = "".join(f"k{n}: {n}\n" for n in range(40))
    new = old.replace("k3: 3\n", "").replace("k20: 20\n", "k20: x\nadded: 1\n")
    for mode in ("inline", "side-by-side"):
        html = render_review_diff("a.yaml", old, new, mode)["diff_html"]
        rows = [row for row in html.split("<tr") if "data-change" in row]
        assert len(rows) == 2 and "k3: 3" in rows[0].replace("<del", "").replace("</del>", "") and "k20" in rows[1]


def test_review_blocks_maps_prose_changes_to_hunk_ids():
    hunks = changed_blocks(SCENE, NEW)
    expected = {b.index for b in hunks}
    html = render_prose_diff(SCENE, NEW, mode="inline", review_blocks=True)
    mapped = {
        int(val)
        for group in re.findall(r'data-review-blocks="([^"]+)"', html)
        for val in group.split(",")
    }
    assert mapped == expected
    assert 'pd-meta pd-change" data-review-blocks="1"' in html

    # Whole-file creation maps all hunks onto the outer .pd-whole container.
    created_text = "First paragraph.\n\nSecond paragraph.\n"
    created_html = render_prose_diff("", created_text, mode="inline", review_blocks=True)
    assert 'pd-whole" data-changes=' in created_html
    assert 'data-review-blocks="1"' in created_html
