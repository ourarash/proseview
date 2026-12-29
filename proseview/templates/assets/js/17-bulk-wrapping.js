// A centered batch dialog. The server retains the exact scan and undo originals;
// the page submits scene IDs only, never replacement Markdown.
var _bulkWrap = {
    scenes: [], selected: new Set(), results: new Map(), collapsed: new Set(),
    phase: 'choose', scanId: '', batch: null, busy: false, writing: false,
    request: 0, opener: null, currentChapter: '.', message: ''
};

function bulkWrapEl(id) { return document.getElementById(id); }
function bulkWrapNode(tag, className, text) {
    var node = document.createElement(tag);
    if (className) node.className = className;
    if (text != null) node.textContent = text;
    return node;
}
function bulkWrapCount(n, noun) { return n + ' ' + noun + (n === 1 ? '' : 's'); }
function bulkWrapPost(action, body) {
    return fetch('/api/scenes/wrapping/' + action, {method:'POST', headers:pvHeaders(), body:JSON.stringify(body || {})})
        .then(function(r) { return r.json(); }).then(function(data) {
            if (!data.ok) throw new Error(data.error || 'Could not complete this wrapping operation');
            return data;
        });
}

function bulkWrapBlocked(scene) {
    if (typeof _pmViewPath !== 'undefined' && _pmViewPath === scene.path) {
        if (typeof sceneParagraphSourceEditing === 'function' && sceneParagraphSourceEditing()) return 'Paragraph source draft · save or cancel it first';
        if (_pmSaveInFlight || (typeof _sceneWrap !== 'undefined' && _sceneWrap.writing)) return 'Save in progress';
        if (_pmEditMode && _pmDirty) return 'Unsaved draft · save or cancel its edits first';
    }
    if (typeof fileEdit !== 'undefined' && fileEdit && fileEdit.path === scene.repo_path && fileEdit.dirty) return 'Unsaved draft · save or cancel its edits first';
    return '';
}

// chapterKey, from a chapter folder's menu in Files, starts with that
// chapter's scenes chosen, as opening from a scene does.
function openBulkWrapping(opener, chapterKey) {
    if (window.PROSEVIEW_STATIC) return;
    var s = _bulkWrap, dialog = bulkWrapEl('bulkWrappingDialog');
    if (dialog.open || s.writing) return;
    if (typeof closeSceneToolbarMenus === 'function') closeSceneToolbarMenus();
    if (typeof pvClearButtonProgress === 'function') {
        ['bulkWrapScan', 'bulkWrapApply', 'bulkWrapUndo', 'bulkWrapDone'].forEach(function(id) {
            pvClearButtonProgress(bulkWrapEl(id));
        });
    }
    s.opener = opener || document.activeElement;
    s.phase = 'choose'; s.scanId = ''; s.results = new Map(); s.message = '';
    s.scenes = []; s.selected = new Set(); s.busy = true;
    var request = ++s.request;
    var current = document.documentElement.dataset.view === 'scene' && typeof curIdx !== 'undefined' && curIdx >= 0 ? paths[curIdx] : '';
    s.currentChapter = current ? current.split('/').slice(0,-1).join('/') || '.' : '';
    if (chapterKey) { current = chapterKey; s.currentChapter = chapterKey; }
    var width = typeof _sceneWrap !== 'undefined' ? _sceneWrap.width : sourceWrappingConfig.width;
    var select = bulkWrapEl('bulkWrapWidth');
    if (!Array.from(select.options).some(function(o) { return Number(o.value) === width; })) {
        var option = bulkWrapNode('option', '', width + ' columns'); option.value = width; select.appendChild(option);
    }
    select.value = width;
    renderBulkWrapping();
    dialog.showModal();
    bulkWrapPost('catalog').then(function(data) {
        if (request !== s.request || !dialog.open) return;
        s.scenes = data.scenes; s.batch = data.last_batch;
        s.collapsed = new Set();
        s.scenes.forEach(function(scene) {
            if ((!current || scene.chapter_key === s.currentChapter) && !bulkWrapBlocked(scene)) s.selected.add(scene.path);
            if (current && scene.chapter_key !== s.currentChapter) s.collapsed.add(scene.chapter_key);
        });
        s.busy = false; renderBulkWrapping();
        bulkWrapEl('bulkWrapWidth').focus();
    }).catch(function(error) {
        if (request !== s.request) return;
        s.busy = false; s.message = error.message; renderBulkWrapping();
    });
}

