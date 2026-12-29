// Settings UI Logic

function markSettingsDirty() {
    clearSettingsError();
    const btn = document.getElementById("settingsSaveBtn");
    if (btn) {
        btn.disabled = false;
        btn.innerText = "Save changes";
        btn.title = "";
    }
}

// Inline error banner inside #settingsDialog so failures remain visible above
// the modal top layer (where #sidebarFileToast would be hidden behind the dialog).
function _settingsErrorBanner() {
    let banner = document.getElementById("settingsErrorBanner");
    if (banner) return banner;
    const head = document.querySelector("#settingsDialog .settings-head");
    if (!head || !head.parentNode) return null;
    banner = document.createElement("div");
    banner.id = "settingsErrorBanner";
    banner.className = "settings-error-banner";
    banner.setAttribute("role", "alert");
    banner.hidden = true;
    const text = document.createElement("span");
    text.className = "settings-error-banner-text";
    const dismiss = document.createElement("button");
    dismiss.type = "button";
    dismiss.className = "settings-error-banner-dismiss";
    dismiss.setAttribute("aria-label", "Dismiss error");
    dismiss.textContent = "×";
    dismiss.addEventListener("click", clearSettingsError);
    banner.append(text, dismiss);
    head.after(banner);
    return banner;
}

function showSettingsError(message) {
    const banner = _settingsErrorBanner();
    if (!banner || !message) return false;
    const text = banner.querySelector(".settings-error-banner-text");
    if (text) text.textContent = message;
    banner.hidden = false;
    return true;
}

function clearSettingsError() {
    const banner = document.getElementById("settingsErrorBanner");
    if (banner) banner.hidden = true;
}
window.showSettingsError = showSettingsError;
window.clearSettingsError = clearSettingsError;

// Rows such as the goals wait for Save changes. Closing Settings with them
// unsaved asks once, beside Save, instead of dropping what was typed: a
// second Esc, click outside or × discards them.
function settingsHaveUnsaved() {
    const btn = document.getElementById("settingsSaveBtn");
    return !!btn && !btn.disabled;
}

function _settingsUnsavedNote() {
    let note = document.getElementById("settingsUnsavedNote");
    const btn = document.getElementById("settingsSaveBtn");
    if (!note && btn) {
        note = document.createElement("span");
        note.id = "settingsUnsavedNote";
        note.className = "settings-unsaved-note";
        note.setAttribute("role", "status");
        note.hidden = true;
        const text = document.createElement("span");
        text.textContent = "Unsaved changes.";
        const discard = document.createElement("button");
        discard.type = "button";
        discard.className = "unsaved-dialog-btn";
        discard.textContent = "Discard";
        discard.title = "Close Settings without saving these changes";
        discard.addEventListener("click", function() { closeSettings({discard: true}); });
        note.append(text, discard);
        btn.before(note);
    }
    return note;
}

function hideSettingsUnsavedNote() {
    const note = document.getElementById("settingsUnsavedNote");
    if (note) note.hidden = true;
}

// True when the close should wait: the note is now showing.
function _settingsHoldClose() {
    if (!settingsHaveUnsaved()) return false;
    const note = _settingsUnsavedNote();
    if (!note || !note.hidden) return false;
    note.hidden = false;
    const btn = document.getElementById("settingsSaveBtn");
    if (btn) btn.focus({preventScroll: true});
    return true;
}

// Word variety: the typical Variety and MTLD ranges. Sent only once the
// writer picks something: a preset is a genre, saved as the genre with no
// ranges of the book's own; Custom saves both ranges.
let _varietyEdited = false;
let _settingsSnapshot = null;

function _captureSettingsSnapshot() {
    const targetEl = document.getElementById("setting_target_words");
    const dailyEl = document.getElementById("setting_daily_target");
    const commentSyntaxEl = document.getElementById("setting_comment_syntax");
    _settingsSnapshot = {
        target_words: targetEl ? targetEl.value : "",
        daily_target: dailyEl ? dailyEl.value : "",
        comment_syntax: commentSyntaxEl ? commentSyntaxEl.value : (window.commentSyntax || "html"),
        lexical_bands: (typeof lexicalBands === "object" && lexicalBands)
            ? {
                preset: lexicalBands.preset,
                mattr: Array.isArray(lexicalBands.mattr) ? lexicalBands.mattr.slice() : null,
                mtld: Array.isArray(lexicalBands.mtld) ? lexicalBands.mtld.slice() : null,
            }
            : null,
    };
}

function pickVariety() {
    const custom = document.getElementById("setting_variety").value === "custom";
    document.getElementById("settingVarietyCustom").hidden = !custom;
    editVariety();
}

function editVariety() {
    _varietyEdited = true;
    markSettingsDirty();
}

// Two numbers, the lower first, or the browser says what is wrong.
function _bandValue(key) {
    const low = document.getElementById(`setting_${key}_low`);
    const high = document.getElementById(`setting_${key}_high`);
    high.setCustomValidity("");
    if (!low.reportValidity() || !high.reportValidity()) return undefined;
    if (Number(low.value) >= Number(high.value)) {
        high.setCustomValidity("Make this higher than the first number.");
        high.reportValidity();
        return undefined;
    }
    return [Number(low.value), Number(high.value)];
}

