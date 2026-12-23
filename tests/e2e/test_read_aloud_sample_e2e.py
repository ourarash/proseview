"""Voice previews use the reading settings and share the speech lifecycle."""

import pytest

pytest.importorskip('playwright.sync_api')
from playwright.sync_api import expect

from .test_browser_e2e import open_scene, open_scene_appearance

pytestmark = pytest.mark.e2e_browser


@pytest.fixture
def speech_page(page, shared_server):
    # Headless browsers have no installed voices. Exercise the real controls
    # against the browser speech API contract, including cancellation callbacks.
    page.add_init_script("""(() => {
        const state = window.testSpeech = {utterances: [], current: null, paused: false};
        const voices = [
            {voiceURI: 'voice-a', name: 'Voice A', lang: 'en-US'},
            {voiceURI: 'voice-b', name: 'Voice B', lang: 'en-GB'},
        ];
        window.SpeechSynthesisUtterance = class {
            constructor(text) { this.text = text; this.voice = null; this.rate = 1; }
        };
        Object.defineProperty(window, 'speechSynthesis', {value: {
            getVoices: () => voices,
            addEventListener() {},
            speak(utterance) { state.utterances.push(utterance); state.current = utterance; },
            pause() { state.paused = true; },
            resume() { state.paused = false; },
            cancel() {
                const old = state.current;
                state.current = null;
                if (old && old.onerror) old.onerror({error: 'canceled'});
            },
        }});
        state.finish = error => {
            const old = state.current;
            state.current = null;
            if (error) old.onerror({error});
            else old.onend();
        };
    })()""")
    open_scene(page, shared_server)
    page.evaluate("selectTheme('graphite-dark')")
    open_scene_appearance(page)
    return page


def current_speech(page):
    return page.evaluate("""() => {
        const u = testSpeech.current;
        return u && {text: u.text, voice: u.voice && u.voice.voiceURI, lang: u.lang, rate: u.rate};
    }""")


def test_sample_previews_each_voice_at_selected_speed_and_recovers(speech_page):
    page = speech_page
    voice = page.locator('#readAloudVoice')
    button = page.locator('#readAloudSampleBtn')
    page.locator('#readAloudRate').focus()
    page.keyboard.press('ArrowRight')
    page.keyboard.press('ArrowRight')
    doc = page.locator('#sceneProseHost .ProseMirror').inner_text()
    sample = None

    for value, lang in [('voice-a', 'en-US'), ('voice-b', 'en-GB')]:
        voice.select_option(value)
        button.click()
        expect(button).to_have_text('■Stop sample')
        expect(button).to_have_attribute('aria-pressed', 'true')
        spoken = current_speech(page)
        assert spoken['voice'] == value and spoken['lang'] == lang
        assert spoken['rate'] == pytest.approx(1.2)
        assert 20 < len(spoken['text']) < 200
        if sample is not None:
            assert spoken['text'] == sample
        sample = spoken['text']
        page.evaluate('testSpeech.finish()')
        expect(button).to_contain_text('Play sample')
        expect(button).to_have_attribute('aria-pressed', 'false')

    voice.select_option('')
    button.focus()
    page.keyboard.press('Enter')
    assert current_speech(page)['voice'] is None
    page.evaluate("testSpeech.finish('synthesis-failed')")
    expect(button).to_contain_text('Play sample')
    expect(page.get_by_text('Voice sample stopped: the browser could not speak (synthesis-failed).')).to_be_visible()
    button.click()
    button.click()
    assert current_speech(page) is None
    expect(button).to_contain_text('Play sample')
    assert page.locator('#sceneProseHost .ProseMirror').inner_text() == doc


def test_sample_stops_on_settings_changes_dismissal_and_scene_playback(speech_page):
    page = speech_page
    button = page.locator('#readAloudSampleBtn')
    button.click()
    page.locator('#readAloudVoice').select_option('voice-b')
    assert current_speech(page) is None
    expect(button).to_contain_text('Play sample')
    button.click()
    page.locator('#readAloudRate').focus()
    page.keyboard.press('ArrowRight')
    assert current_speech(page) is None

    button.click()
    page.keyboard.press('Escape')
    assert current_speech(page) is None
    expect(page.locator('#sceneAppearanceMenu')).to_be_hidden()
    expect(page.locator('#sceneAppearanceBtn')).to_be_focused()
    expect(page.locator('#sceneModal')).to_be_visible()

    open_scene_appearance(page)
    button.click()
    page.locator('#sceneProseHost .ProseMirror p').first.click()
    assert current_speech(page) is None
    expect(page.locator('#sceneAppearanceMenu')).to_be_hidden()

    open_scene_appearance(page)
    button.click()
    sample = current_speech(page)['text']
    page.evaluate('startReadAloud()')
    assert current_speech(page)['text'] != sample
    expect(page.locator('#sceneReadAloudBtn')).to_have_attribute('aria-pressed', 'true')
    expect(button).to_have_attribute('aria-pressed', 'false')
    button.click()
    assert current_speech(page)['text'] == sample
    expect(page.locator('#sceneReadAloudBtn')).to_have_attribute('aria-pressed', 'false')
    # A late event from a canceled utterance must not clear the new preview.
    page.evaluate('testSpeech.utterances[0].onend()')
    expect(button).to_have_attribute('aria-pressed', 'true')
    page.evaluate("window.dispatchEvent(new Event('pagehide'))")
    assert current_speech(page) is None
    expect(button).to_have_attribute('aria-pressed', 'false')


@pytest.mark.parametrize('width,height,zoom', [(1500, 1000, 1), (390, 720, 1), (1000, 760, 2)])
def test_sample_controls_fit_the_appearance_menu(speech_page, tmp_path, width, height, zoom):
    page = speech_page
    page.set_viewport_size({'width': width, 'height': height})
    page.evaluate("""zoom => {
        document.body.style.zoom = String(zoom);
        if (zoom === 1 && innerWidth > 1000) {
            setSidebarOpen(true);
            openDiscuss(document.querySelector('#utilityTabCodex'));
        }
    }""", zoom)
    open_scene_appearance(page)
    button = page.locator('#readAloudSampleBtn')
    button.scroll_into_view_if_needed()
    button.click()
    expect(button).to_contain_text('Stop sample')
    assert button.evaluate("""el => {
        const r = el.getBoundingClientRect();
        const m = document.querySelector('#sceneAppearanceMenu').getBoundingClientRect();
        return r.left >= Math.max(0, m.left) && r.right <= Math.min(innerWidth, m.right)
            && r.top >= Math.max(0, m.top) && r.bottom <= Math.min(innerHeight, m.bottom)
            && el.scrollWidth <= el.clientWidth;
    }""")
    page.locator('#sceneAppearanceMenu').screenshot(path=tmp_path / 'voice-sample.png')
