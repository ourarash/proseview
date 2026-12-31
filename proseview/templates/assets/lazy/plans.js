// Plans: private tickets for tracking work on scenes, chapters or the whole book.
// Loaded by 71-plans-loader.js the first time Plans is opened. The layout
// follows Holdview's plans: a filterable dashboard and a New plan page in
// the Plans tab, and each plan on its own page at #/plan/PL-1001 with status
// and priority pills, a description card and comments.
// Each plan is a Markdown file in the book's plans/ folder.
(function() {
    'use strict';

    var PRIORITY = {P0: 'High', P1: 'Medium', P2: 'Low'};
    // What kind of plan it is. An idea is caught in a line; like every plan
    // it has a priority, P1 unless you pick another.
    // until it becomes a revision or research (plans.py TYPES).
    var TYPES = [['idea', 'Idea'], ['revision', 'Revision'], ['research', 'Research']];
    var TYPE_LABEL = {idea: 'Idea', revision: 'Revision', research: 'Research'};
    function planType(c) { return c && TYPE_LABEL[c.type] ? c.type : 'revision'; }
    var STATE_KEY = 'proseview.plans.view';
    var root = null;             // where the current view draws
    var listRoot = null;         // the Plans tab: the dashboard and New plan
    var pageRoot = null;         // #/plan/PL-1001: one plan, on its own page
    var plans = [];
    var errors = [];
    var planListError = '';
    var listRequest = 0;
    var listApplied = 0;
    var dashboardSignature = '';
    var current = null;          // the open plan, with comments
    var view = 'list';           // list | new | plan
    var filters = {q: '', status: '', type: '', priority: '', sort: 'updated'};
    var commentSort = 'desc';
    var ui = {editing: null, linking: false};
    // The plan page shows the plan or its Markdown, in the same frame. It
    // survives a reload of the plan (a file change), unlike ui.
    var pageSource = {number: '', view: 'plan', text: null, hash: '', draft: null, status: '', error: '', busy: false};
    var newDraft = {title: '', description: '', type: 'revision', priority: 'P1', scenes: [], force: false};

    try {
        var saved = JSON.parse(sessionStorage.getItem(STATE_KEY) || '{}');
        // Keep only values this dashboard offers: filters saved by an earlier
        // version (status "all", priority "all") would hide every plan.
        var f = saved.filters || {};
        if (typeof f.q === 'string') filters.q = f.q;
        if (['', 'open', 'closed'].indexOf(f.status) !== -1) filters.status = f.status;
        if (['', 'P0', 'P1', 'P2'].indexOf(f.priority) !== -1) filters.priority = f.priority;
        if (['', 'idea', 'revision', 'research'].indexOf(f.type) !== -1) filters.type = f.type;
        if (['updated', 'priority', 'newest', 'oldest'].indexOf(f.sort) !== -1) filters.sort = f.sort;
        if (saved.sort) commentSort = saved.sort;
    } catch (e) {}

    function saveViewState() {
        try {
            sessionStorage.setItem(STATE_KEY, JSON.stringify({filters: filters, sort: commentSort}));
        } catch (e) {}
    }

    // ── DOM helpers ──────────────────────────────────────────────────
    function el(tag, props, children) {
        var node = document.createElement(tag);
        Object.keys(props || {}).forEach(function(key) {
            var value = props[key];
            if (value === undefined || value === null || value === false) return;
            if (key === 'text') node.textContent = value;
            else if (key === 'html') node.innerHTML = value;
            else if (key === 'className') node.className = value;
            else if (key.slice(0, 2) === 'on') node.addEventListener(key.slice(2), value);
            else if (key === 'dataset') Object.assign(node.dataset, value);
            else node.setAttribute(key, value === true ? '' : value);
        });
        (children || []).forEach(function(child) {
            if (child === null || child === undefined || child === false) return;
            node.appendChild(typeof child === 'string' ? document.createTextNode(child) : child);
        });
        return node;
    }

    // replaceChildren() would print null as text; skip empty slots.
    function put(node, children) {
        node.replaceChildren.apply(node, children.filter(function(child) { return child !== null && child !== undefined && child !== false; }));
    }

    function pill(label, onclick, primary, extra) {
        return el('button', Object.assign({type: 'button', className: primary ? 'plan-primary-pill' : 'plan-pill-btn', text: label, onclick: onclick}, extra || {}));
    }

    function textButton(label, onclick, extra) {
        return el('button', Object.assign({type: 'button', className: 'plan-text-button', text: label, onclick: onclick}, extra || {}));
    }

    function markdown(text) {
        var node = el('div', {className: 'plan-markdown'});
        if (typeof renderSafeMarkdown === 'function') renderSafeMarkdown(node, text, {mermaid: true});
        else node.textContent = text;
        return node;
    }

    function capitalize(text) {
        return String(text || '').replace(/^./, function(ch) { return ch.toUpperCase(); });
    }

    function displayDate(value) {
        if (!value) return 'unavailable';
        var date = new Date(value);
        return isNaN(date) ? value : date.toLocaleString(undefined, {dateStyle: 'medium', timeStyle: 'short'});
    }

    function sceneTitle(path) {
        return (typeof meta !== 'undefined' && meta[path] && meta[path].title) || path.split('/').pop();
    }

    // What a plan covers, kept in its `scenes` list: a scene path, a chapter
    // folder ending in "/" (ch01/), or "*" for the whole book.
    var BOOK = '*';
    function bookScenes() { return typeof paths !== 'undefined' ? paths : []; }
    function isChapter(entry) { return /\/$/.test(entry); }
    function chapterScenes(folder) {
        return bookScenes().filter(function(p) { return p.indexOf(folder) === 0; });
    }
    function chapterList() {
        var seen = [];
        bookScenes().forEach(function(p) {
            var folder = p.indexOf('/') === -1 ? '' : p.slice(0, p.lastIndexOf('/') + 1);
            if (folder && seen.indexOf(folder) === -1) seen.push(folder);
        });
        return seen;
    }
    function chapterTitle(folder) {
        var first = chapterScenes(folder)[0];
        var named = first && typeof meta !== 'undefined' && meta[first] && meta[first].chapter;
        var name = folder.replace(/\/$/, '').split('/').pop();
        // A chapter numbered in frontmatter (`chapter: 1`) reads "Chapter 1".
        if (named && /^\d+$/.test(String(named).trim())) return 'Chapter ' + String(named).trim();
        return named ? String(named) : name;
    }
    function scopeLabel(entry) {
        if (entry === BOOK) return 'Whole book';
        if (isChapter(entry)) return chapterTitle(entry);
        return sceneTitle(entry);
    }
    function scopeKind(entry) { return entry === BOOK ? 'Book' : isChapter(entry) ? 'Chapter' : 'Scene'; }
    function scopeDetail(entry) {
        if (entry === BOOK) return bookScenes().length + ' scenes';
        if (isChapter(entry)) { var n = chapterScenes(entry).length; return n + (n === 1 ? ' scene' : ' scenes'); }
        return entry;
    }
    function openScope(entry) {
        if (entry === BOOK) { location.hash = '#/'; return; }
        var target = isChapter(entry) ? chapterScenes(entry)[0] : entry;
        if (target && bookScenes().indexOf(target) !== -1) openSceneModal(target);
        else if (!isChapter(entry)) previewRepoFile(entry);
    }

    var PENCIL = '<svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="1.5" aria-hidden="true"><path d="m16 3 5 5-12 12H4v-5L16 3Z"/><path d="m13 6 5 5"/></svg>';

    // ⌘↵ submits; Escape cancels without reaching the scene or dock handlers.
    function formKeys(form, onCancel) {
        form.addEventListener('keydown', function(event) {
            if ((event.metaKey || event.ctrlKey) && event.key === 'Enter') {
                event.preventDefault();
                if (!form.dataset.submitting) form.requestSubmit();
            } else if (event.key === 'Escape' && onCancel) {
                event.preventDefault();
                event.stopPropagation();
                onCancel();
            }
        });
    }

    function autoGrow(textarea, max) {
        function fit() { textarea.style.height = 'auto'; textarea.style.height = Math.min(textarea.scrollHeight + 2, max || 480) + 'px'; }
        textarea.addEventListener('input', fit);
        textarea.addEventListener('proseview:text-size-changed', fit);
        requestAnimationFrame(fit);
        return textarea;
    }

    // Markdown source with syntax highlighting: the textarea stays the real
    // field (typing, undo, ⌘↵, autoGrow) with transparent text, over a <pre>
    // that draws the same text in colour. It wraps itself once it is placed.
    function mdEscape(text) {
        return text.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
    }

    function mdInline(line) {
        var codes = [];
        line = line.replace(/`[^`\n]+`/g, function(code) { codes.push(code); return '\uE000' + (codes.length - 1) + '\uE001'; });
        line = mdEscape(line)
            .replace(/(\*\*|__)(?=\S)([^\n]*?\S)\1/g, '<span class="md-s">$1$2$1</span>')
            .replace(/(^|[^*\w])(\*|_)(?=[^\s*_])([^*_\n]*?[^\s*_])\2(?![*\w])/g, '$1<span class="md-e">$2$3$2</span>')
            .replace(/~~(?=\S)([^\n]*?\S)~~/g, '<span class="md-x">~~$1~~</span>')
            .replace(/(!?\[)([^\]\n]*)(\]\()([^)\s]*)(\))/g, '<span class="md-k">$1</span>$2<span class="md-k">$3</span><span class="md-u">$4</span><span class="md-k">$5</span>')
            .replace(/(^|\s)(@[\w./-]+)/g, '$1<span class="md-u">$2</span>');
        return line.replace(/\uE000(\d+)\uE001/g, function(_, i) { return '<span class="md-c">' + mdEscape(codes[Number(i)]) + '</span>'; });
    }

    function highlightMarkdown(text) {
        var fence = false;
        return text.split('\n').map(function(line) {
            if (/^\s*(```|~~~)/.test(line)) { fence = !fence; return '<span class="md-f">' + mdEscape(line) + '</span>'; }
            if (fence) return '<span class="md-cb">' + mdEscape(line) + '</span>';
            var m;
            if ((m = /^(#{1,6}\s)(.*)$/.exec(line))) return '<span class="md-h"><span class="md-k">' + m[1] + '</span>' + mdInline(m[2]) + '</span>';
            if ((m = /^(\s*>\s?)(.*)$/.exec(line))) return '<span class="md-q"><span class="md-k">' + mdEscape(m[1]) + '</span>' + mdInline(m[2]) + '</span>';
            if ((m = /^(\s*)([-*+]|\d+[.)])(\s+)(\[[ xX]\]\s)?(.*)$/.exec(line))) {
                return m[1] + '<span class="md-k">' + mdEscape(m[2]) + '</span>' + m[3] + (m[4] ? '<span class="md-k">' + m[4] + '</span>' : '') + mdInline(m[5]);
            }
            if (/^\s*([-*_])(\s*\1){2,}\s*$/.test(line)) return '<span class="md-k">' + mdEscape(line) + '</span>';
            return mdInline(line);
        }).join('\n');
    }

    var MD_MIRRORED = ['fontFamily', 'fontWeight', 'letterSpacing', 'tabSize',
                       'paddingTop', 'paddingRight', 'paddingBottom', 'paddingLeft',
                       'borderTopWidth', 'borderRightWidth', 'borderBottomWidth', 'borderLeftWidth', 'boxSizing'];

    function mdField(textarea) {
        textarea.classList.add('plan-md-input');
        var pre = el('pre', {className: 'plan-md-highlight', 'aria-hidden': 'true'});
        function paint() {
            // A trailing newline needs a character after it to take up a line.
            pre.innerHTML = highlightMarkdown(textarea.value) + '\n ';
            pre.scrollTop = textarea.scrollTop;
        }
        function mirror() {
            var style = getComputedStyle(textarea);
            MD_MIRRORED.forEach(function(name) { pre.style[name] = style[name]; });
            pre.style.borderStyle = 'solid';
            pre.style.borderColor = 'transparent';
        }
        textarea.addEventListener('input', paint);
        textarea.addEventListener('scroll', function() { pre.scrollTop = textarea.scrollTop; });
        requestAnimationFrame(function() {
            if (!textarea.parentNode || textarea.parentNode.classList.contains('plan-md-field')) return;
            var focused = document.activeElement === textarea;
            var start = textarea.selectionStart, end = textarea.selectionEnd;
            var wrap = el('div', {className: 'plan-md-field'});
            textarea.parentNode.insertBefore(wrap, textarea);
            wrap.append(pre, textarea);
            mirror();
            paint();
            if (focused) { textarea.focus({preventScroll: true}); textarea.setSelectionRange(start, end); }
            if (window.ResizeObserver) {
                // Removing the field reports a last resize; stop observing then.
                var observer = new ResizeObserver(function() {
                    if (!textarea.isConnected) { observer.disconnect(); return; }
                    pre.scrollTop = textarea.scrollTop;
                });
                observer.observe(textarea);
            }
        });
        return textarea;
    }

    function submitting(form, on) {
        if (on) form.dataset.submitting = 'true'; else delete form.dataset.submitting;
        form.setAttribute('aria-busy', on ? 'true' : 'false');
        form.querySelectorAll('button, select').forEach(function(node) { node.disabled = on; });
        form.querySelectorAll('input, textarea').forEach(function(node) { node.readOnly = on; });
    }

    // ── Server ───────────────────────────────────────────────────────
    function api(path, body) {
        var options = body ? {method: 'POST', headers: pvHeaders(), body: JSON.stringify(body)} : {cache: 'no-store'};
        return fetch(path, options).then(function(response) {
            return response.json().catch(function() { return {ok: false, error: 'Unexpected reply from Proseview'}; });
        }).then(function(data) {
            if (!data.ok) {
                var error = new Error(data.error || 'Something went wrong');
                error.conflict = !!data.conflict;
                throw error;
            }
            return data;
        });
    }

    function fail(error) {
        sidebarShowToast(error.message || String(error), true);
        // A stale copy: reload whichever views show the plan.
        if (error.conflict && current && view === 'plan') loadPlan(current.number);
        if (error.conflict && pinned.number && pinned.host) {
            var number = pinned.number;
            api('/api/plans?number=' + encodeURIComponent(number)).then(function(data) {
                if (pinned.number !== number) return;
                pinned.plan = data.plan; pinned.ui = {editing: null, linking: false}; pinned.at = Date.now();
                drawPin();
            }, function() {});
        }
    }

    function loadList() {
        var request = ++listRequest;
        var before = localWrites;
        return api('/api/plans').then(function(data) {
            if (request < listApplied || before !== localWrites) return;
            listApplied = request;
            plans = data.plans || [];
            errors = data.errors || [];
            planListError = '';
        });
    }

    function go(next) {
        closeActiveRowMenu(false);
        view = next;
        ui = {editing: null, linking: false};
        saveViewState();
        draw();
    }

    // Opening a plan goes to its own page (and its own URL).
    // Through the router, like any page: it leaves an open scene or file
    // (asking first if it has unsaved edits) and adds a Back step.
    function openPlan(number) {
        var hash = '#/plan/' + encodeURIComponent(number);
        if (location.hash === hash && !document.documentElement.dataset.view) showPlanPage(number);
        else location.hash = hash;
    }

    function loadPlan(number) {
        return Promise.all([
            api('/api/plans?number=' + encodeURIComponent(number)),
            loadList().then(function() { return ''; }, function(error) { return error.message; }),
        ]).then(function(result) {
            if (pageSource.number !== number || currentTab !== 'plan') return;
            current = result[0].plan;
            planListError = result[1];
            go('plan');
            chatSync();
        }, function(error) {
            if (pageSource.number !== number || currentTab !== 'plan') return;
            current = null;
            view = 'missing';
            root = pageRoot;
            put(pageRoot, [el('section', {className: 'plan-create-page'}, [
                el('header', {className: 'plan-ticket-header'}, [textButton('← Plans', backToList), el('h1', {text: number})]),
                el('p', {className: 'plan-comments-empty', text: error.message}),
            ])]);
        });
    }

    function backToList() {
        showPlansDashboard();
    }

    function setPageView(next) {
        if (!current) return;
        if (pageSource.number !== current.number) pageSource = {number: current.number, view: 'plan', text: null, hash: '', draft: null, status: '', error: '', busy: false};
        pageSource.view = next;
        if (next === 'markdown') { pageSource.text = null; pageSource.status = ''; pageSource.error = ''; }
        if (typeof routeToHash === 'function') routeToHash('/plan/' + encodeURIComponent(current.number) + (next === 'markdown' ? '/markdown' : ''), true);
        draw();
        var target = root && root.querySelector(next === 'markdown' ? '.plan-source-input' : '.plan-view-switch [aria-pressed="true"]');
        if (target && next !== 'markdown') target.focus();
    }


    // ── List ─────────────────────────────────────────────────────────
    function planSummary(c) {
        if (c.resolution) return c.resolution;
        var text = String(c.description || '').replace(/[#*_`>]/g, '').replace(/\s+/g, ' ').trim();
        if (text.length > 180) text = text.slice(0, 180).replace(/\s+\S*$/, '') + '\u2026';
        if (!text && planType(c) === 'idea') return c.status === 'open' ? 'An idea, not planned yet' : 'Dropped idea';
        return text || (c.status === 'open' ? 'Open plan · Ready for notes' : 'Closed plan');
    }

    // ── Checklist ────────────────────────────────────────────────────
    // A plan's steps are the task items in its description, read by plans.py
    // (checklist()): done or not, the text, and the time guess written at the
    // end as "(~30m)". The first one not done is the next step.
    function stepStats(steps) {
        var left = steps.filter(function(step) { return !step.checked; });
        return {
            total: steps.length,
            left: left.length,
            next: steps.findIndex(function(step) { return !step.checked; }),
            minutes: left.reduce(function(sum, step) { return sum + (step.minutes || 0); }, 0),
            unguessed: left.filter(function(step) { return !step.minutes; }).length,
        };
    }
    function stepTime(minutes) {
        var hours = Math.floor(minutes / 60);
        return '~' + [hours ? hours + 'h' : '', minutes % 60 ? minutes % 60 + 'm' : ''].filter(Boolean).join(' ');
    }
    // The guesses are rough, so past an hour their sum is given to the half hour.
    function stepsTime(stats) {
        if (!stats.minutes) return null;
        var hours = Math.round(stats.minutes / 30) / 2;
        return el('span', {className: 'plan-steps-time',
            title: 'Rough guesses for the steps left, added up.' + (stats.unguessed
                ? ' ' + stats.unguessed + (stats.unguessed === 1 ? ' step has' : ' steps have') + ' no guess.' : ''),
            text: 'about ' + (stats.minutes < 60 ? stats.minutes + ' min' : hours + ' h')});
    }
    function stepsBar(stats) {
        var fill = el('span', {});
        fill.style.width = (stats.total - stats.left) / stats.total * 100 + '%';
        return el('span', {className: 'plan-steps-bar', 'aria-hidden': 'true'}, [fill]);
    }
    // The Plans list: the next step in place of the summary, and what is left.
    function openSteps(c) { return c.status === 'open' && (c.steps || []).length ? c.steps : null; }
    function rowNextStep(c) {
        var stats = stepStats(c.steps);
        if (!stats.left) return el('p', {className: 'plan-row-summary', text: 'Every step is done. Ready to close.'});
        return el('div', {className: 'plan-row-next'}, [
            el('span', {className: 'plan-row-next-label', text: 'Next:'}), markdown(c.steps[stats.next].text)]);
    }
    function rowStepsLeft(c) {
        var stats = stepStats(c.steps);
        var time = stepsTime(stats);
        return el('span', {className: 'plan-row-steps'}, [stepsBar(stats), el('span', {}, [
            stats.left ? stats.left + ' of ' + stats.total + (stats.total === 1 ? ' step' : ' steps') + ' left'
                : stats.total === 1 ? '1 step done' : 'All ' + stats.total + ' steps done',
            time ? ' · ' : null, time])]);
    }

    function matches(item) {
        if (filters.status && item.status !== filters.status) return false;
        if (filters.type && planType(item) !== filters.type) return false;
        if (filters.priority && item.priority !== filters.priority) return false;
        if (!filters.q) return true;
        var haystack = (item.search_text || '').toLowerCase();
        return filters.q.toLowerCase().split(/\s+/).every(function(word) { return haystack.indexOf(word) !== -1; });
    }

    function sorted(list) {
        var by = filters.sort;
        return list.slice().sort(function(a, b) {
            if (by === 'priority') return a.priority.localeCompare(b.priority) || String(b.updated).localeCompare(String(a.updated));
            if (by === 'oldest') return String(a.created).localeCompare(String(b.created));
            var key = by === 'newest' ? 'created' : 'updated';
            return String(b[key]).localeCompare(String(a[key]));
        });
    }

    function hasParent(plan) { return !!(plan.parent || plan.parent_error); }

    function canBeSubplan(plan) {
        return !hasParent(plan) && !plans.some(function(other) { return other.parent === plan.number; });
    }

    function parentProblem(plan, byNumber) {
        if (plan.parent_error) return plan.parent_error;
        if (!plan.parent) return '';
        var parent = byNumber.get(plan.parent);
        if (!parent) return 'missing';
        if (hasParent(parent)) return 'invalid nesting';
        return '';
    }

    function planRelationships() {
        var byNumber = new Map(plans.map(function(plan) { return [plan.number, plan]; }));
        var children = new Map();
        var related = new Map();
        function addRelated(from, to) {
            if (!from || !to || from === to) return;
            if (!related.has(from)) related.set(from, new Set());
            related.get(from).add(to);
        }
        plans.forEach(function(plan) {
            if (!plan.parent || parentProblem(plan, byNumber)) {
                // Keep reading related links on top-level plans too.
            } else {
                if (!children.has(plan.parent)) children.set(plan.parent, []);
                children.get(plan.parent).push(plan);
            }
            (plan.related || []).forEach(function(other) {
                addRelated(plan.number, other);
                addRelated(other, plan.number);
            });
        });
        children.forEach(function(rows) {
            rows.sort(function(a, b) { return Number(a.number.slice(3)) - Number(b.number.slice(3)); });
        });
        return {byNumber: byNumber, children: children, related: related};
    }

    function relatedNumbersFor(c, relations) {
        var set = new Set();
        if (relations && relations.related && relations.related.has(c.number)) {
            relations.related.get(c.number).forEach(function(num) { set.add(num); });
        }
        (c.related || []).forEach(function(num) { if (num && num !== c.number) set.add(num); });
        return Array.from(set).sort(function(a, b) { return Number(a.slice(3)) - Number(b.slice(3)); });
    }

    function closedCount(rows) {
        return rows.filter(function(row) { return row.status === 'closed'; }).length;
    }

    function selectField(label, name, options, value, onchange) {
        var select = el('select', {name: name, 'aria-label': label === 'Priority' ? 'Filter by priority' : label}, options.map(function(pair) {
            return el('option', {value: pair[0], text: pair[1], selected: pair[0] === value});
        }));
        select.addEventListener('change', function() { onchange(select.value); });
        return el('label', {className: 'plan-inline-select'}, [el('span', {text: label}), select]);
    }

    function drawList() {
        // A redraw (a plan file changed on disk) keeps a jot being typed, its
        // focus, or focus on a row's priority/type/status control.
        var oldJot = root.querySelector('.plan-jot-input');
        var jotTyped = oldJot ? oldJot.value : '';
        var jotFocused = !!oldJot && document.activeElement === oldJot;
        var activeEl = document.activeElement;
        var focusedControl = activeEl && root.contains(activeEl) && activeEl.dataset && activeEl.dataset.planControl
            ? {control: activeEl.dataset.planControl, number: activeEl.dataset.number}
            : null;
        var search = el('input', {type: 'search', name: 'q', value: filters.q, placeholder: 'Search by number, title or notes…', 'aria-label': 'Search plans'});
        var timer;
        search.addEventListener('input', function() {
            clearTimeout(timer);
            timer = setTimeout(function() { filters.q = search.value; saveViewState(); drawRows(); }, 150);
        });
        search.addEventListener('keydown', function(event) {
            if (event.key === 'Escape' && search.value) { event.stopPropagation(); search.value = ''; filters.q = ''; drawRows(); }
        });
        var toolbar = el('form', {className: 'plan-toolbar plan-card', role: 'search', onsubmit: function(e) { e.preventDefault(); }}, [
            el('div', {className: 'plan-toolbar-top'}, [
                el('label', {className: 'plan-search'}, [el('span', {className: 'sr-only', text: 'Search'}), search]),
                selectField('Priority', 'priority', [['', 'All priorities'], ['P0', 'P0 · High'], ['P1', 'P1 · Medium'], ['P2', 'P2 · Low']],
                            filters.priority, function(value) { filters.priority = value; saveViewState(); drawRows(); }),
                selectField('Sort', 'sort', [['updated', 'Recently updated'], ['priority', 'Priority'], ['newest', 'Newest'], ['oldest', 'Oldest']],
                            filters.sort, function(value) { filters.sort = value; saveViewState(); drawRows(); }),
            ]),
            el('div', {className: 'plan-filter-rows'}, [
                el('div', {className: 'plan-filter-pills', role: 'group', 'aria-label': 'Plan status'}),
                el('div', {className: 'plan-filter-pills plan-type-pills', role: 'group', 'aria-label': 'Plan type'}),
            ]),
        ]);
        // An idea in one line: Enter saves it, and the box is ready for the next.
        var jot = el('input', {type: 'text', className: 'plan-jot-input', name: 'jot', maxlength: '160', autocomplete: 'off',
                               placeholder: 'Jot an idea and press Enter', 'aria-label': 'Jot an idea'});
        var jotStatus = el('span', {className: 'plan-help plan-jot-status', role: 'status', 'aria-live': 'polite'});
        jot.addEventListener('keydown', function(event) {
            if (event.key === 'Escape' && jot.value) { event.stopPropagation(); jot.value = ''; return; }
            if (event.key !== 'Enter' || event.isComposing) return;
            event.preventDefault();
            var title = jot.value.trim();
            if (!title || jot.readOnly) return;
            jot.readOnly = true;
            api('/api/plans/create', {title: title, type: 'idea'}).then(function(data) {
                jot.readOnly = false;
                jot.value = '';
                addPlan(data.plan);
                jotStatus.textContent = 'Saved ' + data.plan.number + ' as an idea';
                jot.focus();
            }, function(error) { jot.readOnly = false; fail(error); });
        });
        put(root, [
            el('header', {className: 'view-header plans-page-header'}, [
                el('div', {className: 'view-header-text'}, [
                    el('h2', {className: 'view-title', text: 'Plans'}),
                    el('p', {className: 'view-description'}, ["Changes you mean to make to the book, like a beat to add or a thread to fix. Each plan is a Markdown file in the book's ",
                        el('code', {text: 'plans/'}), ' folder.']),
                ]),
                el('button', {type: 'button', className: 'view-header-pill plan-new-btn', 'aria-label': 'New plan', onclick: function() { resetDraft(); go('new'); }},
                   [el('span', {'aria-hidden': 'true', text: '+'}), ' New plan']),
            ]),
            el('div', {className: 'plan-jot'}, [el('span', {className: 'plan-jot-mark', 'aria-hidden': 'true'}), jot, jotStatus]),
            toolbar,
            el('section', {className: 'plan-card plan-list-card', 'aria-label': 'Plan list'}),
            errors.length ? el('div', {className: 'plan-file-errors'}, errors.map(function(item) {
                return el('div', {}, [textButton(item.path, function() { previewRepoFile(item.path, {markdown: true}); }), ' ' + item.error]);
            })) : null,
        ]);
        if (jotTyped) jot.value = jotTyped;
        if (jotFocused) jot.focus({preventScroll: true});
        drawRows();
        if (focusedControl && !jotFocused) {
            var restored = root.querySelector('[data-plan-control="' + focusedControl.control + '"][data-number="' + focusedControl.number + '"]');
            if (restored) restored.focus({preventScroll: true});
        }
    }

    function drawStatusPills() {
        var group = root.querySelector('.plan-filter-pills');
        if (!group) return;
        // With no plans yet, a row of zeros and a search over nothing say nothing.
        group.hidden = !plans.length;
        var toolbar = root.querySelector('.plan-toolbar');
        if (toolbar) toolbar.hidden = !plans.length;
        put(group, [['', 'All statuses'], ['open', 'Open'], ['closed', 'Closed']].map(function(pair) {
            var count = plans.filter(function(c) { return !pair[0] || c.status === pair[0]; }).length;
            return el('button', {type: 'button', className: 'plan-filter-pill' + (filters.status === pair[0] ? ' active' : ''),
                                 'aria-pressed': String(filters.status === pair[0]),
                                 onclick: function() { filters.status = pair[0]; saveViewState(); drawRows(); }},
                      [pair[1] + ' ', el('small', {text: String(count)})]);
        }));
        var types = root.querySelector('.plan-type-pills');
        if (!types) return;
        types.hidden = !plans.length;
        put(types, [['', 'All types'], ['idea', 'Ideas'], ['revision', 'Revisions'], ['research', 'Research']].map(function(pair) {
            var count = plans.filter(function(c) { return (!filters.status || c.status === filters.status) && (!pair[0] || planType(c) === pair[0]); }).length;
            return el('button', {type: 'button', className: 'plan-filter-pill' + (pair[0] ? ' is-' + pair[0] : '') + (filters.type === pair[0] ? ' active' : ''),
                                 'aria-pressed': String(filters.type === pair[0]),
                                 onclick: function() { filters.type = pair[0]; saveViewState(); drawRows(); }},
                      [pair[1] + ' ', el('small', {text: String(count)})]);
        }));
    }

    // A plan made here (the jot box or the quick pop-up) joins the list at once.
    function addPlan(c) {
        if (!plans.some(function(item) { return item.number === c.number; })) {
            localWrites++;
            plans.push(Object.assign({}, c, {comment_count: 0, search_text: [c.number, c.title, c.description || ''].concat(c.scenes || []).join('\n')}));
        }
        if (typeof _scenePlans !== 'undefined' && _scenePlans) {
            _scenePlans.list = null;
            if (typeof scenePlansSync === 'function') scenePlansSync();
        }
        if (view === 'list' && listRoot && listRoot.isConnected) drawRows();
    }

    // Shared small icons reused across the dashboard and plan page.
    var CHEVRON = '<svg width="10" height="10" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polyline points="6 9 12 15 18 9"></polyline></svg>';
    var CHECK_ICON = '<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polyline points="20 6 9 17 4 12"></polyline></svg>';
    var CLOSED_ICON = '<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="9"></circle><path d="m8.5 12.2 2.4 2.4 4.6-4.8"></path></svg>';
    var TYPE_ICONS = {
        idea: '<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M9 18h6"/><path d="M10 21h4"/><path d="M12 3a6 6 0 0 0-3.8 10.6c.7.6 1.3 1.4 1.5 2.4h4.6c.2-1 .8-1.8 1.5-2.4A6 6 0 0 0 12 3Z"/></svg>',
        revision: '<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 20h9"/><path d="M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4Z"/></svg>',
        research: '<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/></svg>',
    };
    function typeIcon(kind) {
        return el('span', {className: 'plan-row-pill-icon plan-row-type-glyph is-' + kind, html: TYPE_ICONS[kind] || TYPE_ICONS.revision, 'aria-hidden': 'true'});
    }
    function priorityIcon(level) {
        var filled = level === 'P0' ? 3 : level === 'P1' ? 2 : 1;
        return '<svg width="12" height="12" viewBox="0 0 12 12" fill="currentColor" aria-hidden="true">' +
            '<rect x="1.5" y="7" width="2.1" height="4" rx="0.6" opacity="1"></rect>' +
            '<rect x="4.95" y="4.5" width="2.1" height="6.5" rx="0.6" opacity="' + (filled >= 2 ? '1' : '0.24') + '"></rect>' +
            '<rect x="8.4" y="2" width="2.1" height="9" rx="0.6" opacity="' + (filled >= 3 ? '1' : '0.24') + '"></rect>' +
            '</svg>';
    }
    function statusIcon(status) {
        if (status === 'open') return el('span', {className: 'plan-row-status-dot', 'aria-hidden': 'true'});
        return el('span', {className: 'plan-row-status-icon', html: CLOSED_ICON, 'aria-hidden': 'true'});
    }

    // One dashboard row dropdown open at a time.
    var activeRowMenu = null;
    var pendingRowsRedraw = false;
    function closeActiveRowMenu(restoreFocus) {
        if (!activeRowMenu) return;
        var state = activeRowMenu;
        activeRowMenu = null;
        document.removeEventListener('mousedown', state.outside, true);
        window.removeEventListener('resize', state.onResize);
        state.menu.hidden = true;
        state.menu.classList.remove('is-above', 'is-end');
        state.button.setAttribute('aria-expanded', 'false');
        if (state.row) state.row.classList.remove('has-open-menu');
        if (restoreFocus && state.button.isConnected) state.button.focus({preventScroll: true});
        if (pendingRowsRedraw) {
            pendingRowsRedraw = false;
            if (view === 'list' && listRoot && listRoot.isConnected) drawRows();
            if (view === 'plan') refreshPlanRelationships();
        }
    }

    // An idea becomes a revision (keeping its priority), or is dropped:
    // closed, with "Dropped" as its conclusion, so it can be reopened.
    function rowSave(c, fields, done) {
        return api('/api/plans?number=' + encodeURIComponent(c.number)).then(function(data) {
            return api('/api/plans/save', Object.assign({number: c.number, hash: data.plan.hash}, fields));
        }).then(function(data) {
            planChanged(data.plan, 'list');
            if (done) sidebarShowToast(done.replace('{n}', data.plan.number));
            return data.plan;
        }, function(error) {
            if (view === 'plan' && current && c.number !== current.number) {
                sidebarShowToast(error.message, true);
                if (error.conflict) loadList().then(refreshPlanRelationships, function() {});
            } else {
                fail(error);
            }
            return null;
        });
    }

    function focusRowControlAfterSave(list, number, control, prevIndex) {
        if (!list) return;
        var selector = '[data-plan-control="' + control + '"][data-number="' + number + '"]';
        var same = list.querySelector(selector);
        if (same) { same.focus({preventScroll: true}); return; }
        var candidates = Array.prototype.slice.call(list.querySelectorAll('[data-plan-control="' + control + '"]'));
        if (candidates.length) {
            candidates[Math.min(prevIndex, candidates.length - 1)].focus({preventScroll: true});
            return;
        }
        var fallback = root.querySelector('.plan-filter-pill.active, .plan-subplans-add') || root.querySelector('input[name="q"]');
        if (fallback) fallback.focus({preventScroll: true});
    }

    function rowDropdown(cfg) {
        var c = cfg.plan;
        var menuId = 'plan-row-menu-' + cfg.control + '-' + c.number;
        var button = el('button', {
            type: 'button',
            className: cfg.triggerClass,
            dataset: {planControl: cfg.control, number: c.number, value: cfg.value},
            'aria-haspopup': 'listbox',
            'aria-expanded': 'false',
            'aria-controls': menuId,
            'aria-label': cfg.triggerLabel,
            title: cfg.title,
        }, [
            cfg.triggerIcon,
            el('span', {className: 'plan-row-pill-text', text: cfg.triggerText}),
            el('span', {className: 'plan-row-pill-chevron', html: CHEVRON, 'aria-hidden': 'true'}),
        ]);
        var menu = el('div', {
            id: menuId,
            className: 'plan-row-menu plan-row-menu-' + cfg.control,
            role: 'listbox',
            'aria-label': cfg.menuLabel,
            hidden: true,
        });
        var wrap = el('span', {className: 'plan-row-menu-wrap' + (cfg.wrapClass ? ' ' + cfg.wrapClass : '')}, [button, menu]);

        function pick(value) {
            if (value === cfg.value) { closeActiveRowMenu(true); return; }
            var row = wrap.closest('.plan-list-row');
            var list = row.closest('.plan-list-card, .plan-subplan-rows');
            var siblings = Array.prototype.slice.call(list.querySelectorAll('[data-plan-control="' + cfg.control + '"]'));
            var prevIndex = Math.max(0, siblings.indexOf(button));
            pendingRowsRedraw = false;
            closeActiveRowMenu(false);
            button.disabled = true;
            button.setAttribute('aria-busy', 'true');
            button.classList.add('is-saving');
            if (row) row.classList.add('is-saving-field');
            var fields = {};
            fields[cfg.control] = value;
            rowSave(c, fields).then(function(saved) {
                if (!saved) {
                    if (button.isConnected) {
                        button.disabled = false;
                        button.removeAttribute('aria-busy');
                        button.classList.remove('is-saving');
                        if (row) row.classList.remove('is-saving-field');
                        button.focus({preventScroll: true});
                    }
                    return;
                }
                var visible = list.querySelector('.plan-list-row[data-number="' + saved.number + '"]');
                var note = cfg.savedMessage(saved) + (visible ? '' : ' — hidden by current filter');
                sidebarShowToast(note);
                if (list.isConnected && root.contains(list)) focusRowControlAfterSave(list, saved.number, cfg.control, prevIndex);
            });
        }

        cfg.options.forEach(function(opt) {
            var selected = opt.value === cfg.value;
            var item = el('button', {
                type: 'button',
                role: 'option',
                tabIndex: '-1',
                className: 'plan-row-menu-item' + (opt.tone ? ' ' + opt.tone : '') + (selected ? ' is-selected' : ''),
                dataset: {value: opt.value},
                'aria-selected': String(selected),
                onclick: function(event) {
                    event.stopPropagation();
                    pick(opt.value);
                },
            }, [
                el('span', {className: 'plan-row-menu-icon'}, [opt.icon()]),
                el('span', {className: 'plan-row-menu-label', text: opt.label}),
                opt.code ? el('span', {className: 'plan-row-menu-code', text: opt.code}) : null,
                el('span', {className: 'plan-row-menu-check', html: selected ? CHECK_ICON : '', 'aria-hidden': 'true'}),
            ]);
            menu.appendChild(item);
        });

        function menuItems() {
            return Array.prototype.slice.call(menu.querySelectorAll('[role="option"]'));
        }

        function open(focusEdge) {
            if (button.disabled) return;
            closeActiveRowMenu(false);
            var row = wrap.closest('.plan-list-row');
            menu.classList.remove('is-above', 'is-end');
            menu.hidden = false;
            button.setAttribute('aria-expanded', 'true');
            if (row) row.classList.add('has-open-menu');
            var rect = wrap.getBoundingClientRect();
            var menuH = menu.offsetHeight;
            var menuW = menu.offsetWidth;
            if (rect.bottom + menuH + 10 > window.innerHeight && rect.top > menuH + 10) {
                menu.classList.add('is-above');
            }
            if (rect.left + menuW + 8 > window.innerWidth) {
                menu.classList.add('is-end');
            }
            function outside(event) {
                if (!wrap.isConnected) { closeActiveRowMenu(false); return; }
                if (!wrap.contains(event.target)) closeActiveRowMenu(false);
            }
            function onResize() { closeActiveRowMenu(false); }
            activeRowMenu = {wrap: wrap, button: button, menu: menu, row: row, outside: outside, onResize: onResize};
            setTimeout(function() {
                if (activeRowMenu && activeRowMenu.menu === menu) {
                    document.addEventListener('mousedown', outside, true);
                    window.addEventListener('resize', onResize);
                }
            });
            var items = menuItems();
            var target = focusEdge === 'first' ? items[0]
                : focusEdge === 'last' ? items[items.length - 1]
                : menu.querySelector('[aria-selected="true"]') || items[0];
            if (target) target.focus({preventScroll: true});
        }

        button.addEventListener('click', function(event) {
            event.stopPropagation();
            if (!menu.hidden) closeActiveRowMenu(true);
            else open();
        });
        button.addEventListener('keydown', function(event) {
            if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
                event.preventDefault();
                event.stopPropagation();
                open(event.key === 'ArrowDown' ? 'first' : 'last');
            } else if (event.key === 'Escape' && !menu.hidden) {
                event.preventDefault();
                event.stopPropagation();
                closeActiveRowMenu(true);
            }
        });
        menu.addEventListener('keydown', function(event) {
            var items = menuItems();
            var at = items.indexOf(document.activeElement);
            if (event.key === 'Escape') {
                event.preventDefault();
                event.stopPropagation();
                closeActiveRowMenu(true);
            } else if (event.key === 'ArrowDown') {
                event.preventDefault();
                items[(at + 1) % items.length].focus({preventScroll: true});
            } else if (event.key === 'ArrowUp') {
                event.preventDefault();
                items[(at - 1 + items.length) % items.length].focus({preventScroll: true});
            } else if (event.key === 'Home') {
                event.preventDefault();
                if (items[0]) items[0].focus({preventScroll: true});
            } else if (event.key === 'End') {
                event.preventDefault();
                if (items[items.length - 1]) items[items.length - 1].focus({preventScroll: true});
            } else if (event.key === 'Enter' || event.key === ' ') {
                event.preventDefault();
                if (items[at]) pick(items[at].dataset.value);
            } else if (event.key === 'Tab') {
                closeActiveRowMenu(false);
            }
        });
        // Smooth hover focus without fighting keyboard navigation.
        menu.addEventListener('mousemove', function(event) {
            var item = event.target.closest('[role="option"]');
            if (item && document.activeElement !== item) item.focus({preventScroll: true});
        });

        return wrap;
    }

    function priorityDropdown(c) {
        var level = PRIORITY[c.priority] ? c.priority : 'P1';
        return rowDropdown({
            plan: c,
            control: 'priority',
            value: level,
            triggerClass: 'plan-badge plan-badge-priority plan-row-pill is-' + level.toLowerCase(),
            triggerIcon: el('span', {className: 'plan-row-pill-icon', html: priorityIcon(level), 'aria-hidden': 'true'}),
            triggerText: level,
            triggerLabel: 'Priority for ' + c.number + ': ' + level + ' · ' + PRIORITY[level],
            title: 'Change priority (' + level + ' · ' + PRIORITY[level] + ')',
            menuLabel: 'Set priority for ' + c.number,
            options: ['P0', 'P1', 'P2'].map(function(code) {
                return {
                    value: code,
                    code: code,
                    label: PRIORITY[code],
                    tone: 'is-' + code.toLowerCase(),
                    icon: function() { return el('span', {className: 'plan-row-priority-glyph is-' + code.toLowerCase(), html: priorityIcon(code), 'aria-hidden': 'true'}); },
                };
            }),
            savedMessage: function(saved) {
                return saved.number + ' priority set to ' + saved.priority + ' · ' + (PRIORITY[saved.priority] || saved.priority);
            },
        });
    }

    function typeDropdown(c) {
        var kind = planType(c);
        return rowDropdown({
            plan: c,
            control: 'type',
            value: kind,
            triggerClass: 'plan-badge plan-badge-type plan-row-pill is-' + kind,
            triggerIcon: typeIcon(kind),
            triggerText: TYPE_LABEL[kind],
            triggerLabel: 'Type for ' + c.number + ': ' + TYPE_LABEL[kind],
            title: 'Change type (' + TYPE_LABEL[kind] + ')',
            menuLabel: 'Set type for ' + c.number,
            options: TYPES.map(function(pair) {
                return {
                    value: pair[0],
                    label: pair[1],
                    tone: 'is-' + pair[0],
                    icon: function() { return el('span', {className: 'plan-row-type-glyph is-' + pair[0], html: TYPE_ICONS[pair[0]], 'aria-hidden': 'true'}); },
                };
            }),
            savedMessage: function(saved) {
                var nextKind = planType(saved);
                var note = saved.number + ' set to ' + TYPE_LABEL[nextKind];
                return note;
            },
        });
    }

    function statusDropdown(c) {
        var status = c.status === 'closed' ? 'closed' : 'open';
        var label = status === 'open' ? 'Open' : 'Closed';
        return rowDropdown({
            plan: c,
            control: 'status',
            value: status,
            wrapClass: 'plan-row-status-wrap',
            triggerClass: 'plan-badge plan-row-pill ' + (status === 'open' ? 'plan-badge-open' : 'plan-badge-neutral'),
            triggerIcon: statusIcon(status),
            triggerText: label,
            triggerLabel: 'Status for ' + c.number + ': ' + label,
            title: 'Change status (' + label + ')',
            menuLabel: 'Set status for ' + c.number,
            options: [['open', 'Open'], ['closed', 'Closed']].map(function(pair) {
                return {
                    value: pair[0],
                    label: pair[1],
                    tone: 'is-' + pair[0],
                    icon: function() { return statusIcon(pair[0]); },
                };
            }),
            savedMessage: function(saved) {
                return saved.number + ' marked ' + saved.status;
            },
        });
    }

    function drawRows() {
        pendingRowsRedraw = false;
        closeActiveRowMenu(false);
        var list = root.querySelector('.plan-list-card');
        if (!list) return;
        dashboardSignature = plansSignature();
        drawStatusPills();
        var relations = planRelationships();
        var rows = [];
        sorted(plans.filter(function(plan) {
            return !plan.parent || parentProblem(plan, relations.byNumber);
        })).forEach(function(plan) {
            var children = relations.children.get(plan.number) || [];
            var shown = children.filter(matches);
            var context = !matches(plan);
            if (context && !shown.length) return;
            rows.push(planRow(plan, {children: children, problem: parentProblem(plan, relations.byNumber), context: context}));
            shown.forEach(function(child) { rows.push(planRow(child, {child: true})); });
        });
        if (!rows.length) {
            put(list, [el('p', {className: 'plan-help', text: plans.length ? 'No plans match these filters.'
                : 'No plans yet. Start one to track work on a scene, a chapter or the whole book, and keep agent replies in it from any chat.'})]);
            return;
        }
        put(list, rows);
    }

    function planRow(c, opts) {
        var count = Number(c.comment_count || 0);
        var scenes = (c.scenes || []).map(scopeLabel).join(', ');
        var kind = planType(c);
        var idea = kind === 'idea';
        var children = opts.children || [];
        var classes = 'plan-list-row' + (idea ? ' is-idea' : '') + (opts.child ? ' is-subplan' : '') + (opts.context ? ' is-parent-context' : '');
        return el('article', {className: classes, dataset: {number: c.number, status: c.status, type: kind}}, [
            el('div', {className: 'plan-row-heading'}, [
                el('div', {className: 'plan-row-heading-main'}, [
                    planNumberLink(c.number),
                    priorityDropdown(c),
                    typeDropdown(c),
                    planLink(c.number, [el('strong', {text: c.title})], {className: 'plan-text-button plan-row-title'}),
                ]),
                statusDropdown(c),
            ]),
            opts.child || opts.compact ? null : openSteps(c) ? rowNextStep(c) : el('p', {className: 'plan-row-summary', text: planSummary(c)}),
            opts.compact ? null : el('div', {className: 'plan-row-meta'}, [
                opts.child ? el('span', {className: 'sr-only', text: 'Subplan of ' + c.parent}) : null,
                openSteps(c) ? rowStepsLeft(c) : null,
                scenes ? el('span', {text: scenes}) : null,
                opts.context ? el('span', {text: 'Parent of matching subplans'}) : null,
                children.length ? el('span', {text: children.length + (children.length === 1 ? ' subplan' : ' subplans') + ' · ' + closedCount(children) + ' closed'}) : null,
                opts.problem ? el('span', {className: 'plan-parent-warning', text: c.parent ? 'Child of ' + c.parent + ' (' + opts.problem + ')' : opts.problem}) : null,
                AI_ON && (c.threads || []).length ? el('span', {text: c.threads.length + (c.threads.length === 1 ? ' chat' : ' chats')}) : null,
                el('span', {text: count ? count + (count === 1 ? ' comment' : ' comments') : 'No comments'}),
                el('span', {text: 'Updated ' + displayDate(c.updated)}),
            ]),
            !opts.compact && idea && c.status === 'open' ? el('div', {className: 'plan-row-actions'}, [
                pill('Make it a revision', function(event) {
                    event.currentTarget.disabled = true;
                    rowSave(c, {type: 'revision'}, '{n} is now a revision.');
                }),
                pill('Drop', function(event) {
                    event.currentTarget.disabled = true;
                    rowSave(c, {status: 'closed', resolution: 'Dropped'}, 'Dropped {n}. Reopen it from the plan if you change your mind.');
                }),
            ]) : null,
        ]);
    }

    // ── New plan ─────────────────────────────────────────────────────
    // New plan: laid out like a plan page (breadcrumb and Priority pill,
    // a large title, the Description card), across the full width.
    function drawNew() {
        var draft = newDraft;
        draft.force = false;
        var status = el('span', {role: 'status', 'aria-live': 'polite', className: 'plan-help'});
        var title = el('input', {name: 'title', className: 'plan-title-input', maxlength: '160', required: true, 'aria-label': 'Title',
                                 placeholder: 'What do you want to work through?', value: draft.title || null});
        var description = mdField(autoGrow(el('textarea', {name: 'description', rows: '6', 'aria-label': 'Description',
                                                   placeholder: 'Describe what you want to change, and why.'}), 600));
        description.value = draft.description || '';
        var priority = el('select', {name: 'priority', 'aria-label': 'Plan priority'}, ['P0', 'P1', 'P2'].map(function(p) {
            return el('option', {value: p, text: p + ' · ' + PRIORITY[p], selected: p === (draft.priority || 'P1')});
        }));
        var priorityPill = el('label', {className: 'plan-prop-pill plan-priority-pill is-' + (draft.priority || 'P1').toLowerCase()}, [
            el('span', {className: 'plan-prop-label', text: 'Priority'}), priority]);
        priority.addEventListener('change', function() {
            priorityPill.className = 'plan-prop-pill plan-priority-pill is-' + priority.value.toLowerCase();
        });
        var kind = el('select', {name: 'type', 'aria-label': 'Plan type'}, TYPES.map(function(pair) {
            return el('option', {value: pair[0], text: pair[1], selected: pair[0] === (draft.type || 'revision')});
        }));
        var typePill = el('label', {className: 'plan-prop-pill plan-type-pill is-' + kind.value}, [
            el('span', {className: 'plan-prop-label', text: 'Type'}), kind]);
        kind.addEventListener('change', function() {
            typePill.className = 'plan-prop-pill plan-type-pill is-' + kind.value;
        });
        function keepTyping() { draft.title = title.value; draft.description = description.value; draft.priority = priority.value; draft.type = kind.value; }
        // Scenes the plan starts linked to: "New plan for this scene" fills this.
        var scenes = draft.scenes.length ? el('div', {className: 'plan-linked-scope'}, [
            el('div', {className: 'plan-prop-group', role: 'group', 'aria-label': 'Covers'}, draft.scenes.map(function(path) {
                return el('span', {className: 'plan-chip'}, [
                    el('span', {className: 'plan-chip-link', title: scopeDetail(path), text: scopeLabel(path)}),
                    el('button', {type: 'button', className: 'plan-chip-remove', 'aria-label': 'Unlink ' + path, text: '×', onclick: function() {
                        keepTyping();
                        draft.scenes = draft.scenes.filter(function(p) { return p !== path; });
                        drawNew();
                    }}),
                ]);
            })),
        ]) : null;
        // Cancel goes back to the plan or other view that opened the form.
        var from = draft.from;
        function cancel() { resetDraft(); if (from && from.back) location.hash = from.back; else go('list'); }
        var form = el('form', {id: 'planCreate', className: 'plan-ticket plan-new'}, [
            el('section', {className: 'plan-metadata', 'aria-label': 'New plan details'}, [
                el('div', {className: 'plan-topbar'}, [
                    el('div', {className: 'plan-topbar-left'}, [
                        el('div', {className: 'plan-breadcrumb'}, [
                            textButton(draft.parent ? '← Parent plan' : '← Plans', cancel),
                            el('span', {className: 'plan-crumb-sep', 'aria-hidden': 'true', text: '/'}),
                            el('h1', {className: 'plan-number', text: 'New plan'}),
                        ]),
                        el('div', {className: 'plan-props-row'}, [typePill, priorityPill]),
                    ]),
                ]),
            ]),
            el('header', {className: 'plan-ticket-header'}, [title, draft.parent ? el('div', {className: 'plan-linked-scope plan-help'}, [
                'Child of ', planLink(draft.parent.number, [draft.parent.number + ' ' + draft.parent.title], {className: 'plan-resource-link'}),
            ]) : null, scenes]),
            el('section', {className: 'plan-card plan-content'}, [
                el('section', {className: 'plan-description'}, [
                    el('div', {className: 'plan-description-heading'}, [
                        el('h2', {}, ['Description ', el('span', {className: 'plan-optional', text: 'Optional'})]),
                    ]),
                    description,
                ]),
            ]),
            el('div', {className: 'plan-button-row plan-new-actions'}, [
                el('button', {type: 'submit', className: 'plan-primary-pill', text: 'Create plan'}),
                pill('Cancel', cancel),
                el('span', {className: 'plan-hint', text: '⌘↵ to create'}),
                status,
            ]),
            from && from.note ? el('p', {className: 'plan-help plan-new-from', text: from.note}) : null,
        ]);
        formKeys(form, cancel);
        title.addEventListener('input', function() { title.setCustomValidity(''); });
        form.addEventListener('submit', function(event) {
            event.preventDefault();
            if (form.dataset.submitting) return;
            if (!title.value.trim()) {
                title.setCustomValidity('Give the plan a title.');
                title.reportValidity();
                return;
            }
            submitting(form, true);
            status.textContent = 'Creating plan…';
            api('/api/plans/create', {title: title.value.trim(), description: description.value.trim(), priority: priority.value,
                                      type: kind.value, scenes: draft.scenes, parent: draft.parent && draft.parent.number}).then(function(data) {
                resetDraft();
                current = data.plan;
                addPlan(data.plan);
                view = 'list';
                // What started the form adds its part (an arc, as the first comment) and says where to open.
                if (from && typeof from.created === 'function') {
                    Promise.resolve(from.created(data.plan)).then(function(hash) {
                        if (hash) location.hash = hash; else openPlan(data.plan.number);
                    }, function(error) {
                        openPlan(data.plan.number);
                        if (typeof sidebarShowToast === 'function') sidebarShowToast('The plan was made, but ' + (error && error.message ? error.message : 'the rest could not be added.'), true);
                    });
                    return;
                }
                openPlan(data.plan.number);
            }, function(error) {
                submitting(form, false);
                status.textContent = error.message;
            });
        });
        put(root, [form]);
        title.focus();
        if (draft.selectTitle) { title.select(); draft.selectTitle = false; }
    }

    function resetDraft() {
        newDraft = {title: '', description: '', type: 'revision', priority: 'P1', scenes: [], force: false};
    }

    // Open New plan with scenes already linked. A New plan form still being
    // written keeps its text and gains the scene.
    function prepareNew(options) {
        var form = view === 'new' && listRoot && listRoot.querySelector('#planCreate');
        if (options.from) {
            // A fresh form for its caller, with a suggested title selected so typing replaces it.
            resetDraft();
            newDraft.title = options.title || '';
            newDraft.selectTitle = !!options.title;
            newDraft.from = options.from;
        } else if (form) {
            newDraft.title = form.elements.title.value;
            newDraft.description = form.elements.description.value;
            newDraft.priority = form.elements.priority.value;
            newDraft.type = form.elements.type.value;
        } else {
            resetDraft();
        }
        (options.scenes || []).forEach(function(path) {
            if (newDraft.scenes.indexOf(path) === -1) newDraft.scenes.push(path);
        });
        // From the quick pop-up's More details: what was typed there.
        if (options.draft) Object.assign(newDraft, options.draft);
        if (options.parent) newDraft.parent = options.parent;
        newDraft.force = true;
        view = 'new';
    }

    // ── One plan ─────────────────────────────────────────────────────
    // ── One plan, drawn in full ─────────────────────────────────────
    // The plan page and the pinned plan are two of these: the same view and
    // controls, each with its own place, plan and in-progress edit. cv holds
    // them: current, ui, root, draw(), set(c) (save it and update the other
    // view), back(), and compact (true in the side column).
    function makePlanView(cv) {
        var linkUndos = new Map();
        var pendingRedraw = false;
        var noticeDismissed = false;
        var ticking = Promise.resolve();

        function applySavedPlan(plan) {
            if (cv.current && cv.current.number === plan.number) cv.set(plan);
            else planChanged(plan, 'here');
        }

        function save(fields, plan) {
            plan = plan || cv.current;
            return api('/api/plans/save', Object.assign({number: plan.number, hash: plan.hash}, fields)).then(function(data) {
                applySavedPlan(data.plan);
                return data.plan;
            });
        }

        function propPill(label, name, options, value, tone) {
            var select = el('select', {name: name, 'aria-label': 'Plan ' + label.toLowerCase()}, options.map(function(pair) {
                return el('option', {value: pair[0], text: pair[1], selected: pair[0] === value});
            }));
            select.addEventListener('change', function() {
                var status = cv.root.querySelector('#' + cv.id('planMetadataStatus'));
                select.disabled = true;
                if (status) { status.textContent = 'Saving…'; status.dataset.state = 'saving'; }
                var fields = {};
                fields[name] = select.value;
                // Redrawing must not drop a comment being written.
                var typed = Array.prototype.map.call(cv.root.querySelectorAll('.plan-comment-composer textarea, .plan-comment-edit-form textarea'),
                    function(node) { return [node.getAttribute('aria-label'), node.value]; });
                save(fields).then(function() {
                    cv.draw();
                    typed.forEach(function(pair) {
                        var node = Array.prototype.filter.call(cv.root.querySelectorAll('.plan-comment-composer textarea, .plan-comment-edit-form textarea'),
                            function(n) { return n.getAttribute('aria-label') === pair[0]; })[0];
                        if (node && node.value !== pair[1]) { node.value = pair[1]; node.dispatchEvent(new Event('input')); }
                    });
                    var again = cv.root.querySelector('#' + cv.id('planMetadataStatus'));
                    if (again) { again.textContent = 'Saved'; again.dataset.state = 'saved'; }
                    var focus = cv.root.querySelector('select[name="' + name + '"]');
                    if (focus) focus.focus();
                }, function(error) {
                    select.disabled = false;
                    select.value = cv.current[name];
                    if (status) { status.textContent = error.message; status.dataset.state = 'error'; }
                    fail(error);
                });
            });
            return el('label', {className: 'plan-prop-pill ' + tone}, [
                el('span', {className: 'plan-prop-label', text: label}),
                name === 'status' ? el('span', {className: 'plan-status-dot', 'aria-hidden': 'true'}) : null,
                select,
            ]);
        }

        function diskNotice() {
            return el('div', {
                id: cv.id('planDiskChangeNotice'),
                className: 'scene-reentry-spark-banner scene-disk-change-notice plan-disk-change-notice',
                role: 'status',
                hidden: !pendingRedraw || noticeDismissed,
            }, [
                el('span', {text: 'This plan changed on disk while you\u2019re editing. Your draft is kept.'}),
                el('span', {className: 'scene-disk-change-actions'}, [
                    el('button', {
                        type: 'button',
                        className: 'scene-hook-btn',
                        text: 'Show latest',
                        onclick: function() { applyLatestDiskChange(); },
                    }),
                    el('button', {
                        type: 'button',
                        className: 'reentry-push-dismiss',
                        'aria-label': 'Dismiss notice',
                        html: '&times;',
                        onclick: function() { noticeDismissed = true; syncDiskNotice(); },
                    }),
                ]),
            ]);
        }

        function syncDiskNotice() {
            var notice = cv.root && cv.root.querySelector('#' + cv.id('planDiskChangeNotice'));
            if (notice) notice.hidden = !pendingRedraw || noticeDismissed;
        }

        // quiet: nothing in the plan changed, so redraw later without the notice.
        function setPendingRedraw(pending, quiet) {
            if (quiet && pendingRedraw) return;
            pendingRedraw = !!pending;
            noticeDismissed = !!quiet;
            syncDiskNotice();
        }

        function applyLatestDiskChange() {
            var c = cv.current;
            var composer = cv.root && cv.root.querySelector('#' + cv.id('planComment') + ' textarea');
            var commentDraft = composer ? composer.value : '';
            if (!cv.compact && c && pageSource.view === 'markdown' && pageSource.number === c.number) {
                pageSource.draft = null;
                pageSource.text = null;
                pageSource.error = '';
                pageSource.status = '';
            }
            cv.ui.editing = null;
            pendingRedraw = false;
            noticeDismissed = false;
            cv.draw();
            if (commentDraft) {
                var again = cv.root && cv.root.querySelector('#' + cv.id('planComment') + ' textarea');
                if (again && again.value !== commentDraft) {
                    again.value = commentDraft;
                    again.dispatchEvent(new Event('input'));
                }
            }
        }

        function bindPendingFlush() {
            if (!cv.root || cv.root._planPendingFlushBound) return;
            cv.root._planPendingFlushBound = true;
            function maybeFlush() {
                if (!pendingRedraw) return;
                if (busyEditing(cv.root, cv.ui)) return;
                if (cv.compact && cv.root.contains(document.activeElement) &&
                    document.activeElement.matches && document.activeElement.matches('input, textarea, select')) return;
                pendingRedraw = false;
                noticeDismissed = false;
                cv.draw();
            }
            cv.root.addEventListener('input', maybeFlush);
            if (cv.compact) cv.root.addEventListener('focusout', function() { setTimeout(maybeFlush, 0); });
        }

        function drawPlan() {
            pendingRedraw = false;
            noticeDismissed = false;
            var c = cv.current;
            var editingTitle = cv.ui.editing === 'title';
            var showSource = !cv.compact && pageSource.view === 'markdown' && pageSource.number === c.number;
            var article = el('article', {className: 'plan-ticket', dataset: {planNumber: c.number}}, [
                el('section', {className: 'plan-metadata', 'aria-label': 'Plan details'}, [
                    el('div', {className: 'plan-topbar'}, [
                        el('div', {className: 'plan-topbar-left'}, [
                            cv.compact ? el('div', {className: 'plan-breadcrumb'}, [planNumberLink(c.number)]) : el('div', {className: 'plan-breadcrumb'}, [
                                textButton('← Plans', cv.back),
                                el('span', {className: 'plan-crumb-sep', 'aria-hidden': 'true', text: '/'}),
                                el('span', {className: 'plan-number', text: c.number}),
                            ]),
                            el('form', {className: 'plan-props-row', onsubmit: function(e) { e.preventDefault(); }}, [
                                propPill('Status', 'status', [['open', 'Open'], ['closed', 'Closed']], c.status,
                                         'plan-status-pill ' + (c.status === 'open' ? 'is-open' : 'is-closed')),
                                propPill('Type', 'type', TYPES, planType(c), 'plan-type-pill is-' + planType(c)),
                                propPill('Priority', 'priority', [['P0', 'P0 · High'], ['P1', 'P1 · Medium'], ['P2', 'P2 · Low']], c.priority,
                                         'plan-priority-pill is-' + c.priority.toLowerCase()),
                            ]),
                        ]),
                        el('div', {className: 'plan-topbar-actions'}, [
                            pill('Plan chat', function() { setChatScope('plan'); }, false,
                                 {className: 'plan-pill-btn plan-file-btn plan-chat-btn ai-only', title: 'Chat with an agent inside this plan'}),
                            cv.compact ? null : pinButton(c),
                            cv.compact ? pill('Open file', function() { previewRepoFile(c.path, {markdown: true}); }, false, {className: 'plan-pill-btn plan-file-btn', title: c.path})
                                : el('div', {className: 'scene-view-switch plan-view-switch', role: 'group', 'aria-label': 'Show this plan as'}, [
                                    el('button', {type: 'button', className: 'scene-view-btn', 'aria-pressed': String(!showSource), text: 'Plan',
                                                  onclick: function() { setPageView('plan'); }}),
                                    el('button', {type: 'button', className: 'scene-view-btn', 'aria-pressed': String(showSource), text: 'Markdown', title: c.path,
                                                  onclick: function() { setPageView('markdown'); }}),
                                ]),
                            deletePlanButton(),
                            cv.compact ? unpinButton(c.number) : null,
                        ]),
                    ]),
                ]),
                diskNotice(),
            ].concat(showSource ? [sourceSection(c)] : [
                el('header', {className: 'plan-ticket-header'}, [
                    el('div', {className: 'plan-title-line'}, [
                        editingTitle ? titleForm() : el('div', {className: 'plan-title-heading'}, [
                            el('h1', {className: 'plan-title', text: c.title}),
                            el('button', {type: 'button', className: 'plan-title-edit plan-text-button', 'aria-label': 'Edit plan title', title: 'Edit title',
                                          html: PENCIL, onclick: function() { cv.ui.editing = 'title'; cv.draw(); }}),
                        ]),
                        el('div', {className: 'plan-prop-meta'}, [
                            el('span', {className: 'plan-updated', text: 'Updated ' + displayDate(c.updated)}),
                            el('span', {role: 'status', id: cv.id('planMetadataStatus'), 'aria-live': 'polite'}),
                        ]),
                    ]),
                    linkedRow(),
                    linkUndoRow(),
                ]),
                cv.compact ? null : subplansCard(c),
                el('section', {className: 'plan-card plan-content'}, [
                    el('section', {className: 'plan-description'}, [
                        el('div', {className: 'plan-description-heading'}, [
                            el('h2', {text: 'Description'}),
                            cv.ui.editing === 'description' ? null : textButton('Edit', function() { cv.ui.editing = 'description'; cv.draw(); },
                                                                             {className: 'plan-text-button plan-edit-trigger', 'aria-label': 'Edit plan description'}),
                        ]),
                        cv.ui.editing === 'description' ? descriptionForm() : descriptionView(),
                    ]),
                    c.resolution ? el('section', {className: 'plan-conclusion'}, [
                        el('div', {className: 'plan-description-heading'}, [el('h2', {text: 'Conclusion'})]), markdown(c.resolution)]) : null,
                ]),
                commentsSection(),
            ]));
            put(cv.root, [article]);
            if (!cv.compact) {
                var barTitle = document.getElementById('planToolbarDisplayTitle');
                var barPath = document.getElementById('planToolbarPath');
                if (barTitle) barTitle.textContent = c.title || c.number;
                if (barPath) barPath.textContent = c.path || ('plans/' + c.number + '.md');
            }
            bindPendingFlush();
            if (!cv.compact && !showSource) drawRelationships();
            var focus = cv.root.querySelector('[data-autofocus]');
            if (focus) { focus.focus(); if (focus.select && focus.tagName === 'INPUT') focus.select(); }
        }

        function attachSubplan(child, parent) {
            return save({parent: parent}, child).then(function() {
                if (currentTab === 'plan' && cv.current && cv.current.number === child.number) drawLinks();
            });
        }

        function subplansCard(c) {
            var add = textButton('Add existing plan', function() {
                pickPlan(add, {
                    title: 'Add existing plan', label: 'Add an existing subplan', searchLabel: 'Find a plan',
                    candidates: function() {
                        var claimed = new Set(plans.map(function(plan) { return plan.parent; }));
                        return plans.filter(function(plan) {
                            return plan.number !== c.number && !hasParent(plan) && !claimed.has(plan.number);
                        });
                    },
                    pick: function(number, child) { return attachSubplan(child, c.number); },
                });
            }, {className: 'plan-text-button plan-edit-trigger plan-subplans-add', 'aria-haspopup': 'dialog'});
            return el('section', {className: 'plan-card plan-subplans', 'aria-label': 'Subplans', hidden: hasParent(c)}, [
                el('div', {className: 'plan-description-heading'}, [
                    el('span', {className: 'plan-subplan-heading-title'}, [
                        el('h2', {text: 'Subplans'}),
                        el('span', {className: 'plan-count-pill plan-subplan-count'}),
                    ]),
                    el('div', {className: 'plan-button-row'}, [add, textButton('+ New subplan', function() {
                        prepareNew({parent: c, from: {back: location.hash}});
                        location.hash = '#/tab/plans';
                    }, {className: 'plan-text-button plan-edit-trigger'})]),
                ]),
                el('div', {className: 'plan-subplan-rows'}),
            ]);
        }

        // Update only relationship UI so a related file can change mid-draft.
        function drawRelationships() {
            var c = cv.current;
            var relations = planRelationships();
            var linkRow = cv.root.querySelector('.plan-linked-resources');
            if (linkRow) {
                drawPartOf(linkRow, relations.byNumber);
                drawRelated(linkRow, relations);
            }
            var card = cv.root.querySelector('.plan-subplans');
            if (!card) return;
            card.hidden = hasParent(c);
            if (card.hidden) return;
            var children = relations.children.get(c.number) || [];
            var rows = card.querySelector('.plan-subplan-rows');
            var signature = JSON.stringify([planListError, children.map(function(child) {
                return [child.number, child.title, child.type, child.priority, child.status];
            })]);
            if (rows.dataset.signature === signature) return;
            if (activeRowMenu && rows.contains(activeRowMenu.wrap)) {
                pendingRowsRedraw = true;
                return;
            }
            rows.dataset.signature = signature;
            card.classList.toggle('is-empty', !children.length);
            card.querySelector('.plan-subplan-count').textContent = children.length ? closedCount(children) + ' of ' + children.length + ' closed' : '';
            var focused = rows.contains(document.activeElement) ? document.activeElement : null;
            if (planListError) {
                put(rows, [el('p', {className: 'plan-help'}, ['Subplans could not load. ', textButton('Retry', function() {
                    loadList().then(refreshPlanRelationships, fail);
                }, {className: 'plan-text-button plan-edit-trigger'})])]);
            } else {
                put(rows, children.length ? children.map(function(child) { return planRow(child, {compact: true}); }) : [
                    el('p', {className: 'plan-help', text: 'No subplans yet.'}),
                ]);
            }
            if (focused && focused.dataset.planControl) {
                focusRowControlAfterSave(rows, focused.dataset.number, focused.dataset.planControl, 0);
            }
        }

        // The plan file's Markdown, edited whole in the plan's own frame.
        function sourceSection(c) {
            var src = pageSource;
            if (src.text === null || (src.draft === null && src.hash !== c.hash && !src.busy)) loadSource(c.number);
            var field = el('textarea', {className: 'plan-source-input', 'aria-label': 'Markdown of ' + c.number, spellcheck: 'false'});
            field.defaultValue = src.text || '';
            field.value = src.draft !== null ? src.draft : (src.text || '');
            field.disabled = src.text === null;
            var dirty = src.draft !== null && src.draft !== src.text;
            var saveBtn = pill(src.busy ? 'Saving…' : 'Save', function() { saveSource(field.value); }, true, {disabled: !dirty || src.busy});
            var revertBtn = textButton('Revert', function() { src.draft = null; src.status = ''; src.error = ''; cv.draw(); }, {hidden: !dirty});
            field.addEventListener('input', function() {
                src.draft = field.value;
                var changed = src.draft !== src.text;
                saveBtn.disabled = !changed || src.busy; revertBtn.hidden = !changed;
                status.textContent = changed ? 'Unsaved changes' : '';
            });
            field.addEventListener('keydown', function(event) {
                if ((event.metaKey || event.ctrlKey) && (event.key === 's' || event.key === 'Enter')) {
                    event.preventDefault(); event.stopPropagation();
                    saveSource(field.value);
                }
            });
            var status = el('span', {className: 'plan-help plan-source-status', role: 'status', 'aria-live': 'polite',
                                     text: src.error || src.status || (dirty ? 'Unsaved changes' : '')});
            if (src.error) status.classList.add('is-error');
            mdField(field);
            return el('section', {className: 'plan-card plan-source'}, [
                el('div', {className: 'plan-description-heading'}, [
                    el('h2', {text: c.path}),
                    el('div', {className: 'plan-button-row'}, [status, revertBtn, saveBtn]),
                ]),
                field,
                el('p', {className: 'plan-help', text: '\u2318S saves. The frontmatter keeps the plan\u2019s status, priority and links; comments follow their markers.'}),
            ]);
        }

        function loadSource(number) {
            var src = pageSource;
            if (src.loading === number) return;
            src.loading = number;
            api('/api/plans?source=1&number=' + encodeURIComponent(number)).then(function(data) {
                src.loading = '';
                if (src.number !== number) return;
                src.text = data.source; src.hash = data.hash;
                if (src.draft === src.text) src.draft = null;
                cv.draw();
            }, function(error) { src.loading = ''; src.error = error.message; cv.draw(); });
        }

        function saveSource(text) {
            var src = pageSource;
            if (src.busy || text === src.text) return;
            src.busy = true; src.error = ''; src.status = 'Saving…'; src.draft = text;
            cv.draw();
            api('/api/plans/source/save', {number: cv.current.number, hash: src.hash, source: text}).then(function(data) {
                src.busy = false;
                src.text = text.replace(/\n*$/, '\n'); src.hash = data.plan.hash; src.draft = null; src.status = 'Saved';
                cv.set(data.plan);
                cv.draw();
            }, function(error) {
                src.busy = false; src.status = '';
                src.error = error.conflict ? 'The file changed on disk since you opened it. Revert to load it again; your text is still here until then.' : error.message;
                if (error.conflict) src.hash = '';
                cv.draw();
            });
        }

        // Two steps, inline: Delete, then Confirm delete. The file moves to
        // Proseview's trash, so a slip can be recovered by hand.
        function deletePlanButton() {
            var button = el('button', {type: 'button', className: 'plan-pill-btn plan-file-btn plan-delete-btn', text: 'Delete'});
            button.addEventListener('click', function() {
                window.pvConfirmInline(button, 'Confirm delete', function() {
                    var number = cv.current.number;
                    button.disabled = true;
                    api('/api/plans/delete', {number: number, hash: cv.current.hash}).then(function(data) {
                        localWrites++;
                        sidebarShowToast(number + ' deleted · moved to ' + data.plan.trash_path);
                        planDeleted(number);
                    }, function(error) {
                        button.disabled = false;
                        fail(error);
                    });
                });
            });
            return button;
        }

        function titleForm() {
            var input = el('input', {name: 'title', 'aria-label': 'Plan title', value: cv.current.title, maxlength: '160', required: true, 'data-autofocus': true});
            function cancel() {
                cv.ui.editing = null;
                cv.draw();
                var again = cv.root.querySelector('.plan-title-edit');
                if (again) again.focus();
            }
            var form = el('form', {className: 'plan-title-form'}, [input, el('div', {className: 'plan-button-row'}, [
                el('button', {type: 'submit', className: 'plan-primary-pill', text: 'Save title'}),
                pill('Cancel', cancel),
            ])]);
            formKeys(form, cancel);
            input.addEventListener('input', function() { input.setCustomValidity(''); });
            form.addEventListener('submit', function(event) {
                event.preventDefault();
                if (form.dataset.submitting) return;
                if (!input.value.trim()) { input.setCustomValidity('Give the plan a title.'); input.reportValidity(); return; }
                submitting(form, true);
                save({title: input.value.trim()}).then(cancel, function(error) { submitting(form, false); fail(error); });
            });
            return form;
        }

        function descriptionView() {
            if (!cv.current.description) {
                return el('p', {className: 'plan-empty-field', role: 'button', tabindex: '0', text: 'Add a description…',
                                onclick: function() { cv.ui.editing = 'description'; cv.draw(); },
                                onkeydown: function(e) { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); cv.ui.editing = 'description'; cv.draw(); } }});
            }
            var node = markdown(cv.current.description);
            drawChecklist(node, cv.current);
            return node;
        }

        // The description's task items as a checklist: boxes that save when
        // clicked, the next step marked, and how much is left by the heading.
        // A click repaints these in place and never redraws the plan, so
        // focus, scroll and a comment being written stay put.
        function drawChecklist(node, c) {
            var steps = (c.steps || []).map(function(step) { return Object.assign({}, step); });
            var boxes = Array.prototype.slice.call(node.querySelectorAll('li.task-list-item > input[type="checkbox"]'));
            // The server and the page read Markdown separately. Should they ever
            // disagree on the items, a click could tick the wrong one: stay read-only.
            if (!steps.length || boxes.length !== steps.length) return;
            boxes.forEach(function(box, index) {
                var item = box.parentNode;
                var list = item.parentNode;
                var body = el('div', {className: 'plan-step-body'});
                while (box.nextSibling) body.appendChild(box.nextSibling);
                if (steps[index].minutes) hideStepTime(body);
                item.classList.add('plan-step');
                list.classList.add('plan-steps');
                if (list.tagName === 'OL') {
                    // Follow Markdown's ordered list, including its start and any non-task items.
                    var number = list.start + Array.prototype.indexOf.call(list.children, item);
                    var lastNumber = list.start + list.childElementCount - 1;
                    list.style.setProperty('--plan-step-number-width', (String(lastNumber).length + 1) + 'ch');
                    item.append(el('span', {className: 'plan-step-number', 'aria-hidden': 'true', text: number + '.'}));
                    box.setAttribute('aria-description', 'Step ' + number);
                }
                item.append(body);
                if (steps[index].minutes) item.append(el('span', {className: 'plan-step-time', title: 'A rough guess. Change it in the description.', text: stepTime(steps[index].minutes)}));
                box.disabled = false;
                box.setAttribute('aria-label', (body.firstElementChild && body.firstElementChild.tagName === 'P' ? body.firstElementChild : body).textContent.trim());
                box.addEventListener('change', function() { tick(index, box); });
            });
            var count = el('span', {className: 'plan-steps-count', role: 'status'});
            var list = boxes[0].closest('.plan-markdown > *');
            var heading = list.previousElementSibling;
            if (heading && /^H[1-6]$/.test(heading.tagName)) heading.append(' ', count);
            else node.insertBefore(el('p', {className: 'plan-steps-alone'}, [count]), list);
            var last = boxes[boxes.length - 1].closest('.plan-markdown > *');
            var finished = c.status === 'open' ? el('div', {className: 'plan-steps-done', hidden: true}, [
                el('span', {text: 'Every step is done.'}),
                pill('Close plan', function() {
                    // The same change as picking Closed in the Status pill.
                    var status = cv.root.querySelector('select[name="status"]');
                    status.value = 'closed';
                    status.dispatchEvent(new Event('change'));
                }),
            ]) : null;
            if (finished) last.after(finished);

            function paint() {
                var stats = stepStats(steps);
                boxes.forEach(function(box, index) {
                    box.checked = steps[index].checked;
                    var item = box.parentNode;
                    var isNext = c.status === 'open' && index === stats.next;
                    item.classList.toggle('is-done', steps[index].checked);
                    item.classList.toggle('is-next', isNext);
                    if (isNext) item.setAttribute('aria-current', 'step'); else item.removeAttribute('aria-current');
                });
                var time = stepsTime(stats);
                put(count, [stats.left ? stats.total - stats.left + ' of ' + stats.total + ' done · ' + stats.left + ' left' : stats.total === 1 ? 'Done' : 'All ' + stats.total + ' done',
                    time ? ' · ' : null, time, stepsBar(stats)]);
                if (finished) finished.hidden = stats.left > 0;
            }

            function tick(index, box, undoing) {
                var checked = box.checked;
                steps[index].checked = checked;
                paint();
                // One at a time, so quick clicks reach the file in order.
                ticking = ticking.then(function() {
                    return api('/api/plans/step', {number: c.number, index: index, text: steps[index].text, checked: checked});
                }).then(function(data) {
                    // Undo can come after this checklist was redrawn or left.
                    if (!node.isConnected) { planChanged(data.plan, 'here'); }
                    else {
                        applySavedPlan(data.plan);
                        var updated = cv.root.querySelector('.plan-updated');
                        if (updated) updated.textContent = 'Updated ' + displayDate(data.plan.updated);
                    }
                    savedToast(undoing ? 'Undone.' : checked ? 'Step done. Saved.' : 'Step reopened. Saved.', undoing ? null : function() {
                        box.checked = !checked;
                        tick(index, box, true);
                        if (node.isConnected) box.focus({preventScroll: true});
                    });
                }, function(error) {
                    steps[index].checked = !checked;
                    paint();
                    fail(error);
                });
            }

            paint();
        }

        function savedToast(message, undo) {
            sidebarShowToast(message + (undo ? ' ' : ''));
            if (undo) document.getElementById('sidebarFileToast').appendChild(
                el('button', {type: 'button', className: 'sidebar-toast-action', text: 'Undo', onclick: undo}));
        }

        // The guess shows as a tag, so take "(~30m)" out of the step's own text.
        function hideStepTime(body) {
            var walker = document.createTreeWalker(body, NodeFilter.SHOW_TEXT);
            while (walker.nextNode()) {
                var text = walker.currentNode.nodeValue;
                var shorter = text.replace(/[ \t]*\(~(?=\d)(?:\d{1,3}(?:\.\d+)?h)?[ ]?(?:\d{1,4}m)?\)[ \t]*$/m, '');
                if (shorter !== text) { walker.currentNode.nodeValue = shorter; return; }
            }
        }

        function descriptionForm() {
            var text = mdField(autoGrow(el('textarea', {name: 'body', rows: '8', 'aria-label': 'Description Markdown', 'data-autofocus': true}), 600));
            text.value = text.dataset.saved = cv.current.description;
            function cancel() {
                cv.ui.editing = null;
                cv.draw();
                var again = cv.root.querySelector('.plan-edit-trigger');
                if (again) again.focus();
            }
            var form = el('form', {id: cv.id('planNotes')}, [text, el('div', {className: 'plan-button-row'}, [
                el('button', {type: 'submit', className: 'plan-primary-pill', text: 'Save description'}),
                pill('Cancel', cancel),
            ])]);
            formKeys(form, cancel);
            form.addEventListener('submit', function(event) {
                event.preventDefault();
                if (form.dataset.submitting) return;
                submitting(form, true);
                save({description: text.value}).then(cancel, function(error) { submitting(form, false); fail(error); });
            });
            return form;
        }

        // Linked resources are grouped by kind, with one-click unlink controls.
        // Update only this section so adding or removing a link keeps drafts intact.
        function drawLinks() {
            var row = cv.root.querySelector('.plan-linked-resources');
            if (!row) return;
            row.replaceWith(linkedRow());
            cv.root.querySelector('.plan-link-undo').replaceWith(linkUndoRow());
            drawRelationships();
            var input = cv.root.querySelector('.plan-scope-picker input');
            if (input) input.focus();
            var updated = cv.root.querySelector('.plan-prop-meta > span:first-child');
            if (updated) updated.textContent = 'Updated ' + displayDate(cv.current.updated);
        }

        function sameLink(field, a, b) {
            return field === 'threads' ? a.agent === b.agent && a.thread_id === b.thread_id : a === b;
        }

        function linkUndoRow() {
            var plan = cv.current;
            var pending = linkUndos.get(plan.number) || [];
            var undo = pending[pending.length - 1];
            return el('div', {className: 'plan-link-undo plan-button-row', hidden: !undo}, undo ? [
                el('span', {className: 'plan-help', role: undo.error ? 'alert' : 'status', text: undo.error || 'Unlinked ' + undo.label}),
                textButton('Undo', function(event) {
                    event.currentTarget.disabled = true;
                    undo.busy = true;
                    restoreLink(plan.number, undo);
                }, {className: 'plan-text-button plan-edit-trigger plan-link-undo-action', disabled: undo.busy,
                    'aria-label': 'Undo unlink ' + undo.label}),
            ] : []);
        }

        function restoreLink(number, undo) {
            // Restore just this item, using the current links and version on disk.
            api('/api/plans?number=' + encodeURIComponent(number)).then(function(data) {
                var plan = data.plan;
                if (undo.field === 'parent') {
                    if (plan.parent !== undo.value) return save({parent: undo.value}, plan);
                } else if (undo.field === 'related') {
                    var restores = (undo.sources || []).map(function(source) {
                        return api('/api/plans?number=' + encodeURIComponent(source.number)).then(function(src) {
                            var owner = src.plan;
                            var list = (owner.related || []).slice();
                            if (list.indexOf(source.target) === -1) {
                                list.splice(source.index >= 0 ? source.index : list.length, 0, source.target);
                                return save({related: list}, owner);
                            }
                            applySavedPlan(owner);
                        });
                    });
                    return Promise.all(restores);
                } else {
                    var links = plan[undo.field].slice();
                    if (!links.some(function(link) { return sameLink(undo.field, link, undo.value); })) {
                        links.splice(undo.index, 0, undo.value);
                        return save({[undo.field]: links}, plan);
                    }
                }
                applySavedPlan(plan);
            }).then(function() {
                var pending = linkUndos.get(number);
                pending.splice(pending.indexOf(undo), 1);
                if (!pending.length) linkUndos.delete(number);
            }, function(error) {
                undo.busy = false;
                undo.error = error.message;
            }).then(function() {
                if (!cv.current || cv.current.number !== number || !cv.root || !cv.root.querySelector('.plan-link-undo')) return;
                drawLinks();
                var next = cv.root.querySelector('.plan-link-undo-action') || cv.root.querySelector('.plan-resource-add');
                if (next) next.focus({preventScroll: true});
            });
        }

        function removeLink(label, field, target, accessibleLabel) {
            return el('button', {type: 'button', className: 'plan-icon-btn plan-resource-remove',
                'aria-label': accessibleLabel || 'Unlink ' + label, title: accessibleLabel || 'Unlink ' + label, text: '×',
                onclick: function(event) {
                    var button = event.currentTarget;
                    var row = button.closest('.plan-linked-resources');
                    var plan = cv.current;
                    var detachingParent = field === 'parent';
                    var index = detachingParent ? -1 : plan[field].findIndex(function(link) { return sameLink(field, link, target); });
                    if (detachingParent ? plan.parent !== target : index < 0) { drawLinks(); return; }
                    var value = detachingParent ? plan.parent : plan[field][index];
                    var kept = detachingParent ? null : plan[field].filter(function(link, i) { return i !== index; });
                    var controls = Array.prototype.slice.call(row.querySelectorAll('button:not(:disabled)'));
                    var at = Array.prototype.indexOf.call(row.querySelectorAll('.plan-resource-remove'), button);
                    controls.forEach(function(control) { control.disabled = true; });
                    save({[field]: kept}, plan).then(function() {
                        if (value) {
                            if (!linkUndos.has(plan.number)) linkUndos.set(plan.number, []);
                            linkUndos.get(plan.number).push({label: label, field: field, value: value, index: index});
                        }
                        if (!cv.current || cv.current.number !== plan.number) return;
                        drawLinks();
                        var remaining = cv.root.querySelectorAll('.plan-resource-remove');
                        var next = cv.root.querySelector('.plan-link-undo-action') ||
                            (detachingParent && cv.root.querySelector('.plan-add-parent')) ||
                            remaining[Math.min(at, remaining.length - 1)] || cv.root.querySelector('.plan-resource-add');
                        if (next) next.focus({preventScroll: true});
                    }, function(error) {
                        controls.forEach(function(control) { control.disabled = false; });
                        fail(error);
                    });
                },
            });
        }

        function linkGroup(label, items, extra) {
            return el('div', {className: 'plan-link-group' + (extra ? ' ' + extra : ''), role: 'group', 'aria-label': label}, [
                el('span', {className: 'plan-link-label', text: label}),
                el('div', {className: 'plan-link-items'}, items),
            ]);
        }

        function addParentButton(c) {
            function findChild() { return plans.find(function(plan) { return plan.number === c.number; }); }
            var add = textButton('+ Add parent', function() {
                pickPlan(add, {
                    title: 'Add parent', label: 'Add a parent plan', searchLabel: 'Find a parent plan',
                    candidates: function() {
                        var child = findChild();
                        if (!child || !canBeSubplan(child)) return [];
                        return plans.filter(function(plan) { return plan.number !== c.number && !hasParent(plan); });
                    },
                    pick: function(number) {
                        var child = findChild();
                        if (!child) return Promise.reject(new Error('This plan is no longer available.'));
                        return attachSubplan(child, number);
                    },
                    focusAfterPick: function() {
                        if (currentTab === 'plan' && cv.current && cv.current.number === c.number) {
                            return cv.root.querySelector('.plan-part-of a');
                        }
                    },
                });
            }, {className: 'plan-text-button plan-resource-link plan-add-parent', 'aria-haspopup': 'dialog'});
            return add;
        }

        function attachRelated(plan, targetNumber) {
            var currentRelated = (plan.related || []).slice();
            if (currentRelated.indexOf(targetNumber) !== -1) return Promise.resolve(plan);
            currentRelated.push(targetNumber);
            return save({related: currentRelated}, plan).then(function(saved) {
                if (currentTab === 'plan' && cv.current && cv.current.number === plan.number) drawRelationships();
                return saved;
            });
        }

        function removeRelatedButton(c, targetNumber, label, otherPlan) {
            return el('button', {
                type: 'button',
                className: 'plan-icon-btn plan-resource-remove',
                'aria-label': 'Unlink related plan ' + label,
                title: 'Unlink related plan ' + label,
                text: '×',
                onclick: function(event) {
                    var button = event.currentTarget;
                    var row = button.closest('.plan-linked-resources');
                    var controls = Array.prototype.slice.call(row.querySelectorAll('button:not(:disabled)'));
                    var at = Array.prototype.indexOf.call(row.querySelectorAll('.plan-resource-remove'), button);
                    controls.forEach(function(control) { control.disabled = true; });
                    var owners = [];
                    var ownIdx = (c.related || []).indexOf(targetNumber);
                    if (ownIdx !== -1) owners.push({number: c.number, target: targetNumber, index: ownIdx});
                    if (otherPlan && (otherPlan.related || []).indexOf(c.number) !== -1) {
                        owners.push({number: otherPlan.number, target: c.number, index: otherPlan.related.indexOf(c.number)});
                    }
                    if (!owners.length) { controls.forEach(function(control) { control.disabled = false; }); drawRelationships(); return; }
                    Promise.all(owners.map(function(owner) {
                        return api('/api/plans?number=' + encodeURIComponent(owner.number)).then(function(data) {
                            var fresh = data.plan;
                            var next = (fresh.related || []).filter(function(num) { return num !== owner.target; });
                            if (next.length === (fresh.related || []).length) return fresh;
                            return save({related: next}, fresh);
                        });
                    })).then(function() {
                        if (!linkUndos.has(c.number)) linkUndos.set(c.number, []);
                        linkUndos.get(c.number).push({label: label, field: 'related', value: targetNumber, sources: owners});
                        if (!cv.current || cv.current.number !== c.number) return;
                        drawLinks();
                        drawRelationships();
                        var remaining = cv.root.querySelectorAll('.plan-resource-remove');
                        var next = cv.root.querySelector('.plan-link-undo-action') ||
                            remaining[Math.min(at, remaining.length - 1)] || cv.root.querySelector('.plan-add-related');
                        if (next) next.focus({preventScroll: true});
                    }, function(error) {
                        controls.forEach(function(control) { control.disabled = false; });
                        fail(error);
                    });
                },
            });
        }

        function addRelatedButton(c) {
            var add = textButton('+ Add related plan', function() {
                pickPlan(add, {
                    title: 'Add related plan', label: 'Link a related plan', searchLabel: 'Find a plan',
                    candidates: function() {
                        var relations = planRelationships();
                        var existing = new Set(relatedNumbersFor(c, relations));
                        return plans.filter(function(plan) {
                            return plan.number !== c.number && !existing.has(plan.number);
                        });
                    },
                    pick: function(number) { return attachRelated(cv.current, number); },
                    focusAfterPick: function() {
                        if (currentTab === 'plan' && cv.current && cv.current.number === c.number) {
                            return cv.root.querySelector('.plan-related-group a, .plan-add-related');
                        }
                    },
                });
            }, {className: 'plan-text-button plan-resource-link plan-add-related', 'aria-haspopup': 'dialog'});
            return add;
        }

        function drawRelated(row, relations) {
            var c = cv.current;
            var groups = row.querySelector('.plan-cover-groups');
            if (!groups) return;
            var old = groups.querySelector('.plan-related-group');
            var nums = relatedNumbersFor(c, relations);
            var signature = JSON.stringify(nums.map(function(num) {
                var other = relations.byNumber.get(num);
                return [num, other && other.title, other && other.status, planListError ? 'err' : ''];
            }));
            if (old && old.dataset.signature === signature) return;
            var items = nums.map(function(num) {
                var other = relations.byNumber.get(num);
                var problem = !other ? (planListError ? 'details unavailable' : 'missing') : '';
                var chipBody = problem
                    ? el('span', {className: 'plan-parent-warning', text: num + ' · ' + problem})
                    : planLink(num, [el('span', {className: 'plan-number', text: num}), ' ' + other.title],
                        {className: 'plan-resource-link'});
                return el('span', {className: 'plan-resource plan-chip'}, [
                    chipBody,
                    removeRelatedButton(c, num, other ? other.title : num, other),
                ]);
            });
            items.push(addRelatedButton(c));
            var group = linkGroup('Related', items, 'plan-related-group');
            group.dataset.signature = signature;
            if (old) old.replaceWith(group);
            else {
                var partOf = groups.querySelector('.plan-part-of');
                if (partOf) partOf.after(group);
                else groups.prepend(group);
            }
            groups.hidden = !groups.children.length;
            row.classList.toggle('is-empty', groups.hidden && !row.querySelector('.plan-conversation-group'));
        }

        function drawPartOf(row, byNumber) {
            var c = cv.current;
            var groups = row.querySelector('.plan-cover-groups');
            var old = groups.querySelector('.plan-part-of');
            var linked = hasParent(c);
            if (linked || canBeSubplan(c)) {
                var parent = byNumber.get(c.parent);
                var problem = parentProblem(c, byNumber);
                if (planListError && problem === 'missing') problem = 'details unavailable';
                var signature = linked ? JSON.stringify([c.parent, parent && parent.title, problem]) : 'add';
                if (!old || old.dataset.signature !== signature) {
                    var content;
                    if (linked) {
                        var description = problem ? el('span', {className: 'plan-parent-warning', text: c.parent ? c.parent + ' · ' + problem : problem})
                            : planLink(c.parent, [el('span', {className: 'plan-number', text: c.parent}), ' ' + parent.title],
                                {className: 'plan-resource-link'});
                        content = el('span', {className: 'plan-resource plan-chip'}, [
                            description, removeLink(parent ? parent.title : c.parent, 'parent', c.parent, 'Detach from parent'),
                        ]);
                    } else {
                        content = addParentButton(c);
                    }
                    var link = linkGroup('Child of', [content], 'plan-part-of');
                    link.dataset.signature = signature;
                    if (old) old.replaceWith(link);
                    else groups.prepend(link);
                }
            } else if (old) {
                old.remove();
            }
            groups.hidden = !groups.children.length;
            row.classList.toggle('is-empty', groups.hidden && !row.querySelector('.plan-conversation-group'));
        }

        function linkedRow() {
            var c = cv.current;
            var covers = ['Book', 'Chapter', 'Scene'].map(function(kind) {
                var items = c.scenes.filter(function(path) { return scopeKind(path) === kind; }).map(function(path) {
                    return el('span', {className: 'plan-resource plan-chip plan-scope-' + kind.toLowerCase()}, [
                        textButton(scopeLabel(path), function() { openScope(path); },
                            {className: 'plan-text-button plan-resource-link', title: kind + ' · ' + scopeDetail(path)}),
                        removeLink(scopeLabel(path), 'scenes', path),
                    ]);
                });
                return items.length ? linkGroup(kind === 'Book' ? 'Book' : kind + 's', items) : null;
            });
            // Linked chats open an agent conversation, so they go with AI.
            var chats = (AI_ON ? c.threads : []).map(function(thread) {
                var agent = capitalize(thread.agent);
                var title = thread.title || 'Conversation';
                return el('div', {className: 'plan-resource plan-resource-chat'}, [
                    textButton(title, function() {
                        if (typeof openPlanThread === 'function') openPlanThread(thread.agent, thread.thread_id).catch(fail);
                    }, {className: 'plan-text-button plan-resource-link', 'aria-label': agent + ' ' + title, title: 'Open in the ' + agent + ' chat'}),
                    el('span', {className: 'plan-resource-agent', text: agent}),
                    removeLink(title, 'threads', thread),
                ]);
            });
            var add = textButton('+ Add link', function() {
                cv.ui.linking = !cv.ui.linking;
                drawLinks();
                if (!cv.ui.linking) cv.root.querySelector('.plan-resource-add').focus();
            },
                {className: 'plan-text-button plan-resource-add', 'aria-expanded': String(cv.ui.linking),
                 'aria-haspopup': 'dialog', title: 'Link scenes, chapters or the book'});
            var row = el('div', {className: 'plan-linked-resources' + (!c.scenes.length && !chats.length ? ' is-empty' : '')}, [
                el('div', {className: 'plan-cover-groups', hidden: !c.scenes.length}, [
                    c.scenes.length ? el('div', {className: 'plan-cover-items', role: 'group', 'aria-label': 'Covers'}, covers) : null,
                ]),
                el('span', {className: 'plan-picker-anchor plan-links-add-anchor'}, [add, cv.ui.linking ? scenePicker(add) : null]),
                chats.length ? linkGroup('Conversations', chats, 'plan-conversation-group') : null,
            ]);
            if (!cv.compact) drawPartOf(row, new Map(plans.map(function(plan) { return [plan.number, plan]; })));
            return row;
        }

        // Anchored picker: filter by typing, Enter links the first match.
        // Whole book, chapters and scenes in one searchable list. It stays
        // open so several can be linked in a row; Escape or a click outside
        // closes it.
        function scenePicker(opener) {
            var input = el('input', {type: 'search', className: 'plan-field', placeholder: 'Find a scene or chapter',
                                     'aria-label': 'Find a scene or chapter', 'data-autofocus': true});
            var list = el('div', {className: 'plan-picker-list', role: 'listbox', 'aria-label': 'Scenes and chapters'});
            var box = el('div', {className: 'plan-picker plan-scope-picker', role: 'dialog', 'aria-label': 'Link scenes, chapters or the book'}, [input, list]);
            var busy = false;
            function stop() { document.removeEventListener('mousedown', outside, true); }
            function covered(entry) {
                var have = cv.current.scenes;
                if (have.indexOf(entry) !== -1 || have.indexOf(BOOK) !== -1) return true;
                return !isChapter(entry) && entry !== BOOK && have.some(function(h) { return isChapter(h) && entry.indexOf(h) === 0; });
            }
            function choose(entry) {
                if (busy || covered(entry)) return;
                busy = true;
                // A wider scope takes in the narrower ones already linked.
                var keep = cv.current.scenes.filter(function(h) {
                    if (entry === BOOK) return false;
                    return !(isChapter(entry) && !isChapter(h) && h !== BOOK && h.indexOf(entry) === 0);
                });
                save({scenes: keep.concat([entry])}).then(function() {
                    busy = false;
                    var q = input.value;
                    drawLinks();
                    var again = cv.root.querySelector('.plan-scope-picker input');
                    if (again) { again.value = q; again.dispatchEvent(new Event('input')); again.focus(); }
                }, function(error) { busy = false; fail(error); });
            }
            function close(restoreFocus) {
                stop();
                cv.ui.linking = false;
                drawLinks();
                if (restoreFocus) { var again = cv.root.querySelector('.plan-resource-add'); if (again) again.focus(); }
            }
            function outside(event) { if (!box.isConnected) { stop(); return; } if (!box.contains(event.target) && event.target !== opener) close(false); }
            function option(entry) {
                var done = covered(entry), kind = scopeKind(entry);
                return el('button', {type: 'button', role: 'option', className: 'plan-picker-item is-' + kind.toLowerCase(), disabled: done,
                                     'aria-selected': String(done), title: entry === BOOK ? 'The whole manuscript' : entry,
                                     onclick: function() { choose(entry); }},
                          [el('span', {className: 'plan-picker-label'}, [kind === 'Scene' ? null : el('span', {className: 'plan-chip-kind', text: kind}), (kind === 'Scene' ? '' : ' ') + scopeLabel(entry)]),
                           el('span', {className: 'plan-picker-meta', text: done ? 'Linked' : kind === 'Scene' ? (entry.split('/').slice(-2, -1)[0] || '') : scopeDetail(entry)})]);
            }
            function fill() {
                var q = input.value.toLowerCase().trim();
                function hit(text) { return !q || text.toLowerCase().indexOf(q) !== -1; }
                var entries = [];
                if (hit('whole book manuscript')) entries.push(BOOK);
                chapterList().forEach(function(f) { if (hit(f + ' ' + chapterTitle(f) + ' chapter')) entries.push(f); });
                var scenes = bookScenes().filter(function(p) { return hit(p + ' ' + sceneTitle(p)); });
                entries = entries.concat(scenes.slice(0, 40));
                put(list, entries.length ? entries.map(option) : [el('div', {className: 'plan-picker-meta', text: 'Nothing matches'})]);
            }
            input.addEventListener('input', fill);
            box.addEventListener('keydown', function(event) {
                if (event.key === 'Escape') { event.preventDefault(); event.stopPropagation(); close(true); return; }
                var items = Array.prototype.slice.call(list.querySelectorAll('.plan-picker-item:not(:disabled)'));
                if (event.key === 'Enter' && event.target === input) {
                    event.preventDefault();
                    if (items[0]) items[0].click();
                } else if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
                    event.preventDefault();
                    var at = items.indexOf(document.activeElement);
                    var next = event.key === 'ArrowDown' ? (at + 1) % items.length : at <= 0 ? -1 : at - 1;
                    if (next < 0) input.focus(); else if (items[next]) items[next].focus();
                }
            });
            setTimeout(function() { document.addEventListener('mousedown', outside, true); });
            fill();
            return box;
        }

        function commentsSection() {
            var c = cv.current;
            var count = c.comments.length;
            var composer = mdField(el('textarea', {name: 'text', rows: '3', 'aria-label': 'New comment', placeholder: 'Add a comment…'}));
            var form = el('form', {id: cv.id('planComment'), className: 'plan-comment-composer'}, [composer, el('div', {className: 'plan-composer-bar'}, [
                el('span', {className: 'plan-hint', text: '⌘↵ to post'}),
                el('button', {type: 'submit', className: 'plan-primary-pill', text: 'Add comment'}),
            ])]);
            formKeys(form, function() { composer.blur(); });
            form.addEventListener('submit', function(event) {
                event.preventDefault();
                if (form.dataset.submitting) return;
                if (!composer.value.trim()) { composer.focus(); return; }
                submitting(form, true);
                api('/api/plans/comment', {number: c.number, text: composer.value}).then(function(data) {
                    cv.set(data.plan);
                    cv.draw();
                    var again = cv.root.querySelector('#' + cv.id('planComment') + ' textarea');
                    if (again) again.focus();
                }, function(error) { submitting(form, false); fail(error); });
            });
            return el('section', {className: 'plan-comments', 'aria-label': 'Comments'}, [
                el('div', {className: 'plan-comments-head'}, [
                    el('h2', {text: 'Comments'}),
                    el('span', {className: 'plan-count-pill', text: String(count)}),
                    textButton(commentSort === 'asc' ? 'Oldest first' : 'Newest first', function() {
                        commentSort = commentSort === 'desc' ? 'asc' : 'desc';
                        saveViewState();
                        cv.draw();
                    }, {className: 'plan-text-button plan-comment-sort', 'aria-label': 'Toggle comment sort order'}),
                ]),
                el('div', {className: 'plan-comment-timeline'}, commentItems()),
                form,
            ]);
        }

        function commentItems() {
            var c = cv.current;
            if (!c.comments.length) return [];
            var list = c.comments.slice().sort(function(a, b) {
                return (String(a.created).localeCompare(String(b.created)) || a.n - b.n) * (commentSort === 'asc' ? 1 : -1);
            });
            return list.map(function(m) {
                var isAgent = m.author === 'agent';
                var thread = AI_ON && isAgent && m.source ? c.threads.filter(function(t) { return t.thread_id === m.source; })[0] : null;
                var author = el('div', {className: 'plan-comment-meta'}, [
                    el('span', {className: 'plan-comment-num', text: '#' + m.n}),
                    el('strong', {className: 'plan-comment-author', text: isAgent ? capitalize(m.agent || 'agent') : 'You'}),
                    isAgent ? el('span', {className: 'plan-role-pill', text: 'Agent'}) : null,
                    el('time', {datetime: m.created, text: displayDate(m.created)}),
                    m.updated ? el('span', {text: 'edited'}) : null,
                    thread ? textButton('From chat', function() {
                        if (typeof openPlanThread === 'function') openPlanThread(thread.agent, thread.thread_id).catch(fail);
                    }, {className: 'plan-text-button plan-source-link', title: thread.title || ''}) : null,
                ]);
                if (cv.ui.editing === 'comment-' + m.n) {
                    return el('article', {className: 'plan-comment is-editing', id: cv.id('plan-comment-' + m.n)}, [
                        el('div', {className: 'plan-comment-card'}, [el('div', {className: 'plan-comment-head'}, [author]), commentEditForm(m)]),
                    ]);
                }
                return el('article', {className: 'plan-comment', id: cv.id('plan-comment-' + m.n), dataset: {author: m.author}}, [
                    el('div', {className: 'plan-comment-card'}, [
                        el('div', {className: 'plan-comment-head'}, [author, el('div', {className: 'plan-comment-actions'}, [
                            AI_ON ? textButton('Mention', function() {
                                if (typeof mentionInDiscuss === 'function') mentionInDiscuss(commentReference(c, m, 'relative'));
                            }, {className: 'plan-text-button plan-comment-mention', 'aria-label': 'Mention comment #' + m.n + ' in chat', 'data-tip': 'Mention in chat'}) : null,
                            commentCopy(c, m),
                            textButton('Edit', function() { cv.ui.editing = 'comment-' + m.n; cv.draw(); },
                                       {className: 'plan-text-button plan-comment-edit', 'aria-label': 'Edit comment #' + m.n}),
                            commentDeleteButton(m),
                        ])]),
                        markdown(m.body),
                    ]),
                ]);
            });
        }

        // Copy a reference to a comment: relative path (the default, as on the
        // file toolbar), absolute path, or the URL that opens the plan at it.
        var COPY_ICON = '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="9" y="9" width="12" height="12" rx="2"></rect><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"></path></svg>';

        function commentReference(c, m, format) {
            var anchor = 'comment-' + m.n;
            if (format === 'url') return new URL('#/plan/' + encodeURIComponent(c.number) + '/' + anchor, window.location.href).href;
            var path = format === 'absolute' && typeof sidebarAbsolutePath === 'function' ? sidebarAbsolutePath(c.path) : c.path;
            return path + '#' + anchor;
        }

        function commentCopy(c, m) {
            var labels = {relative: 'relative path', absolute: 'absolute path', url: 'URL'};
            var menu = el('div', {className: 'plan-copy-menu', role: 'menu', 'aria-label': 'Copy comment #' + m.n, hidden: true});
            var chevron = el('button', {type: 'button', className: 'plan-copy-chevron', html: CHEVRON, 'aria-label': 'Copy options for comment #' + m.n,
                                        'aria-haspopup': 'menu', 'aria-expanded': 'false', 'data-tip': 'Copy options'});
            function close(focus) {
                if (menu.hidden) return;
                menu.hidden = true;
                chevron.setAttribute('aria-expanded', 'false');
                document.removeEventListener('mousedown', outside, true);
                if (focus) chevron.focus({preventScroll: true});
            }
            function outside(event) { if (!wrap.contains(event.target)) close(false); }
            function copy(format, from) {
                close(false);
                sidebarWriteClipboard(commentReference(c, m, format)).then(function() {
                    sidebarShowToast('Copied ' + labels[format] + ' of comment #' + m.n + '.');
                }, function() {
                    sidebarShowToast('Could not copy ' + labels[format] + '. Clipboard access is unavailable.', true);
                });
                if (from) main.focus({preventScroll: true});
            }
            var main = el('button', {type: 'button', className: 'plan-copy-main', html: COPY_ICON,
                                     'aria-label': 'Copy relative path of comment #' + m.n, 'data-tip': 'Copy relative path',
                                     onclick: function() { copy('relative'); }});
            ['relative', 'absolute', 'url'].forEach(function(format) {
                menu.appendChild(el('button', {type: 'button', role: 'menuitem', className: 'plan-copy-item',
                                               text: 'Copy ' + labels[format], onclick: function() { copy(format, true); }}));
            });
            chevron.addEventListener('click', function() {
                if (!menu.hidden) { close(true); return; }
                menu.hidden = false;
                chevron.setAttribute('aria-expanded', 'true');
                setTimeout(function() { document.addEventListener('mousedown', outside, true); });
                menu.firstChild.focus();
            });
            menu.addEventListener('keydown', function(event) {
                var items = Array.prototype.slice.call(menu.children);
                var at = items.indexOf(document.activeElement);
                if (event.key === 'Escape') { event.preventDefault(); event.stopPropagation(); close(true); }
                else if (event.key === 'ArrowDown') { event.preventDefault(); items[(at + 1) % items.length].focus(); }
                else if (event.key === 'ArrowUp') { event.preventDefault(); items[(at - 1 + items.length) % items.length].focus(); }
                else if (event.key === 'Tab') close(false);
            });
            var wrap = el('div', {className: 'plan-copy'}, [main, chevron, menu]);
            return wrap;
        }


        // A trash icon beside Edit. Clicking it puts Confirm delete and
        // Cancel right there; Escape, Cancel or clicking away backs out.
        var TRASH_ICON = '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3 6h18"/><path d="M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"/><path d="M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"/><path d="M10 11v6M14 11v6"/></svg>';
        function commentDeleteButton(m) {
            var wrap = el('span', {className: 'plan-comment-delete-wrap'});
            var icon = el('button', {type: 'button', className: 'plan-icon-btn plan-comment-delete', html: TRASH_ICON,
                                     'aria-label': 'Delete comment #' + m.n, 'data-tip': 'Delete comment'});
            var confirm = el('button', {type: 'button', className: 'plan-confirm-delete pv-confirm-armed pv-confirm-no-drain', text: 'Confirm delete',
                                        'aria-label': 'Confirm delete comment #' + m.n});
            var cancel = el('button', {type: 'button', className: 'plan-text-button plan-confirm-cancel', text: 'Cancel'});
            function outside(event) { if (!wrap.contains(event.target)) disarm(false); }
            function arm() {
                put(wrap, [confirm, cancel]);
                wrap.classList.add('is-armed');
                confirm.focus();
                setTimeout(function() { document.addEventListener('mousedown', outside, true); });
            }
            function disarm(restoreFocus) {
                document.removeEventListener('mousedown', outside, true);
                wrap.classList.remove('is-armed');
                confirm.disabled = false;
                put(wrap, [icon]);
                if (restoreFocus) icon.focus();
            }
            icon.addEventListener('click', arm);
            cancel.addEventListener('click', function() { disarm(true); });
            wrap.addEventListener('keydown', function(event) {
                if (event.key === 'Escape' && wrap.classList.contains('is-armed')) { event.preventDefault(); event.stopPropagation(); disarm(true); }
            });
            confirm.addEventListener('click', function() {
                confirm.disabled = true;
                document.removeEventListener('mousedown', outside, true);
                api('/api/plans/comment/delete', {number: cv.current.number, n: m.n, expected: m.body}).then(function(data) {
                    cv.set(data.plan);
                    cv.draw();
                    sidebarShowToast('Comment #' + m.n + ' deleted');
                }, function(error) { disarm(false); fail(error); });
            });
            wrap.appendChild(icon);
            return wrap;
        }

        function commentEditForm(m) {
            var text = mdField(autoGrow(el('textarea', {name: 'text', rows: '4', 'aria-label': 'Edit comment #' + m.n, 'data-autofocus': true}), 600));
            text.value = text.dataset.saved = m.body;
            function cancel() { cv.ui.editing = null; cv.draw(); }
            var remove = el('button', {type: 'button', className: 'plan-text-button plan-comment-delete', text: 'Delete'});
            remove.addEventListener('click', function() {
                window.pvConfirmInline(remove, 'Confirm delete', function() {
                    if (form.dataset.submitting) return;
                    submitting(form, true);
                    api('/api/plans/comment/delete', {number: cv.current.number, n: m.n, expected: m.body}).then(function(data) {
                        cv.set(data.plan);
                        cv.ui.editing = null;
                        cv.draw();
                        sidebarShowToast('Comment deleted');
                    }, function(error) { submitting(form, false); fail(error); });
                });
            });
            var form = el('form', {className: 'plan-comment-edit-form'}, [text, el('div', {className: 'plan-composer-bar'}, [
                remove,
                el('div', {className: 'plan-button-row'}, [
                    el('span', {className: 'plan-hint', text: '⌘↵ to save'}),
                    pill('Cancel', cancel),
                    el('button', {type: 'submit', className: 'plan-primary-pill', text: 'Save comment'}),
                ]),
            ])]);
            formKeys(form, cancel);
            form.addEventListener('submit', function(event) {
                event.preventDefault();
                if (form.dataset.submitting) return;
                if (!text.value.trim()) { text.focus(); return; }
                submitting(form, true);
                api('/api/plans/comment/save', {number: cv.current.number, n: m.n, text: text.value, expected: m.body}).then(function(data) {
                    cv.set(data.plan);
                    cancel();
                }, function(error) { submitting(form, false); fail(error); });
            });
            // Clicking outside the comment leaves edit mode. An unchanged
            // comment just closes; a changed one is saved, never thrown away.
            // Saving here is deliberate: a discarded edit cannot be recovered.
            function outside(event) {
                if (!form.isConnected) { document.removeEventListener('mousedown', outside, true); return; }
                var target = event.target;
                var card = form.closest('.plan-comment');
                if (!target || (card && card.contains(target)) || !document.contains(target)) return;
                if (target.closest && target.closest('.plan-picker, .plan-copy-menu, .sidebar-toast, dialog')) return;
                if (form.dataset.submitting) return;
                document.removeEventListener('mousedown', outside, true);
                if (text.value === m.body || !text.value.trim()) cancel();
                else form.requestSubmit();
            }
            setTimeout(function() { if (form.isConnected) document.addEventListener('mousedown', outside, true); });
            return form;
        }

        return {drawPlan: drawPlan, drawRelationships: drawRelationships, syncDiskNotice: syncDiskNotice, setPendingRedraw: setPendingRedraw};
    }

    function showComment(n) {
        var node = pageRoot && pageRoot.querySelector('#plan-comment-' + n);
        if (!node) return;
        node.scrollIntoView({block: 'center', behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth'});
        node.classList.remove('is-flashing');
        void node.offsetWidth;
        node.classList.add('is-flashing');
        setTimeout(function() { node.classList.remove('is-flashing'); }, 1800);
    }


    // ── Plan and global conversations ───────────────────────────────
    // On a plan page, a Plan | Global switch sits above the chat. Plan shows
    // the plan's own conversations (History lists only those, and a new or
    // forked conversation started there joins the plan); Global is the chat
    // as it always is. Which one is pressed follows the conversation shown.
    var chat = {lastOn: null, global: {}, linking: {}};

    function chatPlan() {
        if (view === 'plan' && current && document.documentElement.hasAttribute('data-plan-page')) return current;
        // Beside a scene, a pinned plan is the plan at hand.
        var panel = document.getElementById('discussPanel');
        if (pinned.plan && pinned.plan.number === pinnedPlanNumber() && planPinVisible(panel)) return pinned.plan;
        return null;
    }
    function chatAgent() { return typeof _discussAgent === 'string' ? _discussAgent : 'codex'; }
    function chatThread() { return (typeof _discussSnapshot !== 'undefined' && _discussSnapshot && _discussSnapshot.thread_id) || null; }
    function groupThread() { return _groupActiveSession && _groupActiveSession.id; }
    function planHasThread(c, agent, id) {
        return !!id && c.threads.some(function(t) { return t.agent === agent && t.thread_id === id; });
    }
    function chatInPlan(c) {
        var agent = chatAgent();
        return planHasThread(c, agent, chatThread()) ||
            !!(chat.lastOn && chat.lastOn.agent === agent && chat.lastOn.number === c.number);
    }

    function firstQuestion() {
        var messages = (typeof _discussSnapshot !== 'undefined' && _discussSnapshot && _discussSnapshot.messages) || [];
        var first = messages.filter(function(m) { return m.role === 'user'; })[0];
        // The @-mentions of the plan and its scenes say nothing about the conversation.
        return first ? String(first.text || first.content || '').replace(/@\S+\.md\s*/g, '')
            .replace(/\s+/g, ' ').trim().slice(0, 200) : '';
    }

    function linkThread(c, agent, id) {
        if (chat.linking[id]) return;
        chat.linking[id] = true;
        var entry = {agent: agent, thread_id: id, title: firstQuestion() || 'Conversation'};
        var before = c.threads;
        c.threads = c.threads.concat([entry]);
        api('/api/plans?number=' + encodeURIComponent(c.number)).then(function(data) {
            var fresh = data.plan;
            if (planHasThread(fresh, agent, id)) return {plan: fresh};
            return api('/api/plans/save', {number: fresh.number, hash: fresh.hash, threads: fresh.threads.concat([entry])});
        }).then(function(data) { planChanged(data.plan, 'here'); }, function(error) {
            // Not saved: the conversation is not in the plan after all.
            if (c.threads.indexOf(entry) !== -1) c.threads = before;
            if (chat.lastOn && chat.lastOn.number === c.number) chat.lastOn = null;
            chatSync();
            fail(error);
        }).then(function() { delete chat.linking[id]; });
    }

    // Whether the conversation now on screen continues the one that was in
    // the plan: a blank one, the first message of one started blank, or a
    // branch forked from it. Any other saved conversation opened here stays
    // where it is.
    function joinsPlan(id) {
        if (!id) return true;
        var fork = window._discussLastFork;
        window._discussLastFork = null;
        if (window._discussLastOpened === id) return false;
        if (fork && fork.agent === chat.lastOn.agent && fork.from) {
            if (fork.to === id && fork.from === chat.lastOn.thread) return true;
            // A branch the agent cannot fork natively gets its id when sent.
            if (!fork.to && !chat.lastOn.thread) return true;
        }
        if (chat.lastOn.thread) return false;
        var messages = (typeof _discussSnapshot !== 'undefined' && _discussSnapshot && _discussSnapshot.messages) || [];
        return messages.filter(function(m) { return m.role === 'user'; }).length <= 1;
    }

    function chatSync() {
        var box = document.getElementById('discussPlanScope');
        if (!box) return;
        var c = chatPlan();
        var log = document.getElementById('discussLog');
        var group = groupChatOnPlanIsOpen() || groupTabIsOpen();
        box.hidden = !c || (!group && (!log || log.hidden));
        if (!c) {
            chat.lastOn = null;
            syncGroupTabAvailability();
            return;
        }
        var agent = chatAgent(), id = chatThread();
        var on = planHasThread(c, agent, id);
        if (!on && chat.lastOn && chat.lastOn.agent === agent && chat.lastOn.number === c.number && joinsPlan(id)) {
            // A new or forked conversation started in the plan's scope joins
            // it once it exists (a blank one has no id until its first message).
            on = true;
            if (id) linkThread(c, agent, id);
        }
        chat.lastOn = on ? {agent: agent, number: c.number, thread: id} : null;
        var inPlan = group ? planHasThread(c, 'group', groupThread()) : on;
        document.getElementById('discussPlanScopeNumber').textContent = c.number;
        box.querySelectorAll('[data-chat-scope]').forEach(function(button) {
            button.setAttribute('aria-pressed', String((button.dataset.chatScope === 'plan') === inPlan));
        });
        syncGroupTabAvailability();
    }

    function startPlanChat(c, agent) {
        return startDiscussConversation(agent).then(function() {
            chat.lastOn = {agent: agent, number: c.number};
            chatSync();
            // The plan file goes along as an @-mention, so the agent knows the
            // plan and can update it ("tighten the description").
            // Its linked scenes go too (up to six; chapters and the whole
            // book are named in the plan file itself).
            var input = document.getElementById('discussInput');
            if (typeof mentionInDiscuss !== 'function' || !input) return;
            // A mention names a file from the book folder, and a scene's path
            // is from the manuscript, which can sit in a folder of its own.
            [c.path].concat((c.scenes || []).filter(function(entry) {
                return entry !== BOOK && !isChapter(entry) && bookScenes().indexOf(entry) !== -1;
            }).slice(0, 6).map(function(entry) {
                return (typeof _bookBasePath === 'function' && _bookBasePath(entry)) || entry;
            })).forEach(function(path) {
                if (input.value.indexOf('@' + path) < 0) mentionInDiscuss(path);
            });
        });
    }

    function setGroupChatScope(c, scope) {
        var id = groupThread();
        var inPlan = planHasThread(c, 'group', id);
        if (scope === 'plan') {
            if (inPlan) {
                focusChatInput(document.getElementById('groupInput'));
                return Promise.resolve();
            }
            var linkedGroup = c.threads.slice().reverse().find(function(thread) { return thread.agent === 'group'; });
            if (!linkedGroup) return null;
            chat.global.group = id;
            return openPlanThread('group', linkedGroup.thread_id);
        }
        if (!inPlan) return Promise.resolve();
        if (groupSwitchBlocked(_groupActiveSession)) return Promise.reject(new Error('Wait for the current Group conversation to finish.'));
        return _loadGroupHistoryList().then(function(rows) {
            var moved = threadIndex.group || {};
            var globalRows = rows.filter(function(row) { return !moved[row.id]; });
            var back = globalRows.find(function(row) { return row.id === chat.global.group; }) || globalRows[0];
            if (back) return openPlanThread('group', back.id);
            resetGroupSession({keepDraft: true});
        });
    }

    // Plan: the plan's latest conversation with this agent, or a new one.
    // Global: the conversation that was open before, or a new one.
    function setChatScope(scope) {
        var c = chatPlan();
        if (!c) return Promise.resolve();
        var agent = chatAgent();
        var group = groupChatOnPlanIsOpen() || groupTabIsOpen();
        var groupWork = group && setGroupChatScope(c, scope);
        if (groupWork) return groupWork.then(chatSync, fail);
        var work;
        if (scope === 'plan') {
            if (!group && chatInPlan(c) && !document.getElementById('discussPanel').hidden) {
                focusChatInput(document.getElementById('discussInput'));
                return Promise.resolve();
            }
            work = whenDiscussReady(agent).then(function() {
                if (chatInPlan(c)) return;
                chat.global[agent] = chatThread();
                // Newest first; a conversation the agent no longer has is
                // skipped, and with none left the plan gets a new one.
                var mine = c.threads.filter(function(t) { return t.agent === agent; }).reverse();
                return (function next(i) {
                    if (i >= mine.length) return startPlanChat(c, agent);
                    return openPlanThread(agent, mine[i].thread_id).catch(function(error) {
                        if (/not found/i.test(error.message || '')) return next(i + 1);
                        throw error;
                    });
                })(0);
            });
        } else {
            if (!chatInPlan(c)) return Promise.resolve();
            var back = chat.global[agent];
            chat.lastOn = null;
            work = back && !planHasThread(c, agent, back) ? openPlanThread(agent, back) : startDiscussConversation(agent);
        }
        return work.then(chatSync, function(error) { chatSync(); fail(error); });
    }

    function historyFilter(agent, id) {
        var c = chatPlan();
        var inPlan = c && (agent ? planHasThread(c, agent, id) : chatInPlan(c));
        agent = agent || chatAgent();
        if (inPlan) {
            return {
                test: function(row) { return planHasThread(c, agent, row.thread_id); },
                empty: 'No ' + capitalize(agent) + ' conversations in ' + c.number + ' yet.',
            };
        }
        // Global: a conversation moved into a plan is listed there instead
        // (the one on screen stays, so the list never loses its place).
        var moved = threadIndex[agent] || {};
        if (!Object.keys(moved).length) return null;
        return {
            test: function(row) { return row.current || !moved[row.thread_id]; },
            empty: 'Every ' + capitalize(agent) + ' conversation is in a plan. Open one from its plan page.',
        };
    }

    var pageView = makePlanView({
        get current() { return current; },
        set current(c) { current = c; },
        get ui() { return ui; },
        set ui(v) { ui = v; },
        get root() { return root; },
        draw: function() { draw(); },
        set: function(c) { current = c; planChanged(c, 'page'); },
        back: function() { backToList(); },
        id: function(name) { return name; },
        compact: false,
    });

    // A plan deleted from either view: the page goes back to the dashboard,
    // and a pinned copy is unpinned.
    function planDeleted(number) {
        plans = plans.filter(function(c) { return c.number !== number; });
        if (pinnedPlanNumber() === number) setPlanPinned('');
        if (current && current.number === number) {
            current = null;
            if (view === 'plan') showPlansDashboard();
        }
        refreshPlanRelationships();
    }

    function planLink(number, children, props) {
        // A real link, so ⌘-click or middle-click opens the plan in a new tab.
        return el('a', Object.assign({href: '#/plan/' + encodeURIComponent(number), onclick: function(event) {
            if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey || event.button) return;
            event.preventDefault(); openPlan(number);
        }}, props), children);
    }

    function planNumberLink(number) {
        return planLink(number, [number], {className: 'plan-number plan-number-link', 'aria-label': 'Open ' + number});
    }

    // ── Keeping every view of a plan current ────────────────────────
    // A change from anywhere (Copy to plan, a moved chat, an agent editing the
    // file) redraws the open plan page and the pinned plan, unless you are
    // typing in them.
    // `from` is the view that made the change and has drawn it already.
    var localWrites = 0;   // bumped by every change made here
    function refreshPlanRelationships() {
        if (view === 'plan' && currentTab === 'plan' && current && root === pageRoot) pageView.drawRelationships();
    }

    function planChanged(c, from) {
        if (from) localWrites++;
        if (c && c.number && typeof discussInvalidatePlanComments === 'function') discussInvalidatePlanComments(c.number);
        // The dashboard row, as /api/plans lists it.
        var comments = c.comments || [];
        var last = comments[comments.length - 1];
        var row = Object.assign({}, c, {
            comment_count: comments.length,
            search_text: [c.number, c.title, c.description || '', c.resolution || ''].concat(c.scenes || [],
                comments.map(function(m) { return m.body; })).join('\n'),
            latest_comment: last ? {n: last.n, author: last.author || '', agent: last.agent || '', created: last.created || ''} : null,
        });
        delete row.comments;
        var index = plans.findIndex(function(item) { return item.number === c.number; });
        if (index === -1) plans.push(row);
        else plans[index] = row;
        // The echo of a change made here (the file watcher reports our own
        // writes too) is already on screen: keep focus where it is.
        if (from !== 'page' && current && current.number === c.number && current.hash !== c.hash) {
            current = c;
            if (view === 'plan' && pageRoot) {
                if (busyEditing(pageRoot, ui)) {
                    pageView.setPendingRedraw(true);
                } else {
                    pageView.setPendingRedraw(false);
                    draw();
                }
            }
        }
        if (from !== 'pin' && pinned.number === c.number && !(pinned.plan && pinned.plan.hash === c.hash)) {
            pinned.plan = c; pinned.at = Date.now();
            if (pinBusy()) {
                pinView.setPendingRedraw(true);
            } else {
                pinView.setPendingRedraw(false);
                drawPin();
            }
        }
        refreshPlanRelationships();
        indexThreads();
        if (groupTabIsOpen()) chatSync();
        if (typeof _scenePlans !== 'undefined' && _scenePlans) {
            _scenePlans.list = null;
            if (typeof scenePlansSync === 'function') scenePlansSync();
        }
        if (view === 'list' && listRoot && listRoot.isConnected) {
            // Never rip an open row dropdown out from under the pointer on a background update.
            if (activeRowMenu && from !== 'list') pendingRowsRedraw = true;
            else drawRows();
        }
    }

    function plansSignature() {
        return plans.map(function(p) { return p.number + ':' + p.hash; }).sort().join('|') + '#' + errors.length;
    }

    function pinBusy() {
        return busyEditing(pinned.host, pinned.ui) || (pinned.host && pinned.host.contains(document.activeElement) &&
            document.activeElement.matches('input, textarea, select'));
    }

    // Files that appeared since the page loaded: a link to one was drawn as
    // plain text, so draw again what mentions it.
    function filesAdded(added) {
        var names = added.map(function(path) { return path.split('/').pop(); });
        function mentions(c) {
            var text = [c.description, c.resolution].concat((c.comments || []).map(function(m) { return m.body; })).join('\n');
            return names.some(function(name) { return text.indexOf(name) !== -1 || text.indexOf(encodeURI(name)) !== -1; });
        }
        if (view === 'plan' && currentTab === 'plan' && current && pageRoot && pageSource.view !== 'markdown' && mentions(current)) {
            if (busyEditing(pageRoot, ui)) pageView.setPendingRedraw(true, true);
            else draw();
        }
        if (pinned.host && pinned.plan && mentions(pinned.plan)) {
            if (pinBusy()) pinView.setPendingRedraw(true, true);
            else drawPin();
        }
        if (view === 'list' && currentTab === 'plans' && plans.some(mentions)) {
            if (activeRowMenu) pendingRowsRedraw = true;
            else drawRows();
        }
    }

    function filesChanged(paths) {
        var all = !Array.isArray(paths);
        var wanted = {};
        var plansFolderChanged = false;
        (paths || []).forEach(function(path) {
            var match = /(?:^|\/)plans\/(PL-\d+)\.md$/.exec(String(path));
            if (match) wanted[match[1]] = true;
            if (path === 'plans') plansFolderChanged = true;
        });
        [current && current.number, pinned.number].forEach(function(number) {
            if (!number || (!all && !wanted[number])) return;
            // A read that raced a change made here may be older than it: drop it.
            var before = localWrites;
            api('/api/plans?number=' + encodeURIComponent(number)).then(function(data) {
                if (localWrites === before) planChanged(data.plan);
            }, function(error) {
                // Deleted in another window: leave it everywhere here too.
                if (localWrites !== before || !/not found/i.test(error.message || '')) return;
                planDeleted(number);
                sidebarShowToast(number + ' was deleted');
            });
        });
        // Related files can change the dashboard and the open plan's links.
        // A file moved out and back between polls may only change the folder.
        if ((all || plansFolderChanged || Object.keys(wanted).length) && (currentTab === 'plans' || currentTab === 'plan')) {
            loadList().then(function() {
                if (view === 'plan') { refreshPlanRelationships(); return; }
                if (view !== 'list' || currentTab !== 'plans' || plansSignature() === dashboardSignature) return;
                if (activeRowMenu) pendingRowsRedraw = true;
                else draw();
            }, function() {});
        }
    }

    // ── Pinned beside a scene ───────────────────────────────────────
    // Pin keeps a plan in the dock's side column while you work on a scene:
    // its description, latest comments and a comment box.
    var pinned = {host: null, number: '', plan: null, at: 0, error: ''};

    pinned.ui = {editing: null, linking: false};
    var pinView = makePlanView({
        get current() { return pinned.plan; },
        set current(c) { pinned.plan = c; },
        get ui() { return pinned.ui; },
        set ui(v) { pinned.ui = v; },
        get root() { return pinned.host && pinned.host.querySelector(':scope > .plan-pin') || pinned.host; },
        draw: function() { drawPin(); },
        set: function(c) { pinned.plan = c; pinned.at = Date.now(); planChanged(c, 'pin'); },
        back: function() { openPlan(pinned.number); },
        id: function(name) { return 'pin-' + name; },
        compact: true,
    });

    // The pinned copy's way out: the same pill as the page's Pin button.
    function unpinButton(number) {
        return pill('Unpin', function() { setPlanPinned(''); }, false, {
            className: 'plan-pill-btn plan-file-btn plan-pin-btn plan-pin-close', 'aria-pressed': 'true',
            'aria-label': 'Unpin ' + number, title: 'Take this plan out of the side column',
        });
    }

    function pinButton(c) {
        var on = pinnedPlanNumber() === c.number;
        return pill(on ? 'Unpin' : 'Pin', function() { setPlanPinned(on ? '' : c.number); draw(); }, false, {
            className: 'plan-pill-btn plan-file-btn plan-pin-btn', 'aria-pressed': String(on),
            title: on ? 'Take this plan out of the side column' : 'Keep this plan beside the chat while you work on a scene',
        });
    }

    // The plan page's Pin button follows the pin however it changes (the
    // pinned copy's ×, closing the side panel), without redrawing the page.
    function syncPinButtons() {
        if (!current || !pageRoot) return;
        Array.prototype.forEach.call(pageRoot.querySelectorAll('.plan-pin-btn:not(.plan-pin-close)'), function(button) {
            var focused = document.activeElement === button;
            var next = pinButton(current);
            button.replaceWith(next);
            if (focused) next.focus();
        });
    }

    function pin(host, number) {
        pinned.host = host;
        if (!number) { host.replaceChildren(); pinned.number = ''; pinned.plan = null; return; }
        var typing = busyEditing(host, pinned.ui) || host.contains(document.activeElement);
        var fresh = pinned.number === number && (pinned.plan || pinned.error) && Date.now() - pinned.at < 30000;
        if (pinned.number === number && host.firstChild && (fresh || typing)) return;
        if (pinned.number !== number) { pinned.plan = null; pinned.error = ''; pinned.ui = {editing: null, linking: false}; }
        pinned.number = number;
        pinned.at = Date.now();
        if (!pinned.plan) put(host, [el('div', {className: 'analysis-skeleton', 'aria-hidden': 'true'})]);
        var before = localWrites;
        api('/api/plans?number=' + encodeURIComponent(number)).then(function(data) {
            if (pinned.number !== number || (pinned.plan && localWrites !== before)) return;
            pinned.plan = data.plan; pinned.error = '';
            drawPin();
            chatSync();
        }, function(error) {
            if (pinned.number !== number) return;
            pinned.plan = null; pinned.error = error.message;
            drawPin();
        });
    }

    function drawPin() {
        var host = pinned.host, c = pinned.plan;
        if (!host) return;
        if (!c) {
            put(host, [el('section', {className: 'plan-pin', 'aria-label': 'Pinned plan'}, [
                el('header', {className: 'plan-pin-head'}, [el('span', {className: 'plan-number', text: pinned.number}), el('span', {className: 'plan-pin-spacer'}),
                    unpinButton(pinned.number)]),
                el('p', {className: 'plan-help', text: pinned.error || 'Plan not found'}),
            ])]);
            return;
        }
        // The whole plan, as on its page, in a scrolling column.
        var section = host.querySelector(':scope > .plan-pin.is-full');
        var scroll = section ? section.scrollTop : 0;
        if (!section) {
            section = el('section', {className: 'plan-pin is-full', tabindex: '0'});
            put(host, [section]);
        }
        section.setAttribute('aria-label', 'Pinned plan ' + c.number);
        pinView.drawPlan();
        section.scrollTop = scroll;
    }

    // ── Copy to plan (from an agent reply) ───────────────────────────
    var keepBox = null;

    function closeKeep(restoreFocus) {
        if (!keepBox) return;
        var opener = keepBox.opener;
        keepBox.remove();
        document.removeEventListener('mousedown', keepBox.outside, true);
        keepBox = null;
        if (restoreFocus && opener && opener.isConnected) opener.focus();
    }

    function replyTitle(text) {
        var line = String(text || '').split('\n').map(function(l) { return l.replace(/^[#>*\-\s]+|[*_`]/g, '').trim(); })
            .filter(Boolean)[0] || 'Agent suggestion';
        return line.length > 80 ? line.slice(0, 79).replace(/\s+\S*$/, '') + '…' : line;
    }

    // An anchored plan picker, with open plans and creation as the defaults.
    function pickPlan(opener, opts) {
        if (keepBox && keepBox.opener === opener) { closeKeep(true); return; }
        closeKeep(false);
        var searchLabel = opts.searchLabel || 'Find an open plan';
        var input = el('input', {type: 'search', className: 'plan-field', placeholder: searchLabel, 'aria-label': searchLabel});
        var list = el('div', {className: 'plan-picker-list', role: 'listbox', 'aria-label': opts.candidates ? 'Eligible plans' : 'Open plans'});
        var box = el('div', {className: 'plan-picker plan-keep', role: 'dialog', 'aria-label': opts.label}, [
            el('div', {className: 'plan-picker-title', text: opts.title}), input, list]);
        var available = [];
        function lock(on) { box.querySelectorAll('button, input').forEach(function(node) { node.disabled = on; }); }
        function choose(plan) {
            lock(true);
            opts.pick(plan.number, plan).then(function() {
                if (keepBox !== box) return;
                var focus = opts.focusAfterPick && opts.focusAfterPick();
                closeKeep(!focus);
                if (focus) focus.focus({preventScroll: true});
            }, function(error) {
                lock(false);
                if (!opts.candidates) { fail(error); return; }
                sidebarShowToast(error.message, true);
                if (keepBox === box) reload();
            });
        }
        function fresh() {
            lock(true);
            api('/api/plans/create', {title: input.value.trim() || opts.newTitle}).then(function(data) {
                choose(data.plan);
            }, function(error) { lock(false); fail(error); });
        }
        function fill() {
            var q = input.value.toLowerCase();
            var shown = available.filter(function(c) { return !q || (c.number + ' ' + c.title).toLowerCase().indexOf(q) !== -1; }).slice(0, 30);
            var items = shown.map(function(c) {
                var here = opts.current && opts.current(c);
                return el('button', {type: 'button', role: 'option', className: 'plan-picker-item', disabled: here,
                                     'aria-selected': here ? 'true' : 'false', onclick: function() { choose(c); }},
                          [el('span', {className: 'plan-picker-label', text: c.title}),
                           el('span', {className: 'plan-number', text: here ? c.number + ' · here' : c.number})]);
            });
            if (opts.newLabel) {
                items.push(el('button', {type: 'button', role: 'option', className: 'plan-picker-item plan-picker-new', onclick: fresh},
                              [el('span', {className: 'plan-picker-label', text: q ? 'New plan: ' + input.value.trim() : opts.newLabel})]));
            } else if (!items.length) {
                items.push(el('p', {className: 'plan-help', role: 'status', text: q ? 'No eligible plans match.' : 'No eligible plans.'}));
            }
            put(list, items);
        }
        function reload() {
            loadList().then(function() {
                if (keepBox !== box) return;
                available = sorted(opts.candidates ? opts.candidates() : plans.filter(function(c) { return c.status === 'open'; }));
                fill();
            }, function(error) {
                if (keepBox !== box) return;
                put(list, [el('p', {className: 'plan-help', role: 'status', text: error.message})]);
            });
        }
        input.addEventListener('input', fill);
        box.addEventListener('keydown', function(event) {
            if (event.key === 'Escape') { event.preventDefault(); event.stopPropagation(); closeKeep(true); }
            else if (event.key === 'Enter' && event.target === input) {
                event.preventDefault();
                var first = list.querySelector('.plan-picker-item:not(:disabled)');
                if (first) first.click();
            } else if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
                var items = Array.prototype.slice.call(box.querySelectorAll('.plan-picker-item:not(:disabled)'));
                var at = items.indexOf(document.activeElement);
                var next = items[event.key === 'ArrowDown' ? Math.min(at + 1, items.length - 1) : at - 1];
                event.preventDefault();
                (next || input).focus();
            }
        });
        box.opener = opener;
        box.outside = function(event) { if (!box.contains(event.target) && !opener.contains(event.target)) closeKeep(false); };
        document.body.appendChild(box);
        var rect = opener.getBoundingClientRect();
        box.style.position = 'fixed';
        // As in 02-info-tooltips.js: CSS zoom scales fixed coordinates too,
        // so place the box in screen pixels and divide by its scale.
        var scale = box.getBoundingClientRect().width / parseFloat(getComputedStyle(box).width) || 1;
        var size = box.getBoundingClientRect();
        var boxWidth = size.width || 300 * scale, boxHeight = Math.max(size.height, 320 * scale);
        box.style.top = Math.max(8, Math.min(rect.bottom + 4, window.innerHeight - boxHeight)) / scale + 'px';
        box.style.left = Math.max(8, Math.min(rect.right - boxWidth, window.innerWidth - boxWidth - 8)) / scale + 'px';
        keepBox = box;
        document.addEventListener('mousedown', box.outside, true);
        put(list, [el('div', {className: 'reentry-skeleton plan-picker-skeleton', 'aria-hidden': 'true'},
                       [el('span', {className: 'is-title'}), el('span'), el('span', {className: 'is-short'})]),
                   el('span', {className: 'sr-only', role: 'status', text: 'Loading plans'})]);
        input.focus();
        reload();
    }

    function keep(opener, reply) {
        pickPlan(opener, {
            title: 'Copy to plan', label: 'Copy reply to a plan',
            newLabel: 'New plan from this reply', newTitle: replyTitle(reply.text),
            pick: function(number) {
                return api('/api/plans/comment', Object.assign({number: number}, reply)).then(function(data) {
                    planChanged(data.plan, 'here');
                    sidebarShowToast('Added comment to ' + number + ' · ' + data.plan.title);
                });
            },
        });
    }

    // ── Move a conversation into a plan ─────────────────────────────
    // From History: the conversation leaves the global list and joins the
    // plan (and leaves any plan it was in). Unlinking it on the plan page
    // brings it back to the global list.
    var threadIndex = {};   // agent -> {thread_id: plan number}

    function indexThreads() {
        threadIndex = {};
        plans.forEach(function(c) {
            (c.threads || []).forEach(function(t) {
                (threadIndex[t.agent] = threadIndex[t.agent] || {})[t.thread_id] = c.number;
            });
        });
    }

    function loadThreadIndex() { return loadList().then(indexThreads); }

    function saveThreads(number, change) {
        return api('/api/plans?number=' + encodeURIComponent(number)).then(function(data) {
            var c = data.plan;
            return api('/api/plans/save', {number: c.number, hash: c.hash, threads: change(c.threads)});
        }).then(function(data) {
            planChanged(data.plan, 'here');
            return data.plan;
        });
    }

    function moveChat(opener, conversation) {
        var agent = conversation.agent, id = conversation.thread_id;
        var same = function(t) { return t.agent === agent && t.thread_id === id; };
        pickPlan(opener, {
            title: 'Move to plan', label: 'Move conversation to a plan',
            newLabel: 'New plan from this conversation', newTitle: conversation.title || 'Conversation',
            focusAfterPick: agent === 'group' ? function() { return document.getElementById('groupHistoryBtn'); } : null,
            current: function(c) { return (c.threads || []).some(same); },
            pick: function(number) {
                var others = plans.filter(function(c) { return c.number !== number && (c.threads || []).some(same); });
                return Promise.all(others.map(function(c) {
                    return saveThreads(c.number, function(threads) { return threads.filter(function(t) { return !same(t); }); });
                })).then(function() {
                    return saveThreads(number, function(threads) {
                        return threads.some(same) ? threads : threads.concat([{agent: agent, thread_id: id, title: conversation.title || 'Conversation'}]);
                    });
                }).then(function(c) {
                    sidebarShowToast('Moved to ' + c.number + ' · ' + c.title + '. Find it in the plan’s chats.');
                    return loadThreadIndex();
                }).then(function() {
                    chatSync();
                    if (agent === 'group') refreshGroupHistoryMenu();
                    if (typeof loadDiscussHistory === 'function' && typeof discussHistoryMenuOpen === 'function' && discussHistoryMenuOpen()) loadDiscussHistory();
                });
            },
        });
    }


    // ── Quick plan (the pop-up) ──────────────────────────────────────
    // One small anchored pop-up to catch a thought without leaving what you
    // are doing: start a plan (an idea by default) or add the text to an
    // existing plan as a comment. Opened by ⌘⇧P, "New plan for this scene",
    // Add Plan… on selected text, and the phone's menus. What you type
    // survives closing it, until it is saved.
    var quickBox = null;
    var quickDraft = null;

    function freshQuickDraft() {
        return {mode: 'new', type: 'idea', priority: 'P1', text: '', q: '', picked: '', scenes: [], quote: ''};
    }

    function closeQuick(restoreFocus) {
        if (!quickBox) return;
        var box = quickBox;
        quickBox = null;
        document.removeEventListener('mousedown', box.outside, true);
        box.remove();
        if (restoreFocus && box.opener && box.opener.isConnected) box.opener.focus({preventScroll: true});
    }

    // Every word must appear, as on the Plans dashboard.
    function planMatches(c, q) {
        if (!q) return true;
        var haystack = (c.search_text || (c.number + ' ' + c.title)).toLowerCase();
        return q.toLowerCase().split(/\s+/).filter(Boolean).every(function(word) { return haystack.indexOf(word) !== -1; });
    }

    // The first line is the title; a quoted passage above it is not.
    function splitIdea(text) {
        var lines = String(text || '').replace(/\r/g, '').split('\n');
        var at = lines.findIndex(function(line) { return line.trim() && !/^\s*>/.test(line); });
        if (at === -1) {
            var quoted = lines.map(function(line) { return line.replace(/^\s*>\s?/, ''); }).join(' ').replace(/\s+/g, ' ').trim();
            return {title: quoted.length > 80 ? quoted.slice(0, 79).replace(/\s+\S*$/, '') + '\u2026' : quoted, description: String(text || '').trim()};
        }
        var title = lines[at].replace(/^[#*\-\s]+/, '').trim();
        var rest = lines.slice(0, at).concat(lines.slice(at + 1)).join('\n').trim();
        return {title: title, description: rest};
    }

    function sceneNote(scenes) {
        var scene = (scenes || []).filter(function(p) { return p !== BOOK && !isChapter(p); })[0];
        return scene ? '\n\nFrom ' + sceneTitle(scene) + ' (`' + scene + '`)' : '';
    }

    function quick(opts) {
        opts = opts || {};
        var opener = opts.anchor || document.activeElement;
        if (quickBox) closeQuick(false);
        if (typeof closeKeep === 'function') closeKeep(false);
        var d = quickDraft || freshQuickDraft();
        // A new place to start from replaces the scene and quote, never the typing.
        if (opts.scenes) d.scenes = opts.scenes.slice();
        if (opts.quote) {
            var quote = String(opts.quote).trim().split('\n').map(function(line) { return '> ' + line; }).join('\n');
            if (d.text.indexOf(quote) === -1) d.text = quote + '\n\n' + d.text.replace(/^\s+/, '');
        }
        if (opts.mode) d.mode = opts.mode;
        quickDraft = d;

        var status = el('span', {className: 'plan-help plan-quick-status', role: 'status', 'aria-live': 'polite'});
        var text = autoGrow(el('textarea', {className: 'plan-field plan-quick-text', rows: '3', name: 'text'}), 220);
        text.value = d.text;
        text.addEventListener('input', function() { d.text = text.value; });
        var search = el('input', {type: 'search', className: 'plan-field plan-quick-search', name: 'q', value: d.q || null,
                                  placeholder: 'Search by number, title or notes…', 'aria-label': 'Search plans', autocomplete: 'off'});
        var results = el('div', {className: 'plan-picker-list plan-quick-results', role: 'listbox', 'aria-label': 'Plans'});
        var priority = el('select', {name: 'priority', 'aria-label': 'Priority'}, ['P0', 'P1', 'P2'].map(function(p) {
            return el('option', {value: p, text: p + ' · ' + PRIORITY[p], selected: p === d.priority});
        }));
        priority.addEventListener('change', function() { d.priority = priority.value; });
        var priorityField = el('label', {className: 'plan-inline-select plan-quick-priority'}, [el('span', {text: 'Priority'}), priority]);
        var submit = el('button', {type: 'submit', className: 'plan-primary-pill'});
        var more = textButton('More details', function() {
            var parts = splitIdea(d.text);
            closeQuick(false);
            prepareNew({scenes: d.scenes, draft: {title: parts.title, description: parts.description, type: d.type, priority: d.priority}});
            quickDraft = null;
            if (location.hash === '#/tab/plans') showTab('plans'); else location.hash = '#/tab/plans';
        }, {className: 'plan-text-button plan-quick-more'});

        function seg(label, items, value, onpick) {
            return el('div', {className: 'scene-view-switch plan-quick-switch', role: 'group', 'aria-label': label}, items.map(function(pair) {
                return el('button', {type: 'button', className: 'scene-view-btn' + (pair[0] === 'idea' ? ' is-idea' : ''),
                                     'aria-pressed': String(pair[0] === value), text: pair[1],
                                     onclick: function() { onpick(pair[0]); }});
            }));
        }

        var body = el('div', {className: 'plan-quick-body'});
        var chips = el('div', {className: 'plan-quick-scope'});
        function drawChips() {
            put(chips, (d.scenes || []).map(function(path) {
                return el('span', {className: 'plan-chip'}, [
                    el('span', {className: 'plan-chip-link', title: scopeDetail(path), text: scopeLabel(path)}),
                    el('button', {type: 'button', className: 'plan-chip-remove', 'aria-label': 'Unlink ' + scopeLabel(path), text: '×', onclick: function() {
                        d.scenes = d.scenes.filter(function(p) { return p !== path; });
                        drawChips();
                        text.focus();
                    }}),
                ]);
            }));
            chips.hidden = !(d.scenes || []).length;
        }

        function fillResults() {
            var q = search.value.trim();
            d.q = search.value;
            // Before you type: open plans first, most recently updated.
            var shown = plans.filter(function(c) { return planMatches(c, q); }).sort(function(a, b) {
                return ((a.status === 'open' ? 0 : 1) - (b.status === 'open' ? 0 : 1)) || String(b.updated).localeCompare(String(a.updated));
            }).slice(0, 30);
            if (d.picked && !shown.some(function(c) { return c.number === d.picked; })) d.picked = '';
            if (!d.picked && shown.length) d.picked = shown[0].number;
            put(results, shown.length ? shown.map(function(c) {
                var kind = planType(c);
                var picked = c.number === d.picked;
                return el('button', {type: 'button', role: 'option', className: 'plan-picker-item plan-quick-item' + (picked ? ' is-picked' : ''),
                                     'aria-selected': String(picked), dataset: {number: c.number},
                                     onclick: function() { d.picked = c.number; fillResults(); text.focus(); }}, [
                    el('span', {className: 'plan-picker-label', text: c.title}),
                    el('span', {className: 'plan-picker-meta', text: c.number + ' · ' + TYPE_LABEL[kind] + ' · ' + c.priority + (c.status === 'open' ? '' : ' · Closed')}),
                ]);
            }) : [el('p', {className: 'plan-help plan-quick-empty', text: plans.length ? 'No plans match.' : 'No plans yet. Switch to New plan to start one.'})]);
            submit.disabled = !d.picked;
        }

        function drawBody() {
            var adding = d.mode === 'add';
            box.setAttribute('aria-label', adding ? 'Add to a plan' : 'New plan');
            text.placeholder = adding ? 'Write a comment for this plan' : (d.type === 'idea' ? 'Write the idea. The first line is its title.' : 'What do you want to change? The first line is its title.');
            text.setAttribute('aria-label', adding ? 'Comment' : 'Plan text');
            submit.textContent = adding ? 'Add comment' : (d.type === 'idea' ? 'Save idea' : 'Create plan');
            submit.disabled = false;
            priorityField.hidden = adding;
            more.hidden = adding;
            put(body, adding ? [search, results] : [
                el('div', {className: 'plan-quick-row'}, [
                    seg('Type', TYPES, d.type, function(next) { d.type = next; drawBody(); text.focus(); }),
                    priorityField,
                ]),
            ]);
            if (adding) {
                put(results, [el('div', {className: 'reentry-skeleton plan-picker-skeleton', 'aria-hidden': 'true'},
                                 [el('span', {className: 'is-title'}), el('span'), el('span', {className: 'is-short'})]),
                              el('span', {className: 'sr-only', role: 'status', text: 'Loading plans'})]);
                submit.disabled = true;
                loadList().then(function() { if (quickBox === box && d.mode === 'add') fillResults(); }, fail);
            }
            modes.querySelectorAll('button').forEach(function(b) { b.setAttribute('aria-pressed', String(b.dataset.mode === d.mode)); });
        }

        var modes = el('div', {className: 'scene-view-switch plan-quick-modes', role: 'group', 'aria-label': 'Save as'},
            [['new', 'New plan'], ['add', 'Add to a plan']].map(function(pair) {
                return el('button', {type: 'button', className: 'scene-view-btn', dataset: {mode: pair[0]}, text: pair[1],
                                     onclick: function() {
                                         d.mode = pair[0];
                                         drawBody();
                                         (d.mode === 'add' ? search : text).focus();
                                     }});
            }));

        var form = el('form', {className: 'plan-quick-form'}, [
            modes, body, text, chips,
            el('div', {className: 'plan-quick-foot'}, [status, more, submit]),
        ]);
        var box = el('div', {className: 'plan-picker plan-quick', role: 'dialog'}, [form]);

        var timer;
        search.addEventListener('input', function() {
            clearTimeout(timer);
            timer = setTimeout(fillResults, 120);
        });
        search.addEventListener('keydown', function(event) {
            if (event.key === 'Enter') { event.preventDefault(); if (d.picked) text.focus(); }
            else if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
                event.preventDefault();
                var items = Array.prototype.map.call(results.querySelectorAll('.plan-quick-item'), function(b) { return b.dataset.number; });
                var at = items.indexOf(d.picked);
                var next = items[event.key === 'ArrowDown' ? Math.min(at + 1, items.length - 1) : Math.max(at - 1, 0)];
                if (next) {
                    d.picked = next;
                    fillResults();
                    var row = results.querySelector('.is-picked');
                    if (row) row.scrollIntoView({block: 'nearest'});
                }
            } else if (event.key === 'Escape' && search.value) {
                event.preventDefault(); event.stopPropagation();
                search.value = ''; fillResults();
            }
        });
        box.addEventListener('keydown', function(event) {
            if ((event.metaKey || event.ctrlKey) && event.key === 'Enter') {
                event.preventDefault();
                if (!form.dataset.submitting) form.requestSubmit();
            } else if (event.key === 'Escape') {
                event.preventDefault();
                event.stopPropagation();
                closeQuick(true);
            }
        });
        form.addEventListener('submit', function(event) {
            event.preventDefault();
            if (form.dataset.submitting) return;
            var value = text.value.trim();
            if (!value) { status.textContent = d.mode === 'add' ? 'Write a comment first.' : 'Write the idea first.'; text.focus(); return; }
            var request;
            if (d.mode === 'add') {
                if (!d.picked) { status.textContent = 'Choose a plan.'; search.focus(); return; }
                var number = d.picked;
                request = api('/api/plans/comment', {number: number, text: value + sceneNote(d.scenes)}).then(function(data) {
                    planChanged(data.plan, 'here');
                    return {plan: data.plan, message: 'Added a comment to ' + data.plan.number + ' · ' + data.plan.title};
                });
            } else {
                var parts = splitIdea(value);
                if (!parts.title) { status.textContent = 'Give it a title on the first line.'; text.focus(); return; }
                var fields = {title: parts.title, description: parts.description, type: d.type, scenes: d.scenes};
                fields.priority = d.priority;
                request = api('/api/plans/create', fields).then(function(data) {
                    addPlan(data.plan);
                    return {plan: data.plan, message: 'Saved ' + data.plan.number + (d.type === 'idea' ? ' as an idea' : '') + ' · ' + data.plan.title};
                });
            }
            submitting(form, true);
            status.textContent = 'Saving…';
            request.then(function(done) {
                quickDraft = null;
                closeQuick(true);
                sidebarShowToast(done.message);
            }, function(error) {
                submitting(form, false);
                status.textContent = error.message;
            });
        });

        box.opener = opener;
        box.outside = function(event) {
            if (!box.contains(event.target) && !(opener && opener.contains && opener.contains(event.target))) closeQuick(false);
        };
        document.body.appendChild(box);
        quickBox = box;
        drawChips();
        drawBody();
        placeQuick(box, opts.anchor);
        setTimeout(function() { document.addEventListener('mousedown', box.outside, true); });
        var focusOn = d.mode === 'add' ? search : text;
        focusOn.focus();
        if (focusOn === text) text.setSelectionRange(text.value.length, text.value.length);
    }

    // Under its opener when it has one on screen; otherwise near the top,
    // in the middle. Fixed, in screen pixels divided by CSS zoom, as pickPlan.
    function placeQuick(box, anchor) {
        box.style.position = 'fixed';
        var scale = box.getBoundingClientRect().width / parseFloat(getComputedStyle(box).width) || 1;
        var size = box.getBoundingClientRect();
        var w = size.width, h = Math.max(size.height, 360 * scale);
        var rect = anchor && anchor.isConnected ? anchor.getBoundingClientRect() : null;
        var top, left;
        if (rect && rect.width) {
            top = Math.max(8, Math.min(rect.bottom + 4, window.innerHeight - h - 8));
            left = Math.max(8, Math.min(rect.left, window.innerWidth - w - 8));
        } else {
            top = Math.max(8, Math.min(window.innerHeight * 0.12, window.innerHeight - h - 8));
            left = Math.max(8, (window.innerWidth - w) / 2);
        }
        box.style.top = top / scale + 'px';
        box.style.left = left / scale + 'px';
    }

    // ── Entry points ─────────────────────────────────────────────────
    function draw() {
        root = view === 'plan' ? pageRoot : listRoot;
        if (!root) return;
        // New plan, like a plan, is a page of its own: the section tabs,
        // Read and Export step aside (see app.css).
        if (view === 'new') document.documentElement.dataset.planPage = '';
        else if (view === 'list') delete document.documentElement.dataset.planPage;
        root.dataset.view = view;
        if (view === 'plan' && current) pageView.drawPlan();
        else if (view === 'new') drawNew();
        else drawList();
    }

    // Unsaved typing in a view survives leaving it and coming back.
    // Leaving the page (or Restart) asks first while a plan edit is unsaved:
    // a written comment, or a description or comment changed in its editor.
    window.addEventListener('beforeunload', function(event) {
        var unsaved = Array.prototype.some.call(document.querySelectorAll(
            '.plan-comment-composer textarea, .plan-comment-edit-form textarea, form[id$="planNotes"] textarea'), function(t) {
            return t.isConnected && t.value.trim() && t.value !== (t.dataset.saved || '');
        });
        if (unsaved) { event.preventDefault(); event.returnValue = ''; }
    });

    function busyEditing(node, state) {
        return !!node && (!!(state || ui).editing ||
            Array.prototype.some.call(node.querySelectorAll('input[name="title"], textarea'), function(t) {
                return t.value.trim() && t.value !== t.defaultValue;
            }));
    }

    window.proseviewPlans = {
        keep: keep,
        quick: quick,
        prepareNew: prepareNew,
        chatSync: chatSync,
        setChatScope: setChatScope,
        historyFilter: historyFilter,
        historyReady: loadThreadIndex,
        filesChanged: filesChanged,
        filesAdded: filesAdded,
        showComment: showComment,
        moveChat: moveChat,
        pin: pin,
        // The Plans tab: the dashboard, or a New plan form still being written.
        render: function(target) {
            listRoot = target;
            if (view === 'new') {
                if (newDraft.force || !listRoot.querySelector('#planCreate')) go('new');
                return;
            }
            loadList().then(function() {
                if (currentTab === 'plans' && view !== 'new') go('list');
            }, function(error) {
                if (currentTab !== 'plans' || view === 'new') return;
                put(listRoot, [el('div', {className: 'plan-help', text: error.message})]);
            });
        },
        // #/plan/PL-1001
        page: function(target, number, mode) {
            pageRoot = target;
            if (pageSource.number !== number) pageSource = {number: number, view: 'plan', text: null, hash: '', draft: null, status: '', error: '', busy: false};
            if (mode) pageSource.view = mode;
            if (view === 'plan' && current && current.number === number && pageRoot.firstChild && busyEditing(pageRoot)) return;
            if (!(current && current.number === number)) put(pageRoot, [el('div', {className: 'analysis-skeleton', 'aria-hidden': 'true'})]);
            return loadPlan(number);
        },
        count: function() { return loadList().catch(function() {}); },
        open: openPlan,
        syncPinButtons: syncPinButtons,
    };
})();
