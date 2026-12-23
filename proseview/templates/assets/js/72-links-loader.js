        // ── Links: loaded on first use ────────────────────────────────────
        // Setups and payoffs over the whole book: the Links tab, and
        // "Elsewhere in the book" beside a scene (assets/lazy/setup-links.js).
        var _setupLinksLoad = null;
        function ensureSetupLinks() {
            if (!_setupLinksLoad) {
                const load = (tag, props) => new Promise(function(resolve, reject) {
                    document.head.appendChild(Object.assign(document.createElement(tag), props, { onload: resolve, onerror: reject }));
                });
                _setupLinksLoad = Promise.all([
                    load('link', { rel: 'stylesheet', href: '/assets/lazy/setup-links.css' }),
                    load('script', { src: '/assets/lazy/setup-links.js' }),
                ]).then(() => window.proseviewSetupLinks);
                _setupLinksLoad.catch(function() { _setupLinksLoad = null; });
            }
            return _setupLinksLoad;
        }

        function loadLinksTab() {
            const root = document.getElementById('linksRoot');
            if (!root) return;
            if (!window.proseviewSetupLinks) root.innerHTML = '<div class="analysis-skeleton" aria-hidden="true"></div><span class="sr-only">Loading links</span>';
            ensureSetupLinks().then(function(links) { links.render(root); }, function() {
                root.innerHTML = '<div class="notes-empty">Links could not load. Reload the page to try again.</div>';
            });
        }

        function mountSceneSetupLinks(pane, path) {
            const host = pane.querySelector('.setup-links-scene');
            if (!host || window.PROSEVIEW_STATIC) return;
            if (window.proseviewSetupLinks) { window.proseviewSetupLinks.renderScene(host, path); return; }
            ensureSetupLinks().then(function(links) { if (host.isConnected) links.renderScene(host, path); }, function() {});
        }

        // Changes to links that a chat proposes, as a card with Apply.
        function mountLinksCard(text, parent) {
            const host = document.createElement('div');
            parent.appendChild(host);
            if (window.proseviewSetupLinks) { window.proseviewSetupLinks.renderCard(host, text); return; }
            ensureSetupLinks().then(function(links) { links.renderCard(host, text); }, function() { host.textContent = 'These link changes could not load. Reload the page to try again.'; });
        }
