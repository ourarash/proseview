        // ── Around your book: loaded when the cards come into view ────────
        // The Overview's cards for the other views (assets/lazy/around-book.js)
        // fill in only once the writer scrolls near them, so the dashboard
        // does not carry that code. A static copy inlines the script instead.
        (function loadAroundYourBook() {
            const root = document.getElementById('aroundBook');
            if (!root || window.PROSEVIEW_STATIC) return;
            const load = function() {
                const script = document.createElement('script');
                script.src = '/assets/lazy/around-book.js';
                document.head.appendChild(script);
            };
            if (!('IntersectionObserver' in window)) { load(); return; }
            const near = new IntersectionObserver(function(entries) {
                if (!entries.some(e => e.isIntersecting)) return;
                near.disconnect();
                load();
            }, { rootMargin: '300px' });
            near.observe(root);
        })();
