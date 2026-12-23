"""The optional speech engines share playback, cancellation and browser fallback."""
from io import BytesIO
import os
import wave

import pytest

pytest.importorskip('playwright.sync_api')
from playwright.sync_api import expect

from .test_browser_e2e import open_scene, open_scene_appearance

pytestmark = [pytest.mark.e2e_browser, pytest.mark.allow_http_errors('/api/read-aloud/audio')]

CAPABILITIES = {'ok': True, 'engines': {
    'say': {'available': True, 'voices': [
        {'id': 'Samantha', 'name': 'Samantha', 'lang': 'en-US'},
        {'id': 'Daniel', 'name': 'Daniel', 'lang': 'en-GB'},
    ]},
    'kokoro': {'available': True, 'voices': [
        {'id': 'af_heart', 'name': 'af_heart', 'lang': 'en-US'},
        {'id': 'bf_emma', 'name': 'bf_emma', 'lang': 'en-GB'},
    ]},
}}


def wav_bytes():
    target = BytesIO()
    with wave.open(target, 'wb') as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(22050)
        wav.writeframes(b'\x00\x00' * 22050)
    return target.getvalue()


def install_media(page, fake_audio=True):
    page.add_init_script("""(() => {
        const state = window.testSpeech = {utterances: [], current: null, paused: false};
        window.SpeechSynthesisUtterance = class {
            constructor(text) { this.text = text; this.voice = null; this.rate = 1; }
        };
        Object.defineProperty(window, 'speechSynthesis', {value: {
            getVoices: () => [{voiceURI:'browser-samantha', name:'Samantha', lang:'en-US'}],
            addEventListener() {},
            speak(u) { state.utterances.push(u); state.current = u; },
            pause() { state.paused = true; },
            resume() { state.paused = false; },
            cancel() { const u = state.current; state.current = null; if (u && u.onerror) u.onerror({error:'canceled'}); },
        }});
    })()""")
    if fake_audio:
        page.add_init_script("""(() => {
            const state = window.testAudio = {instances:[], played:[], revoked:[], reject:false};
            window.Audio = class {
                constructor() { state.instances.push(this); this.paused = true; this.src = ''; this.currentTime = 0; }
                play() {
                    if (this.src.startsWith('blob:')) {
                        if (state.reject) return Promise.reject(new Error('Playback failed'));
                        state.played.push(this.src);
                    }
                    this.paused = false;
                    return Promise.resolve();
                }
                pause() { this.paused = true; }
                removeAttribute(name) { if (name === 'src') this.src = ''; }
                load() {}
                finish() { this.paused = true; if (this.onended) this.onended(); }
            };
            const revoke = URL.revokeObjectURL.bind(URL);
            URL.revokeObjectURL = url => { state.revoked.push(url); revoke(url); };
        })()""")


@pytest.fixture
def native_page(page, shared_server):
    requests = {'audio': [], 'cancel': []}
    install_media(page)
    page.route('**/api/read-aloud/voices', lambda route: route.fulfill(json=CAPABILITIES))

    def audio(route):
        requests['audio'].append(route.request.post_data_json)
        route.fulfill(content_type='audio/wav', body=wav_bytes())

    def cancel(route):
        requests['cancel'].append(route.request.post_data_json)
        route.fulfill(json={'ok': True})

    page.route('**/api/read-aloud/audio', audio)
    page.route('**/api/read-aloud/cancel', cancel)
    open_scene(page, shared_server)
    page.wait_for_function("document.querySelector('#readAloudEngine').options.length === 3")
    page.evaluate("selectTheme('graphite-dark')")
    open_scene_appearance(page)
    return page, requests


def test_both_local_engines_preview_with_independent_voice_settings(native_page):
    page, requests = native_page
    page.locator('#readAloudVoice').select_option('browser-samantha')
    for engine, voice in [('say', 'Daniel'), ('kokoro', 'bf_emma')]:
        page.locator('#readAloudEngine').select_option(engine)
        page.locator('#readAloudVoice').select_option(voice)
        page.locator('#readAloudRate').fill('1.2')
        page.locator('#readAloudSampleBtn').click()
        page.wait_for_function('_readAloudSample && _readAloudSample.startupMs !== undefined')
        expect(page.locator('#readAloudSampleBtn')).to_have_attribute('aria-busy', 'false')
        assert requests['audio'][-1]['engine'] == engine
        assert requests['audio'][-1]['voice'] == voice
        assert requests['audio'][-1]['rate'] == 1.2
        assert not page.evaluate('testSpeech.utterances.length')
        assert page.evaluate('testAudio.played.length') > 0
        page.locator('#readAloudSampleBtn').click()
        expect(page.locator('#readAloudSampleBtn')).to_contain_text('Play sample')
        assert page.evaluate('testAudio.instances.at(-1).paused')
    page.locator('#readAloudEngine').select_option('say')
    expect(page.locator('#readAloudVoice')).to_have_value('Daniel')
    page.locator('#readAloudEngine').select_option('browser')
    expect(page.locator('#readAloudVoice')).to_have_value('browser-samantha')
    page.wait_for_function('testAudio.revoked.length === 2')


