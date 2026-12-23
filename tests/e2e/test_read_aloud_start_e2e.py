"""A calm paragraph cue selects where continuous scene playback begins."""

import re

import pytest

pytest.importorskip('playwright.sync_api')
from playwright.sync_api import expect

from .test_native_speech_e2e import native_page
from .test_read_aloud_continuous_e2e import finish_scene, scene_paragraphs
from .test_read_aloud_sample_e2e import current_speech, speech_page

pytestmark = pytest.mark.e2e_browser


def test_click_chooses_a_paragraph_and_reads_through_the_rest_after_scrolling(speech_page):
    page = speech_page
    page.keyboard.press('Escape')
    paragraphs = scene_paragraphs(page)
    target = page.locator('#sceneProseHost .ProseMirror p').nth(2)
    before = page.evaluate('serializeSceneEditorMarkdown()')
    target.click()
    expect(target).to_have_class(re.compile(r'\bread-aloud-start-paragraph\b'))
    assert page.locator('.read-aloud-start-paragraph').count() == 1
    assert page.locator('.read-aloud-start-marker').count() == 0
    assert page.evaluate('serializeSceneEditorMarkdown()') == before
    assert target.evaluate('el => el.getAnimations().length') == 1
    page.wait_for_function("document.querySelector('.read-aloud-start-paragraph').getAnimations().length === 0")
    assert target.evaluate("el => getComputedStyle(el).backgroundColor") == 'rgba(0, 0, 0, 0)'

    page.locator('#sceneProseHost .ProseMirror p').last.scroll_into_view_if_needed()
    page.keyboard.press('r')
    spoken = ' '.join(finish_scene(page).split())
    assert spoken == ' '.join(' '.join(paragraphs[2:]).split())
    assert page.evaluate('serializeSceneEditorMarkdown()') == before


@pytest.mark.parametrize('paused', [False, True])
def test_clicking_another_paragraph_moves_the_cue_and_stops_current_playback(speech_page, paused):
    page = speech_page
    page.keyboard.press('Escape')
    paragraphs = page.locator('#sceneProseHost .ProseMirror p')
    paragraphs.nth(1).click()
    page.keyboard.press('r')
    assert current_speech(page) is not None
    if paused:
        page.keyboard.press('r')
    paragraphs.nth(3).click()
    assert current_speech(page) is None
    expect(paragraphs.nth(1)).not_to_have_class(re.compile(r'\bread-aloud-start-paragraph\b'))
    expect(paragraphs.nth(3)).to_have_class(re.compile(r'\bread-aloud-start-paragraph\b'))
    page.keyboard.press('r')
    assert ' '.join(finish_scene(page).split()) == ' '.join(' '.join(scene_paragraphs(page)[3:]).split())


def test_selection_editing_and_scene_navigation_do_not_keep_an_old_start(speech_page):
    page = speech_page
    page.keyboard.press('Escape')
    paragraphs = page.locator('#sceneProseHost .ProseMirror p')
    paragraphs.nth(2).click()
    paragraphs.first.select_text()
    page.wait_for_function('!_pmView.state.selection.empty')
    page.locator('#sceneReadAloudBtn').click()
    assert ' '.join(finish_scene(page).split()) == ' '.join(scene_paragraphs(page)[0].split())

    page.locator('#sceneEditBtn').click()
    expect(page.locator('.read-aloud-start-paragraph')).to_have_count(0)
    paragraphs.nth(3).click()
    expect(page.locator('.read-aloud-start-paragraph')).to_have_count(0)
    page.keyboard.press('Escape')
    page.evaluate("openSceneModal('ch01/02-walk.md')")
    page.wait_for_function("_pmViewPath === 'ch01/02-walk.md'")
    expect(page.locator('.read-aloud-start-paragraph')).to_have_count(0)
    page.evaluate("openSceneModal('ch01/01-opening.md')")
    page.wait_for_function("_pmViewPath === 'ch01/01-opening.md'")
    expect(page.locator('.read-aloud-start-paragraph')).to_have_count(0)


def test_reading_start_reduced_motion_uses_a_static_soft_highlight(speech_page):
    page = speech_page
    page.keyboard.press('Escape')
    page.emulate_media(reduced_motion='reduce')
    target = page.locator('#sceneProseHost .ProseMirror p').nth(1)
    target.click()
    assert target.evaluate('el => el.getAnimations().length') == 0
    assert target.evaluate("el => getComputedStyle(el).backgroundColor") != 'rgba(0, 0, 0, 0)'
    assert target.evaluate("el => getComputedStyle(el).outlineStyle") == 'none'
    page.keyboard.press('r')
    assert current_speech(page) is not None


@pytest.mark.parametrize('width,height,zoom', [(1500, 1000, 1), (390, 720, 1), (1000, 760, 2)])
def test_reading_start_highlight_keeps_the_paragraph_layout(speech_page, tmp_path, width, height, zoom):
    page = speech_page
    page.keyboard.press('Escape')
    page.set_viewport_size({'width': width, 'height': height})
    page.evaluate("""zoom => {
        document.body.style.zoom = String(zoom);
        if (zoom === 1 && innerWidth > 1000) {
            setSidebarOpen(true);
            openDiscuss(document.querySelector('#utilityTabCodex'));
        }
    }""", zoom)
    target = page.locator('#sceneProseHost .ProseMirror p').nth(2)
    target.scroll_into_view_if_needed()
    before = target.bounding_box()
    target.click()
    after = target.bounding_box()
    assert before['width'] == pytest.approx(after['width'])
    assert before['height'] == pytest.approx(after['height'])
    assert target.evaluate("""el => {
        const r = el.getBoundingClientRect();
        return r.left >= 0 && r.right <= innerWidth && el.scrollWidth <= el.clientWidth;
    }""")
    if width == 1500:
        for theme in ('light', 'dark', 'docsify', 'hopscotch', 'graphite-light', 'graphite-dark'):
            page.evaluate('theme => selectTheme(theme)', theme)
            assert target.evaluate("el => getComputedStyle(el).outlineStyle") == 'none'
        page.evaluate('window.getSelection().removeAllRanges()')
        target.click(position={'x': 10, 'y': 10})
    target.evaluate("el => el.getAnimations().forEach(a => { a.currentTime = 150; a.pause(); })")
    page.screenshot(path=tmp_path / 'read-from-paragraph.png')


@pytest.mark.parametrize('engine', ['say', 'kokoro'])
def test_chosen_start_is_shared_by_local_engines(native_page, engine):
    page, requests = native_page
    page.keyboard.press('Escape')
    paragraphs = scene_paragraphs(page)
    page.locator('#sceneProseHost .ProseMirror p').nth(2).click()
    page.evaluate('engine => setReadAloudEngine(engine)', engine)
    page.keyboard.press('r')
    for index in range(len(paragraphs) - 2):
        page.wait_for_function('count => testAudio.played.length === count', arg=index + 1)
        page.evaluate('testAudio.instances[testAudio.instances.length - 1].finish()')
    expect(page.locator('#sceneReadAloudBtn')).to_have_attribute('aria-pressed', 'false')
    assert [part['text'] for part in requests['audio']] == paragraphs[2:]
