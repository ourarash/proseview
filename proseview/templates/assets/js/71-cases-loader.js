        // ── Cases: loaded on first use ────────────────────────────────────
        // The case dashboard lives in assets/lazy/ so it adds nothing to the
        // page until someone opens Cases or keeps a reply in a case.
        var _casesLoad = null;
        function ensureCasesScript() {
            if (!_casesLoad) {
                // Wait for the styles too, so the dashboard never draws unstyled.
                _casesLoad = Promise.all([
                    new Promise(function(resolve, reject) {
                        var css = document.createElement('link');
                        css.rel = 'stylesheet';
                        css.href = '/assets/lazy/cases.css';
                        css.onload = resolve;
                        css.onerror = reject;
                        document.head.appendChild(css);
                    }),
                    new Promise(function(resolve, reject) {
                        var script = document.createElement('script');
                        script.src = '/assets/lazy/cases.js';
                        script.onload = resolve;
                        script.onerror = reject;
                        document.head.appendChild(script);
                    })
                ]).catch(function(error) { _casesLoad = null; throw error; });
            }
            return _casesLoad;
        }

        function loadCasesUI() {
            var root = document.getElementById('casesRoot');
            if (!root) return;
            if (!window.proseviewCases) root.innerHTML = '<div class="analysis-skeleton" aria-hidden="true"></div><span class="sr-only">Loading cases</span>';
            ensureCasesScript().then(function() { window.proseviewCases.render(root); }, function() {
                root.innerHTML = '<div class="notes-empty">Cases could not load. Reload the page to try again.</div>';
            });
        }

        // One case is a page of its own at #/case/CS-1001, so it has a link,
        // Back returns to where you came from, and a refresh stays on it.
        function showCasePage(number) {
            var panel = document.getElementById('tab-case');
            var root = document.getElementById('casePageRoot');
            if (!panel || !root) return;
            if (typeof saveActiveScrollPosition === 'function') saveActiveScrollPosition();
            document.querySelectorAll('.tab-panel').forEach(function(p) { p.classList.toggle('active', p === panel); });
            document.querySelectorAll('.app-toolbar button[data-tab]').forEach(function(b) {
                var on = b.dataset.tab === 'cases';
                b.classList.toggle('active', on);
                if (on) b.setAttribute('aria-current', 'page'); else b.removeAttribute('aria-current');
            });
            currentTab = 'case';
            // A case page is for the case alone: the section tabs step aside,
            // and ← Cases or Back returns to the dashboard.
            document.documentElement.dataset.casePage = '';
            // #/case/CS-1001/comment-3 opens the case at that comment.
            var parts = String(number).split('/');
            number = parts[0].toUpperCase();
            var comment = /^comment-(\d+)$/.exec(parts[1] || '');
            routeToHash('/case/' + encodeURIComponent(number) + (comment ? '/' + comment[0] : ''), true);
            if (!window.proseviewCases) root.innerHTML = '<div class="analysis-skeleton" aria-hidden="true"></div><span class="sr-only">Loading case</span>';
            ensureCasesScript().then(function() {
                return window.proseviewCases.page(root, number);
            }).then(function() {
                if (comment) window.proseviewCases.showComment(Number(comment[1]));
            }, function() {
                root.innerHTML = '<div class="notes-empty">Cases could not load. Reload the page to try again.</div>';
            });
            var scroller = typeof pageScrollContainer === 'function' ? pageScrollContainer() : window;
            if (scroller === window) window.scrollTo(0, 0); else if (scroller) scroller.scrollTop = 0;
        }

        // A folder of scenes in the file tree, as a case scope ("ch01/"): the
        // part of its scenes' paths it holds. '' when it holds no scenes
        // directly (the manuscript folder itself, or a non-manuscript folder).
        function sidebarChapterFolder(node) {
            var folder = '';
            (node.children || []).some(function(child) {
                if (!child.is_scene || !child.scene_path || child.scene_path.indexOf('/') === -1) return false;
                folder = child.scene_path.slice(0, child.scene_path.lastIndexOf('/') + 1);
                return true;
            });
            return folder;
        }

        // "New case for this scene", from the file tree's menu or Scene tools:
        // the New case page in Cases, with the scene already linked. Going
        // there through the URL keeps the unsaved-edit guard on the scene.
        function newCaseForScene(scenePath) {
            if (!scenePath) return;
            ensureCasesScript().then(function() {
                window.proseviewCases.prepareNew({scenes: [scenePath]});
                if (location.hash === '#/tab/cases') showTab('cases');
                else location.hash = '#/tab/cases';
            }, function() {
                sidebarShowToast('Cases could not load. Reload the page to try again.', true);
            });
        }

        // Chat scope on a case page: the Case | Global switch above the chat,
        // the history list it filters, and a Case chat button. The work is in
        // lazy/cases.js; these stay callable before it loads.
        function discussCaseScopeSync() {
            if (window.proseviewCases && window.proseviewCases.chatSync) window.proseviewCases.chatSync();
        }
        function discussHistoryScopeFilter() {
            return window.proseviewCases && window.proseviewCases.historyFilter ? window.proseviewCases.historyFilter() : null;
        }
        // History lists a conversation moved into a case under the case only.
        function discussHistoryScopeReady() {
            if (window.PROSEVIEW_STATIC) return Promise.resolve();
            return ensureCasesScript().then(function() { return window.proseviewCases.historyReady(); }).catch(function() {});
        }
        function moveChatToCase(opener, conversation) {
            ensureCasesScript().then(function() { window.proseviewCases.moveChat(opener, conversation); }, function() {});
        }
        // A case file changed on disk (an agent edited it): refresh what shows it.
        function casesFilesChanged(paths) {
            if (window.proseviewCases && window.proseviewCases.filesChanged) window.proseviewCases.filesChanged(paths);
            if (_sceneCases && (paths || []).some(function(p) { return /^cases\//.test(p); })) { _sceneCases.list = null; sceneCasesSync(); }
        }

        // Cases that reach the open scene: linked to it, to its chapter, or to
        // the whole book. A toolbar icon shows only when there are some, and
        // opens a small searchable list. Reads the case list, not cases.js.
        var _sceneCases = {list: null, loading: null, query: ''};
        function sceneCasesLoad() {
            if (_sceneCases.list) return Promise.resolve(_sceneCases.list);
            if (_sceneCases.loading) return _sceneCases.loading;
            _sceneCases.loading = fetch('/api/cases').then(function(r) { return r.ok ? r.json() : {cases: []}; }).then(function(data) {
                _sceneCases.list = data.cases || [];
                _sceneCases.loading = null;
                return _sceneCases.list;
            }, function() { _sceneCases.loading = null; return []; });
            return _sceneCases.loading;
        }
        function sceneCaseReach(c, scene) {
            var scopes = c.scenes || [];
            if (scopes.indexOf(scene) !== -1) return 'This scene';
            var folder = scopes.filter(function(s) { return /\/$/.test(s) && scene.indexOf(s) === 0; })[0];
            if (folder) {
                var named = typeof meta !== 'undefined' && meta[scene] && meta[scene].chapter;
                return named ? String(named) : folder.replace(/\/$/, '');
            }
            if (scopes.indexOf('*') !== -1) return 'Whole book';
            return '';
        }
        function sceneCasesFor(scene) {
            var rank = {P0: 0, P1: 1, P2: 2};
            return (_sceneCases.list || []).map(function(c) { return {c: c, via: sceneCaseReach(c, scene)}; })
                .filter(function(x) { return x.via; })
                .sort(function(a, b) {
                    return ((a.c.status === 'open' ? 0 : 1) - (b.c.status === 'open' ? 0 : 1)) ||
                        ((a.c.priority in rank ? rank[a.c.priority] : 1) - (b.c.priority in rank ? rank[b.c.priority] : 1)) ||
                        String(b.c.updated).localeCompare(String(a.c.updated));
                });
        }
        function sceneCasesSync() {
            // A scene opened from the URL can arrive before this file has run.
            if (!_sceneCases) { setTimeout(sceneCasesSync); return; }
            var wrap = document.getElementById('sceneCasesWrap');
            if (!wrap || window.PROSEVIEW_STATIC || typeof paths === 'undefined' || typeof curIdx === 'undefined') return;
            var scene = paths[curIdx];
            if (!scene) { wrap.hidden = true; return; }
            sceneCasesLoad().then(function() {
                if (paths[curIdx] !== scene) return;
                var found = sceneCasesFor(scene);
                var open = found.filter(function(x) { return x.c.status === 'open'; }).length;
                wrap.hidden = !found.length;
                var btn = document.getElementById('sceneCasesBtn');
                var label = (found.length === 1 ? '1 case' : found.length + ' cases') + ' for this scene' + (open && open !== found.length ? ' (' + open + ' open)' : '');
                if (btn) { btn.setAttribute('aria-label', label); btn.title = label; }
                var menu = document.getElementById('sceneCasesMenu');
                if (menu && !menu.hidden) renderSceneCasesMenu(true);
                if (!found.length && menu && !menu.hidden) closeSceneToolbarMenus();
            });
        }
        function renderSceneCasesMenu(keepFocus) {
            var menu = document.getElementById('sceneCasesMenu');
            if (!menu) return;
            var scene = paths[curIdx];
            var found = sceneCasesFor(scene);
            var hadFocus = keepFocus && menu.contains(document.activeElement) && document.activeElement.tagName === 'INPUT';
            menu.replaceChildren();
            var search = document.createElement('input');
            search.type = 'search';
            search.className = 'scene-cases-search';
            search.placeholder = 'Find a case';
            search.setAttribute('aria-label', 'Find a case');
            search.value = _sceneCases.query;
            var list = document.createElement('div');
            list.className = 'scene-cases-list';
            list.setAttribute('role', 'list');
            function fill() {
                var q = search.value.trim().toLowerCase();
                _sceneCases.query = search.value;
                list.replaceChildren();
                var shown = found.filter(function(x) {
                    return !q || (x.c.number + ' ' + x.c.title + ' ' + x.via).toLowerCase().indexOf(q) !== -1;
                });
                var closedHeading = false;
                shown.forEach(function(x) {
                    var c = x.c;
                    if (c.status !== 'open' && !closedHeading) {
                        closedHeading = true;
                        var h = document.createElement('div');
                        h.className = 'scene-cases-heading';
                        h.textContent = 'Closed';
                        list.appendChild(h);
                    }
                    var row = document.createElement('a');
                    row.className = 'scene-cases-item' + (c.status === 'open' ? '' : ' is-closed');
                    row.href = '#/case/' + encodeURIComponent(c.number);
                    row.setAttribute('role', 'listitem');
                    row.onclick = function(event) {
                        if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey || event.button) return;
                        event.preventDefault();
                        closeSceneToolbarMenus();
                        location.hash = '#/case/' + encodeURIComponent(c.number);
                    };
                    var num = document.createElement('span'); num.className = 'scene-cases-number'; num.textContent = c.number;
                    var title = document.createElement('span'); title.className = 'scene-cases-title'; title.textContent = c.title;
                    var info = document.createElement('span'); info.className = 'scene-cases-meta';
                    info.textContent = c.priority + ' · ' + x.via;
                    row.append(num, title, info);
                    list.appendChild(row);
                });
                if (!shown.length) {
                    var none = document.createElement('div');
                    none.className = 'scene-cases-empty';
                    none.textContent = 'No cases match';
                    list.appendChild(none);
                }
            }
            search.addEventListener('input', fill);
            // The same named handler is added at most once by the browser, so
            // redrawing the menu does not stack keydown listeners.
            menu.addEventListener('keydown', sceneCasesKeys);
            var add = document.createElement('button');
            add.type = 'button';
            add.className = 'scene-toolbar-menu-action scene-cases-new';
            add.innerHTML = '<span aria-hidden="true">+</span> New case for this scene';
            add.onclick = function() { closeSceneToolbarMenus(); newCaseForScene(scene); };
            menu.append(search, list, add);
            fill();
            if (hadFocus || !keepFocus) search.focus();
        }
        function sceneCasesKeys(event) {
            var menu = document.getElementById('sceneCasesMenu');
            var items = Array.prototype.slice.call(menu.querySelectorAll('.scene-cases-item'));
            if (event.key === 'Enter' && event.target.classList.contains('scene-cases-search')) {
                event.preventDefault();
                if (items[0]) items[0].click();
            } else if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
                event.preventDefault();
                var at = items.indexOf(document.activeElement);
                var next = event.key === 'ArrowDown' ? Math.min(at + 1, items.length - 1) : at - 1;
                if (next < 0) menu.querySelector('.scene-cases-search').focus(); else if (items[next]) items[next].focus();
            }
        }
        function toggleSceneCasesMenu(opener) {
            var menu = document.getElementById('sceneCasesMenu');
            if (!menu) return;
            var opening = menu.hidden;
            if (opening) _sceneCases.query = '';
            toggleSceneToolbarMenu('sceneCasesMenu', opener);
            if (opening && !menu.hidden) renderSceneCasesMenu(false);
        }
        function setDiscussCaseScope(scope) {
            if (window.proseviewCases && window.proseviewCases.setChatScope) window.proseviewCases.setChatScope(scope);
        }
        new MutationObserver(discussCaseScopeSync).observe(document.documentElement, {attributes: true, attributeFilter: ['data-case-page']});

        // A pinned case sits in the dock's side column beside a scene, as a
        // pinned beat map does (69-btw.js renderBtwSplit places it).
        var CASE_PIN_KEY = 'proseview_case_pinned';
        function pinnedCaseNumber() {
            try { return localStorage.getItem(CASE_PIN_KEY) || ''; } catch (e) { return ''; }
        }
        function casePinVisible(panel) {
            if (!pinnedCaseNumber() || window.PROSEVIEW_STATIC || !panel || panel.hidden) return false;
            if (document.documentElement.classList.contains('pv-phone')) return false;
            if (typeof beatMapPinFits === 'function' && !beatMapPinFits()) return false;
            // Beside a scene or file, and on a case's own page, where it is pinned.
            var root = document.documentElement;
            if (root.hasAttribute('data-case-page') && !root.dataset.view) return true;
            return typeof _sceneScopedViewIsOpen !== 'function' || _sceneScopedViewIsOpen();
        }
        function renderCasePin() {
            var host = document.getElementById('casePinHost');
            if (!host) return;
            ensureCasesScript().then(function() { window.proseviewCases.pin(host, pinnedCaseNumber()); }, function() {});
        }
        function setCasePinned(number) {
            try {
                if (number) localStorage.setItem(CASE_PIN_KEY, number);
                else localStorage.removeItem(CASE_PIN_KEY);
            } catch (e) {}
            // Pinning shows it at once, beside the chat (opened if it was closed).
            var panel = document.getElementById('discussPanel');
            if (number && panel && panel.hidden && typeof showDiscussAgentTab === 'function') {
                showDiscussAgentTab(typeof _discussAgent === 'string' ? _discussAgent : 'codex');
            }
            if (typeof renderBtwSplit === 'function') renderBtwSplit();
            discussCaseScopeSync();
            if (number && typeof sidebarShowToast === 'function' && typeof beatMapPinFits === 'function' && !beatMapPinFits()) {
                sidebarShowToast('Pinned ' + number + '. It shows beside the chat when the window is wider.');
            }
        }
        new MutationObserver(function() {
            if (pinnedCaseNumber() && typeof renderBtwSplit === 'function') renderBtwSplit();
        }).observe(document.documentElement, {attributes: true, attributeFilter: ['data-view', 'data-case-page']});

        // Back to the case dashboard.
        function showCasesDashboard() {
            showTab('cases');
        }

        // "Copy to case" on an agent reply: pick an open case, or start one.
        function keepReplyInCase(opener, reply) {
            ensureCasesScript().then(function() { window.proseviewCases.keep(opener, reply); }, function() {
                sidebarShowToast('Cases could not load. Reload the page to try again.', true);
            });
        }
