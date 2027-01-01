// Source wrapping is formatting state, independent of the reader's line width.
var _pmWrappingDirty = false;
var _sceneWrapParser = null, _sceneWrapTokenizer = null, _sceneWrapKey = null;
var _sceneWrapTimer = null;
var _sceneWrapObservedStrip = null;
var _sceneWrapResizeObserver = typeof ResizeObserver === 'function'
    ? new ResizeObserver(syncSceneWrappingStripHeight) : null;
var _sceneWrap = {
    path: null, mode: sourceWrappingConfig.line_breaks ? 'inspect' : 'off', width: sourceWrappingConfig.width,
    automatic: sourceWrappingConfig.on_save, result: null, source: null,
    busy: false, writing: false, request: 0, version: 'after', expanded: null,
    undo: null, error: '', appliedCount: 0, setting: false
};

function buildSceneWrappingPlugin(PM) {
    if (!_sceneWrapKey) _sceneWrapKey = new PM.PluginKey('sourceWrapping');
    return new PM.Plugin({
        key: _sceneWrapKey,
        state: {
            init: function() { return PM.DecorationSet.empty; },
            apply: function(tr, set) {
                var next = tr.getMeta(_sceneWrapKey);
                return next !== undefined ? next : tr.docChanged ? PM.DecorationSet.empty : set.map(tr.mapping, tr.doc);
            }
        },
        props: {decorations: function(state) { return _sceneWrapKey.getState(state); }}
    });
}

function sceneWrappingSource() {
    return _pmEditMode ? serializeSceneEditorMarkdown() : (contents[paths[curIdx]] || '');
}

function sceneWrappingMounted(path, parser, tokenizer) {
    _sceneWrapParser = parser;
    _sceneWrapTokenizer = tokenizer;
    _pmWrappingDirty = false;
    _sceneWrap.path = path;
    _sceneWrap.request++;
    _sceneWrap.result = null;
    _sceneWrap.undo = null;
    _sceneWrap.expanded = _paragraphSourceDraft && _paragraphSourceDraft.ctx.path === path ? _paragraphSourceDraft.ctx.index : null;
    if (_paragraphSourceDraft && _paragraphSourceDraft.ctx.path !== path && !sceneParagraphSourceHasDraft()) _paragraphSourceDraft = null;
    if (_paragraphSourceUndo && (_paragraphSourceUndo.path !== path || _paragraphSourceUndo.after !== contents[path])) _paragraphSourceUndo = null;
    _sceneWrap.error = '';
    _sceneWrap.busy = false;
    if (_sceneWrap.mode !== 'off') {
        _sceneWrap.mode = 'inspect';
        refreshSceneWrapping();
    } else { renderSceneWrappingControls(); updateSceneWrappingDecorations(); }
}

function sceneWrappingDocumentChanged() {
    _sceneWrap.request++;
    _sceneWrap.result = null;
    _sceneWrap.undo = null;
    _sceneWrap.busy = false;
    _sceneWrap.expanded = null;
    if (_sceneWrap.mode !== 'off') {
        _sceneWrap.mode = 'inspect';
        clearTimeout(_sceneWrapTimer);
        _sceneWrapTimer = setTimeout(refreshSceneWrapping, 250);
    } else updateSceneWrappingDecorations();
}

function setSourceLineBreaks(enabled) {
    var mode = _sceneWrap.mode;
    if (mode !== 'preview' && mode !== 'applied') mode = enabled ? 'inspect' : 'off';
    setSceneWrappingMode(mode, {keepMenu: true, sourceLineBreaks: enabled});
}

