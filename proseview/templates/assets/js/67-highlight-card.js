        // ── Highlight suggestion card: what stays in the page ───────────
        //
        // The card itself (lazy/highlight-card.js) loads on first use. The
        // page keeps what the scene's marks need before that: the record of
        // suggestions put in the scene, which the decorations draw, and the
        // clicks and keys that open the card or take a suggestion back.
        var _hlCardLoading = null;
        function withHighlightCard(fn) {
            if (window._hlCardLoaded) { fn(); return; }
            if (!_hlCardLoading) {
                _hlCardLoading = new Promise(function(resolve, reject) {
                    var script = document.createElement('script');
                    script.src = '/assets/lazy/highlight-card.js';
                    script.onload = function() { window._hlCardLoaded ? resolve() : reject(); };
                    script.onerror = reject;
                    document.head.appendChild(script);
                });
                _hlCardLoading.catch(function() { _hlCardLoading = null; });
            }
            _hlCardLoading.then(fn, function() {
                if (typeof sidebarShowToast === 'function') sidebarShowToast('The highlight card could not load. Reload the page to try again.', true);
            });
        }

        // Replaced by the card's own once it loads.
        function hlRefreshRing() {}

        // A check turned on or off, or the Analysis pane drawn: the card in
        // the pane's slot follows. Nothing loads until the pane shows a
        // scene with marks.
        function hlChecksChanged(turnedOn) {
            if (!window._hlCardLoaded && !Array.prototype.some.call(document.querySelectorAll('#scenePassList .scene-pass-count'),
                function(n) { return parseInt(n.textContent, 10) > 0; })) return;
            withHighlightCard(function() { hlSyncDock(turnedOn); });
        }
        window.openTodoUnstickCard = function(anchorDom, todoText, nodePos) {
            withHighlightCard(function() { window.openTodoUnstickCard(anchorDom, todoText, nodePos); });
        };
        window.openFirstHighlightCard = function(name) {
            withHighlightCard(function() { window.openFirstHighlightCard(name); });
            return true;
        };

        // Suggestions put in the scene, so they can be taken back later: the
        // new text keeps a faint underline, and clicking it shows what it
        // replaced. Kept like the answers, for the page and in sessionStorage.
        var HL_APPLIED_STORAGE_KEY = 'proseview-hl-applied';
        var _hlApplied = [];
        var _hlAppliedRanges = Object.create(null);
        try {
            var _hlAppliedStored = JSON.parse(sessionStorage.getItem(HL_APPLIED_STORAGE_KEY) || '[]');
            if (Array.isArray(_hlAppliedStored)) _hlApplied = _hlAppliedStored.filter(function(r) { return r && r.id && r.text; });
        } catch (e) {}

        function _hlSaveApplied() {
            try { sessionStorage.setItem(HL_APPLIED_STORAGE_KEY, JSON.stringify(_hlApplied.slice(-50))); } catch (e) {}
        }

        function _hlForgetApplied(id) {
            _hlApplied = _hlApplied.filter(function(r) { return r.id !== id; });
            delete _hlAppliedRanges[id];
            _hlSaveApplied();
        }

        // Called while the scene's decorations are built. Text that is no
        // longer there was edited by hand, and its record goes.
        function hlAppliedDecorations(PM, path, lower, posAt, decorations) {
            var gone = [];
            _hlApplied.forEach(function(rec) {
                if (rec.path !== path) return;
                var needle = rec.text.toLowerCase();
                var at = needle ? _hlFindText(lower, needle, 0) : -1;
                if (at < 0 || at + needle.length > posAt.length) { gone.push(rec.id); return; }
                var from = posAt[at], to = posAt[at + needle.length - 1] + 1;
                _hlAppliedRanges[rec.id] = {from: from, to: to};
                decorations.push(PM.Decoration.inline(from, to, {
                    class: 'hl-applied', 'data-hl-applied': rec.id
                }));
            });
            gone.forEach(_hlForgetApplied);
        }

        // Cmd/Ctrl+Z while reading takes back the last suggestion applied in
        // this scene. While editing, it is the editor's own undo.
        document.addEventListener('keydown', function(e) {
            if (_pmEditMode || !(e.metaKey || e.ctrlKey) || e.shiftKey || e.altKey || e.key.toLowerCase() !== 'z') return;
            var target = e.target;
            if (target && (target.closest && target.closest('input, textarea, select, [contenteditable="true"]'))) return;
            var path = typeof paths !== 'undefined' ? paths[curIdx] : null;
            var mine = _hlApplied.filter(function(r) { return r.path === path; });
            if (!path || !mine.length || !_pmView) return;
            var rec = mine.reduce(function(a, b) { return b.at > a.at ? b : a; });
            e.preventDefault();
            withHighlightCard(function() {
                closeHighlightCard();
                var ok = _hlRestoreApplied(rec);
                if (typeof sidebarShowToast === 'function') {
                    sidebarShowToast(ok ? 'Undone: ' + rec.label + ' suggestion' : 'That text has changed, so the suggestion can\u2019t be undone.');
                }
            });
        });

        // Until the card has loaded, a click on a mark loads it and opens it;
        // after that the card's own listener takes every click.
        document.addEventListener('click', function(e) {
            if (window._hlCardLoaded || _pmEditMode || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
            var target = e.target && e.target.closest ? e.target : null;
            if (!target) return;
            var sel = window.getSelection();
            if (sel && !sel.isCollapsed) return;
            var applied = target.closest('#sceneProseHost [data-hl-applied]');
            var span = applied ? null : target.closest('#sceneProseHost [data-hl-key]');
            if (applied) withHighlightCard(function() { openAppliedCard(applied.getAttribute('data-hl-applied')); });
            else if (span) withHighlightCard(function() { if (span.isConnected) openHighlightCard(span); });
        });
