        // ── Reading Room: loaded on first use ─────────────────────────────
        // The tab's script and styles live in assets/lazy/ so they add nothing
        // to the page until someone opens the Reading Room.
        var _readingRoomLoad = null;
        function ensureReadingRoomScript() {
            if (!_readingRoomLoad) {
                _readingRoomLoad = Promise.all([
                    new Promise(function(resolve, reject) {
                        var css = document.createElement('link');
                        css.rel = 'stylesheet';
                        css.href = '/assets/lazy/reading-room.css';
                        css.onload = resolve;
                        css.onerror = reject;
                        document.head.appendChild(css);
                    }),
                    new Promise(function(resolve, reject) {
                        var script = document.createElement('script');
                        script.src = '/assets/lazy/reading-room.js';
                        script.onload = resolve;
                        script.onerror = reject;
                        document.head.appendChild(script);
                    })
                ]).catch(function(error) { _readingRoomLoad = null; throw error; });
            }
            return _readingRoomLoad;
        }

        // Stands in until the script arrives, which replaces it.
        window.buildReadingRoomTab = function() {
            if (window.PROSEVIEW_STATIC) return;
            var root = document.getElementById('readingRoomContent');
            if (root && !root.childElementCount) {
                root.innerHTML = '<div class="analysis-skeleton" aria-hidden="true"></div><span class="sr-only">Loading the Reading Room</span>';
            }
            var stub = window.buildReadingRoomTab;
            ensureReadingRoomScript().then(function() {
                if (window.buildReadingRoomTab !== stub) window.buildReadingRoomTab();
            }, function() {
                if (root) root.innerHTML = '<div class="notes-empty">The Reading Room could not load. Reload the page to try again.</div>';
            });
        };

        (function() {
            var panel = document.getElementById('tab-reading-room');
            if (panel && panel.classList.contains('active') && !panel.hidden) window.buildReadingRoomTab();
        })();