function setSceneWrappingMode(mode, options) {
    options = options || {};
    if (!_pmView || !_sceneWrapParser) return;
    if (sceneParagraphSourceHasDraft()) { showUnsavedDialog({onContinue:function() { setSceneWrappingMode(mode, options); }}); return; }
    if (_paragraphSourceDraft && !cancelParagraphSourceEdit(false)) return;
    if (_sceneWrap.writing && mode !== 'off') return;
    if (!options.keepMenu) closeSceneToolbarMenus();
    if (typeof options.sourceLineBreaks === 'boolean' && sourceWrappingConfig.line_breaks !== options.sourceLineBreaks) {
        sourceWrappingConfig.line_breaks = options.sourceLineBreaks;
        saveSourcePreferences({source_line_breaks:sourceWrappingConfig.line_breaks});
    }
    if (_sceneWrap.mode === mode && typeof options.sourceLineBreaks === 'boolean') {
        renderSceneWrappingControls(); updateSceneWrappingDecorations(); return;
    }
    _sceneWrap.mode = mode;
    _sceneWrap.expanded = null;
    _sceneWrap.error = '';
    if (mode === 'off') {
        _sceneWrap.request++;
        _sceneWrap.busy = false;
        renderSceneWrappingControls();
        updateSceneWrappingDecorations();
    } else refreshSceneWrapping();
    if (mode === 'preview' && !options.keepMenu) {
        var width = document.getElementById('sceneWrapWidth');
        if (width) width.focus({preventScroll:true});
    }
}

function refreshSceneWrapping() {
    if (!_pmView || (_sceneWrap.mode === 'off' && _sceneWrap.expanded === null)) return;
    if (_paragraphSourceDraft) { renderSceneWrappingControls(); return; }
    var source = sceneWrappingSource(), path = paths[curIdx];
    _sceneWrap.source = source;
    _sceneWrap.busy = true;
    _sceneWrap.error = '';
    var request = ++_sceneWrap.request;
    renderSceneWrappingControls();
    updateSceneWrappingDecorations();
    if (window.PROSEVIEW_STATIC) {
        _sceneWrap.busy = false;
        _sceneWrap.error = 'Source breaks are available here. Open the local app to rewrap.';
        renderSceneWrappingControls();
        return;
    }
    fetch('/api/scene/wrapping/preview', {
        method: 'POST', headers: pvHeaders(),
        body: JSON.stringify({content: source, width: _sceneWrap.width})
    }).then(function(r) { return r.json(); }).then(function(result) {
        if (request !== _sceneWrap.request || path !== paths[curIdx] || source !== sceneWrappingSource()) return;
        if (!result.ok) throw new Error(result.error || 'Could not preview wrapping');
        // The browser uses the editor's own schema as a second independent
        // check, including any Markdown extensions not modeled by the server.
        if (!_sceneWrapParser.parse(result.content).eq(_pmView.state.doc)) {
            throw new Error('This document has formatting the editor cannot safely rewrap. Its source is unchanged.');
        }
        _sceneWrap.result = result;
        _sceneWrap.busy = false;
        renderSceneWrappingControls();
        updateSceneWrappingDecorations();
    }).catch(function(error) {
        if (request !== _sceneWrap.request) return;
        _sceneWrap.busy = false;
        _sceneWrap.error = error.message;
        renderSceneWrappingControls();
        updateSceneWrappingDecorations();
    });
}

function saveSceneWrappingPreference(enabled) {
    if (_sceneWrap.setting) return;
    _sceneWrap.setting = true;
    renderSceneWrappingControls();
    saveSourcePreferences({wrap_width: _sceneWrap.width, wrap_on_save: enabled}).then(function(ok) {
            if (ok) _sceneWrap.automatic = enabled;
        }).finally(function() {
            _sceneWrap.setting = false;
            renderSceneWrappingControls();
        });
}

function syncSceneWrappingStripHeight() {
    var strip = document.getElementById('sceneWrappingStrip');
    var content = document.querySelector('#sceneModal .modal-content');
    if (content) content.style.setProperty('--source-wrap-strip-height',
        (strip && !strip.hidden && strip.dataset.pinned === 'true' ? strip.offsetHeight : 0) + 'px');
}

