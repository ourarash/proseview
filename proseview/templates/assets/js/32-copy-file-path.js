        // Resolve on click so the toolbar always copies the file on screen,
        // including a scene reached with Previous/Next or a restored route.
        function viewedFileCopyNode(view) {
            if (view === 'scene') {
                var scenePath = paths[curIdx];
                if (!scenePath) return null;
                var match = null;
                sidebarWalk(sidebarTree, function(node) {
                    if (!match && node.is_file && node.scene_path === scenePath) match = node;
                });
                var prefix = String(manuscriptSubdir || '').replace(/\\/g, '/').replace(/^\.\//, '').replace(/\/+$/, '');
                if (prefix === '.') prefix = '';
                var path = match ? match.path : (prefix ? prefix + '/' : '') + scenePath;
                return {
                    path: path,
                    abs_path: (meta[scenePath] || {}).abs_path || sidebarAbsolutePath(path),
                    is_scene: true,
                    scene_path: scenePath
                };
            }
            if (view === 'plan') {
                var planMatch = /^#\/plan\/(PL-\d+)/i.exec(location.hash || '');
                if (!planMatch) return null;
                var planNumber = planMatch[1].toUpperCase();
                var planPath = 'plans/' + planNumber + '.md';
                return {
                    path: planPath,
                    abs_path: (repoFileByPath[planPath] || {}).abs_path || sidebarAbsolutePath(planPath)
                };
            }
            var path = document.getElementById('filePreviewTitle').textContent;
            if (!path) return null;
            return {path: path, abs_path: (repoFileByPath[path] || {}).abs_path || sidebarAbsolutePath(path)};
        }

        function copyViewedFilePath(view, format, trigger) {
            var node = viewedFileCopyNode(view);
            if (!node) return;
            var value = format === 'url' ? sidebarNodeUrl(node)
                : format === 'absolute' ? (node.abs_path || sidebarAbsolutePath(node.path)) : node.path;
            var label = format === 'url' ? 'URL' : format === 'absolute' ? 'absolute path' : 'relative path';
            var button = document.getElementById(view + 'CopyPathBtn');
            var fromMenu = !!trigger.closest('.file-path-copy-menu');
            closeSceneToolbarMenus();
            sidebarWriteClipboard(value).then(function() {
                sidebarShowToast('Copied ' + label + '.');
                if (fromMenu && button && button.offsetParent) button.focus({preventScroll: true});
            }, function() {
                sidebarShowToast('Could not copy ' + label + '. Clipboard access is unavailable.', true);
                if (fromMenu && button && button.offsetParent) button.focus({preventScroll: true});
            });
        }
