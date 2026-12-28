// ── Reading Room settings ───────────────────────────────────────────
// The Settings dialog's Reading Room tab. It stays in the page so Settings
// works without the Reading Room itself, which loads with its tab
// (78-reading-room-loader.js, assets/lazy/reading-room.js).
(function() {
    function _rrEl(tag, className, text) {
        var el = document.createElement(tag);
        if (className) el.className = className;
        if (text !== undefined && text !== null && text !== '') el.textContent = String(text);
        return el;
    }

    function _rrLink(text, url, className) {
        var safe = /^https?:\/\//i.test(String(url || '').trim()) ? String(url).trim() : '';
        if (!safe) return _rrEl('span', className || '', text);
        var a = _rrEl('a', className || '', text);
        a.href = safe;
        a.target = '_blank';
        a.rel = 'noopener noreferrer';
        return a;
    }

    // An open Reading Room shows the new settings at once.
    function _rrReloadOpenTab(key) {
        if (typeof currentTab === 'string' && currentTab === 'reading-room'
            && typeof window.readingRoomSettingsChanged === 'function') {
            window.readingRoomSettingsChanged(key);
        }
    }

    var _SOURCE_GROUP_LABELS = {
        essay: 'Essays & Criticism',
        criticism: 'Essays & Criticism',
        review: 'Reviews & Interviews',
        interview: 'Reviews & Interviews',
        craft: 'Craft',
        news: 'News & Publishing',
        business: 'News & Publishing',
        translated: 'Translated Literature',
    };

    function _rrRenderSourcesSettings(sources, disabled) {
        var box = document.getElementById('settingsReadingRoomSources');
        if (!box) return;
        box.innerHTML = '';
        var groups = Object.create(null);
        var order = ['Essays & Criticism', 'Reviews & Interviews', 'News & Publishing', 'Craft', 'Translated Literature'];
        (Array.isArray(sources) ? sources : []).forEach(function(src) {
            if (!src || !src.id) return;
            var grp = _SOURCE_GROUP_LABELS[String(src.kind || '').toLowerCase()] || 'Other';
            if (!groups[grp]) {
                groups[grp] = [];
                if (order.indexOf(grp) < 0) order.push(grp);
            }
            groups[grp].push(src);
        });
        order.forEach(function(grpName) {
            var rows = groups[grpName];
            if (!rows || !rows.length) return;
            var grpEl = _rrEl('div', 'settings-rr-source-group');
            grpEl.appendChild(_rrEl('p', 'settings-rr-source-group-title', grpName));
            var gridEl = _rrEl('div', 'settings-rr-source-group-grid');
            rows.forEach(function(src) {
                var lbl = document.createElement('label');
                lbl.className = 'settings-rr-source-item';
                var cb = document.createElement('input');
                cb.type = 'checkbox';
                cb.checked = src.enabled !== false;
                cb.disabled = !!disabled;
                cb.dataset.sourceId = String(src.id);
                cb.addEventListener('change', function() {
                    window.setReadingRoomSourceEnabled(String(src.id), cb.checked);
                });
                lbl.appendChild(cb);
                lbl.appendChild(document.createTextNode(' ' + String(src.name || src.id)));
                gridEl.appendChild(lbl);
            });
            grpEl.appendChild(gridEl);
            box.appendChild(grpEl);
        });
    }

    function _rrRenderForumSourcesSettings(data) {
        var box = document.getElementById('settingsReadingRoomForumSources');
        if (!box) return;
        var focused = document.activeElement && document.activeElement.dataset.forumSource;
        box.innerHTML = '';
        (data.forum_source_options || []).forEach(function(src) {
            var row = _rrEl('div', 'settings-rr-forum-source');
            var label = _rrEl('label', 'settings-rr-source-item');
            var input = document.createElement('input');
            input.type = 'checkbox';
            input.checked = !!src.enabled;
            input.disabled = data.enabled === false || !data.forums_enabled;
            input.dataset.forumSource = src.id;
            input.addEventListener('change', function() {
                var ids = Array.prototype.filter.call(box.querySelectorAll('input'), function(el) { return el.checked; })
                    .map(function(el) { return el.dataset.forumSource; });
                Array.prototype.forEach.call(box.querySelectorAll('input'), function(el) { el.disabled = true; });
                var note = document.getElementById('settingsReadingRoomForumSourcesStatus');
                if (note) note.textContent = 'Saving…';
                fetch('/api/reading-room/settings', {
                    method: 'POST', headers: pvHeaders(), body: JSON.stringify({ forum_sources: ids }),
                }).then(function(r) {
                    if (!r.ok) throw new Error('Save failed');
                    return r.json();
                }).then(function(saved) {
                    _rrRenderForumSourcesSettings(saved);
                    var next = box.querySelector('[data-forum-source="' + src.id + '"]');
                    if (next) next.focus({ preventScroll: true });
                    if (note) note.textContent = ids.length ? 'Saved. Threads load when you choose a source or refresh.' : 'Saved. No forum sources selected.';
                    _rrReloadOpenTab();
                }).catch(function() {
                    input.checked = !!src.enabled;
                    Array.prototype.forEach.call(box.querySelectorAll('input'), function(el) { el.disabled = false; });
                    if (note) note.textContent = 'Couldn’t save. Please try again.';
                });
            });
            label.appendChild(input);
            label.appendChild(document.createTextNode(' ' + src.name));
            row.appendChild(label);
            var link = _rrLink('Open ↗', src.url, 'rr-otd-link');
            link.setAttribute('aria-label', 'Open ' + src.name);
            row.appendChild(link);
            box.appendChild(row);
        });
        if (focused) {
            var input = box.querySelector('[data-forum-source="' + focused + '"]');
            if (input) input.focus({ preventScroll: true });
        }
    }

    function _rrRenderHandleChips(handles, disabled) {
        var wrap = document.getElementById('settingsReadingRoomAgentsChips');
        if (!wrap) return;
        wrap.innerHTML = '';
        (Array.isArray(handles) ? handles : []).forEach(function(handle) {
            var clean = String(handle || '').trim();
            if (!clean) return;
            var chip = _rrEl('span', 'settings-rr-chip');
            chip.appendChild(_rrEl('span', '', '@' + clean));
            var rm = _rrEl('button', 'settings-rr-chip-rm', '×');
            rm.type = 'button';
            rm.disabled = !!disabled;
            rm.setAttribute('aria-label', 'Remove @' + clean);
            rm.addEventListener('click', function() {
                var next = handles.filter(function(h) { return String(h) !== clean; });
                _rrSaveHandlesList(next);
            });
            chip.appendChild(rm);
            wrap.appendChild(chip);
        });
    }

    function _rrSaveHandlesList(handles) {
        var agEl = document.getElementById('settingsReadingRoomAgents');
        var stEl = document.getElementById('settingsReadingRoomAgentsStatus');
        if (stEl) {
            stEl.textContent = 'Saving…';
            stEl.classList.remove('is-error');
        }
        fetch('/api/reading-room/settings', {
            method: 'POST',
            headers: pvHeaders(),
            body: JSON.stringify({ literary_agents: handles }),
        })
            .then(function(r) {
                return r.json().catch(function() { return {}; }).then(function(data) {
                    return { ok: r.ok, data: data };
                });
            })
            .then(function(res) {
                if (!res.ok || !res.data || !res.data.ok) {
                    if (stEl) {
                        stEl.textContent = (res.data && res.data.error) ? res.data.error : 'Invalid handle list.';
                        stEl.classList.add('is-error');
                    }
                    return;
                }
                if (agEl) agEl.value = Array.isArray(res.data.literary_agents) ? res.data.literary_agents.join(', ') : '';
                _rrRenderHandleChips(res.data.literary_agents, res.data.enabled === false);
                if (stEl) {
                    stEl.textContent = 'Saved (' + (res.data.literary_agents ? res.data.literary_agents.length : 0) + ' handles). Applies on next refresh.';
                }
            })
            .catch(function() {
                if (stEl) {
                    stEl.textContent = 'Could not save handles.';
                    stEl.classList.add('is-error');
                }
            });
    }

    function _rrReportError(msg) {
        var dialog = document.getElementById('settingsDialog');
        if (dialog && dialog.open && typeof showSettingsError === 'function' && showSettingsError(msg)) return;
        if (typeof sidebarShowToast === 'function') sidebarShowToast(msg, true);
    }

    window.setReadingRoomSourceEnabled = function(sourceId, enabled) {
        var box = document.getElementById('settingsReadingRoomSources');
        if (!box) return;
        var disabledList = [];
        Array.prototype.forEach.call(box.querySelectorAll('input[type="checkbox"][data-source-id]'), function(cb) {
            if (!cb.checked) disabledList.push(cb.dataset.sourceId);
        });
        fetch('/api/reading-room/settings', {
            method: 'POST',
            headers: pvHeaders(),
            body: JSON.stringify({ disabled_sources: disabledList }),
        })
            .then(function(r) { return r.json().catch(function() { return {}; }).then(function(data) { return { ok: r.ok, data: data }; }); })
            .then(function(res) {
                if (!res.ok || !res.data || !res.data.ok) {
                    _rrReportError((res.data && res.data.error) || 'Could not update feed source.');
                    window.syncReadingRoomSettings();
                    return;
                }
                if (typeof clearSettingsError === 'function') clearSettingsError();
                _rrRenderSourcesSettings(res.data.sources, res.data.enabled === false);
                _rrReloadOpenTab();
            })
            .catch(function() {
                _rrReportError('Could not update feed source.');
                window.syncReadingRoomSettings();
            });
    };

    // The Inspiration description says plainly whether an agent made the
    // issue. Once an issue is on screen it describes that issue; before then,
    // what the curator the settings resolve to now will do.
    var _rrIssueOnScreen = null;
    var _rrCuratorSettings = null;
    var _rrCap = function(s) { s = String(s || ''); return s.charAt(0).toUpperCase() + s.slice(1); };
    var _rrAiOn = function() { return typeof AI_ON === 'undefined' || AI_ON; };

    function _rrRenderInspirationAiNote() {
        var note = document.getElementById('inspirationAiNote');
        if (!note) return;
        var text = '';
        var issue = _rrIssueOnScreen;
        if (issue) {
            if (issue.mode === 'curator') {
                // With AI off the agent goes unnamed, as elsewhere on the page.
                var who = _rrAiOn() ? _rrCap(issue.agent || 'Claude') : 'An agent';
                text = who + ' picked these and wrote the notes, seeing only the articles. ';
            } else {
                text = 'Proseview picked and ordered these itself, with no AI. ';
            }
        } else if (_rrCuratorSettings) {
            var data = _rrCuratorSettings;
            var name = _rrAiOn() && data.curator !== 'off' ? _rrCap(data.resolved_curator) : '';
            text = name
                ? name + ' will pick them and write the notes, seeing only the articles. '
                : 'Proseview picks and orders these itself, with no AI. ';
        } else {
            return;
        }
        note.textContent = text;
    }

    function _rrSyncInspirationAiNote(data) {
        if (!data) return;
        _rrCuratorSettings = data;
        _rrRenderInspirationAiNote();
    }

    window.setInspirationIssueNote = function(issue) {
        _rrIssueOnScreen = issue || null;
        _rrRenderInspirationAiNote();
    };

    window.syncInspirationAiNote = function() {
        if (window.PROSEVIEW_STATIC || !document.getElementById('inspirationAiNote')) return;
        fetch('/api/reading-room/settings', { headers: pvHeaders(), cache: 'no-store' })
            .then(function(r) { return r.ok ? r.json() : null; })
            .then(function(data) { if (data && data.ok) _rrSyncInspirationAiNote(data); })
            .catch(function() {});
    };

    function _rrSyncCuratorControl(data, off) {
        _rrSyncInspirationAiNote(data);
        var curEl = document.getElementById('settingsReadingRoomCurator');
        var modEl = document.getElementById('settingsReadingRoomCuratorModel');
        var modBtn = document.getElementById('settingsReadingRoomCuratorModelSave');
        var curNote = document.getElementById('settingsReadingRoomCuratorStatus');
        if (!curEl || !data) return;
        curEl.disabled = !!off;
        if (Array.isArray(data.curator_options)) {
            Array.prototype.forEach.call(curEl.options, function(opt) {
                var match = data.curator_options.filter(function(o) { return o.id === opt.value; })[0];
                if (match) {
                    opt.textContent = match.label + (!match.available && opt.value !== 'auto' ? ' (unavailable)' : '');
                    opt.disabled = !match.available && opt.value !== 'auto' && opt.value !== 'off';
                }
            });
        }
        curEl.value = data.curator || 'auto';
        if (modEl) {
            if (document.activeElement !== modEl) {
                modEl.value = String(data.curator_model || '');
            }
            modEl.disabled = !!off || curEl.value === 'off';
        }
        if (modBtn) modBtn.disabled = !!off || curEl.value === 'off';
        if (curNote) {
            if (data.curator === 'off') {
                curNote.textContent = 'Simple rules pick the issue, with no agent.';
            } else if (data.resolved_curator) {
                var mLabel = data.curator_model ? (' [' + data.curator_model + ']') : '';
                var prefix = (data.curator || 'auto') === 'auto' ? 'Order: Claude → Codex → Agy → Rules. ' : '';
                curNote.textContent = prefix + 'Using ' + data.resolved_curator + mLabel + ', with no access to your files.';
            } else {
                curNote.textContent = data.curator_reason || 'Simple rules pick the issue until Claude is installed and signed in.';
            }
        }
        if (modEl && !modEl.dataset.rrEnterBound) {
            modEl.dataset.rrEnterBound = '1';
            modEl.addEventListener('keydown', function(ev) {
                if (ev.key === 'Enter') { ev.preventDefault(); window.saveReadingRoomCuratorModel(); }
            });
        }
    }

    window.saveReadingRoomCuratorModel = function() {
        var modEl = document.getElementById('settingsReadingRoomCuratorModel');
        var curNote = document.getElementById('settingsReadingRoomCuratorStatus');
        if (!modEl) return;
        fetch('/api/reading-room/settings', {
            method: 'POST',
            headers: pvHeaders(),
            body: JSON.stringify({ curator_model: String(modEl.value || '').trim() }),
        })
            .then(function(r) {
                return r.json().catch(function() { return {}; }).then(function(data) {
                    return { ok: r.ok, data: data };
                });
            })
            .then(function(res) {
                if (!res.ok || !res.data || !res.data.ok) {
                    var msg = (res.data && res.data.error) ? res.data.error : 'Invalid curator model.';
                    if (curNote) curNote.textContent = msg;
                    _rrReportError(msg);
                    return;
                }
                if (typeof clearSettingsError === 'function') clearSettingsError();
                modEl.value = String(res.data.curator_model || '');
                _rrSyncCuratorControl(res.data, res.data.enabled === false);
            })
            .catch(function() {
                var msg = 'Could not save curator model.';
                if (curNote) curNote.textContent = msg;
                _rrReportError(msg);
            });
    };

    var _rrSettingsLoaded = false;

    window.syncReadingRoomSettings = function() {
        var enEl = document.getElementById('settingsReadingRoomEnabled');
        var aiEl = document.getElementById('settingsReadingRoomAi');
        var foEl = document.getElementById('settingsReadingRoomForums');
        var maxEl = document.getElementById('settingsReadingRoomMaxArticles');
        var agEl = document.getElementById('settingsReadingRoomAgents');
        var curEl = document.getElementById('settingsReadingRoomCurator');
        var agSave = document.getElementById('settingsReadingRoomAgentsSave');
        var stEl = document.getElementById('settingsReadingRoomAgentsStatus');
        if (!enEl && !aiEl && !agEl && !foEl && !curEl && !maxEl) return;
        fetch('/api/reading-room/settings', { cache: 'no-store' })
            .then(function(r) { return r.ok ? r.json() : null; })
            .then(function(data) {
                if (!data || !data.ok) return;
                _rrSettingsLoaded = true;
                var off = data.enabled === false;
                if (enEl) enEl.checked = !off;
                if (aiEl) {
                    aiEl.checked = data.ai_publishing !== false;
                    aiEl.disabled = off;
                }
                if (foEl) {
                    foEl.checked = !!data.forums_enabled;
                    foEl.disabled = off;
                }
                if (maxEl) {
                    maxEl.value = String(data.max_articles || 10);
                    maxEl.disabled = off;
                }
                _rrSyncCuratorControl(data, off);
                if (agEl) {
                    if (document.activeElement !== agEl && (!agEl.value || !stEl || !stEl.textContent)) {
                        agEl.value = Array.isArray(data.literary_agents) ? data.literary_agents.join(', ') : '';
                    }
                    agEl.disabled = off;
                    if (!agEl.dataset.rrEnterBound) {
                        agEl.dataset.rrEnterBound = '1';
                        agEl.addEventListener('keydown', function(ev) {
                            if (ev.key === 'Enter') { ev.preventDefault(); window.saveReadingRoomAgents(); }
                        });
                    }
                }
                _rrRenderHandleChips(data.literary_agents, off);
                if (agSave) agSave.disabled = off;
                _rrRenderSourcesSettings(data.sources, off);
                _rrRenderForumSourcesSettings(data);
            })
            .catch(function() {});
    };

    window.saveReadingRoomAgents = function() {
        var agEl = document.getElementById('settingsReadingRoomAgents');
        if (!agEl) return;
        var raw = String(agEl.value || '');
        var handles = raw.split(/[\s,]+/).map(function(s) {
            return s.trim().replace(/^@+/, '').toLowerCase();
        }).filter(Boolean);
        _rrSaveHandlesList(handles);
    };

    window.setReadingRoomSetting = function(key, val) {
        var payload = {};
        if (key === 'curator') payload[key] = String(val || 'auto');
        else if (key === 'forum_sort') payload[key] = String(val || 'hot');
        else if (key === 'max_articles') payload[key] = parseInt(val, 10) || 10;
        else payload[key] = !!val;
        fetch('/api/reading-room/settings', {
            method: 'POST',
            headers: pvHeaders(),
            body: JSON.stringify(payload),
        })
            .then(function(r) { return r.json().catch(function() { return {}; }).then(function(data) { return { ok: r.ok, data: data }; }); })
            .then(function(res) {
                if (!res.ok || !res.data || !res.data.ok) {
                    _rrReportError((res.data && res.data.error) || 'Could not save Inspiration setting.');
                    window.syncReadingRoomSettings();
                    return;
                }
                if (typeof clearSettingsError === 'function') clearSettingsError();
                var data = res.data;
                var navBtn = document.getElementById('navReadingRoomTab');
                var panel = document.getElementById('tab-reading-room');
                var aiEl = document.getElementById('settingsReadingRoomAi');
                var foEl = document.getElementById('settingsReadingRoomForums');
                var maxEl = document.getElementById('settingsReadingRoomMaxArticles');
                var agEl = document.getElementById('settingsReadingRoomAgents');
                var agSave = document.getElementById('settingsReadingRoomAgentsSave');
                var on = data.enabled !== false;
                if (navBtn) navBtn.hidden = !on;
                document.querySelectorAll('.activity-btn[data-tab="reading-room"], .around-card[data-around="reading-room"]').forEach(function(b) { b.hidden = !on; });
                if (panel) panel.hidden = !on;
                if (aiEl) aiEl.disabled = !on;
                if (foEl) foEl.disabled = !on;
                if (maxEl) {
                    maxEl.value = String(data.max_articles || 10);
                    maxEl.disabled = !on;
                }
                _rrSyncCuratorControl(data, !on);
                if (agEl) agEl.disabled = !on;
                if (agSave) agSave.disabled = !on;
                _rrRenderHandleChips(data.literary_agents, !on);
                _rrRenderSourcesSettings(data.sources, !on);
                _rrRenderForumSourcesSettings(data);
                if (!on && typeof currentTab === 'string' && currentTab === 'reading-room' && typeof showTab === 'function') {
                    showTab('overview');
                } else {
                    _rrReloadOpenTab(key);
                }
            })
            .catch(function() {
                _rrReportError('Could not save Inspiration setting.');
                window.syncReadingRoomSettings();
            });
    };

})();
