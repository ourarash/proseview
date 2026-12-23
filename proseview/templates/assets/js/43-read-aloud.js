        // ── Read aloud ────────────────────────────────────────────────────
        // Browser speech reads by sentence; optional local engines create
        // paragraph audio played in this browser. Hearing
        // prose catches what the eye skips: a missing word, a doubled one, a
        // sentence that runs out of breath. Nothing leaves the computer.
        //
        // It reads the selection when there is one; otherwise it starts at
        // the caret while editing, or at the paragraph marked by a click while
        // reading. TODOs, notes and pictures are skipped. The toolbar button
        // or R in reading mode starts, pauses and resumes it; Esc stops it.
        var READ_ALOUD_RATE_KEY = 'proseview-read-aloud-rate';
        var READ_ALOUD_VOICE_KEY = 'proseview-read-aloud-voice';
        var READ_ALOUD_ENGINE_KEY = 'proseview-read-aloud-engine';
        var _readAloudEngines = {say: {available: false, voices: []}, kokoro: {available: false, voices: []}};
        var READ_ALOUD_HIGHLIGHT = 'pv-read-aloud';
        var _readAloud = null;  // {path, queue: [{text, from, to}], index}
        var _readAloudSample = null;  // The active preview utterance, if any.
        var _readAloudStartKey = null;

        // The cue is a decoration, never manuscript text or an undo step.
        // A fresh key keeps a previous scene's marker out of restored history.
        function buildReadAloudStartPlugin(PM) {
            var key = _readAloudStartKey = new PM.PluginKey('readAloudStart');
            var flash = null;
            return new PM.Plugin({
                key: key,
                state: {
                    init: function() { return null; },
                    apply: function(tr, start) {
                        var chosen = tr.getMeta(key);
                        return chosen !== undefined ? chosen : tr.docChanged ? null : start;
                    }
                },
                props: {
                    decorations: function(state) {
                        var pos = key.getState(state);
                        var node = pos == null ? null : state.doc.nodeAt(pos);
                        if (_pmEditMode || !node || node.type.name !== 'paragraph') return PM.DecorationSet.empty;
                        return PM.DecorationSet.create(state.doc, [
                            PM.Decoration.node(pos, pos + node.nodeSize, {class: 'read-aloud-start-paragraph'})
                        ]);
                    },
                    handleDOMEvents: {
                        click: function(view, event) {
                            if (_pmEditMode || event.button !== 0 || event.detail > 1
                                || event.ctrlKey || event.metaKey || event.altKey || event.shiftKey
                                || document.documentElement.dataset.view !== 'scene') return false;
                            var target = event.target;
                            if (!target.closest || target.closest('a, button, input, textarea, select, [role="button"], .pm-annotation, .source-wrap-detail')) return false;
                            var paragraph = target.closest('p');
                            if (!paragraph || !view.dom.contains(paragraph)) return false;
                            var live = window.getSelection();
                            if (live && !live.isCollapsed) return false;
                            var at = view.state.doc.resolve(view.posAtDOM(paragraph, 0));
                            if (at.parent.type.name !== 'paragraph' || !at.parent.textContent.trim()) return false;
                            stopReadAloud();
                            var tr = view.state.tr.setMeta(key, at.before()).setMeta('addToHistory', false);
                            // The click has already collapsed the page's
                            // selection, but the editor has not read it yet;
                            // dispatching its old one would put it back.
                            var hit = view.posAtCoords({left: event.clientX, top: event.clientY});
                            if (hit && !view.state.selection.empty) tr.setSelection(PM.TextSelection.create(tr.doc, hit.pos));
                            view.dispatch(tr);
                            if (flash) flash.cancel();
                            if (!sceneToolbarReducedMotion() && typeof paragraph.animate === 'function') {
                                flash = paragraph.animate([
                                    {backgroundColor: getComputedStyle(paragraph).getPropertyValue('--read-aloud-start-tint')},
                                    {backgroundColor: 'transparent'}
                                ], {duration: 1600, easing: 'ease-out'});
                            }
                            return false;
                        }
                    }
                },
                view: function() {
                    return {
                        update: function(view, previous) {
                            if (key.getState(view.state) !== key.getState(previous)) {
                                if (flash) flash.cancel();
                                _renderReadAloudButton();
                            }
                            if (_pmEditMode && flash) flash.cancel();
                        },
                        destroy: function() { if (flash) flash.cancel(); }
                    };
                }
            });
        }

        function _readAloudStartPos() {
            return _pmView && _readAloudStartKey ? _readAloudStartKey.getState(_pmView.state) : null;
        }

        function browserReadAloudSupported() {
            return typeof window.speechSynthesis !== 'undefined'
                && typeof window.SpeechSynthesisUtterance === 'function';
        }

        function readAloudSupported() {
            return browserReadAloudSupported() || _readAloudEngine() !== 'browser';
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

        function _readAloudUtterance(text) {
            var utterance = new SpeechSynthesisUtterance(text);
            utterance.rate = _readAloudRate();
            var voice = _readAloudVoice();
            // Without a chosen voice the system's own voice reads, in its own language.
            if (voice) {
                utterance.voice = voice;
                utterance.lang = voice.lang;
            }
            return utterance;
        }

        function _renderReadAloudSampleButton() {
            var on = !!_readAloudSample;
            _readAloudControls('sample').forEach(function(btn) {
                btn.classList.toggle('is-active', on);
                btn.setAttribute('aria-pressed', on ? 'true' : 'false');
                btn.setAttribute('aria-busy', on && _readAloudSample.loading ? 'true' : 'false');
                btn.firstElementChild.textContent = on ? '\u25a0' : '\u25b6';
                btn.lastElementChild.textContent = on ? 'Stop sample' : 'Play sample';
                btn.title = on ? 'Stop voice sample (Esc)' : 'Hear a short sample with this voice and speed';
            });
        }

        function stopReadAloudSample() {
            if (!_readAloudSample) return;
            var previous = _readAloudSample;
            _readAloudSample = null;
            if (previous.engine) _cancelNativeReadAloud(previous);
            else if (browserReadAloudSupported()) window.speechSynthesis.cancel();
            _renderReadAloudSampleButton();
        }

        function toggleReadAloudSample() {
            if (_readAloudSample) {
                stopReadAloudSample();
                return;
            }
            if (!readAloudSupported()) return;
            stopReadAloud();
            var sample = 'The evening light fell across the open book. She turned the page and began to read.';
            if (_readAloudEngine() !== 'browser') {
                _readAloudSample = _newNativeReadAloud([{text: sample}], true);
                _renderReadAloudSampleButton();
                _playNativeReadAloud(_readAloudSample);
                return;
            }
            var utterance = _readAloudUtterance(sample);
            function finish() {
                if (_readAloudSample !== utterance) return false;
                _readAloudSample = null;
                _renderReadAloudSampleButton();
                return true;
            }
            utterance.onend = finish;
            utterance.onerror = function(event) {
                if (!finish()) return;
                if (event && (event.error === 'interrupted' || event.error === 'canceled')) return;
                if (typeof sidebarShowToast === 'function') {
                    sidebarShowToast('Voice sample stopped: the browser could not speak (' + ((event && event.error) || 'error') + ').', true);
                }
            };
            window.speechSynthesis.cancel();
            _readAloudSample = utterance;
            _renderReadAloudSampleButton();
            window.speechSynthesis.speak(utterance);
        }
        window.toggleReadAloudSample = toggleReadAloudSample;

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

        // A live selection reads on its own. Otherwise the chosen paragraph
        // stays the starting point even when the reader scrolls elsewhere.
        function _readAloudRange() {
            var doc = _pmView.state.doc;
            var sel = _pmView.state.selection;
            // A read-only ProseMirror selection can remain after the reader
            // clears the browser selection. Only a live prose selection should
            // limit reading; an old paragraph selection must not stop the scene.
            var live = window.getSelection ? window.getSelection() : null;
            var selectedProse = live && !live.isCollapsed && live.rangeCount
                && _pmView.dom.contains(live.anchorNode) && _pmView.dom.contains(live.focusNode);
            if (!sel.empty && selectedProse) return {from: sel.from, to: sel.to};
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
            var chosen = _readAloudStartPos();
            if (chosen != null) return {from: chosen + 1, to: doc.content.size};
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
            var paused = on && !!_readAloud.paused;
            btn.setAttribute('aria-busy', on && !paused && _readAloud.loading ? 'true' : 'false');
            btn.classList.toggle('is-active', on);
            btn.setAttribute('aria-pressed', on ? 'true' : 'false');
            var label = paused ? 'Resume reading aloud (R). Stop (Esc).'
                : on ? (_readAloud.loading ? 'Preparing audio. Pause (R). Stop (Esc).' : 'Pause reading aloud (R). Stop (Esc).')
                : _readAloudStartPos() != null && !_pmEditMode ? 'Read aloud from chosen paragraph (R)'
                : 'Read aloud from here (R). Click a paragraph to choose where to start.';
            btn.setAttribute('aria-label', label);
            btn.title = label;
            var icon = btn.querySelector('svg');
            var iconState = paused ? 'paused' : on ? 'playing' : 'idle';
            if (icon && btn.dataset.readAloudIcon !== iconState) {
                btn.dataset.readAloudIcon = iconState;
                icon.innerHTML = paused ? '<path d="m9 5 11 7-11 7V5z"></path>'
                    : on ? '<path d="M9 5v14M15 5v14"></path>'
                    : '<path d="M11 5 6 9H2v6h4l5 4V5z"></path><path d="M15.54 8.46a5 5 0 0 1 0 7.07"></path><path d="M19.07 4.93a10 10 0 0 1 0 14.14"></path>';
            }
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
            if (state.paused) return;
            var item = state.queue[state.index];
            var utterance = _readAloudUtterance(item.text);
            // Keep a strong reference until completion. Some browser speech
            // engines otherwise collect the utterance without firing its end event.
            state.utterance = utterance;
            utterance.onend = function() {
                if (_readAloud !== state || state.utterance !== utterance) return;
                state.utterance = null;
                state.index += 1;
                // Reset the finished browser queue and let its end callback
                // return before speaking again. Chrome can drop the next item
                // when speak() is called while it is still completing this one.
                window.speechSynthesis.cancel();
                state.nextTimer = setTimeout(function() {
                    state.nextTimer = null;
                    if (_readAloud === state) _readAloudSpeakNext();
                }, 0);
            };
            utterance.onerror = function(event) {
                if (_readAloud !== state || state.utterance !== utterance) return;
                // Our own Stop clears the state before canceling. An error
                // reaching this handler must also release the active controls.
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
            var native = _readAloudEngine() !== 'browser';
            var queue = native ? _readAloudParagraphQueue(_pmView.state.doc, range.from, range.to)
                : _readAloudQueue(_pmView.state.doc, range.from, range.to);
            if (!queue.length) {
                if (typeof sidebarShowToast === 'function') sidebarShowToast('Nothing to read here.');
                return false;
            }
            _readAloud = native ? _newNativeReadAloud(queue, false)
                : {path: _pmViewPath, queue: queue, index: 0};
            if (browserReadAloudSupported()) window.speechSynthesis.cancel();
            _renderReadAloudButton();
            if (native) _playNativeReadAloud(_readAloud);
            else _readAloudSpeakNext();
            return true;
        }

        function stopReadAloud() {
            stopReadAloudSample();
            if (!_readAloud) return;
            var previous = _readAloud;
            _readAloud = null;
            clearTimeout(previous.nextTimer);
            previous.utterance = null;
            if (previous.engine) _cancelNativeReadAloud(previous);
            else if (browserReadAloudSupported()) {
                window.speechSynthesis.cancel();
                // cancel() clears the queue but does not clear a browser pause.
                if (previous.paused) window.speechSynthesis.resume();
            }
            _readAloudMark(null);
            _renderReadAloudButton();
        }

        function pauseReadAloud() {
            var state = _readAloud;
            if (!state || state.paused) return;
            state.paused = true;
            clearTimeout(state.nextTimer);
            state.nextTimer = null;
            if (state.engine) {
                // Ignore any play() promise that was pending before this pause.
                state.playAttempt = (state.playAttempt || 0) + 1;
                state.audio.pause();
                if (state.audioIndex === state.index) state.loading = false;
            } else window.speechSynthesis.pause();
            _renderReadAloudButton();
        }

        function resumeReadAloud() {
            var state = _readAloud;
            if (!state || !state.paused) return;
            state.paused = false;
            if (state.engine) _resumeNativeReadAloud(state);
            else {
                window.speechSynthesis.resume();
                // A pause between sentences has no active utterance to resume.
                if (!state.utterance) _readAloudSpeakNext();
                else _readAloudFollow(state.queue[state.index]);
            }
            _renderReadAloudButton();
        }

        function toggleReadAloud() {
            if (_readAloud && _readAloud.paused) resumeReadAloud();
            else if (_readAloud) pauseReadAloud();
            else startReadAloud();
        }
        window.toggleReadAloud = toggleReadAloud;
        window.stopReadAloud = stopReadAloud;

        // Match the scene's other single-letter shortcuts. R is prose while
        // editing or composing a message, and must never trigger speech there.
        document.addEventListener('keydown', function(event) {
            if (event.key.toLowerCase() !== 'r' || event.defaultPrevented || event.repeat
                || event.isComposing || event.ctrlKey || event.metaKey || event.altKey || event.shiftKey) return;
            if (document.documentElement.dataset.view !== 'scene' || _pmEditMode
                || !_pmView || !readAloudSupported() || document.querySelector('dialog[open]')
                || document.documentElement.hasAttribute('data-privacy')) return;
            // R already rejects a proposal while its review panel is open.
            var proposal = document.getElementById('aiProposalPanel');
            if (proposal && !proposal.hidden) return;
            var target = event.target;
            if (target && (target.isContentEditable
                || target.closest('input, textarea, select, [role="textbox"], #discussPanel'))) return;
            event.preventDefault();
            toggleReadAloud();
        });

        function setReadAloudRate(value) {
            stopReadAloudSample();
            if (_readAloud && _readAloud.engine) stopReadAloud();
            var rate = Math.max(0.5, Math.min(2, parseFloat(value) || 1));
            try { localStorage.setItem(READ_ALOUD_RATE_KEY, String(rate)); } catch (e) {}
            _readAloudControls('rate-output').forEach(function(out) { out.textContent = rate.toFixed(1) + '×'; });
            _readAloudControls('rate').forEach(function(input) { input.value = String(rate); });
        }
        window.setReadAloudRate = setReadAloudRate;

        function setReadAloudVoice(value) {
            stopReadAloudSample();
            if (_readAloud && _readAloud.engine) stopReadAloud();
            var engine = _readAloudEngine();
            var key = engine === 'browser' ? READ_ALOUD_VOICE_KEY : READ_ALOUD_VOICE_KEY + '-' + engine;
            try { localStorage.setItem(key, value || ''); } catch (e) {}
            _fillReadAloudVoices();
        }
        window.setReadAloudVoice = setReadAloudVoice;

        // The voices of the writer's language first, then the rest by language.
        function _fillReadAloudVoices() {
            if (!readAloudSupported()) return;
            var engine = _readAloudEngine();
            var voices = engine === 'browser' ? window.speechSynthesis.getVoices().slice()
                : _readAloudEngines[engine].voices.slice();
            var lang = (navigator.language || 'en').split('-')[0].toLowerCase();
            function primary(v) { return (v.lang || '').toLowerCase().split(/[-_]/)[0]; }
            voices.sort(function(a, b) {
                var aOwn = primary(a) === lang ? 0 : 1;
                var bOwn = primary(b) === lang ? 0 : 1;
                return aOwn - bOwn || (a.lang || '').localeCompare(b.lang || '') || a.name.localeCompare(b.name);
            });
            var saved = '';
            var key = engine === 'browser' ? READ_ALOUD_VOICE_KEY : READ_ALOUD_VOICE_KEY + '-' + engine;
            try { saved = localStorage.getItem(key) || ''; } catch (e) {}
            _readAloudControls('voice').forEach(function(select) {
                select.textContent = '';
                var system = document.createElement('option');
                system.value = '';
                system.textContent = engine === 'kokoro' ? 'Heart (default)'
                    : engine === 'say' ? 'System default' : 'System voice';
                select.appendChild(system);
                voices.forEach(function(v) {
                    var option = document.createElement('option');
                    option.value = v.voiceURI || v.id;
                    option.textContent = v.name + ' (' + v.lang + ')';
                    if (option.value === saved) option.selected = true;
                    select.appendChild(option);
                });
            });
        }

        (function _wireReadAloud() {
            _readAloudControls('settings').forEach(function(field) { field.hidden = !readAloudSupported(); });
            setReadAloudRate(_readAloudRate());
            _fillReadAloudVoices();
            if (browserReadAloudSupported() && typeof window.speechSynthesis.addEventListener === 'function') {
                window.speechSynthesis.addEventListener('voiceschanged', _fillReadAloudVoices);
            }
            _renderReadAloudButton();
            _loadReadAloudEngines();
            // Esc stops the reading before it does anything else (such as
            // leaving edit mode), so stopping the voice never costs an edit.
            document.addEventListener('keydown', function(e) {
                if (e.key !== 'Escape' || (!_readAloud && !_readAloudSample)) return;
                e.preventDefault();
                e.stopImmediatePropagation();
                stopReadAloud();
            }, true);
            window.addEventListener('pagehide', stopReadAloud);
            var dialog = document.getElementById('settingsDialog');
            if (dialog) {
                dialog.addEventListener('close', stopReadAloudSample);
                dialog.addEventListener('click', function(event) {
                    if (event.target.closest('[role="tab"]')) stopReadAloudSample();
                });
            }
        })();