function renderSceneWrappingControls() {
    var strip = document.getElementById('sceneWrappingStrip');
    if (!strip) return;
    var focused = strip.contains(document.activeElement) ? document.activeElement.id : null;
    if (_sceneWrapResizeObserver && _sceneWrapObservedStrip !== strip) {
        _sceneWrapResizeObserver.observe(strip); _sceneWrapObservedStrip = strip;
    }
    var active = _sceneWrap.mode !== 'off';
    strip.hidden = !active;
    strip.dataset.pinned = String(_sceneWrap.mode === 'preview' || _sceneWrap.mode === 'applied');
    syncSceneWrappingStripHeight();
    var button = document.getElementById('modalSourceBreaksBtn');
    if (button) button.setAttribute('aria-checked', String(sourceWrappingConfig.line_breaks));
    var content = document.querySelector('#sceneModal .modal-content');
    if (content) content.classList.toggle('wrap-inspecting', active);
    if (!active) return;
    var result = _sceneWrap.result;
    var preview = _sceneWrap.mode === 'preview';
    var applied = _sceneWrap.mode === 'applied';
    strip.innerHTML = '<div class="source-wrap-controls">'
        + '<strong>' + (applied ? 'Wrapping applied' : preview ? 'Preview Markdown line breaks' : 'Line wrapping') + '</strong>'
        + (applied ? '' : '<label>Wrap at <select id="sceneWrapWidth" aria-label="Source wrap width"></select></label>')
        + (preview ? '<div class="source-wrap-segmented" aria-label="Compare source wrapping"><button type="button" data-wrap-version="before">Current</button><button type="button" data-wrap-version="after">Preview</button></div>' : '')
        + '<span id="sceneWrapSummary" class="source-wrap-summary" role="status" aria-live="polite"></span>'
        + (applied ? '<button type="button" id="sceneWrapUndo">Undo</button>' : preview ? '<button type="button" id="sceneWrapCancel">Cancel</button><button type="button" id="sceneWrapApply" class="source-wrap-primary">' + (_pmEditMode ? 'Apply to draft' : 'Apply wrapping') + '</button>' : '<button type="button" id="sceneWrapPreview">Preview Markdown line breaks</button>')
        + '<button type="button" id="sceneWrapClose" aria-label="Hide line wrapping">×</button></div>'
        + (preview && !window.PROSEVIEW_STATIC
            ? '<label class="source-wrap-auto"><input type="checkbox" id="sceneWrapAuto" aria-describedby="sceneWrapAutoHint"> Wrap Markdown on save for this book</label>'
                + '<p class="source-wrap-preview-note" id="sceneWrapAutoHint">The scene editor wraps new and edited paragraphs at the selected width. Chat agents are asked to wrap the full scenes they edit.</p>'
            : '')
        + (preview ? '<p class="source-wrap-preview-note">Preview only. Apply to use these line breaks in your Markdown.</p>' : '')
        + '<p class="source-wrap-legend"><span aria-hidden="true">↵</span> ' + (preview && _sceneWrap.version === 'after' ? 'Proposed source line endings' : 'Source line endings') + ' · <span aria-hidden="true">¶</span> Paragraph ending · Select a margin number to open its Markdown</p>';
    var summary = document.getElementById('sceneWrapSummary');
    var count = result ? result.changed_paragraphs : _sceneWrap.appliedCount;
    var noun = count === 1 ? ' paragraph' : ' paragraphs';
    summary.textContent = _sceneWrap.error || (_sceneWrap.writing ? 'Saving wrapping…' : _sceneWrap.busy ? 'Checking wrapping…' : applied ? count + noun + ' · 0 words changed' : result ? count + noun + (preview ? ' · 0 words changed' : ' to rewrap') + (result.skipped_paragraphs ? ' · ' + result.skipped_paragraphs + ' left as written' : '') : '');
    var width = document.getElementById('sceneWrapWidth');
    if (width) {
        Array.from(new Set([72, 80, 100, _sceneWrap.width])).sort(function(a,b) { return a-b; }).forEach(function(n) {
            var option = document.createElement('option'); option.value = n; option.textContent = n + ' columns'; width.appendChild(option);
        });
        width.value = _sceneWrap.width;
        width.disabled = _pmSaveInFlight || _sceneWrap.setting || _sceneWrap.writing;
        width.onchange = function() {
            _sceneWrap.width = Number(width.value);
            if (_paragraphSourceDraft) { setParagraphSourceMargin(_sceneWrap.width); var margin = document.getElementById('paragraphSourceMargin'); if (margin) margin.value = _sceneWrap.width; }
            saveSourcePreferences({wrap_width:_sceneWrap.width});
            refreshSceneWrapping(); document.getElementById('sceneWrapWidth').focus();
        };
    }
    strip.querySelectorAll('[data-wrap-version]').forEach(function(b) {
        b.setAttribute('aria-pressed', String(_sceneWrap.version === b.dataset.wrapVersion));
        b.disabled = sceneParagraphSourceEditing();
        b.onclick = function() { _sceneWrap.version = b.dataset.wrapVersion; renderSceneWrappingControls(); updateSceneWrappingDecorations(); document.querySelector('[data-wrap-version="' + b.dataset.wrapVersion + '"]').focus(); };
    });
    var automatic = document.getElementById('sceneWrapAuto');
    if (automatic) {
        automatic.checked = _sceneWrap.automatic;
        automatic.disabled = _sceneWrap.setting || sceneParagraphSourceEditing();
        automatic.onchange = function() { saveSceneWrappingPreference(automatic.checked); };
    }
    var apply = document.getElementById('sceneWrapApply');
    if (apply) { apply.disabled = sceneParagraphSourceEditing() || _sceneWrap.busy || _sceneWrap.writing || _pmSaveInFlight || !result || !result.changed_paragraphs || !!_sceneWrap.error; apply.onclick = applySceneWrapping; }
    var inspect = document.getElementById('sceneWrapPreview');
    if (inspect) { inspect.disabled = sceneParagraphSourceEditing() || _sceneWrap.busy || !result || window.PROSEVIEW_STATIC; inspect.onclick = function() { _sceneWrap.version = 'after'; setSceneWrappingMode('preview'); }; }
    var cancel = document.getElementById('sceneWrapCancel');
    if (cancel) cancel.onclick = function() { setSceneWrappingMode('inspect'); };
    var undo = document.getElementById('sceneWrapUndo');
    if (undo) { undo.disabled = !_sceneWrap.undo || _sceneWrap.busy; undo.onclick = undoSceneWrapping; }
    document.getElementById('sceneWrapClose').onclick = function() { setSceneWrappingMode('off'); document.getElementById('sceneMoreBtn').focus({preventScroll:true}); };
    syncSceneWrappingStripHeight();
    var nextFocus = focused && document.getElementById(focused);
    if (nextFocus && !nextFocus.disabled) nextFocus.focus({preventScroll:true});
}

