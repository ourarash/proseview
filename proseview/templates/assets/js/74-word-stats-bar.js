        // Word stats bar (lazy/word-stats-bar.js), loaded with the first scene or file.
        (function() {
            var KEY = 'proseview-word-stats-bar', asked = false;
            function on() { try { return localStorage.getItem(KEY) !== 'off'; } catch (e) { return true; } }
            function load() {
                var v = document.documentElement.dataset.view;
                if (asked || !on() || (v !== 'scene' && v !== 'file') || window.updateWordStatsBar) return;
                asked = true;
                var s = document.createElement('script');
                s.src = '/assets/lazy/word-stats-bar.js';
                document.head.appendChild(s);
            }
            window.setWordStatsBar = function(input) {
                try { localStorage.setItem(KEY, input.checked ? 'on' : 'off'); } catch (e) {}
                if (window.updateWordStatsBar) window.updateWordStatsBar(); else load();
            };
            document.addEventListener('DOMContentLoaded', function() {
                var box = document.getElementById('settingWordStatsBar');
                if (box) box.checked = on();
                new MutationObserver(load).observe(document.documentElement, {attributes: true, attributeFilter: ['data-view']});
                load();
            });
        })();
