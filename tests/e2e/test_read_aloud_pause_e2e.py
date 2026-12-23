"""Pause preserves the current speech/audio, including preparation races."""

import pytest

pytest.importorskip('playwright.sync_api')
from playwright.sync_api import expect

from .test_browser_e2e import open_scene_appearance
from .test_native_speech_e2e import native_page, wav_bytes
from .test_read_aloud_sample_e2e import current_speech, speech_page

pytestmark = pytest.mark.e2e_browser


def choose_paragraph(page):
    page.keyboard.press('Escape')
    page.locator('#sceneProseHost .ProseMirror p').nth(2).click()


def test_browser_pause_resumes_the_same_utterance_and_escape_resets(speech_page, tmp_path):
    page = speech_page
    choose_paragraph(page)
    button = page.locator('#sceneReadAloudBtn')
    page.keyboard.press('r')
    first = current_speech(page)['text']
    page.evaluate('testSpeech.saved = testSpeech.current')
    page.keyboard.press('r')
    assert page.evaluate('testSpeech.paused && testSpeech.current === testSpeech.saved')
    expect(button).to_have_attribute('aria-label', 'Resume reading aloud (R). Stop (Esc).')
    page.locator('#sceneModal .modal-header').screenshot(path=tmp_path / 'reading-paused.png')
    button.click()
    assert page.evaluate('!testSpeech.paused && testSpeech.current === testSpeech.saved')
    assert page.evaluate('testSpeech.utterances.length') == 1
    page.evaluate('testSpeech.finish()')
    page.wait_for_function('testSpeech.current && testSpeech.current !== testSpeech.saved')
    assert current_speech(page)['text'] != first
    page.keyboard.press('r')
    page.keyboard.press('Escape')
    assert current_speech(page) is None and not page.evaluate('testSpeech.paused')
    page.keyboard.press('r')
    assert current_speech(page)['text'] == first


def test_pause_between_browser_sentences_does_not_start_the_next_one(speech_page):
    page = speech_page
    choose_paragraph(page)
    page.keyboard.press('r')
    first = current_speech(page)['text']
    page.evaluate("""() => {
        testSpeech.finish();
        document.body.dispatchEvent(new KeyboardEvent('keydown', {key: 'r', bubbles: true}));
    }""")
    page.evaluate('() => new Promise(resolve => setTimeout(resolve, 0))')
    assert current_speech(page) is None
    assert page.evaluate('testSpeech.utterances.length') == 1
    page.keyboard.press('r')
    assert current_speech(page)['text'] != first


def test_starting_a_sample_clears_a_paused_browser_session(speech_page):
    page = speech_page
    choose_paragraph(page)
    page.keyboard.press('r')
    text = current_speech(page)['text']
    page.keyboard.press('r')
    open_scene_appearance(page)
    page.locator('#readAloudSampleBtn').click()
    assert not page.evaluate('testSpeech.paused')
    assert current_speech(page)['text'] != text
    expect(page.locator('#readAloudSampleBtn')).to_contain_text('Stop sample')


@pytest.mark.parametrize('engine', ['say', 'kokoro'])
def test_local_audio_resumes_at_the_same_time_without_regenerating(native_page, engine):
    page, requests = native_page
    page.locator('#readAloudEngine').select_option(engine)
    choose_paragraph(page)
    page.keyboard.press('r')
    page.wait_for_function('_readAloud && _readAloud.startupMs !== undefined && _readAloud.urls.size === 2')
    page.evaluate('window.savedReading = _readAloud; _readAloud.audio.currentTime = 0.37')
    count = len(requests['audio'])
    page.keyboard.press('r')
    assert page.evaluate('_readAloud === savedReading && _readAloud.audio.paused && _readAloud.audio.currentTime === 0.37')
    assert not requests['cancel']
    assert page.evaluate('testAudio.revoked.length') == 0
    page.keyboard.press('r')
    page.wait_for_function('testAudio.played.length === 2')
    assert page.evaluate('_readAloud === savedReading && !_readAloud.audio.paused && _readAloud.audio.currentTime === 0.37')
    assert len(requests['audio']) == count
    assert page.evaluate('testAudio.played[0] === testAudio.played[1]')
    page.evaluate('savedReading.audio.finish()')
    page.wait_for_function('testAudio.played.length === 3')
    assert page.evaluate('_readAloud.index') == 1
    page.keyboard.press('r')
    page.keyboard.press('Escape')
    expect(page.locator('#sceneReadAloudBtn')).to_have_attribute('aria-pressed', 'false')
    assert page.evaluate('savedReading.canceled && savedReading.audio.paused')


@pytest.mark.parametrize('resume_before_ready', [False, True])
def test_pause_while_preparing_never_autoplays_or_duplicates_the_request(native_page, resume_before_ready):
    page, _ = native_page
    pending = []
    def hold(route):
        pending.append(route)
    page.route('**/api/read-aloud/audio', hold)
    page.locator('#readAloudEngine').select_option('say')
    choose_paragraph(page)
    with page.expect_request('**/api/read-aloud/audio'):
        page.keyboard.press('r')
    page.keyboard.press('r')
    assert len(pending) == 1
    if resume_before_ready:
        page.keyboard.press('r')
    assert page.evaluate('testAudio.played.length') == 0
    page.unroute('**/api/read-aloud/audio', hold)
    pending[0].fulfill(content_type='audio/wav', body=wav_bytes())
    if not resume_before_ready:
        page.wait_for_function('_readAloud && !_readAloud.loading')
        assert page.evaluate('testAudio.played.length') == 0
        expect(page.locator('#sceneReadAloudBtn')).to_have_attribute('aria-label', 'Resume reading aloud (R). Stop (Esc).')
        page.keyboard.press('r')
    page.wait_for_function('testAudio.played.length === 1')
    assert len(pending) == 1


def test_late_play_rejection_after_pause_does_not_interrupt_a_resume(native_page):
    page, _ = native_page
    page.evaluate("""() => {
        const play = Audio.prototype.play;
        Audio.prototype.play = function() {
            if (this.src.startsWith('blob:') && !testAudio.rejectFirst) {
                return new Promise((resolve, reject) => testAudio.rejectFirst = reject);
            }
            return play.call(this);
        };
    }""")
    page.locator('#readAloudEngine').select_option('say')
    choose_paragraph(page)
    page.keyboard.press('r')
    page.wait_for_function('!!testAudio.rejectFirst')
    page.keyboard.press('r')
    page.keyboard.press('r')
    page.wait_for_function('testAudio.played.length === 1')
    page.evaluate("testAudio.rejectFirst(new DOMException('Paused', 'AbortError'))")
    page.evaluate('() => Promise.resolve()')
    assert page.evaluate("_readAloud.engine === 'say' && !_readAloud.paused && !_readAloud.audio.paused")
    assert current_speech(page) is None


@pytest.mark.allow_http_errors('/api/read-aloud/audio')
def test_local_failure_while_paused_waits_for_resume_before_browser_speech(native_page):
    page, _ = native_page
    pending = []
    page.route('**/api/read-aloud/audio', lambda route: pending.append(route))
    page.locator('#readAloudEngine').select_option('say')
    choose_paragraph(page)
    with page.expect_request('**/api/read-aloud/audio'):
        page.keyboard.press('r')
    page.keyboard.press('r')
    pending[0].fulfill(status=503, json={'ok': False})
    page.wait_for_function('_readAloud && !_readAloud.engine && _readAloud.paused')
    assert current_speech(page) is None
    page.keyboard.press('r')
    assert current_speech(page) is not None