function syncSceneWrappingLineNumbers(source) {
    if (!_pmView || !lnPluginKey) return;
    var m = meta[paths[curIdx]] || {};
    var set = _buildLineNumberDecorations(_pmView.state.doc, source, m.txt_line_offset || 0, m.abs_path);
    if (set) _pmView.dispatch(_pmView.state.tr.setMeta(lnPluginKey, set).setMeta('addToHistory', false));
}

function sceneWrappingBlocks(source) {
    var tokens = _sceneWrapTokenizer.parse(source, {}), blocks = [];
    for (var i = 0; i < tokens.length; i++) {
        var t = tokens[i];
        if (t.level !== 0 || !t.map || t.nesting === -1) continue;
        blocks.push({token: t, inline: tokens[i + 1]});
        if (t.nesting === 1) for (var depth = 1; depth && ++i < tokens.length;) depth += tokens[i].nesting;
    }
    return blocks;
}

function sceneSourceBlockKind(token, node) {
    if (token.type === 'paragraph_open' && node.type.name === 'paragraph') return 'paragraph';
    if (token.type === 'callout_open' && node.type.name === 'callout') return 'callout';
    if (token.type === 'blockquote_open' && node.type.name === 'blockquote') return 'quote';
    if ((token.type === 'bullet_list_open' && node.type.name === 'bullet_list')
        || (token.type === 'ordered_list_open' && node.type.name === 'ordered_list')) return 'list';
    return null;
}

function sceneSourceBlockRange(token, rows) {
    var first = token.map[0], end = token.map[1];
    while (end > first && !rows[end - 1].trim()) end--;
    return [first, end];
}

function sceneWrappingInfo(kind, line, preview) {
    var result = _sceneWrap.result;
    var entries = result && (kind === 'paragraph' ? result.paragraphs : kind === 'callout' ? result.callouts : null);
    return entries && entries.find(function(entry) { return (preview ? entry.preview_line : entry.line) === line; });
}

