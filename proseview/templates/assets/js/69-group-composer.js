// Shared model controls and the Group composer. Agent identity and conversation
// state remain separate; the rendered model options are common to both chats.
function renderChatModelOptions(config) {
    var catalog = config.catalog, selection = config.selection, list = config.list, efforts = config.efforts;
    if (!catalog || !list) return;
    // Choosing anything rebuilds both rows, which would drop a keyboard
    // user back to the document. Remember where they were standing.
    var active = list.parentElement.contains(document.activeElement) ? document.activeElement : null;
    var restore = active && active.dataset && active.dataset.discussModel !== undefined ? active.dataset.discussModel : null;
    list.replaceChildren();
    var rows = [{
        id: '',
        label: config.inheritLabel || 'Follow ' + config.agentLabel + ' settings',
        description: config.inheritDescription || (catalog.default.label
            ? (catalog.default.label + (catalog.default.effort ? ' · ' + catalog.default.effort : '')
               + ', from ' + (catalog.default.source || 'your own configuration'))
            : (catalog.default.source || 'Whatever this agent is configured to use')),
        badge: 'Default'
    }].concat(catalog.models || []);
    rows.forEach(function(row) {
        var option = document.createElement('button');
        option.type = 'button';
        option.className = 'discuss-model-option';
        option.setAttribute('role', 'radio');
        var checked = (row.id || '') === selection.model;
        option.setAttribute('aria-checked', checked ? 'true' : 'false');
        option.appendChild(elementWith('discuss-model-option-tick', checked ? '●' : ''));
        var body = document.createElement('span');
        body.style.minWidth = '0';
        var name = document.createElement('strong');
        name.textContent = row.label || row.id;
        body.appendChild(name);
        body.appendChild(elementWith('', row.description || ''));
        option.appendChild(body);
        if (row.badge) option.appendChild(elementWith('discuss-model-badge', row.badge));
        else if (row.retiring) option.appendChild(elementWith('discuss-model-badge retiring', 'Retiring'));
        else option.appendChild(document.createElement('span'));
        option.dataset.discussModel = row.id || '';
        option.onclick = function() { config.chooseModel(row.id || ''); };
        list.appendChild(option);
    });
    // One stop per level this model really offers. The slider is kept
    // across renders so keyboard focus and an in-progress drag survive.
    var ladder = selection.model ? discussModelEfforts(catalog, selection.model) : [];
    var slider = efforts.querySelector('input'), output = efforts.querySelector('.discuss-model-effort-value');
    if (!slider) {
        slider = document.createElement('input');
        slider.type = 'range'; slider.min = '0'; slider.step = '1';
        slider.className = 'discuss-model-effort-slider';
        slider.setAttribute('aria-label', 'Reasoning effort');
        output = elementWith('discuss-model-effort-value');
        efforts.replaceChildren(slider, output);
    }
    var ids = ladder.map(function(entry) { return entry.id; });
    var row = discussModelRow(catalog, selection.model);
    var index = ids.indexOf(selection.effort);
    if (index < 0) index = ids.indexOf((row && row.default_effort) || '');
    var name = function(i) {
        if (ladder[i]) return ladder[i].id;
        return selection.model ? 'Default' : (config.inheritEffort || selection.effort || catalog.default.effort || 'Default');
    };
    slider.max = String(Math.max(ids.length - 1, 0));
    slider.disabled = !ids.length;
    if (!slider.matches(':active')) slider.value = String(Math.max(index, 0));
    var show = function(i) { output.textContent = name(i); slider.setAttribute('aria-valuetext', name(i)); };
    show(index);
    slider.oninput = function() { show(+slider.value); };
    slider.onchange = function() { if (ids[+slider.value]) config.chooseEffort(ids[+slider.value]); };
    var describedBy = index >= 0 ? ladder[index].description || '' : '';
    if (restore !== null) {
        var again = list.querySelector('[data-discuss-model="' + CSS.escape(restore) + '"]');
        if (again) again.focus();
    }
    config.description.textContent = selection.model
        ? (describedBy || 'Model default')
        : config.inheritEffortDescription || 'Set by your ' + config.agentLabel + ' configuration';
    var foot = config.foot;
    if (config.note) {
        foot.textContent = config.note;
        foot.dataset.kind = 'warning';
    } else {
        foot.dataset.kind = 'info';
        foot.textContent = config.footNote || (selection.model
            ? 'Pinned to this conversation, from your next message on.'
            : 'Proseview sends no model, so ' + config.agentLabel + ' uses its own configuration.');
    }

}

