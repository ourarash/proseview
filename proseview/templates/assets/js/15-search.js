        // ── Repo-wide search palette ──────────────────────────────────────
        // Pure client-side. Repository paths come from the canonical metadata
        // index; scene contents and metadata provide the richer prose/task
        // matches. File bodies stay lazy. For a typical novel (~80k words / ~500KB)
        // substring scanning is microseconds in V8, so we just rescan on
        // every keystroke with a 50 ms debounce. No index, no library, no
        // server endpoint.

        const SEARCH_MIN_LEN = 2;
        const SEARCH_RESULT_CAP = 30;
        const SEARCH_PROSE_PER_SCENE = 2;
        const SEARCH_DEBOUNCE_MS = 50;
        const SEARCH_GROUP_ORDER = [
            ['FOLDERS', 'Repository Folders'],
            ['FILES',  'Files'],
            ['SCENES', 'Scenes'],
            ['TODOS',  'TODOs'],
            ['NOTES',  'Notes'],
            ['PROSE',  'In prose'],
        ];
        const SEARCH_SCOPES = {
            all: {label: 'All', categories: SEARCH_GROUP_ORDER.map(function(g) { return g[0]; })},
            scenes: {label: 'Scenes', categories: ['SCENES']},
            prose: {label: 'Prose', categories: ['PROSE']},
            notes: {label: 'Notes & TODOs', categories: ['TODOS', 'NOTES']},
            files: {label: 'Files', categories: ['FOLDERS', 'FILES']}
        };
        const SEARCH_SCENE_FIELDS = [
            ['title',     function(fm) { return fm.title; }],
            ['chapter',   function(fm) { return fm.chapter; }],
            ['status',    function(fm) { return fm.status; }],
            ['where',     function(fm) { return fm.where || fm.location; }],
            ['pov',       function(fm) { return fm.pov; }],
            ['when',      function(fm) { return fm.when; }],
            ['goal',      function(fm) { return fm.goal; }],
            ['conflict',  function(fm) { return fm.conflict; }],
            ['outcome',   function(fm) { return fm.outcome; }],
        ];

        var _searchResults = [];
        var _searchCursor = -1;
        var _searchDebounceTimer = null;
        var _searchTotalHits = 0;
        var _searchReturnFocus = null;
        var _searchScope = 'all';
        var _searchPendingNavigation = null;
        var _searchJumpPlugin = null;
        var _searchJumpTimer = null;
        const _searchParaOffsets = new Map();

        function _searchEscHtml(s) {
            return String(s)
                .replace(/&/g, '&amp;').replace(/</g, '&lt;')
                .replace(/>/g, '&gt;').replace(/"/g, '&quot;');
        }

        function _searchHighlight(haystack, needle) {
            // Wrap each case-insensitive needle occurrence in
            // <span class="search-hit">. Escapes HTML around the matches.
            if (!haystack) return '';
            const lowered = haystack.toLowerCase();
            const n = needle.toLowerCase();
            if (!n) return _searchEscHtml(haystack);
            let out = '';
            let cursor = 0;
            let idx;
            while ((idx = lowered.indexOf(n, cursor)) !== -1) {
                out += _searchEscHtml(haystack.substring(cursor, idx));
                out += '<span class="search-hit">' +
                    _searchEscHtml(haystack.substring(idx, idx + needle.length)) +
                    '</span>';
                cursor = idx + needle.length;
            }
            out += _searchEscHtml(haystack.substring(cursor));
            return out;
        }

        function _paraOffsetsFor(path) {
            // Map char-position-in-prose -> paragraph_blocks() index, so
            // a prose hit can navigate to the matching paragraph via the
            // existing _scrollToPara() jump-and-flash mechanism. Mirrors
            // paragraph_blocks() in scenes.py: split on blank lines, drop
            // heading blocks. Cached per scene because we rebuild only on
            // demand.
            const c = contents[path] || '';
            const cached = _searchParaOffsets.get(path);
            if (cached && cached.text === c) return cached.offsets;
            const paras = c.split(/\n\s*\n/);
            const offsets = [];
            let cursor = 0;
            let nonHeadingIdx = 0;
            for (const para of paras) {
                if (!para) continue;
                const start = c.indexOf(para, cursor);
                if (start < 0) continue;
                const end = start + para.length;
                const isHeading = /^\s*#/.test(para);
                offsets.push({
                    start: start,
                    end: end,
                    paraIdx: isHeading ? -1 : nonHeadingIdx,
                });
                if (!isHeading) nonHeadingIdx++;
                cursor = end;
            }
            _searchParaOffsets.set(path, {text: c, offsets: offsets});
            return offsets;
        }

        function _paraAt(path, pos) {
            const offsets = _paraOffsetsFor(path);
            for (let i = 0; i < offsets.length; i++) {
                const o = offsets[i];
                if (pos >= o.start && pos < o.end) return o.paraIdx;
            }
            return -1;
        }

        function _proseSnippet(text, pos, needleLen) {
            const start = Math.max(0, pos - 32);
            const end = Math.min(text.length, pos + needleLen + 32);
            let s = text.substring(start, end).replace(/\s+/g, ' ').trim();
            if (start > 0) s = '… ' + s;
            if (end < text.length) s = s + ' …';
            return s;
        }

        function _sidebarFolderSet() {
            const set = new Set();
            if (typeof sidebarTree !== 'undefined' && Array.isArray(sidebarTree)) {
                for (let i = 0; i < sidebarTree.length; i++) {
                    const n = sidebarTree[i];
                    if (n && !n.is_file && n.name) set.add(n.name);
                }
            }
            return set;
        }

        function _runSearch(query, scope) {
            // Returns a flat array of result objects, capped at
            // SEARCH_RESULT_CAP. Each result has at least:
            //   { category, path, isScene, primary, secondary }
            // Prose / todo / note results also carry `para` for the
            // scroll-into-view jump.
            const out = [];
            const categories = (SEARCH_SCOPES[scope || _searchScope] || SEARCH_SCOPES.all).categories;
            _searchTotalHits = 0;
            const q = query.toLowerCase();
            if (!q || q.length < SEARCH_MIN_LEN) return out;

            const seenFiles = new Set();
            const seenScenes = new Set();
            const sidebarFolders = _sidebarFolderSet();

            // 0. FOLDERS — repository folders matching the query.
            const seenDirs = new Set();
            function _scanDirs(nodes) {
                if (!nodes) return;
                for (let i = 0; i < nodes.length; i++) {
                    const n = nodes[i];
                    if (!n || n.is_file || !n.path) continue;
                    const dp = n.path;
                    if (seenDirs.has(dp)) continue;
                    const nameHit = n.name && n.name.toLowerCase().indexOf(q) !== -1;
                    const pathHit = dp.toLowerCase().indexOf(q) !== -1;
                    if (nameHit || pathHit) {
                        seenDirs.add(dp);
                        _searchTotalHits++;
                        if (out.length < SEARCH_RESULT_CAP) {
                            const topSeg = dp.split('/')[0];
                            const inFiles = (typeof sidebarWholeFolder !== 'undefined' && sidebarWholeFolder)
                                || sidebarFolders.has(topSeg);
                            const secLabel = inFiles
                                ? 'Folder in Files list'
                                : 'Folder on disk · Click "+ Add to Files" to show in your Files tree';
                            out.push({
                                category: 'FOLDERS',
                                path: dp,
                                folderName: topSeg,
                                isDir: true,
                                inFiles: inFiles,
                                canAdd: !inFiles,
                                primary: dp + '/',
                                secondary: secLabel,
                                primaryHi: _searchHighlight(dp + '/', query),
                                badge: inFiles ? '' : 'Not shown in Files',
                            });
                        }
                    }
                    if (n.children) _scanDirs(n.children);
                }
            }
            if (categories.includes('FOLDERS') && typeof repositoryTree !== 'undefined' && Array.isArray(repositoryTree)) {
                _scanDirs(repositoryTree);
            }

            // 1. FILES — every safe repository path, independent of the
            // configured sidebar/preview folders.
            const repoNodes = (typeof repositoryFileByPath === 'object' && repositoryFileByPath) || {};
            const repoKeys = Object.keys(repoNodes);
            for (let i = 0; i < repoKeys.length; i++) {
                if (!categories.includes('FILES')) break;
                const fp = repoKeys[i];
                if (seenFiles.has(fp)) continue;
                const node = repoNodes[fp];
                const nameHit = node && node.name && node.name.toLowerCase().indexOf(q) !== -1;
                const pathHit = fp.toLowerCase().indexOf(q) !== -1;
                if (!nameHit && !pathHit) continue;
                seenFiles.add(fp);
                _searchTotalHits++;
                if (out.length < SEARCH_RESULT_CAP) {
                    const topSeg = fp.split('/')[0];
                    const inFiles = (typeof sidebarWholeFolder !== 'undefined' && sidebarWholeFolder)
                        || sidebarFolders.has(topSeg)
                        || fp === '.proseview.yaml'
                        || (node && !!node.is_scene);
                    const secLabel = inFiles ? 'file' : 'Repository file';
                    out.push({
                        category: 'FILES',
                        path: node.is_scene ? node.scene_path : fp,
                        repoPath: fp,
                        isScene: !!node.is_scene,
                        inFiles: inFiles,
                        primary: fp,
                        secondary: secLabel,
                        primaryHi: _searchHighlight(fp, query),
                        badge: inFiles ? '' : 'Repository file',
                    });
                }
            }

            // 2. SCENES — frontmatter / metadata / characters / arc.
            for (let i = 0; i < paths.length; i++) {
                if (!categories.includes('SCENES')) break;
                const p = paths[i];
                if (seenScenes.has(p)) continue;
                const m = meta[p];
                if (!m) continue;
                const fm = m.fm || {};
                let matchedField = null;
                let matchedValue = null;

                for (let j = 0; j < SEARCH_SCENE_FIELDS.length; j++) {
                    const fname = SEARCH_SCENE_FIELDS[j][0];
                    const val = SEARCH_SCENE_FIELDS[j][1](fm);
                    if (val && String(val).toLowerCase().indexOf(q) !== -1) {
                        matchedField = fname;
                        matchedValue = String(val);
                        break;
                    }
                }
                if (!matchedField) {
                    const chars = Array.isArray(fm.characters) ? fm.characters : [];
                    for (let k = 0; k < chars.length; k++) {
                        const c = String(chars[k]);
                        if (c.toLowerCase().indexOf(q) !== -1) {
                            matchedField = 'character';
                            matchedValue = c;
                            break;
                        }
                    }
                }
                if (!matchedField) continue;
                seenScenes.add(p);
                _searchTotalHits++;
                if (out.length < SEARCH_RESULT_CAP) {
                    out.push({
                        category: 'SCENES', path: p, isScene: true,
                        primary: p,
                        secondary: matchedField + ': ' + matchedValue,
                        primaryHi: _searchEscHtml(p),
                        secondaryHi: _searchEscHtml(matchedField) + ': '
                            + _searchHighlight(matchedValue, query),
                    });
                }
            }

            // 3. TODOS
            for (let i = 0; i < paths.length; i++) {
                if (!categories.includes('TODOS')) break;
                const p = paths[i];
                const m = meta[p];
                if (!m || !Array.isArray(m.todos)) continue;
                for (let j = 0; j < m.todos.length; j++) {
                    const t = m.todos[j];
                    if (!t || !t.text) continue;
                    if (t.text.toLowerCase().indexOf(q) === -1) continue;
                    _searchTotalHits++;
                    if (out.length >= SEARCH_RESULT_CAP) continue;
                    out.push({
                        category: 'TODOS', path: p, isScene: true,
                        para: typeof t.paragraph_index === 'number' ? t.paragraph_index : -1,
                        todoText: t.text,
                        primary: t.text,
                        secondary: (t.line ? 'L' + t.line + ' · ' : '') + p,
                        primaryHi: _searchHighlight(t.text, query),
                        secondaryHi: _searchEscHtml(
                            (t.line ? 'L' + t.line + ' · ' : '') + p
                        ),
                    });
                }
            }

            // 4. NOTES
            for (let i = 0; i < paths.length; i++) {
                if (!categories.includes('NOTES')) break;
                const p = paths[i];
                const m = meta[p];
                if (!m || !Array.isArray(m.notes)) continue;
                for (let j = 0; j < m.notes.length; j++) {
                    const n = m.notes[j];
                    if (!n || !n.text) continue;
                    const matchesText = n.text.toLowerCase().indexOf(q) !== -1;
                    const matchesTag = n.tag && n.tag.toLowerCase().indexOf(q) !== -1;
                    if (!matchesText && !matchesTag) continue;
                    _searchTotalHits++;
                    if (out.length >= SEARCH_RESULT_CAP) continue;
                    const tagLabel = n.tag ? '[' + n.tag + '] ' : '';
                    out.push({
                        category: 'NOTES', path: p, isScene: true,
                        para: typeof n.paragraph_index === 'number' ? n.paragraph_index : -1,
                        noteText: n.text,
                        noteTag: n.tag || 'note',
                        primary: tagLabel + n.text,
                        secondary: (n.line ? 'L' + n.line + ' · ' : '') + p,
                        primaryHi: _searchHighlight(tagLabel + n.text, query),
                        secondaryHi: _searchEscHtml(
                            (n.line ? 'L' + n.line + ' · ' : '') + p
                        ),
                    });
                }
            }

            // 5. PROSE
            for (let i = 0; i < paths.length; i++) {
                if (!categories.includes('PROSE')) break;
                const p = paths[i];
                // Search the actual editor document while writing. Its node
                // positions let a result jump without remounting the editor
                // or relying on paragraph numbers from the saved version.
                if (document.documentElement.dataset.view === 'scene' && paths[curIdx] === p
                    && typeof _pmEditMode !== 'undefined' && _pmEditMode && _pmView) {
                    let liveHits = 0;
                    _pmView.state.doc.forEach(function(node, offset) {
                        if (node.type.name === 'heading' || node.type.name === 'annotation') return;
                        const text = node.textContent;
                        const lowered = text.toLowerCase();
                        let pos = 0;
                        while (liveHits < SEARCH_PROSE_PER_SCENE) {
                            const idx = lowered.indexOf(q, pos);
                            if (idx === -1) break;
                            _searchTotalHits++;
                            if (out.length < SEARCH_RESULT_CAP) {
                                const snippet = _proseSnippet(text, idx, query.length);
                                out.push({category: 'PROSE', path: p, isScene: true, livePos: offset,
                                    primary: snippet, secondary: p + ' · Current draft',
                                    primaryHi: _searchHighlight(snippet, query),
                                    secondaryHi: _searchEscHtml(p + ' · Current draft')});
                            }
                            liveHits++;
                            pos = idx + query.length;
                        }
                    });
                    continue;
                }
                const text = contents[p];
                if (!text) continue;
                const lowered = text.toLowerCase();
                let pos = 0;
                let perScene = 0;
                while (perScene < SEARCH_PROSE_PER_SCENE) {
                    const idx = lowered.indexOf(q, pos);
                    if (idx === -1) break;
                    _searchTotalHits++;
                    if (out.length < SEARCH_RESULT_CAP) {
                        const para = _paraAt(p, idx);
                        const snippet = _proseSnippet(text, idx, query.length);
                        out.push({
                            category: 'PROSE', path: p, isScene: true,
                            para: para,
                            primary: snippet,
                            secondary: p + (para >= 0 ? ' · ¶' + (para + 1) : ''),
                            primaryHi: _searchHighlight(snippet, query),
                            secondaryHi: _searchEscHtml(
                                p + (para >= 0 ? ' · ¶' + (para + 1) : '')
                            ),
                        });
                    }
                    perScene++;
                    pos = idx + query.length;
                }
            }

            return out;
        }

        function _renderResults(results, query) {
            const panel = document.getElementById('searchResults');
            const input = document.getElementById('searchBox');
            const status = document.getElementById('searchStatus');
            const dropdown = document.getElementById('searchDropdown');
            if (dropdown) dropdown.hidden = false;
            if (!panel) return;
            if (!query || query.length < SEARCH_MIN_LEN) {
                panel.hidden = true;
                panel.innerHTML = '';
                if (input) { input.setAttribute('aria-expanded', 'false'); input.removeAttribute('aria-activedescendant'); }
                if (status) status.textContent = 'Type at least two characters to search';
                return;
            }
            if (!results.length) {
                panel.hidden = false;
                panel.innerHTML = '<div class="search-empty">'
                    + '<div class="search-empty-title">No matches for “' + _searchEscHtml(query) + '”.</div>'
                    + '<div class="search-empty-hint">' + (_searchScope === 'all'
                        ? 'Search scans manuscript scenes and repository file names. Choose a scope to narrow the results. To show an unlisted folder in Files, edit <code>repo_tab.folders</code> in <a href="#" class="search-empty-link" onclick="_openConfigFileFromSearch(event)">.proseview.yaml</a>.'
                        : 'No matches in ' + _searchEscHtml(SEARCH_SCOPES[_searchScope].label) + '. Try another scope or a different phrase.') + '</div>'
                    + '</div>';
                if (input) { input.setAttribute('aria-expanded', 'true'); input.removeAttribute('aria-activedescendant'); }
                if (status) status.textContent = 'No search results';
                return;
            }

            const grouped = {};
            for (let i = 0; i < SEARCH_GROUP_ORDER.length; i++) {
                grouped[SEARCH_GROUP_ORDER[i][0]] = [];
            }
            for (let i = 0; i < results.length; i++) {
                grouped[results[i].category].push({ row: results[i], idx: i });
            }

            let html = '';
            for (let g = 0; g < SEARCH_GROUP_ORDER.length; g++) {
                const cat = SEARCH_GROUP_ORDER[g][0];
                const label = SEARCH_GROUP_ORDER[g][1];
                const rows = grouped[cat];
                if (!rows.length) continue;
                html += '<div class="search-group-label">' + label + '</div>';
                for (let i = 0; i < rows.length; i++) {
                    const item = rows[i];
                    const r = item.row;
                    const activeCls = item.idx === _searchCursor ? ' search-row-active' : '';
                    let actionHtml = '';
                    if (r.canAdd && r.folderName) {
                        actionHtml = '<button type="button" class="search-action-btn" onclick="_addFolderToFiles(\''
                            + _searchEscHtml(r.folderName) + '\', event)" title="Add ' + _searchEscHtml(r.folderName)
                            + ' to Files in .proseview.yaml">+ Add to Files</button>';
                    } else if (r.badge) {
                        actionHtml = '<span class="search-badge">' + _searchEscHtml(r.badge) + '</span>';
                    }
                    html += '<div class="search-row' + activeCls
                        + '" id="searchResult' + item.idx + '" role="option" aria-selected="'
                        + (item.idx === _searchCursor ? 'true' : 'false') + '" data-idx="' + item.idx + '">'
                        + '<div class="search-row-primary"><span class="search-row-title">' + r.primaryHi + '</span>' + actionHtml + '</div>'
                        + '<div class="search-row-secondary">'
                        + (r.secondaryHi || _searchEscHtml(r.secondary || '')) + '</div>'
                        + '</div>';
                }
            }

            const hidden = _searchTotalHits - results.length;
            if (hidden > 0) {
                html += '<div class="search-more">+' + hidden + ' more hits hidden</div>';
            }
            if (typeof bookReplaceAvailable === 'function' && bookReplaceAvailable()) {
                html += '<button type="button" class="search-replace-link" data-replace-query="'
                    + _searchEscHtml(query) + '">Replace “' + _searchEscHtml(query) + '” across the book…</button>';
            }

            panel.innerHTML = html;
            panel.hidden = false;
            if (input) input.setAttribute('aria-expanded', 'true');
            if (status) status.textContent = results.length + (results.length === 1 ? ' search result' : ' search results')
                + ' in ' + SEARCH_SCOPES[_searchScope].label;
            _ensureSearchCursorVisible();
            _syncSearchActiveDescendant();
            positionSearchPalette();
        }

        function _syncSearchActiveDescendant() {
            const input = document.getElementById('searchBox');
            const rows = document.querySelectorAll('#searchResults .search-row');
            for (let i = 0; i < rows.length; i++) {
                const idx = parseInt(rows[i].dataset.idx, 10);
                rows[i].setAttribute('aria-selected', String(idx === _searchCursor));
            }
            if (!input) return;
            if (_searchCursor >= 0 && document.getElementById('searchResult' + _searchCursor)) {
                input.setAttribute('aria-activedescendant', 'searchResult' + _searchCursor);
            } else input.removeAttribute('aria-activedescendant');
        }

        function _ensureSearchCursorVisible() {
            const panel = document.getElementById('searchResults');
            if (!panel || _searchCursor < 0) return;
            const row = panel.querySelector('.search-row[data-idx="' + _searchCursor + '"]');
            if (row && row.scrollIntoView) {
                row.scrollIntoView({ block: 'nearest' });
            }
        }

        function _moveSearchCursor(delta) {
            if (!_searchResults.length) return;
            _searchCursor = Math.max(0, Math.min(_searchResults.length - 1, _searchCursor + delta));
            const panel = document.getElementById('searchResults');
            if (!panel) return;
            const rows = panel.querySelectorAll('.search-row');
            for (let i = 0; i < rows.length; i++) {
                const idx = parseInt(rows[i].dataset.idx, 10);
                rows[i].classList.toggle('search-row-active', idx === _searchCursor);
            }
            _syncSearchActiveDescendant();
            _ensureSearchCursorVisible();
        }

        // Walks the live Tasks panel and finds the row whose entry's
        // data attributes match the search hit's task. Returns the
        // matched .task-row (or .todo-entry / .note-entry as a fallback)
        // or null if nothing matches. Used to scroll to and flash the
        // matching task row after navigating to a scene from search.
        function _findTaskRowInScene(kind, text, tag) {
            const selector = kind === 'todo' ? '.todo-entry[data-todo-text]'
                                             : '.note-entry[data-note-text]';
            const entries = document.querySelectorAll(selector);
            for (let i = 0; i < entries.length; i++) {
                const e = entries[i];
                let matches;
                if (kind === 'todo') {
                    matches = e.dataset.todoText === text;
                } else {
                    matches = e.dataset.noteText === text
                        && (!tag || e.dataset.noteTag === tag);
                }
                if (matches) return e.closest('.task-row') || e;
            }
            return null;
        }

        function _flashAndScrollTo(el) {
            if (!el || typeof el.scrollIntoView !== 'function') return false;
            el.scrollIntoView({ behavior: 'smooth', block: 'center' });
            if (el._paraFlashTimer) clearTimeout(el._paraFlashTimer);
            el.classList.remove('para-flash');
            void el.offsetWidth;
            el.classList.add('para-flash');
            el._paraFlashTimer = setTimeout(function() {
                el.classList.remove('para-flash');
                el._paraFlashTimer = null;
            }, 1600);
            return true;
        }

        function _jumpToTaskRow(kind, text, tag, attempt) {
            attempt = attempt || 0;
            const row = _findTaskRowInScene(kind, text, tag);
            if (row) { _flashAndScrollTo(row); return; }
            if (attempt < 4) {
                setTimeout(function() {
                    _jumpToTaskRow(kind, text, tag, attempt + 1);
                }, 80);
            }
        }

        function _searchDocumentKey() {
            const view = document.documentElement.dataset.view;
            if (view === 'scene') return 'scene:' + paths[curIdx];
            const route = typeof parseHashRoute === 'function' ? parseHashRoute() : null;
            return route ? route.kind + ':' + route.arg : '';
        }

        function _searchDirtyEditor() {
            if (typeof sceneParagraphSourceHasDraft === 'function' && sceneParagraphSourceHasDraft()) return 'paragraph';
            const view = document.documentElement.dataset.view;
            if (view === 'scene' && _pmEditMode && (_pmDirty || _pmSaveInFlight)) return 'scene';
            if (view === 'file' && typeof fileEdit !== 'undefined' && (fileEdit.dirty || fileEdit.saving)) return 'file';
            return null;
        }

        function _searchSameDocument(r) {
            if (r.category === 'FOLDERS') return false;
            const scene = r.isScene && paths.indexOf(r.path) !== -1;
            return _searchDocumentKey() === (scene ? 'scene:' + r.path : 'file:' + (r.repoPath || r.path));
        }

        function _clearSearchNavigation() {
            _searchPendingNavigation = null;
            const warning = document.getElementById('searchNavigationWarning');
            if (warning) warning.hidden = true;
        }

        function _showSearchNavigation(r) {
            const warning = document.getElementById('searchNavigationWarning');
            if (!warning) return;
            _searchPendingNavigation = {result: r, source: _searchDocumentKey(), saving: false};
            warning.innerHTML = '<p></p><div class="search-navigation-actions">'
                + '<button type="button" class="search-save-open">Save and open</button>'
                + '<button type="button" class="search-keep-editing">Keep editing</button></div>';
            warning.querySelector('p').textContent = 'Save your changes before opening “'
                + (r.category === 'FOLDERS' ? '.proseview.yaml' : (r.repoPath || r.path)) + '”.';
            warning.querySelector('.search-save-open').onclick = _saveSearchNavigation;
            warning.querySelector('.search-keep-editing').onclick = function() { _closeSearch(); };
            warning.hidden = false;
            positionSearchPalette();
        }

        function _saveSearchNavigation() {
            const pending = _searchPendingNavigation;
            if (!pending || pending.saving || pending.source !== _searchDocumentKey()) return;
            const editor = _searchDirtyEditor();
            if (!editor) { _activateSearchResult(-1, pending.result); return; }
            pending.saving = true;
            const warning = document.getElementById('searchNavigationWarning');
            warning.querySelector('p').textContent = 'Saving your changes…';
            warning.querySelectorAll('button').forEach(function(b) { b.disabled = true; });
            function openAfterSave() {
                if (_searchPendingNavigation !== pending || pending.source !== _searchDocumentKey() || _searchDirtyEditor()) return;
                _activateSearchResult(-1, pending.result);
            }
            const save = editor === 'paragraph' ? saveParagraphSourceEdit(openAfterSave)
                : editor === 'file' ? saveFileEdit(false, openAfterSave) : saveSceneEdit(openAfterSave);
            Promise.resolve(save).catch(function() {}).then(function() {
                if (_searchPendingNavigation !== pending) return;
                pending.saving = false;
                warning.querySelector('p').textContent = 'Your draft is still open. The save did not finish, or you have newer edits. Keep editing to review them, or try saving again.';
                warning.querySelectorAll('button').forEach(function(b) { b.disabled = false; });
                positionSearchPalette();
            });
        }

        function _jumpToLiveSearchParagraph(pos) {
            const PM = window._PM, view = _pmView;
            const node = view && view.state.doc.nodeAt(pos);
            if (!PM || !node) return;
            // ProseMirror owns the editable DOM: a decoration keeps the
            // flash visible without reparsing a manually changed class.
            if (!_searchJumpPlugin) _searchJumpPlugin = new PM.Plugin({
                state: {
                    init: function() { return PM.DecorationSet.empty; },
                    apply: function(tr, marks) {
                        const next = tr.getMeta(_searchJumpPlugin);
                        return next !== undefined ? next : marks.map(tr.mapping, tr.doc);
                    }
                },
                props: {decorations: function(state) { return _searchJumpPlugin.getState(state); }}
            });
            if (!view.state.plugins.includes(_searchJumpPlugin)) {
                view.updateState(view.state.reconfigure({plugins: view.state.plugins.concat(_searchJumpPlugin)}));
            }
            const marks = PM.DecorationSet.create(view.state.doc, [
                PM.Decoration.node(pos, pos + node.nodeSize, {class: 'para-flash'})
            ]);
            view.dispatch(view.state.tr.setMeta(_searchJumpPlugin, marks));
            const target = view.nodeDOM(pos);
            if (target && target.scrollIntoView) target.scrollIntoView({behavior: 'smooth', block: 'center'});
            clearTimeout(_searchJumpTimer);
            _searchJumpTimer = setTimeout(function() {
                if (_pmView === view && !view.isDestroyed) view.dispatch(view.state.tr.setMeta(_searchJumpPlugin, PM.DecorationSet.empty));
            }, 1600);
        }

        function _activateSearchResult(idx, result) {
            const r = result || _searchResults[idx];
            if (!r) return;
            const sameDocument = _searchSameDocument(r);
            // Revealing a folder in the tree does not leave the document.
            const revealFolder = r.category === 'FOLDERS' && r.inFiles;
            if (_searchDirtyEditor() && !sameDocument && !revealFolder) {
                _showSearchNavigation(r);
                return;
            }
            _closeSearch({ restoreFocus: sameDocument });

            if (r.category === 'FOLDERS') {
                if (r.inFiles) {
                    if (typeof setSidebarOpen === 'function') setSidebarOpen(true);
                    if (typeof highlightSidebarItem === 'function') highlightSidebarItem(r.path);
                } else {
                    if (typeof previewRepoFile === 'function') {
                        previewRepoFile('.proseview.yaml', { focus: true });
                    }
                }
                return;
            }

            // Anything the scene index does not know (a manuscript note
            // nested below a chapter dir, say) opens in the file preview:
            // openSceneModal() has no entry to render for it.
            const inSceneIndex = r.isScene && paths.indexOf(r.path) !== -1;
            if (r.category === 'FILES' && !inSceneIndex) {
                if (!sameDocument && typeof previewRepoFile === 'function') {
                    previewRepoFile(r.repoPath || r.path, { focus: true });
                }
                return;
            }
            if (!sameDocument && typeof openSceneModal === 'function') {
                openSceneModal(r.path);
                var title = document.getElementById('modalTitle');
                if (title) title.focus({ preventScroll: true });
            } else if (_pmEditMode && _pmView) {
                _pmView.focus();
            }

            if (sameDocument && typeof r.livePos === 'number' && _pmView) {
                _jumpToLiveSearchParagraph(r.livePos);
                return;
            }

            // TODO / Note hits: jump to the matching row in the Tasks
            // panel at the top of the scene viewer. That row has the
            // Edit / Delete buttons inline, and its ↓ arrow already
            // jumps to the prose paragraph if the user wants that next.
            if (r.category === 'TODOS' && r.todoText) {
                setTimeout(function() {
                    _jumpToTaskRow('todo', r.todoText, null);
                }, 80);
                return;
            }
            if (r.category === 'NOTES' && r.noteText) {
                setTimeout(function() {
                    _jumpToTaskRow('note', r.noteText, r.noteTag);
                }, 80);
                return;
            }

            // Prose hits: scroll to the matching paragraph in the
            // editor surface, the same path the Tasks-panel ↓ arrow
            // uses (retries while ProseMirror finishes mounting).
            if (typeof r.para === 'number' && r.para >= 0
                && typeof _scrollToPara === 'function') {
                setTimeout(function() { _scrollToPara(r.para); }, 120);
            }
        }

        function _closeSearch(options) {
            options = options || {};
            _clearSearchNavigation();
            const dropdown = document.getElementById('searchDropdown');
            if (dropdown) dropdown.hidden = true;
            const palette = document.getElementById('searchPalette');
            const panel = document.getElementById('searchResults');
            const inp = document.getElementById('searchBox');
            if (palette && palette.open) palette.close();
            if (panel) panel.hidden = true;
            if (inp) {
                inp.setAttribute('aria-expanded', 'false');
                inp.removeAttribute('aria-activedescendant');
                if (options.clear) {
                    inp.value = '';
                    panel.innerHTML = '';
                    _searchResults = [];
                    _searchCursor = -1;
                }
                inp.blur();
            }
            _restoreSearchToDashboard();
            if (options.restoreFocus !== false && _searchReturnFocus && _searchReturnFocus.isConnected) {
                _searchReturnFocus.focus({ preventScroll: true });
            }
            _searchReturnFocus = null;
        }

        function _openConfigFileFromSearch(e) {
            if (e && e.preventDefault) e.preventDefault();
            if (e && e.stopPropagation) e.stopPropagation();
            _activateSearchResult(-1, {category: 'FILES', path: '.proseview.yaml', isScene: false});
        }
        window._openConfigFileFromSearch = _openConfigFileFromSearch;

        function _addFolderToFiles(folder, event) {
            if (event) {
                if (event.stopPropagation) event.stopPropagation();
                if (event.preventDefault) event.preventDefault();
            }
            const btn = event && event.target ? event.target : null;
            if (btn) {
                btn.disabled = true;
                btn.textContent = 'Adding…';
            }
            fetch('/api/files/add-folder', {
                method: 'POST',
                headers: (typeof pvHeaders === 'function') ? pvHeaders() : { 'Content-Type': 'application/json' },
                body: JSON.stringify({ folder: folder })
            })
            .then(function(res) { return res.json(); })
            .then(function(data) {
                if (data && data.ok) {
                    if (btn) {
                        btn.className = 'search-action-btn added';
                        btn.textContent = '✓ Added to Files';
                    }
                    if (typeof sidebarShowToast === 'function') {
                        sidebarShowToast('Added "' + folder + '" to Files.');
                    }
                } else {
                    if (btn) {
                        btn.disabled = false;
                        btn.textContent = '+ Add to Files';
                    }
                    var err = (data && data.error) || 'unknown error';
                    sidebarShowToast('Could not add folder: ' + err, true);
                }
            })
            .catch(function(err) {
                if (btn) {
                    btn.disabled = false;
                    btn.textContent = '+ Add to Files';
                }
                sidebarShowToast('Could not add folder: ' + (err.message || err), true);
            });
        }
        window._addFolderToFiles = _addFolderToFiles;

        function _restoreSearchToDashboard() {
            const mount = document.getElementById('dashboardSearchMount');
            const menu = document.getElementById('searchMenu');
            const results = document.getElementById('searchResults');
            if (mount && menu && menu.parentElement !== mount) mount.appendChild(menu);
            if (menu) {
                menu.style.removeProperty('width');
                menu.style.removeProperty('max-height');
            }
            if (results) results.style.removeProperty('max-height');
        }

        function _refreshSearch(query) {
            _searchResults = _runSearch(query);
            _searchCursor = _searchResults.length ? 0 : -1;
            _renderResults(_searchResults, query);
        }

        function _setSearchScope(scope) {
            if (!SEARCH_SCOPES[scope]) return;
            _searchScope = scope;
            _clearSearchNavigation();
            if (_searchDebounceTimer) clearTimeout(_searchDebounceTimer);
            _searchDebounceTimer = null;
            document.querySelectorAll('[data-search-scope]').forEach(function(button) {
                button.setAttribute('aria-pressed', String(button.dataset.searchScope === scope));
            });
            const box = document.getElementById('searchBox');
            if (!box) return;
            box.placeholder = scope === 'all' ? 'Search…' : 'Search ' + SEARCH_SCOPES[scope].label.toLowerCase() + '…';
            _refreshSearch(box.value);
            box.focus();
        }

        function _handleSearchInput(e) {
            const q = e.target.value;
            _clearSearchNavigation();
            if (_searchDebounceTimer) clearTimeout(_searchDebounceTimer);
            _searchDebounceTimer = setTimeout(function() {
                _searchDebounceTimer = null;
                _refreshSearch(q);
            }, SEARCH_DEBOUNCE_MS);
        }

        function _flushPendingSearch() {
            // Enter can land inside the debounce window, while _searchResults
            // still belongs to the previous keystroke — a fast typist would
            // open a document that is not the one on screen. Recompute
            // synchronously so activation always matches the visible query.
            if (!_searchDebounceTimer) return;
            clearTimeout(_searchDebounceTimer);
            _searchDebounceTimer = null;
            const box = document.getElementById('searchBox');
            const q = box ? box.value : '';
            _refreshSearch(q);
        }

        function _handleSearchKeydown(e) {
            if (e.key === 'Escape') {
                _closeSearch();
                e.preventDefault();
                e.stopPropagation();
                return;
            }
            if (e.key === 'ArrowDown') {
                _moveSearchCursor(1);
                e.preventDefault();
                return;
            }
            if (e.key === 'ArrowUp') {
                _moveSearchCursor(-1);
                e.preventDefault();
                return;
            }
            if (e.key === 'Enter') {
                _flushPendingSearch();
                if (_searchCursor >= 0) _activateSearchResult(_searchCursor);
                e.preventDefault();
                return;
            }
        }

        function positionSearchPalette() {
            const palette = document.getElementById('searchPalette');
            const menu = document.getElementById('searchMenu');
            const results = document.getElementById('searchResults');
            if (!palette || !palette.open || !menu) return;
            const zoom = parseFloat(getComputedStyle(document.body).zoom) || 1;
            const logicalWidth = window.innerWidth / zoom;
            const logicalHeight = window.innerHeight / zoom;
            palette.style.width = logicalWidth + 'px';
            palette.style.height = logicalHeight + 'px';
            menu.style.width = Math.max(240, Math.min(620, logicalWidth - 32)) + 'px';
            const top = menu.getBoundingClientRect().top / zoom;
            menu.style.maxHeight = Math.max(0, logicalHeight - top - 16) + 'px';
            if (results && !results.hidden) {
                results.style.maxHeight = Math.max(0, Math.min(480,
                    logicalHeight - results.getBoundingClientRect().top / zoom - 32)) + 'px';
            }
        }

        function focusSearch() {
            const palette = document.getElementById('searchPalette');
            const menu = document.getElementById('searchMenu');
            const inp = document.getElementById('searchBox');
            if (!palette || !menu || !inp) return;
            if (!palette.open) {
                _searchReturnFocus = document.activeElement;
                palette.appendChild(menu);
                palette.showModal();
            }
            _clearSearchNavigation();
            positionSearchPalette();
            inp.focus();
            inp.select();
            _refreshSearch(inp.value);
        }

        // Wiring. The bundle is concatenated and inlined at the bottom of
        // <body>, so the #searchBox element already exists when this code
        // runs.
        (function _wireSearch() {
            const inp = document.getElementById('searchBox');
            const panel = document.getElementById('searchResults');
            if (!inp || !panel) return;

            inp.addEventListener('input', _handleSearchInput);
            inp.addEventListener('keydown', _handleSearchKeydown);
            inp.addEventListener('focus', function() {
                _refreshSearch(inp.value);
            });
            document.getElementById('searchScopes').addEventListener('click', function(e) {
                const button = e.target.closest('[data-search-scope]');
                if (button) _setSearchScope(button.dataset.searchScope);
            });
            document.getElementById('searchMenu').addEventListener('keydown', function(e) {
                if (e.key !== 'Escape') return;
                _closeSearch();
                e.preventDefault();
                e.stopPropagation();
            });

            // Click on a result row activates it.
            panel.addEventListener('click', function(e) {
                const replaceLink = e.target.closest('.search-replace-link');
                if (replaceLink) {
                    if (typeof openBookReplace === 'function') openBookReplace(replaceLink.dataset.replaceQuery || '');
                    return;
                }
                const row = e.target.closest('.search-row');
                if (!row) return;
                const idx = parseInt(row.dataset.idx, 10);
                if (!Number.isFinite(idx)) return;
                e.stopPropagation();
                _activateSearchResult(idx);
            });

            document.getElementById('searchPalette').addEventListener('cancel', function(e) {
                e.preventDefault();
                _closeSearch();
            });

            // Clicking the backdrop closes the modal. On the dashboard,
            // clicking outside the inline search only folds its result list.
            document.addEventListener('click', function(e) {
                const palette = document.getElementById('searchPalette');
                const menu = document.getElementById('searchMenu');
                if (palette && palette.open) {
                    if (e.target === palette) _closeSearch();
                    return;
                }
                if (menu && !menu.contains(e.target)) {
                    _clearSearchNavigation();
                    document.getElementById('searchDropdown').hidden = true;
                    panel.hidden = true;
                    inp.setAttribute('aria-expanded', 'false');
                    inp.removeAttribute('aria-activedescendant');
                }
            });

            // Global Cmd-K / Ctrl-K focuses the search input. Bound at
            // document level so it works from anywhere on the page,
            // including the scene viewer and the file preview. The
            // existing scene-mode shortcuts (F/E/B) bail out when the
            // active element is an INPUT, so they don't fight us.
            document.addEventListener('keydown', function(e) {
                if ((e.key === 'k' || e.key === 'K') && (e.metaKey || e.ctrlKey)) {
                    e.preventDefault();
                    if (
                        typeof openSelectionCommandMenuFromKeyboard === 'function' &&
                        openSelectionCommandMenuFromKeyboard()
                    ) {
                        e.stopImmediatePropagation();
                        return;
                    }
                    focusSearch();
                }
            });
            window.addEventListener('resize', positionSearchPalette);
            if (window.visualViewport) window.visualViewport.addEventListener('resize', positionSearchPalette);
        })();

        // The search field's shortcut hint, in this keyboard's terms.
        (function() {
            if (/Mac|iPhone|iPad/.test(navigator.platform || '')) return;
            document.querySelectorAll('.search-pill-kbd').forEach(function(k) { k.textContent = 'Ctrl K'; });
        })();
