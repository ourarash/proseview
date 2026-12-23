"""Optional speech never imports platform engines into the HTTP server."""
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import uuid
import wave

import pytest

from proseview import speech


def wait_for(predicate):
    deadline = time.monotonic() + 5
    while not predicate():
        assert time.monotonic() < deadline, 'speech worker did not reach the expected state'
        time.sleep(0.01)


@pytest.fixture
def fake_speech(monkeypatch, tmp_path):
    script = tmp_path / 'fake_say.py'
    script.write_text('''import pathlib, sys, time, wave
text = sys.stdin.read()
if text == 'HANG': time.sleep(30)
if text == 'FAIL': sys.exit(2)
output = pathlib.Path(sys.argv[sys.argv.index('-o') + 1])
if text == 'EMPTY': sys.exit(0)
if text == 'INVALID': output.write_bytes(b'not a WAV' * 20); sys.exit(0)
with wave.open(str(output), 'wb') as audio:
    audio.setnchannels(1)
    audio.setsampwidth(2)
    audio.setframerate(22050)
    audio.writeframes(b'\\x00\\x00' * 2205)
''')
    service = speech.SpeechService()
    service._voices = [{'id': 'Samantha', 'name': 'Samantha', 'lang': 'en-US'}]
    monkeypatch.setattr(speech, 'find_say', lambda: '/test/say')
    monkeypatch.setattr(speech, 'find_kokoro', lambda: None)
    real_popen = subprocess.Popen
    launches = []

    def popen(command, **kwargs):
        launches.append(command)
        return real_popen([sys.executable, str(script), *command[1:]], **kwargs)

    monkeypatch.setattr(speech.subprocess, 'Popen', popen)
    service.launches = launches
    try:
        yield service
    finally:
        service.close()


def test_speech_uses_stdin_and_validates_audio_without_touching_manuscript(fake_speech):
    text = 'The price is $5; `words` and $(commands) remain prose.'
    audio, elapsed = fake_speech.synthesize(uuid.uuid4().hex, text, 'Samantha', 1.2)
    with wave.open(BytesIO(audio)) as wav:
        assert wav.getframerate() == 22050 and wav.getnframes() == 2205
    command = fake_speech.launches[0]
    assert text not in command and command[command.index('-r') + 1] == '210'
    assert command[-2:] == ['-v', 'Samantha']
    assert not Path(command[command.index('-o') + 1]).exists()
    assert elapsed >= 0 and fake_speech._pending['say'] == 0


def test_say_system_default_leaves_voice_rate_and_sample_rate_to_macos(fake_speech):
    fake_speech.synthesize(uuid.uuid4().hex, 'Use the current Mac speech defaults.', voice='', rate=1)
    command = fake_speech.launches[0]
    assert '-v' not in command and '-r' not in command
    assert '--data-format=LEI16' in command
    assert not any('@' in argument for argument in command)


def test_say_named_voice_at_normal_speed_keeps_that_voices_default_rate(fake_speech):
    fake_speech.synthesize(uuid.uuid4().hex, 'An explicitly chosen voice.', voice='Samantha', rate=1)
    command = fake_speech.launches[0]
    assert command[-2:] == ['-v', 'Samantha'] and '-r' not in command


@pytest.mark.parametrize('text', ['FAIL', 'EMPTY', 'INVALID'])
def test_engine_failure_is_contained_and_next_reading_can_start(fake_speech, text):
    with pytest.raises(speech.SpeechError):
        fake_speech.synthesize(uuid.uuid4().hex, text)
    assert not fake_speech._active and fake_speech._pending['say'] == 0
    assert fake_speech.synthesize(uuid.uuid4().hex, 'Recovered.')[0].startswith(b'RIFF')


def test_missing_executable_is_a_recoverable_error(fake_speech, monkeypatch):
    launch = speech.subprocess.Popen

    def missing(*args, **kwargs):
        raise FileNotFoundError('engine removed after discovery')

    monkeypatch.setattr(speech.subprocess, 'Popen', missing)
    with pytest.raises(speech.SpeechError, match='could not start'):
        fake_speech.synthesize(uuid.uuid4().hex, 'Hello.')
    assert fake_speech._pending['say'] == 0
    monkeypatch.setattr(speech.subprocess, 'Popen', launch)
    assert fake_speech.synthesize(uuid.uuid4().hex, 'Recovered.')[0]