var _groupDraftScene = '';
var _groupSkillCatalogs = Object.create(null);
var _groupSkillRequests = Object.create(null);
var _groupModelCatalogs = Object.create(null);
var _groupModelCatalogTimes = Object.create(null);
var _groupModelRequests = Object.create(null);
var _groupProviderStatus = null;
var _groupProviderStatusAt = 0;
var _groupProviderRequest = null;

function groupHasNoProviders() {
    return !!(_groupProviderStatus && _groupProviderStatus.length &&
        _groupProviderStatus.every(function(provider) { return provider.available === false; }));
}

function groupLoadProviderStatus(force) {
    if (!force && _groupProviderStatus && Date.now() - _groupProviderStatusAt < 30000) return Promise.resolve(_groupProviderStatus);
    if (!_groupProviderRequest) _groupProviderRequest = discussApi('/api/discuss/agents', {}).then(function(data) {
        if (!data.ok || !Array.isArray(data.agents)) throw new Error(data.error || 'Could not check agent availability');
        _groupProviderStatus = data.agents; _groupProviderStatusAt = Date.now();
        return data.agents;
    }).finally(function() { _groupProviderRequest = null; });
    return _groupProviderRequest;
}

function groupDraftKey(path) {
    return 'proseview-group-draft:book:' + repoRoot;
}
function _groupSaveDraft(path) {
    if (!path) return;
    var session = _groupSessionsByScene[path];
    var input = document.getElementById('groupInput');
    try {
        var previous = JSON.parse(sessionStorage.getItem(groupDraftKey(path)) || '{}'), current = path === _groupDraftScene;
        sessionStorage.setItem(groupDraftKey(path), JSON.stringify({text: current ? _groupDraftInput : previous.text || '',
            selection: current ? _groupPendingSelection : previous.selection || '', target: current ? _groupTargetChoice : previous.target || 'auto',
            selectionScene: current ? _groupPendingSelectionScene : previous.selectionScene || '',
            groupId: session && session.id || '', participants: session && session.participants,
            providerChosen: !!(session && session.providerChosen),
            pending: session && session.managed ? [] : session && session.pendingMessages || [], outbox: session && session.outbox || [], height: current && input ? input.style.height : previous.height || '',
            autoHeight: current && input ? input._chatAutoHeight || '' : previous.autoHeight || ''}));
    } catch (error) { /* An unavailable draft store must not prevent sending. */ }
}
function _groupLoadDraft(path) {
    if (_groupDraftScene === path) return;
    if (_groupDraftScene) { _groupDraftScene = path; _groupSessionFor(path); return; }
    _groupDraftScene = path;
    var saved = {};
    try {
        var legacyKey = 'proseview-group-draft:' + (((typeof meta !== 'undefined' && meta[path]) || {}).abs_path || path);
        saved = JSON.parse(sessionStorage.getItem(groupDraftKey(path)) || sessionStorage.getItem(legacyKey) || '{}');
    } catch (error) {}
    _groupDraftInput = saved.text || ''; _groupPendingSelection = saved.selection || '';
    _groupPendingSelectionScene = saved.selectionScene || path;
    _groupTargetChoice = /^(critic[1-3]|both|all)$/.test(saved.target || '') ? saved.target : 'auto';
    var session = _groupSessionFor(path);
    if (!session.turns.length && !session.participants && Array.isArray(saved.participants) && saved.participants.length >= 2 && saved.participants.length <= 3
            && saved.participants.every(function(p) { return _groupSettings.library.profiles.some(function(available) { return available.id === p.id; }); })) {
        session.participants = _groupProfiles(saved.participants.map(function(p) { return p.id; }));
        session.participants.forEach(function(p, index) {
            if (saved.providerChosen && DISCUSS_AGENTS.indexOf(saved.participants[index].agent) >= 0) {
                p.agent = saved.participants[index].agent;
            }
            p.model = saved.participants[index].model || '';
            p.effort = saved.participants[index].effort || '';
        });
        if (saved.providerChosen) session.participants = _groupSnapshotPair(session.participants);
        session.participantsChosen = true;
        session.providerChosen = !!saved.providerChosen;
    }
    if (!session.pendingMessages && Array.isArray(saved.pending)) { session.pendingMessages = saved.pending; session.queuePaused = !!saved.pending.length; }
    session.composerHeight = saved.height || '';
    session.composerAutoHeight = saved.autoHeight || '';
    if (!session.outbox && Array.isArray(saved.outbox)) session.outbox = saved.outbox;
    if (!session.id) session.id = session.outbox && session.outbox.length ? session.outbox[0].group_id : saved.groupId || '';
}
function groupRequestedSeats(text, session) {
    var mentioned = _groupMentionRecipients(text);
    if (mentioned.length) return mentioned;
    session = session || _groupSessionFor(_groupCurrentScenePath());
    var count = (session && session.participants && session.participants.length) || 2;
    var allSeats = Array.from({length: count}, function(_, i) { return i + 1; });
    var effective = typeof _groupEffectiveTarget === 'function' ? _groupEffectiveTarget(session) : 'all';
    if (/^critic(\d+)$/.test(effective)) {
        var seatNum = Number(RegExp.$1);
        if (seatNum >= 1 && seatNum <= count) return [seatNum];
    }
    return allSeats;
}
function submitGroupComposerMessage(options) { return submitManagedGroupMessage(options); }
function groupLoadSkills(agent) {
    if (_groupSkillCatalogs[agent]) return Promise.resolve(_groupSkillCatalogs[agent]);
    if (!_groupSkillRequests[agent]) _groupSkillRequests[agent] = discussApi('/api/discuss/skills', {agent: agent})
        .then(function(data) { _groupSkillCatalogs[agent] = data.skills || []; return _groupSkillCatalogs[agent]; })
        .finally(function() { delete _groupSkillRequests[agent]; });
    return _groupSkillRequests[agent];
}
function groupSkillForInvitation(participant, text) {
    if (!/(?:^|\s)\$/.test(text)) return Promise.resolve(null);
    return groupLoadSkills(participant.agent).then(function(skills) {
        var named = skills.map(function(skill) {
            var found = new RegExp('(?:^|\\s)\\$' + skill.name.replace(/[.*+?^${}()|[\]\\]/g, '\\$&') + '(?=$|[\\s.,;:!?])').exec(text);
            return found ? {name: skill.name, path: skill.path, at: found.index} : null;
        }).filter(Boolean).sort(function(a, b) { return a.at - b.at; }).map(function(skill) { return {name: skill.name, path: skill.path}; });
        if (!named.length) return null;
        return named.length > 1 ? {name: named[0].name, path: named[0].path, also: named.slice(1)} : named[0];
    });
}
function groupLoadModelCatalog(agent, refresh) {
    var existing = _groupModelCatalogs[agent];
    if (!refresh && existing && !existing.unavailable && Date.now() - _groupModelCatalogTimes[agent] < 60000) return Promise.resolve(existing);
    if (!_groupModelRequests[agent]) _groupModelRequests[agent] = discussApi('/api/discuss/models', {agent: agent})
        .then(function(data) {
            _groupModelCatalogTimes[agent] = Date.now();
            _groupModelCatalogs[agent] = data.catalog;
            return data.catalog;
        })
        .finally(function() { delete _groupModelRequests[agent]; });
    return _groupModelRequests[agent];
}

