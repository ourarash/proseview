        // ── Find and replace across the book ─────────────────────────────
        // Renaming a character, or a place, or fixing a spelling everywhere.
        // The server lists every match first (POST /api/replace/preview); the
        // writer unticks what should stay and replaces the rest (apply), and
        // can undo the whole replace afterwards. A file that changed since
        // the preview is left alone and named, never overwritten.
        // Opened from the search results, the scene's ... menu, or Cmd/Ctrl+Shift+H.

        // note: what the last replace or undo did, shown with the next search's count.
        var _replaceState = {preview: null, request: 0, undoId: '', timer: null, busy: false, note: ''};

        function _replaceEl(id) { return document.getElementById(id); }

        function _replaceEsc(s) {
            return String(s == null ? '' : s).replace(/[&<>"']/g, function(c) {
                return {'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c];
            });
        }

        function bookReplaceAvailable() {
            return !window.PROSEVIEW_STATIC;
        }

        function _replaceOptions() {
            return {
                find: _replaceEl('replaceFind').value,
                replace: _replaceEl('replaceWith').value,
                match_case: _replaceEl('replaceMatchCase').checked,
                whole_word: _replaceEl('replaceWholeWord').checked,
                preserve_case: _replaceEl('replacePreserveCase').checked,
                include_frontmatter: _replaceEl('replaceFrontmatter').checked,
                scope: _replaceEl('replaceScope').value,
                within: _replaceState.within || ''
            };
        }

        function _replaceSetStatus(text, isError) {
            var status = _replaceEl('replaceStatus');
            if (!status) return;
            status.textContent = text || '';
            status.classList.toggle('is-error', !!isError);
        }

        function _replacePost(path, body) {
            return fetch(path, {method: 'POST', headers: pvHeaders(), body: JSON.stringify(body)})
                .then(function(r) {
                    return r.json().catch(function() { return {ok: false, error: 'HTTP ' + r.status}; });
                });
        }

        // Opened from a scene, Where also offers that scene and its chapter.
        // The whole manuscript stays the default, as a rename usually is.
        function _replaceSyncScopes() {
            var select = _replaceEl('replaceScope');
            if (!select) return;
            var here = document.documentElement.dataset.view === 'scene' && typeof paths !== 'undefined'
                && typeof curIdx === 'number' ? paths[curIdx] : '';
            _replaceState.within = here || '';
            var chapter = here && here.indexOf('/') >= 0 ? here.slice(0, here.lastIndexOf('/')) : '';
            ['scene', 'chapter'].forEach(function(value) {
                var option = select.querySelector('option[value="' + value + '"]');
                var show = value === 'scene' ? !!here : !!chapter;
                if (show && !option) {
                    option = document.createElement('option');
                    option.value = value;
                    select.appendChild(option);
                }
                if (option && !show) {
                    if (select.value === value) select.value = 'scenes';
                    option.remove();
                    return;
                }
                if (option) option.textContent = value === 'scene' ? 'This scene' : 'This chapter';
            });
        }

        function openBookReplace(prefill) {
            if (!bookReplaceAvailable()) return;
            var dialog = _replaceEl('bookReplaceDialog');
            if (!dialog) return;
            if (typeof _closeSearch === 'function') {
                var palette = _replaceEl('searchPalette');
                if (palette && palette.open) _closeSearch({restoreFocus: false});
            }
            _replaceSyncScopes();
            var find = _replaceEl('replaceFind');
            if (typeof prefill === 'string' && prefill.trim() && prefill.indexOf('\n') === -1) find.value = prefill;
            _replaceState.undoId = '';
            _replaceState.note = '';
            if (typeof pvClearButtonProgress === 'function') {
                pvClearButtonProgress(_replaceEl('replaceApplyBtn'));
                pvClearButtonProgress(_replaceEl('replaceUndoBtn'));
            }
            _replaceEl('replaceUndoBtn').hidden = true;
            if (!dialog.open) dialog.showModal();
            find.focus();
            find.select();
            _replaceSchedulePreview(0);
        }
        window.openBookReplace = openBookReplace;

        function closeBookReplace() {
            var dialog = _replaceEl('bookReplaceDialog');
            if (dialog && dialog.open) dialog.close();
        }
        window.closeBookReplace = closeBookReplace;

        function _replaceSchedulePreview(delay) {
            clearTimeout(_replaceState.timer);
            _replaceState.timer = setTimeout(_replaceRunPreview, delay == null ? 250 : delay);
        }

        function _replaceRunPreview() {
            var opts = _replaceOptions();
            var request = ++_replaceState.request;
            if (!opts.find.trim()) {
                _replaceState.preview = null;
                _replaceRender();
                _replaceSetStatus('Type the word or phrase to find.');
                return;
            }
            _replaceSetStatus('Finding…');
            _replacePost('/api/replace/preview', opts).then(function(data) {
                if (request !== _replaceState.request) return;  // a newer search is under way
                if (!data.ok) {
                    _replaceState.preview = null;
                    _replaceRender();
                    _replaceSetStatus(data.error || 'Could not search the book.', true);
                    return;
                }
                data.files.forEach(function(file) {
                    file.matches.forEach(function(m) { m.keep = true; });
                });
                _replaceState.preview = data;
                _replaceRender();
            }).catch(function() {
                if (request !== _replaceState.request) return;
                _replaceSetStatus('Could not reach Proseview.', true);
            });
        }

        function _replaceKeptCount() {
            var preview = _replaceState.preview;
            if (!preview) return {matches: 0, files: 0};
            var matches = 0, files = 0;
            preview.files.forEach(function(file) {
                var kept = file.matches.filter(function(m) { return m.keep; }).length;
                matches += kept;
                if (kept) files += 1;
            });
            return {matches: matches, files: files};
        }

        function _replaceDisarmConfirm() {
            var applyBtn = _replaceEl('replaceApplyBtn');
            if (applyBtn && applyBtn._pvConfirm) applyBtn._pvConfirm.reset();
        }

        function _replaceSyncSummary() {
            var preview = _replaceState.preview;
            var applyBtn = _replaceEl('replaceApplyBtn');
            var kept = _replaceKeptCount();
            var applyBusy = applyBtn.classList.contains('pv-btn-progress');
            if (!applyBusy) {
                applyBtn.disabled = _replaceState.busy || !kept.matches;
            }
            // An empty Replace with deletes what it finds: say so, and ask twice.
            var deleting = !_replaceEl('replaceWith').value;
            if (!applyBtn._pvConfirm && !applyBusy) {
                applyBtn.textContent = kept.matches
                    ? (deleting ? 'Delete ' : 'Replace ') + kept.matches + (kept.matches === 1 ? ' match' : ' matches')
                    : (deleting ? 'Delete' : 'Replace');
            }
            applyBtn.classList.toggle('is-deleting', deleting && !!kept.matches && !applyBusy);
            var warning = _replaceEl('replaceDeleteWarning');
            if (warning) warning.hidden = !(deleting && kept.matches);
            if (!preview) return;
            var note = _replaceState.note ? _replaceState.note + ' ' : '';
            if (!preview.total) {
                _replaceSetStatus(note + 'No matches left.');
                return;
            }
            var text = preview.total + (preview.total === 1 ? ' match' : ' matches') + ' in '
                + preview.file_count + (preview.file_count === 1 ? ' file' : ' files');
            if (kept.matches !== preview.total) text += ' · ' + kept.matches + ' selected';
            if (preview.truncated) text += ' · only the first ' + preview.files.reduce(function(n, f) { return n + f.matches.length; }, 0) + ' are listed';
            _replaceSetStatus(note + text);
        }

        function _replaceRender() {
            var list = _replaceEl('replaceResults');
            var preview = _replaceState.preview;
            if (!preview || !preview.files.length) {
                list.innerHTML = '';
                list.hidden = true;
                _replaceSyncSummary();
                return;
            }
            var html = '';
            preview.files.forEach(function(file, fi) {
                var kept = file.matches.filter(function(m) { return m.keep; }).length;
                var allKept = kept === file.matches.length;
                html += '<section class="replace-file" data-file="' + fi + '">'
                    + '<div class="replace-file-head">'
                    + '<label class="replace-check"><input type="checkbox" data-file-toggle="' + fi + '"'
                    + (allKept ? ' checked' : '') + ' aria-label="Replace in ' + _replaceEsc(file.path) + '"></label>'
                    + '<button type="button" class="replace-file-name" data-open-file="' + fi + '" title="Open ' + _replaceEsc(file.path) + '">'
                    + _replaceEsc(file.path) + '</button>'
                    + '<span class="replace-file-count">' + file.count + '</span>'
                    + '</div><ol class="replace-matches">';
                file.matches.forEach(function(m, mi) {
                    html += '<li class="replace-match' + (m.keep ? '' : ' is-skipped') + '">'
                        + '<label class="replace-check"><input type="checkbox" data-match="' + fi + ':' + mi + '"'
                        + (m.keep ? ' checked' : '') + ' aria-label="Replace on line ' + m.line + '"></label>'
                        + '<span class="replace-line">' + m.line + '</span>'
                        + '<span class="replace-context">' + _replaceEsc(m.before)
                        + '<del>' + _replaceEsc(m.match) + '</del>'
                        + (m.replacement ? '<ins>' + _replaceEsc(m.replacement) + '</ins>' : '')
                        + _replaceEsc(m.after) + '</span></li>';
                });
                html += '</ol></section>';
            });
            list.innerHTML = html;
            list.hidden = false;
            // A file box half ticked reads as "some of these".
            preview.files.forEach(function(file, fi) {
                var box = list.querySelector('[data-file-toggle="' + fi + '"]');
                var kept = file.matches.filter(function(m) { return m.keep; }).length;
                if (box) box.indeterminate = kept > 0 && kept < file.matches.length;
            });
            _replaceSyncSummary();
        }

        // Edits not yet saved in the page would be overwritten by a replace
        // underneath them (or would overwrite it on their next save).
        function _replaceUnsavedConflict(targets) {
            if (typeof _pmEditMode !== 'undefined' && _pmEditMode && _pmDirty && typeof curIdx !== 'undefined') {
                var openScene = paths[curIdx];
                var hit = _replaceState.preview.files.filter(function(f) { return f.scene_path && f.scene_path === openScene; })[0];
                if (hit && targets.indexOf(hit.path) !== -1) return hit.path;
            }
            if (typeof fileEdit !== 'undefined' && fileEdit && fileEdit.dirty && targets.indexOf(fileEdit.path) !== -1) {
                return fileEdit.path;
            }
            return '';
        }

        function _replaceApply(confirmed) {
            var preview = _replaceState.preview;
            if (!preview || _replaceState.busy) return;
            var applyBtn = _replaceEl('replaceApplyBtn');
            if (!_replaceEl('replaceWith').value && confirmed !== true) {
                var count = _replaceKeptCount().matches;
                if (!count) return;
                pvConfirmInline(applyBtn, 'Confirm delete ' + count + (count === 1 ? ' match' : ' matches'),
                    function() { _replaceApply(true); });
                return;
            }
            var selections = preview.files.map(function(file) {
                return {
                    path: file.path,
                    fingerprint: file.fingerprint,
                    starts: file.matches.filter(function(m) { return m.keep; }).map(function(m) { return m.start; })
                };
            }).filter(function(sel) { return sel.starts.length; });
            if (!selections.length) return;
            var unsaved = _replaceUnsavedConflict(selections.map(function(s) { return s.path; }));
            if (unsaved) {
                _replaceSetStatus('Save or cancel your edits to ' + unsaved + ' first.', true);
                return;
            }
            var body = _replaceOptions();
            body.selections = selections;
            var deleting = !_replaceEl('replaceWith').value;
            _replaceState.busy = true;
            var prog = typeof pvProgressButton === 'function' ? pvProgressButton(applyBtn) : null;
            if (prog) prog.running(deleting ? 'Deleting\u2026' : 'Replacing\u2026');
            _replaceSyncSummary();
            _replaceSetStatus(deleting ? 'Deleting\u2026' : 'Replacing\u2026');
            _replacePost('/api/replace/apply', body).then(function(data) {
                _replaceState.busy = false;
                if (!data.ok) {
                    if (prog) prog.reset();
                    _replaceSyncSummary();
                    _replaceSetStatus(data.error || 'Could not replace.', true);
                    return;
                }
                _replaceState.undoId = data.undo_id || '';
                if (typeof pvClearButtonProgress === 'function') pvClearButtonProgress(_replaceEl('replaceUndoBtn'));
                _replaceEl('replaceUndoBtn').hidden = !_replaceState.undoId;
                var msg = 'Replaced ' + data.replaced + (data.replaced === 1 ? ' match' : ' matches') + ' in '
                    + data.changed.length + (data.changed.length === 1 ? ' file.' : ' files.');
                if (data.conflicts && data.conflicts.length) {
                    msg += ' Left alone because they changed since the search: ' + data.conflicts.join(', ') + '.';
                }
                _replaceState.preview = null;
                _replaceRender();
                _replaceSetStatus(msg, !!(data.conflicts && data.conflicts.length));
                if (prog) prog.ready(deleting ? 'Deleted' : 'Replaced', {holdMs: 950, onDone: _replaceSyncSummary});
                if (typeof sidebarShowToast === 'function') sidebarShowToast(msg);
            }).catch(function() {
                _replaceState.busy = false;
                if (prog) prog.reset();
                _replaceSyncSummary();
                _replaceSetStatus('Could not reach Proseview.', true);
            });
        }

        function _replaceUndo() {
            if (!_replaceState.undoId || _replaceState.busy) return;
            var undoId = _replaceState.undoId;
            var undoBtn = _replaceEl('replaceUndoBtn');
            _replaceState.busy = true;
            var undoProg = typeof pvProgressButton === 'function' ? pvProgressButton(undoBtn) : null;
            if (undoProg) undoProg.running('Undoing\u2026');
            _replacePost('/api/replace/undo', {undo_id: undoId}).then(function(data) {
                _replaceState.busy = false;
                if (!data.ok) {
                    if (undoProg) undoProg.reset();
                    _replaceSetStatus(data.error || 'Could not undo.', true);
                    return;
                }
                _replaceState.undoId = '';
                var msg = 'Undone in ' + data.restored.length + (data.restored.length === 1 ? ' file.' : ' files.');
                if (data.conflicts && data.conflicts.length) {
                    msg += ' Not undone, because they changed again: ' + data.conflicts.join(', ') + '. Scene history still has their earlier versions.';
                }
                _replaceState.note = msg;
                _replaceSetStatus(msg, !!(data.conflicts && data.conflicts.length));
                if (undoProg) {
                    undoProg.ready('Undone', {
                        holdMs: 850,
                        onDone: function() { undoBtn.hidden = true; },
                    });
                } else {
                    undoBtn.hidden = true;
                }
                _replaceSchedulePreview(0);
            }).catch(function() {
                _replaceState.busy = false;
                if (undoProg) undoProg.reset();
                _replaceSetStatus('Could not reach Proseview.', true);
            });
        }

        function _replaceOpenFile(file) {
            closeBookReplace();
            if (file.scene_path && typeof paths !== 'undefined' && paths.indexOf(file.scene_path) !== -1
                    && typeof openSceneModal === 'function') {
                openSceneModal(file.scene_path);
            } else if (typeof previewRepoFile === 'function') {
                previewRepoFile(file.path, {focus: true});
            }
        }

        (function _wireBookReplace() {
            var dialog = _replaceEl('bookReplaceDialog');
            if (!dialog) return;
            ['replaceFind', 'replaceWith'].forEach(function(id) {
                _replaceEl(id).addEventListener('input', function() {
                    _replaceState.note = '';
                    _replaceDisarmConfirm();
                    if (!_replaceState.busy && typeof pvClearButtonProgress === 'function') {
                        pvClearButtonProgress(_replaceEl('replaceApplyBtn'));
                        pvClearButtonProgress(_replaceEl('replaceUndoBtn'));
                    }
                    _replaceSchedulePreview();
                });
                _replaceEl(id).addEventListener('keydown', function(e) {
                    if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) {
                        e.preventDefault();
                        _replaceApply();
                    } else if (e.key === 'Enter') {
                        e.preventDefault();
                        _replaceSchedulePreview(0);
                    }
                });
            });
            ['replaceMatchCase', 'replaceWholeWord', 'replacePreserveCase', 'replaceFrontmatter', 'replaceScope'].forEach(function(id) {
                _replaceEl(id).addEventListener('change', function() {
                    _replaceState.note = '';
                    if (!_replaceState.busy && typeof pvClearButtonProgress === 'function') {
                        pvClearButtonProgress(_replaceEl('replaceApplyBtn'));
                    }
                    _replaceSchedulePreview(0);
                });
            });
            _replaceEl('replaceApplyBtn').addEventListener('click', function() { _replaceApply(); });
            _replaceEl('replaceUndoBtn').addEventListener('click', _replaceUndo);
            _replaceEl('replaceResults').addEventListener('change', function(e) {
                _replaceDisarmConfirm();
                var preview = _replaceState.preview;
                if (!preview) return;
                var t = e.target;
                if (t.dataset.fileToggle != null) {
                    preview.files[+t.dataset.fileToggle].matches.forEach(function(m) { m.keep = t.checked; });
                } else if (t.dataset.match) {
                    var ix = t.dataset.match.split(':');
                    preview.files[+ix[0]].matches[+ix[1]].keep = t.checked;
                } else {
                    return;
                }
                var scroll = _replaceEl('replaceResults').scrollTop;
                _replaceRender();
                _replaceEl('replaceResults').scrollTop = scroll;
            });
            _replaceEl('replaceResults').addEventListener('click', function(e) {
                var btn = e.target.closest('[data-open-file]');
                if (!btn || !_replaceState.preview) return;
                _replaceOpenFile(_replaceState.preview.files[+btn.dataset.openFile]);
            });
            document.addEventListener('keydown', function(e) {
                if ((e.metaKey || e.ctrlKey) && e.shiftKey && !e.altKey && (e.key === 'h' || e.key === 'H')) {
                    if (!bookReplaceAvailable()) return;
                    e.preventDefault();
                    var selected = window.getSelection ? String(window.getSelection()) : '';
                    openBookReplace(selected.length <= 80 ? selected : '');
                }
            });
        })();
