// ── Word stats bar (loaded by js/74-word-stats-bar.js) ─────────────
// A quiet strip in the bottom-right corner of an open scene or
// Markdown file, like Obsidian's status bar: the scene's words, its
// chapter, and the book against its goal. Words are counted with
// Analysis's rule (countProseWords), so the bar, Analysis and the
// Overview agree. Hover for more of Analysis's numbers; click for
// the scene's Analysis. On by default; Settings > General turns it
// off, saved on this computer.
(function wordStatsBar() {
    var KEY = 'proseview-word-stats-bar';
    var bar = null;
    var queued = false;
    var observed = null;
    var resizeWatch = typeof ResizeObserver === 'function' ? new ResizeObserver(schedule) : null;
    var bookAtLoad = null;

    function enabled() {
        try { return localStorage.getItem(KEY) !== 'off'; } catch (e) { return true; }
    }

    function data() { return window.wordStatsData || {}; }

    function fmt(n) { return Math.round(n).toLocaleString('en-US'); }

    function signed(n) { return (n > 0 ? '+' : n < 0 ? '\u2212' : '') + fmt(Math.abs(n)); }

    function words(text) {
        return typeof countProseWords === 'function' ? countProseWords(text) : 0;
    }

    function scroller() {
        var view = document.documentElement.dataset.view;
        if (view === 'scene') return document.querySelector('#sceneModal .modal-content');
        if (view === 'file') return document.getElementById('file-preview-panel');
        return null;
    }

    function currentScene() {
        if (typeof paths === 'undefined' || typeof curIdx !== 'number' || curIdx < 0) return null;
        var p = paths[curIdx];
        return p && meta[p] ? p : null;
    }

    function bookWords() {
        return typeof _getBookBaselineWords === 'function' ? _getBookBaselineWords() : 0;
    }

    // The part of the writer's selection that falls inside *prose*, or ''.
    // Frontmatter and other chrome around the prose never count.
    function selectedText(prose) {
        var sel = window.getSelection ? window.getSelection() : null;
        if (!prose || !sel || sel.isCollapsed || !sel.rangeCount) return '';
        var range = sel.getRangeAt(0);
        if (!range.intersectsNode(prose)) return '';
        var part = range.cloneRange();
        if (!prose.contains(range.startContainer)) part.setStart(prose, 0);
        if (!prose.contains(range.endContainer)) part.setEnd(prose, prose.childNodes.length);
        // Range text glues the last word of a paragraph to the first of the
        // next, and keeps TODOs and notes, which the scene's count leaves out.
        var copy = document.createElement('div');
        copy.appendChild(part.cloneContents());
        copy.querySelectorAll('.pm-annotation, .ProseMirror-widget').forEach(function(el) { el.remove(); });
        copy.querySelectorAll('p, li, h1, h2, h3, h4, h5, h6, blockquote, div, td, th, br').forEach(function(el) {
            el.after(document.createTextNode(' '));
        });
        return copy.textContent;
    }

    // Words selected in the scene, counted from the editor's document by the
    // same rule as its total, or null when no prose is selected.
    function selectedSceneWords() {
        var sel = window.getSelection ? window.getSelection() : null;
        if (!sel || sel.isCollapsed || !sel.rangeCount || typeof _pmView === 'undefined' || !_pmView
            || typeof proseDocText !== 'function') return null;
        var range = sel.getRangeAt(0);
        var dom = _pmView.dom;
        if (!range.intersectsNode(dom)) return null;
        var doc = _pmView.state.doc;
        var from = 0;
        var to = doc.content.size;
        try {
            if (dom.contains(range.startContainer)) from = _pmView.posAtDOM(range.startContainer, range.startOffset);
            if (dom.contains(range.endContainer)) to = _pmView.posAtDOM(range.endContainer, range.endOffset);
        } catch (e) { return null; }
        return to > from ? words(proseDocText(doc, from, to)) : null;
    }

    function sceneStats(root) {
        var p = currentScene();
        if (!p) return null;
        var m = meta[p];
        var saved = typeof m.words === 'number' ? m.words : 0;
        var now = saved;
        // While editing, count the editor's text with the same rule.
        if (typeof _pmEditMode !== 'undefined' && _pmEditMode && typeof _pmView !== 'undefined' && _pmView
            && typeof _countDocWords === 'function') {
            now = _countDocWords(_pmView.state.doc);
        }
        var diff = now - saved;
        var chapterKey = m.chapter_id || m.chapter || '';
        var chapter = 0;
        paths.forEach(function(sp) {
            var sm = meta[sp];
            if (sm && (sm.chapter_id || sm.chapter || '') === chapterKey && typeof sm.words === 'number') chapter += sm.words;
        });
        var book = bookWords() + diff;
        if (bookAtLoad === null) bookAtLoad = book - diff;
        var goal = Number(data().target_words) || 0;
        var picked = selectedSceneWords();
        var items = [
            ['', picked !== null ? fmt(picked) + ' of ' + fmt(now) + ' words selected' : fmt(now) + ' words'],
            ['Chapter', fmt(chapter + diff)],
            ['Book', goal ? fmt(book) + ' of ' + fmt(goal) : fmt(book)],
        ];
        var tip = ['This scene, counted the same way as Analysis.'];
        tip.push('- ' + Math.max(1, Math.ceil(now / 250)) + ' min to read');
        if (now > 0) {
            tip.push('- ' + Math.round(m.dlg_pct || 0) + '% dialogue');
            if (m.avg_sent) tip.push('- Sentences average ' + Math.round(m.avg_sent) + ' words');
            var band = (typeof lexicalBands !== 'undefined' && lexicalBands && lexicalBands.mattr) || null;
            if (typeof m.mattr === 'number' && m.mattr > 0) {
                var inside = band && m.mattr >= band[0] && m.mattr <= band[1];
                tip.push('- Word variety ' + m.mattr.toFixed(2)
                    + (band ? (inside ? ', inside' : ', outside') + ' your ' + band[0].toFixed(2) + '\u2013' + band[1].toFixed(2) : ''));
            }
        }
        var d = data();
        var today = null;
        var daily = Number(d.daily_target) || 0;
        if (typeof d.today === 'number') {
            // Today's net words as the Overview counts them, plus what
            // has changed in the book since this page loaded.
            today = d.today + (book - bookAtLoad);
            if (!goal) tip.push('- ' + (d.today_label || 'Today') + ': ' + signed(today) + (daily ? ' of your ' + fmt(daily) + ' a day' : ''));
        }
        tip.push("Click to open this scene's Analysis.");
        // The chapter's scenes in book order, and the chapters, for the
        // tooltip's diagrams.
        var chapters = [];
        var inChapter = [];
        var all = [];
        paths.forEach(function(sp) {
            var sm = meta[sp];
            if (!sm) return;
            var key = sm.chapter_id || sm.chapter || '';
            if (chapters.indexOf(key) === -1) chapters.push(key);
            var w = sp === p ? now : (typeof sm.words === 'number' ? sm.words : 0);
            all.push(w);
            if (key === chapterKey) inChapter.push({words: w, current: sp === p, path: sp, title: sm.title || sp.split('/').pop().replace(/\.md$/, '')});
        });
        all.sort(function(a, b) { return a - b; });
        var chart = {
            chapterNo: chapters.indexOf(chapterKey) + 1,
            chapters: chapters.length,
            scenes: inChapter,
            typical: all.length ? all[Math.floor(all.length / 2)] : 0,
            book: book,
            goal: goal,
            today: today,
            daily: daily,
            todayLabel: d.today_label || 'Today',
        };
        return {items: items, tip: tip, chart: chart, click: true,
            go: [null, {where: 'outline', key: chapterKey, tip: 'Open this chapter in Outline.'},
                {where: 'overview', tip: "Open your progress on the Overview."}]};
    }

    function fileStats(root) {
        var title = document.getElementById('filePreviewTitle');
        var path = title ? title.textContent : '';
        if (!/\.(md|markdown|txt)$/i.test(path)) return null;
        var body = document.getElementById('filePreviewBody');
        if (!body) return null;
        var source = body.querySelector('textarea') || body.querySelector('.ProseMirror')
            || body.querySelector('.repo-markdown-preview') || body.querySelector('.repo-plain-text');
        if (!source) return null;
        var text = source.tagName === 'TEXTAREA' ? source.value : source.innerText;
        var picked = selectedText(source);
        var count = words(text);
        return {
            items: [
                ['', picked ? fmt(words(picked)) + ' of ' + fmt(count) + ' words selected' : fmt(count) + ' words'],
                ['', fmt(text.replace(/\s*\n\s*/g, ' ').trim().length) + ' characters'],
                ['', Math.max(1, Math.ceil(count / 250)) + ' min read'],
            ],
            tip: null,
            click: false,
        };
    }

    function ensureBar() {
        if (bar) return bar;
        if (!document.querySelector('link[href="/assets/lazy/word-stats-bar.css"]')) {
            var css = document.createElement('link');
            css.rel = 'stylesheet';
            css.href = '/assets/lazy/word-stats-bar.css';
            document.head.appendChild(css);
        }
        bar = document.createElement('div');
        bar.id = 'wordStatsBar';
        bar.className = 'word-stats-bar';
        bar.setAttribute('role', 'status');
        bar.hidden = true;
        bar.addEventListener('click', function(event) {
            var part = event.target.closest && event.target.closest('[data-go]');
            hideTip();
            if (part && current && current.go) go(current.go[Number(part.dataset.go)]);
            else if (bar.dataset.click === 'true' && typeof showScenePanelTab === 'function') showScenePanelTab('analysis');
        });
        // The scene tooltip, with its diagrams, shows over the bar except
        // over Chapter and Book, which have their own short tips.
        bar.addEventListener('mouseover', function(event) {
            clearTimeout(leaveTimer);
            if (event.target.closest && event.target.closest('[data-go]')) hideTip();
            else if (current && current.chart && !tipTimer && !(tip && !tip.hidden)) tipTimer = setTimeout(showTip, 400);
        });
        bar.addEventListener('mouseleave', leaveSoon);
        document.body.appendChild(bar);
        return bar;
    }

    function hide() {
        hideTip();
        if (bar) bar.hidden = true;
        document.documentElement.classList.remove('has-word-stats-bar');
    }

    function render() {
        queued = false;
        var root = enabled() ? scroller() : null;
        if (resizeWatch && observed !== root) {
            if (observed) resizeWatch.unobserve(observed);
            if (root) resizeWatch.observe(root);
            observed = root;
        }
        var stats = root ? (document.documentElement.dataset.view === 'scene' ? sceneStats(root) : fileStats(root)) : null;
        var rect = root ? root.getBoundingClientRect() : null;
        if (!stats || !rect || rect.width < 10) { hide(); return; }
        var node = ensureBar();
        current = stats;
        node.replaceChildren();
        stats.items.forEach(function(item, i) {
            var span = document.createElement('span');
            var target = stats.go && stats.go[i];
            if (target) {
                span.className = 'word-stats-go has-tip';
                span.dataset.go = String(i);
                span.dataset.tip = target.tip;
                span.dataset.tipAlways = '';
            }
            if (item[0]) {
                var label = document.createElement('span');
                label.className = 'word-stats-label';
                label.textContent = item[0] + ' ';
                span.appendChild(label);
            }
            span.appendChild(document.createTextNode(item[1]));
            node.appendChild(span);
        });
        node.dataset.click = stats.click ? 'true' : 'false';
        // Sit in the open page's own bottom-right corner, left of its scroll bar.
        var scrollbar = root.offsetWidth - root.clientWidth;
        node.style.right = Math.max(0, window.innerWidth - rect.right + scrollbar) + 'px';
        node.style.bottom = Math.max(0, window.innerHeight - Math.min(rect.bottom, window.innerHeight)) + 'px';
        node.hidden = false;
        document.documentElement.classList.add('has-word-stats-bar');
        if (tip && !tip.hidden) { if (stats.chart) showTip(); else hideTip(); }
    }

    // ── The scene tooltip: a sentence, the chapter's scene lengths, the
    // book against its goal, then Analysis's numbers as bullets.
    var current = null;
    var tip = null;
    var tipTimer = null;
    var SVG = 'http://www.w3.org/2000/svg';

    function el(tag, cls, text) {
        var node = document.createElement(tag);
        if (cls) node.className = cls;
        if (text != null) node.textContent = text;
        return node;
    }

    function svg(tag, attrs, cls) {
        var node = document.createElementNS(SVG, tag);
        Object.keys(attrs).forEach(function(k) { node.setAttribute(k, attrs[k]); });
        if (cls) node.setAttribute('class', cls);
        return node;
    }

    function row(left, right) {
        var line = el('div', 'wst-row');
        line.append(el('span', '', left), el('span', '', right || ''));
        return line;
    }

    // One bar per scene in the chapter, this one in the accent color,
    // with a dashed line at the book's typical (median) scene length.
    function sceneBars(c) {
        var box = el('div', 'wst-block');
        var at = 0;
        c.scenes.forEach(function(s, i) { if (s.current) at = i + 1; });
        box.appendChild(row('Scene ' + at + ' of ' + c.scenes.length, 'Chapter ' + c.chapterNo + ' of ' + c.chapters));
        var W = 256, H = 40, gap = c.scenes.length > 12 ? 2 : 6;
        var max = Math.max.apply(null, c.scenes.map(function(s) { return s.words; }).concat([c.typical, 1])) * 1.1;
        var bw = Math.max(2, (W - gap * (c.scenes.length - 1)) / c.scenes.length);
        var labels = bw >= 26;
        var pic = svg('svg', {width: W, height: H + (labels ? 13 : 0), viewBox: '0 0 ' + W + ' ' + (H + (labels ? 13 : 0)), 'aria-hidden': 'true'}, 'wst-bars');
        c.scenes.forEach(function(s, i) {
            var h = Math.max(2, s.words / max * H), x = i * (bw + gap);
            pic.appendChild(svg('rect', {x: x, y: H - h, width: bw, height: h, rx: 2}, s.current ? 'is-current' : ''));
            // The whole column is the target, so short scenes are easy to hit.
            var hit = svg('rect', {x: x, y: 0, width: bw, height: H + (labels ? 13 : 0)}, 'wst-hit');
            hit.dataset.scene = String(i);
            pic.appendChild(hit);
            if (labels) {
                var t = svg('text', {x: x + bw / 2, y: H + 11, 'text-anchor': 'middle'}, s.current ? 'is-current' : '');
                t.textContent = fmt(s.words);
                pic.appendChild(t);
            }
        });
        if (c.typical) {
            var y = Math.round(H - c.typical / max * H) + 0.5;
            pic.appendChild(svg('line', {x1: 0, x2: W, y1: y, y2: y}, 'wst-typical'));
        }
        box.appendChild(pic);
        // Hovering a scene names it where the typical-length note sits;
        // clicking opens it.
        var typical = c.typical ? '- - -  typical scene in your book: ' + fmt(c.typical) + ' words' : '';
        var note = el('div', 'wst-note', typical);
        pic.addEventListener('mouseover', function(event) {
            var s = c.scenes[Number(event.target.dataset && event.target.dataset.scene)];
            note.textContent = s ? (s.current ? 'This scene' : s.title) + ' \u00b7 ' + fmt(s.words) + ' words' : typical;
            pic.querySelectorAll('.is-hover').forEach(function(r) { r.classList.remove('is-hover'); });
            if (s && !s.current) event.target.previousElementSibling.classList.add('is-hover');
        });
        pic.addEventListener('mouseleave', function() {
            note.textContent = typical;
            pic.querySelectorAll('.is-hover').forEach(function(r) { r.classList.remove('is-hover'); });
        });
        pic.addEventListener('click', function(event) {
            var s = c.scenes[Number(event.target.dataset && event.target.dataset.scene)];
            if (!s) return;
            event.stopPropagation();
            hideTip();
            if (!s.current) location.hash = '#/scene/' + encodeURIComponent(s.path).replace(/%2F/gi, '/');
        });
        if (typical || c.scenes.length > 1) box.appendChild(note);
        return box;
    }

    // The book's words against its goal; today's words are the
    // brighter piece at the end.
    function bookLine(c) {
        var box = el('div', 'wst-block');
        box.appendChild(row('Book ' + fmt(c.book) + ' of ' + fmt(c.goal), Math.round(c.book / c.goal * 100) + '%'));
        var track = el('div', 'wst-track');
        var added = Math.max(0, c.today || 0);
        var before = Math.min(100, Math.max(0, (c.book - added) / c.goal * 100));
        var piece = Math.min(100 - before, added / c.goal * 100);
        var done = el('div', 'wst-done');
        done.style.width = before + '%';
        track.appendChild(done);
        if (added > 0) {
            var today = el('div', 'wst-today');
            today.style.left = before + '%';
            today.style.width = Math.max(piece, 1.2) + '%';
            track.appendChild(today);
        }
        box.appendChild(track);
        if (c.today !== null) {
            box.appendChild(el('div', 'wst-note', c.todayLabel + ' ' + signed(c.today) + (c.daily ? ' of your ' + fmt(c.daily) + ' a day' : '')));
        }
        return box;
    }

    function showTip() {
        clearTimeout(tipTimer);
        tipTimer = null;
        if (!bar || bar.hidden || !current || !current.chart) return;
        if (!tip) {
            tip = el('div', 'info-tooltip word-stats-tip');
            tip.setAttribute('aria-hidden', 'true');
            // It stays while the pointer is on it or the bar, so it can be
            // read at leisure; a click on it opens Analysis like the bar.
            tip.addEventListener('mouseenter', function() { clearTimeout(leaveTimer); });
            tip.addEventListener('mouseleave', leaveSoon);
            tip.addEventListener('click', function() {
                hideTip();
                if (typeof showScenePanelTab === 'function') showScenePanelTab('analysis');
            });
            document.body.appendChild(tip);
        }
        var lines = current.tip;
        var text = el('div', 'info-tooltip-text');
        text.appendChild(tipNodes(lines[0]));
        if (current.chart.scenes.length) text.appendChild(sceneBars(current.chart));
        if (current.chart.goal) text.appendChild(bookLine(current.chart));
        text.appendChild(tipNodes(lines.slice(1).join('\n')));
        tip.replaceChildren(text);
        tip.hidden = false;
        var r = bar.getBoundingClientRect();
        tip.style.left = Math.max(8, r.right - tip.offsetWidth - 8) + 'px';
        tip.style.top = Math.max(8, r.top - tip.offsetHeight - 8) + 'px';
    }

    // Leaving the bar for the tooltip (or back) crosses a small gap.
    var leaveTimer = null;
    function leaveSoon() {
        clearTimeout(tipTimer);
        tipTimer = null;
        clearTimeout(leaveTimer);
        leaveTimer = setTimeout(hideTip, 200);
    }

    function hideTip() {
        clearTimeout(leaveTimer);
        clearTimeout(tipTimer);
        tipTimer = null;
        if (tip) tip.hidden = true;
    }

    // Chapter opens that chapter in Outline; Book opens the Overview's
    // Progress card.
    function go(target) {
        if (!target) return;
        location.hash = '#/tab/' + target.where;
        setTimeout(function() {
            var spot = null;
            if (target.where === 'outline') {
                var rows = document.querySelectorAll('#sceneTable tr.chapter-row[data-chapter-key]');
                spot = Array.prototype.find.call(rows, function(r) { return r.dataset.chapterKey === target.key && r.offsetParent; });
                if (!spot) {
                    var first = paths.find(function(sp) { return meta[sp] && (meta[sp].chapter_id || meta[sp].chapter || '') === target.key; });
                    spot = Array.prototype.find.call(document.querySelectorAll('[data-scene-path]'), function(n) {
                        return n.dataset.scenePath === first && n.offsetParent;
                    });
                }
            } else {
                spot = document.querySelector('#tab-overview .progress-card');
            }
            if (spot) spot.scrollIntoView({block: 'start'});
        }, 60);
    }

    function schedule() {
        if (queued) return;
        queued = true;
        requestAnimationFrame(render);
    }

    window.updateWordStatsBar = schedule;

    function init() {
        var box = document.getElementById('settingWordStatsBar');
        if (box) box.checked = enabled();
        new MutationObserver(schedule).observe(document.documentElement, {attributes: true, attributeFilter: ['data-view']});
        ['modalBody', 'filePreviewBody'].forEach(function(id) {
            var node = document.getElementById(id);
            if (node) new MutationObserver(schedule).observe(node, {childList: true});
        });
        window.addEventListener('hashchange', schedule);
        window.addEventListener('resize', schedule);
        document.addEventListener('selectionchange', schedule);
        document.addEventListener('input', function(event) {
            if (event.target && event.target.closest && event.target.closest('#file-preview-panel')) schedule();
        }, true);
        window.addEventListener('storage', function(event) { if (event.key === KEY) { if (box) box.checked = enabled(); schedule(); } });
        schedule();
    }

    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
    else init();
})();