def test_stop_terminates_generation_and_rejects_late_prefetch(fake_speech):
    session = uuid.uuid4().hex
    other = uuid.uuid4().hex
    with ThreadPoolExecutor(max_workers=2) as pool:
        pending = pool.submit(fake_speech.synthesize, session, 'HANG')
        wait_for(lambda: bool(fake_speech._active.get(session)))
        process = next(iter(fake_speech._active[session]))
        start = time.monotonic()
        fake_speech.cancel(session)
        with pytest.raises(speech.SpeechError, match='canceled'):
            pending.result(timeout=2)
        assert time.monotonic() - start < 2 and process.poll() is not None
        before = len(fake_speech.launches)
        fake_speech.cancel(session)  # Idempotent, including before the next HTTP request arrives.
        with pytest.raises(speech.SpeechError, match='canceled'):
            fake_speech.synthesize(session, 'Late prefetch')
        assert len(fake_speech.launches) == before
        assert pool.submit(fake_speech.synthesize, other, 'A different tab.').result(timeout=5)[0]


def test_timeout_and_shutdown_reap_processes(fake_speech, monkeypatch):
    monkeypatch.setattr(speech, 'SYNTHESIS_TIMEOUT', 0.1)
    with pytest.raises(speech.SpeechError, match='too long') as error:
        fake_speech.synthesize(uuid.uuid4().hex, 'HANG')
    assert error.value.status == 504 and not fake_speech._active
    monkeypatch.setattr(speech, 'SYNTHESIS_TIMEOUT', 20)
    with ThreadPoolExecutor(max_workers=1) as pool:
        session = uuid.uuid4().hex
        pending = pool.submit(fake_speech.synthesize, session, 'HANG')
        wait_for(lambda: bool(fake_speech._active.get(session)))
        fake_speech.close()
        with pytest.raises(speech.SpeechError, match='canceled'):
            pending.result(timeout=2)
    assert fake_speech._pending['say'] == 0


def test_concurrent_generation_is_bounded(fake_speech):
    sessions = [uuid.uuid4().hex for _ in range(4)]
    with ThreadPoolExecutor(max_workers=4) as pool:
        futures = [pool.submit(fake_speech.synthesize, session, 'HANG') for session in sessions]
        try:
            wait_for(lambda: fake_speech._pending['say'] == 4)
            with pytest.raises(speech.SpeechError) as error:
                fake_speech.synthesize(uuid.uuid4().hex, 'Too many jobs.')
            assert error.value.status == 429
        finally:
            for session in sessions:
                fake_speech.cancel(session)
            for future in futures:
                with pytest.raises(speech.SpeechError):
                    future.result(timeout=2)


def test_queued_kokoro_paragraphs_do_not_crowd_out_say(fake_speech):
    # Kokoro paragraphs wait in line for the one warm model; that queue has
    # its own cap, so a quick macOS voice still gets through.
    fake_speech._pending['kokoro'] = speech.MAX_PENDING
    assert fake_speech.synthesize(uuid.uuid4().hex, 'Hello.')[0].startswith(b'RIFF')
    assert fake_speech._pending == {'say': 0, 'kokoro': speech.MAX_PENDING}


@pytest.mark.parametrize('change', [
    {'text': ''}, {'text': 'x' * 4001}, {'text': None}, {'text': '\x00'},
    {'voice': 'Missing voice'}, {'rate': float('nan')}, {'rate': True},
    {'rate': 5}, {'rate': 10 ** 400}, {'text': '\ud800'},
    {'session': '../file'}, {'engine': 'unknown'},
])
def test_invalid_requests_do_not_spawn_a_process(fake_speech, change):
    request = {'session': uuid.uuid4().hex, 'text': 'Hello.'}
    request.update(change)
    with pytest.raises(speech.SpeechError) as error:
        fake_speech.synthesize(**request)
    assert error.value.status == 400 and not fake_speech.launches


def test_windows_capabilities_require_no_optional_modules_or_commands(monkeypatch):
    monkeypatch.setattr(speech.sys, 'platform', 'win32')
    monkeypatch.setattr(speech.subprocess, 'run', lambda *args, **kwargs: pytest.fail('ran a platform command'))
    service = speech.SpeechService()
    assert service.capabilities() == {'ok': True, 'engines': {
        'say': {'available': False, 'voices': []}, 'kokoro': {'available': False, 'voices': []},
    }}
    for engine in ('say', 'kokoro'):
        with pytest.raises(speech.SpeechError, match='unavailable'):
            service.synthesize(uuid.uuid4().hex, 'Hello.', engine=engine)


