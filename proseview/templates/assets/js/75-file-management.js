        // ── File browser mutations ───────────────────────────────────────────────

        var _sidebarMenuReturnFocus = null;
        var _sidebarCreateKind = 'file';

        function sidebarWalk(nodes, visit) {
            (nodes || []).forEach(function(node) {
                visit(node);
                if (!node.is_file) sidebarWalk(node.children || [], visit);
            });
        }

        function sidebarFindNode(path) {
            var found = null;
            sidebarWalk(sidebarTree, function(node) {
                if (!found && node.path === path) found = node;
            });
            return found;
        }

        // A numbered folder with no scenes yet, next to a folder of scenes
        // (a chapter just added): its path as a scene folder ("ch10/"), or ''.
        function sidebarEmptyChapter(node) {
            if (!node || node.is_file || !/^\D*\d+/.test(node.name || '')) return '';
            if ((node.children || []).some(function(child) { return child.is_scene; })) return '';
            var parent = node.path.indexOf('/') === -1 ? '' : node.path.slice(0, node.path.lastIndexOf('/'));
            var found = '';
            sidebarWalk(sidebarTree, function(other) {
                if (found || other.is_scene !== true || other.path.indexOf(parent ? parent + '/' : '') !== 0) return;
                var rest = other.path.slice(parent ? parent.length + 1 : 0);
                if (rest.split('/').length !== 2 || !other.scene_path.endsWith(rest)) return;
                found = other.scene_path.slice(0, other.scene_path.length - rest.length) + node.name + '/';
            });
            return found;
        }

        function sidebarCanManage(path) {
            if (!path) return true;
            return String(path).replace(/\\/g, '/').split('/').every(function(part) {
                return part && part !== '..' && !part.startsWith('.');
            });
        }

        function sidebarIsProtected(path) {
            var rel = String(path || '').replace(/\\/g, '/').replace(/^\/+|\/+$/g, '');
            if (!rel || rel === '.' || rel === '.proseview.yaml') return true;
            var protectedList = (typeof sidebarProtectedPaths !== 'undefined' && Array.isArray(sidebarProtectedPaths))
                ? sidebarProtectedPaths : [];
            return protectedList.indexOf(rel) !== -1;
        }

        function sidebarDeleteWarning(node) {
            if (!node || node.is_file) return '';
            var rel = String(node.path || '').replace(/\\/g, '/').replace(/^\/+|\/+$/g, '');
            var map = (typeof sidebarDeleteWarnings !== 'undefined' && sidebarDeleteWarnings)
                ? sidebarDeleteWarnings : {};
            if (Object.prototype.hasOwnProperty.call(map, rel)) return map[rel];
            var lower = rel.toLowerCase();
            var match = Object.keys(map).find(function(key) { return key.toLowerCase() === lower; });
            return match ? map[match] : '';
        }

        function sidebarFolderHasScenes(node) {
            return (node.children || []).some(function(child) {
                return child.is_scene || (!child.is_file && sidebarFolderHasScenes(child));
            });
        }

        function sidebarCurrentPath() {
            var active = document.querySelector('#sidebarTree .file-link.active');
            if (active && active.dataset.path) return active.dataset.path;
            var route = typeof parseHashRoute === 'function' ? parseHashRoute() : null;
            if (!route) return '';
            if (route.kind === 'file') return route.arg;
            if (route.kind === 'scene') {
                var match = null;
                sidebarWalk(sidebarTree, function(node) {
                    if (!match && node.is_file && node.scene_path === route.arg) match = node.path;
                });
                return match || '';
            }
            return '';
        }

        function sidebarRunAfterDirtyGuard(action) {
            if (typeof guardDirtySceneNavigation === 'function' && guardDirtySceneNavigation()) {
                showUnsavedDialog({onContinue: action});
                return;
            }
            action();
        }

        function sidebarCloseMenus(restoreFocus) {
            var createMenu = document.getElementById('sidebarCreateMenu');
            var contextMenu = document.getElementById('sidebarContextMenu');
            var createButton = document.getElementById('sidebarCreateBtn');
            if (createMenu) createMenu.hidden = true;
            if (contextMenu) contextMenu.hidden = true;
            if (createButton) createButton.setAttribute('aria-expanded', 'false');
            document.querySelectorAll('.sidebar-row-more[aria-expanded="true"]').forEach(function(button) {
                button.setAttribute('aria-expanded', 'false');
            });
            if (restoreFocus && _sidebarMenuReturnFocus && _sidebarMenuReturnFocus.isConnected) {
                _sidebarMenuReturnFocus.focus({preventScroll: true});
            }
            _sidebarMenuReturnFocus = null;
        }

        function sidebarFocusMenu(menu) {
            var first = menu && menu.querySelector('button:not([disabled])');
            if (first) first.focus();
        }

        function sidebarPositionContextMenu(menu, x, y) {
            menu.hidden = false;
            menu.style.left = Math.max(6, Math.min(x, window.innerWidth - menu.offsetWidth - 6)) + 'px';
            menu.style.top = Math.max(6, Math.min(y, window.innerHeight - menu.offsetHeight - 6)) + 'px';
        }

        function sidebarMenuButton(label, action, onClick) {
            var button = document.createElement('button');
            button.type = 'button';
            button.role = 'menuitem';
            button.textContent = label;
            button.dataset.action = action;
            button.addEventListener('click', function(event) {
                event.stopPropagation();
                sidebarCloseMenus(false);
                onClick();
            });
            return button;
        }

        function sidebarAbsolutePath(relativePath) {
            var root = String(repoRoot || '');
            var separator = root.indexOf('\\') >= 0 ? '\\' : '/';
            return root.replace(/[\\/]+$/, '') + separator + String(relativePath || '').split('/').join(separator);
        }

        function sidebarLegacyCopy(text) {
            return new Promise(function(resolve, reject) {
                var field = document.createElement('textarea');
                field.value = text;
                field.setAttribute('readonly', '');
                field.style.position = 'fixed';
                field.style.left = '-9999px';
                document.body.appendChild(field);
                field.select();
                var copied = false;
                try { copied = !!document.execCommand && document.execCommand('copy'); }
                catch (error) { copied = false; }
                field.remove();
                if (copied) resolve();
                else reject(new Error('clipboard unavailable'));
            });
        }

        function sidebarWriteClipboard(text) {
            if (navigator.clipboard && navigator.clipboard.writeText) {
                return navigator.clipboard.writeText(text).catch(function() {
                    return sidebarLegacyCopy(text);
                });
            }
            return sidebarLegacyCopy(text);
        }

        function sidebarCopyNodePath(node, anchor, relative) {
            var value = relative ? node.path : sidebarAbsolutePath(node.path);
            var label = relative ? 'relative path' : 'path';
            function restoreFocus() {
                if (anchor && anchor.isConnected) anchor.focus({preventScroll: true});
            }
            sidebarWriteClipboard(value).then(function() {
                sidebarShowToast('Copied ' + label + '.');
                restoreFocus();
            }, function() {
                sidebarShowToast('Could not copy ' + label + '. Clipboard access is unavailable.', true);
                restoreFocus();
            });
        }

        function sidebarHostPlatform() {
            return typeof hostPlatform === 'string' ? hostPlatform : '';
        }

        // Finder, Explorer or the file manager, named for the server's computer.
        function sidebarRevealLabel() {
            var platform = sidebarHostPlatform();
            if (platform === 'darwin') return 'Reveal in Finder';
            if (platform.indexOf('win') === 0) return 'Reveal in File Explorer';
            return 'Open containing folder';
        }

        function sidebarRevealNode(node) {
            sidebarApi('/api/files/reveal', {path: node.path}).catch(function(error) {
                sidebarShowToast(error.message, true);
            });
        }

        function sidebarNodeUrl(node) {
            var isScene = !!(node.is_scene && (node.scene_path || (typeof paths !== 'undefined' && paths.indexOf(node.path) >= 0)));
            var sceneKey = node.scene_path || node.path;
            var route = isScene
                ? '#/scene/' + encodeURIComponent(sceneKey)
                : '#/file/' + encodeURIComponent(node.path);
            return new URL(route, window.location.href).href;
        }

        function sidebarOpenFileInNewTab(node, anchor) {
            if (anchor && anchor.isConnected) anchor.focus({preventScroll: true});
            window.open(sidebarNodeUrl(node), '_blank');
        }

        function sidebarCopyNodeUrl(node, anchor) {
            var url = sidebarNodeUrl(node);
            function restoreFocus() {
                if (anchor && anchor.isConnected) anchor.focus({preventScroll: true});
            }
            sidebarWriteClipboard(url).then(function() {
                sidebarShowToast('Copied URL.');
                restoreFocus();
            }, function() {
                sidebarShowToast('Could not copy URL. Clipboard access is unavailable.', true);
                restoreFocus();
            });
        }

        function sidebarOpenContextLabelMenu(node, menu, anchor, point) {
            var scenePath = node.scene_path;
            function showPanel() {
                var m = (typeof meta === 'object' && meta) ? meta[scenePath] : null;
                var currentLabel = (m && m.label) ? String(m.label).trim() : '';
                menu.innerHTML = '';

                var backBtn = document.createElement('button');
                backBtn.type = 'button';
                backBtn.className = 'sidebar-context-label-back';
                backBtn.setAttribute('role', 'menuitem');
                backBtn.textContent = '\u2190 Back';
                backBtn.addEventListener('click', function(ev) {
                    ev.stopPropagation();
                    sidebarOpenNodeMenu(node, anchor, point);
                });
                menu.appendChild(backBtn);
                menu.appendChild(document.createElement('hr'));

                var panel = document.createElement('div');
                panel.className = 'sidebar-context-label-panel';
                if (typeof buildSceneLabelMenuPanel === 'function') {
                    buildSceneLabelMenuPanel({
                        container: panel,
                        titleText: 'Scene label',
                        currentLabel: currentLabel,
                        onSelect: function(selectedLabel) {
                            sidebarCloseMenus(false);
                            if (typeof saveSceneLabelOnDisk === 'function') {
                                saveSceneLabelOnDisk(scenePath, selectedLabel);
                            }
                        },
                        onCancel: function() { sidebarOpenNodeMenu(node, anchor, point); },
                        onClose: function() { sidebarCloseMenus(false); }
                    });
                }
                menu.appendChild(panel);
                var x = point ? point.x : anchor.getBoundingClientRect().right - 8;
                var y = point ? point.y : anchor.getBoundingClientRect().bottom;
                sidebarPositionContextMenu(menu, x, y);
                sidebarFocusMenu(panel);
            }

            if (typeof meta === 'object' && meta && meta[scenePath]) {
                showPanel();
                return;
            }
            fetch('/scene-data?path=' + encodeURIComponent(scenePath), { cache: 'no-store' })
                .then(function(r) { return r.ok ? r.json() : null; })
                .then(function(data) {
                    if (data && data.meta && data.meta[scenePath] && typeof meta === 'object' && meta) {
                        meta[scenePath] = data.meta[scenePath];
                        if (data.contents && data.contents[scenePath] !== undefined && typeof contents === 'object') {
                            contents[scenePath] = data.contents[scenePath];
                        }
                    }
                    showPanel();
                })
                .catch(function() { showPanel(); });
        }

        function sidebarOpenNodeMenu(node, anchor, point) {
            var menu = document.getElementById('sidebarContextMenu');
            if (!menu) return;
            sidebarCloseMenus(false);
            _sidebarMenuReturnFocus = anchor;
            menu.innerHTML = '';
            menu.setAttribute('aria-label', 'Actions for ' + node.name);
            if (node.is_file) {
                menu.appendChild(sidebarMenuButton('Open in new tab', 'open-new-tab', function() {
                    sidebarOpenFileInNewTab(node, anchor);
                }));
                menu.appendChild(sidebarMenuButton('Copy URL', 'copy-url', function() {
                    sidebarCopyNodeUrl(node, anchor);
                }));
                if (node.is_scene && node.scene_path && !(window.PROSEVIEW_STATIC && !window.PROSEVIEW_STATIC_EDITS)) {
                    var sceneMeta = (typeof meta === 'object' && meta) ? meta[node.scene_path] : null;
                    var currentLbl = sceneMeta && sceneMeta.label ? String(sceneMeta.label).trim() : '';
                    var labelBtn = document.createElement('button');
                    labelBtn.type = 'button';
                    labelBtn.role = 'menuitem';
                    labelBtn.className = 'sidebar-context-label-trigger';
                    labelBtn.dataset.action = 'scene-label';
                    var dotColor = (currentLbl && typeof labelColorCssExpr === 'function')
                        ? labelColorCssExpr(sceneMeta && sceneMeta.label_slot) : '';
                    if (currentLbl && dotColor) {
                        var dot = document.createElement('span');
                        dot.className = 'scene-label-dot';
                        dot.style.setProperty('--label-color', dotColor);
                        dot.setAttribute('aria-hidden', 'true');
                        labelBtn.appendChild(dot);
                    }
                    var lblText = document.createElement('span');
                    lblText.textContent = currentLbl ? ('Label: ' + currentLbl) : 'Label\u2026';
                    var arrow = document.createElement('span');
                    arrow.className = 'sidebar-context-label-arrow';
                    arrow.setAttribute('aria-hidden', 'true');
                    arrow.textContent = '\u25b8';
                    labelBtn.append(lblText, arrow);
                    labelBtn.addEventListener('click', function(ev) {
                        ev.stopPropagation();
                        sidebarOpenContextLabelMenu(node, menu, anchor, point);
                    });
                    menu.appendChild(labelBtn);
                    if (!window.PROSEVIEW_STATIC && (typeof longformIndex === 'undefined' || !longformIndex)) {
                        var newSceneBtn = sidebarMenuButton('New scene after this\u2026', 'new-scene-after', function() {
                            sidebarRunAfterDirtyGuard(function() { sidebarNewSceneAfter(node.scene_path, anchor); });
                        });
                        newSceneBtn.title = 'Adds a scene here and moves the numbers of the scenes after it up by one.';
                        menu.appendChild(newSceneBtn);
                        var moveSceneBtn = sidebarMenuButton('Move to chapter\u2026', 'move-to-chapter', function() {
                            sidebarRunAfterDirtyGuard(function() { sidebarMoveScene(node.scene_path, anchor); });
                        });
                        moveSceneBtn.title = 'Moves this scene into another chapter at the number you pick.';
                        menu.appendChild(moveSceneBtn);
                    }
                }
                menu.appendChild(document.createElement('hr'));
            } else if (sidebarCanManage(node.path)) {
                menu.appendChild(sidebarMenuButton('New file here', 'new-file', function() {
                    sidebarOpenCreateDialog('file', node.path);
                }));
                var emptyChapter = !window.PROSEVIEW_STATIC && (typeof longformIndex === 'undefined' || !longformIndex)
                    ? sidebarEmptyChapter(node) : '';
                if (emptyChapter) {
                    var firstSceneBtn = sidebarMenuButton('New scene here\u2026', 'new-scene-here', function() {
                        sidebarRunAfterDirtyGuard(function() { sidebarNewSceneAfter(emptyChapter, anchor); });
                    });
                    firstSceneBtn.title = 'Adds the chapter\u2019s first scene, from your scene template.';
                    menu.appendChild(firstSceneBtn);
                }
                if (!window.PROSEVIEW_STATIC && (typeof longformIndex === 'undefined' || !longformIndex)
                    && ((typeof sidebarChapterFolder === 'function' && sidebarChapterFolder(node)) || emptyChapter)) {
                    var newChapterBtn = sidebarMenuButton('New chapter after this\u2026', 'new-chapter-after', function() {
                        sidebarRunAfterDirtyGuard(function() { sidebarNewChapterAfter(node.path, anchor); });
                    });
                    newChapterBtn.title = 'Adds a chapter here and moves the numbers of the chapters after it up by one.';
                    menu.appendChild(newChapterBtn);
                }
                menu.appendChild(sidebarMenuButton('New folder here', 'new-folder', function() {
                    sidebarOpenCreateDialog('folder', node.path);
                }));
                menu.appendChild(document.createElement('hr'));
            }
            var exportItems = typeof exportMenuItemsFor === 'function' ? exportMenuItemsFor(node) : [];
            exportItems.forEach(function(item) {
                menu.appendChild(sidebarMenuButton(item.label, item.action, item.run));
            });
            if (exportItems.length) menu.appendChild(document.createElement('hr'));
            // Rewrap the source lines of a chapter's scenes, or of every scene
            // from the manuscript folder.
            if (!node.is_file && !window.PROSEVIEW_STATIC && typeof openBulkWrapping === 'function') {
                var wrapChapter = typeof sidebarChapterFolder === 'function' ? sidebarChapterFolder(node) : '';
                if (wrapChapter || sidebarFolderHasScenes(node)) {
                    menu.appendChild(sidebarMenuButton(wrapChapter ? 'Rewrap this chapter…' : 'Rewrap scenes…', 'rewrap', function() {
                        openBulkWrapping(anchor, wrapChapter ? wrapChapter.slice(0, -1) : '');
                    }));
                    menu.appendChild(document.createElement('hr'));
                }
            }
            // A snapshot (the online demo) has no agent to mention it to.
            if (typeof mentionInDiscuss === 'function' && !window.PROSEVIEW_STATIC) {
                if (AI_ON) menu.appendChild(sidebarMenuButton('Mention in chat', 'mention', function() {
                    mentionInDiscuss(node.path);
                }));
                if (node.is_scene && node.scene_path && typeof newPlanForScene === 'function') {
                    menu.appendChild(sidebarMenuButton('New plan for this scene', 'new-plan', function() {
                        newPlanForScene(node.scene_path, anchor);
                    }));
                }
                var chapter = !node.is_file && typeof sidebarChapterFolder === 'function' ? sidebarChapterFolder(node) : '';
                if (chapter && typeof newPlanForScene === 'function') {
                    menu.appendChild(sidebarMenuButton('New plan for this chapter', 'new-plan', function() {
                        newPlanForScene(chapter, anchor);
                    }));
                }
                menu.appendChild(document.createElement('hr'));
            }
            // A snapshot has no server, and the browser version no computer
            // of the writer's to open things on.
            // Nor does the phone (proseview --remote): these act on the Mac.
            if (!window.PROSEVIEW_STATIC && sidebarHostPlatform() && sidebarHostPlatform() !== 'emscripten'
                && document.documentElement.dataset.remote !== 'phone') {
                menu.appendChild(sidebarMenuButton('Open in ' + editorLabel, 'open-in-editor', function() {
                    window.location.href = buildEditorUrl(sidebarAbsolutePath(node.path));
                }));
                menu.appendChild(sidebarMenuButton(sidebarRevealLabel(), 'reveal', function() {
                    sidebarRevealNode(node);
                }));
                menu.appendChild(document.createElement('hr'));
            }
            menu.appendChild(sidebarMenuButton('Copy path', 'copy-path', function() {
                sidebarCopyNodePath(node, anchor, false);
            }));
            menu.appendChild(sidebarMenuButton('Copy relative path', 'copy-relative-path', function() {
                sidebarCopyNodePath(node, anchor, true);
            }));
            if (!sidebarIsProtected(node.path)) {
                menu.appendChild(document.createElement('hr'));
                menu.appendChild(sidebarMenuButton('Rename', 'rename', function() {
                    sidebarRunAfterDirtyGuard(function() { sidebarBeginRename(node, anchor); });
                }));
                // Delete confirms in place (or via popover when the folder carries
                // a warning): moves the entry to .proseview/trash.
                var deleteWarning = sidebarDeleteWarning(node);
                var deleteItem = document.createElement('button');
                deleteItem.type = 'button';
                deleteItem.role = 'menuitem';
                deleteItem.textContent = 'Delete…';
                deleteItem.dataset.action = 'delete';
                deleteItem.title = (deleteWarning ? deleteWarning + ' ' : '')
                    + 'Moves it to .proseview/trash. Nothing is permanently erased.';
                deleteItem.addEventListener('click', function(event) {
                    event.stopPropagation();
                    function confirmInline() {
                        if (deleteWarning) {
                            sidebarCloseMenus(false);
                            pvConfirmPopover(anchor, {
                                title: 'Move ' + node.name + '/ to trash?',
                                hint: deleteWarning + ' Nothing is permanently erased.',
                                confirmLabel: 'Move to trash',
                                onConfirm: function() {
                                    sidebarRunAfterDirtyGuard(function() { sidebarSubmitDelete(node); });
                                }
                            });
                            return;
                        }
                        pvConfirmInline(deleteItem, node.is_file ? 'Move to trash' : 'Move folder and contents to trash', function() {
                            sidebarCloseMenus(false);
                            sidebarRunAfterDirtyGuard(function() { sidebarSubmitDelete(node); });
                        });
                    }
                    if (!node.is_file || deleteItem._pvConfirm || window.PROSEVIEW_STATIC
                        || (typeof longformIndex !== 'undefined' && longformIndex)) {
                        confirmInline();
                        return;
                    }
                    // A file other files name, or a scene with numbered scenes
                    // after it, opens the delete dialog; others confirm here.
                    deleteItem.disabled = true;
                    sidebarApi('/api/files/delete/preview', {path: node.path}).then(function(preview) {
                        deleteItem.disabled = false;
                        if (!(preview.refs || []).length && !preview.can_close_gap) {
                            confirmInline();
                            return;
                        }
                        sidebarCloseMenus(false);
                        sidebarRunAfterDirtyGuard(function() { sidebarDeleteDialog(node, preview, anchor); });
                    }).catch(function() {
                        deleteItem.disabled = false;
                        confirmInline();
                    });
                });
                menu.appendChild(deleteItem);
            }
            var x = point ? point.x : anchor.getBoundingClientRect().right - 8;
            var y = point ? point.y : anchor.getBoundingClientRect().bottom;
            sidebarPositionContextMenu(menu, x, y);
            anchor.setAttribute('aria-expanded', 'true');
            sidebarFocusMenu(menu);
        }

        function sidebarAttachRowActions(node, li, primary) {
            var more = document.createElement('button');
            more.type = 'button';
            more.className = 'sidebar-row-more';
            more.setAttribute('aria-label', 'More actions for ' + node.name);
            more.setAttribute('aria-haspopup', 'menu');
            more.setAttribute('aria-expanded', 'false');
            more.textContent = '…';
            more.addEventListener('click', function(event) {
                event.preventDefault();
                event.stopPropagation();
                sidebarOpenNodeMenu(node, more, null);
            });
            primary.addEventListener('contextmenu', function(event) {
                // Option/Alt-right-click leaves the browser's own menu, which
                // on a file offers its link options (86-new-tab-links.js).
                if (event.altKey) return;
                event.preventDefault();
                sidebarOpenNodeMenu(node, more, {x: event.clientX, y: event.clientY});
            });
            li.appendChild(more);
        }

        function sidebarFolderOptions(selectedPath) {
            var select = document.getElementById('sidebarCreateLocation');
            if (!select) return;
            select.innerHTML = '';
            if (sidebarCanManage('')) {
                var top = document.createElement('option');
                top.value = '';
                top.textContent = 'Top level';
                select.appendChild(top);
            }
            sidebarWalk(sidebarTree, function(node) {
                if (node.is_file || !sidebarCanManage(node.path)) return;
                var option = document.createElement('option');
                option.value = node.path;
                option.textContent = node.path.split('/').join(' / ');
                select.appendChild(option);
            });
            if (selectedPath && Array.from(select.options).some(function(option) { return option.value === selectedPath; })) {
                select.value = selectedPath;
            }
        }

        function sidebarDefaultCreateParent() {
            var current = sidebarCurrentPath();
            var parent = current.split('/').slice(0, -1).join('/');
            if (sidebarCanManage(parent)) return parent;
            return sidebarManagedRoots[0] || '';
        }

        function sidebarCreatePreview() {
            var nameInput = document.getElementById('sidebarCreateName');
            var location = document.getElementById('sidebarCreateLocation');
            var preview = document.getElementById('sidebarCreatePreview');
            if (!nameInput || !location || !preview) return;
            var name = nameInput.value.trim();
            if (_sidebarCreateKind === 'file' && name && !name.toLowerCase().endsWith('.md')) name += '.md';
            preview.textContent = name ? 'Creates ' + (location.value ? location.value + '/' : '') + name : 'Enter one name; folders are not created automatically.';
        }

        function sidebarOpenCreateDialog(kind, parent, dirtyAlreadyHandled) {
            if (!dirtyAlreadyHandled && typeof guardDirtySceneNavigation === 'function' && guardDirtySceneNavigation()) {
                showUnsavedDialog({onContinue: function() {
                    sidebarOpenCreateDialog(kind, parent, true);
                }});
                return;
            }
            var dialog = document.getElementById('sidebarCreateDialog');
            if (!dialog) return;
            _sidebarCreateKind = kind;
            var title = document.getElementById('sidebarCreateTitle');
            var input = document.getElementById('sidebarCreateName');
            var error = document.getElementById('sidebarCreateError');
            title.textContent = kind === 'file' ? 'New file' : 'New folder';
            input.value = '';
            input.placeholder = kind === 'file' ? 'Chapter notes' : 'Locations';
            error.hidden = true;
            sidebarFolderOptions(parent || sidebarDefaultCreateParent());
            sidebarCreatePreview();
            dialog.showModal();
            input.focus();
        }

        function sidebarApi(path, body) {
            return fetch(path, {
                method: 'POST',
                headers: pvHeaders(),
                body: JSON.stringify(body)
            }).then(function(response) {
                return response.json().catch(function() { return {}; }).then(function(data) {
                    if (!response.ok || !data.ok) throw new Error(data.error || 'File operation failed');
                    return data;
                });
            });
        }

        function sidebarStoreFlash(message) {
            try { sessionStorage.setItem('proseview-file-flash', message); } catch (error) {}
        }

        // The reload after a change would otherwise close every folder.
        // renderSidebarTree reopens these, following a rename.
        function sidebarRememberExpanded(data) {
            var open = [];
            document.querySelectorAll('#sidebarTree li.expanded > .dir-toggle').forEach(function(toggle) {
                var path = toggle.dataset.path || '';
                var moved = data.old_path && (path === data.old_path || path.indexOf(data.old_path + '/') === 0);
                if (data.operation === 'rename' && moved) path = data.path + path.slice(data.old_path.length);
                else if (data.operation === 'delete' && (path === data.path || path.indexOf(data.path + '/') === 0)) return;
                open.push(path);
            });
            try { sessionStorage.setItem('proseview-sidebar-expanded', JSON.stringify(open)); } catch (error) {}
        }

        function sidebarFinishMutation(data, activeBefore, routeBefore) {
            var hash = window.location.hash;
            if (data.operation === 'create') {
                if (data.scene_path) {
                    hash = '#/scene/' + encodeURIComponent(data.scene_path);
                    try { sessionStorage.setItem('proseview-auto-edit-scene', data.scene_path); } catch (error) {}
                } else if (data.kind === 'file') {
                    hash = '#/file/' + encodeURIComponent(data.path);
                }
                sidebarStoreFlash(data.warning || ('Created ' + data.path + '.'));
            } else if (data.operation === 'rename') {
                var affected = activeBefore && (activeBefore === data.old_path || activeBefore.indexOf(data.old_path + '/') === 0);
                if (affected) {
                    var mapped = data.path + activeBefore.slice(data.old_path.length);
                    if (routeBefore && routeBefore.kind === 'scene' && activeBefore.endsWith(routeBefore.arg)) {
                        var prefix = activeBefore.slice(0, activeBefore.length - routeBefore.arg.length);
                        hash = '#/scene/' + encodeURIComponent(mapped.slice(prefix.length));
                    } else {
                        hash = '#/file/' + encodeURIComponent(mapped);
                    }
                }
                sidebarStoreFlash(data.flash || ('Renamed to ' + data.path + '.'));
            } else if (data.operation === 'delete') {
                if (activeBefore && (activeBefore === data.path || activeBefore.indexOf(data.path + '/') === 0)) {
                    hash = '#/tab/overview';
                }
                sidebarStoreFlash(data.flash || ('Moved ' + data.path + ' to Proseview Trash.'));
            }
            sidebarRememberExpanded(data);
            // The watcher's news of this change can still arrive before the
            // page goes; redrawing the tree then would use up the folders
            // just remembered (see refreshFileList).
            window._sidebarReloading = true;
            history.replaceState(history.state, '', hash || '#/tab/overview');
            location.reload();
        }

        function sidebarSubmitCreate() {
            var form = document.getElementById('sidebarCreateForm');
            if (!form.reportValidity()) return;
            var dialog = document.getElementById('sidebarCreateDialog');
            var confirm = document.getElementById('sidebarCreateConfirm');
            var error = document.getElementById('sidebarCreateError');
            var activeBefore = sidebarCurrentPath();
            var routeBefore = typeof parseHashRoute === 'function' ? parseHashRoute() : null;
            error.hidden = true;
            confirm.disabled = true;
            sidebarApi('/api/files/create', {
                parent: document.getElementById('sidebarCreateLocation').value,
                name: document.getElementById('sidebarCreateName').value,
                kind: _sidebarCreateKind
            }).then(function(data) {
                dialog.close();
                sidebarFinishMutation(data, activeBefore, routeBefore);
            }).catch(function(errorValue) {
                error.textContent = errorValue.message;
                error.hidden = false;
                confirm.disabled = false;
            });
        }

        function sidebarBeginRename(node, moreButton) {
            var li = moreButton.closest('li');
            var primary = li && li.querySelector(':scope > [role="treeitem"]');
            var label = primary && primary.querySelector('.sidebar-row-label');
            if (!primary || !label) return;
            var input = document.createElement('input');
            input.className = 'sidebar-inline-rename';
            input.setAttribute('aria-label', 'New name for ' + node.name);
            input.value = node.name;
            label.hidden = true;
            primary.appendChild(input);
            moreButton.hidden = true;
            var finished = false;
            function cancel() {
                if (finished) return;
                finished = true;
                input.remove();
                label.hidden = false;
                moreButton.hidden = false;
                primary.focus();
            }
            function submit() {
                if (finished) return;
                var nextName = input.value.trim();
                if (!nextName || nextName === node.name) {
                    cancel();
                    return;
                }
                finished = true;
                input.disabled = true;
                if (typeof longformIndex === 'undefined' || !longformIndex) {
                    // Folder books: a file or folder, through the rename
                    // dialog when other files name it, with Undo afterwards.
                    sidebarApi('/api/files/rename/preview', {path: node.path, name: nextName}).then(function(preview) {
                        if (!(preview.mentions || []).length && !preview.warning && !preview.characters_path_update) {
                            return sidebarSubmitRename(node, nextName, preview, []);
                        }
                        input.remove();
                        label.hidden = false;
                        moreButton.hidden = false;
                        sidebarRenameDialog(node, preview, primary);
                    }).catch(function(errorValue) {
                        finished = false;
                        input.disabled = false;
                        sidebarShowToast(errorValue.message, true);
                        input.focus();
                    });
                    return;
                }
                var activeBefore = sidebarCurrentPath();
                var routeBefore = typeof parseHashRoute === 'function' ? parseHashRoute() : null;
                function finishRename(updateLinks, expectedHashes) {
                    var payload = {path: node.path, name: nextName};
                    if (updateLinks) {
                        payload.update_links = true;
                        if (expectedHashes) payload.expected_hashes = expectedHashes;
                    }
                    longformQuitGate(node.path, input, function(check) {
                    sidebarApi('/api/files/rename', Object.assign(payload, check)).then(function(data) {
                        sidebarFinishMutation(data, activeBefore, routeBefore);
                        if (typeof obsidianRefreshVaultIndex === 'function') obsidianRefreshVaultIndex();
                        if (data.updated_links && data.updated_links.length && typeof sidebarShowToast === 'function') {
                            sidebarShowToast('Updated links in ' + data.updated_links.length + ' file' + (data.updated_links.length === 1 ? '' : 's') + '.');
                        }
                    }).catch(function(errorValue) {
                        finished = false;
                        input.disabled = false;
                        sidebarShowToast(errorValue.message, true);
                        input.focus();
                    });
                    }, function() { finished = false; cancel(); });
                }
                function hasUnsavedPath(rel) {
                    var prefix = (typeof manuscriptSubdir === 'string' && manuscriptSubdir ? manuscriptSubdir.replace(/\/+$/, '') : 'manuscript');
                    if (typeof _pmDirty !== 'undefined' && _pmDirty && typeof _pmViewPath === 'string') {
                        var sceneRel = prefix && prefix !== '.' ? prefix + '/' + _pmViewPath : _pmViewPath;
                        if (rel === sceneRel) return true;
                    }
                    if (typeof fileEdit !== 'undefined' && fileEdit && fileEdit.dirty && fileEdit.path === rel) return true;
                    if (typeof pvDraftRead === 'function') {
                        if (pvDraftRead('file', rel)) return true;
                        var sceneKey = typeof obsidianSceneKeyForPath === 'function' ? obsidianSceneKeyForPath(rel) : null;
                        if (sceneKey && pvDraftRead('scene', sceneKey)) return true;
                    }
                    return false;
                }
                sidebarApi('/api/obsidian/rename-plan', {path: node.path, name: nextName}).then(function(plan) {
                    var changes = (plan && Array.isArray(plan.changes)) ? plan.changes : [];
                    var renameWarning = (plan && plan.warning) || '';
                    if (!changes.length) {
                        if (renameWarning) {
                            input.remove();
                            label.hidden = false;
                            moreButton.hidden = false;
                            pvConfirmPopover(primary, {
                                title: 'Rename ' + node.name + '/?',
                                hint: renameWarning,
                                confirmLabel: 'Rename',
                                onConfirm: function() { finishRename(false); },
                                onCancel: function() { finished = false; cancel(); }
                            });
                            return;
                        }
                        finishRename(false);
                        return;
                    }
                    var unsaved = changes.filter(function(c) { return hasUnsavedPath(c.path); });
                    var pop = document.createElement('div');
                    pop.className = 'pv-obsidian-popover';
                    pop.setAttribute('role', 'dialog');
                    pop.setAttribute('aria-label', 'Update links for rename');
                    var title = document.createElement('div');
                    title.className = 'pv-obsidian-popover-title';
                    title.textContent = unsaved.length
                        ? 'Save unsaved changes before renaming'
                        : 'Update links in ' + changes.length + ' file' + (changes.length === 1 ? '' : 's') + '?';
                    pop.appendChild(title);
                    if (renameWarning && !unsaved.length) {
                        var warnEl = document.createElement('p');
                        warnEl.className = 'pv-obsidian-popover-status is-warning';
                        warnEl.setAttribute('role', 'alert');
                        warnEl.textContent = renameWarning;
                        pop.appendChild(warnEl);
                    }
                    var list = document.createElement('ul');
                    list.className = 'pv-obsidian-rename-list';
                    (unsaved.length ? unsaved : changes).slice(0, 12).forEach(function(c) {
                        var li = document.createElement('li');
                        li.textContent = unsaved.length ? c.path : (c.path + ' (' + c.count + ')');
                        list.appendChild(li);
                    });
                    pop.appendChild(list);
                    var actions = document.createElement('div');
                    actions.className = 'pv-obsidian-popover-actions';
                    var cancelBtn = document.createElement('button');
                    cancelBtn.type = 'button';
                    cancelBtn.className = 'pv-obsidian-btn';
                    cancelBtn.textContent = 'Cancel';
                    cancelBtn.onclick = function() {
                        pop.remove();
                        cancel();
                    };
                    actions.appendChild(cancelBtn);
                    if (!unsaved.length) {
                        var renameOnly = document.createElement('button');
                        renameOnly.type = 'button';
                        renameOnly.className = 'pv-obsidian-btn';
                        renameOnly.textContent = 'Rename only';
                        renameOnly.onclick = function() { pop.remove(); finishRename(false); };
                        var updateBtn = document.createElement('button');
                        updateBtn.type = 'button';
                        updateBtn.className = 'pv-obsidian-btn is-primary';
                        updateBtn.textContent = 'Rename & update';
                        updateBtn.onclick = function() {
                            var hashes = {};
                            changes.forEach(function(c) { if (c.before_hash) hashes[c.path] = c.before_hash; });
                            pop.remove();
                            finishRename(true, hashes);
                        };
                        actions.append(renameOnly, updateBtn);
                    }
                    pop.appendChild(actions);
                    if (typeof _positionObsidianPopover === 'function') {
                        _positionObsidianPopover(pop, input);
                    } else {
                        document.body.appendChild(pop);
                    }
                    if (typeof _obsidianPopover !== 'undefined') {
                        _obsidianPopover = pop;
                        _obsidianPopoverOpener = primary;
                    }
                    cancelBtn.focus();
                }).catch(function() {
                    finishRename(false);
                });
            }
            input.addEventListener('click', function(event) { event.stopPropagation(); });
            input.addEventListener('blur', submit);
            input.addEventListener('keydown', function(event) {
                if (event.key === 'Escape') {
                    event.preventDefault();
                    cancel();
                } else if (event.key === 'Enter') {
                    event.preventDefault();
                    submit();
                }
                event.stopPropagation();
            });
            input.focus();
            var extensionAt = node.is_file && node.name.toLowerCase().endsWith('.md') ? node.name.length - 3 : node.name.length;
            input.setSelectionRange(0, extensionAt);
        }

        function sidebarSubmitDelete(node) {
            var activeBefore = sidebarCurrentPath();
            var routeBefore = typeof parseHashRoute === 'function' ? parseHashRoute() : null;
            var anchor = document.querySelector('#sidebarTree [data-path="' + CSS.escape(node.path) + '"]');
            longformQuitGate(node.path, anchor, function(check) {
                sidebarApi('/api/files/delete', Object.assign({path: node.path}, check)).then(function(data) {
                    sidebarFinishMutation(data, activeBefore, routeBefore);
                }).catch(function(errorValue) {
                    sidebarShowToast(errorValue.message, true);
                });
            });
        }

        // ── Change dialogs (lazy/change-dialogs.js) ─────────────────────────
        // New scene after this, and Rename and Delete when other files name
        // the file. Script and styles load the first time one opens.
        var _changeDialogs = null;
        function withChangeDialogs(fn) {
            if (!_changeDialogs) {
                if (!document.getElementById('changeDialogsCss')) {
                    var css = document.createElement('link');
                    css.id = 'changeDialogsCss';
                    css.rel = 'stylesheet';
                    css.href = '/assets/lazy/change-dialogs.css';
                    document.head.appendChild(css);
                }
                _changeDialogs = new Promise(function(resolve, reject) {
                    var script = document.createElement('script');
                    script.src = '/assets/lazy/change-dialogs.js';
                    script.onload = function() { window.proseviewChangeDialogs ? resolve(window.proseviewChangeDialogs) : reject(); };
                    script.onerror = reject;
                    document.head.appendChild(script);
                });
                _changeDialogs.catch(function() { _changeDialogs = null; });
            }
            return _changeDialogs.then(fn, function(error) {
                sidebarShowToast('This dialog could not load. Reload the page to try again.', true);
                throw error;
            });
        }
        function sidebarNewSceneAfter(scenePath, anchor, options) {
            return withChangeDialogs(function(d) { d.newSceneAfter(scenePath, anchor, options); });
        }
        window.sidebarNewSceneAfter = sidebarNewSceneAfter;
        function sidebarNewChapterAfter(folderPath, anchor) {
            return withChangeDialogs(function(d) { d.newChapterAfter(folderPath, anchor); });
        }
        window.sidebarNewChapterAfter = sidebarNewChapterAfter;
        function sidebarMoveScene(scenePath, anchor) {
            return withChangeDialogs(function(d) { d.moveScene(scenePath, anchor); });
        }
        window.sidebarMoveScene = sidebarMoveScene;
        function sidebarRenameDialog(node, preview, anchor) {
            return withChangeDialogs(function(d) { d.rename(node, preview, anchor); });
        }
        function sidebarSubmitRename(node, name, preview, mentions) {
            return withChangeDialogs(function(d) { return d.submitRename(node, name, preview, mentions); });
        }
        function sidebarDeleteDialog(node, preview, anchor) {
            return withChangeDialogs(function(d) { d.remove(node, preview, anchor); });
        }


        function pvRememberUndo(id, hash, done) {
            try { sessionStorage.setItem('proseview-file-undo', JSON.stringify({id: id, hash: hash, done: done})); } catch (error) {}
        }

        // The template a new scene starts from: any Markdown file of the book,
        // templates/scene.md by default when the book has one, or none. The
        // last choice is kept per book.
        var PV_SCENE_TEMPLATE = 'templates/scene.md';
        function pvTemplateKey() { return 'proseview-scene-template:' + (typeof repoRoot === 'string' ? repoRoot : ''); }
        function pvMarkdownFiles() {
            var files = [];
            (function visit(nodes) {
                (nodes || []).forEach(function(node) {
                    if (!node.path) return;
                    if (node.is_file && /\.md$/i.test(node.path)) files.push(node.path);
                    if (!node.is_file) visit(node.children);
                });
            })(typeof repositoryTree !== 'undefined' ? repositoryTree : []);
            return files;
        }
        function pvDefaultTemplate() {
            var files = pvMarkdownFiles();
            var saved = null;
            try { saved = localStorage.getItem(pvTemplateKey()); } catch (error) {}
            if (saved === '' || (saved && files.indexOf(saved) !== -1)) return saved;
            return files.indexOf(PV_SCENE_TEMPLATE) !== -1 ? PV_SCENE_TEMPLATE : '';
        }

        // A compact anchored picker: the chosen path, and a search over the
        // book's Markdown files with None first. onPick(path or '').
        function sidebarOfferSceneUndo() {
            var saved = null;
            try {
                saved = JSON.parse(sessionStorage.getItem('proseview-file-undo') || 'null');
                sessionStorage.removeItem('proseview-file-undo');
            } catch (error) {}
            var toast = document.getElementById('sidebarFileToast');
            if (!saved || !saved.id || !toast) return;
            var button = document.createElement('button');
            button.type = 'button';
            button.className = 'sidebar-toast-action';
            button.textContent = 'Undo';
            button.title = 'Puts every file back as it was.';
            button.addEventListener('click', function() {
                button.disabled = true;
                sidebarApi('/api/scenes/insert/undo', {undo_id: saved.id}).then(function() {
                    sidebarStoreFlash(saved.done || 'Undone.');
                    window._sidebarReloading = true;
                    history.replaceState(history.state, '', saved.hash || '#/tab/overview');
                    location.reload();
                }).catch(function(error) {
                    sidebarShowToast(error.message, true);
                });
            });
            toast.appendChild(document.createTextNode(' '));
            toast.appendChild(button);
            clearTimeout(sidebarShowToast._timer);
            sidebarShowToast._timer = setTimeout(function() { toast.hidden = true; }, 20000);
        }

        (function initSidebarFileManagement() {
            var createButton = document.getElementById('sidebarCreateBtn');
            var createMenu = document.getElementById('sidebarCreateMenu');
            var createForm = document.getElementById('sidebarCreateForm');
            if (!createButton || !createMenu || !createForm) return;

            createButton.addEventListener('click', function(event) {
                event.stopPropagation();
                var opening = createMenu.hidden;
                sidebarCloseMenus(false);
                if (opening) {
                    _sidebarMenuReturnFocus = createButton;
                    createMenu.hidden = false;
                    createButton.setAttribute('aria-expanded', 'true');
                    sidebarFocusMenu(createMenu);
                }
            });
            createMenu.addEventListener('click', function(event) {
                var button = event.target.closest('[data-create-kind]');
                if (!button) return;
                sidebarCloseMenus(false);
                sidebarOpenCreateDialog(button.dataset.createKind, sidebarDefaultCreateParent());
            });
            document.addEventListener('click', function(event) {
                if (!event.target.closest('.sidebar-action-menu') && !event.target.closest('.sidebar-row-more') && event.target !== createButton) {
                    sidebarCloseMenus(false);
                }
            });
            document.addEventListener('keydown', function(event) {
                var menu = event.target.closest && event.target.closest('.sidebar-action-menu');
                if (event.target && event.target.tagName === 'INPUT') return;
                if (event.key === 'Escape' && menu) {
                    event.preventDefault();
                    sidebarCloseMenus(true);
                    return;
                }
                if (!menu || !['ArrowDown', 'ArrowUp', 'Home', 'End'].includes(event.key)) return;
                var buttons = Array.from(menu.querySelectorAll('button:not([disabled])'));
                var index = buttons.indexOf(document.activeElement);
                if (event.key === 'Home') index = 0;
                else if (event.key === 'End') index = buttons.length - 1;
                else if (event.key === 'ArrowDown') index = (index + 1) % buttons.length;
                else index = (index - 1 + buttons.length) % buttons.length;
                if (buttons[index]) buttons[index].focus();
                event.preventDefault();
            });
            document.getElementById('sidebarCreateName').addEventListener('input', sidebarCreatePreview);
            document.getElementById('sidebarCreateLocation').addEventListener('change', sidebarCreatePreview);
            createForm.addEventListener('submit', function(event) {
                event.preventDefault();
                sidebarRunAfterDirtyGuard(sidebarSubmitCreate);
            });
            document.querySelectorAll('.sidebar-file-dialog [data-dialog-cancel]').forEach(function(button) {
                button.addEventListener('click', function() { button.closest('dialog').close(); });
            });

            try {
                var flash = sessionStorage.getItem('proseview-file-flash');
                if (flash) {
                    sessionStorage.removeItem('proseview-file-flash');
                    sidebarShowToast(flash);
                    sidebarOfferSceneUndo();
                }
            } catch (error) {}
        })();

        window.addEventListener('proseview:editor-ready', function() {
            var requested = '';
            try { requested = sessionStorage.getItem('proseview-auto-edit-scene') || ''; } catch (error) {}
            var route = typeof parseHashRoute === 'function' ? parseHashRoute() : null;
            if (!requested || !route || route.kind !== 'scene' || route.arg !== requested) return;
            try { sessionStorage.removeItem('proseview-auto-edit-scene'); } catch (error) {}
            setTimeout(function() {
                if (!window._pmEditMode && typeof toggleSceneEdit === 'function') toggleSceneEdit();
            }, 0);
        });