// What to send for the picked preset; undefined when a custom range is wrong.
function _varietyPayload() {
    const pick = document.getElementById("setting_variety").value;
    if (pick !== "custom") return {genre: pick, mattr_band: null, mtld_band: null};
    const mattr = _bandValue("mattr");
    const mtld = mattr && _bandValue("mtld");
    return mtld ? {mattr_band: mattr, mtld_band: mtld} : undefined;
}

// Word variety's ⓘ says what the scene page's does, for the ranges in use.
function _showVarietyInfo() {
    const label = document.querySelector('label[for="setting_variety"]');
    if (!label || typeof wordVarietyAbout !== "function") return;
    label.querySelectorAll(".scene-pass-info, .scene-pass-info-pop").forEach(function(el) { el.remove(); });
    const parts = _sceneInfo("settingVarietyInfo", "About word variety", wordVarietyAbout(null, false));
    label.insertBefore(parts[1], label.querySelector(".settings-hint"));
    label.insertBefore(parts[0], parts[1]);
}

// After a save, the picker and the page show the ranges now in use.
function _showBands(bands) {
    if (!bands) return;
    Object.assign(lexicalBands, bands);
    document.getElementById("setting_variety").value = bands.preset;
    document.getElementById("settingVarietyCustom").hidden = bands.preset !== "custom";
    ["mattr", "mtld"].forEach(function(key) {
        document.getElementById(`setting_${key}_low`).value = bands[key][0];
        document.getElementById(`setting_${key}_high`).value = bands[key][1];
    });
    _varietyEdited = false;
    _showVarietyInfo();
    if (typeof refreshSceneSummary === "function") refreshSceneSummary();
}

async function saveSettings() {
    const btn = document.getElementById("settingsSaveBtn");
    const commentSyntaxEl = document.getElementById("setting_comment_syntax");
    const payload = {
        target_words: document.getElementById("setting_target_words").value,
        daily_target: document.getElementById("setting_daily_target").value
    };
    if (commentSyntaxEl) payload.comment_syntax = commentSyntaxEl.value;
    if (_varietyEdited) {
        const bands = _varietyPayload();
        if (bands === undefined) return;
        Object.assign(payload, bands);
    }
    const originalText = btn.innerText;
    btn.innerText = "Saving...";
    btn.disabled = true;
    clearSettingsError();
    let savingSection = "General settings";

    try {

        // pvHeaders() is the single source of the session header name. Spelling
        // it out here sent "X-Session-Token" while the server reads
        // "X-Proseview-Session", so every save was rejected as unauthorized.
        const res = await fetch("/api/settings", {
            method: "PATCH",
            headers: pvHeaders(),
            body: JSON.stringify(payload)
        });

        const data = await res.json();
        if (!res.ok || data.ok === false) throw new Error(data.error || "Failed to save settings");
        if (data.comment_syntax) window.commentSyntax = data.comment_syntax;
        else if (payload.comment_syntax) window.commentSyntax = payload.comment_syntax;
        _showBands(data.lexical_bands);
        _captureSettingsSnapshot();
        // Suggestions, Group, Beat Map, and Discuss keep their own stores; they save with the same button.
        if (typeof saveSuggestionSettings === "function") { savingSection = "Suggestions"; await saveSuggestionSettings(); }
        if (typeof saveGroupSettings === "function") { savingSection = "Group"; await saveGroupSettings(); }
        if (typeof saveBeatMapSettings === "function") { savingSection = "Beat Map"; await saveBeatMapSettings(); }
        if (typeof saveSceneImageSettings === "function") { savingSection = "Scene Image"; await saveSceneImageSettings(); }
        if (typeof saveDiscussSettings === "function") { savingSection = "Chat"; await saveDiscussSettings(); }

        btn.innerText = "Saved";
        btn.title = "";
        hideSettingsUnsavedNote();
        const banner = document.getElementById("settingsEmptyBanner");
        if (banner) {
            banner.style.display = "none";
        }
    } catch (err) {
        console.error("Save settings error:", savingSection, err);
        const reason = (err && err.message) ? err.message : "unknown error";
        const msg = "Could not save " + savingSection + ": " + reason;
        const dialog = document.getElementById("settingsDialog");
        if (!(dialog && dialog.open && showSettingsError(msg)) && typeof sidebarShowToast === "function") {
            sidebarShowToast(msg, true);
        }
        btn.innerText = "Save failed";
        btn.title = msg;
        btn.classList.add("danger");
        setTimeout(() => {
            btn.innerText = "Save changes";
            btn.classList.remove("danger");
            btn.disabled = false;
        }, 3000);
    }
}

function updateBackupStats() {
    fetch('/api/backups/stats')
        .then(res => res.json())
        .then(data => {
            const el = document.getElementById('setting_backup_size');
            if (el) {
                if (data.ok) {
                    el.textContent = data.formatted;
                } else {
                    el.textContent = "Error";
                }
            }
        })
        // A page reload (saving .proseview.yaml reloads) cancels the request;
        // the size is shown again the next time Settings opens.
        .catch(err => console.warn("Stats fetch error", err));
}

