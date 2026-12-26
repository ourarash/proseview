        // ── Analysis tab ────────────────────────────────────────────────────
        //
        // The lexical and style passes cost roughly 60% of a dashboard build
        // and nothing on the Overview tab reads them, so the server no longer
        // runs them on every rebuild. This tab fetches them from
        // /analysis.json the first time it is opened, and again after a
        // content reload has invalidated the server's cache.

        let _analysisLoaded = false;
        let _analysisLoading = false;

        function markAnalysisStale() {
            _analysisLoaded = false;
            if (currentTab === 'analysis') buildAnalysisTab();
        }

        // While the tab loads it shows its own shape: a findings card, the
        // two word variety cards side by side and a wide card, in the same
        // shimmer the Reading Room uses.
        function _analysisSkeleton() {
            const el = function(tag, cls) {
                const node = document.createElement(tag);
                if (cls) node.className = cls;
                return node;
            };
            const lines = function(card, widths) {
                widths.forEach(function(w) { card.appendChild(el('span', 'rr-sk-line' + (w ? ' ' + w : ''))); });
            };
            const wrap = el('div', 'analysis-sk');
            wrap.setAttribute('aria-hidden', 'true');
            const findings = el('div', 'card analysis-sk-card');
            lines(findings, ['is-wide', '', 'is-short', '']);
            const row = el('div', 'stats-layout analysis-sk-row');
            const left = el('div', 'card analysis-sk-card');
            lines(left, ['is-wide', '', 'is-short']);
            left.appendChild(el('span', 'analysis-sk-bar'));
            lines(left, ['', 'is-short']);
            left.appendChild(el('span', 'analysis-sk-bar'));
            const gap = el('div');
            const right = el('div', 'card analysis-sk-card');
            lines(right, ['is-wide', 'is-short']);
            right.appendChild(el('span', 'analysis-sk-chart'));
            row.append(left, gap, right);
            const wide = el('div', 'card analysis-sk-card');
            lines(wide, ['is-wide', 'is-short']);
            wide.appendChild(el('span', 'analysis-sk-chart is-low'));
            wrap.append(findings, row, wide);
            return wrap;
        }

        function setAnalysisStatus(text, loading) {
            const el = document.getElementById('analysisStatus');
            if (!el) return;
            el.replaceChildren();
            el.classList.toggle('is-loading', !!loading);
            if (!text) {
                el.hidden = true;
                return;
            }
            if (loading) {
                const label = document.createElement('span');
                label.className = 'sr-only';
                label.textContent = text;
                el.append(label, _analysisSkeleton());
            } else {
                el.textContent = text;
            }
            el.hidden = false;
        }

        function _fetchAnalysisPart(part, signal) {
            return fetch('/analysis.json?part=' + part, { headers: pvHeaders(), signal: signal })
                .then(function(r) {
                    if (!r.ok) throw new Error('analysis failed (' + r.status + ')');
                    return r.json();
                });
        }

        function _setRevisionLoading(loading) {
            const sk = document.getElementById('revisionHeatmapLoading');
            const body = document.getElementById('revisionHeatmapBody');
            const empty = document.getElementById('revisionHeatmapEmpty');
            if (sk) sk.hidden = !loading;
            if (loading) {
                if (body) body.hidden = true;
                if (empty) empty.hidden = true;
            }
        }

        // The word variety, findings and table come first; "Where you've
        // revised the most" reads git history and fills in when it arrives.
        function buildAnalysisTab() {
            if (_analysisLoaded || _analysisLoading) return;
            _analysisLoading = true;
            setAnalysisStatus('Analysing the manuscript\u2026', true);

            // Without a deadline a stalled request leaves the tab saying
            // "Analysing…" forever, which is indistinguishable from working.
            const controller = new AbortController();
            const deadline = setTimeout(function() { controller.abort(); }, 30000);
            let coreShown = false;
            let pendingRevisions = null;

            const revisions = _fetchAnalysisPart('revisions', controller.signal)
                .then(function(data) {
                    if (coreShown) renderRevisionHeatmap(data.revisionHeatmap || null);
                    else pendingRevisions = data;
                })
                .catch(function(err) {
                    if (!coreShown) { pendingRevisions = { revisionHeatmap: null }; return; }
                    _setRevisionLoading(false);
                    renderRevisionHeatmap(null);
                    const empty = document.getElementById('revisionHeatmapEmpty');
                    if (empty && err.name !== 'AbortError') empty.textContent = 'Could not read the revision history: ' + err.message;
                })
                .finally(function() { _setRevisionLoading(false); });

            const core = _fetchAnalysisPart('core', controller.signal)
                .then(function(data) {
                    // Unhide first: makeChart sizes each canvas from its
                    // parent's offsetWidth, which is 0 while the panel is
                    // hidden and silently falls back to a 400px default.
                    const content = document.getElementById('analysisContent');
                    if (content) content.hidden = false;
                    setAnalysisStatus('');
                    coreShown = true;
                    if (pendingRevisions) data.revisionHeatmap = pendingRevisions.revisionHeatmap || null;
                    else if (!('revisionHeatmap' in data)) _setRevisionLoading(true);
                    renderAnalysis(data);
                    _analysisLoaded = true;
                })
                .catch(function(err) {
                    setAnalysisStatus(err.name === 'AbortError'
                        ? 'The analysis timed out. Reload to try again.'
                        : 'Could not analyse the manuscript: ' + err.message);
                });

            Promise.allSettled([core, revisions]).then(function() {
                clearTimeout(deadline);
                _analysisLoading = false;
            });
        }

        function renderAnalysis(data) {
            const body = document.getElementById('analysisTableBody');
            if (body) body.innerHTML = data.tableBody || '';
            renderFindings(data.findings || []);
            renderLexicalCard(data.lexical || {});
            if ('revisionHeatmap' in data) {
                _setRevisionLoading(false);
                renderRevisionHeatmap(data.revisionHeatmap || null);
            }

            // Yield to the browser so offsetWidth is updated after unhiding
            requestAnimationFrame(function() {
                buildAnalysisCharts(data);
            });
        }

        function _lexPct(value, min, max) {
            if (!(max > min)) return 0;
            return Math.max(0, Math.min(100, ((value - min) / (max - min)) * 100));
        }

        function _renderVarietyBar(opts) {
            const min = opts.min;
            const max = opts.max;
            const band = opts.band;
            const belowEl = document.getElementById(opts.belowId);
            const zoneEl = document.getElementById(opts.zoneId);
            const richEl = document.getElementById(opts.richId);
            const markerEl = document.getElementById(opts.markerId);
            const medianEl = document.getElementById(opts.medianId);
            const ticksEl = document.getElementById(opts.ticksId);

            if (Array.isArray(band) && band.length === 2) {
                const b0 = _lexPct(band[0], min, max);
                const b1 = _lexPct(band[1], min, max);
                if (belowEl) belowEl.style.width = b0.toFixed(1) + '%';
                if (zoneEl) {
                    zoneEl.style.left = b0.toFixed(1) + '%';
                    zoneEl.style.width = Math.max(0, b1 - b0).toFixed(1) + '%';
                }
                if (richEl) {
                    richEl.style.left = b1.toFixed(1) + '%';
                    richEl.style.width = Math.max(0, 100 - b1).toFixed(1) + '%';
                }
            }
            if (markerEl && typeof opts.value === 'number' && Number.isFinite(opts.value)) {
                markerEl.style.left = _lexPct(opts.value, min, max).toFixed(1) + '%';
            } else if (markerEl && opts.fallbackMarkerLeft !== undefined) {
                markerEl.style.left = opts.fallbackMarkerLeft + '%';
            }
            if (medianEl) {
                if (typeof opts.median === 'number' && Number.isFinite(opts.median) && opts.median > 0) {
                    medianEl.hidden = false;
                    medianEl.style.left = _lexPct(opts.median, min, max).toFixed(1) + '%';
                } else {
                    medianEl.hidden = true;
                }
            }
            if (ticksEl) {
                ticksEl.replaceChildren();
                const pts = [{ val: min, cls: 'is-start' }];
                if (Array.isArray(band) && band.length === 2) {
                    pts.push({ val: band[0], cls: 'is-band' });
                    pts.push({ val: band[1], cls: 'is-band' });
                }
                pts.push({ val: max, cls: 'is-end' });
                pts.forEach(function(pt) {
                    const span = document.createElement('span');
                    span.className = 'range-tick ' + pt.cls;
                    span.style.left = _lexPct(pt.val, min, max).toFixed(1) + '%';
                    span.textContent = opts.formatTick(pt.val);
                    ticksEl.appendChild(span);
                });
            }
        }

        function _setVarietyVerdict(elId, value, band) {
            const el = document.getElementById(elId);
            if (!el) return;
            if (typeof value !== 'number' || !Array.isArray(band) || band.length !== 2) {
                el.hidden = true;
                return;
            }
            el.hidden = false;
            if (value < band[0]) {
                el.className = 'variety-verdict is-low';
                el.textContent = 'Below usual';
            } else if (value > band[1]) {
                el.className = 'variety-verdict is-rich';
                el.textContent = 'Richer than usual';
            } else {
                el.className = 'variety-verdict is-usual';
                el.textContent = 'Within usual range';
            }
        }

        function _appendRefPill(parent, prefix, strongText, titleText) {
            const pill = document.createElement('span');
            pill.className = 'health-ref';
            if (titleText) pill.title = titleText;
            pill.append(prefix + ' ');
            const strong = document.createElement('strong');
            strong.textContent = strongText;
            pill.appendChild(strong);
            parent.appendChild(pill);
        }

        function renderLexicalCard(lex) {
            const setText = function(id, value) {
                const el = document.getElementById(id);
                if (el) el.textContent = value || '';
            };
            const mattrVal = typeof lex.mattr === 'number' ? lex.mattr : null;
            const mtldVal = typeof lex.mtld === 'number' ? lex.mtld : null;
            const mattrMedian = typeof lex.mattrMedian === 'number' ? lex.mattrMedian : null;
            const mtldMedian = typeof lex.mtldMedian === 'number' ? lex.mtldMedian : null;
            const mattrBand = Array.isArray(lex.mattrBand) ? lex.mattrBand : [0.66, 0.72];
            const mtldBand = Array.isArray(lex.mtldBand) ? lex.mtldBand : [60, 85];
            const genreLabel = lex.genreLabel || 'your range';

            setText('analysisMattrText', lex.mattrText);
            setText('analysisMtldText', lex.mtldText);
            setText('analysisMattrExplanationText', lex.mattrText);
            setText('analysisMtldExplanationText', lex.mtldText);

            // Header status pill & summary lead
            const pill = document.getElementById('wordVarietyStatusPill');
            const pillText = document.getElementById('wordVarietyStatusText');
            const lead = document.getElementById('wordVarietyLead');
            const sceneCount = Number(lex.sceneCount) || 0;
            const flaggedCount = Number(lex.flaggedCount) || 0;
            if (pill && pillText && sceneCount > 0) {
                pill.hidden = false;
                if (flaggedCount === 0) {
                    pill.className = 'variety-status-pill is-good';
                    pillText.textContent = 'Healthy · 0 of ' + sceneCount + ' flagged';
                    if (lead) lead.textContent = 'All ' + sceneCount + ' measured scenes meet or exceed typical ' + genreLabel + ' variety.';
                } else {
                    pill.className = 'variety-status-pill is-warn';
                    pillText.textContent = flaggedCount + ' of ' + sceneCount + (flaggedCount === 1 ? ' scene repeats' : ' scenes repeat');
                    if (lead) lead.textContent = flaggedCount + (flaggedCount === 1 ? ' scene falls' : ' scenes fall') + ' below the usual ' + genreLabel + ' floor (Settings → Word variety).';
                }
            }

            _setVarietyVerdict('analysisMattrVerdict', mattrVal, mattrBand);
            _setVarietyVerdict('analysisMtldVerdict', mtldVal, mtldBand);

            // Nearby words bar (0.60 .. 0.80, expanding if needed)
            const mattrMin = Math.min(0.60, mattrBand[0] - 0.04, mattrVal !== null ? mattrVal - 0.02 : 0.60);
            const mattrMax = Math.max(0.80, mattrBand[1] + 0.04, mattrVal !== null ? mattrVal + 0.02 : 0.80);
            _renderVarietyBar({
                min: mattrMin,
                max: mattrMax,
                band: mattrBand,
                value: mattrVal,
                median: mattrMedian,
                fallbackMarkerLeft: lex.mattrMarkerLeft,
                belowId: 'analysisMattrZoneBelow',
                zoneId: 'analysisMattrZone',
                richId: 'analysisMattrZoneRich',
                markerId: 'analysisMattrMarker',
                medianId: 'analysisMattrMedianTick',
                ticksId: 'analysisMattrTicks',
                formatTick: function(v) { return Math.round(v * 100) + '%'; },
            });

            // Across a scene bar (40 .. 160, expanding if needed)
            const mtldMin = Math.min(40, Math.floor((mtldBand[0] - 15) / 10) * 10);
            const mtldMax = Math.max(160, Math.ceil(Math.max(mtldBand[1] + 20, mtldVal || 0, mtldMedian || 0) / 10) * 10);
            _renderVarietyBar({
                min: mtldMin,
                max: mtldMax,
                band: mtldBand,
                value: mtldVal,
                median: mtldMedian,
                fallbackMarkerLeft: lex.mtldMarkerLeft,
                belowId: 'analysisMtldZoneBelow',
                zoneId: 'analysisMtldZone',
                richId: 'analysisMtldZoneRich',
                markerId: 'analysisMtldMarker',
                medianId: 'analysisMtldMedianTick',
                ticksId: 'analysisMtldTicks',
                formatTick: function(v) { return String(Math.round(v)); },
            });

            const mattrRefs = document.getElementById('analysisMattrRefs');
            if (mattrRefs) {
                mattrRefs.replaceChildren();
                if (lex.mattrMedianText) {
                    _appendRefPill(mattrRefs, 'Median scene:', lex.mattrMedianText, 'The middle nearby-variety score of your scenes.');
                }
                _appendRefPill(
                    mattrRefs,
                    'Usual for ' + genreLabel + ':',
                    Math.round(mattrBand[0] * 100) + '–' + Math.round(mattrBand[1] * 100) + '%',
                    'Typical 100-word variety range in Settings → Word variety.'
                );
            }

            renderMtldReferences(lex);
            renderLowestVarietyScenes(lex);
        }

        function renderLowestVarietyScenes(lex) {
            const box = document.getElementById('analysisLowestBox');
            const list = document.getElementById('analysisLowestList');
            const heading = document.getElementById('analysisLowestHeading');
            if (!box || !list) return;
            const rows = Array.isArray(lex.lowestScenes) ? lex.lowestScenes : [];
            if (!rows.length) {
                box.hidden = true;
                return;
            }
            box.hidden = false;
            if (heading) {
                heading.textContent = (Number(lex.flaggedCount) || 0) > 0
                    ? 'Flagged / lowest variety scenes'
                    : 'Lowest variety scenes (all healthy)';
            }
            const mattrFloor = Array.isArray(lex.mattrBand) ? lex.mattrBand[0] : 0.66;
            const mtldFloor = Array.isArray(lex.mtldBand) ? lex.mtldBand[0] : 60;
            list.replaceChildren();
            rows.forEach(function(sc) {
                const btn = document.createElement('button');
                btn.type = 'button';
                btn.className = 'variety-low-btn';
                btn.title = 'Open ' + sc.path;
                btn.addEventListener('click', function() { openSceneModal(sc.path); });

                const left = document.createElement('div');
                left.style.minWidth = '0';
                const name = document.createElement('div');
                name.className = 'variety-low-name';
                name.textContent = sc.title || sc.path;
                const meta = document.createElement('div');
                meta.className = 'variety-low-meta';
                meta.textContent = sc.path + (sc.rep ? ' · repeats “' + sc.rep + '”' : '');
                left.append(name, meta);

                const scores = document.createElement('div');
                scores.className = 'variety-low-scores';
                const pMattr = document.createElement('span');
                pMattr.className = 'variety-mini-pill' + (sc.mattr < mattrFloor ? ' is-below' : '');
                pMattr.textContent = (sc.mattr * 100).toFixed(1) + '%';
                const pMtld = document.createElement('span');
                pMtld.className = 'variety-mini-pill' + (sc.mtld < mtldFloor ? ' is-below' : '');
                pMtld.textContent = Math.round(sc.mtld) + '\u00a0words';
                scores.append(pMattr, pMtld);

                btn.append(left, scores);
                list.appendChild(btn);
            });
        }

        // Two reference points, and they answer different questions. The book's
        // own median says which scenes are unlike the rest of this book -- the
        // question a writer revising actually has. The genre range says whether
        // the book sits anywhere normal at all.
        //
        // The wording is deliberate: "typical range" and not "benchmark". The
        // 0.72 factor threshold behind MTLD has a citation (McCarthy & Jarvis,
        // 2010); these genre ranges are consensus figures, not something
        // measured here, and the label should not claim otherwise.
        function renderMtldReferences(lex) {
            const el = document.getElementById('analysisMtldRefs');
            if (!el) return;
            el.replaceChildren();
            if (!lex.mtldMedian) return;
            const band = Array.isArray(lex.mtldBand) ? lex.mtldBand : null;
            const formattedMedian = typeof lex.mtldMedian === 'number' ? Math.round(lex.mtldMedian) + ' words' : lex.mtldMedian;
            _appendRefPill(el, 'Your typical scene:', formattedMedian, 'The middle score of your scenes: half are above it, half below.');
            if (!band) return;
            _appendRefPill(
                el,
                'Usual for ' + (lex.genreLabel || 'your range') + ':',
                band[0] + '–' + band[1] + ' words',
                'A typical range for published books in this genre. Below it is the concern; above it is fine. Change the genre in Settings.'
            );
        }

        // The tab opens with what stands out, in sentences, each naming its
        // scenes and offering the table filtered to them.
        function renderFindings(findings) {
            const list = document.getElementById('analysisFindings');
            if (!list) return;
            list.replaceChildren();
            findings.forEach(function(finding) {
                const item = document.createElement('li');
                item.className = 'finding';
                item.dataset.tone = finding.tone || 'note';
                const dot = document.createElement('span');
                dot.className = 'finding-dot';
                dot.setAttribute('aria-hidden', 'true');
                item.appendChild(dot);
                const body = document.createElement('div');
                body.className = 'finding-body';
                const head = document.createElement('div');
                head.className = 'finding-head';
                const text = document.createElement('p');
                text.className = 'finding-text';
                text.textContent = finding.text;
                if (finding.tip) {
                    const tip = document.createElement('span');
                    tip.className = 'info-tip';
                    tip.tabIndex = 0;
                    tip.setAttribute('role', 'img');
                    tip.setAttribute('aria-label', typeof tipPlain === 'function' ? tipPlain(finding.tip) : finding.tip);
                    tip.dataset.tip = finding.tip;
                    tip.textContent = 'i';
                    text.appendChild(tip);
                }
                head.appendChild(text);
                if (finding.filter) {
                    const show = document.createElement('button');
                    show.type = 'button';
                    show.className = 'finding-show variety-text-link';
                    show.textContent = 'Show in the table \u2192';
                    show.addEventListener('click', function() { showAnalysisRows(finding.filter); });
                    head.appendChild(show);
                }
                body.appendChild(head);
                const scenes = finding.scenes || [];
                if (scenes.length) {
                    const row = document.createElement('div');
                    row.className = 'finding-scenes';
                    scenes.forEach(function(scene) {
                        const link = document.createElement('button');
                        link.type = 'button';
                        link.className = 'finding-scene';
                        link.textContent = scene.title;
                        link.title = 'Open ' + scene.path;
                        link.addEventListener('click', function() { openSceneModal(scene.path); });
                        row.appendChild(link);
                    });
                    const more = (finding.total || 0) - scenes.length;
                    if (more > 0) {
                        const extra = document.createElement(finding.filter ? 'button' : 'span');
                        extra.className = 'finding-more';
                        extra.textContent = '+' + more + ' more';
                        if (finding.filter) {
                            extra.type = 'button';
                            extra.title = 'Show all ' + finding.total + ' in the table';
                            extra.addEventListener('click', function() { showAnalysisRows(finding.filter); });
                        }
                        row.appendChild(extra);
                    }
                    body.appendChild(row);
                }
                item.appendChild(body);
                list.appendChild(item);
            });
        }

        function showAnalysisRows(filter) {
            const details = document.getElementById('analysisTableDetails');
            const select = document.getElementById('analysisIssueFilter');
            if (details) details.open = true;
            if (select) select.value = filter;
            applyAnalysisIssueFilter();
            if (details) details.scrollIntoView({ behavior: 'smooth', block: 'start' });
        }

        function applyAnalysisIssueFilter() {
            const mode = (document.getElementById('analysisIssueFilter') || {}).value || 'all';
            document.querySelectorAll('#analysisSceneTable tbody tr.ch-row').forEach(function(row) {
                row.style.display = mode === 'all' ? '' : 'none';
            });
            document.querySelectorAll('#analysisSceneTable tbody tr.scene-row').forEach(function(row) {
                const dlg = parseFloat(row.dataset.dlg || '0');
                const sent = parseFloat(row.dataset.sent || '0');
                const rep = parseFloat(row.dataset.rep || '0');
                let show = true;
                if (mode === 'review') show = row.dataset.review === '1';
                else if (mode === 'repetition') show = rep > 25;
                else if (mode === 'clipped') show = sent < 8;
                else if (mode === 'talky') show = dlg > 45;
                else if (mode === 'dense') show = dlg < 8;
                else if (mode === 'todos') show = parseInt(row.dataset.todos || '0', 10) > 0;
                else if (mode === 'notes') show = parseInt(row.dataset.notes || '0', 10) > 0;
                row.style.display = show ? '' : 'none';
            });
        }

        function sortAnalysisTable(col) {
            sortTableEl(document.getElementById('analysisSceneTable'), col);
        }

        let _revisionHeatmapPayload = null;
        const _revisionHeatmapState = { view: 'scene', metric: 'churn', range: 'all', chapterId: '', selectedPath: '' };

        function setRevisionHeatmapView(view) {
            _revisionHeatmapState.view = view === 'scene' ? 'scene' : 'time';
            renderRevisionHeatmap();
        }

        function setRevisionHeatmapMetric(metric) {
            _revisionHeatmapState.metric = (metric === 'ratio' || metric === 'days') ? metric : 'churn';
            renderRevisionHeatmap();
        }

        function setRevisionHeatmapRange(range) {
            _revisionHeatmapState.range = (range === '7' || range === '30' || range === '90') ? range : 'all';
            renderRevisionHeatmap();
        }

        function clearRevisionHeatmapChapter() {
            _revisionHeatmapState.chapterId = '';
            renderRevisionHeatmap();
        }

        function clearRevisionHeatmapScene() {
            _revisionHeatmapState.selectedPath = '';
            renderRevisionHeatmap();
        }

        function _hmCutoffForRange(todayIso, range) {
            if (!todayIso || range === 'all') return '';
            const n = Number(range);
            if (!Number.isFinite(n) || n <= 0) return '';
            const parts = todayIso.split('-').map(Number);
            if (parts.length !== 3) return '';
            const d = new Date(parts[0], parts[1] - 1, parts[2]);
            d.setDate(d.getDate() - (n - 1));
            const y = d.getFullYear();
            const m = String(d.getMonth() + 1).padStart(2, '0');
            const day = String(d.getDate()).padStart(2, '0');
            return y + '-' + m + '-' + day;
        }

        function _hmToggleScene(path) {
            _revisionHeatmapState.selectedPath = (_revisionHeatmapState.selectedPath === path) ? '' : path;
            renderRevisionHeatmap();
        }

        function _hmColorRgba(rgb, alpha) {
            return 'rgba(' + rgb + ', ' + alpha + ')';
        }

        function _hmFormatInt(n) {
            return Number(n || 0).toLocaleString('en-US');
        }

        function _hmShortDay(iso) {
            if (!iso || typeof iso !== 'string') return '';
            const parts = iso.split('-').map(Number);
            if (parts.length !== 3) return iso;
            return new Date(parts[0], parts[1] - 1, parts[2]).toLocaleDateString('en-US', { month: 'short', day: 'numeric' });
        }

        function _hmSceneStats(sc, range) {
            const pair = sc.ranges && sc.ranges[range];
            if (Array.isArray(pair)) {
                const w = Number(pair[0]) || 0;
                const c = Number(pair[1]) || 0;
                const d = Number(pair[2]) || 0;
                const churn = w + c;
                return {
                    written: w,
                    cut: c,
                    churn: churn,
                    days: d,
                    rework: sc.words > 0 ? churn / sc.words : 0,
                };
            }
            return {
                written: Number(sc.written) || 0,
                cut: Number(sc.cut) || 0,
                churn: Number(sc.churn) || 0,
                days: Number(sc.days) || 0,
                rework: Number(sc.rework) || 0,
            };
        }

        function _hmMetricValue(stats, metric) {
            if (metric === 'ratio') return stats.rework;
            if (metric === 'days') return stats.days;
            return stats.churn;
        }

        function renderRevisionHeatmap(payload) {
            if (payload !== undefined) _revisionHeatmapPayload = payload;
            const data = _revisionHeatmapPayload;
            const emptyEl = document.getElementById('revisionHeatmapEmpty');
            const bodyEl = document.getElementById('revisionHeatmapBody');
            const gridEl = document.getElementById('revisionHeatmapGrid');
            const readoutEl = document.getElementById('revisionHeatmapReadout');
            const rankedEl = document.getElementById('revisionRankedBars');
            const rankedTitleEl = document.getElementById('revisionRankedTitle');
            const clearBtn = document.getElementById('revisionClearChapterBtn');
            const noteEl = document.getElementById('revisionHeatmapNote');
            const hintEl = document.getElementById('revisionHeatmapHint');
            const subtitleEl = document.getElementById('revisionHeatmapSubtitle');
            const rangeSel = document.getElementById('revisionHeatmapRange');
            if (!bodyEl || !gridEl || !rankedEl) return;

            const isTime = _revisionHeatmapState.view === 'time';
            const range = _revisionHeatmapState.range;
            if (rangeSel) rangeSel.value = range;
            const syncSwitch = function(id, active) {
                const btn = document.getElementById(id);
                if (!btn) return;
                btn.classList.toggle('is-active', active);
                btn.setAttribute('aria-pressed', active ? 'true' : 'false');
            };
            syncSwitch('hmViewTimeBtn', isTime);
            syncSwitch('hmViewSceneBtn', !isTime);
            syncSwitch('hmMetricChurnBtn', _revisionHeatmapState.metric === 'churn');
            syncSwitch('hmMetricRatioBtn', _revisionHeatmapState.metric === 'ratio');
            syncSwitch('hmMetricDaysBtn', _revisionHeatmapState.metric === 'days');

            if (!data || !data.has_data || !Array.isArray(data.chapters) || !data.chapters.length) {
                bodyEl.hidden = true;
                if (emptyEl) emptyEl.hidden = false;
                return;
            }
            bodyEl.hidden = false;
            if (emptyEl) emptyEl.hidden = true;

            const isDark = getComputedStyle(document.documentElement).colorScheme === 'dark';
            const greenRgb = isDark ? '63, 166, 108' : '46, 148, 86';
            const redRgb = isDark ? '248, 113, 113' : '239, 68, 68';
            const chapters = data.chapters;
            const allWeeks = Array.isArray(data.weeks) ? data.weeks : [];
            const days7 = Array.isArray(data.days_7) ? data.days_7 : [];
            const selectedCh = _revisionHeatmapState.chapterId;

            let windowLabel = 'All recorded history';
            if (range === 'all' && data.since_date) {
                windowLabel = 'All recorded history (since ' + _hmShortDay(data.since_date) + ')';
            } else if (range === '90') {
                windowLabel = 'Last 90 days';
            } else if (range === '30') {
                windowLabel = 'Last 30 days';
            } else if (range === '7') {
                windowLabel = 'Last 7 days';
            }
            if (subtitleEl) {
                subtitleEl.textContent = windowLabel + ' \u2014 every scene shaded by revision churn, and which scenes were reworked most.';
            }

            if (hintEl) {
                if (!isTime) {
                    hintEl.textContent = 'Click any scene tile to see its daily bar chart (or a chapter to filter)';
                } else if (range === '7') {
                    hintEl.textContent = 'Day-by-day activity over the last 7 days (click a chapter to filter)';
                } else if (range === '30') {
                    hintEl.textContent = 'Week-by-week activity over the last 5 weeks (click a chapter to filter)';
                } else if (range === 'all') {
                    hintEl.textContent = 'Last 12 weeks shown in grid; ranked scenes below cover ' + windowLabel.toLowerCase();
                } else {
                    hintEl.textContent = 'Week-by-week activity over the last 12 weeks (click a chapter to filter)';
                }
            }

            gridEl.replaceChildren();
            if (isTime) {
                const useDaily7 = range === '7' && days7.length > 0;
                const cols = useDaily7 ? days7 : (range === '30' ? allWeeks.slice(-5) : allWeeks);
                const weekOffset = (!useDaily7 && range === '30') ? Math.max(0, allWeeks.length - 5) : 0;

                let maxCellChurn = 1;
                chapters.forEach(function(ch) {
                    const series = useDaily7 ? (ch.days_7 || []) : (ch.weeks || []).slice(weekOffset);
                    series.forEach(function(pair) {
                        const total = (pair[0] || 0) + (pair[1] || 0);
                        if (total > maxCellChurn) maxCellChurn = total;
                    });
                });

                const headRow = document.createElement('div');
                headRow.className = 'revision-hm-week-row';
                headRow.style.gridTemplateColumns = '74px repeat(' + cols.length + ', minmax(16px, 1fr))';
                headRow.appendChild(document.createElement('span'));
                const midIdx = Math.floor(cols.length / 2);
                cols.forEach(function(col, i) {
                    const lbl = document.createElement('span');
                    lbl.className = 'revision-hm-week-label';
                    if (cols.length <= 7 || i === 0 || i === midIdx || i === cols.length - 1) lbl.textContent = col.label || '';
                    headRow.appendChild(lbl);
                });
                gridEl.appendChild(headRow);

                chapters.forEach(function(ch) {
                    const row = document.createElement('div');
                    row.className = 'revision-hm-week-row';
                    row.style.gridTemplateColumns = '74px repeat(' + cols.length + ', minmax(16px, 1fr))';
                    if (selectedCh && selectedCh !== ch.id) row.classList.add('is-dim');

                    const chBtn = document.createElement('button');
                    chBtn.type = 'button';
                    chBtn.className = 'revision-hm-ch-btn' + (selectedCh === ch.id ? ' is-selected' : '');
                    chBtn.textContent = ch.label || ch.title;
                    chBtn.title = ch.title || ch.label;
                    chBtn.addEventListener('click', function() {
                        _revisionHeatmapState.chapterId = selectedCh === ch.id ? '' : ch.id;
                        renderRevisionHeatmap();
                    });
                    row.appendChild(chBtn);

                    const series = useDaily7 ? (ch.days_7 || []) : (ch.weeks || []).slice(weekOffset);
                    series.forEach(function(pair, cIdx) {
                        const w = pair[0] || 0;
                        const c = pair[1] || 0;
                        const churn = w + c;
                        const cell = document.createElement('button');
                        cell.type = 'button';
                        cell.className = 'revision-hm-cell';
                        if (churn > 0) {
                            const intensity = Math.max(0.24, Math.min(0.84, churn / maxCellChurn));
                            const cutShare = c / churn;
                            if (cutShare >= 0.4) {
                                cell.style.background = 'linear-gradient(135deg, ' + _hmColorRgba(greenRgb, intensity.toFixed(2)) + ' 50%, ' + _hmColorRgba(redRgb, (intensity * 0.92).toFixed(2)) + ' 50%)';
                            } else {
                                cell.style.background = _hmColorRgba(greenRgb, intensity.toFixed(2));
                            }
                            cell.style.borderColor = _hmColorRgba(greenRgb, '0.55');
                        }
                        const colLabel = (cols[cIdx] && cols[cIdx].label) || '';
                        const periodText = useDaily7 ? colLabel : 'Week of ' + colLabel;
                        const msg = churn > 0
                            ? (ch.title || ch.label) + ' \u00b7 ' + periodText + ' \u2014 +' + _hmFormatInt(w) + ' written, \u2212' + _hmFormatInt(c) + ' cut (' + _hmFormatInt(churn) + ' churn)'
                            : (ch.title || ch.label) + ' \u00b7 ' + periodText + ' \u2014 untouched';
                        cell.setAttribute('aria-label', msg);
                        const onFocus = function() { if (readoutEl) readoutEl.textContent = msg; };
                        cell.addEventListener('mouseenter', onFocus);
                        cell.addEventListener('focus', onFocus);
                        cell.addEventListener('click', function() {
                            _revisionHeatmapState.chapterId = selectedCh === ch.id ? '' : ch.id;
                            renderRevisionHeatmap();
                        });
                        row.appendChild(cell);
                    });
                    gridEl.appendChild(row);
                });
                if (readoutEl) readoutEl.textContent = useDaily7
                    ? 'Hover any day cell to inspect written and cut words.'
                    : 'Hover any week cell to inspect written and cut words.';
            } else {
                let maxSceneChurn = 1;
                chapters.forEach(function(ch) {
                    (ch.scenes || []).forEach(function(sc) {
                        const st = _hmSceneStats(sc, range);
                        if (st.churn > maxSceneChurn) maxSceneChurn = st.churn;
                    });
                });
                chapters.forEach(function(ch) {
                    const row = document.createElement('div');
                    row.className = 'revision-hm-scene-row';
                    if (selectedCh && selectedCh !== ch.id) row.classList.add('is-dim');

                    const chBtn = document.createElement('button');
                    chBtn.type = 'button';
                    chBtn.className = 'revision-hm-ch-btn' + (selectedCh === ch.id ? ' is-selected' : '');
                    chBtn.textContent = ch.label || ch.title;
                    chBtn.title = ch.title || ch.label;
                    chBtn.addEventListener('click', function() {
                        _revisionHeatmapState.chapterId = selectedCh === ch.id ? '' : ch.id;
                        renderRevisionHeatmap();
                    });
                    row.appendChild(chBtn);

                    const tiles = document.createElement('div');
                    tiles.className = 'revision-hm-scene-tiles';
                    (ch.scenes || []).forEach(function(sc) {
                        const st = _hmSceneStats(sc, range);
                        const churn = st.churn;
                        const tile = document.createElement('button');
                        tile.type = 'button';
                        tile.className = 'revision-hm-tile' + (_revisionHeatmapState.selectedPath === sc.path ? ' is-selected' : '');
                        tile.dataset.scenePath = sc.path;
                        tile.textContent = sc.title;
                        if (churn > 0) {
                            const intensity = Math.max(0.2, Math.min(0.82, churn / maxSceneChurn));
                            const cutShare = st.cut / churn;
                            if (cutShare >= 0.35) {
                                const wPct = Math.round((1 - cutShare) * 100);
                                tile.style.background = 'linear-gradient(90deg, ' + _hmColorRgba(greenRgb, intensity.toFixed(2)) + ' ' + wPct + '%, ' + _hmColorRgba(redRgb, (intensity * 0.9).toFixed(2)) + ' ' + wPct + '%)';
                            } else {
                                tile.style.background = _hmColorRgba(greenRgb, intensity.toFixed(2));
                            }
                            tile.style.borderColor = _hmColorRgba(greenRgb, '0.58');
                        }
                        const msg = (ch.label || ch.title) + ' \u00b7 ' + sc.title + ' \u2014 +' + _hmFormatInt(st.written) + ' written, \u2212' + _hmFormatInt(st.cut) + ' cut (' + st.rework.toFixed(1) + '\u00d7 rework) \u00b7 ' + st.days + (st.days === 1 ? ' day' : ' days');
                        tile.setAttribute('aria-label', msg);
                        const onFocus = function() { if (readoutEl) readoutEl.textContent = msg; };
                        tile.addEventListener('mouseenter', onFocus);
                        tile.addEventListener('focus', onFocus);
                        tile.addEventListener('click', function() { _hmToggleScene(sc.path); });
                        tiles.appendChild(tile);
                    });
                    row.appendChild(tiles);
                    gridEl.appendChild(row);
                });
                if (readoutEl) readoutEl.textContent = 'Click any scene tile to see its daily written/cut bar chart below.';
            }

            const allEntries = [];
            chapters.forEach(function(ch) {
                (ch.scenes || []).forEach(function(sc) {
                    const st = _hmSceneStats(sc, range);
                    allEntries.push({ ch: ch, sc: sc, st: st, val: _hmMetricValue(st, _revisionHeatmapState.metric) });
                });
            });

            const pickedEntry = _revisionHeatmapState.selectedPath
                ? allEntries.find(function(e) { return e.sc.path === _revisionHeatmapState.selectedPath; })
                : null;
            if (typeof buildRevisionSceneChart === 'function') {
                if (pickedEntry) {
                    const cutoff = _hmCutoffForRange(data.today || '', range);
                    const rawSessions = Array.isArray(pickedEntry.sc.sessions) ? pickedEntry.sc.sessions : [];
                    const filteredSessions = cutoff
                        ? rawSessions.filter(function(s) { return s[0] >= cutoff; })
                        : rawSessions;
                    const gitSessions = filteredSessions.filter(function(s) { return s[3] === 'git' || s[3] === 'mixed'; }).length;
                    const daysLabel = pickedEntry.st.days + (pickedEntry.st.days === 1 ? ' day' : ' days');
                    const gitSuffix = gitSessions > 0
                        ? (gitSessions === filteredSessions.length ? ' (from git)' : ' (' + gitSessions + ' from git)')
                        : '';
                    buildRevisionSceneChart({
                        title: (pickedEntry.ch.label || pickedEntry.ch.title) + ' \u00b7 ' + pickedEntry.sc.title,
                        meta: daysLabel + gitSuffix + ' \u00b7 +' + _hmFormatInt(pickedEntry.st.written) + ' written, \u2212' + _hmFormatInt(pickedEntry.st.cut) + ' cut',
                        path: pickedEntry.sc.path,
                        sessions: filteredSessions,
                    });
                } else {
                    buildRevisionSceneChart(null);
                }
            }
            const filtered = selectedCh
                ? allEntries.filter(function(e) { return e.ch.id === selectedCh; })
                : allEntries;
            filtered.sort(function(a, b) {
                return b.val - a.val || b.st.churn - a.st.churn;
            });
            const visible = filtered.filter(function(e) { return e.val > 0 || selectedCh; }).slice(0, 8);

            const activeCh = chapters.find(function(c) { return c.id === selectedCh; });
            if (rankedTitleEl) {
                rankedTitleEl.textContent = activeCh
                    ? 'Most massaged in ' + (activeCh.title || activeCh.label)
                    : 'Most massaged scenes';
            }
            if (clearBtn) clearBtn.hidden = !selectedCh;

            const maxScale = Math.max(0.01, ...visible.map(function(e) { return e.val; }));
            rankedEl.replaceChildren();
            if (!visible.length) {
                const empty = document.createElement('p');
                empty.className = 'section-note';
                empty.textContent = 'No revised scenes in this window.';
                rankedEl.appendChild(empty);
            } else {
                visible.forEach(function(entry, idx) {
                    const ch = entry.ch;
                    const sc = entry.sc;
                    const st = entry.st;
                    const churn = st.churn;
                    const item = document.createElement('div');
                    item.className = 'revision-ranked-item';

                    const row = document.createElement('button');
                    row.type = 'button';
                    row.className = 'revision-ranked-row' + (_revisionHeatmapState.selectedPath === sc.path ? ' is-selected' : '');
                    row.title = 'Show daily bar chart for ' + sc.title;
                    row.addEventListener('click', function() { _hmToggleScene(sc.path); });

                    const name = document.createElement('span');
                    name.className = 'revision-ranked-name' + (idx === 0 ? ' is-top' : '');
                    name.textContent = (idx + 1) + '. ' + (ch.label || ch.title) + ' \u00b7 ' + sc.title;

                    const track = document.createElement('span');
                    track.className = 'revision-ranked-track';
                    const totalPct = entry.val > 0 ? Math.max(4, Math.round((entry.val / maxScale) * 100)) : 0;
                    const cutShare = churn > 0 ? st.cut / churn : 0;
                    const wPct = Math.round(totalPct * (1 - cutShare));
                    const cPct = Math.max(0, totalPct - wPct);
                    if (wPct > 0) {
                        const wBar = document.createElement('span');
                        wBar.className = 'revision-ranked-bar-add';
                        wBar.style.width = wPct + '%';
                        wBar.style.background = _hmColorRgba(greenRgb, idx === 0 ? '0.62' : '0.42');
                        wBar.style.borderColor = _hmColorRgba(greenRgb, '0.78');
                        if (cPct > 0) wBar.style.borderRightWidth = '0';
                        track.appendChild(wBar);
                    }
                    if (cPct > 0) {
                        const cBar = document.createElement('span');
                        cBar.className = 'revision-ranked-bar-cut';
                        cBar.style.width = cPct + '%';
                        cBar.style.background = _hmColorRgba(redRgb, '0.44');
                        cBar.style.borderColor = _hmColorRgba(redRgb, '0.78');
                        track.appendChild(cBar);
                    }

                    const stat = document.createElement('span');
                    stat.className = 'revision-ranked-stat';
                    if (_revisionHeatmapState.metric === 'ratio') {
                        stat.textContent = st.rework.toFixed(1) + '\u00d7 \u00b7 +' + _hmFormatInt(st.written) + ' / \u2212' + _hmFormatInt(st.cut);
                    } else if (_revisionHeatmapState.metric === 'days') {
                        stat.textContent = st.days + (st.days === 1 ? ' day' : ' days') + ' \u00b7 +' + _hmFormatInt(st.written) + ' / \u2212' + _hmFormatInt(st.cut);
                    } else {
                        stat.textContent = '+' + _hmFormatInt(st.written) + ' / \u2212' + _hmFormatInt(st.cut) + ' (' + _hmFormatInt(churn) + ')';
                    }

                    row.appendChild(name);
                    row.appendChild(track);
                    row.appendChild(stat);

                    const openIconBtn = document.createElement('button');
                    openIconBtn.type = 'button';
                    openIconBtn.className = 'revision-ranked-open-btn';
                    openIconBtn.title = 'Open ' + sc.path;
                    openIconBtn.setAttribute('aria-label', 'Open ' + sc.title);
                    openIconBtn.innerHTML = '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"></path><polyline points="14 2 14 8 20 8"></polyline></svg>';
                    openIconBtn.addEventListener('click', function() { openSceneModal(sc.path); });

                    item.appendChild(row);
                    item.appendChild(openIconBtn);
                    rankedEl.appendChild(item);
                });
            }

            if (noteEl) {
                const parts = [];
                if (data.has_commits_before && data.record_since) {
                    parts.push('Proseview daily record since ' + _hmShortDay(data.record_since) + '; git commits before that.');
                } else if (data.record_since) {
                    parts.push('Measured from Proseview\u2019s daily record.');
                } else {
                    parts.push('Measured from git manuscript commits.');
                }
                parts.push('Click any scene tile or bar for its daily chart, or the file icon to open it.');
                noteEl.textContent = parts.join(' ');
            }
        }
