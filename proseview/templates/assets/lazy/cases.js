// Cases: private tickets for tracking work on a scene or plan.
// Loaded by 71-cases-loader.js the first time Cases is opened. The layout
// follows Holdview's cases: a filterable dashboard and a New case page in
// the Cases tab, and each case on its own page at #/case/CS-1001 with status
// and priority pills, a description card and comments.
// Each case is a Markdown file in the book's cases/ folder.
(function() {
    'use strict';

    var PRIORITY = {P0: 'High', P1: 'Medium', P2: 'Low'};
    var STATE_KEY = 'proseview.cases.view';
    var root = null;             // where the current view draws
    var listRoot = null;         // the Cases tab: the dashboard and New case
    var pageRoot = null;         // #/case/CS-1001: one case, on its own page
    var cases = [];
    var errors = [];
    var current = null;          // the open case, with comments
    var view = 'list';           // list | new | case
    var filters = {q: '', status: '', priority: '', sort: 'updated'};
    var commentSort = 'desc';
    var ui = {editing: null, linking: false};
    var newDraft = {title: '', description: '', priority: 'P1', scenes: [], force: false};

    try {
        var saved = JSON.parse(sessionStorage.getItem(STATE_KEY) || '{}');
        // Keep only values this dashboard offers: filters saved by an earlier
        // version (status "all", priority "all") would hide every case.
        var f = saved.filters || {};
        if (typeof f.q === 'string') filters.q = f.q;
        if (['', 'open', 'closed'].indexOf(f.status) !== -1) filters.status = f.status;
        if (['', 'P0', 'P1', 'P2'].indexOf(f.priority) !== -1) filters.priority = f.priority;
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
        return el('button', Object.assign({type: 'button', className: primary ? 'case-primary-pill' : 'case-pill-btn', text: label, onclick: onclick}, extra || {}));
    }

    function textButton(label, onclick, extra) {
        return el('button', Object.assign({type: 'button', className: 'case-text-button', text: label, onclick: onclick}, extra || {}));
    }

    function markdown(text) {
        var node = el('div', {className: 'case-markdown'});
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

    // What a case covers, kept in its `scenes` list: a scene path, a chapter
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

    var MD_MIRRORED = ['fontFamily', 'fontSize', 'fontWeight', 'lineHeight', 'letterSpacing', 'tabSize',
                       'paddingTop', 'paddingRight', 'paddingBottom', 'paddingLeft',
                       'borderTopWidth', 'borderRightWidth', 'borderBottomWidth', 'borderLeftWidth', 'boxSizing'];

    function mdField(textarea) {
        textarea.classList.add('case-md-input');
        var pre = el('pre', {className: 'case-md-highlight', 'aria-hidden': 'true'});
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
            if (!textarea.parentNode || textarea.parentNode.classList.contains('case-md-field')) return;
            var focused = document.activeElement === textarea;
            var start = textarea.selectionStart, end = textarea.selectionEnd;
            var wrap = el('div', {className: 'case-md-field'});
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
        // A stale copy: reload whichever views show the case.
        if (error.conflict && current && view === 'case') loadCase(current.number);
        if (error.conflict && pinned.number && pinned.host) {
            var number = pinned.number;
            api('/api/cases?number=' + encodeURIComponent(number)).then(function(data) {
                if (pinned.number !== number) return;
                pinned.case = data.case; pinned.ui = {editing: null, linking: false}; pinned.at = Date.now();
                drawPin();
            }, function() {});
        }
    }

    function loadList() {
        return api('/api/cases').then(function(data) {
            cases = data.cases || [];
            errors = data.errors || [];
        });
    }

    function go(next) {
        view = next;
        ui = {editing: null, linking: false};
        saveViewState();
        draw();
    }

    // Opening a case goes to its own page (and its own URL).
    // Through the router, like any page: it leaves an open scene or file
    // (asking first if it has unsaved edits) and adds a Back step.
    function openCase(number) {
        var hash = '#/case/' + encodeURIComponent(number);
        if (location.hash === hash && !document.documentElement.dataset.view) showCasePage(number);
        else location.hash = hash;
    }

    function loadCase(number) {
        return api('/api/cases?number=' + encodeURIComponent(number)).then(function(data) {
            current = data.case;
            go('case');
        }, function(error) {
            current = null;
            view = 'missing';
            root = pageRoot;
            put(pageRoot, [el('section', {className: 'case-create-page'}, [
                el('header', {className: 'case-ticket-header'}, [textButton('← Cases', backToList), el('h1', {text: number})]),
                el('p', {className: 'case-comments-empty', text: error.message}),
            ])]);
        });
    }

    function backToList() {
        showCasesDashboard();
    }


    // ── List ─────────────────────────────────────────────────────────
    function caseSummary(c) {
        if (c.resolution) return c.resolution;
        var text = String(c.description || '').replace(/[#*_`>]/g, '').replace(/\s+/g, ' ').trim();
        return text ? text.slice(0, 180) : (c.status === 'open' ? 'Open case · Ready for notes' : 'Closed case');
    }

    function matches(item) {
        if (filters.status && item.status !== filters.status) return false;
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

    function selectField(label, name, options, value, onchange) {
        var select = el('select', {name: name, 'aria-label': label === 'Priority' ? 'Filter by priority' : label}, options.map(function(pair) {
            return el('option', {value: pair[0], text: pair[1], selected: pair[0] === value});
        }));
        select.addEventListener('change', function() { onchange(select.value); });
        return el('label', {className: 'case-inline-select'}, [el('span', {text: label}), select]);
    }

    function drawList() {
        var search = el('input', {type: 'search', name: 'q', value: filters.q, placeholder: 'Search case ID, title, or notes…', 'aria-label': 'Search cases'});
        var timer;
        search.addEventListener('input', function() {
            clearTimeout(timer);
            timer = setTimeout(function() { filters.q = search.value; saveViewState(); drawRows(); }, 150);
        });
        search.addEventListener('keydown', function(event) {
            if (event.key === 'Escape' && search.value) { event.stopPropagation(); search.value = ''; filters.q = ''; drawRows(); }
        });
        var toolbar = el('form', {className: 'case-toolbar case-card', role: 'search', onsubmit: function(e) { e.preventDefault(); }}, [
            el('div', {className: 'case-toolbar-top'}, [
                el('label', {className: 'case-search'}, [el('span', {className: 'sr-only', text: 'Search'}), search]),
                selectField('Priority', 'priority', [['', 'All priorities'], ['P0', 'P0 · High'], ['P1', 'P1 · Medium'], ['P2', 'P2 · Low']],
                            filters.priority, function(value) { filters.priority = value; saveViewState(); drawRows(); }),
                selectField('Sort', 'sort', [['updated', 'Recently updated'], ['priority', 'Priority'], ['newest', 'Newest'], ['oldest', 'Oldest']],
                            filters.sort, function(value) { filters.sort = value; saveViewState(); drawRows(); }),
            ]),
            el('div', {className: 'case-filter-pills', role: 'group', 'aria-label': 'Case status'}),
        ]);
        put(root, [
            el('div', {className: 'cases-page-header'}, [
                el('h1', {text: 'Cases'}),
                el('button', {type: 'button', className: 'case-primary-pill case-new-btn', 'aria-label': 'New case', onclick: function() { resetDraft(); go('new'); }},
                   [el('span', {'aria-hidden': 'true', text: '+'}), ' New case']),
            ]),
            toolbar,
            el('section', {className: 'case-card case-list-card', 'aria-label': 'Case list'}),
            errors.length ? el('div', {className: 'case-file-errors'}, errors.map(function(item) {
                return el('div', {}, [textButton(item.path, function() { previewRepoFile(item.path); }), ' ' + item.error]);
            })) : null,
        ]);
        drawRows();
    }

    function drawStatusPills() {
        var group = root.querySelector('.case-filter-pills');
        if (!group) return;
        put(group, [['', 'All statuses'], ['open', 'Open'], ['closed', 'Closed']].map(function(pair) {
            var count = cases.filter(function(c) { return !pair[0] || c.status === pair[0]; }).length;
            return el('button', {type: 'button', className: 'case-filter-pill' + (filters.status === pair[0] ? ' active' : ''),
                                 'aria-pressed': String(filters.status === pair[0]),
                                 onclick: function() { filters.status = pair[0]; saveViewState(); drawRows(); }},
                      [pair[1] + ' ', el('small', {text: String(count)})]);
        }));
    }

    function drawRows() {
        var list = root.querySelector('.case-list-card');
        if (!list) return;
        drawStatusPills();
        var shown = sorted(cases.filter(matches));
        if (!shown.length) {
            put(list, [el('p', {className: 'case-help', text: cases.length ? 'No cases match these filters.'
                : 'No cases yet. Start one to track work on a scene or plan, and keep agent replies in it from any chat.'})]);
            return;
        }
        put(list, shown.map(function(c) {
            var count = Number(c.comment_count || 0);
            var scenes = (c.scenes || []).map(scopeLabel).join(', ');
            function openRowCase(event) {
                if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey || event.button) return;
                event.preventDefault();
                openCase(c.number);
            }
            return el('article', {className: 'case-list-row', dataset: {number: c.number, status: c.status}}, [
                el('div', {className: 'case-row-heading'}, [
                    // A real link, so ⌘-click or middle-click opens the case in a new tab.
                    el('a', {className: 'case-number case-number-link', href: '#/case/' + encodeURIComponent(c.number),
                             'aria-label': 'Open ' + c.number, onclick: openRowCase, text: c.number}),
                    el('span', {className: 'case-badge ' + (c.priority === 'P0' ? 'case-badge-warn' : 'case-badge-neutral'),
                                title: 'Priority ' + c.priority + ' · ' + PRIORITY[c.priority], text: c.priority}),
                    el('a', {className: 'case-text-button case-row-title', href: '#/case/' + encodeURIComponent(c.number), onclick: openRowCase},
                       [el('strong', {text: c.title})]),
                    el('span', {className: 'case-badge ' + (c.status === 'open' ? 'case-badge-info' : 'case-badge-ok'),
                                text: c.status === 'open' ? 'Open' : 'Closed'}),
                ]),
                el('p', {className: 'case-row-summary', text: caseSummary(c)}),
                el('div', {className: 'case-row-meta'}, [
                    scenes ? el('span', {text: scenes}) : null,
                    (c.threads || []).length ? el('span', {text: c.threads.length + (c.threads.length === 1 ? ' chat' : ' chats')}) : null,
                    el('span', {text: count ? count + (count === 1 ? ' comment' : ' comments') : 'No comments'}),
                    el('span', {text: 'Updated ' + displayDate(c.updated)}),
                ]),
            ]);
        }));
    }

    // ── New case ─────────────────────────────────────────────────────
    // New case: laid out like a case page (breadcrumb and Priority pill,
    // a large title, the Description card), across the full width.
    function drawNew() {
        var draft = newDraft;
        draft.force = false;
        var status = el('span', {role: 'status', 'aria-live': 'polite', className: 'case-help'});
        var title = el('input', {name: 'title', className: 'case-title-input', maxlength: '160', required: true, 'aria-label': 'Title',
                                 placeholder: 'What do you want to work through?', value: draft.title || null});
        var description = mdField(autoGrow(el('textarea', {name: 'description', rows: '6', 'aria-label': 'Description',
                                                   placeholder: 'Describe the scene, plan or question, and what you want to decide.'}), 600));
        description.value = draft.description || '';
        var priority = el('select', {name: 'priority', 'aria-label': 'Case priority'}, ['P0', 'P1', 'P2'].map(function(p) {
            return el('option', {value: p, text: p + ' · ' + PRIORITY[p], selected: p === (draft.priority || 'P1')});
        }));
        var priorityPill = el('label', {className: 'case-prop-pill case-priority-pill is-' + (draft.priority || 'P1').toLowerCase()}, [
            el('span', {className: 'case-prop-label', text: 'Priority'}), priority]);
        priority.addEventListener('change', function() {
            priorityPill.className = 'case-prop-pill case-priority-pill is-' + priority.value.toLowerCase();
        });
        function keepTyping() { draft.title = title.value; draft.description = description.value; draft.priority = priority.value; }
        // Scenes the case starts linked to: "New case for this scene" fills this.
        var scenes = draft.scenes.length ? el('div', {className: 'case-linked-scope'}, [
            el('div', {className: 'case-prop-group', role: 'group', 'aria-label': 'Covers'}, draft.scenes.map(function(path) {
                return el('span', {className: 'case-chip'}, [
                    el('span', {className: 'case-chip-link', title: scopeDetail(path), text: scopeLabel(path)}),
                    el('button', {type: 'button', className: 'case-chip-remove', 'aria-label': 'Unlink ' + path, text: '×', onclick: function() {
                        keepTyping();
                        draft.scenes = draft.scenes.filter(function(p) { return p !== path; });
                        drawNew();
                    }}),
                ]);
            })),
        ]) : null;
        function cancel() { resetDraft(); go('list'); }
        var form = el('form', {id: 'caseCreate', className: 'case-ticket case-new'}, [
            el('section', {className: 'case-metadata', 'aria-label': 'New case details'}, [
                el('div', {className: 'case-topbar'}, [
                    el('div', {className: 'case-topbar-left'}, [
                        el('div', {className: 'case-breadcrumb'}, [
                            textButton('← Cases', cancel),
                            el('span', {className: 'case-crumb-sep', 'aria-hidden': 'true', text: '/'}),
                            el('h1', {className: 'case-number', text: 'New case'}),
                        ]),
                        el('div', {className: 'case-props-row'}, [priorityPill]),
                    ]),
                ]),
            ]),
            el('header', {className: 'case-ticket-header'}, [title, scenes]),
            el('section', {className: 'case-card case-content'}, [
                el('section', {className: 'case-description'}, [
                    el('div', {className: 'case-description-heading'}, [
                        el('h2', {}, ['Description ', el('span', {className: 'case-optional', text: 'Optional'})]),
                    ]),
                    description,
                ]),
            ]),
            el('div', {className: 'case-button-row case-new-actions'}, [
                el('button', {type: 'submit', className: 'case-primary-pill', text: 'Create case'}),
                pill('Cancel', cancel),
                el('span', {className: 'case-hint', text: '⌘↵ to create'}),
                status,
            ]),
        ]);
        formKeys(form, cancel);
        title.addEventListener('input', function() { title.setCustomValidity(''); });
        form.addEventListener('submit', function(event) {
            event.preventDefault();
            if (form.dataset.submitting) return;
            if (!title.value.trim()) {
                title.setCustomValidity('Give the case a title.');
                title.reportValidity();
                return;
            }
            submitting(form, true);
            status.textContent = 'Creating case…';
            api('/api/cases/create', {title: title.value.trim(), description: description.value.trim(), priority: priority.value,
                                      scenes: draft.scenes}).then(function(data) {
                resetDraft();
                current = data.case;
                cases.push(data.case);
                view = 'list';
                openCase(data.case.number);
            }, function(error) {
                submitting(form, false);
                status.textContent = error.message;
            });
        });
        put(root, [form]);
        title.focus();
    }

    function resetDraft() {
        newDraft = {title: '', description: '', priority: 'P1', scenes: [], force: false};
    }

    // Open New case with scenes already linked. A New case form still being
    // written keeps its text and gains the scene.
    function prepareNew(options) {
        var form = view === 'new' && listRoot && listRoot.querySelector('#caseCreate');
        if (form) {
            newDraft.title = form.elements.title.value;
            newDraft.description = form.elements.description.value;
            newDraft.priority = form.elements.priority.value;
        } else {
            resetDraft();
        }
        (options.scenes || []).forEach(function(path) {
            if (newDraft.scenes.indexOf(path) === -1) newDraft.scenes.push(path);
        });
        newDraft.force = true;
        view = 'new';
    }

    // ── One case ─────────────────────────────────────────────────────
    // ── One case, drawn in full ─────────────────────────────────────
    // The case page and the pinned case are two of these: the same view and
    // controls, each with its own place, case and in-progress edit. cv holds
    // them: current, ui, root, draw(), set(c) (save it and update the other
    // view), back(), and compact (true in the side column).
    function makeCaseView(cv) {
        function save(fields) {
            return api('/api/cases/save', Object.assign({number: cv.current.number, hash: cv.current.hash}, fields)).then(function(data) {
                cv.set(data.case);
                return data.case;
            });
        }

        function propPill(label, name, options, value, tone) {
            var select = el('select', {name: name, 'aria-label': 'Case ' + label.toLowerCase()}, options.map(function(pair) {
                return el('option', {value: pair[0], text: pair[1], selected: pair[0] === value});
            }));
            select.addEventListener('change', function() {
                var status = cv.root.querySelector('#' + cv.id('caseMetadataStatus'));
                select.disabled = true;
                if (status) { status.textContent = 'Saving…'; status.dataset.state = 'saving'; }
                var fields = {};
                fields[name] = select.value;
                // Redrawing must not drop a comment being written.
                var typed = Array.prototype.map.call(cv.root.querySelectorAll('.case-comment-composer textarea, .case-comment-edit-form textarea'),
                    function(node) { return [node.getAttribute('aria-label'), node.value]; });
                save(fields).then(function() {
                    cv.draw();
                    typed.forEach(function(pair) {
                        var node = Array.prototype.filter.call(cv.root.querySelectorAll('.case-comment-composer textarea, .case-comment-edit-form textarea'),
                            function(n) { return n.getAttribute('aria-label') === pair[0]; })[0];
                        if (node && node.value !== pair[1]) { node.value = pair[1]; node.dispatchEvent(new Event('input')); }
                    });
                    var again = cv.root.querySelector('#' + cv.id('caseMetadataStatus'));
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
            return el('label', {className: 'case-prop-pill ' + tone}, [
                el('span', {className: 'case-prop-label', text: label}),
                name === 'status' ? el('span', {className: 'case-status-dot', 'aria-hidden': 'true'}) : null,
                select,
            ]);
        }

        function drawCase() {
            var c = cv.current;
            var editingTitle = cv.ui.editing === 'title';
            var article = el('article', {className: 'case-ticket', dataset: {caseNumber: c.number}}, [
                el('section', {className: 'case-metadata', 'aria-label': 'Case details'}, [
                    el('div', {className: 'case-topbar'}, [
                        el('div', {className: 'case-topbar-left'}, [
                            cv.compact ? el('div', {className: 'case-breadcrumb'}, [caseNumberLink(c.number)]) : el('div', {className: 'case-breadcrumb'}, [
                                textButton('← Cases', cv.back),
                                el('span', {className: 'case-crumb-sep', 'aria-hidden': 'true', text: '/'}),
                                el('span', {className: 'case-number', text: c.number}),
                            ]),
                            el('form', {className: 'case-props-row', onsubmit: function(e) { e.preventDefault(); }}, [
                                propPill('Status', 'status', [['open', 'Open'], ['closed', 'Closed']], c.status,
                                         'case-status-pill ' + (c.status === 'open' ? 'is-open' : 'is-closed')),
                                propPill('Priority', 'priority', [['P0', 'P0 · High'], ['P1', 'P1 · Medium'], ['P2', 'P2 · Low']], c.priority,
                                         'case-priority-pill is-' + c.priority.toLowerCase()),
                            ]),
                        ]),
                        el('div', {className: 'case-topbar-actions'}, [
                            pill('Case chat', function() { setChatScope('case'); }, false,
                                 {className: 'case-pill-btn case-file-btn case-chat-btn', title: 'Chat with an agent inside this case'}),
                            cv.compact ? null : pinButton(c),
                            pill('Open file', function() { previewRepoFile(c.path); }, false, {className: 'case-pill-btn case-file-btn', title: c.path}),
                            deleteCaseButton(),
                            cv.compact ? el('button', {type: 'button', className: 'case-text-button case-pin-close', 'aria-label': 'Unpin ' + c.number,
                                                       'data-tip': 'Unpin', title: 'Unpin', html: '&times;', onclick: function() { setCasePinned(''); }}) : null,
                        ]),
                    ]),
                ]),
                el('header', {className: 'case-ticket-header'}, [
                    el('div', {className: 'case-title-line'}, [
                        editingTitle ? titleForm() : el('div', {className: 'case-title-heading'}, [
                            el('h1', {className: 'case-title', text: c.title}),
                            el('button', {type: 'button', className: 'case-title-edit case-text-button', 'aria-label': 'Edit case title', title: 'Edit title',
                                          html: PENCIL, onclick: function() { cv.ui.editing = 'title'; cv.draw(); }}),
                        ]),
                        el('div', {className: 'case-prop-meta'}, [
                            el('span', {text: 'Updated ' + displayDate(c.updated)}),
                            el('span', {role: 'status', id: cv.id('caseMetadataStatus'), 'aria-live': 'polite'}),
                        ]),
                    ]),
                    linkedRow(),
                ]),
                el('section', {className: 'case-card case-content'}, [
                    el('section', {className: 'case-description'}, [
                        el('div', {className: 'case-description-heading'}, [
                            el('h2', {text: 'Description'}),
                            cv.ui.editing === 'description' ? null : textButton('Edit', function() { cv.ui.editing = 'description'; cv.draw(); },
                                                                             {className: 'case-text-button case-edit-trigger', 'aria-label': 'Edit case description'}),
                        ]),
                        cv.ui.editing === 'description' ? descriptionForm() : descriptionView(),
                    ]),
                    c.resolution ? el('section', {className: 'case-conclusion'}, [
                        el('div', {className: 'case-description-heading'}, [el('h2', {text: 'Conclusion'})]), markdown(c.resolution)]) : null,
                ]),
                commentsSection(),
            ]);
            put(cv.root, [article]);
            var focus = cv.root.querySelector('[data-autofocus]');
            if (focus) { focus.focus(); if (focus.select && focus.tagName === 'INPUT') focus.select(); }
        }

        // Two steps, inline: Delete, then Confirm delete. The file moves to
        // Proseview's trash, so a slip can be recovered by hand.
        function deleteCaseButton() {
            var button = el('button', {type: 'button', className: 'case-pill-btn case-file-btn case-delete-btn', text: 'Delete'});
            function disarm() {
                delete button.dataset.armed;
                button.textContent = 'Delete';
            }
            button.addEventListener('blur', disarm);
            button.addEventListener('keydown', function(event) {
                if (event.key === 'Escape' && button.dataset.armed) { event.preventDefault(); event.stopPropagation(); disarm(); }
            });
            button.addEventListener('click', function() {
                if (!button.dataset.armed) {
                    button.dataset.armed = '1';
                    button.textContent = 'Confirm delete';
                    return;
                }
                var number = cv.current.number;
                button.disabled = true;
                api('/api/cases/delete', {number: number, hash: cv.current.hash}).then(function(data) {
                    cases = cases.filter(function(c) { return c.number !== number; });
                    sidebarShowToast(number + ' deleted · moved to ' + data.case.trash_path);
                    caseDeleted(number);
                }, function(error) {
                    button.disabled = false;
                    disarm();
                    fail(error);
                });
            });
            return button;
        }

        function titleForm() {
            var input = el('input', {name: 'title', 'aria-label': 'Case title', value: cv.current.title, maxlength: '160', required: true, 'data-autofocus': true});
            function cancel() {
                cv.ui.editing = null;
                cv.draw();
                var again = cv.root.querySelector('.case-title-edit');
                if (again) again.focus();
            }
            var form = el('form', {className: 'case-title-form'}, [input, el('div', {className: 'case-button-row'}, [
                el('button', {type: 'submit', className: 'case-primary-pill', text: 'Save title'}),
                pill('Cancel', cancel),
            ])]);
            formKeys(form, cancel);
            input.addEventListener('input', function() { input.setCustomValidity(''); });
            form.addEventListener('submit', function(event) {
                event.preventDefault();
                if (form.dataset.submitting) return;
                if (!input.value.trim()) { input.setCustomValidity('Give the case a title.'); input.reportValidity(); return; }
                submitting(form, true);
                save({title: input.value.trim()}).then(cancel, function(error) { submitting(form, false); fail(error); });
            });
            return form;
        }

        function descriptionView() {
            if (!cv.current.description) {
                return el('p', {className: 'case-empty-field', role: 'button', tabindex: '0', text: 'Add a description…',
                                onclick: function() { cv.ui.editing = 'description'; cv.draw(); },
                                onkeydown: function(e) { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); cv.ui.editing = 'description'; cv.draw(); } }});
            }
            return markdown(cv.current.description);
        }

        function descriptionForm() {
            var text = mdField(autoGrow(el('textarea', {name: 'body', rows: '8', 'aria-label': 'Description Markdown', 'data-autofocus': true}), 600));
            text.value = text.dataset.saved = cv.current.description;
            function cancel() {
                cv.ui.editing = null;
                cv.draw();
                var again = cv.root.querySelector('.case-edit-trigger');
                if (again) again.focus();
            }
            var form = el('form', {id: cv.id('caseNotes')}, [text, el('div', {className: 'case-button-row'}, [
                el('button', {type: 'submit', className: 'case-primary-pill', text: 'Save description'}),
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

        // Scenes and chats linked to the case, as chips under the title.
        function linkedRow() {
            var c = cv.current;
            var scenes = c.scenes.map(function(path) {
                var kind = scopeKind(path);
                return el('span', {className: 'case-chip case-scope-' + kind.toLowerCase()}, [
                    el('button', {type: 'button', className: 'case-chip-link', title: kind + ' · ' + scopeDetail(path),
                                  onclick: function() { openScope(path); }},
                       [kind === 'Scene' ? null : el('span', {className: 'case-chip-kind', text: kind}), (kind === 'Scene' ? '' : ' ') + scopeLabel(path)]),
                    el('button', {type: 'button', className: 'case-chip-remove', 'aria-label': 'Unlink ' + scopeLabel(path), text: '×',
                                  onclick: function() { save({scenes: c.scenes.filter(function(p) { return p !== path; })}).then(cv.draw, fail); }}),
                ]);
            });
            var chats = c.threads.map(function(thread) {
                var agent = capitalize(thread.agent);
                return el('span', {className: 'case-chip'}, [
                    el('button', {type: 'button', className: 'case-chip-link', title: 'Open in the ' + agent + ' chat',
                                  onclick: function() {
                                      if (typeof openCaseThread === 'function') openCaseThread(thread.agent, thread.thread_id).catch(fail);
                                  }},
                       [el('span', {className: 'case-chip-agent', text: agent}), ' ' + (thread.title || 'Conversation')]),
                    el('button', {type: 'button', className: 'case-chip-remove', 'aria-label': 'Unlink ' + (thread.title || 'conversation'), text: '×',
                                  onclick: function() { save({threads: c.threads.filter(function(t) { return t !== thread; })}).then(cv.draw, fail); }}),
                ]);
            });
            var add = el('button', {type: 'button', className: 'case-chip case-chip-add', 'aria-expanded': String(cv.ui.linking), 'aria-haspopup': 'dialog',
                                    text: c.scenes.length ? '+ Link' : '+ Link scenes, chapters or book', onclick: function() { cv.ui.linking = !cv.ui.linking; cv.draw(); }});
            return el('div', {className: 'case-linked-scope'}, [
                scenes.length ? el('div', {className: 'case-prop-group', role: 'group', 'aria-label': 'Covers'}, scenes) : null,
                chats.length ? el('div', {className: 'case-prop-group', role: 'group', 'aria-label': 'Chats'}, chats) : null,
                el('span', {className: 'case-picker-anchor'}, [add, cv.ui.linking ? scenePicker(add) : null]),
            ]);
        }

        // Anchored picker: filter by typing, Enter links the first match.
        // Whole book, chapters and scenes in one searchable list. It stays
        // open so several can be linked in a row; Escape or a click outside
        // closes it.
        function scenePicker(opener) {
            var input = el('input', {type: 'search', className: 'case-field', placeholder: 'Find a scene or chapter',
                                     'aria-label': 'Find a scene or chapter', 'data-autofocus': true});
            var list = el('div', {className: 'case-picker-list', role: 'listbox', 'aria-label': 'Scenes and chapters'});
            var box = el('div', {className: 'case-picker case-scope-picker', role: 'dialog', 'aria-label': 'Link scenes, chapters or the book'}, [input, list]);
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
                    cv.draw();
                    var again = cv.root.querySelector('.case-scope-picker input');
                    if (again) { again.value = q; again.dispatchEvent(new Event('input')); again.focus(); }
                }, function(error) { busy = false; fail(error); });
            }
            function close(restoreFocus) {
                stop();
                cv.ui.linking = false;
                cv.draw();
                if (restoreFocus) { var again = cv.root.querySelector('.case-chip-add'); if (again) again.focus(); }
            }
            function outside(event) { if (!box.isConnected) { stop(); return; } if (!box.contains(event.target) && event.target !== opener) close(false); }
            function option(entry) {
                var done = covered(entry), kind = scopeKind(entry);
                return el('button', {type: 'button', role: 'option', className: 'case-picker-item is-' + kind.toLowerCase(), disabled: done,
                                     'aria-selected': String(done), title: entry === BOOK ? 'The whole manuscript' : entry,
                                     onclick: function() { choose(entry); }},
                          [el('span', {className: 'case-picker-label'}, [kind === 'Scene' ? null : el('span', {className: 'case-chip-kind', text: kind}), (kind === 'Scene' ? '' : ' ') + scopeLabel(entry)]),
                           el('span', {className: 'case-picker-meta', text: done ? 'Linked' : kind === 'Scene' ? (entry.split('/').slice(-2, -1)[0] || '') : scopeDetail(entry)})]);
            }
            function fill() {
                var q = input.value.toLowerCase().trim();
                function hit(text) { return !q || text.toLowerCase().indexOf(q) !== -1; }
                var entries = [];
                if (hit('whole book manuscript')) entries.push(BOOK);
                chapterList().forEach(function(f) { if (hit(f + ' ' + chapterTitle(f) + ' chapter')) entries.push(f); });
                var scenes = bookScenes().filter(function(p) { return hit(p + ' ' + sceneTitle(p)); });
                entries = entries.concat(scenes.slice(0, 40));
                put(list, entries.length ? entries.map(option) : [el('div', {className: 'case-picker-meta', text: 'Nothing matches'})]);
            }
            input.addEventListener('input', fill);
            box.addEventListener('keydown', function(event) {
                if (event.key === 'Escape') { event.preventDefault(); event.stopPropagation(); close(true); return; }
                var items = Array.prototype.slice.call(list.querySelectorAll('.case-picker-item:not(:disabled)'));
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
            var form = el('form', {id: cv.id('caseComment'), className: 'case-comment-composer'}, [composer, el('div', {className: 'case-composer-bar'}, [
                el('span', {className: 'case-hint', text: '⌘↵ to post'}),
                el('button', {type: 'submit', className: 'case-primary-pill', text: 'Add comment'}),
            ])]);
            formKeys(form, function() { composer.blur(); });
            form.addEventListener('submit', function(event) {
                event.preventDefault();
                if (form.dataset.submitting) return;
                if (!composer.value.trim()) { composer.focus(); return; }
                submitting(form, true);
                api('/api/cases/comment', {number: c.number, text: composer.value}).then(function(data) {
                    cv.set(data.case);
                    cv.draw();
                    var again = cv.root.querySelector('#' + cv.id('caseComment') + ' textarea');
                    if (again) again.focus();
                }, function(error) { submitting(form, false); fail(error); });
            });
            return el('section', {className: 'case-comments', 'aria-label': 'Comments'}, [
                el('div', {className: 'case-comments-head'}, [
                    el('h2', {text: 'Comments'}),
                    el('span', {className: 'case-count-pill', text: String(count)}),
                    textButton(commentSort === 'asc' ? 'Oldest first' : 'Newest first', function() {
                        commentSort = commentSort === 'desc' ? 'asc' : 'desc';
                        saveViewState();
                        cv.draw();
                    }, {className: 'case-text-button case-comment-sort', 'aria-label': 'Toggle comment sort order'}),
                ]),
                el('div', {className: 'case-comment-timeline'}, commentItems()),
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
                var thread = isAgent && m.source ? c.threads.filter(function(t) { return t.thread_id === m.source; })[0] : null;
                var author = el('div', {className: 'case-comment-meta'}, [
                    el('span', {className: 'case-comment-num', text: '#' + m.n}),
                    el('strong', {className: 'case-comment-author', text: isAgent ? capitalize(m.agent || 'agent') : 'You'}),
                    isAgent ? el('span', {className: 'case-role-pill', text: 'Agent'}) : null,
                    el('time', {datetime: m.created, text: displayDate(m.created)}),
                    m.updated ? el('span', {text: 'edited'}) : null,
                    thread ? textButton('From chat', function() {
                        if (typeof openCaseThread === 'function') openCaseThread(thread.agent, thread.thread_id).catch(fail);
                    }, {className: 'case-text-button case-source-link', title: thread.title || ''}) : null,
                ]);
                if (cv.ui.editing === 'comment-' + m.n) {
                    return el('article', {className: 'case-comment is-editing', id: cv.id('case-comment-' + m.n)}, [
                        el('div', {className: 'case-comment-card'}, [el('div', {className: 'case-comment-head'}, [author]), commentEditForm(m)]),
                    ]);
                }
                return el('article', {className: 'case-comment', id: cv.id('case-comment-' + m.n), dataset: {author: m.author}}, [
                    el('div', {className: 'case-comment-card'}, [
                        el('div', {className: 'case-comment-head'}, [author, el('div', {className: 'case-comment-actions'}, [
                            commentCopy(c, m),
                            textButton('Edit', function() { cv.ui.editing = 'comment-' + m.n; cv.draw(); },
                                       {className: 'case-text-button case-comment-edit', 'aria-label': 'Edit comment #' + m.n}),
                            commentDeleteButton(m),
                        ])]),
                        markdown(m.body),
                    ]),
                ]);
            });
        }

        // Copy a reference to a comment: relative path (the default, as on the
        // file toolbar), absolute path, or the URL that opens the case at it.
        var COPY_ICON = '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="9" y="9" width="12" height="12" rx="2"></rect><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"></path></svg>';
        var CHEVRON = '<svg width="10" height="10" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polyline points="6 9 12 15 18 9"></polyline></svg>';

        function commentReference(c, m, format) {
            var anchor = 'comment-' + m.n;
            if (format === 'url') return new URL('#/case/' + encodeURIComponent(c.number) + '/' + anchor, window.location.href).href;
            var path = format === 'absolute' && typeof sidebarAbsolutePath === 'function' ? sidebarAbsolutePath(c.path) : c.path;
            return path + '#' + anchor;
        }

        function commentCopy(c, m) {
            var labels = {relative: 'relative path', absolute: 'absolute path', url: 'URL'};
            var menu = el('div', {className: 'case-copy-menu', role: 'menu', 'aria-label': 'Copy comment #' + m.n, hidden: true});
            var chevron = el('button', {type: 'button', className: 'case-copy-chevron', html: CHEVRON, 'aria-label': 'Copy options for comment #' + m.n,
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
            var main = el('button', {type: 'button', className: 'case-copy-main', html: COPY_ICON,
                                     'aria-label': 'Copy relative path of comment #' + m.n, 'data-tip': 'Copy relative path',
                                     onclick: function() { copy('relative'); }});
            ['relative', 'absolute', 'url'].forEach(function(format) {
                menu.appendChild(el('button', {type: 'button', role: 'menuitem', className: 'case-copy-item',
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
            var wrap = el('div', {className: 'case-copy'}, [main, chevron, menu]);
            return wrap;
        }


        // A trash icon beside Edit. Clicking it puts Confirm delete and
        // Cancel right there; Escape, Cancel or clicking away backs out.
        var TRASH_ICON = '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3 6h18"/><path d="M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"/><path d="M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"/><path d="M10 11v6M14 11v6"/></svg>';
        function commentDeleteButton(m) {
            var wrap = el('span', {className: 'case-comment-delete-wrap'});
            var icon = el('button', {type: 'button', className: 'case-icon-btn case-comment-delete', html: TRASH_ICON,
                                     'aria-label': 'Delete comment #' + m.n, 'data-tip': 'Delete comment'});
            var confirm = el('button', {type: 'button', className: 'case-confirm-delete', text: 'Confirm delete',
                                        'aria-label': 'Confirm delete comment #' + m.n});
            var cancel = el('button', {type: 'button', className: 'case-text-button case-confirm-cancel', text: 'Cancel'});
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
                api('/api/cases/comment/delete', {number: cv.current.number, n: m.n, expected: m.body}).then(function(data) {
                    cv.set(data.case);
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
            var remove = el('button', {type: 'button', className: 'case-text-button case-comment-delete', text: 'Delete'});
            function disarmRemove() {
                if (!remove.dataset.armed || form.dataset.submitting) return;
                delete remove.dataset.armed;
                remove.textContent = 'Delete';
            }
            remove.addEventListener('blur', disarmRemove);
            remove.addEventListener('keydown', function(event) {
                if (event.key === 'Escape' && remove.dataset.armed) { event.preventDefault(); event.stopPropagation(); disarmRemove(); }
            });
            remove.addEventListener('click', function() {
                if (!remove.dataset.armed) {
                    remove.dataset.armed = '1';
                    remove.textContent = 'Confirm delete';
                    return;
                }
                submitting(form, true);
                api('/api/cases/comment/delete', {number: cv.current.number, n: m.n, expected: m.body}).then(function(data) {
                    cv.set(data.case);
                    cv.ui.editing = null;
                    cv.draw();
                    sidebarShowToast('Comment deleted');
                }, function(error) { submitting(form, false); fail(error); });
            });
            var form = el('form', {className: 'case-comment-edit-form'}, [text, el('div', {className: 'case-composer-bar'}, [
                remove,
                el('div', {className: 'case-button-row'}, [
                    el('span', {className: 'case-hint', text: '⌘↵ to save'}),
                    pill('Cancel', cancel),
                    el('button', {type: 'submit', className: 'case-primary-pill', text: 'Save comment'}),
                ]),
            ])]);
            formKeys(form, cancel);
            form.addEventListener('submit', function(event) {
                event.preventDefault();
                if (form.dataset.submitting) return;
                if (!text.value.trim()) { text.focus(); return; }
                submitting(form, true);
                api('/api/cases/comment/save', {number: cv.current.number, n: m.n, text: text.value, expected: m.body}).then(function(data) {
                    cv.set(data.case);
                    cancel();
                }, function(error) { submitting(form, false); fail(error); });
            });
            // Clicking outside the comment leaves edit mode. An unchanged
            // comment just closes; a changed one is saved, never thrown away.
            // Saving here is deliberate: a discarded edit cannot be recovered.
            function outside(event) {
                if (!form.isConnected) { document.removeEventListener('mousedown', outside, true); return; }
                var target = event.target;
                var card = form.closest('.case-comment');
                if (!target || (card && card.contains(target)) || !document.contains(target)) return;
                if (target.closest && target.closest('.case-picker, .case-copy-menu, .sidebar-toast, dialog')) return;
                if (form.dataset.submitting) return;
                document.removeEventListener('mousedown', outside, true);
                if (text.value === m.body || !text.value.trim()) cancel();
                else form.requestSubmit();
            }
            setTimeout(function() { if (form.isConnected) document.addEventListener('mousedown', outside, true); });
            return form;
        }

        return {drawCase: drawCase};
    }

    function showComment(n) {
        var node = pageRoot && pageRoot.querySelector('#case-comment-' + n);
        if (!node) return;
        node.scrollIntoView({block: 'center', behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth'});
        node.classList.remove('is-flashing');
        void node.offsetWidth;
        node.classList.add('is-flashing');
        setTimeout(function() { node.classList.remove('is-flashing'); }, 1800);
    }


    // ── Case and global conversations ───────────────────────────────
    // On a case page, a Case | Global switch sits above the chat. Case shows
    // the case's own conversations (History lists only those, and a new or
    // forked conversation started there joins the case); Global is the chat
    // as it always is. Which one is pressed follows the conversation shown.
    var chat = {lastOn: null, global: {}, linking: {}};

    function chatCase() {
        if (view === 'case' && current && document.documentElement.hasAttribute('data-case-page')) return current;
        // Beside a scene, a pinned case is the case at hand.
        var panel = document.getElementById('discussPanel');
        if (pinned.case && pinned.case.number === pinnedCaseNumber() && casePinVisible(panel)) return pinned.case;
        return null;
    }
    function chatAgent() { return typeof _discussAgent === 'string' ? _discussAgent : 'codex'; }
    function chatThread() { return (typeof _discussSnapshot !== 'undefined' && _discussSnapshot && _discussSnapshot.thread_id) || null; }
    function caseHasThread(c, agent, id) {
        return !!id && c.threads.some(function(t) { return t.agent === agent && t.thread_id === id; });
    }
    function chatInCase(c) {
        var agent = chatAgent();
        return caseHasThread(c, agent, chatThread()) ||
            !!(chat.lastOn && chat.lastOn.agent === agent && chat.lastOn.number === c.number);
    }

    function firstQuestion() {
        var messages = (typeof _discussSnapshot !== 'undefined' && _discussSnapshot && _discussSnapshot.messages) || [];
        var first = messages.filter(function(m) { return m.role === 'user'; })[0];
        // The case's own @-mention says nothing about the conversation.
        return first ? String(first.text || first.content || '').replace(/@cases\/CS-\d+\.md\s*/g, '')
            .replace(/\s+/g, ' ').trim().slice(0, 200) : '';
    }

    function linkThread(c, agent, id) {
        if (chat.linking[id]) return;
        chat.linking[id] = true;
        var entry = {agent: agent, thread_id: id, title: firstQuestion() || 'Conversation'};
        var before = c.threads;
        c.threads = c.threads.concat([entry]);
        api('/api/cases?number=' + encodeURIComponent(c.number)).then(function(data) {
            var fresh = data.case;
            if (caseHasThread(fresh, agent, id)) return {case: fresh};
            return api('/api/cases/save', {number: fresh.number, hash: fresh.hash, threads: fresh.threads.concat([entry])});
        }).then(function(data) { caseChanged(data.case, 'here'); }, function(error) {
            // Not saved: the conversation is not in the case after all.
            if (c.threads.indexOf(entry) !== -1) c.threads = before;
            if (chat.lastOn && chat.lastOn.number === c.number) chat.lastOn = null;
            chatSync();
            fail(error);
        }).then(function() { delete chat.linking[id]; });
    }

    // Whether the conversation now on screen continues the one that was in
    // the case: a blank one, the first message of one started blank, or a
    // branch forked from it. Any other saved conversation opened here stays
    // where it is.
    function joinsCase(id) {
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
        var box = document.getElementById('discussCaseScope');
        if (!box) return;
        var c = chatCase();
        var log = document.getElementById('discussLog');
        box.hidden = !c || !log || log.hidden;
        if (!c) { chat.lastOn = null; return; }
        var agent = chatAgent(), id = chatThread();
        var on = caseHasThread(c, agent, id);
        if (!on && chat.lastOn && chat.lastOn.agent === agent && chat.lastOn.number === c.number && joinsCase(id)) {
            // A new or forked conversation started in the case's scope joins
            // it once it exists (a blank one has no id until its first message).
            on = true;
            if (id) linkThread(c, agent, id);
        }
        chat.lastOn = on ? {agent: agent, number: c.number, thread: id} : null;
        document.getElementById('discussCaseScopeNumber').textContent = c.number;
        box.querySelectorAll('[data-chat-scope]').forEach(function(button) {
            button.setAttribute('aria-pressed', String((button.dataset.chatScope === 'case') === on));
        });
    }

    function startCaseChat(c, agent) {
        return startDiscussConversation(agent).then(function() {
            chat.lastOn = {agent: agent, number: c.number};
            chatSync();
            // The case file goes along as an @-mention, so the agent knows the
            // case and can update it ("tighten the description").
            var input = document.getElementById('discussInput');
            if (input && input.value.indexOf('@' + c.path) < 0 && typeof mentionInDiscuss === 'function') mentionInDiscuss(c.path);
        });
    }

    // Case: the case's latest conversation with this agent, or a new one.
    // Global: the conversation that was open before, or a new one.
    function setChatScope(scope) {
        var c = chatCase();
        if (!c) return Promise.resolve();
        var agent = chatAgent();
        var work;
        if (scope === 'case') {
            if (chatInCase(c) && !document.getElementById('discussPanel').hidden) {
                focusChatInput(document.getElementById('discussInput'));
                return Promise.resolve();
            }
            work = whenDiscussReady(agent).then(function() {
                if (chatInCase(c)) return;
                chat.global[agent] = chatThread();
                // Newest first; a conversation the agent no longer has is
                // skipped, and with none left the case gets a new one.
                var mine = c.threads.filter(function(t) { return t.agent === agent; }).reverse();
                return (function next(i) {
                    if (i >= mine.length) return startCaseChat(c, agent);
                    return openCaseThread(agent, mine[i].thread_id).catch(function(error) {
                        if (/not found/i.test(error.message || '')) return next(i + 1);
                        throw error;
                    });
                })(0);
            });
        } else {
            if (!chatInCase(c)) return Promise.resolve();
            var back = chat.global[agent];
            chat.lastOn = null;
            work = back && !caseHasThread(c, agent, back) ? openCaseThread(agent, back) : startDiscussConversation(agent);
        }
        return work.then(chatSync, function(error) { chatSync(); fail(error); });
    }

    function historyFilter() {
        var c = chatCase();
        var agent = chatAgent();
        if (c && chatInCase(c)) {
            return {
                test: function(row) { return caseHasThread(c, agent, row.thread_id); },
                empty: 'No ' + capitalize(agent) + ' conversations in ' + c.number + ' yet.',
            };
        }
        // Global: a conversation moved into a case is listed there instead
        // (the one on screen stays, so the list never loses its place).
        var moved = threadIndex[agent] || {};
        if (!Object.keys(moved).length) return null;
        return {
            test: function(row) { return row.current || !moved[row.thread_id]; },
            empty: 'Every ' + capitalize(agent) + ' conversation is in a case. Open one from its case page.',
        };
    }

    var pageView = makeCaseView({
        get current() { return current; },
        set current(c) { current = c; },
        get ui() { return ui; },
        set ui(v) { ui = v; },
        get root() { return root; },
        draw: function() { draw(); },
        set: function(c) { current = c; caseChanged(c, 'page'); },
        back: function() { backToList(); },
        id: function(name) { return name; },
        compact: false,
    });

    // A case deleted from either view: the page goes back to the dashboard,
    // and a pinned copy is unpinned.
    function caseDeleted(number) {
        if (pinnedCaseNumber() === number) setCasePinned('');
        if (current && current.number === number) {
            current = null;
            if (view === 'case') showCasesDashboard();
        }
    }

    function caseNumberLink(number) {
        return el('a', {className: 'case-number case-number-link', href: '#/case/' + encodeURIComponent(number), 'aria-label': 'Open ' + number,
                        onclick: function(event) {
                            if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey || event.button) return;
                            event.preventDefault(); openCase(number);
                        }, text: number});
    }

    // ── Keeping every view of a case current ────────────────────────
    // A change from anywhere (Copy to case, a moved chat, an agent editing the
    // file) redraws the open case page and the pinned case, unless you are
    // typing in them.
    // `from` is the view that made the change and has drawn it already.
    var localWrites = 0;   // bumped by every change made here
    function caseChanged(c, from) {
        if (from) localWrites++;
        // The echo of a change made here (the file watcher reports our own
        // writes too) is already on screen: keep focus where it is.
        if (from !== 'page' && current && current.number === c.number && current.hash !== c.hash) {
            current = c;
            if (view === 'case' && pageRoot && !busyEditing(pageRoot, ui)) draw();
        }
        if (from !== 'pin' && pinned.number === c.number && !(pinned.case && pinned.case.hash === c.hash)) {
            pinned.case = c; pinned.at = Date.now();
            if (!busyEditing(pinned.host, pinned.ui) && !(pinned.host && pinned.host.contains(document.activeElement) &&
                document.activeElement.matches('input, textarea, select'))) drawPin();
        }
        // The dashboard row, as /api/cases lists it.
        var comments = c.comments || [];
        var last = comments[comments.length - 1];
        var row = Object.assign({}, c, {
            comment_count: comments.length,
            search_text: [c.number, c.title, c.description || '', c.resolution || ''].concat(c.scenes || [],
                comments.map(function(m) { return m.body; })).join('\n'),
            latest_comment: last ? {n: last.n, author: last.author || '', agent: last.agent || '', created: last.created || ''} : null,
        });
        delete row.comments;
        cases = cases.map(function(item) { return item.number === c.number ? row : item; });
        indexThreads();
        if (typeof _sceneCases !== 'undefined' && _sceneCases) {
            _sceneCases.list = null;
            if (typeof sceneCasesSync === 'function') sceneCasesSync();
        }
        if (view === 'list' && listRoot && listRoot.isConnected) drawRows();
    }

    function filesChanged(paths) {
        var wanted = {};
        (paths || []).forEach(function(path) {
            var match = /(?:^|\/)cases\/(CS-\d+)\.md$/.exec(String(path));
            if (match) wanted[match[1]] = true;
        });
        [current && current.number, pinned.number].forEach(function(number) {
            if (!number || !wanted[number]) return;
            // On the dashboard the list reload below covers it.
            if (view !== 'list') delete wanted[number];
            // A read that raced a change made here may be older than it: drop it.
            var before = localWrites;
            api('/api/cases?number=' + encodeURIComponent(number)).then(function(data) {
                if (localWrites === before) caseChanged(data.case);
            }, function(error) {
                // Deleted in another window: leave it everywhere here too.
                if (!/not found/i.test(error.message || '')) return;
                caseDeleted(number);
                sidebarShowToast(number + ' was deleted');
            });
        });
        // The dashboard's rows follow changes made in other windows.
        if (Object.keys(wanted).length && view === 'list' && listRoot && listRoot.isConnected) {
            loadList().then(function() { if (view === 'list') draw(); }, function() {});
        }
    }

    // ── Pinned beside a scene ───────────────────────────────────────
    // Pin keeps a case in the dock's side column while you work on a scene:
    // its description, latest comments and a comment box.
    var pinned = {host: null, number: '', case: null, at: 0, error: ''};

    pinned.ui = {editing: null, linking: false};
    var pinView = makeCaseView({
        get current() { return pinned.case; },
        set current(c) { pinned.case = c; },
        get ui() { return pinned.ui; },
        set ui(v) { pinned.ui = v; },
        get root() { return pinned.host && pinned.host.querySelector(':scope > .case-pin') || pinned.host; },
        draw: function() { drawPin(); },
        set: function(c) { pinned.case = c; pinned.at = Date.now(); caseChanged(c, 'pin'); },
        back: function() { openCase(pinned.number); },
        id: function(name) { return 'pin-' + name; },
        compact: true,
    });

    function pinButton(c) {
        var on = pinnedCaseNumber() === c.number;
        return pill(on ? 'Unpin' : 'Pin', function() { setCasePinned(on ? '' : c.number); draw(); }, false, {
            className: 'case-pill-btn case-file-btn case-pin-btn', 'aria-pressed': String(on),
            title: on ? 'Take this case out of the side column' : 'Keep this case beside the chat while you work on a scene',
        });
    }

    function pin(host, number) {
        pinned.host = host;
        if (!number) { host.replaceChildren(); pinned.number = ''; pinned.case = null; return; }
        var typing = busyEditing(host, pinned.ui) || host.contains(document.activeElement);
        var fresh = pinned.number === number && (pinned.case || pinned.error) && Date.now() - pinned.at < 30000;
        if (pinned.number === number && host.firstChild && (fresh || typing)) return;
        if (pinned.number !== number) { pinned.case = null; pinned.error = ''; pinned.ui = {editing: null, linking: false}; }
        pinned.number = number;
        pinned.at = Date.now();
        if (!pinned.case) put(host, [el('div', {className: 'analysis-skeleton', 'aria-hidden': 'true'})]);
        var before = localWrites;
        api('/api/cases?number=' + encodeURIComponent(number)).then(function(data) {
            if (pinned.number !== number || (pinned.case && localWrites !== before)) return;
            pinned.case = data.case; pinned.error = '';
            drawPin();
            chatSync();
        }, function(error) {
            if (pinned.number !== number) return;
            pinned.case = null; pinned.error = error.message;
            drawPin();
        });
    }

    function drawPin() {
        var host = pinned.host, c = pinned.case;
        if (!host) return;
        if (!c) {
            put(host, [el('section', {className: 'case-pin', 'aria-label': 'Pinned case'}, [
                el('header', {className: 'case-pin-head'}, [el('span', {className: 'case-number', text: pinned.number}), el('span', {className: 'case-pin-spacer'}),
                    el('button', {type: 'button', className: 'case-text-button case-pin-close', 'aria-label': 'Unpin ' + pinned.number,
                                  title: 'Unpin', html: '&times;', onclick: function() { setCasePinned(''); }})]),
                el('p', {className: 'case-help', text: pinned.error || 'Case not found'}),
            ])]);
            return;
        }
        // The whole case, as on its page, in a scrolling column.
        var section = host.querySelector(':scope > .case-pin.is-full');
        var scroll = section ? section.scrollTop : 0;
        if (!section) {
            section = el('section', {className: 'case-pin is-full'});
            put(host, [section]);
        }
        section.setAttribute('aria-label', 'Pinned case ' + c.number);
        pinView.drawCase();
        section.scrollTop = scroll;
    }

    // ── Copy to case (from an agent reply) ───────────────────────────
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

    // An anchored case picker: find an open case, or start a new one.
    function pickCase(opener, opts) {
        if (keepBox && keepBox.opener === opener) { closeKeep(true); return; }
        closeKeep(false);
        var input = el('input', {type: 'search', className: 'case-field', placeholder: 'Find an open case', 'aria-label': 'Find an open case'});
        var list = el('div', {className: 'case-picker-list', role: 'listbox', 'aria-label': 'Open cases'});
        var box = el('div', {className: 'case-picker case-keep', role: 'dialog', 'aria-label': opts.label}, [
            el('div', {className: 'case-picker-title', text: opts.title}), input, list]);
        var open = [];
        function lock(on) { box.querySelectorAll('button, input').forEach(function(node) { node.disabled = on; }); }
        function choose(number) {
            lock(true);
            opts.pick(number).then(function() { closeKeep(true); }, function(error) { lock(false); fail(error); });
        }
        function fresh() {
            lock(true);
            api('/api/cases/create', {title: input.value.trim() || opts.newTitle}).then(function(data) {
                choose(data.case.number);
            }, function(error) { lock(false); fail(error); });
        }
        function fill() {
            var q = input.value.toLowerCase();
            var shown = open.filter(function(c) { return !q || (c.number + ' ' + c.title).toLowerCase().indexOf(q) !== -1; }).slice(0, 30);
            var items = shown.map(function(c) {
                var here = opts.current && opts.current(c);
                return el('button', {type: 'button', role: 'option', className: 'case-picker-item', disabled: here,
                                     'aria-selected': here ? 'true' : 'false', onclick: function() { choose(c.number); }},
                          [el('span', {className: 'case-picker-label', text: c.title}),
                           el('span', {className: 'case-number', text: here ? c.number + ' · here' : c.number})]);
            });
            items.push(el('button', {type: 'button', role: 'option', className: 'case-picker-item case-picker-new', onclick: fresh},
                          [el('span', {className: 'case-picker-label', text: q ? 'New case: ' + input.value.trim() : opts.newLabel})]));
            put(list, items);
        }
        input.addEventListener('input', fill);
        box.addEventListener('keydown', function(event) {
            if (event.key === 'Escape') { event.preventDefault(); event.stopPropagation(); closeKeep(true); }
            else if (event.key === 'Enter' && event.target === input) {
                event.preventDefault();
                var first = list.querySelector('.case-picker-item:not(:disabled)');
                if (first) first.click();
            } else if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
                var items = Array.prototype.slice.call(box.querySelectorAll('.case-picker-item:not(:disabled)'));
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
        setTimeout(function() { document.addEventListener('mousedown', box.outside, true); });
        put(list, [el('div', {className: 'reentry-skeleton case-picker-skeleton', 'aria-hidden': 'true'},
                       [el('span', {className: 'is-title'}), el('span'), el('span', {className: 'is-short'})]),
                   el('span', {className: 'sr-only', role: 'status', text: 'Loading cases'})]);
        input.focus();
        loadList().then(function() {
            open = sorted(cases.filter(function(c) { return c.status === 'open'; }));
            fill();
        }, fail);
    }

    function keep(opener, reply) {
        pickCase(opener, {
            title: 'Copy to case', label: 'Copy reply to a case',
            newLabel: 'New case from this reply', newTitle: replyTitle(reply.text),
            pick: function(number) {
                return api('/api/cases/comment', Object.assign({number: number}, reply)).then(function(data) {
                    caseChanged(data.case, 'here');
                    sidebarShowToast('Added comment to ' + number + ' · ' + data.case.title);
                });
            },
        });
    }

    // ── Move a conversation into a case ─────────────────────────────
    // From History: the conversation leaves the global list and joins the
    // case (and leaves any case it was in). Unlinking it on the case page
    // brings it back to the global list.
    var threadIndex = {};   // agent -> {thread_id: case number}

    function indexThreads() {
        threadIndex = {};
        cases.forEach(function(c) {
            (c.threads || []).forEach(function(t) {
                (threadIndex[t.agent] = threadIndex[t.agent] || {})[t.thread_id] = c.number;
            });
        });
    }

    function loadThreadIndex() { return loadList().then(indexThreads); }

    function saveThreads(number, change) {
        return api('/api/cases?number=' + encodeURIComponent(number)).then(function(data) {
            var c = data.case;
            return api('/api/cases/save', {number: c.number, hash: c.hash, threads: change(c.threads)});
        }).then(function(data) {
            caseChanged(data.case, 'here');
            return data.case;
        });
    }

    function moveChat(opener, conversation) {
        var agent = conversation.agent, id = conversation.thread_id;
        var same = function(t) { return t.agent === agent && t.thread_id === id; };
        pickCase(opener, {
            title: 'Move to case', label: 'Move conversation to a case',
            newLabel: 'New case from this conversation', newTitle: conversation.title || 'Conversation',
            current: function(c) { return (c.threads || []).some(same); },
            pick: function(number) {
                var others = cases.filter(function(c) { return c.number !== number && (c.threads || []).some(same); });
                return Promise.all(others.map(function(c) {
                    return saveThreads(c.number, function(threads) { return threads.filter(function(t) { return !same(t); }); });
                })).then(function() {
                    return saveThreads(number, function(threads) {
                        return threads.some(same) ? threads : threads.concat([{agent: agent, thread_id: id, title: conversation.title || 'Conversation'}]);
                    });
                }).then(function(c) {
                    sidebarShowToast('Moved to ' + c.number + ' · ' + c.title + '. Find it in the case’s chats.');
                    return loadThreadIndex();
                }).then(function() {
                    chatSync();
                    if (typeof loadDiscussHistory === 'function' && typeof discussHistoryMenuOpen === 'function' && discussHistoryMenuOpen()) loadDiscussHistory();
                });
            },
        });
    }


    // ── Entry points ─────────────────────────────────────────────────
    function draw() {
        root = view === 'case' ? pageRoot : listRoot;
        if (!root) return;
        // New case, like a case, is a page of its own: the section tabs,
        // Read and Export step aside (see app.css).
        if (view === 'new') document.documentElement.dataset.casePage = '';
        else if (view === 'list') delete document.documentElement.dataset.casePage;
        root.dataset.view = view;
        if (view === 'case' && current) pageView.drawCase();
        else if (view === 'new') drawNew();
        else drawList();
    }

    // Unsaved typing in a view survives leaving it and coming back.
    // Leaving the page (or Restart) asks first while a case edit is unsaved:
    // a written comment, or a description or comment changed in its editor.
    window.addEventListener('beforeunload', function(event) {
        var unsaved = Array.prototype.some.call(document.querySelectorAll(
            '.case-comment-composer textarea, .case-comment-edit-form textarea, form[id$="caseNotes"] textarea'), function(t) {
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

    window.proseviewCases = {
        keep: keep,
        prepareNew: prepareNew,
        chatSync: chatSync,
        setChatScope: setChatScope,
        historyFilter: historyFilter,
        historyReady: loadThreadIndex,
        filesChanged: filesChanged,
        showComment: showComment,
        moveChat: moveChat,
        pin: pin,
        // The Cases tab: the dashboard, or a New case form still being written.
        render: function(target) {
            listRoot = target;
            if (view === 'new' && busyEditing(listRoot) && !newDraft.force) return;
            loadList().then(function() { go(view === 'new' ? 'new' : 'list'); }, function(error) {
                put(listRoot, [el('div', {className: 'case-help', text: error.message})]);
            });
        },
        // #/case/CS-1001
        page: function(target, number) {
            pageRoot = target;
            if (view === 'case' && current && current.number === number && pageRoot.firstChild && busyEditing(pageRoot)) return;
            if (!(current && current.number === number)) put(pageRoot, [el('div', {className: 'analysis-skeleton', 'aria-hidden': 'true'})]);
            return loadCase(number);
        },
        count: function() { return loadList().catch(function() {}); },
        open: openCase,
    };
})();