function clearAllBackups(button) {
    if (button) {
        pvConfirmInline(button, 'Confirm: delete every backup', function() { clearAllBackups(); });
        return;
    }
    fetch('/api/backups', { method: 'DELETE', headers: pvHeaders() })
        .then(res => res.json())
        .then(data => {
            if (!data.ok) {
                if (typeof sidebarShowToast === 'function') {
                    sidebarShowToast("Failed to clear backups: " + data.error, true);
                } else {
                    sidebarShowToast("Failed to clear backups: " + data.error, true);
                }
                return;
            }
            updateBackupStats();
            // If history tab is open, refresh it
            if (paths[curIdx] && document.getElementById('sceneHistoryPane') && !document.getElementById('sceneHistoryPane').hidden) {
                if (typeof loadSceneHistory === "function") {
                    loadSceneHistory(paths[curIdx]);
                }
            }
        });
}

// Settings is a dialog over whatever tab is open: the goals, word variety and
// theme are changed now and then, never worked in.
function openSettings() {
    const dialog = document.getElementById('settingsDialog');
    if (!dialog || dialog.open) return;
    clearSettingsError();
    _captureSettingsSnapshot();
    _showVarietyInfo();
    if (typeof syncReadingRoomSettings === 'function') syncReadingRoomSettings();
    if (typeof syncLabelColorMode === 'function') syncLabelColorMode();
    if (typeof renderSettingsLabelColors === 'function') renderSettingsLabelColors();
    syncAiLocalAgents();
    // A question or refusal left from last time starts over.
    const aiConfirm = document.getElementById('aiFeaturesConfirm');
    if (aiConfirm) aiConfirm.hidden = true;
    const aiMsg = document.getElementById('aiFeaturesMsg');
    if (aiMsg) aiMsg.textContent = '';
    dialog.showModal();
    // Keep an active restart status pill above the reopened dialog in the top layer.
    const restartPill = document.getElementById('pvRestartPill');
    if (restartPill && typeof restartPill.showPopover === 'function') {
        try {
            if (restartPill.matches(':popover-open')) {
                restartPill.hidePopover();
                restartPill.showPopover();
            }
        } catch (e) {}
    }
    // Start on the open section, not on the resize edge that comes first.
    const tab = dialog.querySelector('.settings-tab[aria-selected="true"]');
    if (tab) tab.focus({preventScroll: true});
    updateBackupStats();
    showRemoteAddress();
}

// Settings > General, under the AI features switch: whether each agent is
// installed, from the same list the dock loads (a PATH check), and "Not
// signed in" once a chat with it was refused for that. Asked once; with AI
// off, never.
let _aiLocalAsked = false;
function syncAiLocalAgents() {
    const list = document.querySelector('#aiLocalNote .settings-ai-local-agents');
    if (!list || !AI_ON || typeof _discussAgentAvailability !== 'object') return;
    const paint = function() {
        list.querySelectorAll('li[data-agent]').forEach(function(li) {
            const row = _discussAgentAvailability[li.dataset.agent];
            const status = li.querySelector('[data-agent-status]');
            if (!row || !status) return;
            // A CLI missing from PATH is "Not found"; anything else that stops
            // it (Claude's SDK extra, an old version) is "Not set up", with
            // the reason on hover.
            const missing = /not installed or is not on PATH/i.test(row.reason || '');
            // Installed but refused when a chat opened: say so, as the dock does.
            const signIn = row.available && typeof _discussSignInNeeded === 'object' ? _discussSignInNeeded[li.dataset.agent] : '';
            li.dataset.state = row.available && !signIn ? 'installed' : 'missing';
            status.textContent = signIn ? 'Not signed in' : row.available ? 'Installed' : (missing ? 'Not found' : 'Not set up');
            li.title = signIn || (row.available ? '' : (row.reason || ''));
        });
    };
    paint();
    if (!_aiLocalAsked && !Object.keys(_discussAgentAvailability).length && typeof loadDiscussAgentAvailability === 'function') {
        _aiLocalAsked = true;
        loadDiscussAgentAvailability().then(paint);
    }
}

// `proseview --remote`: the phone's address as a QR code the camera opens.
function showRemoteAddress() {
    const section = document.getElementById('settingsRemote');
    if (!section || !document.documentElement.dataset.remoteUrl || document.documentElement.dataset.remote === 'phone') return;
    fetch('/api/remote', {cache: 'no-store'}).then(r => r.json()).then(data => {
        if (!data || !data.ok) return;
        document.getElementById('settingsRemoteQr').innerHTML = data.qr;
        document.getElementById('settingsRemoteUrl').textContent = data.url;
        if (typeof window.pvRemotePhones === 'function') window.pvRemotePhones(data.phones, data);
        section.hidden = false;
    }).catch(() => {});
}

function closeSettings(options) {
    const dialog = document.getElementById('settingsDialog');
    if (dialog && dialog.open) {
        if (!(options && options.discard) && _settingsHoldClose()) return;
        _discardSettingsChanges();
        if (typeof stopReadAloudSample === 'function') stopReadAloudSample();
        dialog.close();
    }
}

