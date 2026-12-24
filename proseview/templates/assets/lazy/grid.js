// Overview › Outline › Grid: chapters across, storylines, characters and arcs
// down, each cell holding the scenes where that row moves in that chapter.
// Built from the scenes' frontmatter; arcs from the Arcs tab add their
// ratings and turns. Loaded the first time the Grid is shown.
window.proseviewGrid = (function() {
    // For each book, since the names are the book's own.
    var CHARS_KEY = 'proseview.gridCharacters:' + (typeof repoRoot === 'string' ? repoRoot : '');
    var DEFAULT_CHARACTERS = 6;
    var arcs = null, arcsAsked = false, host = null;
    var REMOTE = /\s*\((?:by |on |over |via )?[^)]*\)\s*$/;

    function el(tag, props, children) {
        var node = document.createElement(tag);
        Object.keys(props || {}).forEach(function(key) {
            if (key === 'text') node.textContent = props[key];
            else if (key.indexOf('on') === 0 || key === 'className' || key === 'value' || key === 'disabled' || key === 'hidden') node[key] = props[key];
            else node.setAttribute(key, props[key]);
        });
        (children || []).forEach(function(child) { if (child) node.append(child); });
        return node;
    }
    function text(v) {
        if (v == null) return '';
        if (Array.isArray(v)) return v.map(String).join(', ');
        return String(v).trim();
    }
    function list(v) {
        if (Array.isArray(v)) return v.map(function(x) { return String(x == null ? '' : x).trim(); }).filter(Boolean);
        var t = text(v);
        return t ? [t] : [];
    }
    function fm(p) { var m = meta[p] || {}; return (m.fm && typeof m.fm === 'object' && !Array.isArray(m.fm)) ? m.fm : {}; }
    function chapterOf(p) { return String((meta[p] && meta[p].chapter) || ''); }
    function chapterLabel(ch) {
        if (!ch) return 'No chapter';
        if (typeof _storyChapterLabel === 'function') return _storyChapterLabel(ch);
        return /^\d+$/.test(ch) ? 'Chapter ' + ch : ch;
    }
    function plural(n, word) { return n + ' ' + word + (n === 1 ? '' : 's'); }

    // Who is in a scene: its characters list ("Name (by text)" is there
    // remotely) and its POV.
    function castOf(p) {
        var out = {}, f = fm(p);
        list(f.characters).forEach(function(item) {
            var name = item.replace(REMOTE, '').trim();
            if (!name) return;
            if (out[name] !== 'here') out[name] = name === item ? 'here' : 'remote';
        });
        list(f.pov).forEach(function(name) { out[name] = 'here'; });
        return out;
    }

    function model() {
        // A column starts where the chapter changes in reading order, as in
        // Cards and Board, so a prologue and an epilogue without a chapter
        // stay at their own ends of the book.
        var columns = [];
        paths.forEach(function(p) {
            var ch = chapterOf(p), last = columns[columns.length - 1];
            if (!last || last.chapter !== ch) columns.push(last = {chapter: ch, scenes: []});
            last.scenes.push(p);
        });
        var threadKey = (typeof storyModel === 'object' && storyModel && storyModel.thread_field) || '';
        var threads = [], threadScenes = {}, people = {}, casts = {};
        paths.forEach(function(p) {
            if (threadKey) list(fm(p)[threadKey]).forEach(function(t) {
                if (!threadScenes[t]) { threadScenes[t] = {}; threads.push(t); }
                threadScenes[t][p] = 'here';
            });
            casts[p] = castOf(p);
            Object.keys(casts[p]).forEach(function(name) { people[name] = (people[name] || 0) + 1; });
        });
        var ranked = Object.keys(people).sort(function(a, b) { return people[b] - people[a] || a.localeCompare(b); });
        return {columns: columns, threadKey: threadKey, threads: threads,
                threadScenes: threadScenes, people: people, ranked: ranked, casts: casts};
    }

    function chosenCharacters(m) {
        var saved = null;
        try { saved = JSON.parse(localStorage.getItem(CHARS_KEY) || 'null'); } catch (e) {}
        if (Array.isArray(saved)) return saved.filter(function(n) { return m.people[n]; });
        return m.ranked.slice(0, DEFAULT_CHARACTERS);
    }
    function saveCharacters(names) {
        try { localStorage.setItem(CHARS_KEY, JSON.stringify(names)); } catch (e) {}
    }

    function loadArcs() {
        if (arcsAsked || window.PROSEVIEW_STATIC || !AI_ON) return;
        arcsAsked = true;
        fetch('/api/arcs').then(function(r) { return r.json(); }).then(function(answer) {
            arcs = answer && answer.ok && Array.isArray(answer.arcs) ? answer.arcs : [];
            if (host && host.isConnected && !host.hidden) render(host);
        }, function() { arcs = []; });
    }

    function openArcs(start) {
        try { sessionStorage.setItem('proseview-arc-start', JSON.stringify(start)); } catch (e) {}
        location.hash = '#/tab/arcs';
    }

    // One scene in a cell: its number and title, opening the scene.
    function chip(p, extra) {
        var m = meta[p] || {}, f = fm(p);
        var n = paths.indexOf(p) + 1;
        var tip = text(f.summary) || text(f.goal) || '';
        var b = el('button', {type: 'button', className: 'scene-grid-chip', 'data-scene-path': p,
            title: (m.title || p) + (tip ? '\n' + tip : '') + (extra && extra.tip ? '\n' + extra.tip : '')});
        b.append(el('span', {className: 'scene-grid-chip-n', text: String(n)}),
            el('span', {className: 'scene-grid-chip-title', text: m.title || p}));
        if (text(f.status).toLowerCase() === 'sketch') b.classList.add('is-sketch');
        if (extra && extra.remote) b.classList.add('is-remote');
        if (extra && extra.pov) b.classList.add('is-pov');
        if (extra && extra.value != null) {
            var bar = el('span', {className: 'scene-grid-chip-value', 'aria-hidden': 'true'});
            bar.style.setProperty('--v', Math.max(0, Math.min(100, extra.value)) + '%');
            b.append(bar);
        }
        if (extra && extra.turn) {
            b.classList.add('is-turn');
            b.append(el('span', {className: 'scene-grid-chip-turn', text: extra.turn, title: 'Turn: ' + extra.turn}));
        }
        b.addEventListener('click', function() { openSceneModal(p); });
        return b;
    }

    function rowHead(name, count, actions) {
        return el('div', {className: 'scene-grid-rowhead', role: 'rowheader'}, [
            el('span', {className: 'scene-grid-rowname', text: name, title: name}),
            el('span', {className: 'scene-grid-rowcount', text: plural(count, 'scene')}),
            actions ? el('span', {className: 'scene-grid-rowactions'}, actions) : null]);
    }

    function addRow(grid, m, head, scenesFor) {
        var row = el('div', {className: 'scene-grid-row', role: 'row'}, [head]);
        m.columns.forEach(function(column) {
            var cell = el('div', {className: 'scene-grid-cell', role: 'cell'});
            column.scenes.forEach(function(p) {
                var extra = scenesFor(p);
                if (extra) cell.append(chip(p, extra === true ? null : extra));
            });
            if (!cell.childNodes.length) cell.classList.add('is-empty');
            row.append(cell);
        });
        grid.append(row);
    }

    function section(grid, m, title, note) {
        grid.append(el('div', {className: 'scene-grid-section', role: 'row'}, [
            el('div', {className: 'scene-grid-section-head', role: 'rowheader'}, [
                el('span', {text: title}), note || null])]));
    }

    function render(target) {
        host = target;
        if (typeof paths === 'undefined' || typeof meta === 'undefined') return;
        loadArcs();
        var m = model();
        var scroller = host.querySelector('.scene-grid-scroll');
        var keep = scroller ? [scroller.scrollLeft, scroller.scrollTop] : null;
        var grid = el('div', {className: 'scene-grid', role: 'table', 'aria-label': AI_ON ? 'Storylines, characters and arcs by chapter' : 'Storylines and characters by chapter'});
        grid.style.setProperty('--grid-chapters', String(m.columns.length));

        // Chapters across.
        var head = el('div', {className: 'scene-grid-row scene-grid-colheads', role: 'row'}, [
            el('div', {className: 'scene-grid-corner', role: 'columnheader', text: ''})]);
        m.columns.forEach(function(column, i) {
            var ch = column.chapter, words = column.scenes.reduce(function(n, p) { return n + ((meta[p] && meta[p].words) || 0); }, 0);
            var c = el('div', {className: 'scene-grid-colhead', role: 'columnheader'}, [
                el('span', {className: 'scene-grid-colname', text: chapterLabel(ch), title: chapterLabel(ch)}),
                el('span', {className: 'scene-grid-colcount', text: plural(column.scenes.length, 'scene') + ' · ' + words.toLocaleString() + 'w'})]);
            c.style.setProperty('--chapter-color', 'var(--story-c' + (i % 8) + ')');
            head.append(c);
        });
        grid.append(head);

        if (m.threads.length) {
            section(grid, m, 'Storylines', el('span', {className: 'scene-grid-section-note', text: m.threadKey + ':'}));
            m.threads.forEach(function(t) {
                addRow(grid, m, rowHead(t, Object.keys(m.threadScenes[t]).length), function(p) { return !!m.threadScenes[t][p]; });
            });
        }

        var chosen = chosenCharacters(m);
        if (m.ranked.length) {
            var picker = null;
            var rest = m.ranked.filter(function(n) { return chosen.indexOf(n) === -1; });
            if (rest.length) {
                picker = el('select', {className: 'scene-grid-add', 'aria-label': 'Add a character row'});
                picker.append(el('option', {value: '', text: '+ Character'}));
                rest.forEach(function(n) { picker.append(el('option', {value: n, text: n + ' (' + m.people[n] + ')'})); });
                picker.addEventListener('change', function() {
                    if (!picker.value) return;
                    saveCharacters(chosen.concat([picker.value]));
                    render(host);
                    var again = host.querySelector('.scene-grid-add');
                    if (again) again.focus();
                });
            }
            section(grid, m, 'Characters', picker);
            chosen.forEach(function(name) {
                var actions = [];
                if (!window.PROSEVIEW_STATIC && AI_ON) actions.push(el('button', {type: 'button', className: 'scene-grid-rowbtn',
                    text: 'Make an arc', title: 'Follow ' + name + ' in the Arcs tab, rated scene by scene',
                    onclick: function() { openArcs({a: name}); }}));
                actions.push(el('button', {type: 'button', className: 'scene-grid-rowbtn scene-grid-remove',
                    'aria-label': 'Hide the row for ' + name, title: 'Hide this row', text: '×',
                    onclick: function() {
                        saveCharacters(chosen.filter(function(n) { return n !== name; }));
                        render(host);
                        var again = host.querySelector('.scene-grid-add');
                        if (again) again.focus();
                    }}));
                addRow(grid, m, rowHead(name, m.people[name], actions), function(p) {
                    var here = m.casts[p][name];
                    if (!here) return null;
                    var pov = list(fm(p).pov).indexOf(name) !== -1;
                    return {remote: here === 'remote', pov: pov, tip: pov ? name + ' is the POV' : (here === 'remote' ? name + ' is there by text, call or mention' : '')};
                });
            });
        }

        if (arcs && arcs.length) {
            section(grid, m, 'Arcs', el('span', {className: 'scene-grid-section-note', text: 'The bar shows where each scene sits between the arc’s two ends; ◆ marks a turn'}));
            arcs.forEach(function(a) {
                var byPath = {}, turns = {};
                (a.scenes || []).forEach(function(s) { byPath[s.path] = s; });
                (a.turns || []).forEach(function(t) { turns[t.path] = t.name || 'turn'; });
                var open = el('button', {type: 'button', className: 'scene-grid-rowbtn', text: 'Open',
                    title: 'Open this arc in the Arcs tab', onclick: function() { openArcs({open: a.id}); }});
                addRow(grid, m, rowHead(a.name, (a.scenes || []).length, [open]), function(p) {
                    var s = byPath[p];
                    if (!s) return null;
                    var line = (a.lo && a.hi) ? a.lo + ' → ' + a.hi : '';
                    return {remote: s.presence === 'one', value: typeof s.value === 'number' ? s.value : null, turn: turns[p] || '',
                            tip: (typeof s.value === 'number' ? (a.label || 'Value') + ': ' + s.value + (line ? ' (' + line + ')' : '') : 'Not rated yet')};
                });
            });
        }

        var wrap = el('div', {className: 'scene-grid-scroll', tabindex: '0', 'aria-label': 'Grid: scroll to see every chapter'}, [grid]);
        if (!m.threads.length && !m.ranked.length) {
            wrap = el('p', {className: 'scene-grid-empty', text: 'Nothing to lay out yet. Add a storyline (' + (m.threadKey || 'thread') + ': rabbit) or a characters: list to your scenes’ frontmatter, and each one becomes a row here.'});
        }
        host.replaceChildren(wrap);
        if (keep && wrap.classList.contains('scene-grid-scroll')) { wrap.scrollLeft = keep[0]; wrap.scrollTop = keep[1]; }
        if (typeof pvMarkSideScroll === 'function') pvMarkSideScroll(wrap.classList.contains('scene-grid-scroll') ? wrap : null);
    }

    // The Arcs tab passes its arcs on whenever they change (lazy/arcs.js).
    function setArcs(list) {
        // A reading arc is asked about often; draw again only for a change.
        var same = JSON.stringify(list) === JSON.stringify(arcs);
        arcs = list; arcsAsked = true;
        if (same) return;
        if (host && host.isConnected && host.offsetParent) render(host);
    }

    return {render: render, setArcs: setArcs};
})();
