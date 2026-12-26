// The highlight suggestion card, loaded on first use: the first click on
// a mark (or the Analysis pane's "17 >", or a TODO's Suggest) fetches it.
// See js/67-highlight-card.js for what stays in the page. Classic script, not
// a module: it shares the page's top-level scope.
// ── Highlight suggestion card ───────────────────────────────────
//
// A click on a highlight mark while reading opens a small card under
// its line: what the check found, and ways to answer it. Suggest with
// Codex or Claude asks that agent once, outside the chat, for rewrites
// shown in the card itself; both can be asked, at the same time, and
// each keeps its own answers. Use puts one in the scene the way an
// applied agent edit does (one undoable change, then saved). Discuss in
// chat hands the passage to the agent tab with an unsent starter.
//
// Opening the card scrolls nothing. The card follows its line as the
// reader scrolls, and every focus it takes is preventScroll. Only a
// press of < or > (or the pane's "17 >") moves the view, and only when
// the next mark is off screen: one short jump that puts it where the
// last one sat.
var _hlCard = null;
// Whether "About <check>" is open, for as long as the tab is, so
// stepping from mark to mark never flips it.
var HL_ABOUT_STORAGE_KEY = 'proseview-hl-about-open';
var _hlAboutOpen = false;
try { _hlAboutOpen = sessionStorage.getItem(HL_ABOUT_STORAGE_KEY) === '1'; } catch (e) {}
// The tallest plain card seen while stepping, kept as a floor so the
// card does not jump in height from one mark to the next.
var _hlStepMinHeight = 0;
// Whether a Repeats or Echoes card's arrows keep to its own word, for as
// long as the tab is open.
var HL_ONLY_WORD_STORAGE_KEY = 'proseview-hl-only-word';
var _hlOnlyWord = false;
try { _hlOnlyWord = sessionStorage.getItem(HL_ONLY_WORD_STORAGE_KEY) === '1'; } catch (e) {}
// Where the reader dragged the card, for as long as the tab is open:
// every card opens there, stays there while stepping and scrolling,
// until a double-click on its header puts it back under the mark.
var HL_POS_STORAGE_KEY = 'proseview-hl-card-pos';
function _hlSavedPos() {
    try {
        var pos = JSON.parse(sessionStorage.getItem(HL_POS_STORAGE_KEY) || 'null');
        return pos && typeof pos.left === 'number' && typeof pos.top === 'number' ? pos : null;
    } catch (e) { return null; }
}
var HL_ICONS = {
    prev: '<path d="m15 18-6-6 6-6"/>',
    next: '<path d="m9 18 6-6-6-6"/>',
    close: '<path d="M18 6 6 18"/><path d="m6 6 12 12"/>',
    gear: '<path d="M12.22 2h-.44a2 2 0 0 0-2 2v.18a2 2 0 0 1-1 1.73l-.43.25a2 2 0 0 1-2 0l-.15-.08a2 2 0 0 0-2.73.73l-.22.38a2 2 0 0 0 .73 2.73l.15.1a2 2 0 0 1 1 1.72v.51a2 2 0 0 1-1 1.74l-.15.09a2 2 0 0 0-.73 2.73l.22.38a2 2 0 0 0 2.73.73l.15-.08a2 2 0 0 1 2 0l.43.25a2 2 0 0 1 1 1.73V20a2 2 0 0 0 2 2h.44a2 2 0 0 0 2-2v-.18a2 2 0 0 1 1-1.73l.43-.25a2 2 0 0 1 2 0l.15.08a2 2 0 0 0 2.73-.73l.22-.39a2 2 0 0 0-.73-2.73l-.15-.08a2 2 0 0 1-1-1.74v-.5a2 2 0 0 1 1-1.74l.15-.09a2 2 0 0 0 .73-2.73l-.22-.38a2 2 0 0 0-2.73-.73l-.15.08a2 2 0 0 1-2 0l-.43-.25a2 2 0 0 1-1-1.73V4a2 2 0 0 0-2-2z"/><circle cx="12" cy="12" r="3"/>'
};
// "Last echo in this scene": what one mark of each check is called.
var HL_MARK_NAMES = {
    echoes: 'echo', repeats: 'repeat', filter_verbs: 'filter verb', crutch_words: 'crutch word',
    sticky_sentences: 'sticky sentence', dialogue_tags: 'dialogue tag', sentence_starts: 'sentence opening'
};
var HL_AGENTS = [{id: 'codex', label: 'Codex'}, {id: 'claude', label: 'Claude'}, {id: 'agy', label: 'Agy'}];
// Which agents can run, from the same check the dock makes. Until it
// answers, both are offered.
var _hlAvailable = null;
// Suggestions asked for, by scene, check, passage and agent, for as
// long as the page is open. Clicking the mark again shows them, and a
// request still running when the card closes carries on and lands here.
var _hlAsked = Object.create(null);
// Finished ones also go to sessionStorage, so a reload in the same tab
// keeps them. Storage is a convenience: without it they last the page.
var HL_ASKED_STORAGE_KEY = 'proseview-hl-suggestions-2';
var HL_ASKED_KEEP = 100;
try {
    var _hlStored = JSON.parse(sessionStorage.getItem(HL_ASKED_STORAGE_KEY) || '{}');
    Object.keys(_hlStored || {}).forEach(function(k) {
        var row = _hlStored[k];
        if (row && Array.isArray(row.options)) _hlAsked[k] = Object.assign({status: 'results'}, row);
    });
} catch (e) {}

function _hlSaveAsked() {
    var rows = Object.keys(_hlAsked).filter(function(k) { return _hlAsked[k].status === 'results'; })
        .sort(function(a, b) { return (_hlAsked[b].at || 0) - (_hlAsked[a].at || 0); })
        .slice(0, HL_ASKED_KEEP);
    var out = {};
    rows.forEach(function(k) {
        var a = _hlAsked[k];
        out[k] = {options: a.options, originalGlue: a.originalGlue, label: a.label, at: a.at, took: a.took,
                  model: a.model, effort: a.effort};
    });
    try { sessionStorage.setItem(HL_ASKED_STORAGE_KEY, JSON.stringify(out)); } catch (e) {}
}

function _hlAgo(at) {
    var minutes = Math.floor((Date.now() - at) / 60000);
    if (minutes < 1) return 'just now';
    if (minutes < 60) return minutes + ' min ago';
    var hours = Math.floor(minutes / 60);
    return hours === 1 ? '1 hour ago' : hours + ' hours ago';
}

function _hlAskKey(card, agent) {
    return card.path + '\u0000' + card.name + '\u0000' + card.text + '\u0000' + agent;
}

function _hlAsk(card, agent) {
    return _hlAsked[_hlAskKey(card, agent)] || null;
}

function _hlAgentsShown() {
    if (!AI_ON) return [];
    return HL_AGENTS.filter(function(a) { return !_hlAvailable || _hlAvailable[a.id] !== false; });
}

function _hlLoadAvailability() {
    if (_hlAvailable || !AI_ON) return;
    _hlAvailable = {};
    fetch('/api/discuss/agents', {method: 'POST', headers: pvHeaders(), body: '{}'})
        .then(function(r) { return r.json(); })
        .then(function(data) {
            (data.agents || []).forEach(function(row) { _hlAvailable[row.id] = !!row.available; });
            // Redrawn only when an agent drops out, so an open menu or
            // a button under the pointer is not swapped for nothing.
            var dropped = HL_AGENTS.some(function(a) { return _hlAvailable[a.id] === false; });
            if (_hlCard && dropped) _renderHighlightCard();
        }).catch(function() {});
}

function _hlCardEl() {
    var el = document.getElementById('hlSuggestCard');
    if (el) return el;
    el = document.createElement('div');
    el.id = 'hlSuggestCard';
    el.className = 'hl-card';
    el.setAttribute('role', 'dialog');
    el.setAttribute('aria-label', 'Highlight');
    el.hidden = true;
    el.tabIndex = -1;
    el.addEventListener('mousedown', function(e) { e.stopPropagation(); });
    // ← and → step through the check's marks while focus is in the
    // card; never in a field, and never with a modifier held.
    el.addEventListener('keydown', function(e) {
        if (e.key !== 'ArrowLeft' && e.key !== 'ArrowRight') return;
        if (e.metaKey || e.ctrlKey || e.altKey || e.shiftKey) return;
        var t = e.target;
        if (t && t.closest && t.closest('input, textarea, select, [contenteditable="true"]')) return;
        if (!_hlStepPlace(_hlCard)) return;
        e.preventDefault();
        e.stopPropagation();
        _hlStep(e.key === 'ArrowLeft' ? -1 : 1);
    });
    document.body.appendChild(el);
    return el;
}

// The whole mark, which a second mark overlapping it splits into
// several spans, as editor positions.
function _hlMarkRange(key) {
    var host = document.getElementById('sceneProseHost');
    if (!host || !_pmView) return null;
    var spans = host.querySelectorAll('[data-hl-key="' + key + '"]');
    if (!spans.length) return null;
    var last = spans[spans.length - 1];
    try {
        return {from: _pmView.posAtDOM(spans[0], 0), to: _pmView.posAtDOM(last, last.childNodes.length)};
    } catch (e) { return null; }
}

