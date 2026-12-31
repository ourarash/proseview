
// The file the History tab is about: the open scene, or the note or other
// file being previewed. Hidden files such as .proseview.yaml keep no history.
function sceneHistoryTarget() {
    const view = document.documentElement.dataset.view;
    if (view === 'file') {
        const route = typeof parseHashRoute === 'function' ? parseHashRoute() : null;
        const path = route && route.kind === 'file' ? route.arg : '';
        if (!path || path.split('/').some(part => part.startsWith('.'))) return null;
        return path;
    }
    // The versions stay listed beside the one being compared.
    if (view === 'diff') return diffHistoryPath();
    return view === 'scene' && paths[curIdx] ? paths[curIdx] : null;
}

function renderSceneHistoryPane() {
    const target = sceneHistoryTarget();
    const container = document.getElementById("historyListContent");
    const name = document.getElementById("sceneHistoryTargetName");
    const clear = document.getElementById("sceneHistoryClearBtn");
    if (name) name.textContent = target ? target.split('/').pop() : '';
    if (clear) clear.hidden = !target;
    if (!target) {
        if (container) container.innerHTML = '<div class="history-empty">Proseview keeps no history for this file.</div>';
        return;
    }
    loadSceneHistory(target);
}

function loadSceneHistory(scenePath) {
    if (scenePath !== sceneHistoryTarget() && sceneHistoryTarget()) return;
    fetch(`/api/scene/history?path=${encodeURIComponent(scenePath)}`)
        .then(res => res.json())
        .then(data => {
            if (scenePath !== sceneHistoryTarget()) return;
            if (!data.ok) {
                console.error("Failed to load history:", data.error);
                return;
            }
            const container = document.getElementById("historyListContent");
            if (!container) return;
            
            
            
            let html = "";
            if (data.is_git_repo && !data.git_ignored) {
                html += `<div style="padding: 12px 16px; color: var(--text-muted); font-size: 13px; font-style: italic;">
                    Proseview creates local backups when you save. To keep your Git repository clean, we recommend adding <code>.proseview/backups/</code> to your <code>.gitignore</code>.
                </div>`;
            }
            
            if (data.history.length === 0) {
                const gitNote = data.is_git_repo ? `<br><br><span style="font-size: 11px;">Note: These are temporary, local snapshots and do not replace Git commits.</span>` : ``;
                container.innerHTML = html + `<div style="padding: 24px 16px; color: var(--text-muted); text-align: center; font-size: 13px; line-height: 1.5;">
                    <div style="margin-bottom: 8px;">No local backups found.</div>
                    File history is generated automatically when you save changes or apply AI edits.${gitNote}
                </div>`;
                return;
            }
            const escapeAttr = v => String(v == null ? '' : v).replace(/[&<>"']/g, c => '&#' + c.charCodeAt(0) + ';');
            data.history.forEach(item => {
                const date = new Date(item.timestamp);
                const timeStr = date.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' });
                const dateStr = date.toLocaleDateString();
                
                html += `
                    <div class="history-item" role="button" tabindex="0" data-scene-path="${escapeAttr(scenePath)}" data-file-ts="${escapeAttr(item.file_ts)}">
                        <div class="history-item-header">
                            <span class="history-item-time">${timeStr} <span style="font-size: 11px; font-weight: normal; color: var(--text-muted);">${dateStr}</span></span>
                            <span class="history-item-source">${escapeAttr(item.source)}</span>
                        </div>
                        <div class="history-item-details">
                            <span>${escapeAttr(item.diff_summary)}</span>
                            <span>${escapeAttr(item.word_count)} words</span>
                        </div>
                    </div>
                `;
            });
            container.innerHTML = html;
            if (!container.dataset.historyClickBound) {
                container.dataset.historyClickBound = '1';
                container.addEventListener('click', ev => {
                    const row = ev.target.closest('.history-item[data-scene-path][data-file-ts]');
                    if (row && container.contains(row)) openDiffModal(row.dataset.scenePath, row.dataset.fileTs);
                });
                container.addEventListener('keydown', ev => {
                    if (ev.key !== 'Enter' && ev.key !== ' ') return;
                    const row = ev.target.closest('.history-item[data-scene-path][data-file-ts]');
                    if (!row || !container.contains(row)) return;
                    ev.preventDefault();
                    openDiffModal(row.dataset.scenePath, row.dataset.fileTs);
                });
            }
        })
        .catch(err => console.error("History fetch error:", err));
}

let currentDiffScene = null;
let currentDiffTs = null;

let currentDiffMode = 'inline';
let currentDiffContext = 'changes';
let currentDiffRaw = false;
let _diffChangeAt = -1;
let _diffLoadSeq = 0;
//: The file open as a page, with its comparison scope and optional plan origin.
let _diffPage = null;
//: What the last load answered, so a change is taken from the diff on screen.
let _diffShown = null;
let _diffPendingIndexFocus = null;
//: Where each diff was left, so Back from the editor returns to the same change.
const _diffPlaces = {};

function _diffPageKey(page) {
    if (page.kind === 'plan') return 'plan/' + (page.staged ? 'staged/' : 'changes/') + page.path;
    return page.kind + '/' + (page.kind === 'history' ? page.ts + '/' : '') + page.path;
}

function diffPageTarget(arg) {
    const parts = String(arg || '').split('/');
    const kind = parts.shift();
    if (['changes', 'staged', 'history', 'plan'].indexOf(kind) < 0) return null;
    const ts = kind === 'history' ? parts.shift() : '';
    const scope = kind === 'plan' ? parts.shift() : '';
    if (kind === 'plan' && scope !== 'staged' && scope !== 'changes') return null;
    const path = parts.join('/');
    return path ? {kind: kind, path: path, ts: ts, staged: scope === 'staged'} : null;
}

function _diffPageIsOpen() {
    return !!_diffPage && document.documentElement.dataset.view === 'diff';
}

function diffHistoryPath() {
    return _diffPageIsOpen() && _diffPage.kind === 'history' ? _diffPage.path : null;
}

// Open a diff in the main area, where a scene or a file would be. Stepping from
// one file to the next replaces the address, so Back leaves the diff.
function openDiffPage(target, options) {
    options = options || {};
    if (guardDirtySceneNavigation()) {
        showUnsavedDialog({onContinue: () => openDiffPage(target, options)});
        return;
    }
    const root = document.documentElement;
    const from = root.dataset.view;
    const enterPlan = target.kind === 'plan' && (from !== 'diff' || _diffPage?.kind !== 'plan');
    if (from !== 'diff') {
        saveActiveScrollPosition();
        // Draw it afresh: a diff left on a hidden page has lost its place.
        _diffShown = null;
    }
    _diffPage = target;
    _diffPendingIndexFocus = null;
    if (options.route !== false) {
        routeToHash('/diff/' + encodeURIComponent(_diffPageKey(target)), from !== 'diff' || enterPlan);
        if (target.planReturn) {
            history.replaceState({...history.state, planDiffReturn: target.planReturn}, '');
        }
        if (target.reviewPaths || history.state?.scReviewPaths) {
            history.replaceState({...history.state, scReviewPaths: target.reviewPaths || null}, '');
        }
    } else if (target.kind === 'plan') {
        target.planReturn = history.state?.planDiffReturn;
    } else if (target.kind === 'changes' || target.kind === 'staged') {
        const reviewPaths = history.state?.scReviewPaths;
        if (reviewPaths?.includes(target.path)) target.reviewPaths = reviewPaths;
    }
    if (from === 'scene' && !closeSceneModal({route: false})) return;
    if (from === 'file' && typeof fileEditActive === 'function' && fileEditActive()) unmountFileEditor();
    root.dataset.view = 'diff';
    const show = () => {
        if (_diffPage !== target) return;
        const review = document.querySelector('.diff-review');
        review.removeAttribute('style');
        review.setAttribute('role', 'region');
        review.removeAttribute('aria-modal');
        document.getElementById('diffModalOverlay').hidden = true;
        document.getElementById('diff-panel').appendChild(review);
        if (target.kind === 'history') _showHistoryDiff(target.path, target.ts);
        else scShowDiffPage(target, options.indexActionAt);
    };
    // A page opened at a diff is routed before the rest of it has loaded.
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', show, {once: true});
    else show();
    if (typeof closeSidebarIfCovering === 'function') closeSidebarIfCovering();
}

function _leaveDiffPage() {
    if (routeHistoryIndex > 0) {
        history.back();
        return;
    }
    delete document.documentElement.dataset.view;
    showTab('overview');
}

// A page with nothing to compare: the file was committed, discarded or staged
// while it was open.
function showDiffPageNote(title, text, actions, files) {
    _diffLoadSeq += 1;
    _diffShown = null;
    document.getElementById("diffModalTitle").textContent = title;
    document.getElementById("diffModalSubtitleText").textContent = '';
    const note = document.createElement('p');
    note.className = 'pd-note';
    note.textContent = text;
    document.getElementById("diffModalContent").replaceChildren(note);
    _clearDiffIndexSelection();
    _renderDiffModalActions(actions || []);
    _syncDiffFileNav(files);
    _syncDiffTools(null);
}
//: Re-opens whatever the modal is currently showing, so the inline/split, raw
//: and "show entire file" toggles work the same for history and for a conflict.
let currentDiffReopen = null;
let _diffModalOpener = null;
let _diffModalController = null;
const _diffIndexSelected = new Set();
let _diffIndexAnchor = '';

function syncDiffModalModeUI(mode, raw, showFull) {
    document.getElementById("diffToggleInline")?.classList.toggle("active", mode === "inline");
    document.getElementById("diffToggleSideBySide")?.classList.toggle("active", mode === "side-by-side");
    const showFullBox = document.getElementById("diffShowFull");
    if (showFullBox) showFullBox.checked = !!showFull;
    const rawBox = document.getElementById("diffRaw");
    if (rawBox) rawBox.checked = !!raw;
}
window.syncDiffModalModeUI = syncDiffModalModeUI;

function toggleDiffContext() {
    const showFull = document.getElementById("diffShowFull").checked;
    if (_diffModalController && typeof _diffModalController.setContext === 'function') {
        _diffModalController.setContext(showFull ? 'full' : 'changes');
        return;
    }
    currentDiffContext = showFull ? 'full' : 'changes';
    if (currentDiffReopen) currentDiffReopen();
}

function toggleDiffRaw() {
    const raw = document.getElementById("diffRaw").checked;
    if (_diffModalController && typeof _diffModalController.setRaw === 'function') {
        _diffModalController.setRaw(raw);
        return;
    }
    currentDiffRaw = raw;
    if (currentDiffReopen) currentDiffReopen();
}

function setDiffMode(mode) {
    if (_diffModalController && typeof _diffModalController.setMode === 'function') {
        _diffModalController.setMode(mode);
        return;
    }
    if (currentDiffMode === mode) return;
    currentDiffMode = mode;
    if (currentDiffReopen) currentDiffReopen();
}

// Two columns of prose don't fit a phone, so it always reads inline.
function _diffIsNarrow() {
    return document.documentElement.classList.contains('pv-phone') || window.matchMedia('(max-width: 700px)').matches;
}

// Which side of the diff is the file on disk: the one a change is put into.
function _diffDiskSide() {
    return _diffPage && _diffPage.kind === 'history' ? 'old' : 'new';
}

const _DIFF_ICONS = {
    restore: '<path d="M9 14 4 9l5-5"/><path d="M4 9h10a6 6 0 0 1 0 12h-3"/>',
    right: '<path d="M5 12h14"/><path d="m13 6 6 6-6 6"/>',
    left: '<path d="M19 12H5"/><path d="m11 18-6-6 6-6"/>',
    edit: '<path d="M17 3a2.8 2.8 0 1 1 4 4L7.5 20.5 2 22l1.5-5.5L17 3z"/>',
    stage: '<path d="M12 5v14M5 12h14"/>',
    unstage: '<path d="M5 12h14"/>',
};

function _diffActionButton(icon, label, onClick) {
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'pd-act has-tip';
    btn.dataset.tip = label;
    btn.setAttribute('data-tip-always', '');
    btn.setAttribute('aria-label', label);
    btn.innerHTML = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' + _DIFF_ICONS[icon] + '</svg>';
    btn.addEventListener('click', event => { event.stopPropagation(); onClick(btn); });
    return btn;
}

function _diffIndexRows() {
    return Array.from(document.querySelectorAll('#diffModalContent [data-change]:has(.pd-index-act)'));
}

function _selectedDiffIndexRows() {
    return _diffIndexRows().filter(row => _diffIndexSelected.has(row.dataset.change));
}

function _syncDiffIndexSelection() {
    const bar = document.getElementById('diffIndexSelection');
    document.getElementById('diffDiscardSelected')._pvConfirmPop?.close(false);
    bar.querySelector('[role="status"]').textContent = _diffIndexSelected.size + ' selected';
    bar.hidden = !_diffIndexSelected.size;
    _diffIndexRows().forEach(row => {
        const selected = _diffIndexSelected.has(row.dataset.change);
        row.classList.toggle('is-selected', selected);
        row.querySelector('.pd-index-select').checked = selected;
    });
}

function _clearDiffIndexSelection(restoreFocus) {
    if (restoreFocus && document.activeElement.closest('#diffIndexSelection')) {
        document.querySelector('#diffModalContent .pd-index-select:checked')?.focus({preventScroll: true});
    }
    _diffIndexSelected.clear();
    _diffIndexAnchor = '';
    _syncDiffIndexSelection();
}

function _diffIndexSelectionOwnsEscape(target) {
    return _diffIndexSelected.size > 0 && !!target?.closest?.('#diffModalContent, #diffIndexSelection');
}

function _toggleDiffIndexRange(row, range) {
    const id = row.dataset.change;
    if (range && _diffIndexAnchor) {
        const ids = _diffIndexRows().map(change => change.dataset.change);
        const from = ids.indexOf(_diffIndexAnchor), to = ids.indexOf(id);
        if (from >= 0 && to >= 0) {
            ids.slice(Math.min(from, to), Math.max(from, to) + 1).forEach(change => _diffIndexSelected.add(change));
            _syncDiffIndexSelection();
            return;
        }
    }
    if (_diffIndexSelected.has(id)) _diffIndexSelected.delete(id);
    else _diffIndexSelected.add(id);
    _diffIndexAnchor = id;
    _syncDiffIndexSelection();
}

function _handleDiffIndexKeys(event) {
    if (event.key === 'Escape' && _diffIndexSelectionOwnsEscape(event.target)) {
        _clearDiffIndexSelection(true);
    } else if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 'a'
            && event.target.closest('.pd-index-select, .pd-index-act, #diffIndexSelection')) {
        _diffIndexRows().forEach(row => _diffIndexSelected.add(row.dataset.change));
        _syncDiffIndexSelection();
    } else {
        return;
    }
    event.preventDefault();
    event.stopPropagation();
}

// Actions beside each change. Split points the restore arrow the way the text goes.
function _addDiffActions(can) {
    if (!_diffPageIsOpen() || (!can.take && !can.edit && !can.indexAction)) return;
    const history = _diffPage.kind === 'history';
    const split = !!document.querySelector('#diffModalContent :is(.pd-split, .diff-side-by-side)');
    const arrow = split ? (history ? 'left' : 'right') : 'restore';
    document.querySelectorAll('#diffModalContent [data-change]').forEach((row, index) => {
        const box = document.createElement('span');
        box.className = 'pd-acts';
        if (can.take) box.appendChild(_diffActionButton(arrow, history ? 'Bring back this version of the text' : 'Restore the text from before', btn => takeDiffChange(row, btn)));
        if (can.edit) box.appendChild(_diffActionButton('edit', 'Edit here', () => editDiffChange(row)));
        if (can.indexAction) {
            const {icon, label, run} = can.indexAction;
            const select = document.createElement('input');
            select.type = 'checkbox';
            select.className = 'pd-index-select';
            select.setAttribute('aria-label', 'Select change ' + (index + 1));
            select.addEventListener('click', event => _toggleDiffIndexRange(row, event.shiftKey));
            (row.tagName === 'TR' ? box : row).prepend(select);
            const button = _diffActionButton(icon, label, () => run([row]));
            button.classList.add('pd-index-act');
            box.appendChild(button);
        }
        (row.tagName === 'TR' ? row.lastElementChild : row).appendChild(box);
    });
    if (can.indexAction) {
        const submit = document.getElementById('diffIndexSelectedAction');
        submit.textContent = can.indexAction.selectedLabel;
        submit.onclick = () => can.indexAction.run(_selectedDiffIndexRows());
        const discard = document.getElementById('diffDiscardSelected');
        discard.hidden = !can.indexAction.discard;
        discard.onclick = () => can.indexAction.discard?.(discard, _selectedDiffIndexRows());
        document.querySelectorAll('#diffIndexSelection button').forEach(button => { button.disabled = false; });
        _syncDiffIndexSelection();
    }
}

function takeDiffChange(row, button) {
    if (!_diffShown || !_diffPageIsOpen()) return;
    const shown = _diffShown;
    document.querySelectorAll('#diffModalContent .pd-act').forEach(el => { el.disabled = true; });
    _postDiffTake(_diffPage, shown, {change: row.dataset.change}).then(data => {
        if (data.ok) _diffUndoToast(data.undo, shown.scene);
        else sidebarShowToast(data.error || 'Could not restore this change.', true);
        _diffFileChanged(shown.scene);
    });
}

function _postDiffTake(page, shown, selection) {
    return _diffPost('/api/diff/take', {
        source: page.kind, path: page.path, timestamp: page.ts,
        view: shown.view, key: shown.key, ...selection,
    });
}

function _diffPost(url, payload) {
    return fetch(url, {method: 'POST', headers: pvHeaders(), body: JSON.stringify(payload)})
        .then(res => res.json())
        .catch(() => ({ok: false, error: 'Could not reach Proseview, so nothing was replaced.'}));
}

function _diffFileChanged(scene) {
    if (scene) _scenesChangedOnDisk[scene] = true;
    if (_diffPageIsOpen() && currentDiffReopen) currentDiffReopen({force: true});
    if (typeof refreshSourceControl === 'function') refreshSourceControl({force: true});
}

function _diffUndoToast(undo, scene, message = 'Restored.') {
    sidebarShowToast(message + ' ');
    const button = document.createElement('button');
    button.type = 'button';
    button.className = 'sidebar-toast-action';
    button.textContent = 'Undo';
    button.addEventListener('click', () => {
        button.disabled = true;
        _diffPost('/api/diff/undo', {undo: undo}).then(data => {
            sidebarShowToast(data.ok ? 'Undone.' : (data.error || 'Could not undo.'), !data.ok);
            _diffFileChanged(scene);
        });
    });
    document.getElementById('sidebarFileToast').appendChild(button);
}

// Open the file in its own editor with the caret in this paragraph. Back
// returns to the diff, at this change.
function editDiffChange(row) {
    const page = _diffPage;
    const line = parseInt(row.dataset[_diffDiskSide() + 'Line'], 10) || 1;
    const field = String(row.dataset.change).startsWith('f:');
    const at = _diffChanges().indexOf(row.closest('.pd-change') || row);
    // A scroll still settling must save this change too, not the last one stepped to.
    _diffChangeAt = at;
    _rememberDiffPlace();
    const scene = _diffShown && _diffShown.scene;
    if (scene) {
        // Its saved scroll position would win over the paragraph.
        try { sessionStorage.removeItem(VIEW_SCROLL_STORAGE_PREFIX + '/scene/' + scene); } catch (e) {}
        if (!openSceneModal(scene)) return;
        // Just restored something? Edit the text as it is now, not as it was.
        const started = Date.now();
        (function whenFresh() {
            if (document.documentElement.dataset.view !== 'scene' || paths[curIdx] !== scene) return;
            if (_scenesChangedOnDisk[scene] && Date.now() - started < 5000) setTimeout(whenFresh, 60);
            else _editSceneAtLine(field ? 0 : line, 0);
        })();
        return;
    }
    previewRepoFile(page.path).then(node => {
        if (!node || !fileEditAllowed(node)) return;
        startFileEdit(page.path);
        _editFileAtLine(page.path, line, field, 0);
    });
}

function _editSceneAtLine(line, attempt) {
    const blocks = typeof _sceneBlocks === 'function' ? _sceneBlocks() : [];
    if (!blocks.length) {
        if (attempt < 20) setTimeout(() => _editSceneAtLine(line, attempt + 1), 60);
        return;
    }
    let index = 0;
    blocks.forEach((block, i) => {
        const start = parseInt(block.dom.dataset && block.dom.dataset.line, 10);
        if (line && start <= line) index = i;
    });
    // The phone has its own short editor, opened from the paragraph.
    const phone = document.documentElement.classList.contains('pv-phone');
    if (!phone && !_pmEditMode) toggleSceneEdit();
    if (!line) return;
    const block = _sceneBlocks()[index];
    if (!block) return;
    if (!phone) {
        try {
            const inside = _pmView.state.doc.resolve(_pmView.posAtDOM(block.dom, 0));
            _pmView.dispatch(_pmView.state.tr.setSelection(window._PM.TextSelection.near(inside)));
        } catch (e) {}
    }
    // Opening a scene settles its scroll for a moment; land after that.
    setTimeout(() => {
        const now = (_sceneBlocks()[index] || block).dom;
        now.scrollIntoView({block: 'center'});
        if (typeof flashElements === 'function') flashElements(now);
    }, 300);
}

function _editFileAtLine(path, line, field, attempt) {
    if (!fileEditActive() || fileEdit.path !== path) {
        if (attempt < 40) setTimeout(() => _editFileAtLine(path, line, field, attempt + 1), 60);
        return;
    }
    const area = fileEdit.textarea;
    const header = fileEdit.mode === 'yaml' ? 0 : String(fileEdit.frontmatter || '').split('\n').length - 1;
    if (field) return;
    if (area && area.isConnected) {
        const lines = area.value.split('\n');
        const start = lines.slice(0, Math.max(0, line - header - 1)).join('\n').length + (line - header > 1 ? 1 : 0);
        area.focus();
        area.setSelectionRange(start, start);
        area.scrollIntoView({block: 'nearest'});
        const height = parseFloat(getComputedStyle(area).lineHeight) || 20;
        area.scrollTop = Math.max(0, (line - header - 5) * height);
        return;
    }
    // The rich editor has no line numbers: find the paragraph by its words.
    const bare = text => String(text || '').replace(/[^\p{L}\p{N}]+/gu, '').toLowerCase();
    const wanted = bare(fileEdit.original.split('\n')[line - header - 1]).slice(0, 60);
    const nodes = Array.from(document.querySelectorAll('#filePreviewBody .ProseMirror > *'));
    const target = wanted && nodes.find(el => bare(el.textContent).indexOf(wanted) >= 0);
    if (!target) return;
    target.scrollIntoView({block: 'center'});
    if (typeof flashElements === 'function') flashElements(target);
    const range = document.createRange();
    range.selectNodeContents(target);
    range.collapse(true);
    const selection = window.getSelection();
    selection.removeAllRanges();
    selection.addRange(range);
}

function diffViewOptions() {
    return {
        mode: _diffIsNarrow() ? 'inline' : currentDiffMode,
        context: currentDiffContext,
        raw: currentDiffRaw ? '1' : '',
    };
}

function _diffChanges() {
    return Array.from(document.querySelectorAll('#diffModalContent :is(.pd-change, tr[data-change])'));
}

function stepDiffChange(step) {
    const all = _diffChanges();
    if (!all.length) return;
    _diffChangeAt = Math.max(0, Math.min(all.length - 1, _diffChangeAt + step));
    all.forEach((el, i) => el.classList.toggle('is-current', i === _diffChangeAt));
    all[_diffChangeAt].scrollIntoView({block: 'center'});
    _syncDiffChangeNav(all.length);
    _rememberDiffPlace();
}

function _focusDiffIndexActionAt(index) {
    const buttons = document.querySelectorAll('#diffModalContent .pd-index-act');
    const next = buttons[index] || buttons[0];
    if (!next) return;
    _diffChangeAt = _diffChanges().indexOf(next.closest('.pd-change, tr[data-change]'));
    if (_diffChangeAt >= 0) stepDiffChange(0);
    next.focus({preventScroll: true});
    next.scrollIntoView({block: 'nearest'});
}

function _rememberDiffPlace() {
    if (!_diffPageIsOpen() || !_diffShown) return;
    _diffPlaces[_diffPageKey(_diffPage)] = {top: document.getElementById('diffModalContent').scrollTop, at: _diffChangeAt};
}

// Coming back to a diff, or reloading it after a change, stays where it was.
function _restoreDiffPlace() {
    const place = _diffPageIsOpen() && _diffPlaces[_diffPageKey(_diffPage)];
    const content = document.getElementById('diffModalContent');
    content.scrollTop = place ? place.top : 0;
    const all = _diffChanges();
    if (!place || place.at < 0 || !all.length) return;
    _diffChangeAt = Math.min(place.at, all.length - 1);
    all[_diffChangeAt].classList.add('is-current');
    _syncDiffChangeNav(all.length);
}

function _syncDiffChangeNav(total) {
    document.getElementById("diffChangeNav").hidden = !total;
    document.getElementById("diffChangeLabel").textContent = _diffChangeAt < 0
        ? total + (total === 1 ? ' change' : ' changes')
        : (_diffChangeAt + 1) + ' of ' + total;
    document.getElementById("diffPrevChange").disabled = _diffChangeAt <= 0;
    document.getElementById("diffNextChange").disabled = _diffChangeAt >= total - 1;
}

// The word counts describe the prose view; raw has none.
function _syncDiffTools(data, sides, opts) {
    opts = opts || {};
    const content = document.getElementById("diffModalContent");
    const prose = content.querySelector('.pd');
    content.classList.toggle('is-prose', !!content.querySelector('.pd, .pd-note'));
    const narrow = _diffIsNarrow();
    const has = !!data && !data.binary;
    document.getElementById("diffModeGroup").hidden = (opts.showMode === false) || narrow || (!has && opts.showMode !== true);
    document.getElementById("diffFullControl").hidden = (opts.showFull === false) || !has;
    document.getElementById("diffRawControl").hidden = (opts.showRaw === false) || !has || !data.markdown;
    const hideWrapBtn = document.getElementById("diffHideWrapBtn");
    if (hideWrapBtn && !opts.keepWrapToggle) hideWrapBtn.hidden = true;
    const words = document.getElementById("diffWordCount");
    words.hidden = !prose || !prose.dataset.added;
    if (prose?.dataset.breaksOnly) {
        words.textContent = '\u00b7 Paragraph breaks only';
    } else if (!words.hidden) {
        words.innerHTML = '<b></b> <i></i> words';
        words.children[0].textContent = '+' + prose.dataset.added;
        words.children[1].textContent = '\u2212' + prose.dataset.cut;
    }
    if (sides) content.querySelectorAll('[data-diff-side]').forEach(el => { el.textContent = sides[el.dataset.diffSide]; });
    content.querySelector('[data-diff-raw]')?.addEventListener('click', () => {
        const rawBox = document.getElementById("diffRaw");
        if (rawBox) rawBox.checked = true;
        toggleDiffRaw();
    });
    _diffChangeAt = -1;
    _syncDiffChangeNav(_diffChanges().length);
}

function _syncDiffFileNav(files) {
    document.getElementById("diffFileNav").hidden = !files || files.total < 2;
    if (!files) return;
    document.getElementById("diffFileLabel").textContent = 'File ' + (files.index + 1) + ' of ' + files.total;
    const prev = document.getElementById("diffPrevFile");
    const next = document.getElementById("diffNextFile");
    prev.disabled = files.index <= 0;
    next.disabled = files.index >= files.total - 1;
    prev.onclick = () => files.go(files.index - 1);
    next.onclick = () => files.go(files.index + 1);
}

function _renderDiffModalActions(actions, owner) {
    const customBox = document.getElementById("diffModalCustomActions");
    const cancelBtn = document.getElementById("diffModalCancelBtn");
    const restoreBtn = document.getElementById("diffModalRestoreBtn");
    const overwriteBtn = document.getElementById("diffModalOverwriteBtn");
    if (!customBox) return;
    // Refreshing the same file must not cancel a Discard waiting for its second click.
    if (owner && customBox.dataset.owner === owner && customBox.querySelector('.pv-confirm-armed')) return;
    customBox.dataset.owner = owner || '';
    if (Array.isArray(actions)) {
        if (cancelBtn) cancelBtn.hidden = true;
        if (restoreBtn) restoreBtn.hidden = true;
        if (overwriteBtn) overwriteBtn.hidden = true;
        customBox.hidden = false;
        customBox.innerHTML = '';
        actions.forEach(function(spec) {
            if (!spec) return;
            const btn = document.createElement('button');
            btn.type = 'button';
            btn.className = spec.className || 'editor-btn';
            btn.textContent = spec.label || '';
            btn.disabled = !!spec.disabled;
            if (spec.indexFile) btn.dataset.diffIndexFile = '';
            if (spec.title) btn.title = spec.title;
            btn.addEventListener('click', function() {
                if (typeof spec.onClick === 'function') spec.onClick(btn);
            });
            customBox.appendChild(btn);
        });
    } else {
        customBox.hidden = true;
        customBox.innerHTML = '';
        if (cancelBtn) cancelBtn.hidden = false;
    }
}

function openCustomDiffModal(config) {
    config = config || {};
    _clearDiffIndexSelection();
    const overlay = document.getElementById("diffModalOverlay");
    const review = document.querySelector('.diff-review');
    if (overlay && review && !overlay.contains(review)) {
        overlay.appendChild(review);
        review.setAttribute('role', 'dialog');
        review.setAttribute('aria-modal', 'true');
    }
    const wasHidden = overlay && overlay.hidden;
    if (review && wasHidden) review.removeAttribute('style');
    if (wasHidden) {
        _diffModalOpener = config.opener || (document.activeElement && document.activeElement !== document.body ? document.activeElement : null);
    }
    _diffModalController = config;
    if (overlay) {
        overlay.classList.toggle('is-quote-comparison', !!config.quoteComparison);
    }
    document.getElementById("diffModalTitle").textContent = config.title || 'Review Changes';
    document.getElementById("diffModalSubtitleText").textContent = config.subtitle || '';
    const words = document.getElementById("diffWordCount");
    if (words) words.hidden = true;
    const hideWrapBtn = document.getElementById("diffHideWrapBtn");
    if (hideWrapBtn) hideWrapBtn.hidden = true;
    const actions = Array.isArray(config.actions)
        ? config.actions
        : [{label: 'Close', className: 'editor-btn', onClick: () => closeDiffModal()}];
    _renderDiffModalActions(actions);
    _syncDiffFileNav(config.files || null);
    const content = document.getElementById("diffModalContent");
    if (config.resetContent !== false && content) {
        content.classList.remove('is-prose');
        content.innerHTML = '<div style="padding: 24px; text-align: center; color: var(--text-muted);">Loading diff...</div>';
    }
    if (overlay) overlay.hidden = false;
    syncDiffModalModeUI(config.mode || currentDiffMode, !!config.raw, !!config.showFull);
    syncModalFontSize();
    return {overlay, content};
}
window.openCustomDiffModal = openCustomDiffModal;

function _showDiffModal(options) {
    _diffModalController = null;
    const overlay = document.getElementById("diffModalOverlay");
    if (overlay) overlay.classList.remove('is-quote-comparison');
    const hideWrapBtn = document.getElementById("diffHideWrapBtn");
    if (hideWrapBtn) hideWrapBtn.hidden = true;
    const review = document.querySelector('.diff-review');
    // A save conflict needs an answer, so it stays a pop-up over the editor.
    if (!options.page && !overlay.contains(review)) {
        overlay.appendChild(review);
        review.setAttribute('role', 'dialog');
        review.setAttribute('aria-modal', 'true');
    }
    const wasHidden = !options.page && overlay && overlay.hidden;
    if (!options.page && wasHidden && review) review.removeAttribute('style');
    const shownAs = options.page ? _diffPageKey(_diffPage) : '';
    const again = !!options.page && !!_diffShown && _diffShown.page === shownAs;
    // A background refresh can supersede this load. Keep the requested focus
    // until the latest response for this page actually renders.
    if (options.page && options.indexActionAt != null) {
        _diffPendingIndexFocus = {page: _diffPage, index: options.indexActionAt};
    }
    if (wasHidden) {
        _diffModalOpener = options.opener || (document.activeElement && document.activeElement !== document.body ? document.activeElement : null);
    }
    document.getElementById("diffModalTitle").textContent = options.title;
    document.getElementById("diffModalSubtitleText").textContent = options.subtitle;
    if (Array.isArray(options.actions)) {
        _renderDiffModalActions(options.actions, shownAs);
    } else {
        _renderDiffModalActions(null);
        document.getElementById("diffModalRestoreBtn").hidden = !options.restore;
        document.getElementById("diffModalOverwriteBtn").hidden = !options.overwrite;
    }
    const content = document.getElementById("diffModalContent");
    if (!again) {
        _diffShown = null;
        content.innerHTML = '<div style="padding: 24px; text-align: center; color: var(--text-muted);">Loading diff...</div>';
        _clearDiffIndexSelection();
    }
    _syncDiffFileNav(options.files);
    if (overlay && !options.page) overlay.hidden = false;
    document.getElementById("diffToggleInline")?.classList.toggle("active", currentDiffMode === "inline");
    document.getElementById("diffToggleSideBySide")?.classList.toggle("active", currentDiffMode === "side-by-side");
    const showFullBox = document.getElementById("diffShowFull");
    if (showFullBox) showFullBox.checked = (currentDiffContext === 'full');
    const rawBox = document.getElementById("diffRaw");
    if (rawBox) rawBox.checked = currentDiffRaw;
    
    syncModalFontSize();

    
    // Stepping through files quickly must not let a slow one land on a later one.
    const seq = ++_diffLoadSeq;
    options.load()
        .then(res => res.json())
        .then(data => {
            if (seq !== _diffLoadSeq) return;
            if (!data.ok) {
                const msg = "Could not load diff: " + (data.error || "unknown error");
                if (typeof sidebarShowToast === 'function') sidebarShowToast(msg, true);
                document.getElementById("diffModalContent").innerHTML = '<div style="padding: 24px; text-align: center; color: var(--text-muted);">' + msg.replace(/[&<>]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;'}[c])) + '</div>';
                _clearDiffIndexSelection();
                _syncDiffTools(null);
                return;
            }
            const viewed = JSON.stringify(diffViewOptions());
            const indexKey = data.stage_key || data.unstage_key;
            const pendingFocus = options.page && _diffPageIsOpen() && _diffPendingIndexFocus?.page === _diffPage
                ? _diffPendingIndexFocus : null;
            // A refresh that found nothing new leaves the page alone.
            if (again && _diffShown && _diffShown.key && _diffShown.key === data.key && _diffShown.indexKey === indexKey
                    && _diffShown.options === viewed && !pendingFocus && content.querySelector('.pd-act:not(:disabled)')) return;
            // Another layout has other heights: keep the change, not the scroll.
            const relaid = again && _diffShown && _diffShown.options !== viewed;
            const sameSelection = again && _diffShown && _diffShown.key === data.key && _diffShown.indexKey === indexKey
                && _diffShown.view === data.view && options.can?.indexAction;
            _diffShown = {page: shownAs, key: data.key, indexKey, view: data.view, options: viewed, scene: options.scene || ''};
            content.innerHTML = data.diff_html;
            if (!sameSelection) _clearDiffIndexSelection();
            _syncDiffTools(data, options.sides);
            _addDiffActions({...options.can, indexAction: indexKey && options.can?.indexAction});
            _restoreDiffPlace();
            if (pendingFocus) {
                _diffPendingIndexFocus = null;
                _focusDiffIndexActionAt(pendingFocus.index);
            } else if (relaid && _diffChangeAt >= 0) stepDiffChange(0);
        })
        .catch(err => console.error("Diff fetch error:", err));
}

function openDiffModal(scenePath, timestamp) {
    openDiffPage({kind: 'history', path: scenePath, ts: timestamp});
}

function _showHistoryDiff(scenePath, timestamp) {
    currentDiffScene = scenePath;
    currentDiffTs = timestamp;
    currentDiffReopen = () => _showHistoryDiff(scenePath, timestamp);
    const scene = paths.indexOf(scenePath) >= 0 ? scenePath : '';

    _showDiffModal({
        page: true,
        scene: scene,
        can: {take: true, edit: true},
        title: (scene && meta[scene] && meta[scene].title) || scenePath.split('/').pop(),
        subtitle: "Restoring this version will apply the following changes to the current file.",
        restore: true,
        overwrite: false,
        sides: ['Current file', 'After restoring'],
        load: () => fetch('/api/scene/history/diff?' + new URLSearchParams({path: scenePath, timestamp: timestamp, ...diffViewOptions()}))
    });
}

function openConflictDiffModal(absPath, draft) {
    currentDiffScene = null;
    currentDiffTs = null;
    currentDiffReopen = () => openConflictDiffModal(absPath, draft);
    
    _showDiffModal({
        title: "Scene changed on disk",
        subtitle: "Red text is only on disk; green text is only in your draft. Overwriting keeps the disk version in this scene's history.",
        restore: false,
        overwrite: true,
        sides: ['On disk', 'Your draft'],
        load: () => fetch('/scene-diff', {
            method: 'POST',
            headers: pvHeaders(),
            body: JSON.stringify({
                abs_path: absPath,
                content: draft,
                ...diffViewOptions()
            })
        })
    });
}

function closeDiffModal() {
    const overlay = document.getElementById("diffModalOverlay");
    if (overlay && !overlay.hidden) {
        const overwriteBtn = document.getElementById("diffModalOverwriteBtn");
        const wasConflict = overwriteBtn && !overwriteBtn.hidden;
        const controller = _diffModalController;
        _diffModalController = null;
        overlay.hidden = true;
        overlay.classList.remove('is-quote-comparison');
        const hideWrapBtn = document.getElementById("diffHideWrapBtn");
        if (hideWrapBtn) hideWrapBtn.hidden = true;
        _renderDiffModalActions(null);
        _syncDiffFileNav(null);
        currentDiffScene = null;
        currentDiffTs = null;
        currentDiffReopen = null;
        if (controller && typeof controller.onClose === 'function') {
            controller.onClose();
        }
        const opener = _diffModalOpener;
        _diffModalOpener = null;
        if (_diffPageIsOpen()) {
            const panel = document.getElementById('diff-panel');
            const review = document.querySelector('.diff-review');
            if (panel && review && !panel.contains(review)) {
                review.removeAttribute('style');
                review.setAttribute('role', 'region');
                review.removeAttribute('aria-modal');
                panel.appendChild(review);
            }
            if (_diffPage.kind === 'history') _showHistoryDiff(_diffPage.path, _diffPage.ts);
            else scShowDiffPage(_diffPage);
        }
        // Reading the diff is not a decision. Hand an unresolved conflict back to
        // the dialog rather than dropping the writer into an editor they still
        // cannot save from.
        if (wasConflict && typeof openSceneConflictDialog === 'function') {
            openSceneConflictDialog();
        } else if (opener && document.contains(opener)) {
            try { opener.focus({preventScroll: true}); } catch (e) {}
        }
        return;
    }
    if (_diffPageIsOpen()) {
        _clearDiffIndexSelection();
        _leaveDiffPage();
    }
}

document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") {
        const overlay = document.getElementById("diffModalOverlay");
        if (overlay && !overlay.hidden) {
            closeDiffModal();
            e.stopImmediatePropagation();
            e.preventDefault();
        }
    }
}, true);

