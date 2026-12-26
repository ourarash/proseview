        // ── Overview: Scenes list (assets/lazy/overview-scenes.js) ────────
        // Loaded with its CSS once the page is up; redrawn each time Overview
        // is shown, so word counts and edit times follow your saves.
        (function loadOverviewScenes() {
            const root = document.getElementById('overviewScenes');
            if (!root || window.PROSEVIEW_STATIC) return;
            const css = document.createElement('link');
            css.rel = 'stylesheet';
            css.href = '/assets/lazy/overview-scenes.css';
            css.onload = function() {
                const script = document.createElement('script');
                script.src = '/assets/lazy/overview-scenes.js';
                document.head.appendChild(script);
            };
            document.head.appendChild(css);
            const panel = document.getElementById('tab-overview');
            if (panel && 'MutationObserver' in window) new MutationObserver(function() {
                if (panel.classList.contains('active') && window.proseviewOverviewScenes) window.proseviewOverviewScenes.render();
            }).observe(panel, { attributes: true, attributeFilter: ['class'] });
        })();