def test_paragraph_chunks_preserve_selection(native_page):
    page, _ = native_page
    result = page.evaluate("""() => {
        const schema = _pmView.state.schema;
        const sentence = 'One sentence. Another sentence with a longer phrase. ';
        const text = sentence.repeat(70);
        const doc = schema.node('doc', null, [schema.node('paragraph', null, schema.text(text)),
            schema.node('paragraph', null, schema.text('The next paragraph. More text.'))]);
        const from = 5, to = text.length - 7;
        const chunks = _readAloudParagraphQueue(doc, from, to);
        return {chunks, to, expected: doc.textBetween(from, to), actual: chunks.map(c => c.text).join(' '),
            whole: _readAloudParagraphQueue(doc, 0, doc.content.size)};
    }""")
    assert result['actual'] == result['expected'].strip()
    assert all(len(chunk['text']) <= 1200 for chunk in result['chunks'])
    assert result['whole'][-1]['text'] == 'The next paragraph. More text.'
    assert result['chunks'][0]['from'] == 5
    assert result['chunks'][-1]['to'] == result['to']
    assert page.evaluate("""() => {
        const schema = _pmView.state.schema;
        const text = 'x' + String.fromCodePoint(0x1F642).repeat(1400);
        const doc = schema.node('doc', null, [schema.node('paragraph', null, schema.text(text))]);
        const chunks = _readAloudParagraphQueue(doc, 0, doc.content.size);
        // A bounded chunk must not turn a valid character into an invalid UTF-8 request.
        return chunks.every(c => c.text.isWellFormed()) && chunks.map(c => c.text).join('') === text;
    }""")


def test_stop_cancels_playback_prefetch_and_late_callbacks(native_page):
    page, requests = native_page
    page.locator('#readAloudEngine').select_option('say')
    page.evaluate('closeSceneToolbarMenus(); startReadAloud()')
    page.wait_for_function('_readAloud && _readAloud.urls.size === 2')
    page.evaluate('() => { window.oldReading = _readAloud; window.oldEnd = _readAloud.audio.onended; }')
    page.keyboard.press('Escape')
    page.wait_for_function('oldReading.canceled && oldReading.audio.paused')
    expect(page.locator('#sceneReadAloudBtn')).to_have_attribute('aria-pressed', 'false')
    expect(page.locator('#sceneModal')).to_be_visible()
    assert page.evaluate('oldReading.urls.size === 0 && oldReading.requests.size === 0')
    assert len(page.evaluate('testAudio.revoked')) == 2
    page.wait_for_timeout(100)
    assert requests['cancel'][-1]['session'] == page.evaluate('oldReading.session')
    page.evaluate('startReadAloud()')
    page.wait_for_function('_readAloud && _readAloud.startupMs !== undefined')
    page.evaluate('oldEnd()')
    assert page.evaluate('_readAloud.session !== oldReading.session && _readAloud.index === 0')
    page.evaluate("openSceneModal('ch01/02-walk.md')")
    page.wait_for_function('_readAloud === null')
    assert page.evaluate('testAudio.instances.at(-1).paused')


def test_stop_while_preparing_discards_an_uncancelable_late_response(native_page):
    page, _ = native_page
    page.locator('#readAloudEngine').select_option('kokoro')
    page.evaluate("""() => {
        const original = fetch;
        window.pendingAudio = [];
        window.fetch = (url, options) => url === '/api/read-aloud/audio'
            ? new Promise(resolve => pendingAudio.push({resolve, signal: options.signal}))
            : original(url, options);
    }""")
    page.locator('#readAloudSampleBtn').click()
    expect(page.locator('#readAloudSampleBtn')).to_have_attribute('aria-busy', 'true')
    page.locator('#readAloudSampleBtn').click()
    assert page.evaluate('pendingAudio[0].signal.aborted')
    page.evaluate("pendingAudio[0].resolve(new Response(new Blob(['late audio'], {type:'audio/wav'})))")
    page.wait_for_timeout(100)
    assert page.evaluate('testAudio.played.length === 0 && testSpeech.utterances.length === 0')
    page.locator('#readAloudSampleBtn').click()
    assert page.evaluate('pendingAudio.length') == 2
    page.locator('#readAloudEngine').select_option('browser')
    assert page.evaluate('pendingAudio[1].signal.aborted')
    expect(page.locator('#readAloudSampleBtn')).to_contain_text('Play sample')


