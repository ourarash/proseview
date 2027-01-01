// A source editor for one paragraph or callout, independent of the prose editor's mode.
var _paragraphSourceDraft = null, _paragraphSourcePending = null;
var _paragraphSourceUndo = null, _paragraphSourceNotice = null, _paragraphSourceSession = 0;

function sceneParagraphSourceEditing() { return !!(_paragraphSourceDraft || _paragraphSourcePending); }
function sceneParagraphSourceHasDraft() {
    return !!_paragraphSourcePending || !!(_paragraphSourceDraft && _paragraphSourceDraft.value !== _paragraphSourceDraft.original);
}
function paragraphSourceText(text) { return text.replace(/\r\n?/g, '\n').replace(/\n$/, ''); }
function paragraphSourceNode(tag, cls, text) {
    var el = document.createElement(tag); if (cls) el.className = cls; if (text != null) el.textContent = text; return el;
}

function paragraphSourceContext(index) {
    if (!_pmView || !_sceneWrapTokenizer) return null;
    var source = sceneWrappingSource(), blocks = sceneWrappingBlocks(source), block = blocks[index];
    var doc = _pmView.state.doc;
    if (blocks.length !== doc.childCount || !block) return null;
    var kind = sceneSourceBlockKind(block.token, doc.child(index));
    if (kind !== 'paragraph' && kind !== 'callout') return null;
    var starts = [0];
    for (var i = source.indexOf('\n'); i !== -1; i = source.indexOf('\n', i + 1)) starts.push(i + 1);
    var range = sceneSourceBlockRange(block.token, source.split('\n'));
    var first = range[0], end = range[1];
    var lo = starts[first], hi = end < starts.length ? starts[end] : source.length;
    var info = _sceneWrap.source === source && sceneWrappingInfo(kind, first + 1, false);
    return {index:index, kind:kind, path:paths[curIdx], scene:source, line:first + 1, before:source.slice(lo,hi),
        lo:lo, hi:hi, info:info, doc:doc, mtime:_pmEditMode ? _pmOpenMtime : meta[paths[curIdx]].mtime};
}

function paragraphSourceCandidate(ctx, value, formattingOnly) {
    if (!ctx || paths[curIdx] !== ctx.path || sceneWrappingSource() !== ctx.scene) throw new Error('The scene changed. Reopen the Markdown source.');
    var text = paragraphSourceText(value);
    if (!text.trim() || /(^|\n)[ \t]*(\n|$)/.test(text)) throw new Error('Keep this as one ' + ctx.kind + '. Use Edit mode to change the scene structure.');
    var blocks = sceneWrappingBlocks(text);
    if (blocks.length !== 1 || blocks[0].token.type !== ctx.kind + '_open' || blocks[0].token.map[0] !== 0 || blocks[0].token.map[1] !== text.split('\n').length) throw new Error('Keep this as one ' + ctx.kind + '. Use Edit mode to change the scene structure.');
    var replacement = text + (ctx.before.endsWith('\n') ? '\n' : '');
    var content = ctx.scene.slice(0,ctx.lo) + replacement + ctx.scene.slice(ctx.hi);
    var doc = _sceneWrapParser.parse(content);
    if (doc.childCount !== ctx.doc.childCount || doc.child(ctx.index).type.name !== ctx.kind) throw new Error('That Markdown changes the ' + ctx.kind + ' structure.');
    for (var k = 0; k < doc.childCount; k++) {
        if (k !== ctx.index && !doc.child(k).eq(ctx.doc.child(k))) throw new Error('That Markdown would affect text outside this ' + ctx.kind + '.');
    }
    if (formattingOnly && !doc.eq(ctx.doc)) throw new Error('Rewrapping must preserve the prose and Markdown structure.');
    return {content:content, replacement:replacement, doc:doc};
}

function buildSourceColumnBox(tag, text, startLine, label) {
    var editor = SourceEditor.create({value:text, editable:tag === 'textarea', language:'markdown',
        startLine:startLine, margin:_sceneWrap.width, label:label + ' Markdown'});
    editor.element.classList.add('source-wrap-column-box');
    return editor.element;
}

function setParagraphSourceMargin(width) {
    if (!Number.isInteger(width) || width < 40 || width > 200) return;
    var changed = _sceneWrap.width !== width;
    _sceneWrap.width = width;
    if (changed) saveSourcePreferences({wrap_width:width});
    document.querySelectorAll('.source-wrap-column-box').forEach(function(box) { SourceEditor.get(box).setMargin(width); });
    renderSceneWrappingControls();
}