function addSourceBreakDecorations(source, decorations) {
    var PM = window._PM;
    function mark(position, ending) {
        decorations.push(PM.Decoration.widget(position, function() {
            var el = document.createElement('span');
            el.className = ending ? 'source-wrap-mark source-wrap-paragraph-end' : 'source-wrap-mark';
            el.contentEditable = 'false'; el.setAttribute('aria-hidden','true'); return el;
        }, {side:-1,ignoreSelection:true}));
    }
    var inline = _sceneWrapTokenizer.parse(source, {}).filter(function(t) { return t.type === 'inline'; });
    var textblocks = [];
    _pmView.state.doc.descendants(function(node, pos, parent) {
        if (!node.isTextblock) return;
        if (!node.content.size && (node.type.name === 'callout_title'
            || (parent.type.name === 'callout' && node.type.name === 'paragraph'))) return false;
        if (node.type.spec.code) {
            for (var at = node.textContent.indexOf('\n'); at !== -1; at = node.textContent.indexOf('\n', at + 1)) mark(pos + 1 + at, false);
            mark(pos + 1 + node.content.size, true);
        } else textblocks.push({node:node,pos:pos});
        return false;
    });
    // Nested lists and quotes are included. If a custom block changes the
    // correspondence, leave it unmarked rather than guess source offsets.
    if (inline.length !== textblocks.length) return;
    inline.forEach(function(token, index) {
        var block = textblocks[index], plain = '', size = 0, breaks = [], supported = true;
        (token.children || []).forEach(function(t) {
            if (t.type === 'softbreak') { breaks.push(size); plain += ' '; size++; }
            else if (t.type === 'hardbreak') { breaks.push(size); size++; }
            else if (t.type === 'image') size++;
            else if (t.type === 'text' || t.type === 'code_inline') { plain += t.content; size += t.content.length; }
            else if (t.nesting === 0) supported = false;
        });
        if (!supported || plain !== block.node.textContent || size !== block.node.content.size) return;
        breaks.forEach(function(at) { mark(block.pos + 1 + at, false); });
        mark(block.pos + 1 + block.node.content.size, true);
    });
}

function updateSceneWrappingDecorations() {
    if (!_pmView || !_sceneWrapKey || !_sceneWrapTokenizer) return;
    var focusedGutter = document.activeElement && document.activeElement.matches('.source-wrap-gutter')
        ? document.activeElement.dataset.sourceBlock : null;
    var PM = window._PM, decorations = [];
    if (_lineNumbersOn || sourceWrappingConfig.line_breaks || _sceneWrap.mode !== 'off' || _sceneWrap.expanded !== null) {
        var preview = _sceneWrap.mode === 'preview' && _sceneWrap.version === 'after' && !!_sceneWrap.result;
        var source = preview ? _sceneWrap.result.content : sceneWrappingSource();
        var blocks = sceneWrappingBlocks(source), rows = source.split('\n');
        var sourceBase = (meta[paths[curIdx]] && meta[paths[curIdx]].txt_line_offset) || 0;
        _pmView.dom.style.setProperty('--source-gutter-digits', String(rows.length + sourceBase).length);
        if (blocks.length === _pmView.state.doc.childCount) _pmView.state.doc.forEach(function(node, offset, index) {
            var block = blocks[index], token = block.token;
            var kind = sceneSourceBlockKind(token, node);
            if (!kind) return;
            var range = sceneSourceBlockRange(token, rows);
            var info = sceneWrappingInfo(kind, range[0] + 1, preview);
            decorations.push(PM.Decoration.node(offset, offset + node.nodeSize, {class: 'source-wrap-' + kind + (info && info.changed ? ' source-wrap-changed' : '')}));
            if (_lineNumbersOn) decorations.push(PM.Decoration.widget(offset + 1, function() {
                return buildSceneSourceGutter(range,index,kind);
            }, {side: -1, ignoreSelection: true}));
            if (_sceneWrap.expanded === index) decorations.push(PM.Decoration.widget(offset + node.nodeSize, function() {
                return buildSceneWrappingDetail(info, rows.slice(range[0], range[1]).join('\n'), range[0] + 1,index,kind);
            }, {side: -1, ignoreSelection: true, key:_paragraphSourceDraft && _paragraphSourceDraft.ctx.index === index ? 'paragraph-source-' + _paragraphSourceDraft.session : undefined, stopEvent: function() { return true; }}));
        });
        if (sourceWrappingConfig.line_breaks || _sceneWrap.mode === 'preview') addSourceBreakDecorations(source, decorations);
    }
    _pmView.dispatch(_pmView.state.tr.setMeta(_sceneWrapKey, PM.DecorationSet.create(_pmView.state.doc, decorations)).setMeta('addToHistory', false));
    var nextGutter = focusedGutter != null && document.querySelector('.source-wrap-gutter[data-source-block="' + focusedGutter + '"]');
    if (nextGutter) nextGutter.focus({preventScroll:true});
    syncSceneBookmarkSourcePositions();
}

