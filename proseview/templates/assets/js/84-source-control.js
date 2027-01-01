        // ── Source Control sidebar ───────────────────────────────────────────
        // Lightweight Git view sharing #repoSidebar with Files. Lets the
        // writer inspect uncommitted changes, read prose diffs in the existing
        // diff modal, stage/unstage, safely discard (backing up or trashing
        // first), commit, and push without leaving Proseview.

        var _scState = {
            data: null,
            loading: false,
            busy: false,
            error: '',
            feedback: '',
            feedbackKind: '', // '' | 'error' | 'ok'
            selection: {kind: '', paths: new Set()},
            anchors: {},
            collapsed: {},
            commitMode: 'commit', // 'commit' | 'commit-push'
            smartMode: 'group-push', // 'group-push' | 'group' | 'staged'
            smartReview: true,
            smartPhase: 'idle', // 'idle' | 'unsaved-guard' | 'analyzing' | 'plan' | 'executing' | 'error' | 'push-error' | 'done'
            smartPlan: null,
            smartGroups: [],
            smartExecItems: [],
            smartExecWillPush: false,
            smartExecutingPush: false,
            smartExecPushState: '', // '' | 'running' | 'done' | 'error' | 'skipped'
            smartExecPushError: '',
            smartRequest: null,
            smartAgents: [],
            smartAgentsLoaded: false,
            smartAgentsLoading: null,
            smartModelPrefs: {agent: '', models: {}},
            smartModelNote: '',
            smartPickerOpen: false,
            smartCatalogs: {},
            refreshTimer: null,
            deferredRefresh: false,
            deferredTimer: null,
            seq: 0,
        };

        var _SC_SMART_MODE_KEY = 'proseview-sc-smart-mode';
        var _SC_SMART_REVIEW_KEY = 'proseview-sc-smart-review';
        var _SC_SMART_MODEL_KEY = 'proseview-sc-smart-model';

        function _scLoadSmartPrefs() {
            try {
                var m = localStorage.getItem(_SC_SMART_MODE_KEY);
                if (m === 'group-push' || m === 'group' || m === 'staged') _scState.smartMode = m;
                var rev = localStorage.getItem(_SC_SMART_REVIEW_KEY);
                if (rev === '0') _scState.smartReview = false;
                else if (rev === '1') _scState.smartReview = true;
                var raw = JSON.parse(localStorage.getItem(_SC_SMART_MODEL_KEY) || '{}');
                if (raw && typeof raw === 'object') {
                    _scState.smartModelPrefs = {
                        agent: typeof raw.agent === 'string' ? raw.agent : '',
                        models: (raw.models && typeof raw.models === 'object') ? raw.models : {},
                    };
                }
            } catch (e) {}
        }

        function _scSaveSmartPrefs() {
            try {
                localStorage.setItem(_SC_SMART_MODE_KEY, _scState.smartMode);
                localStorage.setItem(_SC_SMART_REVIEW_KEY, _scState.smartReview ? '1' : '0');
                localStorage.setItem(_SC_SMART_MODEL_KEY, JSON.stringify(_scState.smartModelPrefs));
            } catch (e) {}
        }

        function _scAiEnabled() {
            return typeof AI_ON !== 'undefined' && !!AI_ON && !!document.getElementById('scSmartWrap');
        }

        function _scDraftKey() {
            return 'proseview-sc-commit-msg:' + (typeof repoRoot !== 'undefined' ? repoRoot : '');
        }

        function _scCollapseKey() {
            return 'proseview-sc-collapsed:' + repoRoot;
        }

        function _scSaveDraft(value) {
            try {
                if (value) sessionStorage.setItem(_scDraftKey(), value);
                else sessionStorage.removeItem(_scDraftKey());
            } catch (e) {}
        }

        function _scLoadDraft() {
            try { return sessionStorage.getItem(_scDraftKey()) || ''; } catch (e) { return ''; }
        }

        function _scHasActiveConfirm() {
            return !!document.querySelector('#sidebarSourceControl .is-confirming, #sidebarContextMenu .is-confirming, .pv-confirm-popover');
        }

        function scOwnsEscape(target) {
            return !!(target?.closest?.('#scLists .git-sc-section:has(.git-sc-selection:not([hidden]))')
                || _diffIndexSelectionOwnsEscape(target)
                || document.querySelector('#sidebarSourceControl .pv-confirm-pop-open')
                || document.getElementById('diffDiscardSelected')?._pvConfirmPop
                || (target?.closest?.('#sidebarContextMenu') && _sidebarMenuReturnFocus?.closest('#scLists')));
        }

        function _scFlushDeferredRefresh() {
            if (!_scState.deferredRefresh) return;
            if (_scHasActiveConfirm()) return;
            _scState.deferredRefresh = false;
            if (_scState.deferredTimer) {
                clearTimeout(_scState.deferredTimer);
                _scState.deferredTimer = null;
            }
            refreshSourceControl({force: true});
        }

        function _scUnstagePaths(row) {
            return row && row.orig_path ? [row.path, row.orig_path] : [row.path];
        }

        function _scRows(kind) {
            return _scState.data?.[kind] || [];
        }

        function _scMutationsLocked() {
            return _scState.busy || !!_scState.data?.in_progress;
        }

        function _scSelectedRows(kind) {
            var selection = _scState.selection;
            return kind === selection.kind ? _scRows(kind).filter(row => selection.paths.has(row.path)) : [];
        }

        function _scSetSelection(kind, paths) {
            var active = document.querySelector('#scLists .pv-confirm-pop-open');
            active?._pvConfirmPop?.close(false);
            _scState.selection = {kind: kind, paths: new Set(paths)};
            _scSyncSelection();
        }

        function _scSelectRow(kind, path, range) {
            var paths = new Set(_scSelectedRows(kind).map(row => row.path));
            if (range) {
                var ordered = _scRows(kind).map(row => row.path);
                var from = ordered.indexOf(_scState.anchors[kind]);
                var to = ordered.indexOf(path);
                if (from < 0) {
                    from = to;
                    _scState.anchors[kind] = path;
                }
                paths = ordered.slice(Math.min(from, to), Math.max(from, to) + 1);
            } else {
                if (paths.has(path)) paths.delete(path);
                else paths.add(path);
                _scState.anchors[kind] = path;
            }
            _scSetSelection(kind, paths);
        }

        function _scSyncSelection() {
            document.querySelectorAll('#scLists .git-sc-section').forEach(function(section) {
                var selected = new Set(_scSelectedRows(section.dataset.kind).map(row => row.path));
                section.querySelectorAll('.git-sc-row').forEach(function(li) {
                    var checked = selected.has(li.dataset.path);
                    li.classList.toggle('is-selected', checked);
                    li.querySelector('.git-sc-row-select').checked = checked;
                });
                var tools = section.querySelector('.git-sc-selection');
                tools.hidden = selected.size === 0;
                tools.querySelector('[role="status"]').textContent = selected.size + ' selected';
                tools.querySelector('[data-sc-focus="review"]').textContent = 'Review ' + selected.size + (selected.size === 1 ? ' file' : ' files');
                var stage = tools.querySelector('[data-sc-focus="stage-selected"]');
                stage.textContent = (section.dataset.kind === 'staged' ? 'Unstage ' : 'Stage ') + selected.size;
            });
        }

        function _scStageSelection(kind) {
            var rows = _scSelectedRows(kind);
            if (!rows.length) return;
            var staged = kind === 'staged';
            var paths = staged ? [...new Set(rows.flatMap(_scUnstagePaths))] : rows.map(row => row.path);
            _scStageAction(staged ? '/api/git/unstage' : '/api/git/stage', {paths: paths}, function() {
                _scRemoveFromSelection(kind, rows.map(row => row.path));
            });
        }

        function _scRemoveFromSelection(kind, paths) {
            var selection = _scState.selection;
            if (selection.kind !== kind) return;
            paths.forEach(path => selection.paths.delete(path));
        }

        function _scIsMac() {
            var plat = (typeof hostPlatform !== 'undefined' ? hostPlatform : '') || navigator.platform || '';
            return /darwin|mac/i.test(plat);
        }

        function _scActiveMode() {
            return document.documentElement.dataset.sidebarMode || 'files';
        }

        function _scShortcutLabel() {
            return _scIsMac() ? '\u2318Enter' : 'Ctrl+Enter';
        }

        function _scCloseCommitMenu(restoreFocus) {
            var menu = document.getElementById('scCommitMenu');
            var btn = document.getElementById('scCommitMenuBtn');
            if (!menu || menu.hidden) return;
            menu.hidden = true;
            if (btn) {
                btn.setAttribute('aria-expanded', 'false');
                if (restoreFocus) {
                    try { btn.focus({preventScroll: true}); } catch (e) {}
                }
            }
        }

        function _scCloseSmartMenu(restoreFocus) {
            var menu = document.getElementById('scSmartMenu');
            var btn = document.getElementById('scSmartMenuBtn');
            if (!menu || menu.hidden) return;
            menu.hidden = true;
            if (btn) {
                btn.setAttribute('aria-expanded', 'false');
                if (restoreFocus) {
                    try { btn.focus({preventScroll: true}); } catch (e) {}
                }
            }
        }

        function _scCloseModelPicker(restoreFocus) {
            var picker = document.getElementById('scModelPicker');
            var chip = document.getElementById('scModelChip');
            if (!picker || !_scState.smartPickerOpen) return;
            _scState.smartPickerOpen = false;
            _scState.smartModelNote = '';
            picker.hidden = true;
            if (chip) {
                chip.setAttribute('aria-expanded', 'false');
                if (restoreFocus && !chip.disabled) {
                    try { chip.focus({preventScroll: true}); } catch (e) {}
                }
            }
        }

        function _scCloseAllMenus(restoreFocus) {
            _scCloseCommitMenu(restoreFocus);
            _scCloseSmartMenu(restoreFocus);
            _scCloseModelPicker(restoreFocus);
        }

        function setSidebarMode(mode, options) {
            options = options || {};
            if (mode !== 'source-control' || typeof IS_GIT_REPO === 'undefined' || !IS_GIT_REPO) {
                mode = 'files';
            }
            var html = document.documentElement;
            html.dataset.sidebarMode = mode;
            if (options.persist !== false) {
                try { localStorage.setItem('proseview-sidebar-mode', mode); } catch (e) {}
            }

            var isSc = (mode === 'source-control');
            var title = document.getElementById('sidebarTitle');
            var tree = document.getElementById('sidebarTree');
            var scPanel = document.getElementById('sidebarSourceControl');
            var collapseBtn = document.getElementById('sidebarCollapseAllBtn');
            var createWrap = document.getElementById('sidebarCreateWrap');
            var refreshBtn = document.getElementById('sidebarScRefreshBtn');
            var sidebar = document.getElementById('repoSidebar');

            if (title) title.textContent = isSc ? 'Source Control' : 'Files';
            if (sidebar) sidebar.setAttribute('aria-label', isSc ? 'Source Control' : 'Repository files');
            if (tree) tree.hidden = isSc;
            if (scPanel) scPanel.hidden = !isSc;
            if (collapseBtn) collapseBtn.hidden = isSc;
            if (createWrap) createWrap.hidden = isSc;
            if (refreshBtn) refreshBtn.hidden = !isSc;

            document.querySelectorAll('[data-sidebar-switch]').forEach(function(tab) {
                var active = tab.dataset.sidebarSwitch === mode;
                tab.setAttribute('aria-selected', active ? 'true' : 'false');
                tab.classList.toggle('is-active', active);
            });

            if (!isSc) _scCloseAllMenus(false);
            if (typeof sidebarCloseMenus === 'function') sidebarCloseMenus(false);

            if (options.open) {
                setSidebarOpen(true);
            } else if (typeof syncSidebarInteractiveState === 'function') {
                syncSidebarInteractiveState();
            }

            if (isSc && !window.PROSEVIEW_STATIC && typeof IS_GIT_REPO !== 'undefined' && IS_GIT_REPO) {
                scUpdateUnsavedBanner();
                refreshSourceControl();
                if (_scAiEnabled()) _scLoadSmartAgents();
                if (options.focus) {
                    var msg = document.getElementById('scCommitMsg');
                    if (msg) setTimeout(function() { try { msg.focus({preventScroll: true}); } catch (e) {} }, 0);
                }
            }
        }

        function toggleSidebarMode(mode) {
            if (mode !== 'source-control') mode = 'files';
            var html = document.documentElement;
            var closed = html.classList.contains('pv-scene-focus')
                ? !html.classList.contains('pv-scene-focus-sidebar')
                : html.dataset.sidebar === 'closed';
            if (!closed && _scActiveMode() === mode) {
                setSidebarOpen(false);
                return;
            }
            setSidebarMode(mode, {open: true, focus: mode === 'source-control' && sidebarCoversPage()});
        }

        function _scPost(url, payload) {
            return fetch(url, {
                method: 'POST',
                headers: pvHeaders(),
                body: JSON.stringify(payload || {}),
            }).then(function(r) {
                return r.json().catch(function() { return {ok: false, error: 'Request failed (' + r.status + ').'}; });
            }).catch(function() {
                return {ok: false, error: 'Proseview could not be reached. Is it still running?'};
            });
        }

        function _scSetFeedback(text, kind) {
            _scState.feedback = text || '';
            _scState.feedbackKind = kind || '';
            var el = document.getElementById('scFeedback');
            if (!el) return;
            el.textContent = _scState.feedback;
            el.className = 'git-sc-feedback' + (_scState.feedbackKind ? ' is-' + _scState.feedbackKind : '');
            el.hidden = !_scState.feedback;
        }

        function _scUpdateBadges(count) {
            var n = Number(count) || 0;
            var label = n > 99 ? '99+' : String(n);
            ['activityScBadge', 'sidebarSwitchScBadge'].forEach(function(id) {
                var el = document.getElementById(id);
                if (!el) return;
                el.textContent = n > 0 ? label : '';
                el.hidden = n <= 0;
            });
            var scBtn = document.getElementById('activitySourceControlBtn');
            if (scBtn) {
                scBtn.setAttribute('aria-label', n > 0 ? 'Source Control (' + n + (n === 1 ? ' change)' : ' changes)') : 'Source Control');
            }
        }

        function _scUnsavedTarget() {
            var view = document.documentElement.dataset.view || '';
            if (view === 'scene' && guardDirtySceneNavigation() && typeof curIdx !== 'undefined' && curIdx >= 0 && paths[curIdx]) {
                var sPath = paths[curIdx];
                var prefix = (typeof manuscriptSubdir === 'string' && manuscriptSubdir && manuscriptSubdir !== '.')
                    ? manuscriptSubdir.replace(/\/+$/, '') + '/'
                    : '';
                var repoPath = prefix && !sPath.startsWith(prefix) ? prefix + sPath : sPath;
                var m = (typeof meta !== 'undefined' && meta[sPath]) || {};
                return {
                    kind: sceneParagraphSourceHasDraft() ? 'paragraph' : 'scene',
                    repoPath: repoPath,
                    label: m.title || sPath.split('/').pop(),
                };
            }
            if (typeof fileEditActive === 'function' && fileEditActive() && fileEdit.dirty && fileEdit.path) {
                return {
                    kind: 'file',
                    repoPath: fileEdit.path,
                    label: fileEdit.path.split('/').pop(),
                };
            }
            return null;
        }

        function scUpdateUnsavedBanner() {
            var host = document.getElementById('scBanners');
            if (!host) return;
            host.innerHTML = '';

            var data = _scState.data;
            if (data && data.in_progress) {
                var mergeBanner = document.createElement('div');
                mergeBanner.className = 'git-sc-banner is-warning';
                mergeBanner.setAttribute('role', 'status');
                var mergeText = document.createElement('span');
                mergeText.textContent = 'A Git ' + data.in_progress + ' is in progress. Finish it in a terminal.';
                mergeBanner.appendChild(mergeText);
                host.appendChild(mergeBanner);
            }

            var unsaved = _scUnsavedTarget();
            if (unsaved) {
                var banner = document.createElement('div');
                banner.className = 'git-sc-banner is-info';
                var span = document.createElement('span');
                span.textContent = 'Unsaved edits in ' + unsaved.label + '.';
                var saveBtn = document.createElement('button');
                saveBtn.type = 'button';
                saveBtn.className = 'git-sc-banner-btn';
                saveBtn.textContent = 'Save';
                saveBtn.addEventListener('click', function() {
                    saveBtn.disabled = true;
                    if (unsaved.kind === 'paragraph') {
                        saveParagraphSourceEdit(function() { scScheduleRefresh(150); });
                    } else if (unsaved.kind === 'scene' && typeof saveSceneEdit === 'function') {
                        saveSceneEdit(function() { scScheduleRefresh(150); }, false);
                    } else if (unsaved.kind === 'file' && typeof saveFileEdit === 'function') {
                        saveFileEdit(false, function() { scScheduleRefresh(150); });
                    }
                });
                banner.append(span, saveBtn);
                host.appendChild(banner);
            }
        }

        function _scGrowTextarea() {
            var ta = document.getElementById('scCommitMsg');
            if (!ta) return;
            ta.style.height = 'auto';
            var next = Math.min(Math.max(ta.scrollHeight, 34), 160);
            ta.style.height = next + 'px';
        }

        function _scSyncControls() {
            var data = _scState.data;
            var ta = document.getElementById('scCommitMsg');
            var commitBtn = document.getElementById('scCommitBtn');
            var menuBtn = document.getElementById('scCommitMenuBtn');
            var pushBtn = document.getElementById('scPushBtn');
            var fetchBtn = document.getElementById('scFetchBtn');
            var syncNote = document.getElementById('scSyncNote');
            var inProgress = !!(data && data.in_progress);
            var stagedCount = data && Array.isArray(data.staged) ? data.staged.length : 0;
            var changeCount = data && Array.isArray(data.changes) ? data.changes.length : 0;
            var branch = (data && data.branch) ? data.branch : '';

            var branchBar = document.getElementById('scBranchBar');
            var branchLabel = document.getElementById('scBranchLabel');
            var branchName = document.getElementById('scBranchName');
            var isDetached = branch === 'DETACHED';
            if (branchBar && branchLabel && branchName) {
                if (data && data.is_git_repo && branch) {
                    var displayBranch = isDetached ? 'Detached HEAD' : branch;
                    branchName.textContent = displayBranch;
                    branchLabel.classList.toggle('is-detached', isDetached);
                    var branchTip;
                    if (isDetached) {
                        branchTip = 'Detached HEAD \u2014 not on a branch\nRead-only \u2014 check out a branch in a terminal.';
                    } else if (data.unborn) {
                        branchTip = 'Current Git branch: ' + branch + ' (no commits yet)\nRead-only \u2014 switch branches in a terminal.';
                    } else if (data.upstream) {
                        branchTip = 'Current Git branch: ' + branch + ' (tracks ' + data.upstream + ')\nRead-only \u2014 switch branches in a terminal.';
                    } else {
                        branchTip = 'Current Git branch: ' + branch + ' (no remote tracking branch)\nRead-only \u2014 switch branches in a terminal.';
                    }
                    branchLabel.dataset.tip = branchTip;
                    branchLabel.setAttribute('aria-label', 'Current Git branch: ' + displayBranch);
                    branchBar.hidden = false;
                } else {
                    branchBar.hidden = true;
                }
            }

            if (ta) {
                ta.placeholder = 'Message (' + _scShortcutLabel() + ')';
                ta.setAttribute('aria-label', branch ? 'Commit message for ' + (isDetached ? 'Detached HEAD' : branch) : 'Commit message');
                ta.disabled = inProgress;
            }

            var msg = ta ? ta.value.trim() : '';
            var targetCount = stagedCount > 0 ? stagedCount : changeCount;
            var prefix = _scState.commitMode === 'commit-push' ? 'Commit & Push' : 'Commit';
            var commitInProgress = !!(commitBtn && commitBtn.classList.contains('pv-btn-progress'));
            var pushInProgress = !!(pushBtn && pushBtn.classList.contains('pv-btn-progress'));
            if (commitBtn && !commitInProgress) {
                var branchSuffix = (branch && !isDetached) ? ' on ' + branch : '';
                if (stagedCount > 0) {
                    commitBtn.textContent = prefix + ' staged (' + stagedCount + ')';
                    commitBtn.dataset.tip = (_scState.commitMode === 'commit-push' ? 'Commit and push ' : 'Commit ')
                        + stagedCount + (stagedCount === 1 ? ' staged file' : ' staged files')
                        + branchSuffix + ' (' + _scShortcutLabel() + ')';
                } else if (changeCount > 0) {
                    commitBtn.textContent = prefix + ' all (' + changeCount + ')';
                    commitBtn.dataset.tip = (_scState.commitMode === 'commit-push' ? 'Stage, commit and push all ' : 'Stage and commit all ')
                        + changeCount + (changeCount === 1 ? ' changed file' : ' changed files')
                        + branchSuffix + ' (' + _scShortcutLabel() + ')';
                } else {
                    commitBtn.textContent = prefix;
                    commitBtn.dataset.tip = 'No uncommitted changes to commit';
                }
                commitBtn.disabled = _scState.busy || inProgress || !msg || targetCount === 0;
            }
            if (menuBtn) {
                menuBtn.disabled = _scState.busy || inProgress || !msg || targetCount === 0;
            }
            document.querySelectorAll('#scCommitMenu [data-sc-commit-mode]').forEach(function(item) {
                var active = item.dataset.scCommitMode === _scState.commitMode;
                item.classList.toggle('is-active', active);
                item.setAttribute('aria-checked', active ? 'true' : 'false');
            });

            if (pushBtn && syncNote) {
                if (!pushInProgress) pushBtn.hidden = true;
                syncNote.hidden = true;
                if (data && data.is_git_repo && !data.unborn) {
                    if (!data.upstream) {
                        syncNote.textContent = 'No upstream branch.';
                        syncNote.hidden = false;
                    } else if (data.behind > 0) {
                        syncNote.textContent = (data.ahead > 0 ? 'Ahead by ' + data.ahead + ', behind ' : 'Behind ')
                            + data.upstream + ' by ' + data.behind + '. Pull in a terminal.';
                        syncNote.hidden = false;
                    } else if (data.ahead > 0 && !_scState.smartExecutingPush) {
                        var commitsWord = data.ahead === 1 ? 'local commit' : 'local commits';
                        var pushTip = data.ahead + ' ' + commitsWord + ' ahead of ' + data.upstream + ' waiting to be pushed';
                        if (!pushInProgress) {
                            pushBtn.textContent = 'Push (' + data.ahead + '\u2191)';
                            pushBtn.disabled = _scState.busy || inProgress;
                        }
                        pushBtn.classList.add('has-tip');
                        pushBtn.dataset.tip = pushTip;
                        pushBtn.setAttribute('data-tip-always', '');
                        pushBtn.setAttribute('data-tip-fast', '');
                        pushBtn.setAttribute('aria-description', pushTip);
                        pushBtn.hidden = false;
                    }
                }
            }

            if (fetchBtn) {
                fetchBtn.hidden = !(data && (data.has_remote || data.upstream));
                if (!fetchBtn.classList.contains('pv-btn-progress')) fetchBtn.disabled = _scState.busy;
            }

            document.querySelectorAll('#scLists [data-sc-mutation]').forEach(function(button) {
                button.disabled = _scState.busy || inProgress;
            });

            _scSyncSmartControls();
        }

        function _scOpenEntry(row) {
            if (!row || !row.openable) return;
            if (row.scene_path && typeof openSceneModal === 'function') {
                openSceneModal(row.scene_path);
            } else if (typeof previewRepoFile === 'function') {
                previewRepoFile(row.path, {focus: true});
            }
            if (typeof closeSidebarIfCovering === 'function') closeSidebarIfCovering();
        }

        function _scHandleDiscard(row, triggerBtn, onDone, confirmOpts) {
            if (!row || _scMutationsLocked()) return;
            var blocked = function() {
                var unsaved = _scUnsavedTarget();
                if (!unsaved || unsaved.repoPath !== row.path) return false;
                sidebarShowToast('Save or close unsaved edits in ' + unsaved.label + ' before discarding.', true);
                return true;
            };
            if (blocked()) return;
            var runDiscard = function() {
                if (_scMutationsLocked() || blocked()) return;
                if (triggerBtn) triggerBtn.disabled = true;
                _scState.busy = true;
                _scSyncControls();
                _scPost('/api/git/discard', {path: row.path}).then(function(res) {
                    _scState.busy = false;
                    if (!res.ok) {
                        _scSetFeedback(res.error || 'Could not discard changes.', 'error');
                        if (typeof sidebarShowToast === 'function') sidebarShowToast(res.error || 'Could not discard changes.', true);
                        _scSyncControls();
                        if (triggerBtn) triggerBtn.disabled = false;
                        return;
                    }
                    _scSetFeedback('', '');
                    if (res.trash_path && typeof sidebarShowToast === 'function') {
                        sidebarShowToast('Moved ' + row.title + ' to ' + res.trash_path + '.');
                    } else if (res.action === 'restored' && typeof sidebarShowToast === 'function') {
                        sidebarShowToast('Restored ' + row.title + '.');
                    }
                    _scRefreshDiscarded([row], [{...res, path: row.path}]);
                    refreshSourceControl({force: true});
                    if (typeof onDone === 'function') onDone(res);
                });
            };
            if (triggerBtn && typeof pvConfirmInline === 'function') {
                if (confirmOpts && confirmOpts.popover) {
                    var popMeta = row.status === 'U'
                        ? {title: 'Move to trash?', hint: 'Moves to .proseview/trash/.', confirmLabel: 'Move to trash'}
                        : row.status === 'D'
                            ? {title: 'Restore deleted file?', hint: 'Restores this file from Git.', confirmLabel: 'Restore'}
                            : {title: 'Discard changes?', hint: 'Saves a backup in History first.', confirmLabel: 'Discard'};
                    pvConfirmInline(triggerBtn, popMeta.confirmLabel, runDiscard, {
                        popover: true,
                        title: popMeta.title,
                        hint: popMeta.hint,
                        confirmLabel: popMeta.confirmLabel,
                    });
                } else {
                    pvConfirmInline(triggerBtn, row.status === 'U' ? 'Confirm move to trash' : 'Confirm discard', runDiscard);
                }
            } else {
                runDiscard();
            }
        }

        function _scRefreshDiscarded(rows, results) {
            var changed = [];
            var byPath = new Map(rows.map(row => [row.path, row]));
            var file = document.documentElement.dataset.view === 'file'
                ? document.getElementById('filePreviewTitle')?.textContent.trim() : '';
            results.forEach(function(result) {
                var row = byPath.get(result.path);
                changed.push(row.path);
                if (row.scene_path) {
                    changed.push(row.scene_path);
                    _scenesChangedOnDisk[row.scene_path] = true;
                }
                if (result.action === 'trashed' && file === row.path) {
                    if (typeof repoFileByPath !== 'undefined') delete repoFileByPath[row.path];
                    openWorkView('overview');
                }
            });
            if (changed.length) refreshContent(changed);
        }

        function _scConfirmDiscardSelection(trigger) {
            var rows = _scSelectedRows('changes');
            if (!rows.length || _scMutationsLocked()) return;
            var trashed = rows.filter(row => row.status === 'U').length;
            var deleted = rows.filter(row => row.status === 'D').length;
            var edited = rows.length - trashed - deleted;
            var hint = [];
            if (edited) hint.push('Discard edits in ' + edited + (edited === 1 ? ' file.' : ' files.'));
            if (deleted) hint.push('Restore ' + deleted + (deleted === 1 ? ' deleted file.' : ' deleted files.'));
            if (trashed) hint.push('Move ' + trashed + (trashed === 1 ? ' new file' : ' new files') + ' to Trash.');
            if (edited) hint.push('Backups are kept in History or Trash.');
            pvConfirmInline(trigger, 'Confirm', function() { _scDiscardSelection(rows); }, {
                popover: true,
                title: rows.length + (rows.length === 1 ? ' file selected' : ' files selected'),
                hint: hint.join(' '),
                confirmLabel: edited ? 'Discard changes' : (deleted && trashed ? 'Apply changes' : (trashed ? 'Move to Trash' : 'Restore files')),
            });
        }

        async function _scDiscardSelection(rows) {
            if (_scMutationsLocked()) return;
            var unsaved = _scUnsavedTarget();
            var entries = rows.filter(row => row.path !== unsaved?.repoPath).map(row => ({path: row.path, status: row.status}));
            var skipped = rows.filter(row => row.path === unsaved?.repoPath).map(row => ({
                path: row.path, ok: false, error: 'Save or close unsaved edits before discarding.',
            }));
            _scState.busy = true;
            _scSyncControls();
            var response = entries.length ? await _scPost('/api/git/discard', {entries: entries}) : {results: []};
            _scState.busy = false;
            var results = (response.results || entries.map(entry => ({
                path: entry.path, ok: false, error: response.error || 'Could not discard changes.',
            }))).concat(skipped);
            var done = results.filter(result => result.ok);
            var failed = results.filter(result => !result.ok);
            _scRemoveFromSelection('changes', done.map(result => result.path));
            _scRefreshDiscarded(rows, done);
            var summary = done.map(result => result.path + (result.action === 'trashed' ? ' · Moved to Trash' : ' · Restored'));
            failed.forEach(result => summary.push(result.path + ' · ' + result.error));
            var title = done.length + ' of ' + rows.length + ' completed.';
            _scSetFeedback([title].concat(summary).join('\n'), failed.length ? 'error' : 'ok');
            await refreshSourceControl({force: true});
            if (document.activeElement === document.body && _scActiveMode() === 'source-control') {
                var changes = document.querySelector('#scLists [data-kind="changes"]');
                (changes?.querySelector('.git-sc-list:not([hidden]) .git-sc-row.is-selected .git-sc-row-select')
                    || changes?.querySelector('.git-sc-section-title')
                    || document.getElementById('sidebarScRefreshBtn'))?.focus({preventScroll: true});
            }
        }

        function _scStageAction(endpoint, payload, onDone) {
            if (_scMutationsLocked()) return;
            _scState.busy = true;
            _scSyncControls();
            _scPost(endpoint, payload).then(function(res) {
                _scState.busy = false;
                if (!res.ok) {
                    _scSetFeedback(res.error || 'Git action failed.', 'error');
                    _scSyncControls();
                    return;
                }
                _scSetFeedback('', '');
                refreshSourceControl({force: true});
                if (typeof onDone === 'function') onDone(res);
            });
        }

        function _scDiffFiles(target) {
            var all = ['staged', 'changes'].flatMap(kind => _scRows(kind).map(row => ({kind: kind, path: row.path})));
            if (target.reviewPaths) {
                var paths = new Set(target.reviewPaths);
                all = all.filter(file => file.kind === target.kind && paths.has(file.path));
            }
            var index = all.findIndex(file => file.path === target.path && file.kind === target.kind);
            if (index < 0) return null;
            return {
                index: index,
                total: all.length,
                go: function(i) {
                    if (all[i]) openDiffPage({...all[i], reviewPaths: target.reviewPaths});
                },
            };
        }

        function _scPlanDiffFiles(target) {
            var origin = target.planReturn;
            if (!origin || _scState.smartPlan?.id !== origin.planId) return null;
            var paths = target.groupPaths;
            if (!paths) {
                var group = _scState.smartRequest?.previewGroups.get(origin.groupId)
                    || _scState.smartGroups.find(function(g) { return g.id === origin.groupId; });
                paths = group?.paths;
            }
            var index = paths ? paths.indexOf(target.path) : -1;
            if (index < 0) return null;
            return {
                index: index,
                total: paths.length,
                go: function(i) {
                    var path = paths[i];
                    if (!path) return;
                    openDiffPage({
                        ...target,
                        path: path,
                        groupPaths: paths,
                        planReturn: {...origin, path: path},
                    });
                },
            };
        }

        function _scOpenDiff(row, staged) {
            if (row) openDiffPage({kind: staged ? 'staged' : 'changes', path: row.path});
        }

        function _scReviewSelection(kind) {
            var paths = _scSelectedRows(kind).map(row => row.path);
            if (paths.length) openDiffPage({kind: kind, path: paths[0], reviewPaths: paths});
        }

        function _scDiffUrl(target) {
            return location.origin + location.pathname + location.search + '#/diff/' + encodeURIComponent(_diffPageKey(target));
        }

        function _scOpenDiffInNewTab(row, kind) {
            window.open(_scDiffUrl({kind: kind, path: row.path}), '_blank', 'noopener');
        }

        function _scDiffRow(path, staged) {
            var rows = (_scState.data && (staged ? _scState.data.staged : _scState.data.changes)) || [];
            return rows.find(function(r) { return r.path === path; }) || null;
        }

        function _scDiffBackToPlan(target) {
            var label = target.planReturn && target.planReturn.planId === _scState.smartPlan?.id ? 'Back to commit plan' : 'Back';
            return [{label: label, className: 'git-sc-diff-btn', onClick: closeDiffModal}];
        }

        // A reload or link can open a diff before the panel has asked Git about its file.
        function scShowDiffPage(target, indexActionAt) {
            var path = target.path;
            var plan = target.kind === 'plan';
            var staged = target.kind === 'staged' || (plan && target.staged);
            var actions = plan ? _scDiffBackToPlan(target) : [];
            var files = plan ? _scPlanDiffFiles(target) : null;
            var show = function() {
                if (_diffPage !== target || !_diffPageIsOpen()) return;
                var row = _scDiffRow(path, staged);
                if (plan && !staged) row = _scDiffRow(path, true) || row;
                if (row) _scShowDiff(row, staged, target, indexActionAt);
                else showDiffPageNote(path.split('/').pop(), staged ? 'This file has nothing staged now.' : 'This file has no uncommitted changes now.', actions, files);
                _scMarkOpenRow();
            };
            if (_scState.data) show();
            else {
                showDiffPageNote(path.split('/').pop(), 'Loading\u2026', actions, files);
                refreshSourceControl().then(show);
            }
        }

        function _scMarkOpenRow() {
            var open = typeof _diffPageIsOpen === 'function' && _diffPageIsOpen() ? _diffPage : null;
            var kind = open && open.kind;
            if (kind === 'plan') kind = open.staged || !_scDiffRow(open.path, false) ? 'staged' : 'changes';
            document.querySelectorAll('#scLists .git-sc-row').forEach(function(li) {
                var on = !!open && li.dataset.path === open.path && li.dataset.kind === kind;
                li.classList.toggle('is-open', on);
                li.querySelector('.git-sc-row-main').setAttribute('aria-current', on ? 'true' : 'false');
            });
        }

        // The panel's files changed: the open diff's "File 2 of 5" follows, and
        // a file that left the list says so.
        function _scSyncDiffPage() {
            _scMarkOpenRow();
            if (typeof _diffPageIsOpen !== 'function' || !_diffPageIsOpen() || _diffPage.kind === 'history' || !_scState.data) return;
            if (_diffPage.kind === 'plan') {
                scShowDiffPage(_diffPage);
                return;
            }
            var staged = _diffPage.kind === 'staged';
            var row = _scDiffRow(_diffPage.path, staged);
            if (!row || !_diffShown) scShowDiffPage(_diffPage);
            else _syncDiffFileNav(_scDiffFiles(_diffPage));
        }

        // Staged, unstaged or discarded: on to the next file in the same list.
        function _scDiffAdvance(target, indexActionAt) {
            var rows = _scRows(target.kind);
            if (target.reviewPaths) rows = rows.filter(row => target.reviewPaths.includes(row.path));
            var at = rows.findIndex(row => row.path === target.path);
            var next = rows[at + 1] || rows[at - 1] || null;
            return function() {
                if (!_diffPageIsOpen() || _diffPage !== target) return;
                if (next) openDiffPage({...target, path: next.path}, {indexActionAt: indexActionAt});
                else closeDiffModal();
            };
        }

        function _scConfirmDiscardDiffBlocks(target, trigger, rows) {
            var shown = _diffShown;
            if (!rows.length || !shown?.indexKey || _scMutationsLocked()) return;
            pvConfirmInline(trigger, 'Discard changes', function() {
                if (_diffShown === shown) _scChangeDiffBlocks(target, rows, true);
            }, {
                popover: true,
                title: rows.length === 1 ? 'Discard this change?' : 'Discard ' + rows.length + ' selected changes?',
                hint: 'Restores the selected text from Git’s index. One Undo brings back the whole selection.',
                confirmLabel: 'Discard changes',
            });
        }

        async function _scChangeDiffBlocks(target, rows, discard) {
            var shown = _diffShown;
            if (!rows.length || !shown?.indexKey || _diffPage !== target || !_diffPageIsOpen() || _scMutationsLocked()) return;
            var staged = target.kind === 'staged';
            var action = staged ? 'unstage' : 'stage';
            var index = _diffIndexRows().indexOf(rows[0]);
            var advanceFile = _scDiffAdvance(target, 0);
            document.querySelectorAll('#diffModalContent :is(.pd-act, .pd-index-select), #diffIndexSelection button')
                .forEach(control => { control.disabled = true; });
            _scState.busy = true;
            _scSyncControls();
            var changes = rows.map(row => row.dataset.change);
            var result = discard
                ? await _postDiffTake(target, shown, {changes: changes})
                : await _scPost('/api/git/' + action + '-change', {
                    path: target.path, changes: changes, view: shown.view,
                    key: shown.key, [action + '_key']: shown.indexKey,
                });
            _scState.busy = false;
            _scSyncControls();
            var description = rows.length === 1 ? 'change' : rows.length + ' changes';
            if (discard && result.ok) {
                if (shown.scene) _scenesChangedOnDisk[shown.scene] = true;
                _diffUndoToast(result.undo, shown.scene, 'Discarded ' + description + '.');
            } else {
                sidebarShowToast(result.ok ? (staged ? 'Unstaged ' : 'Staged ') + description + '.'
                    : (result.error || 'Could not ' + (discard ? 'discard' : action) + ' the selection.'), !result.ok);
            }
            var status = await refreshSourceControl({force: true});
            if (_diffPage !== target || !_diffPageIsOpen()) return;
            if (result.ok && status?.ok && !_scDiffRow(target.path, staged)) advanceFile();
            else scShowDiffPage(target, result.ok ? index : undefined);
        }

        function _scShowDiff(row, staged, target, indexActionAt) {
            var plan = target.kind === 'plan';
            var inProgress = !!(_scState.data && _scState.data.in_progress);
            currentDiffReopen = function() { scShowDiffPage(target); };
            currentDiffScene = null;
            currentDiffTs = null;

            var subtitle = staged
                ? row.path + ' (staged for the next commit)'
                : row.path + (plan ? ' (since your last commit)' : ' (unstaged changes)');
            if (row.orig_path) subtitle = row.orig_path + ' \u2192 ' + row.path + ' (staged rename)';

            var actions = plan ? _scDiffBackToPlan(target) : [];
            if (!plan && row.openable) {
                actions.push({
                    label: 'Open',
                    className: 'git-sc-diff-btn',
                    onClick: function() { _scOpenEntry(row); },
                });
            }
            if (!plan && staged) {
                actions.push({
                    label: 'Unstage',
                    indexFile: true,
                    className: 'git-sc-diff-btn',
                    disabled: inProgress,
                    onClick: function() {
                        _scStageAction('/api/git/unstage', {paths: _scUnstagePaths(row)}, _scDiffAdvance(target));
                    },
                });
            } else if (!plan) {
                actions.push({
                    label: 'Stage',
                    indexFile: true,
                    className: 'git-sc-diff-btn',
                    disabled: inProgress,
                    onClick: function() {
                        _scStageAction('/api/git/stage', {paths: [row.path]}, _scDiffAdvance(target));
                    },
                });
                actions.push({
                    label: 'Discard',
                    indexFile: true,
                    className: 'git-sc-diff-btn is-danger',
                    disabled: inProgress,
                    title: row.status === 'U' ? 'Moves this untracked file to .proseview/trash/' : 'Backs up your changes before restoring',
                    onClick: function(btn) {
                        _scHandleDiscard(row, btn, _scDiffAdvance(target));
                    },
                });
            }

            _showDiffModal({
                title: row.title || row.path,
                subtitle: subtitle,
                page: true,
                scene: row.scene_path || '',
                indexActionAt: indexActionAt,
                can: {
                    take: !plan && !staged && !inProgress && row.status === 'M',
                    edit: !plan && !staged && !!row.openable,
                    indexAction: !plan && !inProgress && {
                        icon: staged ? 'unstage' : 'stage',
                        label: staged ? 'Unstage this change' : 'Stage this change',
                        selectedLabel: staged ? 'Unstage selected' : 'Stage selected',
                        run: changes => _scChangeDiffBlocks(target, changes),
                        discard: !staged && row.status === 'M' && ((button, changes) => _scConfirmDiscardDiffBlocks(target, button, changes)),
                    },
                },
                files: plan ? _scPlanDiffFiles(target) : _scDiffFiles(target),
                actions: actions,
                load: function() {
                    var params = new URLSearchParams({path: row.path, staged: staged ? '1' : '0', ...diffViewOptions()});
                    if (plan && !staged) params.set('against_head', '1');
                    if (row.orig_path) params.set('orig_path', row.orig_path);
                    return fetch('/api/git/diff?' + params.toString(), {
                        headers: pvHeaders(),
                        cache: 'no-store',
                    });
                },
            });
        }

        function _scIconBtn(label, text, onClick, opts) {
            opts = opts || {};
            var btn = document.createElement('button');
            btn.type = 'button';
            btn.className = 'git-sc-row-btn has-tip' + (opts.danger ? ' is-danger' : '');
            btn.setAttribute('aria-label', label);
            btn.dataset.tip = opts.title || label;
            btn.setAttribute('data-tip-always', '');
            btn.setAttribute('data-tip-fast', '');
            btn.textContent = text;
            btn.disabled = !!opts.disabled;
            if (opts.mutation) btn.dataset.scMutation = '';
            btn.addEventListener('click', function(ev) {
                ev.stopPropagation();
                onClick(btn);
            });
            return btn;
        }

        function _scOpenContextMenu(row, staged, anchor, point) {
            var menu = document.getElementById('sidebarContextMenu');
            if (!menu || typeof sidebarCloseMenus !== 'function' || typeof sidebarMenuButton !== 'function') return;
            sidebarCloseMenus(false);
            _scCloseCommitMenu(false);
            if (typeof _sidebarMenuReturnFocus !== 'undefined') _sidebarMenuReturnFocus = anchor;
            menu.innerHTML = '';
            var kind = staged ? 'staged' : 'changes';
            var selected = _scState.selection.paths.has(row.path) ? _scSelectedRows(kind) : [];
            var locked = _scMutationsLocked();

            if (selected.length > 1) {
                menu.appendChild(sidebarMenuButton('Review ' + selected.length + ' files', 'sc-review-selected', function() {
                    _scReviewSelection(kind);
                }));
            } else {
                menu.appendChild(sidebarMenuButton('Open changes', 'sc-open-diff', function() {
                    _scOpenDiff(row, staged);
                }));
            }
            menu.appendChild(sidebarMenuButton('Open changes in new tab', 'sc-open-diff-new-tab', function() {
                _scOpenDiffInNewTab(row, kind);
            }));
            if (row.openable) {
                menu.appendChild(sidebarMenuButton('Open file', 'sc-open-file', function() {
                    _scOpenEntry(row);
                }));
            }
            menu.appendChild(document.createElement('hr'));

            if (selected.length > 1) {
                var stageSelected = sidebarMenuButton((staged ? 'Unstage ' : 'Stage ') + selected.length + ' files', 'sc-stage-selected', function() {
                    _scStageSelection(kind);
                });
                stageSelected.disabled = locked;
                menu.appendChild(stageSelected);
                if (!staged) {
                    var discardSelected = sidebarMenuButton('Discard ' + selected.length + ' files\u2026', 'sc-discard-selected', function() {
                        _scConfirmDiscardSelection(anchor);
                    });
                    discardSelected.disabled = locked;
                    menu.appendChild(discardSelected);
                }
            } else if (staged) {
                var unstageItem = sidebarMenuButton('Unstage changes', 'sc-unstage', function() {
                    _scStageAction('/api/git/unstage', {paths: _scUnstagePaths(row)});
                });
                unstageItem.disabled = locked;
                menu.appendChild(unstageItem);
            } else {
                var stageItem = sidebarMenuButton('Stage changes', 'sc-stage', function() {
                    _scStageAction('/api/git/stage', {paths: [row.path]});
                });
                stageItem.disabled = locked;
                menu.appendChild(stageItem);

                var isUntracked = row.status === 'U';
                var discardItem = document.createElement('button');
                discardItem.type = 'button';
                discardItem.role = 'menuitem';
                discardItem.dataset.action = 'sc-discard';
                discardItem.textContent = isUntracked ? 'Move to trash\u2026' : 'Discard changes\u2026';
                discardItem.disabled = locked;
                discardItem.addEventListener('click', function(ev) {
                    ev.stopPropagation();
                    var confirmLabel = isUntracked ? 'Confirm move to trash' : 'Confirm discard';
                    if (typeof pvConfirmInline === 'function') {
                        pvConfirmInline(discardItem, confirmLabel, function() {
                            sidebarCloseMenus(false);
                            _scHandleDiscard(row, null);
                        });
                    } else {
                        sidebarCloseMenus(false);
                        _scHandleDiscard(row, null);
                    }
                });
                menu.appendChild(discardItem);
            }

            if (row.status !== 'D' && !window.PROSEVIEW_STATIC) {
                var hasMiddle = false;
                var middleHr = document.createElement('hr');
                menu.appendChild(middleHr);
                if (typeof mentionInDiscuss === 'function' && typeof AI_ON !== 'undefined' && AI_ON) {
                    hasMiddle = true;
                    menu.appendChild(sidebarMenuButton('Mention in chat', 'sc-mention', function() {
                        mentionInDiscuss(row.path);
                    }));
                }
                if (typeof sidebarHostPlatform === 'function' && sidebarHostPlatform()
                    && sidebarHostPlatform() !== 'emscripten'
                    && document.documentElement.dataset.remote !== 'phone') {
                    hasMiddle = true;
                    menu.appendChild(sidebarMenuButton('Open in ' + editorLabel, 'sc-open-in-editor', function() {
                        window.location.href = buildEditorUrl(sidebarAbsolutePath(row.path));
                    }));
                    if (row.openable && typeof sidebarRevealNode === 'function' && typeof sidebarRevealLabel === 'function') {
                        menu.appendChild(sidebarMenuButton(sidebarRevealLabel(), 'sc-reveal', function() {
                            sidebarRevealNode({path: row.path, name: row.title || row.path.split('/').pop()});
                        }));
                    }
                }
                if (!hasMiddle) middleHr.remove();
            }

            menu.appendChild(document.createElement('hr'));
            menu.appendChild(sidebarMenuButton('Copy path', 'sc-copy-path', function() {
                if (typeof sidebarCopyNodePath === 'function') sidebarCopyNodePath({path: row.path}, anchor, false);
            }));
            menu.appendChild(sidebarMenuButton('Copy relative path', 'sc-copy-relative-path', function() {
                if (typeof sidebarCopyNodePath === 'function') sidebarCopyNodePath({path: row.path}, anchor, true);
            }));

            var x = point ? point.x : anchor.getBoundingClientRect().right - 8;
            var y = point ? point.y : anchor.getBoundingClientRect().bottom;
            sidebarPositionContextMenu(menu, x, y);
            sidebarFocusMenu(menu);
        }

        function _scBuildRow(row, staged) {
            var li = document.createElement('li');
            var kind = staged ? 'staged' : 'changes';
            var locked = _scMutationsLocked();
            li.className = 'git-sc-row';
            li.dataset.path = row.path;
            li.dataset.kind = kind;

            var select = document.createElement('input');
            select.type = 'checkbox';
            select.className = 'git-sc-row-select';
            select.dataset.scFocus = 'select';
            select.setAttribute('aria-label', 'Select ' + row.path);
            select.addEventListener('click', function(ev) { _scSelectRow(kind, row.path, ev.shiftKey); });

            var main = document.createElement('button');
            main.type = 'button';
            main.className = 'git-sc-row-main has-tip';
            main.dataset.scFocus = 'diff';
            main.dataset.tip = row.path + '\nClick to view diff \u00b7 Middle-click to open in a new tab\n'
                + (_scIsMac() ? '\u2318' : 'Ctrl') + '-click to select \u00b7 Shift-click for a range \u00b7 Right-click for actions';
            main.setAttribute('data-tip-always', '');
            main.addEventListener('pointerdown', function(ev) {
                if (ev.button !== 0 || !(ev.shiftKey || (_scIsMac() ? ev.metaKey : ev.ctrlKey))) return;
                // On macOS a modified press can arrive without a click event.
                ev.preventDefault();
                main.focus({preventScroll: true});
                _scSelectRow(kind, row.path, ev.shiftKey);
            });
            main.addEventListener('click', function(ev) {
                if (ev.shiftKey || ev.metaKey || ev.ctrlKey) {
                    if (!ev.detail) _scSelectRow(kind, row.path, ev.shiftKey);
                    return;
                }
                _scState.anchors[kind] = row.path;
                _scOpenDiff(row, staged);
            });
            main.addEventListener('auxclick', function(ev) {
                if (ev.button !== 1) return;
                ev.preventDefault();
                _scOpenDiffInNewTab(row, kind);
            });
            li.addEventListener('keydown', function(ev) {
                if (ev.key !== 'ContextMenu' && !(ev.shiftKey && ev.key === 'F10')) return;
                ev.preventDefault();
                ev.stopPropagation();
                _scOpenContextMenu(row, staged, ev.target);
            });
            li.addEventListener('contextmenu', function(ev) {
                ev.preventDefault();
                ev.stopPropagation();
                _scOpenContextMenu(row, staged, main, {x: ev.clientX, y: ev.clientY});
            });

            var nameWrap = document.createElement('span');
            nameWrap.className = 'git-sc-row-text';
            var title = document.createElement('span');
            title.className = 'git-sc-row-title';
            title.textContent = row.title || row.path.split('/').pop();
            nameWrap.appendChild(title);
            if (row.folder) {
                var folder = document.createElement('span');
                folder.className = 'git-sc-row-folder';
                folder.textContent = row.folder;
                nameWrap.appendChild(folder);
            }
            main.appendChild(nameWrap);

            var statusLabel = ({
                M: 'Modified \u2014 changed since last commit',
                U: 'Untracked \u2014 new file not yet tracked by Git',
                A: 'Added \u2014 new file staged for commit',
                D: 'Deleted \u2014 removed since last commit',
                R: 'Renamed \u2014 moved or renamed',
            })[row.status] || 'Changed';
            var status = document.createElement('span');
            status.className = 'git-sc-row-status has-tip is-' + (row.status || 'M').toLowerCase();
            status.textContent = row.status || 'M';
            status.dataset.tip = statusLabel;
            status.setAttribute('data-tip-always', '');
            status.setAttribute('data-tip-fast', '');
            status.setAttribute('aria-label', statusLabel);
            main.appendChild(status);

            var actions = document.createElement('span');
            actions.className = 'git-sc-row-actions';
            if (row.openable) {
                actions.appendChild(_scIconBtn('Open ' + row.title, '\u2197', function() { _scOpenEntry(row); }, {title: 'Open file in Proseview'}));
            }
            if (staged) {
                actions.appendChild(_scIconBtn('Unstage ' + row.title, '\u2212', function() {
                    _scStageAction('/api/git/unstage', {paths: _scUnstagePaths(row)});
                }, {title: 'Unstage file (keeps your edits)', disabled: locked, mutation: true}));
            } else {
                actions.appendChild(_scIconBtn(
                    row.status === 'U' ? 'Move ' + row.title + ' to trash' : 'Discard ' + row.title,
                    '\u21a9',
                    function(btn) { _scHandleDiscard(row, btn, null, {popover: true}); },
                    {
                        title: row.status === 'U'
                            ? 'Move untracked file to .proseview/trash/'
                            : row.status === 'D'
                                ? 'Restore deleted file from Git'
                                : 'Discard changes (saves a backup in History first)',
                        danger: true,
                        disabled: locked,
                        mutation: true,
                    }
                ));
                actions.appendChild(_scIconBtn('Stage ' + row.title, '+', function() {
                    _scStageAction('/api/git/stage', {paths: [row.path]});
                }, {title: 'Stage file for next commit', disabled: locked, mutation: true}));
            }

            li.append(select, main, actions);
            return li;
        }

        function _scBuildSelectionTools(kind) {
            var tools = _scEl('div', 'git-sc-selection');
            var header = _scEl('div', 'git-sc-selection-line');
            var actions = _scEl('div', 'git-sc-selection-actions');
            var count = _scEl('span', 'git-sc-selection-count');
            count.setAttribute('role', 'status');
            header.append(count);
            tools.append(header, actions);
            tools.hidden = true;

            function addButton(parent, id, label, action, mutation) {
                var btn = _scEl('button', 'git-sc-section-action', label);
                btn.type = 'button';
                btn.dataset.scFocus = id;
                if (mutation) {
                    btn.dataset.scMutation = '';
                    btn.disabled = _scMutationsLocked();
                }
                btn.addEventListener('click', function() { action(btn); });
                parent.append(btn);
            }

            addButton(header, 'clear', 'Clear', function(btn) {
                btn.closest('.git-sc-section').querySelector('.git-sc-section-title').focus();
                _scSetSelection(kind, []);
            });
            addButton(actions, 'review', '', function() { _scReviewSelection(kind); });
            addButton(actions, 'stage-selected', '', function() { _scStageSelection(kind); }, true);
            if (kind === 'changes') addButton(actions, 'discard-selected', 'Discard\u2026', _scConfirmDiscardSelection, true);
            return tools;
        }

        function _scBuildSection(label, rows, staged) {
            var kind = staged ? 'staged' : 'changes';
            var section = document.createElement('section');
            section.className = 'git-sc-section';
            section.dataset.kind = kind;
            var head = document.createElement('div');
            head.className = 'git-sc-section-head';
            var heading = document.createElement('button');
            heading.type = 'button';
            heading.className = 'git-sc-section-title has-tip';
            heading.dataset.scFocus = 'section';
            heading.dataset.tip = staged ? 'Files included in your next commit' : 'Modified or untracked files not yet staged';
            heading.setAttribute('data-tip-always', '');
            heading.setAttribute('aria-controls', 'sc-list-' + kind);
            heading.append(_scEl('span', 'git-sc-section-chevron'), document.createTextNode(label));
            heading.firstChild.setAttribute('aria-hidden', 'true');
            var count = document.createElement('span');
            count.className = 'git-sc-section-count';
            count.textContent = String(rows.length);
            heading.appendChild(count);
            head.appendChild(heading);

            if (rows.length > 0) {
                var allBtn = document.createElement('button');
                allBtn.type = 'button';
                allBtn.className = 'git-sc-section-action has-tip';
                allBtn.dataset.scFocus = 'all';
                allBtn.dataset.scMutation = '';
                allBtn.textContent = staged ? 'Unstage all' : 'Stage all';
                allBtn.dataset.tip = staged ? 'Remove all files from Staged Changes (keeps your edits)' : 'Stage all changed files for the next commit';
                allBtn.setAttribute('data-tip-always', '');
                allBtn.setAttribute('data-tip-fast', '');
                allBtn.disabled = _scMutationsLocked();
                allBtn.addEventListener('click', function() {
                    _scStageAction(staged ? '/api/git/unstage' : '/api/git/stage', {all: true});
                });
                head.appendChild(allBtn);
            }

            var list = document.createElement('ul');
            list.id = 'sc-list-' + kind;
            list.className = 'git-sc-list';
            rows.forEach(function(row) { list.appendChild(_scBuildRow(row, staged)); });
            list.hidden = !!_scState.collapsed[kind];
            heading.setAttribute('aria-expanded', String(!list.hidden));
            heading.addEventListener('click', function() {
                list.hidden = _scState.collapsed[kind] = !list.hidden;
                heading.setAttribute('aria-expanded', String(!list.hidden));
                try { sessionStorage.setItem(_scCollapseKey(), JSON.stringify(_scState.collapsed)); } catch (e) {}
            });
            section.addEventListener('keydown', function(ev) {
                if (!list.hidden && (ev.metaKey || ev.ctrlKey) && ev.key.toLowerCase() === 'a') {
                    _scSetSelection(kind, _scRows(kind).map(row => row.path));
                } else if (ev.key === 'Escape' && _scSelectedRows(kind).length) {
                    if (ev.target.closest('.git-sc-selection')) heading.focus();
                    _scSetSelection(kind, []);
                } else {
                    return;
                }
                ev.preventDefault();
                ev.stopPropagation();
            });
            section.append(head, _scBuildSelectionTools(kind), list);
            return section;
        }

        function _scRenderLists() {
            var host = document.getElementById('scLists');
            if (!host) return;
            var active = document.activeElement;
            var focusedSection = host.contains(active) ? active.closest('.git-sc-section')?.dataset.kind : '';
            var focusedPath = focusedSection && active.closest('.git-sc-row')?.dataset.path;
            var focusedControl = focusedSection && active.dataset.scFocus;
            host.innerHTML = '';

            if (_scState.error) {
                var err = document.createElement('p');
                err.className = 'git-sc-empty is-error';
                err.textContent = _scState.error;
                host.appendChild(err);
                return;
            }
            var data = _scState.data;
            if (data && data.is_git_repo === false) {
                var empty = document.createElement('p');
                empty.className = 'git-sc-empty';
                empty.textContent = 'This folder has no Git history. Open a scene’s History to see local save backups.';
                host.appendChild(empty);
                return;
            }
            if (!data) {
                var loading = document.createElement('p');
                loading.className = 'git-sc-empty';
                loading.textContent = 'Checking changes\u2026';
                host.appendChild(loading);
                return;
            }
            var staged = Array.isArray(data.staged) ? data.staged : [];
            var changes = Array.isArray(data.changes) ? data.changes : [];
            var selected = _scSelectedRows(_scState.selection.kind);
            _scState.selection.paths = new Set(selected.map(row => row.path));
            if (staged.length === 0 && changes.length === 0) {
                var empty = document.createElement('p');
                empty.className = 'git-sc-empty';
                empty.textContent = data.unborn ? 'No files to commit yet.' : 'No uncommitted changes.';
                host.appendChild(empty);
                return;
            }
            if (staged.length > 0) {
                host.appendChild(_scBuildSection('Staged Changes', staged, true));
            }
            if (changes.length > 0) {
                host.appendChild(_scBuildSection('Changes', changes, false));
            }
            _scSyncSelection();
            if (focusedSection) {
                var section = host.querySelector('.git-sc-section[data-kind="' + focusedSection + '"]');
                var scope = focusedPath ? section?.querySelector('.git-sc-row[data-path="' + CSS.escape(focusedPath) + '"]') : section;
                var target = focusedControl && scope?.querySelector('[data-sc-focus="' + focusedControl + '"]');
                if (target && !target.closest('[hidden]') && !target.disabled) target.focus({preventScroll: true});
                else (section || host).querySelector('.git-sc-section-title')?.focus({preventScroll: true});
            }
        }

        function refreshSourceControl(options) {
            options = options || {};
            if (window.PROSEVIEW_STATIC || typeof IS_GIT_REPO === 'undefined' || !IS_GIT_REPO) return Promise.resolve(null);
            // Hold background refreshes while Confirm discard is armed so a
            // window focus event doesn't reset the button mid-confirmation.
            if (!options.force && !options.manual && _scHasActiveConfirm()) {
                _scState.deferredRefresh = true;
                if (!_scState.deferredTimer) {
                    _scState.deferredTimer = setTimeout(function() {
                        _scState.deferredTimer = null;
                        _scFlushDeferredRefresh();
                    }, 8500);
                }
                return Promise.resolve(null);
            }
            _scState.deferredRefresh = false;
            var seq = ++_scState.seq;
            _scState.loading = true;
            var refreshBtn = options.manual ? document.getElementById('sidebarScRefreshBtn') : null;
            var refreshProg = (refreshBtn && typeof pvProgressButton === 'function')
                ? pvProgressButton(refreshBtn, {iconOnly: true})
                : null;
            var startedAt = Date.now();
            if (refreshProg) {
                refreshProg.running('', {ariaLabel: 'Refreshing local Git status\u2026'});
            }
            return fetch('/api/git/status', {headers: pvHeaders(), cache: 'no-store'})
                .then(function(r) { return r.json(); })
                .then(function(data) {
                    if (seq !== _scState.seq) {
                        if (refreshProg) refreshProg.reset();
                        return null;
                    }
                    _scState.loading = false;
                    if (!data || !data.ok) {
                        _scState.error = (data && data.error) || 'Could not read Git status.';
                        _scState.data = null;
                        _scUpdateBadges(0);
                    } else if (!data.is_git_repo) {
                        _scState.error = '';
                        _scState.data = data;
                        _scUpdateBadges(0);
                    } else {
                        _scState.error = '';
                        _scState.data = data;
                        _scUpdateBadges(data.count || 0);
                    }
                    scUpdateUnsavedBanner();
                    _scSyncControls();
                    // Re-check before replacing the DOM in case Confirm discard
                    // was armed while this status fetch was already in flight.
                    if (!options.force && !options.manual && _scHasActiveConfirm()) {
                        _scState.deferredRefresh = true;
                        if (!_scState.deferredTimer) {
                            _scState.deferredTimer = setTimeout(function() {
                                _scState.deferredTimer = null;
                                _scFlushDeferredRefresh();
                            }, 8500);
                        }
                        if (refreshProg) refreshProg.reset();
                        return data;
                    }
                    _scRenderLists();
                    _scSyncDiffPage();
                    if (options.manual && typeof sidebarShowToast === 'function' && !_scState.error) {
                        sidebarShowToast('Source Control refreshed.');
                    }
                    if (refreshProg) {
                        if (_scState.error) {
                            refreshProg.reset();
                        } else {
                            var reduced = typeof pvReducedMotion === 'function' && pvReducedMotion();
                            var minSpin = reduced ? 0 : Math.max(0, 240 - (Date.now() - startedAt));
                            setTimeout(function() {
                                if (refreshBtn._pvProgState) {
                                    refreshProg.ready('', {ariaLabel: 'Git status refreshed', holdMs: 850});
                                }
                            }, minSpin);
                        }
                    }
                    return data;
                })
                .catch(function() {
                    if (refreshProg) refreshProg.reset();
                    if (seq !== _scState.seq) return null;
                    _scState.loading = false;
                    _scState.error = 'Could not reach Proseview to read Git status.';
                    _scRenderLists();
                    return null;
                });
        }

        function scScheduleRefresh(delay) {
            if (window.PROSEVIEW_STATIC || typeof IS_GIT_REPO === 'undefined' || !IS_GIT_REPO) return;
            if (_scState.refreshTimer) clearTimeout(_scState.refreshTimer);
            _scState.refreshTimer = setTimeout(function() {
                _scState.refreshTimer = null;
                refreshSourceControl();
            }, delay || 250);
        }

        function _scRunCommit(push) {
            var ta = document.getElementById('scCommitMsg');
            var commitBtn = document.getElementById('scCommitBtn');
            var msg = ta ? ta.value.trim() : '';
            if (!msg || _scState.busy) return;
            _scCloseCommitMenu(false);
            _scState.busy = true;
            _scSetFeedback('', '');
            var prog = typeof pvProgressButton === 'function' ? pvProgressButton(commitBtn) : null;
            if (prog) prog.running('Committing\u2026');
            _scSyncControls();

            // Always commit first so Commit & Push surfaces genuine two-phase feedback
            // (Committing… -> Pushing…) without jumping the spinner rotation.
            _scPost('/api/git/commit', {message: msg, push: false}).then(function(res) {
                if (!res.ok) {
                    _scState.busy = false;
                    if (prog) prog.reset();
                    _scSetFeedback(res.error || 'Commit failed.', 'error');
                    _scSyncControls();
                    // Refresh so files staged before a hook rejection show up
                    // under Staged Changes and Commit updates to Commit staged.
                    refreshSourceControl({force: true});
                    return;
                }
                if (ta) {
                    ta.value = '';
                    _scSaveDraft('');
                    _scGrowTextarea();
                }
                if (!push) {
                    _scState.busy = false;
                    _scSetFeedback('', '');
                    if (typeof sidebarShowToast === 'function') sidebarShowToast('Committed.');
                    if (prog) prog.ready('Committed', {holdMs: 900, onDone: _scSyncControls});
                    else _scSyncControls();
                    refreshSourceControl({force: true});
                    return;
                }
                if (prog) prog.running('Pushing\u2026');
                _scPost('/api/git/push', {}).then(function(pushRes) {
                    _scState.busy = false;
                    if (!pushRes.ok) {
                        if (prog) prog.reset();
                        _scSetFeedback(pushRes.error || 'Committed, but push failed.', 'error');
                        _scSyncControls();
                        refreshSourceControl({force: true});
                        return;
                    }
                    _scSetFeedback('', '');
                    if (typeof sidebarShowToast === 'function') sidebarShowToast('Committed and pushed.');
                    if (prog) prog.ready('Pushed', {holdMs: 900, onDone: _scSyncControls});
                    else _scSyncControls();
                    refreshSourceControl({force: true});
                });
            });
        }

        function _scRunRemote(action, button, running, done) {
            if (_scState.busy) return;
            _scState.busy = true;
            _scSetFeedback('', '');
            var prog = typeof pvProgressButton === 'function' ? pvProgressButton(button) : null;
            if (prog) prog.running(running);
            _scSyncControls();
            _scPost('/api/git/' + action, {}).then(function(res) {
                _scState.busy = false;
                if (!res.ok) {
                    if (prog) prog.reset();
                    _scSetFeedback(res.error || 'Git ' + action + ' failed.', 'error');
                    _scSyncControls();
                    return;
                }
                _scSetFeedback('', '');
                if (typeof sidebarShowToast === 'function') sidebarShowToast(done + '.');
                if (prog) prog.ready(done, {holdMs: 900, onDone: _scSyncControls});
                else _scSyncControls();
                refreshSourceControl({force: true});
            });
        }

        function _scEl(tag, cls, text) {
            var node = document.createElement(tag);
            if (cls) node.className = cls;
            if (text !== undefined && text !== null) node.textContent = text;
            return node;
        }

        function _scActiveSmartAgent() {
            var avail = _scState.smartAgents.filter(function(a) { return a.available; }).map(function(a) { return a.id; });
            if (_scState.smartModelPrefs.agent && (!avail.length || avail.indexOf(_scState.smartModelPrefs.agent) >= 0)) {
                return _scState.smartModelPrefs.agent;
            }
            if (avail.length) return avail[0];
            return _scState.smartModelPrefs.agent || 'codex';
        }

        function _scSmartAgentLabel(agentId) {
            var id = agentId || _scActiveSmartAgent();
            var hit = _scState.smartAgents.find(function(a) { return a.id === id; });
            if (hit && hit.label) return hit.label;
            return typeof discussAgentLabel === 'function' ? discussAgentLabel(id) : (id === 'claude' ? 'Claude' : id === 'agy' ? 'Agy' : 'Codex');
        }

        function _scSmartModelSelection(agentId) {
            var id = agentId || _scActiveSmartAgent();
            var entry = (_scState.smartModelPrefs.models && _scState.smartModelPrefs.models[id]) || {};
            return {model: entry.model || '', effort: entry.effort || ''};
        }

        function _scSmartCatalog(agentId) {
            var id = agentId || _scActiveSmartAgent();
            if (typeof _discussModelCatalogs === 'object' && _discussModelCatalogs && _discussModelCatalogs[id]) {
                return _discussModelCatalogs[id];
            }
            return _scState.smartCatalogs[id] || null;
        }

        function _scSmartModelSummary() {
            var agent = _scActiveSmartAgent();
            var agentLabel = _scSmartAgentLabel(agent);
            var catalog = _scSmartCatalog(agent);
            var sel = _scSmartModelSelection(agent);
            var fallback = (catalog && catalog.default) || {};
            var row = (catalog && typeof discussModelRow === 'function') ? discussModelRow(catalog, sel.model) : null;
            var modelLabel = sel.model
                ? ((row && row.label) || sel.model)
                : (fallback.label || fallback.model || 'Default');
            var effort = sel.effort || (sel.model ? ((row && row.default_effort) || '') : (fallback.effort || ''));
            return {
                agent: agent,
                agentLabel: agentLabel,
                model: sel.model,
                effort: sel.effort,
                modelLabel: modelLabel,
                resolvedEffort: effort,
                compact: agentLabel + ' \u00b7 ' + modelLabel + (effort ? ' \u00b7 ' + effort : ''),
            };
        }

        function _scLoadSmartAgents() {
            if (!_scAiEnabled()) return Promise.resolve([]);
            if (_scState.smartAgentsLoaded) return Promise.resolve(_scState.smartAgents);
            if (_scState.smartAgentsLoading) return _scState.smartAgentsLoading;
            _scState.smartAgentsLoading = _scPost('/api/discuss/agents', {}).then(function(res) {
                _scState.smartAgentsLoading = null;
                if (res && Array.isArray(res.agents)) {
                    _scState.smartAgents = res.agents;
                    _scState.smartAgentsLoaded = true;
                    _scRenderModelChip();
                    if (_scState.smartPickerOpen) _scRenderModelPicker();
                    _scLoadSmartModelCatalog(_scActiveSmartAgent());
                }
                return _scState.smartAgents;
            }).catch(function() {
                _scState.smartAgentsLoading = null;
                return [];
            });
            return _scState.smartAgentsLoading;
        }

        function _scLoadSmartModelCatalog(agentId) {
            var agent = agentId || _scActiveSmartAgent();
            var cached = _scSmartCatalog(agent);
            if (cached) {
                _scRenderModelChip();
                if (_scState.smartPickerOpen) _scRenderModelPicker();
                return Promise.resolve(cached);
            }
            return _scPost('/api/discuss/models', {agent: agent}).then(function(data) {
                var cat = (data && data.ok && data.catalog) ? data.catalog : null;
                if (cat) {
                    _scState.smartCatalogs[agent] = cat;
                    if (typeof _discussModelCatalogs === 'object' && _discussModelCatalogs) {
                        _discussModelCatalogs[agent] = cat;
                    }
                }
                if (agent === _scActiveSmartAgent()) {
                    _scRenderModelChip();
                    if (_scState.smartPickerOpen) _scRenderModelPicker();
                }
                return cat;
            }).catch(function() { return null; });
        }

        function _scRenderAgentSwitch() {
            var sw = document.getElementById('scAgentSwitch');
            if (!sw) return;
            var current = _scActiveSmartAgent();
            sw.querySelectorAll('[data-sc-agent]').forEach(function(btn) {
                var id = btn.dataset.scAgent;
                var info = _scState.smartAgents.find(function(a) { return a.id === id; });
                var available = info ? !!info.available : true;
                var active = id === current;
                btn.disabled = !available;
                btn.classList.toggle('is-active', active);
                btn.setAttribute('aria-pressed', active ? 'true' : 'false');
                btn.title = available ? _scSmartAgentLabel(id) : _scSmartAgentLabel(id) + ' is not configured';
            });
        }

        function _scRenderModelChip() {
            var chip = document.getElementById('scModelChip');
            var agentEl = document.getElementById('scModelAgentName');
            var modelEl = document.getElementById('scModelLabel');
            var effSep = document.getElementById('scModelEffortSep');
            var effEl = document.getElementById('scModelEffort');
            if (!chip || !agentEl || !modelEl) return;
            var info = _scSmartModelSummary();
            agentEl.textContent = info.agentLabel;
            modelEl.textContent = info.modelLabel;
            if (effSep && effEl) {
                effSep.hidden = !info.resolvedEffort;
                effEl.hidden = !info.resolvedEffort;
                effEl.textContent = info.resolvedEffort || '';
            }
            chip.disabled = _scState.busy;
            chip.setAttribute('aria-label', 'Smart Commit model: ' + info.compact + '. Change');
            _scRenderAgentSwitch();
        }

        function _scChooseSmartAgent(agentId) {
            var info = _scState.smartAgents.find(function(a) { return a.id === agentId; });
            if (info && !info.available) return;
            _scState.smartModelPrefs.agent = agentId;
            _scState.smartModelNote = '';
            _scSaveSmartPrefs();
            _scRenderModelChip();
            _scRenderModelPicker();
            _scLoadSmartModelCatalog(agentId);
        }

        function _scChooseSmartModel(modelId) {
            var agent = _scActiveSmartAgent();
            var catalog = _scSmartCatalog(agent);
            if (!catalog) return;
            if (!modelId) {
                _scState.smartModelPrefs.models[agent] = {model: '', effort: ''};
                _scState.smartModelNote = '';
                _scSaveSmartPrefs();
                _scRenderModelChip();
                _scRenderModelPicker();
                return;
            }
            var cur = _scSmartModelSelection(agent);
            var ladder = typeof discussModelEfforts === 'function' ? discussModelEfforts(catalog, modelId) : [];
            var effort = cur.effort || (catalog.default && catalog.default.effort) || '';
            var supported = ladder.some(function(entry) { return entry.id === effort; });
            var note = '';
            if (!effort) {
                effort = '';
            } else if (!supported) {
                var wanted = effort;
                effort = ladder.length ? ladder[ladder.length - 1].id : '';
                var row = typeof discussModelRow === 'function' ? discussModelRow(catalog, modelId) : null;
                note = wanted + ' is not available on ' + ((row && row.label) || modelId) + (effort ? ' \u2014 using ' + effort + '.' : '.');
            }
            _scState.smartModelPrefs.models[agent] = {model: modelId, effort: effort};
            _scState.smartModelNote = note;
            _scSaveSmartPrefs();
            _scRenderModelChip();
            _scRenderModelPicker();
        }

        function _scChooseSmartEffort(effortId) {
            var agent = _scActiveSmartAgent();
            var cur = _scSmartModelSelection(agent);
            if (!cur.model) return;
            _scState.smartModelPrefs.models[agent] = {model: cur.model, effort: effortId};
            _scState.smartModelNote = '';
            _scSaveSmartPrefs();
            _scRenderModelChip();
            _scRenderModelPicker();
        }

        function _scRenderModelPicker() {
            var agent = _scActiveSmartAgent();
            var catalog = _scSmartCatalog(agent);
            var list = document.getElementById('scModelList');
            var efforts = document.getElementById('scModelEfforts');
            var desc = document.getElementById('scModelEffortDesc');
            var foot = document.getElementById('scModelFoot');
            _scRenderAgentSwitch();
            if (!list || !efforts) return;
            if (!catalog || typeof renderChatModelOptions !== 'function') {
                list.replaceChildren(_scEl('p', 'discuss-model-foot', 'Loading models for ' + _scSmartAgentLabel(agent) + '\u2026'));
                efforts.replaceChildren();
                if (desc) desc.textContent = '';
                if (foot) foot.textContent = '';
                return;
            }
            renderChatModelOptions({
                catalog: catalog,
                selection: _scSmartModelSelection(agent),
                agentLabel: _scSmartAgentLabel(agent),
                list: list,
                efforts: efforts,
                description: desc,
                foot: foot,
                chooseModel: _scChooseSmartModel,
                chooseEffort: _scChooseSmartEffort,
                note: _scState.smartModelNote,
                footNote: _scSmartModelSelection(agent).model
                    ? 'Saved for Smart Commit.'
                    : 'Uses ' + _scSmartAgentLabel(agent) + '\u2019s own configuration.',
            });
        }

        function _scToggleModelPicker() {
            if (_scState.smartPickerOpen) {
                _scCloseModelPicker(false);
                return;
            }
            var picker = document.getElementById('scModelPicker');
            var chip = document.getElementById('scModelChip');
            if (!picker || !chip || chip.disabled) return;
            _scCloseAllMenus(false);
            _scState.smartModelNote = '';
            _scState.smartPickerOpen = true;
            picker.hidden = false;
            chip.setAttribute('aria-expanded', 'true');
            _scRenderModelPicker();
            _scLoadSmartAgents().then(function() {
                if (_scState.smartPickerOpen) _scLoadSmartModelCatalog(_scActiveSmartAgent());
            });
        }

        function _scCanPushNow(data) {
            return !!(data && data.is_git_repo && !data.unborn && data.upstream && !(data.behind > 0));
        }

        function _scSyncSmartControls() {
            if (!_scAiEnabled()) return;
            var data = _scState.data;
            var inProgress = !!(data && data.in_progress);
            var stagedCount = data && Array.isArray(data.staged) ? data.staged.length : 0;
            var changeCount = data && Array.isArray(data.changes) ? data.changes.length : 0;
            var totalCount = stagedCount + changeCount;
            var draftBtn = document.getElementById('scDraftBtn');
            var smartBtn = document.getElementById('scSmartBtn');
            var smartLabel = document.getElementById('scSmartBtnLabel');
            var smartMenuBtn = document.getElementById('scSmartMenuBtn');
            var stagedItem = document.getElementById('scSmartModeStagedItem');
            var stagedSub = document.getElementById('scSmartModeStagedSub');
            var pushSub = document.getElementById('scSmartModePushSub');
            var reviewToggle = document.getElementById('scSmartReviewToggle');

            if (pushSub) {
                if (!data || _scCanPushNow(data)) {
                    pushSub.textContent = 'Group dirty files, commit & push';
                } else if (data.behind > 0) {
                    pushSub.textContent = 'Branch is behind upstream (commits locally)';
                } else {
                    pushSub.textContent = 'No upstream branch (commits locally)';
                }
            }

            if (draftBtn) {
                draftBtn.disabled = _scState.busy || inProgress || totalCount === 0;
            }
            if (_scState.smartMode === 'staged' && stagedCount === 0 && !data) {
                // Keep saved preference until status arrives.
            } else if (_scState.smartMode === 'staged' && stagedCount === 0) {
                _scState.smartMode = 'group-push';
            }
            if (stagedItem && stagedSub) {
                stagedItem.disabled = stagedCount === 0;
                stagedSub.textContent = stagedCount > 0
                    ? 'Commit ' + stagedCount + ' staged ' + (stagedCount === 1 ? 'file' : 'files')
                    : 'Stage files first';
            }

            if (smartBtn && smartLabel) {
                var canPush = _scCanPushNow(data);
                if (_scState.smartMode === 'staged') {
                    smartLabel.textContent = stagedCount > 0 ? 'Smart commit staged (' + stagedCount + ')' : 'Smart commit staged';
                    smartBtn.disabled = _scState.busy || inProgress || stagedCount === 0;
                    smartBtn.dataset.tip = stagedCount > 0
                        ? 'Draft a commit message and commit ' + stagedCount + ' staged ' + (stagedCount === 1 ? 'file' : 'files')
                        : 'Stage files first to use Smart commit staged';
                } else if (_scState.smartMode === 'group') {
                    smartLabel.textContent = 'Smart commit';
                    smartBtn.disabled = _scState.busy || inProgress || totalCount === 0;
                    smartBtn.dataset.tip = totalCount > 0
                        ? 'Group dirty files into focused commits locally ($Git Commit)'
                        : 'No uncommitted changes to commit';
                } else {
                    smartLabel.textContent = (data && !canPush) ? 'Smart commit (local)' : 'Smart commit & push';
                    smartBtn.disabled = _scState.busy || inProgress || totalCount === 0;
                    smartBtn.dataset.tip = totalCount === 0
                        ? 'No uncommitted changes to commit'
                        : (data && !canPush)
                            ? 'Group dirty files and commit locally (cannot push right now)'
                            : 'Group dirty files into focused commits and push ($Git Commit)';
                }
            }
            if (smartMenuBtn) smartMenuBtn.disabled = _scState.busy || inProgress;

            document.querySelectorAll('#scSmartMenu [data-sc-smart-mode]').forEach(function(item) {
                var active = item.dataset.scSmartMode === _scState.smartMode;
                item.setAttribute('aria-checked', active ? 'true' : 'false');
                var chk = item.querySelector('.git-sc-menu-check');
                if (chk) chk.textContent = active ? '\u2713' : '';
            });
            if (reviewToggle) {
                reviewToggle.setAttribute('aria-checked', _scState.smartReview ? 'true' : 'false');
                var rchk = reviewToggle.querySelector('.git-sc-menu-check');
                if (rchk) rchk.textContent = _scState.smartReview ? '\u2713' : '';
            }
            if (_scState.busy && _scState.smartPickerOpen) _scCloseModelPicker(false);
            _scRenderModelChip();
        }

        function _scFindFileRow(relPath) {
            var data = _scState.data || {};
            var all = (data.staged || []).concat(data.changes || []);
            return all.find(function(r) { return r.path === relPath; }) || {
                path: relPath,
                title: relPath.split('/').pop(),
                status: 'M',
                openable: false,
            };
        }

        function _scSubjectOf(msg) {
            var lines = String(msg || '').split('\n');
            for (var i = 0; i < lines.length; i++) {
                if (lines[i].trim()) return lines[i].trim();
            }
            return '(empty commit message)';
        }

        function _scEndSmartRequest() {
            var request = _scState.smartRequest;
            if (!request) return;
            _scState.smartRequest = null;
            clearInterval(request.timer);
            if (request.controller) request.controller.abort();
        }

        function _scShowSmartProgress(event) {
            var request = _scState.smartRequest;
            if (!request || event.request_id !== request.id) return;
            var messages = {
                'starting-agent': 'Starting ' + request.info.agentLabel + '\u2026',
                planning: request.mode === 'staged'
                    ? 'Drafting a message for the staged changes\u2026'
                    : 'Grouping related changes and drafting messages\u2026',
                receiving: 'Receiving the agent\'s response\u2026',
                checking: 'Checking the proposed commits against the changed files\u2026',
            };
            var message = messages[event.stage];
            var status = document.getElementById('scSmartProgress');
            if (status && typeof message === 'string' && status.textContent !== message) {
                status.textContent = message;
            }
        }

        function _scPlanSummary(subject, paths) {
            var meta = _scEl('span', 'git-sc-plan-meta');
            var preview = paths.slice(0, 3).map(function(path) { return path.split('/').slice(-2).join('/'); }).join(', ');
            meta.append(
                _scEl('span', 'git-sc-plan-subject', subject),
                _scEl('span', 'git-sc-plan-sub', paths.length + (paths.length === 1 ? ' file \u00b7 ' : ' files \u00b7 ') + preview)
            );
            return meta;
        }

        function _scOpenPlanFileDiff(group, path, file) {
            var plan = _scState.smartPlan;
            var body = file.closest('.git-sc-smart-body');
            var previous = _diffPageIsOpen() && _diffPage.kind === 'plan' && _diffPage.planReturn;
            openDiffPage({
                kind: 'plan', path: path, staged: plan.staged,
                groupPaths: group.paths,
                planReturn: {
                    planId: plan.id,
                    groupId: group.id,
                    path: path,
                    routeIndex: previous ? previous.routeIndex : routeHistoryIndex,
                    offset: file.getBoundingClientRect().top - body.getBoundingClientRect().top,
                },
            });
        }

        function scReturnToPlanGroup(origin) {
            if (!_scState.smartPlan || _scState.smartPlan.id !== origin.planId) return;
            if (_scActiveMode() !== 'source-control' || document.documentElement.dataset.sidebar === 'closed') {
                setSidebarMode('source-control', {open: true});
            }
            requestAnimationFrame(function() {
                if (_scState.smartPlan?.id !== origin.planId || routeHistoryIndex !== origin.routeIndex) return;
                var body = document.querySelector('#scSmartCard:not([hidden]) .git-sc-smart-body');
                if (!body) return;
                var selector = '[data-sc-plan-path="' + CSS.escape(origin.path) + '"]';
                var group = body.querySelector('[data-sc-plan-group="' + CSS.escape(origin.groupId) + '"]');
                var file = body.querySelector(selector);
                if (file) group = file.closest('.git-sc-plan-group');
                if (!group) return;
                var toggle = group.querySelector('.git-sc-plan-toggle');
                if (toggle.getAttribute('aria-expanded') === 'false') toggle.click();
                var target = file || toggle;
                var bounds = target.getBoundingClientRect();
                var offset = Math.max(0, Math.min(origin.offset, body.clientHeight - bounds.height));
                body.scrollTop += bounds.top - body.getBoundingClientRect().top - offset;
                target.focus({preventScroll: true});
            });
        }

        function _scPlanGroup(group, onChange) {
            var reviewing = typeof onChange === 'function';
            var box = _scEl('div', 'git-sc-plan-group');
            box.dataset.scPlanGroup = group.id;
            var row = _scEl('div', 'git-sc-plan-row');
            var subject = _scSubjectOf(group.message);
            var summary = _scPlanSummary(subject, group.paths);
            var toggle = _scEl('button', 'git-sc-plan-toggle');
            toggle.type = 'button';
            var chevron = _scEl('span', 'git-sc-plan-chev', '\u25b8');
            chevron.setAttribute('aria-hidden', 'true');
            toggle.append(summary, chevron);

            var detail = _scEl('div', 'git-sc-plan-detail');
            function syncDisclosure() {
                box.classList.toggle('is-expanded', !!group.expanded);
                toggle.setAttribute('aria-expanded', String(!!group.expanded));
                detail.hidden = !group.expanded;
            }
            toggle.addEventListener('click', function() {
                group.expanded = !group.expanded;
                syncDisclosure();
            });
            syncDisclosure();

            var message = _scEl('textarea', 'git-sc-plan-textarea');
            message.value = group.message;
            message.readOnly = !reviewing;
            message.setAttribute('aria-label', 'Commit message for group');
            if (reviewing) {
                var include = _scEl('input', 'git-sc-plan-check');
                include.type = 'checkbox';
                include.checked = !!group.checked;
                include.setAttribute('aria-label', 'Include commit: ' + subject);
                box.classList.toggle('is-unchecked', !group.checked);
                include.addEventListener('change', function() {
                    group.checked = include.checked;
                    box.classList.toggle('is-unchecked', !group.checked);
                    onChange();
                });
                message.addEventListener('input', function() {
                    group.message = message.value;
                    group.subject = _scSubjectOf(message.value);
                    summary.firstElementChild.textContent = group.subject;
                    include.setAttribute('aria-label', 'Include commit: ' + group.subject);
                    onChange();
                });
                row.appendChild(include);
            }
            row.appendChild(toggle);

            var files = _scEl('ul', 'git-sc-plan-files');
            group.paths.forEach(function(path) {
                var item = _scEl('li');
                var file = _scEl('button', 'git-sc-plan-file git-sc-plan-file-btn');
                file.type = 'button';
                file.title = 'Open diff for ' + path;
                file.setAttribute('aria-label', file.title);
                file.dataset.scPlanPath = path;
                var fileRow = _scFindFileRow(path);
                var status = String(fileRow.status || 'M');
                file.append(
                    _scEl('span', 'git-sc-plan-file-path', path),
                    _scEl('span', 'git-sc-row-status is-' + status.toLowerCase(), status)
                );
                file.addEventListener('click', function() { _scOpenPlanFileDiff(group, path, file); });
                item.appendChild(file);
                files.appendChild(item);
            });
            detail.append(
                _scEl('span', 'git-sc-plan-label', 'Commit message'), message,
                _scEl('span', 'git-sc-plan-label', 'Files (' + group.paths.length + ')'), files
            );
            box.append(row, detail);
            return box;
        }

        function _scShowSmartGroup(request, group) {
            var preview = document.getElementById('scSmartPreview');
            if (!preview) return;
            request.previewGroups.set(group.id, group);
            preview.appendChild(_scPlanGroup(group));
            if (preview.childElementCount === 1) {
                Array.from(preview.parentElement.querySelectorAll('.git-sc-smart-skel-group')).slice(1)
                    .forEach(function(placeholder) { placeholder.remove(); });
            }
        }

        async function _scReadSmartPlan(response, request) {
            if (!(response.headers.get('Content-Type') || '').includes('application/x-ndjson')) {
                return response.json().catch(function() { return {ok: false, error: 'Request failed (' + response.status + ').'}; });
            }
            var reader = response.body.getReader();
            var decoder = new TextDecoder();
            var pending = '';
            try {
                while (_scState.smartRequest === request) {
                    var chunk = await reader.read();
                    if (chunk.done || _scState.smartRequest !== request) break;
                    pending += decoder.decode(chunk.value, {stream: true});
                    var lines = pending.split('\n');
                    pending = lines.pop();
                    for (var line of lines) {
                        var event = JSON.parse(line);
                        if (event.type === 'result') return event.result;
                        if (event.type === 'progress') {
                            _scShowSmartProgress({request_id: request.id, stage: event.stage});
                        } else if (event.type === 'group') {
                            _scShowSmartGroup(request, event);
                        }
                    }
                }
            } finally {
                reader.releaseLock();
            }
            return {ok: false, error: 'The connection closed before the full commit plan was ready.'};
        }

        function _scCancelSmartFlow() {
            _scEndSmartRequest();
            _scState.smartPlan = null;
            _scState.busy = false;
            _scState.smartExecutingPush = false;
            _scState.smartPhase = 'idle';
            _scState.smartGroups = [];
            _scState.smartExecItems = [];
            _scState.smartExecPushState = '';
            _scState.smartExecPushError = '';
            _scRenderSmartCard();
            _scSyncControls();
        }

        function _scOpenRefineInChat() {
            if (typeof openDiscuss !== 'function') return;
            var info = _scSmartModelSummary();
            var lines = ['$git_commit Please help me refine this commit plan before I commit:'];
            _scState.smartGroups.forEach(function(g, idx) {
                lines.push('');
                lines.push((idx + 1) + '. ' + _scSubjectOf(g.message));
                lines.push('   Files: ' + g.paths.join(', '));
            });
            if (typeof _discussAgent !== 'undefined' && typeof DISCUSS_AGENTS !== 'undefined'
                && DISCUSS_AGENTS.indexOf(info.agent) >= 0 && _discussAgent !== info.agent) {
                if (typeof _saveDiscussAgentLocal === 'function') _saveDiscussAgentLocal();
                if (typeof _discussSkillsLoaded !== 'undefined') _discussSkillsLoaded = false;
                if (typeof _discussSkillsLoading !== 'undefined') _discussSkillsLoading = null;
                if (typeof _discussSkills !== 'undefined') _discussSkills = [];
                _discussAgent = info.agent;
                if (typeof DISCUSS_AGENT_KEY !== 'undefined') {
                    try { localStorage.setItem(DISCUSS_AGENT_KEY, info.agent); } catch (e) {}
                }
                if (typeof _applyDiscussAgentLabels === 'function') _applyDiscussAgentLabels();
            }
            openDiscuss(document.getElementById('scSmartCard'), {
                prefill: lines.join('\n'),
                prefillMode: 'replace',
            });
        }

        function _scRenderSmartCard() {
            var card = document.getElementById('scSmartCard');
            if (!card) return;
            card.replaceChildren();
            if (_scState.smartPhase === 'idle') {
                card.hidden = true;
                return;
            }
            card.hidden = false;

            function makeHead(titleText, withSparkle, buttons) {
                var head = _scEl('div', 'git-sc-smart-head');
                var title = _scEl('span', 'git-sc-smart-title');
                if (withSparkle) {
                    var icon = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
                    icon.setAttribute('class', 'git-sc-sparkle');
                    icon.setAttribute('width', '12');
                    icon.setAttribute('height', '12');
                    icon.setAttribute('viewBox', '0 0 24 24');
                    icon.setAttribute('fill', 'currentColor');
                    icon.setAttribute('aria-hidden', 'true');
                    var path = document.createElementNS('http://www.w3.org/2000/svg', 'path');
                    path.setAttribute('d', 'M12 2l2.1 6.4L20.5 10l-6.4 2.1L12 18.5l-2.1-6.4L3.5 10l6.4-1.6L12 2z');
                    icon.appendChild(path);
                    title.appendChild(icon);
                }
                title.appendChild(_scEl('span', '', titleText));
                head.appendChild(title);
                var actions = _scEl('div', 'git-sc-smart-head-actions');
                (buttons || []).forEach(function(b) { actions.appendChild(b); });
                head.appendChild(actions);
                return head;
            }

            function dismissBtn(label) {
                var btn = _scEl('button', 'git-sc-smart-link', label || 'Cancel');
                btn.type = 'button';
                btn.addEventListener('click', _scCancelSmartFlow);
                return btn;
            }

            if (_scState.smartPhase === 'unsaved-guard') {
                var unsaved = _scUnsavedTarget();
                card.appendChild(makeHead('Unsaved edits detected', false, [dismissBtn('Cancel')]));
                var uBody = _scEl('div', 'git-sc-smart-body');
                uBody.appendChild(_scEl('p', 'git-sc-smart-note',
                    (unsaved ? unsaved.label : 'An open file') + ' has unsaved edits in Proseview. Save them before grouping changes so your latest draft is included.'));
                card.appendChild(uBody);
                var uFoot = _scEl('div', 'git-sc-smart-foot');
                var saveGo = _scEl('button', 'git-sc-smart-primary', 'Save & continue');
                saveGo.type = 'button';
                saveGo.addEventListener('click', function() {
                    saveGo.disabled = true;
                    var proceed = function() {
                        refreshSourceControl({force: true}).then(function() { _scBeginSmartAnalyze(); });
                    };
                    if (unsaved && unsaved.kind === 'scene' && typeof saveSceneEdit === 'function') {
                        saveSceneEdit(proceed, false);
                    } else if (unsaved && unsaved.kind === 'file' && typeof saveFileEdit === 'function') {
                        saveFileEdit(false, proceed);
                    } else {
                        proceed();
                    }
                });
                var skipGo = _scEl('button', 'git-sc-smart-secondary', 'Skip unsaved');
                skipGo.type = 'button';
                skipGo.addEventListener('click', function() { _scBeginSmartAnalyze(); });
                uFoot.append(saveGo, skipGo);
                card.appendChild(uFoot);
                return;
            }

            if (_scState.smartPhase === 'analyzing') {
                var data = _scState.data || {};
                var request = _scState.smartRequest;
                var staged = request.mode === 'staged';
                var scopeCount = staged
                    ? (data.staged || []).length
                    : (typeof data.count === 'number'
                        ? data.count
                        : (data.staged || []).length + (data.changes || []).length);
                card.appendChild(makeHead(
                    (staged ? 'Reviewing ' + scopeCount + ' staged ' : 'Grouping ' + scopeCount + ' changed ')
                        + (scopeCount === 1 ? 'file' : 'files') + '\u2026',
                    true,
                    [dismissBtn('Cancel')]
                ));
                var aBody = _scEl('div', 'git-sc-smart-body');
                var status = _scEl('p', 'git-sc-smart-status', 'Reading file changes\u2026');
                status.id = 'scSmartProgress';
                var meta = _scEl('div', 'git-sc-smart-progress-meta');
                var elapsed = _scEl('span', 'git-sc-smart-elapsed', '0:00');
                elapsed.id = 'scSmartElapsed';
                elapsed.setAttribute('aria-hidden', 'true');
                meta.append(_scEl('p', 'git-sc-smart-note', 'Using ' + request.info.compact), elapsed);
                aBody.append(status, meta);
                if (request.review) {
                    var preview = _scEl('section', 'git-sc-smart-preview');
                    preview.id = 'scSmartPreview';
                    preview.setAttribute('aria-label', 'Proposed commit groups');
                    aBody.appendChild(preview);
                }
                [86, 72, 58].forEach(function(w) {
                    var grp = _scEl('div', 'git-sc-smart-skel-group');
                    grp.setAttribute('aria-hidden', 'true');
                    var l1 = _scEl('div', 'git-sc-smart-skel-line');
                    l1.style.width = w + '%';
                    var l2 = _scEl('div', 'git-sc-smart-skel-line');
                    l2.style.width = Math.max(40, w - 28) + '%';
                    l2.style.height = '7px';
                    grp.append(l1, l2);
                    aBody.appendChild(grp);
                });
                card.appendChild(aBody);
                return;
            }

            if (_scState.smartPhase === 'plan') {
                var regen = _scEl('button', 'git-sc-smart-link', '\u21bb');
                regen.type = 'button';
                regen.title = 'Regenerate commit plan';
                regen.setAttribute('aria-label', 'Regenerate commit plan');
                regen.addEventListener('click', function() { _scBeginSmartAnalyze(true); });
                card.appendChild(makeHead('Commit plan (' + _scState.smartGroups.length + ')', true, [regen, dismissBtn('Cancel')]));

                var pBody = _scEl('div', 'git-sc-smart-body');
                var stData = _scState.data || {};
                var wantsPush = _scState.smartMode === 'group-push';
                var canPush = _scCanPushNow(stData);
                var willPushNow = wantsPush && canPush;
                var branchSuffix = (stData.branch && stData.branch !== 'DETACHED') ? ' (' + stData.branch + ')' : '';
                var runBtn = _scEl('button', 'git-sc-smart-primary');
                var selected;

                function updateRunButton() {
                    selected = _scState.smartGroups.filter(function(g) { return g.checked && String(g.message || '').trim(); });
                    runBtn.disabled = selected.length === 0;
                    runBtn.textContent = selected.length === 0
                        ? 'Select a group'
                        : willPushNow
                            ? 'Commit ' + selected.length + ' & Push' + branchSuffix
                            : 'Commit ' + selected.length;
                }

                if (wantsPush && !canPush) {
                    var why = stData.behind > 0
                        ? 'Branch is behind ' + stData.upstream + ' \u2014 will commit locally without pushing.'
                        : !stData.upstream
                            ? 'No upstream branch \u2014 will commit locally without pushing.'
                            : 'Will commit locally without pushing.';
                    pBody.appendChild(_scEl('div', 'git-sc-smart-info', why));
                }

                _scState.smartGroups.forEach(function(g) {
                    pBody.appendChild(_scPlanGroup(g, updateRunButton));
                });
                card.appendChild(pBody);

                var pFoot = _scEl('div', 'git-sc-smart-foot');
                runBtn.type = 'button';
                updateRunButton();
                runBtn.addEventListener('click', function() {
                    _scExecuteSmartPlan(selected, willPushNow, _scState.smartMode === 'staged');
                });
                pFoot.appendChild(runBtn);
                if (typeof openDiscuss === 'function') {
                    var chatBtn = _scEl('button', 'git-sc-smart-secondary', 'Refine in chat');
                    chatBtn.type = 'button';
                    chatBtn.addEventListener('click', _scOpenRefineInChat);
                    pFoot.appendChild(chatBtn);
                }
                card.appendChild(pFoot);
                return;
            }

            // executing | error | push-error | done
            var doneCount = _scState.smartExecItems.filter(function(x) { return x.status === 'done'; }).length;
            var totalCount = _scState.smartExecItems.length;
            var headTitle = _scState.smartPhase === 'executing'
                ? (_scState.smartExecPushState === 'running'
                    ? 'Pushing to remote\u2026'
                    : 'Committing ' + Math.min(doneCount + 1, totalCount) + ' of ' + totalCount + '\u2026')
                : _scState.smartPhase === 'error'
                    ? 'Paused on commit error'
                    : _scState.smartPhase === 'push-error'
                        ? 'Committed, push failed'
                        : (_scState.smartExecPushState === 'done' ? 'Committed & pushed' : 'Committed locally');

            card.appendChild(makeHead(
                headTitle,
                false,
                _scState.smartPhase === 'executing' ? [] : [dismissBtn('Dismiss')]
            ));

            var eBody = _scEl('div', 'git-sc-smart-body');
            _scState.smartExecItems.forEach(function(item) {
                var row = _scEl('div', 'git-sc-exec-row');
                var top = _scEl('div', 'git-sc-exec-top');
                var icon = _scEl('span', 'git-sc-exec-icon');
                if (item.status === 'done') { icon.classList.add('is-done'); icon.textContent = '\u2713'; }
                else if (item.status === 'fail') { icon.classList.add('is-fail'); icon.textContent = '\u2715'; }
                else if (item.status === 'running') { icon.appendChild(_scEl('span', 'git-sc-exec-spinner')); }
                else { icon.classList.add('is-pending'); icon.textContent = '\u25cb'; }
                top.append(icon, _scEl('span', 'git-sc-exec-subject', _scSubjectOf(item.message)));
                if (item.hash) top.appendChild(_scEl('span', 'git-sc-exec-hash', item.hash));
                row.appendChild(top);
                if (item.error) row.appendChild(_scEl('div', 'git-sc-exec-error', item.error));
                eBody.appendChild(row);
            });

            if (_scState.smartExecPushState) {
                var pRow = _scEl('div', 'git-sc-exec-push');
                var pIcon = _scEl('span', 'git-sc-exec-icon');
                if (_scState.smartExecPushState === 'running') pIcon.appendChild(_scEl('span', 'git-sc-exec-spinner'));
                else if (_scState.smartExecPushState === 'done') { pIcon.classList.add('is-done'); pIcon.textContent = '\u2713'; }
                else if (_scState.smartExecPushState === 'error') { pIcon.classList.add('is-fail'); pIcon.textContent = '\u2715'; }
                else { pIcon.classList.add('is-pending'); pIcon.textContent = '\u2014'; }
                var pLabel = _scState.smartExecPushState === 'running'
                    ? 'Pushing ' + doneCount + (doneCount === 1 ? ' commit' : ' commits') + '\u2026'
                    : _scState.smartExecPushState === 'done'
                        ? 'Pushed to remote'
                        : _scState.smartExecPushState === 'error'
                            ? 'Push failed'
                            : 'Skipped push (no pushable upstream)';
                pRow.append(pIcon, _scEl('span', '', pLabel));
                eBody.appendChild(pRow);
                if (_scState.smartExecPushError) {
                    eBody.appendChild(_scEl('div', 'git-sc-exec-error', _scState.smartExecPushError));
                }
            }
            card.appendChild(eBody);

            if (_scState.smartPhase === 'error') {
                var rem = _scState.smartExecItems.filter(function(x) { return x.status !== 'done'; });
                var errFoot = _scEl('div', 'git-sc-smart-foot');
                var retryBtn = _scEl('button', 'git-sc-smart-primary', 'Retry remaining (' + rem.length + ')');
                retryBtn.type = 'button';
                retryBtn.addEventListener('click', function() {
                    rem.forEach(function(x) { x.status = 'pending'; x.error = ''; });
                    _scState.smartPhase = 'executing';
                    _scState.busy = true;
                    _scState.smartExecutingPush = _scState.smartExecWillPush;
                    _scRenderSmartCard();
                    _scSyncControls();
                    _scRunSmartQueue();
                });
                errFoot.append(retryBtn, dismissBtn('Dismiss'));
                card.appendChild(errFoot);
            } else if (_scState.smartPhase === 'push-error') {
                var peFoot = _scEl('div', 'git-sc-smart-foot');
                var retryPush = _scEl('button', 'git-sc-smart-primary', 'Retry push');
                retryPush.type = 'button';
                retryPush.addEventListener('click', function() { _scRunSmartPushStep(); });
                peFoot.append(retryPush, dismissBtn('Dismiss'));
                card.appendChild(peFoot);
            } else if (_scState.smartPhase === 'done') {
                var dFoot = _scEl('div', 'git-sc-smart-foot');
                var doneBtn = _scEl('button', 'git-sc-smart-secondary', 'Done');
                doneBtn.type = 'button';
                doneBtn.style.marginLeft = 'auto';
                doneBtn.addEventListener('click', _scCancelSmartFlow);
                dFoot.appendChild(doneBtn);
                card.appendChild(dFoot);
            }
        }

        function _scStartSmartCommit() {
            if (_scState.busy || !_scAiEnabled()) return;
            _scCloseAllMenus(false);
            _scSetFeedback('', '');
            var data = _scState.data;
            if (!data || !data.is_git_repo || data.in_progress) return;
            if (_scState.smartMode === 'staged' && !(data.staged || []).length) return;
            if ((data.staged || []).length + (data.changes || []).length === 0) return;

            if (_scUnsavedTarget()) {
                _scState.smartPhase = 'unsaved-guard';
                _scRenderSmartCard();
                return;
            }
            _scBeginSmartAnalyze(false);
        }

        function _scBeginSmartAnalyze(fromRegen) {
            _scEndSmartRequest();
            var info = _scSmartModelSummary();
            var request = {
                id: crypto.randomUUID ? crypto.randomUUID() : 'pv-' + Date.now() + '-' + Math.random().toString(36).slice(2),
                controller: typeof AbortController === 'function' ? new AbortController() : null,
                info: info,
                mode: _scState.smartMode === 'staged' ? 'staged' : 'group',
                review: fromRegen || _scState.smartReview,
                previewGroups: new Map(),
            };
            _scState.smartRequest = request;
            _scState.smartPlan = {id: request.id, staged: request.mode === 'staged'};
            _scState.busy = true;
            _scState.smartPhase = 'analyzing';
            _scSetFeedback('', '');
            _scRenderSmartCard();
            _scSyncControls();

            var elapsed = document.getElementById('scSmartElapsed');
            if (elapsed) {
                var started = performance.now();
                request.timer = setInterval(function() {
                    elapsed.textContent = discussFormatDuration(performance.now() - started);
                }, 1000);
            }
            fetch('/api/git/smart-plan', {
                method: 'POST',
                headers: request.review ? Object.assign(pvHeaders(), {Accept: 'application/x-ndjson'}) : pvHeaders(),
                signal: request.controller ? request.controller.signal : undefined,
                body: JSON.stringify({
                    client_request_id: request.id,
                    mode: request.mode,
                    agent: info.agent,
                    model: info.model,
                    effort: info.effort,
                }),
            }).then(function(r) {
                return _scReadSmartPlan(r, request);
            }).then(function(res) {
                if (_scState.smartRequest !== request) return;
                _scEndSmartRequest();
                _scState.busy = false;
                if (!res || !res.ok) {
                    _scState.smartPhase = 'idle';
                    _scSetFeedback((res && res.error) || 'Could not plan commits.', 'error');
                    _scRenderSmartCard();
                    _scSyncControls();
                    return;
                }
                _scState.smartGroups = (res.groups || []).map(function(g, idx) {
                    var id = g.id || ('grp-' + (idx + 1));
                    var paths = Array.isArray(g.paths) ? g.paths.slice() : [];
                    var proposed = request.previewGroups.get(id);
                    var keepOpen = proposed && proposed.expanded && proposed.paths.length === paths.length
                        && proposed.paths.every(function(path, i) { return path === paths[i]; });
                    return {
                        id: id,
                        paths: paths,
                        subject: g.subject || _scSubjectOf(g.message),
                        message: g.message || '',
                        checked: true,
                        expanded: !!keepOpen || res.groups.length === 1,
                    };
                });
                if (!request.review) {
                    var willPush = _scState.smartMode === 'group-push' && _scCanPushNow(_scState.data);
                    _scExecuteSmartPlan(_scState.smartGroups.slice(), willPush, _scState.smartMode === 'staged');
                    return;
                }
                _scState.smartPhase = 'plan';
                _scRenderSmartCard();
                _scSyncControls();
            }).catch(function(err) {
                if (_scState.smartRequest !== request) return;
                _scEndSmartRequest();
                _scState.busy = false;
                if (err && err.name === 'AbortError') return;
                _scState.smartPhase = 'idle';
                _scSetFeedback('Proseview could not be reached. Is it still running?', 'error');
                _scRenderSmartCard();
                _scSyncControls();
            });
        }

        function _scExecuteSmartPlan(groups, willPush, stagedOnly) {
            _scState.busy = true;
            _scState.smartPhase = 'executing';
            _scState.smartExecWillPush = !!willPush;
            _scState.smartExecutingPush = !!willPush;
            _scState.smartExecPushState = '';
            _scState.smartExecPushError = '';
            _scState.smartExecItems = groups.map(function(g) {
                return {
                    id: g.id,
                    paths: g.paths.slice(),
                    message: g.message,
                    stagedOnly: !!stagedOnly,
                    status: 'pending',
                    hash: '',
                    error: '',
                };
            });
            _scRenderSmartCard();
            _scSyncControls();
            _scRunSmartQueue();
        }

        function _scRunSmartQueue() {
            var idx = _scState.smartExecItems.findIndex(function(x) { return x.status === 'pending'; });
            if (idx < 0) {
                if (_scState.smartExecWillPush && _scCanPushNow(_scState.data)) {
                    _scRunSmartPushStep();
                } else {
                    _scState.smartExecutingPush = false;
                    _scState.smartExecPushState = _scState.smartExecWillPush ? 'skipped' : '';
                    _scState.busy = false;
                    _scState.smartPhase = 'done';
                    var cnt = _scState.smartExecItems.length;
                    if (typeof sidebarShowToast === 'function') {
                        sidebarShowToast('Created ' + cnt + (cnt === 1 ? ' local commit.' : ' local commits.'));
                    }
                    _scRenderSmartCard();
                    _scSyncControls();
                    refreshSourceControl({force: true});
                }
                return;
            }
            var item = _scState.smartExecItems[idx];
            item.status = 'running';
            _scRenderSmartCard();
            _scPost('/api/git/commit-group', {
                paths: item.paths,
                message: item.message,
                staged_only: !!item.stagedOnly,
            }).then(function(res) {
                if (!res || !res.ok) {
                    item.status = 'fail';
                    item.error = (res && res.error) || 'Commit failed.';
                    _scState.busy = false;
                    _scState.smartExecutingPush = false;
                    _scState.smartPhase = 'error';
                    _scRenderSmartCard();
                    _scSyncControls();
                    refreshSourceControl({force: true});
                    return;
                }
                item.status = 'done';
                item.hash = res.hash || '';
                _scRenderSmartCard();
                refreshSourceControl({force: true}).then(function() {
                    _scRunSmartQueue();
                });
            });
        }

        function _scRunSmartPushStep() {
            _scState.busy = true;
            _scState.smartExecutingPush = true;
            _scState.smartPhase = 'executing';
            _scState.smartExecPushState = 'running';
            _scState.smartExecPushError = '';
            _scRenderSmartCard();
            _scSyncControls();
            _scPost('/api/git/push', {}).then(function(res) {
                _scState.busy = false;
                _scState.smartExecutingPush = false;
                if (!res || !res.ok) {
                    _scState.smartExecPushState = 'error';
                    _scState.smartExecPushError = (res && res.error) || 'Push failed.';
                    _scState.smartPhase = 'push-error';
                    _scRenderSmartCard();
                    _scSyncControls();
                    refreshSourceControl({force: true});
                    return;
                }
                _scState.smartExecPushState = 'done';
                _scState.smartPhase = 'done';
                var n = _scState.smartExecItems.length;
                if (typeof sidebarShowToast === 'function') {
                    sidebarShowToast('Created ' + n + (n === 1 ? ' commit' : ' commits') + ' and pushed.');
                }
                _scRenderSmartCard();
                _scSyncControls();
                refreshSourceControl({force: true});
            });
        }

        function _scDraftCommitMessage() {
            if (_scState.busy || !_scAiEnabled()) return;
            var draftBtn = document.getElementById('scDraftBtn');
            var ta = document.getElementById('scCommitMsg');
            var info = _scSmartModelSummary();
            _scState.busy = true;
            _scSetFeedback('', '');
            if (draftBtn) draftBtn.classList.add('is-busy');
            _scSyncControls();
            _scPost('/api/git/smart-plan', {
                mode: 'draft',
                agent: info.agent,
                model: info.model,
                effort: info.effort,
            }).then(function(res) {
                _scState.busy = false;
                if (draftBtn) draftBtn.classList.remove('is-busy');
                if (!res || !res.ok || !res.message) {
                    _scSetFeedback((res && res.error) || 'Could not draft commit message.', 'error');
                    _scSyncControls();
                    return;
                }
                if (ta) {
                    ta.value = res.message;
                    _scSaveDraft(ta.value);
                    _scGrowTextarea();
                    if (typeof pvClearButtonProgress === 'function') {
                        var commitBtn = document.getElementById('scCommitBtn');
                        if (commitBtn) pvClearButtonProgress(commitBtn);
                    }
                    try { ta.focus({preventScroll: true}); } catch (e) {}
                }
                _scSyncControls();
                if (typeof sidebarShowToast === 'function') {
                    sidebarShowToast('Drafted commit message via ' + info.agentLabel + '.');
                }
            });
        }

        (function initSourceControl() {
            if (window.PROSEVIEW_STATIC || typeof IS_GIT_REPO === 'undefined' || !IS_GIT_REPO) return;

            _scLoadSmartPrefs();
            try { _scState.collapsed = JSON.parse(sessionStorage.getItem(_scCollapseKey())) || {}; } catch (e) {}
            var ta = document.getElementById('scCommitMsg');
            var commitBtn = document.getElementById('scCommitBtn');
            var menuBtn = document.getElementById('scCommitMenuBtn');
            var menu = document.getElementById('scCommitMenu');
            var pushBtn = document.getElementById('scPushBtn');
            var fetchBtn = document.getElementById('scFetchBtn');
            var draftBtn = document.getElementById('scDraftBtn');
            var smartBtn = document.getElementById('scSmartBtn');
            var smartMenuBtn = document.getElementById('scSmartMenuBtn');
            var smartMenu = document.getElementById('scSmartMenu');
            var reviewToggle = document.getElementById('scSmartReviewToggle');
            var editSkillBtn = document.getElementById('scSmartEditSkillBtn');
            var modelChip = document.getElementById('scModelChip');
            var agentSwitch = document.getElementById('scAgentSwitch');

            if (ta) {
                var savedDraft = _scLoadDraft();
                if (savedDraft) {
                    ta.value = savedDraft;
                    _scGrowTextarea();
                }
                ta.addEventListener('input', function() {
                    if (commitBtn && commitBtn.classList.contains('is-ready') && !_scState.busy && typeof pvClearButtonProgress === 'function') {
                        pvClearButtonProgress(commitBtn);
                    }
                    _scSaveDraft(ta.value);
                    _scGrowTextarea();
                    _scSyncControls();
                });
                ta.addEventListener('keydown', function(ev) {
                    if (ev.key === 'Enter' && (ev.metaKey || ev.ctrlKey)) {
                        ev.preventDefault();
                        _scRunCommit(_scState.commitMode === 'commit-push');
                    }
                });
            }
            if (commitBtn) {
                commitBtn.addEventListener('click', function() {
                    _scRunCommit(_scState.commitMode === 'commit-push');
                });
            }
            if (pushBtn) {
                pushBtn.addEventListener('click', function() { _scRunRemote('push', pushBtn, 'Pushing\u2026', 'Pushed'); });
            }
            if (fetchBtn) {
                fetchBtn.addEventListener('click', function() { _scRunRemote('fetch', fetchBtn, 'Fetching\u2026', 'Fetched'); });
            }
            if (draftBtn) {
                draftBtn.addEventListener('click', _scDraftCommitMessage);
            }
            if (smartBtn) {
                smartBtn.addEventListener('click', _scStartSmartCommit);
            }
            if (smartMenuBtn && smartMenu) {
                smartMenuBtn.addEventListener('click', function(ev) {
                    ev.stopPropagation();
                    var open = !smartMenu.hidden;
                    _scCloseAllMenus(false);
                    if (!open) {
                        smartMenu.hidden = false;
                        smartMenuBtn.setAttribute('aria-expanded', 'true');
                        var first = smartMenu.querySelector('button:not(:disabled)');
                        if (first) setTimeout(function() { try { first.focus({preventScroll: true}); } catch (e) {} }, 0);
                    }
                });
                smartMenu.addEventListener('click', function(ev) {
                    var modeItem = ev.target.closest('[data-sc-smart-mode]');
                    if (modeItem && !modeItem.disabled) {
                        _scState.smartMode = modeItem.dataset.scSmartMode;
                        _scSaveSmartPrefs();
                        _scCloseSmartMenu(false);
                        _scSyncSmartControls();
                        return;
                    }
                });
            }
            if (reviewToggle) {
                reviewToggle.addEventListener('click', function(ev) {
                    ev.stopPropagation();
                    _scState.smartReview = !_scState.smartReview;
                    _scSaveSmartPrefs();
                    _scSyncSmartControls();
                    if (typeof sidebarShowToast === 'function') {
                        sidebarShowToast(_scState.smartReview ? 'Plan review enabled.' : '1-click Smart Commit enabled.');
                    }
                });
            }
            if (editSkillBtn) {
                editSkillBtn.addEventListener('click', function() {
                    _scCloseSmartMenu(false);
                    if (typeof openDiscussSettings === 'function') {
                        openDiscussSettings();
                        var attempts = 0;
                        var focusSkill = function() {
                            var row = document.querySelector('[data-skill-id="git_commit"]');
                            if (row) {
                                var det = row.closest('details');
                                if (det) det.open = true;
                                if (typeof row.scrollIntoView === 'function') row.scrollIntoView({block: 'center'});
                                var input = row.querySelector('textarea');
                                if (input) {
                                    try { input.focus({preventScroll: true}); } catch (e) {}
                                }
                                return;
                            }
                            if (++attempts < 10) setTimeout(focusSkill, 100);
                        };
                        setTimeout(focusSkill, 100);
                    }
                });
            }
            if (modelChip) {
                modelChip.addEventListener('click', function(ev) {
                    ev.stopPropagation();
                    _scToggleModelPicker();
                });
            }
            if (agentSwitch) {
                agentSwitch.addEventListener('click', function(ev) {
                    var btn = ev.target.closest('[data-sc-agent]');
                    if (!btn || btn.disabled) return;
                    _scChooseSmartAgent(btn.dataset.scAgent);
                });
            }
            if (menuBtn && menu) {
                menuBtn.addEventListener('click', function(ev) {
                    ev.stopPropagation();
                    var open = !menu.hidden;
                    _scCloseAllMenus(false);
                    if (!open) {
                        menu.hidden = false;
                        menuBtn.setAttribute('aria-expanded', 'true');
                        var first = menu.querySelector('[role="menuitem"]');
                        if (first) setTimeout(function() { try { first.focus({preventScroll: true}); } catch (e) {} }, 0);
                    }
                });
                menu.addEventListener('click', function(ev) {
                    var item = ev.target.closest('[data-sc-commit-mode]');
                    if (!item) return;
                    _scState.commitMode = item.dataset.scCommitMode;
                    _scCloseCommitMenu(false);
                    _scSyncControls();
                    _scRunCommit(_scState.commitMode === 'commit-push');
                });
            }
            document.addEventListener('click', function(ev) {
                if (menu && !menu.hidden && !ev.target.closest('#scCommitWrap')) _scCloseCommitMenu(false);
                if (smartMenu && !smartMenu.hidden && !ev.target.closest('#scSmartWrap')) _scCloseSmartMenu(false);
                if (_scState.smartPickerOpen && !ev.target.closest('#scModelWrap')) _scCloseModelPicker(false);
            });
            document.addEventListener('keydown', function(ev) {
                if (ev.key !== 'Escape') return;
                if (menu && !menu.hidden) {
                    ev.preventDefault();
                    ev.stopPropagation();
                    _scCloseCommitMenu(true);
                } else if (smartMenu && !smartMenu.hidden) {
                    ev.preventDefault();
                    ev.stopPropagation();
                    _scCloseSmartMenu(true);
                } else if (_scState.smartPickerOpen) {
                    ev.preventDefault();
                    ev.stopPropagation();
                    _scCloseModelPicker(true);
                }
            }, true);

            var savedMode = 'files';
            try { savedMode = localStorage.getItem('proseview-sidebar-mode') || 'files'; } catch (e) {}
            if (savedMode === 'source-control') {
                setSidebarMode('source-control', {open: false, persist: false});
            } else {
                refreshSourceControl();
            }
            if (_scAiEnabled()) {
                _scSyncSmartControls();
            }

            window.addEventListener('focus', function() { scScheduleRefresh(200); });
            document.addEventListener('pointerdown', function() {
                if (_scState.deferredRefresh) setTimeout(_scFlushDeferredRefresh, 50);
            });
            document.addEventListener('keydown', function(ev) {
                if (ev.key === 'Escape' && _scState.deferredRefresh) setTimeout(_scFlushDeferredRefresh, 50);
            });
        })();
