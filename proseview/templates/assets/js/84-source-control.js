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
            commitMode: 'commit', // 'commit' | 'commit-push'
            refreshTimer: null,
            deferredRefresh: false,
            deferredTimer: null,
            seq: 0,
        };

        function _scDraftKey() {
            return 'proseview-sc-commit-msg:' + (typeof repoRoot !== 'undefined' ? repoRoot : '');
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
            var footer = document.getElementById('sidebarFooter');
            var scPanel = document.getElementById('sidebarSourceControl');
            var collapseBtn = document.getElementById('sidebarCollapseAllBtn');
            var createWrap = document.getElementById('sidebarCreateWrap');
            var refreshBtn = document.getElementById('sidebarScRefreshBtn');
            var sidebar = document.getElementById('repoSidebar');

            if (title) title.textContent = isSc ? 'Source Control' : 'Files';
            if (sidebar) sidebar.setAttribute('aria-label', isSc ? 'Source Control' : 'Repository files');
            if (tree) tree.hidden = isSc;
            if (footer) footer.hidden = isSc;
            if (scPanel) scPanel.hidden = !isSc;
            if (collapseBtn) collapseBtn.hidden = isSc;
            if (createWrap) createWrap.hidden = isSc;
            if (refreshBtn) refreshBtn.hidden = !isSc;

            document.querySelectorAll('[data-sidebar-switch]').forEach(function(tab) {
                var active = tab.dataset.sidebarSwitch === mode;
                tab.setAttribute('aria-selected', active ? 'true' : 'false');
                tab.classList.toggle('is-active', active);
            });

            if (!isSc) _scCloseCommitMenu(false);
            if (typeof sidebarCloseMenus === 'function') sidebarCloseMenus(false);

            if (options.open) {
                setSidebarOpen(true);
            } else if (typeof syncSidebarInteractiveState === 'function') {
                syncSidebarInteractiveState();
            }

            if (isSc && !window.PROSEVIEW_STATIC && typeof IS_GIT_REPO !== 'undefined' && IS_GIT_REPO) {
                scUpdateUnsavedBanner();
                refreshSourceControl();
                if (options.focus) {
                    var msg = document.getElementById('scCommitMsg');
                    if (msg) setTimeout(function() { try { msg.focus({preventScroll: true}); } catch (e) {} }, 0);
                }
            }
        }

        function toggleSidebarMode(mode) {
            if (mode !== 'source-control') mode = 'files';
            var closed = document.documentElement.dataset.sidebar === 'closed';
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
            if (view === 'scene' && typeof _pmEditMode !== 'undefined' && _pmEditMode && typeof _pmDirty !== 'undefined' && _pmDirty && typeof curIdx !== 'undefined' && curIdx >= 0 && paths[curIdx]) {
                var sPath = paths[curIdx];
                var prefix = (typeof manuscriptSubdir === 'string' && manuscriptSubdir && manuscriptSubdir !== '.')
                    ? manuscriptSubdir.replace(/\/+$/, '') + '/'
                    : '';
                var repoPath = prefix && !sPath.startsWith(prefix) ? prefix + sPath : sPath;
                var m = (typeof meta !== 'undefined' && meta[sPath]) || {};
                return {
                    kind: 'scene',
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
                    if (unsaved.kind === 'scene' && typeof saveSceneEdit === 'function') {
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
            if (commitBtn) {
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
                pushBtn.hidden = true;
                syncNote.hidden = true;
                if (data && data.is_git_repo && !data.unborn) {
                    if (!data.upstream) {
                        syncNote.textContent = 'No upstream branch.';
                        syncNote.hidden = false;
                    } else if (data.behind > 0) {
                        syncNote.textContent = 'Behind ' + data.upstream + ' by ' + data.behind + '. Pull in a terminal.';
                        syncNote.hidden = false;
                    } else if (data.ahead > 0) {
                        var commitsWord = data.ahead === 1 ? 'local commit' : 'local commits';
                        var pushTip = data.ahead + ' ' + commitsWord + ' ahead of ' + data.upstream + ' waiting to be pushed';
                        pushBtn.textContent = 'Push (' + data.ahead + '\u2191)';
                        pushBtn.classList.add('has-tip');
                        pushBtn.dataset.tip = pushTip;
                        pushBtn.setAttribute('data-tip-always', '');
                        pushBtn.setAttribute('data-tip-fast', '');
                        pushBtn.setAttribute('aria-description', pushTip);
                        pushBtn.disabled = _scState.busy || inProgress;
                        pushBtn.hidden = false;
                    }
                }
            }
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
            if (!row) return;
            var unsaved = _scUnsavedTarget();
            if (unsaved && unsaved.repoPath === row.path) {
                if (typeof sidebarShowToast === 'function') {
                    sidebarShowToast('Save or close unsaved edits in ' + unsaved.label + ' before discarding.', true);
                }
                return;
            }
            var runDiscard = function() {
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
                    if (row.scene_path) _scenesChangedOnDisk[row.scene_path] = true;
                    var view = document.documentElement.dataset.view || '';
                    if (res.action === 'trashed' && view === 'file') {
                        var titleEl = document.getElementById('filePreviewTitle');
                        if (titleEl && titleEl.textContent.trim() === row.path) {
                            if (typeof repoFileByPath !== 'undefined') delete repoFileByPath[row.path];
                            if (typeof openWorkView === 'function') openWorkView('overview');
                        }
                    } else if (typeof refreshContent === 'function') {
                        var changed = row.scene_path ? [row.scene_path, row.path] : [row.path];
                        refreshContent(changed);
                    }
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

        function _scStageAction(endpoint, payload, onDone) {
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

        // Every changed file in the order the panel lists them, so the diff can
        // step through them.
        function _scDiffFiles(row, staged) {
            var data = _scState.data || {};
            var all = (data.staged || []).map(function(r) { return {row: r, staged: true}; })
                .concat((data.changes || []).map(function(r) { return {row: r, staged: false}; }));
            var index = all.findIndex(function(f) { return f.row.path === row.path && f.staged === !!staged; });
            if (index < 0) return null;
            return {
                index: index,
                total: all.length,
                go: function(i) { if (all[i]) _scOpenDiff(all[i].row, all[i].staged); },
            };
        }

        function _scOpenDiff(row, staged) {
            if (row) openDiffPage({kind: staged ? 'staged' : 'changes', path: row.path});
        }

        function _scDiffUrl(target) {
            return location.origin + location.pathname + location.search + '#/diff/' + encodeURIComponent(_diffPageKey(target));
        }

        function _scDiffRow(path, staged) {
            var rows = (_scState.data && (staged ? _scState.data.staged : _scState.data.changes)) || [];
            return rows.find(function(r) { return r.path === path; }) || null;
        }

        // The diff page's own file, which a reload or a link opens before the
        // panel has asked Git anything.
        function scShowDiffPage(path, staged) {
            var show = function() {
                if (!_diffPage || _diffPage.path !== path || (_diffPage.kind === 'staged') !== staged) return;
                var row = _scDiffRow(path, staged);
                if (row) _scShowDiff(row, staged);
                else showDiffPageNote(path.split('/').pop(), staged ? 'This file has nothing staged now.' : 'This file has no uncommitted changes now.');
                _scMarkOpenRow();
            };
            if (_scState.data) show();
            else {
                showDiffPageNote(path.split('/').pop(), 'Loading\u2026');
                refreshSourceControl().then(show);
            }
        }

        function _scMarkOpenRow() {
            var open = typeof _diffPageIsOpen === 'function' && _diffPageIsOpen() ? _diffPage : null;
            document.querySelectorAll('#scLists .git-sc-row').forEach(function(li) {
                var on = !!open && li.dataset.path === open.path && li.dataset.kind === open.kind;
                li.classList.toggle('is-open', on);
                li.querySelector('.git-sc-row-main').setAttribute('aria-current', on ? 'true' : 'false');
            });
        }

        // The panel's files changed: the open diff's "File 2 of 5" follows, and
        // a file that left the list says so.
        function _scSyncDiffPage() {
            _scMarkOpenRow();
            if (typeof _diffPageIsOpen !== 'function' || !_diffPageIsOpen() || _diffPage.kind === 'history' || !_scState.data) return;
            var staged = _diffPage.kind === 'staged';
            var row = _scDiffRow(_diffPage.path, staged);
            if (!row || !_diffShown) scShowDiffPage(_diffPage.path, staged);
            else _syncDiffFileNav(_scDiffFiles(row, staged));
        }

        // Staged, unstaged or discarded: on to the next file in the same list.
        function _scDiffAdvance(row, staged) {
            var rows = (_scState.data && (staged ? _scState.data.staged : _scState.data.changes)) || [];
            var at = rows.findIndex(function(r) { return r.path === row.path; });
            var next = rows[at + 1] || rows[at - 1] || null;
            return function() {
                if (!_diffPageIsOpen() || _diffPage.path !== row.path) return;
                if (next) _scOpenDiff(next, staged);
                else closeDiffModal();
            };
        }

        function _scShowDiff(row, staged) {
            var inProgress = !!(_scState.data && _scState.data.in_progress);
            currentDiffReopen = function() { scShowDiffPage(row.path, staged); };
            currentDiffScene = null;
            currentDiffTs = null;

            var subtitle = staged
                ? row.path + ' (staged for the next commit)'
                : row.path + ' (since your last commit)';
            if (row.orig_path) subtitle = row.orig_path + ' \u2192 ' + row.path + ' (staged rename)';

            var actions = [];
            if (row.openable) {
                actions.push({
                    label: 'Open',
                    className: 'git-sc-diff-btn',
                    onClick: function() { _scOpenEntry(row); },
                });
            }
            if (staged) {
                actions.push({
                    label: 'Unstage',
                    className: 'git-sc-diff-btn',
                    disabled: inProgress,
                    onClick: function() {
                        _scStageAction('/api/git/unstage', {paths: _scUnstagePaths(row)}, _scDiffAdvance(row, staged));
                    },
                });
            } else {
                actions.push({
                    label: 'Stage',
                    className: 'git-sc-diff-btn',
                    disabled: inProgress,
                    onClick: function() {
                        _scStageAction('/api/git/stage', {paths: [row.path]}, _scDiffAdvance(row, staged));
                    },
                });
                actions.push({
                    label: 'Discard',
                    className: 'git-sc-diff-btn is-danger',
                    disabled: inProgress,
                    title: row.status === 'U' ? 'Moves this untracked file to .proseview/trash/' : 'Backs up your changes before restoring',
                    onClick: function(btn) {
                        _scHandleDiscard(row, btn, _scDiffAdvance(row, staged));
                    },
                });
            }

            _showDiffModal({
                title: row.title || row.path,
                subtitle: subtitle,
                page: true,
                scene: row.scene_path || '',
                // What is staged is changed by unstaging it, not piece by piece.
                can: {take: !staged && !inProgress && row.status === 'M', edit: !staged && !!row.openable},
                files: _scDiffFiles(row, staged),
                actions: actions,
                load: function() {
                    var params = new URLSearchParams({path: row.path, staged: staged ? '1' : '0', ...diffViewOptions()});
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
            btn.addEventListener('click', function(ev) {
                ev.stopPropagation();
                onClick(btn);
            });
            return btn;
        }

        function _scOpenContextMenu(row, staged, inProgress, anchor, point) {
            var menu = document.getElementById('sidebarContextMenu');
            if (!menu || typeof sidebarCloseMenus !== 'function' || typeof sidebarMenuButton !== 'function') return;
            sidebarCloseMenus(false);
            _scCloseCommitMenu(false);
            if (typeof _sidebarMenuReturnFocus !== 'undefined') _sidebarMenuReturnFocus = anchor;
            menu.innerHTML = '';

            menu.appendChild(sidebarMenuButton('Open changes', 'sc-open-diff', function() {
                _scOpenDiff(row, staged);
            }));
            menu.appendChild(sidebarMenuButton('Open changes in new tab', 'sc-open-diff-new-tab', function() {
                window.open(_scDiffUrl({kind: staged ? 'staged' : 'changes', path: row.path}), '_blank', 'noopener');
            }));
            if (row.openable) {
                menu.appendChild(sidebarMenuButton('Open file', 'sc-open-file', function() {
                    _scOpenEntry(row);
                }));
            }
            menu.appendChild(document.createElement('hr'));

            if (staged) {
                var unstageItem = sidebarMenuButton('Unstage changes', 'sc-unstage', function() {
                    _scStageAction('/api/git/unstage', {paths: _scUnstagePaths(row)});
                });
                unstageItem.disabled = !!inProgress;
                menu.appendChild(unstageItem);
            } else {
                var stageItem = sidebarMenuButton('Stage changes', 'sc-stage', function() {
                    _scStageAction('/api/git/stage', {paths: [row.path]});
                });
                stageItem.disabled = !!inProgress;
                menu.appendChild(stageItem);

                var isUntracked = row.status === 'U';
                var discardItem = document.createElement('button');
                discardItem.type = 'button';
                discardItem.role = 'menuitem';
                discardItem.dataset.action = 'sc-discard';
                discardItem.textContent = isUntracked ? 'Move to trash\u2026' : 'Discard changes\u2026';
                discardItem.disabled = !!inProgress;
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

        function _scBuildRow(row, staged, inProgress) {
            var li = document.createElement('li');
            li.className = 'git-sc-row';
            li.dataset.path = row.path;
            li.dataset.kind = staged ? 'staged' : 'changes';

            var main = document.createElement('button');
            main.type = 'button';
            main.className = 'git-sc-row-main has-tip';
            main.dataset.tip = row.path + '\nClick to view diff \u00b7 Right-click for actions';
            main.setAttribute('data-tip-always', '');
            main.addEventListener('click', function() { _scOpenDiff(row, staged); });
            li.addEventListener('contextmenu', function(ev) {
                ev.preventDefault();
                ev.stopPropagation();
                _scOpenContextMenu(row, staged, inProgress, main, {x: ev.clientX, y: ev.clientY});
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
                }, {title: 'Unstage file (keeps your edits)', disabled: inProgress}));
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
                        disabled: inProgress,
                    }
                ));
                actions.appendChild(_scIconBtn('Stage ' + row.title, '+', function() {
                    _scStageAction('/api/git/stage', {paths: [row.path]});
                }, {title: 'Stage file for next commit', disabled: inProgress}));
            }

            li.append(main, actions);
            return li;
        }

        function _scBuildSection(label, rows, staged, inProgress) {
            var section = document.createElement('section');
            section.className = 'git-sc-section';
            var head = document.createElement('div');
            head.className = 'git-sc-section-head';
            var heading = document.createElement('span');
            heading.className = 'git-sc-section-title has-tip';
            heading.dataset.tip = staged ? 'Files included in your next commit' : 'Modified or untracked files not yet staged';
            heading.setAttribute('data-tip-always', '');
            heading.textContent = label + ' ';
            var count = document.createElement('span');
            count.className = 'git-sc-section-count';
            count.textContent = String(rows.length);
            heading.appendChild(count);
            head.appendChild(heading);

            if (rows.length > 0) {
                var allBtn = document.createElement('button');
                allBtn.type = 'button';
                allBtn.className = 'git-sc-section-action has-tip';
                allBtn.textContent = staged ? 'Unstage all' : 'Stage all';
                allBtn.dataset.tip = staged ? 'Remove all files from Staged Changes (keeps your edits)' : 'Stage all changed files for the next commit';
                allBtn.setAttribute('data-tip-always', '');
                allBtn.setAttribute('data-tip-fast', '');
                allBtn.disabled = inProgress || _scState.busy;
                allBtn.addEventListener('click', function() {
                    _scStageAction(staged ? '/api/git/unstage' : '/api/git/stage', {all: true});
                });
                head.appendChild(allBtn);
            }

            var list = document.createElement('ul');
            list.className = 'git-sc-list';
            rows.forEach(function(row) { list.appendChild(_scBuildRow(row, staged, inProgress)); });
            section.append(head, list);
            return section;
        }

        function _scRenderLists() {
            var host = document.getElementById('scLists');
            if (!host) return;
            host.innerHTML = '';

            if (_scState.error) {
                var err = document.createElement('p');
                err.className = 'git-sc-empty is-error';
                err.textContent = _scState.error;
                host.appendChild(err);
                return;
            }
            var data = _scState.data;
            if (!data) {
                var loading = document.createElement('p');
                loading.className = 'git-sc-empty';
                loading.textContent = 'Checking changes\u2026';
                host.appendChild(loading);
                return;
            }
            var staged = Array.isArray(data.staged) ? data.staged : [];
            var changes = Array.isArray(data.changes) ? data.changes : [];
            if (staged.length === 0 && changes.length === 0) {
                var empty = document.createElement('p');
                empty.className = 'git-sc-empty';
                empty.textContent = data.unborn ? 'No files to commit yet.' : 'No uncommitted changes.';
                host.appendChild(empty);
                return;
            }
            var inProgress = !!data.in_progress;
            if (staged.length > 0) {
                host.appendChild(_scBuildSection('Staged Changes', staged, true, inProgress));
            }
            if (changes.length > 0) {
                host.appendChild(_scBuildSection('Changes', changes, false, inProgress));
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
            return fetch('/api/git/status', {headers: pvHeaders(), cache: 'no-store'})
                .then(function(r) { return r.json(); })
                .then(function(data) {
                    if (seq !== _scState.seq) return null;
                    _scState.loading = false;
                    if (!data || !data.ok) {
                        _scState.error = (data && data.error) || 'Could not read Git status.';
                        _scState.data = null;
                        _scUpdateBadges(0);
                    } else if (!data.is_git_repo) {
                        _scState.error = 'This book is not a Git repository.';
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
                        return data;
                    }
                    _scRenderLists();
                    _scSyncDiffPage();
                    if (options.manual && typeof sidebarShowToast === 'function' && !_scState.error) {
                        sidebarShowToast('Source Control refreshed.');
                    }
                    return data;
                })
                .catch(function() {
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
            var msg = ta ? ta.value.trim() : '';
            if (!msg || _scState.busy) return;
            _scCloseCommitMenu(false);
            _scState.busy = true;
            _scSetFeedback('', '');
            _scSyncControls();

            _scPost('/api/git/commit', {message: msg, push: !!push}).then(function(res) {
                _scState.busy = false;
                if (!res.ok) {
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
                if (push && !res.pushed) {
                    _scSetFeedback(res.push_error || 'Committed, but push failed.', 'error');
                    refreshSourceControl({force: true});
                    return;
                }
                _scSetFeedback('', '');
                if (typeof sidebarShowToast === 'function') {
                    sidebarShowToast(res.pushed ? 'Committed and pushed.' : 'Committed.');
                }
                refreshSourceControl({force: true});
            });
        }

        function _scRunPush() {
            if (_scState.busy) return;
            _scState.busy = true;
            _scSetFeedback('', '');
            _scSyncControls();
            _scPost('/api/git/push', {}).then(function(res) {
                _scState.busy = false;
                if (!res.ok) {
                    _scSetFeedback(res.error || 'Push failed.', 'error');
                    _scSyncControls();
                    return;
                }
                _scSetFeedback('', '');
                if (typeof sidebarShowToast === 'function') sidebarShowToast('Pushed.');
                refreshSourceControl({force: true});
            });
        }

        (function initSourceControl() {
            if (window.PROSEVIEW_STATIC || typeof IS_GIT_REPO === 'undefined' || !IS_GIT_REPO) return;

            var ta = document.getElementById('scCommitMsg');
            var commitBtn = document.getElementById('scCommitBtn');
            var menuBtn = document.getElementById('scCommitMenuBtn');
            var menu = document.getElementById('scCommitMenu');
            var pushBtn = document.getElementById('scPushBtn');

            if (ta) {
                var savedDraft = _scLoadDraft();
                if (savedDraft) {
                    ta.value = savedDraft;
                    _scGrowTextarea();
                }
                ta.addEventListener('input', function() {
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
                pushBtn.addEventListener('click', _scRunPush);
            }
            if (menuBtn && menu) {
                menuBtn.addEventListener('click', function(ev) {
                    ev.stopPropagation();
                    var open = !menu.hidden;
                    menu.hidden = open;
                    menuBtn.setAttribute('aria-expanded', open ? 'false' : 'true');
                    if (!open) {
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
                document.addEventListener('click', function(ev) {
                    if (!menu.hidden && !ev.target.closest('.git-sc-commit-wrap')) _scCloseCommitMenu(false);
                });
                document.addEventListener('keydown', function(ev) {
                    if (ev.key === 'Escape' && !menu.hidden) {
                        ev.preventDefault();
                        ev.stopPropagation();
                        _scCloseCommitMenu(true);
                    }
                }, true);
            }

            var savedMode = 'files';
            try { savedMode = localStorage.getItem('proseview-sidebar-mode') || 'files'; } catch (e) {}
            if (savedMode === 'source-control') {
                setSidebarMode('source-control', {open: false, persist: false});
            } else {
                refreshSourceControl();
            }

            window.addEventListener('focus', function() { scScheduleRefresh(200); });
            document.addEventListener('pointerdown', function() {
                if (_scState.deferredRefresh) setTimeout(_scFlushDeferredRefresh, 50);
            });
            document.addEventListener('keydown', function(ev) {
                if (ev.key === 'Escape' && _scState.deferredRefresh) setTimeout(_scFlushDeferredRefresh, 50);
            });
        })();