function closeBulkWrapping() {
    if (_bulkWrap.writing) return;
    var dialog = bulkWrapEl('bulkWrappingDialog');
    _bulkWrap.request++;
    _bulkWrap.busy = false;
    if (typeof pvClearButtonProgress === 'function') {
        ['bulkWrapScan', 'bulkWrapApply', 'bulkWrapUndo', 'bulkWrapDone'].forEach(function(id) {
            pvClearButtonProgress(bulkWrapEl(id));
        });
    }
    if (dialog.open) dialog.close();
    var opener = _bulkWrap.opener;
    // A scene menu item is hidden again after opening the dialog.
    if (opener && opener.isConnected && opener.getClientRects().length) opener.focus({preventScroll:true});
    else if (document.documentElement.dataset.view === 'scene') bulkWrapEl('sceneMoreBtn').focus({preventScroll:true});
}

function bulkWrapEligible(scene) {
    if (scene.unavailable) return false;
    if (bulkWrapBlocked(scene)) return false;
    if (_bulkWrap.phase === 'choose') return true;
    var result = _bulkWrap.results.get(scene.path);
    return _bulkWrap.phase === 'review' && result && result.status === 'ready';
}

function bulkWrapSetScope(scope) {
    var s = _bulkWrap;
    if (s.busy) return;
    s.selected.clear();
    if (scope !== 'clear') s.scenes.forEach(function(scene) {
        if (bulkWrapEligible(scene) && (scope === 'all' || scene.chapter_key === s.currentChapter)) s.selected.add(scene.path);
    });
    renderBulkWrappingList(); syncBulkWrappingFooter();
}

function bulkWrapSyncChecks() {
    var s = _bulkWrap;
    bulkWrapEl('bulkWrapList').querySelectorAll('[data-bulk-chapter]').forEach(function(box) {
        var scenes = s.scenes.filter(function(scene) { return scene.chapter_key === box.dataset.bulkChapter && bulkWrapEligible(scene); });
        var checked = scenes.filter(function(scene) { return s.selected.has(scene.path); }).length;
        box.checked = scenes.length > 0 && checked === scenes.length;
        box.indeterminate = checked > 0 && checked < scenes.length;
        box.disabled = s.busy || !scenes.length;
    });
    bulkWrapEl('bulkWrapList').querySelectorAll('[data-bulk-scene]').forEach(function(box) {
        box.checked = s.selected.has(box.dataset.bulkScene);
        box.disabled = s.busy || !bulkWrapEligible(s.scenes.find(function(scene) { return scene.path === box.dataset.bulkScene; }));
    });
    syncBulkWrappingFooter();
}

