        // ── Conversation history drop-down, archive, fork, edit and resend ──
        // History is an anchored drop-down with search rather than a modal.
        // Archiving hides a conversation (it can be restored from the
        // drop-down); removing one only takes it off Proseview's list, and the
        // agent keeps its own copy either way.
        var _discussHistoryRows = [];
        var _discussHistoryShowArchived = false;
        var _discussHistoryActive = -1;
        var _discussHistoryInline = null; // {threadId, kind: 'rename'|'archive'|'remove'}
        var _discussHistoryLoadToken = 0;
        var _discussEditing = null; // {key, text, start, end, error, busy}

        var DISCUSS_ICON = {
            history: document.getElementById('discussHistory').innerHTML,
            newConversation: document.getElementById('discussNewConversation').innerHTML,
            rename: '<svg viewBox="0 0 24 24" aria-hidden="true" focusable="false"><path d="M4 20h4L18.5 9.5a2.1 2.1 0 0 0-4-4L4 16z"/><path d="m13.5 6.5 4 4"/></svg>',
            export: '<svg viewBox="0 0 24 24" aria-hidden="true" focusable="false"><path d="M12 4v11"/><path d="m7.5 10.5 4.5 4.5 4.5-4.5"/><path d="M5 20h14"/></svg>',
            archive: '<svg viewBox="0 0 24 24" aria-hidden="true" focusable="false"><rect x="3" y="4" width="18" height="4.5" rx="1"/><path d="M5 8.5V18a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8.5"/><path d="M10 12.5h4"/></svg>',
            restore: '<svg viewBox="0 0 24 24" aria-hidden="true" focusable="false"><path d="M3 12a9 9 0 1 0 3-6.7L3 8"/><path d="M3 3v5h5"/></svg>',
            remove: '<svg viewBox="0 0 24 24" aria-hidden="true" focusable="false"><path d="M4 7h16"/><path d="M10 11v6M14 11v6"/><path d="M6 7l1 12a2 2 0 0 0 2 2h6a2 2 0 0 0 2-2l1-12"/><path d="M9 7V4h6v3"/></svg>',
            fork: '<svg viewBox="0 0 24 24" aria-hidden="true" focusable="false"><circle cx="12" cy="18" r="2.5"/><circle cx="6" cy="6" r="2.5"/><circle cx="18" cy="6" r="2.5"/><path d="M18 8.5v1.5a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2V8.5"/><path d="M12 12v3.5"/></svg>',
            plan: '<svg viewBox="0 0 24 24" aria-hidden="true" focusable="false"><rect x="5" y="4" width="14" height="17" rx="2"/><path d="M9 4V3h6v1"/><path d="M9 11h6M9 15h4"/></svg>',
            edit: '<svg viewBox="0 0 24 24" aria-hidden="true" focusable="false"><path d="M21.2 6.8a2.8 2.8 0 0 0-4-4L3.8 16.2a2 2 0 0 0-.5.8L2 21.4a.5.5 0 0 0 .6.6L7 20.7a2 2 0 0 0 .8-.5z"/><path d="m15 5 4 4"/></svg>'
        };

        function discussHistoryApi(threadId, action, body) {
            // Set before asking: the event stream can show the opened conversation
            // first. It never joins a plan by itself (lazy/plans.js).
            if (action === 'open') window._discussLastOpened = threadId;
            return discussApi('/api/discuss/conversations/' + encodeURIComponent(_discussConversationId)
                + '/history/' + encodeURIComponent(threadId) + '/' + action, body || {});
        }

        function discussAnnounce(text) {
            var node = document.getElementById('discussAnnouncement');
            if (node) node.textContent = text;
        }

        function discussRelativeTime(seconds) {
            if (!seconds) return '';
            var then = new Date(seconds * 1000);
            var diff = (Date.now() - then.getTime()) / 1000;
            if (diff < 60) return 'now';
            if (diff < 3600) return Math.floor(diff / 60) + 'm';
            if (diff < 86400) return Math.floor(diff / 3600) + 'h';
            if (diff < 7 * 86400) return then.toLocaleDateString(undefined, {weekday: 'short'});
            return then.toLocaleDateString(undefined, {month: 'short', day: 'numeric'});
        }

        function discussHistoryGroupLabel(seconds) {
            if (!seconds) return 'Older';
            var then = new Date(seconds * 1000);
            var today = new Date(); today.setHours(0, 0, 0, 0);
            if (then >= today) return 'Today';
            if (then >= new Date(today.getTime() - 6 * 86400000)) return 'This week';
            return 'Older';
        }

        function discussHistoryIconButton(icon, label, handler, extraClass) {
            var button = document.createElement('button');
            button.type = 'button';
            button.className = 'discuss-icon-button' + (extraClass ? ' ' + extraClass : '');
            button.innerHTML = DISCUSS_ICON[icon];
            button.setAttribute('aria-label', label);
            button.dataset.tip = label;
            button.onclick = function(event) { event.stopPropagation(); handler(button); };
            return button;
        }

        // Instant tooltips for History's icons and a reply's action icons.
        // Both sit in scrolling lists, so one fixed bubble follows the pointer
        // or focus instead of a CSS ::after.
        (function initDiscussHistoryTips() {
            var bubble = null;
            function hide() { if (bubble) bubble.hidden = true; }
            function show(target) {
                var text = target.dataset.tip || target.dataset.bmTip || '';
                if (!text) return hide();
                if (!bubble) {
                    bubble = document.createElement('div');
                    bubble.className = 'discuss-history-tip';
                    bubble.setAttribute('role', 'tooltip');
                    document.body.appendChild(bubble);
                }
                bubble.textContent = text;
                bubble.hidden = false;
                var rect = target.getBoundingClientRect();
                var width = bubble.offsetWidth, height = bubble.offsetHeight;
                var left = Math.max(8, Math.min(rect.left + rect.width / 2 - width / 2, window.innerWidth - width - 8));
                var top = rect.bottom + 6;
                if (top + height > window.innerHeight - 8) top = rect.top - height - 6;
                bubble.style.left = Math.round(left) + 'px';
                bubble.style.top = Math.round(top) + 'px';
            }
            function tipTarget(event) {
                var node = event.target;
                return node && node.closest ? node.closest('#discussHistoryMenu [data-tip], #groupHistoryMenu [data-tip], #groupHistoryBtn[data-tip], #groupResetBtn[data-tip], .chat-message-card > .md-copy-btn[data-tip], .plan-copy [data-tip], .plan-comment-actions [data-tip], [data-bm-tip]') : null;
            }
            // mouseover also fires on whatever the pointer moves onto next, so
            // leaving an icon for empty space hides the bubble; no mouseout needed.
            document.addEventListener('mouseover', function(event) { var t = tipTarget(event); if (t) show(t); else hide(); });
            document.addEventListener('focusin', function(event) { var t = tipTarget(event); if (t && t.matches(':focus-visible')) show(t); else hide(); });
            document.addEventListener('mousedown', hide, true);
            document.addEventListener('scroll', hide, true);
            document.addEventListener('keydown', function(event) { if (event.key === 'Escape') hide(); }, true);
        })();

        function discussHistoryStatus(text) {
            var status = document.getElementById('discussHistoryStatus');
            if (!status) return;
            status.textContent = text || '';
            status.hidden = !text;
        }

        function discussHistoryMenuOpen() {
            var menu = document.getElementById('discussHistoryMenu');
            return !!(menu && !menu.hidden);
        }

        function positionDiscussPopover(pop, trigger) {
            var rect = trigger.getBoundingClientRect();
            var popRect = pop.getBoundingClientRect();
            var left = Math.min(window.innerWidth - popRect.width - 12, Math.max(12, rect.right - popRect.width));
            var top = rect.bottom + 6;
            if (top + popRect.height > window.innerHeight - 12) top = Math.max(12, window.innerHeight - popRect.height - 12);
            pop.style.left = Math.round(left) + 'px';
            pop.style.top = Math.round(top) + 'px';
        }

        function toggleDiscussHistoryMenu() {
            if (discussHistoryMenuOpen()) { closeDiscussHistoryMenu({focus: true}); return; }
            openDiscussHistoryMenu();
        }

        function openDiscussHistoryMenu() {
            if (!_discussConversationId) return;
            var menu = document.getElementById('discussHistoryMenu');
            var trigger = document.getElementById('discussHistory');
            closeDiscussArchiveConfirm();
            if (typeof closeDiscussUsagePopover === 'function') closeDiscussUsagePopover();
            _discussHistoryInline = null;
            _discussHistoryActive = -1;
            var search = document.getElementById('discussHistorySearch');
            search.value = '';
            menu.hidden = false;
            trigger.setAttribute('aria-expanded', 'true');
            renderDiscussHistorySkeleton();
            positionDiscussPopover(menu, trigger);
            search.focus();
            loadDiscussHistory();
        }

        function closeDiscussHistoryMenu(options) {
            var menu = document.getElementById('discussHistoryMenu');
            if (!menu || menu.hidden) return;
            menu.hidden = true;
            _discussHistoryInline = null;
            var trigger = document.getElementById('discussHistory');
            trigger.setAttribute('aria-expanded', 'false');
            if (options && options.focus) trigger.focus({preventScroll: true});
        }

        function renderDiscussHistorySkeleton() {
            var list = document.getElementById('discussHistoryList');
            discussHistoryStatus('');
            var skeleton = elementWith('reentry-skeleton');
            skeleton.style.padding = '10px 8px';
            skeleton.setAttribute('aria-hidden', 'true');
            ['is-title', '', 'is-short', 'is-title', 'is-short'].forEach(function(cls) {
                var bar = document.createElement('span');
                if (cls) bar.className = cls;
                skeleton.appendChild(bar);
            });
            list.replaceChildren(skeleton);
            list.setAttribute('aria-busy', 'true');
        }

        function loadDiscussHistory() {
            var token = ++_discussHistoryLoadToken;
            return discussApi('/api/discuss/conversations/' + encodeURIComponent(_discussConversationId) + '/history/list', {})
                .then(function(data) {
                    // Plans: which conversations were moved into a plan.
                    var ready = typeof discussHistoryScopeReady === 'function' ? discussHistoryScopeReady() : null;
                    return Promise.resolve(ready).then(function() { return data; });
                })
                .then(function(data) {
                    if (token !== _discussHistoryLoadToken) return;
                    _discussHistoryRows = data.conversations || [];
                    renderDiscussHistoryRows();
                })
                .catch(function(error) {
                    if (token !== _discussHistoryLoadToken) return;
                    document.getElementById('discussHistoryList').replaceChildren();
                    discussHistoryStatus(error.message);
                });
        }

        function discussHistoryMatches(row, query) {
            if (!query) return true;
            var haystack = ((row.title || '') + '\n' + (row.preview || '')).toLowerCase();
            return query.split(/\s+/).every(function(word) { return haystack.indexOf(word) >= 0; });
        }

        function renderDiscussHistoryRows() {
            var list = document.getElementById('discussHistoryList');
            var menu = document.getElementById('discussHistoryMenu');
            if (!list || !menu || menu.hidden) return;
            list.removeAttribute('aria-busy');
            var query = document.getElementById('discussHistorySearch').value.trim().toLowerCase();
            // In a plan's scope (Plan | Global switch), only its conversations.
            var scope = typeof discussHistoryScopeFilter === 'function' ? discussHistoryScopeFilter() : null;
            var rows = scope ? _discussHistoryRows.filter(scope.test) : _discussHistoryRows;
            var active = rows.filter(function(row) { return !row.archived; });
            var archived = rows.filter(function(row) { return row.archived; });
            if (_discussHistoryShowArchived && !archived.length) _discussHistoryShowArchived = false;
            var shown = (_discussHistoryShowArchived ? archived : active).filter(function(row) { return discussHistoryMatches(row, query); });
            list.replaceChildren();
            var toggle = document.getElementById('discussHistoryArchivedToggle');
            toggle.hidden = !archived.length && !_discussHistoryShowArchived;
            toggle.textContent = _discussHistoryShowArchived ? '← Back to conversations' : 'Archived · ' + archived.length;
            toggle.setAttribute('aria-expanded', _discussHistoryShowArchived ? 'true' : 'false');
            if (!shown.length) {
                discussHistoryStatus(query
                    ? 'No conversations match “' + query + '”.'
                    : _discussHistoryShowArchived ? 'Nothing archived.'
                    : scope ? scope.empty : 'No conversations yet. Ask ' + discussAgentLabel() + ' something to start one.');
                _discussHistoryActive = -1;
                positionDiscussPopover(menu, document.getElementById('discussHistory'));
                return;
            }
            discussHistoryStatus('');
            var busy = discussWorkInProgress();
            var lastGroup = '';
            shown.forEach(function(item, index) {
                if (!_discussHistoryShowArchived && !query) {
                    var group = item.current ? 'Current' : discussHistoryGroupLabel(item.updated_at);
                    if (group !== lastGroup) {
                        list.appendChild(elementWith('discuss-history-group', group));
                        lastGroup = group;
                    }
                }
                list.appendChild(renderDiscussHistoryRow(item, index, busy));
                if (_discussHistoryInline && _discussHistoryInline.threadId === item.thread_id) {
                    list.appendChild(renderDiscussHistoryInline(item));
                }
            });
            if (_discussHistoryActive >= shown.length) _discussHistoryActive = shown.length - 1;
            syncDiscussHistoryActive();
            positionDiscussPopover(menu, document.getElementById('discussHistory'));
        }

        function renderDiscussHistoryRow(item, index, busy) {
            var row = elementWith('discuss-history-row' + (item.current ? ' is-current' : ''));
            row.dataset.threadId = item.thread_id;
            row.dataset.index = String(index);
            if (_discussHistoryInline && _discussHistoryInline.threadId === item.thread_id) row.classList.add('is-confirming');
            var open = document.createElement('button');
            open.type = 'button';
            open.className = 'discuss-history-open';
            open.setAttribute('role', 'option');
            open.dataset.historyOpen = item.current ? 'current' : 'saved';
            var line = elementWith('discuss-history-line');
            line.appendChild(elementWith('discuss-history-title', item.title || 'Conversation'));
            if (item.forked_from) {
                var badge = elementWith('discuss-history-badge');
                badge.innerHTML = DISCUSS_ICON.fork;
                badge.dataset.tip = 'Forked conversation';
                line.appendChild(badge);
            }
            line.appendChild(elementWith('discuss-history-time', discussRelativeTime(item.updated_at)));
            open.appendChild(line);
            if (item.preview && item.preview !== item.title) open.appendChild(elementWith('discuss-history-preview', item.preview));
            if (item.updated_at) open.title = new Date(item.updated_at * 1000).toLocaleString();
            open.disabled = !item.current && busy;
            if (open.disabled) open.title = 'Wait for ' + discussAgentLabel() + ' to finish before opening another conversation';
            open.onclick = function() { openDiscussHistoryItem(item, open); };
            open.onmouseenter = function() { _discussHistoryActive = index; syncDiscussHistoryActive(); };
            row.appendChild(open);

            var actions = elementWith('discuss-history-row-actions');
            if (item.archived) {
                actions.appendChild(discussHistoryIconButton('restore', 'Restore conversation', function() {
                    discussHistoryApi(item.thread_id, 'unarchive').then(function() {
                        discussAnnounce('Conversation restored');
                        return loadDiscussHistory();
                    }).catch(function(error) { discussHistoryStatus(error.message); });
                }));
                actions.appendChild(discussHistoryIconButton('remove', 'Remove from history', function() {
                    showDiscussHistoryInline(item, 'remove');
                }, 'is-danger'));
            } else {
                actions.appendChild(discussHistoryIconButton('rename', 'Rename', function() { showDiscussHistoryInline(item, 'rename'); }));
                if (typeof moveChatToPlan === 'function' && !window.PROSEVIEW_STATIC) {
                    actions.appendChild(discussHistoryIconButton('plan', 'Move to plan', function(button) {
                        moveChatToPlan(button, {agent: _discussAgent, thread_id: item.thread_id, title: item.title});
                    }));
                }
                actions.appendChild(discussHistoryIconButton('export', 'Export JSON', function(button) {
                    button.disabled = true;
                    discussHistoryApi(item.thread_id, 'export')
                        .then(function(data) { downloadDiscussHistory(data.export, item.title); })
                        .catch(function(error) { discussHistoryStatus(error.message); })
                        .finally(function() { button.disabled = false; });
                }));
                var archive = discussHistoryIconButton('archive', 'Archive', function() { showDiscussHistoryInline(item, 'archive'); }, 'is-danger');
                if (item.current && busy) {
                    archive.disabled = true;
                    archive.title = archive.dataset.tip = 'Wait for ' + discussAgentLabel() + ' to finish before archiving this conversation';
                }
                actions.appendChild(archive);
            }
            row.appendChild(actions);
            return row;
        }

        function showDiscussHistoryInline(item, kind) {
            _discussHistoryInline = {threadId: item.thread_id, kind: kind};
            renderDiscussHistoryRows();
            var inline = document.querySelector('#discussHistoryList .discuss-history-inline');
            var target = inline && (inline.querySelector('input') || inline.querySelector('[data-confirm]'));
            if (target) { target.focus(); if (target.select) target.select(); }
        }

        function cancelDiscussHistoryInline() {
            if (!_discussHistoryInline) return false;
            var threadId = _discussHistoryInline.threadId;
            _discussHistoryInline = null;
            renderDiscussHistoryRows();
            var row = document.querySelector('#discussHistoryList .discuss-history-row[data-thread-id="' + CSS.escape(threadId) + '"] .discuss-history-open');
            if (row) row.focus(); else document.getElementById('discussHistorySearch').focus();
            return true;
        }

        function renderDiscussHistoryInline(item) {
            var kind = _discussHistoryInline.kind;
            var box = elementWith('discuss-history-inline');
            box.setAttribute('role', 'group');
            var cancel = document.createElement('button');
            cancel.type = 'button';
            cancel.className = 'discuss-secondary';
            cancel.textContent = 'Cancel';
            cancel.onclick = function() { cancelDiscussHistoryInline(); };
            var confirm = document.createElement('button');
            confirm.type = 'button';
            confirm.className = 'discuss-secondary is-danger';
            confirm.dataset.confirm = 'true';
            function fail(error) {
                confirm.disabled = false; cancel.disabled = false;
                discussHistoryStatus(error.message);
            }
            if (kind === 'rename') {
                var input = document.createElement('input');
                input.type = 'text';
                input.maxLength = 200;
                input.value = item.title || '';
                input.setAttribute('aria-label', 'Conversation title');
                confirm.classList.remove('is-danger');
                confirm.textContent = 'Save';
                var save = function() {
                    var clean = input.value.trim();
                    if (!clean) { input.focus(); return; }
                    confirm.disabled = true; cancel.disabled = true;
                    discussHistoryApi(item.thread_id, 'rename', {title: clean}).then(function() {
                        _discussHistoryInline = null;
                        discussAnnounce('Conversation renamed');
                        return loadDiscussHistory();
                    }).catch(fail);
                };
                confirm.onclick = save;
                input.addEventListener('keydown', function(event) {
                    if (event.key === 'Enter') { event.preventDefault(); save(); }
                });
                box.append(input, cancel, confirm);
                return box;
            }
            if (kind === 'archive') {
                box.appendChild(discussSpan(item.current
                    ? 'Archive this conversation? A blank one takes its place.'
                    : 'Archive this conversation? You can restore it later.'));
                confirm.textContent = 'Archive';
                confirm.onclick = function() {
                    confirm.disabled = true; cancel.disabled = true;
                    archiveDiscussThread(item.thread_id).then(function() {
                        _discussHistoryInline = null;
                        return loadDiscussHistory();
                    }).catch(fail);
                };
            } else {
                box.appendChild(discussSpan('Remove it from Proseview’s list? ' + discussAgentLabel() + ' keeps its own copy.'));
                confirm.textContent = 'Remove';
                confirm.onclick = function() {
                    confirm.disabled = true; cancel.disabled = true;
                    discussHistoryApi(item.thread_id, 'remove').then(function() {
                        _discussHistoryInline = null;
                        discussAnnounce('Conversation removed from Proseview history');
                        return loadDiscussHistory();
                    }).catch(fail);
                };
            }
            box.append(cancel, confirm);
            return box;
        }

        function discussSpan(text) {
            var span = document.createElement('span');
            span.textContent = text;
            return span;
        }

        function discussHistoryVisibleOptions() {
            return Array.prototype.slice.call(document.querySelectorAll('#discussHistoryList .discuss-history-open'));
        }

        function syncDiscussHistoryActive() {
            document.querySelectorAll('#discussHistoryList .discuss-history-row').forEach(function(row) {
                var on = Number(row.dataset.index) === _discussHistoryActive;
                row.classList.toggle('is-active', on);
                var option = row.querySelector('.discuss-history-open');
                if (option) option.setAttribute('aria-selected', on ? 'true' : 'false');
                if (on) row.scrollIntoView({block: 'nearest'});
            });
        }

        function openDiscussHistoryItem(item, button) {
            if (item.current && !item.archived) { closeDiscussHistoryMenu({focus: false}); focusChatInput(document.getElementById('discussInput')); return; }
            if (button) button.disabled = true;
            discussHistoryApi(item.thread_id, 'open').then(function(data) {
                resetChatHistoryCursor(_discussAgent);
                _discussEditing = null;
                _discussSnapshot = data.snapshot; renderDiscussSnapshot();
                closeDiscussHistoryMenu();
                discussAnnounce('Conversation opened');
                focusChatInput(document.getElementById('discussInput'));
            }).catch(function(error) {
                if (button) button.disabled = false;
                discussHistoryStatus(error.message);
            });
        }

        // Opens one saved conversation of one agent, as a plan's Chats list
        // does. Waits for the agent's dock to connect before switching thread.
        // Open the agent's chat and wait until its conversation is connected.
        // This also opens the dock when it is hidden, so openPlanThread() and
        // other callers need not.
        function whenDiscussReady(agent) {
            var panel = document.getElementById('discussPanel');
            if (_discussAgent !== agent || panel.hidden || groupChatOnPlanIsOpen() || groupTabIsOpen()) showDiscussAgentTab(agent);
            var deadline = Date.now() + 15000;
            return new Promise(function(resolve, reject) {
                (function attempt() {
                    if (_discussAgent === agent && _discussConversationId && _discussSnapshot) return resolve();
                    if (Date.now() > deadline) return reject(new Error('The ' + discussAgentLabel() + ' chat did not connect. Try again.'));
                    setTimeout(attempt, 120);
                })();
            });
        }

        function openPlanThread(agent, threadId) {
            if (agent === 'group') return openPlanGroupThread(threadId);
            return whenDiscussReady(agent).then(function() {
                if (_discussSnapshot.thread_id === threadId) { focusChatInput(document.getElementById('discussInput')); return; }
                if (discussWorkInProgress()) throw new Error('Wait for ' + discussAgentLabel() + ' to finish before opening another conversation');
                return discussHistoryApi(threadId, 'open').then(function(data) {
                    resetChatHistoryCursor(_discussAgent);
                    _discussEditing = null;
                    _discussSnapshot = data.snapshot; renderDiscussSnapshot();
                    discussAnnounce('Conversation opened');
                    focusChatInput(document.getElementById('discussInput'));
                });
            });
        }

        // A blank conversation for the agent, as "New conversation" starts,
        // without asking: used by a plan's Plan chat and its Plan | Global switch.
        function startDiscussConversation(agent) {
            return whenDiscussReady(agent).then(function() {
                if (discussWorkInProgress()) throw new Error('Wait for ' + discussAgentLabel() + ' to finish before starting another conversation');
                return discussApi('/api/discuss/conversations/' + encodeURIComponent(_discussConversationId) + '/new', {}).then(function(data) {
                    resetDiscussForNewConversation(data.snapshot, false);
                    discussAnnounce('New conversation started');
                    focusChatInput(document.getElementById('discussInput'));
                });
            });
        }

        function archiveDiscussThread(threadId) {
            return discussHistoryApi(threadId, 'archive').then(function(data) {
                if (data.snapshot) {
                    resetChatHistoryCursor(_discussAgent);
                    _discussEditing = null;
                    _discussSnapshot = data.snapshot; renderDiscussSnapshot();
                }
                discussAnnounce('Conversation archived. Restore it from History.');
                return data;
            });
        }

        document.getElementById('discussHistorySearch').addEventListener('input', function() {
            _discussHistoryActive = this.value.trim() ? 0 : -1;
            _discussHistoryInline = null;
            renderDiscussHistoryRows();
        });

        document.getElementById('discussHistoryArchivedToggle').addEventListener('click', function() {
            _discussHistoryShowArchived = !_discussHistoryShowArchived;
            _discussHistoryInline = null;
            _discussHistoryActive = -1;
            renderDiscussHistoryRows();
            document.getElementById('discussHistorySearch').focus();
        });

        document.getElementById('discussHistoryMenu').addEventListener('keydown', function(event) {
            if (event.key === 'Escape') {
                event.preventDefault();
                event.stopPropagation();
                if (!cancelDiscussHistoryInline()) closeDiscussHistoryMenu({focus: true});
                return;
            }
            if (event.target.closest && event.target.closest('.discuss-history-inline')) return;
            var options = discussHistoryVisibleOptions();
            if (!options.length) return;
            if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
                event.preventDefault();
                var step = event.key === 'ArrowDown' ? 1 : -1;
                _discussHistoryActive = _discussHistoryActive < 0
                    ? (step > 0 ? 0 : options.length - 1)
                    : (_discussHistoryActive + step + options.length) % options.length;
                syncDiscussHistoryActive();
            } else if (event.key === 'Enter' && event.target.id === 'discussHistorySearch') {
                var target = options[_discussHistoryActive >= 0 ? _discussHistoryActive : 0];
                if (target && !target.disabled) { event.preventDefault(); target.click(); }
            }
        });

        // ── Archive the conversation on screen ──
        function closeDiscussArchiveConfirm(options) {
            var pop = document.getElementById('discussArchiveConfirm');
            if (!pop || pop.hidden) return;
            pop.hidden = true;
            var trigger = document.getElementById('discussArchive');
            trigger.setAttribute('aria-expanded', 'false');
            if (options && options.focus) trigger.focus({preventScroll: true});
        }

        function toggleDiscussArchiveConfirm() {
            var pop = document.getElementById('discussArchiveConfirm');
            var trigger = document.getElementById('discussArchive');
            if (!pop.hidden) { closeDiscussArchiveConfirm({focus: true}); return; }
            if (trigger.disabled || !_discussSnapshot || !_discussSnapshot.thread_id) return;
            closeDiscussHistoryMenu();
            if (typeof closeDiscussUsagePopover === 'function') closeDiscussUsagePopover();
            var confirm = document.getElementById('discussArchiveConfirmButton');
            confirm.disabled = false;
            pop.hidden = false;
            trigger.setAttribute('aria-expanded', 'true');
            positionDiscussPopover(pop, trigger);
            confirm.focus();
        }

        document.getElementById('discussArchiveCancel').addEventListener('click', function() {
            closeDiscussArchiveConfirm({focus: true});
        });

        document.getElementById('discussArchiveConfirmButton').addEventListener('click', function() {
            var button = this;
            var threadId = _discussSnapshot && _discussSnapshot.thread_id;
            if (!threadId) { closeDiscussArchiveConfirm(); return; }
            button.disabled = true;
            archiveDiscussThread(threadId).then(function() {
                closeDiscussArchiveConfirm();
                focusChatInput(document.getElementById('discussInput'));
            }).catch(function(error) {
                button.disabled = false;
                closeDiscussArchiveConfirm();
                renderDiscussError(error.message);
            });
        });

        document.getElementById('discussArchiveConfirm').addEventListener('keydown', function(event) {
            if (event.key !== 'Escape') return;
            event.preventDefault();
            event.stopPropagation();
            closeDiscussArchiveConfirm({focus: true});
        });

        document.addEventListener('mousedown', function(event) {
            var target = event.target;
            if (!target || !target.closest) return;
            // The Move to plan picker opens from a History row and keeps it open.
            if (discussHistoryMenuOpen() && !target.closest('#discussHistoryMenu, #discussHistory, .plan-picker')) closeDiscussHistoryMenu();
            var pop = document.getElementById('discussArchiveConfirm');
            if (pop && !pop.hidden && !target.closest('#discussArchiveConfirm, #discussArchive')) closeDiscussArchiveConfirm();
        });

        // Escape also works when focus has left the drop-down (after a download).
        document.addEventListener('keydown', function(event) {
            if (event.key !== 'Escape' || event.defaultPrevented) return;
            if (event.target && event.target.closest && event.target.closest('.plan-picker')) return;
            if (discussHistoryMenuOpen()) {
                event.preventDefault(); event.stopPropagation();
                if (!cancelDiscussHistoryInline()) closeDiscussHistoryMenu({focus: true});
                return;
            }
            var pop = document.getElementById('discussArchiveConfirm');
            if (pop && !pop.hidden) { event.preventDefault(); event.stopPropagation(); closeDiscussArchiveConfirm({focus: true}); }
        }, true);

        window.addEventListener('resize', function() {
            if (discussHistoryMenuOpen()) positionDiscussPopover(document.getElementById('discussHistoryMenu'), document.getElementById('discussHistory'));
            var pop = document.getElementById('discussArchiveConfirm');
            if (pop && !pop.hidden) positionDiscussPopover(pop, document.getElementById('discussArchive'));
        });

        // Called on every snapshot: what the header offers follows whether a
        // reply is running, and an open list re-enables rows as soon as it ends.
        function syncDiscussHistoryOpenButtons() {
            var snapshot = _discussSnapshot || {};
            var busy = discussWorkInProgress();
            var label = discussAgentLabel();
            var fork = document.getElementById('discussFork');
            var archive = document.getElementById('discussArchive');
            var hasThread = !!snapshot.thread_id;
            var hasMessages = !!(snapshot.messages || []).length;
            if (fork) {
                fork.disabled = !hasThread || !hasMessages || busy;
                fork.title = busy ? 'Wait for ' + label + ' to finish before forking'
                    : !hasThread || !hasMessages ? 'Nothing to fork yet' : 'Fork conversation';
            }
            if (archive) {
                archive.disabled = !hasThread || busy;
                archive.title = busy ? 'Wait for ' + label + ' to finish before archiving'
                    : !hasThread ? 'Nothing to archive yet' : 'Archive conversation';
                if (archive.disabled) closeDiscussArchiveConfirm();
            }
            if (!discussHistoryMenuOpen()) return;
            document.querySelectorAll('#discussHistoryList button[data-history-open="saved"]').forEach(function(button) {
                button.disabled = busy;
            });
        }

        // ── Fork ──
        function forkDiscussConversation(options) {
            options = options || {};
            if (!_discussConversationId || discussWorkInProgress()) return Promise.resolve(null);
            var body = {};
            if (options.turnId) body.turn_id = options.turnId;
            if (typeof options.userMessages === 'number') body.user_messages = options.userMessages;
            if (options.dropLastTurn) body.drop_last_turn = true;
            var fork = document.getElementById('discussFork');
            if (fork) fork.disabled = true;
            if (!options.dropLastTurn) discussAnnounce('Forking conversation…');
            var parentThread = (_discussSnapshot && _discussSnapshot.thread_id) || null;
            return discussApi('/api/discuss/conversations/' + encodeURIComponent(_discussConversationId) + '/fork', body)
                .then(function(data) {
                    resetChatHistoryCursor(_discussAgent);
                    _discussEditing = null;
                    // A plan the parent belongs to takes the branch too (lazy/plans.js).
                    window._discussLastFork = {agent: _discussAgent, from: parentThread,
                        to: (data.snapshot && data.snapshot.thread_id) || null};
                    _discussSnapshot = data.snapshot; renderDiscussSnapshot();
                    if (!options.dropLastTurn) {
                        discussAnnounce(data.mode === 'seeded'
                            ? 'Forked. ' + discussAgentLabel() + ' cannot branch its own history, so your next message carries this conversation with it.'
                            : 'Forked into a new conversation. The original is in History.');
                        focusChatInput(document.getElementById('discussInput'));
                    }
                    return data;
                })
                .catch(function(error) {
                    syncDiscussHistoryOpenButtons();
                    if (options.dropLastTurn) throw error;
                    renderDiscussError(error.message);
                    return null;
                });
        }

        function discussMessageExtraButton(icon, label, handler) {
            var button = document.createElement('button');
            button.type = 'button';
            button.className = 'md-copy-btn discuss-message-extra';
            button.innerHTML = DISCUSS_ICON[icon];
            button.dataset.tip = label;
            button.setAttribute('aria-label', label);
            button.onclick = function(event) { event.stopPropagation(); handler(button); };
            button.onmousedown = function(event) { event.stopPropagation(); };
            return button;
        }

        function addReplyPlanButton(card, reply) {
            if (window.PROSEVIEW_STATIC || typeof keepReplyInPlan !== 'function') return;
            var button = discussMessageExtraButton('plan', 'Copy to plan', function(opener) {
                keepReplyInPlan(opener, reply);
            });
            button.classList.add('discuss-message-plan');
            button.setAttribute('aria-haspopup', 'dialog');
            card.classList.add('has-message-plan');
            card.insertBefore(button, card.firstChild);
        }

        // Adds "Fork from here" to replies and "Edit" to the writer's last
        // message, and redraws an edit that was in progress before a re-render.
        function decorateDiscussMessageActions(wrap, message, index, messages, snapshot, flags) {
            if (!snapshot || !snapshot.thread_id || !_discussConversationId) return;
            if (snapshot.document && snapshot.document.kind === 'group') return;
            var busy = discussWorkInProgress();
            if (!flags.isUser) {
                if (busy || !message.text) return;
                var keep = 0;
                for (var i = 0; i <= index; i++) if (messages[i].role === 'user') keep++;
                if (!keep) return;
                wrap.classList.add('has-message-extra');
                wrap.insertBefore(discussMessageExtraButton('fork', 'Fork from here', function() {
                    forkDiscussConversation({turnId: message.turn_id || '', userMessages: keep});
                }), wrap.firstChild);
                var firstAsk = messages.find(function(row) { return row.role === 'user'; });
                addReplyPlanButton(wrap, {text: String(message.text), agent: _discussAgent,
                                         model: message.model || '', source: snapshot.thread_id,
                                         thread_title: firstAsk ? String(firstAsk.text || '').slice(0, 200) : ''});
                return;
            }
            var lastUser = -1;
            messages.forEach(function(row, rowIndex) { if (row.role === 'user') lastUser = rowIndex; });
            if (index !== lastUser || !flags.editable) return;
            var key = String(snapshot.thread_id) + ':' + index;
            if (_discussEditing && _discussEditing.key === key) {
                renderDiscussMessageEditor(wrap, message, key);
                return;
            }
            if (busy) return;
            wrap.classList.add('has-message-extra');
            wrap.insertBefore(discussMessageExtraButton('edit', 'Edit message', function() {
                _discussEditing = {key: key, text: String(message.text || ''), start: null, end: null, error: '', busy: false};
                renderDiscussSnapshot();
            }), wrap.firstChild);
        }

        function renderDiscussMessageEditor(wrap, message, key) {
            var state = _discussEditing;
            Array.prototype.slice.call(wrap.children).forEach(function(child) {
                if (!child.classList.contains('chat-message-header')) child.remove();
            });
            var editor = elementWith('discuss-message-edit');
            var textarea = document.createElement('textarea');
            textarea.value = state.text;
            textarea.setAttribute('aria-label', 'Edit your message');
            textarea.disabled = state.busy;
            var actions = elementWith('discuss-message-edit-actions');
            var hint = discussSpan(state.error || 'Sends as a new reply. The original stays in History.');
            if (state.error) hint.style.color = 'var(--danger)';
            hint.setAttribute('role', state.error ? 'alert' : 'note');
            var cancel = document.createElement('button');
            cancel.type = 'button';
            cancel.className = 'discuss-secondary';
            cancel.textContent = 'Cancel';
            cancel.disabled = state.busy;
            var send = document.createElement('button');
            send.type = 'button';
            send.className = 'discuss-primary';
            send.textContent = state.busy ? 'Sending…' : 'Send';
            send.title = 'Send (⌘↵)';
            send.disabled = state.busy || !state.text.trim();
            function stop() {
                _discussEditing = null;
                renderDiscussSnapshot();
                focusChatInput(document.getElementById('discussInput'));
            }
            cancel.onclick = stop;
            send.onclick = function() { sendEditedDiscussMessage(); };
            textarea.addEventListener('input', function() {
                state.text = textarea.value;
                state.start = textarea.selectionStart; state.end = textarea.selectionEnd;
                send.disabled = !state.text.trim();
                textarea.style.height = 'auto';
                textarea.style.height = Math.min(textarea.scrollHeight + 2, window.innerHeight * 0.4) + 'px';
            });
            textarea.addEventListener('select', function() { state.start = textarea.selectionStart; state.end = textarea.selectionEnd; });
            textarea.addEventListener('keyup', function() { state.start = textarea.selectionStart; state.end = textarea.selectionEnd; });
            textarea.addEventListener('keydown', function(event) {
                if (event.key === 'Escape') { event.preventDefault(); event.stopPropagation(); stop(); return; }
                if (event.key === 'Enter' && (event.metaKey || event.ctrlKey)) {
                    event.preventDefault();
                    if (!send.disabled) sendEditedDiscussMessage();
                }
            });
            actions.append(hint, cancel, send);
            editor.append(textarea, actions);
            wrap.appendChild(editor);
            wrap.classList.add('is-editing');
            requestAnimationFrame(function() {
                if (!textarea.isConnected || state.busy) return;
                textarea.style.height = Math.min(textarea.scrollHeight + 2, window.innerHeight * 0.4) + 'px';
                textarea.focus({preventScroll: true});
                var end = textarea.value.length;
                textarea.setSelectionRange(state.start == null ? end : state.start, state.end == null ? end : state.end);
            });
        }

        // Editing the last message branches the conversation just before it
        // (the original is archived, not lost) and sends the new wording there.
        function sendEditedDiscussMessage() {
            var state = _discussEditing;
            if (!state || state.busy) return;
            var text = state.text.trim();
            if (!text) return;
            state.busy = true; state.error = '';
            renderDiscussSnapshot();
            discussAnnounce('Sending your edited message…');
            // Once forked, the edit box is gone: keep the wording in the composer.
            function keepInComposer() {
                var input = document.getElementById('discussInput');
                if (input.value.indexOf(text) === -1) input.value = input.value.trim() ? text + '\n\n' + input.value : text;
                saveDiscussDraft(); syncDiscussSendEmpty(); focusChatInput(input);
            }
            forkDiscussConversation({dropLastTurn: true}).then(function(data) {
                if (!data) throw new Error('Could not edit this message.');
                return sendDiscussQuestion({text: text}).then(function(sent) {
                    if (sent === false) {
                        keepInComposer();
                        discussAnnounce('Your edited message is in the composer. Send it when ready.');
                    } else {
                        discussAnnounce('Edited message sent. The original is archived in History.');
                    }
                });
            }).catch(function(error) {
                if (_discussEditing === state) {
                    state.busy = false; state.error = error.message;
                    renderDiscussSnapshot();
                } else {
                    keepInComposer();
                    renderDiscussError(error.message + ' Your edited message is in the composer.');
                }
            });
        }
