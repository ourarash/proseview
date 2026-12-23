        // Native engines produce bounded paragraph WAVs. Only this browser
        // plays them; the server never sends audio to its own speakers.
        function _readAloudControls(name) {
            return document.querySelectorAll('[data-read-aloud="' + name + '"]');
        }

        function _readAloudEngine() {
            var wanted = 'browser';
            try { wanted = localStorage.getItem(READ_ALOUD_ENGINE_KEY) || 'browser'; } catch (e) {}
            var info = _readAloudEngines[wanted];
            if (info && info.available && !info.failed) return wanted;
            if (!browserReadAloudSupported()) {
                var available = Object.keys(_readAloudEngines).find(function(key) {
                    return _readAloudEngines[key].available && !_readAloudEngines[key].failed;
                });
                if (available) return available;
            }
            return 'browser';
        }

        function _renderReadAloudEngine() {
            var engine = _readAloudEngine();
            _readAloudControls('engine').forEach(function(select) { select.value = engine; });
            var available = Object.keys(_readAloudEngines).some(function(key) {
                return _readAloudEngines[key].available;
            });
            _readAloudControls('engine-field').forEach(function(field) { field.hidden = !available; });
            _readAloudControls('engine-hint').forEach(function(hint) {
                hint.hidden = engine === 'browser';
                hint.textContent = engine === 'kokoro'
                    ? 'The first paragraph loads the local model. Highlights follow paragraphs.'
                    : 'System default and 1× use the Mac’s speech defaults. Highlights follow paragraphs.';
            });
            _readAloudControls('settings').forEach(function(field) { field.hidden = !readAloudSupported(); });
            _renderReadAloudButton();
        }

        function setReadAloudEngine(value) {
            stopReadAloud();
            if (_readAloudEngines[value]) _readAloudEngines[value].failed = false;
            try { localStorage.setItem(READ_ALOUD_ENGINE_KEY, value); } catch (e) {}
            _renderReadAloudEngine();
            _fillReadAloudVoices();
        }
        window.setReadAloudEngine = setReadAloudEngine;

        function _loadReadAloudEngines() {
            if (document.documentElement.hasAttribute('data-static-snapshot')) return;
            var controller = new AbortController();
            var timeout = setTimeout(function() { controller.abort(); }, 7000);
            fetch('/api/read-aloud/voices', {signal: controller.signal}).then(function(response) {
                if (!response.ok) throw new Error('Speech engines unavailable');
                return response.json();
            }).then(function(data) {
                if (!data.ok || !data.engines) return;
                Object.keys(_readAloudEngines).forEach(function(key) {
                    var info = data.engines[key];
                    if (!info || !info.available || !Array.isArray(info.voices)) return;
                    _readAloudEngines[key] = info;
                    _readAloudControls('engine').forEach(function(select) {
                        var option = document.createElement('option');
                        option.value = key;
                        option.textContent = key === 'say' ? 'macOS (say)' : 'Kokoro (local)';
                        select.appendChild(option);
                    });
                });
                _renderReadAloudEngine();
                _fillReadAloudVoices();
            }).catch(function() {
                // Native speech is optional, including with an older server.
            }).finally(function() { clearTimeout(timeout); });
        }

        function _readAloudParagraphQueue(doc, from, to) {
            var queue = [];
            _readAloudBlocks(doc).forEach(function(block) {
                if (block.end <= from || block.pos >= to) return;
                var at = _readAloudIndexAt(block, from);
                var last = _readAloudIndexAt(block, to);
                while (at < last) {
                    var end = Math.min(at + 1200, last);
                    if (end < last) {
                        var slice = block.text.slice(at, end);
                        var sentenceEnd = Math.max(slice.lastIndexOf('. '), slice.lastIndexOf('! '), slice.lastIndexOf('? '));
                        var space = slice.lastIndexOf(' ');
                        end = at + (sentenceEnd >= 300 ? sentenceEnd + 1 : space > 0 ? space : slice.length);
                    }
                    // Document positions are UTF-16 offsets. Keep an emoji's
                    // surrogate pair together when a long passage has no spaces.
                    var previous = block.text.charCodeAt(end - 1), next = block.text.charCodeAt(end);
                    if (end < last && previous >= 0xD800 && previous <= 0xDBFF && next >= 0xDC00 && next <= 0xDFFF) end -= 1;
                    var text = block.text.slice(at, end).trim();
                    if (text) queue.push({text: text, from: _readAloudPosAt(block, at), to: _readAloudPosAt(block, end)});
                    at = end;
                }
            });
            return queue;
        }

        function _newNativeReadAloud(queue, sample) {
            var engine = _readAloudEngine();
            var voice = '';
            try { voice = localStorage.getItem(READ_ALOUD_VOICE_KEY + '-' + engine) || ''; } catch (e) {}
            var state = {engine: engine, queue: queue, index: 0, sample: sample, path: _pmViewPath,
                voice: voice, rate: _readAloudRate(), loading: true, requests: new Map(), urls: new Map(),
                controllers: new Set(), session: typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function' ? crypto.randomUUID()
                    : Date.now().toString(36) + '-' + Math.random().toString(36).slice(2),
                audio: new Audio(), startedAt: performance.now()};
            // Unlock this media element during the click for browsers that
            // require a user gesture before playing asynchronously fetched audio.
            state.audio.src = 'data:audio/wav;base64,UklGRiYAAABXQVZFZm10IBAAAAABAAEARKwAAIhYAQACABAAZGF0YQIAAAAAAA==';
            try {
                var priming = state.audio.play();
                if (priming && priming.catch) priming.catch(function() {});
            } catch (error) { /* Playback failure is handled with the real audio. */ }
            return state;
        }

        function _nativeReadAloudCurrent(state) {
            return !state.canceled && (state.sample ? _readAloudSample === state : _readAloud === state)
                && (state.sample || (_pmView && state.path === _pmViewPath
                    && document.documentElement.dataset.view === 'scene'));
        }

        function _nativeReadAloudPart(state, index) {
            if (state.requests.has(index)) return state.requests.get(index);
            var controller = new AbortController();
            state.controllers.add(controller);
            var timeout = setTimeout(function() { controller.abort(); }, 65000);
            var request = fetch('/api/read-aloud/audio', {
                method: 'POST', headers: pvHeaders(), signal: controller.signal,
                body: JSON.stringify({session: state.session, engine: state.engine, voice: state.voice,
                    rate: state.rate, text: state.queue[index].text})
            }).then(function(response) {
                if (!response.ok) throw new Error('Could not prepare audio');
                return response.blob();
            }).then(function(blob) {
                if (!_nativeReadAloudCurrent(state)) return {canceled: true};
                var url = URL.createObjectURL(blob);
                state.urls.set(index, url);
                return {url: url};
            }).catch(function(error) {
                // Prefetch failures are handled when this paragraph is needed.
                return {error: error};
            }).finally(function() {
                clearTimeout(timeout);
                state.controllers.delete(controller);
            });
            state.requests.set(index, request);
            return request;
        }

        async function _playNativeReadAloud(state) {
            if (!_nativeReadAloudCurrent(state)) return;
            if (state.index >= state.queue.length) {
                if (state.sample) stopReadAloudSample();
                else stopReadAloud();
                return;
            }
            if (state.paused) {
                state.loading = false;
                _renderReadAloudButton();
                return;
            }
            state.loading = true;
            _renderReadAloudButton();
            if (state.sample) _renderReadAloudSampleButton();
            var index = state.index;
            var part = await _nativeReadAloudPart(state, index);
            if (!_nativeReadAloudCurrent(state) || state.index !== index) return;
            if (part.error) { _nativeReadAloudFallback(state); return; }
            // Keep prepared audio for Resume without starting it in the background.
            if (state.paused) {
                state.loading = false;
                _renderReadAloudButton();
                return;
            }
            var audio = state.audio;
            audio.onended = function() {
                if (!_nativeReadAloudCurrent(state) || state.index !== index || audio.ended === false) return;
                URL.revokeObjectURL(state.urls.get(index));
                state.urls.delete(index);
                state.requests.delete(index);
                state.index += 1;
                _playNativeReadAloud(state);
            };
            audio.onerror = function() { _nativeReadAloudFallback(state); };
            audio.src = part.url;
            state.audioIndex = index;
            _playNativeReadAloudAudio(state, index);
        }

        function _resumeNativeReadAloud(state) {
            if (state.audioIndex === state.index) _playNativeReadAloudAudio(state, state.index);
            // An existing synthesis request will continue its own preparation.
            else if (!state.loading) _playNativeReadAloud(state);
        }

        async function _playNativeReadAloudAudio(state, index) {
            if (!_nativeReadAloudCurrent(state) || state.paused || state.index !== index) return;
            var attempt = state.playAttempt = (state.playAttempt || 0) + 1;
            try {
                await state.audio.play();
                if (!_nativeReadAloudCurrent(state) || state.playAttempt !== attempt || state.index !== index) return;
                state.loading = false;
                if (state.startupMs === undefined) state.startupMs = performance.now() - state.startedAt;
                _renderReadAloudButton();
                if (state.sample) _renderReadAloudSampleButton();
                if (!state.sample) {
                    _readAloudMark(state.queue[index]);
                    _readAloudFollow(state.queue[index]);
                }
                if (index + 1 < state.queue.length) _nativeReadAloudPart(state, index + 1);
            } catch (error) {
                if (_nativeReadAloudCurrent(state) && state.playAttempt === attempt) _nativeReadAloudFallback(state);
            }
        }

        function _cancelNativeReadAloud(state) {
            state.canceled = true;
            state.controllers.forEach(function(controller) { controller.abort(); });
            state.audio.onended = null;
            state.audio.onerror = null;
            state.audio.pause();
            state.audio.removeAttribute('src');
            state.audio.load();
            state.urls.forEach(function(url) { URL.revokeObjectURL(url); });
            state.urls.clear();
            state.requests.clear();
            fetch('/api/read-aloud/cancel', {method: 'POST', headers: pvHeaders(), keepalive: true,
                body: JSON.stringify({session: state.session})}).catch(function() {});
        }

        function _nativeReadAloudFallback(state) {
            if (!_nativeReadAloudCurrent(state)) return;
            var item = state.queue[state.index];
            var last = state.queue[state.queue.length - 1];
            var paused = !!state.paused;
            if (state.sample) stopReadAloudSample();
            else stopReadAloud();
            _readAloudEngines[state.engine].failed = true;
            _renderReadAloudEngine();
            _fillReadAloudVoices();
            if (typeof sidebarShowToast === 'function') {
                sidebarShowToast(browserReadAloudSupported()
                    ? paused ? 'Local audio failed. Resume to continue with browser speech from this paragraph.'
                        : 'Local audio failed. Continuing with browser speech' + (state.sample ? '.' : ' from this paragraph.')
                    : 'Local audio failed. Choose another speech engine and try again.', true);
            }
            if (!browserReadAloudSupported()) return;
            if (state.sample) { toggleReadAloudSample(); return; }
            _readAloud = {path: state.path, index: 0, paused: paused,
                queue: _readAloudQueue(_pmView.state.doc, item.from, last.to)};
            _renderReadAloudButton();
            if (!paused) _readAloudSpeakNext();
        }
