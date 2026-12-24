// ── Arcs: one relationship or one character, followed across its scenes ──
// Loaded when the Arcs tab opens or a chat shows an arc card. The writer picks
// who an arc follows and what its line measures; an agent rates each shared
// scene. The writer marks the turns, and each turn lists what leads up to it,
// in the Links layout. "What if" happens in chat: its card can draw the change
// on the arc as a dashed line and add the result to a plan.
window.proseviewArcs = (function() {
    var data = null, problem = '', tab = null, timer = null, sizes = null;
    var view = {arc: '', sel: '', turn: '', form: null, leadup: '', naming: null, confirm: '', undo: null};
    var passages = null;
    var whatif = null;        // {arc, spec} drawn on the arc from a chat card
    var chosen = null, catalogs = {};
    var AGENTS = {claude: 'Claude', codex: 'Codex', agy: 'Agy'};
    var SHAPES = [['one', 'One line'], ['each', 'One line each']];

    function el(tag, props, children) {
        var node = document.createElement(tag);
        Object.keys(props || {}).forEach(function(key) {
            if (key === 'text') node.textContent = props[key];
            else if (key.indexOf('on') === 0 || key === 'className' || key === 'value' || key === 'disabled' || key === 'hidden' || key === 'checked') node[key] = props[key];
            else node.setAttribute(key, props[key]);
        });
        (children || []).forEach(function(child) { if (child) node.append(child); });
        return node;
    }
    function svg(tag, attrs, text) {
        var node = document.createElementNS('http://www.w3.org/2000/svg', tag);
        Object.keys(attrs || {}).forEach(function(k) { node.setAttribute(k, attrs[k]); });
        if (text) node.textContent = text;
        return node;
    }
    function button(label, onclick, props) {
        return el('button', Object.assign({type: 'button', className: 'setup-links-btn', text: label, onclick: onclick}, props || {}));
    }
    function plural(n, word) { return n + ' ' + word + (n === 1 ? '' : 's'); }
    function model() { return typeof storyModel !== 'undefined' && storyModel.scenes ? storyModel.scenes : []; }
    function info(path) {
        var known = model().find(function(s) { return s.path === path; });
        if (known) return known;
        var seen = null;
        (data ? data.arcs : []).some(function(a) { seen = a.scenes.find(function(s) { return s.path === path; }); return !!seen; });
        return {path: path, title: seen ? seen.title : path, chapter: ''};
    }
    function folder(path) { return path.indexOf('/') < 0 ? '' : path.slice(0, path.lastIndexOf('/')); }
    function chapterOf(path) { var s = info(path); return s.chapter && typeof _storyChapterLabel === 'function' ? _storyChapterLabel(s.chapter) : folder(path) || 'Book'; }
    function where(path) {
        var at = info(path), list = model().filter(function(s) { return folder(s.path) === folder(path); });
        var n = list.indexOf(at) + 1;
        return chapterOf(path) + (n ? ' · Scene ' + n : '');
    }
    function arc() { return data && data.arcs.find(function(a) { return a.id === view.arc; }); }
    function sceneOf(a, path) { return a.scenes.find(function(s) { return s.path === path; }); }
    function turnOf(a, path) { return a.turns.find(function(t) { return t.path === path; }); }
    function goTo(path, line) { openProsviewFileReference({kind: 'scene', path: path, line: line || 1}); }

    // ── server ──
    function request(action, body) {
        return fetch('/api/arcs' + (action ? '/' + action : ''), action
            ? {method: 'POST', headers: pvHeaders(), body: JSON.stringify(body || {})} : undefined)
            .then(function(r) { return r.json(); }, function() { throw new Error('Could not reach Proseview.'); })
            .then(function(answer) {
                if (!answer.ok) throw new Error(answer.error || 'That did not work. Try again.');
                if (answer.arcs) {
                    data = answer; problem = '';
                    // Outline › Grid shows the arcs too.
                    if (window.proseviewGrid) window.proseviewGrid.setArcs(data.arcs);
                    if (!arc()) view.arc = data.arcs.length ? data.arcs[0].id : '';
                    clearTimeout(timer);
                    if (data.job && data.job.active) timer = setTimeout(refresh, 1500);
                }
                return answer;
            });
    }
    // Overview › Outline › Grid sends a writer here to open an arc or to
    // start one for a character.
    function startFromGrid() {
        var start = null;
        try { start = JSON.parse(sessionStorage.getItem('proseview-arc-start') || 'null'); sessionStorage.removeItem('proseview-arc-start'); } catch (e) {}
        if (!start || !data) return;
        if (start.open && data.arcs.some(function(a) { return a.id === start.open; })) { view.arc = start.open; view.form = null; draw(); return; }
        if (start.a) openForm({a: start.a});
    }
    function refresh() {
        return request().then(draw, function(error) {
            problem = error.message;
            if (data && data.job && data.job.active) timer = setTimeout(refresh, 5000);
            draw();
        });
    }
    function act(action, body) {
        return request(action, body).then(function(answer) { draw(); return answer; }, function(error) { problem = error.message; draw(); return null; });
    }

    // ── who does the work (as in Links) ──
    function using() { return chosen || data.using; }
    function choose(change) { chosen = Object.assign({}, using(), change); drawHead(); redrawForm(); }
    // The form keeps its focused control through a redraw.
    function redrawForm() {
        if (!view.form) return;
        var label = document.activeElement && tab.body.contains(document.activeElement) && document.activeElement.getAttribute('aria-label');
        drawBody();
        var again = label && tab.body.querySelector('[aria-label="' + label + '"]');
        if (again) again.focus();
    }
    function capital(w) { return w.charAt(0).toUpperCase() + w.slice(1); }
    function catalog(agent) {
        if (catalogs[agent] === undefined) {
            catalogs[agent] = null;
            fetch('/api/discuss/models', {method: 'POST', headers: pvHeaders(), body: JSON.stringify({agent: agent})})
                .then(function(r) { return r.json(); }).then(function(a) { catalogs[agent] = a.catalog || {}; }, function() { catalogs[agent] = {}; })
                .then(function() { if (data) { drawHead(); redrawForm(); } });
        }
        return catalogs[agent] || {};
    }
    function select(label, value, options, change) {
        if (!options.some(function(o) { return o[0] === value; })) options.push([value, value]);
        var node = el('select', {'aria-label': label, title: label, onchange: function() { change(node.value); }},
            options.map(function(o) { return el('option', {value: o[0], text: o[1]}); }));
        node.value = value;
        return node;
    }
    function workers() {
        var now = using(), list = catalog(now.agent), own = list.default || {}, models = list.models || [];
        var row = models.find(function(m) { return m.id === (now.model || own.model); });
        var efforts = row && row.efforts.length ? row.efforts.map(function(e) { return e.id; }) : ['low', 'medium', 'high'];
        var usual = now.model ? row && row.default_effort : own.effort;
        return el('div', {className: 'links-workers'}, [el('span', {className: 'setup-links-muted', text: 'Read with'}),
            select('Agent', now.agent, Object.keys(AGENTS).map(function(a) { return [a, AGENTS[a]]; }), function(v) { choose({agent: v, model: '', effort: ''}); }),
            select('Model', now.model, [['', 'Default model' + (own.label ? ' (' + own.label + ')' : '')]].concat(models.map(function(m) { return [m.id, m.label]; })), function(v) { choose({model: v, effort: ''}); }),
            select('Effort', now.effort, [['', 'Default effort' + (usual ? ' (' + usual + ')' : '')]].concat(efforts.map(function(e) { return [e, capital(e) + ' effort']; })), function(v) { choose({effort: v}); })]);
    }
    function run(a) { act('run', {id: a.id, using: using()}).then(function(ok) { if (ok) chosen = null; }); }

    // ── the head: which arc, and reading it ──
    var STAGES = {read: 'Reading scenes', leadups: 'Finding lead-ups'};
    function progress(job) {
        tab.root.style.setProperty('--links-sweep-at', -(Date.now() % 2400) + 'ms');
        return el('div', {className: 'links-run'}, [
            el('div', {className: 'setup-links-bar'}, [
                el('b', {className: 'links-sweep', role: 'status', text: (STAGES[job.stage] || 'Working') + (job.total ? ' · ' + job.done + ' of ' + job.total : '') + (job.found ? ' · ' + job.found + ' lead-ups' : '')}),
                button('Stop', function() { act('stop'); })]),
            el('div', {className: 'links-doing', 'aria-hidden': 'true'}, (job.doing || []).map(function(t) { return el('div', {}, [el('span', {className: 'links-sweep', text: t + '…'})]); })),
            job.recent && job.recent.length ? el('div', {className: 'setup-links-muted', text: 'Just read: ' + job.recent.slice().reverse().join(' · ')}) : null
        ]);
    }
    function drawHead() {
        if (!tab || !tab.root.isConnected) return;
        var kids = [problem ? el('p', {className: 'setup-links-error', role: 'alert', text: problem}) : null];
        if (!data) kids.push(problem ? button('Try again', refresh) : el('div', {className: 'analysis-skeleton', 'aria-hidden': 'true'}));
        else {
            var a = arc(), job = data.job;
            var picker = data.arcs.length > 1 ? select('Arc', view.arc, data.arcs.map(function(x) { return [x.id, x.name + ' · ' + x.label]; }),
                function(v) { view.arc = v; view.sel = view.turn = view.leadup = ''; view.confirm = ''; drawBody(); drawHead(); }) : null;
            var todo = a && !(job && job.active) ? a.pending.length + a.unchecked.length : 0;
            kids.push(el('div', {className: 'setup-links-bar arcs-toolbar'}, [
                a ? el('span', {className: 'arcs-toolbar-name'}, [picker || el('b', {text: a.name + ' · ' + a.label}),
                    el('span', {className: 'setup-links-muted', text: plural(a.scenes.length, 'scene') + ' from frontmatter'})])
                    : el('span', {text: 'Follow a relationship or a character across the scenes they share.'}),
                el('span', {className: 'setup-links-actions'}, [
                    todo ? button(a.scenes.some(function(s) { return s.value !== undefined; }) ? 'Update' : 'Read the scenes', function() { run(a); }, {className: 'setup-links-btn is-primary', 'data-key': 'update'}) : null,
                    data.arcs.length ? button('New arc', function() { openForm({}); }, {'data-key': 'new'}) : null,
                    a ? deleteControl(a) : null])]));
            if (job && job.active) kids.push(progress(job));
            else if (a) {
                var note = job && job.arc === a.id && job.error ? 'Reading stopped: ' + job.error
                    : job && job.arc === a.id && job.stopped ? 'Stopped. Scenes already read are kept.'
                    : job && job.arc === a.id && job.failed ? plural(job.failed, 'request') + ' failed. Update to try again.' : '';
                if (todo) {
                    kids.push(el('div', {className: 'arcs-todo'}, [
                        el('span', {className: 'setup-links-muted', text: [a.pending.length ? plural(a.pending.length, 'scene') + ' to read' : '', a.unchecked.length ? plural(a.unchecked.length, 'turn') + ' to check for lead-ups' : ''].filter(Boolean).join(' · ') + '. Read with:'}),
                        workers()]));
                }
                if (note) kids.push(el('p', {className: 'setup-links-error', text: note}));
            }
        }
        var active = document.activeElement, label = active && tab.head.contains(active) && active.getAttribute('aria-label');
        tab.head.replaceChildren.apply(tab.head, kids.filter(Boolean));
        if (label) { var again = tab.head.querySelector('[aria-label="' + label + '"]'); if (again) again.focus({preventScroll: true}); }
    }

    // ── a new arc ──
    function measure(id) { return data.measures.find(function(m) { return m.id === id; }) || data.measures[0]; }
    // As _short() in arcs.py, which names the ends when the form leaves them out.
    function fill(text, f) {
        var short = function(n) { return /^(Professor|Dr\.) /.test(n) ? n.split(' ').slice(-1)[0] : n; };
        return text.replace('{a}', short(f.a)).replace('{b}', short(f.b || ''));
    }
    function openForm(start) {
        var f = Object.assign({a: '', b: '', measure: '', label: '', lo: '', hi: '', shape: '', error: '', busy: ''}, start);
        if (!f.a && data.cast.length) f.a = data.cast[0].name;
        setMeasure(f, f.measure || (f.b ? 'close' : 'want'));
        view.form = f; view.leadup = '';
        drawBody();
        var first = tab.body.querySelector('.arcs-form select');
        if (first) first.focus();
    }
    function setMeasure(f, id) {
        var m = measure(id);
        if (m.pair && !f.b) m = measure('want');
        f.measure = m.id;
        f.lo = m.id === 'custom' ? '' : fill(m.lo, f);
        f.hi = m.id === 'custom' ? '' : fill(m.hi, f);
        f.shape = m.shape;
    }
    function closeForm() {
        view.form = null; drawBody();
        var back = tab.root.querySelector('[data-key="new"]') || tab.body.querySelector('button');
        if (back) back.focus();
    }
    function submitForm() {
        var f = view.form;
        f.busy = 'Creating…'; f.error = ''; drawBody();
        request('edit', Object.assign({action: 'create'}, f)).then(function(answer) {
            view.form = null; view.arc = answer.id; view.sel = view.turn = '';
            draw();
            var made = arc();
            if (made) run(made);
        }, function(error) { f.busy = ''; f.error = error.message; drawBody(); });
    }
    function suggestEnds() {
        var f = view.form;
        f.busy = 'Suggesting ends…'; f.error = ''; drawBody();
        request('ends', {label: f.label, a: f.a, b: f.b, using: using()}).then(function(answer) {
            f.busy = ''; f.lo = answer.lo || f.lo; f.hi = answer.hi || f.hi; f.shape = answer.shape || f.shape; f.suggested = true; drawBody();
        }, function(error) { f.busy = ''; f.error = error.message; drawBody(); });
    }
    function form() {
        var f = view.form, m = measure(f.measure);
        function field(label, node, note) { return el('label', {}, [el('span', {text: label}), node, note ? el('span', {className: 'setup-links-muted', text: note}) : null]); }
        function input(name, label, props) {
            var node = el('input', Object.assign({type: 'text', value: f[name], 'aria-label': label, oninput: function() { f[name] = node.value; if (name === 'label') f.suggested = false; }}, props || {}));
            return node;
        }
        var names = data.cast.map(function(c) { return [c.name, c.name + ' (' + plural(c.scenes, 'scene') + ')']; });
        var measures = data.measures.filter(function(x) { return x.pair === !!f.b || x.id === 'custom'; });
        var preview = el('div', {className: 'arcs-shape-preview'}, [shapePreview(f), el('span', {className: 'setup-links-muted', text: SHAPE_NOTES[f.shape] || ''})]);
        var node = el('form', {className: 'setup-links-form arcs-form', onsubmit: function(e) { e.preventDefault(); submitForm(); }}, [
            el('div', {className: 'arcs-form-row'}, [
                field('Follow', select('Follow', f.a, names.slice(), function(v) { f.a = v; if (f.b === v) f.b = ''; setMeasure(f, f.measure); drawBody(); })),
                field('and', select('And', f.b, [['', 'No one: this character alone']].concat(names.filter(function(n) { return n[0] !== f.a; })), function(v) { f.b = v; setMeasure(f, v ? 'close' : 'want'); drawBody(); }))]),
            field('The line measures', select('The line measures', f.measure, measures.map(function(x) { return [x.id, x.name]; }), function(v) { setMeasure(f, v); drawBody(); }),
                m.id === 'custom' ? '' : m.guide),
            m.id === 'custom' ? el('div', {className: 'arcs-form-row'}, [
                field('In your words, what goes up and down', input('label', 'In your words', {maxlength: '160', placeholder: 'how much she trusts him'})),
                button('Suggest ends', suggestEnds, {disabled: !!f.busy})]) : null,
            el('div', {className: 'arcs-form-row'}, [
                field('Top end', input('hi', 'Top end', {maxlength: '60'})),
                field('Bottom end', input('lo', 'Bottom end', {maxlength: '60'})),
                f.b ? field('Lines', select('Lines', f.shape, SHAPES, function(v) { f.shape = v; drawBody(); })) : null]),
            f.suggested ? el('p', {className: 'setup-links-muted', text: 'Ends suggested from your line. Change them if they are not how you see it.'}) : null,
            preview,
            el('p', {className: 'setup-links-muted', text: 'Names and scene counts come from each scene\u2019s frontmatter characters: list. ' + AGENTS[using().agent] + ' reads each scene they share and places it on the line, with the words it rests on. You mark the turns.'}),
            workers(),
            f.error ? el('p', {className: 'setup-links-error', role: 'alert', text: f.error}) : null,
            el('div', {className: 'setup-links-actions'}, [
                button(f.busy || 'Find and draw', null, {type: 'submit', className: 'setup-links-btn is-primary', disabled: !!f.busy, title: '⌘↵'}),
                button('Cancel', closeForm)])
        ]);
        node.addEventListener('keydown', function(e) {
            if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); closeForm(); }
            else if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) { e.preventDefault(); e.stopPropagation(); submitForm(); }
        });
        return node;
    }
    var SHAPE_NOTES = {
        one: 'One line from the bottom end to the top end.',
        each: 'A line for each of them, so a gap between them shows.'
    };
    // A small sample of the chosen shape, labelled with the ends as written.
    function shapePreview(f) {
        var s = svg('svg', {viewBox: '-50 0 470 76', class: 'arcs-shape', 'aria-hidden': 'true'});
        var d = 'M110 58 C150 56 175 12 215 14 S285 66 330 52 S390 30 410 26';
        if (f.shape === 'two') {
            shadeSides(s, d + ' L410 38 L110 38 Z', 38, 'shape', 0, 420, 76);
            s.append(svg('line', {x1: 110, x2: 410, y1: 38, y2: 38, class: 'arcs-even'}));
            s.append(svg('text', {x: -50, y: 42, class: 'arcs-axis'}, 'even'));
        }
        s.append(svg('text', {x: -50, y: 12, class: 'arcs-axis'}, short(f.hi || 'top end')));
        s.append(svg('text', {x: -50, y: 72, class: 'arcs-axis'}, short(f.lo || 'bottom end')));
        if (f.shape === 'each') {
            s.append(svg('path', {d: d, class: 'arcs-line'}));
            s.append(svg('path', {d: 'M110 44 C160 40 190 34 230 40 S300 24 340 30 S390 46 410 50', class: 'arcs-line is-b'}));
            s.append(svg('text', {x: 414, y: 26, class: 'arcs-axis'}, f.a || ''));
            s.append(svg('text', {x: 414, y: 54, class: 'arcs-axis'}, f.b || ''));
        } else s.append(svg('path', {d: d, class: 'arcs-line'}));
        return s;
    }
    function short(text) { return text.length > 24 ? text.slice(0, 23) + '\u2026' : text; }
    // For a two-sided line: the area between the line and "even", tinted by side.
    function shadeSides(s, area, mid, id, x0, w, h) {
        var defs = svg('defs');
        defs.append(svg('clipPath', {id: id + '-hi'}, null));
        defs.lastChild.append(svg('rect', {x: x0, y: 0, width: w, height: mid}));
        defs.append(svg('clipPath', {id: id + '-lo'}, null));
        defs.lastChild.append(svg('rect', {x: x0, y: mid, width: w, height: h - mid}));
        s.append(defs);
        s.append(svg('path', {d: area, class: 'arcs-side is-hi', 'clip-path': 'url(#' + id + '-hi)'}));
        s.append(svg('path', {d: area, class: 'arcs-side is-lo', 'clip-path': 'url(#' + id + '-lo)'}));
    }
    function empty() {
        var kids = [el('h2', {className: 'links-what', text: 'No arcs yet'}),
            el('p', {className: 'setup-links-muted', text: 'An arc follows two characters, or one, through the scenes they share. Who is in a scene comes from the characters: list in its frontmatter, so a scene that does not list them is left out. These pairs are listed together in the most scenes.'})];
        data.suggestions.forEach(function(s) {
            kids.push(el('div', {className: 'arcs-suggest'}, [
                el('span', {}, [el('b', {text: s.a + ' and ' + s.b}), el('span', {className: 'setup-links-muted', text: ' ' + plural(s.scenes, 'scene') + (s.remote ? ', ' + s.remote + ' apart (by text, email or phone)' : '')})]),
                button('Follow', function() { openForm({a: s.a, b: s.b}); })]));
        });
        kids.push(button('+ Add your own arc', function() { openForm({}); }, {className: 'setup-links-btn is-primary'}));
        if (!data.cast.length) kids.push(el('p', {className: 'setup-links-muted', text: 'No scene lists its characters yet. Add a characters: list to each scene\u2019s frontmatter, then come back to follow them here.'}));
        return el('div', {className: 'arcs-empty'}, kids);
    }

    // ── the line ──
    // W follows the space the chart has, so its labels stay the size of the page text at any width.
    var W = 1080, H = 300, TOP = 44, BOTTOM = 264;
    function fitWidth() { var w = tab && tab.body.clientWidth; return w ? Math.round(Math.max(420, Math.min(1120, w))) : W; }
    function y(v) { return BOTTOM - (BOTTOM - TOP) * v / 100; }
    function hueAt(v) { return Math.round(250 + Math.max(0, Math.min(100, v)) * 1.35) % 360; }
    function layout(a) {
        var xs = {}, x = 70, last = null, step = Math.max(24, Math.min(48, (W - 140) / Math.max(1, a.scenes.length)));
        a.scenes.forEach(function(s) {
            if (last !== null && folder(s.path) !== last) x += step * 0.7;
            xs[s.path] = x; last = folder(s.path); x += step;
        });
        var scale = x > W - 50 ? (W - 120) / (x - 70) : 1;
        Object.keys(xs).forEach(function(p) { xs[p] = 70 + (xs[p] - 70) * scale; });
        return xs;
    }
    function path(points) {
        return points.map(function(p, i) { return (i ? 'L' : 'M') + p[0].toFixed(1) + ' ' + y(p[1]).toFixed(1); }).join(' ');
    }
    function chart(a) {
        var xs = layout(a), s = svg('svg', {viewBox: '0 0 ' + W + ' ' + H, class: 'arcs-chart', role: 'img', 'aria-label': a.name + ': ' + a.label + ', scene by scene'});
        // chapter bands
        var bands = {};
        a.scenes.forEach(function(sc) { var f = folder(sc.path); (bands[f] = bands[f] || []).push(xs[sc.path]); });
        Object.keys(bands).forEach(function(f, i) {
            var lo = Math.min.apply(null, bands[f]) - 12, hi = Math.max.apply(null, bands[f]) + 12;
            if (i % 2 === 0) s.append(svg('rect', {x: lo, y: TOP - 8, width: hi - lo, height: BOTTOM - TOP + 16, class: 'arcs-band'}));
            s.append(svg('text', {x: (lo + hi) / 2, y: H - 10, class: 'arcs-axis', 'text-anchor': 'middle'}, chapterOf(a.scenes.find(function(sc) { return folder(sc.path) === f; }).path).replace(/^Chapter /, 'Ch ')));
        });
        s.append(svg('text', {x: 8, y: TOP + 4, class: 'arcs-axis'}, a.hi));
        s.append(svg('text', {x: 8, y: BOTTOM, class: 'arcs-axis'}, a.lo));
        var rated = a.scenes.filter(function(sc) { return sc.value !== undefined && !sc.sketch; });
        if (a.shape === 'two') {
            if (rated.length > 1) {
                var pts = rated.map(function(sc) { return [xs[sc.path], sc.value]; });
                shadeSides(s, path(pts) + ' L' + pts[pts.length - 1][0] + ' ' + y(50) + ' L' + pts[0][0] + ' ' + y(50) + ' Z', y(50), 'arc-' + a.id, 0, W, H);
            }
            s.append(svg('line', {x1: 60, x2: W - 20, y1: y(50), y2: y(50), class: 'arcs-even'}));
            s.append(svg('text', {x: 8, y: y(50) + 4, class: 'arcs-axis'}, 'even'));
        }
        var showWi = whatif && whatif.arc === a.id;
        // The line shifts from a cool blue at the bottom end to a warm rose at the top, so how high a scene sits reads by color too.
        var grad = svg('linearGradient', {id: 'arc-grad-' + a.id, gradientUnits: 'userSpaceOnUse', x1: 0, x2: 0, y1: BOTTOM, y2: TOP});
        [0, 50, 100].forEach(function(v) { grad.append(svg('stop', {offset: v + '%', style: 'stop-color: oklch(var(--links-tone) ' + hueAt(v) + ')'})); });
        var defs = svg('defs'); defs.append(grad); s.append(defs);
        s.append(svg('path', {d: path(rated.map(function(sc) { return [xs[sc.path], sc.value]; })), class: 'arcs-line', style: 'stroke: url(#arc-grad-' + a.id + ')'}));
        if (a.shape === 'each') {
            var both = rated.filter(function(sc) { return sc.value_b !== undefined; });
            s.append(svg('path', {d: path(both.map(function(sc) { return [xs[sc.path], sc.value_b]; })), class: 'arcs-line is-b'}));
        }
        if (showWi) drawWhatif(s, a, xs, rated);
        // A label too close to the one before it goes up a row.
        var lastEnd = -1e9, row = 0;
        a.turns.forEach(function(t) {
            var x = xs[t.path];
            if (x === undefined) return;
            var half = t.name.length * 3.6;
            row = x - half < lastEnd + 8 ? (row + 1) % 2 : 0;
            lastEnd = x + half;
            s.append(svg('line', {x1: x, x2: x, y1: TOP - 14 - row * 16, y2: BOTTOM, class: 'arcs-turn' + (t.path === view.turn ? ' is-on' : '')}));
            s.append(svg('text', {x: x, y: TOP - 18 - row * 16, class: 'arcs-turn-label', 'text-anchor': 'middle'}, t.name));
        });
        return s;
    }
    function drawWhatif(s, a, xs, rated) {
        var spec = whatif.spec, change = {}, extra = [];
        (spec.points || []).forEach(function(p) {
            if (p.path && xs[p.path] !== undefined) change[p.path] = p.value;
            else if (p.after && xs[p.after] !== undefined) extra.push({x: xs[p.after] + 14, value: p.value, title: p.title || 'New beat', after: p.after});
        });
        // Only the stretch that changes is drawn, from the scene before it to the one after.
        var pts = [], moved = [];
        rated.forEach(function(sc) {
            if (change[sc.path] !== undefined) moved.push(pts.length);
            pts.push([xs[sc.path], change[sc.path] !== undefined ? change[sc.path] : sc.value]);
            extra.filter(function(e) { return e.after === sc.path; }).forEach(function(e) { moved.push(pts.length); pts.push([e.x, e.value]); });
        });
        if (moved.length) s.append(svg('path', {d: path(pts.slice(Math.max(0, moved[0] - 1), moved[moved.length - 1] + 2)), class: 'arcs-line is-whatif'}));
        extra.forEach(function(e) {
            s.append(svg('circle', {cx: e.x, cy: y(e.value), r: 6, class: 'arcs-ghost'}));
            s.append(svg('text', {x: e.x, y: y(e.value) - 12, class: 'arcs-ghost-label', 'text-anchor': 'middle'}, e.title));
        });
    }
    // Dots are buttons over the chart, so they take focus and a click.
    function dots(a) {
        var xs = layout(a), host = el('div', {className: 'arcs-dots'});
        a.scenes.forEach(function(sc) {
            var rated = sc.value !== undefined, t = turnOf(a, sc.path);
            var label = sc.title + ', ' + where(sc.path) + (rated ? ': ' + sc.value + (a.shape === 'each' && sc.value_b !== undefined ? ' and ' + sc.value_b : '') : sc.sketch ? ': a sketch, not read' : ': not read yet') + (t ? '. Turn: ' + t.name : '');
            host.append(el('button', {type: 'button', className: 'arcs-dot' + (sc.presence === 'one' ? ' is-apart' : '') + (rated ? '' : ' is-unread') + (sc.stale ? ' is-stale' : '') + (t ? ' is-turn' : '') + (view.sel === sc.path ? ' is-on' : '') + (sc.source === 'writer' ? ' is-yours' : ''),
                style: 'left:' + (xs[sc.path] / W * 100) + '%;top:' + (y(rated ? sc.value : 50) / H * 100) + '%' + (rated ? ';--arcs-dot: oklch(var(--links-tone) ' + hueAt(sc.value) + ')' : ''), 'aria-label': label, title: label, 'aria-pressed': String(view.sel === sc.path), 'data-key': 'dot:' + sc.path,
                onclick: function() { view.sel = view.sel === sc.path ? '' : sc.path; view.naming = null; if (t) { view.turn = sc.path; view.leadup = ''; } drawBody(); refocus('dot:' + sc.path); }}));
        });
        return host;
    }
    // What each kind of dot means; only kinds this arc has are listed.
    function legend(a) {
        var has = function(test) { return a.scenes.some(test); };
        var items = [['', 'Both there in person', true],
            ['is-apart', 'One of them only by text, email or phone', has(function(s) { return s.presence === 'one'; })],
            ['is-unread', 'Not placed yet: a sketch, or not read', has(function(s) { return s.value === undefined; })],
            ['is-turn', 'A turn you marked', a.turns.length > 0],
            ['is-yours', 'A value you set', has(function(s) { return s.source === 'writer'; })]];
        return el('div', {className: 'arcs-legend', 'aria-label': 'What the dots mean'}, items.filter(function(i) { return i[2]; }).map(function(i) {
            return el('span', {}, [el('span', {className: 'arcs-dot is-key ' + i[0], 'aria-hidden': 'true'}), i[1]]);
        }).concat([el('span', {className: 'arcs-legend-note', text: 'Heights are the agent\u2019s reading, not a measurement'})]));
    }
    // What to do with an arc, in order; each step shows as done once it is.
    function steps(a) {
        var checked = a.turns.length && a.turns.every(function(t) { return t.checked; });
        var items = [
            [!!view.sel, 'Click a dot', 'to see why the scene sits there, and read it'],
            [a.turns.length > 0, 'Mark a turn', 'on a scene where things change between them'],
            [!!checked, 'Update', 'to find what earlier scenes lead up to each turn'],
            [false, 'Ask \u201cwhat if\u2026\u201d in chat', 'to try a change on the line before you write it']];
        return el('ol', {className: 'arcs-steps', 'aria-label': 'What you can do'}, items.map(function(i, n) {
            return el('li', {className: i[0] ? 'is-done' : ''}, [el('span', {className: 'arcs-step-num', 'aria-hidden': 'true', text: i[0] ? '\u2713' : String(n + 1)}),
                el('span', {}, [el('b', {text: i[1]}), ' ' + i[2]]), i[0] ? el('span', {className: 'sr-only', text: ' (done)'}) : null]);
        }));
    }
    function selected(a) {
        var sc = sceneOf(a, view.sel);
        if (!sc) return null;
        var t = turnOf(a, sc.path);
        var markRow = view.naming === sc.path ? namingForm(a, sc) : el('span', {className: 'setup-links-actions'}, [
            sc.line ? button('Go to', function() { goTo(sc.path, sc.line); }, {'aria-label': 'Go to this quote in ' + sc.title}) : button('Open scene', function() { goTo(sc.path); }),
            t ? button('Unmark turn', function() { act('edit', {action: 'turn', id: a.id, path: sc.path, name: ''}); view.turn = ''; }, {'data-key': 'mark'})
                : button('Mark as turn', function() { view.naming = sc.path; drawBody(); var i = tab.body.querySelector('.arcs-naming input'); if (i) i.focus(); }, {'data-key': 'mark'})]);
        return el('div', {className: 'arcs-selected'}, [
            el('div', {className: 'setup-links-bar'}, [
                el('span', {}, [el('b', {text: sc.title}), el('span', {className: 'setup-links-muted', text: ' ' + where(sc.path)
                    + (sc.value !== undefined ? ' · ' + sc.value + (a.shape === 'each' && sc.value_b !== undefined ? ' / ' + sc.value_b : '') : '')
                    + (sc.source === 'writer' ? ' · yours' : sc.confidence !== undefined ? ' · ' + sc.confidence + '% confidence' : '')
                    + (sc.presence === 'one' ? ' · one of them is not there in person' : '') + (sc.stale ? ' · changed since it was read' : '')})]),
                markRow]),
            sc.reason ? el('span', {className: 'links-reason', text: sc.reason}) : el('span', {className: 'setup-links-muted', text: sc.sketch ? 'A sketch: there is no prose to read yet.' : 'Not read yet. Update to place it on the line.'}),
            sc.quote ? el('blockquote', {className: 'arcs-quote', text: sc.quote}) : null,
            scenePane(a, sc)
        ]);
    }
    // The scene itself, opened at the words its value rests on, as in Links.
    var sceneText = null;
    function scenePane(a, sc) {
        var key = a.id + ' ' + sc.path + ' ' + (sc.quote || '');
        if (!sceneText || sceneText.key !== key) {
            sceneText = {key: key, paragraphs: null, error: ''};
            fetch('/api/arcs/scene?arc=' + encodeURIComponent(a.id) + '&path=' + encodeURIComponent(sc.path)).then(function(r) { return r.json(); }, function() { throw new Error('Could not reach Proseview.'); }).then(function(answer) {
                if (!answer.ok) throw new Error(answer.error || 'The scene could not be read.');
                if (sceneText && sceneText.key === key) sceneText.paragraphs = answer.paragraphs;
            }).catch(function(e) {
                if (sceneText && sceneText.key === key) sceneText.error = e.message;
            }).then(function() {
                var host = sceneText && sceneText.key === key && tab.body.querySelector('.arcs-scene-text');
                if (host) host.replaceWith(scenePane(a, sc));
            });
        }
        if (sceneText.error) return el('div', {className: 'setup-links-bar arcs-scene-text'}, [
            el('span', {className: 'setup-links-error', role: 'alert', text: sceneText.error}),
            button('Try again', function() {
                sceneText = null;
                tab.body.querySelector('.arcs-scene-text').replaceWith(scenePane(a, sc));
            })]);
        if (!sceneText.paragraphs) return el('div', {className: 'analysis-skeleton arcs-scene-text', 'aria-hidden': 'true'});
        if (!sceneText.paragraphs.length) return el('span', {className: 'arcs-scene-text', hidden: true});
        var prose = el('div', {className: 'links-prose arcs-scene-text', tabindex: '0', role: 'group', 'aria-label': 'Text of ' + sc.title}, sceneText.paragraphs.map(function(p) {
            return p.mark ? el('p', {}, [p.text.slice(0, p.mark[0]), el('mark', {text: p.text.slice(p.mark[0], p.mark[1])}), p.text.slice(p.mark[1])]) : el('p', {text: p.text});
        }));
        setTimeout(function() {
            var m = prose.querySelector('mark');
            if (m) prose.scrollTop += m.getBoundingClientRect().top - prose.getBoundingClientRect().top - prose.clientHeight / 3;
        });
        return prose;
    }
    function namingForm(a, sc) {
        var input = el('input', {type: 'text', maxlength: '80', 'aria-label': 'Name this turn', placeholder: 'Name this turn, like “He cheats”'});
        function done() { view.naming = null; drawBody(); refocus('mark'); }
        function save() {
            if (!input.value.trim()) return;
            act('edit', {action: 'turn', id: a.id, path: sc.path, name: input.value}).then(function(ok) { if (ok) { view.naming = null; view.turn = sc.path; drawBody(); } });
        }
        var f = el('form', {className: 'arcs-naming setup-links-actions', onsubmit: function(e) { e.preventDefault(); save(); }}, [input, button('Mark', null, {type: 'submit', className: 'setup-links-btn is-primary'}), button('Cancel', done)]);
        f.addEventListener('keydown', function(e) { if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); done(); } });
        return f;
    }
    function turnChips(a) {
        if (!a.turns.length) return null;
        return el('div', {className: 'scene-view-switch arcs-turns', role: 'group', 'aria-label': 'Turns'}, a.turns.map(function(t) {
            return el('button', {type: 'button', className: 'scene-view-btn', 'aria-pressed': String(view.turn === t.path), 'data-key': 'turn:' + t.path,
                onclick: function() { view.turn = view.turn === t.path ? '' : t.path; view.sel = t.path; view.leadup = ''; drawBody(); refocus('turn:' + t.path); }},
                [t.name + ' ', el('span', {className: 'links-kind-count', text: String(t.leadups.length)})]);
        }));
    }

    // ── what leads up to a turn ──
    var READING = 'An opinion, not a test. The agent asks whose choice the turn is, whether that person has a reason inside the story or only pushes on the day, and whether it is prepared before the last few scenes. It can differ between runs, so read its reason and the lead-ups.';
    function leadupMap(a) {
        var t = turnOf(a, view.turn);
        if (!t) return null;
        var head = el('div', {className: 'setup-links-bar'}, [
            el('span', {}, [el('b', {text: 'What leads up to “' + t.name + '”'}), el('span', {className: 'setup-links-muted', text: ' ' + info(t.path).title + ' · ' + where(t.path)})]),
            view.undo ? el('span', {className: 'setup-links-undo', role: 'status'}, [el('span', {text: 'Removed “' + view.undo.what + '”.'}),
                button('Undo', function() { var id = view.undo.id; view.undo = null; act('edit', {action: 'restore', id: a.id, leadup: id}); })]) : null]);
        var flag = t.flag && t.flag.title ? el('div', {className: 'arcs-reading'}, [
            t.flag.text ? el('p', {className: 'links-reason', text: t.flag.text}) : null,
            el('span', {className: 'setup-links-muted'}, ['The agent\u2019s reading: ', t.flag.title.charAt(0).toLowerCase() + t.flag.title.slice(1) + ' ',
                el('span', {className: 'info-tip', tabindex: '0', role: 'img', 'aria-label': READING, 'data-tip': READING, text: 'i'})])]) : null;
        if (!t.checked && !t.leadups.length) return el('div', {className: 'arcs-leadups'}, [head, el('p', {className: 'setup-links-muted', text: 'Not checked yet. Update to find what leads up to this turn.'})]);
        if (!t.leadups.length) return el('div', {className: 'arcs-leadups'}, [head, flag]);
        var left = {}, color = {};
        t.leadups.forEach(function(l, i) { (left[l.from.path] = left[l.from.path] || []).push(l); });
        Object.keys(left).forEach(function(p, i) { color[p] = '--scene-hue: ' + ((250 + i * 150) % 360) + '; --link-hue: ' + ((250 + i * 150) % 360); });
        var col1 = el('div', {className: 'links-col'}, [el('div', {className: 'bm-arcs-colhead', text: 'Earlier'})].concat(Object.keys(left).map(function(p) {
            return el('div', {className: 'links-scene', style: color[p], 'data-path': p}, [
                el('div', {className: 'links-scene-head'}, [el('span', {className: 'links-scene-title', text: info(p).title}), el('span', {className: 'setup-links-muted', text: where(p)})])]
                .concat(left[p].map(function(l) { return quoteButton(a, t, l, 'from', color[p]); })));
        })));
        var col2 = el('div', {className: 'links-col'}, [el('div', {className: 'bm-arcs-colhead', text: 'The turn'}),
            el('div', {className: 'links-scene', style: '--scene-hue: 25'}, [
                el('div', {className: 'links-scene-head'}, [el('span', {className: 'links-scene-title', text: info(t.path).title}), el('span', {className: 'setup-links-muted', text: where(t.path)})])]
                .concat(t.leadups.map(function(l) { return quoteButton(a, t, l, 'to', color[l.from.path]); })))]);
        var map = el('div', {className: 'links-map'}, [col1, el('div', {className: 'links-arrows'}), col2]);
        ['mouseover', 'focusin'].forEach(function(n) { map.addEventListener(n, function(e) { var q = e.target.closest('[data-id]'); lightUp(q && q.dataset.id); }); });
        ['mouseleave', 'focusout'].forEach(function(n) { map.addEventListener(n, function() { lightUp(''); }); });
        return el('div', {className: 'arcs-leadups'}, [head, flag, el('div', {className: 'links-why'}, [el('span', {className: 'setup-links-muted', text: 'Select a quote to read both scenes side by side. Lead-ups from Links are marked.'})]), map]);
    }
    function quoteButton(a, t, l, side, color) {
        return el('button', {type: 'button', className: 'links-quote', style: color, 'data-id': l.id, 'data-side': side, 'data-key': side + ':' + l.id,
            onclick: function() { view.leadup = l.id; passages = null; drawBody(); }}, [el('span', {text: l[side].quote}),
            side === 'to' ? el('span', {className: 'links-mark'}, [l.kind === 'echo' ? el('span', {className: 'links-tag', text: 'Echo'}) : null,
                l.source === 'links' ? el('span', {className: 'links-tag', text: 'Links'}) : null, l.confidence !== undefined && l.confidence !== null ? l.confidence + '%' : '']) : null]);
    }
    function lightUp(id) {
        var map = tab.body.querySelector('.arcs-leadups .links-map'), box = tab.body.querySelector('.arcs-leadups .links-why'), a = arc(), t = a && turnOf(a, view.turn);
        if (!map || !t) return;
        map.classList.toggle('is-lit', !!id);
        map.querySelectorAll('[data-id]').forEach(function(n) { n.classList.toggle('is-on', n.dataset.id === id); });
        var l = t.leadups.find(function(x) { return x.id === id; });
        if (box) box.replaceChildren.apply(box, l ? [el('span', {className: 'links-why-head'}, [l.kind === 'echo' ? el('span', {className: 'links-tag', text: 'Echo'}) : null, el('b', {text: l.what}),
            l.confidence !== undefined && l.confidence !== null ? el('span', {className: 'setup-links-muted', text: l.confidence + '% confidence'}) : null]), l.reason ? el('span', {className: 'links-reason', text: l.reason}) : null].filter(Boolean)
            : [el('span', {className: 'setup-links-muted', text: 'Select a quote to read both scenes side by side. Lead-ups from Links are marked.'})]);
    }
    function arrows() {
        var host = tab && tab.body.querySelector('.links-arrows');
        if (!host || !tab.body.offsetParent) return;
        var box = host.getBoundingClientRect(), w = box.width, out = '';
        var pairs = [];
        if (view.leadup) {
            var a = tab.body.querySelector('[data-end="from"] mark'), b = tab.body.querySelector('[data-end="to"] mark');
            if (a && b) pairs.push([a, b, view.leadup]);
        } else {
            tab.body.querySelectorAll('.links-quote[data-side="from"]').forEach(function(q) {
                var to = tab.body.querySelector('.links-quote[data-side="to"][data-id="' + q.dataset.id + '"]');
                if (to) pairs.push([q, to, q.dataset.id, q.getAttribute('style')]);
            });
        }
        pairs.forEach(function(p) {
            var r1 = p[0].getBoundingClientRect(), r2 = p[1].getBoundingClientRect();
            var y1 = r1.top + r1.height / 2 - box.top, y2 = r2.top + r2.height / 2 - box.top;
            var d = 'M0 ' + y1 + ' C' + w / 2 + ' ' + y1 + ' ' + w / 2 + ' ' + y2 + ' ' + (w - 8) + ' ' + y2 + ' L' + (w - 1) + ' ' + y2 + ' M' + (w - 7) + ' ' + (y2 - 4) + ' L' + (w - 1) + ' ' + y2 + ' L' + (w - 7) + ' ' + (y2 + 4);
            out += '<g class="links-arrow" style="' + escHtml(p[3] || '') + '" data-ids="' + escHtml(p[2]) + '"><path d="' + d + '"/></g>';
        });
        host.innerHTML = '<svg aria-hidden="true">' + out + '</svg>';
    }
    function sideBySide(a) {
        var t = turnOf(a, view.turn), l = t && t.leadups.find(function(x) { return x.id === view.leadup; });
        if (!l) { view.leadup = ''; return null; }
        function back() { view.leadup = ''; passages = null; drawBody(); refocus('from:' + l.id); }
        function pane(end, name) {
            var side = l[end], all = passages && passages[end];
            return el('section', {className: 'links-passage', 'data-end': end, 'aria-label': name + ' in ' + side.title}, [
                el('div', {className: 'setup-links-bar'}, [el('span', {}, [el('div', {className: 'bm-arcs-colhead', text: name}), el('b', {text: side.title}), el('span', {className: 'setup-links-muted', text: ' ' + where(side.path)})]),
                    button('Go to', function() { goTo(side.path, side.line); }, {'aria-label': 'Go to this quote in ' + side.title})]),
                el('div', {className: 'links-prose', tabindex: '0', role: 'group', 'aria-label': 'Text of ' + side.title, onscroll: arrows}, (all || []).map(function(p) {
                    return p.mark ? el('p', {}, [p.text.slice(0, p.mark[0]), el('mark', {text: p.text.slice(p.mark[0], p.mark[1])}), p.text.slice(p.mark[1])]) : el('p', {text: p.text});
                }))]);
        }
        if (!passages || passages.id !== l.id) {
            fetch('/api/arcs/passages?arc=' + encodeURIComponent(a.id) + '&turn=' + encodeURIComponent(t.path) + '&id=' + encodeURIComponent(l.id))
                .then(function(r) { return r.json(); }).then(function(answer) {
                    if (!answer.ok) throw new Error(answer.error);
                    if (view.leadup === l.id) { passages = Object.assign({id: l.id}, answer); drawBody(); }
                }).catch(function(e) { problem = e.message || 'Could not open the scenes.'; view.leadup = ''; draw(); });
        }
        var node = el('div', {className: 'arcs-side'}, [
            el('div', {className: 'setup-links-bar'}, [button('← ' + t.name, back, {'data-key': 'back'}),
                l.source === 'links' ? el('span', {className: 'setup-links-muted', text: 'From Links. Remove it there.'})
                    : button('Not a lead-up', function() { view.undo = {id: l.id, what: l.what}; view.leadup = ''; act('edit', {action: 'dismiss', id: a.id, leadup: l.id}); })]),
            el('div', {}, [el('h2', {className: 'links-what', text: l.what}), l.reason ? el('p', {className: 'links-why-open', text: l.reason}) : null]),
            passages && passages.id === l.id ? el('div', {className: 'links-map is-passages', style: '--link-hue: 250'}, [pane('from', 'Earlier'), el('div', {className: 'links-arrows'}), pane('to', 'The turn')])
                : el('div', {className: 'analysis-skeleton', 'aria-hidden': 'true'})]);
        node.addEventListener('keydown', function(e) { if (e.key === 'Escape' && !e.defaultPrevented) { e.preventDefault(); e.stopPropagation(); back(); } });
        setTimeout(function() {
            tab.body.querySelectorAll('.links-prose').forEach(function(p) { var m = p.querySelector('mark'); if (m) p.scrollTop += m.getBoundingClientRect().top - p.getBoundingClientRect().top - p.clientHeight / 3; });
            arrows();
        });
        return node;
    }

    function deleteControl(a) {
        if (view.confirm === a.id) {
            return el('span', {className: 'setup-links-actions'}, [
                button('Confirm delete', function() { view.confirm = ''; act('edit', {action: 'delete', id: a.id}); }, {className: 'setup-links-btn is-danger', 'data-key': 'confirm'}),
                button('Cancel', function() { view.confirm = ''; drawHead(); refocus('delete'); })]);
        }
        return button('Delete arc', function() { view.confirm = a.id; drawHead(); refocus('confirm'); }, {'data-key': 'delete'});
    }
    function refocus(key) {
        var again = key && Array.from(tab.root.querySelectorAll('[data-key]')).find(function(n) { return n.dataset.key === key; });
        if (again) again.focus({preventScroll: true});
    }
    function drawBody() {
        if (!tab || !tab.root.isConnected || !data) return;
        var a = arc(), kids = [];
        if (view.form) kids.push(form());
        else if (!a) kids.push(empty());
        else if (view.leadup) kids.push(sideBySide(a));
        else {
            var wi = whatif && whatif.arc === a.id;
            kids.push(steps(a));
            if (wi) kids.push(el('div', {className: 'arcs-whatif-banner', role: 'status'}, [
                el('span', {}, [el('b', {text: 'What if, from chat '}), whatif.spec.title || '', '. The dashed line is the change. Your scenes are unchanged.']),
                button('Hide', function() { whatif = null; drawBody(); paintCards(); })]));
            W = fitWidth();
            kids.push(el('div', {className: 'arcs-chart-wrap', style: 'aspect-ratio: ' + W + ' / ' + H}, [chart(a), dots(a)]));
            kids.push(legend(a));
            kids.push(selected(a));
            kids.push(turnChips(a));
            kids.push(leadupMap(a));
        }
        tab.body.replaceChildren.apply(tab.body, kids.filter(Boolean));
        setTimeout(arrows);
    }
    function draw() { drawHead(); drawBody(); paintCards(); }

    // ── chat cards ──
    var cards = [], undos = {}, asked = {}, asking = null;
    function header(title, badge) {
        return el('div', {className: 'discuss-beatmap-header'}, [el('span', {className: 'discuss-beatmap-title', text: title}), badge ? el('span', {className: 'discuss-beatmap-badge', text: badge}) : null]);
    }
    function patchApplied(spec) {
        var a = data && data.arcs.find(function(x) { return x.id === spec.arc; });
        if (!a) return false;
        return (spec.turns || []).every(function(t) { var m = turnOf(a, t.path); return m && m.name === t.name; })
            && (spec.unturn || []).every(function(p) { return !turnOf(a, p); })
            && (spec.values || []).every(function(v) { var s = sceneOf(a, v.path); return s && s.value === v.value && s.source === 'writer'; });
    }
    function paintPatch(card, error, busy) {
        var spec = card.spec, a = data && data.arcs.find(function(x) { return x.id === spec.arc; });
        var rows = [];
        (spec.turns || []).forEach(function(t) { rows.push(['Mark turn', '“' + t.name + '” at ' + info(t.path).title]); });
        (spec.unturn || []).forEach(function(p) { rows.push(['Unmark', info(p).title]); });
        (spec.values || []).forEach(function(v) {
            var s = a && sceneOf(a, v.path);
            rows.push(['Value', info(v.path).title + ': ' + (s && s.value !== undefined ? s.value + ' → ' : '') + v.value + (v.reason ? '. ' + v.reason : '')]);
        });
        var done = data && patchApplied(spec), back = undos[card.text];
        function send(body, after) {
            paintPatch(card, '', true);
            request('edit', body).then(function(answer) { after(answer); draw(); }, function(e) { paintPatch(card, e.message); });
        }
        card.host.className = 'discuss-beatmap-card links-card';
        card.host.replaceChildren.apply(card.host, [header('Changes to ' + (a ? a.name : 'an arc'), plural(rows.length, 'change')),
            el('div', {className: 'discuss-beatmap-body'}, rows.map(function(r) { return el('div', {className: 'discuss-beatmap-patch-row'}, [el('span', {className: 'patch-beat-label', text: r[0]}), el('span', {text: r[1]})]); })),
            data ? el('div', {className: 'discuss-beatmap-footer'}, [
                !a ? el('span', {className: 'setup-links-muted', text: 'That arc is gone.'})
                    : done ? el('span', {className: 'discuss-beatmap-status success', role: 'status', text: '✓ Applied'})
                    : el('button', {type: 'button', className: 'discuss-beatmap-btn', disabled: !!busy, text: busy ? 'Applying…' : 'Apply', onclick: function() {
                        send({action: 'patch', patch: spec}, function(answer) { undos[card.text] = answer.undo; });
                    }}),
                done && back ? button('Undo', function() { send({action: 'undo', undo: back}, function() { delete undos[card.text]; }); }, {disabled: !!busy}) : null,
                a ? button('Open Arcs', function() { view.arc = a.id; location.hash = '#/tab/arcs'; }) : null]) : el('div', {className: 'analysis-skeleton', 'aria-hidden': 'true'}),
            error ? el('p', {className: 'setup-links-error', role: 'alert', text: error}) : null].filter(Boolean));
    }
    function draftOrQuote(end) {
        if (!end) return null;
        if (end.draft) return el('div', {className: 'arcs-draft'}, [el('span', {text: '“' + end.draft + '”'}), el('span', {className: 'setup-links-muted', text: ' draft' + (end.replaces ? ', replaces “' + end.replaces + '”' : end.after ? ', after ' + info(end.after).title : '')})]);
        return el('div', {className: 'links-card-end'}, [el('span', {className: 'setup-links-muted', text: info(end.path || '').title + (end.path ? ' · ' + where(end.path) : '')}), el('blockquote', {text: end.quote || ''})]);
    }
    function paintWhatif(card, note, busy) {
        var spec = card.spec, a = data && data.arcs.find(function(x) { return x.id === spec.arc; });
        var on = whatif && whatif.text === card.text;
        var plans = card.plans;
        var picker = plans ? select('Plan', card.target || 'new', [['new', 'New plan']].concat(plans.map(function(c) { return [c.number, c.number + ' · ' + c.title]; })), function(v) { card.target = v; }) : null;
        card.host.className = 'discuss-beatmap-card links-card arcs-whatif-card';
        card.host.replaceChildren.apply(card.host, [
            header(spec.title || 'What if', spec.verdict ? (spec.before ? (turnName(a, spec.turn) || 'Turn') + ': ' + spec.before + ' → ' : '') + spec.verdict : ''),
            el('div', {className: 'discuss-beatmap-body'}, (spec.facts || []).map(function(f) {
                return el('div', {className: 'discuss-beatmap-patch-row'}, [el('span', {className: 'patch-beat-label', text: f.k || ''}), el('span', {text: f.v || ''})]);
            }).concat((spec.leadups || []).map(function(l) {
                return el('div', {className: 'arcs-card-leadup'}, [el('b', {text: l.what || 'Lead-up'}), l.reason ? el('p', {className: 'links-why-open', text: l.reason}) : null, draftOrQuote(l.from), draftOrQuote(l.to)]);
            }))),
            el('div', {className: 'discuss-beatmap-footer'}, [
                note ? el('span', {className: 'discuss-beatmap-status success', role: 'status', text: note}) : null,
                a ? button(on ? 'Hide on the arc' : 'Show on the arc', function() {
                    whatif = on ? null : {arc: a.id, spec: spec, text: card.text};
                    if (!on) { view.arc = a.id; view.turn = spec.turn || view.turn; view.leadup = ''; if (!document.documentElement.classList.contains('pv-phone')) location.hash = '#/tab/arcs'; }
                    draw();
                }) : data ? el('span', {className: 'setup-links-muted', text: 'That arc is gone.'}) : null,
                picker,
                button(busy ? 'Saving…' : plans ? 'Add to plan' : 'Add to a plan…', function() { plans ? savePlan(card) : loadPlans(card); }, {className: plans ? 'setup-links-btn is-primary' : 'setup-links-btn', disabled: !!busy})
            ].filter(Boolean)),
            card.error ? el('p', {className: 'setup-links-error', role: 'alert', text: card.error}) : null].filter(Boolean));
    }
    function turnName(a, path) { var t = a && turnOf(a, path); return t && t.name; }
    function loadPlans(card) {
        fetch('/api/plans').then(function(r) { return r.json(); }).then(function(answer) {
            card.plans = (answer.plans || []).filter(function(c) { return c.status !== 'closed'; });
            var scenes = scenesOf(card.spec);
            var best = card.plans.find(function(c) { return (c.scenes || []).some(function(p) { return scenes.indexOf(p) >= 0; }); });
            card.target = best ? best.number : 'new';
            card.error = ''; paintWhatif(card);
            var sel = card.host.querySelector('select'); if (sel) sel.focus();
        }, function() { card.error = 'Could not read your plans.'; paintWhatif(card); });
    }
    function scenesOf(spec) {
        var out = [];
        [spec.turn].concat((spec.points || []).map(function(p) { return p.path || p.after; })).concat((spec.leadups || []).map(function(l) { return (l.from && (l.from.path || l.from.after)) || ''; }))
            .forEach(function(p) { if (p && out.indexOf(p) < 0) out.push(p); });
        return out;
    }
    function planText(spec) {
        var lines = ['## ' + (spec.title || 'What if') + ' (tried in Arcs)', ''];
        if (spec.verdict) lines.push('Result: ' + (spec.before ? spec.before + ' → ' : '') + spec.verdict + '.', '');
        (spec.facts || []).forEach(function(f) { lines.push('- ' + f.k + ': ' + f.v); });
        (spec.leadups || []).forEach(function(l) {
            ['from', 'to'].forEach(function(e) { var x = l[e]; if (x && x.draft) lines.push('- Draft line: “' + x.draft + '”' + (x.replaces ? ' (replaces “' + x.replaces + '”)' : '')); });
        });
        if (spec.plan) lines.push('', String(spec.plan));
        return lines.join('\n').trim();
    }
    function savePlan(card) {
        if (card.busy) return;
        var spec = card.spec, text = planText(spec), target = card.target || 'new';
        // Other redraws leave the card alone until this ends (paintCards).
        card.busy = true;
        paintWhatif(card, '', true);
        var body = target === 'new' ? {title: (spec.title || 'What if').slice(0, 120), description: text, scenes: scenesOf(spec)} : {number: target, text: text};
        fetch(target === 'new' ? '/api/plans/create' : '/api/plans/comment', {method: 'POST', headers: pvHeaders(), body: JSON.stringify(body)})
            .then(function(r) { return r.json(); }).then(function(answer) {
                if (!answer.ok) throw new Error(answer.error || 'Could not save the plan.');
                card.busy = false; card.error = ''; card.plans = null;
                paintWhatif(card, '✓ ' + (target === 'new' ? 'Created ' + answer.plan.number : 'Added to ' + target));
            }).catch(function(e) { card.busy = false; card.error = e.message; paintWhatif(card); });
    }
    function paintCards() {
        cards = cards.filter(function(c) { return c.host.isConnected; });
        cards.forEach(function(c) { if (c.kind === 'patch') paintPatch(c, c.error); else if (!c.busy) paintWhatif(c); });
    }

    return {
        render: function(root) {
            if (!tab || tab.root !== root || !tab.body.isConnected) {
                var head = el('div', {className: 'setup-links-panel'}), body = el('div', {className: 'links-body arcs-body'});
                root.replaceChildren(head, body);
                tab = {root: root, head: head, body: body};
                if (sizes) sizes.disconnect();
                if (typeof ResizeObserver === 'function') { sizes = new ResizeObserver(function() { if (data && arc() && !view.form && !view.leadup && Math.abs(fitWidth() - W) > 24) drawBody(); else arrows(); }); sizes.observe(body); }
            }
            draw();
            refresh().then(startFromGrid);
        },
        renderCard: function(host, text, kind) {
            var spec;
            try { spec = JSON.parse(text); } catch (e) { spec = null; }
            if (!spec || typeof spec !== 'object') { host.replaceChildren(el('pre', {text: text})); return; }
            var card = {host: host, spec: spec, text: text, kind: kind};
            cards.push(card);
            if (kind === 'patch') paintPatch(card); else paintWhatif(card);
            // One request at a time serves every card waiting for it.
            if (asking || (data && asked[text])) { asked[text] = true; return; }
            asked[text] = true;
            asking = request().then(function() {
                asking = null;
                cards.forEach(function(c) { if (c.unread) { c.unread = false; c.error = ''; } });
                draw();
            }, function(e) {
                asking = null; asked = {};
                cards.forEach(function(c) { c.unread = true; c.error = e.message; });
                paintCards();
            });
        }
    };
})();
