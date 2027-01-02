        // ── Typewriter scrolling ──────────────────────────────────────────
        // While editing, moving to a new line brings it to one height on screen
        // and the page moves under it, as on a typewriter, so the eyes never
        // chase the caret down to the bottom edge. Clicks and same-line edits
        // keep the page still so fixing a typo never yanks the text away.
        var TYPEWRITER_KEY = 'proseview-typewriter';
        var TYPEWRITER_POSITION_KEY = 'proseview-typewriter-position';
        var TYPEWRITER_LAMP_KEY = 'proseview-typewriter-lamp';
        var TYPEWRITER_FONT_KEY = 'proseview-typewriter-font';
        var TYPEWRITER_PAPER_KEY = 'proseview-typewriter-paper';
        var TYPEWRITER_GLOW_KEY = 'proseview-typewriter-glow';
        var TYPEWRITER_GLOW_ANGLE_KEY = 'proseview-typewriter-glow-angle';
        var TYPEWRITER_GLOW_REACH_KEY = 'proseview-typewriter-glow-reach';
        var TYPEWRITER_GLOW_WARMTH_KEY = 'proseview-typewriter-glow-warmth';
        var TYPEWRITER_SOUNDS_KEY = 'proseview-typewriter-sounds';
        // How far down the reading column the line sits.
        var TYPEWRITER_LINE_AT = 0.42;
        var TYPEWRITER_LINE_AT_BOTTOM = 0.80;
        var TYPEWRITER_BOTTOM_CLEARANCE = 92;
        var TYPEWRITER_FONTS = ['courier', 'slab', 'mono', 'reading'];
        var TYPEWRITER_PAPERS = ['theme', 'matte', 'cream'];
        var TYPEWRITER_PRESETS = {
            warm: { glow: 60, warmth: 65, angle: 150, reach: 100 },
            daylight: { glow: 55, warmth: 10, angle: 165, reach: 110 },
            night: { glow: 42, warmth: 92, angle: 115, reach: 85 },
            off: { glow: 0 }
        };
        var _typewriterOn = false;
        var _typewriterPosition = 'center';
        var _typewriterLampOn = false;
        var _typewriterFont = 'courier';
        var _typewriterPaper = 'theme';
        var _typewriterGlow = 60;
        var _typewriterGlowAngle = 150;
        var _typewriterGlowReach = 100;
        var _typewriterGlowWarmth = 65;
        var _typewriterSoundsOn = false;
        var _typewriterPopoverAnchor = null;
        try {
            _typewriterOn = localStorage.getItem(TYPEWRITER_KEY) === '1';
            var pos = localStorage.getItem(TYPEWRITER_POSITION_KEY);
            if (pos === 'center' || pos === 'bottom') _typewriterPosition = pos;
            _typewriterLampOn = localStorage.getItem(TYPEWRITER_LAMP_KEY) === '1';
            var font = localStorage.getItem(TYPEWRITER_FONT_KEY);
            if (font && TYPEWRITER_FONTS.indexOf(font) >= 0) _typewriterFont = font;
            var paper = localStorage.getItem(TYPEWRITER_PAPER_KEY);
            if (paper && TYPEWRITER_PAPERS.indexOf(paper) >= 0) _typewriterPaper = paper;
            _typewriterSoundsOn = localStorage.getItem(TYPEWRITER_SOUNDS_KEY) === '1';
            var glow = localStorage.getItem(TYPEWRITER_GLOW_KEY);
            if (glow !== null && /^\d{1,3}$/.test(glow)) _typewriterGlow = Math.min(100, Number(glow));
            var angle = localStorage.getItem(TYPEWRITER_GLOW_ANGLE_KEY);
            if (angle !== null && /^\d{1,3}$/.test(angle)) _typewriterGlowAngle = Number(angle);
            var reach = localStorage.getItem(TYPEWRITER_GLOW_REACH_KEY);
            if (reach !== null && /^\d{1,3}$/.test(reach)) _typewriterGlowReach = Number(reach);
            var warmth = localStorage.getItem(TYPEWRITER_GLOW_WARMTH_KEY);
            if (warmth !== null && /^\d{1,3}$/.test(warmth)) _typewriterGlowWarmth = Number(warmth);
        } catch (e) {}
        var _typewriterAudio = null;
        var _typewriterTap = null;
        var _typewriterReturnAt = -Infinity;
        var _typewriterFrame = 0;
        var _typewriterPointerDown = false;
        var _typewriterHighlightFrame = 0;
        var _typewriterObservedHost = null;
        var _typewriterCaretAffinity = null;
        var _typewriterHighlightLine = null;
        var _typewriterLampLayer = null;
        var _typewriterVerticalDirection = 0;
        var _typewriterResizeObserver = typeof ResizeObserver === 'function'
            ? new ResizeObserver(_invalidateTypewriterHighlight) : null;

        function _cancelTypewriterFrame() {
            if (_typewriterFrame) cancelAnimationFrame(_typewriterFrame);
            _typewriterFrame = 0;
        }

        function _syncTypewriterPreview() {
            var matched = '';
            Object.keys(TYPEWRITER_PRESETS).forEach(function(key) {
                var p = TYPEWRITER_PRESETS[key];
                if (_typewriterGlow === p.glow && (key === 'off'
                        || (_typewriterGlowWarmth === p.warmth && _typewriterGlowAngle === p.angle && _typewriterGlowReach === p.reach))) {
                    matched = key;
                }
            });
            document.querySelectorAll('.tw-preset-chip').forEach(function(chip) {
                chip.setAttribute('aria-pressed', chip.dataset.twPreset === matched ? 'true' : 'false');
            });
        }

        function _applyTypewriterClass() {
            var mc = document.querySelector('#sceneModal .modal-content');
            if (mc) {
                mc.classList.toggle('typewriter-scrolling', _typewriterOn);
                mc.classList.toggle('typewriter-lamp', _typewriterLampOn);
                mc.dataset.twFont = _typewriterFont;
                mc.dataset.twPaper = _typewriterPaper;
            }
            var btn = document.getElementById('modalTypewriterBtn');
            if (btn) btn.setAttribute('aria-checked', _typewriterOn ? 'true' : 'false');
            var centerPopBtn = document.getElementById('centerPopoverToggleBtn');
            if (centerPopBtn) centerPopBtn.setAttribute('aria-checked', _typewriterOn ? 'true' : 'false');
            var centerWrap = document.getElementById('sceneEditCenterWrap');
            if (centerWrap) centerWrap.classList.toggle('is-on', _typewriterOn);
            var posAa = document.getElementById('modalTypewriterPosWrap');
            if (posAa) posAa.hidden = !_typewriterOn;
            document.querySelectorAll('input[name="typewriterPositionAa"], input[name="typewriterPositionTw"]').forEach(function(input) {
                input.checked = input.value === _typewriterPosition;
            });
            var editBtn = document.getElementById('sceneEditTypewriterBtn');
            if (editBtn) {
                editBtn.setAttribute('aria-checked', _typewriterOn ? 'true' : 'false');
                var posLabel = _typewriterPosition === 'bottom' ? 'Bottom' : 'Center';
                editBtn.setAttribute('data-tip', 'Keep line steady: ' + (_typewriterOn ? 'On (' + posLabel + ')' : 'Off')
                    + '. The page scrolls under your active line.');
            }
            var lampBtn = document.getElementById('modalTypewriterLampBtn');
            if (lampBtn) lampBtn.setAttribute('aria-checked', String(_typewriterLampOn));
            var popPaperBtn = document.getElementById('twPopoverPaperBtn');
            if (popPaperBtn) popPaperBtn.setAttribute('aria-checked', String(_typewriterLampOn));
            var editModeBtn = document.getElementById('sceneEditTypewriterModeBtn');
            if (editModeBtn) {
                editModeBtn.setAttribute('aria-checked', String(_typewriterLampOn));
                editModeBtn.setAttribute('data-tip', 'Typewriter mode: ' + (_typewriterLampOn ? 'On' : 'Off')
                    + '. Paper sheet, classic font, lamp and key sounds.');
            }
            var editWrap = document.getElementById('sceneEditTypewriterWrap');
            if (editWrap) editWrap.classList.toggle('is-on', _typewriterLampOn);
            var popBody = document.getElementById('twPopoverBody');
            if (popBody) popBody.hidden = !_typewriterLampOn;
            var glowControls = document.getElementById('modalTypewriterGlowControls');
            if (glowControls) glowControls.hidden = !_typewriterLampOn;
            var resetBtn = document.getElementById('twLampResetBtn');
            if (resetBtn) resetBtn.hidden = !_typewriterLampOn;
            var editHint = document.getElementById('twLampEditHint');
            if (editHint) editHint.hidden = !!_pmEditMode;
            document.querySelectorAll('.tw-font-chip').forEach(function(chip) {
                chip.setAttribute('aria-pressed', chip.dataset.twFont === _typewriterFont ? 'true' : 'false');
            });
            document.querySelectorAll('.tw-paper-chip').forEach(function(chip) {
                chip.setAttribute('aria-pressed', chip.dataset.twPaper === _typewriterPaper ? 'true' : 'false');
            });
            var overridesFont = _typewriterLampOn && _typewriterFont !== 'reading';
            var fontBadge = document.getElementById('modalFontOverrideBadge');
            if (fontBadge) fontBadge.hidden = !overridesFont;
            var fontSelect = document.getElementById('modalFontSelect');
            if (fontSelect) fontSelect.disabled = overridesFont;
            setTypewriterGlow(_typewriterGlow, false);
            setTypewriterGlowAngle(_typewriterGlowAngle, false);
            setTypewriterGlowReach(_typewriterGlowReach, false);
            setTypewriterGlowWarmth(_typewriterGlowWarmth, false);
            var soundBtn = document.getElementById('modalTypewriterSoundsBtn');
            if (soundBtn) {
                soundBtn.hidden = !_typewriterLampOn || !(window.AudioContext || window.webkitAudioContext);
                soundBtn.setAttribute('aria-checked', String(_typewriterSoundsOn));
            }
            _syncTypewriterPreview();
            _queueTypewriterHighlight();
        }

        function toggleTypewriterScrolling() {
            _typewriterOn = !_typewriterOn;
            _cancelTypewriterFrame();
            try { localStorage.setItem(TYPEWRITER_KEY, _typewriterOn ? '1' : '0'); } catch (e) {}
            _applyTypewriterClass();
            // Start following with the next keystroke, keeping the page and
            // any selected passage still when the switch is pressed.
        }
        window.toggleTypewriterScrolling = toggleTypewriterScrolling;

        function setTypewriterPosition(position, persist) {
            var next = position === 'bottom' ? 'bottom' : 'center';
            _typewriterPosition = next;
            if (persist !== false) {
                try { localStorage.setItem(TYPEWRITER_POSITION_KEY, next); } catch (e) {}
            }
            _applyTypewriterClass();
            if (_typewriterOn && _pmView && _pmEditMode && _pmView.state.selection.$cursor) {
                _cancelTypewriterFrame();
                _typewriterFrame = requestAnimationFrame(function() {
                    _typewriterFrame = 0;
                    _typewriterCenterCaret(true);
                });
            }
        }
        window.setTypewriterPosition = setTypewriterPosition;

        function toggleTypewriterLamp() {
            var anchor = _sceneReadingAnchor();
            _typewriterLampOn = !_typewriterLampOn;
            _cancelTypewriterFrame();
            try { localStorage.setItem(TYPEWRITER_LAMP_KEY, _typewriterLampOn ? '1' : '0'); } catch (e) {}
            _applyTypewriterClass();
            positionTypewriterPopover();
            _restoreSceneReadingAnchor(anchor);
            _invalidateTypewriterHighlight();
        }
        window.toggleTypewriterLamp = toggleTypewriterLamp;

        function setTypewriterFont(font, persist) {
            if (TYPEWRITER_FONTS.indexOf(font) < 0) font = 'courier';
            var anchor = _sceneReadingAnchor();
            _typewriterFont = font;
            if (persist !== false) {
                try { localStorage.setItem(TYPEWRITER_FONT_KEY, font); } catch (e) {}
            }
            _applyTypewriterClass();
            positionTypewriterPopover();
            _restoreSceneReadingAnchor(anchor);
            _invalidateTypewriterHighlight();
        }
        window.setTypewriterFont = setTypewriterFont;

        function setTypewriterPaper(paper, persist) {
            if (TYPEWRITER_PAPERS.indexOf(paper) < 0) paper = 'theme';
            _typewriterPaper = paper;
            if (persist !== false) {
                try { localStorage.setItem(TYPEWRITER_PAPER_KEY, paper); } catch (e) {}
            }
            _applyTypewriterClass();
            _invalidateTypewriterHighlight();
        }
        window.setTypewriterPaper = setTypewriterPaper;

        function applyTypewriterPreset(name) {
            var preset = TYPEWRITER_PRESETS[name];
            if (!preset) return;
            setTypewriterGlow(preset.glow);
            if (name !== 'off') {
                setTypewriterGlowWarmth(preset.warmth);
                setTypewriterGlowAngle(preset.angle);
                setTypewriterGlowReach(preset.reach);
            }
            _syncTypewriterPreview();
        }
        window.applyTypewriterPreset = applyTypewriterPreset;

        function resetTypewriterLamp() {
            applyTypewriterPreset('warm');
        }
        window.resetTypewriterLamp = resetTypewriterLamp;

        function _focusPopoverEntry(pop, preferredId) {
            if (!pop || pop.hidden) return;
            var target = preferredId ? document.getElementById(preferredId) : null;
            if (!target || target.hidden || target.disabled || !pop.contains(target)) {
                target = pop.querySelector('button:not([disabled]):not([hidden]), input:not([disabled]):not([hidden]), select:not([disabled]):not([hidden]), [tabindex]:not([tabindex="-1"])');
            }
            if (!target) return;
            try { target.focus({ preventScroll: true }); } catch (e) { target.focus(); }
        }

        function _positionFloatingPopover(pop, anchor, fallbackWidth) {
            if (!pop || pop.hidden) return;
            var ref = anchor;
            if (!ref || !ref.isConnected || ref.getClientRects().length === 0) {
                var editOpts = document.getElementById(pop.id === 'sceneCenterPopover' ? 'sceneEditCenterOptionsBtn' : 'sceneEditTypewriterOptionsBtn');
                var aaBtn = document.getElementById('sceneAppearanceBtn');
                ref = (editOpts && editOpts.getClientRects().length) ? editOpts : aaBtn;
            }
            if (!ref) return;
            var zoom = (typeof workspaceZoomFactor === 'function' ? workspaceZoomFactor() : 1) || 1;
            var vw = window.innerWidth / zoom;
            var vh = window.innerHeight / zoom;
            var margin = 10;
            pop.style.maxHeight = '';
            pop.style.overflowY = '';
            pop.classList.toggle('is-narrow', vw <= 560);
            var r = ref.getBoundingClientRect();
            var refRight = r.right / zoom;
            var refTop = r.top / zoom;
            var refBottom = r.bottom / zoom;
            var maxPopW = Math.max(120, vw - margin * 2);
            var popW = Math.min(pop.offsetWidth || fallbackWidth, maxPopW);
            var popH = pop.offsetHeight || 260;
            var left = Math.max(margin, Math.min(vw - popW - margin, refRight - popW));
            pop.style.left = left + 'px';
            pop.style.right = 'auto';
            var availAbove = refTop - 10 - margin;
            var availBelow = vh - (refBottom + 8) - margin;
            var openAbove = refTop > vh * 0.45;
            if (openAbove && popH > availAbove && availBelow > availAbove) openAbove = false;
            else if (!openAbove && popH > availBelow && availAbove > availBelow) openAbove = true;
            if (Math.max(availAbove, availBelow) < 120) {
                pop.style.top = margin + 'px';
                pop.style.bottom = 'auto';
                var fullAvail = Math.max(80, vh - margin * 2);
                if (popH > fullAvail) {
                    pop.style.maxHeight = fullAvail + 'px';
                    pop.style.overflowY = 'auto';
                }
            } else if (openAbove) {
                var bottom = Math.max(margin, vh - refTop + 10);
                var cappedAbove = Math.max(120, vh - bottom - margin);
                pop.style.top = 'auto';
                pop.style.bottom = bottom + 'px';
                if (popH > cappedAbove) {
                    pop.style.maxHeight = cappedAbove + 'px';
                    pop.style.overflowY = 'auto';
                }
            } else {
                var top = Math.max(margin, Math.min(vh - Math.min(popH, vh - margin * 2) - margin, refBottom + 8));
                var cappedBelow = Math.max(120, vh - top - margin);
                pop.style.bottom = 'auto';
                pop.style.top = top + 'px';
                if (popH > cappedBelow) {
                    pop.style.maxHeight = cappedBelow + 'px';
                    pop.style.overflowY = 'auto';
                }
            }
        }

        function positionTypewriterPopover(anchor) {
            if (anchor) _typewriterPopoverAnchor = anchor;
            _positionFloatingPopover(document.getElementById('sceneTypewriterPopover'), _typewriterPopoverAnchor, 560);
            _positionFloatingPopover(document.getElementById('sceneCenterPopover'), document.getElementById('sceneEditCenterOptionsBtn'), 286);
        }
        window.positionTypewriterPopover = positionTypewriterPopover;

        function toggleCenterPopover(opener) {
            var pop = document.getElementById('sceneCenterPopover');
            if (!pop) return;
            var opening = pop.hidden;
            if (typeof closeSceneToolbarMenus === 'function') closeSceneToolbarMenus();
            if (!opening) return;
            _applyTypewriterClass();
            pop.hidden = false;
            if (opener) opener.setAttribute('aria-expanded', 'true');
            window._scenePopoverOpener = opener || null;
            _positionFloatingPopover(pop, opener, 286);
            _focusPopoverEntry(pop, 'centerPopoverToggleBtn');
        }
        window.toggleCenterPopover = toggleCenterPopover;

        function toggleTypewriterPopover(opener) {
            var pop = document.getElementById('sceneTypewriterPopover');
            if (!pop) return;
            var opening = pop.hidden;
            if (typeof closeSceneToolbarMenus === 'function') closeSceneToolbarMenus();
            if (!opening) return;
            _applyTypewriterClass();
            pop.hidden = false;
            if (opener) opener.setAttribute('aria-expanded', 'true');
            window._scenePopoverOpener = opener || null;
            positionTypewriterPopover(opener);
            _focusPopoverEntry(pop, 'twPopoverPaperBtn');
        }
        window.toggleTypewriterPopover = toggleTypewriterPopover;

        function openTypewriterPopoverFromMenu(trigger) {
            var pop = document.getElementById('sceneTypewriterPopover');
            if (!pop) return;
            var fromAa = trigger && trigger.closest && trigger.closest('#sceneAppearanceMenu');
            var editOpts = document.getElementById('sceneEditTypewriterOptionsBtn');
            var editAnchor = (editOpts && editOpts.getClientRects().length) ? editOpts : null;
            var restoreTarget = fromAa ? document.getElementById('sceneAppearanceBtn') : trigger;
            if (typeof closeSceneToolbarMenus === 'function') closeSceneToolbarMenus();
            _applyTypewriterClass();
            pop.hidden = false;
            window._scenePopoverOpener = restoreTarget || null;
            if (editAnchor) editAnchor.setAttribute('aria-expanded', 'true');
            else if (restoreTarget) restoreTarget.setAttribute('aria-expanded', 'true');
            positionTypewriterPopover(editAnchor || restoreTarget);
            _focusPopoverEntry(pop, 'twPopoverPaperBtn');
        }
        window.openTypewriterPopoverFromMenu = openTypewriterPopoverFromMenu;

        function toggleTypewriterSounds() {
            _typewriterSoundsOn = !_typewriterSoundsOn;
            try { localStorage.setItem(TYPEWRITER_SOUNDS_KEY, _typewriterSoundsOn ? '1' : '0'); } catch (e) {}
            _applyTypewriterClass();
            if (_typewriterSoundsOn) _typewriterAudioContext();
        }

        function setTypewriterGlow(value, persist) {
            var level = Number(value);
            if (!Number.isFinite(level)) return;
            _typewriterGlow = Math.max(0, Math.min(100, Math.round(level)));
            if (persist !== false) {
                try { localStorage.setItem(TYPEWRITER_GLOW_KEY, String(_typewriterGlow)); } catch (e) {}
            }
            var scene = document.querySelector('#sceneModal .modal-content');
            if (scene) scene.style.setProperty('--typewriter-glow', _typewriterGlow / 100);
            _syncTypewriterSlider('modalTypewriterGlow', _typewriterGlow, _typewriterGlow ? _typewriterGlow + '%' : 'Off');
            _syncTypewriterPreview();
        }

        function setTypewriterGlowAngle(value, persist) {
            var angle = Number(value);
            if (!Number.isFinite(angle)) return;
            _typewriterGlowAngle = Math.max(60, Math.min(240, Math.round(angle)));
            if (persist !== false) {
                try { localStorage.setItem(TYPEWRITER_GLOW_ANGLE_KEY, String(_typewriterGlowAngle)); } catch (e) {}
            }
            var scene = document.querySelector('#sceneModal .modal-content');
            if (scene) scene.style.setProperty('--typewriter-glow-angle', _typewriterGlowAngle + 'deg');
            _syncTypewriterSlider('modalTypewriterGlowAngle', _typewriterGlowAngle,
                _typewriterGlowAngle + '°', _typewriterGlowAngle + ' degrees');
            _syncTypewriterPreview();
        }

        function setTypewriterGlowReach(value, persist) {
            var reach = Number(value);
            if (!Number.isFinite(reach)) return;
            _typewriterGlowReach = Math.max(40, Math.min(200, Math.round(reach)));
            if (persist !== false) {
                try { localStorage.setItem(TYPEWRITER_GLOW_REACH_KEY, String(_typewriterGlowReach)); } catch (e) {}
            }
            var scene = document.querySelector('#sceneModal .modal-content');
            if (scene) scene.style.setProperty('--typewriter-glow-reach', _typewriterGlowReach / 100);
            _syncTypewriterSlider('modalTypewriterGlowReach', _typewriterGlowReach, _typewriterGlowReach + '%');
            _syncTypewriterPreview();
        }

        function setTypewriterGlowWarmth(value, persist) {
            var warmth = Number(value);
            if (!Number.isFinite(warmth)) return;
            _typewriterGlowWarmth = Math.max(0, Math.min(100, Math.round(warmth)));
            if (persist !== false) {
                try { localStorage.setItem(TYPEWRITER_GLOW_WARMTH_KEY, String(_typewriterGlowWarmth)); } catch (e) {}
            }
            var scene = document.querySelector('#sceneModal .modal-content');
            var percent = _typewriterGlowWarmth + '%';
            if (scene) scene.style.setProperty('--typewriter-glow-warmth', percent);
            var label = _typewriterGlowWarmth === 0 ? 'Neutral' : _typewriterGlowWarmth === 100 ? 'Amber' : percent;
            _syncTypewriterSlider('modalTypewriterGlowWarmth', _typewriterGlowWarmth, label);
            _syncTypewriterPreview();
        }

        function _syncTypewriterSlider(id, value, label, spokenLabel) {
            var input = document.getElementById(id);
            if (!input) return;
            input.value = value;
            input.setAttribute('aria-valuetext', spokenLabel || label);
            document.getElementById(id + 'Value').value = label;
        }

        function _typewriterAudioContext() {
            var Audio = window.AudioContext || window.webkitAudioContext;
            if (!Audio) return null;
            try {
                if (!_typewriterAudio) _typewriterAudio = new Audio();
                if (_typewriterAudio.state === 'suspended') _typewriterAudio.resume().catch(function() {});
                return _typewriterAudio;
            } catch (e) { return null; }
        }

        function _typewriterJitter(range) {
            return 1 + (Math.random() * 2 - 1) * range;
        }

        function _ensureTypewriterNoise(audio) {
            if (_typewriterTap && _typewriterTap.sampleRate === audio.sampleRate) return _typewriterTap;
            var length = Math.ceil(audio.sampleRate * 0.14);
            _typewriterTap = audio.createBuffer(1, length, audio.sampleRate);
            var samples = _typewriterTap.getChannelData(0);
            for (var i = 0; i < length; i++) {
                samples[i] = Math.random() * 2 - 1;
            }
            return _typewriterTap;
        }

        function _playNoiseBurst(audio, buffer, delay, duration, freq, freqEnd, q, gainLevel, rate) {
            var now = audio.currentTime + (delay || 0);
            var src = audio.createBufferSource();
            src.buffer = buffer;
            src.playbackRate.value = rate || 1;
            var filter = audio.createBiquadFilter();
            filter.type = 'bandpass';
            filter.Q.value = q;
            filter.frequency.setValueAtTime(freq, now);
            if (freqEnd && freqEnd !== freq) {
                filter.frequency.exponentialRampToValueAtTime(freqEnd, now + duration);
            }
            var gain = audio.createGain();
            gain.gain.setValueAtTime(0.0001, now);
            gain.gain.linearRampToValueAtTime(gainLevel, now + Math.min(0.0025, duration * 0.2));
            gain.gain.exponentialRampToValueAtTime(0.0001, now + duration);
            src.connect(filter).connect(gain).connect(audio.destination);
            var offset = Math.random() * Math.max(0, buffer.duration - duration - 0.005);
            src.start(now, offset, duration + 0.005);
        }

        function _playTypewriterBell(audio, delay) {
            var now = audio.currentTime + delay;
            [
                { freq: 2093, gain: 0.022, decay: 0.36 },
                { freq: 4186, gain: 0.011, decay: 0.24 },
                { freq: 5580, gain: 0.005, decay: 0.14 }
            ].forEach(function(partial) {
                var osc = audio.createOscillator();
                osc.type = 'sine';
                osc.frequency.setValueAtTime(partial.freq * _typewriterJitter(0.008), now);
                var gain = audio.createGain();
                gain.gain.setValueAtTime(0.0001, now);
                gain.gain.linearRampToValueAtTime(partial.gain, now + 0.003);
                gain.gain.exponentialRampToValueAtTime(0.0001, now + partial.decay);
                osc.connect(gain).connect(audio.destination);
                osc.start(now);
                osc.stop(now + partial.decay + 0.02);
            });
        }

        function _playTypewriterSound(kind) {
            if (!_typewriterLampOn || !_typewriterSoundsOn || !_pmEditMode) return;
            if (kind === true) kind = 'return';
            else if (!kind || kind === false) kind = 'key';
            var audio = _typewriterAudioContext();
            if (!audio || audio.state !== 'running') return;
            // Some keyboards send both keydown and beforeinput for Return.
            if (kind === 'return') {
                var now = performance.now();
                if (now - _typewriterReturnAt < 40) return;
                _typewriterReturnAt = now;
            }
            var buffer = _ensureTypewriterNoise(audio);
            var vol = _typewriterJitter(0.15);
            var rate = _typewriterJitter(0.07);
            if (kind === 'return') {
                // Short carriage slide, mechanical latch clunk, and subtle margin bell.
                _playNoiseBurst(audio, buffer, 0, 0.095, 650 * _typewriterJitter(0.06), 1550 * _typewriterJitter(0.06), 1.6, 0.06 * vol, rate);
                _playNoiseBurst(audio, buffer, 0.088, 0.042, 460 * _typewriterJitter(0.07), 280, 1.3, 0.17 * vol, 0.85 * rate);
                _playTypewriterBell(audio, 0.015);
                return;
            }
            if (kind === 'space') {
                // Lower hollow spacebar thock with a soft escapement tick.
                _playNoiseBurst(audio, buffer, 0, 0.048, 240 * _typewriterJitter(0.08), 160, 1.2, 0.16 * vol, 0.8 * rate);
                _playNoiseBurst(audio, buffer, 0.004, 0.013, 1500 * _typewriterJitter(0.1), 1100, 2.2, 0.055 * vol, rate);
                return;
            }
            if (kind === 'backspace') {
                // Lighter, tighter ratchet click.
                _playNoiseBurst(audio, buffer, 0, 0.018, 1750 * _typewriterJitter(0.1), 1300, 2.8, 0.075 * vol, 1.08 * rate);
                return;
            }
            // Regular keys: crisp platen clack layered over a weighted body thunk.
            _playNoiseBurst(audio, buffer, 0, 0.015, 2400 * _typewriterJitter(0.1), 1750, 2.4, 0.11 * vol, rate);
            _playNoiseBurst(audio, buffer, 0.002, 0.036, 420 * _typewriterJitter(0.1), 260, 1.4, 0.12 * vol, 0.9 * rate);
        }

        function _typewriterCanFollow() {
            if (!_typewriterOn || !_pmView || !_pmEditMode || _typewriterPointerDown) return false;
            if (!_pmView.hasFocus() || !_pmView.state.selection.$cursor) return false;
            // Native selection can lead ProseMirror's selection by a frame.
            var selection = window.getSelection();
            return !selection || selection.isCollapsed;
        }

        function typewriterCaretLine(preferDom) {
            if (!_typewriterCanFollow()) return null;
            var host = document.getElementById('sceneProseHost');
            if (!host) return null;
            try {
                // After a click, native selection can lead ProseMirror's state
                // until the next sync. Read the line the writer actually clicked
                // so the first keypress there does not look like a line jump.
                var coords = null;
                if (preferDom) {
                    var selection = window.getSelection();
                    if (selection && selection.isCollapsed && selection.rangeCount
                            && selection.focusNode && _pmView.dom.contains(selection.focusNode)) {
                        var domPos = null;
                        try { domPos = _pmView.posAtDOM(selection.focusNode, selection.focusOffset); } catch (e) {}
                        if (domPos !== null && domPos !== _pmView.state.selection.head) {
                            var rect = selection.getRangeAt(0).getBoundingClientRect();
                            coords = rect.height > 0 ? rect : _pmView.coordsAtPos(domPos);
                        }
                    }
                }
                if (!coords) coords = _typewriterCaretCoords();
                var top = host.getBoundingClientRect().top;
                var highlight = document.getElementById('typewriterLineHighlight');
                return {host: host, top: coords.top - top, bottom: coords.bottom - top,
                    highlighted: !!highlight && !highlight.hidden};
            } catch (e) { return null; }
        }

        function _typewriterSameLine(before, after) {
            return before && after && before.host === after.host
                && _typewriterRowsOverlap(before, after);
        }

        function _typewriterRowsOverlap(before, after) {
            return Math.max(before.top, after.top) < Math.min(before.bottom, after.bottom);
        }

        function _typewriterCaretCoords() {
            var pos = _pmView.state.selection.head;
            var affinity = _typewriterCaretAffinity;
            return _pmView.coordsAtPos(pos, affinity && affinity.view === _pmView && affinity.pos === pos ? -1 : 1);
        }

        function typewriterBeforeKeydown(event) {
            _typewriterVerticalDirection = !event.altKey && !event.ctrlKey && !event.metaKey && !event.shiftKey
                ? (event.key === 'ArrowUp' ? -1 : event.key === 'ArrowDown' ? 1 : 0) : 0;
            if (!event.repeat && event.key === 'Enter' && !event.altKey && !event.ctrlKey && !event.metaKey && !event.isComposing
                    && _pmView && event.target === _pmView.dom) _playTypewriterSound('return');
        }

        function _typewriterVerticalAffinity(previousLine, direction) {
            var pos = _pmView.state.selection.head;
            var hostTop = previousLine.host.getBoundingClientRect().top;
            var middle = (previousLine.top + previousLine.bottom) / 2;
            function distance(side) {
                var coords = _pmView.coordsAtPos(pos, side);
                var line = {top: coords.top - hostTop, bottom: coords.bottom - hostTop};
                if (_typewriterRowsOverlap(previousLine, line)) return Infinity;
                var delta = direction * ((line.top + line.bottom) / 2 - middle);
                return delta > 0 ? delta : Infinity;
            }
            // Up/Down can also land at an ambiguous soft wrap. Choose the
            // nearest row in the key's direction, rather than skipping a row.
            if (distance(-1) < distance(1)) {
                _typewriterCaretAffinity = {view: _pmView, pos: pos};
            }
        }

        function typewriterLineBoundary(direction, extend) {
            return function(state, dispatch, view) {
                if (!_typewriterOn || !_pmEditMode || view !== _pmView || !state.selection.$head.parent.isTextblock) return false;
                var selection = view.dom.ownerDocument.getSelection();
                if (!selection || typeof selection.modify !== 'function' || !view.dom.contains(selection.focusNode)) return false;
                if (!dispatch) return true;
                var before = _typewriterCaretCoords();
                // Find the boundary from a collapsed caret: extending a
                // selection by a line boundary can stall at a soft wrap.
                // After End at a soft wrap the caret shows at the end of
                // this row, but that offset also starts the next one, so
                // step back a character to stay on the row the writer sees.
                var head = state.selection.head;
                var from = head;
                var affinity = _typewriterCaretAffinity;
                if (affinity && affinity.view === view && affinity.pos === head
                        && state.selection.$head.parentOffset > 0) {
                    from = head - 1;
                }
                var start = view.domAtPos(from);
                selection.collapse(start.node, start.offset);
                // Native Home/End can scroll the whole document on macOS.
                // Let the browser locate the boundary of this wrapped line.
                selection.modify('move', direction, 'lineboundary');
                head = view.posAtDOM(selection.focusNode, selection.focusOffset);
                var anchor = extend ? state.selection.anchor : head;
                var tr = state.tr.setSelection(window._PM.TextSelection.create(state.doc, anchor, head));
                // At a soft wrap the same document offset can mean the end
                // of this line or the start of the next. Preserve End's side.
                if (!_typewriterRowsOverlap(before, view.coordsAtPos(head))
                        && _typewriterRowsOverlap(before, view.coordsAtPos(head, -1))) {
                    tr.setMeta('typewriterCaretAffinity', true);
                }
                dispatch(tr);
                return true;
            };
        }

        function _queueTypewriterHighlight() {
            if (_typewriterHighlightFrame) return;
            _typewriterHighlightFrame = requestAnimationFrame(function() {
                _typewriterHighlightFrame = 0;
                _updateTypewriterHighlight();
            });
        }

        function _invalidateTypewriterHighlight() {
            _typewriterHighlightLine = null;
            _queueTypewriterHighlight();
        }

        function _updateTypewriterHighlight() {
            var editHint = document.getElementById('twLampEditHint');
            if (editHint) editHint.hidden = !!_pmEditMode;
            var host = document.getElementById('sceneProseHost');
            var highlight = document.getElementById('typewriterLineHighlight');
            if (_typewriterObservedHost !== host && _typewriterResizeObserver) {
                _typewriterResizeObserver.disconnect();
                _typewriterObservedHost = host;
                if (host) _typewriterResizeObserver.observe(host);
            }
            var showGuide = _typewriterCanFollow();
            var positionLamp = _typewriterLampOn && _pmEditMode && !_typewriterPointerDown
                && _pmView && _pmView.state.selection.$cursor;
            if (!showGuide && highlight) highlight.hidden = true;
            if (!host || (!showGuide && !positionLamp)) return;
            var coords, element;
            try {
                coords = _typewriterCaretCoords();
                element = _pmView.domAtPos(_pmView.state.selection.head).node;
            } catch (e) {
                if (highlight) highlight.hidden = true;
                return;
            }
            if (element.nodeType !== 1) element = element.parentElement;
            var box = host.getBoundingClientRect();
            var line = {host: host, view: _pmView, width: box.width,
                top: coords.top - box.top, bottom: coords.bottom - box.top};
            // Inline fonts can have different glyph heights on the same row.
            // Keep the existing guide until the caret reaches another row.
            var reuseGuide = showGuide && highlight && _typewriterSameLine(_typewriterHighlightLine, line)
                && _typewriterHighlightLine.view === _pmView && _typewriterHighlightLine.width === line.width;
            if (reuseGuide) highlight.hidden = false;
            if (reuseGuide && !positionLamp) return;
            var zoom = workspaceZoomFactor();
            var height = Math.max((coords.bottom - coords.top) / zoom, parseFloat(getComputedStyle(element).lineHeight) || 0);
            var middle = (line.top + line.bottom) / (2 * zoom);
            if (positionLamp) {
                var surface = element.closest('.pv-callout') || host;
                var surfaceBox = surface === host ? box : surface.getBoundingClientRect();
                var x = (coords.left - surfaceBox.left) / zoom - surface.clientLeft;
                var y = middle + (box.top - surfaceBox.top) / zoom + height / 2 - surface.clientTop;
                _positionTypewriterLamp(surface, x, y);
            }
            if (!showGuide || reuseGuide) return;
            if (!highlight) {
                // Outside the editable DOM: the guide never changes the
                // document, its selection, or its layout.
                highlight = document.createElement('div');
                highlight.id = 'typewriterLineHighlight';
                highlight.className = 'typewriter-line-highlight';
                highlight.setAttribute('aria-hidden', 'true');
                host.insertBefore(highlight, host.firstChild);
            }
            _typewriterHighlightLine = line;
            highlight.style.top = (middle - height / 2) + 'px';
            highlight.style.height = height + 'px';
            highlight.hidden = false;
        }

        function _positionTypewriterLamp(surface, x, y) {
            var layer = _typewriterLampLayer;
            if (!layer || layer.parentElement !== surface) {
                if (layer) layer.remove();
                layer = document.createElement('div');
                layer.className = 'typewriter-lamp-layer';
                layer.contentEditable = 'false';
                layer.setAttribute('aria-hidden', 'true');
                layer.innerHTML = '<div class="typewriter-lamp-beam"></div><div class="typewriter-lamp-rail"></div>'
                    + '<div class="typewriter-lamp-carriage"><span class="typewriter-lamp-guide"></span></div>';
                surface.prepend(layer);
                _typewriterLampLayer = layer;
            }
            var host = document.getElementById('sceneProseHost');
            var scroller = document.querySelector('#sceneModal .modal-content');
            if (surface === host && scroller) {
                var zoom = workspaceZoomFactor();
                var sBox = scroller.getBoundingClientRect();
                var hBox = host.getBoundingClientRect();
                var railLeft = (sBox.left - hBox.left) / zoom;
                var railWidth = scroller.clientWidth / zoom;
                layer.style.setProperty('--tw-rail-left', railLeft + 'px');
                layer.style.setProperty('--tw-rail-width', railWidth + 'px');
            } else {
                layer.style.setProperty('--tw-rail-left', '0px');
                layer.style.setProperty('--tw-rail-width', '100%');
            }
            layer.style.setProperty('--typewriter-lamp-x', x + 'px');
            layer.style.setProperty('--typewriter-lamp-y', y + 'px');
        }

        function _typewriterLineTargetY(boxHeight) {
            if (_typewriterPosition === 'bottom') {
                return Math.max(boxHeight * TYPEWRITER_LINE_AT, Math.min(boxHeight * TYPEWRITER_LINE_AT_BOTTOM, boxHeight - TYPEWRITER_BOTTOM_CLEARANCE));
            }
            return boxHeight * TYPEWRITER_LINE_AT;
        }

        function _typewriterCenterCaret(force) {
            if (force) {
                if (!_typewriterOn || !_pmView || !_pmEditMode || !_pmView.state.selection.$cursor) return;
            } else if (!_typewriterCanFollow()) {
                return;
            }
            var scrollEl = document.querySelector('#sceneModal .modal-content');
            if (!scrollEl) return;
            var coords;
            try { coords = _typewriterCaretCoords(); } catch (e) { return; }
            var box = scrollEl.getBoundingClientRect();
            var lineMiddle = (coords.top + coords.bottom) / 2;
            var delta = lineMiddle - (box.top + _typewriterLineTargetY(box.height));
            if (Math.abs(delta) < 2) return;
            _sceneScrollIsOursUntil = performance.now() + 100;
            scrollEl.scrollBy({top: delta / workspaceZoomFactor(), behavior: 'instant'});
        }

        // Called from the editor's dispatchTransaction for every transaction.
        function typewriterAfterTransaction(tr, previousLine) {
            var verticalDirection = _typewriterVerticalDirection;
            if (tr.docChanged || tr.selectionSet) _typewriterVerticalDirection = 0;
            if (tr.getMeta('typewriterCaretAffinity')) {
                _typewriterCaretAffinity = {view: _pmView, pos: _pmView.state.selection.head};
            } else if (tr.docChanged || tr.selectionSet || tr.getMeta('pointer')) {
                _typewriterCaretAffinity = null;
            }
            if (verticalDirection && previousLine && !tr.docChanged && tr.selectionSet
                    && !tr.getMeta('pointer') && _typewriterCanFollow()) {
                _typewriterVerticalAffinity(previousLine, verticalDirection);
            }
            if (tr.docChanged) _typewriterHighlightLine = null;
            _queueTypewriterHighlight();
            if (!_typewriterCanFollow() || tr.getMeta('pointer')) {
                _cancelTypewriterFrame();
                return;
            }
            if (!tr.docChanged && !tr.selectionSet) return;
            if (previousLine && (tr.docChanged || previousLine.highlighted)
                    && _typewriterSameLine(previousLine, typewriterCaretLine())) return;
            // After ProseMirror's own scroll-into-view for this transaction.
            _cancelTypewriterFrame();
            _typewriterFrame = requestAnimationFrame(function() {
                _typewriterFrame = 0;
                _typewriterCenterCaret();
            });
        }
        window.typewriterAfterTransaction = typewriterAfterTransaction;

        // A queued typing frame must never move the page under a pointer
        // that has just landed. Drag selections don't always carry the
        // editor's pointer metadata, so track the gesture itself as well.
        document.addEventListener('pointerdown', function(event) {
            if (!_pmEditMode || !event.target.closest || !event.target.closest('#sceneProseHost')) return;
            _typewriterPointerDown = true;
            _typewriterCaretAffinity = null;
            _cancelTypewriterFrame();
            _queueTypewriterHighlight();
        }, true);
        function _typewriterEndPointer() {
            _typewriterPointerDown = false;
            _queueTypewriterHighlight();
        }
        document.addEventListener('pointerup', _typewriterEndPointer, true);
        document.addEventListener('pointercancel', _typewriterEndPointer, true);
        document.addEventListener('selectionchange', _queueTypewriterHighlight);
        document.addEventListener('focusin', _queueTypewriterHighlight);
        document.addEventListener('focusout', _queueTypewriterHighlight);
        document.addEventListener('beforeinput', function(event) {
            if (!_typewriterLampOn || !_typewriterSoundsOn || !_pmView || event.target !== _pmView.dom) return;
            var type = event.inputType;
            if (type === 'insertFromPaste' || type === 'insertFromDrop' || type === 'insertFromYank') return;
            if (type === 'insertParagraph' || type === 'insertLineBreak') {
                _playTypewriterSound('return');
            } else if (type === 'deleteContentBackward' || type === 'deleteContentForward') {
                _playTypewriterSound('backspace');
            } else if (type === 'insertText' || type === 'insertCompositionText') {
                if (event.data && event.data.length > 2) return;
                _playTypewriterSound(event.data === ' ' ? 'space' : 'key');
            }
        }, true);
        window.addEventListener('resize', function() {
            _invalidateTypewriterHighlight();
            positionTypewriterPopover();
        });
        window.addEventListener('proseview:workspace-metrics', function() {
            _invalidateTypewriterHighlight();
            positionTypewriterPopover();
        });
        window.addEventListener('blur', function() {
            _typewriterPointerDown = false;
            _cancelTypewriterFrame();
            _queueTypewriterHighlight();
        });