@pytest.mark.parametrize('failure', ['http', 'playback', 'decode'])
def test_native_failure_recovers_with_browser_speech(native_page, failure):
    page, requests = native_page
    page.locator('#readAloudEngine').select_option('say')
    if failure == 'http':
        page.route('**/api/read-aloud/audio', lambda route: route.fulfill(status=503, json={'ok':False}))
    elif failure == 'playback':
        page.evaluate('testAudio.reject = true')
    page.evaluate('startReadAloud()')
    if failure == 'decode':
        page.wait_for_function('_readAloud && _readAloud.startupMs !== undefined')
        page.evaluate('_readAloud.audio.onerror()')
    page.wait_for_function('_readAloud && !_readAloud.engine && testSpeech.current')
    expect(page.locator('#readAloudEngine')).to_have_value('browser')
    expect(page.get_by_text('Local audio failed. Continuing with browser speech from this paragraph.')).to_be_visible()
    assert page.evaluate('_readAloud.index') == 0
    page.evaluate('stopReadAloud()')
    page.evaluate('startReadAloud()')
    assert page.evaluate('!!testSpeech.current && !_readAloud.engine')
    assert requests['cancel'] or failure == 'http'


def test_windows_ignores_saved_local_engine_and_keeps_browser_reader(page, shared_server):
    install_media(page)
    page.add_init_script("localStorage.setItem('proseview-read-aloud-engine','say')")
    unavailable = {'available': False, 'voices': []}
    page.route('**/api/read-aloud/voices', lambda route: route.fulfill(json={
        'ok': True, 'engines': {'say': unavailable, 'kokoro': unavailable}}))
    page.route('**/api/read-aloud/audio', lambda _: pytest.fail('Windows tried a local engine'))
    open_scene(page, shared_server)
    open_scene_appearance(page)
    expect(page.locator('#readAloudEngineField')).to_be_hidden()
    page.locator('#readAloudSampleBtn').click()
    assert page.evaluate('!!testSpeech.current')
    page.locator('#readAloudSampleBtn').click()
    page.evaluate('startReadAloud()')
    assert page.evaluate('!!testSpeech.current && !_readAloud.engine')


def test_settings_and_scene_controls_share_saved_engine_voice_speed_and_preview(native_page):
    page, _ = native_page
    page.evaluate("closeSceneToolbarMenus(); openSettings(); selectSettingsTab('appearance')")
    page.locator('#settingsReadAloudEngine').select_option('kokoro')
    page.locator('#settingsReadAloudVoice').select_option('bf_emma')
    page.locator('#settingsReadAloudRate').fill('1.4')
    expect(page.locator('#readAloudEngine')).to_have_value('kokoro')
    expect(page.locator('#readAloudVoice')).to_have_value('bf_emma')
    expect(page.locator('#readAloudRate')).to_have_value('1.4')
    page.locator('#settingsReadAloudSampleBtn').click()
    page.wait_for_function('_readAloudSample && _readAloudSample.startupMs !== undefined')
    expect(page.locator('#settingsReadAloudSampleBtn')).to_contain_text('Stop sample')
    page.keyboard.press('Escape')
    expect(page.locator('#settingsDialog')).to_be_visible()
    expect(page.locator('#settingsReadAloudSampleBtn')).to_contain_text('Play sample')
    page.locator('#settingsReadAloudSampleBtn').click()
    page.locator('#settingsTabGeneral').click()
    assert page.evaluate('_readAloudSample === null && testAudio.instances.at(-1).paused')
    page.locator('#settingsTabAppearance').click()
    page.locator('#settingsReadAloudSampleBtn').click()
    page.evaluate('closeSettings()')
    assert page.evaluate('_readAloudSample === null')
    page.reload(wait_until='load')
    page.wait_for_function("document.querySelector('#readAloudEngine').options.length === 3")
    expect(page.locator('#settingsReadAloudEngine')).to_have_value('kokoro')
    expect(page.locator('#settingsReadAloudVoice')).to_have_value('bf_emma')
    expect(page.locator('#settingsReadAloudRate')).to_have_value('1.4')