function renderBulkWrappingList() {
    var s = _bulkWrap, list = bulkWrapEl('bulkWrapList');
    list.replaceChildren();
    var groups = new Map();
    s.scenes.filter(function(scene) { return s.phase === 'choose' || s.results.has(scene.path); }).forEach(function(scene) {
        if (!groups.has(scene.chapter_key)) groups.set(scene.chapter_key, []);
        groups.get(scene.chapter_key).push(scene);
    });
    list.removeAttribute('aria-busy');
    if (!s.scenes.length && s.busy) {
        // The shared skeleton, as in History; the status text is for screen readers.
        var skeleton = bulkWrapNode('div', 'reentry-skeleton bulk-wrap-skeleton');
        skeleton.style.padding = '14px 0';
        skeleton.setAttribute('aria-hidden', 'true');
        ['is-title', '', 'is-short', 'is-title', 'is-short'].forEach(function(cls) { skeleton.appendChild(bulkWrapNode('span', cls)); });
        list.append(bulkWrapNode('span', 'sr-only', 'Loading scenes…'), skeleton);
        list.setAttribute('aria-busy', 'true');
    } else if (!s.scenes.length) list.appendChild(bulkWrapNode('p', 'bulk-wrap-empty', 'No manuscript scenes found.'));
    groups.forEach(function(scenes, key) {
        var chapter = bulkWrapNode('section', 'bulk-wrap-chapter');
        var head = bulkWrapNode('div', 'bulk-wrap-chapter-head');
        var title = /^\d+$/.test(scenes[0].chapter) ? 'Chapter ' + scenes[0].chapter : scenes[0].chapter;
        var check = document.createElement('input'); check.type = 'checkbox'; check.dataset.bulkChapter = key; check.setAttribute('aria-label', 'Include chapter ' + title);
        check.onchange = function() {
            scenes.filter(bulkWrapEligible).forEach(function(scene) { if (check.checked) s.selected.add(scene.path); else s.selected.delete(scene.path); });
            bulkWrapSyncChecks();
        };
        var toggle = bulkWrapNode('button', 'bulk-wrap-chapter-toggle'); toggle.type = 'button';
        toggle.appendChild(bulkWrapNode('span', '', title));
        toggle.appendChild(bulkWrapNode('small', '', bulkWrapCount(scenes.length, 'scene')));
        var body = bulkWrapNode('div', 'bulk-wrap-chapter-body'); body.hidden = s.collapsed.has(key);
        toggle.setAttribute('aria-expanded', String(!body.hidden));
        toggle.onclick = function() { body.hidden = !body.hidden; toggle.setAttribute('aria-expanded', String(!body.hidden)); if (body.hidden) s.collapsed.add(key); else s.collapsed.delete(key); };
        head.append(check, toggle); chapter.append(head, body);
        scenes.forEach(function(scene) {
            var result = s.results.get(scene.path), blocked = bulkWrapBlocked(scene);
            var row = bulkWrapNode('div', 'bulk-wrap-scene'); row.dataset.bulkSceneRow = scene.path;
            var top = bulkWrapNode('div', 'bulk-wrap-scene-top');
            var label = bulkWrapNode('label', 'bulk-wrap-scene-label');
            var box = document.createElement('input'); box.type = 'checkbox'; box.dataset.bulkScene = scene.path;
            box.setAttribute('aria-label', 'Include ' + scene.title + ' (' + scene.path + ')');
            box.onchange = function() { if (box.checked) s.selected.add(scene.path); else s.selected.delete(scene.path); bulkWrapSyncChecks(); };
            var name = bulkWrapNode('span', 'bulk-wrap-scene-name');
            name.appendChild(bulkWrapNode('span', '', scene.title)); name.appendChild(bulkWrapNode('small', '', scene.path)); label.append(box, name);
            var status = blocked || (result ? result.status === 'ready' ? bulkWrapCount(result.changed_paragraphs, 'paragraph') + (result.skipped_paragraphs ? ' · ' + result.skipped_paragraphs + ' kept' : '') : result.status === 'unchanged' ? (result.skipped_paragraphs ? 'Kept as written' : 'No changes') : result.status === 'applied' ? 'Rewrapped' : result.status === 'restored' ? 'Restored' : result.status === 'not-applied' ? 'Not included' : result.error : scene.unavailable ? 'Not in the current manuscript' : '');
            top.append(label, bulkWrapNode('span', 'bulk-wrap-scene-status', status)); row.appendChild(top);
            if (result && result.paragraphs && result.paragraphs.length) {
                var details = document.createElement('details'); details.className = 'bulk-wrap-preview';
                details.appendChild(bulkWrapNode('summary', '', 'Preview line changes'));
                details.addEventListener('toggle', function() {
                    if (details.open && details.childElementCount === 1) details.appendChild(buildBulkWrappingPreview(result));
                });
                row.appendChild(details);
            }
            body.appendChild(row);
        });
        list.appendChild(chapter);
    });
    bulkWrapSyncChecks();
}

