        // ── Typewriter scrolling ──────────────────────────────────────────
        // While editing, the line being typed stays at one height on screen
        // and the page moves under it, as on a typewriter, so the eyes never
        // chase the caret down to the bottom edge. Only typing and the
        // keyboard move the page: a click places the caret where it lands,
        // without the page jumping out from under the pointer.
        var TYPEWRITER_KEY = 'proseview-typewriter';
        // How far down the reading column the line sits (a little above the middle).
        var TYPEWRITER_LINE_AT = 0.42;
        var _typewriterOn = false;
        try { _typewriterOn = localStorage.getItem(TYPEWRITER_KEY) === '1'; } catch (e) {}
        var _typewriterFrame = 0;
        var _typewriterPointerDown = false;
        var _typewriterHighlightFrame = 0;
        var _typewriterObservedHost = null;
        var _typewriterResizeObserver = typeof ResizeObserver === 'function'
            ? new ResizeObserver(_queueTypewriterHighlight) : null;

        function _cancelTypewriterFrame() {
            if (_typewriterFrame) cancelAnimationFrame(_typewriterFrame);
            _typewriterFrame = 0;
        }

        function _applyTypewriterClass() {
            var mc = document.querySelector('#sceneModal .modal-content');
            if (mc) mc.classList.toggle('typewriter-scrolling', _typewriterOn);
            var btn = document.getElementById('modalTypewriterBtn');
            if (btn) {
                btn.setAttribute('aria-checked', _typewriterOn ? 'true' : 'false');
            }
            var editBtn = document.getElementById('sceneEditTypewriterBtn');
            if (editBtn) {
                editBtn.setAttribute('aria-checked', _typewriterOn ? 'true' : 'false');
                editBtn.setAttribute('data-tip', 'Typewriter scrolling: ' + (_typewriterOn ? 'On' : 'Off')
                    + '. Keep your writing line steady.');
            }
            _queueTypewriterHighlight();
        }

        function toggleTypewriterScrolling() {
            _typewriterOn = !_typewriterOn;
            _cancelTypewriterFrame();
            try { localStorage.setItem(TYPEWRITER_KEY, _typewriterOn ? '1' : '0'); } catch (e) {}
            _applyTypewriterClass();
            // Start following with the next keystroke, keeping the page and
            // any selected passage still when the switch is pressed.
        }
        window.toggleTypewriterScrolling = toggleTypewriterScrolling;

        function _typewriterCanFollow() {
            if (!_typewriterOn || !_pmView || !_pmEditMode || _typewriterPointerDown) return false;
            if (!_pmView.hasFocus() || !_pmView.state.selection.$cursor) return false;
            // Native selection can lead ProseMirror's selection by a frame.
            var selection = window.getSelection();
            return !selection || selection.isCollapsed;
        }

        function _queueTypewriterHighlight() {
            if (_typewriterHighlightFrame) return;
            _typewriterHighlightFrame = requestAnimationFrame(function() {
                _typewriterHighlightFrame = 0;
                _updateTypewriterHighlight();
            });
        }

        function _updateTypewriterHighlight() {
            var host = document.getElementById('sceneProseHost');
            var highlight = document.getElementById('typewriterLineHighlight');
            if (_typewriterObservedHost !== host && _typewriterResizeObserver) {
                _typewriterResizeObserver.disconnect();
                _typewriterObservedHost = host;
                if (host) _typewriterResizeObserver.observe(host);
            }
            if (!host || !_typewriterCanFollow()) {
                if (highlight) highlight.hidden = true;
                return;
            }
            var coords, element;
            try {
                coords = _pmView.coordsAtPos(_pmView.state.selection.head);
                element = _pmView.domAtPos(_pmView.state.selection.head).node;
            } catch (e) {
                if (highlight) highlight.hidden = true;
                return;
            }
            if (element.nodeType !== 1) element = element.parentElement;
            var height = Math.max(coords.bottom - coords.top, parseFloat(getComputedStyle(element).lineHeight) || 0);
            if (!highlight) {
                // Outside the editable DOM: the guide never changes the
                // document, its selection, or its layout.
                highlight = document.createElement('div');
                highlight.id = 'typewriterLineHighlight';
                highlight.className = 'typewriter-line-highlight';
                highlight.setAttribute('aria-hidden', 'true');
                host.insertBefore(highlight, host.firstChild);
            }
            highlight.style.top = ((coords.top + coords.bottom - height) / 2 - host.getBoundingClientRect().top) + 'px';
            highlight.style.height = height + 'px';
            highlight.hidden = false;
        }

        function _typewriterCenterCaret() {
            if (!_typewriterCanFollow()) return;
            var scrollEl = document.querySelector('#sceneModal .modal-content');
            if (!scrollEl) return;
            var coords;
            try { coords = _pmView.coordsAtPos(_pmView.state.selection.head); } catch (e) { return; }
            var box = scrollEl.getBoundingClientRect();
            var lineMiddle = (coords.top + coords.bottom) / 2;
            var delta = lineMiddle - (box.top + box.height * TYPEWRITER_LINE_AT);
            if (Math.abs(delta) < 2) return;
            _sceneScrollIsOursUntil = performance.now() + 100;
            scrollEl.scrollTo({top: scrollEl.scrollTop + delta, behavior: 'instant'});
        }

        // Called from the editor's dispatchTransaction for every transaction.
        function typewriterAfterTransaction(tr) {
            _queueTypewriterHighlight();
            if (!_typewriterCanFollow() || tr.getMeta('pointer')) {
                _cancelTypewriterFrame();
                return;
            }
            if (!tr.docChanged && !tr.selectionSet) return;
            // After ProseMirror's own scroll-into-view for this transaction.
            _cancelTypewriterFrame();
            _typewriterFrame = requestAnimationFrame(function() {
                _typewriterFrame = 0;
                _typewriterCenterCaret();
            });
        }
        window.typewriterAfterTransaction = typewriterAfterTransaction;

        // A queued typing frame must never move the page under a pointer
        // that has just landed. Drag selections don't always carry the
        // editor's pointer metadata, so track the gesture itself as well.
        document.addEventListener('pointerdown', function(event) {
            if (!_pmEditMode || !event.target.closest || !event.target.closest('#sceneProseHost')) return;
            _typewriterPointerDown = true;
            _cancelTypewriterFrame();
            _queueTypewriterHighlight();
        }, true);
        function _typewriterEndPointer() {
            _typewriterPointerDown = false;
            _queueTypewriterHighlight();
        }
        document.addEventListener('pointerup', _typewriterEndPointer, true);
        document.addEventListener('pointercancel', _typewriterEndPointer, true);
        document.addEventListener('selectionchange', _queueTypewriterHighlight);
        document.addEventListener('focusin', _queueTypewriterHighlight);
        document.addEventListener('focusout', _queueTypewriterHighlight);
        window.addEventListener('resize', _queueTypewriterHighlight);
        window.addEventListener('blur', function() {
            _typewriterPointerDown = false;
            _cancelTypewriterFrame();
            _queueTypewriterHighlight();
        });