function editParagraphSource(ctx, shown, caret) {
    if (_pmEditMode || window.PROSEVIEW_STATIC || _sceneWrap.writing || _paragraphSourcePending) return;
    if (_paragraphSourceDraft) return;
    try { paragraphSourceCandidate(ctx,ctx.before,false); } catch (e) { _sceneWrap.error = e.message; renderSceneWrappingControls(); return; }
    _paragraphSourceDraft = {ctx:ctx, original:paragraphSourceText(ctx.before), value:paragraphSourceText(shown),
        session:++_paragraphSourceSession, error:'', busy:false};
    if (_sceneWrap.mode !== 'off') _sceneWrap.mode = 'inspect';
    _sceneWrap.expanded = ctx.index;
    renderSceneWrappingControls(); updateSceneWrappingDecorations();
    var field = document.querySelector('.source-wrap-detail textarea');
    if (field) {
        var at = caret ? Math.max(0,Math.min(field.value.length,caret.at)) : 0;
        field.setSelectionRange(at,at); field.focus({preventScroll:true});
        field.scrollLeft = caret ? caret.left : 0; field.scrollTop = caret ? caret.top : 0;
    }
}

function paragraphSourceDraftValidation() {
    var draft = _paragraphSourceDraft;
    if (!draft) return '';
    try { paragraphSourceCandidate(draft.ctx,draft.value,false); return ''; } catch (e) { return e.message; }
}

function syncParagraphSourceEditor() {
    var draft = _paragraphSourceDraft; if (!draft) return;
    var status = document.getElementById('paragraphSourceStatus');
    var error = draft.error || paragraphSourceDraftValidation();
    var kind = draft.ctx.kind;
    if (status) status.textContent = draft.busy ? 'Saving ' + kind + '…' : error || (draft.value === draft.original ? 'Manual line breaks are kept' : 'Unsaved ' + kind + ' changes');
    var save = document.getElementById('paragraphSourceSave');
    if (save) save.disabled = !!_paragraphSourcePending || draft.busy || !!error || draft.value === draft.original;
    ['paragraphSourceWrap','paragraphSourceCancel','paragraphSourceMargin'].forEach(function(id) { var el = document.getElementById(id); if (el) el.disabled = !!_paragraphSourcePending || draft.busy; });
    var field = document.querySelector('.source-wrap-detail textarea');
    if (field) {
        SourceEditor.get(field.parentElement).setValue(field.value);
        field.readOnly = draft.busy; field.setAttribute('aria-invalid', String(!!error));
    }
}

function buildParagraphSourceEditor(draft) {
    var kind = draft.ctx.kind, label = kind === 'callout' ? 'Callout' : 'Paragraph';
    var box = paragraphSourceNode('section','source-wrap-detail source-wrap-editing'); box.contentEditable = 'false'; box.setAttribute('aria-label',label + ' Markdown source');
    var head = paragraphSourceNode('div','source-wrap-detail-head');
    head.appendChild(paragraphSourceNode('span','','Edit ' + kind + ' Markdown'));
    var margin = paragraphSourceNode('label','source-wrap-margin-label','Margin ');
    var number = document.createElement('input'); number.type = 'number'; number.min = 40; number.max = 200; number.step = 1; number.value = _sceneWrap.width; number.id = 'paragraphSourceMargin'; number.setAttribute('aria-label','Source margin column');
    number.oninput = function() { var width = Number(number.value); if (number.validity.valid && Number.isInteger(width)) setParagraphSourceMargin(width); };
    number.onchange = function() { if (!number.validity.valid) { number.reportValidity(); number.value = _sceneWrap.width; } };
    margin.append(number,paragraphSourceNode('span','',' columns')); head.appendChild(margin);
    var base = (meta[draft.ctx.path] && meta[draft.ctx.path].txt_line_offset) || 0;
    var area = buildSourceColumnBox('textarea',draft.value,base + draft.ctx.line,label), field = area.querySelector('textarea');
    field.setAttribute('aria-describedby','paragraphSourceStatus');
    field.oninput = function() { draft.value = field.value; draft.error = ''; syncParagraphSourceEditor(); renderSceneWrappingControls(); };
    var actions = paragraphSourceNode('div','source-wrap-detail-actions');
    var status = paragraphSourceNode('span','source-wrap-detail-status'); status.id = 'paragraphSourceStatus'; status.setAttribute('role','status'); status.setAttribute('aria-live','polite');
    var wrap = paragraphSourceNode('button','','Wrap text'); wrap.type = 'button'; wrap.id = 'paragraphSourceWrap'; wrap.onclick = wrapParagraphSourceDraft;
    var cancel = paragraphSourceNode('button','','Cancel'); cancel.type = 'button'; cancel.id = 'paragraphSourceCancel'; cancel.onclick = function() { cancelParagraphSourceEdit(); };
    var save = paragraphSourceNode('button','source-wrap-detail-primary','Save ' + kind); save.type = 'button'; save.id = 'paragraphSourceSave'; save.onclick = function() { saveParagraphSourceEdit(); };
    actions.append(status,wrap,cancel,save); box.append(head,area,actions);
    setTimeout(syncParagraphSourceEditor,0); return box;
}

