        // ── Card dividers ───────────────────────────────────────────────────
        //
        // Two cards share a row: Progress and the re-entry card on
        // Overview, the two word variety cards on Analysis. Dragging the
        // divider between them (or arrow keys on it) gives one card more
        // width and the other less. The split is kept as the left card's
        // share of the row, so it holds as the window or the side panes
        // change width. Double-click resets.

        function initCardSplit(handleId, KEY, MIN_CARD) {
            var handle = document.getElementById(handleId);
            if (!handle) return;
            var layout = handle.parentElement;
            var share = null;  // left card's share of the two cards' width

            function cardsWidth() {
                return layout.getBoundingClientRect().width - handle.getBoundingClientRect().width;
            }

            function bounds(total) {
                var min = Math.min(0.5, MIN_CARD / Math.max(total, 1));
                return { min: min, max: 1 - min };
            }

            function apply(next, save) {
                var total = cardsWidth();
                if (next == null) {
                    layout.style.removeProperty('--split-left');
                    layout.style.removeProperty('--split-right');
                    share = null;
                    try { localStorage.removeItem(KEY); } catch (e) {}
                    return;
                }
                if (total > 0) {
                    var b = bounds(total);
                    next = Math.max(b.min, Math.min(b.max, next));
                }
                share = next;
                layout.style.setProperty('--split-left', (next * 1000).toFixed(1) + 'fr');
                layout.style.setProperty('--split-right', ((1 - next) * 1000).toFixed(1) + 'fr');
                handle.setAttribute('aria-valuenow', String(Math.round(next * 100)));
                if (save) {
                    try { localStorage.setItem(KEY, String(next)); } catch (e) {}
                }
            }

            function currentShare() {
                if (share != null) return share;
                var left = handle.previousElementSibling;
                var total = cardsWidth();
                return left && total > 0 ? left.getBoundingClientRect().width / total : 0.6;
            }

            handle.setAttribute('aria-valuemin', '0');
            handle.setAttribute('aria-valuemax', '100');

            handle.addEventListener('pointerdown', function (e) {
                if (e.button !== 0) return;
                e.preventDefault();
                handle.setPointerCapture(e.pointerId);
                handle.classList.add('is-dragging');
                document.body.style.userSelect = 'none';
                document.body.style.cursor = 'col-resize';
            });

            handle.addEventListener('pointermove', function (e) {
                if (!handle.hasPointerCapture(e.pointerId)) return;
                var rect = layout.getBoundingClientRect();
                var half = handle.getBoundingClientRect().width / 2;
                var total = cardsWidth();
                if (total <= 0) return;
                apply((e.clientX - rect.left - half) / total, false);
            });

            function endDrag(e) {
                if (!handle.hasPointerCapture(e.pointerId)) return;
                handle.releasePointerCapture(e.pointerId);
                handle.classList.remove('is-dragging');
                document.body.style.userSelect = '';
                document.body.style.cursor = '';
                if (share != null) apply(share, true);
            }
            handle.addEventListener('pointerup', endDrag);
            handle.addEventListener('pointercancel', endDrag);

            handle.addEventListener('dblclick', function (e) {
                e.preventDefault();
                apply(null);
            });

            handle.addEventListener('keydown', function (e) {
                if (!['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(e.key)) return;
                e.preventDefault();
                var total = cardsWidth();
                var b = bounds(total);
                var next = currentShare();
                if (e.key === 'Home') next = b.min;
                else if (e.key === 'End') next = b.max;
                else next += (e.key === 'ArrowRight' ? 1 : -1) * (e.shiftKey ? 50 : 20) / Math.max(total, 1);
                apply(next, true);
            });

            try {
                var saved = parseFloat(localStorage.getItem(KEY));
                if (saved > 0 && saved < 1) apply(saved, false);
            } catch (e) {}
        }

        initCardSplit('overviewSplitHandle', 'proseview-overview-split', 320);
        initCardSplit('varietySplitHandle', 'proseview-variety-split', 280);