function _discardSettingsChanges() {
    if (_settingsSnapshot) {
        const targetEl = document.getElementById("setting_target_words");
        const dailyEl = document.getElementById("setting_daily_target");
        const commentSyntaxEl = document.getElementById("setting_comment_syntax");
        if (targetEl) targetEl.value = _settingsSnapshot.target_words;
        if (dailyEl) dailyEl.value = _settingsSnapshot.daily_target;
        if (commentSyntaxEl && _settingsSnapshot.comment_syntax) commentSyntaxEl.value = _settingsSnapshot.comment_syntax;
        if (_settingsSnapshot.lexical_bands && _varietyEdited) {
            const b = _settingsSnapshot.lexical_bands;
            const sel = document.getElementById("setting_variety");
            const custom = document.getElementById("settingVarietyCustom");
            if (sel && b.preset) sel.value = b.preset;
            if (custom) custom.hidden = b.preset !== "custom";
            if (b.mattr) {
                const l = document.getElementById("setting_mattr_low");
                const h = document.getElementById("setting_mattr_high");
                if (l) l.value = b.mattr[0];
                if (h) h.value = b.mattr[1];
            }
            if (b.mtld) {
                const l = document.getElementById("setting_mtld_low");
                const h = document.getElementById("setting_mtld_high");
                if (l) l.value = b.mtld[0];
                if (h) h.value = b.mtld[1];
            }
        }
    }
    _varietyEdited = false;
    // Revert dirty AI sub-tab forms by re-loading their persisted state.
    if (typeof _sgDirty !== "undefined" && _sgDirty && typeof loadSuggestionSettings === "function") loadSuggestionSettings();
    if (typeof _rmDirty !== "undefined" && _rmDirty && typeof loadGroupSettings === "function") loadGroupSettings();
    if (typeof _bmDirty !== "undefined" && _bmDirty && typeof loadBeatMapSettings === "function") loadBeatMapSettings();
    if (typeof _siSettingsDirty !== "undefined" && _siSettingsDirty && typeof loadSceneImageSettings === "function") loadSceneImageSettings();
    if (typeof _dsDirty !== "undefined" && _dsDirty && typeof loadDiscussSettings === "function") loadDiscussSettings();
    const btn = document.getElementById("settingsSaveBtn");
    if (btn && !btn.disabled) { btn.disabled = true; btn.innerText = "Save changes"; btn.title = ""; }
    clearSettingsError();
    hideSettingsUnsavedNote();
}

document.addEventListener('DOMContentLoaded', () => {
    // Esc closes an open theme list first, not the whole dialog. The list's
    // own Esc handler has closed it by the time "cancel" fires, so note
    // whether it was open before any handler ran.
    const dialog = document.getElementById('settingsDialog');
    let themeListWasOpen = false;
    let backdropDownOutside = false;
    const isOutsideDialog = (clientX, clientY) => {
        const r = dialog.getBoundingClientRect();
        return clientX < r.left || clientX > r.right || clientY < r.top || clientY > r.bottom;
    };
    if (dialog) {
        dialog.addEventListener('keydown', function(event) {
            if (event.key === 'Escape') {
                themeListWasOpen = typeof themeMenuIsOpen === 'function' && themeMenuIsOpen();
            }
        }, true);
        dialog.addEventListener('cancel', function(event) {
            if (themeListWasOpen) event.preventDefault();
            else if (_settingsHoldClose()) event.preventDefault();
            else _discardSettingsChanges();
            themeListWasOpen = false;
        });
        dialog.addEventListener('mousedown', function(event) {
            backdropDownOutside = event.target === dialog && isOutsideDialog(event.clientX, event.clientY);
        });
        dialog.addEventListener('click', function(event) {
            const wasOutside = backdropDownOutside;
            backdropDownOutside = false;
            if (!wasOutside || event.target !== dialog) return;
            if (event.clientX === 0 && event.clientY === 0) return;
            if (isOutsideDialog(event.clientX, event.clientY)) closeSettings();
        });
    }
});

// Settings is as wide as the writer last left it. The dialog is centred, so
// the edge moves half as far as the width changes: dragging it by d widens
// the dialog by 2d.
const SETTINGS_WIDTH_KEY = 'proseview-settings-width';
const SETTINGS_WIDTH_MIN = 520;

function setSettingsWidth(width, remember) {
    const dialog = document.getElementById('settingsDialog');
    if (!dialog) return;
    if (width === null) {
        dialog.style.removeProperty('--settings-width');
        try { localStorage.removeItem(SETTINGS_WIDTH_KEY); } catch (e) {}
        return;
    }
    const clamped = Math.round(Math.max(SETTINGS_WIDTH_MIN, Math.min(width, window.innerWidth - 32)));
    dialog.style.setProperty('--settings-width', clamped + 'px');
    if (remember) {
        try { localStorage.setItem(SETTINGS_WIDTH_KEY, String(clamped)); } catch (e) {}
    }
}

// Height works the same way, from the bottom edge (or the corner).
const SETTINGS_HEIGHT_KEY = 'proseview-settings-height';
const SETTINGS_HEIGHT_MIN = 360;