function wrapParagraphSourceDraft() {
    var draft = _paragraphSourceDraft; if (!draft || draft.busy || _paragraphSourcePending) return;
    var value = draft.value; draft.busy = true; draft.error = ''; syncParagraphSourceEditor();
    fetch('/api/scene/wrapping/preview',{method:'POST',headers:pvHeaders(),body:JSON.stringify({content:value,width:_sceneWrap.width})})
        .then(function(r) { return r.json(); }).then(function(data) {
            if (!data.ok) throw new Error(data.error || 'Could not wrap this draft');
            paragraphSourceCandidate(draft.ctx,data.content,false);
            if (_paragraphSourceDraft !== draft) return;
            draft.value = paragraphSourceText(data.content);
            var field = document.querySelector('.source-wrap-detail textarea'); if (field) field.value = draft.value;
        }).catch(function(e) { draft.error = e.message; }).finally(function() { draft.busy = false; syncParagraphSourceEditor(); });
}

function cancelParagraphSourceEdit(refresh) {
    if (_paragraphSourcePending || (_paragraphSourceDraft && _paragraphSourceDraft.busy)) return false;
    var draft = _paragraphSourceDraft; _paragraphSourceDraft = null;
    renderSceneWrappingControls(); updateSceneWrappingDecorations();
    if (refresh !== false && draft && typeof _scenesChangedOnDisk !== 'undefined' && _scenesChangedOnDisk[draft.ctx.path]) refreshContent([draft.ctx.path]);
    return true;
}

function saveParagraphSourceEdit(onSaved) {
    if (_paragraphSourcePending) return _paragraphSourcePending.promise.then(function(ok) { if (ok && onSaved) onSaved(); return ok; });
    var draft = _paragraphSourceDraft;
    if (!draft || draft.busy) return Promise.resolve(false);
    if (draft.value === draft.original) { cancelParagraphSourceEdit(false); if (onSaved) onSaved(); return Promise.resolve(true); }
    return writeParagraphSource(draft.ctx,draft.value,false,false,onSaved);
}

function rewrapThisParagraph(ctx) {
    if (!ctx || !ctx.info || !ctx.info.changed || sceneParagraphSourceEditing() || _sceneWrap.writing) return;
    try {
        var candidate = paragraphSourceCandidate(ctx,ctx.info.after,true);
        if (_pmEditMode) {
            _sceneWrap.source = ctx.scene;
            _sceneWrap.result = {content:candidate.content,changed_paragraphs:ctx.info.changed_paragraphs || 1};
            applySceneWrapping(); _sceneWrap.expanded = ctx.index; updateSceneWrappingDecorations();
        } else writeParagraphSource(ctx,ctx.info.after,true,false);
    } catch (e) { _sceneWrap.error = e.message; renderSceneWrappingControls(); }
}

function undoParagraphSource() {
    var undo = _paragraphSourceUndo;
    if (!undo || _pmEditMode || sceneParagraphSourceEditing()) return;
    var ctx = paragraphSourceContext(undo.index);
    if (!ctx || ctx.path !== undo.path || ctx.scene !== undo.after) { _sceneWrap.error = 'The scene changed after this source edit. Its earlier version is in History.'; renderSceneWrappingControls(); return; }
    return writeParagraphSource(ctx,undo.beforeParagraph,false,true);
}

