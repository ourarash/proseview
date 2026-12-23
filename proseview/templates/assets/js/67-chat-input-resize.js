// Keep the native bottom grip and offer the same height adjustment at the top.
function wireChatInputResize(input, label, onResize) {
    var wrap = input.parentElement;
    wrap.classList.add('chat-input-resizable');
    var handle = document.createElement('div');
    handle.className = 'chat-input-resize-handle';
    handle.tabIndex = 0;
    handle.setAttribute('role', 'separator');
    handle.setAttribute('aria-orientation', 'horizontal');
    handle.setAttribute('aria-label', label);
    handle.setAttribute('aria-controls', input.id);
    handle.title = 'Drag up or down to resize · Arrow keys to adjust';
    wrap.appendChild(handle);

    function metrics() {
        var style = getComputedStyle(input);
        return {height: parseFloat(style.height) || input.offsetHeight,
            min: parseFloat(style.minHeight) || 0,
            max: parseFloat(style.maxHeight) || Infinity};
    }
    function sync() {
        var size = metrics();
        handle.setAttribute('aria-valuemin', Math.round(size.min));
        if (Number.isFinite(size.max)) handle.setAttribute('aria-valuemax', Math.round(size.max));
        handle.setAttribute('aria-valuenow', Math.round(Math.max(size.min, size.height)));
    }
    function captureHistory() {
        var id = input.id === 'groupInput' ? 'groupBody' : (input.id === 'btwInput' ? 'btwTabPanel' : 'discussLog');
        var log = document.getElementById(id);
        if (!log || !log.clientHeight) return null;
        return {log: log, height: log.clientHeight, top: log.scrollTop,
            atBottom: log.scrollHeight - log.scrollTop - log.clientHeight <= 1};
    }
    function followHistory(state) {
        if (!state || !state.log.isConnected || !state.log.clientHeight) return;
        var log = state.log, behavior = log.style.scrollBehavior;
        // Resizing must track the pointer immediately, even in smooth-scroll chats.
        log.style.scrollBehavior = 'auto';
        log.scrollTop = state.atBottom ? log.scrollHeight : state.top + state.height - log.clientHeight;
        log.style.scrollBehavior = behavior;
    }
    function resize(height, automatic) {
        var size = metrics();
        var history = captureHistory();
        // A restored draft may settle its height after the saved reading
        // position. Keep older messages at that position until editing resumes.
        if (automatic && history && !history.atBottom && !chatInputHasFocus(input)) history = null;
        var before = input.getBoundingClientRect();
        var pane = input.closest('.discuss-shell, .btw-split-pane');
        input.style.height = Math.max(size.min, Math.min(size.max, height)) + 'px';
        input._chatAutoHeight = automatic ? input.style.height : '';
        // Keep the bottom anchored when a short stacked pane has to scroll.
        if (pane) {
            // A zero height gives Infinity here, which only makes the scroll
            // adjustment 0; NaN (0/0) falls back to 1.
            var scale = before.height / size.height || 1;
            pane.scrollTop += (input.getBoundingClientRect().bottom - before.bottom) / scale;
        }
        followHistory(history);
        sync();
        if (onResize) onResize();
    }
    function finishGesture() {
        input._chatResizing = false;
        input.dispatchEvent(new Event('proseview:chat-resize-end'));
    }
    // The native bottom grip changes height outside resize(). Observe only for
    // the duration of its pointer gesture, with the pre-layout reading position.
    // The native grip's corner cannot be detected, so every left press in the
    // field starts this; an ordinary click ends it on pointerup at no cost.
    input.addEventListener('pointerdown', function(event) {
        if (event.button !== 0 || !event.isPrimary) return;
        input._chatResizing = true;
        var history = captureHistory(), lastHeight = input.offsetHeight, pointerId = event.pointerId;
        function remember() {
            if (history && history.log.clientHeight === history.height) history = captureHistory();
        }
        function follow() {
            if (!input.isConnected || !input.offsetHeight || input.offsetHeight === lastHeight) return;
            followHistory(history);
            sync();
            if (onResize) onResize();
            lastHeight = input.offsetHeight;
            history = captureHistory();
        }
        var observer = new ResizeObserver(follow);
        observer.observe(input);
        if (history) history.log.addEventListener('scroll', remember, {passive: true});
        function stopNative(event) {
            if (event.type !== 'blur' && event.pointerId !== pointerId) return;
            follow();
            observer.disconnect();
            if (history) history.log.removeEventListener('scroll', remember);
            window.removeEventListener('pointerup', stopNative);
            window.removeEventListener('pointercancel', stopNative);
            window.removeEventListener('blur', stopNative);
            finishGesture();
        }
        window.addEventListener('pointerup', stopNative);
        window.addEventListener('pointercancel', stopNative);
        window.addEventListener('blur', stopNative);
    });
    var drag = null;
    handle.addEventListener('pointerdown', function(event) {
        if (event.button !== 0 || !event.isPrimary) return;
        event.preventDefault();
        input._chatResizing = true;
        var height = metrics().height;
        // Pointer coordinates include CSS zoom; the textarea's height does not.
        drag = {id: event.pointerId, y: event.clientY, height: height,
            scale: input.getBoundingClientRect().height / height || 1};
        handle.setPointerCapture(event.pointerId);
        handle.classList.add('is-dragging');
        sync();
    });
    handle.addEventListener('pointermove', function(event) {
        if (!drag || event.pointerId !== drag.id) return;
        resize(drag.height + (drag.y - event.clientY) / drag.scale);
    });
    function stop(event) {
        if (!drag || event.pointerId !== drag.id) return;
        drag = null;
        handle.classList.remove('is-dragging');
        if (handle.hasPointerCapture(event.pointerId)) handle.releasePointerCapture(event.pointerId);
        finishGesture();
    }
    handle.addEventListener('pointerup', stop);
    handle.addEventListener('pointercancel', stop);
    handle.addEventListener('lostpointercapture', stop);
    handle.addEventListener('focus', sync);
    handle.addEventListener('keydown', function(event) {
        var size = metrics(), step = event.shiftKey ? 32 : 8;
        if (event.key === 'ArrowUp') resize(size.height + step);
        else if (event.key === 'ArrowDown') resize(size.height - step);
        else if (event.key === 'Home') resize(size.min);
        else if (event.key === 'End' && Number.isFinite(size.max)) resize(size.max);
        else return;
        event.preventDefault();
        event.stopPropagation();
    });
    requestAnimationFrame(sync);
    input._chatResizeTo = resize;
    if (typeof wireChatRichInput === 'function') wireChatRichInput(input);
}

wireChatInputResize(document.getElementById('discussInput'), 'Resize chat message');
// The side-question input has no mention mirror, so give its grip a wrapper.
(function() {
    var input = document.getElementById('btwInput');
    var wrap = document.createElement('div');
    input.before(wrap);
    wrap.appendChild(input);
    wireChatInputResize(input, 'Resize side question message', function() {
        var state = _btwState(_discussConversationId);
        var tab = state && state.tabs.find(function(item) { return item.id === state.activeId; });
        if (tab) {
            _captureBtwScroll(document.getElementById('btwTabPanel'), tab);
            _scheduleBtwSave(_discussConversationId);
        }
    });
})();