// As a page it takes Escape last, after any menu, dialog or field.
document.addEventListener("keydown", (e) => {
    if (e.key !== "Escape" || e.defaultPrevented || !_diffPageIsOpen()) return;
    if (e.target.closest && e.target.closest('input:not([type="checkbox"]), textarea, select, [contenteditable="true"]')) return;
    if (document.querySelector('dialog[open], .modal-overlay:not([hidden]), .pv-confirm-popover, [role="menu"]:not([hidden])')) return;
    e.preventDefault();
    closeDiffModal();
});

document.addEventListener("DOMContentLoaded", () => {
    document.getElementById("diffModalContent")?.addEventListener("scroll", _rememberDiffPlace, {passive: true});
    document.getElementById('diffModalContent')?.addEventListener('keydown', _handleDiffIndexKeys);
    document.getElementById('diffIndexSelection')?.addEventListener('keydown', _handleDiffIndexKeys);
    document.getElementById("diffModalRestoreBtn")?.addEventListener("click", () => {
    if (!currentDiffScene || !currentDiffTs) return;
    
    // Check if dirty
    if (typeof _pmDirty !== 'undefined' && _pmDirty) {
        if (typeof sidebarShowToast === 'function') {
            sidebarShowToast("Please save your current changes before restoring an older version.", true);
        } else {
            sidebarShowToast("Please save your current changes before restoring an older version.", true);
        }
        return;
    }
    
    const restored = currentDiffScene;
    fetch(`/api/scene/history/restore`, {
        method: "POST",
        headers: pvHeaders(),
        body: JSON.stringify({ path: restored, timestamp: currentDiffTs })
    })
    .then(res => res.json())
    .then(data => {
        if (!data.ok) {
            if (typeof sidebarShowToast === 'function') {
                sidebarShowToast("Failed to restore: " + data.error, true);
            } else {
                sidebarShowToast("Failed to restore: " + data.error, true);
            }
            return;
        }
        // The scene opens with its new text, not the text from before.
        _scenesChangedOnDisk[restored] = true;
        closeDiffModal();
        refreshContent([restored]);
        
        // Show success highlight or toast
        setTimeout(() => {
            const editorView = document.querySelector(".ProseMirror");
            if (editorView) {
                editorView.classList.add("codex-highlight");
                setTimeout(() => editorView.classList.remove("codex-highlight"), 3000);
            }
        }, 500);
    })
    .catch(err => console.error("Restore error:", err));
});
});

function clearSceneHistory(button, lockedTarget) {
    const target = lockedTarget || sceneHistoryTarget();
    if (!target) return;
    if (button) {
        pvConfirmInline(button, 'Confirm clear history of ' + target.split('/').pop(), function() {
            clearSceneHistory(null, target);
        });
        return;
    }

    fetch(`/api/scene/history?path=${encodeURIComponent(target)}`, {
        method: "DELETE",
        headers: pvHeaders()
    })
    .then(res => res.json())
    .then(data => {
        if (!data.ok) {
            if (typeof sidebarShowToast === 'function') {
                sidebarShowToast("Failed to clear history: " + data.error, true);
            } else {
                sidebarShowToast("Failed to clear history: " + data.error, true);
            }
            return;
        }
        loadSceneHistory(target);
    })
    .catch(err => console.error("Clear history error:", err));
}