function buildSceneSourceGutter(range, index, kind) {
    var button = document.createElement('button');
    button.type = 'button'; button.className = 'source-wrap-gutter'; button.contentEditable = 'false';
    button.dataset.sourceBlock = String(index);
    var base = (meta[paths[curIdx]] && meta[paths[curIdx]].txt_line_offset) || 0;
    var start = range[0] + base + 1, end = range[1] + base;
    function number(value) { var el = document.createElement('span'); el.className = 'source-wrap-line'; el.dataset.sourceLine = value; el.setAttribute('aria-hidden','true'); return el; }
    if (end > start && _sourceLineNumberStyle === 'range') {
        button.classList.add('source-wrap-gutter-range');
        button.style.setProperty('--source-line-digits',String(end).length);
        var stem = document.createElement('span'); stem.className = 'source-wrap-range-stem'; stem.setAttribute('aria-hidden','true');
        button.append(number(start),stem,number(end));
        button.setAttribute('aria-description', 'Ends at line ' + end);
    } else button.appendChild(number(start));
    button.setAttribute('aria-label', 'Inspect Markdown source at line ' + start);
    button.setAttribute('aria-expanded', String(_sceneWrap.expanded === index));
    button.onclick = function() {
        function toggle() {
            _sceneWrap.expanded = _sceneWrap.expanded === index ? null : index;
            if (_sceneWrap.expanded !== null && !_sceneWrap.result) refreshSceneWrapping();
            else updateSceneWrappingDecorations();
            var next = document.querySelector('.source-wrap-gutter[data-source-block="' + index + '"]');
            if (next) next.focus({preventScroll:true});
            if (kind !== 'paragraph' && _sceneWrap.expanded === index) {
                var panel = document.querySelector('.source-wrap-detail');
                if (panel) panel.scrollIntoView({block:'nearest',behavior:'instant'});
            }
        }
        if (sceneParagraphSourceHasDraft()) { showUnsavedDialog({onContinue:toggle}); return; }
        if (_paragraphSourceDraft && !cancelParagraphSourceEdit(false)) return;
        toggle();
    };
    return button;
}