// What Suggest rewrites. A sticky sentence is already a sentence; a
// 6+ untagged lines mark sits on one word, but what wants a tag is its
// whole paragraph; any other mark is a word or two, which cannot be
// rewritten on its own, so the sentence around it is.
var _HL_SENTENCE_END = /[.!?…]+["'”’)\]]*(?:\s+|$)/g;

function _hlTargetRange(name, range) {
    var $from = _pmView.state.doc.resolve(range.from);
    var start = $from.start(), end = $from.end();
    if (name === 'sticky_sentences') return range;
    if (name === 'dialogue_tags' && _hlCard && /lines in a row/.test(_hlCard.note)) return {from: start, to: end};
    // One character per position, so offsets map straight back.
    var text = _pmView.state.doc.textBetween(start, end, '\n', '￼');
    var at = range.from - start, upto = range.to - start;
    var from = 0, to = text.length, m;
    _HL_SENTENCE_END.lastIndex = 0;
    while ((m = _HL_SENTENCE_END.exec(text))) {
        if (!m[0]) { _HL_SENTENCE_END.lastIndex++; continue; }
        var next = text.charAt(m.index + m[0].length);
        // '"Wait!" she said' is one sentence, as it is for the passes.
        if (next && next !== next.toUpperCase()) continue;
        var stop = m.index + m[0].replace(/\s+$/, '').length;
        if (stop <= at) from = m.index + m[0].length;
        else if (stop >= upto) { to = stop; break; }
    }
    return {from: start + from, to: start + to};
}

function _hlText(range) {
    if (!_pmView || !range) return '';
    var node = _pmView.state.doc.nodeAt(range.from);
    if (node && node.type.name === 'annotation' && range.to === range.from + node.nodeSize) {
        return String(node.attrs.raw || '');
    }
    return _pmView.state.doc.textBetween(range.from, range.to, '\n');
}

function _todoSurroundingParagraphs(nodePos, todoText) {
    if (!_pmView) return todoText;
    var before = [], after = [], seen = false;
    _pmView.state.doc.forEach(function(node, offset) {
        if (offset === nodePos) { seen = true; return; }
        if (node.type.name === 'annotation') return;
        var txt = node.textContent.trim();
        if (!txt) return;
        if (!seen) before.push(txt);
        else if (after.length < 2) after.push(txt);
    });
    var parts = before.slice(-2);
    parts.push('[TODO: ' + todoText + ']');
    after.forEach(function(p) { parts.push(p); });
    return parts.join('\n\n');
}

window.openTodoUnstickCard = function(anchorDom, todoText, nodePos) {
    if (!AI_ON || !_pmView || typeof nodePos !== 'number' || nodePos < 0) return;
    var node = _pmView.state.doc.nodeAt(nodePos);
    if (!node || node.type.name !== 'annotation') return;
    var path = paths[curIdx];
    var range = {from: nodePos, to: nodePos + node.nodeSize};
    var cleanTodo = String(todoText || '').trim() || 'Write the missing beat here';
    closeHighlightCard();
    _hlLoadAvailability();
    _hlCard = {
        key: 'todo_unstick:' + nodePos,
        name: 'todo_unstick',
        label: 'Suggest for TODO',
        explanation: 'Uses the paragraphs before and after this TODO to suggest 3 ways to write or bridge the missing beat. Click Use to replace the TODO with prose, or Discuss in chat.',
        path: path,
        note: cleanTodo,
        markRange: range,
        range: range,
        anchorDom: anchorDom,
        text: _hlText(range),
        flagged: cleanTodo,
        paragraph: _todoSurroundingParagraphs(nodePos, cleanTodo),
        errors: {},
        applied: null,
        tickers: [],
        error: ''
    };
    _hlCard.returnFocus = document.activeElement;
    _renderHighlightCard();
    _hlFocusFirst();
};

// The header moves the card: drag its title or empty space (not its
// buttons). Pointer events, so a mouse and a trackpad both work.
function _hlMakeDraggable(head) {
    head.classList.add('is-draggable');
    head.title = 'Drag to move · double-click to put it back under the mark';
    head.addEventListener('pointerdown', function(e) {
        if (e.button !== 0 || (e.target.closest && e.target.closest('button'))) return;
        if (_hlCard && _hlCard.docked) return;
        var el = _hlCardEl();
        var r = el.getBoundingClientRect();
        var dx = e.clientX - r.left, dy = e.clientY - r.top;
        var moved = false;
        e.preventDefault();
        _hlCloseSuggestMenu(false);
        head.setPointerCapture(e.pointerId);
        head.classList.add('is-dragging');
        function move(ev) {
            if (!_hlCard) return;
            moved = true;
            var left = Math.max(12, Math.min(ev.clientX - dx, window.innerWidth - el.offsetWidth - 12));
            var top = Math.max(8, Math.min(ev.clientY - dy, window.innerHeight - Math.min(el.offsetHeight, 120) - 8));
            _hlCard.pinned = {left: left, top: top};
            el.style.left = left + 'px';
            el.style.top = top + 'px';
        }
        function end(ev) {
            head.removeEventListener('pointermove', move);
            head.removeEventListener('pointerup', end);
            head.removeEventListener('pointercancel', end);
            head.classList.remove('is-dragging');
            try { head.releasePointerCapture(ev.pointerId); } catch (err) {}
            if (!moved || !_hlCard || !_hlCard.pinned) return;
            try { sessionStorage.setItem(HL_POS_STORAGE_KEY, JSON.stringify(_hlCard.pinned)); } catch (err) {}
        }
        head.addEventListener('pointermove', move);
        head.addEventListener('pointerup', end);
        head.addEventListener('pointercancel', end);
    });
    head.addEventListener('dblclick', function(e) {
        if (e.target.closest && e.target.closest('button')) return;
        if (_hlCard && _hlCard.docked) return;
        try { sessionStorage.removeItem(HL_POS_STORAGE_KEY); } catch (err) {}
        if (!_hlCard) return;
        _hlCard.pinned = null;
        _hlCard.side = undefined;
        _hlStepMinHeight = 0;
        _hlCardEl().style.minHeight = '';
        positionHighlightCard();
    });
}

// ── The Suggest menu ──
//
// Anchored under its button, fixed to the window outside the card,
// so the card's own scrolling does not clip it. Esc closes only the menu
// and puts focus back on Suggest; a click outside closes it.
function _hlSuggestMenu() {
    return document.getElementById('hlSuggestMenu');
}

function _hlCloseSuggestMenu(restoreFocus) {
    var menu = _hlSuggestMenu();
    if (!menu) return false;
    var opener = menu._opener;
    menu.remove();
    if (opener) {
        opener.setAttribute('aria-expanded', 'false');
        if (restoreFocus && opener.isConnected) opener.focus({preventScroll: true});
    }
    return true;
}

function _hlToggleSuggestMenu(opener, agents) {
    if (_hlSuggestMenu()) { _hlCloseSuggestMenu(true); return; }
    _hlOpenSuggestMenu(opener, agents, 0);
}

function _hlOpenSuggestMenu(opener, agents, focusIndex) {
    _hlCloseSuggestMenu(false);
    var menu = _hlEl('div', 'hl-suggest-menu ai-only');
    menu.id = 'hlSuggestMenu';
    menu.setAttribute('role', 'menu');
    menu.setAttribute('aria-label', 'Suggest with');
    menu._opener = opener;
    agents.forEach(function(agent) {
        var item = _hlEl('button', 'scene-toolbar-menu-action');
        item.type = 'button';
        item.setAttribute('role', 'menuitem');
        item.setAttribute('aria-label', 'Suggest with ' + agent.label);
        item.dataset.agent = agent.id;
        item.textContent = agent.label;
        item.onclick = function(e) {
            e.stopPropagation();
            _hlCloseSuggestMenu(false);
            _hlSuggest(agent.id);
        };
        menu.appendChild(item);
    });
    menu.addEventListener('keydown', function(e) {
        var items = Array.prototype.slice.call(menu.querySelectorAll('[role="menuitem"]'));
        var at = items.indexOf(document.activeElement);
        var to = null;
        if (e.key === 'ArrowDown') to = (at + 1) % items.length;
        else if (e.key === 'ArrowUp') to = (at - 1 + items.length) % items.length;
        else if (e.key === 'Home') to = 0;
        else if (e.key === 'End') to = items.length - 1;
        else if (e.key === 'Tab') { _hlCloseSuggestMenu(false); return; }
        // ← and → stay in the menu rather than stepping the card.
        else if (e.key === 'ArrowLeft' || e.key === 'ArrowRight') { e.preventDefault(); e.stopPropagation(); return; }
        if (to === null) return;
        e.preventDefault();
        e.stopPropagation();
        items[to].focus({preventScroll: true});
    });
    document.body.appendChild(menu);
    opener.setAttribute('aria-expanded', 'true');
    // Under the button, or above it when the window ends first.
    var r = opener.getBoundingClientRect();
    var w = menu.offsetWidth, h = menu.offsetHeight;
    menu.style.left = Math.max(8, Math.min(r.right - w, window.innerWidth - w - 8)) + 'px';
    menu.style.top = (r.bottom + 4 + h > window.innerHeight - 8 ? Math.max(8, r.top - 4 - h) : r.bottom + 4) + 'px';
    var items = menu.querySelectorAll('[role="menuitem"]');
    var target = items[focusIndex < 0 ? items.length - 1 : focusIndex];
    if (target) target.focus({preventScroll: true});
}

document.addEventListener('mousedown', function(e) {
    var menu = _hlSuggestMenu();
    if (!menu || menu.contains(e.target) || (menu._opener && menu._opener.contains(e.target))) return;
    _hlCloseSuggestMenu(false);
}, true);

// The card's first useful control: an agent to ask, else an option
// to use, else whatever comes first.
function _hlFocusFirst() {
    var el = _hlCardEl();
    // Visible ones only: with AI off the Suggest row is hidden.
    var shown = function(sel) {
        return Array.prototype.filter.call(el.querySelectorAll(sel), function(b) { return b.getClientRects().length; })[0];
    };
    var first = shown('.hl-card-suggest, .hl-card-use, .hl-card-restore') || shown('button:not([disabled])');
    if (first) first.focus({preventScroll: true});
}

// opts.step: the card it replaces, when < or > moved here, so it
// keeps that card's focus target, side and height.
function openHighlightCard(span, opts) {
    opts = opts || {};
    var key = span.getAttribute('data-hl-key') || '';
    var name = key.split(':')[0];
    var index = Number(key.split(':')[1]);
    var path = paths[curIdx];
    var hits = (((highlightsByPath[path] || {}).highlights || {})[name]) || [];
    var range = _hlMarkRange(key);
    // Dialogue is a tint, not a finding: there is nothing to suggest.
    if (!range || !PASS_LABELS[name] || name === 'dialogue') return;
    var prev = opts.step || null;
    closeHighlightCard(prev || opts.quiet ? {keepFocus: true} : null);
    if (!prev) _hlStepMinHeight = 0;
    _hlLoadAvailability();
    var note = String((hits[index] || {}).note || '');
    // An echo's note starts with its id; the card shows which word of
    // the echo this is, and its words.
    if (name === 'echoes') {
        var echoParts = note.split(' \u00b7 ');
        var echoId = echoParts[0];
        var echoWords = echoParts.slice(1).join(' \u00b7 ');
        var sameEcho = hits.filter(function(h) { return String(h.note || '').split(' \u00b7 ')[0] === echoId; });
        var echoPos = sameEcho.indexOf(hits[index]) + 1;
        note = (echoPos && sameEcho.length > 1 ? echoPos + ' of ' + sameEcho.length + ' in this echo \u00b7 ' : '') + echoWords;
    }
    if (name === 'sentence_starts' && /^\d+$/.test(note)) {
        note = note + ' in a row opening with \u201c' + ((hits[index] || {}).text || _hlText(range)) + '\u201d';
    }
    // A repeat's note is its counts; the card says them in words, with
    // the paragraph's count the mark's number leaves out.
    if (name === 'repeats') {
        var word = _hlRepeatGroup(hits[index] || {});
        var same = hits.filter(function(h) { return _hlRepeatGroup(h) === word; });
        var inPara = same.filter(function(h) { return h.paragraph_index === (hits[index] || {}).paragraph_index; }).length;
        note = (same.indexOf(hits[index]) + 1) + ' of ' + same.length + ' in this scene \u00b7 '
            + inPara + ' in this paragraph';
    }
    _hlCard = {
        key: key, name: name, path: path, note: note,
        markRange: range, errors: {}, applied: null, tickers: [], error: ''
    };
    _hlCard.range = _hlTargetRange(name, range);
    _hlCard.text = _hlText(_hlCard.range);
    _hlCard.flagged = _hlText(range);
    _hlCard.returnFocus = prev ? prev.returnFocus : opts.quiet ? opts.returnFocus : document.activeElement;
    if (prev) { _hlCard.side = prev.side; _hlCard.pinned = prev.pinned; }
    // The pane's tab for this check, and where it is.
    _hlTabSelected = name;
    _hlTabPos[_hlTabKey(name)] = key;
    _renderHighlightCard();
    // Filled in by a check turning on: focus stays where it was.
    if (opts.quiet) return;
    if (prev && prev.focusNav) {
        // The arrow pressed, or the other one when this is the end.
        var nav = _hlCardEl().querySelector('.hl-card-step[data-dir="' + prev.focusNav + '"]:not([disabled])')
            || _hlCardEl().querySelector('.hl-card-step:not([disabled])');
        if (nav) { nav.focus({preventScroll: true}); return; }
    }
    if (prev) { _hlCardEl().focus({preventScroll: true}); return; }
    _hlFocusFirst();
}

// ── Stepping through a check's marks ──
//
// A check's marks in reading order, as their keys. An echo is one
// step however many words it has (the pane counts echoes, not words),
// and lands on its first word.
// scope, from _hlScope, narrows them to one word's marks (one echo's
// words, or one repeated word's uses), each a step of its own.
function _hlStepKeys(name, scope) {
    var host = document.getElementById('sceneProseHost');
    if (!host || !name) return [];
    var keys = [], seen = Object.create(null);
    var hits = scope && name === 'repeats' ? _hlHits(name) : null;
    host.querySelectorAll('[data-hl-key^="' + name + ':"]').forEach(function(span) {
        var key = span.getAttribute('data-hl-key');
        if (scope && name === 'echoes' && span.getAttribute('data-hl-group') !== scope.group) return;
        if (hits && _hlRepeatGroup(hits[Number(key.split(':')[1])] || {}) !== scope.group) return;
        var id = name === 'echoes' && !scope ? (span.getAttribute('data-hl-group') || key) : key;
        if (seen[id]) return;
        seen[id] = true;
        keys.push(key);
    });
    return keys;
}

// Where this card sits among its check's marks: {at, total}, or null
// for a card that is not one of a check's marks.
function _hlStepPlace(card) {
    if (!card || card.record || !card.key || card.name === 'todo_unstick') return null;
    var scope = _hlOnlyWord ? _hlScope(card) : null;
    var keys = _hlStepKeys(card.name, scope);
    var at = keys.indexOf(card.key);
    if (scope) return at < 0 ? null : {at: at, total: keys.length, keys: keys, scope: scope};
    if (at < 0 && card.name === 'echoes') {
        var span = document.querySelector('#sceneProseHost [data-hl-key="' + card.key + '"]');
        var group = span && span.getAttribute('data-hl-group');
        if (group) {
            var first = document.querySelector('#sceneProseHost [data-hl-group="' + CSS.escape(group) + '"]');
            at = first ? keys.indexOf(first.getAttribute('data-hl-key')) : -1;
        }
    }
    return at < 0 ? null : {at: at, total: keys.length, keys: keys};
}

function _hlHits(name) {
    var path = typeof paths !== 'undefined' ? paths[curIdx] : null;
    return (((highlightsByPath[path] || {}).highlights || {})[name]) || [];
}

// The word a Repeats or Echoes card can be narrowed to: one repeated word
// in all its forms, or one echo. Null for other checks.
function _hlScope(card) {
    if (!card || !card.key || (card.name !== 'repeats' && card.name !== 'echoes')) return null;
    var group;
    if (card.name === 'echoes') {
        var span = _hlFirstSpan(card.key);
        group = span && span.getAttribute('data-hl-group');
    } else {
        group = _hlRepeatGroup(_hlHits('repeats')[Number(card.key.split(':')[1])] || {});
    }
    if (!group) return null;
    return {group: group, word: String(card.flagged || '').replace(/\s+/g, ' ').trim()};
}

function _hlMarkName(name) {
    return HL_MARK_NAMES[name] || String(PASS_LABELS[name] || name).toLowerCase() + ' mark';
}

function _hlFirstSpan(key) {
    return document.querySelector('#sceneProseHost [data-hl-key="' + key + '"]');
}

function _hlReducedMotion() {
    return !!(window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches);
}

// Brings a mark into view the calm way. A mark already wholly on
// screen, and not under the card, moves nothing. Otherwise one jump
// puts it at `keepY` (where the last mark sat, beside the pinned
// card); failing that, just clear of the card on its line's side, or
// a third of the way down when there is no card. Instant with reduced
// motion, else 150ms. Never the right pane: only the reading column.
function _hlBringIntoView(span, keepY, cardRect, side) {
    var scroller = document.querySelector('#sceneModal .modal-content');
    if (!scroller || !span) return true;
    var box = scroller.getBoundingClientRect();
    var rect = span.getBoundingClientRect();
    // The scene toolbar floats over the top of the column.
    var bar = scroller.querySelector('.modal-header');
    var barRect = bar && bar.dataset.toolbarHidden !== 'true' ? bar.getBoundingClientRect() : null;
    var top = box.top + (barRect && barRect.bottom > box.top && barRect.bottom < box.top + 160 ? barRect.bottom - box.top : 0);
    var bottom = Math.min(box.bottom, window.innerHeight);
    function covered(t, b) {
        return !!cardRect && t < cardRect.bottom && b > cardRect.top
            && rect.left < cardRect.right && rect.right > cardRect.left;
    }
    function fits(y) {
        return typeof y === 'number' && y >= top && y + rect.height <= bottom && !covered(y, y + rect.height);
    }
    if (fits(rect.top)) return true;
    var from = scroller.scrollTop;
    var max = scroller.scrollHeight - scroller.clientHeight;
    // Where it can land: where the last mark sat, then clear of the
    // card on its line's side, then the other side, then a third of
    // the way down. The first the column can actually scroll to wins,
    // so the end of a scene does not leave the mark under the card.
    var candidates = [keepY];
    if (cardRect) {
        var aboveCard = cardRect.top - 8 - rect.height, belowCard = cardRect.bottom + 8;
        candidates.push.apply(candidates, side === 'above' ? [belowCard, aboveCard] : [aboveCard, belowCard]);
    }
    candidates.push(top + (bottom - top) / 3);
    // Each is tried as the column can really scroll: clamped at its
    // ends, the mark must still land clear of the card.
    var to = null;
    for (var i = 0; i < candidates.length && to === null; i++) {
        if (typeof candidates[i] !== 'number') continue;
        var t = Math.max(0, Math.min(max, from + rect.top - candidates[i]));
        if (fits(rect.top - (t - from))) to = t;
    }
    // Nowhere the column can scroll to (a short scene): the caller
    // moves the card instead.
    if (to === null) return false;
    if (to === from) return true;
    var duration = _hlReducedMotion() ? 0 : 150;
    _sceneScrollIsOursUntil = performance.now() + duration + 120;
    if (!duration) { scroller.scrollTo({top: to, behavior: 'instant'}); return true; }
    var start = performance.now();
    (function frame(now) {
        var t = Math.min(1, (now - start) / duration);
        var eased = 1 - Math.pow(1 - t, 3);
        scroller.scrollTo({top: from + (to - from) * eased, behavior: 'instant'});
        if (t < 1) requestAnimationFrame(frame);
    })(start);
    return true;
}

// Opens the card on another mark of the same check. The card stays
// exactly where it is, so the arrow stays under the pointer; only the
// ring moves, and the text when the mark is off screen or under the
// card. Stops at the ends; never into the next scene.
function _hlStep(dir) {
    var card = _hlCard;
    var place = _hlStepPlace(card);
    if (!place) return;
    var to = place.at + dir;
    if (to < 0 || to >= place.total) return;
    var span = _hlFirstSpan(place.keys[to]);
    if (!span) return;
    var el = _hlCardEl();
    var cardRect = el.getBoundingClientRect();
    var oldSpan = _hlFirstSpan(card.key);
    var keepY = oldSpan ? oldSpan.getBoundingClientRect().top : null;
    _hlStepMinHeight = Math.max(_hlStepMinHeight, el.offsetHeight);
    var docked = !!card.docked;
    var pinned = docked ? null : card.pinned || {left: cardRect.left, top: cardRect.top};
    var side = card.lastSide;
    openHighlightCard(span, {step: {returnFocus: card.returnFocus, side: side, pinned: pinned,
                                    focusNav: dir < 0 ? 'prev' : 'next'}});
    // Measured with the new card in place: it may be taller. A docked
    // card covers no text, so only an off-screen mark scrolls.
    if (!_hlCard || _hlBringIntoView(span, keepY, _hlCard.docked ? null : el.getBoundingClientRect(), side)) return;
    // The text cannot move far enough to clear the card (the scene
    // fits on screen): the card moves beside its mark, once, and
    // stays pinned there.
    _hlCard.pinned = null;
    _hlCard.side = undefined;
    positionHighlightCard();
    var moved = el.getBoundingClientRect();
    _hlCard.pinned = {left: moved.left, top: moved.top};
}

// The pane's "17 >": the card on a check's first mark.
function openFirstHighlightCard(name) {
    var keys = _hlStepKeys(name);
    var span = keys.length ? _hlFirstSpan(keys[0]) : null;
    if (!span) return false;
    openHighlightCard(span);
    // A card the reader placed stays put, so the mark comes out from
    // under it; otherwise the card follows the mark as it scrolls in.
    var placed = _hlCard && !_hlCard.docked && _hlSavedPos();
    _hlBringIntoView(span, null, placed ? _hlCardEl().getBoundingClientRect() : null, 'below');
    return true;
}
window.openFirstHighlightCard = openFirstHighlightCard;

// A ring around the mark the card is about. Called again after the
// scene's decorations are redrawn, which drops the class.
function hlRefreshRing() {
    document.querySelectorAll('#sceneProseHost .hl-current').forEach(function(el) {
        if (!_hlCard || el.getAttribute('data-hl-key') !== _hlCard.key) el.classList.remove('hl-current');
    });
    if (!_hlCard || !_hlCard.key || _hlCard.record) return;
    document.querySelectorAll('#sceneProseHost [data-hl-key="' + _hlCard.key + '"]').forEach(function(el) {
        el.classList.add('hl-current');
    });
}
window.hlRefreshRing = hlRefreshRing;

function _hlStopTickers(card) {
    (card.tickers || []).forEach(clearInterval);
    card.tickers = [];
}

// opts.keepFocus: another card takes its place, so focus stays.
function closeHighlightCard(opts) {
    if (!_hlCard) return;
    _hlStopTickers(_hlCard);
    _hlCloseSuggestMenu(false);
    var back = _hlCard.returnFocus;
    _hlCard = null;
    hlRefreshRing();
    var el = document.getElementById('hlSuggestCard');
    if (el) { el.hidden = true; el.replaceChildren(); el.style.minHeight = ''; }
    // The docked card's slot keeps its height while a step replaces it.
    var slot = document.getElementById('hlCardSlot');
    if (slot) slot.classList.remove('has-card');
    if (opts && opts.keepFocus) return;
    _hlStepMinHeight = 0;
    // A card closed in the pane (an applied suggestion's, a TODO's) gives
    // the slot back to the checks that are on.
    setTimeout(function() { if (!_hlCard) hlSyncDock(null); }, 0);
    if (back && back.isConnected && typeof back.focus === 'function') back.focus({preventScroll: true});
}

// One of the shared buttons (.btn in app.css). cls adds a variant
// (btn-primary, btn-ghost, btn-icon) and any hook class.
function _hlButton(label, onClick, cls) {
    var b = document.createElement('button');
    b.type = 'button';
    b.className = 'btn' + (cls ? ' ' + cls : '');
    b.textContent = label;
    b.onclick = function(e) { e.stopPropagation(); onClick(); };
    return b;
}

function _hlIconButton(icon, label, onClick, cls) {
    var b = _hlButton('', onClick, 'btn-ghost btn-icon' + (cls ? ' ' + cls : ''));
    b.innerHTML = '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" '
        + 'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' + HL_ICONS[icon] + '</svg>';
    b.setAttribute('aria-label', label);
    b.title = label;
    return b;
}

function _hlEl(tag, cls, text) {
    var el = document.createElement(tag);
    if (cls) el.className = cls;
    if (text !== undefined) el.textContent = text;
    return el;
}

// One agent's part of the card: its spinner while it works, then its
// answers under a quiet line saying who and how long.
function _hlGroup(card, agent) {
    var ask = _hlAsk(card, agent.id);
    var error = card.errors[agent.id];
    if (!ask && !error) return null;
    var group = _hlEl('div', 'hl-card-group');
    group.dataset.agent = agent.id;
    if (ask && ask.status === 'loading') {
        // A reply takes most of a minute, so the card shows the agent is
        // still at it: a spinner, and the time so far as the AI dock
        // counts it ("0:12").
        var wait = _hlEl('p', 'hl-card-wait');
        wait.setAttribute('role', 'status');
        var spinner = _hlEl('span', 'hl-card-spinner');
        spinner.setAttribute('aria-hidden', 'true');
        var clock = _hlEl('span', 'hl-card-elapsed');
        clock.setAttribute('aria-hidden', 'true');
        var tick = function() { clock.textContent = discussFormatDuration(Date.now() - ask.askedAt); };
        tick();
        card.tickers.push(setInterval(tick, 1000));
        var cancel = _hlButton('Cancel', function() { _hlCancel(agent.id); }, 'btn-ghost');
        wait.append(spinner, _hlEl('span', '', 'Asking ' + agent.label + '…'), clock, cancel);
        group.appendChild(wait);
        return group;
    }
    if (error) {
        var err = _hlEl('p', 'hl-card-error', agent.label + ': ' + error);
        err.setAttribute('role', 'alert');
        group.appendChild(err);
    }
    if (!ask || ask.status !== 'results') return group;
    var head = _hlEl('div', 'hl-card-group-head');
    var by = _hlEl('p', 'hl-card-by', 'Suggested by ' + agent.label
        + (ask.took ? ' in ' + discussFormatDuration(ask.took) : '') + ' · ' + _hlAgo(ask.at));
    if (ask.model) by.title = ask.model + (ask.effort ? ' · ' + ask.effort + ' effort' : '');
    head.appendChild(by);
    if (!card.applied) head.appendChild(_hlButton('Try again', function() { _hlSuggest(agent.id); }, 'btn-ghost hl-card-again'));
    group.appendChild(head);
    var list = _hlEl('ol', 'hl-card-options');
    ask.options.forEach(function(opt, i) {
        var on = card.applied && card.applied.agent === agent.id && card.applied.index === i;
        var li = _hlEl('li', 'hl-card-option' + (on ? ' is-applied' : ''));
        li.append(
            _hlEl('p', 'hl-card-option-text', opt.text),
            _hlEl('p', 'hl-card-option-why', opt.rationale
                + (opt.glue_pct !== undefined ? ' · ' + opt.glue_pct + '% glue words' : ''))
        );
        if (!card.applied) li.appendChild(_hlButton('Use', function() { _hlUse(agent.id, i); }, 'hl-card-use'));
        list.appendChild(li);
    });
    group.appendChild(list);
    return group;
}

function _renderHighlightCard() {
    var card = _hlCard;
    var el = _hlCardEl();
    // A re-render (an agent's answer, availability arriving) keeps
    // focus where it was in the card, so the arrow keys still work.
    var active = document.activeElement;
    var refocus = active && el.contains(active)
        ? (active.dataset.dir ? '.hl-card-step[data-dir="' + active.dataset.dir + '"]'
           : active.dataset.agent ? '.hl-card-suggest [data-agent="' + active.dataset.agent + '"]'
           : active.className && active !== el ? '.' + String(active.className).trim().split(/\s+/).join('.') : '#hlSuggestCard')
        : null;
    // An open Suggest menu is opened again on the redrawn button.
    var openMenu = _hlSuggestMenu();
    var menuAgent = openMenu && openMenu.contains(active) ? active.dataset.agent : openMenu ? '' : null;
    _hlCloseSuggestMenu(false);
    el.replaceChildren();
    if (!card) { el.hidden = true; return; }
    _hlStopTickers(card);
    card.docked = !!_hlDockSlot();
    if (card.scene) {
        // "This scene" lives only in the pane.
        if (!card.docked) { _hlCard = null; el.hidden = true; return; }
        _renderSceneTab(card);
        return;
    }
    if (card.record) { _renderAppliedCard(card, el); return; }

    var label = card.label || PASS_LABELS[card.name] || card.name;
    var place = _hlStepPlace(card);
    var head = _hlEl('div', 'hl-card-head');
    // One row: the check and its word, < 2 of 17 >, settings and close.
    var title = _hlEl('span', 'hl-card-title');
    title.appendChild(_hlEl('strong', '', label));
    var word = card.name === 'todo_unstick' ? '' : String(card.flagged || '').replace(/\s+/g, ' ').trim();
    if (word) {
        title.appendChild(_hlEl('span', 'hl-card-word', ' · ' + word));
    }
    head.appendChild(title);
    if (place && place.total > 1) {
        var markName = _hlMarkName(card.name);
        var nav = _hlEl('div', 'hl-card-nav');
        nav.setAttribute('role', 'group');
        nav.setAttribute('aria-label', 'Step through ' + label);
        var prevBtn = _hlIconButton('prev', 'Previous ' + markName + ' (←)', function() { _hlStep(-1); }, 'hl-card-step');
        prevBtn.dataset.dir = 'prev';
        prevBtn.disabled = place.at === 0;
        var nextBtn = _hlIconButton('next', 'Next ' + markName + ' (→)', function() { _hlStep(1); }, 'hl-card-step');
        nextBtn.dataset.dir = 'next';
        nextBtn.disabled = place.at === place.total - 1;
        var pos = _hlEl('span', 'hl-card-pos', (place.at + 1) + ' of ' + place.total);
        nav.append(prevBtn, pos, nextBtn);
        head.append(nav, _hlEl('span', 'hl-card-divider'));
        el.setAttribute('aria-label', label + ', ' + (place.at + 1) + ' of ' + place.total);
    } else {
        el.setAttribute('aria-label', label);
    }
    head.append(
        _hlIconButton('gear', 'Suggestion settings', function() { closeHighlightCard(); openSuggestionSettings(); }, 'hl-card-gear ai-only')
    );
    // In the pane the card stays while its checks are on; only a floating
    // card closes.
    if (!card.docked) head.appendChild(_hlIconButton('close', 'Close (Esc)', closeHighlightCard, 'hl-card-close'));
    _hlMakeDraggable(head);
    if (card.docked) el.appendChild(_hlTabStrip(card));
    el.appendChild(head);

    // One quiet line: which one this is, the explanation folded
    // behind "About <check>", and a note on the last mark.
    var why = card.explanation || PASS_NOTES[card.name] || '';
    var sub = _hlEl('div', 'hl-card-sub');
    if (card.note) sub.appendChild(_hlEl('span', 'hl-card-note', card.note));
    var whyEl = null;
    if (why) {
        var about = _hlButton('About ' + (card.name === 'todo_unstick' ? 'this' : label.toLowerCase()), function() {
            _hlAboutOpen = !_hlAboutOpen;
            try { sessionStorage.setItem(HL_ABOUT_STORAGE_KEY, _hlAboutOpen ? '1' : '0'); } catch (e) {}
            about.setAttribute('aria-expanded', _hlAboutOpen ? 'true' : 'false');
            whyEl.hidden = !_hlAboutOpen;
            positionHighlightCard();
        }, 'btn-ghost hl-card-about');
        about.setAttribute('aria-expanded', _hlAboutOpen ? 'true' : 'false');
        about.setAttribute('aria-controls', 'hlCardWhy');
        sub.appendChild(about);
        whyEl = _hlEl('div', 'hl-card-why');
        whyEl.appendChild(typeof tipNodes === 'function' ? tipNodes(why) : document.createTextNode(why));
        whyEl.id = 'hlCardWhy';
        whyEl.hidden = !_hlAboutOpen;
    }
    // Repeats and Echoes: the arrows can keep to this one word.
    var scope = _hlScope(card);
    if (scope && scope.word && _hlStepKeys(card.name, scope).length > 1) {
        var only = _hlButton('Only \u201c' + scope.word + '\u201d', function() {
            _hlOnlyWord = !_hlOnlyWord;
            try { sessionStorage.setItem(HL_ONLY_WORD_STORAGE_KEY, _hlOnlyWord ? '1' : '0'); } catch (e) {}
            _renderHighlightCard();
        }, 'btn-ghost hl-card-only');
        only.setAttribute('aria-pressed', _hlOnlyWord ? 'true' : 'false');
        only.title = _hlOnlyWord ? 'The arrows keep to this word. Click to step through every '
            + _hlMarkName(card.name) + '.' : 'Step through this word only';
        sub.insertBefore(only, sub.querySelector('.hl-card-about'));
    }
    if (place && place.total > 1 && place.at === place.total - 1) {
        var lastName = place.scope ? '\u201c' + place.scope.word + '\u201d' : _hlMarkName(card.name);
        sub.appendChild(_hlEl('span', 'hl-card-last', 'Last ' + lastName + ' in this scene'));
    }
    if (sub.childNodes.length) el.appendChild(sub);
    if (whyEl) el.appendChild(whyEl);

    var agents = _hlAgentsShown();
    var groups = agents.map(function(agent) { return _hlGroup(card, agent); }).filter(Boolean);
    if (card.error) {
        var err = _hlEl('p', 'hl-card-error', card.error);
        err.setAttribute('role', 'alert');
        el.appendChild(err);
    }
    groups.forEach(function(g) { el.appendChild(g); });
    if (card.applied) {
        var done = _hlEl('p', 'hl-card-applied');
        done.setAttribute('role', 'status');
        done.append(card.applied.saved ? 'Applied' : 'Applied, not saved yet', ' · ');
        done.appendChild(_hlButton('Undo', _hlUndo, 'btn-ghost'));
        el.appendChild(done);
    } else if (AI_ON) {
        // With AI off the card keeps its explanation and ×, and
        // drops the button row.
        // AI off hides the whole row, so it leaves no gap.
        var actions = _hlEl('div', 'hl-card-actions ai-only');
        // Two quiet buttons at the row's end. Suggest opens a short
        // menu of the agents not asked yet; each still asks on its own.
        var ask = agents.filter(function(agent) { return !_hlAsk(card, agent.id); });
        if (ask.length) {
            var opener = _hlButton('Suggest', function() { _hlToggleSuggestMenu(opener, ask); }, 'btn-ghost hl-card-suggest ai-only');
            opener._agents = ask;
            opener.setAttribute('aria-haspopup', 'menu');
            opener.setAttribute('aria-expanded', 'false');
            opener.setAttribute('aria-controls', 'hlSuggestMenu');
            opener.title = 'Ask an agent for rewrites';
            opener.insertAdjacentHTML('beforeend', '<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" '
                + 'stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m6 9 6 6 6-6"/></svg>');
            opener.addEventListener('keydown', function(e) {
                if (e.key !== 'ArrowDown' && e.key !== 'ArrowUp') return;
                e.preventDefault();
                e.stopPropagation();
                _hlOpenSuggestMenu(opener, ask, e.key === 'ArrowUp' ? -1 : 0);
            });
            actions.appendChild(opener);
        }
        // × closes the card, so no separate "Keep as is".
        actions.appendChild(_hlButton('Discuss in chat', _hlDiscuss, 'btn-ghost hl-card-discuss ai-only'));
        el.appendChild(actions);
    }
    hlRefreshRing();
    el.hidden = false;
    _hlPlaceCard(el);
    positionHighlightCard();
    var newOpener = menuAgent !== null ? el.querySelector('.hl-card-suggest') : null;
    if (newOpener && newOpener._agents) {
        var idx = newOpener._agents.map(function(a) { return a.id; }).indexOf(menuAgent);
        _hlOpenSuggestMenu(newOpener, newOpener._agents, Math.max(0, idx));
    } else if (refocus) {
        var back = el.querySelector(refocus) || (el.matches(refocus) ? el : null) || el;
        back.focus({preventScroll: true});
    }
}

// Under the line the mark ends on, or above the mark when there is no
// room below. Fixed to the viewport and recomputed as the reader
// scrolls, so the card moves with its text and never moves the text.
// While the right pane shows Analysis, the card sits at the top of it,
// in a slot of its own above the checks, and covers no text. Otherwise it
// floats by its mark. Opening it never opens the pane or changes its tab.
function _hlDockSlot() {
    var pane = document.getElementById('sceneAnalysisPane');
    if (!pane || pane.hidden || !pane.getClientRects().length) return null;
    var slot = document.getElementById('hlCardSlot');
    return slot && pane.contains(slot) ? slot : null;
}

function _hlPlaceCard(el) {
    var slot = _hlDockSlot();
    _hlCard.docked = !!slot;
    if (slot) {
        if (el.parentNode !== slot) slot.appendChild(el);
        slot.classList.add('has-card');
    } else {
        if (el.parentNode !== document.body) document.body.appendChild(el);
        var old = document.getElementById('hlCardSlot');
        if (old) old.classList.remove('has-card');
    }
    el.classList.toggle('is-docked', !!slot);
    el.setAttribute('role', slot ? 'region' : 'dialog');
    var head = el.querySelector('.hl-card-head');
    if (head) {
        head.classList.toggle('is-draggable', !slot);
        if (slot) head.removeAttribute('title');
        else head.title = 'Drag to move \u00b7 double-click to put it back under the mark';
    }
    // Stepping keeps a floating card's height, so its arrows stay put. The
    // slot has one height of its own.
    el.style.minHeight = !slot && _hlCard.pinned && _hlStepMinHeight ? _hlStepMinHeight + 'px' : '';
}

// ── The Analysis pane's card, with a tab per check that is on ──
//
// Which check's tab is selected, and the mark each tab was last on (by
// scene), so switching tabs comes back to the same place.
var _hlTabSelected = null;
var _hlTabPos = Object.create(null);

// Checks that are on and have marks in the text, in the pane's order.
function _hlDockTabs() {
    var host = document.getElementById('sceneProseHost');
    if (!host) return [];
    var rows = Array.prototype.map.call(document.querySelectorAll('#scenePassList .scene-pass-row'), function(r) { return r.dataset.pass; });
    var order = rows.length ? rows : PASS_ORDER;
    return order.filter(function(name) {
        return hls[name] && name !== 'dialogue' && PASS_LABELS[name] && host.querySelector('[data-hl-key^="' + name + ':"]');
    });
}

function _hlTabKey(name) {
    return (typeof paths !== 'undefined' ? paths[curIdx] : '') + '\u0000' + name;
}

// The first of a check's marks on screen, or failing that the first after
// the reading position, so turning a check on never scrolls the text.
function _hlFirstVisibleKey(name, word) {
    var keys = _hlStepKeys(name);
    if (word) {
        var hits = _hlHits(name);
        keys = keys.filter(function(k) { return _hlRepeatGroup(hits[Number(k.split(':')[1])] || {}) === word; });
    }
    var scroller = document.querySelector('#sceneModal .modal-content');
    if (!keys.length || !scroller) return keys[0] || null;
    var box = scroller.getBoundingClientRect();
    var after = null;
    for (var i = 0; i < keys.length; i++) {
        var span = _hlFirstSpan(keys[i]);
        if (!span) continue;
        var r = span.getBoundingClientRect();
        if (r.bottom > box.top && r.top < Math.min(box.bottom, window.innerHeight)) return keys[i];
        if (after === null && r.top >= box.top) after = keys[i];
    }
    return after || keys[keys.length - 1];
}

// Opens the selected tab's card: where it was, else the first mark on
// screen. Takes no focus and scrolls nothing.
function _hlOpenTab(name, keepFocus) {
    var key = _hlTabPos[_hlTabKey(name)];
    if (name === 'repeats' && _hlPendingWord) {
        key = _hlFirstVisibleKey(name, _hlPendingWord);
        _hlPendingWord = null;
    }
    var span = key && _hlFirstSpan(key);
    if (!span) { key = _hlFirstVisibleKey(name); span = key && _hlFirstSpan(key); }
    if (!span) return;
    var returnFocus = _hlCard ? _hlCard.returnFocus : null;
    openHighlightCard(span, {quiet: true, returnFocus: returnFocus, keepFocus: keepFocus});
}

// Brings the pane's card in line with the checks: called when a check is
// turned on or off, when the pane is drawn, and when marks arrive.
// turnedOn names a check just switched on, whose tab is then selected.
function hlSyncDock(turnedOn) {
    if (!_hlDockSlot()) return;
    var tabs = _hlDockTabs();
    var card = _hlCard;
    // A check turned on whose marks are still on the way gets its tab once
    // they arrive.
    if (turnedOn) _hlPendingTab = turnedOn;
    if (_hlPendingTab && tabs.indexOf(_hlPendingTab) >= 0) { _hlTabSelected = _hlPendingTab; _hlPendingTab = null; }
    else if (_hlPendingTab && !hls[_hlPendingTab]) _hlPendingTab = null;
    var want = _hlTabSelected || 'scene';
    if (want !== 'scene' && tabs.indexOf(want) < 0) {
        // The selected check went off: its neighbour in the pane's order,
        // or "This scene" when none is left.
        var all = _hlDockTabsAll();
        var was = all.indexOf(want);
        want = !tabs.length ? 'scene'
            : tabs.filter(function(t) { return all.indexOf(t) > was; })[0] || tabs[tabs.length - 1];
    }
    // A card with work in it (an applied suggestion, a TODO, an applied
    // record) is left alone, its strip redrawn.
    var busy = card && !card.scene && (card.record || card.applied || card.name === 'todo_unstick');
    if (busy && !turnedOn) { if (card.docked) _renderHighlightCard(); return; }
    _hlTabSelected = want;
    if (want === 'scene') {
        if (card && card.scene) _renderHighlightCard();
        else _hlOpenScene();
        return;
    }
    var ok = card && !card.scene && card.docked && card.name === want && _hlFirstSpan(card.key) && !_hlPendingWord;
    if (ok) {
        // Only the tab strip may need redrawing (a check on or off).
        var shown = Array.prototype.map.call(document.querySelectorAll('#hlSuggestCard .hl-card-tab'), function(b) { return b.dataset.pass; });
        if (shown.join() !== ['scene'].concat(tabs).join()) _renderHighlightCard();
        else if (!document.getElementById('hlCardSlot').contains(_hlCardEl())) _renderHighlightCard();
        return;
    }
    _hlOpenTab(want, true);
}
window.hlSyncDock = hlSyncDock;
var _hlPendingTab = null;
var _hlPendingWord = null;

// "Leans on" in the This scene tab: Repeats on, kept to one word, starting
// on its first use on screen.
function hlOpenRepeatWord(word) {
    _hlOnlyWord = true;
    try { sessionStorage.setItem(HL_ONLY_WORD_STORAGE_KEY, '1'); } catch (e) {}
    _hlPendingWord = word;
    if (!hls.repeats) toggleHighlight('repeats');
    else hlSyncDock('repeats');
}
window.hlOpenRepeatWord = hlOpenRepeatWord;

// "This scene": the summary and what stands out, drawn by the pane itself
// (68-discuss.js) in the slot; the card hides and lends it the tab strip.
function _hlOpenScene() {
    var returnFocus = _hlCard ? _hlCard.returnFocus : null;
    if (_hlCard) closeHighlightCard({keepFocus: true});
    _hlCard = {scene: true, name: 'scene', key: null, returnFocus: returnFocus};
    _hlTabSelected = 'scene';
    _renderHighlightCard();
}

function _renderSceneTab(card) {
    var slot = document.getElementById('hlCardSlot');
    var home = slot && slot.querySelector('.hl-scene-home');
    _hlCardEl().hidden = true;
    if (slot) slot.classList.remove('has-card');
    if (!home) return;
    var strip = _hlTabStrip(card);
    var old = home.querySelector('.hl-card-tabs');
    if (old) old.replaceWith(strip);
    else home.insertBefore(strip, home.firstChild);
}

function _hlDockTabsAll() {
    var rows = Array.prototype.map.call(document.querySelectorAll('#scenePassList .scene-pass-row'), function(r) { return r.dataset.pass; });
    return rows.length ? rows : PASS_ORDER;
}

function _hlTabStrip(card) {
    var tabs = ['scene'].concat(_hlDockTabs());
    if (card.name && tabs.indexOf(card.name) < 0 && PASS_LABELS[card.name]) tabs.push(card.name);
    var strip = _hlEl('div', 'hl-card-tabs');
    strip.setAttribute('role', 'tablist');
    strip.setAttribute('aria-label', 'Checks');
    tabs.forEach(function(name) {
        var on = name === card.name;
        var row = document.getElementById('pass-row-' + name);
        var count = row && row.querySelector('.scene-pass-count');
        var tab = _hlEl('button', 'hl-card-tab' + (on ? ' is-selected' : ''));
        tab.type = 'button';
        tab.dataset.pass = name;
        tab.setAttribute('role', 'tab');
        tab.setAttribute('aria-selected', on ? 'true' : 'false');
        tab.tabIndex = on ? 0 : -1;
        tab.append(name === 'scene' ? 'This scene' : PASS_LABELS[name] || name);
        if (count) tab.appendChild(_hlEl('span', 'hl-card-tab-n', count.textContent));
        tab.onclick = function(e) {
            e.stopPropagation();
            if (name === (_hlCard && _hlCard.name)) return;
            _hlTabSelected = name;
            if (name === 'scene') _hlOpenScene();
            else _hlOpenTab(name, false);
            var again = document.querySelector('#hlCardSlot .hl-card-tab[data-pass="' + name + '"]');
            if (again && !again.closest('[hidden]')) again.focus({preventScroll: true});
        };
        strip.appendChild(tab);
    });
    // ← and → move between tabs here, as a tab strip does.
    strip.addEventListener('keydown', function(e) {
        if (e.key !== 'ArrowLeft' && e.key !== 'ArrowRight' && e.key !== 'Home' && e.key !== 'End') return;
        e.preventDefault();
        e.stopPropagation();
        var all = Array.prototype.slice.call(strip.querySelectorAll('.hl-card-tab'));
        var at = all.indexOf(document.activeElement);
        var to = e.key === 'Home' ? 0 : e.key === 'End' ? all.length - 1
            : Math.max(0, Math.min(all.length - 1, at + (e.key === 'ArrowLeft' ? -1 : 1)));
        if (all[to] && to !== at) all[to].click();
    });
    return strip;
}

function positionHighlightCard() {
    var el = document.getElementById('hlSuggestCard');
    if (!_hlCard || !el || el.hidden || !_pmView) return;
    // Docked in the Analysis pane: the pane's layout places it.
    if (_hlCard.docked) { el.style.left = ''; el.style.top = ''; return; }
    // Pinned while stepping: it stays put, only kept inside the window.
    var pin = _hlCard.pinned || _hlSavedPos();
    if (pin) {
        el.style.left = Math.max(12, Math.min(pin.left, window.innerWidth - el.offsetWidth - 12)) + 'px';
        el.style.top = Math.max(8, Math.min(pin.top, window.innerHeight - Math.min(el.offsetHeight, 120) - 8)) + 'px';
        return;
    }
    var start, end;
    if (_hlCard.anchorDom && _hlCard.anchorDom.isConnected && !_hlCard.applied) {
        var rect = _hlCard.anchorDom.getBoundingClientRect();
        start = rect;
        end = rect;
    } else {
        try {
            start = _pmView.coordsAtPos(_hlCard.markRange.from);
            end = _pmView.coordsAtPos(_hlCard.markRange.to, -1);
        } catch (e) { return; }
    }
    var width = el.offsetWidth, height = el.offsetHeight;
    var left = Math.max(12, Math.min(start.left, window.innerWidth - width - 12));
    var below = end.bottom + 6, above = start.top - height - 6;
    var fitsBelow = below + height <= window.innerHeight - 8, fitsAbove = above > 8;
    // Below unless there is no room; while stepping, the side the last
    // card took while there is room, so the card does not hop over its line.
    var side = _hlCard.side === 'above'
        ? (fitsAbove ? 'above' : 'below')
        : (fitsBelow || !fitsAbove ? 'below' : 'above');
    var top = side === 'above' ? above : below;
    _hlCard.lastSide = side;
    el.style.left = left + 'px';
    el.style.top = top + 'px';
}

function _hlCancel(agentId) {
    var card = _hlCard;
    if (!card) return;
    var key = _hlAskKey(card, agentId);
    var ask = _hlAsked[key];
    if (ask && ask.status === 'loading') {
        ask.controller.abort();
        if (ask.previous) _hlAsked[key] = ask.previous;
        else delete _hlAsked[key];
    }
    _renderHighlightCard();
}

function _hlSuggest(agentId) {
    var card = _hlCard;
    if (!card) return;
    var agent = HL_AGENTS.find(function(a) { return a.id === agentId; }) || HL_AGENTS[0];
    var key = _hlAskKey(card, agent.id);
    var hits = (((highlightsByPath[card.path] || {}).highlights || {})[card.name]) || [];
    var hit = hits[Number(card.key.split(':')[1])] || {};
    var paragraphs = (highlightsByPath[card.path] || {}).paragraphs || [];
    // "Same as chat": what the agent tab has picked, when it is this agent's.
    var chat = typeof discussModelSelection === 'function' && _discussAgent === agent.id
        ? discussModelSelection() : {model: '', effort: ''};
    var previous = _hlAsked[key] && _hlAsked[key].status === 'results' ? _hlAsked[key] : null;
    var ask = {status: 'loading', askedAt: Date.now(), label: agent.label,
               controller: new AbortController(), previous: previous};
    _hlAsked[key] = ask;
    delete card.errors[agent.id];
    card.error = '';
    _renderHighlightCard();
    // Whichever card shows this passage now, if any, takes the answer.
    function shown() {
        return _hlCard && _hlAskKey(_hlCard, agent.id) === key ? _hlCard : null;
    }
    var isUntaggedRun = card.name === 'dialogue_tags' && /lines in a row/.test(card.note);
    var pIdx = typeof hit.paragraph_index === 'number' ? hit.paragraph_index : -1;
    var paraContext = card.paragraph || paragraphs[pIdx] || card.text;
    if (isUntaggedRun && pIdx >= 0 && paragraphs.length > 1) {
        paraContext = paragraphs.slice(Math.max(0, pIdx - 2), pIdx + 7).join('\n\n');
    }
    fetch('/api/discuss/highlight-suggest', {
        method: 'POST',
        headers: pvHeaders(),
        signal: ask.controller.signal,
        body: JSON.stringify({
            agent: agent.id,
            pass: card.name,
            label: card.label || PASS_LABELS[card.name] || card.name,
            explanation: card.explanation || PASS_NOTES[card.name] || '',
            note: card.note,
            flagged: card.name === 'todo_unstick' ? card.flagged : (!isUntaggedRun && card.flagged !== card.text ? card.flagged : ''),
            text: card.text,
            paragraph: paraContext,
            scene: card.path,
            chat_model: chat.model,
            chat_effort: chat.effort
        })
    }).then(function(r) { return r.json(); }).then(function(data) {
        if (!data.ok) throw new Error(data.error || 'No suggestions came back.');
        ask.status = 'results';
        ask.options = data.alternatives || [];
        ask.originalGlue = data.original_glue_pct;
        ask.at = Date.now();
        ask.took = ask.at - ask.askedAt;
        ask.model = (data.used || {}).model || '';
        ask.effort = (data.used || {}).effort || '';
        ask.previous = null;
        _hlSaveAsked();
        if (shown()) _renderHighlightCard();
    }).catch(function(error) {
        if (error && error.name === 'AbortError') return;
        // A failed retry keeps the suggestions it was meant to replace.
        if (_hlAsked[key] === ask) {
            if (ask.previous) _hlAsked[key] = ask.previous;
            else delete _hlAsked[key];
        }
        var now = shown();
        if (!now) return;
        now.errors[agent.id] = (error && error.message) || 'No suggestions came back.';
        _renderHighlightCard();
    });
}

// Puts an agent's option i in place of the passage as one editor
// change, then saves -- unless the scene already had unsaved edits,
// which are the writer's to save.
function _hlUse(agentId, i) {
    var card = _hlCard;
    var ask = card && _hlAsk(card, agentId);
    var opt = ask && ask.options && ask.options[i];
    if (!opt || !_pmView) return;
    if (_hlText(card.range).replace(/\s+/g, ' ').trim() !== card.text.replace(/\s+/g, ' ').trim()) {
        card.error = 'The passage changed since you asked. Close this and click the mark again.';
        _renderHighlightCard();
        return;
    }
    var wasReading = !_pmEditMode;
    if (wasReading) toggleSceneEdit();
    var hadDirty = !!_pmDirty;
    var originalSlice = _pmView.state.doc.slice(card.range.from, card.range.to);
    var newRange = aiReplaceRangeWithMarkdown(card.range, String(opt.text || '').trim());
    setPmDirty(true);
    card.applied = {agent: agentId, index: i, originalSlice: originalSlice, range: newRange,
                    text: _hlText(newRange), wasReading: wasReading, saved: false};
    card.applied.recordId = _hlRecordApplied(card, agentId, originalSlice, card.applied.text);
    card.markRange = newRange;
    _renderHighlightCard();
    _hlSave(card, hadDirty, wasReading, {check: card.label || PASS_LABELS[card.name] || card.name, agent: agentId});
    updatePMHighlightDecorations();
}

function _hlSave(card, hadDirty, wasReading, suggestion) {
    if (hadDirty || typeof saveSceneEdit !== 'function') return;
    _hlSaveScene(wasReading, suggestion, function() {
        if (_hlCard !== card || !card.applied) return;
        card.applied.saved = true;
        _renderHighlightCard();
    });
}

// Saves the scene, naming the save in History. The name rides on the
// request saveSceneEdit builds at once, so it is cleared right after.
function _hlSaveScene(wasReading, suggestion, onSaved) {
    window._pmNextSaveSuggestion = suggestion || null;
    try {
        saveSceneEdit(function() {
            updatePMHighlightDecorations();
            if (onSaved) onSaved();
        }, wasReading);
    } finally {
        window._pmNextSaveSuggestion = null;
    }
}

function _hlRecordApplied(card, agentId, originalSlice, text) {
    var options = [];
    HL_AGENTS.forEach(function(agent) {
        var ask = _hlAsk(card, agent.id);
        (ask && ask.status === 'results' ? ask.options : []).forEach(function(opt) {
            options.push({agent: agent.id, agentLabel: agent.label, text: opt.text,
                          rationale: opt.rationale, glue_pct: opt.glue_pct});
        });
    });
    var rec = {
        id: 'a' + Date.now().toString(36) + Math.random().toString(36).slice(2, 6),
        path: card.path, name: card.name, label: card.label || PASS_LABELS[card.name] || card.name,
        agent: agentId, original: originalSlice.toJSON(), originalText: card.text,
        text: text, options: options, at: Date.now()
    };
    _hlApplied.push(rec);
    _hlSaveApplied();
    return rec.id;
}

function _hlUndo() {
    var card = _hlCard;
    var applied = card && card.applied;
    if (!applied || !_pmView) return;
    var wasReading = !_pmEditMode;
    if (wasReading) toggleSceneEdit();
    if (_hlText(applied.range) !== applied.text) {
        card.error = 'The text changed after it was applied, so it can’t be undone here. Use Undo in the editor.';
        card.applied = null;
        _renderHighlightCard();
        return;
    }
    var hadDirty = !!_pmDirty && !applied.saved;
    var restored = aiReplaceRangeWithSlice(applied.range, applied.originalSlice);
    setPmDirty(true);
    if (applied.recordId) _hlForgetApplied(applied.recordId);
    card.applied = null;
    card.range = restored;
    card.markRange = restored;
    _renderHighlightCard();
    _hlSave(card, hadDirty, wasReading, {check: card.label || PASS_LABELS[card.name] || card.name, undone: true});
    updatePMHighlightDecorations();
}

function _hlDiscuss() {
    var card = _hlCard;
    if (!card || typeof openDiscussForSelection !== 'function') return;
    var label = card.label || PASS_LABELS[card.name] || card.name;
    var starter = card.name === 'todo_unstick'
        ? 'Help me write or brainstorm this scene TODO (' + (card.note || card.flagged) + '). '
        : 'Proseview marked this with ' + label + (card.note ? ' (' + card.note + ')' : '') + '. ';
    var suggested = [];
    HL_AGENTS.forEach(function(agent) {
        var ask = _hlAsk(card, agent.id);
        if (!ask || ask.status !== 'results') return;
        ask.options.forEach(function(opt) {
            suggested.push((suggested.length + 1) + '. ' + opt.text + ' (' + agent.label + ': ' + opt.rationale + ')');
        });
    });
    if (suggested.length) {
        starter += 'Suggested rewrites:\n' + suggested.join('\n')
            + '\nWhich of these, if any, fits the scene, or what would you change?';
    } else {
        starter += 'Is it worth changing here, and how?';
    }
    var map = aiDocTextMap(_pmView.state.doc);
    var start = -1, end = -1;
    for (var i = 0; i < map.posMap.length; i++) {
        var pos = map.posMap[i];
        if (pos === null || pos < card.range.from || pos >= card.range.to) continue;
        if (start < 0) start = i;
        end = i + 1;
    }
    var revision = meta[card.path] && meta[card.path].revision;
    var flat = start >= 0 && typeof revision === 'string'
        ? {range: {start: start, end: end}, snapshot: {editor_text: map.text, source_revision: revision}}
        : null;
    var trigger = document.getElementById('sceneProseHost');
    closeHighlightCard();
    openDiscussForSelection(trigger, card.text.trim(), {
        selectionRange: flat ? flat.range : null,
        selectionSnapshot: flat ? flat.snapshot : null,
        liveDocument: typeof currentSceneLiveDocumentSnapshot === 'function' ? currentSceneLiveDocumentSnapshot() : null,
        prefill: starter
    });
}

// ── A suggestion already in the scene ──
function openAppliedCard(id) {
    var rec = _hlApplied.find(function(r) { return r.id === id; });
    var range = _hlAppliedRanges[id];
    if (!rec || !range) return;
    closeHighlightCard();
    _hlCard = {record: rec, markRange: range, tickers: [], errors: {}, error: ''};
    _hlCard.returnFocus = document.activeElement;
    _renderHighlightCard();
    _hlFocusFirst();
}

function _renderAppliedCard(card, el) {
    var rec = card.record;
    var head = _hlEl('div', 'hl-card-head');
    var title = _hlEl('span', 'hl-card-title');
    title.appendChild(_hlEl('strong', '', 'Suggestion applied'));
    title.appendChild(_hlEl('span', 'hl-card-note', ' \u00b7 ' + rec.label));
    head.append(title, _hlIconButton('close', 'Close (Esc)', closeHighlightCard, 'hl-card-close'));
    _hlMakeDraggable(head);
    el.appendChild(head);
    var was = _hlEl('p', 'hl-card-was');
    was.append(_hlEl('span', 'hl-card-was-label', 'Was: '), _hlEl('span', 'hl-card-option-text', rec.originalText));
    el.appendChild(was);
    if (card.error) {
        var err = _hlEl('p', 'hl-card-error', card.error);
        err.setAttribute('role', 'alert');
        el.appendChild(err);
    }
    var others = rec.options.filter(function(opt) { return opt.text.trim() !== rec.text.trim(); });
    if (others.length) {
        el.appendChild(_hlEl('p', 'hl-card-by', 'The other suggestions'));
        var list = _hlEl('ol', 'hl-card-options');
        others.forEach(function(opt) {
            var li = _hlEl('li', 'hl-card-option');
            li.append(
                _hlEl('p', 'hl-card-option-text', opt.text),
                _hlEl('p', 'hl-card-option-why', opt.agentLabel + ': ' + opt.rationale
                    + (opt.glue_pct !== undefined ? ' \u00b7 ' + opt.glue_pct + '% glue words' : ''))
            );
            li.appendChild(_hlButton('Use instead', function() { _hlSwitchApplied(rec, opt); }, 'hl-card-use'));
            list.appendChild(li);
        });
        el.appendChild(list);
    }
    var actions = _hlEl('div', 'hl-card-actions');
    actions.appendChild(_hlButton('Restore original', function() {
        if (_hlRestoreApplied(rec)) closeHighlightCard();
        else { card.error = 'The text changed, so it can\u2019t be restored here.'; _renderHighlightCard(); }
    }, 'btn-primary hl-card-restore'));
    var done = _hlButton('Done', function() { _hlForgetApplied(rec.id); closeHighlightCard(); updatePMHighlightDecorations(); }, 'btn-ghost');
    done.title = 'Keep it, and stop marking it as a suggestion';
    actions.appendChild(done);
    el.appendChild(actions);
    el.hidden = false;
    _hlPlaceCard(el);
    positionHighlightCard();
}

// Puts back what the suggestion replaced, formatting included, and
// saves. False when the text is no longer what was applied.
function _hlRestoreApplied(rec) {
    var range = _hlAppliedRanges[rec.id];
    if (!range || !_pmView || _hlText(range) !== rec.text) return false;
    var wasReading = !_pmEditMode;
    if (wasReading) toggleSceneEdit();
    var hadDirty = !!_pmDirty;
    var Slice = _pmView.state.doc.slice(0, 0).constructor;
    aiReplaceRangeWithSlice(range, Slice.fromJSON(_pmView.state.schema, rec.original));
    setPmDirty(true);
    _hlForgetApplied(rec.id);
    if (!hadDirty) _hlSaveScene(wasReading, {check: rec.label, undone: true});
    updatePMHighlightDecorations();
    return true;
}

function _hlSwitchApplied(rec, opt) {
    var range = _hlAppliedRanges[rec.id];
    if (!range || !_pmView || _hlText(range) !== rec.text) {
        _hlCard.error = 'The text changed, so it can\u2019t be swapped here.';
        _renderHighlightCard();
        return;
    }
    var wasReading = !_pmEditMode;
    if (wasReading) toggleSceneEdit();
    var hadDirty = !!_pmDirty;
    var newRange = aiReplaceRangeWithMarkdown(range, String(opt.text || '').trim());
    setPmDirty(true);
    rec.text = _hlText(newRange);
    rec.agent = opt.agent;
    rec.at = Date.now();
    _hlSaveApplied();
    _hlAppliedRanges[rec.id] = newRange;
    _hlCard.markRange = newRange;
    _renderHighlightCard();
    if (!hadDirty) _hlSaveScene(wasReading, {check: rec.label, agent: opt.agent});
    updatePMHighlightDecorations();
}

// A plain click on a mark while reading. A drag that selects text is
// the selection menu's, and editing keeps clicks for the caret.
document.addEventListener('click', function(e) {
    var applied = e.target && e.target.closest && e.target.closest('#sceneProseHost [data-hl-applied]');
    if (applied && !_pmEditMode && e.button === 0 && !(e.metaKey || e.ctrlKey || e.shiftKey || e.altKey)) {
        var selection = window.getSelection();
        if (!selection || selection.isCollapsed) { openAppliedCard(applied.getAttribute('data-hl-applied')); return; }
    }
    var span = e.target && e.target.closest && e.target.closest('#sceneProseHost [data-hl-key]');
    if (!span) {
        if (_hlCard && !_hlCard.docked && !(e.target.closest && e.target.closest('#hlSuggestCard, #hlSuggestMenu, .pm-annotation-unstick'))) closeHighlightCard();
        return;
    }
    if (_pmEditMode || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
    var sel = window.getSelection();
    if (sel && !sel.isCollapsed) return;
    openHighlightCard(span);
});

document.addEventListener('keydown', function(e) {
    if (e.key === 'Escape' && _hlCard) {
        // An open Suggest menu takes Esc for itself; the card stays.
        if (_hlSuggestMenu()) { e.stopPropagation(); e.preventDefault(); _hlCloseSuggestMenu(true); return; }
        // The pane's card is not closed by Esc: from inside it, Esc goes
        // back to the text; anywhere else Esc is not the card's.
        if (_hlCard.docked) {
            var inCard = _hlCardEl().contains(document.activeElement);
            if (!inCard) return;
            e.stopPropagation();
            e.preventDefault();
            var back = _hlCard.returnFocus;
            if (back && back.isConnected && !_hlCardEl().contains(back)) back.focus({preventScroll: true});
            else document.activeElement.blur();
            return;
        }
        e.stopPropagation();
        closeHighlightCard();
    }
}, true);

// The reader scrolling on their own lets the pinned card follow its
// mark again; a scroll of ours (a step) does not.
function _hlUnpin(e) {
    if (!_hlCard || !_hlCard.pinned) return;
    if (e && e.target && e.target.closest && e.target.closest('#hlSuggestCard')) return;
    _hlCard.pinned = null;
    _hlStepMinHeight = 0;
    var el = document.getElementById('hlSuggestCard');
    if (el) el.style.minHeight = '';
    requestAnimationFrame(positionHighlightCard);
}
window.addEventListener('wheel', _hlUnpin, {passive: true, capture: true});
window.addEventListener('touchmove', _hlUnpin, {passive: true, capture: true});
// Dragging the reading column's scrollbar.
window.addEventListener('mousedown', function(e) {
    if (e.target && e.target.matches && e.target.matches('#sceneModal .modal-content')) _hlUnpin(e);
}, true);
document.addEventListener('keydown', function(e) {
    if (/^(PageUp|PageDown|Home|End|ArrowUp|ArrowDown| )$/.test(e.key)) _hlUnpin(e);
}, true);

window.addEventListener('scroll', function() {
    if (_hlCard) requestAnimationFrame(positionHighlightCard);
}, true);
window.addEventListener('resize', function() {
    if (_hlCard) requestAnimationFrame(positionHighlightCard);
});

window._hlCardLoaded = true;