function groupInsertContext(trigger) {
    var input = document.getElementById('groupInput');
    if (!input) return;
    focusChatInput(input);
    var start = input.selectionStart;
    input.setRangeText((start && !/\s/.test(input.value.charAt(start - 1)) ? ' ' : '') + trigger, start, input.selectionEnd, 'end');
    input.dispatchEvent(new Event('input', {bubbles: true}));
}
function createGroupModelControl(session, profile, modelStatus, refreshModelContext) {
    var wrap = elementWith('group-model-control');
    wrap.dataset.seat = profile.seat;
    var agentLabel = _groupAgentDisplay(profile.agent);
    var chip = document.createElement('button'); chip.type = 'button'; chip.className = 'discuss-model-chip';
    chip.setAttribute('aria-haspopup', 'dialog'); chip.setAttribute('aria-expanded', 'false');
    chip.disabled = !!modelStatus;
    if (modelStatus) chip.setAttribute('aria-describedby', modelStatus.id);
    var details = document.createElement('span'); details.className = 'group-model-details';
    var title = document.createElement('span'); title.className = 'group-model-title';
    var role = document.createElement('strong'); role.className = 'group-model-role'; role.textContent = profile.name;
    var summary = document.createElement('span');
    var caret = document.createElement('span'); caret.className = 'discuss-model-caret'; caret.textContent = '▾';
    caret.setAttribute('aria-hidden', 'true'); caret.hidden = chip.disabled;
    title.append(chatAgentMark(profile.agent), role);
    details.append(title, summary); chip.append(details, caret);
    var panel = elementWith('discuss-model-picker group-model-picker'); panel.hidden = true;
    panel.setAttribute('role', 'dialog'); panel.setAttribute('aria-label', 'Choose model for ' + profile.name);
    var head = elementWith('discuss-model-picker-head');
    var pickerTitle = elementWith('group-model-title');
    pickerTitle.append(chatAgentMark(profile.agent), profile.name + ' · ' + agentLabel);
    var close = document.createElement('button'); close.type = 'button'; close.className = 'group-header-btn'; close.textContent = 'Close';
    close.setAttribute('aria-label', 'Close model picker');
    close.onclick = function() { panel.hidden = true; chip.setAttribute('aria-expanded', 'false'); chip.focus(); };
    head.append(pickerTitle, close);
    var list = elementWith('discuss-model-list'); list.setAttribute('role', 'radiogroup'); list.setAttribute('aria-label', 'Model');
    list.tabIndex = -1;
    var desc = elementWith('discuss-model-effort-head');
    var effortLabel = document.createElement('strong'); effortLabel.textContent = 'Reasoning effort';
    var explanation = document.createElement('span'); desc.append(effortLabel, explanation);
    var efforts = elementWith('discuss-model-efforts'); efforts.setAttribute('role', 'group'); efforts.setAttribute('aria-label', 'Reasoning effort');
    var foot = elementWith('discuss-model-foot'); panel.append(head, list, desc, efforts, foot); wrap.append(chip, panel);
    var catalog = null, modelContext, note = '', providerWarning = '', providerUnavailable = false, catalogWarning = '';
    function inherited() { return (modelContext && modelContext.chat_models[profile.agent]) || {}; }
    function describeModel(model, effort) {
        var selection = inherited();
        var id = model || selection.model;
        var row = discussModelRow(catalog, id);
        var fallback = (modelContext && catalog && catalog.default) || {};
        return {
            name: (row && row.label) || id || fallback.label || fallback.model || (modelContext ? agentLabel + ' default' : 'Automatic model'),
            effort: effort || selection.effort || (!id && fallback.effort) || ''
        };
    }
    function paintChip() {
        var model = describeModel(profile.model, profile.effort);
        var warning = providerWarning || catalogWarning;
        var label = providerUnavailable ? 'Agent unavailable' : providerWarning ? 'Availability unknown' : catalogWarning ? 'Models unavailable' : model.name + (model.effort ? ' · ' + model.effort : '');
        summary.textContent = (warning ? '⚠ ' : '') + label;
        chip.dataset.warning = warning ? 'true' : 'false';
        chip.setAttribute('aria-label', 'Model for ' + profile.name + ': ' + agentLabel + ', ' + (warning || model.name + (model.effort ? ', effort ' + model.effort : '')));
        chip.title = warning || profile.name + ' · ' + agentLabel + ' · ' + label;
        if (!chip.disabled) chip.title += warning ? ' Open the picker to retry.' : '. Applies to the next message in this Group.';
        chip.dataset.inherited = !profile.model && !profile.effort ? 'true' : 'false';
    }
    function save(model, effort) {
        profile.model = model; profile.effort = effort;
        _groupSaveDraft(session.scene); _saveGroupSession(session); paintChip(); paintOptions();
    }
    function chooseModel(id) {
        if (!id) { note = ''; save('', ''); return; }
        var ladder = discussModelEfforts(catalog, id), requested = profile.effort || inherited().effort || (catalog.default || {}).effort || '';
        var supported = ladder.some(function(e) { return e.id === requested; });
        var effort = !requested || supported ? requested : ladder.length ? ladder[ladder.length - 1].id : '';
        note = requested && !supported ? requested + ' is not available on this model' + (effort ? '; using ' + effort + '.' : '.') : '';
        save(id, effort);
    }
    function paintOptions() {
        if (!catalog) return;
        var automatic = describeModel('', '');
        var followsChat = modelContext && modelContext.follows_chat;
        var inheritLabel = 'Automatic model';
        var description = modelContext === null ? 'Could not check the current model. Reopen to retry.' : 'Checking the current model…';
        if (modelContext) {
            inheritLabel = followsChat ? 'Same as individual chat' : 'Follow ' + agentLabel + ' settings';
            description = automatic.name + (automatic.effort ? ' · ' + automatic.effort : '');
            if (followsChat) description += ', from your ' + agentLabel + ' chat.';
        }
        renderChatModelOptions({catalog: catalog, selection: {model: profile.model || '', effort: profile.effort || ''},
            agentLabel: agentLabel, inheritLabel: inheritLabel,
            inheritDescription: description, inheritEffort: describeModel(profile.model, profile.effort).effort || 'Default',
            inheritEffortDescription: followsChat ? 'Inherited from the individual ' + agentLabel + ' chat' : 'Set by your ' + agentLabel + ' configuration',
            footNote: 'Applies to ' + profile.name + ' in this Group, from the next message. The reusable profile stays unchanged.',
            list: list, efforts: efforts, description: explanation, foot: foot, note: note,
            chooseModel: chooseModel, chooseEffort: function(value) { note = ''; save(profile.model, value); }});
    }
    function focusModelOption() {
        (list.querySelector('[aria-checked="true"]') || list.firstElementChild || close).focus();
    }
    chip.onclick = function() {
        var opening = panel.hidden;
        document.querySelectorAll('.group-model-picker').forEach(function(picker) { picker.hidden = true; });
        document.querySelectorAll('.group-model-control > button').forEach(function(button) { button.setAttribute('aria-expanded', 'false'); });
        panel.hidden = !opening; chip.setAttribute('aria-expanded', String(opening));
        if (!opening) return;
        if (catalog) { paintOptions(); focusModelOption(); }
        else {
            var loading = elementWith('reentry-skeleton');
            loading.setAttribute('aria-hidden', 'true');
            loading.append(document.createElement('span'), document.createElement('span'));
            var status = elementWith('sr-only', 'Loading models');
            status.setAttribute('role', 'status');
            list.replaceChildren(loading, status);
            list.focus();
        }
        refreshModelContext();
        loadCatalog(true).then(function() {
            if (!panel.hidden && catalog && document.activeElement === list) focusModelOption();
        });
    };
    wrap.updateModelContext = function(context) {
        modelContext = context;
        paintChip();
        if (!panel.hidden) paintOptions();
    };
    paintChip();
    function loadCatalog(force) {
        groupLoadProviderStatus(force).then(function(rows) {
            var provider = rows.find(function(row) { return row.id === profile.agent; });
            providerUnavailable = !!(provider && !provider.available);
            providerWarning = provider && !provider.available ? _groupAgentDisplay(profile.agent) + ': ' + (provider.reason || 'Agent unavailable') : '';
        }).catch(function(error) { providerUnavailable = false; providerWarning = 'Availability unknown: ' + error.message; })
            .finally(function() { if (chip.isConnected) paintChip(); });
        return groupLoadModelCatalog(profile.agent, force).then(function(value) {
            if (!value) throw new Error('No model catalogue was returned.');
            catalog = value; catalogWarning = ''; if (chip.isConnected) { paintChip(); paintOptions(); }
        }).catch(function(error) {
            catalog = null; catalogWarning = 'Models unavailable: ' + error.message;
            list.textContent = catalogWarning + ' Close and reopen to retry.';
            if (chip.isConnected) paintChip();
        });
    }
    loadCatalog();
    return wrap;
}
function renderGroupQuickSend(node, session) {
    var hasDraft = !!_groupDraftInput.trim();
    var allPresets = presetDiscussInstructions();
    var presets = allPresets.filter(function(value) { return _groupPendingSelection || !discussInstructionNeedsSelection(value); });
    var recents = recentDiscussInstructions().filter(function(value) { return allPresets.indexOf(value) < 0 && (_groupPendingSelection || !discussInstructionNeedsSelection(value)); });
    node.replaceChildren(); node.hidden = !presets.length && !recents.length;
    node.appendChild(elementWith('discuss-presets-label', 'Quick send:'));
    var controls = {choose: function(value, details) {
        if (hasDraft) return;
        if (details) details.open = false;
        var field = document.getElementById('groupInput'); field.value = value; _groupDraftInput = value;
        submitGroupComposerMessage();
    }, refresh: function() {
        renderGroupQuickSend(node, session);
        var details = node.querySelector('details'); if (details) { details.open = true; details.querySelector('summary').focus(); }
    }};
    var inline = elementWith('discuss-presets-inline');
    presets.slice(0, 3).forEach(function(value) {
        var button = document.createElement('button'); button.type = 'button'; button.className = 'discuss-preset-inline'; button.textContent = value;
        button.onclick = function() { controls.choose(value); }; inline.appendChild(button);
    });
    node.appendChild(inline);
    if (allPresets.length > presets.length || presets.length > 3 || recents.length || favoriteDiscussInstructions().length) appendDiscussPresetsMenu(node, allPresets, recents, controls);
    node.querySelectorAll('.discuss-preset-inline, .discuss-preset-menu-choice').forEach(function(button) { button.disabled = hasDraft; });
}
function createGroupComposer(session) {
    var composer = elementWith('group-composer'); composer.id = 'groupComposer';
    var targetRow = elementWith('group-composer-bar'), targetLeft = elementWith('group-composer-target');
    targetLeft.appendChild(elementWith('group-apply-label', 'To:'));
    var target = document.createElement('select'); target.id = 'groupTargetSelect'; target.className = 'group-target-select'; target.setAttribute('aria-label', 'Group message recipient');
    var allLabel = typeof _groupAllLabel === 'function' ? _groupAllLabel(session)
        : (typeof _groupBothLabel === 'function' ? _groupBothLabel(session) : 'Group (All editors)');
    var items = [{value: 'all', name: allLabel}];
    var participants = (session && session.participants && session.participants.length) ? session.participants : [{seat: 1}, {seat: 2}];
    participants.forEach(function(p, idx) {
        var s = p.seat || (idx + 1);
        var seatLabel = (typeof _groupSeatLabel === 'function' ? _groupSeatLabel(s, session) : _groupSeatName(s)) + ' only';
        items.push({value: 'critic' + s, name: seatLabel});
    });
    items.forEach(function(item) {
        var option = document.createElement('option'); option.value = item.value; option.textContent = item.name; target.appendChild(option);
    });
    var effectiveTarget = typeof _groupEffectiveTarget === 'function' ? _groupEffectiveTarget(session) : 'all';
    if (effectiveTarget === 'both') effectiveTarget = 'all';
    target.value = effectiveTarget; target.onchange = function() { _groupTargetChoice = target.value; _groupSaveDraft(session.scene); };
    targetLeft.appendChild(target); targetRow.appendChild(targetLeft); composer.appendChild(targetRow);
    if (_groupPendingSelection) {
        var selection = elementWith('discuss-selection-chip group-selection-chip'); selection.id = 'groupSelectionChip';
        var words = _groupPendingSelection.trim().split(/\s+/).length;
        var excerpt = elementWith('discuss-selection-chip-text', 'Selection · ' + words + ' words · “' + _groupPendingSelection.replace(/\s+/g, ' ').slice(0, 72) + '”'); excerpt.title = _groupPendingSelection;
        var remove = document.createElement('button'); remove.type = 'button'; remove.className = 'group-selection-clear'; remove.setAttribute('aria-label', 'Remove selection'); remove.textContent = '×';
        remove.onclick = function() {
            _groupPendingSelection = ''; _groupPendingSelectionScene = '';
            if (typeof clearPinnedSelectionHighlight === 'function') clearPinnedSelectionHighlight();
            _groupSaveDraft(session.scene); renderSceneGroupPane();
        };
        selection.append(excerpt, remove); composer.appendChild(selection);
    }
    var quick = elementWith('group-quick-send'); quick.id = 'groupQuickSend'; composer.appendChild(quick);
    var label = document.createElement('label'); label.className = 'sr-only'; label.htmlFor = 'groupInput'; label.textContent = 'Message the group'; composer.appendChild(label);
    var inputWrap = elementWith('group-input-wrap'), mirror = elementWith('group-input-mirror'); mirror.setAttribute('aria-hidden', 'true');
    var input = document.createElement('textarea'); input.id = 'groupInput'; input.className = 'group-input'; input.rows = 2; input.maxLength = 32768;
    input._groupChatSession = session; input._chatRichSnapshot = session._composerRichSnapshot;
    input._chatAutoHeight = session.composerAutoHeight || '';
    input.setAttribute('aria-describedby', 'groupMentionHint'); input.placeholder = _groupPendingSelection ? 'Ask about this selection…' : 'Message the group…';
    input.title = 'Enter to send · Shift+Enter for a new line';
    input.value = _groupDraftInput; if (session.composerHeight) input.style.height = session.composerHeight;
    inputWrap.append(mirror, input); composer.appendChild(inputWrap);
    var toolbar = elementWith('discuss-send-row group-send-row'), models = elementWith('group-model-controls');
    var modelStatus = null, messagePending = session.outbox && session.outbox.length;
    if (session.participants && session.participants.length && (messagePending || session.busy)) {
        modelStatus = elementWith('chat-input-status', messagePending
            ? 'Model settings are paused while your message is pending.'
            : 'Model settings are paused while the group replies.');
        modelStatus.id = 'groupModelStatus';
        composer.appendChild(modelStatus);
    }
    var plus = document.createElement('button'); plus.type = 'button'; plus.className = 'discuss-context-button'; plus.id = 'groupContextButton'; plus.textContent = '+';
    plus.setAttribute('aria-label', 'Add people, files and folders'); plus.setAttribute('aria-haspopup', 'listbox'); plus.onclick = function() { groupInsertContext('@'); };
    var modelContextRequest;
    function refreshModelContext() {
        if (modelContextRequest || !models.firstElementChild) return;
        modelContextRequest = discussApi('/api/discuss/group-chat-models', {scene: session.scene, group_id: session.id || ''})
            .then(function(context) { return context.ok && context.chat_models ? context : null; })
            .catch(function() { return null; })
            .then(function(context) {
                if (!models.isConnected) return;
                Array.from(models.children).forEach(function(control) { control.updateModelContext(context); });
            }).finally(function() { modelContextRequest = null; });
    }
    (session.participants || []).forEach(function(profile) {
        models.appendChild(createGroupModelControl(session, profile, modelStatus, refreshModelContext));
    });
    refreshModelContext();
    // Away from the scene the Group still works on it, so say which one.
    var away = typeof _sceneScopedViewIsOpen === 'function' && !_sceneScopedViewIsOpen();
    var scenePrefix = away ? (paths[curIdx] ? 'Last scene: ' : 'Scene: ') : '';
    var sees = elementWith('discuss-sees-slot'), current = elementWith('discuss-sees', scenePrefix + session.scene);
    current.dataset.scene = session.scene; current.dataset.away = String(away);
    current.title = 'Scene shared with the Group: ' + session.scene;
    sees.appendChild(current); targetRow.appendChild(sees);
    var sendActions = elementWith('group-send-actions');
    var sendNow = document.createElement('button'); sendNow.type = 'button'; sendNow.id = 'groupSendNowBtn'; sendNow.className = 'group-send-now-btn'; sendNow.textContent = 'Send now';
    sendNow.hidden = !session.busy; sendNow.disabled = !_groupDraftInput.trim();
    sendNow.title = 'Send now (⌘/Ctrl+Enter) · Steer or run immediately';
    sendNow.onclick = function() { sendGroupComposerMessage({mode: 'now'}); };
    var send = document.createElement('button'); send.type = 'button'; send.id = 'groupSendBtn'; send.className = 'group-send-btn'; send.textContent = session.busy ? 'Queue' : 'Send';
    send.disabled = !_groupDraftInput.trim(); send.title = 'Send (Enter) · Shift+Enter for a new line'; send.onclick = function() { sendGroupComposerMessage(); };
    sendActions.append(sendNow, send);
    toolbar.append(plus, models, sendActions); composer.appendChild(toolbar);
    var menu = elementWith('group-mention-menu'); menu.id = 'groupMentionMenu'; menu.setAttribute('role', 'listbox'); menu.setAttribute('aria-label', 'Mention an editor or project file'); menu.hidden = true;
    var connection = elementWith('group-connection-status'); connection.id = 'groupConnectionStatus'; connection.setAttribute('role', 'status'); composer.appendChild(connection);
    var hint = elementWith('sr-only'); hint.id = 'groupMentionHint'; hint.setAttribute('aria-live', 'polite'); composer.append(menu, hint);
    function syncGroupInputState() {
        _groupDraftInput = input.value; send.disabled = !_groupDraftInput.trim(); sendNow.disabled = !_groupDraftInput.trim(); _groupSaveDraft(session.scene);
        if (input._chatRich && input._chatRich.pending()) { send.disabled = true; sendNow.disabled = true; }
        paintGroupMentions(input, mirror); renderGroupQuickSend(quick, session);
    }
    input.oninput = syncGroupInputState;
    wireChatInputResize(input, 'Resize group message', function() {
        session.composerHeight = input.style.height;
        session.composerAutoHeight = input._chatAutoHeight || '';
        groupRememberScroll(document.getElementById('groupBody'), true);
        _groupSaveDraft(session.scene);
    });
    input.addEventListener('scroll', function() { paintGroupMentions(input, mirror); });
    wireChatMentionReplacement(input, _groupMentionOptions);
    _wireGroupMentions(input, menu, target, hint, function(nextValue) {
        input.value = nextValue;
        syncGroupInputState();
    });
    paintGroupMentions(input, mirror); renderGroupQuickSend(quick, session);
    editSelectionMount(editSelectionGroupScope(session), composer, input, quick, session);
    return composer;
}

