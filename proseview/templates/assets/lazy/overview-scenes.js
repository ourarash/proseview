// The Overview's Scenes list: the book in order, one folded line per chapter,
// the chapter last worked in open. A click opens the scene; editing stays in
// Outline. Loaded by js/71-overview-scenes.js.
window.proseviewOverviewScenes = (function() {
    var root = document.getElementById('overviewScenes');
    var state = {query: '', filter: 'all', open: null};

    function el(tag, props, kids) {
        var node = document.createElement(tag);
        Object.keys(props || {}).forEach(function(k) {
            if (k === 'text') node.textContent = props[k];
            else if (k === 'className') node.className = props[k];
            else if (k.slice(0, 2) === 'on') node.addEventListener(k.slice(2), props[k]);
            else node.setAttribute(k, props[k]);
        });
        (kids || []).forEach(function(kid) { if (kid) node.append(kid); });
        return node;
    }

    function ago(seconds) {
        if (!seconds) return '';
        var diff = Date.now() / 1000 - seconds;
        if (diff < 3600) return Math.max(1, Math.round(diff / 60)) + 'm ago';
        if (diff < 86400) return Math.round(diff / 3600) + 'h ago';
        var days = Math.round(diff / 86400);
        if (days < 2) return 'yesterday';
        if (days < 30) return days + ' days ago';
        if (days < 365) return Math.round(days / 30) + ' mo ago';
        return Math.round(days / 365) + ' yr ago';
    }

    function count(list) { return Array.isArray(list) ? list.length : (Number(list) || 0); }

    function scenes() {
        if (typeof paths === 'undefined' || typeof meta === 'undefined') return [];
        return paths.map(function(p, i) {
            var m = meta[p] || {}, fm = m.fm || {};
            return {path: p, n: i + 1, chapter: String(m.chapter || ''), title: m.title || fm.title || p,
                status: String(fm.status || '').toLowerCase(), pov: fm.pov ? String(fm.pov) : '',
                summary: fm.summary ? String(fm.summary) : '', words: typeof m.words === 'number' ? m.words : 0,
                todos: count(m.todos), mtime: m.mtime || 0};
        });
    }

    function matches(s) {
        if (state.query && s.title.toLowerCase().indexOf(state.query) === -1) return false;
        if (state.filter === 'sketch') return s.status === 'sketch';
        if (state.filter === 'todo') return s.todos > 0;
        return true;
    }

    function statusPill(s) {
        if (!s.status || s.status === 'draft' || s.status === 'drafted') return null;
        return el('span', {className: 'ov-scenes-pill' + (s.status === 'sketch' ? ' is-sketch' : ''),
            text: s.status.charAt(0).toUpperCase() + s.status.slice(1)});
    }

    function header() {
        var find = el('input', {type: 'search', className: 'ov-scenes-find', id: 'overviewScenesFind',
            placeholder: 'Find a scene', 'aria-label': 'Find a scene by title', autocomplete: 'off',
            title: 'Type part of a title (press / to jump here)'});
        find.value = state.query;
        find.addEventListener('input', function() { state.query = find.value.trim().toLowerCase(); render(); });
        find.addEventListener('keydown', function(e) {
            if (e.key === 'ArrowDown') { e.preventDefault(); var first = root.querySelector('.ov-scene'); if (first) first.focus(); }
            if (e.key === 'Escape' && find.value) { e.stopPropagation(); find.value = ''; state.query = ''; render(); }
        });
        var seg = el('div', {className: 'scene-view-switch ov-scenes-filter', role: 'group', 'aria-label': 'Show'});
        [['all', 'All', 'Every scene'], ['sketch', 'Sketches', 'Only scenes with status: sketch'],
         ['todo', 'TODOs', 'Only scenes with an open TODO']].forEach(function(f) {
            seg.append(el('button', {type: 'button', className: 'scene-view-btn', 'aria-pressed': String(state.filter === f[0]),
                title: f[2], text: f[1], onclick: function() { state.filter = f[0]; render(); }}));
        });
        var outline = el('button', {type: 'button', className: 'scene-view-btn ov-scenes-outline', text: 'Edit in Outline →',
            title: 'Edit summaries, Goal, Conflict and notes in the Outline tab',
            onclick: function() { if (typeof showTab === 'function') showTab('outline'); }});
        return el('div', {className: 'ov-scenes-head'}, [
            el('h2', {className: 'card-title', id: 'overviewScenesTitle', text: 'Scenes'}),
            el('span', {className: 'ov-scenes-hint', text: 'Your book in order. Click a scene to open it.'}),
            el('span', {className: 'ov-scenes-spacer'}), find, seg, outline]);
    }

    function render() {
        if (!root) return;
        var focusedFind = document.activeElement && document.activeElement.id === 'overviewScenesFind';
        var all = scenes();
        if (!all.length) { root.hidden = true; return; }
        root.hidden = false;
        var longest = Math.max.apply(null, all.map(function(s) { return s.words; }).concat([1]));
        var latest = all.reduce(function(a, b) { return b.mtime > a.mtime ? b : a; }, all[0]);
        if (state.open === null) { state.open = {}; state.open[latest.chapter] = true; }
        var narrowed = !!state.query || state.filter !== 'all';
        var chapters = [];
        all.forEach(function(s) {
            var last = chapters[chapters.length - 1];
            if (!last || last.key !== s.chapter) chapters.push(last = {key: s.chapter, scenes: []});
            last.scenes.push(s);
        });
        var list = el('div', {className: 'ov-scenes-list'});
        list.append(el('div', {className: 'ov-scenes-cols', 'aria-hidden': 'true'}, [
            el('span'), el('span', {text: 'Chapter'}), el('span', {text: 'Scenes'}),
            el('span', {className: 'is-num', text: 'Words'}), el('span', {text: 'TODOs'}),
            el('span', {className: 'is-num', text: 'Last edited'})]));
        var shownAny = false;
        chapters.forEach(function(c) {
            var shown = c.scenes.filter(matches);
            if (narrowed && !shown.length) return;
            shownAny = true;
            var open = narrowed || !!state.open[c.key];
            var color = typeof _cardChapterColor === 'function' ? _cardChapterColor(c.key) : 'var(--primary)';
            var label = typeof _cardChapterLabel === 'function' ? _cardChapterLabel(c.key) : c.key;
            var words = c.scenes.reduce(function(n, s) { return n + s.words; }, 0);
            var todos = c.scenes.reduce(function(n, s) { return n + s.todos; }, 0);
            var last = Math.max.apply(null, c.scenes.map(function(s) { return s.mtime; }));
            var sketches = c.scenes.filter(function(s) { return s.status === 'sketch'; }).length;
            var strip = el('span', {className: 'ov-scenes-strip', title: c.scenes.length + ' scenes' + (sketches ? ', ' + sketches + ' still sketches' : '')});
            c.scenes.forEach(function(s) { strip.append(el('i', {className: s.status === 'sketch' ? 'is-sketch' : ''})); });
            var bodyId = 'ovScenes-' + chapters.indexOf(c);
            var head = el('button', {type: 'button', className: 'ov-scenes-chapter', 'aria-expanded': String(open), 'aria-controls': bodyId,
                onclick: function() { state.open[c.key] = !state.open[c.key]; if (!narrowed) render(); }}, [
                el('span', {className: 'ov-scenes-chev', 'aria-hidden': 'true', text: '›'}),
                el('span', {className: 'ov-scenes-name'}, [el('i', {className: 'ov-scenes-dot', 'aria-hidden': 'true'}),
                    el('span', {className: 'ov-scenes-label', text: label}), el('span', {className: 'ov-scenes-sub', text: c.scenes.length + (c.scenes.length === 1 ? ' scene' : ' scenes')})]),
                strip,
                el('span', {className: 'is-num', text: words.toLocaleString()}),
                el('span', {className: 'ov-scenes-todo', text: todos ? todos + ' TODO' : ''}),
                el('span', {className: 'is-num', text: ago(last)})]);
            var body = el('div', {className: 'ov-scenes-body', id: bodyId});
            body.hidden = !open;
            shown.forEach(function(s) {
                var here = s === latest;
                var sub = [s.pov, s.summary].filter(Boolean).join(' · ');
                body.append(el('button', {type: 'button', className: 'ov-scene' + (here ? ' is-here' : '') + (s.status === 'sketch' ? ' is-sketch' : ''),
                    'data-path': s.path, title: 'Open ' + s.title,
                    onclick: function() { if (typeof openSceneModal === 'function') openSceneModal(s.path); }}, [
                    el('span', {className: 'ov-scene-n', text: String(s.n)}),
                    el('span', {className: 'ov-scene-text'}, [
                        el('span', {className: 'ov-scene-title'}, [el('span', {className: 'ov-scene-t', text: s.title}), statusPill(s),
                            here ? el('span', {className: 'ov-scene-here', text: 'you stopped here'}) : null]),
                        sub ? el('span', {className: 'ov-scene-sub', text: sub}) : null]),
                    el('span', {className: 'ov-scene-len', title: s.words.toLocaleString() + ' words'},
                        [el('i', {style: 'width:' + Math.max(2, Math.round(s.words / longest * 100)) + '%'})]),
                    el('span', {className: 'is-num', text: s.words.toLocaleString()}),
                    el('span', {className: 'ov-scenes-todo', text: s.todos ? s.todos + ' TODO' : ''}),
                    el('span', {className: 'is-num', text: ago(s.mtime)})]));
            });
            list.append(el('section', {className: 'ov-scenes-group', style: '--chapter-color:' + color, 'aria-label': label}, [head, body]));
        });
        if (!shownAny) list.append(el('p', {className: 'ov-scenes-empty',
            text: state.query ? 'No scene title contains “' + state.query + '”.' : (state.filter === 'sketch' ? 'No scene is a sketch.' : 'No scene has an open TODO.')}));
        root.replaceChildren(header(), list);
        root.setAttribute('aria-busy', 'false');
        if (focusedFind) { var f = document.getElementById('overviewScenesFind'); f.focus(); f.setSelectionRange(f.value.length, f.value.length); }
    }

    // ↑ and ↓ move between the rows that are showing; / jumps to Find.
    if (root) root.addEventListener('keydown', function(e) {
        if (e.key !== 'ArrowDown' && e.key !== 'ArrowUp') return;
        if (!e.target.closest('.ov-scene, .ov-scenes-chapter')) return;
        var rows = Array.from(root.querySelectorAll('.ov-scenes-chapter, .ov-scenes-body:not([hidden]) .ov-scene'));
        var i = rows.indexOf(e.target.closest('.ov-scene, .ov-scenes-chapter'));
        var next = rows[i + (e.key === 'ArrowDown' ? 1 : -1)];
        if (next) { e.preventDefault(); next.focus(); }
        else if (e.key === 'ArrowUp') { e.preventDefault(); document.getElementById('overviewScenesFind').focus(); }
    });
    document.addEventListener('keydown', function(e) {
        if (e.key !== '/' || e.metaKey || e.ctrlKey || e.altKey) return;
        if (typeof currentTab !== 'undefined' && currentTab !== 'overview') return;
        if (document.documentElement.dataset.view === 'scene') return;
        var t = e.target;
        if (t && (t.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName))) return;
        var find = document.getElementById('overviewScenesFind');
        if (find && find.offsetParent) { e.preventDefault(); find.focus(); }
    });

    render();
    return {render: render};
})();
