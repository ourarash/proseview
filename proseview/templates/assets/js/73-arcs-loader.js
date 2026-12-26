        // ── Arcs: loaded on first use ─────────────────────────────────────
        // A relationship or a character over the scenes they share, with the
        // turns the writer marks and what leads up to them (assets/lazy/arcs.js).
        var _arcsLoad = null;
        function ensureArcs() {
            if (!_arcsLoad) {
                const load = (tag, props) => new Promise(function(resolve, reject) {
                    document.head.appendChild(Object.assign(document.createElement(tag), props, { onload: resolve, onerror: reject }));
                });
                // Arcs reuse the Links layout, so its styles come too.
                const links = document.querySelector('link[href="/assets/lazy/setup-links.css"]') ? Promise.resolve()
                    : load('link', { rel: 'stylesheet', href: '/assets/lazy/setup-links.css' });
                _arcsLoad = Promise.all([
                    links,
                    load('link', { rel: 'stylesheet', href: '/assets/lazy/arcs.css' }),
                    load('script', { src: '/assets/lazy/arcs.js' }),
                ]).then(() => window.proseviewArcs);
                _arcsLoad.catch(function() { _arcsLoad = null; });
            }
            return _arcsLoad;
        }

        function loadArcsTab() {
            const root = document.getElementById('arcsRoot');
            if (!root) return;
            if (!window.proseviewArcs) root.innerHTML = '<div class="analysis-skeleton" aria-hidden="true"></div><span class="sr-only">Loading arcs</span>';
            ensureArcs().then(function(arcs) { arcs.render(root); }, function() {
                root.innerHTML = '<div class="notes-empty">Arcs could not load. Reload the page to try again.</div>';
            });
        }

        // An arc copied into a plan (a ```proseview:arc block), drawn as the
        // Arcs chart. Plans without one never load the Arcs code.
        function mountArcChart(text, parent) {
            const host = document.createElement('div');
            host.className = 'arcs-plan-host';
            host.innerHTML = '<div class="analysis-skeleton" aria-hidden="true"></div><span class="sr-only">Loading the arc</span>';
            parent.appendChild(host);
            ensureArcs().then(function(arcs) { arcs.embed(host, text); }, function() {
                host.textContent = 'This arc could not load. Reload the page to try again.';
            });
        }

        // A what if, or changes to an arc, that a chat proposes, as a card.
        function mountArcsCard(text, parent, kind) {
            const host = document.createElement('div');
            parent.appendChild(host);
            if (window.proseviewArcs) { window.proseviewArcs.renderCard(host, text, kind); return; }
            ensureArcs().then(function(arcs) { arcs.renderCard(host, text, kind); }, function() { host.textContent = 'This arc card could not load. Reload the page to try again.'; });
        }