@pytest.mark.parametrize('width,height,zoom', [(1500, 1000, 1), (390, 720, 1), (1000, 760, 2)])
def test_native_settings_work_without_an_open_scene(native_page, tmp_path, width, height, zoom):
    page, _ = native_page
    page.set_viewport_size({'width': width, 'height': height})
    page.evaluate("""zoom => {
        closeSceneToolbarMenus();
        closeSceneModal();
        document.body.style.zoom = String(zoom);
        openSettings();
        selectSettingsTab('appearance');
    }""", zoom)
    page.locator('#settingsReadAloudEngine').select_option('kokoro')
    page.locator('#settingsReadAloudVoice').select_option('bf_emma')
    button = page.locator('#settingsReadAloudSampleBtn')
    button.focus()
    page.keyboard.press('Enter')
    page.wait_for_function('_readAloudSample && _readAloudSample.startupMs !== undefined')
    expect(button).to_contain_text('Stop sample')
    assert button.evaluate("""el => {
        const r=el.getBoundingClientRect(), dialog=document.querySelector('#settingsDialog').getBoundingClientRect();
        return r.left >= Math.max(0,dialog.left) && r.right <= Math.min(innerWidth,dialog.right)
            && r.top >= Math.max(0,dialog.top) && r.bottom <= Math.min(innerHeight,dialog.bottom);
    }""")
    page.locator('#settingsDialog').screenshot(path=tmp_path / 'settings-native-speech.png')
    page.keyboard.press('Escape')
    expect(button).to_contain_text('Play sample')
    expect(page.locator('#settingsDialog')).to_be_visible()


@pytest.mark.parametrize('width,height,zoom', [(1500, 1000, 1), (390, 720, 1), (1000, 760, 2)])
def test_native_controls_remain_reachable_with_panes_and_zoom(native_page, tmp_path, width, height, zoom):
    page, _ = native_page
    page.set_viewport_size({'width': width, 'height': height})
    page.evaluate("""zoom => {
        document.body.style.zoom = String(zoom);
        if (zoom === 1 && innerWidth > 1000) {
            setSidebarOpen(true);
            openDiscuss(document.querySelector('#utilityTabCodex'));
        }
    }""", zoom)
    open_scene_appearance(page)
    page.locator('#readAloudEngine').select_option('kokoro')
    for selector in ('#readAloudEngine', '#readAloudVoice', '#readAloudRate', '#readAloudSampleBtn'):
        control = page.locator(selector)
        control.scroll_into_view_if_needed()
        assert control.evaluate("""el => {
            const r=el.getBoundingClientRect(), m=document.querySelector('#sceneAppearanceMenu').getBoundingClientRect();
            return r.left >= Math.max(0,m.left) && r.right <= Math.min(innerWidth,m.right)
                && r.top >= Math.max(0,m.top) && r.bottom <= Math.min(innerHeight,m.bottom);
        }""")
    page.locator('#sceneAppearanceMenu').screenshot(path=tmp_path / 'native-speech-controls.png')


@pytest.mark.skipif(os.environ.get('PROSEVIEW_TEST_NATIVE_SPEECH') != '1', reason='opt-in installed-engine playback')
@pytest.mark.parametrize('engine', ['say', 'kokoro'])
def test_real_paragraph_audio_starts_in_browser_and_stops(page, shared_server, engine, capsys):
    if not shared_server.get_json('/api/read-aloud/voices')['engines'][engine]['available']:
        pytest.skip(f'{engine} is unavailable')
    install_media(page, fake_audio=False)
    open_scene(page, shared_server)
    page.wait_for_function("document.querySelector('#readAloudEngine').options.length > 1")
    if not page.locator('#readAloudEngine option[value="' + engine + '"]').count():
        pytest.skip(f'{engine} is unavailable')
    open_scene_appearance(page)
    page.locator('#readAloudEngine').select_option(engine)
    page.locator('#readAloudSampleBtn').click()
    page.wait_for_function('_readAloudSample && _readAloudSample.startupMs !== undefined', timeout=30000)
    metrics = page.evaluate("""() => ({startup: _readAloudSample.startupMs,
        ready: _readAloudSample.audio.readyState, paused: _readAloudSample.audio.paused,
        duration: _readAloudSample.audio.duration, src: _readAloudSample.audio.src})""")
    assert metrics['startup'] < 20000 and metrics['ready'] >= 2 and not metrics['paused']
    assert metrics['src'].startswith('blob:') and metrics['duration'] > 2
    page.evaluate('window.playingAudio = _readAloudSample.audio')
    page.locator('#readAloudSampleBtn').click()
    assert page.evaluate('playingAudio.paused && !playingAudio.getAttribute("src") && _readAloudSample === null')
    with capsys.disabled():
        print(f'\n{engine} browser first-audio: {metrics["startup"]:.0f} ms; duration: {metrics["duration"]:.1f}s')