function setSettingsHeight(height, remember) {
    const dialog = document.getElementById('settingsDialog');
    if (!dialog) return;
    if (height === null) {
        dialog.style.removeProperty('--settings-height');
        try { localStorage.removeItem(SETTINGS_HEIGHT_KEY); } catch (e) {}
        return;
    }
    const clamped = Math.round(Math.max(SETTINGS_HEIGHT_MIN, Math.min(height, window.innerHeight - 32)));
    dialog.style.setProperty('--settings-height', clamped + 'px');
    if (remember) {
        try { localStorage.setItem(SETTINGS_HEIGHT_KEY, String(clamped)); } catch (e) {}
    }
}

// A drag handle: the dialog is centred, so its size changes twice as fast
// as the pointer moves.
function bindSettingsResize(handle, axes) {
    const dialog = document.getElementById('settingsDialog');
    handle.addEventListener('pointerdown', (event) => {
        event.preventDefault();
        const startX = event.clientX;
        const startY = event.clientY;
        const rect = dialog.getBoundingClientRect();
        handle.setPointerCapture(event.pointerId);
        handle.classList.add('is-dragging');
        const apply = (e, remember) => {
            if (axes.indexOf('x') !== -1) setSettingsWidth(rect.width + 2 * (e.clientX - startX), remember);
            if (axes.indexOf('y') !== -1) setSettingsHeight(rect.height + 2 * (e.clientY - startY), remember);
        };
        let last = null;
        const move = (e) => { last = e; apply(e, false); };
        // pointerup ends the drag; a cancelled one (pointercancel, or capture
        // lost to the system) ends it too, keeping the size last shown.
        const end = (e) => {
            handle.removeEventListener('pointermove', move);
            handle.removeEventListener('pointerup', end);
            handle.removeEventListener('pointercancel', end);
            handle.removeEventListener('lostpointercapture', end);
            handle.classList.remove('is-dragging');
            if (handle.hasPointerCapture(event.pointerId)) handle.releasePointerCapture(event.pointerId);
            if (e.type === 'pointerup') apply(e, true);
            else if (last) apply(last, true);
        };
        handle.addEventListener('pointermove', move);
        handle.addEventListener('pointerup', end);
        handle.addEventListener('pointercancel', end);
        handle.addEventListener('lostpointercapture', end);
    });
    handle.addEventListener('dblclick', () => {
        if (axes.indexOf('x') !== -1) setSettingsWidth(null);
        if (axes.indexOf('y') !== -1) setSettingsHeight(null);
    });
}

document.addEventListener('DOMContentLoaded', () => {
    const dialog = document.getElementById('settingsDialog');
    if (!dialog) return;
    try {
        const savedH = Number(localStorage.getItem(SETTINGS_HEIGHT_KEY));
        if (savedH) setSettingsHeight(savedH, false);
    } catch (e) {}
    const heightHandle = dialog.querySelector('.settings-resize-height');
    if (heightHandle) {
        bindSettingsResize(heightHandle, ['y']);
        heightHandle.addEventListener('keydown', (event) => {
            if (event.key !== 'ArrowUp' && event.key !== 'ArrowDown') return;
            event.preventDefault();
            const height = dialog.getBoundingClientRect().height;
            setSettingsHeight(height + (event.key === 'ArrowDown' ? 40 : -40), true);
        });
    }
    const corner = dialog.querySelector('.settings-resize-corner');
    if (corner) bindSettingsResize(corner, ['x', 'y']);
    const handle = dialog.querySelector('.settings-resize');
    if (!handle) return;
    try {
        const saved = Number(localStorage.getItem(SETTINGS_WIDTH_KEY));
        if (saved) setSettingsWidth(saved, false);
    } catch (e) {}
    handle.addEventListener('pointerdown', (event) => {
        event.preventDefault();
        const startX = event.clientX;
        const startWidth = dialog.getBoundingClientRect().width;
        handle.setPointerCapture(event.pointerId);
        handle.classList.add('is-dragging');
        const move = (e) => setSettingsWidth(startWidth + 2 * (e.clientX - startX), false);
        const up = (e) => {
            handle.releasePointerCapture(event.pointerId);
            handle.classList.remove('is-dragging');
            handle.removeEventListener('pointermove', move);
            handle.removeEventListener('pointerup', up);
            setSettingsWidth(startWidth + 2 * (e.clientX - startX), true);
        };
        handle.addEventListener('pointermove', move);
        handle.addEventListener('pointerup', up);
    });
    handle.addEventListener('dblclick', () => setSettingsWidth(null));
    handle.addEventListener('keydown', (event) => {
        if (event.key !== 'ArrowLeft' && event.key !== 'ArrowRight') return;
        event.preventDefault();
        const width = dialog.getBoundingClientRect().width;
        setSettingsWidth(width + (event.key === 'ArrowRight' ? 40 : -40), true);
    });
});