function buildBulkWrappingPreview(file) {
    var host = bulkWrapNode('div', 'bulk-wrap-preview-body'), version = 'after';
    var tabs = bulkWrapNode('div', 'bulk-wrap-preview-tabs');
    var current = bulkWrapNode('button', '', 'Current'), after = bulkWrapNode('button', '', 'Rewrapped'); current.type = after.type = 'button';
    var source = bulkWrapNode('div', 'bulk-wrap-source');
    function paint() {
        current.setAttribute('aria-pressed', String(version === 'before')); after.setAttribute('aria-pressed', String(version === 'after'));
        source.replaceChildren();
        file.paragraphs.forEach(function(p) {
            var section = bulkWrapNode('section', 'bulk-wrap-source-paragraph');
            section.appendChild(bulkWrapNode('p', '', 'Line ' + (version === 'before' ? p.line : p.preview_line) + ' · ' + p.before.trimEnd().split(/\r?\n/).length + ' → ' + p.after.trimEnd().split(/\r?\n/).length + ' source lines'));
            var pre = document.createElement('pre'), code = document.createElement('code'); code.textContent = p[version]; pre.appendChild(code); section.appendChild(pre); source.appendChild(section);
        });
    }
    current.onclick = function() { version = 'before'; paint(); }; after.onclick = function() { version = 'after'; paint(); };
    tabs.append(current, after, bulkWrapNode('span', '', '0 words changed'));
    host.append(tabs, source); paint(); return host;
}

function syncBulkWrappingFooter() {
    var s = _bulkWrap, selected = s.scenes.filter(function(scene) { return s.selected.has(scene.path) && bulkWrapEligible(scene); });
    var paragraphs = selected.reduce(function(sum, scene) { var r = s.results.get(scene.path); return sum + (r ? r.changed_paragraphs : 0); }, 0);
    bulkWrapEl('bulkWrapStatus').textContent = s.message || (s.busy ? 'Checking scenes…' : bulkWrapCount(selected.length, 'scene') + (s.phase === 'review' ? ' · ' + bulkWrapCount(paragraphs, 'paragraph') + ' · 0 words changed' : ' selected'));
    bulkWrapEl('bulkWrapScan').hidden = s.phase !== 'choose'; bulkWrapEl('bulkWrapScan').disabled = s.busy || !selected.length;
    bulkWrapEl('bulkWrapApply').hidden = s.phase !== 'review'; bulkWrapEl('bulkWrapApply').disabled = s.busy || !selected.length;
    var undoBtn = bulkWrapEl('bulkWrapUndo');
    undoBtn.hidden = !s.batch;
    if (!undoBtn.classList.contains('pv-btn-progress')) {
        undoBtn.disabled = s.busy;
        undoBtn.textContent = s.phase === 'done' ? 'Undo batch' : 'Undo last batch';
    }
    bulkWrapEl('bulkWrapPrevious').hidden = !s.batch || s.phase === 'done';
    bulkWrapEl('bulkWrapPrevious').textContent = s.batch ? 'Previous batch · ' + bulkWrapCount(s.batch.scene_count, 'scene') + ' · ' + s.batch.width + ' columns' : '';
    bulkWrapEl('bulkWrapDone').hidden = s.phase !== 'done'; bulkWrapEl('bulkWrapDone').disabled = s.busy;
    bulkWrapEl('bulkWrapClose').disabled = s.writing;
    bulkWrapEl('bulkWrapWidth').disabled = s.busy;
    ['bulkWrapCurrent','bulkWrapAll','bulkWrapClear'].forEach(function(id) { bulkWrapEl(id).disabled = s.busy || s.phase === 'done' || (id === 'bulkWrapCurrent' && !s.currentChapter); });
    bulkWrapEl('bulkWrapCurrent').hidden = s.phase !== 'choose';
    bulkWrapEl('bulkWrapAll').hidden = s.phase === 'done';
    bulkWrapEl('bulkWrapAll').textContent = s.phase === 'review' ? 'Select all changes' : 'Whole manuscript';
    bulkWrapEl('bulkWrapClear').hidden = s.phase === 'done';
    bulkWrapEl('bulkWrapReselect').hidden = s.phase === 'choose'; bulkWrapEl('bulkWrapReselect').disabled = s.busy;
    ['Choose','Review'].forEach(function(step) { var active = step === 'Choose' ? s.phase === 'choose' : s.phase !== 'choose'; if (active) bulkWrapEl('bulkWrapStep' + step).setAttribute('aria-current','step'); else bulkWrapEl('bulkWrapStep' + step).removeAttribute('aria-current'); });
}

function renderBulkWrapping() { renderBulkWrappingList(); syncBulkWrappingFooter(); }

