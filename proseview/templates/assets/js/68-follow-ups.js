        // Drafts temporarily hide the suggestion for this reply. Only sending
        // or explicitly dismissing it discards it; Tab copies it into the draft.
        var _discussFollowUps = {
            source: '', text: '', attempted: new Set(), dismissed: new Set(), controller: null,
            composing: false, preferences: Object.create(null)
        };

        function discussFollowUpsEnabled() {
            if (['codex', 'claude'].indexOf(_discussAgent) < 0) return false;
            var state = _discussFollowUps;
            if (!state) return true;
            if (!(_discussAgent in state.preferences)) {
                try { state.preferences[_discussAgent] = localStorage.getItem('proseview-follow-ups-' + _discussAgent) !== 'off'; }
                catch (e) { state.preferences[_discussAgent] = true; }
            }
            return state.preferences[_discussAgent];
        }

        function discussFollowUpSource() {
            var snapshot = _discussSnapshot;
            if (!snapshot || snapshot.agent !== _discussAgent || snapshot.conversation_id !== _discussConversationId) return null;
            var turn = snapshot.active_turn_id || (snapshot.last_turn || {}).turn_id;
            var request = snapshot.active_request_id || (snapshot.last_turn || {}).client_request_id;
            var prefix = _discussAgent + ':' + _discussConversationId + ':';
            return {key: turn ? prefix + turn : '', requestKey: request ? prefix + 'request:' + request : '',
                turn: turn, thread: snapshot.thread_id, conversation: _discussConversationId};
        }

        function rememberDiscussFollowUp(set, key) {
            if (!key) return;
            set.add(key);
            if (set.size > 200) set.delete(set.values().next().value);
        }

        function dismissDiscussFollowUp() {
            if (!_discussFollowUps) return;
            var source = discussFollowUpSource();
            if (source) {
                rememberDiscussFollowUp(_discussFollowUps.dismissed, source.key);
                rememberDiscussFollowUp(_discussFollowUps.dismissed, source.requestKey);
            }
            _discussFollowUps.text = '';
            if (_discussFollowUps.controller) _discussFollowUps.controller.abort();
            syncDiscussFollowUp();
        }

        function toggleDiscussFollowUps() {
            var enabled = !discussFollowUpsEnabled();
            _discussFollowUps.preferences[_discussAgent] = enabled;
            try { localStorage.setItem('proseview-follow-ups-' + _discussAgent, enabled ? 'on' : 'off'); } catch (e) {}
            if (!enabled && _discussConversationId) {
                // Also discard a provider event or sample already in flight.
                discussApi('/api/discuss/conversations/' + encodeURIComponent(_discussConversationId) + '/follow-up', {enabled: false}).catch(function() {});
            }
            syncDiscussFollowUp();
        }

        function syncDiscussFollowUp() {
            var state = _discussFollowUps;
            if (!state) return;
            var toggle = document.getElementById('discussFollowUpToggle');
            var input = document.getElementById('discussInput');
            var ghost = document.getElementById('discussFollowUp');
            var hint = document.getElementById('discussFollowUpHint');
            if (!input || !ghost || !toggle) return;
            var enabled = discussFollowUpsEnabled();
            toggle.hidden = ['codex', 'claude'].indexOf(_discussAgent) < 0;
            toggle.setAttribute('aria-checked', String(enabled));
            toggle.dataset.tip = 'Suggested follow-ups ' + (enabled ? 'on · Click to turn off' : 'off · Click to turn on');
            var source = discussFollowUpSource();
            var key = source ? source.key : '';
            if (key !== state.source) {
                state.source = key;
                state.text = '';
                if (state.controller) state.controller.abort();
            }
            var snapshot = _discussSnapshot || {};
            var panel = document.getElementById('discussPanel');
            var picker = document.getElementById('discussContextPicker');
            var eligible = enabled && source && key && source.thread && !state.composing && !input.value && !input.disabled
                && panel && !panel.hidden && !panel.dataset.sceneTab && (!picker || picker.hidden)
                && !_discussPendingAction && !_discussRepositoryAction && !_discussCraftState.active && !_discussOpenFailed
                && !snapshot.active_turn_id && !snapshot.active_request_id && !(snapshot.queue || []).length
                && (snapshot.last_turn || {}).status === 'completed'
                && !(snapshot.approvals || []).some(function(approval) { return approval.status === 'pending'; })
                && !state.dismissed.has(key) && !state.dismissed.has(source.requestKey);
            if (eligible) {
                var cached = snapshot.follow_up_suggestion || {};
                if (cached.turn_id === source.turn && cached.thread_id === source.thread && typeof cached.text === 'string') state.text = cached.text;
            }
            var text = eligible ? state.text : '';
            ghost.hidden = !text;
            input.parentNode.classList.toggle('has-follow-up', !!text);
            document.getElementById('discussFollowUpText').textContent = text;
            input.setAttribute('aria-describedby', text ? 'discussHint discussFollowUpHint' : 'discussHint');
            var announcement = text ? 'Suggested follow-up: ' + text + ' Press Tab to accept, then Enter to send. Typing hides it until the box is empty.' : '';
            if (hint.textContent !== announcement) hint.textContent = announcement;
            if (text) input.parentNode.style.setProperty('--follow-up-height', Math.max(70, ghost.scrollHeight) + 'px');
            if (!eligible) {
                if (state.controller && !enabled) state.controller.abort();
                return;
            }
            if (text || state.attempted.has(key)) return;
            rememberDiscussFollowUp(state.attempted, key);
            var controller = new AbortController();
            state.controller = controller;
            var timeout = setTimeout(function() { controller.abort(); }, 10000);
            fetch('/api/discuss/conversations/' + encodeURIComponent(source.conversation) + '/follow-up', {
                method: 'POST', headers: pvHeaders(), signal: controller.signal,
                body: JSON.stringify({turn_id: source.turn, enabled: true})
            }).then(function(response) { return response.ok ? response.json() : {}; }).then(function(data) {
                var current = discussFollowUpSource();
                var suggestion = data.suggestion || {};
                if (controller.signal.aborted || !current || current.key !== key || current.thread !== source.thread
                    || !discussFollowUpsEnabled() || state.dismissed.has(key) || state.dismissed.has(current.requestKey)) return;
                if (suggestion.turn_id === source.turn && suggestion.thread_id === source.thread && typeof suggestion.text === 'string') {
                    state.text = suggestion.text;
                    syncDiscussFollowUp();
                }
            }).catch(function() {
                // Prediction is optional: no error card, retry loop, or spinner.
            }).finally(function() {
                clearTimeout(timeout);
                if (state.controller === controller) state.controller = null;
            });
        }

        function handleDiscussFollowUpKey(event) {
            var ghost = document.getElementById('discussFollowUp');
            if (!_discussFollowUps || ghost.hidden || event.isComposing || _discussFollowUps.composing
                || event.shiftKey || event.ctrlKey || event.metaKey || event.altKey) return false;
            if (event.key === 'Escape') {
                event.preventDefault(); event.stopPropagation(); dismissDiscussFollowUp();
                return true;
            }
            if (event.key !== 'Tab') return false;
            // Recheck against the latest turn before changing the textarea.
            syncDiscussFollowUp();
            if (ghost.hidden) return false;
            event.preventDefault();
            var input = document.getElementById('discussInput');
            input.value = _discussFollowUps.text;
            input.setSelectionRange(input.value.length, input.value.length);
            syncDiscussFollowUp();
            saveDiscussDraft();
            syncDiscussSendEmpty();
            return true;
        }

        document.getElementById('discussInput').addEventListener('compositionstart', function() {
            _discussFollowUps.composing = true;
            syncDiscussFollowUp();
        });
        document.getElementById('discussInput').addEventListener('compositionend', function() {
            _discussFollowUps.composing = false;
            syncDiscussFollowUp();
        });
        new ResizeObserver(syncDiscussFollowUp).observe(document.getElementById('discussInput').parentNode);
        syncDiscussFollowUp();
