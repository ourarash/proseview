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

        function setAnalysisStatus(text) {
            const el = document.getElementById('analysisStatus');
            if (!el) return;
            el.textContent = text || '';
            el.hidden = !text;
        }

        function buildAnalysisTab() {
            if (_analysisLoaded || _analysisLoading) return;
            _analysisLoading = true;
            setAnalysisStatus('Analysing the manuscript\u2026');

            // Without a deadline a stalled request leaves the tab saying
            // "Analysing…" forever, which is indistinguishable from working.
            const controller = new AbortController();
            const deadline = setTimeout(function() { controller.abort(); }, 30000);

            fetch('/analysis.json', { headers: pvHeaders(), signal: controller.signal })
                .then(function(r) {
                    if (!r.ok) throw new Error('analysis failed (' + r.status + ')');
                    return r.json();
                })
                .then(function(data) {
                    // Unhide first: makeChart sizes each canvas from its
                    // parent's offsetWidth, which is 0 while the panel is
                    // hidden and silently falls back to a 400px default.
                    const content = document.getElementById('analysisContent');
                    if (content) content.hidden = false;
                    setAnalysisStatus('');
                    renderAnalysis(data);
                    _analysisLoaded = true;
                })
                .catch(function(err) {
                    setAnalysisStatus(err.name === 'AbortError'
                        ? 'The analysis timed out. Reload to try again.'
                        : 'Could not analyse the manuscript: ' + err.message);
                })
                .finally(function() {
                    clearTimeout(deadline);
                    _analysisLoading = false;
                });
        }

        function renderAnalysis(data) {
            const body = document.getElementById('analysisTableBody');
            if (body) body.innerHTML = data.tableBody || '';
            renderFindings(data.findings || []);
            renderLexicalCard(data.lexical || {});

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
                pMtld.textContent = Math.round(sc.mtld) + 'w';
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
                const text = document.createElement('p');
                text.className = 'finding-text';
                text.textContent = finding.text;
                if (finding.tip) {
                    const tip = document.createElement('span');
                    tip.className = 'info-tip';
                    tip.tabIndex = 0;
                    tip.setAttribute('role', 'img');
                    tip.setAttribute('aria-label', finding.tip);
                    tip.dataset.tip = finding.tip;
                    tip.textContent = 'i';
                    text.appendChild(tip);
                }
                item.appendChild(text);
                const scenes = finding.scenes || [];
                if (scenes.length || finding.filter) {
                    const row = document.createElement('p');
                    row.className = 'finding-scenes';
                    scenes.forEach(function(scene) {
                        const link = document.createElement('button');
                        link.type = 'button';
                        link.className = 'finding-scene';
                        link.textContent = scene.title;
                        link.title = scene.path;
                        link.addEventListener('click', function() { openSceneModal(scene.path); });
                        row.appendChild(link);
                    });
                    if (finding.filter) {
                        const show = document.createElement('button');
                        show.type = 'button';
                        show.className = 'finding-show';
                        show.textContent = 'Show in the table';
                        show.addEventListener('click', function() { showAnalysisRows(finding.filter); });
                        row.appendChild(show);
                    }
                    item.appendChild(row);
                }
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
