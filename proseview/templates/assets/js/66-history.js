
function updateHistoryDiffFontSize(size) {
    var contentDiv = document.getElementById('diffModalContent');
    if (contentDiv) contentDiv.style.fontSize = size + 'px';
    var slider = document.getElementById('historyDiffFontSize');
    if (slider) slider.value = size;
}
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

let currentDiffMode = 'side-by-side';
let currentDiffContext = 'changes';
//: Re-opens whatever the modal is currently showing, so the inline/split and
//: "show entire file" toggles work the same for history and for a conflict.
let currentDiffReopen = null;
let _diffModalOpener = null;

function toggleDiffContext() {
    const showFull = document.getElementById("diffShowFull").checked;
    currentDiffContext = showFull ? 'full' : 'changes';
    if (currentDiffReopen) currentDiffReopen();
}

function setDiffMode(mode) {
    if (currentDiffMode === mode) return;
    currentDiffMode = mode;
    
    document.getElementById("diffToggleInline").classList.toggle("active", mode === "inline");
    document.getElementById("diffToggleSideBySide").classList.toggle("active", mode === "side-by-side");
    
    if (currentDiffReopen) currentDiffReopen();
}

function _renderDiffModalActions(actions) {
    const customBox = document.getElementById("diffModalCustomActions");
    const cancelBtn = document.getElementById("diffModalCancelBtn");
    const restoreBtn = document.getElementById("diffModalRestoreBtn");
    const overwriteBtn = document.getElementById("diffModalOverwriteBtn");
    if (!customBox) return;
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

function _showDiffModal(options) {
    const overlay = document.getElementById("diffModalOverlay");
    const wasHidden = overlay && overlay.hidden;
    if (wasHidden) {
        _diffModalOpener = options.opener || (document.activeElement && document.activeElement !== document.body ? document.activeElement : null);
    }
    document.getElementById("diffModalTitle").textContent = options.title;
    document.getElementById("diffModalSubtitle").textContent = options.subtitle;
    if (Array.isArray(options.actions)) {
        _renderDiffModalActions(options.actions);
    } else {
        _renderDiffModalActions(null);
        document.getElementById("diffModalRestoreBtn").hidden = !options.restore;
        document.getElementById("diffModalOverwriteBtn").hidden = !options.overwrite;
    }
    document.getElementById("diffModalContent").innerHTML = '<div style="padding: 24px; text-align: center; color: var(--text-muted);">Loading diff...</div>';
    if (overlay) overlay.hidden = false;
    document.getElementById("diffToggleInline")?.classList.toggle("active", currentDiffMode === "inline");
    document.getElementById("diffToggleSideBySide")?.classList.toggle("active", currentDiffMode === "side-by-side");
    const showFullBox = document.getElementById("diffShowFull");
    if (showFullBox) showFullBox.checked = (currentDiffContext === 'full');
    
    var initialSize = 18;
    try {
        var stored = localStorage.getItem(MODAL_FONT_SIZE_STORAGE_KEY);
        if (stored) initialSize = parseInt(stored, 10);
    } catch(e) {}
    updateHistoryDiffFontSize(initialSize);

    
    options.load()
        .then(res => res.json())
        .then(data => {
            if (!data.ok) {
                const msg = "Could not load diff: " + (data.error || "unknown error");
                if (typeof sidebarShowToast === 'function') sidebarShowToast(msg, true);
                document.getElementById("diffModalContent").innerHTML = '<div style="padding: 24px; text-align: center; color: var(--text-muted);">' + msg.replace(/[&<>]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;'}[c])) + '</div>';
                return;
            }
            document.getElementById("diffModalContent").innerHTML = data.diff_html;
        })
        .catch(err => console.error("Diff fetch error:", err));
}

function openDiffModal(scenePath, timestamp) {
    currentDiffScene = scenePath;
    currentDiffTs = timestamp;
    currentDiffReopen = () => openDiffModal(scenePath, timestamp);
    
    _showDiffModal({
        title: "Review Changes",
        subtitle: "Restoring this version will apply the following changes to the current file.",
        restore: true,
        overwrite: false,
        load: () => fetch(`/api/scene/history/diff?path=${encodeURIComponent(scenePath)}&timestamp=${encodeURIComponent(timestamp)}&mode=${encodeURIComponent(currentDiffMode)}&context=${encodeURIComponent(currentDiffContext)}`)
    });
}

function openConflictDiffModal(absPath, draft) {
    currentDiffScene = null;
    currentDiffTs = null;
    currentDiffReopen = () => openConflictDiffModal(absPath, draft);
    
    _showDiffModal({
        title: "Scene changed on disk",
        subtitle: "Removed lines are the version on disk; added lines are your draft. Overwriting keeps the disk version in this scene's history.",
        restore: false,
        overwrite: true,
        load: () => fetch('/scene-diff', {
            method: 'POST',
            headers: pvHeaders(),
            body: JSON.stringify({
                abs_path: absPath,
                content: draft,
                mode: currentDiffMode,
                context: currentDiffContext
            })
        })
    });
}

function closeDiffModal() {
    const overwriteBtn = document.getElementById("diffModalOverwriteBtn");
    const wasConflict = overwriteBtn && !overwriteBtn.hidden;
    document.getElementById("diffModalOverlay").hidden = true;
    _renderDiffModalActions(null);
    currentDiffScene = null;
    currentDiffTs = null;
    currentDiffReopen = null;
    const opener = _diffModalOpener;
    _diffModalOpener = null;
    // Reading the diff is not a decision. Hand an unresolved conflict back to
    // the dialog rather than dropping the writer into an editor they still
    // cannot save from.
    if (wasConflict && typeof openSceneConflictDialog === 'function') {
        openSceneConflictDialog();
    } else if (opener && document.contains(opener)) {
        try { opener.focus({preventScroll: true}); } catch (e) {}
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

document.addEventListener("DOMContentLoaded", () => {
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
    
    fetch(`/api/scene/history/restore`, {
        method: "POST",
        headers: pvHeaders(),
        body: JSON.stringify({ path: currentDiffScene, timestamp: currentDiffTs })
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
        closeDiffModal();
        refreshContent();
        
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

