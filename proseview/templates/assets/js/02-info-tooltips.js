        // One bubble for every info mark, including marks added after loading.
        // A top-layer popover escapes scroll clipping, including inside Settings.
        (function wireInfoTooltips() {
            let anchor = null;
            let bubble = null;
            let hideTimer = null;
            let showTimer = null;
            // Activity bar buttons say what each view is for: the name, a
            // short line under it, and the shortcut if there is one. Shown to
            // the right of the bar after a short hover, at once on keyboard
            // focus.
            const BAR = '.activity-btn[data-tip]';

            function hide() {
                clearTimeout(hideTimer);
                clearTimeout(showTimer);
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
                if (mark.matches(BAR)) {
                    bubble.classList.add('is-bar-tip');
                    bubble.replaceChildren();
                    const title = document.createElement('span');
                    title.className = 'info-tooltip-title';
                    title.textContent = mark.getAttribute('aria-label') || '';
                    if (mark.dataset.tipKey) {
                        const key = document.createElement('kbd');
                        key.className = 'info-tooltip-key';
                        key.textContent = mark.dataset.tipKey;
                        title.appendChild(key);
                    }
                    const text = document.createElement('span');
                    text.className = 'info-tooltip-text';
                    text.textContent = mark.dataset.tip;
                    bubble.append(title, text);
                } else {
                    bubble.classList.remove('is-bar-tip');
                    bubble.textContent = mark.dataset.tip;
                }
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
                if (anchor.matches(BAR)) {
                    const bx = Math.min(target.right + 8, left + width - box.width);
                    const by = Math.max(top, Math.min(target.top + target.height / 2 - box.height / 2, top + height - box.height));
                    bubble.style.left = bx / scale + 'px';
                    bubble.style.top = by / scale + 'px';
                    return;
                }
                const x = Math.max(left, Math.min(target.left + target.width / 2 - box.width / 2,
                    left + width - box.width));
                let y = target.bottom + 7;
                if (y + box.height > top + height) y = target.top - box.height - 7;
                y = Math.max(top, Math.min(y, top + height - box.height));
                bubble.style.left = x / scale + 'px';
                bubble.style.top = y / scale + 'px';
            }

            function markAt(target) {
                return target instanceof Element ? target.closest('.info-tip[data-tip], ' + BAR) : null;
            }

            document.addEventListener('pointerover', function(event) {
                const mark = markAt(event.target);
                if (mark && mark.matches(BAR)) {
                    if (anchor === mark) { clearTimeout(hideTimer); return; }
                    clearTimeout(showTimer);
                    // Moving along the bar with a tip open swaps it at once.
                    if (anchor && anchor.matches(BAR)) show(mark);
                    else showTimer = setTimeout(function() { show(mark); }, 300);
                } else if (mark) show(mark);
                else if (bubble && bubble.contains(event.target)) clearTimeout(hideTimer);
            });
            document.addEventListener('pointerout', function(event) {
                const pending = markAt(event.target);
                if (pending && pending.matches(BAR) && !pending.contains(event.relatedTarget)) clearTimeout(showTimer);
                if (anchor && (anchor.contains(event.target) || bubble.contains(event.target))) {
                    hideTimer = setTimeout(function() {
                        if (anchor !== document.activeElement) hide();
                    }, 100);
                }
            });
            document.addEventListener('focusin', function(event) {
                const mark = markAt(event.target);
                // A click focuses the button too; only the keyboard shows it at once.
                if (mark && mark.matches(BAR) && !mark.matches(':focus-visible')) return;
                if (mark) show(mark);
                else hide();
            });
            document.addEventListener('focusout', hide);
            document.addEventListener('pointerdown', function(event) {
                if (anchor && !anchor.contains(event.target) && !bubble.contains(event.target)) hide();
                else if (anchor && anchor.matches(BAR)) hide();
                clearTimeout(showTimer);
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
