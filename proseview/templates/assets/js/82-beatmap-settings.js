        // ── Settings › Beat Map ─────────────────────────────────────────
        //
        // What Proseview asks Codex or Claude when extracting or updating a
        // scene's narrative progression map: default agent and model, pacing
        // target, instruction files, narrative prompts, and dramatic tension
        // rubrics.
        // Saved into .proseview.yaml under beatmap: with the dialog's Save button.
        var _bmSettings = null;
        var _bmDirty = false;
        var _bmCatalogs = {};

        var BM_AGENTS = [
            {value: 'claude', label: 'Claude'},
            {value: 'codex', label: 'Codex'},
            {value: 'agy', label: 'Agy'}
        ];

        var BM_PACING_OPTIONS = [
            {value: 'auto', label: 'Auto (as many as the scene has)'},
            {value: 'tight', label: '3–5 beats'},
            {value: 'balanced', label: '5–8 beats'},
            {value: 'detailed', label: '8–14 beats'},
            {value: 'micro', label: '12–20 beats'},
            {value: 'exact', label: 'Exact number…'}
        ];

        var BM_MOMENT_OPTIONS = [
            {value: 'auto', label: 'Auto (3–6)'},
            {value: '1-3', label: '1–3 moments'},
            {value: '2-4', label: '2–4 moments'},
            {value: '3-6', label: '3–6 moments'},
            {value: '4-8', label: '4–8 moments'}
        ];

        var BM_TITLE_OPTIONS = [
            {value: 'short', label: 'Short (2–4 words)'},
            {value: 'descriptive', label: 'Descriptive (4–7 words)'},
            {value: 'sentence', label: 'One short sentence'}
        ];

        // A whole-number limit, such as the most links one map lists.
        function _bmLimitField(book, key, label) {
            var fallback = {max_links: {default: 8, max: 30}, max_open_setups: {default: 5, max: 15}, max_threads: {default: 4, max: 10}};
            var limits = (_bmSettings && _bmSettings.limits && _bmSettings.limits[key]) || fallback[key];
            var input = _bmEl('input', 'settings-input bm-beat-count-number');
            input.type = 'number';
            input.min = '0';
            input.max = String(limits.max);
            input.value = String(book[key] !== undefined ? book[key] : limits.default);
            input.setAttribute('aria-label', label);
            input.oninput = function() {
                var n = parseInt(input.value, 10);
                if (n >= 0 && n <= limits.max) { book[key] = n; _bmChanged(); }
            };
            return input;
        }

        // Beats per scene: a preset, or an exact number the writer types.
        function _bmBeatCountField(book) {
            var value = String(book.target_beats || 'auto');
            var isExact = /^\d{1,3}$/.test(value);
            var wrap = _bmEl('span', 'bm-beat-count');
            var number = _bmEl('input', 'settings-input bm-beat-count-number');
            number.type = 'number';
            number.min = '1';
            number.max = '60';
            number.value = isExact ? value : '10';
            number.setAttribute('aria-label', 'Exact number of beats');
            number.hidden = !isExact;
            number.oninput = function() {
                var n = parseInt(number.value, 10);
                if (n >= 1 && n <= 60) { book.target_beats = String(n); _bmChanged(); }
            };
            var select = _bmSelect(BM_PACING_OPTIONS, isExact ? 'exact' : value, function(v) {
                if (v === 'exact') {
                    number.hidden = false;
                    book.target_beats = String(parseInt(number.value, 10) || 10);
                    number.focus();
                } else {
                    number.hidden = true;
                    book.target_beats = v;
                }
            }, 'Beats per scene');
            wrap.append(select, number);
            return wrap;
        }

        // The rubric as one editable row per band, when it reads as
        // "- 0-25: ..." lines; anything else stays a plain text box.
        function _bmParseRubric(text) {
            var lines = String(text || '').split('\n').map(function(l) { return l.trim(); }).filter(Boolean);
            if (!lines.length) return null;
            var bands = [];
            for (var i = 0; i < lines.length; i++) {
                var m = lines[i].match(/^[-*]?\s*(\d{1,3})\s*[-–]\s*(\d{1,3})\s*:\s*(.*)$/);
                if (!m) return null;
                bands.push({lo: m[1], hi: m[2], text: m[3]});
            }
            return bands;
        }

        function _bmRubricText(bands) {
            return bands.map(function(b) { return '- ' + b.lo + '-' + b.hi + ': ' + b.text.trim(); }).join('\n');
        }

        function _bmRubricField(value, fallback, onChange) {
            var bands = _bmParseRubric(value);
            if (!bands) return _bmPromptField('Dramatic Tension Rubric', value, fallback, onChange);
            var wrap = _bmEl('div', 'suggestion-prompt bm-rubric');
            var head = _bmEl('div', 'suggestion-prompt-head');
            var title = _bmEl('span', 'settings-label', 'Dramatic Tension Rubric');
            var reset = _bmEl('button', 'settings-plain-btn', 'Reset to default');
            reset.type = 'button';
            reset.disabled = (value || '').trim() === (fallback || '').trim();
            reset.onclick = function() { onChange(fallback); _bmChanged(); renderBeatMapSettings(); };
            head.append(title, reset);
            wrap.appendChild(head);
            wrap.appendChild(_bmEl('p', 'settings-unit', 'How the agent scores each beat\u2019s tension from 0 to 100.'));
            var list = _bmEl('div', 'bm-rubric-bands');
            bands.forEach(function(band) {
                var row = _bmEl('label', 'bm-rubric-band');
                var range = _bmEl('span', 'bm-rubric-range', band.lo + '–' + band.hi);
                var input = _bmEl('input', 'settings-input bm-rubric-text');
                input.type = 'text';
                input.value = band.text;
                input.setAttribute('aria-label', 'Tension ' + band.lo + ' to ' + band.hi);
                input.oninput = function() {
                    band.text = input.value;
                    var next = _bmRubricText(bands);
                    onChange(next);
                    reset.disabled = next.trim() === (fallback || '').trim();
                    _bmChanged();
                };
                row.append(range, input);
                list.appendChild(row);
            });
            wrap.appendChild(list);
            return wrap;
        }

        function _bmAutoGrow(area) {
            area.style.height = 'auto';
            area.style.height = (area.scrollHeight + 2) + 'px';
        }

        function _bmPost(path, body) {
            return fetch(path, {method: 'POST', headers: pvHeaders(), body: JSON.stringify(body || {})})
                .then(function(r) { return r.json(); })
                .then(function(data) {
                    if (!data.ok) throw new Error(data.error || 'Request failed');
                    return data;
                });
        }

        function _bmEl(tag, cls, text) {
            var el = document.createElement(tag);
            if (cls) el.className = cls;
            if (text !== undefined) el.textContent = text;
            return el;
        }

        function _bmChanged() {
            _bmDirty = true;
            if (typeof markSettingsDirty === 'function') markSettingsDirty();
        }

        function _bmUpdateModelSelect() {
            var select = document.getElementById('bmSettingModel');
            if (!select || !_bmSettings) return;
            var book = _bmSettings.book || {};
            var selectedAgent = book.agent || (_bmSettings.defaults || {}).agent || 'claude';
            var agentCatalog = _bmCatalogs[selectedAgent];
            var modelOptions = [{value: '', label: 'Agent default (recommended)'}];
            if (agentCatalog && agentCatalog.models && agentCatalog.models.length) {
                agentCatalog.models.forEach(function(m) {
                    modelOptions.push({value: m.id, label: m.label || m.id});
                });
            } else if (agentCatalog && agentCatalog.unavailable) {
                modelOptions = [{value: '', label: 'Default CLI model (catalog unavailable)'}];
            }
            select.replaceChildren();
            modelOptions.forEach(function(opt) {
                var o = _bmEl('option', '', opt.label);
                o.value = opt.value;
                select.appendChild(o);
            });
            select.value = book.model || '';
        }

        function loadBeatMapSettings() {
            var body = document.getElementById('beatmapSettingsBody');
            if (!body) return Promise.resolve();
            return _bmPost('/api/discuss/beatmap-settings', {}).then(function(data) {
                _bmSettings = data.settings;
                _bmDirty = false;
                renderBeatMapSettings();
                BM_AGENTS.forEach(function(agent) {
                    _bmPost('/api/discuss/models', {agent: agent.value}).then(function(res) {
                        _bmCatalogs[agent.value] = res.catalog;
                        // Refresh only the model list: redrawing the whole
                        // form here took focus out of the field being typed in.
                        _bmUpdateModelSelect();
                    }).catch(function() {
                        _bmCatalogs[agent.value] = {unavailable: true, models: []};
                        // Refresh only the model list: redrawing the whole
                        // form here took focus out of the field being typed in.
                        _bmUpdateModelSelect();
                    });
                });
            }).catch(function(error) {
                if (body) {
                    body.replaceChildren(_bmEl('p', 'settings-unit', 'Could not load beat map settings: ' + error.message));
                }
            });
        }

        function saveBeatMapSettings() {
            if (!_bmSettings || !_bmDirty) return Promise.resolve();
            return _bmPost('/api/discuss/beatmap-settings', {save: true, book: _bmSettings.book})
                .then(function(data) {
                    _bmSettings = data.settings;
                    _bmDirty = false;
                    if (typeof _beatMapAgent !== 'undefined' && _bmSettings.book && _bmSettings.book.agent) {
                        _beatMapAgent = _bmSettings.book.agent;
                        try { localStorage.setItem('proseview_beatmap_agent', _beatMapAgent); } catch (e) {}
                    }
                    renderBeatMapSettings();
                });
        }

        function openBeatMapSettings() {
            var dlg = document.getElementById('settingsDialog');
            if (dlg && dlg.parentElement !== document.body) document.body.appendChild(dlg);
            if (typeof openSettings === 'function') openSettings();
            if (typeof selectSettingsTab === 'function') selectSettingsTab('beatmap');
            var tab = document.getElementById('settingsTabBeatmap');
            if (tab) tab.focus({preventScroll: true});
        }

        function _bmSelect(options, value, onChange, label) {
            var select = _bmEl('select', 'settings-input');
            select.setAttribute('aria-label', label);
            options.forEach(function(opt) {
                var o = _bmEl('option', '', opt.label);
                o.value = opt.value;
                select.appendChild(o);
            });
            select.value = value;
            if (select.value !== value) {
                var o = _bmEl('option', '', value + ' (custom)');
                o.value = value;
                select.appendChild(o);
                select.value = value;
            }
            select.onchange = function() { onChange(select.value); _bmChanged(); };
            return select;
        }

        function _bmCheckbox(checked, label, onChange) {
            var wrap = _bmEl('label', 'suggestion-check');
            var box = _bmEl('input');
            box.type = 'checkbox';
            box.checked = !!checked;
            box.onchange = function() { onChange(box.checked); _bmChanged(); };
            wrap.append(box, document.createTextNode(' ' + label));
            return wrap;
        }

        function _bmPromptField(label, value, fallback, onChange) {
            var wrap = _bmEl('div', 'suggestion-prompt');
            var head = _bmEl('div', 'suggestion-prompt-head');
            var title = _bmEl('span', 'settings-label', label);
            var reset = _bmEl('button', 'settings-plain-btn', 'Reset to default');
            reset.type = 'button';
            reset.disabled = (value || '').trim() === (fallback || '').trim();
            var area = _bmEl('textarea', 'suggestion-prompt-text bm-prompt-text');
            area.value = value || '';
            area.rows = 6;
            area.setAttribute('aria-label', label);
            // Markdown is fine in a prompt; Preview shows it formatted.
            var preview = _bmEl('div', 'bm-prompt-preview discuss-message');
            preview.hidden = true;
            var toggle = _bmEl('button', 'settings-plain-btn', 'Preview');
            toggle.type = 'button';
            toggle.setAttribute('aria-pressed', 'false');
            toggle.onclick = function() {
                var showing = preview.hidden;
                if (showing) {
                    preview.replaceChildren();
                    if (typeof renderSafeMarkdown === 'function') renderSafeMarkdown(preview, area.value, {});
                    else preview.textContent = area.value;
                    preview.style.minHeight = area.offsetHeight + 'px';
                }
                preview.hidden = !showing;
                area.hidden = showing;
                toggle.textContent = showing ? 'Edit' : 'Preview';
                toggle.setAttribute('aria-pressed', showing ? 'true' : 'false');
                if (!showing) { _bmAutoGrow(area); area.focus(); }
            };
            area.oninput = function() {
                onChange(area.value);
                reset.disabled = area.value.trim() === (fallback || '').trim();
                _bmAutoGrow(area);
                _bmChanged();
            };
            reset.onclick = function() {
                area.value = fallback;
                onChange(fallback);
                reset.disabled = true;
                if (!preview.hidden) toggle.onclick();
                _bmAutoGrow(area);
                _bmChanged();
            };
            var actions = _bmEl('span', 'bm-prompt-actions');
            actions.append(toggle, reset);
            head.append(title, actions);
            wrap.append(head, area, preview);
            // Size to the text once it is in the page, so it never scrolls inside.
            requestAnimationFrame(function() { _bmAutoGrow(area); });
            return wrap;
        }

        function renderBeatMapSettings() {
            var body = document.getElementById('beatmapSettingsBody');
            if (!body || !_bmSettings) return;

            // Retain scroll position within settings body if re-rendering
            var savedScroll = body.scrollTop;
            body.replaceChildren();

            var book = _bmSettings.book || {};
            var defaults = _bmSettings.defaults || {};

            // 1. Generation Engine & Model
            body.appendChild(_bmEl('p', 'suggestion-subhead', 'Generation defaults'));

            var selectedAgent = book.agent || defaults.agent || 'claude';
            var agentCatalog = _bmCatalogs[selectedAgent];
            var modelOptions = [{value: '', label: 'Agent default (recommended)'}];
            if (agentCatalog && agentCatalog.models && agentCatalog.models.length) {
                agentCatalog.models.forEach(function(m) {
                    modelOptions.push({value: m.id, label: m.label || m.id});
                });
            } else if (agentCatalog && agentCatalog.unavailable) {
                modelOptions = [{value: '', label: 'Default CLI model (catalog unavailable)'}];
            }

            var generalRows = [
                [
                    'Default Agent',
                    'Which CLI agent extracts beats and drama tension curves for scenes.',
                    _bmSelect(BM_AGENTS, selectedAgent, function(v) {
                        book.agent = v;
                        book.model = ''; // Reset model when agent switches
                        renderBeatMapSettings();
                    }, 'Default agent')
                ],
                [
                    'Model',
                    'Specific model identifier to use with the selected agent.',
                    (function() {
                        var sel = _bmSelect(modelOptions, book.model || '', function(v) {
                            book.model = v;
                        }, 'Model');
                        sel.id = 'bmSettingModel';
                        return sel;
                    })()
                ],
                [
                    'Beats per scene',
                    'How many beats to divide each scene into.',
                    _bmBeatCountField(book)
                ],
                [
                    'Moments per beat',
                    'How many key moments to pick out inside each beat.',
                    _bmSelect(BM_MOMENT_OPTIONS, book.moments_per_beat || 'auto', function(v) {
                        book.moments_per_beat = v;
                    }, 'Moments per beat')
                ],
                [
                    'Beat titles',
                    'How long each beat\u2019s title should be.',
                    _bmSelect(BM_TITLE_OPTIONS, book.title_style || 'short', function(v) {
                        book.title_style = v;
                    }, 'Beat titles')
                ],
                [
                    'Most setups & echoes',
                    'The most setup and echo links one map lists, together. 0 lists none.',
                    _bmLimitField(book, 'max_links', 'Most setups and echoes')
                ],
                [
                    'Most left open',
                    'The most setups the map lists as left open in the scene. 0 lists none.',
                    _bmLimitField(book, 'max_open_setups', 'Most left open')
                ],
                [
                    'Most threads',
                    'The most background storylines the map follows. 0 lists none.',
                    _bmLimitField(book, 'max_threads', 'Most threads')
                ],
                [
                    'Project Instructions',
                    'Read project instruction files when generating beat maps.',
                    _bmCheckbox(book.instructions !== false, 'Read instruction files', function(v) {
                        book.instructions = v;
                    })
                ]
            ];

            generalRows.forEach(function(r) {
                var row = _bmEl('div', 'settings-row');
                var label = _bmEl('span', 'settings-label', r[0]);
                label.title = r[1];
                var field = _bmEl('span', 'settings-field');
                field.appendChild(r[2]);
                row.append(label, field);
                body.appendChild(row);
            });

            // 2. Prompts & Rubrics Section
            body.appendChild(_bmEl('p', 'suggestion-subhead', 'Prompts & rubrics'));

            var promptsWrap = _bmEl('details', 'suggestion-prompts');
            promptsWrap.open = true; // Open by default for clarity in Beat Map tab
            promptsWrap.appendChild(_bmEl('summary', '', 'Beat Map extraction prompts'));

            var help = _bmEl('p', 'settings-unit');
            help.textContent = 'Markdown formatting is fine. The beat count, moments per beat, title length and list limits above are added after this prompt, and the JSON format is appended automatically.';
            promptsWrap.appendChild(help);

            promptsWrap.appendChild(_bmPromptField(
                'Narrative Structure Prompt',
                book.prompt || defaults.prompt,
                defaults.prompt,
                function(v) { book.prompt = v; }
            ));

            promptsWrap.appendChild(_bmRubricField(
                book.tension_rubric || defaults.tension_rubric,
                defaults.tension_rubric,
                function(v) { book.tension_rubric = v; }
            ));

            body.appendChild(promptsWrap);

            if (savedScroll) {
                body.scrollTop = savedScroll;
            }
        }