// Asks before restarting inline, as Delete → Confirm delete does: the
// button turns into Confirm restart beside a Cancel. Esc, Cancel or a click
// anywhere else backs out and leaves Settings open.
function confirmRestartProseview() {
    return new Promise((resolve) => {
        const btn = document.getElementById('restartProseviewBtn');
        const msg = document.getElementById('restartProseviewMsg');
        if (!btn) { resolve(true); return; }
        const label = btn.textContent;
        const cancel = document.createElement('button');
        cancel.type = 'button';
        cancel.className = 'settings-plain-btn';
        cancel.id = 'restartCancelBtn';
        cancel.textContent = 'Cancel';
        const confirm = document.createElement('span');
        confirm.id = 'restartConfirm';
        confirm.className = 'settings-inline-confirm';
        confirm.append(cancel);
        btn.before(confirm);
        var viaPointer = typeof _pvLastInputWasPointer !== 'undefined' && _pvLastInputWasPointer;
        btn.innerHTML = '<span class="pv-confirm-label">Confirm restart</span>';
        btn.classList.add('is-confirming', 'pv-confirm-armed');
        if (viaPointer) btn.classList.add('pv-confirm-pointer');
        if (msg) msg.textContent = 'The page reloads when the server is back.';
        const onclick = btn.onclick;
        btn.onclick = null;
        const autoTimer = setTimeout(() => close(false, false), 8000);
        const onBlur = () => btn.classList.remove('pv-confirm-pointer');
        const close = (ok, refocus) => {
            clearTimeout(autoTimer);
            btn.removeEventListener('blur', onBlur);
            document.removeEventListener('keydown', onKey, true);
            document.removeEventListener('pointerdown', onOutside, true);
            btn.removeEventListener('click', onConfirm);
            cancel.removeEventListener('click', onCancel);
            confirm.remove();
            btn.textContent = label;
            btn.classList.remove('is-confirming', 'pv-confirm-armed', 'pv-confirm-pointer');
            btn.onclick = onclick;
            if (msg && !ok) msg.textContent = '';
            if (refocus) btn.focus({preventScroll: true});
            resolve(ok);
        };
        const onConfirm = (e) => { e.stopPropagation(); close(true, false); };
        const onCancel = () => close(false, true);
        const onKey = (e) => {
            if (e.key === 'Tab') {
                btn.classList.remove('pv-confirm-pointer');
                return;
            }
            if (e.key !== 'Escape') return;
            // Capture phase, so Settings itself stays open.
            e.preventDefault(); e.stopPropagation();
            close(false, true);
        };
        const onOutside = (e) => {
            if (btn.contains(e.target) || confirm.contains(e.target)) return;
            close(false, false);
        };
        btn.addEventListener('blur', onBlur);
        btn.addEventListener('click', onConfirm);
        cancel.addEventListener('click', onCancel);
        document.addEventListener('keydown', onKey, true);
        document.addEventListener('pointerdown', onOutside, true);
        btn.focus({preventScroll: true});
    });
}

// Settings > Restart Proseview. The server refuses while an agent is
// working; unsaved edits are checked here, by asking the same beforeunload
// handlers that guard closing the tab. Once the server is back (a new run,
// with a new session token) the page reloads itself.
const RESTART_DONE_KEY = 'proseview-restarted-at';

// After the reload, say the restart went through.
document.addEventListener('DOMContentLoaded', () => {
    let at = 0;
    try {
        at = Number(sessionStorage.getItem(RESTART_DONE_KEY)) || 0;
        sessionStorage.removeItem(RESTART_DONE_KEY);
    } catch (e) {}
    if (at && Date.now() - at < 60000 && typeof sidebarShowToast === 'function') {
        sidebarShowToast('Proseview restarted.');
    }
});

function restartSpinnerSvg() {
    return '<svg class="pv-restart-spinner" viewBox="0 0 16 16" aria-hidden="true" focusable="false">' +
        '<circle class="pv-restart-track" cx="8" cy="8" r="6" fill="none" stroke="currentColor" stroke-width="1.75"></circle>' +
        '<circle class="pv-restart-arc" cx="8" cy="8" r="6" fill="none" stroke="currentColor" stroke-width="1.75"></circle>' +
        '</svg>';
}

function restartCheckSvg() {
    return '<svg class="pv-restart-check" viewBox="0 0 16 16" aria-hidden="true" focusable="false">' +
        '<path class="pv-restart-check-path" d="M3.5 8.5l3 3 6-6.5" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"></path>' +
        '</svg>';
}

function setRestartButtonVisual(btn, state) {
    if (!btn) return;
    if (state === 'restarting') {
        btn.disabled = true;
        btn.setAttribute('aria-busy', 'true');
        btn.classList.add('pv-restarting');
        btn.classList.remove('is-ready');
        btn.innerHTML = restartSpinnerSvg() + '<span>Restarting</span>';
        return;
    }
    if (state === 'ready') {
        btn.disabled = true;
        btn.removeAttribute('aria-busy');
        btn.classList.add('pv-restarting', 'is-ready');
        btn.innerHTML = restartCheckSvg() + '<span>Back online</span>';
        return;
    }
    btn.disabled = false;
    btn.removeAttribute('aria-busy');
    btn.classList.remove('pv-restarting', 'is-ready');
    btn.textContent = 'Restart';
}

