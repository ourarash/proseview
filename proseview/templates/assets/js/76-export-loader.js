        // ── Export: loaded on first use ───────────────────────────────────
        // The export dialog (assets/lazy/export.js) arrives the first time it
        // is opened and replaces the two openers below. A static copy of the
        // book inlines it after this file, so its own openers win there.
        var _exportLoad = null;
        function ensureExportScript() {
            if (!_exportLoad) {
                _exportLoad = new Promise(function(resolve, reject) {
                    document.head.appendChild(Object.assign(document.createElement('script'), { src: '/assets/lazy/export.js', onload: resolve, onerror: reject }));
                });
                _exportLoad.catch(function() { _exportLoad = null; });
            }
            return _exportLoad;
        }

        function exportLoadFailed() {
            sidebarShowToast('Export could not load. Check that Proseview is running and try again.', true);
        }

        function openExportDialog(preset) {
            if (!exportAvailable()) return;
            return ensureExportScript().then(function() { window.openExportDialog(preset); }, exportLoadFailed);
        }

        function openExportForCurrentScene(what) {
            if (!exportAvailable()) return;
            return ensureExportScript().then(function() { window.openExportForCurrentScene(what); }, exportLoadFailed);
        }

        // The read-only snapshot has no Export; the demo answers it from
        // ready-made books of the whole manuscript (01-static-snapshot.js).
        function exportAvailable() { return !window.PROSEVIEW_STATIC || !!window.PROSEVIEW_STATIC_EDITS; }

        function exportMenuItemsFor(node) {
            // Called by the file browser's row menu (75-file-management.js).
            if (!exportAvailable() || !node) return [];
            if (node.is_file) {
                if (!node.scene_path) return [];
                var key = node.scene_path.replace(/\.md$/i, '');
                return [
                    {label: 'Export this scene…', action: 'export-scene', run: function() { openExportDialog({scene: key}); }},
                    {label: 'Export this chapter…', action: 'export-chapter', run: function() { openExportDialog({chapterOf: key}); }},
                ];
            }
            var scenes = 0;
            var folders = 0;
            (node.children || []).forEach(function(child) {
                if (child.is_file && child.scene_path) scenes += 1;
                if (!child.is_file) sidebarWalk([child], function(inner) { if (inner.is_file && inner.scene_path) folders += 1; });
            });
            if (!scenes && !folders) return [];
            var label = folders && !scenes ? 'Export these chapters…' : 'Export this chapter…';
            return [{label: label, action: 'export-folder', run: function() { openExportDialog({folder: node.path}); }}];
        }
