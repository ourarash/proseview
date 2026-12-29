// ── Visual Beat Map for Proseview ─────────────────────────────────────────
// Provides an abstract narrative progression map of a scene with:
// - Bidirectional tension sparkline curve
// - Ordered moments (dialogue, action, silent reaction, interiority)
// - Verbatim source references with synchronized prose jumps
// - Locked constant-height horizontal strip (above prose) and vertical right dock tab
//
// Loaded with the first scene by 72-beatmap-loader.js (inlined in a static
// copy of the book), so it adds nothing to the dashboard.
(function () {
    var _beatMapCurrentScene = null;
    var _beatMapData = null;
    var _beatMapPlacement = 'vertical';
    var _beatMapSelectedBeat = 1;
    var _beatMapSelectedMoment = 1;
    var _beatMapIsZoomed = false;
    var _beatMapAgent = 'claude';
    var _beatMapIsUpdating = false;
    var _beatMapUpdatingScene = null;
    var _beatMapStale = false;
    var _beatMapCollapsedBeats = {};
    var _beatMapOpSeq = 0;
    var _beatMapGenerateStartedAt = 0;
    var _beatMapGenerateTimer = null;
    var _beatMapGeneratePollTimer = null;
    var _beatMapGenerateStatus = null;
    // True when the page picked up a generation already running on the
    // server (after a reload), so no request of ours will bring its result.
    var _beatMapResumed = false;

    var ALLOWED_MOMENT_TYPES = ['dialogue', 'action', 'silent_reaction', 'interiority'];

    function escHtml(s) {
        if (s === null || s === undefined) return '';
        return String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
    }

    var BEAT_PALETTE = [
        '#34d399', // Beat 1: Mint / Emerald
        '#fbbf24', // Beat 2: Amber / Gold
        '#38bdf8', // Beat 3: Sky Blue / Cyan
        '#f87171', // Beat 4: Coral / Salmon Red
        '#c084fc', // Beat 5: Purple / Lilac
        '#fb923c', // Beat 6: Warm Orange
        '#818cf8', // Beat 7: Indigo
        '#f472b6', // Beat 8: Rose Pink
        '#2dd4bf', // Beat 9: Teal
        '#a3e635'  // Beat 10: Lime
    ];

    function getBeatColor(order) {
        var num = parseInt(order, 10);
        if (isNaN(num) || num < 1) num = 1;
        return BEAT_PALETTE[(num - 1) % BEAT_PALETTE.length];
    }

    function getTensionRubric(tension) {
        var t = (typeof tension === 'number') ? tension : 50;
        if (t <= 25) return { label: 'Low', color: '#34d399', bg: 'rgba(52, 211, 153, 0.15)' };
        if (t <= 50) return { label: 'Moderate', color: '#fbbf24', bg: 'rgba(251, 191, 36, 0.15)' };
        if (t <= 75) return { label: 'High', color: '#fb923c', bg: 'rgba(251, 146, 60, 0.15)' };
        return { label: 'Crisis', color: '#f87171', bg: 'rgba(248, 113, 113, 0.15)' };
    }

    function formatElapsed(sec) {
        var s = Math.max(0, Math.floor(sec || 0));
        var m = Math.floor(s / 60);
        var rem = s % 60;
        return m + ':' + (rem < 10 ? '0' : '') + rem;
    }

    var BEATMAP_AGENTS = [
        {value: 'claude', label: 'Claude'},
        {value: 'codex', label: 'Codex'},
        {value: 'agy', label: 'Agy'}
    ];
    // A map needs an agent that can run. The sample book and shared
    // snapshots have none; installed, an agent the app did not detect is
    // offered greyed out, and with none at all the buttons say why instead
    // of starting a run that can only fail.
    var _beatMapAvailabilityRequested = false;
    function beatMapAgentAvailable(value) {
        if (window.PROSEVIEW_STATIC) return false;
        var rows = (typeof _discussAgentAvailability === 'object' && _discussAgentAvailability) || {};
        return !rows[value] || rows[value].available !== false;
    }
    function beatMapNoAgent() {
        return !BEATMAP_AGENTS.some(function(opt) { return beatMapAgentAvailable(opt.value); });
    }
    function beatMapNoAgentText() {
        return window.PROSEVIEW_STATIC
            ? 'Beat Map uses an AI agent—Codex (OpenAI), Claude, or Antigravity (Google Gemini)—to map tension and beats in your scene. This copy of the book runs in your browser, where no agent was detected. Install Proseview on your computer to generate Beat Maps.'
            : 'Beat Map needs Codex, Claude, or Antigravity installed and signed in on this computer. None was detected.';
    }
    function beatMapDisabledAttr(isGenerating) {
        return isGenerating || beatMapNoAgent() ? ' disabled' : '';
    }
    function beatMapEnsureAvailability() {
        if (window.PROSEVIEW_STATIC || _beatMapAvailabilityRequested || typeof loadDiscussAgentAvailability !== 'function') return;
        if (typeof _discussAgentAvailability === 'object' && Object.keys(_discussAgentAvailability).length) return;
        _beatMapAvailabilityRequested = true;
        loadDiscussAgentAvailability().then(function() {
            if (!beatMapNoAgent() && beatMapAgentAvailable(_beatMapAgent)) return;
            renderSceneBeatMapPane();
            renderHorizontalStrip();
        });
    }
    function beatMapAgentOptionsHtml() {
        if (!beatMapAgentAvailable(_beatMapAgent)) {
            var first = BEATMAP_AGENTS.find(function(opt) { return beatMapAgentAvailable(opt.value); });
            if (first) _beatMapAgent = first.value;
        }
        return BEATMAP_AGENTS.map(function(opt) {
            var ok = beatMapAgentAvailable(opt.value);
            return '<option value="' + opt.value + '"' + (_beatMapAgent === opt.value ? ' selected' : '') + (ok ? '' : ' disabled') + '>'
                + opt.label + (ok ? '' : ' (not detected)') + '</option>';
        }).join('');
    }
    function getGenerationStageInfo(elapsedSec, status, agent) {
        var agentName = (agent === 'codex' ? 'Codex' : (agent === 'agy' ? 'Agy' : 'Claude'));
        var wordCount = (status && status.word_count) ? status.word_count : 0;
        var totalParas = (status && status.total_paragraphs) ? status.total_paragraphs : 0;
        var draftLen = (status && typeof status.draft_length === 'number') ? status.draft_length : 0;
        var tokensStarted = !!(status && status.tokens_started);

        var countText = '';
        if (wordCount > 0 && totalParas > 0) {
            countText = wordCount.toLocaleString() + ' words \u00b7 ' + totalParas + ' paragraphs';
        } else if (wordCount > 0) {
            countText = wordCount.toLocaleString() + ' words';
        }

        if (tokensStarted || draftLen > 0) {
            var streamProgress = Math.min(45, Math.floor(draftLen / 65));
            var percent = Math.min(95, 50 + streamProgress);
            // The agent's raw character count meant nothing to a writer; the
            // bar still moves with it.
            var sub = countText ? 'Writing the map for ' + countText : 'Writing the map';

            return {
                percent: percent,
                stage: 'Writing beats and moments…',
                subtext: sub
            };
        }

        if (elapsedSec <= 4) {
            var p = Math.min(20, Math.floor(5 + elapsedSec * 3.5));
            return {
                percent: p,
                stage: 'Initializing ' + agentName + '…',
                subtext: countText || 'Loading scene context'
            };
        } else if (elapsedSec <= 15) {
            var p2 = Math.min(38, Math.floor(20 + (elapsedSec - 4) * 1.6));
            return {
                percent: p2,
                stage: agentName + ' reading scene & evaluating dramatic tension…',
                subtext: countText ? 'Analyzing ' + countText : 'Analyzing scene narrative arc'
            };
        } else if (elapsedSec <= 30) {
            var p3 = Math.min(46, Math.floor(38 + (elapsedSec - 15) * 0.5));
            return {
                percent: p3,
                stage: agentName + ' synthesizing beats, pacing & dialogue…',
                subtext: countText ? 'Synthesizing ' + countText : 'Synthesizing beat progression'
            };
        } else {
            var p4 = Math.min(49, Math.floor(46 + (elapsedSec - 30) * 0.08));
            return {
                percent: p4,
                stage: agentName + ' reasoning across narrative arc…',
                subtext: 'Deep scene analysis in progress (' + formatElapsed(elapsedSec) + ' elapsed)'
            };
        }
    }

    function _beatMapSpinner(sm) {
        if (typeof pvProgressSpinnerSvg === 'function') {
            return pvProgressSpinnerSvg(sm ? 'pv-prog-spinner-sm' : '');
        }
        return '';
    }

    function _beatMapSceneTitle(scenePath) {
        if (scenePath && typeof meta === 'object' && meta && meta[scenePath] && meta[scenePath].title) {
            return String(meta[scenePath].title);
        }
        return scenePath ? String(scenePath).split('/').pop().replace(/\.md$/i, '') : 'Scene';
    }

    function _beatMapProgressVisible() {
        if (!_beatMapUpdatingScene) return false;
        if (document.documentElement.dataset.view !== 'scene') return false;
        if (_beatMapCurrentScene !== _beatMapUpdatingScene) return false;
        var strip = document.getElementById('sceneBeatMapStripContainer');
        if (strip && !strip.hidden) return true;
        var pane = document.getElementById('sceneBeatMapPane');
        if (pane && !pane.hidden && document.body.classList.contains('discuss-open')) return true;
        return false;
    }

    function _beatMapReturnToScene(scenePath) {
        var target = scenePath || _beatMapUpdatingScene || '';
        if (typeof pvStatusPill === 'object' && pvStatusPill) pvStatusPill.hide('beatmap');
        if (target && (document.documentElement.dataset.view !== 'scene' || _beatMapCurrentScene !== target) && typeof openSceneModal === 'function') {
            openSceneModal(target);
        }
        if (typeof showScenePanelTab === 'function') showScenePanelTab('beats');
    }

    function _beatMapSyncFloatingPill() {
        if (typeof pvStatusPill !== 'object' || !pvStatusPill) return;
        if (!_beatMapUpdatingScene) return;
        if (_beatMapProgressVisible()) {
            pvStatusPill.hide('beatmap');
            return;
        }
        var elapsedSec = Math.max(0, Math.floor((Date.now() - _beatMapGenerateStartedAt) / 1000));
        var elapsedFormatted = formatElapsed(elapsedSec);
        var stageInfo = getGenerationStageInfo(elapsedSec, _beatMapGenerateStatus, _beatMapAgent);
        var target = _beatMapUpdatingScene;
        pvStatusPill.show('beatmap', {
            state: 'running',
            title: 'Generating Beat Map',
            phase: stageInfo.stage + ' · ' + elapsedFormatted,
            actionLabel: 'View',
            onAction: function () { _beatMapReturnToScene(target); },
        });
    }

    function clearGenerationTimers() {
        if (_beatMapGenerateTimer) {
            clearInterval(_beatMapGenerateTimer);
            _beatMapGenerateTimer = null;
        }
        if (_beatMapGeneratePollTimer) {
            clearInterval(_beatMapGeneratePollTimer);
            _beatMapGeneratePollTimer = null;
        }
    }

    function startGenerationTimers(scenePath) {
        clearGenerationTimers();

        _beatMapGenerateTimer = setInterval(function () {
            if (_beatMapUpdatingScene !== scenePath) {
                clearGenerationTimers();
                return;
            }
            updateGenerationProgressDom();
        }, 1000);

        function pollStatus() {
            if (_beatMapUpdatingScene !== scenePath) {
                clearGenerationTimers();
                return;
            }
            fetch('/api/scene/beatmap/status?path=' + encodeURIComponent(scenePath))
                .then(function (res) { return res.json(); })
                .then(function (data) {
                    if (_beatMapUpdatingScene !== scenePath) return;
                    if (data && data.ok && data.status) {
                        if (_beatMapResumed && !data.status.active) {
                            // The job we picked up has finished: show its map.
                            clearGenerationTimers();
                            _beatMapResumed = false;
                            _beatMapUpdatingScene = null;
                            _beatMapIsUpdating = false;
                            _beatMapGenerateStatus = null;
                            if (typeof pvStatusPill === 'object' && pvStatusPill && pvStatusPill.has('beatmap')) {
                                pvStatusPill.show('beatmap', {
                                    state: 'ready',
                                    title: 'Beat Map ready',
                                    phase: _beatMapSceneTitle(scenePath),
                                    actionLabel: 'View',
                                    onAction: function () { _beatMapReturnToScene(scenePath); },
                                    autoHideMs: 5000,
                                });
                            }
                            if (scenePath === _beatMapCurrentScene) loadSceneBeatMap(scenePath);
                            return;
                        }
                        _beatMapGenerateStatus = data.status;
                        updateGenerationProgressDom();
                    }
                })
                .catch(function () {});
        }

        setTimeout(pollStatus, 800);
        _beatMapGeneratePollTimer = setInterval(pollStatus, 1500);
    }

    function updateGenerationProgressDom() {
        _beatMapSyncFloatingPill();
        var isGeneratingCurrent = (_beatMapUpdatingScene !== null && _beatMapUpdatingScene === _beatMapCurrentScene);
        if (!isGeneratingCurrent) return;

        var elapsedSec = Math.max(0, Math.floor((Date.now() - _beatMapGenerateStartedAt) / 1000));
        var elapsedFormatted = formatElapsed(elapsedSec);
        var stageInfo = getGenerationStageInfo(elapsedSec, _beatMapGenerateStatus, _beatMapAgent);

        var elapsedEls = document.querySelectorAll('.beatmap-btn-elapsed');
        elapsedEls.forEach(function (el) {
            el.textContent = elapsedFormatted;
        });

        var fillEls = document.querySelectorAll('.beatmap-progress-bar-fill');
        fillEls.forEach(function (fill) {
            fill.style.width = stageInfo.percent + '%';
        });

        var stageEls = document.querySelectorAll('.beatmap-progress-stage');
        stageEls.forEach(function (st) {
            st.innerHTML = (st.closest('.beatmap-inline-progress-wrap') ? _beatMapSpinner(true) + ' ' : '') + escHtml(stageInfo.stage);
        });

        var timeEls = document.querySelectorAll('.beatmap-progress-time');
        timeEls.forEach(function (t) {
            t.textContent = elapsedFormatted;
        });

        var subtextEls = document.querySelectorAll('.beatmap-progress-subtext');
        subtextEls.forEach(function (sub) {
            sub.innerHTML = _beatMapSpinner(true) + ' ' + escHtml(stageInfo.subtext);
        });

        var crumbEl = document.getElementById('stripSubbarCrumb');
        if (crumbEl) {
            crumbEl.textContent = stageInfo.stage + ' (' + elapsedFormatted + ')';
        }
    }

    function getBeatFractions(beats) {
        if (!beats || !beats.length) return [];
        var totalSpan = 0;
        var spans = beats.map(function (b) {
            var startP = (typeof b.start_paragraph === 'number') ? b.start_paragraph : 0;
            var endP = (typeof b.end_paragraph === 'number') ? b.end_paragraph : startP;
            var span = Math.max(1, endP - startP + 1);
            totalSpan += span;
            return span;
        });

        var cum = 0;
        return beats.map(function (b, i) {
            var span = spans[i];
            var startPct = (cum / totalSpan) * 100;
            var widthPct = (span / totalSpan) * 100;
            var centerPct = startPct + (widthPct / 2);
            cum += span;
            return {
                order: parseInt(b.order, 10) || (i + 1),
                span: span,
                startPct: startPct,
                widthPct: widthPct,
                centerPct: centerPct
            };
        });
    }

    function renderPacingBarHtml(beats, activeBeatOrder) {
        if (!beats || !beats.length) return '';
        var fractions = getBeatFractions(beats);
        var segmentsHtml = beats.map(function (b, i) {
            var bOrder = fractions[i] ? fractions[i].order : (parseInt(b.order, 10) || (i + 1));
            var isActive = (bOrder === activeBeatOrder);
            var color = getBeatColor(bOrder);
            var startP = (typeof b.start_paragraph === 'number') ? b.start_paragraph : 0;
            var endP = (typeof b.end_paragraph === 'number') ? b.end_paragraph : startP;
            var span = fractions[i] ? fractions[i].span : 1;
            var t = (typeof b.estimated_tension === 'number') ? b.estimated_tension : 50;
            var rubric = getTensionRubric(t);
            var title = 'Beat ' + bOrder + ': ' + (b.title || '') + ' (¶' + startP + '–' + endP + ') · Tension ' + t + '/100 (' + rubric.label + ')';
            var cls = 'pacing-segment' + (isActive ? ' active-segment' : '');
            return '<div class="' + cls + '" data-beat-order="' + escHtml(String(bOrder)) + '" style="flex:' + span + '; background:' + color + ';" title="' + escHtml(title) + '"></div>';
        }).join('');

        return '<div class="pacing-bar-track" role="navigation" aria-label="Scene Beat Pacing">' + segmentsHtml + '</div>';
    }

    // A quote that opens with its own quotation mark (most dialogue) is
    // shown as written; anything else is wrapped in curly quotes.
    function quotedMoment(text) {
        var t = String(text || '').trim();
        if (/^["\u201c\u2018']/.test(t)) return escHtml(t);
        return '\u201c' + escHtml(t) + '\u201d';
    }

    function safeMomentType(type) {
        if (typeof type !== 'string') return 'action';
        var clean = type.toLowerCase().trim().replace(/[^a-z0-9_-]/g, '');
        return ALLOWED_MOMENT_TYPES.indexOf(clean) !== -1 ? clean : 'action';
    }

    function isMomentAnchorValid(m) {
        if (!m) return false;
        if (m.valid_anchor === false) return false;
        if (m.source_ref && m.source_ref.valid_anchor === false) return false;
        return true;
    }

    function renderTensionInfoTooltip() {
        return '<span class="tension-title-wrap">' +
            '<span>Dramatic Tension Trajectory</span>' +
            '<span class="tension-info-btn" tabindex="0" role="button" aria-label="Dramatic Tension guide and rubric">' +
            '<svg class="tension-info-icon" width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">' +
            '<circle cx="12" cy="12" r="10"></circle>' +
            '<line x1="12" y1="16" x2="12" y2="12"></line>' +
            '<line x1="12" y1="8" x2="12.01" y2="8"></line>' +
            '</svg>' +
            '<div class="tension-tooltip-popover">' +
            '<div class="tension-tooltip-title">Dramatic Tension (0–100)</div>' +
            '<div class="tension-tooltip-desc">Measures narrative stakes, psychological pressure, conflict, uncertainty, and emotional intensity across each beat.</div>' +
            '<div class="tension-rubric-grid">' +
            '<div class="rubric-row"><span class="rubric-score">0–25</span><span class="rubric-label"><strong>Low:</strong> Calm exposition, domestic routine, low stakes</span></div>' +
            '<div class="rubric-row"><span class="rubric-score">26–50</span><span class="rubric-label"><strong>Moderate:</strong> Simmering friction, subtle unease, curiosity</span></div>' +
            '<div class="rubric-row"><span class="rubric-score">51–75</span><span class="rubric-label"><strong>High:</strong> Active confrontation, escalation, urgency</span></div>' +
            '<div class="rubric-row"><span class="rubric-score">76–100</span><span class="rubric-label"><strong>Crisis:</strong> Climax, major turning point, acute stakes</span></div>' +
            '</div>' +
            '</div>' +
            '</span>' +
            '</span>';
    }

    // Load initial user preferences from localStorage
    try {
        var savedPlacement = localStorage.getItem('proseview_beatmap_placement');
        if (savedPlacement === 'horizontal' || savedPlacement === 'vertical') {
            _beatMapPlacement = savedPlacement;
        }
        var savedAgent = localStorage.getItem('proseview_beatmap_agent');
        if (savedAgent === 'claude' || savedAgent === 'codex' || savedAgent === 'agy') {
            _beatMapAgent = savedAgent;
        }
    } catch (e) { }

    function getActiveBeat() {
        if (!_beatMapData || !_beatMapData.beats || !_beatMapData.beats.length) return null;
        var b = _beatMapData.beats.find(function (beat) { return beat.order === _beatMapSelectedBeat; });
        return b || _beatMapData.beats[0];
    }

    function getAllMoments() {
        if (!_beatMapData || !_beatMapData.beats) return [];
        var all = [];
        _beatMapData.beats.forEach(function (beat) {
            (beat.moments || []).forEach(function (m) {
                all.push(Object.assign({}, m, { beatOrder: beat.order }));
            });
        });
        return all;
    }

    function getActiveMoment() {
        var all = getAllMoments();
        if (!all.length) return null;
        var found = all.find(function (m) { return m.order === _beatMapSelectedMoment; });
        return found || all[0];
    }

    // ── API & Persistence ─────────────────────────────────────────────────
    function loadSceneBeatMap(scenePath, callback) {
        if (!scenePath) return;
        var seq = ++_beatMapOpSeq;
        var targetScene = scenePath;
        var isNewScene = (_beatMapCurrentScene !== scenePath);
        _beatMapCurrentScene = scenePath;

        if (isNewScene) {
            _beatMapData = null;
            _beatMapStale = false;
            _beatMapSelectedMoment = 1;
            _beatMapSelectedBeat = 1;
            _beatMapIsZoomed = false;
            _beatMapCollapsedBeats = {};
            // The Setups & payoffs and Diagram views keep per-scene state.
            _beatMapPayoffOpen = loadBeatMapPayoffOpen(scenePath);
            _beatMapPayoffPick = null;
            _beatMapActiveThread = -1;
            _beatMapDiagramCache = null;
            renderCurrentPlacement();
            _beatMapSyncFloatingPill();
        }

        fetch('/api/scene/beatmap?path=' + encodeURIComponent(scenePath))
            .then(function (res) { return res.json(); })
            .then(function (data) {
                if (seq !== _beatMapOpSeq || targetScene !== _beatMapCurrentScene) return;
                if (data.beatmap && data.beatmap.scene_path && data.beatmap.scene_path !== _beatMapCurrentScene) return;
                if (_beatMapData && data.beatmap && data.beatmap.generated_at && _beatMapData.generated_at && data.beatmap.generated_at < _beatMapData.generated_at) {
                    return; // Stale delayed load arrived after fresher generation; keep fresh map
                }
                if (data.current_revision_hash) {
                    _beatMapSceneRevision = { path: targetScene, hash: data.current_revision_hash };
                }
                if (data.ok && data.has_map) {
                    _beatMapData = data.beatmap;
                    _beatMapStale = !!data.stale;
                    // The picker names the agent that made this map, so
                    // Update asks the same one.
                    var maker = String(data.beatmap.agent_used || '').toLowerCase();
                    if (maker === 'claude' || maker === 'codex' || maker === 'agy') _beatMapAgent = maker;
                } else {
                    _beatMapData = null;
                    _beatMapStale = false;
                }
                syncStaleIndicator();
                renderCurrentPlacement();
                resumeRunningGeneration(targetScene);
                if (typeof callback === 'function') callback();
            })
            .catch(function (err) {
                if (seq !== _beatMapOpSeq || targetScene !== _beatMapCurrentScene) return;
                console.warn('[proseview] Failed to load beat map:', err);
                _beatMapData = null;
                renderCurrentPlacement();
            });
    }

    // A reload while a map is being made loses the request's answer; ask
    // the server whether a job is still running and follow it to the end.
    function resumeRunningGeneration(scenePath) {
        if (!scenePath || _beatMapUpdatingScene) return;
        fetch('/api/scene/beatmap/status?path=' + encodeURIComponent(scenePath))
            .then(function (res) { return res.json(); })
            .then(function (data) {
                var st = data && data.ok && data.status;
                if (!st || !st.active || _beatMapUpdatingScene || scenePath !== _beatMapCurrentScene) return;
                _beatMapUpdatingScene = scenePath;
                _beatMapIsUpdating = true;
                _beatMapResumed = true;
                _beatMapGenerateStartedAt = Date.now() - (st.elapsed_seconds || 0) * 1000;
                _beatMapGenerateStatus = st;
                if (st.agent) _beatMapAgent = st.agent;
                startGenerationTimers(scenePath);
                renderCurrentPlacement();
            })
            .catch(function () {});
    }

    function updateSceneBeatMap() {
        if (!_beatMapCurrentScene && typeof paths !== 'undefined' && typeof curIdx !== 'undefined' && paths[curIdx]) {
            _beatMapCurrentScene = paths[curIdx];
        }
        if (!_beatMapCurrentScene) return;
        if (_beatMapUpdatingScene === _beatMapCurrentScene) return;

        var opSeq = ++_beatMapOpSeq;
        var generatingScene = _beatMapCurrentScene;
        _beatMapUpdatingScene = generatingScene;
        _beatMapIsUpdating = true;
        _beatMapGenerateStartedAt = Date.now();
        _beatMapGenerateStatus = null;
        startGenerationTimers(generatingScene);
        renderCurrentPlacement();

        var payload = {
            path: generatingScene,
            agent: _beatMapAgent
        };

        fetch('/api/scene/beatmap/generate', {
            method: 'POST',
            headers: (typeof pvHeaders === 'function') ? pvHeaders() : { 'Content-Type': 'application/json' },
            body: JSON.stringify(payload)
        })
            .then(function (res) {
                if (!res.ok) {
                    return res.json().then(function (d) {
                        throw new Error(d.error || ('HTTP ' + res.status));
                    }).catch(function (e) {
                        throw new Error(e.message || ('HTTP ' + res.status));
                    });
                }
                return res.json();
            })
            .then(function (data) {
                clearGenerationTimers();
                _beatMapGenerateStatus = null;
                _beatMapGenerateStartedAt = 0;
                if (_beatMapUpdatingScene === generatingScene) {
                    _beatMapUpdatingScene = null;
                }
                _beatMapIsUpdating = (_beatMapUpdatingScene !== null && _beatMapUpdatingScene === _beatMapCurrentScene);
                var hadBeatPill = typeof pvStatusPill === 'object' && pvStatusPill && pvStatusPill.has('beatmap');
                if (data.ok && data.beatmap && hadBeatPill) {
                    pvStatusPill.show('beatmap', {
                        state: 'ready',
                        title: 'Beat Map ready',
                        phase: _beatMapSceneTitle(generatingScene),
                        actionLabel: 'View',
                        onAction: function () { _beatMapReturnToScene(generatingScene); },
                        autoHideMs: 5000,
                    });
                } else if (hadBeatPill && !(data.ok && data.beatmap)) {
                    pvStatusPill.hide('beatmap');
                }

                if (opSeq !== _beatMapOpSeq || generatingScene !== _beatMapCurrentScene) {
                    renderCurrentPlacement();
                    return;
                }
                if (data.beatmap && data.beatmap.scene_path && data.beatmap.scene_path !== _beatMapCurrentScene) {
                    renderCurrentPlacement();
                    return;
                }
                if (data.ok && data.beatmap) {
                    _beatMapData = data.beatmap;
                    _beatMapStale = !!data.stale;
                    syncStaleIndicator();
                    renderCurrentPlacement();
                } else {
                    var errMsg = data.error || 'unknown error';
                    if (typeof sidebarShowToast === 'function') {
                        sidebarShowToast('Beat map generation failed: ' + errMsg, true);
                    }
                    window.dispatchEvent(new CustomEvent('beatmap-generation-failed', {
                        detail: { scene_path: generatingScene, error: errMsg }
                    }));
                    renderCurrentPlacement();
                }
            })
            .catch(function (err) {
                clearGenerationTimers();
                _beatMapGenerateStatus = null;
                _beatMapGenerateStartedAt = 0;
                if (_beatMapUpdatingScene === generatingScene) {
                    _beatMapUpdatingScene = null;
                }
                _beatMapIsUpdating = (_beatMapUpdatingScene !== null && _beatMapUpdatingScene === _beatMapCurrentScene);
                if (typeof pvStatusPill === 'object' && pvStatusPill) pvStatusPill.hide('beatmap');
                if (opSeq !== _beatMapOpSeq || generatingScene !== _beatMapCurrentScene) {
                    renderCurrentPlacement();
                    return;
                }
                var errMsg = err.message || String(err);
                if (typeof sidebarShowToast === 'function') {
                    sidebarShowToast('Beat map request failed: ' + errMsg, true);
                }
                window.dispatchEvent(new CustomEvent('beatmap-generation-failed', {
                    detail: { scene_path: generatingScene, error: errMsg }
                }));
                renderCurrentPlacement();
            });
    }

    function deleteSceneBeatMap(scenePath) {
        if (!scenePath) return;
        fetch('/api/scene/beatmap/delete', {
            method: 'POST',
            headers: (typeof pvHeaders === 'function') ? pvHeaders() : { 'Content-Type': 'application/json' },
            body: JSON.stringify({ path: scenePath })
        })
            .then(function (res) { return res.json(); })
            .then(function (data) {
                if (data && data.ok) {
                    if (_beatMapCurrentScene === scenePath) {
                        clearGenerationTimers();
                        _beatMapData = null;
                        _beatMapStale = false;
                        _beatMapUpdatingScene = null;
                        _beatMapIsUpdating = false;
                        syncStaleIndicator();
                        renderCurrentPlacement();
                    }
                    window.dispatchEvent(new CustomEvent('beatmap-deleted', { detail: { scene_path: scenePath } }));
                } else {
                    if (typeof sidebarShowToast === 'function') {
                        sidebarShowToast('Failed to delete beat map: ' + (data.error || 'unknown error'), true);
                    }
                    renderCurrentPlacement();
                }
            })
            .catch(function (err) {
                if (typeof sidebarShowToast === 'function') {
                    sidebarShowToast('Failed to delete beat map: ' + (err.message || String(err)), true);
                }
                renderCurrentPlacement();
            });
    }

    function renderTrashIconSvg() {
        return '<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">' +
            '<polyline points="3 6 5 6 21 6"></polyline>' +
            '<path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6m3 0V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"></path>' +
            '</svg>';
    }

    function bindDeleteHandler(containerEl, scenePath) {
        if (!containerEl || !scenePath) return;

        function renderDefault() {
            containerEl.innerHTML =
                '<button type="button" class="beatmap-delete-btn" title="Delete beat map for this scene" aria-label="Delete beat map">' +
                renderTrashIconSvg() +
                '</button>';

            var btn = containerEl.querySelector('.beatmap-delete-btn');
            if (btn) {
                btn.onclick = function (e) {
                    e.preventDefault();
                    e.stopPropagation();
                    renderConfirm();
                };
            }
        }

        function renderConfirm() {
            containerEl.innerHTML =
                '<div class="beatmap-delete-confirm-wrap">' +
                '<span class="beatmap-delete-prompt">Delete map?</span>' +
                '<button type="button" class="beatmap-delete-confirm-btn" title="Confirm deletion">Delete</button>' +
                '<button type="button" class="beatmap-delete-cancel-btn" title="Cancel">Cancel</button>' +
                '</div>';

            var confirmBtn = containerEl.querySelector('.beatmap-delete-confirm-btn');
            var cancelBtn = containerEl.querySelector('.beatmap-delete-cancel-btn');

            if (cancelBtn) {
                cancelBtn.onclick = function (e) {
                    e.preventDefault();
                    e.stopPropagation();
                    renderDefault();
                };
            }

            if (confirmBtn) {
                confirmBtn.onclick = function (e) {
                    e.preventDefault();
                    e.stopPropagation();
                    confirmBtn.disabled = true;
                    confirmBtn.textContent = '…';
                    deleteSceneBeatMap(scenePath);
                };
            }
        }

        renderDefault();
    }

    function syncStaleIndicator() {
        var tab = document.getElementById('utilityTabBeats');
        if (tab) {
            tab.classList.remove('utility-tab-attention');
        }
    }

    // ── Strip & Dock Placement Control ───────────────────────────────────
    function isHorizontalStripVisible() {
        var strip = document.getElementById('sceneBeatMapStripContainer');
        return !!(strip && !strip.hidden);
    }

    function showHorizontalStrip() {
        var stripContainer = document.getElementById('sceneBeatMapStripContainer');
        var header = document.querySelector('#sceneModal .modal-header');
        if (header) {
            header.dataset.toolbarHidden = 'false';
        }
        if (stripContainer) {
            stripContainer.hidden = false;
            renderHorizontalStrip();
        }
        _beatMapPlacement = 'horizontal';
        try { localStorage.setItem('proseview_beatmap_placement', 'horizontal'); } catch (e) { }
        renderCurrentPlacement();
    }

    function hideHorizontalStrip() {
        var stripContainer = document.getElementById('sceneBeatMapStripContainer');
        if (stripContainer) {
            stripContainer.hidden = true;
        }
        _beatMapPlacement = 'vertical';
        try { localStorage.setItem('proseview_beatmap_placement', 'vertical'); } catch (e) { }
        renderCurrentPlacement();
        _beatMapSyncFloatingPill();
    }

    function toggleHorizontalStrip() {
        if (isHorizontalStripVisible()) {
            hideHorizontalStrip();
        } else {
            showHorizontalStrip();
        }
    }

    function switchBeatMapPlacement(placement) {
        _beatMapPlacement = placement;
        try { localStorage.setItem('proseview_beatmap_placement', placement); } catch (e) { }

        if (placement === 'horizontal') {
            showHorizontalStrip();
        } else {
            hideHorizontalStrip();
            if (typeof showScenePanelTab === 'function') {
                showScenePanelTab('beats');
            }
        }
    }

    function toggleBeatMapPlacement() {
        toggleHorizontalStrip();
    }

    function renderCurrentPlacement() {
        var stripContainer = document.getElementById('sceneBeatMapStripContainer');
        if (_beatMapPlacement === 'horizontal' && stripContainer) {
            stripContainer.hidden = false;
        }
        if (stripContainer && !stripContainer.hidden) {
            renderHorizontalStrip();
        }
        var pane = document.getElementById('sceneBeatMapPane');
        if (pane) {
            renderSceneBeatMapPane();
        }
    }

    // ── Navigation & Selection ────────────────────────────────────────────
    function selectBeat(order, zoom) {
        _beatMapSelectedBeat = order;
        if (typeof zoom === 'boolean') {
            _beatMapIsZoomed = zoom;
        }
        _beatMapCollapsedBeats[order] = false;
        var activeB = getActiveBeat();
        if (activeB && activeB.moments && activeB.moments.length) {
            var currentM = getActiveMoment();
            if (!currentM || currentM.beatOrder !== order) {
                _beatMapSelectedMoment = activeB.moments[0].order;
            }
        }
        renderCurrentPlacement();
        // A beat click marks the whole beat; a moment click marks just that moment.
        syncProseHighlight(getActiveMoment(), { wholeBeat: true });
    }

    function stepMoment(delta) {
        var all = getAllMoments();
        if (!all.length) return;
        var currentIdx = all.findIndex(function (m) { return m.order === _beatMapSelectedMoment; });
        if (currentIdx === -1) currentIdx = 0;
        var nextIdx = currentIdx + delta;
        if (nextIdx < 0) nextIdx = 0;
        if (nextIdx >= all.length) nextIdx = all.length - 1;

        var targetM = all[nextIdx];
        _beatMapSelectedMoment = targetM.order;
        _beatMapSelectedBeat = targetM.beatOrder;
        _beatMapCollapsedBeats[targetM.beatOrder] = false;
        renderCurrentPlacement();
        syncProseHighlight(targetM);
    }

    function selectMoment(order) {
        var all = getAllMoments();
        var target = all.find(function (m) { return m.order === order; });
        if (!target) return;

        var beatChanged = (_beatMapSelectedBeat !== target.beatOrder);
        _beatMapSelectedMoment = target.order;
        _beatMapSelectedBeat = target.beatOrder;
        _beatMapCollapsedBeats[target.beatOrder] = false;

        if (_beatMapPlacement === 'vertical') {
            var pane = document.getElementById('sceneBeatMapPane');
            // If the active beat in the vertical dock hasn't changed, update classes in place
            // to avoid blowing away pane.innerHTML and resetting the scroll position!
            if (pane && !beatChanged) {
                pane.querySelectorAll('.sidebar-moment-card').forEach(function (card) {
                    var ord = parseInt(card.dataset.momentOrder, 10);
                    card.classList.toggle('active-sidebar-moment', ord === target.order);
                });
                var activeCard = pane.querySelector('.sidebar-moment-card[data-moment-order="' + target.order + '"]');
                if (activeCard && typeof activeCard.scrollIntoView === 'function') {
                    activeCard.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
                }
                syncProseHighlight(target);
                return;
            }
        }

        renderCurrentPlacement();
        syncProseHighlight(target);
    }

    function normalizeProseString(str) {
        if (!str) return '';
        return String(str)
            .replace(/[\u201c\u201d"]/g, '"')       // smart double quotes -> "
            .replace(/[\u2018\u2019']/g, "'")       // smart single quotes / curly apostrophes -> '
            .replace(/[\u2013\u2014]/g, '-')        // en-dash / em-dash -> -
            .replace(/\u2026/g, '...')              // ellipsis -> ...
            .replace(/\s+/g, ' ')                   // all newlines, tabs, and spaces -> single space
            .trim();
    }

    // Top-level prose blocks, in the order Python's paragraph_blocks() counts them.
    function proseBlocks() {
        var host = document.getElementById('sceneProseHost');
        var root = host && host.querySelector('.ProseMirror');
        if (!root) return [];
        var blocks = [];
        for (var i = 0; i < root.children.length; i++) {
            var child = root.children[i];
            if (/^H[1-6]$/i.test(child.tagName)) continue;
            if (child.classList && child.classList.contains('ProseMirror-widget')) continue;
            blocks.push(child);
        }
        return blocks;
    }

    // The prose blocks a beat spans. The map counts paragraphs a little
    // differently from the editor's blocks, so the offset is measured on the
    // beat's first moment that can be found in the prose.
    function beatProseBlocks(beat) {
        if (!beat) return [];
        var blocks = proseBlocks();
        if (!blocks.length) return [];
        var start = parseInt(beat.start_paragraph, 10);
        var end = parseInt(beat.end_paragraph, 10);
        if (isNaN(start)) return [];
        if (isNaN(end) || end < start) end = start;
        var offset = 0;
        var moments = beat.moments || [];
        for (var i = 0; i < moments.length; i++) {
            var ref = moments[i].source_ref || {};
            if (typeof ref.paragraph !== 'number' || !isMomentAnchorValid(moments[i])) continue;
            var el = findProseParagraph(ref.paragraph, (ref.exact_quote || '').trim(), true);
            var at = el ? blocks.indexOf(el) : -1;
            if (at !== -1) { offset = at - ref.paragraph; break; }
        }
        var out = [];
        for (var k = Math.max(0, start + offset); k <= Math.min(blocks.length - 1, end + offset); k++) {
            if (blocks[k].tagName === 'P' || blocks[k].tagName === 'BLOCKQUOTE') out.push(blocks[k]);
        }
        return out;
    }

    // The prose blocks a moment covers: its own paragraph through the one
    // before the next moment's paragraph, or to the end of the beat.
    function momentProseBlocks(moment, beat, targetBlock, range) {
        var span = [targetBlock];
        var at = range.indexOf(targetBlock);
        if (!beat || at === -1) return span;
        var ref = moment.source_ref || {};
        var moments = beat.moments || [];
        var idx = -1;
        for (var i = 0; i < moments.length; i++) {
            var r = moments[i].source_ref || {};
            if (r.paragraph === ref.paragraph && (r.exact_quote || '') === (ref.exact_quote || '')
                && (moments[i].text || '') === (moment.text || '')) { idx = i; break; }
        }
        if (idx === -1) return span;
        var stop = range.length;
        for (var j = idx + 1; j < moments.length; j++) {
            var nr = moments[j].source_ref || {};
            var nextEl = findProseParagraph(nr.paragraph, (nr.exact_quote || '').trim(), isMomentAnchorValid(moments[j]));
            var nextAt = nextEl ? range.indexOf(nextEl) : -1;
            if (nextAt === -1) continue;
            stop = Math.max(at + 1, nextAt);
            break;
        }
        return range.slice(at, stop);
    }

    function findProseParagraph(paraIdx, exactQuote, validAnchor) {
        var host = document.getElementById('sceneProseHost');
        if (!host) return null;
        var root = host.querySelector('.ProseMirror');
        if (!root) return null;

        // 1. Gather all top-level prose blocks matching Python paragraph_blocks()
        // (excludes headings and decoration widgets, but includes <p>, <hr>, <blockquote> etc.)
        var blocks = [];
        for (var i = 0; i < root.children.length; i++) {
            var child = root.children[i];
            if (/^H[1-6]$/i.test(child.tagName)) continue;
            if (child.classList && child.classList.contains('ProseMirror-widget')) continue;
            blocks.push(child);
        }
        if (!blocks.length) return null;

        var cleanQuote = exactQuote ? exactQuote.replace(/^[“”"'\s]+|[“”"'\s]+$/g, '').trim() : '';
        var normQuote = normalizeProseString(cleanQuote);

        // 2. Direct check at paraIdx
        if (typeof paraIdx === 'number' && paraIdx >= 0 && paraIdx < blocks.length) {
            var candidate = blocks[paraIdx];
            if (candidate && candidate.tagName === 'P') {
                if (!normQuote) return candidate;
                if (normalizeProseString(candidate.textContent).indexOf(normQuote) !== -1) {
                    return candidate;
                }
            }
            // Check immediately adjacent blocks (±1, ±2) in case of divider or annotation offset
            for (var offset = 1; offset <= 2; offset++) {
                var prev = blocks[paraIdx - offset];
                if (prev && prev.tagName === 'P' && normQuote && normalizeProseString(prev.textContent).indexOf(normQuote) !== -1) {
                    return prev;
                }
                var next = blocks[paraIdx + offset];
                if (next && next.tagName === 'P' && normQuote && normalizeProseString(next.textContent).indexOf(normQuote) !== -1) {
                    return next;
                }
            }
        }

        // 3. Search all blocks for the full normalized quote
        if (normQuote && normQuote.length >= 3) {
            for (var j = 0; j < blocks.length; j++) {
                var b = blocks[j];
                if (b.tagName !== 'P' && !b.textContent) continue;
                if (normalizeProseString(b.textContent).indexOf(normQuote) !== -1) {
                    return b;
                }
            }
        }

        // 4. If full quote didn't match (e.g. quote was very long or slightly paraphrased),
        // try searching for the first 3-4 words (at least 10 chars)
        if (normQuote && normQuote.length >= 10) {
            var words = normQuote.split(' ');
            if (words.length >= 3) {
                var snippet = words.slice(0, 4).join(' ');
                if (snippet.length >= 10) {
                    for (var k = 0; k < blocks.length; k++) {
                        var b2 = blocks[k];
                        if (b2.tagName !== 'P' && !b2.textContent) continue;
                        if (normalizeProseString(b2.textContent).indexOf(snippet) !== -1) {
                            return b2;
                        }
                    }
                }
            }
        }

        // 5. Fallback: If quote text search failed, jump to referenced paraIdx if valid
        // (prevents unresponsive clicks; always lands author in the right neighborhood)
        if (typeof paraIdx === 'number' && paraIdx >= 0 && paraIdx < blocks.length) {
            var target = blocks[paraIdx];
            if (target && target.tagName === 'P') return target;
            if (paraIdx + 1 < blocks.length && blocks[paraIdx + 1].tagName === 'P') return blocks[paraIdx + 1];
            if (paraIdx - 1 >= 0 && blocks[paraIdx - 1].tagName === 'P') return blocks[paraIdx - 1];
            return target;
        }

        return null;
    }

    function syncProseHighlight(moment, opts) {
        if (!moment) return;
        var wholeBeat = !!(opts && opts.wholeBeat);
        var sourceRef = moment.source_ref;
        var paraIdx = sourceRef ? sourceRef.paragraph : null;
        var quote = (sourceRef && sourceRef.exact_quote) ? sourceRef.exact_quote.trim() : (moment.text || '');
        var validAnchor = isMomentAnchorValid(moment);

        // Find block in ProseMirror
        var targetBlock = findProseParagraph(paraIdx, quote, validAnchor);

        clearBeatProseHighlight();

        // The whole beat gets a soft band, so its extent shows around the
        // moment too. A beat on its own takes the beat's color; with a moment
        // picked the band turns neutral, so the moment's tag color never
        // blends into a beat of the same hue.
        var beatOrder = moment.beatOrder || _beatMapSelectedBeat;
        var beat = (_beatMapData && _beatMapData.beats || []).find(function (b) { return b.order === beatOrder; });
        var range = beatProseBlocks(beat);
        var color = (wholeBeat || !targetBlock) ? getBeatColor(beatOrder) : 'var(--text-muted, #8a8f98)';
        range.forEach(function (el, i) {
            el.classList.add('para-beat-range');
            if (i === 0) el.classList.add('para-beat-range-first');
            if (i === range.length - 1) el.classList.add('para-beat-range-last');
            el.style.setProperty('--beat-color', color);
        });

        if (wholeBeat && range.length) {
            range[0].scrollIntoView({ behavior: 'smooth', block: range.length > 3 ? 'start' : 'center' });
            return;
        }

        if (targetBlock) {
            // The moment's rail runs from its paragraph down to the one before
            // the next moment starts, so the text between key moments belongs
            // to the moment before it. The moment itself takes the color of
            // its tag (dialogue, action, ...) to read apart from the beat band.
            var momentColor = 'var(--moment-type-' + safeMomentType(moment.type) + ')';
            momentProseBlocks(moment, beat, targetBlock, range).forEach(function (el) {
                el.classList.add('para-beat-active');
                el.style.setProperty('--beat-color', color);
                el.style.setProperty('--moment-color', momentColor);
            });

            if (quote) {
                highlightSubstringInElement(targetBlock, quote);
            }

            targetBlock.scrollIntoView({ behavior: 'smooth', block: 'center' });
        }
    }

    function highlightSubstringInElement(el, searchText) {
        if (!el || !searchText) return;
        var rawSearch = searchText.replace(/^[“”"'\s]+|[“”"'\s]+$/g, '').trim();
        if (!rawSearch || rawSearch.length < 2) return;

        var normSearch = normalizeProseString(rawSearch);
        if (!normSearch) return;

        var walker = document.createTreeWalker(el, NodeFilter.SHOW_TEXT, null, false);
        var node;
        while ((node = walker.nextNode())) {
            var val = node.nodeValue || '';
            if (!val) continue;

            // 1. Direct match in node
            var idx = val.indexOf(rawSearch);
            var matchLen = rawSearch.length;

            // 2. Normalized match in node (handles smart quotes, curly apostrophes, and \n -> space)
            if (idx === -1) {
                var cleanVal = val.replace(/[\u201c\u201d"]/g, '"').replace(/[\u2018\u2019']/g, "'").replace(/\s+/g, ' ');
                var cleanKey = normSearch.length > 35 ? normSearch.slice(0, 35) : normSearch;
                var cleanKeyFixed = cleanKey.replace(/[\u201c\u201d"]/g, '"').replace(/[\u2018\u2019']/g, "'").replace(/\s+/g, ' ');
                var kIdx = cleanVal.indexOf(cleanKeyFixed);
                if (kIdx !== -1) {
                    idx = kIdx;
                    matchLen = Math.min(cleanKeyFixed.length, val.length - idx);
                }
            }

            // 3. Fallback: match first 2-3 words in node if long
            if (idx === -1 && normSearch.length > 15) {
                var words = normSearch.split(' ');
                if (words.length >= 2) {
                    var leadWords = words.slice(0, 3).join(' ');
                    var leadClean = leadWords.replace(/[\u201c\u201d"]/g, '"').replace(/[\u2018\u2019']/g, "'").replace(/\s+/g, ' ');
                    var cleanVal2 = val.replace(/[\u201c\u201d"]/g, '"').replace(/[\u2018\u2019']/g, "'").replace(/\s+/g, ' ');
                    var lIdx = cleanVal2.indexOf(leadClean);
                    if (lIdx !== -1) {
                        idx = lIdx;
                        matchLen = Math.min(leadClean.length, val.length - idx);
                    }
                }
            }

            if (idx !== -1 && idx + matchLen <= val.length) {
                try {
                    var range = document.createRange();
                    range.setStart(node, idx);
                    range.setEnd(node, idx + matchLen);
                    var span = document.createElement('span');
                    span.className = 'moment-active-highlight';
                    range.surroundContents(span);
                    return;
                } catch (e) {
                    // Ignore DOM range boundary error
                }
            }
        }
    }

    function jumpToActiveMoment() {
        var m = getActiveMoment();
        if (!isMomentAnchorValid(m)) return;
        syncProseHighlight(m);
    }

    // ── Tension Curve Sparkline Rendering ─────────────────────────────────
    function renderTensionCurveSvg(beats, activeBeatOrder) {
        var count = beats ? beats.length : 0;
        if (count < 2) return '';

        var fractions = getBeatFractions(beats);
        var height = 22;

        var points = fractions.map(function (f, i) {
            var b = beats[i];
            var x = (f.centerPct / 100) * 1000;
            var t = (typeof b.estimated_tension === 'number') ? b.estimated_tension : 50;
            var y = 19 - ((t / 100) * 17); // 0 sits on the baseline, 100 near the top
            var bOrder = f.order;
            return { x: x, y: y, order: bOrder, tension: t, centerPct: f.centerPct, beat: b };
        });

        // Build cubic bezier path
        var pathD = 'M ' + points[0].x.toFixed(1) + ' ' + points[0].y.toFixed(1);
        for (var i = 0; i < points.length - 1; i++) {
            var p0 = points[i];
            var p1 = points[i + 1];
            var cp1x = p0.x + (p1.x - p0.x) / 2;
            var cp1y = p0.y;
            var cp2x = p0.x + (p1.x - p0.x) / 2;
            var cp2y = p1.y;
            pathD += ' C ' + cp1x.toFixed(1) + ' ' + cp1y.toFixed(1) + ', ' + cp2x.toFixed(1) + ' ' + cp2y.toFixed(1) + ', ' + p1.x.toFixed(1) + ' ' + p1.y.toFixed(1);
        }

        var fillD = pathD + ' L ' + points[points.length - 1].x.toFixed(1) + ' ' + height + ' L ' + points[0].x.toFixed(1) + ' ' + height + ' Z';

        var strokeGradId = 'tc_stroke_grad_' + Math.floor(Math.random() * 1000000);
        var fillGradId = 'tc_fill_grad_' + Math.floor(Math.random() * 1000000);

        var strokeStops = points.map(function (pt) {
            var pct = pt.centerPct.toFixed(1);
            var color = getBeatColor(pt.order);
            return '<stop offset="' + pct + '%" stop-color="' + color + '"/>';
        }).join('');

        var nodesHtml = points.map(function (pt) {
            var isActive = (pt.order === activeBeatOrder);
            var color = getBeatColor(pt.order);
            var rubric = getTensionRubric(pt.tension);
            var titleAttr = 'Beat ' + pt.order + (pt.beat.title ? ': ' + pt.beat.title : '') + ' • Tension: ' + pt.tension + '/100 (' + rubric.label + ')';
            var cls = 'curve-node' + (isActive ? ' active-node' : '');
            var bg = isActive ? '#ffffff' : color;
            var borderStyle = isActive ? ('border: 1.6px solid ' + color + ';') : 'border: none;';
            return '<div class="' + cls + '" data-beat-order="' + escHtml(String(pt.order)) + '" style="left:' + pt.centerPct.toFixed(2) + '%; top:' + (pt.y / height * 100).toFixed(2) + '%; background:' + bg + '; ' + borderStyle + '" title="' + escHtml(titleAttr) + '"></div>';
        }).join('');

        return '<div class="tension-curve-wrapper">' +
            '<svg class="tension-curve-svg" viewBox="0 0 1000 ' + height + '" preserveAspectRatio="none">' +
            '<defs>' +
            '<linearGradient id="' + strokeGradId + '" x1="0%" y1="0%" x2="100%" y2="0%">' +
            strokeStops +
            '</linearGradient>' +
            '<linearGradient id="' + fillGradId + '" x1="0%" y1="0%" x2="0%" y2="100%">' +
            '<stop offset="0%" stop-color="var(--primary, #dd635f)" stop-opacity="0.2"/>' +
            '<stop offset="100%" stop-color="var(--primary, #dd635f)" stop-opacity="0.0"/>' +
            '</linearGradient>' +
            '</defs>' +
            '<line x1="' + points[0].x.toFixed(1) + '" y1="20" x2="' + points[points.length - 1].x.toFixed(1) + '" y2="20" stroke="var(--border, #35393c)" stroke-width="1" stroke-dasharray="3 3"/>' +
            '<path class="tension-fill" d="' + fillD + '" fill="url(#' + fillGradId + ')"/>' +
            '<path class="tension-path" d="' + pathD + '" stroke="url(#' + strokeGradId + ')" vector-effect="non-scaling-stroke"/>' +
            '</svg>' +
            '<div class="curve-nodes-layer">' +
            nodesHtml +
            '</div>' +
            '</div>';
    }

    function bindDotTooltips(container) {
        var tensionRow = container.querySelector('.tension-curve-row');
        if (!tensionRow) return;

        function showTip(targetEl, bOrder) {
            if (!_beatMapData || !_beatMapData.beats) return;
            var beat = _beatMapData.beats.find(function (b) {
                return (parseInt(b.order, 10) || 1) === bOrder;
            });
            if (!beat) return;
            var tip = tensionRow.querySelector('.tension-dot-tooltip');
            if (!tip) return;

            var t = (typeof beat.estimated_tension === 'number') ? beat.estimated_tension : 50;
            var rubric = getTensionRubric(t);
            var color = getBeatColor(bOrder);
            var tpBadge = beat.is_turning_point ? '<span class="tip-tp-badge">Turning Point</span>' : '';

            tip.innerHTML =
                '<div class="tip-header">' +
                '<span class="beat-color-dot" style="background:' + color + ';"></span>' +
                '<span>Beat ' + bOrder + (beat.title ? ': ' + escHtml(beat.title) : '') + '</span>' +
                tpBadge +
                '</div>' +
                '<div class="tip-val">' +
                '<span>Tension: <strong style="color:var(--text-main); font-size:11px;">' + t + ' / 100</strong></span>' +
                '<span class="tip-rubric" style="background:' + rubric.bg + '; color:' + rubric.color + ';">' + rubric.label + '</span>' +
                '</div>';

            var targetRect = targetEl.getBoundingClientRect();
            var rowRect = tensionRow.getBoundingClientRect();
            var x = targetRect.left + (targetRect.width / 2) - rowRect.left;
            var y = targetRect.top - rowRect.top;

            var minX = 75;
            var maxX = rowRect.width - 75;
            if (maxX > minX) {
                x = Math.max(minX, Math.min(maxX, x));
            }

            tip.style.left = x + 'px';
            tip.style.top = y + 'px';
            tip.classList.add('visible');
        }

        function hideTip() {
            var tip = tensionRow.querySelector('.tension-dot-tooltip');
            if (tip) tip.classList.remove('visible');
        }

        tensionRow.querySelectorAll('.curve-node').forEach(function (node) {
            var order = parseInt(node.dataset.beatOrder, 10);
            node.addEventListener('mouseenter', function () { showTip(node, order); });
            node.addEventListener('mouseleave', hideTip);
        });

        tensionRow.querySelectorAll('.pacing-segment').forEach(function (seg) {
            var order = parseInt(seg.dataset.beatOrder, 10);
            seg.addEventListener('mouseenter', function () { showTip(seg, order); });
            seg.addEventListener('mouseleave', hideTip);
        });
    }

    // ── Horizontal Strip View ─────────────────────────────────────────────
    function renderHorizontalStrip() {
    var container = document.getElementById('sceneBeatMapStripContainer');
    if (!container) return;

    var isGeneratingCurrent = (_beatMapUpdatingScene !== null && _beatMapUpdatingScene === _beatMapCurrentScene);
    var elapsedSec = isGeneratingCurrent ? Math.max(0, Math.floor((Date.now() - _beatMapGenerateStartedAt) / 1000)) : 0;
    var stageInfo = isGeneratingCurrent ? getGenerationStageInfo(elapsedSec, _beatMapGenerateStatus, _beatMapAgent) : null;

    if (!_beatMapData || !_beatMapData.beats || !_beatMapData.beats.length) {
        container.innerHTML =
            '<div class="beat-strip-horizontal">' +
            '<div class="strip-control-bar">' +
            '<div class="strip-status-left">' +
            (isGeneratingCurrent
                ? '<span class="status-saved-tag">' + _beatMapSpinner(true) + ' <strong style="color:var(--text-main);">Generating Beat Map</strong> <span class="beatmap-btn-elapsed">' + formatElapsed(elapsedSec) + '</span></span>'
                : '<span class="status-saved-tag"><span class="status-dot stale"></span> Beat map not generated</span>') +
            '</div>' +
            '<div class="strip-controls-right">' +
            '<div style="display:inline-flex; align-items:center; gap:6px;">' +
            '<select id="stripAgentSelect" class="beatmap-agent-picker" style="font-size:11px; padding:2px 6px;"' + beatMapDisabledAttr(isGeneratingCurrent) + '>' +
            beatMapAgentOptionsHtml() +
            '</select>' +
            '<button type="button" class="beatmap-generate-btn' + (isGeneratingCurrent ? ' is-generating pv-btn-progress' : '') + '" id="stripGenerateBtn" style="font-size:11px; padding:3px 10px;"' + (isGeneratingCurrent ? ' aria-busy="true"' : '') + beatMapDisabledAttr(isGeneratingCurrent) + '>' +
            (isGeneratingCurrent
                ? _beatMapSpinner(false) + ' Generating… <span class="beatmap-btn-elapsed">' + formatElapsed(elapsedSec) + '</span>'
                : '↻ Generate Beat Map') +
            '</button>' +
            '</div>' +
            '<button type="button" class="strip-close-btn" id="emptyStripCloseBtn" title="Close horizontal beat strip">✕</button>' +
            '</div>' +
            '</div>' +
            '<div class="strip-cards-viewport" style="align-items:center; justify-content:center;">' +
            (isGeneratingCurrent
                ? '<div class="beatmap-progress-panel" style="max-width:620px; width:100%; margin:0 20px;">' +
                  '<div class="beatmap-progress-bar-wrap">' +
                  '<div class="beatmap-progress-bar-fill" style="width:' + stageInfo.percent + '%;"></div>' +
                  '</div>' +
                  '<div class="beatmap-progress-label">' +
                  '<span class="beatmap-progress-stage">' + escHtml(stageInfo.stage) + '</span>' +
                  '<span class="beatmap-progress-time">' + formatElapsed(elapsedSec) + '</span>' +
                  '</div>' +
                  '<div class="beatmap-progress-subtext">' +
                  _beatMapSpinner(true) + ' ' + escHtml(stageInfo.subtext) +
                  '</div>' +
                  '</div>'
                : '<div style="display:flex; align-items:center; gap:16px; background:var(--surface-card); border:1px dashed var(--border); border-radius:6px; padding:10px 18px; max-width:650px;">' +
                  '<svg style="width:120px; height:32px; flex-shrink:0;" viewBox="0 0 120 32">' +
                  '<line x1="5" y1="28" x2="115" y2="28" stroke="var(--border)" stroke-width="1" stroke-dasharray="2 2"/>' +
                  '<path d="M 10 22 Q 40 18 70 8 T 110 16" fill="none" stroke="var(--primary)" stroke-width="1.8"/>' +
                  '<circle cx="10" cy="22" r="2.5" fill="var(--primary)"/>' +
                  '<circle cx="70" cy="8" r="3.5" fill="#fff" stroke="var(--primary)" stroke-width="1.5"/>' +
                  '<circle cx="110" cy="16" r="2.5" fill="var(--primary)"/>' +
                  '</svg>' +
                  '<div style="font-size:11px; color:var(--text-muted); line-height:1.4;">' +
                  '<strong style="color:var(--text-main); font-size:11.5px; display:block; margin-bottom:2px;">Visual Beat Progression</strong>' +
                  (beatMapNoAgent()
                      ? '<span class="beatmap-no-agent">' + escHtml(beatMapNoAgentText()) + '</span>'
                      : 'Click <strong>↻ Generate Beat Map</strong> to extract narrative beats, tension curve, and sequential dialogue moments for this scene.') +
                  '</div>' +
                  '</div>') +
            '</div>' +
            '<div class="scene-text-subbar">' +
            '<div class="subbar-left">' +
            '<span class="subbar-scene-label">Scene text</span>' +
            '<span class="subbar-crumb" id="stripSubbarCrumb">' +
            (isGeneratingCurrent
                ? escHtml(stageInfo.stage) + ' (' + formatElapsed(elapsedSec) + ')'
                : 'Awaiting beat map generation') +
            '</span>' +
            '</div>' +
            '<div class="subbar-right">' +
            '<span style="color:var(--text-muted); font-size:10.5px;">• On demand</span>' +
            '</div>' +
            '</div>' +
            '</div>';

        var closeBtn = container.querySelector('#emptyStripCloseBtn');
        if (closeBtn) closeBtn.onclick = function () { hideHorizontalStrip(); };

        var genBtn = container.querySelector('#stripGenerateBtn');
        var agentSel = container.querySelector('#stripAgentSelect');
        if (genBtn) genBtn.onclick = function () {
            if (agentSel) {
                _beatMapAgent = agentSel.value;
                try { localStorage.setItem('proseview_beatmap_agent', _beatMapAgent); } catch (e) { }
            }
            updateSceneBeatMap();
        };
        return;
    }

    var beats = _beatMapData.beats;
    var activeBeat = getActiveBeat();
    var allMoments = getAllMoments();
    var activeMoment = getActiveMoment();
    var currentMIndex = allMoments.findIndex(function (m) { return m.order === _beatMapSelectedMoment; });
    var totalMoments = allMoments.length;
    var counterText = (currentMIndex >= 0 ? (currentMIndex + 1) : 1).toString().padStart(2, '0') + ' / ' + totalMoments.toString().padStart(2, '0');

    var statusDotCls = 'status-dot' + (_beatMapStale ? ' stale' : '');
    var statusLabel = _beatMapStale ? 'Outdated • Scene edited' : 'All beats • Saved';

    // 1. Control Bar
    var controlBar =
        '<div class="strip-control-bar">' +
        '<div class="strip-status-left">' +
        (isGeneratingCurrent
            ? '<span class="status-saved-tag">' + _beatMapSpinner(true) + ' Updating map… <span class="beatmap-btn-elapsed">' + formatElapsed(elapsedSec) + '</span></span>'
            : '<span class="status-saved-tag"><span class="' + statusDotCls + '"></span> ' + statusLabel + beatMapAgeHtml() + '</span>') +
        '</div>' +
        '<div class="strip-controls-right">' +
        '<div class="moment-stepper">' +
        '<button type="button" class="stepper-btn" id="stepperPrev" title="Previous moment">&lt;</button>' +
        '<span>' + counterText + '</span>' +
        '<button type="button" class="stepper-btn" id="stepperNext" title="Next moment">&gt;</button>' +
        '</div>' +
        '<div style="display:inline-flex; align-items:center; background:var(--surface-field); border:1px solid var(--border); border-radius:4px; padding:1px 6px; gap:4px;">' +
        '<select id="stripActiveAgent" class="beat-agent-select"' + beatMapDisabledAttr(isGeneratingCurrent) + '>' +
        beatMapAgentOptionsHtml() +
        '</select>' +
        '<button type="button" class="strip-btn' + (isGeneratingCurrent ? ' is-generating pv-btn-progress' : '') + '" id="stripUpdateBtn" style="border:0; padding:2px 6px;"' + (isGeneratingCurrent ? ' aria-busy="true"' : '') + beatMapDisabledAttr(isGeneratingCurrent) + '>' +
        (isGeneratingCurrent
            ? _beatMapSpinner(false) + ' Updating… <span class="beatmap-btn-elapsed">' + formatElapsed(elapsedSec) + '</span>'
            : '↻ Update') +
        '</button>' +
        (!isGeneratingCurrent ? '<div id="stripDeleteContainer" style="display:inline-flex; align-items:center;"></div>' : '') +
        '</div>' +
        '<button type="button" class="strip-close-btn" id="stripCloseBtn" title="Close horizontal beat strip">✕</button>' +
        '</div>' +
        '</div>';

    // 2. Tension Curve
    var tensionRow =
        '<div class="tension-curve-row">' +
        '<div class="tension-curve-header">' +
        renderTensionInfoTooltip() +
        '<span class="tension-estimate-caption">Estimated Interpretation</span>' +
        '</div>' +
        renderTensionCurveSvg(beats, activeBeat ? activeBeat.order : 1) +
        renderPacingBarHtml(beats, activeBeat ? activeBeat.order : 1) +
        '<div class="tension-dot-tooltip" role="tooltip" aria-hidden="true"></div>' +
        '</div>';

    // 3. Viewport (Locked 106px Height)
    var viewportContent = '';
    if (_beatMapIsZoomed) {
        // Zoomed moments view
        var momentCards = (activeBeat.moments || []).map(function (m) {
            var mOrder = parseInt(m.order, 10) || 1;
            var isActive = (mOrder === _beatMapSelectedMoment);
            var cls = 'moment-item-card' + (isActive ? ' active-moment' : '');
            var quoteText = (m.source_ref && m.source_ref.exact_quote) ? m.source_ref.exact_quote : m.text;
            var speakerHtml = m.speaker ? '<span class="moment-speaker">' + escHtml(m.speaker) + '</span>' : '';
            var sType = safeMomentType(m.type);
            var seqStr = escHtml(mOrder.toString().padStart(2, '0'));
            return '<div class="' + cls + '" data-moment-order="' + escHtml(String(mOrder)) + '">' +
                '<div class="moment-top-row">' +
                '<span class="moment-seq">#' + seqStr + '</span>' +
                '<span class="moment-type-tag type-' + sType + '" data-bm-tip="' + escHtml(BEATMAP_BADGE_TIPS[sType] || '') + '">' + escHtml(sType.replace(/_/g, ' ')) + '</span>' +
                '</div>' +
                (speakerHtml ? '<div>' + speakerHtml + '</div>' : '') +
                '<div class="moment-quote">' + quotedMoment(quoteText) + '</div>' +
                '</div>';
        }).join('');

        viewportContent =
            '<div class="beat-moments-zoom">' +
            '<button type="button" class="btn-all-beats" id="btnReturnAllBeats" title="Back to all beats (Esc)">&larr; All beats <kbd style="opacity:0.6; font-size:9.5px; font-family:var(--font-mono); margin-left:3px; padding:1px 3px; border:1px solid var(--border); border-radius:3px;">Esc</kbd></button>' +
            '<div class="moments-scroll-row">' + momentCards + '</div>' +
            '</div>';
    } else {
        // Overview with flexible horizontal scrolling for any number of narrative beats
        var beatCards = beats.map(function (b) {
            var bOrder = parseInt(b.order, 10) || 1;
            var isSelected = (activeBeat && bOrder === (parseInt(activeBeat.order, 10) || 1));
            var cls = 'beat-nav-card' + (isSelected ? ' selected' : '');
            var tpBadge = b.is_turning_point ? '<span class="turning-point-badge" data-bm-tip="' + escHtml(BEATMAP_BADGE_TIPS.turning_point) + '">Turning point</span>' : '';
            return '<div class="' + cls + '" data-beat-order="' + escHtml(String(bOrder)) + '" title="Click to select, double-click to view moments">' +
                '<div class="card-top">' +
                '<span class="beat-index-tag"><span class="beat-color-dot" style="background:' + getBeatColor(bOrder) + ';"></span>BEAT ' + escHtml(String(bOrder)) + '</span>' +
                tpBadge +
                '<span class="card-arrow" title="View moments">&nearr;</span>' +
                '</div>' +
                '<div class="beat-card-title">' + escHtml(b.title) + '</div>' +
                '<div class="beat-card-desc">' + escHtml(b.summary) + '</div>' +
                '</div>';
        }).join('');

        viewportContent = '<div class="beat-cards-overview">' + beatCards + '</div>';
    }

    var cardsViewport = '<div class="strip-cards-viewport">' + viewportContent + '</div>';

    // 4. Scene Context Sub-bar
    var pIdx = (activeMoment && activeMoment.source_ref && typeof activeMoment.source_ref.paragraph === 'number') ? activeMoment.source_ref.paragraph : null;
    var hasValidAnchor = isMomentAnchorValid(activeMoment);
    var curBeatOrder = activeBeat ? (parseInt(activeBeat.order, 10) || 1) : 1;
    var curMomOrder = activeMoment ? (parseInt(activeMoment.order, 10) || 1) : 1;
    var curMomStr = curMomOrder.toString().padStart(2, '0');
    var subBar =
        '<div class="scene-text-subbar">' +
        '<div class="subbar-left">' +
        '<span class="subbar-scene-label">Scene text</span>' +
        '<span class="subbar-crumb"><span class="beat-color-dot" style="background:' + getBeatColor(curBeatOrder) + ';"></span>Beat ' + curBeatOrder + ' · Moment ' + escHtml(curMomStr) + (typeof pIdx === 'number' && hasValidAnchor ? ' · Paragraph ' + (pIdx + 1) : '') + '</span>' +
        '</div>' +
        '<div class="subbar-right">' +
        (hasValidAnchor
            ? '<button type="button" class="jump-moment-btn" id="btnJumpToMoment">Jump to moment &darr;</button>'
            : '<button type="button" class="jump-moment-btn" id="btnJumpToMoment" disabled title="Source reference unverified in current text" style="opacity:0.5; cursor:not-allowed;">Unresolved reference</button>') +
        '</div>' +
        '</div>';

    var inlineStripProgress = isGeneratingCurrent
        ? '<div class="beatmap-inline-progress-wrap" style="padding:4px 16px; background:var(--surface-card); border-bottom:1px solid var(--border);">' +
          '<div class="beatmap-progress-bar-wrap" style="height:3px; margin-bottom:4px;">' +
          '<div class="beatmap-progress-bar-fill" style="width:' + stageInfo.percent + '%;"></div>' +
          '</div>' +
          '<div class="beatmap-progress-label" style="font-size:10.5px;">' +
          '<span class="beatmap-progress-stage" style="color:var(--text-main); font-weight:500;">' + _beatMapSpinner(true) + ' ' + escHtml(stageInfo.stage) + '</span>' +
          '<span class="beatmap-progress-time" style="font-family:var(--font-mono, monospace); color:var(--text-muted);">' + formatElapsed(elapsedSec) + '</span>' +
          '</div>' +
          '</div>'
        : '';

    container.innerHTML =
        '<div class="beat-strip-horizontal">' +
        controlBar +
        inlineStripProgress +
        tensionRow +
        cardsViewport +
        subBar +
        '</div>';

    // Scroll active card into view in horizontal scroller
    if (!_beatMapIsZoomed) {
        var activeCard = container.querySelector('.beat-nav-card.selected');
        if (activeCard && typeof activeCard.scrollIntoView === 'function') {
            activeCard.scrollIntoView({ behavior: 'smooth', block: 'nearest', inline: 'nearest' });
        }
    } else {
        var activeMomentCard = container.querySelector('.moment-item-card.active-moment');
        if (activeMomentCard && typeof activeMomentCard.scrollIntoView === 'function') {
            activeMomentCard.scrollIntoView({ behavior: 'smooth', block: 'nearest', inline: 'nearest' });
        }
    }

    // Attach event listeners
    var closeBtn = container.querySelector('#stripCloseBtn');
    if (closeBtn) closeBtn.onclick = function () { hideHorizontalStrip(); };

    var btnPrev = container.querySelector('#stepperPrev');
    if (btnPrev) btnPrev.onclick = function () { stepMoment(-1); };

    var btnNext = container.querySelector('#stepperNext');
    if (btnNext) btnNext.onclick = function () { stepMoment(1); };

    var updateBtn = container.querySelector('#stripUpdateBtn');
    var activeAgentSel = container.querySelector('#stripActiveAgent');
    if (updateBtn) updateBtn.onclick = function () {
        if (activeAgentSel) {
            _beatMapAgent = activeAgentSel.value;
            try { localStorage.setItem('proseview_beatmap_agent', _beatMapAgent); } catch (e) { }
        }
        updateSceneBeatMap();
    };

    bindDeleteHandler(container.querySelector('#stripDeleteContainer'), _beatMapCurrentScene);

    var returnAllBtn = container.querySelector('#btnReturnAllBeats');
    if (returnAllBtn) returnAllBtn.onclick = function () {
        _beatMapIsZoomed = false;
        renderHorizontalStrip();
    };

    var jumpBtn = container.querySelector('#btnJumpToMoment');
    if (jumpBtn) jumpBtn.onclick = function () { jumpToActiveMoment(); };

    container.querySelectorAll('.curve-node').forEach(function (node) {
        node.onclick = function () {
            var order = parseInt(node.dataset.beatOrder, 10);
            selectBeat(order, false);
        };
    });

    container.querySelectorAll('.pacing-segment').forEach(function (seg) {
        seg.onclick = function () {
            var order = parseInt(seg.dataset.beatOrder, 10);
            selectBeat(order, false);
        };
    });

    bindDotTooltips(container);

    container.querySelectorAll('.beat-nav-card').forEach(function (card) {
        card.onclick = function () {
            var order = parseInt(card.dataset.beatOrder, 10);
            selectBeat(order, false);
        };
        card.ondblclick = function (e) {
            e.stopPropagation();
            var order = parseInt(card.dataset.beatOrder, 10);
            selectBeat(order, true);
        };
        var arrow = card.querySelector('.card-arrow');
        if (arrow) {
            arrow.onclick = function (e) {
                e.stopPropagation();
                var order = parseInt(card.dataset.beatOrder, 10);
                selectBeat(order, true);
            };
        }
    });

    container.querySelectorAll('.moment-item-card').forEach(function (card) {
        card.onclick = function () {
            var order = parseInt(card.dataset.momentOrder, 10);
            selectMoment(order);
        };
    });

    // Guard against horizontal trackpad overscroll triggering browser back/forward history navigation
    if (!container.dataset.overscrollGuarded) {
        container.dataset.overscrollGuarded = 'true';
        container.addEventListener('wheel', function (e) {
            var targetScrollRow = e.target.closest ? (e.target.closest('.moments-scroll-row') || e.target.closest('.beat-cards-overview')) : null;
            if (targetScrollRow) {
                if (e.deltaX < 0 && targetScrollRow.scrollLeft <= 0) {
                    e.preventDefault();
                } else if (e.deltaX > 0 && (targetScrollRow.scrollLeft + targetScrollRow.clientWidth >= targetScrollRow.scrollWidth - 1)) {
                    e.preventDefault();
                }
                return;
            }
            if (Math.abs(e.deltaX) > Math.abs(e.deltaY)) {
                e.preventDefault();
            }
        }, { passive: false });
    }
}

// ── Right Panel Dock Tab View ─────────────────────────────────────────
// ── Pane views ───────────────────────────────────────────────────────────
// Beats: the beat list. Setups & payoffs: each setup beside the beat that
// pays it off, both ends clickable. Diagram: a Mermaid flowchart of the
// beats and the background threads running through them.
var THREAD_PALETTE = ['#a78bfa', '#2dd4bf', '#60a5fa', '#f59e0b', '#f472b6', '#94a3b8'];
var BEATMAP_VIEWS = [['beats', 'Beats'], ['payoffs', 'Setups & payoffs'], ['diagram', 'Diagram']];

function beatMapPaneView() {
    var v = '';
    try { v = localStorage.getItem('proseview_beatmap_view') || ''; } catch (e) { }
    return BEATMAP_VIEWS.some(function (p) { return p[0] === v; }) ? v : 'beats';
}

function setBeatMapPaneView(view) {
    try { localStorage.setItem('proseview_beatmap_view', view); } catch (e) { }
    renderSceneBeatMapPane();
}

function renderBeatMapViewTabsHtml(view) {
    var links = (_beatMapData && _beatMapData.links) || [];
    return '<div class="beatmap-view-tabs" role="tablist" aria-label="Beat map view">' +
        BEATMAP_VIEWS.map(function (p) {
            var on = p[0] === view;
            var count = p[0] === 'payoffs' && links.length ? ' <span class="beatmap-view-count">' + links.length + '</span>' : '';
            return '<button type="button" role="tab" class="beatmap-view-tab' + (on ? ' active' : '') + '" data-view="' + p[0] + '" aria-selected="' + (on ? 'true' : 'false') + '">' + p[1] + count + '</button>';
        }).join('') +
        '</div>';
}

function beatTitleOf(order) {
    var beats = (_beatMapData && _beatMapData.beats) || [];
    for (var i = 0; i < beats.length; i++) {
        if ((parseInt(beats[i].order, 10) || 0) === order) return beats[i].title || '';
    }
    return '';
}

// The inside of a beat card's header (Beats tab and Setups & payoffs). The
// "BEAT n" label turns the primary color with the card's .selected state.
function beatMapBeatHeaderInner(b, trailingHtml) {
    var bOrder = parseInt(b.order, 10) || 1;
    var tension = typeof b.estimated_tension === 'number' ? b.estimated_tension : 50;
    var tpBadge = b.is_turning_point ? '<span class="turning-point-badge" data-bm-tip="' + escHtml(BEATMAP_BADGE_TIPS.turning_point) + '">Turning point</span>' : '';
    return '<div class="bm-beat-toprow" style="display:flex; justify-content:space-between; align-items:center;">' +
        '<div style="display:inline-flex; align-items:center; gap:6px;">' +
        '<span class="beat-color-dot" style="background:' + getBeatColor(bOrder) + ';"></span>' +
        '<span class="sidebar-beat-label">BEAT ' + escHtml(String(bOrder)) + '</span>' +
        tpBadge +
        '</div>' +
        (trailingHtml || '') +
        '</div>' +
        '<div style="font-size:12px; font-weight:600; color:var(--text-main);">' + escHtml(b.title) + '</div>' +
        '<div style="font-size:11px; color:var(--text-muted); line-height:1.3;">' + escHtml(b.summary) + '</div>' +
        '<div class="beat-tension-row" title="Tension ' + tension + ' of 100 (' + escHtml(getTensionRubric(tension).label) + ')">' +
        '<span class="beat-tension-bar"><span style="width:' + tension + '%; background:' + getBeatColor(bOrder) + ';"></span></span>' +
        '<span class="beat-tension-num">Tension ' + tension + '</span>' +
        '</div>';
}

// The inside of a moment card (Beats tab and Setups & payoffs).
function beatMapMomentCardInner(m) {
    var mOrder = parseInt(m.order, 10) || 1;
    var speakerHtml = m.speaker ? '<strong style="color:var(--text-main); font-size:11px;">' + escHtml(m.speaker) + ':</strong> ' : '';
    var quote = (m.source_ref && m.source_ref.exact_quote) ? m.source_ref.exact_quote : m.text;
    var sType = safeMomentType(m.type);
    var unverifiedBadge = !isMomentAnchorValid(m) ? ' <span style="font-size:9.5px; opacity:0.65; color:var(--text-muted);">(unverified)</span>' : '';
    return '<div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:3px;">' +
        '<span style="font-family:var(--font-mono); font-size:10px; font-weight:700; color:var(--text-muted);">#' + escHtml(mOrder.toString().padStart(2, '0')) + unverifiedBadge + '</span>' +
        '<span class="moment-type-tag type-' + sType + '" data-bm-tip="' + escHtml(BEATMAP_BADGE_TIPS[sType] || '') + '">' + escHtml(sType.replace(/_/g, ' ')) + '</span>' +
        '</div>' +
        '<div style="font-size:11px; line-height:1.35; color:var(--text-main); font-style:italic;">' +
        speakerHtml + quotedMoment(quote) +
        '</div>';
}

// A link's ends as card keys: the moment that plants or pays it off
// ("m12"), or its beat ("b3") in maps made before links named moments.
function beatMapLinkEnds(l) {
    return {
        from: l.from_moment ? 'm' + l.from_moment : 'b' + l.from,
        to: l.to_moment ? 'm' + l.to_moment : 'b' + l.to
    };
}

// Which beat cards are open in Setups & payoffs, by "setup:3" / "payoff:7".
// Closed by default; an open card lists all the beat's moments.
// Remembered per scene, so they come back after a reload.
var _beatMapPayoffOpen = {};
var _beatMapPayoffOpenScene = null;
var BEATMAP_PAYOFF_OPEN_KEY = 'proseview_beatmap_payoff_open';
function loadBeatMapPayoffOpen(scenePath) {
    _beatMapPayoffOpenScene = scenePath;
    try {
        var all = JSON.parse(localStorage.getItem(BEATMAP_PAYOFF_OPEN_KEY) || '{}') || {};
        var saved = all[scenePath];
        return saved && typeof saved === 'object' && saved.open ? Object.assign({}, saved.open) : {};
    } catch (e) { return {}; }
}
function saveBeatMapPayoffOpen() {
    if (!_beatMapCurrentScene) return;
    try {
        var all = JSON.parse(localStorage.getItem(BEATMAP_PAYOFF_OPEN_KEY) || '{}') || {};
        var open = {};
        Object.keys(_beatMapPayoffOpen).forEach(function (k) { if (_beatMapPayoffOpen[k]) open[k] = true; });
        if (Object.keys(open).length) all[_beatMapCurrentScene] = { open: open, at: Date.now() };
        else delete all[_beatMapCurrentScene];
        // Keep the 50 scenes used most recently.
        var keys = Object.keys(all).sort(function (a, b) { return (all[b].at || 0) - (all[a].at || 0); });
        keys.slice(50).forEach(function (k) { delete all[k]; });
        localStorage.setItem(BEATMAP_PAYOFF_OPEN_KEY, JSON.stringify(all));
    } catch (e) {}
}
var _beatMapSceneRevision = null;

// Whether an open card lists only the moments an arrow starts or ends on.
// On unless the writer turned it off.
function beatMapPayoffLinkedOnly() {
    try { return localStorage.getItem('proseview_beatmap_linked_only') !== '0'; } catch (e) { return true; }
}

// Which links the Setups & payoffs tab shows: all, setups only or echoes
// only. Remembered across visits.
// Styles for the Setups & payoffs reasons, filter and Left open list. They
// travel with this lazy script so the page itself stays small.
(function injectBeatMapStyles() {
    if (document.getElementById('beatmapLazyStyles')) return;
    var style = document.createElement('style');
    style.id = 'beatmapLazyStyles';
    style.textContent = ".bm-arc-head .bm-beat-toprow{cursor:pointer;} .bm-arcs-why{position:sticky;top:0;z-index:3;display:flex;flex-direction:column;gap:6px;max-height:34%;margin:8px auto 12px;padding:4px 0 6px;overflow-y:auto;background:var(--bg-app);} .bm-filter-row{margin-top:8px;}.bm-filter{display:inline-flex;gap:2px;padding:2px;border:1px solid var(--border);border-radius:6px;} .bm-filter-btn{padding:2px 9px;border:0;border-radius:4px;background:transparent;color:var(--text-muted);font:inherit;font-size:11.5px;cursor:pointer;} .bm-filter-btn:hover{color:var(--text-main);} .bm-filter-btn.active{background:var(--surface-muted);color:var(--text-main);} .bm-filter-btn:focus-visible{outline:2px solid var(--primary);outline-offset:1px;} .bm-filter-count{font-variant-numeric:tabular-nums;opacity:0.7;} .bm-arc.is-echo{stroke-dasharray:5 4;} .bm-echo-tag{padding:0 5px;border:1px solid var(--border);border-radius:3px;font-size:9.5px;font-weight:600;letter-spacing:0.04em;text-transform:uppercase;color:var(--text-muted);cursor:help;} .bm-open{margin-top:16px;} .bm-open-head{display:flex;flex-direction:column;gap:2px;margin-bottom:6px;font-size:10px;font-weight:600;letter-spacing:0.04em;text-transform:uppercase;color:var(--text-muted);} .bm-open-sub{font-size:11px;font-weight:400;letter-spacing:normal;text-transform:none;} .bm-open-list{display:flex;flex-direction:column;gap:6px;margin:0;padding:0;list-style:none;} .bm-open-item{display:flex;flex-direction:column;width:100%;padding:7px 10px;border:1px solid var(--border);border-left:3px dotted var(--arc-color, var(--border));border-radius:6px;background:var(--surface-card, #25282a);color:inherit;font:inherit;text-align:left;cursor:pointer;} .bm-open-item:hover{border-color:var(--border-strong, var(--border));} .bm-open-item:focus-visible{outline:2px solid var(--primary);outline-offset:1px;} .bm-why-row{padding:7px 10px;border:1px solid var(--border);border-left:3px solid var(--arc-color, var(--primary));border-radius:6px;background:var(--surface-card, #25282a);} .bm-why-head{display:flex;flex-wrap:wrap;align-items:baseline;gap:4px 10px;} .bm-why-label{font-size:12px;font-weight:600;color:var(--text-main);} .bm-why-ends{font-family:var(--font-mono);font-size:10.5px;color:var(--text-muted);} .bm-why-reason{margin-top:3px;font-size:12px;line-height:1.5;color:var(--text-soft, var(--text-main));} .bm-why-missing{color:var(--text-muted);font-style:italic;}.bm-why-hint{font-size:11.5px;line-height:1.45;color:var(--text-muted);}";
    document.head.appendChild(style);
})();

// One plain sentence for each beat map badge, shown on hover or focus.
var BEATMAP_BADGE_TIPS = {
    dialogue: 'Dialogue: a line someone says aloud.',
    action: 'Action: something a character physically does.',
    silent_reaction: 'Silent reaction: a visible response without words, like a look, a pause or a gesture.',
    interiority: 'Interiority: a thought or feeling we see only from inside the point-of-view character.',
    turning_point: 'Turning point: the beat where the scene changes direction and can\'t go back.'
};
// Badges carry them in data-bm-tip; History's bubble shows them, since a CSS
// one would be clipped by the scrolling panes (js/69-discuss-history.js).
var BEATMAP_ECHO_TIP = 'Echo: a line, image or gesture that comes back later with a new meaning. Not the same as the Echoes check in Analysis, which flags nearby repeated words.';
function beatMapPayoffFilter() {
    try { return localStorage.getItem('proseview_beatmap_link_filter') || 'all'; } catch (e) { return 'all'; }
}
function beatMapLinkShown(l) {
    var f = beatMapPayoffFilter();
    return f === 'all' || (f === 'echo') === (l.kind === 'echo');
}

// Setups the scene leaves open, under the columns. Maps made before this
// existed have no list, so they say what's needed to get one.
function renderBeatMapOpenSetupsHtml() {
    var list = _beatMapData && _beatMapData.open_setups;
    var head = '<div class="bm-open-head">Left open in this scene' +
        '<span class="bm-open-sub">Planted here without a payoff in this scene. Many pay off later in the book.</span></div>';
    if (!Array.isArray(list)) {
        return '<div class="bm-open">' + head + '<div class="bm-why-hint">This map doesn\'t list them yet. Update the map to add them.</div></div>';
    }
    if (!list.length) return '<div class="bm-open">' + head + '<div class="bm-why-hint">Nothing is left open in this scene.</div></div>';
    return '<div class="bm-open">' + head + '<ul class="bm-open-list">' + list.map(function (o) {
        var where = 'Beat ' + o.beat + (o.moment !== undefined && o.moment !== null ? ' #' + String(o.moment).padStart(2, '0') : '');
        return '<li><button type="button" class="bm-open-item" style="--arc-color:' + getBeatColor(o.beat) + ';" data-beat-order="' + o.beat + '"' +
            (o.moment !== undefined && o.moment !== null ? ' data-moment-order="' + o.moment + '"' : '') + '>' +
            '<span class="bm-why-head"><span class="bm-why-label">' + escHtml(o.label) + '</span><span class="bm-why-ends">' + escHtml(where) + '</span></span>' +
            (o.note ? '<span class="bm-why-reason">' + escHtml(o.note) + '</span>' : '') + '</button></li>';
    }).join('') + '</ul></div>';
}

function renderBeatMapPayoffsHtml() {
    // The scene can be set before loadSceneBeatMap sees it as new (on a
    // reload), so read the saved open cards here too.
    if (_beatMapPayoffOpenScene !== _beatMapCurrentScene) _beatMapPayoffOpen = loadBeatMapPayoffOpen(_beatMapCurrentScene);
    var links = (_beatMapData && _beatMapData.links) || [];
    if (!links.length) {
        return '<div class="beatmap-view-empty">No setups and payoffs in this map yet. Click <strong>Update</strong> to make a new map that includes them.</div>';
    }
    // Setup beats on the left, payoff beats on the right, as the Beats tab's
    // cards, with an arrow for every link between the columns
    // (drawBeatMapPayoffArcs). An arrow ends on the linked moment when its
    // card is open, and on the beat header when it is closed.
    var moments = {};
    getAllMoments().forEach(function (m) { moments[m.order] = m; });
    var beatsByOrder = {};
    ((_beatMapData && _beatMapData.beats) || []).forEach(function (b) { beatsByOrder[parseInt(b.order, 10) || 0] = b; });
    var anyOpen = false, anyClosed = false;
    var linkedOnly = beatMapPayoffLinkedOnly();
    function column(side) {
        var beatLabels = {}, momentLabels = {};
        links.forEach(function (l) {
            if (!beatMapLinkShown(l)) return;
            var beat = side === 'setup' ? l.from : l.to;
            var m = side === 'setup' ? l.from_moment : l.to_moment;
            (beatLabels[beat] = beatLabels[beat] || []);
            if (l.label) beatLabels[beat].push(l.label);
            if (m) {
                (momentLabels[m] = momentLabels[m] || []);
                if (l.label) momentLabels[m].push(l.label);
            }
        });
        return Object.keys(beatLabels).map(Number).sort(function (x, y) { return x - y; }).map(function (o) {
            var b = beatsByOrder[o] || { order: o, title: beatTitleOf(o), summary: '', moments: [] };
            var open = !!_beatMapPayoffOpen[side + ':' + o];
            if (open) anyOpen = true; else anyClosed = true;
            var toggleTitle = open ? 'Collapse moments' : 'Expand moments';
            var toggle = '<button type="button" class="beat-collapse-btn" data-side="' + side + '" data-beat-order="' + o + '" title="' + toggleTitle + '" aria-label="' + toggleTitle + '" aria-expanded="' + open + '">' +
                (open ? '&#9662;' : '&#9656;') + '</button>';
            var shown = (b.moments || []).filter(function (m) { return !linkedOnly || momentLabels[parseInt(m.order, 10) || 0]; });
            var list = !open ? '' : !shown.length
                ? '<div class="sidebar-moments-list"><div class="bm-arc-none">No moments are linked here yet. Update the map to tie its setups and payoffs to moments.</div></div>'
                : '<div class="sidebar-moments-list">' + shown.map(function (m) {
                var n = parseInt(m.order, 10) || 0;
                var linked = momentLabels[n];
                return '<div class="sidebar-moment-card bm-arc-moment' + (linked ? ' is-linked' : '') + '" role="button" tabindex="0" data-key="m' + n + '" data-side="' + side + '" data-moment-order="' + n + '"' +
                    (linked && linked.length ? ' title="' + escHtml(linked.join(', ')) + '"' : '') + '>' +
                    beatMapMomentCardInner(moments[n] || m) + '</div>';
            }).join('') + '</div>';
            return '<div class="sidebar-beat-group bm-arc-beat" data-side="' + side + '" data-beat="' + o + '">' +
                '<div class="sidebar-beat-header bm-arc-head" role="button" tabindex="0" data-key="b' + o + '" data-side="' + side + '" data-beat-order="' + o + '"' +
                (beatLabels[o].length ? ' title="' + escHtml(beatLabels[o].join(', ')) + '"' : '') + '>' +
                beatMapBeatHeaderInner(b, toggle) + '</div>' + list + '</div>';
        }).join('');
    }
    var filter = beatMapPayoffFilter();
    var echoCount = links.filter(function (l) { return l.kind === 'echo'; }).length;
    var shownCount = links.filter(beatMapLinkShown).length;
    var cols = shownCount ? '<div class="bm-arcs">' +
        '<div class="bm-arcs-col"><div class="bm-arcs-colhead">' + (filter === 'echo' ? 'First' : 'Setup') + '</div>' + column('setup') + '</div>' +
        '<svg class="bm-arcs-svg" aria-hidden="true"></svg>' +
        '<div class="bm-arcs-col"><div class="bm-arcs-colhead">' + (filter === 'echo' ? 'Returns' : 'Payoff') + '</div>' + column('payoff') + '</div>' +
        '</div>'
        : '<div class="bm-why-hint">' + (filter === 'echo'
            ? (links.some(function (l) { return l.kind; }) || echoCount ? 'No echoes in this scene.' : 'This map doesn\'t mark echoes yet. Update the map to add them.')
            : 'No setups in this scene.') + '</div>';
    function filterBtn(value, text, count, tip) {
        return '<button type="button" class="bm-filter-btn' + (filter === value ? ' active' : '') + '" data-bm-link-filter="' + value + '" aria-pressed="' + (filter === value) + '"' +
            (tip ? ' data-bm-tip="' + escHtml(tip) + '"' : '') + '>' + text + ' <span class="bm-filter-count">' + count + '</span></button>';
    }
    var filters = '<div class="bm-filter-row"><div class="bm-filter" role="group" aria-label="Show links">' +
        filterBtn('all', 'All', links.length) + filterBtn('setup', 'Setups', links.length - echoCount) +
        filterBtn('echo', 'Echoes', echoCount, BEATMAP_ECHO_TIP) + '</div></div>';
    return '<div class="bm-arcs-bar"><div class="beatmap-view-intro">Each arrow runs from the moment that sets something up to the moment that pays it off; dashed arrows are echoes. Click a beat or moment to see why it\'s linked.</div>' +
        '<div class="bm-arcs-tools">' +
        '<button type="button" class="beatmap-toggle-strip-btn' + (linkedOnly ? ' active' : '') + '" data-bm-arcs-linked aria-pressed="' + linkedOnly + '" title="Open beats list only the moments an arrow starts or ends on">Linked moments only</button>' +
        '<button type="button" class="beatmap-toggle-strip-btn" data-bm-arcs-all="' + (anyClosed ? 'open' : 'close') + '">' +
        (anyClosed ? 'Expand all' : 'Collapse all') + '</button></div></div>' +
        filters + '<div class="bm-arcs-why" aria-live="polite"></div>' + cols +
        (filter === 'echo' ? '' : renderBeatMapOpenSetupsHtml()) +
        '<div class="setup-links-scene"></div>';
}

// The card that was last clicked, so only it lights in its column. It counts
// only while it is still the selection (a beat picked elsewhere clears it).
var _beatMapPayoffPick = null;

// Where a link ends in one column: its moment card when that is shown, else
// its beat header.
function beatMapPayoffEnd(wrap, l, side) {
    var m = side === 'setup' ? l.from_moment : l.to_moment;
    if (m && wrap.querySelector('[data-side="' + side + '"][data-key="m' + m + '"]')) return 'm' + m;
    return 'b' + (side === 'setup' ? l.from : l.to);
}

function lightBeatMapPayoffs(wrap) {
    if (!wrap) return;
    var links = (_beatMapData && _beatMapData.links) || [];
    var pick = _beatMapPayoffPick;
    if (pick && !(pick.key.charAt(0) === 'b' ? _beatMapSelectedBeat === pick.num : _beatMapSelectedMoment === pick.num)) pick = null;
    var selM = 'm' + _beatMapSelectedMoment, selB = 'b' + _beatMapSelectedBeat;
    function isOn(key, side, beat) {
        if (pick) {
            if (pick.side !== side) return false;
            // A beat header stands for all the beat's links on its side.
            return pick.key.charAt(0) === 'b' ? beat === pick.num : key === pick.key;
        }
        return key === selM || key === selB;
    }
    var rel = { setup: {}, payoff: {} }, litLinks = {}, anyActive = false;
    links.forEach(function (l, i) {
        if (!beatMapLinkShown(l)) return;
        var from = beatMapPayoffEnd(wrap, l, 'setup'), to = beatMapPayoffEnd(wrap, l, 'payoff');
        var fromOn = isOn(from, 'setup', l.from), toOn = isOn(to, 'payoff', l.to);
        if (fromOn) rel.payoff[to] = true;
        if (toOn) rel.setup[from] = true;
        if (fromOn || toOn) { anyActive = true; litLinks[i] = true; }
    });
    wrap.querySelectorAll('[data-key]').forEach(function (el) {
        var key = el.dataset.key, side = el.dataset.side;
        var on = anyActive && (pick ? pick.side === side && pick.key === key : key === selM || key === selB);
        var related = !on && !!rel[side][key];
        el.classList.toggle('active', on);
        el.classList.toggle('is-related', related);
        if (el.classList.contains('bm-arc-moment')) el.classList.toggle('active-sidebar-moment', on);
        else el.closest('.bm-arc-beat').classList.toggle('selected', on);
    });
    wrap.querySelectorAll('.bm-arc-beat').forEach(function (box) {
        var lit = !!box.querySelector('[data-key].active, [data-key].is-related');
        box.classList.toggle('is-dim', anyActive && !lit);
    });
    wrap.querySelectorAll('.bm-arc').forEach(function (path) {
        var lit = !!litLinks[path.dataset.link];
        path.classList.toggle('is-lit', anyActive && lit);
        path.classList.toggle('is-dim', anyActive && !lit);
    });
    renderBeatMapPayoffWhy(wrap.parentNode && wrap.parentNode.querySelector('.bm-arcs-why'), links, anyActive ? litLinks : null);
}

// Why the lit links are linked: each one's name, its two ends and the
// agent's one-sentence reason, above the columns. Maps made before links
// carried a reason say what's needed to get one.
function renderBeatMapPayoffWhy(box, links, lit) {
    if (!box) return;
    var shown = lit ? links.filter(function (l, i) { return lit[i]; }) : [];
    if (!shown.length) {
        box.innerHTML = '<div class="bm-why-hint">Click a beat or moment to see why its setups and payoffs are linked.</div>';
        return;
    }
    function end(beat, moment) {
        return 'Beat ' + beat + (moment !== undefined && moment !== null ? ' #' + String(moment).padStart(2, '0') : '');
    }
    box.innerHTML = shown.map(function (l) {
        return '<div class="bm-why-row" style="--arc-color:' + getBeatColor(l.from) + ';">' +
            '<div class="bm-why-head">' + (l.kind === 'echo' ? '<span class="bm-echo-tag" data-bm-tip="' + escHtml(BEATMAP_ECHO_TIP) + '">Echo</span>' : '') +
            '<span class="bm-why-label">' + escHtml(l.label || 'Setup and payoff') + '</span>' +
            '<span class="bm-why-ends">' + escHtml(end(l.from, l.from_moment) + ' → ' + end(l.to, l.to_moment)) + '</span></div>' +
            (l.reason ? '<div class="bm-why-reason">' + escHtml(l.reason) + '</div>'
                : '<div class="bm-why-reason bm-why-missing">No reason saved with this map yet. Update the map to add one.</div>') +
            '</div>';
    }).join('');
}

// Draws the arrows once the cards are laid out, since cards grow with their
// text. Each end spreads its arrows over its height, ordered by where the
// other end sits, so the arrows cross as little as they can.
function drawBeatMapPayoffArcs(root) {
    var wrap = root && root.querySelector('.bm-arcs');
    if (!wrap || !wrap.offsetParent) return false;
    var svg = wrap.querySelector('.bm-arcs-svg');
    var links = (_beatMapData && _beatMapData.links) || [];
    var sb = svg.getBoundingClientRect();
    function cards(side) {
        var out = {};
        wrap.querySelectorAll('[data-key][data-side="' + side + '"]').forEach(function (el) {
            var r = el.getBoundingClientRect();
            out[el.dataset.key] = { top: r.top - sb.top, height: r.height, ends: [] };
        });
        return out;
    }
    var left = cards('setup'), right = cards('payoff');
    var ends = links.map(function (l) {
        return { from: beatMapPayoffEnd(wrap, l, 'setup'), to: beatMapPayoffEnd(wrap, l, 'payoff') };
    });
    ends.forEach(function (e, i) {
        if (!beatMapLinkShown(links[i])) return;
        if (left[e.from]) left[e.from].ends.push(i);
        if (right[e.to]) right[e.to].ends.push(i);
    });
    var y1 = {}, y2 = {};
    function spread(map, ys, otherSide, other) {
        Object.keys(map).forEach(function (k) {
            var c = map[k];
            c.ends.sort(function (a, b) {
                var oa = other[ends[a][otherSide]], ob = other[ends[b][otherSide]];
                return (oa ? oa.top : 0) - (ob ? ob.top : 0);
            });
            c.ends.forEach(function (i, n) { ys[i] = c.top + c.height * (n + 1) / (c.ends.length + 1); });
        });
    }
    spread(left, y1, 'to', right);
    spread(right, y2, 'from', left);
    var w = sb.width;
    svg.setAttribute('width', w);
    svg.setAttribute('height', Math.max(sb.height, 10));
    var html = '<defs><marker id="bmArcHead" viewBox="0 0 8 8" refX="8" refY="4" markerWidth="7" markerHeight="7" markerUnits="userSpaceOnUse" orient="auto"><path d="M0,0 L8,4 L0,8 z" fill="context-stroke"/></marker></defs>';
    links.forEach(function (l, i) {
        if (y1[i] === undefined || y2[i] === undefined) return;
        // The curve ends in a short level run, so the head (a fixed size,
        // lit or not) lies along the line even when the curve is steep.
        var tail = Math.min(10, w * 0.2), bend = w - 2 - tail;
        var d = 'M0,' + y1[i] + ' C' + (bend * 0.5) + ',' + y1[i] + ' ' + (bend * 0.5) + ',' + y2[i] + ' ' + bend + ',' + y2[i] + ' L' + (w - 2) + ',' + y2[i];
        html += '<path class="bm-arc' + (l.kind === 'echo' ? ' is-echo' : '') + '" data-link="' + i + '" d="' + d + '" stroke="' + getBeatColor(l.from) + '" marker-end="url(#bmArcHead)"><title>' +
            escHtml((l.kind === 'echo' ? 'Echo · ' : '') + (l.label || 'Setup and payoff') + ': beat ' + l.from + ' → beat ' + l.to + (l.reason ? '. ' + l.reason : '')) + '</title></path>';
    });
    svg.innerHTML = html;
    lightBeatMapPayoffs(wrap);
    return true;
}

function bindBeatMapPayoffs(pane) {
    // The filter and the Left open list work even when a filter shows no links.
    pane.querySelectorAll('[data-bm-link-filter]').forEach(function (btn) {
        btn.onclick = function () {
            var value = btn.dataset.bmLinkFilter;
            try { localStorage.setItem('proseview_beatmap_link_filter', value); } catch (e) {}
            renderSceneBeatMapPane();
            var again = document.querySelector('#sceneBeatMapPane [data-bm-link-filter="' + value + '"]');
            if (again) again.focus();
        };
    });
    pane.querySelectorAll('.bm-open-item').forEach(function (btn) {
        btn.onclick = function () {
            if (btn.dataset.momentOrder) selectMoment(parseInt(btn.dataset.momentOrder, 10));
            else selectBeat(parseInt(btn.dataset.beatOrder, 10), false);
        };
    });
    var wrap = pane.querySelector('.bm-arcs');
    if (!wrap) return;
    function pick(el) {
        var key = el.dataset.key;
        _beatMapPayoffPick = { side: el.dataset.side, key: key, num: parseInt(key.slice(1), 10) };
        if (el.dataset.momentOrder) selectMoment(parseInt(el.dataset.momentOrder, 10));
        else selectBeat(parseInt(el.dataset.beatOrder, 10), false);
        // Picking a moment in the same beat leaves the pane as it is.
        lightBeatMapPayoffs(document.querySelector('#sceneBeatMapPane .bm-arcs'));
    }
    wrap.querySelectorAll('[data-key]').forEach(function (el) {
        el.onclick = function (ev) {
            if (ev.target.closest('.beat-collapse-btn')) return;
            // The "BEAT n" row opens and closes the card, like its arrow.
            var toggle = ev.target.closest('.bm-beat-toprow') && el.querySelector('.beat-collapse-btn');
            if (toggle) { toggle.click(); return; }
            pick(el);
        };
        el.onkeydown = function (ev) {
            if (ev.target !== el) return;
            if (ev.key === 'Enter' || ev.key === ' ') { ev.preventDefault(); pick(el); }
        };
    });
    function rerender(focusSel) {
        renderSceneBeatMapPane();
        var again = focusSel && document.querySelector('#sceneBeatMapPane ' + focusSel);
        if (again) again.focus();
    }
    wrap.querySelectorAll('.beat-collapse-btn[data-side]').forEach(function (btn) {
        btn.onclick = function (ev) {
            ev.stopPropagation();
            var k = btn.dataset.side + ':' + btn.dataset.beatOrder;
            _beatMapPayoffOpen[k] = !_beatMapPayoffOpen[k];
            saveBeatMapPayoffOpen();
            rerender('.beat-collapse-btn[data-side="' + btn.dataset.side + '"][data-beat-order="' + btn.dataset.beatOrder + '"]');
        };
    });
    var linkedBtn = pane.querySelector('[data-bm-arcs-linked]');
    if (linkedBtn) linkedBtn.onclick = function () {
        try { localStorage.setItem('proseview_beatmap_linked_only', beatMapPayoffLinkedOnly() ? '0' : '1'); } catch (e) {}
        rerender('[data-bm-arcs-linked]');
    };
    var all = pane.querySelector('[data-bm-arcs-all]');
    if (all) all.onclick = function () {
        var open = all.dataset.bmArcsAll === 'open';
        _beatMapPayoffOpen = {};
        if (open) wrap.querySelectorAll('.bm-arc-beat').forEach(function (box) {
            _beatMapPayoffOpen[box.dataset.side + ':' + box.dataset.beat] = true;
        });
        saveBeatMapPayoffOpen();
        rerender('[data-bm-arcs-all]');
    };
    lightBeatMapPayoffs(wrap);
    drawBeatMapPayoffArcs(pane);
    if (typeof ResizeObserver === 'function') {
        var ro = new ResizeObserver(function () {
            if (!wrap.isConnected) { ro.disconnect(); return; }
            drawBeatMapPayoffArcs(pane);
        });
        ro.observe(wrap);
    }
}

// Mermaid source for the beats in order, with each thread drawn as a
// dotted line joining the beats it touches.
function buildBeatMapMermaid(beats) {
    var threads = (_beatMapData && _beatMapData.threads) || [];
    function label(s) { return String(s || '').replace(/["<>]/g, "'").replace(/[\[\]{}()|#;]/g, ' '); }
    // Mermaid sizes a box before the label wraps, so a long title was cut
    // off mid-word. Break it into short lines here instead.
    function wrapTitle(text, width) {
        var out = [], line = '';
        String(text).split(/\s+/).filter(Boolean).forEach(function (word) {
            if (line && (line + ' ' + word).length > width) { out.push(line); line = word; }
            else line = line ? line + ' ' + word : word;
        });
        if (line) out.push(line);
        return out.join('<br/>');
    }
    var lines = ['flowchart TB'];
    beats.forEach(function (b) {
        var o = parseInt(b.order, 10) || 1;
        var t = typeof b.estimated_tension === 'number' ? b.estimated_tension : 50;
        lines.push('  B' + o + '["' + wrapTitle(o + ' · ' + label(b.title), 22) + '<br/>tension ' + t + '"]');
    });
    var linkIndex = 0;
    var styles = [];
    for (var i = 0; i < beats.length - 1; i++) {
        lines.push('  B' + (parseInt(beats[i].order, 10) || i + 1) + ' --> B' + (parseInt(beats[i + 1].order, 10) || i + 2));
        styles.push('  linkStyle ' + linkIndex + ' stroke-width:2px');
        linkIndex++;
    }
    threads.forEach(function (th, ti) {
        var color = THREAD_PALETTE[ti % THREAD_PALETTE.length];
        for (var k = 0; k < th.beats.length - 1; k++) {
            // Quoted like the node labels, so a name with %% can't turn the
            // rest of the line into a Mermaid comment.
            var text = k === 0 ? '|"' + label(th.name) + '"|' : '';
            lines.push('  B' + th.beats[k] + ' -.-' + text + ' B' + th.beats[k + 1]);
            styles.push('  linkStyle ' + linkIndex + ' stroke:' + color + ',stroke-width:2px,color:' + color);
            linkIndex++;
        }
    });
    var turning = beats.filter(function (b) { return b.is_turning_point; }).map(function (b) { return 'B' + (parseInt(b.order, 10) || 1); });
    lines.push('  classDef turn stroke:#dd635f,stroke-width:2px,stroke-dasharray: 6 3');
    if (turning.length) lines.push('  class ' + turning.join(',') + ' turn');
    return lines.concat(styles).join('\n');
}

// The thread whose beats are lit in the diagram, by index, or -1.
var _beatMapActiveThread = -1;

// The open thread's card under the legend: what the thread is, then each
// beat it touches with what happens to it there. Older maps have no summary
// or notes, so the beat titles stand in.
function renderBeatMapThreadDetailHtml() {
    var th = ((_beatMapData && _beatMapData.threads) || [])[_beatMapActiveThread];
    if (!th) return '';
    var color = THREAD_PALETTE[_beatMapActiveThread % THREAD_PALETTE.length];
    var notes = th.notes || {};
    var stops = (th.beats || []).map(function (o) {
        var note = notes[o] || notes[String(o)];
        return '<li><button type="button" class="bm-thread-stop' + (o === _beatMapSelectedBeat ? ' active' : '') + '" data-beat-order="' + o + '">' +
            '<span class="bm-thread-stop-num">' + o + '</span>' +
            '<span class="bm-thread-stop-text">' + escHtml(note || beatTitleOf(o)) +
            (note ? '<span class="bm-thread-stop-beat">' + escHtml(beatTitleOf(o)) + '</span>' : '') + '</span>' +
            '</button></li>';
    }).join('');
    return '<div class="bm-thread-detail" style="--thread-color:' + color + ';" role="region" aria-label="Thread: ' + escHtml(th.name) + '">' +
        '<div class="bm-thread-detail-head"><span class="beatmap-diagram-swatch" style="background:' + color + ';"></span>' +
        '<span class="bm-thread-detail-name">' + escHtml(th.name) + '</span>' +
        '<span class="bm-thread-detail-count">' + (th.beats || []).length + ' beats</span>' +
        '<button type="button" class="bm-thread-close" aria-label="Close thread" title="Close (Esc)">&times;</button></div>' +
        (th.summary ? '<p class="bm-thread-detail-summary">' + escHtml(th.summary) + '</p>'
            : '<p class="bm-thread-detail-summary is-missing">No description saved for this thread. Thread descriptions need Proseview restarted after its latest update; then click Update to make a new map.</p>') +
        '<ol class="bm-thread-trail">' + stops + '</ol></div>';
}

function renderBeatMapDiagramShellHtml() {
    var threads = (_beatMapData && _beatMapData.threads) || [];
    if (_beatMapActiveThread >= threads.length) _beatMapActiveThread = -1;
    var info = '<span class="tension-info-btn bm-threads-info" tabindex="0" role="button" aria-label="What threads are">' +
        '<svg class="tension-info-icon" width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">' +
        '<circle cx="12" cy="12" r="10"></circle><line x1="12" y1="16" x2="12" y2="12"></line><line x1="12" y1="8" x2="12.01" y2="8"></line></svg>' +
        '<div class="tension-tooltip-popover">' +
        '<div class="tension-tooltip-title">Threads</div>' +
        '<div class="tension-tooltip-desc">A thread is a storyline running in the background through several beats, apart from the scene\'s main action: an errand in progress, a debt piling up, another character\'s agenda. The beat map agent finds up to four.</div>' +
        '<div class="tension-tooltip-desc">In the diagram, each thread is a dotted line in its color joining the beats it touches. Click a thread\'s name to light up its beats; click it again to clear.</div>' +
        '</div></span>';
    var legend = threads.length
        ? '<div class="beatmap-diagram-legend"><span class="bm-threads-label">Threads' + info + '</span>' + threads.map(function (th, i) {
            var on = i === _beatMapActiveThread;
            return '<button type="button" class="bm-thread-chip' + (on ? ' active' : '') + '" data-thread="' + i + '" aria-pressed="' + on + '" title="Beats ' + escHtml((th.beats || []).join(', ')) + '">' +
                '<span class="beatmap-diagram-swatch" style="background:' + THREAD_PALETTE[i % THREAD_PALETTE.length] + ';"></span>' + escHtml(th.name) + '</button>';
        }).join('') + '</div>' + '<div class="bm-thread-detail-slot">' + renderBeatMapThreadDetailHtml() + '</div>'
        : '<div class="beatmap-view-empty">This map has no threads yet. Click <strong>Update</strong> to add them; the diagram shows the beats in order meanwhile.</div>';
    return '<div class="beatmap-view-intro">Beats top to bottom. Dotted colored lines join the beats each background thread touches; a dashed red border marks a turning point. Click a beat to jump to it.</div>' +
        legend + '<div class="beatmap-diagram-host"></div>';
}

// Scrolls a split column just enough to bring the selected item into view,
// without moving anything outside the column.
function revealInBeatMapColumn(col, el) {
    if (!col || !el || !col.offsetParent) return;
    var cr = col.getBoundingClientRect();
    var er = el.getBoundingClientRect();
    if (er.top >= cr.top && er.bottom <= cr.bottom) return;
    col.scrollTop += (er.top - cr.top) - Math.max(12, (cr.height - er.height) / 3);
}

var _beatMapRefocusNode = 0;
// The drawn diagram, kept across pane redraws. Selecting a beat redraws the
// pane; drawing the diagram again started it empty, so the scroll position
// was lost and the view jumped. The same diagram is moved into the new pane
// instead, with only its selection updated.
var _beatMapDiagramCache = null;

function mountBeatMapDiagram(pane, beats) {
    var host = pane.querySelector('.beatmap-diagram-host');
    if (!host || typeof renderDiscussMermaidCard !== 'function') return;
    var src = buildBeatMapMermaid(beats);
    var cached = _beatMapDiagramCache;
    if (cached && cached.src === src && cached.el !== host && cached.el.querySelector('.md-mermaid-diagram > svg')) {
        host.replaceWith(cached.el);
        host = cached.el;
    } else if (!(cached && cached.el === host && cached.src === src)) {
        renderDiscussMermaidCard(src, host);
        _beatMapDiagramCache = { src: src, el: host };
    }
    function wire() {
        var svg = host.querySelector('.md-mermaid-diagram > svg');
        if (!svg) return false;
        svg.querySelectorAll('g.node').forEach(function (node) {
            var m = /(?:^|-)B(\d+)(?:-|$)/.exec(node.getAttribute('data-id') || node.id || '');
            if (!m) return;
            var order = parseInt(m[1], 10);
            node.classList.toggle('is-selected-beat', order === _beatMapSelectedBeat);
            var th = ((_beatMapData && _beatMapData.threads) || [])[_beatMapActiveThread];
            var inThread = !!th && (th.beats || []).indexOf(order) !== -1;
            node.classList.toggle('is-thread-beat', inThread);
            node.classList.toggle('is-thread-dim', !!th && !inThread);
            if (inThread) node.style.setProperty('--thread-color', THREAD_PALETTE[_beatMapActiveThread % THREAD_PALETTE.length]);
            if (order === _beatMapRefocusNode) {
                _beatMapRefocusNode = 0;
                node.focus({ preventScroll: true });
            }
            if (node.dataset.bmWired) return;
            node.dataset.bmWired = '1';
            node.classList.add('md-mermaid-beat-link');
            node.setAttribute('tabindex', '0');
            node.setAttribute('role', 'button');
            node.setAttribute('aria-label', 'Beat ' + order + ': ' + beatTitleOf(order));
            node.addEventListener('click', function () { selectBeat(order, false); });
            node.addEventListener('keydown', function (ev) {
                if (ev.key === 'Enter' || ev.key === ' ') {
                    ev.preventDefault();
                    _beatMapRefocusNode = order; // the pane redraws; keep keyboard focus here
                    selectBeat(order, false);
                }
            });
        });
        return true;
    }
    function setThread(i, focusChip) {
        _beatMapActiveThread = i;
        pane.querySelectorAll('.bm-thread-chip').forEach(function (c) {
            var on = parseInt(c.dataset.thread, 10) === _beatMapActiveThread;
            c.classList.toggle('active', on);
            c.setAttribute('aria-pressed', on);
        });
        var slot = pane.querySelector('.bm-thread-detail-slot');
        if (slot) slot.innerHTML = renderBeatMapThreadDetailHtml();
        bindThreadDetail();
        wire();
        if (focusChip) {
            var chip = pane.querySelector('.bm-thread-chip[data-thread="' + focusChip + '"]');
            if (chip) chip.focus();
        }
    }
    function bindThreadDetail() {
        var detail = pane.querySelector('.bm-thread-detail');
        if (!detail) return;
        var open = String(_beatMapActiveThread);
        detail.querySelector('.bm-thread-close').onclick = function () { setThread(-1, open); };
        detail.querySelectorAll('.bm-thread-stop').forEach(function (btn) {
            btn.onclick = function () { selectBeat(parseInt(btn.dataset.beatOrder, 10), false); };
        });
    }
    pane.querySelectorAll('.bm-thread-chip').forEach(function (chip) {
        chip.onclick = function () {
            var i = parseInt(chip.dataset.thread, 10);
            setThread(_beatMapActiveThread === i ? -1 : i);
        };
    });
    var legendArea = pane.querySelector('.beatmap-diagram-legend');
    [legendArea, pane.querySelector('.bm-thread-detail-slot')].forEach(function (el) {
        if (el) el.addEventListener('keydown', function (ev) {
            if (ev.key !== 'Escape' || _beatMapActiveThread < 0 || ev.target.closest('.bm-threads-info')) return;
            ev.stopPropagation();
            setThread(-1, String(_beatMapActiveThread));
        });
    });
    bindThreadDetail();
    var threadInfo = pane.querySelector('.bm-threads-info');
    if (threadInfo) threadInfo.onkeydown = function (ev) {
        if (ev.key === 'Escape') { ev.stopPropagation(); threadInfo.blur(); }
    };
    if (!wire()) {
        var obs = new MutationObserver(function () { if (wire()) obs.disconnect(); });
        obs.observe(host, { childList: true, subtree: true });
        setTimeout(function () { obs.disconnect(); }, 15000);
    }
}

function bindBeatMapViews(pane, beats, view) {
    pane.querySelectorAll('.beatmap-view-tab').forEach(function (btn) {
        btn.onclick = function () { setBeatMapPaneView(btn.dataset.view); };
    });
    pane.querySelectorAll('.beatmap-payoff-end').forEach(function (btn) {
        btn.onclick = function () { selectBeat(parseInt(btn.dataset.beatOrder, 10), false); };
    });
    if (view === 'payoffs') {
        bindBeatMapPayoffs(pane);
    } else if (view === 'diagram') {
        mountBeatMapDiagram(pane, beats);
    } else if (view === 'beats') {
        // The side-by-side diagram loads Mermaid only once the pane is wide
        // enough to show it.
        var col = pane.querySelector('.beatmap-split-diagram');
        if (!col) return;
        if (col.offsetParent) { mountBeatMapDiagram(pane, beats); return; }
        if (typeof ResizeObserver !== 'function') return;
        var ro = new ResizeObserver(function () {
            if (!col.isConnected) { ro.disconnect(); return; }
            if (col.offsetParent) { ro.disconnect(); mountBeatMapDiagram(pane, beats); }
        });
        ro.observe(pane);
    }
}

// ── Pinning beside the chat ─────────────────────────────────────────────
// Pinned, the beat map leaves its dock tab for the dock's side column, so it
// stays open while a chat runs. The side column is the one /btw uses; when
// both are open they share it, the map above the side questions.
// The pin's state (beatMapIsPinned, beatMapPinActive, ...) is answered by
// 72-beatmap-loader.js, which stays in the page.

// Moves the pane between its tab and the side column to match the setting.
function placeBeatMapPane() {
    var pane = document.getElementById('sceneBeatMapPane');
    var host = document.getElementById('beatmapPinHost');
    var panel = document.getElementById('discussPanel');
    if (!pane || !host) return;
    if (beatMapPinActive()) {
        if (pane.parentNode !== host) {
            host.appendChild(pane);
            // The window grew while the map sat in its tab: give the dock back to the chat.
            if (panel && panel.dataset.sceneTab === 'beats' && typeof showDiscussAgentTab === 'function') {
                showDiscussAgentTab(typeof _discussAgent !== 'undefined' ? _discussAgent : 'codex');
            }
        }
        pane.hidden = false;
        return;
    }
    if (pane.parentNode === host) {
        var anchor = document.getElementById('sceneGroupPane');
        if (anchor && anchor.parentNode) anchor.parentNode.insertBefore(pane, anchor.nextSibling);
        pane.hidden = !(panel && panel.dataset.sceneTab === 'beats');
    }
}

function beatMapPinTitle() {
    if (!beatMapIsPinned()) return 'Keep the beat map open beside the chat';
    if (!beatMapPinFits()) return 'Pinned: it opens beside the chat when the window is wider. Click to unpin.';
    return 'Put the beat map back in its tab';
}

function setBeatMapPinned(on) {
    var panel = document.getElementById('discussPanel');
    try { localStorage.setItem(BEATMAP_PIN_KEY, on ? '1' : '0'); } catch (e) { }
    if (on && beatMapPinActive()) {
        placeBeatMapPane();
        // The map moves out of the tab; the dock goes back to the chat.
        if (panel && panel.dataset.sceneTab === 'beats' && typeof showDiscussAgentTab === 'function') {
            showDiscussAgentTab(typeof _discussAgent !== 'undefined' ? _discussAgent : 'codex');
        }
        if (typeof renderBtwSplit === 'function') renderBtwSplit();
        renderSceneBeatMapPane();
        var btn = document.querySelector('#sceneBeatMapPane [data-beatmap-pin]');
        if (btn) btn.focus({ preventScroll: true });
    } else {
        placeBeatMapPane();
        if (typeof renderBtwSplit === 'function') renderBtwSplit();
        // Unpinned, the map goes back into its dock tab; showing that tab keeps
        // it on screen instead of making it disappear.
        if (typeof showScenePanelTab === 'function') showScenePanelTab('beats');
    }
}

var _beatMapPinFitted = null;
function syncBeatMapPinToWidth() {
    if (!beatMapIsPinned()) return;
    var fits = beatMapPinFits();
    if (fits === _beatMapPinFitted) return;
    _beatMapPinFitted = fits;
    if (typeof renderBtwSplit === 'function') renderBtwSplit();
    else placeBeatMapPane();
    renderSceneBeatMapPane();
}
window.addEventListener('resize', syncBeatMapPinToWidth);
window.addEventListener('proseview:workspace-metrics', syncBeatMapPinToWidth);

document.addEventListener('click', function (ev) {
    var btn = ev.target && ev.target.closest && ev.target.closest('[data-beatmap-pin]');
    if (!btn) return;
    ev.preventDefault();
    setBeatMapPinned(!beatMapIsPinned());
});

function renderSceneBeatMapPane() {
    var pane = document.getElementById('sceneBeatMapPane');
    if (!pane) return;
    beatMapEnsureAvailability();
    if (!_beatMapCurrentScene && typeof paths !== 'undefined' && typeof curIdx !== 'undefined' && paths[curIdx]) {
        _beatMapCurrentScene = paths[curIdx];
    }

    if (!_beatMapCurrentScene) {
        // A note or other file is on show: beat maps belong to scenes.
        pane.innerHTML =
            '<div class="beatmap-dock-header">' +
            '<span style="font-weight:600; font-size:12px; color:var(--text-main);">Scene Beat Map</span>' +
            (beatMapIsPinned() ? '<button type="button" class="beatmap-toggle-strip-btn active" data-beatmap-pin aria-pressed="true" title="Put the beat map back in its tab">Unpin</button>' : '') +
            '</div>' +
            '<div class="beatmap-empty-state"><div class="beatmap-empty-hero">' +
            '<div class="beatmap-empty-title">No scene open</div>' +
            '<div class="beatmap-empty-desc">Open a scene to see its beat map, or to make one.</div>' +
            '</div></div>';
        return;
    }

    var isGeneratingCurrent = (_beatMapUpdatingScene !== null && _beatMapUpdatingScene === _beatMapCurrentScene);
    var elapsedSec = isGeneratingCurrent ? Math.max(0, Math.floor((Date.now() - _beatMapGenerateStartedAt) / 1000)) : 0;
    var stageInfo = isGeneratingCurrent ? getGenerationStageInfo(elapsedSec, _beatMapGenerateStatus, _beatMapAgent) : null;

    if (!_beatMapData || !_beatMapData.beats || !_beatMapData.beats.length) {
        var emptyToggleBtn =
            '<div style="display:inline-flex; align-items:center; gap:6px;">' +
            '<button type="button" class="beatmap-toggle-strip-btn' + (isHorizontalStripVisible() ? ' active' : '') + '" id="emptyPaneToggleStripBtn" title="Toggle horizontal timeline strip at top of scene">' +
            '<span>⬌</span> Top Strip' +
            '</button>' +
    '<button type="button" class="beatmap-toggle-strip-btn' + (beatMapIsPinned() ? ' active' : '') + '" data-beatmap-pin aria-pressed="' + (beatMapIsPinned() ? 'true' : 'false') + '" title="' + beatMapPinTitle() + '">' + (beatMapIsPinned() ? 'Unpin' : 'Pin') + '</button>' +
            '<button type="button" class="beatmap-toggle-strip-btn" id="emptyPaneSettingsBtn" title="Beat Map settings">' +
            '⚙ Settings' +
            '</button>' +
            '</div>';

        var emptyHeaderHtml =
            '<div class="beatmap-dock-header">' +
            '<div style="display:flex; align-items:center; gap:8px;">' +
            '<span style="font-weight:600; font-size:12px; color:var(--text-main);">Scene Beat Map</span>' +
            (isGeneratingCurrent
                ? '<span class="status-saved-tag" style="font-size:10.5px; color:var(--text-muted);">' + _beatMapSpinner(true) + ' Generating… <span class="beatmap-btn-elapsed">' + formatElapsed(elapsedSec) + '</span></span>'
                : '<span class="status-saved-tag" style="font-size:10.5px; color:var(--text-muted);"><span class="status-dot stale"></span> Not generated</span>') +
            '</div>' +
            emptyToggleBtn +
            '</div>';

        var progressPanelHtml = isGeneratingCurrent
            ? '<div class="beatmap-progress-panel" id="beatmapProgressPanel">' +
              '<div class="beatmap-progress-bar-wrap">' +
              '<div class="beatmap-progress-bar-fill" style="width:' + stageInfo.percent + '%;"></div>' +
              '</div>' +
              '<div class="beatmap-progress-label">' +
              '<span class="beatmap-progress-stage">' + escHtml(stageInfo.stage) + '</span>' +
              '<span class="beatmap-progress-time">' + formatElapsed(elapsedSec) + '</span>' +
              '</div>' +
              '<div class="beatmap-progress-subtext">' +
              _beatMapSpinner(true) + ' ' + escHtml(stageInfo.subtext) +
              '</div>' +
              '</div>'
            : '';

        var emptyHeroHtml =
            '<div class="beatmap-empty-state">' +
            '<div class="beatmap-empty-hero' + (isGeneratingCurrent ? ' is-generating' : '') + '">' +
            '<svg class="beatmap-empty-wave" viewBox="0 0 280 40">' +
            '<line x1="10" y1="34" x2="270" y2="34" stroke="var(--border)" stroke-width="1" stroke-dasharray="3 3"/>' +
            '<path d="M 20 28 Q 70 24 120 16 T 190 8 T 260 22" fill="none" stroke="var(--primary, #dd635f)" stroke-width="1.8" stroke-linecap="round" opacity="0.85"/>' +
            '<circle cx="20" cy="28" r="3" fill="var(--surface-card)" stroke="var(--border)" stroke-width="1.5"/>' +
            '<circle cx="70" cy="24" r="3" fill="var(--surface-card)" stroke="var(--border)" stroke-width="1.5"/>' +
            '<circle cx="120" cy="16" r="3.5" fill="var(--surface-card)" stroke="var(--border)" stroke-width="1.5"/>' +
            '<circle cx="190" cy="8" r="4.5" fill="var(--primary, #dd635f)"/>' +
            '<circle cx="260" cy="22" r="3" fill="var(--surface-card)" stroke="var(--border)" stroke-width="1.5"/>' +
            '</svg>' +
            '<div class="beatmap-empty-title">Visual Beat Progression</div>' +
            '<div class="beatmap-empty-desc">' +
            'Map narrative trajectory, dramatic tension, and sequential dialogue and moments across this scene without reading the entire text.' +
            '</div>' +
            progressPanelHtml +
            (isGeneratingCurrent ? '' : '<div class="beatmap-empty-ghosts">' +
            '<div class="beatmap-ghost-row"><span>BEAT 1 &bull; Opening</span><span>Tension 25%</span></div>' +
            '<div class="beatmap-ghost-row"><span>BEAT 2 &bull; Complication</span><span>Tension 60%</span></div>' +
            '<div class="beatmap-ghost-row"><span>BEAT 3 &bull; Turning point</span><span style="color:var(--primary, #dd635f); font-weight:700;">Tension 95%</span></div>' +
            '</div>') +
            '<div class="beatmap-action-group">' +
            '<select id="paneAgentSelect" class="beatmap-agent-picker"' + beatMapDisabledAttr(isGeneratingCurrent) + '>' +
            beatMapAgentOptionsHtml() +
            '</select>' +
            '<button type="button" class="beatmap-generate-btn' + (isGeneratingCurrent ? ' is-generating pv-btn-progress' : '') + '" id="paneGenerateBtn"' + (isGeneratingCurrent ? ' aria-busy="true"' : '') + beatMapDisabledAttr(isGeneratingCurrent) + '>' +
            (isGeneratingCurrent
                // The progress panel above shows the elapsed time.
                ? _beatMapSpinner(false) + ' Generating…'
                : '↻ Generate Beat Map') +
            '</button>' +
            '</div>' +
            (beatMapNoAgent() && !isGeneratingCurrent
                ? '<div class="beatmap-empty-footnote beatmap-no-agent" role="note">' + escHtml(beatMapNoAgentText()) + '</div>'
                : '<div class="beatmap-empty-footnote">Generated on demand &bull; Stored locally with revision hash</div>') +
            '</div>' +
            '</div>';

        // Links to other scenes don't need a map of this one.
        pane.innerHTML = emptyHeaderHtml + emptyHeroHtml + (isGeneratingCurrent ? '' : '<div class="setup-links-scene" style="padding:0 14px 14px"></div>');
        if (typeof mountSceneSetupLinks === 'function') mountSceneSetupLinks(pane, _beatMapCurrentScene);

        var emptyToggle = pane.querySelector('#emptyPaneToggleStripBtn');
        if (emptyToggle) emptyToggle.onclick = function () { toggleHorizontalStrip(); };
        var emptySettings = pane.querySelector('#emptyPaneSettingsBtn');
        if (emptySettings) emptySettings.onclick = function () { if (typeof openBeatMapSettings === 'function') openBeatMapSettings(); };

        var genBtn = pane.querySelector('#paneGenerateBtn');
        var agentSel = pane.querySelector('#paneAgentSelect');
        // Keep the pick at once, so a redraw before Generate doesn't reset it.
        if (agentSel) agentSel.onchange = function () {
            _beatMapAgent = agentSel.value;
            try { localStorage.setItem('proseview_beatmap_agent', _beatMapAgent); } catch (e) { }
        };
        if (genBtn) genBtn.onclick = function () {
            if (agentSel) {
                _beatMapAgent = agentSel.value;
                try { localStorage.setItem('proseview_beatmap_agent', _beatMapAgent); } catch (e) { }
            }
            updateSceneBeatMap();
        };
        return;
    }

    var beats = _beatMapData.beats;
    var activeBeat = getActiveBeat();
    var statusDotCls = 'status-dot' + (_beatMapStale ? ' stale' : '');
    var statusLabel = _beatMapStale ? 'Outdated • Scene edited' : 'Saved';

    // 1. Pane Header
    var isStripOn = isHorizontalStripVisible();
    var stripToggleBtn =
        '<div style="display:inline-flex; align-items:center; gap:6px;">' +
        '<button type="button" class="beatmap-toggle-strip-btn' + (isStripOn ? ' active' : '') + '" id="paneToggleStripBtn" title="Toggle horizontal timeline strip at top of scene">' +
        '<span>⬌</span> Top Strip' +
        '</button>' +
'<button type="button" class="beatmap-toggle-strip-btn' + (beatMapIsPinned() ? ' active' : '') + '" data-beatmap-pin aria-pressed="' + (beatMapIsPinned() ? 'true' : 'false') + '" title="' + beatMapPinTitle() + '">' + (beatMapIsPinned() ? 'Unpin' : 'Pin') + '</button>' +
        '<button type="button" class="beatmap-toggle-strip-btn" id="paneSettingsBtn" title="Beat Map settings">' +
        '⚙ Settings' +
        '</button>' +
        '</div>';

    var headerHtml =
        '<div class="beatmap-dock-header">' +
        '<div style="display:flex; align-items:center; gap:8px;">' +
        '<span style="font-weight:600; font-size:12px; color:var(--text-main);">Scene Beat Map</span>' +
        (isGeneratingCurrent
            ? '<span class="status-saved-tag" style="font-size:10.5px; color:var(--text-muted);">' + _beatMapSpinner(true) + ' Updating… <span class="beatmap-btn-elapsed">' + formatElapsed(elapsedSec) + '</span></span>'
            : '<span class="status-saved-tag" style="font-size:10.5px; color:var(--text-muted);"><span class="' + statusDotCls + '"></span> ' + statusLabel + beatMapAgeHtml() + '</span>') +
        '</div>' +
        stripToggleBtn +
        '</div>';

    // 2. Control Toolbar
    var paneView = beatMapPaneView();
    var toolbarHtml =
        '<div style="padding:6px 14px; border-bottom:1px solid var(--border); background:var(--bg-app); display:flex; justify-content:space-between; align-items:center;">' +
        '<div style="display:inline-flex; align-items:center; gap:4px; font-size:11px;">' +
        '<span style="color:var(--text-muted);">Agent:</span>' +
        '<select id="paneActiveAgent" class="beat-agent-select" style="background:var(--surface-field); border:1px solid var(--border); border-radius:3px; padding:2px 4px;"' + beatMapDisabledAttr(isGeneratingCurrent) + '>' +
        beatMapAgentOptionsHtml() +
        '</select>' +
        '</div>' +
        '<div style="display:inline-flex; align-items:center; gap:6px;">' +
        '<button type="button" class="strip-btn' + (isGeneratingCurrent ? ' is-generating pv-btn-progress' : '') + '" id="paneUpdateBtn"' + (isGeneratingCurrent ? ' aria-busy="true"' : '') + beatMapDisabledAttr(isGeneratingCurrent) + '>' +
        (isGeneratingCurrent
            ? _beatMapSpinner(false) + ' Updating… <span class="beatmap-btn-elapsed">' + formatElapsed(elapsedSec) + '</span>'
            : '↻ Update') +
        '</button>' +
        (!isGeneratingCurrent ? '<div id="paneDeleteContainer" style="display:inline-flex; align-items:center;"></div>' : '') +
        '</div>' +
        '</div>' +
        (isGeneratingCurrent
            ? '<div class="beatmap-inline-progress-wrap" style="padding:6px 14px; background:color-mix(in srgb, var(--surface-card) 60%, var(--bg-app, #18191c)); border-bottom:1px solid var(--border);">' +
              '<div class="beatmap-progress-bar-wrap" style="height:3px; margin-bottom:5px;">' +
              '<div class="beatmap-progress-bar-fill" style="width:' + stageInfo.percent + '%;"></div>' +
              '</div>' +
              '<div class="beatmap-progress-label" style="font-size:10.5px;">' +
              '<span class="beatmap-progress-stage" style="color:var(--text-main); font-weight:500;">' + _beatMapSpinner(true) + ' ' + escHtml(stageInfo.stage) + '</span>' +
              '<span class="beatmap-progress-time" style="font-family:var(--font-mono, monospace); color:var(--text-muted);">' + formatElapsed(elapsedSec) + '</span>' +
              '</div>' +
              '</div>'
            : '');

    // 3. Tension Curve
    var peakBeat = beats.length ? beats.reduce(function (max, b) {
        return (b.estimated_tension || 0) > (max.estimated_tension || 0) ? b : max;
    }, beats[0]) : null;
    var peakBeatOrder = peakBeat ? (parseInt(peakBeat.order, 10) || 1) : 1;
    var peakCaption = peakBeat ? ('Peak: Beat ' + peakBeatOrder) : 'Dramatic Tension';
    var tensionHtml =
        '<div class="tension-curve-row" style="padding:8px 14px 4px; border-bottom:1px solid var(--border);">' +
        '<div class="tension-curve-header">' +
        renderTensionInfoTooltip() +
        '<span class="tension-peak-caption">' + escHtml(peakCaption) + '</span>' +
        '</div>' +
        renderTensionCurveSvg(beats, activeBeat ? activeBeat.order : 1) +
        renderPacingBarHtml(beats, activeBeat ? activeBeat.order : 1) +
        '<div class="tension-dot-tooltip" role="tooltip" aria-hidden="true"></div>' +
        '</div>';

    // 4. Beat Groups & Moments Walkthrough
    var prevScrollDiv = pane.querySelector('#beatmapDockScroll');
    var savedScroll = prevScrollDiv && prevScrollDiv.dataset.view === beatMapPaneView() ? prevScrollDiv.scrollTop : 0;
    // On a wide pane the Beats view scrolls its two columns separately.
    var prevSplit = pane.querySelector('.beatmap-split-diagram');
    var savedSplitDiagram = prevSplit ? prevSplit.scrollTop : 0;
    var prevSplitList = pane.querySelector('.beatmap-split-list');
    var savedSplitList = prevSplitList ? prevSplitList.scrollTop : 0;

    var groupsHtml = beats.map(function (b) {
        var bOrder = parseInt(b.order, 10) || 1;
        var isSelected = (activeBeat && bOrder === (parseInt(activeBeat.order, 10) || 1));
        var isCollapsed = !!_beatMapCollapsedBeats[bOrder];
        var cls = 'sidebar-beat-group' + (isSelected ? ' selected' : '');
        var collapseIcon = (isSelected && !isCollapsed) ? '&#9662;' : '&#9656;';
        var collapseTitle = (isSelected && !isCollapsed) ? 'Collapse moments' : 'Expand moments';
        var collapseBtn = '<button type="button" class="beat-collapse-btn" data-beat-order="' + escHtml(String(bOrder)) + '" title="' + collapseTitle + '" aria-label="' + collapseTitle + '">' + collapseIcon + '</button>';

        var momentsHtml = '';
        if (isSelected && !isCollapsed) {
            var items = (b.moments || []).map(function (m) {
                var mOrder = parseInt(m.order, 10) || 1;
                var isActive = (mOrder === _beatMapSelectedMoment);
                var mCls = 'sidebar-moment-card' + (isActive ? ' active-sidebar-moment' : '');
                return '<div class="' + mCls + '" data-moment-order="' + escHtml(String(mOrder)) + '"' + (!isMomentAnchorValid(m) ? ' data-unverified="true"' : '') + '>' +
                    beatMapMomentCardInner(m) + '</div>';
            }).join('');

            momentsHtml = '<div class="sidebar-moments-list">' + items + '</div>';
        }

        return '<div class="' + cls + '">' +
            '<div class="sidebar-beat-header" data-beat-order="' + escHtml(String(bOrder)) + '">' +
            beatMapBeatHeaderInner(b, collapseBtn) +
            '</div>' +
            momentsHtml +
            '</div>';
    }).join('');

    pane.innerHTML =
        headerHtml +
        toolbarHtml +
        tensionHtml +
        renderBeatMapViewTabsHtml(paneView) +
        '<div id="beatmapDockScroll" class="beatmap-list-scroll" data-view="' + paneView + '">' +
        (paneView === 'payoffs' ? renderBeatMapPayoffsHtml()
            : paneView === 'diagram' ? renderBeatMapDiagramShellHtml()
            // Wide panes show the diagram beside the list; narrow ones hide it.
            : '<div class="beatmap-split-diagram">' + renderBeatMapDiagramShellHtml() + '</div>' +
              '<div class="beatmap-split-list">' + groupsHtml + '</div>') +
        '</div>';

    var newScrollDiv = pane.querySelector('#beatmapDockScroll');
    if (newScrollDiv) {
        newScrollDiv.scrollTop = savedScroll;
    }
    var newSplit = pane.querySelector('.beatmap-split-diagram');
    if (newSplit) newSplit.scrollTop = savedSplitDiagram;
    var newSplitList = pane.querySelector('.beatmap-split-list');
    if (newSplitList) {
        newSplitList.scrollTop = savedSplitList;
        revealInBeatMapColumn(newSplitList, newSplitList.querySelector('.sidebar-beat-group.selected, .sidebar-beat-group.active'));
    }
    bindBeatMapViews(pane, beats, paneView);
    if (paneView === 'payoffs' && typeof mountSceneSetupLinks === 'function') mountSceneSetupLinks(pane, _beatMapCurrentScene);
    // A kept diagram is back at full height now, so the saved scroll
    // positions hold; the side column scrolls only when the selected beat is
    // out of sight.
    if (newScrollDiv) newScrollDiv.scrollTop = savedScroll;
    if (newSplit) {
        newSplit.scrollTop = savedSplitDiagram;
        revealInBeatMapColumn(newSplit, newSplit.querySelector('g.node.is-selected-beat'));
    }

    // Attach listeners
    var toggleStrip = pane.querySelector('#paneToggleStripBtn');
    if (toggleStrip) toggleStrip.onclick = function () { toggleHorizontalStrip(); };
    var paneSettings = pane.querySelector('#paneSettingsBtn');
    if (paneSettings) paneSettings.onclick = function () { if (typeof openBeatMapSettings === 'function') openBeatMapSettings(); };

    var updateBtn = pane.querySelector('#paneUpdateBtn');
    var activeAgentSel = pane.querySelector('#paneActiveAgent');
    if (activeAgentSel) activeAgentSel.onchange = function () {
        _beatMapAgent = activeAgentSel.value;
        try { localStorage.setItem('proseview_beatmap_agent', _beatMapAgent); } catch (e) { }
    };
    if (updateBtn) updateBtn.onclick = function () {
        if (activeAgentSel) {
            _beatMapAgent = activeAgentSel.value;
            try { localStorage.setItem('proseview_beatmap_agent', _beatMapAgent); } catch (e) { }
        }
        updateSceneBeatMap();
    };

    bindDeleteHandler(pane.querySelector('#paneDeleteContainer'), _beatMapCurrentScene);

    pane.querySelectorAll('.curve-node').forEach(function (node) {
        node.onclick = function () {
            var order = parseInt(node.dataset.beatOrder, 10);
            selectBeat(order, false);
        };
    });

    pane.querySelectorAll('.pacing-segment').forEach(function (seg) {
        seg.onclick = function () {
            var order = parseInt(seg.dataset.beatOrder, 10);
            selectBeat(order, false);
        };
    });

    pane.querySelectorAll('.beat-collapse-btn:not([data-side])').forEach(function (btn) {
        btn.onclick = function (e) {
            e.stopPropagation();
            var order = parseInt(btn.dataset.beatOrder, 10);
            if (_beatMapSelectedBeat !== order) {
                _beatMapSelectedBeat = order;
                _beatMapCollapsedBeats[order] = false;
            } else {
                _beatMapCollapsedBeats[order] = !_beatMapCollapsedBeats[order];
            }
            renderSceneBeatMapPane();
        };
    });

    pane.querySelectorAll('.sidebar-beat-header:not([data-side])').forEach(function (hdr) {
        hdr.onclick = function (e) {
            if (e && e.target && e.target.closest && e.target.closest('.beat-collapse-btn')) return;
            var order = parseInt(hdr.dataset.beatOrder, 10);
            if (_beatMapSelectedBeat === order && !_beatMapCollapsedBeats[order]) {
                _beatMapCollapsedBeats[order] = true;
                renderSceneBeatMapPane();
            } else {
                selectBeat(order, false);
            }
        };
    });

    pane.querySelectorAll('.sidebar-moment-card:not([data-side])').forEach(function (card) {
        card.onclick = function () {
            var order = parseInt(card.dataset.momentOrder, 10);
            selectMoment(order);
        };
    });

    bindDotTooltips(pane);
}

function updateBeatMapState(data) {
    if (!data) return;
    var bm = data.beatmap || data;
    if (bm && bm.beats) {
        clearGenerationTimers();
        _beatMapGenerateStatus = null;
        _beatMapGenerateStartedAt = 0;
        _beatMapUpdatingScene = null;
        _beatMapIsUpdating = false;
        // Drop updates if they target another scene than the one currently open
        if (bm.scene_path && _beatMapCurrentScene && bm.scene_path !== _beatMapCurrentScene) {
            return;
        }
        _beatMapData = bm;
        _beatMapStale = !!data.stale;
        syncStaleIndicator();
        renderCurrentPlacement();
    }
}

// Expose functions globally for Proseview integration
window.loadSceneBeatMap = loadSceneBeatMap;
window.updateBeatMapState = updateBeatMapState;
window.renderSceneBeatMapPane = renderSceneBeatMapPane;
window.beatMapIsPinned = beatMapIsPinned;
window.beatMapPinVisible = beatMapPinVisible;
window.beatMapPinActive = beatMapPinActive;
window.placeBeatMapPane = placeBeatMapPane;
window.setBeatMapPinned = setBeatMapPinned;
window.renderHorizontalStrip = renderHorizontalStrip;
window.showHorizontalStrip = showHorizontalStrip;
window.hideHorizontalStrip = hideHorizontalStrip;
window.toggleHorizontalStrip = toggleHorizontalStrip;
window.switchBeatMapPlacement = switchBeatMapPlacement;
window.toggleBeatMapPlacement = toggleBeatMapPlacement;
window.selectBeat = selectBeat;
window.selectMoment = selectMoment;
window.jumpToActiveMoment = jumpToActiveMoment;
window.deleteSceneBeatMap = deleteSceneBeatMap;
window.getBeatMapData = function () { return _beatMapData; };
// The scene text's hash when its map was last loaded, so a chat card
// proposing a whole new map can be checked against the text it was
// written for.
window.getBeatMapSceneRevision = function (path) {
    return _beatMapSceneRevision && _beatMapSceneRevision.path === path ? _beatMapSceneRevision.hash : '';
};

window.addEventListener('beatmap-deleted', function (evt) {
    if (!evt || !evt.detail) return;
    var target = evt.detail.scene_path;
    if (target && target === _beatMapCurrentScene) {
        clearGenerationTimers();
        _beatMapData = null;
        _beatMapStale = false;
        _beatMapUpdatingScene = null;
        _beatMapIsUpdating = false;
        syncStaleIndicator();
        renderCurrentPlacement();
    }
});

window.addEventListener('beatmap-generating', function (evt) {
    if (!evt || !evt.detail) return;
    var target = evt.detail.scene_path;
    if (!target) return;
    var isCurrent = (_beatMapCurrentScene && target === _beatMapCurrentScene);
    _beatMapUpdatingScene = target;
    _beatMapIsUpdating = isCurrent;
    _beatMapGenerateStartedAt = Date.now();
    _beatMapGenerateStatus = null;
    if (evt.detail.agent) {
        _beatMapAgent = evt.detail.agent;
    }
    startGenerationTimers(target);
    if (isCurrent) {
        renderCurrentPlacement();
    }
});

window.addEventListener('beatmap-generation-failed', function (evt) {
    if (!evt || !evt.detail) return;
    if (!_beatMapUpdatingScene || evt.detail.scene_path === _beatMapUpdatingScene) {
        clearGenerationTimers();
        _beatMapGenerateStatus = null;
        _beatMapGenerateStartedAt = 0;
        _beatMapUpdatingScene = null;
        _beatMapIsUpdating = false;
        renderCurrentPlacement();
    }
});

window.addEventListener('beatmap-updated', function (evt) {
    if (evt && evt.detail) {
        updateBeatMapState(evt.detail);
    }
});

// When the map was last made or changed, as a quiet "· 12 min ago" with the
// full date, time and agent on hover. generated_at is reset by every update
// and applied chat patch.
function beatMapAgeHtml() {
    var at = _beatMapData && _beatMapData.generated_at ? new Date(_beatMapData.generated_at) : null;
    if (!at || isNaN(at)) return '';
    var mins = Math.floor((Date.now() - at.getTime()) / 60000);
    var now = new Date();
    var rel;
    if (mins < 1) rel = 'just now';
    else if (mins < 60) rel = mins + ' min ago';
    else if (mins < 24 * 60 && at.getDate() === now.getDate()) rel = at.toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' });
    else if (now.getTime() - at.getTime() < 7 * 86400000) rel = at.toLocaleDateString([], { weekday: 'short' }) + ' ' + at.toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' });
    else rel = at.toLocaleDateString([], { month: 'short', day: 'numeric', year: at.getFullYear() === now.getFullYear() ? undefined : 'numeric' });
    var full = at.toLocaleString([], { dateStyle: 'medium', timeStyle: 'short' });
    var agent = _beatMapData.agent_used ? ' by ' + String(_beatMapData.agent_used).replace(/^./, function (c) { return c.toUpperCase(); }) : '';
    return ' <time class="beatmap-age" datetime="' + escHtml(at.toISOString()) + '" title="' + escHtml('Map last made or updated ' + full + agent) + '">· ' + escHtml(rel) + '</time>';
}

// Keeps "· 12 min ago" current while the pane stays open.
setInterval(function () {
    var html = null;
    document.querySelectorAll('.beatmap-age').forEach(function (el) {
        if (html === null) html = beatMapAgeHtml();
        var tmp = document.createElement('span');
        tmp.innerHTML = html;
        var fresh = tmp.querySelector('.beatmap-age');
        if (fresh) el.textContent = fresh.textContent;
    });
}, 60000);

// Removes the beat band and moment highlight from the prose.
function clearBeatProseHighlight() {
    var had = false;
    document.querySelectorAll('.para-beat-active, .para-beat-range').forEach(function (el) {
        had = true;
        el.classList.remove('para-beat-active', 'para-beat-range', 'para-beat-range-first', 'para-beat-range-last');
        el.style.removeProperty('--beat-color');
        el.style.removeProperty('--moment-color');
    });
    document.querySelectorAll('.moment-active-highlight').forEach(function (el) {
        had = true;
        var parent = el.parentNode;
        if (parent) {
            parent.replaceChild(document.createTextNode(el.textContent), el);
            parent.normalize();
        }
    });
    return had;
}

// Escape clears the beat highlight in the prose, once anything that Escape
// closes first (menus, popovers, the scene's other modes) has had its turn.
document.addEventListener('keydown', function (e) {
    if (e.key !== 'Escape' || e.defaultPrevented || document.documentElement.dataset.view !== 'scene') return;
    if (typeof sceneToolbarMenuIsOpen === 'function' && sceneToolbarMenuIsOpen()) return;
    if (!document.querySelector('.para-beat-active, .moment-active-highlight')) return;
    clearBeatProseHighlight();
    e.preventDefault();
});

// Close moments view and return to all beats on Escape key
document.addEventListener('keydown', function (e) {
    if (e.key === 'Escape' && _beatMapIsZoomed) {
        e.preventDefault();
        e.stopPropagation();
        _beatMapIsZoomed = false;
        renderHorizontalStrip();
    }
}, true);

// Auto-load on initial boot / refresh if a scene is open in modal or URL hash
function initOnBoot() {
    if (window._beatMapLoadedOnDemand) return;
    var currentPath = null;
    if (typeof paths !== 'undefined' && typeof curIdx !== 'undefined' && curIdx >= 0 && paths[curIdx]) {
        currentPath = paths[curIdx];
    } else if (window.location.hash) {
        var match = window.location.hash.match(/^#\/scene\/(.+)$/);
        if (match) {
            try { currentPath = decodeURIComponent(match[1]); } catch (e) { currentPath = match[1]; }
        }
    }
    if (currentPath) {
        loadSceneBeatMap(currentPath);
    }
}

window.addEventListener('hashchange', function () {
    setTimeout(_beatMapSyncFloatingPill, 50);
});

if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', initOnBoot);
} else {
    setTimeout(initOnBoot, 50);
}
}) ();
