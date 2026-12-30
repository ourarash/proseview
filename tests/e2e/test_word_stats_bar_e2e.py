"""The word stats bar: a quiet strip in the open page's bottom-right corner
with the scene's words, its chapter and the book (js/74-word-stats-bar.js)."""

from __future__ import annotations

import pytest

pytest.importorskip("playwright.sync_api", reason="pip install -e '.[e2e]'")

from playwright.sync_api import Page  # noqa: E402

from .conftest import SCENE_REL, ProseviewServer  # noqa: E402
from .test_browser_e2e import _wait_until, open_scene  # noqa: E402

pytestmark = pytest.mark.e2e_browser

BAR = "#wordStatsBar"


def _bar_text(page: Page) -> str:
    return page.locator(BAR).inner_text().replace("\n", " ")


def test_bar_shows_scene_chapter_and_book_counts_from_analysis(page: Page, server: ProseviewServer):
    open_scene(page, server, SCENE_REL)
    page.locator(BAR).wait_for(state="visible")
    scene_words, chapter_words, book_words = page.evaluate("""() => {
        const m = meta[paths[curIdx]];
        const chapter = paths.filter(p => (meta[p].chapter_id || meta[p].chapter) === (m.chapter_id || m.chapter))
            .reduce((sum, p) => sum + meta[p].words, 0);
        return [m.words, chapter, _getBookBaselineWords()];
    }""")
    text = _bar_text(page)
    assert f"{scene_words:,} words" in text
    assert f"Chapter {chapter_words:,}" in text
    assert f"Book {book_words:,}" in text
    # It sits in the scene page's own bottom-right corner.
    bar = page.locator(BAR).bounding_box()
    page_box = page.locator("#sceneModal .modal-content").bounding_box()
    assert abs((bar["y"] + bar["height"]) - (page_box["y"] + page_box["height"])) <= 1
    assert bar["x"] + bar["width"] <= page_box["x"] + page_box["width"] + 1
    # Hover: a sentence, the chapter's scene lengths with this scene marked,
    # the book against its goal, then short bullets of Analysis's numbers.
    page.mouse.move(bar["x"] + 20, bar["y"] + bar["height"] / 2)
    tip = page.locator(".word-stats-tip:not([hidden])")
    tip.wait_for(state="visible")
    text = tip.inner_text()
    assert text.startswith("This scene, counted the same way as Analysis.")
    assert "min to read" in text and "% dialogue" in text
    assert "typical scene in your book" in text
    scenes_in_chapter = page.evaluate("""() => {
        const m = meta[paths[curIdx]];
        return paths.filter(p => (meta[p].chapter_id || meta[p].chapter) === (m.chapter_id || m.chapter)).length;
    }""")
    assert tip.locator(".wst-bars rect:not(.wst-hit)").count() == scenes_in_chapter
    assert tip.locator(".wst-bars rect.is-current").count() == 1
    # It stays while the pointer is on it, and a click opens Analysis.
    box = tip.bounding_box()
    page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] - 4, steps=8)
    page.wait_for_timeout(600)
    assert tip.is_visible()
    tip.click()
    page.wait_for_selector("#sceneAnalysisPane:not([hidden])")
    assert page.locator(".word-stats-tip:not([hidden])").count() == 0


def test_a_scene_bar_in_the_tooltip_names_and_opens_that_scene(page: Page, server: ProseviewServer):
    open_scene(page, server, SCENE_REL)
    bar = page.locator(BAR)
    bar.wait_for(state="visible")
    box = bar.bounding_box()
    page.mouse.move(box["x"] + 20, box["y"] + box["height"] / 2)
    tip = page.locator(".word-stats-tip:not([hidden])")
    tip.wait_for(state="visible")
    hits = tip.locator(".wst-hit")
    current = page.evaluate("paths[curIdx]")
    other = next(i for i in range(hits.count())
                 if not tip.locator(".wst-bars rect:not(.wst-hit)").nth(i).evaluate("r => r.classList.contains('is-current')"))
    target = page.evaluate(f"""() => {{
        const m = meta[paths[curIdx]];
        return paths.filter(p => (meta[p].chapter_id || meta[p].chapter) === (m.chapter_id || m.chapter))[{other}];
    }}""")
    hits.nth(other).hover()
    assert page.evaluate(f"meta[{target!r}].title") in tip.locator(".wst-note").first.inner_text()
    hits.nth(other).click()
    page.wait_for_function(f"paths[curIdx] === {target!r}")
    assert target != current
    assert page.locator("#sceneAnalysisPane:not([hidden])").count() == 0


