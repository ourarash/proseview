        // One bubble for every info mark, including marks added after loading.
        // A top-layer popover escapes scroll clipping, including inside Settings.
        (function wireInfoTooltips() {
            let anchor = null;
            let bubble = null;
            let hideTimer = null;

            function hide() {
                clearTimeout(hideTimer);
                if (!anchor) return;
                if (bubble.hasAttribute('popover') && bubble.matches(':popover-open')) bubble.hidePopover();
                bubble.hidden = true;
                anchor = null;
            }

            function show(mark) {
                clearTimeout(hideTimer);
                if (anchor === mark) return;
                hide();
                if (!bubble) {
                    bubble = document.createElement('div');
                    bubble.className = 'info-tooltip';
                    bubble.setAttribute('role', 'tooltip');
                    // The mark already exposes this same text as its aria-label.
                    bubble.setAttribute('aria-hidden', 'true');
                    if (typeof bubble.showPopover === 'function') bubble.setAttribute('popover', 'manual');
                }
                anchor = mark;
                // Stay in the dialog's accessible subtree, outside its scroll area.
                (mark.closest('dialog[open]') || document.body).appendChild(bubble);
                bubble.textContent = mark.dataset.tip;
                bubble.hidden = false;
                bubble.style.left = '0px';
                bubble.style.top = '0px';
                if (bubble.hasAttribute('popover')) bubble.showPopover();

                position();
            }

            function position() {
                if (!anchor) return;
                const target = anchor.getBoundingClientRect();
                const hit = document.elementFromPoint(target.left + target.width / 2, target.top + target.height / 2);
                if (!anchor.isConnected || (!anchor.contains(hit) && !bubble.contains(hit))) {
                    hide();
                    return;
                }
                const viewport = window.visualViewport;
                const left = (viewport ? viewport.offsetLeft : 0) + 8;
                const top = (viewport ? viewport.offsetTop : 0) + 8;
                const width = (viewport ? viewport.width : window.innerWidth) - 16;
                const height = (viewport ? viewport.height : window.innerHeight) - 16;
                // CSS zoom scales fixed coordinates too; browser zoom already
                // reports its smaller viewport in CSS pixels.
                const scale = bubble.getBoundingClientRect().width / parseFloat(getComputedStyle(bubble).width) || 1;
                bubble.style.maxWidth = Math.min(260, width / scale) + 'px';
                bubble.style.maxHeight = height / scale + 'px';
                const box = bubble.getBoundingClientRect();
                const x = Math.max(left, Math.min(target.left + target.width / 2 - box.width / 2,
                    left + width - box.width));
                let y = target.bottom + 7;
                if (y + box.height > top + height) y = target.top - box.height - 7;
                y = Math.max(top, Math.min(y, top + height - box.height));
                bubble.style.left = x / scale + 'px';
                bubble.style.top = y / scale + 'px';
            }

            function markAt(target) {
                return target instanceof Element ? target.closest('.info-tip[data-tip]') : null;
            }

            document.addEventListener('pointerover', function(event) {
                const mark = markAt(event.target);
                if (mark) show(mark);
                else if (bubble && bubble.contains(event.target)) clearTimeout(hideTimer);
            });
            document.addEventListener('pointerout', function(event) {
                if (anchor && (anchor.contains(event.target) || bubble.contains(event.target))) {
                    hideTimer = setTimeout(function() {
                        if (anchor !== document.activeElement) hide();
                    }, 100);
                }
            });
            document.addEventListener('focusin', function(event) {
                const mark = markAt(event.target);
                if (mark) show(mark);
                else hide();
            });
            document.addEventListener('focusout', hide);
            document.addEventListener('pointerdown', function(event) {
                if (anchor && !anchor.contains(event.target) && !bubble.contains(event.target)) hide();
            }, true);
            document.addEventListener('keydown', function(event) {
                if (event.key !== 'Escape' || !anchor) return;
                event.preventDefault();
                event.stopImmediatePropagation();
                hide();
            }, true);
            document.addEventListener('scroll', function(event) {
                if (event.target !== bubble) position();
            }, true);
            document.addEventListener('close', hide, true);
            window.addEventListener('resize', hide);
            window.addEventListener('blur', hide);
            if (window.visualViewport) {
                window.visualViewport.addEventListener('resize', hide);
                window.visualViewport.addEventListener('scroll', hide);
            }
        })();
