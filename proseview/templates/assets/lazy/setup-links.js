// ── Links across scenes: setups and payoffs over the whole book ──────────
// Loaded when the Links tab opens, or when a scene's setups and payoffs are
// shown. The tab has scenes in two columns, setups on the left, and opens a
// link as both passages side by side. "Elsewhere in the book" lists a scene's.
window.proseviewSetupLinks = (function() {
    var data = null;          // the last answer from the server
    var problem = '';         // why there is none, or why an action failed
    var tab = null;           // {root, head, body}
    var view = {show: '', least: null, pick: null, scope: '', kind: '', open: {}, link: ''};
    var passages = null;      // both scenes of the open link
    var scene = null;         // {host, path}
    var open = {};            // link ids whose quotes are showing
    var undo = null;          // the link just dismissed
    var draft = null;         // the add form, kept through redraws of the pane
    var timer = null;
    var sizes = null;         // redraws the arrows when the columns change size

    function el(tag, props, children) {
        var node = document.createElement(tag);
        Object.keys(props || {}).forEach(function(key) {
            if (key === 'text') node.textContent = props[key];
            else if (key.indexOf('on') === 0 || key === 'className' || key === 'value' || key === 'disabled' || key === 'open' || key === 'hidden') node[key] = props[key];
            else node.setAttribute(key, props[key]);
        });
        (children || []).forEach(function(child) { if (child) node.append(child); });
        return node;
    }
    function button(label, onclick, props) {
        return el('button', Object.assign({type: 'button', className: 'setup-links-btn', text: label, onclick: onclick}, props || {}));
    }
    function info(path) {
        return storyModel.scenes.find(function(s) { return s.path === path; }) || {path: path, title: path, chapter: ''};
    }
    function place(path) {
        var s = info(path);
        return (s.title || path) + (s.chapter ? ' · ' + where(path) : '');
    }
    // The scene's place in its chapter, in reading order.
    function numberOf(path) {
        var at = info(path);
        return storyModel.scenes.filter(function(s) { return s.chapter === at.chapter && folder(s.path) === folder(path); }).indexOf(at) + 1;
    }
    function where(path) { var n = numberOf(path); return chapterOf(path) + (n ? ' · Scene ' + n : ''); }
    function linksOf(path) {
        return data ? data.links.filter(function(l) { return l.setup.path === path || l.payoff.path === path; }) : [];
    }
    function plural(n, word) { return n + ' ' + word + (n === 1 ? '' : 's'); }

    // ── server ──
    function request(action, body) {
        return fetch('/api/setup-links' + (action ? '/' + action : ''), action
            ? {method: 'POST', headers: pvHeaders(), body: JSON.stringify(body || {})} : undefined)
            .then(function(response) { return response.json(); }, function() { throw new Error('Could not reach Proseview.'); })
            .then(function(answer) {
                if (!answer.ok) throw new Error(answer.error || 'That did not work. Try again.');
                data = answer; problem = '';
                clearTimeout(timer);
                if (data.job && data.job.active) timer = setTimeout(refresh, 1500);
                return answer;
            });
    }
    function refresh() {
        return request().then(draw, function(error) {
            // A run goes on without this page, so keep asking.
            problem = error.message;
            if (data && data.job && data.job.active) timer = setTimeout(refresh, 5000);
            draw();
        });
    }
    function act(action, body) {
        return request(action, body).then(function() { draw(); return true; }, function(error) { problem = error.message; draw(); return false; });
    }

    // ── one link ──
    function quote(end, name) {
        return el('div', {className: 'setup-links-quote'}, [
            el('div', {className: 'setup-links-end'}, [el('span', {text: name + ' · ' + place(end.path)}),
                end.line === null ? null : button('Go to', function() { openProsviewFileReference({kind: 'scene', path: end.path, line: end.line}); },
                    {'aria-label': 'Go to this quote in ' + (info(end.path).title || end.path)})]),
            el('blockquote', {text: end.quote}),
            end.line === null ? el('div', {className: 'setup-links-muted', text: 'These words are no longer in the scene.'}) : null
        ]);
    }
    function row(link, path) {
        var out = link.setup.path === path, other = out ? link.payoff : link.setup;
        var details = el('details', {className: 'setup-links-item', open: !!open[link.id], 'data-link': link.id}, [
            el('summary', {}, [
                el('span', {className: 'setup-links-what', text: link.what}),
                el('span', {className: 'setup-links-muted', text: (out ? '→ returns in ' : '← from ') + place(other.path)})
            ]),
            el('p', {className: 'links-why-open'}, why(link, true)),
            quote(link.setup, names(link).setup), quote(link.payoff, names(link).payoff),
            button('Side by side', function() { view.link = link.id; passages = null; location.hash = '#/tab/links'; }),
            button('Not a link', function() {
                act('edit', {action: 'dismiss', id: link.id}).then(function(ok) { if (ok) { undo = link; draw(); } });
            })
        ]);
        details.addEventListener('toggle', function() { open[link.id] = details.open; });
        return details;
    }
    function undoLine() {
        return el('div', {className: 'setup-links-undo', role: 'status'}, [
            el('span', {text: 'Removed “' + undo.what + '”.'}),
            button('Undo', function() { var id = undo.id; act('edit', {action: 'restore', id: id}).then(function(ok) { if (ok) { undo = null; draw(); } }); })
        ]);
    }
    function list(path) {
        var rows = linksOf(path).map(function(link) { return row(link, path); });
        if (undo && (undo.setup.path === path || undo.payoff.path === path)) {
            rows.unshift(undoLine());
        }
        return rows;
    }
    function errorLine() {
        return problem ? el('p', {className: 'setup-links-error', role: 'alert', text: problem}) : null;
    }

    // ── finding links ──
    var STAGES = {read: 'Reading scenes', match: 'Matching scenes', check: 'Checking matches', rate: 'Dropping weak links'};
    // ── who does the work ──
    var AGENTS = {claude: 'Claude', codex: 'Codex', agy: 'Agy'};
    var chosen = null;        // {agent, model, effort} picked here, saved by the next search
    var catalogs = {};        // agent → its models, null while they load
    function using() { return chosen || data.using; }
    function choose(change) { chosen = Object.assign({}, using(), change); drawTab(); }
    function capital(word) { return word.charAt(0).toUpperCase() + word.slice(1); }
    function catalog(agent) {
        if (catalogs[agent] === undefined) {
            catalogs[agent] = null;
            fetch('/api/discuss/models', {method: 'POST', headers: pvHeaders(), body: JSON.stringify({agent: agent})})
                .then(function(r) { return r.json(); }).then(function(answer) { catalogs[agent] = answer.catalog || {}; }, function() { catalogs[agent] = {}; })
                .then(function() { if (data) drawTab(); });
        }
        return catalogs[agent] || {};
    }
    function pick(label, value, options, change) {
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
        return [
            pick('Agent', now.agent, Object.keys(AGENTS).map(function(a) { return [a, AGENTS[a]]; }), function(v) { choose({agent: v, model: '', effort: ''}); }),
            pick('Model', now.model, [['', 'Default model' + (own.label ? ' (' + own.label + ')' : '')]].concat(models.map(function(m) { return [m.id, m.label]; })), function(v) { choose({model: v, effort: ''}); }),
            pick('Effort', now.effort, [['', 'Default effort' + (usual ? ' (' + usual + ')' : '')]].concat(efforts.map(function(e) { return [e, capital(e) + ' effort']; })), function(v) { choose({effort: v}); })
        ];
    }
    function progress(job) {
        tab.root.style.setProperty('--links-sweep-at', -(Date.now() % 2400) + 'ms');
        return el('div', {className: 'links-run'}, [
            el('div', {className: 'setup-links-bar'}, [
                el('b', {className: 'links-sweep', role: 'status', text: (STAGES[job.stage] || 'Working') + (job.total ? ' · ' + job.done + ' of ' + job.total : '') + (job.found ? ' · ' + job.found + ' found' : '')}),
                button('Stop', function() { act('stop'); })
            ]),
            job.using ? el('div', {className: 'setup-links-muted', text: [AGENTS[job.using.agent], job.using.model, job.using.effort && job.using.effort + ' effort'].filter(Boolean).join(' · ')}) : null,
            el('div', {className: 'links-doing', 'aria-hidden': 'true'}, (job.doing || []).map(function(text) { return el('div', {}, [el('span', {className: 'links-sweep', text: text + '…'})]); })),
            job.recent && job.recent.length ? el('div', {className: 'setup-links-muted', text: 'Just found: ' + job.recent.slice().reverse().join(' · ')}) : null
        ]);
    }
    function finder() {
        var job = data.job;
        if (job && job.active) return progress(job);
        var pending = data.pending, first = !data.read && !data.links.length;
        var folders = [];
        pending.forEach(function(p) { var f = folder(p); if (f && folders.indexOf(f) < 0) folders.push(f); });
        if (folders.indexOf(view.scope) < 0) view.scope = '';
        var picker = folders.length > 1 && el('select', {'aria-label': 'Scenes to read', onchange: function() { view.scope = picker.value; }},
            [el('option', {value: '', text: (first ? 'Whole book' : data.again ? 'All of these' : 'All new or changed') + ' (' + plural(pending.length, 'scene') + ')'})].concat(folders.map(function(f) {
                var mine = pending.filter(function(p) { return folder(p) === f; });
                return el('option', {value: f, text: chapterOf(mine[0]) + ' (' + plural(mine.length, 'scene') + ')'});
            })));
        if (picker) picker.value = view.scope;
        var agent = AGENTS[using().agent];
        function start(body) { act('run', Object.assign({using: using()}, body)).then(function(ok) { if (ok) chosen = null; }); }
        var note = job && job.error ? 'The search stopped: ' + job.error
            : job && job.stopped ? 'Stopped. Scenes already read are kept.'
            : job && job.failed ? plural(job.failed, 'request') + ' failed. Update to try again.'
            : data.again ? 'Reading the ' + plural(data.again, 'scene') + ' again also looks for echoes: lines, images and gestures that return with a new meaning.'
            : first ? agent + ' reads the scenes, then checks each match against both of them. A whole book can take a while, and you can keep writing.' : '';
        return el('div', {}, [
            el('div', {className: 'setup-links-bar'}, [
                el('span', {text: first ? 'Find what one scene sets up and another pays off, and lines and images that echo.'
                    : plural(data.links.length, 'link') + ' · ' + plural(data.read, 'scene') + ' read' + (pending.length > data.again ? ' · ' + (pending.length - data.again) + ' new or changed' : '')}),
                pending.length ? el('span', {className: 'setup-links-actions'}, [picker || null,
                    button(first ? 'Find links' : 'Update', function() { start({scope: view.scope}); }, {className: 'setup-links-btn is-primary'})])
                    : data.unexplained ? el('span', {className: 'setup-links-actions'}, [el('span', {className: 'setup-links-muted links-count', text: data.unexplained + ' without a reason'}),
                        button('Add reasons', function() { start({}); }, {className: 'setup-links-btn is-primary'})]) : null
            ]),
            pending.length || data.unexplained ? el('div', {className: 'links-workers'}, [el('span', {className: 'setup-links-muted', text: 'Search with'})].concat(workers())) : null,
            note ? el('p', {className: job && (job.error || job.failed) ? 'setup-links-error' : 'setup-links-muted', text: note}) : null
        ]);
    }

    // ── the tab: scenes in two columns ──
    var MANY = 15;  // Past this many links, scenes start closed.
    function folder(path) { return path.indexOf('/') < 0 ? '' : path.slice(0, path.lastIndexOf('/')); }
    function chapterOf(path) { var s = info(path); return s.chapter ? _storyChapterLabel(s.chapter) : folder(path) || 'Book'; }
    function order(path) { var i = storyModel.scenes.findIndex(function(s) { return s.path === path; }); return i < 0 ? 1e6 : i; }
    // Says what RATE_PROMPT in setup_links.py asks of each band.
    var LEAST = 'Hides links below this confidence. 80% or more: something specific is set up and later comes back changed. If you cut the setup, the payoff would stop working. '
        + '50 to 79%: smaller callbacks and details that return. Links you add or change yourself always show. The number is the agent\u2019s judgment, so it can be wrong.';
    function enough(link) { return link.source === 'writer' || link.confidence === undefined || view.least === null || link.confidence >= view.least; }
    // The same words as in the Beat map's Setups & payoffs.
    var ECHO = 'Echo: a line, image or gesture that comes back later with a new meaning.';
    var SURE = 'How sure the agent is that you meant this link and would want to know about it. It is a judgment, not a measurement.';
    function names(link) { return link && link.kind === 'echo' ? {setup: 'First', payoff: 'Returns'} : {setup: 'Setup', payoff: 'Payoff'}; }
    function sure(link) { return link.source === 'writer' ? 'Yours' : link.confidence === undefined ? '' : link.confidence + '%'; }
    // What a link is, how sure the agent is, and why the two are linked.
    function why(link, plain) {
        var note = sure(link);
        return [el('span', {className: 'links-why-head'}, [
            link.kind === 'echo' ? el('span', {className: 'links-tag has-tip', tabindex: '0', 'aria-label': 'Echo. ' + ECHO, 'data-tip': ECHO, text: 'Echo'}) : null,
            plain ? null : el('b', {text: link.what}),
            note ? el('span', {className: 'setup-links-muted', title: link.source === 'writer' ? 'You added or changed this link.' : SURE, text: note === 'Yours' ? note : note + ' confidence'}) : null
        ]), link.reason ? el('span', {className: 'links-reason', text: link.reason}) : null];
    }
    function shown() {
        return data.links.filter(function(l) {
            return enough(l) && (!view.kind || (l.kind === 'echo') === (view.kind === 'echo')) && (!view.show || [l.setup.path, l.payoff.path].some(function(p) { return p === view.show || folder(p) + '/' === view.show; }));
        }).sort(function(a, b) { return order(a.setup.path) - order(b.setup.path) || (a.setup.line || 0) - (b.setup.line || 0) || order(a.payoff.path) - order(b.payoff.path) || (a.payoff.line || 0) - (b.payoff.line || 0); });
    }
    // Every scene has its own color, the same in both columns. Arrows and quotes
    // take the color of the scene that set them up. Counted over every link, so
    // a filter does not change it; hues a step apart look different, and a
    // second dozen falls between the first.
    function colorOf(path, name) {
        var scenes = {};
        data.links.forEach(function(l) { scenes[l.setup.path] = scenes[l.payoff.path] = 1; });
        var i = Object.keys(scenes).sort(function(a, b) { return order(a) - order(b) || (a < b ? -1 : 1); }).indexOf(path);
        return '--' + (name || 'link') + '-hue: ' + ((250 + i * 150 + Math.floor(i / 12) * 15) % 360);
    }
    function isOpen(side, path, count) {
        var set = view.open[side + ':' + path];
        return set === undefined ? count <= MANY : set;
    }
    function column(side, links) {
        var scenes = {};
        links.forEach(function(l) { (scenes[l[side].path] = scenes[l[side].path] || []).push(l); });
        return el('div', {className: 'links-col'}, [el('div', {className: 'bm-arcs-colhead', text: names({kind: view.kind})[side]})].concat(
            Object.keys(scenes).sort(function(a, b) { return order(a) - order(b); }).map(function(path) {
                var on = isOpen(side, path, links.length), quotes = [];
                scenes[path].slice().sort(function(a, b) { return (a[side].line || 0) - (b[side].line || 0); }).forEach(function(l) {
                    var same = quotes.find(function(q) { return q.text === l[side].quote; });
                    if (same) { same.ids.push(l.id); same.links.push(l); } else quotes.push({text: l[side].quote, ids: [l.id], links: [l], what: l.what, color: colorOf(l.setup.path)});
                });
                return el('div', {className: 'links-scene', style: colorOf(path, 'scene'), 'data-side': side, 'data-path': path, 'data-ids': scenes[path].map(function(l) { return l.id; }).join(' ')}, [
                    el('button', {type: 'button', className: 'links-scene-head', 'aria-expanded': String(on), 'data-key': side + ':' + path, onclick: function() { view.open[side + ':' + path] = !on; drawMap(); }}, [
                        el('span', {className: 'links-caret', 'aria-hidden': 'true', text: on ? '▾' : '▸'}),
                        el('span', {className: 'links-scene-title', text: info(path).title || path}),
                        el('span', {className: 'setup-links-muted', text: where(path) + ' · ' + plural(scenes[path].length, 'link')})
                    ])
                ].concat(on ? quotes.map(function(q) {
                    return el('button', {type: 'button', className: 'links-quote', style: q.color, 'data-side': side, 'data-ids': q.ids.join(' '), 'data-key': side + ':' + q.ids[0],
                        onclick: function() { pickQuote(side, q.links); }}, [el('span', {text: q.text}), side === 'payoff' ? el('span', {className: 'links-mark'}, q.links.map(function(l) {
                            return el('span', {}, [l.kind === 'echo' ? el('span', {className: 'links-tag', text: 'Echo'}) : null, sure(l)]);
                        })) : null]);
                }) : []));
            })));
    }
    function filters(links) {
        var chapters = {}, paths = {};
        data.links.forEach(function(l) { [l.setup.path, l.payoff.path].forEach(function(p) { paths[p] = 1; if (folder(p)) chapters[folder(p)] = p; }); });
        var picker = el('select', {'aria-label': 'Show', 'data-key': 'show', onchange: function() { view.show = picker.value; view.open = {}; drawMap(); }},
            [el('option', {value: '', text: 'All scenes'})].concat(Object.keys(chapters).sort(function(a, b) { return order(chapters[a]) - order(chapters[b]); }).map(function(f) {
                return el('optgroup', {label: chapterOf(chapters[f])}, [el('option', {value: f + '/', text: 'All of ' + chapterOf(chapters[f])})].concat(
                    Object.keys(paths).filter(function(p) { return folder(p) === f; }).sort(function(a, b) { return order(a) - order(b); })
                        .map(function(p) { return el('option', {value: p, text: (numberOf(p) ? numberOf(p) + '. ' : '') + (info(p).title || p)}); })));
            })));
        picker.value = view.show;
        var echoes = data.links.filter(function(l) { return l.kind === 'echo'; }).length;
        function kindButton(value, text, count, tip) {
            return el('button', {type: 'button', className: 'scene-view-btn', 'aria-pressed': String(view.kind === value), 'data-key': 'kind:' + value, title: tip || '',
                onclick: function() { view.kind = value; drawMap(); }}, [text + ' ', el('span', {className: 'links-kind-count', text: String(count)})]);
        }
        var kinds = echoes ? el('div', {className: 'scene-view-switch links-kinds', role: 'group', 'aria-label': 'Kind'}, [
            kindButton('', 'All', data.links.length), kindButton('setup', 'Setups', data.links.length - echoes), kindButton('echo', 'Echoes', echoes, ECHO)]) : null;
        var levels = data.links.filter(function(l) { return l.source !== 'writer' && l.confidence !== undefined; }).map(function(l) { return l.confidence; });
        var low = Math.min.apply(null, levels), high = Math.max.apply(null, levels);
        function level() { return view.least === null ? 'Any confidence' : view.least + '% or more'; }
        // While it is dragged only the columns below are redrawn, so the slider stays under the pointer.
        var slider = high > low ? el('input', {type: 'range', className: 'discuss-model-effort-slider', min: low, max: high, step: 1, value: view.least === null ? low : view.least,
            'aria-label': 'Lowest confidence to show', 'aria-valuetext': level(), 'data-key': 'least',
            oninput: function() {
                view.least = +slider.value > low ? +slider.value : null;
                readout.textContent = level(); slider.setAttribute('aria-valuetext', level());
                var now = shown();
                count.textContent = counted(now);
                while (bar.nextSibling) bar.nextSibling.remove();
                bar.after.apply(bar, columns(now));
                drawArrows();
            },
            onchange: function() { drawMap(); }}) : null;
        var readout = el('span', {className: 'links-least-value', text: level()});
        function counted(list) { return plural(list.length, 'link') + ' shown' + (list.some(function(l) { return l.kind === 'echo'; }) ? '. Dashed arrows are echoes.' : ''); }
        var count = el('span', {className: 'setup-links-muted', text: counted(links)});
        var closed = links.some(function(l) { return !isOpen('setup', l.setup.path, links.length) || !isOpen('payoff', l.payoff.path, links.length); });
        var bar = el('div', {className: 'setup-links-bar'}, [
            count,
            el('span', {className: 'setup-links-actions'}, [picker, kinds,
                slider ? el('span', {className: 'links-least'}, [slider, readout,
                    el('span', {className: 'info-tip', tabindex: '0', role: 'img', 'aria-label': LEAST, 'data-tip': LEAST, text: 'i'})]) : null,
                button(closed ? 'Open all' : 'Close all', function() {
                    links.forEach(function(l) { view.open['setup:' + l.setup.path] = view.open['payoff:' + l.payoff.path] = closed; }); drawMap();
                }, {'data-key': 'all'})])
        ]);
        return bar;
    }
    function refocus(key) {
        var again = key && Array.from(tab.body.querySelectorAll('[data-key]')).find(function(n) { return n.dataset.key === key; });
        if (again) again.focus({preventScroll: true});
    }
    function columns(links) {
        if (!links.length) return [el('p', {className: 'setup-links-muted', text: 'No links match. Choose All scenes, or change the other filters.'})];
        var map = el('div', {className: 'links-map'}, [column('setup', links), el('div', {className: 'links-arrows'}), column('payoff', links)]);
        ['mouseover', 'focusin'].forEach(function(name) { map.addEventListener(name, function(event) { light(event.target.closest('[data-ids]')); }); });
        ['mouseleave', 'focusout'].forEach(function(name) { map.addEventListener(name, function() { light(null); }); });
        map.addEventListener('click', function(event) { if (!event.target.closest('button, .links-arrow')) unpick(); });
        map.addEventListener('keydown', function(event) { if (event.key === 'Escape' && view.pick) { event.stopPropagation(); unpick(); } });
        return [el('div', {className: 'links-why'}, [hint()]), map];
    }
    function drawMap() {
        var active = document.activeElement, key = active && tab.body.contains(active) ? active.dataset.key : '';
        if (view.show && !data.links.some(function(l) { return [l.setup.path, l.payoff.path].some(function(p) { return p === view.show || folder(p) + '/' === view.show; }); })) view.show = '';
        if (view.least !== null && !data.links.some(function(l) { return l.confidence >= view.least; })) view.least = null;
        if (!data.links.some(function(l) { return l.kind === 'echo'; })) view.kind = '';
        var links = shown();
        var kids = [undo ? undoLine() : null];
        if (data.links.length) {
            kids.push(filters(links));
            kids = kids.concat(columns(links));
        }
        tab.body.replaceChildren.apply(tab.body, kids.filter(Boolean));
        refocus(key);
        drawArrows();
    }
    function hint() { return el('span', {className: 'setup-links-muted', text: 'Select a quote to open the scene it is linked to. Select an arrow, or the quote again, to read both scenes side by side.'}); }
    // The selected quote stays lit, with the scenes at the other end open.
    function pickQuote(side, links) {
        if (view.pick && view.pick.side === side && links.some(function(l) { return l.id === view.pick.id; })) { openPicked(); return; }
        var other = side === 'setup' ? 'payoff' : 'setup';
        links.forEach(function(l) { view.open[other + ':' + l[other].path] = true; });
        view.pick = {side: side, id: links[0].id};
        drawMap();
        reveal(quoteAt(side, links[0].id), quoteAt(other, links[0].id));
    }
    function unpick() { view.pick = null; light(null); }
    function openPicked() { var from = quoteAt(view.pick.side, view.pick.id); openLink(view.pick.id, from ? from.dataset.key : ''); }
    function quoteAt(side, id) {
        return Array.from(tab.body.querySelectorAll('.links-quote')).find(function(n) { return n.dataset.side === side && n.dataset.ids.split(' ').indexOf(id) >= 0; });
    }
    // Scrolls toward the other quote, but never so far that the selected one leaves the screen.
    function reveal(from, to) {
        if (!from || !to) return;
        var pane = from.parentElement;
        while (pane && !(/auto|scroll/.test(getComputedStyle(pane).overflowY) && pane.scrollHeight > pane.clientHeight)) pane = pane.parentElement;
        pane = pane || document.scrollingElement;
        var top = tab.body.querySelector('.links-why').offsetHeight + 12 + (pane === document.scrollingElement ? 0 : Math.max(0, pane.getBoundingClientRect().top));
        var bottom = Math.min(window.innerHeight, pane === document.scrollingElement ? window.innerHeight : pane.getBoundingClientRect().bottom) - 12;
        var a = from.getBoundingClientRect(), b = to.getBoundingClientRect();
        if (b.bottom > bottom) pane.scrollTop += Math.max(0, Math.min(b.bottom - bottom, a.top - top));
        else if (b.top < top) pane.scrollTop -= Math.max(0, Math.min(top - b.top, bottom - a.bottom));
    }
    // Everything a scene or quote is linked to lights up, and the rest dims.
    function light(from) {
        var map = tab.body.querySelector('.links-map');
        if (!map) return;
        var picked = view.pick && quoteAt(view.pick.side, view.pick.id);
        if (!picked) view.pick = null;
        from = from || picked || null;
        var ids = from ? from.dataset.ids.split(' ') : [];
        map.classList.toggle('is-lit', !!from);
        // A whole scene's arrows run too close together to label.
        map.classList.toggle('is-labeled', !!from && !from.classList.contains('links-scene'));
        var links = ids.map(find).filter(Boolean), box = tab.body.querySelector('.links-why');
        // Rebuilt only for something else, or its button would vanish under a click.
        var about = (picked && from === picked ? 'picked ' : '') + ids.join(' ');
        if (box && box.dataset.about !== about) {
            box.dataset.about = about;
            box.classList.toggle('is-picked', !!picked && from === picked);
            box.replaceChildren.apply(box, links.length === 1 ? why(links[0]).filter(Boolean) : links.length ? [el('span', {className: 'links-reason', text: links.map(function(l) { return l.what; }).join(' · ')})] : [hint()]);
            if (picked && from === picked) box.appendChild(button('Side by side', openPicked, {'data-key': 'side'}));
        }
        map.querySelectorAll('.links-quote').forEach(function(n) { n.setAttribute('aria-pressed', String(n === picked)); });
        map.querySelectorAll('.links-quote, .links-arrow').forEach(function(n) {
            n.classList.toggle('is-on', n.dataset.ids.split(' ').some(function(id) { return ids.indexOf(id) >= 0; }));
        });
    }
    // An arrow leaves the quote when its scene is open, else the scene's name.
    function end(side, link) {
        var card = Array.from(tab.body.querySelectorAll('.links-scene')).find(function(n) { return n.dataset.side === side && n.dataset.path === link[side].path; });
        if (!card) return null;
        var node = Array.from(card.querySelectorAll('.links-quote')).find(function(n) { return n.dataset.ids.split(' ').indexOf(link.id) >= 0; }) || card.querySelector('.links-scene-head');
        return node.getBoundingClientRect();
    }
    function curve(host, a, b, link, title) {
        var box = host.getBoundingClientRect(), w = box.width, y1 = a.top + a.height / 2 - box.top, y2 = b.top + b.height / 2 - box.top;
        var d = 'M0 ' + y1 + ' C' + w / 2 + ' ' + y1 + ' ' + w / 2 + ' ' + y2 + ' ' + (w - 8) + ' ' + y2 + ' L' + (w - 1) + ' ' + y2 + ' M' + (w - 7) + ' ' + (y2 - 4) + ' L' + (w - 1) + ' ' + y2 + ' L' + (w - 7) + ' ' + (y2 + 4);
        return '<g class="links-arrow' + (link.kind === 'echo' ? ' is-echo' : '') + '" style="' + colorOf(link.setup.path) + '" data-ids="' + escHtml(link.id) + '"><title>' + escHtml(title) + '</title><path class="links-hit" d="' + d + '"/><path d="' + d + '"/>'
            + '<text x="' + w / 2 + '" y="' + (y1 + y2) / 2 + '">' + escHtml(sure(link)) + '</text></g>';
    }
    function drawArrows() {
        if (!tab || !data || !tab.body.offsetParent) return;
        var host = tab.body.querySelector('.links-arrows');
        if (!host) return;
        if (view.link) {
            var a = tab.body.querySelector('[data-end="setup"] mark'), b = tab.body.querySelector('[data-end="payoff"] mark');
            // Words scrolled out of sight are pointed at from the pane's edge.
            var seen = function(mark) {
                var m = mark.getBoundingClientRect(), pane = mark.closest('.links-prose').getBoundingClientRect(), y = Math.min(Math.max(m.top + m.height / 2, pane.top), pane.bottom);
                return {top: y, height: 0};
            };
            host.innerHTML = a && b && find(view.link) ? '<svg aria-hidden="true">' + curve(host, seen(a), seen(b), find(view.link), '') + '</svg>' : '';
            return;
        }
        host.innerHTML = '<svg aria-hidden="true">' + shown().map(function(l) {
            var from = end('setup', l), to = end('payoff', l);
            return from && to ? curve(host, from, to, l, l.what + (l.reason ? '. ' + l.reason : '')) : '';
        }).join('') + '</svg>';
        host.querySelectorAll('.links-arrow').forEach(function(g) { g.addEventListener('click', function() { openLink(g.dataset.ids, 'setup:' + g.dataset.ids); }); });
        light(null);
    }

    // ── one link: both passages side by side ──
    var cameFrom = '';
    function openLink(id, key) {
        if (key) cameFrom = key;
        view.link = id; passages = null;
        drawLink(true);
    }
    function closeLink() {
        view.link = ''; passages = null; tab.drawn = ''; delete tab.body.dataset.link;
        drawTab();
        refocus(cameFrom);
        var back = document.activeElement;
        if (back && tab.body.contains(back)) back.scrollIntoView({block: 'center'});
    }
    function passage(link, name) {
        var side = link[name], all = passages[name];
        var title = info(side.path).title || side.path;
        return el('section', {className: 'links-passage', style: colorOf(side.path, 'scene'), 'data-end': name, 'aria-label': names(link)[name] + ' in ' + title}, [
            el('div', {className: 'setup-links-bar'}, [
                el('span', {}, [el('div', {className: 'bm-arcs-colhead', text: names(link)[name]}), el('b', {text: title}), el('span', {className: 'setup-links-muted', text: ' ' + where(side.path)})]),
                button('Go to', function() { openProsviewFileReference({kind: 'scene', path: side.path, line: side.line || 1}); }, {'aria-label': 'Go to this quote in ' + title})
            ]),
            all.some(function(p) { return p.mark; }) ? null : el('p', {className: 'setup-links-muted', text: 'The linked words are no longer in this scene: “' + side.quote + '”'}),
            el('div', {className: 'links-prose', tabindex: '0', role: 'group', 'aria-label': 'Text of ' + title, 'data-key': 'prose:' + name, onscroll: drawArrows}, all.map(function(p) {
                return p.mark ? el('p', {}, [p.text.slice(0, p.mark[0]), el('mark', {text: p.text.slice(p.mark[0], p.mark[1])}), p.text.slice(p.mark[1])]) : el('p', {text: p.text});
            }))
        ]);
    }
    function proses() { return Array.from(tab.body.querySelectorAll('.links-prose')); }
    function drawLink(focus) {
        // Links found meanwhile redraw this page; keep the reader's place in it.
        var places = tab.body.dataset.link === view.link ? proses().map(function(p) { return p.scrollTop; }) : [];
        var links = shown(), link = data.links.find(function(l) { return l.id === view.link; });
        if (!link) { view.link = ''; drawMap(); return; }
        if (links.indexOf(link) < 0) links = [link];
        var at = links.indexOf(link), active = document.activeElement, key = active && tab.body.contains(active) ? active.dataset.key : '';
        function step(by, label) {
            var next = links[(at + by + links.length) % links.length];
            return links.length > 1 ? button(label, function() { openLink(next.id, 'setup:' + next.id); refocus(label); }, {'data-key': label}) : null;
        }
        tab.body.replaceChildren(
            el('div', {className: 'setup-links-bar'}, [
                button('← Links', closeLink, {'data-key': 'back'}),
                el('span', {className: 'setup-links-actions'}, [
                    links.length > 1 ? el('span', {className: 'setup-links-muted links-count', text: (at + 1) + ' of ' + links.length}) : null, step(-1, 'Previous'), step(1, 'Next'),
                    button('Not a link', function() { act('edit', {action: 'dismiss', id: link.id}).then(function(ok) { if (ok) { undo = link; closeLink(); } }); })])
            ]),
            el('div', {}, [el('h2', {className: 'links-what', text: link.what}), el('p', {className: 'links-why-open'}, why(link, true))]),
            passages && passages.id === link.id
                ? el('div', {className: 'links-map is-passages', style: colorOf(link.setup.path)}, [passage(link, 'setup'), el('div', {className: 'links-arrows'}), passage(link, 'payoff')])
                : el('div', {className: 'analysis-skeleton', 'aria-hidden': 'true'})
        );
        tab.body.dataset.link = view.link;
        proses().forEach(function(p, i) {
            var mark = p.querySelector('mark');
            if (places.length) p.scrollTop = places[i];
            else if (mark) p.scrollTop += mark.getBoundingClientRect().top - p.getBoundingClientRect().top - p.clientHeight / 3;
        });
        refocus(focus && !key ? 'back' : key || (focus ? 'back' : ''));
        if (focus && !tab.body.contains(document.activeElement)) refocus('back');
        drawArrows();
        if (!passages || passages.id !== link.id) {
            fetch('/api/setup-links/passages?id=' + encodeURIComponent(link.id)).then(function(r) { return r.json(); }).then(function(answer) {
                if (!answer.ok) throw new Error(answer.error);
                if (view.link === answer.id) { passages = answer; drawLink(); }
            }).catch(function(error) { if (view.link === link.id) { problem = error.message || 'Could not open the scenes. Try again.'; view.link = ''; drawTab(); } });
        }
    }
    function drawTab() {
        if (!tab || !tab.root.isConnected) return;
        var kids = [errorLine()];
        if (!data) kids.push(problem ? button('Try again', refresh) : el('div', {className: 'analysis-skeleton', 'aria-hidden': 'true'}));
        else kids.push(finder());
        var active = document.activeElement, stop = active && tab.head.contains(active), label = stop && active.getAttribute('aria-label');
        tab.head.replaceChildren.apply(tab.head, kids.filter(Boolean));
        if (stop) { var again = (label && tab.head.querySelector('select[aria-label="' + label + '"]')) || tab.head.querySelector('button'); if (again) again.focus({preventScroll: true}); }
        if (!data) return;
        // A search redraws its progress often; the map only when links change.
        var now = JSON.stringify([data.links, view.link, undo && undo.id]);
        if (now === tab.drawn) return;
        tab.drawn = now;
        if (view.link) drawLink(); else drawMap();
    }

    // ── changes a chat proposes ──
    var cards = [];           // {host, patch, text}
    var undoCard = {};        // card text → the patch that takes it back
    var asked = {};           // card texts already checked against the server
    var asking = null;        // that check, while it is on its way
    var KINDS = [['add', 'Add'], ['change', 'Change'], ['remove', 'Remove'], ['restore', 'Put back']];
    function find(id) { return data.links.find(function(l) { return l.id === id; }); }
    function sameEnd(a, b) { return !a || ((!a.path || a.path === b.path) && (!a.quote || a.quote === b.quote)); }
    // Read from the links themselves, so a card is right after a reload too.
    function applied(kind, item) {
        if (kind === 'remove') return !find(item);
        if (kind === 'restore') return !!find(item);
        return data.links.some(function(l) {
            return (kind === 'add' || l.id === item.id) && (kind === 'add' || ['what', 'kind', 'reason'].every(function(k) { return item[k] == null || item[k] === (l[k] || ''); })) && sameEnd(item.setup, l.setup) && sameEnd(item.payoff, l.payoff);
        });
    }
    function cardRow(kind, name, item) {
        var id = typeof item === 'string' ? item : item.id, now = id ? find(id) || data.dismissed.find(function(l) { return l.id === id; }) : null;
        var link = kind === 'add' ? item : Object.assign({}, now || {}, kind === 'change' ? item : {});
        var ends = kind === 'add' || kind === 'change' ? ['setup', 'payoff'].filter(function(e) { return item[e]; }) : now ? ['setup', 'payoff'] : [];
        return el('div', {className: 'discuss-beatmap-patch-row'}, [
            el('span', {className: 'patch-beat-label', text: name}),
            el('b', {text: kind === 'change' && now && item.what && item.what !== now.what ? now.what + ' → ' + item.what
                : link.what || 'A link that is gone'})
        ].concat(link.reason ? [el('p', {className: 'links-why-open'}, why({kind: link.kind, reason: link.reason}, true))] : []).concat(ends.map(function(e) {
            var end = Object.assign({}, now && now[e], item[e]);
            return el('div', {className: 'links-card-end'}, [el('span', {className: 'setup-links-muted', text: names(link)[e] + ' · ' + place(end.path || '')}), el('blockquote', {text: end.quote || ''})]);
        })));
    }
    function paintCard(card, error, busy) {
        var items = [], done = true, had = card.host.contains(document.activeElement);
        KINDS.forEach(function(k) { (Array.isArray(card.patch[k[0]]) ? card.patch[k[0]] : []).forEach(function(item) { if (item) items.push([k[0], k[1], item]); }); });
        if (data) items.forEach(function(i) { done = done && applied(i[0], i[2]); });
        // Rows for removed links keep the words they had before Apply.
        if (data && (!done || !card.rows)) card.rows = items.map(function(i) { return cardRow(i[0], i[1], i[2]); });
        function send(patch, after) {
            paintCard(card, '', true);
            request('edit', {action: 'patch', patch: patch}).then(function(answer) { after(answer); draw(); }, function(e) { paintCard(card, e.message); });
        }
        var back = undoCard[card.text];
        card.host.className = 'discuss-beatmap-card links-card';
        card.host.replaceChildren.apply(card.host, [
            el('div', {className: 'discuss-beatmap-header'}, [el('span', {className: 'discuss-beatmap-title', text: 'Changes to links'}), el('span', {className: 'discuss-beatmap-badge', text: plural(items.length, 'change')})]),
            data ? el('div', {className: 'discuss-beatmap-body'}, card.rows) : error ? null : el('div', {className: 'analysis-skeleton', 'aria-hidden': 'true'}),
            data && items.length ? el('div', {className: 'discuss-beatmap-footer'}, [
                done ? el('span', {className: 'discuss-beatmap-status success', role: 'status', text: '✓ Applied'})
                    : el('button', {type: 'button', className: 'discuss-beatmap-btn', disabled: !!busy, text: busy ? 'Applying…' : 'Apply', onclick: function() {
                        send(card.patch, function(answer) { undoCard[card.text] = answer.undo; });
                    }}),
                done && back ? button('Undo', function() { send(back, function() { delete undoCard[card.text]; }); }, {disabled: !!busy}) : null,
                document.documentElement.classList.contains('pv-phone') ? null : button('Open Links', function() { view.link = ''; location.hash = '#/tab/links'; })
            ]) : null,
            error ? el('p', {className: 'setup-links-error', role: 'alert', text: error}) : null
        ].filter(Boolean));
        if (had && !busy) { var next = card.host.querySelector('.discuss-beatmap-footer button'); if (next) next.focus({preventScroll: true}); }
    }

    // ── beside a scene ──
    function openForm(path) {
        var picked = window.getSelection ? String(window.getSelection()).trim() : '';
        draft = {path: path, what: '', role: 'setup', here: picked, other: '', there: '', error: ''};
    }
    function form() {
        function field(name, label, tag, props, kids) {
            var input = el(tag, Object.assign({value: draft[name], 'aria-label': label, oninput: function() { draft[name] = input.value; }}, props || {}), kids);
            if (tag === 'select') { input.value = draft[name]; input.onchange = input.oninput; }
            return el('label', {}, [el('span', {text: label}), input]);
        }
        function close() { draft = null; drawScene(); var again = scene && scene.host.querySelector('.setup-links-add'); if (again) again.focus(); }
        function submit() {
            var here = {path: draft.path, quote: draft.here}, there = {path: draft.other, quote: draft.there};
            return request('edit', {action: 'add', what: draft.what, setup: draft.role === 'setup' ? here : there, payoff: draft.role === 'setup' ? there : here})
                .then(function() { draft = null; draw(); }, function(error) { if (draft) draft.error = error.message; drawScene(); });
        }
        var node = el('form', {className: 'setup-links-form', onsubmit: function(event) { event.preventDefault(); submit(); }}, [
            field('what', 'What returns', 'input', {type: 'text', maxlength: '160'}),
            field('role', 'This scene', 'select', {}, [el('option', {value: 'setup', text: 'sets it up'}), el('option', {value: 'payoff', text: 'pays it off'})]),
            field('here', 'Quote from this scene', 'textarea', {rows: '2'}),
            field('other', 'Other scene', 'select', {}, [el('option', {value: '', text: 'Choose a scene'})].concat(
                storyModel.scenes.filter(function(s) { return s.path !== draft.path; }).map(function(s) { return el('option', {value: s.path, text: place(s.path)}); }))),
            field('there', 'Quote from the other scene', 'textarea', {rows: '2'}),
            draft.error ? el('p', {className: 'setup-links-error', role: 'alert', text: draft.error}) : null,
            el('div', {className: 'setup-links-actions'}, [button('Add link', null, {type: 'submit', className: 'setup-links-btn is-primary'}), button('Cancel', close)])
        ]);
        node.addEventListener('keydown', function(event) {
            if (event.key === 'Escape') { event.preventDefault(); event.stopPropagation(); close(); }
            else if (event.key === 'Enter' && (event.metaKey || event.ctrlKey)) { event.preventDefault(); event.stopPropagation(); submit(); }
        });
        return node;
    }
    function drawScene() {
        if (!scene || !scene.host.isConnected) return;
        var path = scene.path, kids = [
            el('div', {className: 'bm-open-head'}, [el('span', {text: 'Elsewhere in the book'}),
                el('span', {className: 'bm-open-sub', text: 'What this scene picks up from other scenes, and where its own details return.'})]),
            errorLine()];
        if (!data) kids.push(problem ? button('Try again', refresh) : el('div', {className: 'analysis-skeleton', 'aria-hidden': 'true'}));
        else {
            var rows = list(path), running = data.job && data.job.active;
            kids.push.apply(kids, rows);
            if (running) kids.push(el('p', {className: 'setup-links-muted', role: 'status', text: 'Finding links across the book…'}));
            else if (data.pending.indexOf(path) >= 0) {
                kids.push(el('p', {className: 'setup-links-muted', text: rows.length ? 'This scene changed since the last search.' : 'This scene has not been searched yet.'}));
                kids.push(button('Find links', function() { view.link = ''; location.hash = '#/tab/links'; }));
            } else if (!rows.length) kids.push(el('p', {className: 'setup-links-muted', text: 'No links to other scenes.'}));
            kids.push(draft && draft.path === path ? form()
                : button('Add a link', function() { openForm(path); drawScene(); scene.host.querySelector('input').focus(); },
                    // Keep the words selected in the scene, so they fill the quote.
                    {className: 'setup-links-btn setup-links-add', onmousedown: function(event) { event.preventDefault(); }}));
        }
        scene.host.replaceChildren.apply(scene.host, kids.filter(Boolean));
    }
    function draw() {
        drawTab(); drawScene();
        cards = cards.filter(function(c) { return c.host.isConnected; });
        if (data) cards.forEach(function(c) { paintCard(c); });
    }

    return {
        render: function(root) {
            if (!tab || tab.root !== root || !tab.body.isConnected) {
                var head = el('div', {className: 'setup-links-panel'}), body = el('div', {className: 'links-body'});
                root.replaceChildren(head, body);
                root.addEventListener('keydown', function(event) {
                    if (event.key !== 'Escape' || !view.link || event.defaultPrevented) return;
                    event.preventDefault(); event.stopPropagation(); closeLink();
                });
                tab = {root: root, head: head, body: body, drawn: ''};
                if (sizes) sizes.disconnect();
                if (typeof ResizeObserver === 'function') { sizes = new ResizeObserver(drawArrows); sizes.observe(body); }
            }
            tab.drawn = '';
            drawTab();
            refresh();
        },
        renderCard: function(host, text) {
            var patch;
            try { patch = JSON.parse(text); } catch (e) { patch = null; }
            if (!patch || typeof patch !== 'object') { host.replaceChildren(el('pre', {text: text})); return; }
            var card = {host: host, patch: patch, text: text};
            cards.push(card);
            paintCard(card);
            // The chat redraws its messages often; ask the server once a card,
            // and once for all the cards that arrive while it answers.
            if (asking || (data && asked[text])) { asked[text] = true; return; }
            asked[text] = true;
            asking = request().then(function() { asking = null; draw(); }, function(e) {
                asking = null; asked = {};
                cards.forEach(function(c) { if (c.host.isConnected) paintCard(c, e.message); });
            });
        },
        renderScene: function(host, path) {
            var fresh = !scene || scene.path !== path || !data;
            if (scene && scene.path !== path) undo = null;
            scene = {host: host, path: path};
            drawScene();
            if (fresh) refresh();
        }
    };
})();
