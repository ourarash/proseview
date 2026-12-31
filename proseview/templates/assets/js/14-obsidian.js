        // Obsidian Markdown extensions for Proseview.
        //
        // Mirrors proseview/obsidian.py in JavaScript so Read the book, file
        // previews, the scene editor, and the note editor agree with exports.
        // tests/test_obsidian_js.py runs both implementations on the same cases.
        // These rules run ONLY for book prose and repository files, never for
        // chat replies.

        var OBSIDIAN_IMAGE_RE = /\.(png|jpe?g|gif|webp|svg|avif)$/i;
        var OBSIDIAN_FENCE_RE = /^\s*(```|~~~)/;
        var OBSIDIAN_CODE_SPAN_RE = /(`+)([\s\S]+?)\1/g;
        var OBSIDIAN_EMBED_RE = /!\[\[([^\[\]\n]+?)\]\]/g;
        var OBSIDIAN_WIKILINK_RE = /\[\[([^\[\]\n]+?)\]\]/g;
        var OBSIDIAN_HIGHLIGHT_RE = /(?<!=)==(?=\S)(.+?)(?<=\S)==(?!=)/g;
        var OBSIDIAN_TASK_RE = /^(\s*(?:[-+*]|\d+[.)])\s+)\[([ xX])\](\s+)/;

        function obsidianSplitWikilink(inner) {
            var s = String(inner || '');
            var pipe = s.indexOf('|');
            var hasPipe = pipe >= 0;
            var targetPart = hasPipe ? s.slice(0, pipe) : s;
            var alias = hasPipe ? s.slice(pipe + 1).trim() : '';
            var hash = targetPart.indexOf('#');
            var hasHash = hash >= 0;
            var target = (hasHash ? targetPart.slice(0, hash) : targetPart).trim();
            var heading = hasHash ? targetPart.slice(hash + 1).trim() : '';
            var cleanHeading = heading.replace(/^\^+/, '');
            var display = alias || (target && cleanHeading ? target + ' > ' + cleanHeading : (target || cleanHeading));
            return {
                raw: s,
                target: target,
                heading: heading,
                alias: alias,
                display: display
            };
        }

        function _obsidianParentDir(relPath) {
            var norm = String(relPath || '').replace(/\\/g, '/').replace(/^\/+|\/+$/g, '');
            var idx = norm.lastIndexOf('/');
            return idx >= 0 ? norm.slice(0, idx) : '';
        }

        function _obsidianBaseName(relPath) {
            var norm = String(relPath || '').replace(/\\/g, '/');
            var idx = norm.lastIndexOf('/');
            return idx >= 0 ? norm.slice(idx + 1) : norm;
        }

        function _obsidianSuffix(name) {
            var base = _obsidianBaseName(name);
            var dot = base.lastIndexOf('.');
            return dot > 0 ? base.slice(dot) : '';
        }

        function _obsidianStem(name) {
            var base = _obsidianBaseName(name);
            var dot = base.lastIndexOf('.');
            return dot > 0 ? base.slice(0, dot) : base;
        }

        function _obsidianPickBest(candidates, sourceRel) {
            if (!candidates || !candidates.length) return null;
            var seen = {};
            var unique = [];
            for (var i = 0; i < candidates.length; i++) {
                var c = candidates[i];
                if (!seen[c]) { seen[c] = true; unique.push(c); }
            }
            unique.sort();
            function choose(list) {
                var best = list[0];
                for (var j = 1; j < list.length; j++) {
                    var item = list[j];
                    if (item.length < best.length ||
                        (item.length === best.length && item.toLowerCase() < best.toLowerCase()) ||
                        (item.length === best.length && item.toLowerCase() === best.toLowerCase() && item < best)) {
                        best = item;
                    }
                }
                return best;
            }
            var sourceDir = _obsidianParentDir(sourceRel);
            if (sourceDir) {
                var same = unique.filter(function(p) { return _obsidianParentDir(p) === sourceDir; });
                if (same.length) return choose(same);
            }
            return choose(unique);
        }

        function obsidianBuildIndex(files, aliasesMap) {
            var byRel = Object.create(null);
            var byStem = Object.create(null);
            var byName = Object.create(null);
            var byAlias = Object.create(null);
            var list = (files || []).slice().sort();
            var aliases = aliasesMap || {};
            for (var i = 0; i < list.length; i++) {
                var rel = String(list[i]).replace(/\\/g, '/').replace(/^\/+/, '');
                var lowerRel = rel.toLowerCase();
                byRel[lowerRel] = rel;
                var name = _obsidianBaseName(rel).toLowerCase();
                (byName[name] = byName[name] || []).push(rel);
                var suffix = _obsidianSuffix(rel).toLowerCase();
                if (suffix === '.md' || suffix === '.markdown') {
                    var stem = _obsidianStem(rel).toLowerCase();
                    (byStem[stem] = byStem[stem] || []).push(rel);
                    var noExt = lowerRel.slice(0, -suffix.length);
                    if (!(noExt in byRel)) byRel[noExt] = rel;
                    var fileAliases = aliases[rel];
                    if (Array.isArray(fileAliases)) {
                        for (var a = 0; a < fileAliases.length; a++) {
                            var ak = String(fileAliases[a] || '').trim().toLowerCase();
                            if (ak) (byAlias[ak] = byAlias[ak] || []).push(rel);
                        }
                    }
                }
            }
            return {
                files: list,
                aliases: aliases,
                byRel: byRel,
                byStem: byStem,
                byName: byName,
                byAlias: byAlias
            };
        }

        function obsidianGetVaultIndex() {
            if (window._obsidianIndexCache && window._obsidianIndexCache.built) {
                return window._obsidianIndexCache.built;
            }
            var raw = window.obsidianVaultIndex;
            var files = [];
            var aliases = {};
            if (raw && Array.isArray(raw.files)) {
                files = raw.files;
                aliases = raw.aliases || {};
            } else if (typeof repoFileByPath !== 'undefined' && repoFileByPath) {
                files = Object.keys(repoFileByPath);
            }
            var built = obsidianBuildIndex(files, aliases);
            window._obsidianIndexCache = {built: built};
            return built;
        }

        function obsidianSetVaultIndex(raw) {
            window.obsidianVaultIndex = raw && Array.isArray(raw.files) ? raw : {files: [], aliases: {}};
            window._obsidianIndexCache = null;
            return obsidianGetVaultIndex();
        }

        function obsidianRefreshVaultIndex() {
            if (window.PROSEVIEW_STATIC || typeof fetch !== 'function') return Promise.resolve(obsidianGetVaultIndex());
            return fetch('/api/obsidian/index', {credentials: 'same-origin'})
                .then(function(r) { return r.ok ? r.json() : null; })
                .then(function(data) {
                    if (data && data.ok && Array.isArray(data.files)) {
                        return obsidianSetVaultIndex({files: data.files, aliases: data.aliases || {}});
                    }
                    return obsidianGetVaultIndex();
                })
                .catch(function() { return obsidianGetVaultIndex(); });
        }

        function obsidianResolveTarget(target, index, sourceRel, opts) {
            if (!index) return null;
            var isEmbed = !!(opts && opts.isEmbed);
            var raw = String(target || '').replace(/\\/g, '/').trim();
            var cleaned = raw;
            if (cleaned.slice(0, 2) === './') cleaned = cleaned.slice(2);
            var isExplicitPath = raw.charAt(0) === '/' || cleaned.indexOf('/') >= 0;
            if (cleaned.charAt(0) === '/') cleaned = cleaned.replace(/^\/+/, '');
            if (!cleaned) return sourceRel || null;
            var key = cleaned.toLowerCase();
            var suffix = _obsidianSuffix(cleaned);
            if (isExplicitPath) {
                if (key in index.byRel) return index.byRel[key];
                if (!isEmbed && !suffix && (key + '.md') in index.byRel) return index.byRel[key + '.md'];
                if (sourceRel) {
                    var sourceDir = _obsidianParentDir(sourceRel);
                    if (sourceDir) {
                        var relKey = (sourceDir + '/' + cleaned).toLowerCase();
                        if (relKey in index.byRel) return index.byRel[relKey];
                        if (!isEmbed && !suffix && (relKey + '.md') in index.byRel) return index.byRel[relKey + '.md'];
                    }
                }
            }
            var base = _obsidianBaseName(cleaned).toLowerCase();
            if (base in index.byName) return _obsidianPickBest(index.byName[base], sourceRel);
            if (!isEmbed) {
                if (base in index.byStem) return _obsidianPickBest(index.byStem[base], sourceRel);
                if (!suffix) {
                    var mdCands = (index.byName[base + '.md'] || []).concat(index.byName[base + '.markdown'] || []);
                    if (mdCands.length) return _obsidianPickBest(mdCands, sourceRel);
                }
                if (key in index.byAlias) return _obsidianPickBest(index.byAlias[key], sourceRel);
            }
            return null;
        }

        function obsidianWithoutComments(line, commented) {
            if (String(line).trim() === '%%') return {text: '', commented: !commented};
            if (commented) return {text: '', commented: true};
            var pieces = String(line).split('%%');
            if (pieces.length % 2 === 0) {
                var tail = pieces[pieces.length - 2] + '%%' + pieces[pieces.length - 1];
                pieces.splice(pieces.length - 2, 2, tail);
            }
            var kept = [];
            for (var i = 0; i < pieces.length; i += 2) kept.push(pieces[i]);
            return {text: kept.join(''), commented: false};
        }

        // Prepare prose for marked.lexer (Read the book / file preview):
        // hides %%comments%% (inline and standalone-%% blocks), preserving code fences.
        function obsidianPrepareMarkdown(text) {
            var src = String(text || '');
            if (src.indexOf('%%') < 0) return src;
            var lines = src.split('\n');
            var out = [];
            var fenced = false;
            var commented = false;
            for (var i = 0; i < lines.length; i++) {
                var line = lines[i];
                if (!commented && OBSIDIAN_FENCE_RE.test(line)) {
                    fenced = !fenced;
                    out.push(line);
                    continue;
                }
                if (fenced) { out.push(line); continue; }
                if (commented || line.indexOf('%%') >= 0) {
                    // Leave inline code spans untouched when stripping inline %%...%%.
                    var kept;
                    if (line.trim() === '%%' || commented) {
                        var res = obsidianWithoutComments(line, commented);
                        commented = res.commented;
                        if (!res.text.trim()) continue;
                        kept = res.text;
                    } else {
                        var segs = [];
                        var last = 0;
                        OBSIDIAN_CODE_SPAN_RE.lastIndex = 0;
                        var m;
                        while ((m = OBSIDIAN_CODE_SPAN_RE.exec(line)) !== null) {
                            segs.push(obsidianWithoutComments(line.slice(last, m.index), false).text);
                            segs.push(m[0]);
                            last = m.index + m[0].length;
                        }
                        segs.push(obsidianWithoutComments(line.slice(last), false).text);
                        kept = segs.join('');
                        if (!kept.trim()) continue;
                    }
                    out.push(kept);
                } else {
                    out.push(line);
                }
            }
            return out.join('\n');
        }

        // Mirrors proseview.obsidian.plain_obsidian for parity tests.
        function obsidianPlainText(text, index, sourceRel) {
            var src = String(text || '');
            var hasBox = src.indexOf('[ ]') >= 0 || src.indexOf('[x]') >= 0 || src.indexOf('[X]') >= 0;
            if (src.indexOf('[[') < 0 && src.indexOf('==') < 0 && src.indexOf('%%') < 0 && !hasBox) return src;
            var lines = src.split('\n');
            var out = [];
            var fenced = false;
            var commented = false;
            function rewriteSeg(seg) {
                seg = seg.replace(OBSIDIAN_EMBED_RE, function(_m, inner) {
                    var name = inner.split('|')[0].split('#')[0].trim();
                    if (!OBSIDIAN_IMAGE_RE.test(name)) return '';
                    var rel = obsidianResolveTarget(name, index, sourceRel, {isEmbed: true});
                    return rel ? '![](</' + rel + '>)' : '';
                });
                seg = seg.replace(OBSIDIAN_WIKILINK_RE, function(_m, inner) {
                    return obsidianSplitWikilink(inner).display;
                });
                return seg.replace(OBSIDIAN_HIGHLIGHT_RE, '$1');
            }
            for (var i = 0; i < lines.length; i++) {
                var line = lines[i];
                if (!commented && OBSIDIAN_FENCE_RE.test(line)) {
                    fenced = !fenced;
                    out.push(line);
                    continue;
                }
                if (fenced) { out.push(line); continue; }
                if (commented || line.indexOf('%%') >= 0) {
                    var r = obsidianWithoutComments(line, commented);
                    commented = r.commented;
                    if (!r.text.trim()) continue;
                    line = r.text;
                }
                if (line.indexOf('[ ]') >= 0 || line.indexOf('[x]') >= 0 || line.indexOf('[X]') >= 0) {
                    line = line.replace(OBSIDIAN_TASK_RE, function(_m, pre, mark, sp) {
                        return pre + (mark.toLowerCase() === 'x' ? '☑' : '☐') + sp;
                    });
                }
                var parts = [];
                var last = 0;
                OBSIDIAN_CODE_SPAN_RE.lastIndex = 0;
                var cm;
                while ((cm = OBSIDIAN_CODE_SPAN_RE.exec(line)) !== null) {
                    parts.push(rewriteSeg(line.slice(last, cm.index)));
                    parts.push(cm[0]);
                    last = cm.index + cm[0].length;
                }
                parts.push(rewriteSeg(line.slice(last)));
                out.push(parts.join(''));
            }
            return out.join('\n');
        }

        function _obsidianParseEmbed(inner) {
            var parts = String(inner || '').split('|');
            var target = (parts[0] || '').split('#')[0].trim();
            var widthRaw = parts.length > 1 ? parts[1].trim() : '';
            var width = /^\d+$/.test(widthRaw) ? parseInt(widthRaw, 10) : null;
            return {raw: inner, target: target, width: width};
        }

        // Convert a resolved vault-relative path to a scene key (if it's a scene) or null.
        function obsidianSceneKeyForPath(relPath) {
            if (!relPath) return null;
            var prefix = (typeof manuscriptSubdir === 'string' && manuscriptSubdir ? manuscriptSubdir.replace(/\/+$/, '') : 'manuscript');
            var norm = String(relPath).replace(/^\/+/, '');
            if (prefix && prefix !== '.') {
                if (norm.indexOf(prefix + '/') !== 0) return null;
                norm = norm.slice(prefix.length + 1);
            }
            var parts = norm.split('/');
            if (parts.length < 1 || parts.length > 2) return null;
            var fileName = parts[parts.length - 1];
            if (!/\.md$/i.test(fileName) || /^readme\.md$/i.test(fileName) || fileName.charAt(0) === '.') return null;
            if (parts.some(function(part) { return part.charAt(0) === '.'; })) return null;
            return norm;
        }

        function obsidianHrefForPath(relPath) {
            var sceneKey = obsidianSceneKeyForPath(relPath);
            if (sceneKey) return '#/scene/' + encodeURIComponent(sceneKey).replace(/%2F/gi, '/');
            return '#/file/' + encodeURIComponent(relPath).replace(/%2F/gi, '/');
        }

        function _obsidianSlugHeading(text) {
            return String(text || '').trim().toLowerCase().replace(/[^\w\s-]/g, '').replace(/\s+/g, '-');
        }

        function obsidianScrollToHeading(heading, targetKind) {
            var clean = String(heading || '').trim().replace(/^\^+/, '');
            if (!clean) return;
            var want = clean.toLowerCase();
            var slug = _obsidianSlugHeading(clean);
            setTimeout(function() {
                var selector = targetKind === 'file' ? '#filePreviewBody'
                    : targetKind === 'scene' ? '#sceneProseHost'
                    : (document.documentElement.dataset.view === 'file' ? '#filePreviewBody'
                        : document.documentElement.dataset.view === 'book' ? '#bookBody'
                        : '#sceneProseHost');
                var container = document.querySelector(selector);
                if (!container) return;
                var headings = container.querySelectorAll('h1, h2, h3, h4, h5, h6');
                for (var i = 0; i < headings.length; i++) {
                    var h = headings[i];
                    var txt = (h.textContent || '').trim();
                    if (txt.toLowerCase() === want || _obsidianSlugHeading(txt) === slug) {
                        h.scrollIntoView({block: 'center', behavior: 'smooth'});
                        h.classList.remove('para-flash');
                        void h.offsetWidth;
                        h.classList.add('para-flash');
                        return;
                    }
                }
            }, 80);
        }

        function obsidianScrollToLine(lineNo) {
            var targetLine = Number(lineNo);
            if (!targetLine || targetLine < 1) return;
            var attempts = 0;
            function tryScroll() {
                var host = document.getElementById('sceneProseHost');
                var nodes = host ? host.querySelectorAll('[data-line]') : [];
                if (!nodes.length && attempts++ < 15) {
                    setTimeout(tryScroll, 50);
                    return;
                }
                var best = null;
                var bestLine = -1;
                for (var i = 0; i < nodes.length; i++) {
                    var ln = parseInt(nodes[i].getAttribute('data-line'), 10);
                    if (isNaN(ln)) continue;
                    if (ln <= targetLine && ln > bestLine) { best = nodes[i]; bestLine = ln; }
                }
                if (!best && nodes.length) best = nodes[0];
                if (best) {
                    best.scrollIntoView({block: 'center', behavior: 'smooth'});
                    best.classList.remove('para-flash');
                    void best.offsetWidth;
                    best.classList.add('para-flash');
                }
            }
            setTimeout(tryScroll, 60);
        }

        function obsidianOpenTarget(relPath, heading, lineNo) {
            if (!relPath) return;
            var sceneKey = obsidianSceneKeyForPath(relPath);
            if (sceneKey && typeof paths !== 'undefined' && Array.isArray(paths) && paths.indexOf(sceneKey) >= 0) {
                var inBook = document.documentElement.dataset.view === 'book';
                if (inBook && typeof openBookScene === 'function') openBookScene(sceneKey, false);
                else if (typeof openSceneModal === 'function') openSceneModal(sceneKey);
                else location.hash = obsidianHrefForPath(relPath);
                if (heading) obsidianScrollToHeading(heading, 'scene');
                else if (lineNo) obsidianScrollToLine(lineNo);
                return;
            }
            if (typeof previewRepoFile === 'function') {
                Promise.resolve(previewRepoFile(relPath)).then(function() {
                    if (heading) obsidianScrollToHeading(heading, 'file');
                });
                return;
            }
            if (typeof renderRepoFile === 'function' && typeof repoFileByPath !== 'undefined' && repoFileByPath[relPath]) {
                renderRepoFile(repoFileByPath[relPath]);
            } else {
                location.hash = obsidianHrefForPath(relPath);
            }
            if (heading) obsidianScrollToHeading(heading, 'file');
        }

        // Inline anchored popover when clicking a missing wikilink:
        // "No file called Nima" + customizable destination folder + Create.
        var _obsidianPopover = null;
        var _obsidianPopoverOpener = null;

        function closeObsidianPopover(restoreFocus) {
            if (_obsidianPopover) {
                _obsidianPopover.remove();
                _obsidianPopover = null;
            }
            if (restoreFocus && _obsidianPopoverOpener && _obsidianPopoverOpener.focus) {
                try { _obsidianPopoverOpener.focus(); } catch (e) {}
            }
            _obsidianPopoverOpener = null;
        }

        function _positionObsidianPopover(pop, anchorEl) {
            document.body.appendChild(pop);
            var rect = anchorEl.getBoundingClientRect();
            var popRect = pop.getBoundingClientRect();
            var left = Math.min(window.innerWidth - popRect.width - 12, Math.max(12, rect.left));
            var top = rect.bottom + 6;
            if (top + popRect.height > window.innerHeight - 12) {
                top = Math.max(12, rect.top - popRect.height - 6);
            }
            pop.style.left = left + 'px';
            pop.style.top = top + 'px';
        }

        function openObsidianMissingPopover(anchorEl, targetName, sourceRel) {
            closeObsidianPopover(false);
            var pop = document.createElement('div');
            pop.className = 'pv-obsidian-popover';
            pop.setAttribute('role', 'dialog');
            pop.setAttribute('aria-label', 'Missing file');

            var title = document.createElement('div');
            title.className = 'pv-obsidian-popover-title';
            title.textContent = 'No file called ' + targetName;
            pop.appendChild(title);

            if (!window.PROSEVIEW_STATIC) {
                var row = document.createElement('label');
                row.className = 'pv-obsidian-popover-row';
                var lbl = document.createElement('span');
                lbl.textContent = 'Folder';
                var folderInput = document.createElement('input');
                folderInput.type = 'text';
                folderInput.value = _obsidianParentDir(sourceRel || '');
                folderInput.placeholder = 'Book folder (top level)';
                row.append(lbl, folderInput);
                pop.appendChild(row);

                var nameRow = document.createElement('label');
                nameRow.className = 'pv-obsidian-popover-row';
                var nLbl = document.createElement('span');
                nLbl.textContent = 'File';
                var base = _obsidianBaseName(targetName);
                var nameInput = document.createElement('input');
                nameInput.type = 'text';
                // As the sidebar's New file: a new file is always Markdown.
                nameInput.value = /\.md$/i.test(base) ? base : base + '.md';
                nameRow.append(nLbl, nameInput);
                pop.appendChild(nameRow);

                var status = document.createElement('div');
                status.className = 'pv-obsidian-popover-status';
                status.hidden = true;
                pop.appendChild(status);

                var actions = document.createElement('div');
                actions.className = 'pv-obsidian-popover-actions';
                var cancelBtn = document.createElement('button');
                cancelBtn.type = 'button';
                cancelBtn.className = 'pv-obsidian-btn';
                cancelBtn.textContent = 'Cancel';
                cancelBtn.onclick = function() { closeObsidianPopover(true); };
                var createBtn = document.createElement('button');
                createBtn.type = 'button';
                createBtn.className = 'pv-obsidian-btn is-primary';
                createBtn.textContent = 'Create file';
                createBtn.onclick = function() {
                    var parent = folderInput.value.trim().replace(/^\/+|\/+$/g, '');
                    var fname = nameInput.value.trim();
                    if (!fname) return;
                    createBtn.disabled = true;
                    status.hidden = true;
                    var req = typeof sidebarApi === 'function'
                        ? sidebarApi('/api/files/create', {parent: parent, name: fname, kind: 'file'})
                        : fetch('/api/files/create', {
                            method: 'POST',
                            credentials: 'same-origin',
                            headers: {'Content-Type': 'application/json', 'X-Proseview-Token': typeof pageSessionToken === 'string' ? pageSessionToken : ''},
                            body: JSON.stringify({parent: parent, name: fname, kind: 'file'})
                        }).then(function(r) { return r.json().then(function(d) { if (!r.ok || !d.ok) throw new Error(d.error || 'Could not create file'); return d; }); });
                    req.then(function(data) {
                        closeObsidianPopover(false);
                        if (typeof sidebarFinishMutation === 'function') {
                            sidebarFinishMutation(data, typeof sidebarCurrentPath === 'function' ? sidebarCurrentPath() : '', typeof parseHashRoute === 'function' ? parseHashRoute() : null);
                        }
                        obsidianRefreshVaultIndex().then(function() {
                            if (data.path) obsidianOpenTarget(data.path, '');
                        });
                    }).catch(function(err) {
                        createBtn.disabled = false;
                        status.hidden = false;
                        status.textContent = err.message || 'Could not create file.';
                    });
                };
                actions.append(cancelBtn, createBtn);
                pop.appendChild(actions);
            } else {
                var hint = document.createElement('div');
                hint.className = 'pv-obsidian-popover-status';
                hint.textContent = 'This copy is read-only.';
                pop.appendChild(hint);
            }

            _obsidianPopover = pop;
            _obsidianPopoverOpener = anchorEl;
            _positionObsidianPopover(pop, anchorEl);
        }

        // Hover preview popover (P1 item 11).
        var _obsidianHoverTimer = null;
        var _obsidianHoverEl = null;
        var _obsidianPreviewCache = {};

        function hideObsidianPreview() {
            if (_obsidianHoverTimer) { clearTimeout(_obsidianHoverTimer); _obsidianHoverTimer = null; }
            if (_obsidianHoverEl) { _obsidianHoverEl.remove(); _obsidianHoverEl = null; }
        }

        function _loadObsidianPreviewText(relPath) {
            if (relPath in _obsidianPreviewCache) return Promise.resolve(_obsidianPreviewCache[relPath]);
            var sceneKey = obsidianSceneKeyForPath(relPath);
            if (sceneKey && typeof contents !== 'undefined' && typeof contents[sceneKey] === 'string') {
                _obsidianPreviewCache[relPath] = contents[sceneKey];
                return Promise.resolve(contents[sceneKey]);
            }
            if (typeof repoFileByPath !== 'undefined' && repoFileByPath[relPath] && typeof repoFileByPath[relPath].body === 'string') {
                _obsidianPreviewCache[relPath] = repoFileByPath[relPath].body;
                return Promise.resolve(repoFileByPath[relPath].body);
            }
            if (window.PROSEVIEW_STATIC || typeof fetch !== 'function') return Promise.resolve('');
            return fetch('/repo-file?path=' + encodeURIComponent(relPath), {credentials: 'same-origin'})
                .then(function(r) { return r.ok ? r.json() : null; })
                .then(function(data) {
                    var body = (data && data.node && typeof data.node.body === 'string') ? data.node.body : '';
                    _obsidianPreviewCache[relPath] = body;
                    return body;
                })
                .catch(function() { return ''; });
        }

        function _obsidianSliceFromHeading(text, heading) {
            var clean = String(heading || '').trim().replace(/^\^+/, '');
            if (!clean) return text;
            var want = clean.toLowerCase();
            var slug = _obsidianSlugHeading(clean);
            var lines = String(text || '').split('\n');
            for (var i = 0; i < lines.length; i++) {
                var m = /^#{1,6}\s+(.+?)\s*#*\s*$/.exec(lines[i]);
                if (!m) continue;
                var title = m[1].trim();
                if (title.toLowerCase() === want || _obsidianSlugHeading(title) === slug) {
                    return lines.slice(i + 1).join('\n').trim() || lines.slice(i).join('\n').trim();
                }
            }
            return text;
        }

        function scheduleObsidianPreview(anchorEl, relPath, heading) {
            hideObsidianPreview();
            if (!relPath) return;
            _obsidianHoverTimer = setTimeout(function() {
                _loadObsidianPreviewText(relPath).then(function(raw) {
                    if (!raw || !document.body.contains(anchorEl)) return;
                    var stripped = String(raw).replace(/^---\s*\n[\s\S]*?\n(?:---|\.\.\.)\s*\n?/, '').trim();
                    stripped = obsidianPrepareMarkdown(stripped).trim();
                    if (heading) stripped = _obsidianSliceFromHeading(stripped, heading);
                    if (!stripped) return;
                    var card = document.createElement('div');
                    card.className = 'pv-obsidian-preview';
                    var head = document.createElement('div');
                    head.className = 'pv-obsidian-preview-title';
                    head.textContent = _obsidianStem(relPath) + (heading ? ' › ' + String(heading).replace(/^\^+/, '') : '');
                    var snippet = document.createElement('div');
                    snippet.className = 'pv-obsidian-preview-body';
                    var text = stripped.replace(/\s+/g, ' ');
                    snippet.textContent = text.length > 260 ? text.slice(0, 259) + '…' : text;
                    card.append(head, snippet);
                    document.body.appendChild(card);
                    var rect = anchorEl.getBoundingClientRect();
                    var cr = card.getBoundingClientRect();
                    card.style.left = Math.min(window.innerWidth - cr.width - 12, Math.max(12, rect.left)) + 'px';
                    var top = rect.bottom + 6;
                    if (top + cr.height > window.innerHeight - 12) top = Math.max(12, rect.top - cr.height - 6);
                    card.style.top = top + 'px';
                    _obsidianHoverEl = card;
                });
            }, 350);
        }

        function makeObsidianWikilinkElement(inner, sourceRel) {
            var parts = obsidianSplitWikilink(inner);
            var index = obsidianGetVaultIndex();
            var resolved = obsidianResolveTarget(parts.target, index, sourceRel, {isEmbed: false});
            var a = document.createElement('a');
            a.className = 'pv-wikilink' + (resolved ? '' : ' is-missing');
            a.textContent = parts.display;
            a.dataset.obsidianRaw = inner;
            a.dataset.obsidianTarget = parts.target;
            if (parts.heading) a.dataset.obsidianHeading = parts.heading;
            if (resolved) {
                a.href = obsidianHrefForPath(resolved);
                a.dataset.resolvedPath = resolved;
                a.title = resolved + (parts.heading ? ' #' + parts.heading.replace(/^\^+/, '') : '');
            } else {
                a.href = '#';
                a.title = 'No file called ' + (parts.target || parts.display);
            }
            a.addEventListener('click', function(ev) {
                if (ev.button !== 0) return;
                hideObsidianPreview();
                if (!resolved) {
                    ev.preventDefault();
                    ev.stopPropagation();
                    openObsidianMissingPopover(a, parts.target || parts.display, sourceRel);
                    return;
                }
                if (ev.metaKey || ev.ctrlKey || ev.shiftKey || ev.altKey) {
                    // Let the browser handle new tabs, split view, and windows
                    // via the real href on this <a> element.
                    ev.stopPropagation();
                    return;
                }
                ev.preventDefault();
                ev.stopPropagation();
                obsidianOpenTarget(resolved, parts.heading);
            });
            a.addEventListener('auxclick', function(ev) {
                if (ev.button !== 1 || !resolved) return;
                ev.preventDefault();
                ev.stopPropagation();
                var url = location.origin + location.pathname + location.search + obsidianHrefForPath(resolved);
                window.open(url, '_blank', 'noopener');
            });
            if (resolved) {
                a.addEventListener('mouseenter', function() { scheduleObsidianPreview(a, resolved, parts.heading); });
                a.addEventListener('mouseleave', hideObsidianPreview);
                a.addEventListener('focus', function() { scheduleObsidianPreview(a, resolved, parts.heading); });
                a.addEventListener('blur', hideObsidianPreview);
            }
            return a;
        }

        function makeObsidianEmbedElement(inner, sourceRel, opts) {
            var info = _obsidianParseEmbed(inner);
            var index = obsidianGetVaultIndex();
            var inEditor = !!(opts && opts.inEditor);
            if (!OBSIDIAN_IMAGE_RE.test(info.target)) {
                if (!inEditor) return document.createTextNode('');
                var note = document.createElement('span');
                note.className = 'pv-obsidian-embed-missing';
                note.textContent = info.target || inner;
                return note;
            }
            var resolved = obsidianResolveTarget(info.target, index, sourceRel, {isEmbed: true});
            if (!resolved) {
                var ph = document.createElement('span');
                ph.className = 'md-image-placeholder pv-obsidian-embed-missing';
                ph.textContent = info.target;
                ph.title = 'Image not found: ' + info.target;
                return ph;
            }
            var url = typeof resolveImageSrc === 'function'
                ? resolveImageSrc('/' + resolved, {basePath: sourceRel || ''})
                : '/repo-asset/' + resolved.split('/').map(encodeURIComponent).join('/');
            if (!url) {
                var hidden = document.createElement('span');
                hidden.className = 'md-image-placeholder';
                hidden.textContent = info.target;
                return hidden;
            }
            var img = document.createElement('img');
            img.className = 'md-image pv-obsidian-embed';
            img.src = url;
            img.alt = _obsidianBaseName(info.target);
            if (info.width) img.style.width = info.width + 'px';
            img.loading = 'lazy';
            img.referrerPolicy = 'no-referrer';
            return img;
        }

        // Used by appendMarkdownTokens (68-discuss.js) when ctx.obsidian is true.
        var _OBSIDIAN_INLINE_TOKEN_RE = /!\[\[([^\[\]\n]+?)\]\]|\[\[([^\[\]\n]+?)\]\]|(?<!=)==(?=\S)(.+?)(?<=\S)==(?!=)/g;

        function obsidianAppendTextWithSyntax(parent, text, ctx) {
            var s = String(text || '');
            if (s.indexOf('[[') < 0 && s.indexOf('==') < 0) {
                parent.appendChild(document.createTextNode(s));
                return;
            }
            var sourceRel = (ctx && ctx.basePath) || '';
            var last = 0;
            _OBSIDIAN_INLINE_TOKEN_RE.lastIndex = 0;
            var m;
            while ((m = _OBSIDIAN_INLINE_TOKEN_RE.exec(s)) !== null) {
                if (m.index > last) parent.appendChild(document.createTextNode(s.slice(last, m.index)));
                if (m[1] !== undefined) {
                    parent.appendChild(makeObsidianEmbedElement(m[1], sourceRel));
                } else if (m[2] !== undefined) {
                    parent.appendChild(makeObsidianWikilinkElement(m[2], sourceRel));
                } else if (m[3] !== undefined) {
                    var mark = document.createElement('mark');
                    mark.className = 'pv-highlight';
                    mark.textContent = m[3];
                    parent.appendChild(mark);
                }
                last = m.index + m[0].length;
            }
            if (last < s.length) parent.appendChild(document.createTextNode(s.slice(last)));
        }

        // Close popovers on Escape / outside click globally.
        if (typeof document !== 'undefined' && document.addEventListener) {
            document.addEventListener('keydown', function(ev) {
                if (ev.key === 'Escape') {
                    hideObsidianPreview();
                    if (_obsidianPopover) {
                        ev.stopPropagation();
                        closeObsidianPopover(true);
                    }
                    if (_obsidianSuggest) {
                        ev.stopPropagation();
                        closeObsidianSuggest();
                    }
                }
            }, true);
            document.addEventListener('mousedown', function(ev) {
                if (_obsidianPopover && !_obsidianPopover.contains(ev.target) &&
                    (!_obsidianPopoverOpener || !_obsidianPopoverOpener.contains(ev.target))) {
                    closeObsidianPopover(false);
                }
                if (_obsidianSuggest && !_obsidianSuggest.contains(ev.target)) {
                    closeObsidianSuggest();
                }
            });
        }

        // Wrap ==...== highlights across inline nodes (e.g. ==a *very* odd==)
        // in a rendered block element without touching code/pre or existing marks.
        function obsidianApplyHighlightsInElement(root) {
            if (!root || !root.textContent || root.textContent.indexOf('==') < 0) return;
            var blocks = root.querySelectorAll('p, li, td, th, blockquote, h1, h2, h3, h4, h5, h6');
            var targets = blocks.length ? Array.prototype.slice.call(blocks) : [root];
            targets.forEach(function(block) {
                if (!block.textContent || block.textContent.indexOf('==') < 0) return;
                // Only process direct text nodes of this block (and inline children), not nested blocks.
                var walker = document.createTreeWalker(block, NodeFilter.SHOW_TEXT, {
                    acceptNode: function(node) {
                        var el = node.parentElement;
                        while (el && el !== block) {
                            var tag = el.tagName;
                            if (tag === 'CODE' || tag === 'PRE' || tag === 'SCRIPT' || tag === 'STYLE' ||
                                tag === 'MARK' || tag === 'P' || tag === 'LI' || tag === 'BLOCKQUOTE' ||
                                tag === 'UL' || tag === 'OL' || tag === 'TABLE') {
                                return NodeFilter.FILTER_REJECT;
                            }
                            el = el.parentElement;
                        }
                        return NodeFilter.FILTER_ACCEPT;
                    }
                });
                var nodes = [];
                var full = '';
                var n;
                while ((n = walker.nextNode())) {
                    nodes.push({node: n, start: full.length, end: full.length + n.nodeValue.length});
                    full += n.nodeValue;
                }
                if (full.indexOf('==') < 0) return;
                var ranges = [];
                var re = /(?<!=)==(?=\S)([\s\S]+?)(?<=\S)==(?!=)/g;
                var m;
                while ((m = re.exec(full)) !== null) {
                    ranges.push({start: m.index, end: m.index + m[0].length});
                }
                if (!ranges.length) return;
                function locate(offset) {
                    for (var i = 0; i < nodes.length; i++) {
                        if (offset <= nodes[i].end) return {node: nodes[i].node, offset: offset - nodes[i].start};
                    }
                    return null;
                }
                // Apply from right to left so earlier offsets remain valid.
                for (var r = ranges.length - 1; r >= 0; r--) {
                    var rng = ranges[r];
                    var openStart = locate(rng.start);
                    var openEnd = locate(rng.start + 2);
                    var closeStart = locate(rng.end - 2);
                    var closeEnd = locate(rng.end);
                    if (!openStart || !openEnd || !closeStart || !closeEnd) continue;
                    try {
                        var innerRange = document.createRange();
                        innerRange.setStart(openEnd.node, openEnd.offset);
                        innerRange.setEnd(closeStart.node, closeStart.offset);
                        var mark = document.createElement('mark');
                        mark.className = 'pv-highlight';
                        mark.appendChild(innerRange.extractContents());
                        var fullRange = document.createRange();
                        fullRange.setStart(openStart.node, openStart.offset);
                        fullRange.setEnd(closeEnd.node, closeEnd.offset);
                        fullRange.deleteContents();
                        fullRange.insertNode(mark);
                    } catch (e) {
                        // Leave untouched if range crosses non-inline boundaries.
                    }
                }
            });
        }

        // ── ProseMirror markdown-it plugin, schema specs, and editor UI ─────────

        function obsidianMarkdownPlugin(md) {
            if (md.__proseviewObsidian) return md;
            md.__proseviewObsidian = true;
            md.enable(['strikethrough', 'table']);

            // Standalone %% ... %% block comments (multi-line delimiter lines
            // or a single standalone line with no inner %%).
            md.block.ruler.before('fence', 'obsidian_comment_block', function(state, startLine, endLine, silent) {
                var pos = state.bMarks[startLine] + state.tShift[startLine];
                var max = state.eMarks[startLine];
                var trimmed = state.src.slice(pos, max).trim();
                if (trimmed === '%%') {
                    var nextLine = startLine + 1;
                    var found = false;
                    while (nextLine < endLine) {
                        var np = state.bMarks[nextLine] + state.tShift[nextLine];
                        var nm = state.eMarks[nextLine];
                        if (state.src.slice(np, nm).trim() === '%%') { found = true; break; }
                        nextLine++;
                    }
                    if (!found) return false;
                    if (silent) return true;
                    var token = state.push('obsidian_comment_block', '', 0);
                    token.map = [startLine, nextLine + 1];
                    token.block = true;
                    token.content = state.getLines(startLine, nextLine + 1, 0, false).replace(/\n$/, '');
                    state.line = nextLine + 1;
                    return true;
                }
                if (trimmed.length >= 4 && trimmed.indexOf('%%') === 0 && trimmed.slice(-2) === '%%'
                    && trimmed.indexOf('%%', 2) === trimmed.length - 2) {
                    if (silent) return true;
                    var single = state.push('obsidian_comment_block', '', 0);
                    single.map = [startLine, startLine + 1];
                    single.block = true;
                    single.content = trimmed;
                    state.line = startLine + 1;
                    return true;
                }
                return false;
            }, {alt: ['paragraph', 'reference', 'blockquote', 'list']});

            // Inline %%comment%%.
            md.inline.ruler.before('emphasis', 'obsidian_comment', function(state, silent) {
                if (state.src.charCodeAt(state.pos) !== 0x25 || state.src.charCodeAt(state.pos + 1) !== 0x25) return false;
                var close = state.src.indexOf('%%', state.pos + 2);
                if (close < 0 || state.src.slice(state.pos + 2, close).indexOf('\n') >= 0) return false;
                if (!silent) {
                    var tok = state.push('obsidian_comment', '', 0);
                    tok.content = state.src.slice(state.pos, close + 2);
                }
                state.pos = close + 2;
                return true;
            });

            // Inline ![[embed]].
            md.inline.ruler.before('image', 'obsidian_embed', function(state, silent) {
                if (state.src.charCodeAt(state.pos) !== 0x21 ||
                    state.src.charCodeAt(state.pos + 1) !== 0x5B ||
                    state.src.charCodeAt(state.pos + 2) !== 0x5B) return false;
                var rest = state.src.slice(state.pos + 3, state.posMax);
                var close = rest.indexOf(']]');
                if (close <= 0) return false;
                var inner = rest.slice(0, close);
                if (inner.indexOf('[') >= 0 || inner.indexOf('\n') >= 0) return false;
                if (!silent) {
                    var tok = state.push('obsidian_embed', '', 0);
                    tok.meta = {inner: inner};
                    tok.content = '![[' + inner + ']]';
                }
                state.pos += close + 5;
                return true;
            });

            // Inline [[wikilink]].
            md.inline.ruler.before('link', 'obsidian_wikilink', function(state, silent) {
                if (state.src.charCodeAt(state.pos) !== 0x5B || state.src.charCodeAt(state.pos + 1) !== 0x5B) return false;
                var rest = state.src.slice(state.pos + 2, state.posMax);
                var close = rest.indexOf(']]');
                if (close <= 0) return false;
                var inner = rest.slice(0, close);
                if (inner.indexOf('[') >= 0 || inner.indexOf('\n') >= 0) return false;
                if (!silent) {
                    var tok = state.push('obsidian_wikilink', '', 0);
                    tok.meta = {inner: inner};
                    tok.content = '[[' + inner + ']]';
                }
                state.pos += close + 4;
                return true;
            });

            // Inline ==highlight==. Tokenizes inner Markdown (so ==a *very* odd== keeps *very* as em).
            md.inline.ruler.before('emphasis', 'obsidian_highlight', function(state, silent) {
                var pos = state.pos;
                if (state.src.charCodeAt(pos) !== 0x3D || state.src.charCodeAt(pos + 1) !== 0x3D) return false;
                if (pos > 0 && state.src.charCodeAt(pos - 1) === 0x3D) return false;
                if (pos + 2 >= state.posMax || /\s/.test(state.src.charAt(pos + 2))) return false;
                var end = state.src.indexOf('==', pos + 2);
                if (end <= pos + 2 || end + 2 > state.posMax) return false;
                if (end + 2 < state.src.length && state.src.charCodeAt(end + 2) === 0x3D) return false;
                var inner = state.src.slice(pos + 2, end);
                if (!inner.trim() || /\s$/.test(inner) || inner.indexOf('\n') >= 0) return false;
                if (!silent) {
                    var open = state.push('highlight_open', 'mark', 1);
                    open.markup = '==';
                    var oldPosMax = state.posMax;
                    state.pos = pos + 2;
                    state.posMax = end;
                    state.md.inline.tokenize(state);
                    state.posMax = oldPosMax;
                    var close = state.push('highlight_close', 'mark', -1);
                    close.markup = '==';
                }
                state.pos = end + 2;
                return true;
            });

            // Task list checkboxes inside list items: turn leading "[ ] " / "[x] " into task_checkbox token.
            md.core.ruler.after('inline', 'obsidian_task_checkbox', function(state) {
                var tokens = state.tokens;
                for (var i = 0; i < tokens.length - 2; i++) {
                    if (tokens[i].type !== 'list_item_open') continue;
                    var para = tokens[i + 1];
                    var inline = tokens[i + 2];
                    if (para.type !== 'paragraph_open' || inline.type !== 'inline' || !inline.children || !inline.children.length) continue;
                    var first = inline.children[0];
                    if (first.type !== 'text') continue;
                    var match = /^\[([ xX])\](\s+)/.exec(first.content);
                    if (!match) continue;
                    var tok = new state.Token('task_checkbox', '', 0);
                    tok.meta = {checked: match[1].toLowerCase() === 'x', marker: match[1]};
                    first.content = first.content.slice(match[0].length);
                    if (first.content.length === 0) inline.children.shift();
                    inline.children.unshift(tok);
                }
            });

            return md;
        }

        // Wraps a markdown-it tokenizer so tables at ANY nesting level (top-level,
        // inside callouts, blockquotes, or lists) emit a single table_raw token
        // holding their unprefixed source lines (read-only raw_block).
        function _obsidianStripContainerPrefix(lines, quoteDepth, listDepth) {
            var out = lines.map(function(line) {
                var s = line;
                for (var q = 0; q < quoteDepth; q++) {
                    s = s.replace(/^[ \t]*>[ \t]?/, '');
                }
                return s;
            });
            if (listDepth > 0) {
                var minIndent = Infinity;
                out.forEach(function(line) {
                    if (!line.trim()) return;
                    var m = /^([ \t]+)/.exec(line);
                    var n = m ? m[1].length : 0;
                    if (n < minIndent) minIndent = n;
                });
                if (minIndent > 0 && minIndent < Infinity) {
                    out = out.map(function(line) { return line.slice(Math.min(minIndent, line.length)); });
                }
            }
            return out;
        }

        function obsidianWrapTokenizerForTables(tokenizer) {
            return {parse: function(src, env) {
                var lines = String(src || '').split('\n');
                var tokens = tokenizer.parse(src, env);
                var out = [];
                var quoteDepth = 0;
                var listDepth = 0;
                for (var i = 0; i < tokens.length; i++) {
                    var t = tokens[i];
                    if (t.type === 'blockquote_open' || t.type === 'callout_open') { quoteDepth++; out.push(t); continue; }
                    if (t.type === 'blockquote_close' || t.type === 'callout_close') { quoteDepth = Math.max(0, quoteDepth - 1); out.push(t); continue; }
                    if (t.type === 'list_item_open') { listDepth++; out.push(t); continue; }
                    if (t.type === 'list_item_close') { listDepth = Math.max(0, listDepth - 1); out.push(t); continue; }
                    if (t.type !== 'table_open' || !t.map) { out.push(t); continue; }
                    var raw = new t.constructor('table_raw', '', 0);
                    raw.map = t.map;
                    raw.level = t.level;
                    raw.block = true;
                    var slice = lines.slice(t.map[0], t.map[1]);
                    if (quoteDepth > 0 || listDepth > 0) slice = _obsidianStripContainerPrefix(slice, quoteDepth, listDepth);
                    raw.content = slice.join('\n').replace(/\s+$/, '');
                    out.push(raw);
                    var depth = 1;
                    while (++i < tokens.length && depth > 0) {
                        if (tokens[i].type === 'table_open') depth++;
                        else if (tokens[i].type === 'table_close') depth--;
                    }
                    i--;
                }
                return out;
            }};
        }

        function createObsidianRawBlockView(node, viewOrPath) {
            var dom = document.createElement('div');
            dom.className = 'pm-raw-block';
            dom.contentEditable = 'false';
            dom.title = 'Tables are kept as written. Change them in your text editor.';
            var basePath = typeof viewOrPath === 'string'
                ? viewOrPath
                : ((typeof proseEditorPathForView === 'function' && viewOrPath ? proseEditorPathForView(viewOrPath) : '')
                    || _obsidianCurrentSourceRel());
            if (typeof renderSafeMarkdown === 'function') {
                renderSafeMarkdown(dom, node.attrs.raw, {basePath: basePath, obsidian: true});
            } else {
                dom.textContent = node.attrs.raw;
            }
            return {dom: dom, ignoreMutation: function() { return true; }};
        }

        // P2 item 15: "Where this appears" plain list at the bottom of a file's page.
        // Collapsed by default inside <details> so character sheets stay prose-first.
        function renderObsidianBacklinks(container, relPath) {
            if (!container || !relPath || window.PROSEVIEW_STATIC) return;
            if (!/\.(md|markdown)$/i.test(relPath)) return;
            var section = document.createElement('details');
            section.className = 'pv-backlinks';
            section.setAttribute('aria-label', 'Where this appears');
            section.hidden = true;
            container.appendChild(section);

            fetch('/api/obsidian/backlinks?path=' + encodeURIComponent(relPath), {credentials: 'same-origin'})
                .then(function(r) { return r.ok ? r.json() : null; })
                .then(function(data) {
                    if (!data || !data.ok || !Array.isArray(data.items) || !data.items.length) return;
                    if (!document.body.contains(section)) return;
                    var heading = document.createElement('summary');
                    heading.className = 'pv-backlinks-title';
                    heading.textContent = 'Where this appears (' + data.items.length + ')';
                    var list = document.createElement('ul');
                    list.className = 'pv-backlinks-list';
                    data.items.forEach(function(item) {
                        var li = document.createElement('li');
                        li.className = 'pv-backlinks-item' + (item.kind === 'link' ? ' is-link' : '');
                        var btn = document.createElement('button');
                        btn.type = 'button';
                        btn.className = 'pv-backlinks-btn';
                        var where = document.createElement('span');
                        where.className = 'pv-backlinks-where';
                        where.textContent = item.title + ' · line ' + item.line;
                        var excerpt = document.createElement('span');
                        excerpt.className = 'pv-backlinks-excerpt';
                        excerpt.textContent = item.text;
                        btn.append(where, excerpt);
                        btn.addEventListener('click', function() {
                            obsidianOpenTarget(item.path, '', item.line);
                        });
                        li.appendChild(btn);
                        list.appendChild(li);
                    });
                    section.append(heading, list);
                    section.hidden = false;
                })
                .catch(function() {});
        }

        var obsidianWikilinkNodeSpec = {
            attrs: {raw: {default: ''}},
            inline: true,
            group: 'inline',
            atom: true,
            selectable: true,
            parseDOM: [{tag: 'span.pv-wikilink', getAttrs: function(dom) {
                return {raw: dom.getAttribute('data-obsidian-raw') || ''};
            }}],
            toDOM: function(node) {
                var parts = obsidianSplitWikilink(node.attrs.raw);
                return ['span', {
                    'class': 'pv-wikilink',
                    'data-obsidian-raw': node.attrs.raw,
                    'data-obsidian-target': parts.target
                }, parts.display];
            }
        };

        var obsidianEmbedNodeSpec = {
            attrs: {raw: {default: ''}},
            inline: true,
            group: 'inline',
            atom: true,
            selectable: true,
            parseDOM: [{tag: 'span.pv-obsidian-embed-node', getAttrs: function(dom) {
                return {raw: dom.getAttribute('data-obsidian-raw') || ''};
            }}],
            toDOM: function(node) {
                return ['span', {
                    'class': 'pv-obsidian-embed-node',
                    'data-obsidian-raw': node.attrs.raw
                }, '![[' + node.attrs.raw + ']]'];
            }
        };

        var obsidianCommentNodeSpec = {
            attrs: {raw: {default: ''}},
            inline: true,
            group: 'inline',
            atom: true,
            selectable: true,
            parseDOM: [{tag: 'span.pv-obsidian-comment', getAttrs: function(dom) {
                return {raw: dom.getAttribute('data-obsidian-raw') || ''};
            }}],
            toDOM: function(node) {
                return ['span', {
                    'class': 'pv-obsidian-comment',
                    'data-obsidian-raw': node.attrs.raw
                }, node.attrs.raw];
            }
        };

        var obsidianCommentBlockNodeSpec = {
            attrs: {raw: {default: ''}},
            group: 'block',
            atom: true,
            selectable: false,
            parseDOM: [{tag: 'div.pv-obsidian-comment-block', getAttrs: function(dom) {
                return {raw: dom.getAttribute('data-obsidian-raw') || ''};
            }}],
            toDOM: function(node) {
                return ['div', {
                    'class': 'pv-obsidian-comment-block',
                    'data-obsidian-raw': node.attrs.raw
                }, node.attrs.raw];
            }
        };

        var taskCheckboxNodeSpec = {
            attrs: {checked: {default: false}, marker: {default: ' '}},
            inline: true,
            group: 'inline',
            atom: true,
            selectable: false,
            parseDOM: [{tag: 'input.pv-task-checkbox', getAttrs: function(dom) {
                var c = !!dom.checked;
                return {checked: c, marker: c ? 'x' : ' '};
            }}],
            toDOM: function(node) {
                var attrs = {
                    'type': 'checkbox',
                    'class': 'pv-task-checkbox',
                    'data-checked': node.attrs.checked ? 'true' : 'false'
                };
                if (node.attrs.checked) attrs.checked = 'checked';
                return ['input', attrs];
            }
        };

        var highlightMarkSpec = {
            parseDOM: [{tag: 'mark.pv-highlight'}, {tag: 'mark'}],
            toDOM: function() { return ['mark', {'class': 'pv-highlight'}, 0]; }
        };

        var strikethroughMarkSpec = {
            parseDOM: [{tag: 'del'}, {tag: 's'}, {style: 'text-decoration=line-through'}],
            toDOM: function() { return ['del', 0]; }
        };

        var obsidianParserTokens = {
            obsidian_wikilink: {node: 'obsidian_wikilink', getAttrs: function(tok) { return {raw: tok.meta.inner}; }},
            obsidian_embed: {node: 'obsidian_embed', getAttrs: function(tok) { return {raw: tok.meta.inner}; }},
            obsidian_comment: {node: 'obsidian_comment', getAttrs: function(tok) { return {raw: tok.content}; }},
            obsidian_comment_block: {node: 'obsidian_comment_block', getAttrs: function(tok) { return {raw: tok.content}; }},
            task_checkbox: {node: 'task_checkbox', getAttrs: function(tok) { return {checked: tok.meta.checked, marker: tok.meta.marker}; }},
            highlight: {mark: 'highlight'},
            s: {mark: 'strikethrough'}
        };

        var obsidianSerializerNodes = {
            obsidian_wikilink: function(state, node) { state.write('[[' + node.attrs.raw + ']]'); },
            obsidian_embed: function(state, node) { state.write('![[' + node.attrs.raw + ']]'); },
            obsidian_comment: function(state, node) { state.write(node.attrs.raw); },
            obsidian_comment_block: function(state, node) { state.write(node.attrs.raw); state.closeBlock(node); },
            task_checkbox: function(state, node) { state.write('[' + (node.attrs.checked ? (node.attrs.marker && node.attrs.marker.toLowerCase() === 'x' ? node.attrs.marker : 'x') : ' ') + '] '); }
        };

        var obsidianSerializerMarks = {
            highlight: {open: '==', close: '==', mixable: true, expelEnclosingWhitespace: true},
            strikethrough: {open: '~~', close: '~~', mixable: true, expelEnclosingWhitespace: true}
        };

        // Node views for wikilinks (resolved vs missing styling) and embeds (live image with width).
        function _obsidianCurrentSourceRel() {
            if (typeof fileEditActive === 'function' && fileEditActive() && typeof fileEdit !== 'undefined' && fileEdit.path) {
                return fileEdit.path;
            }
            var p = (typeof _pmViewPath === 'string' && _pmViewPath) || (typeof paths !== 'undefined' && typeof curIdx === 'number' && curIdx >= 0 ? paths[curIdx] : '');
            if (!p) return '';
            var prefix = (typeof manuscriptSubdir === 'string' && manuscriptSubdir) ? manuscriptSubdir.replace(/\/+$/, '') : 'manuscript';
            return prefix && prefix !== '.' ? prefix + '/' + p : p;
        }

        function createObsidianWikilinkNodeView(node) {
            var dom = document.createElement('span');
            function render(n) {
                var parts = obsidianSplitWikilink(n.attrs.raw);
                var sourceRel = _obsidianCurrentSourceRel();
                var resolved = obsidianResolveTarget(parts.target, obsidianGetVaultIndex(), sourceRel, {isEmbed: false});
                dom.className = 'pv-wikilink' + (resolved ? '' : ' is-missing');
                dom.textContent = parts.display;
                dom.setAttribute('data-obsidian-raw', n.attrs.raw);
                dom.setAttribute('data-obsidian-target', parts.target);
                if (resolved) {
                    dom.setAttribute('data-resolved-path', resolved);
                    dom.title = resolved + (parts.heading ? ' #' + parts.heading.replace(/^\^+/, '') : '');
                } else {
                    dom.removeAttribute('data-resolved-path');
                    dom.title = 'No file called ' + (parts.target || parts.display);
                }
            }
            render(node);
            return {
                dom: dom,
                update: function(next) {
                    if (next.type !== node.type) return false;
                    node = next;
                    render(next);
                    return true;
                },
                ignoreMutation: function() { return true; }
            };
        }

        function createObsidianEmbedNodeView(node) {
            var dom = document.createElement('span');
            dom.className = 'pv-obsidian-embed-node';
            dom.contentEditable = 'false';
            function render(n) {
                dom.replaceChildren();
                dom.setAttribute('data-obsidian-raw', n.attrs.raw);
                dom.appendChild(makeObsidianEmbedElement(n.attrs.raw, _obsidianCurrentSourceRel(), {inEditor: true}));
            }
            render(node);
            return {
                dom: dom,
                update: function(next) {
                    if (next.type !== node.type) return false;
                    node = next;
                    render(next);
                    return true;
                },
                ignoreMutation: function() { return true; }
            };
        }

        // Small box for editing a wikilink while editing (per proposal mockup).
        function openObsidianLinkEditPopover(view, pos, node, anchorEl) {
            closeObsidianPopover(false);
            var parts = obsidianSplitWikilink(node.attrs.raw);
            var pop = document.createElement('div');
            pop.className = 'pv-obsidian-popover';
            pop.setAttribute('role', 'dialog');
            pop.setAttribute('aria-label', 'Edit link');

            var fileRow = document.createElement('label');
            fileRow.className = 'pv-obsidian-popover-row';
            var fileLbl = document.createElement('span');
            fileLbl.textContent = 'File';
            var fileInput = document.createElement('input');
            fileInput.type = 'text';
            fileInput.value = parts.target + (parts.heading ? '#' + parts.heading : '');
            fileRow.append(fileLbl, fileInput);

            var textRow = document.createElement('label');
            textRow.className = 'pv-obsidian-popover-row';
            var textLbl = document.createElement('span');
            textLbl.textContent = 'Text';
            var textInput = document.createElement('input');
            textInput.type = 'text';
            textInput.value = parts.alias || parts.target;
            textRow.append(textLbl, textInput);

            var actions = document.createElement('div');
            actions.className = 'pv-obsidian-popover-actions';
            var removeBtn = document.createElement('button');
            removeBtn.type = 'button';
            removeBtn.className = 'pv-obsidian-btn';
            removeBtn.textContent = 'Remove';
            removeBtn.onclick = function() {
                var display = textInput.value.trim() || parts.display;
                var tr = view.state.tr.replaceWith(pos, pos + node.nodeSize, view.state.schema.text(display));
                view.dispatch(tr);
                closeObsidianPopover(false);
                view.focus();
            };
            var doneBtn = document.createElement('button');
            doneBtn.type = 'button';
            doneBtn.className = 'pv-obsidian-btn is-primary';
            doneBtn.textContent = 'Done';
            function commit() {
                var nextTarget = fileInput.value.trim();
                var nextText = textInput.value.trim();
                if (!nextTarget) { closeObsidianPopover(false); view.focus(); return; }
                var baseTarget = nextTarget.split('#')[0].trim();
                var nextRaw = (nextText && nextText !== baseTarget) ? nextTarget + '|' + nextText : nextTarget;
                var tr = view.state.tr.setNodeMarkup(pos, null, {raw: nextRaw});
                view.dispatch(tr);
                closeObsidianPopover(false);
                view.focus();
            }
            doneBtn.onclick = commit;
            [fileInput, textInput].forEach(function(inp) {
                inp.addEventListener('keydown', function(ev) {
                    if (ev.key === 'Enter') { ev.preventDefault(); commit(); }
                    else if (ev.key === 'Escape') { ev.preventDefault(); ev.stopPropagation(); closeObsidianPopover(false); view.focus(); }
                });
            });
            actions.append(removeBtn, doneBtn);
            pop.append(fileRow, textRow, actions);
            _obsidianPopover = pop;
            _obsidianPopoverOpener = anchorEl;
            _positionObsidianPopover(pop, anchorEl);
            fileInput.focus();
            fileInput.select();
        }

        // P1 item 9: [[ suggestion popover (includes frontmatter aliases).
        var _obsidianSuggest = null;
        var _obsidianSuggestState = null;

        function closeObsidianSuggest() {
            if (_obsidianSuggest) { _obsidianSuggest.remove(); _obsidianSuggest = null; }
            _obsidianSuggestState = null;
        }

        function _obsidianSuggestMatches(query) {
            var q = String(query || '').trim().toLowerCase();
            var index = obsidianGetVaultIndex();
            var items = [];
            var seen = {};
            for (var i = 0; i < index.files.length; i++) {
                var rel = index.files[i];
                if (!/\.(md|markdown)$/i.test(rel)) continue;
                var stem = _obsidianStem(rel);
                var stemCands = index.byStem[stem.toLowerCase()] || [];
                var relNoExt = rel.replace(/\.(md|markdown)$/i, '');
                var insertTarget = stemCands.length > 1 ? relNoExt : stem;
                if (!q || rel.toLowerCase().indexOf(q) >= 0 || stem.toLowerCase().indexOf(q) >= 0) {
                    if (!seen[insertTarget + '|' + rel]) {
                        seen[insertTarget + '|' + rel] = true;
                        items.push({label: stem, insert: insertTarget, detail: _obsidianParentDir(rel), rel: rel});
                    }
                }
                var aliases = index.aliases[rel];
                if (Array.isArray(aliases)) {
                    for (var a = 0; a < aliases.length; a++) {
                        var al = String(aliases[a] || '').trim();
                        if (!al) continue;
                        if (!q || al.toLowerCase().indexOf(q) >= 0) {
                            if (!seen[al + '|' + rel]) {
                                seen[al + '|' + rel] = true;
                                // Saved as [[Nima|Nim]], as Obsidian does, so the file name is in the link.
                                items.push({label: al, insert: insertTarget + '|' + al, detail: stem + ' (alias)', rel: rel});
                            }
                        }
                    }
                }
                if (items.length >= 18) break;
            }
            return items;
        }

        function _updateObsidianSuggest(view) {
            if (!view.editable || !view.state.selection.empty) { closeObsidianSuggest(); return; }
            var $from = view.state.selection.$from;
            if (!$from.parent.inlineContent || $from.parent.type.spec.code) { closeObsidianSuggest(); return; }
            var before = $from.parent.textBetween(0, $from.parentOffset, null, '\ufffc');
            var openAt = before.lastIndexOf('[[');
            if (openAt < 0 || before.indexOf(']]', openAt) >= 0) { closeObsidianSuggest(); return; }
            var query = before.slice(openAt + 2);
            if (query.indexOf('\n') >= 0 || query.length > 60) { closeObsidianSuggest(); return; }
            var items = _obsidianSuggestMatches(query);
            if (!items.length) { closeObsidianSuggest(); return; }
            var fromPos = $from.start() + openAt;
            var toPos = $from.pos;
            var activeIdx = _obsidianSuggestState ? Math.min(_obsidianSuggestState.activeIdx, items.length - 1) : 0;
            _obsidianSuggestState = {view: view, from: fromPos, to: toPos, items: items, activeIdx: activeIdx};

            if (!_obsidianSuggest) {
                _obsidianSuggest = document.createElement('div');
                _obsidianSuggest.className = 'pv-obsidian-suggest';
                _obsidianSuggest.setAttribute('role', 'listbox');
                document.body.appendChild(_obsidianSuggest);
            }
            _obsidianSuggest.replaceChildren();
            items.forEach(function(item, idx) {
                var row = document.createElement('button');
                row.type = 'button';
                row.className = 'pv-obsidian-suggest-item' + (idx === activeIdx ? ' is-active' : '');
                row.setAttribute('role', 'option');
                var lbl = document.createElement('span');
                lbl.className = 'pv-obsidian-suggest-label';
                lbl.textContent = item.label;
                row.appendChild(lbl);
                if (item.detail) {
                    var det = document.createElement('span');
                    det.className = 'pv-obsidian-suggest-detail';
                    det.textContent = item.detail;
                    row.appendChild(det);
                }
                row.addEventListener('mousedown', function(ev) {
                    ev.preventDefault();
                    _applyObsidianSuggestion(idx);
                });
                _obsidianSuggest.appendChild(row);
            });
            try {
                var coords = view.coordsAtPos(toPos);
                var rect = _obsidianSuggest.getBoundingClientRect();
                _obsidianSuggest.style.left = Math.min(window.innerWidth - rect.width - 12, Math.max(12, coords.left)) + 'px';
                var top = coords.bottom + 4;
                if (top + rect.height > window.innerHeight - 12) top = Math.max(12, coords.top - rect.height - 4);
                _obsidianSuggest.style.top = top + 'px';
            } catch (e) {}
        }

        function _applyObsidianSuggestion(idx) {
            var st = _obsidianSuggestState;
            if (!st || !st.items[idx]) return false;
            var view = st.view;
            var schema = view.state.schema;
            var item = st.items[idx];
            var tr = view.state.tr.replaceWith(st.from, st.to, schema.nodes.obsidian_wikilink.create({raw: item.insert}));
            view.dispatch(tr.scrollIntoView());
            closeObsidianSuggest();
            view.focus();
            return true;
        }

        // Convert typed [[...]], ![[...]], ==...==, %%...%% into real schema nodes/marks.
        function obsidianTextInput(view, from, to, text) {
            var state = view.state;
            var schema = state.schema;
            var $from = state.doc.resolve(from);
            if (!$from.parent.inlineContent || $from.parent.type.spec.code || !$from.sameParent(state.doc.resolve(to))) return false;
            if (schema.marks.code && schema.marks.code.isInSet($from.marks())) return false;
            var before = $from.parent.textBetween(0, $from.parentOffset, null, '\ufffc');
            var full = before + text;

            if (/\]$/.test(text) && schema.nodes.obsidian_embed) {
                var em = /!\[\[([^\[\]\n\ufffc]+)\]\]$/.exec(full);
                if (em) {
                    var trE = state.tr.insertText(text, from, to);
                    trE.replaceWith(from + text.length - em[0].length, from + text.length, schema.nodes.obsidian_embed.create({raw: em[1]}));
                    view.dispatch(trE.scrollIntoView());
                    closeObsidianSuggest();
                    return true;
                }
            }
            if (/\]$/.test(text) && schema.nodes.obsidian_wikilink) {
                var wl = /\[\[([^\[\]\n\ufffc]+)\]\]$/.exec(full);
                if (wl) {
                    var trW = state.tr.insertText(text, from, to);
                    trW.replaceWith(from + text.length - wl[0].length, from + text.length, schema.nodes.obsidian_wikilink.create({raw: wl[1]}));
                    view.dispatch(trW.scrollIntoView());
                    closeObsidianSuggest();
                    return true;
                }
            }
            if (text === '=' && schema.marks.highlight) {
                var hl = /(?<!=)==(?=\S)([^=\n\ufffc]+?)(?<=\S)==$/.exec(full);
                if (hl) {
                    var start = from + text.length - hl[0].length;
                    var trH = state.tr.insertText(text, from, to);
                    trH.replaceWith(start, from + text.length, schema.text(hl[1], [schema.marks.highlight.create()]));
                    trH.removeStoredMark(schema.marks.highlight);
                    view.dispatch(trH.scrollIntoView());
                    return true;
                }
            }
            if (text === '%' && schema.nodes.obsidian_comment) {
                var cm = /%%([^\n\ufffc]*?)%%$/.exec(full);
                if (cm) {
                    var trC = state.tr.insertText(text, from, to);
                    trC.replaceWith(from + text.length - cm[0].length, from + text.length, schema.nodes.obsidian_comment.create({raw: cm[0]}));
                    view.dispatch(trC.scrollIntoView());
                    return true;
                }
            }
            return false;
        }

        function buildObsidianPlugin(PM) {
            return new PM.Plugin({
                props: {
                    nodeViews: {
                        obsidian_wikilink: createObsidianWikilinkNodeView,
                        obsidian_embed: createObsidianEmbedNodeView
                    },
                    handleTextInput: function(view, from, to, text) {
                        return obsidianTextInput(view, from, to, text);
                    },
                    handleKeyDown: function(view, event) {
                        if (!_obsidianSuggestState || !_obsidianSuggest) return false;
                        if (event.key === 'ArrowDown') {
                            event.preventDefault();
                            _obsidianSuggestState.activeIdx = (_obsidianSuggestState.activeIdx + 1) % _obsidianSuggestState.items.length;
                            _updateObsidianSuggest(view);
                            return true;
                        }
                        if (event.key === 'ArrowUp') {
                            event.preventDefault();
                            _obsidianSuggestState.activeIdx = (_obsidianSuggestState.activeIdx - 1 + _obsidianSuggestState.items.length) % _obsidianSuggestState.items.length;
                            _updateObsidianSuggest(view);
                            return true;
                        }
                        if (event.key === 'Enter' || event.key === 'Tab') {
                            event.preventDefault();
                            return _applyObsidianSuggestion(_obsidianSuggestState.activeIdx);
                        }
                        if (event.key === 'Escape') {
                            event.preventDefault();
                            closeObsidianSuggest();
                            return true;
                        }
                        return false;
                    },
                    handleDOMEvents: {
                        click: function(view, event) {
                            var target = event.target;
                            if (!target || !target.closest || event.button !== 0) return false;
                            // Task checkbox toggle.
                            var cb = target.closest('.pv-task-checkbox');
                            if (cb && view.dom.contains(cb)) {
                                if (!view.editable) { event.preventDefault(); return true; }
                                var cbPos = view.posAtDOM(cb, 0);
                                var cbNode = view.state.doc.nodeAt(cbPos);
                                if (!cbNode || cbNode.type.name !== 'task_checkbox') {
                                    cbNode = view.state.doc.nodeAt(cbPos - 1);
                                    if (cbNode && cbNode.type.name === 'task_checkbox') cbPos -= 1;
                                }
                                if (cbNode && cbNode.type.name === 'task_checkbox') {
                                    var nextChecked = !cbNode.attrs.checked;
                                    view.dispatch(view.state.tr.setNodeMarkup(cbPos, null, {checked: nextChecked, marker: nextChecked ? 'x' : ' '}));
                                    event.preventDefault();
                                    return true;
                                }
                            }
                            var wlEl = target.closest('.pv-wikilink');
                            if (!wlEl || !view.dom.contains(wlEl)) return false;
                            hideObsidianPreview();
                            var pos = null;
                            var wlNode = null;
                            try {
                                var p = view.posAtDOM(wlEl, 0);
                                [p, p - 1].forEach(function(cand) {
                                    if (wlNode || cand < 0) return;
                                    var n = view.state.doc.nodeAt(cand);
                                    if (n && n.type.name === 'obsidian_wikilink') { pos = cand; wlNode = n; }
                                });
                            } catch (e) {}
                            if (!wlNode) return false;
                            if (view.editable) {
                                event.preventDefault();
                                event.stopPropagation();
                                openObsidianLinkEditPopover(view, pos, wlNode, wlEl);
                                return true;
                            }
                            var resolved = wlEl.getAttribute('data-resolved-path');
                            var parts = obsidianSplitWikilink(wlNode.attrs.raw);
                            event.preventDefault();
                            event.stopPropagation();
                            if (!resolved) {
                                openObsidianMissingPopover(wlEl, parts.target || parts.display, _obsidianCurrentSourceRel());
                                return true;
                            }
                            if (event.metaKey || event.ctrlKey) {
                                window.open(location.origin + location.pathname + location.search + obsidianHrefForPath(resolved), '_blank', 'noopener');
                                return true;
                            }
                            obsidianOpenTarget(resolved, parts.heading);
                            return true;
                        },
                        auxclick: function(view, event) {
                            if (event.button !== 1 || !event.target || !event.target.closest) return false;
                            var wlEl = event.target.closest('.pv-wikilink');
                            if (!wlEl || !view.dom.contains(wlEl)) return false;
                            var resolved = wlEl.getAttribute('data-resolved-path');
                            if (!resolved) return false;
                            event.preventDefault();
                            window.open(location.origin + location.pathname + location.search + obsidianHrefForPath(resolved), '_blank', 'noopener');
                            return true;
                        },
                        mouseover: function(view, event) {
                            var wlEl = event.target && event.target.closest ? event.target.closest('.pv-wikilink') : null;
                            if (!wlEl || !view.dom.contains(wlEl)) return false;
                            var resolved = wlEl.getAttribute('data-resolved-path');
                            var parts = obsidianSplitWikilink(wlEl.getAttribute('data-obsidian-raw') || '');
                            if (resolved) scheduleObsidianPreview(wlEl, resolved, parts.heading);
                            return false;
                        },
                        mouseout: function(view, event) {
                            var wlEl = event.target && event.target.closest ? event.target.closest('.pv-wikilink') : null;
                            if (wlEl) hideObsidianPreview();
                            return false;
                        }
                    }
                },
                view: function() {
                    return {
                        update: function(view) {
                            _updateObsidianSuggest(view);
                        },
                        destroy: function() {
                            closeObsidianSuggest();
                            hideObsidianPreview();
                        }
                    };
                }
            });
        }