document.addEventListener('mousedown', function(event) {
    if (event.target.closest && event.target.closest('.group-model-control')) return;
    document.querySelectorAll('.group-model-picker').forEach(function(panel) { panel.hidden = true; });
    document.querySelectorAll('.group-model-control > button').forEach(function(chip) { chip.setAttribute('aria-expanded', 'false'); });
});
document.addEventListener('keydown', function(event) {
    if (event.key !== 'Escape') return;
    var panel = document.querySelector('.group-model-picker:not([hidden])');
    if (!panel) return;
    event.preventDefault(); event.stopPropagation(); panel.hidden = true;
    var chip = panel.parentElement.querySelector('button'); chip.setAttribute('aria-expanded', 'false'); chip.focus();
}, true);

function groupClearEditedSelection(scenePath, files) {
    var selectedScene = _groupPendingSelectionScene || scenePath;
    if (!files.some(function(file) { var target = prosviewTargetForRepositoryPath(file); return target && target.kind === 'scene' && target.path === selectedScene; })) return;
    _groupPendingSelection = ''; _groupPendingSelectionScene = '';
    _groupSaveDraft(_groupDraftScene || scenePath);
}

function groupSkillMentionRanges(text) {
    var names = [];
    _groupMentionOptions().forEach(function(profile) {
        (_groupSkillCatalogs[profile.agent] || []).forEach(function(skill) { if (!names.includes(skill.name)) names.push(skill.name); });
    });
    names.sort(function(a, b) { return b.length - a.length; });
    var ranges = [], pattern = /(^|\s)\$/g, match;
    while ((match = pattern.exec(text))) {
        var start = match.index + match[0].length - 1, rest = text.slice(start + 1);
        var name = names.find(function(value) { return rest.startsWith(value) && (!rest.charAt(value.length) || /[\s.,;:!?)]/.test(rest.charAt(value.length))); });
        if (name) ranges.push({start: start, end: start + name.length + 1, kind: 'skill', name: name});
    }
    return ranges;
}