function scanBulkWrapping() {
    var s = _bulkWrap;
    if (s.busy) return;
    var paths = s.scenes.filter(function(scene) { return s.selected.has(scene.path) && !bulkWrapBlocked(scene); }).map(function(scene) { return scene.path; });
    if (!paths.length) return;
    var request = ++s.request;
    s.busy = true; s.message = 'Scanning ' + bulkWrapCount(paths.length, 'scene') + '…';
    var scanProg = typeof pvProgressButton === 'function' ? pvProgressButton(bulkWrapEl('bulkWrapScan')) : null;
    if (scanProg) scanProg.running('Scanning\u2026');
    renderBulkWrapping();
    bulkWrapPost('scan', {paths:paths, width:Number(bulkWrapEl('bulkWrapWidth').value)}).then(function(data) {
        if (request !== s.request) return;
        if (scanProg) scanProg.reset();
        s.busy = false; s.scanId = data.scan_id; s.phase = 'review'; s.message = '';
        s.results = new Map(data.files.map(function(file) { return [file.path, file]; }));
        s.selected = new Set(data.files.filter(function(file) { return file.status === 'ready'; }).map(function(file) { return file.path; }));
        // The review contains only the requested scenes. Change scope brings
        // back the full catalog without silently expanding this scan.
        s.collapsed.clear(); renderBulkWrapping(); bulkWrapEl(s.selected.size ? 'bulkWrapApply' : 'bulkWrapReselect').focus();
    }).catch(function(error) {
        if (scanProg) scanProg.reset();
        if (request !== s.request) return;
        s.busy = false; s.message = error.message; renderBulkWrapping();
    });
}

function syncBulkWrappingDocuments(touched) {
    if (!touched.length) return Promise.resolve();
    return fetch('/data.json', {cache:'no-store'}).then(function(r) {
        if (!r.ok) throw new Error('The files were saved, but the scene list could not refresh.');
        return r.json();
    }).then(function(data) {
        touched.forEach(function(item) {
            var scene = _bulkWrap.scenes.find(function(s) { return s.path === item.path; });
            if (scene && bulkWrapBlocked(scene)) return;
            if (data.contents && data.contents[item.path] !== undefined) contents[item.path] = data.contents[item.path];
            if (data.meta && data.meta[item.path]) meta[item.path] = data.meta[item.path];
        });
        if (document.documentElement.dataset.view === 'scene' && curIdx >= 0 && touched.some(function(item) { return item.path === paths[curIdx]; }) && !(_pmEditMode && _pmDirty)) {
            updateModal(true);
            if (_pmEditMode && meta[paths[curIdx]]) _pmOpenMtime = meta[paths[curIdx]].mtime;
        }
    });
}