function _pvSwapText(el, text) {
    if (!el || el.textContent === text) return;
    el.textContent = text;
    el.classList.remove('pv-restart-msg-swap');
    void el.offsetWidth;
    el.classList.add('pv-restart-msg-swap');
}

function showRestartPill(state, title, phase) {
    let pill = document.getElementById('pvRestartPill');
    if (!pill) {
        pill = document.createElement('div');
        pill.id = 'pvRestartPill';
        pill.className = 'pv-restart-pill';
        pill.setAttribute('role', 'status');
        pill.setAttribute('aria-live', 'polite');
        if (typeof pill.showPopover === 'function') {
            pill.setAttribute('popover', 'manual');
        }
        pill.innerHTML =
            '<span class="pv-restart-pill-icon" aria-hidden="true"></span>' +
            '<span class="pv-restart-pill-copy">' +
            '<span class="pv-restart-pill-title"></span>' +
            '<span class="pv-restart-pill-phase"></span>' +
            '</span>';
        document.body.appendChild(pill);
    }
    const isReady = state === 'ready';
    const wasReady = pill.dataset.state === 'ready';
    pill.dataset.state = state;
    pill.classList.toggle('is-ready', isReady);
    const icon = pill.querySelector('.pv-restart-pill-icon');
    if (icon && (icon.childElementCount === 0 || isReady !== wasReady)) {
        icon.innerHTML = isReady ? restartCheckSvg() : restartSpinnerSvg();
    }
    const titleEl = pill.querySelector('.pv-restart-pill-title');
    if (titleEl && titleEl.textContent !== title) titleEl.textContent = title;
    const phaseEl = pill.querySelector('.pv-restart-pill-phase');
    _pvSwapText(phaseEl, phase || '');
    if (typeof pill.showPopover === 'function') {
        try {
            if (!pill.matches(':popover-open')) pill.showPopover();
        } catch (e) {
            pill.classList.add('is-open');
        }
    } else {
        pill.classList.add('is-open');
    }
}

function hideRestartPill() {
    const pill = document.getElementById('pvRestartPill');
    if (!pill) return;
    if (typeof pill.hidePopover === 'function') {
        try {
            if (pill.matches(':popover-open')) pill.hidePopover();
        } catch (e) {}
    }
    pill.classList.remove('is-open', 'is-ready');
    pill.remove();
}

window.restartProseview = async function restartProseview() {
    const btn = document.getElementById('restartProseviewBtn');
    const msg = document.getElementById('restartProseviewMsg');
    const say = (text, animate) => {
        if (!msg) return;
        if (animate) {
            _pvSwapText(msg, text);
        } else {
            msg.classList.remove('pv-restart-msg-swap');
            msg.textContent = text;
        }
    };
    const probe = new Event('beforeunload', {cancelable: true});
    window.dispatchEvent(probe);
    if (probe.defaultPrevented) {
        say('Save or discard your unsaved edits first.');
        return;
    }
    if (!(await confirmRestartProseview())) return;
    setRestartButtonVisual(btn, 'restarting');
    say('Restarting…');
    let data;
    try {
        const response = await fetch('/api/restart', {method: 'POST', headers: pvHeaders(), body: '{}'});
        data = await response.json();
    } catch (e) {
        data = {ok: false, error: 'Could not reach Proseview.'};
    }
    if (!data || !data.ok) {
        setRestartButtonVisual(btn, 'idle');
        hideRestartPill();
        say((data && data.error) || 'Could not restart.');
        return;
    }
    // Reload only once a new run answers: the old process still knows this
    // page's token while it winds down, the new one has its own.
    const started = Date.now();
    const sessionUrl = '/api/session?token=' + encodeURIComponent(pageSessionToken);
    let phase = '';
    const setPhase = (nextPhase, rowMsg, pillTitle, pillPhase) => {
        if (phase === nextPhase) return;
        phase = nextPhase;
        say(rowMsg, true);
        showRestartPill(nextPhase === 'ready' ? 'ready' : 'restarting', pillTitle, pillPhase);
    };
    setPhase('stopping', 'Stopping server…', 'Restarting Proseview', 'Stopping server…');
    const reducedMotion = !!(window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches);
    const poll = async () => {
        let disconnected = false;
        try {
            const response = await fetch(sessionUrl, {cache: 'no-store'});
            const state = response.ok ? await response.json() : null;
            if (state && state.ok && state.current === false) {
                setRestartButtonVisual(btn, 'ready');
                setPhase('ready', 'Back online — reloading…', 'Back online', 'Reloading…');
                try { sessionStorage.setItem(RESTART_DONE_KEY, String(Date.now())); } catch (e) {}
                setTimeout(() => {
                    document.documentElement.classList.add('pv-reloading');
                    setTimeout(() => location.reload(), reducedMotion ? 0 : 120);
                }, reducedMotion ? 160 : 380);
                return;
            }
        } catch (e) {
            disconnected = true;
        }
        if ((disconnected || Date.now() - started >= 1200) && phase === 'stopping') {
            setPhase('starting', 'Starting server…', 'Restarting Proseview', 'Starting server…');
        }
        if (Date.now() - started > 60000) {
            setRestartButtonVisual(btn, 'idle');
            hideRestartPill();
            say(document.documentElement.dataset.remote === 'phone'
                ? 'Proseview did not come back. Start it again on your Mac.'
                : 'Proseview did not come back. Check the Terminal it runs in.');
            return;
        }
        setTimeout(poll, 350);
    };
    setTimeout(poll, 300);
};

