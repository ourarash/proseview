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

        function _applyTypewriterClass() {
            var mc = document.querySelector('#sceneModal .modal-content');
            if (mc) mc.classList.toggle('typewriter-scrolling', _typewriterOn);
            var btn = document.getElementById('modalTypewriterBtn');
            if (btn) {
                btn.setAttribute('aria-checked', _typewriterOn ? 'true' : 'false');
            }
        }

        function toggleTypewriterScrolling() {
            _typewriterOn = !_typewriterOn;
            try { localStorage.setItem(TYPEWRITER_KEY, _typewriterOn ? '1' : '0'); } catch (e) {}
            _applyTypewriterClass();
            if (_typewriterOn && _pmView && _pmEditMode) _typewriterCenterCaret();
        }
        window.toggleTypewriterScrolling = toggleTypewriterScrolling;

        function _typewriterCenterCaret() {
            if (!_typewriterOn || !_pmView || !_pmEditMode) return;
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
            if (!_typewriterOn || !_pmEditMode || !_pmView) return;
            if (!tr.docChanged && !(tr.selectionSet && !tr.getMeta('pointer'))) return;
            if (!_pmView.hasFocus()) return;
            // After ProseMirror's own scroll-into-view for this transaction.
            if (_typewriterFrame) cancelAnimationFrame(_typewriterFrame);
            _typewriterFrame = requestAnimationFrame(function() {
                _typewriterFrame = 0;
                _typewriterCenterCaret();
            });
        }
        window.typewriterAfterTransaction = typewriterAfterTransaction;