def test_kokoro_worker_stays_warm_and_isolated_and_recovers_from_exit(monkeypatch, tmp_path):
    model = tmp_path / 'model'
    (model / 'voices').mkdir(parents=True)
    (model / 'config.json').write_text('{}')
    (model / 'model.safetensors').write_bytes(b'weights')
    (model / 'voices/af_heart.safetensors').write_bytes(b'voice')
    monkeypatch.setattr(speech, 'find_kokoro', lambda: (sys.executable, model))
    monkeypatch.setattr(speech, 'find_say', lambda: None)
    monkeypatch.setattr(speech.subprocess, 'run', lambda *args, **kwargs: subprocess.CompletedProcess([], 0))
    real_popen = subprocess.Popen
    worker = tmp_path / 'fake_worker.py'
    worker.write_text('''import json, sys, time, wave
for line in sys.stdin:
    request = json.loads(line)
    if request['text'] == 'EXIT': sys.exit(2)
    if request['text'] == 'HANG': time.sleep(30)
    if request['text'] == 'SLOW': time.sleep(0.5)
    with wave.open(request['output'], 'wb') as wav:
        wav.setnchannels(1); wav.setsampwidth(2); wav.setframerate(24000)
        wav.writeframes(b'\\x00\\x00' * 2400)
    print(json.dumps({'ok':True}), flush=True)
''')
    launches = []

    def popen(command, **kwargs):
        assert kwargs['env']['HF_HUB_OFFLINE'] == '1'
        launches.append(command)
        return real_popen([sys.executable, '-u', str(worker)], **kwargs)

    monkeypatch.setattr(speech.subprocess, 'Popen', popen)
    service = speech.SpeechService()
    try:
        for _ in range(2):
            assert service.synthesize(uuid.uuid4().hex, 'Hello.', engine='kokoro')[0]
        assert len(launches) == 1
        with pytest.raises(speech.SpeechError):
            service.synthesize(uuid.uuid4().hex, 'EXIT', engine='kokoro')
        assert service.synthesize(uuid.uuid4().hex, 'Recovered.', engine='kokoro')[0]
        assert len(launches) == 2
        monkeypatch.setattr(speech, 'KOKORO_TIMEOUT', 0.1)
        with pytest.raises(speech.SpeechError, match='too long'):
            service.synthesize(uuid.uuid4().hex, 'HANG', engine='kokoro')
        assert service._pending == {'say': 0, 'kokoro': 0}
        monkeypatch.setattr(speech, 'KOKORO_TIMEOUT', 60)
        assert service.synthesize(uuid.uuid4().hex, 'After timeout.', engine='kokoro')[0]
        # Stop during a paragraph lets it finish: the warm worker survives.
        warm = service._kokoro_process
        with ThreadPoolExecutor(max_workers=1) as pool:
            session = uuid.uuid4().hex
            pending = pool.submit(service.synthesize, session, 'SLOW', engine='kokoro')
            wait_for(lambda: service._kokoro_session == session)
            service.cancel(session)
            with pytest.raises(speech.SpeechError) as error:
                pending.result(timeout=5)
            assert error.value.status == 409
        assert service.synthesize(uuid.uuid4().hex, 'Still warm.', engine='kokoro')[0]
        assert service._kokoro_process is warm and warm.poll() is None
        # A paragraph that will not finish is cut off after the grace period.
        monkeypatch.setattr(speech, 'KOKORO_CANCEL_GRACE', 0.2)
        with ThreadPoolExecutor(max_workers=1) as pool:
            session = uuid.uuid4().hex
            pending = pool.submit(service.synthesize, session, 'HANG', engine='kokoro')
            wait_for(lambda: service._kokoro_session == session)
            service.cancel(session)
            with pytest.raises(speech.SpeechError) as error:
                pending.result(timeout=2)
            assert error.value.status == 409
        assert service.synthesize(uuid.uuid4().hex, 'After cancellation.', engine='kokoro')[0]
        process = service._kokoro_process
    finally:
        service.close()
    assert process.poll() is not None


