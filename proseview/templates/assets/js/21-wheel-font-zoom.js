        const wheelFontZoomOnMac = /Mac|iPhone|iPad/i.test(navigator.platform || '');
        const FONT_ZOOM_GESTURE_GAP = 180;
        const FONT_ZOOM_MOMENTUM_GAP = 300;
        const FONT_ZOOM_PIXELS_PER_STEP = 45;
        let wheelFontZoomEnabled = loadWheelFontZoomEnabled();
        let wheelFontZoomListeners;
        let wheelFontZoomHideTimer;
        let wheelFontZoomAnnounceTimer;

        function loadWheelFontZoomEnabled() {
            try {
                return localStorage.getItem(WHEEL_FONT_ZOOM_STORAGE_KEY) === 'true';
            } catch (err) {
                return false;
            }
        }

        function setWheelFontZoomEnabled(enabled) {
            wheelFontZoomEnabled = enabled;
            try {
                localStorage.setItem(WHEEL_FONT_ZOOM_STORAGE_KEY, String(enabled));
            } catch (err) {
                // The setting still applies in this tab.
            }
            syncWheelFontZoomListeners();
        }

        function syncWheelFontZoomSetting() {
            const toggle = document.getElementById('settingWheelFontZoom');
            if (!toggle) return;
            toggle.checked = wheelFontZoomEnabled;
            const modifier = wheelFontZoomOnMac ? '⌘' : 'Ctrl';
            const pinch = wheelFontZoomOnMac ? '' : ' Touchpad pinch may also change text size over prose.';
            document.getElementById('settingWheelFontZoomHint').textContent =
                `Hold ${modifier} and scroll to resize text in scenes, text files, Book Text mode, diffs, plans, and Inspiration articles. Saved in this browser.${pinch}`;
        }

        function clearWheelFontZoomFeedback() {
            clearTimeout(wheelFontZoomHideTimer);
            clearTimeout(wheelFontZoomAnnounceTimer);
            document.getElementById('wheelFontZoomFeedback').hidden = true;
            document.getElementById('wheelFontZoomStatus').textContent = '';
        }

        function showWheelFontZoomFeedback(size, surface) {
            const pill = document.getElementById('wheelFontZoomFeedback');
            const status = document.getElementById('wheelFontZoomStatus');
            const host = surface.closest('.modal-overlay .diff-modal') || document.body;
            if (pill.parentElement !== host) host.append(pill, status);
            const limit = size === MODAL_FONT_SIZE_MIN ? 'minimum' : size === MODAL_FONT_SIZE_MAX ? 'maximum' : '';
            pill.textContent = size + 'px' + (limit ? ` (${limit === 'minimum' ? 'min' : 'max'})` : '');
            pill.hidden = false;
            clearTimeout(wheelFontZoomHideTimer);
            clearTimeout(wheelFontZoomAnnounceTimer);
            wheelFontZoomAnnounceTimer = setTimeout(() => {
                status.textContent = `Text size ${size} pixels${limit ? `, ${limit}` : ''}`;
            }, FONT_ZOOM_GESTURE_GAP);
            wheelFontZoomHideTimer = setTimeout(clearWheelFontZoomFeedback, 1100);
        }

        function sourceWheelZoomAnchor(pre, viewportTop) {
            const bounds = pre.getBoundingClientRect();
            if (viewportTop <= bounds.top || viewportTop >= bounds.bottom) return pre;

            // Keep the same rendered character in view even when a source
            // line wraps differently at the new size.
            const walker = document.createTreeWalker(pre, NodeFilter.SHOW_TEXT);
            const nodes = [];
            for (let node = walker.nextNode(); node; node = walker.nextNode()) {
                if (node.data.trim()) nodes.push(node);
            }
            const range = document.createRange();
            function selectCharacter(node, offset) {
                range.setStart(node, offset);
                range.setEnd(node, offset + 1);
            }
            function firstVisible(count, select) {
                let low = 0;
                let high = count;
                while (low < high) {
                    const middle = Math.floor((low + high) / 2);
                    select(middle);
                    if (range.getBoundingClientRect().bottom > viewportTop) high = middle;
                    else low = middle + 1;
                }
                return low;
            }
            const index = firstVisible(nodes.length, i => selectCharacter(nodes[i], nodes[i].length - 1));
            const node = nodes[index];
            if (!node) return pre;
            const offset = firstVisible(node.length, i => selectCharacter(node, i));
            selectCharacter(node, offset);
            return range;
        }

        function captureWheelFontZoomAnchor(view, scroller, content, gesture) {
            if (view === 'scene' && !content) {
                const anchor = _sceneReadingAnchor();
                return () => _restoreSceneReadingAnchor(anchor);
            }
            if (view === 'book') {
                // A zoom chosen by the reader takes precedence over the
                // opening scroll scheduled while the book finishes laying out.
                _bookLanding++;
                const anchor = _bookReadingAnchor();
                return () => _restoreBookReadingAnchor(anchor);
            }
            const viewportTop = scroller === window ? 0 : scroller.getBoundingClientRect().top;
            let top = viewportTop;
            let fallback = content;
            let blocks = content?.children;
            let pre;
            if (view === 'diff') {
                const sides = scroller.querySelector('.pd-sides');
                if (sides) top = Math.max(top, sides.getBoundingClientRect().bottom);
                blocks = scroller.querySelectorAll('.pd-row, .pd-meta, .pd-fold > summary, table.diff tr');
                fallback = scroller.firstElementChild;
            } else if (view === 'file') {
                const header = document.querySelector('#file-preview-panel .modal-header');
                top = Math.max(top, header.getBoundingClientRect().bottom);
                fallback = content.querySelector(':scope > .ProseMirror') || content;
                blocks = fallback.children;
                if (content.matches('.repo-plain-text')) pre = content;
                else if (content.matches('.yaml-file-view, .yaml-edit')) pre = content.querySelector('pre.fm-block');
            } else if (view === 'scene') {
                const header = scroller.querySelector('.modal-header:not([data-toolbar-hidden="true"])');
                if (header) top = Math.max(top, header.getBoundingClientRect().bottom);
                pre = content.querySelector(':scope > pre');
            }
            // Rewrapping can change which character starts the visible row.
            // Keep the same reference character for this whole gesture.
            const anchor = pre ? (gesture.sourceAnchor ??= sourceWheelZoomAnchor(pre, top)) :
                Array.from(blocks).find(child => child.getBoundingClientRect().bottom > top) || fallback;
            const bounds = anchor.getBoundingClientRect();
            // A native textarea has no DOM ranges. Preserve the position
            // within its visible box and within its internal scroll area.
            const field = anchor instanceof HTMLTextAreaElement ? anchor : null;
            const fraction = field ? Math.max(0, Math.min(1, (top - bounds.top) / bounds.height)) : 0;
            const innerScroll = field ? field.scrollTop / Math.max(1, field.scrollHeight - field.clientHeight) : 0;
            const offset = bounds.top + bounds.height * fraction;
            return () => {
                if (field) field.scrollTop = innerScroll * (field.scrollHeight - field.clientHeight);
                const after = anchor.getBoundingClientRect();
                const delta = after.top + after.height * fraction - offset;
                const scale = scroller === window ? 1 : workspaceZoomFactor();
                if (view === 'scene' && delta) _sceneScrollIsOursUntil = performance.now() + 100;
                scroller.scrollBy({top: delta / scale, behavior: 'instant'});
            };
        }

        function applyWheelFontZoom(view, surface, content, gesture, resize) {
            let scroller = surface;
            if (view === 'book') scroller = window;
            if (view === 'file' || view === 'plan') scroller = pageScrollContainer();
            if (view === 'inspiration') scroller = content;
            const restore = captureWheelFontZoomAnchor(view, scroller, content, gesture);
            // The manual correction owns this reflow, including in views that
            // normally let the browser pick a scroll anchor.
            const scrollElement = scroller === window ? document.scrollingElement : scroller;
            const previousAnchor = scrollElement.style.overflowAnchor;
            scrollElement.style.overflowAnchor = 'none';
            try {
                resize();
                restore();
            } finally {
                scrollElement.style.overflowAnchor = previousAnchor;
            }
        }

        function syncWheelFontZoomListeners() {
            if (document.readyState === 'loading') return;
            if (!wheelFontZoomEnabled) {
                if (wheelFontZoomListeners) wheelFontZoomListeners.abort();
                wheelFontZoomListeners = null;
                clearWheelFontZoomFeedback();
                return;
            }
            if (wheelFontZoomListeners) return;
            wheelFontZoomListeners = new AbortController();
            const signal = wheelFontZoomListeners.signal;
            const root = document.documentElement;
            let gesture = null;
            let lastUnmodifiedWheelAt = -Infinity;

            window.addEventListener('wheel', event => {
                if (event.metaKey || event.ctrlKey) return;
                gesture = null;
                if (!event.altKey && !event.shiftKey) lastUnmodifiedWheelAt = performance.now();
            }, {capture: true, passive: true, signal});
            window.addEventListener('keyup', event => {
                if (event.key === (wheelFontZoomOnMac ? 'Meta' : 'Control')) gesture = null;
            }, {capture: true, signal});
            window.addEventListener('blur', () => { gesture = null; }, {signal});

            function onWheel(event, view) {
                const surface = event.currentTarget;
                const target = event.target;
                if (root.classList.contains('pv-phone') || event.defaultPrevented || event.altKey || event.shiftKey) return;
                const hasModifier = wheelFontZoomOnMac ? event.metaKey && !event.ctrlKey : event.ctrlKey && !event.metaKey;
                if (!hasModifier || !(target instanceof Element)) return;
                // Read deltaMode first: some browsers report different units
                // depending on whether the listener has checked it.
                const mode = event.deltaMode;
                const deltaY = event.deltaY;
                const deltaX = event.deltaX;
                if (!deltaY && !deltaX) return;
                const vertical = deltaY !== 0 && Math.abs(deltaY) >= Math.abs(deltaX);
                if (target.closest('.modal-header, .scene-toolbar-popover, #fileEditBar, .book-header, #bookIntro, #bookNav')) return;
                if (target.closest('.md-mermaid-card, .pdf-pages, .repo-image')) return;
                const sceneSource = view === 'scene' && target.closest('.source-wrap-column-box');
                if (!sceneSource && target.closest('.source-wrap-detail, .source-editor, pre:not(.fm-block, .repo-plain-text)')) return;

                let content = sceneSource || null;
                let diffContent = null;
                let articleSlider = null;
                if (view === 'scene' && target !== surface && !target.closest('#modalBody')) return;
                if (view === 'book' && surface.classList.contains('is-pages')) return;
                if (view === 'file') {
                    // Select the rendered document, not the tag under the
                    // pointer. A YAML preview also renders as a <pre>.
                    content = surface.querySelector('#filePreviewBody > :is(.repo-markdown-preview, .repo-plain-text, .file-edit-host, .file-edit-source, .yaml-file-view, .yaml-edit)');
                    if (!content || target.closest('.repo-warn, .repo-note')) return;
                }
                if (view === 'diff') {
                    if (!surface.closest('[data-view="diff"] #diff-panel, .modal-overlay:not([hidden])')) return;
                    if (target.closest('input, button, textarea, select, .pd-sides')) return;
                    diffContent = surface.querySelector('.pd-row, .pd-meta, table.diff tr');
                    if (!diffContent) return;
                }
                if (view === 'plan') {
                    if (root.dataset.view || !root.hasAttribute('data-plan-page') || target.closest('button, input, select')) return;
                    content = target.closest('.plan-markdown, .plan-source-input, #planNotes textarea');
                    if (!content || content.disabled) return;
                }
                if (view === 'inspiration') {
                    if (!surface.open || target.closest('button, input, select, img, figure')) return;
                    content = target.closest('.rr-reader-body');
                    if (!content?.querySelector('.rr-reader-para, .rr-reader-heading, .rr-reader-quote, .rr-reader-list')) return;
                    articleSlider = surface.querySelector('.rr-text-size-slider');
                    if (!articleSlider) return;
                }

                const now = performance.now();
                const documentSurface = content || diffContent || surface;
                if (!gesture || gesture.surface !== documentSurface || now - gesture.last > FONT_ZOOM_GESTURE_GAP) {
                    const momentum = wheelFontZoomOnMac && now - lastUnmodifiedWheelAt < FONT_ZOOM_MOMENTUM_GAP;
                    gesture = {surface: documentSurface, last: now, claimed: vertical && event.cancelable && !momentum, pixels: 0};
                }
                gesture.last = now;
                if (!deltaY) return;
                // Once the browser owns a stream, leave subsequent events in
                // that stream alone, even if they become cancelable again.
                if (!event.cancelable) gesture.claimed = false;
                if (!gesture.claimed) return;
                // Keep ownership through diagonal input, even for events
                // whose horizontal movement is too large to resize text.
                event.preventDefault();
                if (!vertical) return;

                const direction = Math.sign(deltaY);
                let steps = 1;
                if (mode === WheelEvent.DOM_DELTA_PIXEL) {
                    if (Math.sign(gesture.pixels) !== direction) gesture.pixels = 0;
                    const total = Math.abs(gesture.pixels) + Math.abs(deltaY);
                    steps = Math.min(2, Math.floor(total / FONT_ZOOM_PIXELS_PER_STEP));
                    gesture.pixels = direction * (total % FONT_ZOOM_PIXELS_PER_STEP);
                    if (!steps) return;
                } else {
                    gesture.pixels = 0;
                }
                if (articleSlider) {
                    const value = Number(articleSlider.value);
                    const next = Math.max(Number(articleSlider.min), Math.min(Number(articleSlider.max),
                        value - direction * steps * Number(articleSlider.step)));
                    if (value !== next) applyWheelFontZoom(view, surface, content, gesture, () => {
                        articleSlider.value = String(next);
                        articleSlider.dispatchEvent(new Event('input'));
                    });
                    return;
                }
                const nextSize = normalizeModalFontSize(modalFontSize - direction * steps);
                if (nextSize !== modalFontSize) {
                    applyWheelFontZoom(view, surface, content, gesture, () => updateFontSize(nextSize));
                }
                showWheelFontZoomFeedback(nextSize, surface);
            }

            for (const [view, selector] of Object.entries({
                scene: '#sceneModal .modal-content', file: '#file-preview-panel', book: '#book-panel',
                diff: '#diffModalContent, #discussDiffModalContent', plan: '#planPageRoot', inspiration: '#rrReaderDialog',
            })) {
                document.querySelectorAll(selector).forEach(surface => {
                    surface.addEventListener('wheel', event => {
                        if (['diff', 'plan', 'inspiration'].includes(view) || root.dataset.view === view) onWheel(event, view);
                    }, {passive: false, signal});
                });
            }
        }

        document.addEventListener('DOMContentLoaded', syncWheelFontZoomListeners, {once: true});