function mutateBulkWrapping(action) {
    var s = _bulkWrap;
    if (s.busy) return;
    var paths = s.scenes.filter(function(scene) { return s.selected.has(scene.path) && bulkWrapEligible(scene); }).map(function(scene) { return scene.path; });
    if (action === 'apply' && (!paths.length || !s.scanId)) return;
    if (action === 'undo' && !s.batch) return;
    // A draft opened as a repository file can also name a selected scene.
    var undoPaths = action === 'undo' ? s.batch.paths : paths;
    var blocked = s.scenes.find(function(scene) { return undoPaths.indexOf(scene.path) !== -1 && bulkWrapBlocked(scene); });
    if (blocked) { s.message = 'Save or cancel the draft of ' + blocked.title + ' first.'; syncBulkWrappingFooter(); return; }
    var actionBtn = bulkWrapEl(action === 'undo' ? 'bulkWrapUndo' : 'bulkWrapApply');
    var prog = typeof pvProgressButton === 'function' ? pvProgressButton(actionBtn) : null;
    var succeeded = false;
    s.busy = s.writing = true; s.message = action === 'undo' ? 'Restoring the original wrapping…' : 'Applying wrapping…';
    if (prog) prog.running(action === 'undo' ? 'Undoing\u2026' : 'Applying\u2026');
    renderBulkWrapping();
    bulkWrapPost(action, action === 'undo' ? {batch_id:s.batch.id} : {scan_id:s.scanId,paths:paths}).then(function(data) {
        succeeded = true;
        if (prog) prog.reset();
        s.batch = data.batch; s.phase = 'done'; s.scanId = ''; s.selected.clear();
        var touched = action === 'undo' ? data.restored : data.changed;
        if (action === 'apply') s.results.forEach(function(row) { if (row.status === 'ready') row.status = 'not-applied'; });
        touched.forEach(function(item) { var row = s.results.get(item.path) || {}; row.status = action === 'undo' ? 'restored' : 'applied'; s.results.set(item.path,row); });
        data.conflicts.forEach(function(item) {
            if (!s.scenes.some(function(scene) { return scene.path === item.path; })) {
                var chapter = item.path.split('/').slice(0,-1).join('/') || '.';
                s.scenes.push({path:item.path, repo_path:'', title:item.path.split('/').pop(), chapter_key:chapter, chapter:chapter === '.' ? 'Manuscript' : chapter, unavailable:true});
            }
            var row = s.results.get(item.path) || {}; row.status = 'error'; row.error = item.reason; s.results.set(item.path,row);
        });
        var count = touched.length;
        s.message = action === 'undo' ? 'Restored the original wrapping in ' + bulkWrapCount(count, 'scene') + '.' : 'Rewrapped ' + bulkWrapCount(count, 'scene') + ' · 0 words changed.';
        if (data.conflicts.length) s.message += ' ' + bulkWrapCount(data.conflicts.length, 'scene') + ' kept as written; see the details above.';
        return syncBulkWrappingDocuments(touched);
    }).catch(function(error) {
        if (prog) prog.reset();
        s.message = error.message;
        // A durable journal is written before the first file. If a response
        // was lost after saving, recover its Undo button from the catalog.
        return bulkWrapPost('catalog').then(function(data) { s.batch = data.last_batch; }).catch(function() {});
    }).finally(function() {
        if (prog) prog.reset();
        s.busy = s.writing = false; renderBulkWrapping();
        if (succeeded && s.phase === 'done' && typeof pvProgressButton === 'function') {
            var doneBtn = bulkWrapEl('bulkWrapDone');
            if (doneBtn) {
                pvProgressButton(doneBtn).ready(action === 'undo' ? 'Restored' : 'Done', {
                    disabled: false,
                    holdMs: 1100,
                    onDone: function() { doneBtn.textContent = 'Done'; },
                });
            }
        }
        if (s.phase === 'done') bulkWrapEl(s.batch ? 'bulkWrapUndo' : 'bulkWrapDone').focus();
    });
}

(function wireBulkWrapping() {
    var dialog = bulkWrapEl('bulkWrappingDialog'); if (!dialog) return;
    bulkWrapEl('bulkWrapClose').onclick = closeBulkWrapping;
    bulkWrapEl('bulkWrapDone').onclick = closeBulkWrapping;
    bulkWrapEl('bulkWrapCurrent').onclick = function() { bulkWrapSetScope('current'); };
    bulkWrapEl('bulkWrapAll').onclick = function() { bulkWrapSetScope('all'); };
    bulkWrapEl('bulkWrapClear').onclick = function() { bulkWrapSetScope('clear'); };
    bulkWrapEl('bulkWrapScan').onclick = scanBulkWrapping;
    bulkWrapEl('bulkWrapApply').onclick = function() { mutateBulkWrapping('apply'); };
    bulkWrapEl('bulkWrapUndo').onclick = function() { mutateBulkWrapping('undo'); };
    function resetScope() {
        if (_bulkWrap.busy) return;
        _bulkWrap.phase = 'choose'; _bulkWrap.scanId = ''; _bulkWrap.results.clear(); _bulkWrap.message = '';
        renderBulkWrapping();
    }
    bulkWrapEl('bulkWrapWidth').onchange = resetScope;
    bulkWrapEl('bulkWrapReselect').onclick = resetScope;
    dialog.addEventListener('cancel', function(e) { e.preventDefault(); closeBulkWrapping(); });
    dialog.addEventListener('keydown', function(e) { e.stopPropagation(); });
    document.addEventListener('keydown', function(e) {
        if (!dialog.open || e.key !== 'Escape') return;
        e.preventDefault(); e.stopImmediatePropagation(); closeBulkWrapping();
    }, true);
})();