def test_speech_http_requires_auth_and_serves_uncached_wav(fake_speech):
    from http.server import ThreadingHTTPServer
    from proseview.server import _make_handler
    handler = _make_handler(lambda: '', lambda: b'{}', lambda: None, lambda: None,
                            lambda _: None, lambda _: None, '.', None, 'speech-test-token',
                            speech_service=fake_speech)
    httpd = ThreadingHTTPServer(('127.0.0.1', 0), handler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()

    def request(path, payload=None, authorized=True):
        headers = {'Content-Type': 'application/json'}
        if authorized:
            headers['X-Proseview-Session'] = 'speech-test-token'
        req = urllib.request.Request(f'http://127.0.0.1:{httpd.server_port}' + path,
                                     data=json.dumps(payload).encode() if payload is not None else None,
                                     headers=headers)
        try:
            return urllib.request.urlopen(req, timeout=5)
        except urllib.error.HTTPError as error:
            return error

    try:
        session = uuid.uuid4().hex
        with request('/api/read-aloud/voices') as response:
            assert json.load(response)['engines']['say']['available']
        with request('/api/read-aloud/audio', {'session': session, 'text': 'Hello.'}, False) as response:
            assert response.status == 403 and not fake_speech.launches
        with request('/api/read-aloud/audio', {'session': session, 'text': 'Hello.'}) as response:
            assert response.status == 200 and response.headers['Content-Type'] == 'audio/wav'
            assert response.headers['Cache-Control'] == 'no-store'
            assert int(response.headers['X-Proseview-Synthesis-Ms']) >= 0
            assert response.read().startswith(b'RIFF')
        with request('/api/read-aloud/cancel', {'session': session}) as response:
            assert json.load(response)['ok']
        with request('/api/read-aloud/audio', {'session': session, 'text': 'Late request.'}) as response:
            assert response.status == 409
        with request('/api/read-aloud/audio', {'session': uuid.uuid4().hex, 'text': 'FAIL'}) as response:
            assert response.status == 503
        with request('/api/read-aloud/voices') as response:
            assert response.status == 200  # The HTTP server survived both failures.
    finally:
        httpd.shutdown()
        httpd.server_close()
        thread.join(timeout=2)


@pytest.mark.skipif(os.environ.get('PROSEVIEW_TEST_NATIVE_SPEECH') != '1', reason='opt-in installed-engine benchmark')
@pytest.mark.parametrize('engine', ['say', 'kokoro'])
def test_installed_engine_startup_and_warm_playback(engine, capsys):
    service = speech.SpeechService()
    if not service.capabilities()['engines'][engine]['available']:
        pytest.skip(f'{engine} is not installed')
    try:
        timings = []
        for _ in range(2):
            audio, elapsed = service.synthesize(uuid.uuid4().hex,
                'Outside, the morning was brighter than her mood. '
                'Rena kept her hands in her pockets and her face turned toward the water.', engine=engine)
            with wave.open(BytesIO(audio)) as wav:
                assert wav.getnframes() / wav.getframerate() > 2
            assert elapsed < 20000  # Catch a hung engine, without a machine-specific speed promise.
            timings.append(elapsed)
        with capsys.disabled():
            print(f'\n{engine} first/warm synthesis: {timings} ms')
    finally:
        service.close()


@pytest.mark.skipif(os.environ.get('PROSEVIEW_TEST_NATIVE_SPEECH') != '1', reason='opt-in installed-engine cancellation')
@pytest.mark.parametrize('engine', ['say', 'kokoro'])
def test_installed_engine_cancellation_and_restart(engine, capsys):
    service = speech.SpeechService()
    if not service.capabilities()['engines'][engine]['available']:
        pytest.skip(f'{engine} is not installed')
    session = uuid.uuid4().hex
    try:
        with ThreadPoolExecutor(max_workers=1) as pool:
            pending = pool.submit(service.synthesize, session,
                ('She turned the page and began to read. ' * 100)[:3900], engine=engine)
            wait_for(lambda: bool(service._active.get(session)) or service._kokoro_session == session)
            started = time.monotonic()
            service.cancel(session)
            # Kokoro finishes its paragraph (keeping the model warm); say stops now.
            limit = 2 if engine == 'say' else speech.KOKORO_CANCEL_GRACE + 2
            with pytest.raises(speech.SpeechError):
                pending.result(timeout=limit + 1)
            elapsed = round((time.monotonic() - started) * 1000)
            assert elapsed < limit * 1000
        assert service.synthesize(uuid.uuid4().hex, 'The book remained open.', engine=engine)[0].startswith(b'RIFF')
        with capsys.disabled():
            print(f'\n{engine} active synthesis cancellation: {elapsed} ms; restart succeeded')
    finally:
        service.close()
