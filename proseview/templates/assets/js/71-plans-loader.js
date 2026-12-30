        // ── Plans: loaded on first use ────────────────────────────────────
        // The plan dashboard lives in assets/lazy/ so it adds nothing to the
        // page until someone opens Plans or keeps a reply in a plan.
        // Initial hash routing can start the load before this block runs.
        var _plansLoad;
        function ensurePlansScript() {
            if (!_plansLoad) {
                // Wait for the styles too, so the dashboard never draws unstyled.
                _plansLoad = Promise.all([
                    new Promise(function(resolve, reject) {
                        var css = document.createElement('link');
                        css.rel = 'stylesheet';
                        css.href = '/assets/lazy/plans.css';
                        css.onload = resolve;
                        css.onerror = reject;
                        document.head.appendChild(css);
                    }),
                    new Promise(function(resolve, reject) {
                        var script = document.createElement('script');
                        script.src = '/assets/lazy/plans.js';
                        script.onload = resolve;
                        script.onerror = reject;
                        document.head.appendChild(script);
                    })
                ]).catch(function(error) { _plansLoad = null; throw error; });
            }
            return _plansLoad;
        }

        function loadPlansUI() {
            var root = document.getElementById('plansRoot');
            if (!root) return;
            if (!window.proseviewPlans) root.innerHTML = '<div class="analysis-skeleton" aria-hidden="true"></div><span class="sr-only">Loading plans</span>';
            ensurePlansScript().then(function() { window.proseviewPlans.render(root); }, function() {
                root.innerHTML = '<div class="notes-empty">Plans could not load. Reload the page to try again.</div>';
            });
        }

        // One plan is a page of its own at #/plan/PL-1001, so it has a link,
        // Back returns to where you came from, and a refresh stays on it.
        function showPlanPage(number) {
            var panel = document.getElementById('tab-plan');
            var root = document.getElementById('planPageRoot');
            if (!panel || !root) return;
            if (typeof saveActiveScrollPosition === 'function') saveActiveScrollPosition();
            document.querySelectorAll('.tab-panel').forEach(function(p) { p.classList.toggle('active', p === panel); });
            document.querySelectorAll('.app-toolbar button[data-tab]').forEach(function(b) {
                var on = b.dataset.tab === 'plans';
                b.classList.toggle('active', on);
                if (on) b.setAttribute('aria-current', 'page'); else b.removeAttribute('aria-current');
            });
            currentTab = 'plan';
            // A plan page is for the plan alone: the section tabs step aside,
            // and ← Plans or Back returns to the dashboard.
            document.documentElement.dataset.planPage = '';
            // #/plan/PL-1001/comment-3 opens the plan at that comment.
            var parts = String(number).split('/');
            number = parts[0].toUpperCase();
            var comment = /^comment-(\d+)$/.exec(parts[1] || '');
            // #/plan/PL-1001/markdown shows its Markdown in the same page.
            var mode = parts[1] === 'markdown' ? 'markdown' : 'plan';
            routeToHash('/plan/' + encodeURIComponent(number) + (comment ? '/' + comment[0] : mode === 'markdown' ? '/markdown' : ''), true);
            if (!window.proseviewPlans) root.innerHTML = '<div class="analysis-skeleton" aria-hidden="true"></div><span class="sr-only">Loading plan</span>';
            ensurePlansScript().then(function() {
                return window.proseviewPlans.page(root, number, mode);
            }).then(function() {
                if (comment) window.proseviewPlans.showComment(Number(comment[1]));
            }, function() {
                root.innerHTML = '<div class="notes-empty">Plans could not load. Reload the page to try again.</div>';
            });
            var scroller = typeof pageScrollContainer === 'function' ? pageScrollContainer() : window;
            if (scroller === window) window.scrollTo(0, 0); else if (scroller) scroller.scrollTop = 0;
        }

        // A folder of scenes in the file tree, as a plan scope ("ch01/"): the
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

        // The quick plan pop-up (lazy/plans.js): start a plan, an idea by
        // default, or add the text to a plan as a comment, without leaving
        // the page. opts: anchor (the element it opens under), scenes (linked
        // from the start), quote (selected prose), mode ('new' or 'add').
        function openQuickPlan(opts) {
            if (window.PROSEVIEW_STATIC) return;
            ensurePlansScript().then(function() { window.proseviewPlans.quick(opts || {}); }, function() {
                sidebarShowToast('Plans could not load. Reload the page to try again.', true);
            });
        }

        // "New plan for this scene" (or chapter), from the file tree's menu,
        // Scene tools, a scene card or the Plans icon: the quick pop-up with
        // the scene linked. More details there opens the full New plan page.
        function newPlanForScene(scenePath, anchor) {
            if (!scenePath) return;
            openQuickPlan({scenes: [scenePath], anchor: anchor});
        }

        // ⌘⇧P / Ctrl+Shift+P: the quick pop-up from anywhere, linked to the
        // open scene. Leaves a scene edit, a dialog or the phone alone.
        document.addEventListener('keydown', function(event) {
            if (!(event.metaKey || event.ctrlKey) || !event.shiftKey || event.altKey || event.repeat) return;
            if (String(event.key).toLowerCase() !== 'p' || window.PROSEVIEW_STATIC) return;
            if (document.documentElement.classList.contains('pv-phone')) return;
            if (document.querySelector('dialog[open]')) return;
            if ((typeof _pmEditMode !== 'undefined' && _pmEditMode) || (typeof fileEditActive === 'function' && fileEditActive())) return;
            event.preventDefault();
            var scene = document.documentElement.dataset.view === 'scene' && typeof paths !== 'undefined' && typeof curIdx !== 'undefined' ? paths[curIdx] : '';
            openQuickPlan({scenes: scene ? [scene] : [], anchor: null});
        });

        // Chat scope on a plan page: the Plan | Global switch above the chat,
        // the history list it filters, and a Plan chat button. The work is in
        // lazy/plans.js; these stay callable before it loads.
        function discussPlanScopeSync() {
            if (window.proseviewPlans && window.proseviewPlans.chatSync) window.proseviewPlans.chatSync();
        }
        function discussHistoryScopeFilter(agent, threadId) {
            return window.proseviewPlans && window.proseviewPlans.historyFilter ? window.proseviewPlans.historyFilter(agent, threadId) : null;
        }
        // History lists a conversation moved into a plan under the plan only.
        function discussHistoryScopeReady() {
            if (window.PROSEVIEW_STATIC) return Promise.resolve();
            return ensurePlansScript().then(function() { return window.proseviewPlans.historyReady(); }).catch(function() {});
        }
        function moveChatToPlan(opener, conversation) {
            ensurePlansScript().then(function() {
                if (opener.isConnected) window.proseviewPlans.moveChat(opener, conversation);
            }, function() { sidebarShowToast('Plans could not load. Try again.', true); });
        }
        // A plan file changed on disk (an agent edited it): refresh what shows it.
        function plansFilesChanged(paths) {
            if (window.proseviewPlans && window.proseviewPlans.filesChanged) window.proseviewPlans.filesChanged(paths);
            if (_scenePlans && (!Array.isArray(paths) || paths.some(function(p) { return /^plans\//.test(p); }))) { _scenePlans.list = null; scenePlansSync(); }
        }
        function planToolbarRefresh() {
            var match = /^#\/plan\/(PL-\d+)/i.exec(location.hash || '');
            if (!match) return;
            plansFilesChanged(['plans/' + match[1].toUpperCase() + '.md']);
        }
        function planToolbarSyncEditorLink() {
            var link = document.getElementById('planEditorBtn');
            var toggle = document.getElementById('planMoreToggleSourceBtn');
            var match = /^#\/plan\/(PL-\d+)(?:\/(markdown))?/i.exec(location.hash || '');
            if (link && match) {
                var planPath = 'plans/' + match[1].toUpperCase() + '.md';
                var abs = (repoFileByPath[planPath] || {}).abs_path || sidebarAbsolutePath(planPath);
                if (typeof buildEditorUrl === 'function') link.href = buildEditorUrl(abs);
            }
            if (toggle && match) {
                toggle.innerHTML = match[2] ? '<span aria-hidden="true">&#9776;</span> View as plan' : '<span aria-hidden="true">&#9998;</span> Edit Markdown source';
            }
        }
        function planToolbarToggleSource() {
            var match = /^#\/plan\/(PL-\d+)(?:\/(markdown))?/i.exec(location.hash || '');
            if (!match) return;
            var number = match[1].toUpperCase();
            showPlanPage(match[2] ? number : number + '/markdown');
        }

        // Plans that reach the open scene: linked to it, to its chapter, or to
        // the whole book. A toolbar icon shows only when there are some, and
        // opens a small searchable list. Reads the plan list, not plans.js.
        var _scenePlans = {list: null, loading: null, query: ''};
        function scenePlansLoad() {
            if (_scenePlans.list) return Promise.resolve(_scenePlans.list);
            if (_scenePlans.loading) return _scenePlans.loading;
            _scenePlans.loading = fetch('/api/plans').then(function(r) { return r.ok ? r.json() : {plans: []}; }).then(function(data) {
                _scenePlans.list = data.plans || [];
                _scenePlans.loading = null;
                return _scenePlans.list;
            }, function() { _scenePlans.loading = null; return []; });
            return _scenePlans.loading;
        }
        function scenePlanReach(c, scene) {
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
        function scenePlansFor(scene) {
            var rank = {P0: 0, P1: 1, P2: 2};
            return (_scenePlans.list || []).map(function(c) { return {c: c, via: scenePlanReach(c, scene)}; })
                .filter(function(x) { return x.via; })
                .sort(function(a, b) {
                    return ((a.c.status === 'open' ? 0 : 1) - (b.c.status === 'open' ? 0 : 1)) ||
                        ((a.c.priority in rank ? rank[a.c.priority] : 1) - (b.c.priority in rank ? rank[b.c.priority] : 1)) ||
                        String(b.c.updated).localeCompare(String(a.c.updated));
                });
        }
        function scenePlansSync() {
            // A scene opened from the URL can arrive before this file has run.
            if (!_scenePlans) { setTimeout(scenePlansSync); return; }
            var wrap = document.getElementById('scenePlansWrap');
            if (!wrap || window.PROSEVIEW_STATIC || typeof paths === 'undefined' || typeof curIdx === 'undefined') return;
            var scene = paths[curIdx];
            if (!scene) { wrap.hidden = true; return; }
            scenePlansLoad().then(function() {
                if (paths[curIdx] !== scene) return;
                var found = scenePlansFor(scene);
                var open = found.filter(function(x) { return x.c.status === 'open'; }).length;
                wrap.hidden = !found.length;
                var btn = document.getElementById('scenePlansBtn');
                var label = (found.length === 1 ? '1 plan' : found.length + ' plans') + ' for this scene' + (open && open !== found.length ? ' (' + open + ' open)' : '');
                if (btn) { btn.setAttribute('aria-label', label); btn.title = label; }
                var menu = document.getElementById('scenePlansMenu');
                if (menu && !menu.hidden) renderScenePlansMenu(true);
                if (!found.length && menu && !menu.hidden) closeSceneToolbarMenus();
            });
        }
        function renderScenePlansMenu(keepFocus) {
            var menu = document.getElementById('scenePlansMenu');
            if (!menu) return;
            var scene = paths[curIdx];
            var found = scenePlansFor(scene);
            var hadFocus = keepFocus && menu.contains(document.activeElement) && document.activeElement.tagName === 'INPUT';
            menu.replaceChildren();
            var search = document.createElement('input');
            search.type = 'search';
            search.className = 'scene-plans-search';
            search.placeholder = 'Find a plan';
            search.setAttribute('aria-label', 'Find a plan');
            search.value = _scenePlans.query;
            var list = document.createElement('div');
            list.className = 'scene-plans-list';
            list.setAttribute('role', 'list');
            function fill() {
                var q = search.value.trim().toLowerCase();
                _scenePlans.query = search.value;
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
                        h.className = 'scene-plans-heading';
                        h.textContent = 'Closed';
                        list.appendChild(h);
                    }
                    var row = document.createElement('a');
                    row.className = 'scene-plans-item' + (c.status === 'open' ? '' : ' is-closed');
                    row.href = '#/plan/' + encodeURIComponent(c.number);
                    row.setAttribute('role', 'listitem');
                    row.onclick = function(event) {
                        if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey || event.button) return;
                        event.preventDefault();
                        closeSceneToolbarMenus();
                        location.hash = '#/plan/' + encodeURIComponent(c.number);
                    };
                    var num = document.createElement('span'); num.className = 'scene-plans-number'; num.textContent = c.number;
                    var title = document.createElement('span'); title.className = 'scene-plans-title'; title.textContent = c.title;
                    var info = document.createElement('span'); info.className = 'scene-plans-meta';
                    info.textContent = c.priority + ' · ' + x.via;
                    row.append(num, title, info);
                    list.appendChild(row);
                });
                if (!shown.length) {
                    var none = document.createElement('div');
                    none.className = 'scene-plans-empty';
                    none.textContent = 'No plans match';
                    list.appendChild(none);
                }
            }
            search.addEventListener('input', fill);
            // The same named handler is added at most once by the browser, so
            // redrawing the menu does not stack keydown listeners.
            menu.addEventListener('keydown', scenePlansKeys);
            var add = document.createElement('button');
            add.type = 'button';
            add.className = 'scene-toolbar-menu-action scene-plans-new';
            add.innerHTML = '<span aria-hidden="true">+</span> New plan for this scene';
            add.onclick = function() { closeSceneToolbarMenus(); newPlanForScene(scene, document.getElementById('scenePlansBtn')); };
            menu.append(search, list, add);
            fill();
            if (hadFocus || !keepFocus) search.focus();
        }
        function scenePlansKeys(event) {
            var menu = document.getElementById('scenePlansMenu');
            var items = Array.prototype.slice.call(menu.querySelectorAll('.scene-plans-item'));
            if (event.key === 'Enter' && event.target.classList.contains('scene-plans-search')) {
                event.preventDefault();
                if (items[0]) items[0].click();
            } else if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
                event.preventDefault();
                var at = items.indexOf(document.activeElement);
                var next = event.key === 'ArrowDown' ? Math.min(at + 1, items.length - 1) : at - 1;
                if (next < 0) menu.querySelector('.scene-plans-search').focus(); else if (items[next]) items[next].focus();
            }
        }
        function toggleScenePlansMenu(opener) {
            var menu = document.getElementById('scenePlansMenu');
            if (!menu) return;
            var opening = menu.hidden;
            if (opening) _scenePlans.query = '';
            toggleSceneToolbarMenu('scenePlansMenu', opener);
            if (opening && !menu.hidden) renderScenePlansMenu(false);
        }
        function setDiscussPlanScope(scope) {
            if (window.proseviewPlans && window.proseviewPlans.setChatScope) window.proseviewPlans.setChatScope(scope);
        }
        new MutationObserver(discussPlanScopeSync).observe(document.documentElement, {attributes: true, attributeFilter: ['data-plan-page']});

        // A pinned plan sits in the dock's side column beside a scene, as a
        // pinned beat map does (69-btw.js renderBtwSplit places it).
        var PLAN_PIN_KEY = 'proseview_plan_pinned';
        function pinnedPlanNumber() {
            try {
                // A case pinned before cases were renamed plans stays pinned.
                var old = localStorage.getItem('proseview_case_pinned');
                if (old && !localStorage.getItem(PLAN_PIN_KEY)) localStorage.setItem(PLAN_PIN_KEY, old.replace(/^CS-/i, 'PL-'));
                if (old) localStorage.removeItem('proseview_case_pinned');
                return localStorage.getItem(PLAN_PIN_KEY) || '';
            } catch (e) { return ''; }
        }
        function planPinVisible(panel) {
            if (!pinnedPlanNumber() || window.PROSEVIEW_STATIC || !panel || panel.hidden) return false;
            if (document.documentElement.classList.contains('pv-phone')) return false;
            if (typeof beatMapPinFits === 'function' && !beatMapPinFits()) return false;
            // Beside a scene or file, and on a plan's own page, where it is pinned.
            var root = document.documentElement;
            if (root.hasAttribute('data-plan-page') && !root.dataset.view) return true;
            return typeof _sceneScopedViewIsOpen !== 'function' || _sceneScopedViewIsOpen();
        }
        function renderPlanPin() {
            var host = document.getElementById('planPinHost');
            if (!host) return;
            ensurePlansScript().then(function() { window.proseviewPlans.pin(host, pinnedPlanNumber()); }, function() {});
        }
        function setPlanPinned(number) {
            try {
                if (number) localStorage.setItem(PLAN_PIN_KEY, number);
                else localStorage.removeItem(PLAN_PIN_KEY);
            } catch (e) {}
            // Pinning shows it at once, beside the chat (opened if it was closed).
            var panel = document.getElementById('discussPanel');
            if (number && panel && panel.hidden && typeof showDiscussAgentTab === 'function') {
                showDiscussAgentTab(typeof _discussAgent === 'string' ? _discussAgent : 'codex');
            }
            if (typeof renderBtwSplit === 'function') renderBtwSplit();
            discussPlanScopeSync();
            if (window.proseviewPlans && window.proseviewPlans.syncPinButtons) window.proseviewPlans.syncPinButtons();
            if (number && typeof sidebarShowToast === 'function' && typeof beatMapPinFits === 'function' && !beatMapPinFits()) {
                sidebarShowToast('Pinned ' + number + '. It shows beside the chat when the window is wider.');
            }
        }
        new MutationObserver(function() {
            if (pinnedPlanNumber() && typeof renderBtwSplit === 'function') renderBtwSplit();
        }).observe(document.documentElement, {attributes: true, attributeFilter: ['data-view', 'data-plan-page']});

        // Back to the plan dashboard.
        function showPlansDashboard() {
            showTab('plans');
        }

        // "Copy to plan" on an agent reply: pick an open plan, or start one.
        function keepReplyInPlan(opener, reply) {
            ensurePlansScript().then(function() { window.proseviewPlans.keep(opener, reply); }, function() {
                sidebarShowToast('Plans could not load. Reload the page to try again.', true);
            });
        }
