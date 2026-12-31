        // Tip text is plain text with a light shape: each line is a
        // paragraph, and lines starting "- " are a bulleted list. Built from
        // text nodes only, so a tip can never carry markup.
        function tipNodes(text) {
            const frag = document.createDocumentFragment();
            let list = null;
            String(text == null ? '' : text).split('\n').forEach(function(raw) {
                const line = raw.trim();
                if (!line) { list = null; return; }
                const item = line.match(/^[-\u2022]\s+(.*)$/);
                if (item) {
                    if (!list) {
                        list = document.createElement('ul');
                        list.className = 'tip-list';
                        frag.appendChild(list);
                    }
                    const li = document.createElement('li');
                    li.textContent = item[1];
                    list.appendChild(li);
                    return;
                }
                list = null;
                const p = document.createElement('p');
                p.className = 'tip-p';
                p.textContent = line;
                frag.appendChild(p);
            });
            return frag;
        }
        window.tipNodes = tipNodes;

        // The same words read aloud: one line, no bullets.
        function tipPlain(text) {
            return String(text == null ? '' : text).split('\n')
                .map(function(l) { return l.trim().replace(/^[-\u2022]\s+/, ''); })
                .filter(Boolean)
                .map(function(l) { return /[.!?:)]$/.test(l) ? l : l + '.'; })
                .join(' ');
        }
        window.tipPlain = tipPlain;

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
            const EDIT = '.scene-edit-bar [data-tip]';
            const isFast = function(el) {
                return !!(el && (el.matches(BAR) || el.hasAttribute('data-tip-fast')));
            };
            // Controls whose tip is a sentence use this bubble too, not the
            // browser's small title tooltip: shown after a short hover, at
            // once on keyboard focus, below the control.
            // Writer's-block controls set data-tip without has-tip; they once
            // drew their own CSS bubble, which lost line breaks and clipped.
            const HOVER = '.has-tip[data-tip], .fm-age[data-tip], .fm-sync-btn[data-tip], .pm-annotation-unstick[data-tip], '
                + '.scene-prev-tail-jump[data-tip], .scene-view-btn[data-tip], .scene-overview-card-words[data-tip], '
                + '.scene-overview-card-beat dt[data-tip], .scene-bookmark-tick[data-tip], ' + EDIT;
            const DELAYED = BAR + ', ' + HOVER;

            function hide() {
                clearTimeout(hideTimer);
                clearTimeout(showTimer);
                if (!anchor) return;
                if (bubble.hasAttribute('popover') && bubble.matches(':popover-open')) bubble.hidePopover();
                bubble.hidden = true;
                anchor = null;
            }

            // Shown for keyboard focus: the tip is how the control is named
            // there, so it shows even where every side has another control.
            let byKeyboard = false;
            function show(mark, keyboard) {
                byKeyboard = !!keyboard;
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
                    text.appendChild(tipNodes(mark.dataset.tip));
                    bubble.append(title, text);
                } else {
                    bubble.classList.remove('is-bar-tip');
                    bubble.replaceChildren(tipNodes(mark.dataset.tip));
                }
                // A control's tip never sits between the pointer and what is under it.
                bubble.classList.toggle('is-hover-tip', mark.matches(HOVER));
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
                bubble.style.maxWidth = Math.min(anchor.matches(HOVER) ? 260 : 320, width / scale) + 'px';
                bubble.style.maxHeight = height / scale + 'px';
                const box = bubble.getBoundingClientRect();
                if (anchor.matches(BAR)) {
                    const bx = Math.min(target.right + 8, left + width - box.width);
                    const by = Math.max(top, Math.min(target.top + target.height / 2 - box.height / 2, top + height - box.height));
                    bubble.style.left = bx / scale + 'px';
                    bubble.style.top = by / scale + 'px';
                    return;
                }
                const clampX = function(x) { return Math.max(left, Math.min(x, left + width - box.width)); };
                const clampY = function(y) { return Math.max(top, Math.min(y, top + height - box.height)); };
                const cx = clampX(target.left + target.width / 2 - box.width / 2);
                const cy = clampY(target.top + target.height / 2 - box.height / 2);
                const sides = [
                    {x: cx, y: target.bottom + 7},
                    {x: cx, y: target.top - box.height - 7},
                    {x: target.left - box.width - 8, y: cy},
                    {x: target.right + 8, y: cy}
                ];
                let place = null;
                if (anchor.matches(HOVER)) {
                    // A control's tip goes where it covers no other control,
                    // trying below, above, left and right; with no clear side
                    // it does not show.
                    const controls = _tipNearbyControls(target, box);
                    const always = anchor.closest('[data-tip-always]');
                    place = sides.filter(function(c) {
                        return c.x >= left && c.y >= top && c.x + box.width <= left + width && c.y + box.height <= top + height;
                    }).filter(function(c) {
                        return !controls.some(function(r) {
                            return r.left < c.x + box.width && r.right > c.x && r.top < c.y + box.height && r.bottom > c.y;
                        });
                    })[0];
                    if (!place && !byKeyboard && !always) { hide(); return; }
                    if (!place) {
                        let y;
                        if (always && !byKeyboard) {
                            y = target.top - box.height - 7;
                            if (y < top) y = target.bottom + 7;
                        } else {
                            y = target.bottom + 7;
                            if (y + box.height > top + height) y = target.top - box.height - 7;
                        }
                        place = {x: cx, y: clampY(y)};
                    }
                } else {
                    let y = target.bottom + 7;
                    if (y + box.height > top + height) y = target.top - box.height - 7;
                    place = {x: cx, y: clampY(y)};
                }
                bubble.style.left = place.x / scale + 'px';
                bubble.style.top = place.y / scale + 'px';
            }

            // Buttons, fields and links near a control, other than the
            // control itself: what its tip must not sit on.
            const CONTROLS = 'button, a[href], input:not([type="hidden"]), select, textarea, summary, [role="button"], [role="tab"], [role="switch"], [role="menuitem"], [contenteditable="true"]';
            function _tipNearbyControls(target, box) {
                const reach = {left: target.left - box.width - 12, right: target.right + box.width + 12,
                               top: target.top - box.height - 12, bottom: target.bottom + box.height + 12};
                const out = [];
                document.querySelectorAll(CONTROLS).forEach(function(el) {
                    if (el === anchor || el.contains(anchor) || anchor.contains(el) || bubble.contains(el)) return;
                    const r = el.getBoundingClientRect();
                    if (!r.width || !r.height) return;
                    if (r.right < reach.left || r.left > reach.right || r.bottom < reach.top || r.top > reach.bottom) return;
                    // Hidden behind something else (a closed menu, a covered pane): not in the way.
                    const hit = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
                    if (!hit || !(el === hit || el.contains(hit) || hit.contains(el))) return;
                    out.push(r);
                });
                return out;
            }

            // Controls that still carry a plain title get the same bubble: the
            // title moves to data-tip the first time the control is pointed at
            // or focused, so the browser's own small tip never shows beside it.
            const TITLED = 'button[title], a[href][title], [role="button"][title], [role="tab"][title], select[title], summary[title], th[title]';
            function adoptTitle(target) {
                const control = target.closest(TITLED);
                // A control that sets a fresh title later (its state changed)
                // gets the new words; one with its own data-tip keeps it.
                if (!control || (control.dataset.tip && !control.dataset.tipAdopted) || control.closest('.ProseMirror, .info-tooltip')) return;
                const tip = control.getAttribute('title').trim();
                control.removeAttribute('title');
                if (!tip) return;
                const name = (control.getAttribute('aria-label') || control.textContent || '').trim();
                // The words stay with the control for screen readers.
                if (!name) control.setAttribute('aria-label', tip);
                else if (name !== tip && !control.hasAttribute('aria-description')) control.setAttribute('aria-description', tip);
                if (control.dataset.tipAdopted && control.getAttribute('aria-description') === control.dataset.tip) control.setAttribute('aria-description', tip);
                if (control.dataset.tipAdopted && control.getAttribute('aria-label') === control.dataset.tip) control.setAttribute('aria-label', tip);
                control.dataset.tip = tip;
                control.dataset.tipAdopted = 'true';
                control.classList.add('has-tip');
            }

            function markAt(target) {
                if (!(target instanceof Element)) return null;
                adoptTitle(target);
                return target.closest('.info-tip[data-tip], ' + DELAYED);
            }

            // A control that was just pressed shows no tip again until the
            // pointer leaves it, so clicking it over and over never shows one.
            let pressed = null;
            document.addEventListener('pointerover', function(event) {
                const mark = markAt(event.target);
                if (pressed && !(mark && pressed === mark) && !pressed.contains(event.target)) pressed = null;
                if (mark && mark.matches(DELAYED)) {
                    if (anchor === mark) { clearTimeout(hideTimer); return; }
                    if (mark === pressed) return;
                    clearTimeout(showTimer);
                    // Moving along fast-tip controls with a tip open swaps it at once.
                    if (anchor && isFast(anchor) && isFast(mark)) show(mark);
                    // A control's own tip waits longer: it is for a pause, not a pass.
                    else {
                        // Close the previous tip before scheduling its neighbor.
                        hide();
                        showTimer = setTimeout(function() { if (mark !== pressed) show(mark); }, isFast(mark) ? 300 : 700);
                    }
                } else if (mark) show(mark);
                else if (bubble && bubble.contains(event.target)) clearTimeout(hideTimer);
            });
            document.addEventListener('pointerout', function(event) {
                const pending = markAt(event.target);
                if (pending && pending.matches(DELAYED) && !pending.contains(event.relatedTarget)) clearTimeout(showTimer);
                if (anchor && (anchor.contains(event.target) || bubble.contains(event.target))) {
                    hideTimer = setTimeout(function() {
                        if (anchor !== document.activeElement) hide();
                    }, 100);
                }
            });
            document.addEventListener('focusin', function(event) {
                const mark = markAt(event.target);
                // A click focuses the button too; only the keyboard shows it at once.
                if (mark && mark.matches(DELAYED) && !mark.matches(':focus-visible')) return;
                if (mark) show(mark, true);
                else hide();
            });
            document.addEventListener('focusout', hide);
            document.addEventListener('pointerdown', function(event) {
                if (anchor && !anchor.contains(event.target) && !bubble.contains(event.target)) hide();
                else if (anchor && anchor.matches(DELAYED)) hide();
                clearTimeout(showTimer);
                const mark = markAt(event.target);
                pressed = mark && mark.matches(DELAYED) ? mark : null;
            }, true);
            // Keyboard activation dismisses a control's tooltip just like a pointer press.
            document.addEventListener('click', function(event) {
                if (anchor && anchor.matches(DELAYED) && anchor.contains(event.target)) hide();
            });
            document.addEventListener('keydown', function(event) {
                if (event.key !== 'Escape' || !anchor) return;
                // A button's own tip, once its title, goes with Esc but leaves
                // the key to the button's surroundings, as the browser's
                // tooltip did: Esc still stops a sample or closes a menu.
                var adopted = anchor.hasAttribute('data-tip-adopted');
                hide();
                if (adopted || (typeof scOwnsEscape === 'function' && scOwnsEscape(event.target))) return;
                event.preventDefault();
                event.stopImmediatePropagation();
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