function buildSceneWrappingDetail(info, fallback, line,index,kind) {
    if (_paragraphSourceDraft && _paragraphSourceDraft.ctx.index === index && _paragraphSourceDraft.ctx.path === paths[curIdx]) return buildParagraphSourceEditor(_paragraphSourceDraft);
    var editable = kind === 'paragraph' || kind === 'callout';
    var ctx = editable ? paragraphSourceContext(index) : null;
    var blockLabel = kind === 'list' ? 'List' : kind === 'quote' ? 'Block quote' : kind === 'callout' ? 'Callout' : 'Paragraph';
    var box = document.createElement('section'); box.className = 'source-wrap-detail'; box.contentEditable = 'false'; box.setAttribute('aria-label', blockLabel + ' Markdown source');
    var head = document.createElement('div'); head.className = 'source-wrap-detail-head';
    var title = document.createElement('span'); title.textContent = 'Markdown source'; head.appendChild(title);
    var shown = paragraphSourceText(ctx ? ctx.before : info ? info.before : fallback);
    var base = (meta[paths[curIdx]] && meta[paths[curIdx]].txt_line_offset) || 0;
    var firstLine = base + (ctx ? ctx.line : info ? info.line : line);
    var pre = buildSourceColumnBox('pre',shown,firstLine,blockLabel);
    var field = pre.querySelector('pre');
    if (ctx && !_pmEditMode && !window.PROSEVIEW_STATIC) {
        field.tabIndex = 0; field.setAttribute('role','button'); field.setAttribute('aria-label','Edit ' + kind + ' Markdown');
        field.title = 'Click to edit this ' + kind + '’s Markdown';
        field.onclick = function(event) {
            var selection = window.getSelection();
            if (selection && !selection.isCollapsed && field.contains(selection.anchorNode) && field.contains(selection.focusNode)) return;
            var caret = 0;
            var point = document.caretPositionFromPoint ? document.caretPositionFromPoint(event.clientX,event.clientY) : null;
            var range = !point && document.caretRangeFromPoint ? document.caretRangeFromPoint(event.clientX,event.clientY) : null;
            var node = point ? point.offsetNode : range && range.startContainer;
            var at = point ? point.offset : range && range.startOffset;
            if (node && field.contains(node)) {
                var prefix = document.createRange(); prefix.selectNodeContents(field); prefix.setEnd(node,at); caret = prefix.toString().length;
            }
            editParagraphSource(ctx, shown, {at:caret,left:field.scrollLeft,top:field.scrollTop});
        };
        field.onkeydown = function(event) { if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); editParagraphSource(ctx, shown); } };
    }
    var foot = document.createElement('p');
    foot.textContent = 'Source line ' + firstLine + (field.tabIndex === 0 ? ' · Click the text to edit' : '');
    if (!editable) {
        foot.textContent += ' · Use Edit mode to edit this ' + blockLabel.toLowerCase() + '.';
        box.append(head,pre,foot); return box;
    }
    var actions = document.createElement('div'); actions.className = 'source-wrap-detail-actions';
    var status = document.createElement('span'); status.className = 'source-wrap-detail-status'; status.setAttribute('role','status');
    if (_paragraphSourceNotice && _paragraphSourceNotice.path === paths[curIdx] && _paragraphSourceNotice.index === index) status.textContent = _paragraphSourceNotice.text;
    var rewrap = document.createElement('button'); rewrap.type = 'button'; rewrap.textContent = 'Rewrap this ' + kind; rewrap.disabled = !ctx || !ctx.info || !ctx.info.changed || _sceneWrap.busy || _sceneWrap.writing || window.PROSEVIEW_STATIC; rewrap.onclick = function() { rewrapThisParagraph(ctx); };
    var canUndo = _paragraphSourceUndo && _paragraphSourceUndo.path === paths[curIdx] && _paragraphSourceUndo.index === index && !_pmEditMode;
    if (!status.textContent) status.textContent = _sceneWrap.error || (_sceneWrap.writing ? 'Saving ' + kind + '…' : _sceneWrap.busy ? 'Checking wrapping…' : ctx && ctx.info && !ctx.info.changed ? 'Already wrapped at ' + _sceneWrap.width + ' columns' : 'Wrap at ' + _sceneWrap.width + ' columns · prose is preserved');
    actions.appendChild(status);
    if (!canUndo || (ctx && ctx.info && ctx.info.changed)) actions.appendChild(rewrap);
    if (canUndo) {
        var undo = document.createElement('button'); undo.type = 'button'; undo.textContent = 'Undo'; undo.setAttribute('aria-label','Undo ' + kind + ' change'); undo.disabled = _sceneWrap.writing; undo.onclick = undoParagraphSource; actions.appendChild(undo);
    }
    box.append(head, pre, foot,actions); return box;
}

function applySceneWrapping() {
    var s = _sceneWrap, result = s.result;
    if (!result || s.busy || s.writing || _pmSaveInFlight) return;
    if (s.path !== paths[curIdx] || s.source !== sceneWrappingSource()) { s.mode = 'inspect'; refreshSceneWrapping(); return; }
    s.appliedCount = result.changed_paragraphs;
    if (_pmEditMode) {
        var blocks = markdownSourceBlocks(_sceneWrapTokenizer, result.content, _pmView.state.doc, sceneEditorSerializer(window._PM));
        if (!blocks || !_sceneWrapParser.parse(result.content).eq(_pmView.state.doc)) return;
        s.undo = {kind: 'draft', blocks: _pmSourceBlocks, dirty: _pmWrappingDirty};
        _pmSourceBlocks = blocks;
        syncSceneWrappingLineNumbers(result.content);
        _pmWrappingDirty = true;
        refreshSceneDirtyState();
        s.mode = 'applied'; s.result = null; s.expanded = null;
        renderSceneWrappingControls(); updateSceneWrappingDecorations();
        _pmView.focus();
    } else writeSceneWrapping(s.source, result.content, false);
}

