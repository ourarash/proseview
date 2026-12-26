        // ── Around your book (Overview) ───────────────────────────────────
        // One card for each other view, each with one live fact. What the
        // page already holds (the story model, the TODOs) fills in at once;
        // what needs a request (Analysis, Plans, Links, Arcs) waits until the
        // cards scroll into view, and never blocks the Overview. Inspiration
        // is never asked from here: reading the issue can start a build.
        (function aroundYourBook() {
            const root = document.getElementById('aroundBook');
            if (!root || typeof storyModel === 'undefined') return;
            const card = tab => root.querySelector('.around-card[data-around="' + tab + '"]');
            const plural = (n, word, many) => n + ' ' + (n === 1 ? word : (many || word + 's'));

            function fill(tab, fact, more, extra, quiet) {
                const el = card(tab);
                if (!el) return;
                const factEl = el.querySelector('[data-around-fact]');
                factEl.textContent = fact;
                factEl.classList.toggle('is-quiet', !!quiet);
                el.querySelector('[data-around-more]').textContent = more || '';
                const old = el.querySelector('.around-strip, .around-spark');
                if (old) old.remove();
                if (extra) el.appendChild(extra);
            }

            const scenes = storyModel.scenes || [];
            const bands = storyModel.bands || [];
            const titleOf = path => {
                const s = scenes.find(x => x.path === path || path.endsWith('/' + x.path) || x.path.endsWith('/' + path));
                return s ? (s.title || s.path) : path.split('/').pop().replace(/\.md$/, '');
            };

            // Outline: the book's size, and its chapters as a strip sized by words.
            (function() {
                if (!scenes.length) { fill('outline', 'No scenes yet.', 'Add a chapter folder and a scene file.', null, true); return; }
                const strip = document.createElement('span');
                strip.className = 'around-strip';
                strip.setAttribute('aria-hidden', 'true');
                bands.forEach(function(b) {
                    const seg = document.createElement('span');
                    seg.style.flex = String(Math.max(1, b.words || 0));
                    // The chapter's colour on the Outline's Cards and Board.
                    if (typeof _cardChapterColor === 'function') seg.style.background = _cardChapterColor(b.chapter);
                    strip.appendChild(seg);
                });
                const words = (storyModel.total_words || 0).toLocaleString();
                fill('outline', plural(scenes.length, 'scene') + ' in ' + plural(bands.length, 'chapter'), words + ' words', strip);
            })();

            // Timeline: scenes still missing story time, counted as the
            // Timeline counts them: a storyline with no day field at all is
            // off the chart on purpose, not missing one.
            (function() {
                const field = storyModel.day_field || 'day';
                const dated = scenes.filter(s => s.day != null);
                if (!dated.length) {
                    fill('timeline', 'No scene has a ' + field + ' yet.', 'Add ' + field + ': <number> to a scene\u2019s frontmatter.', null, true);
                    return;
                }
                const threads = storyModel.threads || [];
                const bare = threads.filter(t => scenes.some(s => s.thread === t) && !scenes.some(s => s.thread === t && s.day != null));
                const missing = scenes.filter(s => s.day == null && !(s.thread && bare.includes(s.thread)));
                const days = dated.map(s => s.day);
                const span = field.charAt(0).toUpperCase() + field.slice(1) + ' ' + Math.min.apply(null, days) + '\u2013' + Math.max.apply(null, days);
                if (missing.length) {
                    fill('timeline', plural(missing.length, 'scene') + (missing.length === 1 ? ' has' : ' have') + ' no ' + field + ' yet',
                         'First: ' + (missing[0].title || missing[0].path));
                } else {
                    fill('timeline', plural(dated.length, 'scene') + ' placed in story time', span, null, false);
                }
            })();

            // Tasks: the TODOs left in scenes, and where the first one is.
            (function() {
                if (typeof meta === 'undefined' || !meta) return;
                const order = new Map(scenes.map((s, i) => [s.path, i]));
                const withTodos = Object.keys(meta).filter(p => (meta[p].todos || []).length);
                const count = withTodos.reduce((n, p) => n + meta[p].todos.length, 0);
                if (!count) { fill('tasks', 'No TODOs.', 'Add one in a scene with <!-- TODO: \u2026 -->.', null, true); return; }
                withTodos.sort((a, b) => (order.has(a) ? order.get(a) : 1e9) - (order.has(b) ? order.get(b) : 1e9) || a.localeCompare(b));
                fill('tasks', plural(count, 'TODO') + ' in your scenes', 'First in ' + titleOf(withTodos[0]));
            })();

            fill('reading-room', 'Today\u2019s issue', 'Ready when you open it.', null, true);

            function getJson(url) {
                return fetch(url, { headers: typeof pvHeaders === 'function' ? pvHeaders() : {}, cache: 'no-store' })
                    .then(r => r.ok ? r.json() : null).catch(() => null);
            }

            function loadRest() {
                if (card('analysis')) {
                    getJson('/analysis.json?part=core').then(function(data) {
                        const found = data && Array.isArray(data.findings) ? data.findings : null;
                        if (!found) { fill('analysis', 'Patterns in your prose', 'Open to see what stands out.', null, true); return; }
                        if (!found.length) { fill('analysis', 'Nothing stands out right now.', null, null, true); return; }
                        fill('analysis', found[0].short || found[0].text, found.length > 1 ? 'and ' + plural(found.length - 1, 'more finding') : '');
                    });
                }
                if (card('plans')) {
                    getJson('/api/plans').then(function(data) {
                        const plans = data && Array.isArray(data.plans) ? data.plans : null;
                        if (!plans) { fill('plans', 'Changes you mean to make', null, null, true); return; }
                        const open = plans.filter(p => p.status === 'open');
                        if (!open.length) { fill('plans', 'No open plans.', 'Start one when something needs changing.', null, true); return; }
                        const urgent = open.filter(p => p.priority === 'P0' || p.priority === 'P1').length;
                        fill('plans', plural(open.length, 'open plan'), urgent ? urgent + ' ' + (urgent === 1 ? 'is' : 'are') + ' P0 or P1' : 'None is urgent');
                    });
                }
                if (card('links')) {
                    getJson('/api/setup-links').then(function(data) {
                        const items = data && Array.isArray(data.links) ? data.links : null;
                        if (!items || !items.length) { fill('links', 'Setups and payoffs across your scenes', 'Open to find them with your agent.', null, true); return; }
                        fill('links', plural(items.length, 'setup and payoff', 'setups and payoffs'), 'Found across your scenes');
                    });
                }
                if (card('arcs')) {
                    getJson('/api/arcs').then(function(data) {
                        const arcs = data && Array.isArray(data.arcs) ? data.arcs : null;
                        if (!arcs || !arcs.length) { fill('arcs', 'No arcs yet.', 'Follow a character or storyline.', null, true); return; }
                        const first = arcs[0];
                        const name = [first.name, first.label].filter(Boolean).join(' \u00b7 ');
                        const values = (first.scenes || []).map(s => s.value).filter(v => typeof v === 'number');
                        let spark = null;
                        if (values.length > 1) {
                            const lo = Math.min.apply(null, values), hi = Math.max.apply(null, values);
                            const pts = values.map((v, i) => (i / (values.length - 1) * 100).toFixed(1) + ',' + (hi === lo ? 11 : (20 - (v - lo) / (hi - lo) * 18)).toFixed(1));
                            spark = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
                            spark.setAttribute('class', 'around-spark');
                            spark.setAttribute('viewBox', '0 0 100 22');
                            spark.setAttribute('preserveAspectRatio', 'none');
                            spark.setAttribute('aria-hidden', 'true');
                            const line = document.createElementNS('http://www.w3.org/2000/svg', 'polyline');
                            line.setAttribute('points', pts.join(' '));
                            line.setAttribute('fill', 'none');
                            line.setAttribute('stroke', 'currentColor');
                            line.setAttribute('stroke-width', '1.5');
                            line.setAttribute('vector-effect', 'non-scaling-stroke');
                            spark.appendChild(line);
                        }
                        fill('arcs', plural(arcs.length, 'arc'), name ? 'First: ' + name : '', spark);
                    });
                }
            }

            if (window.PROSEVIEW_STATIC || !('IntersectionObserver' in window)) {
                if (!window.PROSEVIEW_STATIC) loadRest();
                ['analysis', 'plans', 'links', 'arcs'].forEach(function(tab) {
                    const el = card(tab);
                    if (el && el.querySelector('.around-card-sk')) fill(tab, el.querySelector('.around-card-head').textContent.trim(), 'Open to see more.', null, true);
                });
                return;
            }
            // Asked for only while the Overview is what the writer is
            // looking at, after a pause, so these requests never queue in
            // front of a scene the writer just opened.
            let started = false;
            const onOverview = () => !document.documentElement.dataset.view
                && (typeof currentTab === 'undefined' || currentTab === 'overview');
            function start() {
                if (started || !onOverview()) return;
                started = true;
                seen.disconnect();
                window.removeEventListener('hashchange', later);
                loadRest();
            }
            function later() { setTimeout(start, 1200); }
            const seen = new IntersectionObserver(function(entries) {
                if (entries.some(e => e.isIntersecting)) later();
            });
            seen.observe(root);
            window.addEventListener('hashchange', later);
        })();