// Settings > General > AI features. App-wide and saved on this computer, so
// it never marks Settings unsaved. Turning off asks in place first; either
// way the page reloads where it was, with the AI parts left out or back.
const AI_FEATURES_PLACE_KEY = 'proseview-ai-switch-place';
const AI_FEATURES_SCROLLERS = ['#sceneModal .modal-content', '#filePreviewBody'];

window.setAiFeatures = function setAiFeatures(input) {
    if (input.checked) { saveAiFeatures(true); return; }
    // The switch stays on until the writer confirms.
    input.checked = true;
    const box = document.getElementById('aiFeaturesConfirm');
    const msg = document.getElementById('aiFeaturesMsg');
    if (msg) msg.textContent = '';
    if (box) box.hidden = false;
    const off = document.getElementById('aiFeaturesOffBtn');
    if (off) { off.disabled = false; off.focus(); }
};

// The quiet "AI off" toolbar icon: Settings on General, the switch
// focused. It only shows the way back; it never turns AI on.
window.openAiFeaturesSetting = function openAiFeaturesSetting() {
    openSettings();
    if (typeof selectSettingsTab === 'function') selectSettingsTab('general');
    const input = document.getElementById('settingAiFeatures');
    if (input) {
        input.focus({preventScroll: true});
        input.closest('.settings-row').scrollIntoView({block: 'nearest'});
    }
};

window.cancelAiFeaturesOff = function cancelAiFeaturesOff() {
    const box = document.getElementById('aiFeaturesConfirm');
    if (box) box.hidden = true;
    const msg = document.getElementById('aiFeaturesMsg');
    if (msg) msg.textContent = '';
    const input = document.getElementById('settingAiFeatures');
    if (input) input.focus();
};

window.saveAiFeatures = async function saveAiFeatures(on) {
    const input = document.getElementById('settingAiFeatures');
    const msg = document.getElementById('aiFeaturesMsg');
    const off = document.getElementById('aiFeaturesOffBtn');
    // Its own line under the switch, so a refusal while turning on doesn't
    // open the question about turning off.
    const say = (text) => { if (msg) msg.textContent = text; };
    say('');
    const probe = new Event('beforeunload', {cancelable: true});
    window.dispatchEvent(probe);
    if (probe.defaultPrevented) {
        if (input) input.checked = !on;
        say('Save or discard your unsaved edits first.');
        return;
    }
    if (off) off.disabled = true;
    if (input) input.disabled = true;
    let data;
    try {
        const response = await fetch('/api/app-settings', {method: 'POST', headers: pvHeaders(), body: JSON.stringify({ai: on})});
        data = await response.json();
    } catch (e) {
        data = {ok: false, error: 'Could not reach Proseview.'};
    }
    if (!data || !data.ok) {
        if (off) off.disabled = false;
        if (input) { input.disabled = false; input.checked = !on; }
        say((data && data.error) || 'Could not change this.');
        return;
    }
    try {
        // The open scene or file scrolls inside its own pane, not the window.
        const inner = {};
        AI_FEATURES_SCROLLERS.forEach((sel) => {
            const box = document.querySelector(sel);
            if (box && box.scrollTop) inner[sel] = box.scrollTop;
        });
        sessionStorage.setItem(AI_FEATURES_PLACE_KEY, JSON.stringify({hash: location.hash, y: window.scrollY, inner}));
    } catch (e) {}
    location.reload();
};

// Back where the switch was flipped: same view, same scroll, no message.
document.addEventListener('DOMContentLoaded', () => {
    let place = null;
    try {
        place = JSON.parse(sessionStorage.getItem(AI_FEATURES_PLACE_KEY) || 'null');
        sessionStorage.removeItem(AI_FEATURES_PLACE_KEY);
    } catch (e) {}
    if (!place) return;
    if (place.hash && location.hash !== place.hash) location.hash = place.hash;
    if (place.y) requestAnimationFrame(() => window.scrollTo(0, place.y));
    // The scene renders after load, so keep trying until it is tall enough.
    Object.entries(place.inner || {}).forEach(([sel, top]) => {
        let tries = 0;
        const put = () => {
            const box = document.querySelector(sel);
            if (box) box.scrollTo({top, left: 0, behavior: 'instant'});  // .modal-content scrolls smoothly
            if ((!box || Math.abs(box.scrollTop - top) > 2) && ++tries < 40) setTimeout(put, 100);
        };
        put();
    });
});

document.addEventListener('keydown', (e) => {
    if (e.key !== 'Escape') return;
    const box = document.getElementById('aiFeaturesConfirm');
    if (!box || box.hidden || !box.contains(document.activeElement)) return;
    // Escape cancels the question only, not Settings.
    e.preventDefault();
    e.stopPropagation();
    cancelAiFeaturesOff();
}, true);