def test_chapter_and_book_open_outline_and_overview(page: Page, server: ProseviewServer):
    open_scene(page, server, SCENE_REL)
    page.locator(BAR).wait_for(state="visible")
    key = page.evaluate("(() => { const m = meta[paths[curIdx]]; return m.chapter_id || m.chapter; })()")
    page.locator(f"{BAR} [data-go='1']").hover()
    assert page.locator(f"{BAR} [data-go='1']").get_attribute("data-tip") == "Open this chapter in Outline."
    assert page.locator(".word-stats-tip:not([hidden])").count() == 0
    page.locator(f"{BAR} [data-go='1']").click()
    page.wait_for_function("location.hash === '#/tab/outline'")
    row = page.locator(f"#sceneTable tr.chapter-row[data-chapter-key='{key}']")
    _wait_until(lambda: row.evaluate("r => { const t = r.getBoundingClientRect().top; return t >= 0 && t < innerHeight / 2; }"))
    open_scene(page, server, SCENE_REL)
    page.locator(BAR).wait_for(state="visible")
    page.locator(f"{BAR} [data-go='2']").click()
    page.wait_for_function("location.hash === '#/tab/overview'")
    _wait_until(lambda: page.evaluate("document.querySelector('#tab-overview .progress-card').getBoundingClientRect().top < innerHeight / 2"))


def test_bar_counts_a_selection_and_live_edits_like_analysis(page: Page, server: ProseviewServer):
    open_scene(page, server, SCENE_REL)
    page.locator(BAR).wait_for(state="visible")
    page.evaluate("""() => {
        const p = document.querySelector('#sceneProseHost p');
        const range = document.createRange();
        range.selectNodeContents(p);
        getSelection().removeAllRanges();
        getSelection().addRange(range);
    }""")
    _wait_until(lambda: "words selected" in _bar_text(page))
    # All of the prose selected counts every word, TODOs and notes left out.
    total = page.evaluate("meta[paths[curIdx]].words")
    page.evaluate("""() => {
        const range = document.createRange();
        range.selectNodeContents(document.getElementById('sceneProseHost'));
        getSelection().removeAllRanges();
        getSelection().addRange(range);
    }""")
    _wait_until(lambda: f"{total:,} of {total:,} words selected" in _bar_text(page), message=_bar_text(page))
    # Selecting the frontmatter selects no prose: the bar keeps the scene's count.
    page.evaluate("""() => {
        const range = document.createRange();
        range.selectNodeContents(document.getElementById('sceneFrontmatter'));
        getSelection().removeAllRanges();
        getSelection().addRange(range);
    }""")
    _wait_until(lambda: "selected" not in _bar_text(page), message=_bar_text(page))
    page.evaluate("getSelection().removeAllRanges()")

    page.click("#sceneEditBtn")
    page.wait_for_function("window._pmEditMode === true")
    # The editor counts the same way as Analysis.
    assert page.evaluate("_countDocWords(_pmView.state.doc) === meta[paths[curIdx]].words")
    before = page.evaluate("meta[paths[curIdx]].words")
    # The pill's scene / book total gives way to the bar's.
    assert not page.locator("#sceneEditWordTotal").is_visible()
    page.locator("#sceneProseHost .ProseMirror p").first.click()
    page.keyboard.press("End")
    page.keyboard.type(" three more words")
    # The bar follows the editor's live count, with the chapter and book moving by as much.
    _wait_until(lambda: page.evaluate("_countDocWords(_pmView.state.doc)") > before)
    now = page.evaluate("_countDocWords(_pmView.state.doc)")
    _wait_until(lambda: f"{now:,} words" in _bar_text(page), message=_bar_text(page))
    page.click("#sceneEditBar .scene-edit-cancel")
    page.wait_for_function("window._pmEditMode === false")


def test_bar_on_a_markdown_file_and_hidden_elsewhere(page: Page, server: ProseviewServer):
    page.goto(f"{server.base_url}#/file/plans%2Fbook-plan.md", wait_until="load")
    page.locator(BAR).wait_for(state="visible")
    text = _bar_text(page)
    assert "words" in text and "characters" in text and "min read" in text
    assert "Chapter" not in text
    page.goto(f"{server.base_url}#/tab/overview", wait_until="load")
    _wait_until(lambda: not page.locator(BAR).is_visible())


def test_settings_switch_turns_the_bar_off_and_remembers(page: Page, server: ProseviewServer):
    open_scene(page, server, SCENE_REL)
    page.locator(BAR).wait_for(state="visible")
    page.evaluate("openSettings()")
    switch = page.locator("#settingWordStatsBar")
    assert switch.is_checked()
    switch.click(force=True)
    _wait_until(lambda: not page.locator(BAR).is_visible())
    page.reload(wait_until="load")
    page.wait_for_selector("#sceneProseHost .ProseMirror")
    assert not page.locator(BAR).is_visible()
    assert not page.locator("#settingWordStatsBar").is_checked()
