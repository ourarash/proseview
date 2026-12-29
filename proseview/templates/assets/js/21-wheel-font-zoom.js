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
                `Hold ${modifier} and scroll in Scene, Markdown or YAML files, Book Text mode, or a diff viewer. Saved in this browser.${pinch}`;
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

        function yamlWheelZoomAnchor(pre, viewportTop) {
            const bounds = pre.getBoundingClientRect();
            if (viewportTop <= bounds.top || viewportTop >= bounds.bottom) return pre;

            // Preview and edit both paint YAML in a <pre>. Keep the same
            // character in view even when a source line wraps differently.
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

        function captureWheelFontZoomAnchor(view, scroller, fileContent, gesture) {
            if (view === 'scene') {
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
            let blocks;
            let fallback;
            if (view === 'diff') {
                const sides = scroller.querySelector('.pd-sides');
                if (sides) top = Math.max(top, sides.getBoundingClientRect().bottom);
                blocks = scroller.querySelectorAll('.pd-row, .pd-meta, .pd-fold > summary, table.diff tr');
                fallback = scroller.firstElementChild;
            } else {
                const header = document.querySelector('#file-preview-panel .modal-header');
                top = Math.max(top, header.getBoundingClientRect().bottom);
                fallback = fileContent.querySelector(':scope > .ProseMirror') || fileContent;
                blocks = fallback.children;
            }
            const yaml = fileContent?.matches('.yaml-file-view, .yaml-edit') && fileContent.querySelector('pre.fm-block');
            // Rewrapping can change which character starts the visible row.
            // Keep the same reference character for this whole gesture.
            const anchor = yaml ? (gesture.yamlAnchor ??= yamlWheelZoomAnchor(yaml, top)) :
                Array.from(blocks).find(child => child.getBoundingClientRect().bottom > top) || fallback;
            const offset = anchor.getBoundingClientRect().top;
            return () => {
                const delta = anchor.getBoundingClientRect().top - offset;
                const scale = scroller === window ? 1 : workspaceZoomFactor();
                scroller.scrollBy({top: delta / scale, behavior: 'instant'});
            };
        }

        function applyWheelFontZoom(size, view, surface, fileContent, gesture) {
            let scroller = surface;
            if (view === 'book') scroller = window;
            if (view === 'file') scroller = pageScrollContainer();
            const restore = captureWheelFontZoomAnchor(view, scroller, fileContent, gesture);
            // The manual correction owns this reflow, including in views that
            // normally let the browser pick a scroll anchor.
            const scrollElement = scroller === window ? document.scrollingElement : scroller;
            const previousAnchor = scrollElement.style.overflowAnchor;
            scrollElement.style.overflowAnchor = 'none';
            try {
                updateFontSize(size);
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
                if (target.closest('.md-mermaid-card, .pdf-pages, .repo-image, .source-wrap-detail, .source-editor, pre:not(.fm-block)')) return;

                let fileContent = null;
                let diffContent = null;
                if (view === 'scene' && target !== surface && !target.closest('#modalBody')) return;
                if (view === 'book' && surface.classList.contains('is-pages')) return;
                if (view === 'file') {
                    // Select the rendered document, not the tag under the
                    // pointer. A YAML preview also renders as a <pre>.
                    fileContent = surface.querySelector('#filePreviewBody > :is(.repo-markdown-preview, .file-edit-host, .yaml-file-view, .yaml-edit)');
                    if (!fileContent || target.closest('.file-edit-source, .repo-warn, .repo-note')) return;
                }
                if (view === 'diff') {
                    if (!surface.closest('[data-view="diff"] #diff-panel, .modal-overlay:not([hidden])')) return;
                    if (target.closest('input, button, textarea, select, .pd-sides')) return;
                    diffContent = surface.querySelector('.pd-row, .pd-meta, table.diff tr');
                    if (!diffContent) return;
                }

                const now = performance.now();
                const documentSurface = fileContent || diffContent || surface;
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
                const nextSize = normalizeModalFontSize(modalFontSize - direction * steps);
                if (nextSize !== modalFontSize) applyWheelFontZoom(nextSize, view, surface, fileContent, gesture);
                showWheelFontZoomFeedback(nextSize, surface);
            }

            for (const [view, selector] of Object.entries({
                scene: '#sceneModal .modal-content', file: '#file-preview-panel', book: '#book-panel',
                diff: '#diffModalContent, #discussDiffModalContent',
            })) {
                document.querySelectorAll(selector).forEach(surface => {
                    surface.addEventListener('wheel', event => {
                        if (view === 'diff' || root.dataset.view === view) onWheel(event, view);
                    }, {passive: false, signal});
                });
            }
        }

        document.addEventListener('DOMContentLoaded', syncWheelFontZoomListeners, {once: true});
