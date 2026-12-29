        // Main views, scene links and changed files open in a new tab on Cmd/Ctrl-click or a
        // middle-click: a new app tab when Proseview is installed in Chrome's
        // tabbed mode, a browser tab otherwise. Each view has its own
        // #/tab/, #/scene/, #/file/ or #/diff/ URL (applyHashRoute in 70-dashboard.js).
        (function() {
            var VIEW_SELECTOR = [
                '.app-toolbar button[data-tab]',
                '.activity-btn[data-tab]',
                '.file-link[data-path]',
                '.scene-table-link[data-scene-path]',
                '.wc-scene[data-scene-path]',
                '.git-sc-row-main',
            ].join(', ');
            // Rows with Proseview's own right-click menu.
            var OWN_MENU = '.file-link, .git-sc-row-main';
            var IS_MAC = /Mac/.test(navigator.platform || '');

            function viewTarget(target) {
                return target && target.closest ? target.closest(VIEW_SELECTOR) : null;
            }

            function viewUrl(el) {
                var route;
                if (el.matches('.git-sc-row-main')) {
                    return _scDiffUrl(el.closest('.git-sc-row').dataset);
                } else if (el.dataset.tab) {
                    route = '#/tab/' + el.dataset.tab;
                } else if (el.dataset.scenePath) {
                    route = '#/scene/' + encodeURIComponent(el.dataset.scenePath).replace(/%2F/gi, '/');
                } else {
                    route = '#/file/' + encodeURIComponent(el.dataset.path).replace(/%2F/gi, '/');
                }
                return location.origin + location.pathname + location.search + route;
            }

            function openInNewTab(e) {
                if (!(e.metaKey || e.ctrlKey || e.button === 1)) return;
                var el = viewTarget(e.target);
                if (!el) return;
                e.preventDefault();
                e.stopImmediatePropagation();
                // auxclick fires for the right button too; only the middle one opens.
                if (e.type === 'auxclick' && e.button !== 1) return;
                window.open(viewUrl(el), '_blank', 'noopener');
            }
            document.addEventListener('click', openInNewTab, true);
            document.addEventListener('auxclick', openInNewTab, true);

            // The views are buttons, and Chrome offers "Open link in new tab"
            // only on real links. On a right-click an invisible link is laid
            // over the item, so Chrome's own menu targets it. The sidebar has
            // its own menu (with "Open in new tab"), so its rows get the link
            // only on Option/Alt-right-click, which shows Chrome's menu there.
            function removeOverlay() {
                var old = document.querySelector('.view-link-overlay');
                if (old) old.remove();
            }
            document.addEventListener('pointerdown', function(e) {
                var secondary = e.button === 2 || (e.button === 0 && e.ctrlKey && IS_MAC);
                var over = e.target.closest && e.target.closest('.view-link-overlay');
                // A plain right-click on a file's lingering link gets
                // Proseview's menu again: the link goes, the row is hit.
                if (over && !(over.dataset.file && secondary && !e.altKey)) return;
                removeOverlay();
                if (!secondary) return;
                var el = over ? null : viewTarget(e.target);
                if (!el || (el.matches(OWN_MENU) && !e.altKey)) return;
                var r = el.getBoundingClientRect();
                var link = document.createElement('a');
                link.className = 'view-link-overlay';
                link.href = viewUrl(el);
                link.tabIndex = -1;
                if (el.matches(OWN_MENU)) link.dataset.file = '1';
                link.setAttribute('aria-hidden', 'true');
                link.textContent = (el.textContent || '').trim().slice(0, 80);
                link.style.left = r.left + 'px';
                link.style.top = r.top + 'px';
                link.style.width = r.width + 'px';
                link.style.height = r.height + 'px';
                // A plain click on the overlay does what clicking the item does.
                link.addEventListener('click', function(ev) {
                    if (ev.metaKey || ev.ctrlKey) return;
                    ev.preventDefault();
                    removeOverlay();
                    el.click();
                });
                link.addEventListener('pointerleave', function() { setTimeout(removeOverlay, 300); });
                document.body.appendChild(link);
            }, true);
            window.addEventListener('scroll', removeOverlay, true);
        })();

        // Each tab is titled after what it shows, most telling part first, so
        // the app's tabs and windows can be told apart: "The King · Chapter 0
        // — Proseview". A published snapshot keeps its own name at the end.
        var _viewTitleApp = '';
        function viewTitleApp() {
            if (!_viewTitleApp) {
                var saved = window.PROSEVIEW_PRIVACY_SAVED || (_privacyShown && _privacySaved);
                var first = (saved && saved.title) || document.title;
                _viewTitleApp = window.PROSEVIEW_STATIC ? first : 'Proseview';
            }
            return _viewTitleApp;
        }

        function viewTitleScene(path) {
            var m = (typeof meta === 'object' && meta && meta[path]) || {};
            var name = m.title || path.split('/').pop().replace(/\.md$/i, '').replace(/[-_]+/g, ' ');
            var chapter = m.chapter === undefined || m.chapter === null ? '' : String(m.chapter).trim();
            if (!chapter) return name;
            // A bare number reads "Chapter 3"; a folder name or a titled
            // chapter ("ch01", "I. Down the Rabbit-Hole") reads as it is.
            return name + ' · ' + (/^(\d+|[IVXLCDM]+)$/i.test(chapter) ? 'Chapter ' + chapter : chapter);
        }

        // A scene the book has: an unknown one is not shown, Overview is.
        function viewTitleKnownScene(path) {
            if (typeof contents !== 'object' || !contents) return true;
            return Object.prototype.hasOwnProperty.call(contents, path);
        }

        function proseviewViewTitle() {
            var raw = (location.hash || '').replace(/^#\/?/, '');
            var slash = raw.indexOf('/');
            var kind = slash < 0 ? raw : raw.slice(0, slash);
            var arg = slash < 0 ? '' : raw.slice(slash + 1);
            try { arg = decodeURIComponent(arg); } catch (err) { /* keep raw */ }
            var head = '';
            if (kind === 'scene' && arg && viewTitleKnownScene(arg)) {
                head = viewTitleScene(arg);
            } else if (kind === 'book') {
                head = arg ? viewTitleScene(arg) + ' · Book' : 'Book';
            } else if (kind === 'plan' && arg) {
                head = arg.split('/')[0].toUpperCase() + ' · Plans';
            } else if (kind === 'diff' && arg) {
                head = 'Changes in ' + arg.split('/').pop();
            } else if (kind === 'file' && arg) {
                var parts = arg.split('/');
                var file = parts.pop();
                head = parts.length ? file + ' · ' + parts.join('/') : file;
            } else {
                var tab = kind === 'tab' && arg ? arg : 'overview';
                var btn = document.querySelector('.app-toolbar button[data-tab="' + tab + '"]');
                head = btn ? btn.textContent.trim() : tab.charAt(0).toUpperCase() + tab.slice(1).replace(/-/g, ' ');
            }
            return head ? head + ' — ' + viewTitleApp() : viewTitleApp();
        }

        function syncViewTitle() {
            var prefix = typeof discussTitlePrefix === 'function' ? discussTitlePrefix() : '';
            privacySetTitle(prefix + proseviewViewTitle());
        }

        // Every view change goes through the URL's hash, by pushState,
        // replaceState or Back, so the title follows from there.
        (function() {
            ['pushState', 'replaceState'].forEach(function(name) {
                var original = history[name];
                history[name] = function() {
                    var result = original.apply(this, arguments);
                    syncViewTitle();
                    return result;
                };
            });
            window.addEventListener('popstate', syncViewTitle);
            window.addEventListener('hashchange', syncViewTitle);
            syncViewTitle();
        })();
