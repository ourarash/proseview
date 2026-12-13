        // ── Read aloud ────────────────────────────────────────────────────
        // The browser's own speech voices read the scene, one sentence at a
        // time, with the sentence being read marked in the prose. Hearing
        // prose catches what the eye skips: a missing word, a doubled one, a
        // sentence that runs out of breath. Nothing leaves the computer.
        //
        // It reads the selection when there is one; otherwise it starts at
        // the caret while editing, or at the first paragraph on screen while
        // reading. TODOs, notes and pictures are skipped. The toolbar button
        // starts and stops it; Esc stops it.
        var READ_ALOUD_RATE_KEY = 'proseview-read-aloud-rate';
        var READ_ALOUD_VOICE_KEY = 'proseview-read-aloud-voice';
        var READ_ALOUD_HIGHLIGHT = 'pv-read-aloud';
        var _readAloud = null;  // {path, queue: [{text, from, to}], index}

        function readAloudSupported() {
            return typeof window.speechSynthesis !== 'undefined'
                && typeof window.SpeechSynthesisUtterance === 'function';
        }

        function _readAloudRate() {
            var rate = 1;
            try { rate = parseFloat(localStorage.getItem(READ_ALOUD_RATE_KEY)) || 1; } catch (e) {}
            return Math.max(0.5, Math.min(2, rate));
        }

        function _readAloudVoice() {
            var wanted = '';
            try { wanted = localStorage.getItem(READ_ALOUD_VOICE_KEY) || ''; } catch (e) {}
            if (!wanted) return null;
            var voices = window.speechSynthesis.getVoices();
            for (var i = 0; i < voices.length; i++) {
                if (voices[i].voiceURI === wanted) return voices[i];
            }
            return null;
        }

        // Each text block of the document, with a map from its text back to
        // document positions so a sentence can be marked where it sits.
        function _readAloudBlocks(doc) {
            var blocks = [];
            doc.descendants(function(node, pos) {
                var name = node.type.name;
                if (name === 'annotation' || name === 'image' || name === 'code_block') return false;
                if (!node.isTextblock) return true;
                var text = '';
                var pieces = [];
                node.forEach(function(child, offset) {
                    if (child.isText) {
                        pieces.push({at: text.length, pos: pos + 1 + offset, len: child.text.length});
                        text += child.text;
                    } else if (child.type.name === 'hard_break') {
                        text += ' ';
                    }
                });
                if (text.trim()) blocks.push({pos: pos, end: pos + node.nodeSize, text: text, pieces: pieces});
                return false;
            });
            return blocks;
        }

        function _readAloudPosAt(block, index) {
            var found = block.pieces[0];
            for (var i = 0; i < block.pieces.length; i++) {
                if (block.pieces[i].at <= index) found = block.pieces[i];
            }
            if (!found) return block.pos + 1;
            return found.pos + Math.min(Math.max(0, index - found.at), found.len);
        }

        function _readAloudIndexAt(block, pos) {
            for (var i = 0; i < block.pieces.length; i++) {
                var piece = block.pieces[i];
                if (pos < piece.pos) return piece.at;
                if (pos <= piece.pos + piece.len) return piece.at + (pos - piece.pos);
            }
            return block.text.length;
        }

        function _readAloudSentences(text) {
            var out = [];
            if (typeof Intl !== 'undefined' && typeof Intl.Segmenter === 'function') {
                var lang = document.documentElement.lang || undefined;
                var segments = new Intl.Segmenter(lang, {granularity: 'sentence'}).segment(text);
                for (var seg of segments) out.push({at: seg.index, text: seg.segment});
                return out;
            }
            var re = /[^.!?…]+(?:[.!?…]+["'”’)\]]*\s*|$)/g;
            var m;
            while ((m = re.exec(text)) !== null) {
                if (!m[0]) { re.lastIndex++; continue; }
                out.push({at: m.index, text: m[0]});
            }
            return out;
        }

        // [{text, from, to}] for everything between document positions from and to.
        function _readAloudQueue(doc, from, to) {
            var queue = [];
            _readAloudBlocks(doc).forEach(function(block) {
                if (block.end <= from || block.pos >= to) return;
                _readAloudSentences(block.text).forEach(function(sentence) {
                    var start = _readAloudPosAt(block, sentence.at);
                    var end = _readAloudPosAt(block, sentence.at + sentence.text.length);
                    if (end <= from || start >= to) return;
                    // A selection that starts or ends inside a sentence reads
                    // only its own part of it.
                    var cutStart = Math.max(start, from);
                    var cutEnd = Math.min(end, to);
                    var words = cutStart === start && cutEnd === end
                        ? sentence.text
                        : doc.textBetween(cutStart, cutEnd, ' ');
                    if (!words.trim()) return;
                    queue.push({text: words.trim(), from: cutStart, to: cutEnd});
                });
            });
            return queue;
        }

        // Where to begin: the selection, the caret, or the paragraph on screen.
        function _readAloudRange() {
            var doc = _pmView.state.doc;
            var sel = _pmView.state.selection;
            if (!sel.empty) return {from: sel.from, to: sel.to};
            if (_pmEditMode) {
                // Back to the start of the caret's sentence.
                var head = sel.head;
                var blocks = _readAloudBlocks(doc);
                for (var i = 0; i < blocks.length; i++) {
                    var block = blocks[i];
                    if (head < block.pos || head > block.end) continue;
                    var at = _readAloudIndexAt(block, head);
                    var sentenceAt = 0;
                    _readAloudSentences(block.text).forEach(function(s) { if (s.at <= at) sentenceAt = s.at; });
                    return {from: _readAloudPosAt(block, sentenceAt), to: doc.content.size};
                }
                return {from: head, to: doc.content.size};
            }
            var anchor = typeof _sceneReadingAnchor === 'function' ? _sceneReadingAnchor() : null;
            var from = 0;
            if (anchor) {
                doc.forEach(function(node, offset, index) {
                    if (index === anchor.index) from = offset;
                });
            }
            return {from: from, to: doc.content.size};
        }

        function _readAloudMark(item) {
            if (typeof CSS === 'undefined' || !CSS.highlights || typeof Highlight !== 'function') return;
            CSS.highlights.delete(READ_ALOUD_HIGHLIGHT);
            if (!item || !_pmView) return;
            try {
                var start = _pmView.domAtPos(item.from);
                var end = _pmView.domAtPos(item.to);
                var range = document.createRange();
                range.setStart(start.node, start.offset);
                range.setEnd(end.node, end.offset);
                CSS.highlights.set(READ_ALOUD_HIGHLIGHT, new Highlight(range));
            } catch (e) {}
        }

        function _readAloudFollow(item) {
            var scrollEl = document.querySelector('#sceneModal .modal-content');
            if (!scrollEl || !_pmView) return;
            var coords;
            try { coords = _pmView.coordsAtPos(item.from); } catch (e) { return; }
            var box = scrollEl.getBoundingClientRect();
            if (coords.top >= box.top + 70 && coords.bottom <= box.bottom - 40) return;
            _sceneScrollIsOursUntil = performance.now() + 400;
            scrollEl.scrollTo({top: scrollEl.scrollTop + coords.top - (box.top + box.height / 3), behavior: 'smooth'});
        }

        function _renderReadAloudButton() {
            var btn = document.getElementById('sceneReadAloudBtn');
            if (!btn) return;
            btn.hidden = !readAloudSupported();
            var on = !!_readAloud;
            btn.classList.toggle('is-active', on);
            btn.setAttribute('aria-pressed', on ? 'true' : 'false');
            var label = on ? 'Stop reading aloud (Esc)' : 'Read aloud from here';
            btn.setAttribute('aria-label', label);
            btn.title = label;
        }

        function _readAloudSpeakNext() {
            var state = _readAloud;
            if (!state) return;
            var stillHere = _pmView && _pmViewPath === state.path
                && document.documentElement.dataset.view === 'scene';
            if (!stillHere || state.index >= state.queue.length) {
                stopReadAloud();
                return;
            }
            var item = state.queue[state.index];
            var utterance = new SpeechSynthesisUtterance(item.text);
            utterance.rate = _readAloudRate();
            var voice = _readAloudVoice();
            // Without a chosen voice the system's own voice reads, in its own language.
            if (voice) {
                utterance.voice = voice;
                utterance.lang = voice.lang;
            }
            utterance.onend = function() {
                if (_readAloud !== state) return;
                state.index += 1;
                _readAloudSpeakNext();
            };
            utterance.onerror = function(event) {
                if (_readAloud !== state) return;
                // Cancelling is how Stop works; anything else ends the reading.
                if (event && (event.error === 'interrupted' || event.error === 'canceled')) return;
                stopReadAloud();
                if (typeof sidebarShowToast === 'function') {
                    sidebarShowToast('Read aloud stopped: the browser could not speak (' + ((event && event.error) || 'error') + ').', true);
                }
            };
            _readAloudMark(item);
            _readAloudFollow(item);
            window.speechSynthesis.speak(utterance);
        }

        function startReadAloud() {
            if (!readAloudSupported() || !_pmView) return false;
            stopReadAloud();
            var range = _readAloudRange();
            var queue = _readAloudQueue(_pmView.state.doc, range.from, range.to);
            if (!queue.length) {
                if (typeof sidebarShowToast === 'function') sidebarShowToast('Nothing to read here.');
                return false;
            }
            _readAloud = {path: _pmViewPath, queue: queue, index: 0};
            window.speechSynthesis.cancel();
            _renderReadAloudButton();
            _readAloudSpeakNext();
            return true;
        }

        function stopReadAloud() {
            if (!_readAloud) return;
            _readAloud = null;
            if (readAloudSupported()) window.speechSynthesis.cancel();
            _readAloudMark(null);
            _renderReadAloudButton();
        }

        function toggleReadAloud() {
            if (_readAloud) stopReadAloud();
            else startReadAloud();
        }
        window.toggleReadAloud = toggleReadAloud;
        window.stopReadAloud = stopReadAloud;

        function setReadAloudRate(value) {
            var rate = Math.max(0.5, Math.min(2, parseFloat(value) || 1));
            try { localStorage.setItem(READ_ALOUD_RATE_KEY, String(rate)); } catch (e) {}
            var out = document.getElementById('readAloudRateOut');
            if (out) out.textContent = rate.toFixed(1) + '×';
        }
        window.setReadAloudRate = setReadAloudRate;

        function setReadAloudVoice(value) {
            try { localStorage.setItem(READ_ALOUD_VOICE_KEY, value || ''); } catch (e) {}
        }
        window.setReadAloudVoice = setReadAloudVoice;

        // The voices of the writer's language first, then the rest by language.
        function _fillReadAloudVoices() {
            var select = document.getElementById('readAloudVoice');
            if (!select || !readAloudSupported()) return;
            var voices = window.speechSynthesis.getVoices().slice();
            var lang = (navigator.language || 'en').split('-')[0].toLowerCase();
            function primary(v) { return (v.lang || '').toLowerCase().split(/[-_]/)[0]; }
            voices.sort(function(a, b) {
                var aOwn = primary(a) === lang ? 0 : 1;
                var bOwn = primary(b) === lang ? 0 : 1;
                return aOwn - bOwn || (a.lang || '').localeCompare(b.lang || '') || a.name.localeCompare(b.name);
            });
            var saved = '';
            try { saved = localStorage.getItem(READ_ALOUD_VOICE_KEY) || ''; } catch (e) {}
            select.textContent = '';
            var system = document.createElement('option');
            system.value = '';
            system.textContent = 'System voice';
            select.appendChild(system);
            voices.forEach(function(v) {
                var option = document.createElement('option');
                option.value = v.voiceURI;
                option.textContent = v.name + ' (' + v.lang + ')';
                if (v.voiceURI === saved) option.selected = true;
                select.appendChild(option);
            });
        }

        (function _wireReadAloud() {
            var field = document.getElementById('readAloudSettings');
            if (!readAloudSupported()) {
                if (field) field.hidden = true;
                _renderReadAloudButton();
                return;
            }
            var rateInput = document.getElementById('readAloudRate');
            if (rateInput) rateInput.value = String(_readAloudRate());
            setReadAloudRate(_readAloudRate());
            _fillReadAloudVoices();
            if (typeof window.speechSynthesis.addEventListener === 'function') {
                window.speechSynthesis.addEventListener('voiceschanged', _fillReadAloudVoices);
            }
            _renderReadAloudButton();
            // Esc stops the reading before it does anything else (such as
            // leaving edit mode), so stopping the voice never costs an edit.
            document.addEventListener('keydown', function(e) {
                if (e.key !== 'Escape' || !_readAloud) return;
                e.preventDefault();
                e.stopImmediatePropagation();
                stopReadAloud();
            }, true);
            window.addEventListener('pagehide', stopReadAloud);
        })();
