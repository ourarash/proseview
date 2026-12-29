// ── Arcs: one relationship or one character, followed across its scenes ──
// Loaded when the Arcs tab opens or a chat shows an arc card. The writer picks
// who an arc follows and what its line measures; an agent rates each shared
// scene, and a click on a dot opens that scene at the words its place rests on.
// "What if" happens in chat: its card can draw the change
// on the arc as a dashed line and add the result to a plan.
window.proseviewArcs = (function() {
    var data = null, problem = '', tab = null, timer = null, sizes = null;
    var view = {arc: '', sel: '', form: null, confirm: ''};
    var whatif = null;        // {arc, spec} drawn on the arc from a chat card
    // An arc copied into a plan draws with this same code. Each copy has its own
    // state, swapped in while it draws or handles a click; null is the Arcs tab.
    var current = null;
    function within(ctx, fn) {
        if (!ctx || current === ctx) return fn();
        var old = {view: view, data: data, tab: tab, sceneText: sceneText, whatif: whatif, W: W, current: current};
        view = ctx.view; data = ctx.data; tab = ctx.tab; sceneText = ctx.sceneText; whatif = null; W = ctx.W || W; current = ctx;
        try { return fn(); } finally {
            ctx.sceneText = sceneText; ctx.W = W;
            view = old.view; data = old.data; tab = old.tab; sceneText = old.sceneText; whatif = old.whatif; W = old.W; current = old.current;
        }
    }
    var chosen = null, catalogs = {};
    var AGENTS = {claude: 'Claude', codex: 'Codex', agy: 'Agy'};
    var SHAPES = [['one', 'One line'], ['each', 'One line each']];

    function el(tag, props, children) {
        var node = document.createElement(tag);
        Object.keys(props || {}).forEach(function(key) {
            if (props[key] === null || props[key] === undefined) return;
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
    // What a chat opened here starts with: the arc on screen, and the scene of the dot picked.
    window.proseviewChatViews = window.proseviewChatViews || {};
    window.proseviewChatViews['tab-arcs'] = function() {
        var a = arc();
        if (!a) return {note: 'On the Arcs view. No arc is open yet.'};
        var sc = view.sel ? sceneOf(a, view.sel) : null;
        return {label: 'Arc: ' + a.name + ' \u00b7 ' + a.label, scene: sc ? sc.path : '',
            about: 'Sends which arc you are on. ' + 'The agent reads its values and reasons from your arcs file when it needs them. Click a dot to add that scene.',
            note: 'On the Arcs view, looking at the arc "' + a.name + ' \u00b7 ' + a.label + '" (id ' + a.id + ' in .proseview/arcs.json; 0 is "' + a.lo + '", 100 is "' + a.hi + '").'
                + (sc ? ' The writer picked the dot for ' + sc.title + ' (' + sc.path + (sc.value !== undefined ? ', at ' + sc.value : '') + ').' : ' No dot is picked.')};
    };
    function chatSees() { if (current) return; if (typeof renderDiscussContext === 'function' && document.getElementById('discussContext')) renderDiscussContext(); }
    function sceneOf(a, path) { return a.scenes.find(function(s) { return s.path === path; }); }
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
        var node = el('select', {'aria-label': label, onchange: function() { change(node.value); }},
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
    var STAGES = {read: 'Reading scenes'};
    function progress(job) {
        tab.root.style.setProperty('--links-sweep-at', -(Date.now() % 2400) + 'ms');
        return el('div', {className: 'links-run'}, [
            el('div', {className: 'setup-links-bar'}, [
                el('b', {className: 'links-sweep', role: 'status', text: (STAGES[job.stage] || 'Working') + (job.total ? ' · ' + job.done + ' of ' + job.total : '')}),
                button('Stop', function() { act('stop'); })]),
            el('div', {className: 'links-doing', 'aria-hidden': 'true'}, (job.doing || []).map(function(t) { return el('div', {}, [el('span', {className: 'links-sweep', text: t + '…'})]); })),
            job.recent && job.recent.length ? el('div', {className: 'setup-links-muted', text: 'Just read: ' + job.recent.slice().reverse().join(' · ')}) : null
        ]);
    }
    // + New arc sits in the view's own header, where + New plan sits on Plans.
    function headerPill() {
        var header = tab.root.closest('.tab-panel') && tab.root.closest('.tab-panel').querySelector('.view-header');
        if (!header || header.querySelector('.arcs-new-btn')) return;
        header.append(el('button', {type: 'button', className: 'view-header-pill arcs-new-btn', 'aria-label': 'New arc', 'data-key': 'new',
            onclick: function() { if (data) openForm({}); }}, [el('span', {'aria-hidden': 'true', text: '+'}), ' New arc']));
    }
    function drawHead() {
        if (!tab || !tab.root.isConnected) return;
        headerPill();
        if (data) chatSees();
        var kids = [problem ? el('p', {className: 'setup-links-error', role: 'alert', text: problem}) : null];
        if (!data) kids.push(problem ? button('Try again', refresh) : el('div', {className: 'analysis-skeleton', 'aria-hidden': 'true'}));
        else {
            var a = arc(), job = data.job;
            var tabs = data.arcs.length > 1 ? arcTabs(a) : null;
            if (tabs) kids.push(tabs);
            var todo = a && !(job && job.active) ? a.pending.length : 0;
            kids.push(el('div', {className: 'setup-links-bar arcs-toolbar'}, [
                a ? el('span', {className: 'arcs-toolbar-name'}, [tabs ? null : el('b', {text: a.name + ' · ' + a.label}),
                    el('span', {className: 'setup-links-muted', text: plural(a.scenes.length, 'scene') + ' from frontmatter'})])
                    : el('span', {text: 'Follow a relationship or a character across the scenes they share.'}),
                el('span', {className: 'setup-links-actions'}, [
                    todo ? button(a.scenes.some(function(s) { return s.value !== undefined || s.words; }) ? 'Update' : 'Read the scenes', function() { run(a); }, {className: 'setup-links-btn is-primary', 'data-key': 'update'}) : null,
                    a && a.scenes.some(function(s) { return s.value !== undefined || s.words; }) ? button('Copy to plan', function() { openCopy(a); }, {'data-key': 'copy', 'aria-expanded': String(!!view.copy)}) : null,
                    a ? deleteControl(a) : null])]));
            if (a && view.copy) kids.push(copyRow(a));
            if (job && job.active) kids.push(progress(job));
            else if (a) {
                var note = job && job.arc === a.id && job.error ? 'Reading stopped: ' + job.error
                    : job && job.arc === a.id && job.stopped ? 'Stopped. Scenes already read are kept.'
                    : job && job.arc === a.id && job.failed ? plural(job.failed, 'request') + ' failed. Update to try again.' : '';
                if (todo) {
                    kids.push(el('div', {className: 'arcs-todo'}, [
                        el('span', {className: 'setup-links-muted', text: plural(a.pending.length, 'scene') + ' to read.'}),
                        workers()]));
                }
                if (note) kids.push(el('p', {className: 'setup-links-error', text: note}));
            }
        }
        // A redraw keeps focus where it was, found again by its key or its label.
        var active = document.activeElement, inHead = active && tab.head.contains(active);
        var key = inHead && active.dataset.key, label = inHead && active.getAttribute('aria-label');
        tab.head.replaceChildren.apply(tab.head, kids.filter(Boolean));
        var again = key ? Array.from(tab.head.querySelectorAll('[data-key]')).find(function(n) { return n.dataset.key === key; })
            : label ? tab.head.querySelector('[aria-label="' + label + '"]') : null;
        if (again) again.focus({preventScroll: true});
    }

    // ── going between arcs ──
    // A row of tabs, one per arc, each with a small picture of it. ← and →
    // move between them; past six, the rest wait in a More menu.
    var TABS_SHOWN = 6, moreAway = null;
    function switchArc(id, key) {
        view.arc = id; view.sel = ''; view.confirm = ''; view.copy = null; view.more = false;
        drawHead(); drawBody(); chatSees(); refocus(key || 'arc:' + id);
    }
    function miniPicture(x) {
        var s = svg('svg', {class: 'arcs-tab-pic', viewBox: '0 0 44 16', width: 44, height: 16, 'aria-hidden': 'true'});
        if (x.kind === 'words') {
            (x.lanes || []).slice(0, 2).forEach(function(l, i) {
                var n = Math.min(5, (l.runs || []).length);
                for (var k = 0; k < n; k++) s.append(svg('rect', {x: 2 + k * 8.4, y: i ? 10 : 2, width: 6.4, height: 4, rx: 1.5, class: 'arcs-tab-bar is-' + l.lane}));
                if (!n) s.append(svg('rect', {x: 2, y: i ? 10 : 2, width: 40, height: 4, rx: 1.5, class: 'arcs-tab-bar is-empty'}));
            });
            return s;
        }
        var vals = x.scenes.filter(function(sc) { return sc.value !== undefined; }).map(function(sc) { return sc.value; });
        if (vals.length < 2) { s.append(svg('line', {x1: 2, x2: 42, y1: 8, y2: 8, class: 'arcs-tab-line is-empty'})); return s; }
        s.append(svg('path', {class: 'arcs-tab-line', d: vals.map(function(v, i) { return (i ? 'L' : 'M') + (2 + i * 40 / (vals.length - 1)).toFixed(1) + ' ' + (14 - v * 12 / 100).toFixed(1); }).join(' ')}));
        return s;
    }
    function arcTabs(a) {
        var list = data.arcs.slice(), shown = list.slice(0, TABS_SHOWN);
        if (a && shown.indexOf(a) < 0) shown[shown.length - 1] = a;
        var rest = list.filter(function(x) { return shown.indexOf(x) < 0; });
        function tabFor(x) {
            var on = a && x.id === a.id;
            return el('button', {type: 'button', role: 'tab', className: 'arcs-tab' + (on ? ' is-on' : ''), 'aria-selected': String(!!on), tabindex: on ? '0' : '-1',
                'data-key': 'arc:' + x.id, onclick: function() { if (!on) switchArc(x.id); }}, [miniPicture(x),
                el('span', {className: 'arcs-tab-text'}, [el('b', {text: x.name}), el('span', {text: x.label})])]);
        }
        var row = el('div', {className: 'arcs-tabs', role: 'tablist', 'aria-label': 'Arcs'}, shown.map(tabFor));
        row.addEventListener('keydown', function(e) {
            var keys = {ArrowRight: 1, ArrowLeft: -1, Home: 'first', End: 'last'};
            if (!(e.key in keys) || !e.target.matches('.arcs-tab')) return;
            e.preventDefault();
            var at = shown.findIndex(function(x) { return 'arc:' + x.id === e.target.dataset.key; });
            var next = keys[e.key] === 'first' ? 0 : keys[e.key] === 'last' ? shown.length - 1 : (at + keys[e.key] + shown.length) % shown.length;
            switchArc(shown[next].id);
        });
        if (rest.length) {
            var more = el('span', {className: 'arcs-more'}, [button('More (' + rest.length + ')', function() { view.more = !view.more; drawHead(); refocus(view.more ? 'more:' + rest[0].id : 'more'); },
                {'data-key': 'more', 'aria-expanded': String(!!view.more), 'aria-haspopup': 'true'})]);
            if (view.more) {
                var menu = el('div', {className: 'arcs-more-menu', role: 'menu'}, rest.map(function(x) {
                    return el('button', {type: 'button', role: 'menuitem', className: 'arcs-more-item', 'data-key': 'more:' + x.id, onclick: function() { switchArc(x.id); }},
                        [miniPicture(x), el('span', {text: x.name + ' \u00b7 ' + x.label})]);
                }));
                menu.addEventListener('keydown', function(e) {
                    if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); view.more = false; drawHead(); refocus('more'); }
                    else if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
                        e.preventDefault();
                        var items = Array.from(menu.querySelectorAll('.arcs-more-item')), i = items.indexOf(document.activeElement);
                        items[(i + (e.key === 'ArrowDown' ? 1 : -1) + items.length) % items.length].focus();
                    }
                });
                more.append(menu);
                // One listener at a time: a redraw while open replaces the last one.
                if (moreAway) document.removeEventListener('pointerdown', moreAway, true);
                moreAway = function(e) {
                    var open = tab.head.querySelector('.arcs-more');
                    if (open && open.contains(e.target)) return;
                    document.removeEventListener('pointerdown', moreAway, true); moreAway = null;
                    if (view.more) { view.more = false; drawHead(); }
                };
                document.addEventListener('pointerdown', moreAway, true);
            }
            row.append(more);
        }
        return row;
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
        view.form = f;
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
        var back = (tab.root.closest('.tab-panel') || tab.root).querySelector('[data-key="new"]') || tab.body.querySelector('button');
        if (back) back.focus();
    }
    function submitForm() {
        var f = view.form;
        f.busy = 'Creating…'; f.error = ''; drawBody();
        request('edit', Object.assign({action: 'create'}, f)).then(function(answer) {
            view.form = null; view.arc = answer.id; view.sel = '';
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
        var measures = data.measures.filter(function(x) { return x.pair === !!f.b || x.id === 'custom' || x.kind === 'words'; });
        var words = m.kind === 'words';
        var preview = words ? el('div', {className: 'arcs-shape-preview'}, [motivePreview(f), el('span', {className: 'setup-links-muted', text: 'A timeline in words, with what ' + (f.b ? 'they want' : 'they want') + ' above the line and what they fear below. Each mark sits where it changes; a gap means nothing on the page shows it.'})])
            : el('div', {className: 'arcs-shape-preview'}, [shapePreview(f), el('span', {className: 'setup-links-muted', text: SHAPE_NOTES[f.shape] || ''})]);
        var node = el('form', {className: 'setup-links-form arcs-form', onsubmit: function(e) { e.preventDefault(); submitForm(); }}, [
            el('div', {className: 'arcs-form-row'}, [
                field('Follow', select('Follow', f.a, names.slice(), function(v) { f.a = v; if (f.b === v) f.b = ''; setMeasure(f, f.measure); drawBody(); })),
                field('and', select('And', f.b, [['', 'No one: this character alone']].concat(names.filter(function(n) { return n[0] !== f.a; })), function(v) { f.b = v; setMeasure(f, v ? 'close' : 'want'); drawBody(); }))]),
            field('The line measures', select('The line measures', f.measure, measures.map(function(x) { return [x.id, x.name]; }), function(v) { setMeasure(f, v); drawBody(); }),
                m.id === 'custom' ? '' : m.guide),
            m.id === 'custom' ? el('div', {className: 'arcs-form-row'}, [
                field('In your words, what goes up and down', input('label', 'In your words', {maxlength: '160', placeholder: 'how much she trusts him'})),
                button('Suggest ends', suggestEnds, {disabled: !!f.busy})]) : null,
            words ? null : el('div', {className: 'arcs-form-row'}, [
                field('Top end', input('hi', 'Top end', {maxlength: '60'})),
                field('Bottom end', input('lo', 'Bottom end', {maxlength: '60'})),
                f.b ? field('Lines', select('Lines', f.shape, SHAPES, function(v) { f.shape = v; drawBody(); })) : null]),
            f.suggested ? el('p', {className: 'setup-links-muted', text: 'Ends suggested from your line. Change them if they are not how you see it.'}) : null,
            preview,
            el('p', {className: 'setup-links-muted', text: 'Names and scene counts come from each scene\u2019s frontmatter characters: list. ' + AGENTS[using().agent] + (words ? ' reads each scene they share and says in a few words what each one fears and wants there, with the line that shows it.' : ' reads each scene they share and places it on the line, with the words it rests on.')}),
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
    function motivePreview(f) {
        var s = svg('svg', {viewBox: '-50 0 470 76', class: 'arcs-shape', 'aria-hidden': 'true'});
        s.append(svg('line', {x1: 20, x2: 420, y1: 38, y2: 38, class: 'arcs-tl-axis'}));
        s.append(svg('text', {x: -50, y: 30, class: 'arcs-axis'}, 'wants'));
        s.append(svg('text', {x: -50, y: 56, class: 'arcs-axis'}, 'fears'));
        [[60, -1, 18], [170, -1, 10], [300, -1, 20], [110, 1, 16], [250, 1, 24], [370, 1, 12]].forEach(function(m) {
            s.append(svg('line', {x1: m[0], x2: m[0], y1: 38, y2: 38 + m[1] * m[2], class: 'arcs-tl-stem ' + (m[1] < 0 ? 'is-desire' : 'is-fear')}));
            s.append(svg('rect', {x: m[0] - 2, y: m[1] < 0 ? 38 - m[2] - 10 : 38 + m[2], width: 54, height: 10, rx: 3, class: 'arcs-tl-chip ' + (m[1] < 0 ? 'is-desire' : 'is-fear')}));
        });
        s.append(svg('line', {x1: 190, x2: 236, y1: 44, y2: 44, class: 'arcs-tl-gap'}));
        return s;
    }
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
        kids.push(el('p', {className: 'setup-links-muted', text: 'Or use + New arc above to follow anyone, with your own measure.'}));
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
        var scale = x > 70 + step ? (W - 120) / (x - step - 70) : 1;
        Object.keys(xs).forEach(function(p) { xs[p] = 70 + (xs[p] - 70) * scale; });
        return xs;
    }
    // Axis text is 12px; an average character is about 6.6px wide.
    function fitLabel(text, room) {
        var chars = Math.floor(room / 6.6);
        if (text.length <= chars) return text;
        var m = text.match(/^((?:Ch )?[0-9IVXLCDM]+)[.:]\s/i);
        if (m && m[1].length <= Math.max(chars, 2)) return m[1];
        return chars > 2 ? text.slice(0, chars - 1).trimEnd() + '\u2026' : '';
    }
    function path(points) {
        return points.map(function(p, i) { return (i ? 'L' : 'M') + p[0].toFixed(1) + ' ' + y(p[1]).toFixed(1); }).join(' ');
    }
    function chart(a) {
        var xs = layout(a), s = svg('svg', {viewBox: '0 0 ' + W + ' ' + H, class: 'arcs-chart', role: 'img', 'aria-label': a.name + ': ' + a.label + ', scene by scene'});
        // chapter bands
        var bands = {};
        a.scenes.forEach(function(sc) { var f = folder(sc.path); (bands[f] = bands[f] || []).push(xs[sc.path]); });
        var folders = Object.keys(bands);
        folders.forEach(function(f, i) {
            var lo = Math.min.apply(null, bands[f]) - 12, hi = Math.max.apply(null, bands[f]) + 12;
            if (i % 2 === 0) s.append(svg('rect', {x: lo, y: TOP - 8, width: hi - lo, height: BOTTOM - TOP + 16, class: 'arcs-band'}));
            // A label gets the room up to its neighbours' bands, and shortens
            // to fit it: "I. Down the Rabbit-Hole" becomes "I", then "I. Down…".
            var prev = i ? Math.max.apply(null, bands[folders[i - 1]]) + 12 : lo - 24;
            var next = i < folders.length - 1 ? Math.min.apply(null, bands[folders[i + 1]]) - 12 : hi + 24;
            var full = chapterOf(a.scenes.find(function(sc) { return folder(sc.path) === f; }).path).replace(/^Chapter /, 'Ch ');
            var label = svg('text', {x: (lo + hi) / 2, y: H - 10, class: 'arcs-axis', 'text-anchor': 'middle'}, fitLabel(full, Math.min(hi - prev, next - lo) - 8));
            if (label.textContent !== full) label.append(svg('title', {}, full));
            s.append(label);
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
        var xs = layout(a), host = el('div', {className: 'arcs-dots'}), ctx = current;
        a.scenes.forEach(function(sc) {
            var rated = sc.value !== undefined;
            var label = sc.title + ', ' + where(sc.path) + (rated ? ': ' + sc.value + (a.shape === 'each' && sc.value_b !== undefined ? ' and ' + sc.value_b : '') : sc.sketch ? ': a sketch, not read' : ': not read yet');
            host.append(el('button', {type: 'button', className: 'arcs-dot' + (sc.presence === 'one' ? ' is-apart' : '') + (rated ? '' : ' is-unread') + (sc.stale ? ' is-stale' : '') + (view.sel === sc.path ? ' is-on' : '') + (sc.source === 'writer' ? ' is-yours' : ''),
                style: 'left:' + (xs[sc.path] / W * 100) + '%;top:' + (y(rated ? sc.value : 50) / H * 100) + '%' + (rated ? ';--arcs-dot: oklch(var(--links-tone) ' + hueAt(sc.value) + ')' : ''), 'aria-label': label, 'aria-pressed': String(view.sel === sc.path), 'data-key': 'dot:' + sc.path,
                onmouseenter: function(e) { var d = e.currentTarget; within(ctx, function() { hoverDot(host, d, sc, a); }); }, onmouseleave: function() { leaveTip(host); },
                onfocus: function(e) { var d = e.currentTarget; if (d.matches(':focus-visible')) within(ctx, function() { callout(host, d, sc, a); }); }, onblur: function() { callout(host); },
                onclick: function() { within(ctx, function() { view.sel = view.sel === sc.path ? '' : sc.path; view.reveal = view.sel; drawBody(); refocus('dot:' + sc.path); showSelected(); chatSees(); }); }}));
        });
        return host;
    }
    // A dot's name floats above the top of the plot, joined to its dot by a dashed leader, so it never covers another dot.
    // The tip stays while the mouse travels up to it, so its text can be selected and copied.
    // Crossing another dot on the way does not swap it unless the mouse rests there.
    var tipTimer = 0;
    function hoverDot(host, dot, sc, a) {
        clearTimeout(tipTimer);
        if (!host.querySelector('.arcs-callout')) return callout(host, dot, sc, a);
        var ctx = current;
        tipTimer = setTimeout(function() { within(ctx, function() { callout(host, dot, sc, a); }); }, 250);
    }
    function leaveTip(host) {
        clearTimeout(tipTimer);
        tipTimer = setTimeout(function() { callout(host); }, 450);
    }
    function callout(host, dot, sc, a) {
        host.querySelectorAll('.arcs-callout, .arcs-leader').forEach(function(n) { n.remove(); });
        if (!dot) return;
        var rated = sc.value !== undefined;
        var box = el('div', {className: 'arcs-callout', 'aria-hidden': 'true', onmouseenter: function() { clearTimeout(tipTimer); }, onmouseleave: function() { leaveTip(host); }}, [el('b', {text: sc.title}),
            el('span', {text: where(sc.path) + (rated ? ' \u00b7 ' + a.label + ' ' + sc.value + (a.shape === 'each' && sc.value_b !== undefined ? ' / ' + sc.value_b : '') : sc.sketch ? ' \u00b7 a sketch, not read' : ' \u00b7 not read yet')}),
            sc.moment || sc.reason ? el('span', {className: 'arcs-callout-moment', text: sc.moment || sc.reason}) : null]);
        var W0 = host.clientWidth, x = dot.offsetLeft + dot.offsetWidth / 2, y0 = dot.offsetTop + dot.offsetHeight / 2;
        var bottom = TOP / H * host.clientHeight - 10;
        var line = el('div', {className: 'arcs-leader', style: 'left:' + x + 'px;top:' + bottom + 'px;height:' + Math.max(0, y0 - dot.offsetHeight / 2 - bottom) + 'px'});
        host.append(line, box);
        var w = box.offsetWidth, left = Math.max(0, Math.min(W0 - w, x - w / 2));
        box.style.left = left + 'px';
        box.style.top = (bottom - box.offsetHeight) + 'px';
        // Inside a sideways scroller the tip would be clipped, so it floats over the page instead.
        if (host.closest('.arcs-chart-scroll')) {
            var r = host.getBoundingClientRect();
            box.classList.add('is-fixed');
            box.style.left = Math.max(8, Math.min(innerWidth - w - 8, r.left + x - w / 2)) + 'px';
            box.style.top = Math.max(8, r.top + bottom - box.offsetHeight) + 'px';
        }
    }
    // What each kind of dot means; only kinds this arc has are listed.
    function legend(a, sketches) {
        var has = function(test) { return a.scenes.some(test); };
        var items = [['', 'Both there in person', true],
            ['is-apart', 'One of them only by text, email or phone', has(function(s) { return s.presence === 'one'; })],
            ['is-unread', 'Not read yet', has(function(s) { return s.value === undefined; })],
            ['is-yours', 'A value you set', has(function(s) { return s.source === 'writer'; })]];
        return el('div', {className: 'arcs-legend', 'aria-label': 'What the dots mean'}, items.filter(function(i) { return i[2]; }).map(function(i) {
            return el('span', {}, [el('span', {className: 'arcs-dot is-key ' + i[0], 'aria-hidden': 'true'}), i[1]]);
        }).concat([sketches ? el('span', {text: (sketches === 1 ? '1 sketch' : sketches + ' sketches') + ' left off: no prose yet'}) : null,
            el('span', {className: 'arcs-legend-note', text: 'Heights are the agent\u2019s reading, not a measurement'})].filter(Boolean)));
    }
    // With AI on, the one thing to know beyond clicking a dot: the line can be argued with in chat.
    function chatHint() {
        return document.documentElement.dataset.ai === 'off' || current ? null
            : el('p', {className: 'arcs-chat-hint setup-links-muted', text: 'Disagree with a dot, or want to try a change? Ask in chat.'});
    }
    // The card for the dot just clicked comes into view, without moving the chart off screen when it fits.
    function showSelected() {
        var card = tab.body.querySelector('.arcs-selected');
        if (card && typeof card.scrollIntoView === 'function') card.scrollIntoView({block: 'nearest', behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth'});
    }
    // "10 points closer than in Opening at the Bar": the change in the arc's own words.
    function movedText(a, n, title) {
        if (!n) return 'Same as in ' + title;
        var pts = plural(Math.abs(n), 'point') + ' ';
        if (a.measure === 'close') return pts + (n > 0 ? 'closer' : 'further apart') + ' than in ' + title;
        return pts + 'nearer \u201c' + (n > 0 ? a.hi : a.lo) + '\u201d than in ' + title;
    }
    function selected(a) {
        var sc = sceneOf(a, view.sel);
        if (!sc) return el('p', {className: 'arcs-pick-hint', text: 'Click a dot on the chart to read that scene here, with the reason it sits where it does.'});
        // How far the line moved from the last scene placed before this one.
        var rated = a.scenes.filter(function(x) { return x.value !== undefined; }), at = rated.indexOf(sc), prev = at > 0 ? rated[at - 1] : null;
        var moved = prev && sc.value !== undefined ? sc.value - prev.value : null;
        var markRow = el('span', {className: 'setup-links-actions'}, [
            sc.line ? button('Go to', function() { goTo(sc.path, sc.line); }, {'aria-label': 'Go to this quote in ' + sc.title}) : button('Open scene', function() { goTo(sc.path); })]);
        return el('div', {className: 'arcs-selected'}, [
            el('div', {className: 'setup-links-bar'}, [
                el('span', {}, [el('b', {text: sc.title}), el('span', {className: 'setup-links-muted', text: ' ' + where(sc.path)
                    + (sc.value !== undefined ? ' · ' + a.label + ' ' + sc.value + (a.shape === 'each' && sc.value_b !== undefined ? ' / ' + sc.value_b : '') : '')
                    + (sc.source === 'writer' ? ' · yours' : sc.confidence !== undefined ? ' · ' + sc.confidence + '% confidence' : '')
                    + (sc.presence === 'one' ? ' · one of them is not there in person' : '') + (sc.stale ? ' · changed since it was read' : '')})]),
                markRow]),
            sc.moment || moved !== null ? el('div', {className: 'arcs-moment'}, [sc.moment ? el('b', {text: sc.moment}) : null,
                moved !== null ? el('span', {className: 'arcs-moved ' + (moved > 0 ? 'is-up' : moved < 0 ? 'is-down' : ''), text: movedText(a, moved, prev.title)}) : null]) : null,
            sc.reason ? el('span', {className: 'links-reason', text: sc.reason}) : el('span', {className: 'setup-links-muted', text: sc.sketch ? 'A sketch: there is no prose to read yet.' : 'Not read yet. Update to place it on the line.'}),
            sc.quote ? el('blockquote', {className: 'arcs-quote', text: sc.quote}) : null,
            scenePane(a, sc)
        ]);
    }
    // The scene itself, opened at the words its value rests on, as in Links.
    var sceneText = null;
    function scenePane(a, sc) {
        var key = a.id + ' ' + sc.path + ' ' + (sc.quote || '');
        var ctx = current;
        if (!sceneText || sceneText.key !== key) {
            var asked = sceneText = {key: key, paragraphs: null, error: ''};
            // A copy in a plan brings its own quote: the arc may have changed or gone since.
            var url = '/api/arcs/scene?arc=' + encodeURIComponent(a.id) + '&path=' + encodeURIComponent(sc.path) + (view.embed || a.kind === 'words' ? '&quote=' + encodeURIComponent(sc.quote || '') : '');
            fetch(url).then(function(r) { return r.json(); }, function() { throw new Error('Could not reach Proseview.'); }).then(function(answer) {
                if (!answer.ok) throw new Error(answer.error || 'The scene could not be read.');
                asked.paragraphs = answer.paragraphs;
            }).catch(function(e) {
                asked.error = e.message;
            }).then(function() {
                within(ctx, function() {
                    var host = sceneText === asked && tab.body.querySelector('.arcs-scene-text');
                    if (host) host.replaceWith(scenePane(a, sc));
                    // The text makes the card taller, so bring the whole card on screen again, once per click.
                    if (host && view.reveal === sc.path) { view.reveal = ''; showSelected(); }
                });
            });
        }
        if (sceneText.error) return el('div', {className: 'setup-links-bar arcs-scene-text'}, [
            el('span', {className: 'setup-links-error', role: 'alert', text: sceneText.error}),
            button('Try again', function() {
                within(ctx, function() {
                    sceneText = null;
                    tab.body.querySelector('.arcs-scene-text').replaceWith(scenePane(a, sc));
                });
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
    function deleteControl(a) {
        if (view.confirm === a.id) {
            return el('span', {className: 'setup-links-actions'}, [
                button('Confirm delete', function() { view.confirm = ''; act('edit', {action: 'delete', id: a.id}); }, {className: 'setup-links-btn is-danger pv-confirm-armed pv-confirm-no-drain', 'data-key': 'confirm'}),
                button('Cancel', function() { view.confirm = ''; drawHead(); refocus('delete'); })]);
        }
        return button('Delete arc', function() { view.confirm = a.id; drawHead(); refocus('confirm'); }, {'data-key': 'delete'});
    }
    // Copy to plan: the arc's chart and table go into a comment on a plan you pick,
    // or the first comment of a new one. The plan's description is never touched.
    function openCopy(a) {
        if (view.copy) { view.copy = null; drawHead(); refocus('copy'); return; }
        view.copy = {plans: null, target: 'new', busy: false, done: null, error: ''};
        drawHead();
        fetch('/api/plans').then(function(r) { return r.json(); }).then(function(answer) {
            if (!view.copy) return;
            var open = (answer.plans || []).filter(function(p) { return p.status !== 'closed'; });
            var paths = a.scenes.map(function(s) { return s.path; });
            var best = open.find(function(p) { return (p.scenes || []).some(function(x) { return paths.some(function(q) { return x === q || x.endsWith('/' + q) || q.indexOf(x) === 0; }); }); });
            view.copy.plans = open; view.copy.target = best ? best.number : 'new';
            drawHead(); refocus('copy-target');
        }, function() { if (view.copy) { view.copy.error = 'Could not read your plans.'; drawHead(); } });
    }
    function copyRow(a) {
        var c = view.copy;
        if (c.done) return el('div', {className: 'setup-links-bar arcs-copy', role: 'status'}, [
            el('span', {}, ['Added as a comment on ', planLink(c.done, a)]),
            el('span', {className: 'setup-links-actions'}, [button('Open plan', function() { openPlanAt(c.done, a); }, {className: 'setup-links-btn is-primary', 'data-key': 'copy-open'}),
                button('Done', function() { view.copy = null; drawHead(); refocus('copy'); }, {'data-key': 'copy-done'})])]);
        var choices = [['new', 'A new plan']].concat((c.plans || []).map(function(p) { return [p.number, p.number + ' \u00b7 ' + p.title]; }));
        var target = c.plans ? select('Plan', c.target, choices, function(v) { c.target = v; drawHead(); refocus('copy-target'); }) : el('span', {className: 'setup-links-muted', text: 'Reading your plans\u2026'});
        if (c.plans) target.dataset.key = 'copy-target';
        var row = el('div', {className: 'setup-links-bar arcs-copy'}, [
            el('span', {}, ['Add the chart and a table of its scenes as a comment on ', target]),
            el('span', {className: 'setup-links-actions'}, [
                button(c.busy ? 'Copying\u2026' : c.target === 'new' ? 'Name the plan\u2026' : 'Copy', function() { runCopy(a); }, {className: 'setup-links-btn is-primary', disabled: !c.plans || c.busy, 'data-key': 'copy-go'}),
                button('Cancel', function() { view.copy = null; drawHead(); refocus('copy'); }, {'data-key': 'copy-cancel'})]),
            c.error ? el('p', {className: 'setup-links-error', role: 'alert', text: c.error}) : null]);
        row.addEventListener('keydown', function(e) { if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); view.copy = null; drawHead(); refocus('copy'); } });
        return row;
    }
    function planLink(plan, a) {
        var link = el('a', {className: 'arcs-copy-link', href: planHref(plan), text: plan.number + ' \u00b7 ' + plan.title});
        link.addEventListener('click', function(e) {
            if (e.metaKey || e.ctrlKey || e.shiftKey || e.button) return;
            e.preventDefault(); openPlanAt(plan, a);
        });
        return link;
    }
    // Open the plan at the comment the arc was added as.
    function planHref(plan) { return '#/plan/' + encodeURIComponent(plan.number) + (plan.comment ? '/comment-' + plan.comment : ''); }
    function openPlanAt(plan) {
        location.hash = planHref(plan);
        if (!plan.comment) return;
        // The comment is tall (chart and table), so once its chart has drawn, its top comes into view.
        var started = Date.now();
        (function look() {
            var where = '#plan-comment-' + plan.comment + ' .arcs-plan';
            if (document.querySelector(where + ' .arcs-chart')) {
                // The plan may redraw meanwhile, so it is found again before scrolling.
                setTimeout(function() { var host = document.querySelector(where); if (host) host.scrollIntoView({block: 'start'}); }, 450);
                return;
            }
            if (Date.now() - started < 8000) setTimeout(look, 120);
        })();
    }
    // A new plan is named in the Plans tab's own New plan form, with a title
    // suggested from the arc and its chapters linked; the arc goes in as the
    // first comment once the plan is created. Cancel there makes nothing.
    function newPlanFor(a) {
        var read = a.scenes.filter(function(s) { return s.value !== undefined || s.words; }).map(function(s) { return s.path; });
        var chapters = read.map(folder).filter(function(f, i, all) { return f && all.indexOf(f) === i; });
        var scope = read.length <= 6 || !chapters.length ? read : chapters.map(function(f) { return f + '/'; });
        var label = a.label.charAt(0).toLowerCase() + a.label.slice(1);
        if (typeof ensurePlansScript !== 'function') { view.copy.error = 'Plans could not load. Reload the page to try again.'; drawHead(); return; }
        ensurePlansScript().then(function() {
            window.proseviewPlans.prepareNew({title: a.name + ': ' + label, scenes: scope, from: {
                back: '#/tab/arcs',
                note: 'The arc \u201c' + a.name + ' \u00b7 ' + a.label + '\u201d goes in as the plan\u2019s first comment: its chart and a table of its scenes.',
                created: function(plan) {
                    return request('copy-to-plan', {arc: a.id, number: plan.number}).then(function(answer) {
                        return '#/plan/' + encodeURIComponent(answer.plan.number) + (answer.plan.comment ? '/comment-' + answer.plan.comment : '');
                    });
                }}});
            view.copy = null;
            if (location.hash === '#/tab/plans' && typeof showTab === 'function') showTab('plans');
            else location.hash = '#/tab/plans';
        }, function() { if (view.copy) { view.copy.error = 'Plans could not load. Reload the page to try again.'; drawHead(); } });
    }
    function runCopy(a) {
        var c = view.copy;
        if (!c || c.busy) return;
        if (c.target === 'new') return newPlanFor(a);
        c.busy = true; c.error = ''; drawHead();
        var body = c.target === 'new' ? {arc: a.id, title: a.name + ' \u00b7 ' + a.label, scenes: a.scenes.filter(function(s) { return s.value !== undefined || s.words; }).map(function(s) { return s.path; })}
            : {arc: a.id, number: c.target};
        request('copy-to-plan', body).then(function(answer) {
            if (view.copy !== c) return;
            c.busy = false; c.done = answer.plan; drawHead(); refocus('copy-open');
        }, function(error) { if (view.copy !== c) return; c.busy = false; c.error = error.message; drawHead(); refocus('copy-go'); });
    }
    function refocus(key) {
        var again = key && Array.from(tab.root.querySelectorAll('[data-key]')).find(function(n) { return n.dataset.key === key; });
        if (again) again.focus({preventScroll: true});
    }
    // ── Fear and desire: a timeline in words ──
    // One row above the line and, if picked, one below. A mark stands where
    // what they fear or want changes, its label reaching the scenes it holds
    // for; a dashed stretch is where nothing on the page shows it.
    var TL = {left: 24, right: 140, level: 88, label: 132, step: 48};
    function laneName(a, lane) { return (a.b ? lane.who + ' \u00b7 ' : '') + (lane.lane === 'fear' ? 'Fear' : 'Desire'); }
    function lanesPicked(a) {
        view.lanes = view.lanes || {};
        var p = view.lanes[a.id];
        if (!p) p = view.lanes[a.id] = {up: a.lanes[0].key, down: a.lanes[1] ? a.lanes[1].key : ''};
        return p;
    }
    function laneOf(a, key) { return a.lanes.find(function(l) { return l.key === key; }) || null; }
    function timeline(a) {
        var pick = lanesPicked(a), up = laneOf(a, pick.up), down = pick.down ? laneOf(a, pick.down) : null;
        var scenes = a.scenes.filter(function(sc) { return !sc.sketch || sc.words; });
        // Every scene keeps room for a mark; a long book scrolls sideways instead of stacking labels.
        var width = Math.max(560, tab.body.clientWidth || 900, TL.left + TL.right + Math.max(0, scenes.length - 1) * TL.step);
        var step = scenes.length > 1 ? (width - TL.left - TL.right) / (scenes.length - 1) : 0;
        var at = {}; scenes.forEach(function(sc, i) { at[sc.path] = i; });
        var x = function(i) { return TL.left + i * step; };
        // Each mark takes the nearest level whose last label it clears, so labels never overlap.
        function place(lane) {
            var ends = [], marks = [];
            (lane ? lane.runs : []).forEach(function(r) {
                if (at[r.from] === undefined) return;
                var cx = x(at[r.from]), lv = 0;
                while (ends[lv] !== undefined && ends[lv] > cx - 6) lv++;
                ends[lv] = cx + TL.label;
                marks.push({run: r, x: cx, level: lv});
            });
            return {marks: marks, levels: Math.max(1, ends.length)};
        }
        var top = place(up), bottom = place(down);
        var upH = top.levels * TL.level + 24, downH = down ? bottom.levels * TL.level + 24 : 34;
        var axisY = upH, height = upH + downH;
        var host = el('div', {className: 'arcs-tl', style: 'height:' + height + 'px;min-width:' + width + 'px', role: 'group', 'aria-label': 'Timeline: ' + laneName(a, up) + (down ? ' above the line, ' + laneName(a, down) + ' below' : '')});
        var s = svg('svg', {class: 'arcs-tl-svg', width: width, height: height, viewBox: '0 0 ' + width + ' ' + height, 'aria-hidden': 'true'});
        s.append(svg('line', {x1: TL.left - 24, x2: width - TL.right + 40, y1: axisY, y2: axisY, class: 'arcs-tl-axis'}));
        scenes.forEach(function(sc, i) {
            var first = i === 0 || folder(scenes[i - 1].path) !== folder(sc.path);
            s.append(svg('line', {x1: x(i), x2: x(i), y1: axisY - 4, y2: axisY + 4, class: 'arcs-tl-tick' + (sc.words ? '' : ' is-unread')}));
            if (first) {
                if (i) s.append(svg('line', {x1: x(i) - step / 2, x2: x(i) - step / 2, y1: axisY - 12, y2: axisY + 12, class: 'arcs-tl-tick'}));
                s.append(svg('text', {x: x(i) - (i ? step / 2 : 0) + 4, y: axisY + 22, class: 'arcs-axis'}, chapterOf(sc.path).replace(/^Chapter /, 'Ch ')));
            }
        });
        function gaps(lane, isUp) {
            if (!lane) return;
            var i = 0;
            while (i < scenes.length) {
                var w = scenes[i].words;
                if (!w || w[lane.key]) { i++; continue; }
                var j = i; while (j + 1 < scenes.length && scenes[j + 1].words && !scenes[j + 1].words[lane.key]) j++;
                var gy = isUp ? axisY - 8 : axisY + 8;
                s.append(svg('line', {x1: x(i) - Math.min(14, step * .4), x2: x(j) + Math.min(14, step * .4), y1: gy, y2: gy, class: 'arcs-tl-gap'}));
                i = j + 1;
            }
        }
        gaps(up, true); gaps(down, false);
        host.append(s);
        // Lane names stay at the left while the scenes scroll under them.
        var names = el('div', {className: 'arcs-tl-names', style: 'height:' + height + 'px', 'aria-hidden': 'true'}, [
            el('span', {className: 'arcs-tl-name is-' + up.lane, style: 'top:' + (axisY - 26) + 'px', text: laneName(a, up)}),
            down ? el('span', {className: 'arcs-tl-name is-' + down.lane, style: 'top:' + (axisY + 30) + 'px', text: laneName(a, down)}) : null]);
        function marks(lane, laid, isUp) {
            laid.marks.forEach(function(m) {
                var len = 20 + m.level * TL.level, id = lane.key + '|' + m.run.from;
                s.append(svg('line', {x1: m.x, x2: m.x, y1: axisY, y2: isUp ? axisY - len : axisY + len, class: 'arcs-tl-stem is-' + lane.lane}));
                var span = m.run.from === m.run.to ? where(m.run.from) : where(m.run.from) + ' to ' + where(m.run.to).replace(chapterOf(m.run.from) + ' \u00b7 ', '');
                var b = el('button', {type: 'button', className: 'arcs-tl-mark is-' + lane.lane + (view.sel === id ? ' is-on' : '') + (isUp ? ' is-up' : ''),
                    style: 'left:' + (m.x - 2) + 'px;' + (isUp ? 'bottom:' + (height - axisY + len) + 'px' : 'top:' + (axisY + len) + 'px'),
                    'data-key': 'mark:' + id, 'aria-pressed': String(view.sel === id), 'aria-label': laneName(a, lane) + ': ' + m.run.label + ', ' + span,
                    onclick: (function(ctx) { return function() { within(ctx, function() {
                        view.sel = view.sel === id ? '' : id; view.selScene = m.run.from; view.reveal = view.sel ? m.run.from : '';
                        drawBody(); refocus('mark:' + id); showSelected(); chatSees();
                    }); }; })(current)}, [el('span', {className: 'arcs-tl-label', text: m.run.label}), el('span', {className: 'arcs-tl-span', text: span})]);
                host.append(b);
            });
        }
        marks(up, top, true);
        if (down) marks(down, bottom, false);
        var choices = a.lanes.map(function(l) { return [l.key, laneName(a, l)]; });
        var bar = el('div', {className: 'arcs-tl-pick'}, [
            el('label', {}, ['Above the line ', select('Above the line', pick.up, choices, function(v) { pick.up = v; if (pick.down === v) pick.down = ''; view.sel = ''; drawBody(); refocus('tl-up'); })]),
            el('label', {}, ['Below the line ', select('Below the line', pick.down, [['', 'Nothing: a single timeline']].concat(choices.filter(function(c) { return c[0] !== pick.up; })), function(v) { pick.down = v; view.sel = ''; drawBody(); refocus('tl-down'); })])]);
        bar.querySelectorAll('select')[0].dataset.key = 'tl-up';
        bar.querySelectorAll('select')[1].dataset.key = 'tl-down';
        var unread = !a.scenes.some(function(sc) { return sc.words; });
        return el('div', {className: 'arcs-tl-wrap'}, [bar,
            unread ? el('p', {className: 'arcs-pick-hint', text: 'Nothing read yet. Update reads each scene for what they fear and want.'}) : null,
            el('div', {className: 'arcs-tl-frame'}, [names, el('div', {className: 'arcs-tl-scroll'}, [host])])]);
    }
    function motiveCard(a) {
        var parts = (view.sel || '').split('|'), lane = parts[0] && laneOf(a, parts[0]);
        var run = lane && lane.runs.find(function(r) { return r.from === parts[1]; });
        if (!run) return el('p', {className: 'arcs-pick-hint', text: 'Click a mark to read the lines that show it, in each scene it holds for.'});
        var order = a.scenes.map(function(sc) { return sc.path; });
        var inRun = a.scenes.slice(order.indexOf(run.from), order.indexOf(run.to) + 1).filter(function(sc) { return sc.words && sc.words[lane.key]; });
        var shown = inRun.find(function(sc) { return sc.path === view.selScene; }) || inRun[0];
        var item = shown.words[lane.key];
        var tabs = inRun.length > 1 ? el('div', {className: 'arcs-tl-scenes', role: 'group', 'aria-label': 'Scenes in this stretch'}, inRun.map(function(sc) {
            return el('button', {type: 'button', className: 'setup-links-btn' + (sc === shown ? ' is-on' : ''), 'aria-pressed': String(sc === shown), 'data-key': 'tl-scene:' + sc.path, text: sc.title,
                onclick: (function(ctx) { return function() { within(ctx, function() { view.selScene = sc.path; drawBody(); refocus('tl-scene:' + sc.path); }); }; })(current)});
        })) : null;
        var pseudo = Object.assign({}, shown, {quote: item.quote || ''});
        return el('div', {className: 'arcs-selected arcs-tl-card is-' + lane.lane}, [
            el('div', {className: 'setup-links-bar'}, [
                el('span', {}, [el('b', {text: laneName(a, lane) + ': ' + run.label}),
                    el('span', {className: 'setup-links-muted', text: ' ' + plural(inRun.length, 'scene')})]),
                el('span', {className: 'setup-links-actions'}, [item.line ? button('Go to', function() { goTo(shown.path, item.line); }, {'aria-label': 'Go to this line in ' + shown.title}) : button('Open scene', function() { goTo(shown.path); })])]),
            tabs,
            el('div', {className: 'arcs-moment'}, [item.text !== run.label ? el('b', {text: item.text}) : null, el('span', {className: 'setup-links-muted', text: shown.title + ', ' + where(shown.path)})]),
            item.quote ? null : el('span', {className: 'setup-links-muted', text: 'No exact line was found for this one.'}),
            scenePane(a, pseudo)]);
    }
    function drawBody() {
        if (!tab || !tab.root.isConnected || !data) return;
        var a = arc(), kids = [];
        if (view.form) kids.push(form());
        else if (!a) kids.push(empty());
        else {
            var wi = whatif && whatif.arc === a.id;
            if (wi) kids.push(el('div', {className: 'arcs-whatif-banner', role: 'status'}, [
                el('span', {}, [el('b', {text: 'What if, from chat '}), whatif.spec.title || '', '. The dashed line is the change. Your scenes are unchanged.']),
                button('Hide', function() { whatif = null; drawBody(); paintCards(); })]));
            if (a.kind === 'words') {
                // Width is what the resize check compares, so it is kept here too.
                W = fitWidth();
                kids.push(timeline(a));
                kids.push(motiveCard(a));
                var had = tab.body.querySelector('.arcs-tl-scroll'), x0 = had ? had.scrollLeft : -1;
                tab.body.replaceChildren.apply(tab.body, kids.filter(Boolean));
                var sc = tab.body.querySelector('.arcs-tl-scroll');
                // Keep the place on a redraw; the first time, start where the first mark is.
                if (sc && x0 >= 0) sc.scrollLeft = x0;
                else if (sc) { var first = sc.querySelector('.arcs-tl-mark'); if (first) sc.scrollLeft = Math.max(0, first.offsetLeft - 40); }
                return;
            }
            W = fitWidth();
            // Sketches have no prose to place, so they stay off the line instead of floating in the middle of it.
            var drawn = Object.assign({}, a, {scenes: a.scenes.filter(function(sc) { return !sc.sketch || sc.value !== undefined; })});
            // In a plan's narrow side column the chart keeps room for every dot and scrolls sideways.
            var roomy = view.embed ? Math.min(1120, 140 + drawn.scenes.length * 30) : 0;
            var scroll = view.embed && roomy > tab.body.clientWidth;
            if (scroll) W = Math.max(W, roomy);
            var wrap = el('div', {className: 'arcs-chart-wrap', style: 'aspect-ratio: ' + W + ' / ' + H + (scroll ? ';width:' + W + 'px' : '')}, [chart(drawn), dots(drawn)]);
            kids.push(scroll ? el('div', {className: 'arcs-chart-scroll', tabindex: '0', role: 'group', 'aria-label': 'Chart, scrolls sideways'}, [wrap]) : wrap);
            kids.push(legend(drawn, a.scenes.length - drawn.scenes.length));
            var hint = chatHint(); if (hint) kids.push(hint);
            kids.push(selected(a));
        }
        var was = tab.body.querySelector('.arcs-chart-scroll'), left = was ? was.scrollLeft : 0;
        tab.body.replaceChildren.apply(tab.body, kids.filter(Boolean));
        var now = tab.body.querySelector('.arcs-chart-scroll');
        if (now) now.scrollLeft = left;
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
        return (spec.values || []).every(function(v) { var s = sceneOf(a, v.path); return s && s.value === v.value && s.source === 'writer'; });
    }
    function paintPatch(card, error, busy) {
        var spec = card.spec, a = data && data.arcs.find(function(x) { return x.id === spec.arc; });
        var rows = [];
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
            header(spec.title || 'What if', spec.verdict || ''),
            el('div', {className: 'discuss-beatmap-body'}, (spec.facts || []).map(function(f) {
                return el('div', {className: 'discuss-beatmap-patch-row'}, [el('span', {className: 'patch-beat-label', text: f.k || ''}), el('span', {text: f.v || ''})]);
            }).concat((spec.leadups || []).map(function(l) {
                return el('div', {className: 'arcs-card-leadup'}, [el('b', {text: l.what || 'Link'}), l.reason ? el('p', {className: 'links-why-open', text: l.reason}) : null, draftOrQuote(l.from), draftOrQuote(l.to)]);
            }))),
            el('div', {className: 'discuss-beatmap-footer'}, [
                note ? el('span', {className: 'discuss-beatmap-status success', role: 'status', text: note}) : null,
                a ? button(on ? 'Hide on the arc' : 'Show on the arc', function() {
                    whatif = on ? null : {arc: a.id, spec: spec, text: card.text};
                    if (!on) { view.arc = a.id; if (!document.documentElement.classList.contains('pv-phone')) location.hash = '#/tab/arcs'; }
                    draw();
                }) : data ? el('span', {className: 'setup-links-muted', text: 'That arc is gone.'}) : null,
                picker,
                button(busy ? 'Saving…' : plans ? 'Add to plan' : 'Add to a plan…', function() { plans ? savePlan(card) : loadPlans(card); }, {className: plans ? 'setup-links-btn is-primary' : 'setup-links-btn', disabled: !!busy})
            ].filter(Boolean)),
            card.error ? el('p', {className: 'setup-links-error', role: 'alert', text: card.error}) : null].filter(Boolean));
    }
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
        [].concat((spec.points || []).map(function(p) { return p.path || p.after; })).concat((spec.leadups || []).map(function(l) { return (l.from && (l.from.path || l.from.after)) || ''; }))
            .forEach(function(p) { if (p && out.indexOf(p) < 0) out.push(p); });
        return out;
    }
    function planText(spec) {
        var lines = ['## ' + (spec.title || 'What if') + ' (tried in Arcs)', ''];
        if (spec.verdict) lines.push('Result: ' + spec.verdict + '.', '');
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
                if (typeof ResizeObserver === 'function') { sizes = new ResizeObserver(function() { if (data && arc() && !view.form && Math.abs(fitWidth() - W) > 24) drawBody(); }); sizes.observe(body); }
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
        ,
        // A ```proseview:arc block in a plan: the arc as it was copied, drawn
        // as in the Arcs tab. Its dots open the scene card with its text.
        embed: function(host, text) {
            var snap = null;
            try { snap = JSON.parse(text); } catch (e) { snap = null; }
            var ok = snap && typeof snap === 'object' && Array.isArray(snap.scenes) && snap.scenes.every(function(sc) { return sc && typeof sc.path === 'string'; });
            if (!ok) { host.replaceChildren(el('pre', {className: 'arcs-plan-raw', text: text})); return; }
            var a = {id: 'plan-' + String(snap.id || 'arc').replace(/[^\w-]/g, ''), name: String(snap.name || ''), label: String(snap.label || ''),
                lo: String(snap.lo || ''), hi: String(snap.hi || ''), shape: snap.shape === 'each' ? 'each' : 'one', measure: String(snap.measure || ''),
                scenes: snap.scenes.map(function(sc) {
                    var out = {path: sc.path, title: String(sc.title || sc.path)};
                    ['value', 'value_b', 'confidence', 'line'].forEach(function(k) { if (typeof sc[k] === 'number') out[k] = sc[k]; });
                    ['moment', 'reason', 'quote', 'source', 'presence'].forEach(function(k) { if (typeof sc[k] === 'string') out[k] = sc[k]; });
                    if (sc.words && typeof sc.words === 'object') {
                        out.words = {};
                        Object.keys(sc.words).forEach(function(k) {
                            var w = sc.words[k];
                            if (w && typeof w.text === 'string') out.words[k] = {text: w.text, quote: typeof w.quote === 'string' ? w.quote : '', line: typeof w.line === 'number' ? w.line : null};
                        });
                    }
                    return out;
                })};
            // A Fear and desire copy brings its rows and the runs they were grouped into.
            if (snap.kind === 'words' && Array.isArray(snap.lanes)) {
                a.kind = 'words';
                a.b = snap.lanes.some(function(l) { return l && /_b$/.test(l.key); }) ? 'b' : '';
                a.lanes = snap.lanes.filter(function(l) { return l && typeof l.key === 'string'; }).map(function(l) {
                    return {key: l.key, who: String(l.who || ''), lane: l.lane === 'fear' ? 'fear' : 'desire',
                        runs: (Array.isArray(l.runs) ? l.runs : []).filter(function(r) { return r && typeof r.from === 'string' && typeof r.to === 'string'; })
                            .map(function(r) { return {from: r.from, to: r.to, label: String(r.label || '')}; })};
                });
                if (!a.lanes.length) { host.replaceChildren(el('pre', {className: 'arcs-plan-raw', text: text})); return; }
            }
            var body = el('div', {className: 'links-body arcs-body arcs-plan-body'});
            var root = el('div', {className: 'arcs-plan', role: 'group', 'aria-label': 'Arc: ' + a.name + ' \u00b7 ' + a.label}, [body]);
            host.replaceChildren(root);
            var ctx = {view: {arc: a.id, sel: '', form: null, confirm: '', embed: true}, data: {arcs: [a]}, tab: {root: root, body: body}, sceneText: null};
            // The Markdown is often built off screen first; draw once it is in the page.
            var tries = 0;
            (function paint() {
                if (!root.isConnected) { if (tries++ < 120) requestAnimationFrame(paint); return; }
                within(ctx, drawBody);
            })();
            if (typeof ResizeObserver === 'function') new ResizeObserver(function() {
                within(ctx, function() { if (root.isConnected && Math.abs(fitWidth() - W) > 24) drawBody(); });
            }).observe(body);
        }
    };
})();
