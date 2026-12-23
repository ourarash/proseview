"""Scene playback survives browser callbacks and stale reading selections."""

import pytest

pytest.importorskip('playwright.sync_api')
from playwright.sync_api import expect

from .test_read_aloud_sample_e2e import current_speech, speech_page

pytestmark = pytest.mark.e2e_browser


def scene_paragraphs(page):
    # Read manuscript text without the editor's bookmark and source controls.
    return page.evaluate("""() => {
        const paragraphs = [];
        _pmView.state.doc.descendants(node => {
            if (node.type.name === 'paragraph') paragraphs.push(node.textContent);
        });
        return paragraphs;
    }""")


def finish_scene(page):
    spoken = []
    for _ in range(100):
        page.wait_for_function("""() => testSpeech.current
            || document.querySelector('#sceneReadAloudBtn').getAttribute('aria-pressed') === 'false'""")
        speech = current_speech(page)
        if speech is None:
            return ' '.join(spoken)
        spoken.append(speech['text'])
        page.evaluate('testSpeech.finish()')
    pytest.fail('Read aloud did not finish the scene')


@pytest.mark.parametrize('editing', [False, True])
def test_collapsed_browser_selection_does_not_reuse_an_old_paragraph(speech_page, editing):
    page = speech_page
    page.keyboard.press('Escape')
    if editing:
        page.locator('#sceneEditBtn').click()
    paragraphs = scene_paragraphs(page)
    # Keep focus outside the editor so it does not restore its selection.
    page.locator('#sceneReadAloudBtn').focus()
    page.evaluate("""() => {
        // A stored editor selection can outlive the selection visible to a
        // reader, for example after using another control in the workspace.
        let from;
        _pmView.state.doc.descendants((node, pos) => {
            if (from === undefined && node.type.name === 'paragraph') from = pos + 1;
        });
        const paragraph = _pmView.state.doc.nodeAt(from - 1);
        _pmView.dispatch(_pmView.state.tr.setSelection(
            window._PM.TextSelection.create(_pmView.state.doc, from, from + paragraph.content.size)));
        window.getSelection().removeAllRanges();
    }""")
    page.locator('#sceneReadAloudBtn').click()
    spoken = finish_scene(page)
    # Editing continues from the caret (the old selection's end); reading
    # mode begins with the first paragraph on screen.
    for paragraph in paragraphs[1:] if editing else paragraphs:
        assert ' '.join(paragraph.split()) in ' '.join(spoken.split())
    expect(page.locator('#sceneReadAloudBtn')).to_have_attribute('aria-pressed', 'false')


@pytest.mark.parametrize('editing', [False, True])
def test_active_selection_still_reads_only_the_selected_passage(speech_page, editing):
    page = speech_page
    page.keyboard.press('Escape')
    if editing:
        page.locator('#sceneEditBtn').click()
    paragraph = page.locator('#sceneProseHost .ProseMirror p').first
    text = scene_paragraphs(page)[0]
    paragraph.select_text()
    page.wait_for_function('!_pmView.state.selection.empty')
    page.locator('#sceneReadAloudBtn').click()
    assert ' '.join(finish_scene(page).split()) == ' '.join(text.split())


def test_browser_speech_survives_gc_and_continues_after_each_end_event(speech_page):
    page = speech_page
    page.keyboard.press('Escape')
    page.locator('#sceneReadAloudBtn').click()
    page.evaluate("""() => {
        // Some browser speech engines don't retain the JS utterance or accept
        // another speak() call until the previous end callback returns.
        const speak = speechSynthesis.speak;
        speechSynthesis.speak = utterance => {
            if (!testSpeech.finishing) speak(utterance);
        };
        const finish = testSpeech.finish;
        testSpeech.finish = () => {
            testSpeech.finishing = true;
            try { finish(); } finally { testSpeech.finishing = false; }
        };
    }""")
    cdp = page.context.new_cdp_session(page)
    for _ in range(3):
        page.evaluate("""() => {
            testSpeech.weak = new WeakRef(testSpeech.current);
            testSpeech.current = null;
            testSpeech.utterances.length = 0;
        }""")
        cdp.send('HeapProfiler.collectGarbage')
        assert page.evaluate('!!testSpeech.weak.deref()'), 'The active utterance was collected before its end event'
        page.evaluate('testSpeech.current = testSpeech.weak.deref(); testSpeech.finish()')
        page.wait_for_function('!!testSpeech.current')
    cdp.detach()
    spoken = finish_scene(page)
    last = scene_paragraphs(page)[-1]
    assert ' '.join(last.split()) in ' '.join(spoken.split())


def test_read_aloud_shortcut_starts_pauses_resumes_and_ignores_typing(speech_page):
    page = speech_page
    page.keyboard.press('Escape')
    button = page.locator('#sceneReadAloudBtn')
    expect(button).to_have_attribute('aria-keyshortcuts', 'R')
    page.keyboard.down('r')
    expect(button).to_have_attribute('aria-pressed', 'true')
    page.keyboard.down('r')  # Holding the key must not toggle playback repeatedly.
    expect(button).to_have_attribute('aria-pressed', 'true')
    page.keyboard.up('r')
    page.keyboard.press('r')
    expect(button).to_have_attribute('aria-label', 'Resume reading aloud (R). Stop (Esc).')
    assert page.evaluate('testSpeech.paused')
    assert current_speech(page) is not None

    page.keyboard.press('r')
    assert not page.evaluate('testSpeech.paused')
    page.keyboard.press('Escape')
    expect(button).to_have_attribute('aria-pressed', 'false')

    page.locator('#sceneEditBtn').click()
    editor = page.locator('#sceneProseHost .ProseMirror')
    editor.click()
    page.keyboard.press('r')
    assert current_speech(page) is None
    expect(button).to_have_attribute('aria-pressed', 'false')


def test_shortcut_leaves_forms_dialogs_and_other_views_alone(speech_page):
    page = speech_page
    page.keyboard.press('Escape')
    page.evaluate('openSettings()')
    page.locator('#setting_target_words').focus()
    page.keyboard.press('r')
    assert current_speech(page) is None
    page.keyboard.press('Escape')
    page.locator('#sceneAppearanceBtn').click()
    page.locator('#readAloudVoice').focus()
    page.keyboard.press('r')
    assert current_speech(page) is None
    page.keyboard.press('Escape')
    page.evaluate('closeSceneModal()')
    page.keyboard.press('r')
    assert current_speech(page) is None


def test_stop_cancels_the_next_sentence_and_unexpected_interruption_can_restart(speech_page):
    page = speech_page
    page.keyboard.press('Escape')
    button = page.locator('#sceneReadAloudBtn')
    button.click()
    count = page.evaluate('testSpeech.utterances.length')
    page.evaluate('testSpeech.finish(); stopReadAloud()')
    page.evaluate('() => new Promise(resolve => setTimeout(resolve, 0))')
    assert current_speech(page) is None
    assert page.evaluate('testSpeech.utterances.length') == count
    expect(button).to_have_attribute('aria-pressed', 'false')

    page.keyboard.press('r')
    page.evaluate("testSpeech.finish('interrupted')")
    expect(button).to_have_attribute('aria-pressed', 'false')
    page.keyboard.press('r')
    assert current_speech(page) is not None
    page.keyboard.press('Escape')
    assert current_speech(page) is None
