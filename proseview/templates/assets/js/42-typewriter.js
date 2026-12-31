        // ── Typewriter scrolling ──────────────────────────────────────────
        // While editing, moving to a new line brings it to one height on screen
        // and the page moves under it, as on a typewriter, so the eyes never
        // chase the caret down to the bottom edge. Clicks and same-line edits
        // keep the page still so fixing a typo never yanks the text away.
        var TYPEWRITER_KEY = 'proseview-typewriter';
        // How far down the reading column the line sits (a little above the middle).
        var TYPEWRITER_LINE_AT = 0.42;
        var _typewriterOn = false;
        try { _typewriterOn = localStorage.getItem(TYPEWRITER_KEY) === '1'; } catch (e) {}
        var _typewriterFrame = 0;
        var _typewriterPointerDown = false;
        var _typewriterHighlightFrame = 0;
        var _typewriterObservedHost = null;
        var _typewriterCaretAffinity = null;
        var _typewriterHighlightLine = null;
        var _typewriterVerticalDirection = 0;
        var _typewriterResizeObserver = typeof ResizeObserver === 'function'
            ? new ResizeObserver(_invalidateTypewriterHighlight) : null;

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

        function typewriterCaretLine(preferDom) {
            if (!_typewriterCanFollow()) return null;
            var host = document.getElementById('sceneProseHost');
            if (!host) return null;
            try {
                // After a click, native selection can lead ProseMirror's state
                // until the next sync. Read the line the writer actually clicked
                // so the first keypress there does not look like a line jump.
                var coords = null;
                if (preferDom) {
                    var selection = window.getSelection();
                    if (selection && selection.isCollapsed && selection.rangeCount
                            && selection.focusNode && _pmView.dom.contains(selection.focusNode)) {
                        var domPos = null;
                        try { domPos = _pmView.posAtDOM(selection.focusNode, selection.focusOffset); } catch (e) {}
                        if (domPos !== null && domPos !== _pmView.state.selection.head) {
                            var rect = selection.getRangeAt(0).getBoundingClientRect();
                            coords = rect.height > 0 ? rect : _pmView.coordsAtPos(domPos);
                        }
                    }
                }
                if (!coords) coords = _typewriterCaretCoords();
                var top = host.getBoundingClientRect().top;
                var highlight = document.getElementById('typewriterLineHighlight');
                return {host: host, top: coords.top - top, bottom: coords.bottom - top,
                    highlighted: !!highlight && !highlight.hidden};
            } catch (e) { return null; }
        }

        function _typewriterSameLine(before, after) {
            return before && after && before.host === after.host
                && _typewriterRowsOverlap(before, after);
        }

        function _typewriterRowsOverlap(before, after) {
            return Math.max(before.top, after.top) < Math.min(before.bottom, after.bottom);
        }

        function _typewriterCaretCoords() {
            var pos = _pmView.state.selection.head;
            var affinity = _typewriterCaretAffinity;
            return _pmView.coordsAtPos(pos, affinity && affinity.view === _pmView && affinity.pos === pos ? -1 : 1);
        }

        function typewriterBeforeKeydown(event) {
            _typewriterVerticalDirection = !event.altKey && !event.ctrlKey && !event.metaKey && !event.shiftKey
                ? (event.key === 'ArrowUp' ? -1 : event.key === 'ArrowDown' ? 1 : 0) : 0;
        }

        function _typewriterVerticalAffinity(previousLine, direction) {
            var pos = _pmView.state.selection.head;
            var hostTop = previousLine.host.getBoundingClientRect().top;
            var middle = (previousLine.top + previousLine.bottom) / 2;
            function distance(side) {
                var coords = _pmView.coordsAtPos(pos, side);
                var line = {top: coords.top - hostTop, bottom: coords.bottom - hostTop};
                if (_typewriterRowsOverlap(previousLine, line)) return Infinity;
                var delta = direction * ((line.top + line.bottom) / 2 - middle);
                return delta > 0 ? delta : Infinity;
            }
            // Up/Down can also land at an ambiguous soft wrap. Choose the
            // nearest row in the key's direction, rather than skipping a row.
            if (distance(-1) < distance(1)) {
                _typewriterCaretAffinity = {view: _pmView, pos: pos};
            }
        }

        function typewriterLineBoundary(direction, extend) {
            return function(state, dispatch, view) {
                if (!_typewriterOn || !_pmEditMode || view !== _pmView || !state.selection.$head.parent.isTextblock) return false;
                var selection = view.dom.ownerDocument.getSelection();
                if (!selection || typeof selection.modify !== 'function' || !view.dom.contains(selection.focusNode)) return false;
                if (!dispatch) return true;
                var before = _typewriterCaretCoords();
                // Find the boundary from a collapsed caret: extending a
                // selection by a line boundary can stall at a soft wrap.
                // After End at a soft wrap the caret shows at the end of
                // this row, but that offset also starts the next one, so
                // step back a character to stay on the row the writer sees.
                var head = state.selection.head;
                var from = head;
                var affinity = _typewriterCaretAffinity;
                if (affinity && affinity.view === view && affinity.pos === head
                        && state.selection.$head.parentOffset > 0) {
                    from = head - 1;
                }
                var start = view.domAtPos(from);
                selection.collapse(start.node, start.offset);
                // Native Home/End can scroll the whole document on macOS.
                // Let the browser locate the boundary of this wrapped line.
                selection.modify('move', direction, 'lineboundary');
                head = view.posAtDOM(selection.focusNode, selection.focusOffset);
                var anchor = extend ? state.selection.anchor : head;
                var tr = state.tr.setSelection(window._PM.TextSelection.create(state.doc, anchor, head));
                // At a soft wrap the same document offset can mean the end
                // of this line or the start of the next. Preserve End's side.
                if (!_typewriterRowsOverlap(before, view.coordsAtPos(head))
                        && _typewriterRowsOverlap(before, view.coordsAtPos(head, -1))) {
                    tr.setMeta('typewriterCaretAffinity', true);
                }
                dispatch(tr);
                return true;
            };
        }

        function _queueTypewriterHighlight() {
            if (_typewriterHighlightFrame) return;
            _typewriterHighlightFrame = requestAnimationFrame(function() {
                _typewriterHighlightFrame = 0;
                _updateTypewriterHighlight();
            });
        }

        function _invalidateTypewriterHighlight() {
            _typewriterHighlightLine = null;
            _queueTypewriterHighlight();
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
                coords = _typewriterCaretCoords();
                element = _pmView.domAtPos(_pmView.state.selection.head).node;
            } catch (e) {
                if (highlight) highlight.hidden = true;
                return;
            }
            if (element.nodeType !== 1) element = element.parentElement;
            var box = host.getBoundingClientRect();
            var line = {host: host, view: _pmView, width: box.width,
                top: coords.top - box.top, bottom: coords.bottom - box.top};
            // Inline fonts can have different glyph heights on the same row.
            // Keep the existing guide until the caret reaches another row.
            if (highlight && _typewriterSameLine(_typewriterHighlightLine, line)
                    && _typewriterHighlightLine.view === _pmView && _typewriterHighlightLine.width === line.width) {
                highlight.hidden = false;
                return;
            }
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
            _typewriterHighlightLine = line;
            highlight.style.top = ((coords.top + coords.bottom - height) / 2 - box.top) + 'px';
            highlight.style.height = height + 'px';
            highlight.hidden = false;
        }

        function _typewriterCenterCaret() {
            if (!_typewriterCanFollow()) return;
            var scrollEl = document.querySelector('#sceneModal .modal-content');
            if (!scrollEl) return;
            var coords;
            try { coords = _typewriterCaretCoords(); } catch (e) { return; }
            var box = scrollEl.getBoundingClientRect();
            var lineMiddle = (coords.top + coords.bottom) / 2;
            var delta = lineMiddle - (box.top + box.height * TYPEWRITER_LINE_AT);
            if (Math.abs(delta) < 2) return;
            _sceneScrollIsOursUntil = performance.now() + 100;
            scrollEl.scrollTo({top: scrollEl.scrollTop + delta, behavior: 'instant'});
        }

        // Called from the editor's dispatchTransaction for every transaction.
        function typewriterAfterTransaction(tr, previousLine) {
            var verticalDirection = _typewriterVerticalDirection;
            if (tr.docChanged || tr.selectionSet) _typewriterVerticalDirection = 0;
            if (tr.getMeta('typewriterCaretAffinity')) {
                _typewriterCaretAffinity = {view: _pmView, pos: _pmView.state.selection.head};
            } else if (tr.docChanged || tr.selectionSet || tr.getMeta('pointer')) {
                _typewriterCaretAffinity = null;
            }
            if (verticalDirection && previousLine && !tr.docChanged && tr.selectionSet
                    && !tr.getMeta('pointer') && _typewriterCanFollow()) {
                _typewriterVerticalAffinity(previousLine, verticalDirection);
            }
            if (tr.docChanged) _typewriterHighlightLine = null;
            _queueTypewriterHighlight();
            if (!_typewriterCanFollow() || tr.getMeta('pointer')) {
                _cancelTypewriterFrame();
                return;
            }
            if (!tr.docChanged && !tr.selectionSet) return;
            if (previousLine && (tr.docChanged || previousLine.highlighted)
                    && _typewriterSameLine(previousLine, typewriterCaretLine())) return;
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
            _typewriterCaretAffinity = null;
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
        window.addEventListener('resize', _invalidateTypewriterHighlight);
        window.addEventListener('blur', function() {
            _typewriterPointerDown = false;
            _cancelTypewriterFrame();
            _queueTypewriterHighlight();
        });