function writeParagraphSource(ctx,value,formattingOnly,undoing,onSaved) {
    if (_paragraphSourcePending || _pmEditMode) return Promise.resolve(false);
    var candidate;
    try { candidate = paragraphSourceCandidate(ctx,value,formattingOnly); }
    catch (e) { if (_paragraphSourceDraft) { _paragraphSourceDraft.error = e.message; syncParagraphSourceEditor(); } return Promise.resolve(false); }
    var draft = _paragraphSourceDraft, pending = {ctx:ctx}; _paragraphSourcePending = pending;
    if (draft) { draft.busy = true; draft.error = ''; }
    _sceneWrap.writing = _sceneWrap.busy = true; renderSceneWrappingControls(); syncParagraphSourceEditor();
    pending.promise = fetch('/api/scene/paragraph/write',{method:'POST',headers:pvHeaders(),body:JSON.stringify({
        path:ctx.path, scene_before:ctx.scene, line:ctx.line, paragraph_before:ctx.before, replacement:value,
        formatting_only:formattingOnly, undo:undoing, open_mtime:ctx.mtime
    })}).then(function(r) { return r.json().catch(function() {
        throw new Error(r.status === 404 ? 'Restart Proseview to load paragraph source saving. Your draft is kept.' : 'Could not reach the paragraph writer. Your draft is kept.');
    }); }).then(function(data) {
        if (!data.ok) throw new Error(data.error || 'The ' + ctx.kind + ' could not be saved');
        _paragraphSourceDraft = null; _paragraphSourcePending = null;
        _sceneWrap.writing = _sceneWrap.busy = false;
        _paragraphSourceUndo = undoing ? null : {path:ctx.path,index:ctx.index,after:data.content,beforeParagraph:ctx.before};
        var label = ctx.kind === 'callout' ? 'Callout' : 'Paragraph';
        _paragraphSourceNotice = {path:ctx.path,index:ctx.index,text:undoing ? label + ' change undone.' : formattingOnly ? label + ' rewrapped · 0 words changed' : label + ' saved.'};
        contents[ctx.path] = data.content;
        if (meta[ctx.path]) { meta[ctx.path].mtime = data.mtime; meta[ctx.path].revision = data.revision; meta[ctx.path].words = _countDocWords(_sceneWrapParser.parse(data.content)); }
        if (!formattingOnly) _dashboardStale = true;
        if (paths[curIdx] === ctx.path) {
            var anchor = _sceneReadingAnchor();
            if (_sceneWrap.mode !== 'off') _sceneWrap.mode = 'inspect';
            mountProseView(ctx.path);
            _sceneWrap.expanded = ctx.index;
            if (_sceneWrap.mode === 'off') refreshSceneWrapping();
            renderSceneWrappingControls(); updateSceneWrappingDecorations(); _holdSceneReadingAnchor(anchor);
        }
        if (typeof loadSceneHistory === 'function') loadSceneHistory(ctx.path);
        // Refresh metadata only against the acknowledged content. A later
        // external edit must not silently advance this snapshot's revision.
        fetch('/scene-data?path=' + encodeURIComponent(ctx.path),{cache:'no-store'}).then(function(r) { return r.ok ? r.json() : null; }).then(function(fresh) {
            if (fresh && fresh.contents && fresh.contents[ctx.path] === data.content && contents[ctx.path] === data.content && !sceneParagraphSourceEditing() && !_pmEditMode) {
                if (fresh.meta && fresh.meta[ctx.path]) meta[ctx.path] = fresh.meta[ctx.path];
            }
        }).catch(function() {});
        if (onSaved) onSaved(); return true;
    }).catch(function(error) {
        _paragraphSourcePending = null; _sceneWrap.writing = _sceneWrap.busy = false;
        if (draft && _paragraphSourceDraft === draft) { draft.busy = false; draft.error = error.message; syncParagraphSourceEditor(); }
        else { _sceneWrap.error = error.message; _paragraphSourceNotice = {path:ctx.path,index:ctx.index,text:error.message}; updateSceneWrappingDecorations(); }
        renderSceneWrappingControls(); return false;
    });
    return pending.promise;
}

window.addEventListener('beforeunload',function(event) {
    if (!sceneParagraphSourceHasDraft()) return;
    event.preventDefault(); event.returnValue = '';
});

function closeParagraphSourcePanel() {
    if (_paragraphSourceDraft && cancelParagraphSourceEdit(false) === false) return;
    _sceneWrap.expanded = null; updateSceneWrappingDecorations();
    if (typeof _scenesChangedOnDisk !== 'undefined' && _scenesChangedOnDisk[paths[curIdx]]) refreshContent([paths[curIdx]]);
}

document.addEventListener('click',function(event) {
    if (_sceneWrap.expanded === null || document.documentElement.dataset.view !== 'scene') return;
    if (_unsavedDialog || document.querySelector('dialog[open]')) return;
    if (event.target.closest && event.target.closest('.source-wrap-detail,.source-wrap-gutter,.unsaved-dialog-overlay')) return;
    if (sceneParagraphSourceHasDraft()) showUnsavedDialog({onContinue:closeParagraphSourcePanel});
    else closeParagraphSourcePanel();
});