function writeSceneWrapping(before, after, undoing) {
    if (_sceneWrap.writing) return;
    var s = _sceneWrap, path = paths[curIdx], request = ++s.request;
    var submittedDoc = _pmView.state.doc;
    var m = meta[path] || {};
    s.busy = true; s.writing = true; s.error = ''; renderSceneWrappingControls();
    _pendingSelfReloads++;
    fetch('/api/scene/wrapping/write', {method: 'POST', headers: pvHeaders(), body: JSON.stringify({path:path, before:before, content:after, open_mtime:m.mtime})})
        .then(function(r) { return r.json(); }).then(function(data) {
            if (!data.ok) throw new Error(data.error || 'Could not apply wrapping');
            contents[path] = data.content;
            if (meta[path]) { meta[path].mtime = data.mtime; meta[path].revision = data.revision; }
            if (_pmView && _pmViewPath === path) {
                _pmSourceBlocks = markdownSourceBlocks(_sceneWrapTokenizer, after, submittedDoc, sceneEditorSerializer(window._PM));
                syncSceneWrappingLineNumbers(after);
            }
            if (path !== paths[curIdx] || request !== s.request) return;
            s.undo = undoing ? null : {kind:'file', before:before, after:after};
            s.mode = undoing ? 'inspect' : 'applied'; s.busy = false; s.result = null; s.expanded = null;
            renderSceneWrappingControls(); updateSceneWrappingDecorations();
            if (typeof loadSceneHistory === 'function') loadSceneHistory(path);
            if (undoing) refreshSceneWrapping();
        }).catch(function(e) { if (request !== s.request) return; s.busy = false; s.error = e.message; renderSceneWrappingControls(); })
        .finally(function() {
            s.writing = false; renderSceneWrappingControls();
            if (_scenesChangedOnDisk[path]) refreshContent([path]);
            setTimeout(function() { if (_pendingSelfReloads > 0) _pendingSelfReloads--; }, 4000);
        });
}

function undoSceneWrapping() {
    var s = _sceneWrap, undo = s.undo;
    if (!undo || s.busy || _pmSaveInFlight) return;
    if (undo.kind === 'draft') {
        _pmSourceBlocks = undo.blocks; _pmWrappingDirty = undo.dirty; s.undo = null;
        syncSceneWrappingLineNumbers(serializeSceneEditorMarkdown());
        refreshSceneDirtyState(); setSceneWrappingMode('inspect');
    } else if (!_pmEditMode && sceneWrappingSource() === undo.after) writeSceneWrapping(undo.after, undo.before, true);
}

document.addEventListener('keydown', function(e) {
    if (typeof _unsavedDialog !== 'undefined' && _unsavedDialog) return;
    if (_paragraphSourceDraft && document.documentElement.dataset.view === 'scene' && !document.querySelector('dialog[open]')) {
        if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 's') { e.preventDefault(); e.stopImmediatePropagation(); saveParagraphSourceEdit(); return; }
        if (e.key === 'Escape') {
            e.preventDefault(); e.stopImmediatePropagation();
            if (sceneToolbarMenuIsOpen()) closeSceneToolbarMenus({restoreFocus:true});
            else if (sceneParagraphSourceHasDraft()) showUnsavedDialog({onContinue:closeParagraphSourcePanel});
            else closeParagraphSourcePanel();
            return;
        }
    }
    if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 's' && _pmEditMode && e.target.closest && e.target.closest('#sceneWrappingStrip, .source-wrap-detail')) {
        e.preventDefault(); e.stopImmediatePropagation();
        if (_pmDirty) saveSceneEdit();
        else if (!_pmSaveInFlight) cancelSceneEdit();
        return;
    }
    if (e.key !== 'Escape' || e.defaultPrevented || document.documentElement.dataset.view !== 'scene') return;
    if (sceneToolbarMenuIsOpen()) return;
    if (_sceneWrap.expanded !== null) closeParagraphSourcePanel();
    else if (_pmEditMode) return;
    else if (_sceneWrap.mode !== 'off') setSceneWrappingMode(_sceneWrap.mode === 'preview' ? 'inspect' : 'off');
    else return;
    e.preventDefault(); e.stopImmediatePropagation();
}, true);
