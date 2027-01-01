        // ── Per-scene inline bookmarks (<!-- BOOKMARK: label -->) ────────────

        var _bmHoverBlock = null;
        var _bmHoverTimer = null;
        var _bmLastJumpIdx = -1;
        var _bmLastJumpTop = null;
        var _bmLastJumpAt = 0;
        var _bmMutationQueue = Promise.resolve();
        var _bmMutationPending = 0;
        var _bmPendingAdds = [];
        var _bmPendingDeletes = [];
        var _bmObservedHost = null;
        var _bmPositionObserver = typeof ResizeObserver === 'function'
            ? new ResizeObserver(syncSceneBookmarkSourcePositions) : null;

        function _bmEscapeAttr(text) {
            return String(text || '').replace(/\s+/g, ' ').trim();
        }

        function _bmParseComment(raw) {
            var m = /^<!--\s*BOOKMARK(?:\s*:\s*([\s\S]*?))?\s*-->$/i.exec(String(raw || '').trim());
            if (!m) return null;
            return { label: _bmEscapeAttr(m[1] || '') };
        }

        function _bmFormatComment(label) {
            var clean = _bmEscapeAttr(label).replace(/--/g, '\u2014');
            return clean ? ('<!-- BOOKMARK: ' + clean + ' -->') : '<!-- BOOKMARK -->';
        }

        function _bmCleanDomText(el) {
            if (!el) return '';
            if (_pmView) {
                try {
                    var pos = _pmView.posAtDOM(el, 0);
                    var $pos = _pmView.state.doc.resolve(pos);
                    if ($pos.depth >= 1) {
                        var txt = $pos.node(1).textContent;
                        if (txt) return _bmEscapeAttr(txt);
                    }
                } catch (err) {}
            }
            var clone = el.cloneNode(true);
            clone.querySelectorAll('.pm-line-jump, .pm-bookmark-ribbon').forEach(function(n) { n.remove(); });
            return _bmEscapeAttr(clone.textContent || '');
        }

        function _bmSnippetForDom(el) {
            var text = _bmCleanDomText(el);
            if (!text) return '';
            if (text.length > 56) return text.slice(0, 55).trimEnd() + '\u2026';
            return text;
        }

        function _bmNextProseElement(nodeDom) {
            var cur = nodeDom ? nodeDom.nextElementSibling : null;
            while (cur && cur.classList && cur.classList.contains('pm-annotation')) {
                cur = cur.nextElementSibling;
            }
            return cur;
        }

        function collectSceneBookmarks() {
            if (!_pmView || document.documentElement.dataset.view !== 'scene') return [];
            var items = [];
            var doc = _pmView.state.doc;
            doc.forEach(function(node, offset) {
                if (node.type.name !== 'annotation') return;
                var parsed = _bmParseComment(node.attrs && node.attrs.raw);
                if (!parsed) return;
                var dom = _pmView.nodeDOM(offset);
                var lineAttr = dom && dom.getAttribute ? parseInt(dom.getAttribute('data-line') || '', 10) : NaN;
                var targetEl = _bmNextProseElement(dom) || dom;
                var targetLineAttr = targetEl && targetEl.getAttribute ? parseInt(targetEl.getAttribute('data-line') || '', 10) : NaN;
                var commentLine = Number.isFinite(lineAttr) ? lineAttr : null;
                var line = Number.isFinite(targetLineAttr) ? targetLineAttr : commentLine;
                var snippet = _bmSnippetForDom(targetEl !== dom ? targetEl : null);
                items.push({
                    index: items.length,
                    pos: offset,
                    nodeSize: node.nodeSize,
                    commentLine: commentLine,
                    line: line,
                    label: parsed.label,
                    snippet: snippet,
                    dom: dom,
                    targetEl: targetEl
                });
            });
            return items;
        }

        function _bmCanMutate() {
            return !(typeof IS_STATIC_SNAPSHOT !== 'undefined' && IS_STATIC_SNAPSHOT)
                && !(window.PROSEVIEW_STATIC && !window.PROSEVIEW_STATIC_EDITS);
        }

        function _bmScroller() {
            return document.querySelector('#sceneModal .modal-content');
        }

        function jumpToSceneBookmark(item) {
            if (!item) return;
            var el = item.targetEl || item.dom;
            if (!el || !el.isConnected) return;
            _bmLastJumpIdx = item.index;
            _bmLastJumpAt = Date.now();
            var scroller = _bmScroller();
            if (scroller) {
                var sRect = scroller.getBoundingClientRect();
                var eRect = el.getBoundingClientRect();
                var landing = Math.max(76, scroller.clientHeight * 0.24);
                var maxTop = Math.max(0, scroller.scrollHeight - scroller.clientHeight);
                var targetTop = Math.max(0, Math.min(maxTop, scroller.scrollTop + (eRect.top - sRect.top) - landing));
                _bmLastJumpTop = targetTop;
                scroller.scrollTo({ top: targetTop, behavior: 'smooth' });
            } else {
                _bmLastJumpTop = null;
                el.scrollIntoView({ behavior: 'smooth', block: 'center' });
            }
            if (typeof flashParagraphTarget === 'function') {
                flashParagraphTarget(el);
            } else {
                el.classList.remove('para-flash');
                void el.offsetWidth;
                el.classList.add('para-flash');
                setTimeout(function() { el.classList.remove('para-flash'); }, 1600);
            }
        }

        function stepSceneBookmark(delta) {
            var items = collectSceneBookmarks();
            if (!items.length) return;
            var scroller = _bmScroller();
            var idx = _bmLastJumpIdx;
            var stillAtLastJump = _bmLastJumpIdx >= 0 && _bmLastJumpIdx < items.length
                && ((Date.now() - _bmLastJumpAt) < 900
                    || (scroller && _bmLastJumpTop !== null && Math.abs(scroller.scrollTop - _bmLastJumpTop) <= 80));
            if (stillAtLastJump) {
                idx = (_bmLastJumpIdx + delta + items.length) % items.length;
            } else if (scroller) {
                var sRect2 = scroller.getBoundingClientRect();
                var maxTop2 = Math.max(0, scroller.scrollHeight - scroller.clientHeight);
                var landing = Math.max(76, scroller.clientHeight * 0.24);
                var refY = sRect2.top + landing;
                var bestIdx = -1;
                if (delta > 0) {
                    for (var i = 0; i < items.length; i++) {
                        var el = items[i].targetEl || items[i].dom;
                        if (el && el.getBoundingClientRect().top > refY + 24) {
                            bestIdx = i;
                            break;
                        }
                    }
                    if (bestIdx === items.length - 1 && scroller.scrollTop >= maxTop2 - 4) {
                        var lastEl = items[bestIdx].targetEl || items[bestIdx].dom;
                        if (lastEl && lastEl.getBoundingClientRect().top < sRect2.bottom - 20) {
                            bestIdx = -1;
                        }
                    }
                    idx = bestIdx >= 0 ? bestIdx : 0;
                } else {
                    for (var j = items.length - 1; j >= 0; j--) {
                        var el2 = items[j].targetEl || items[j].dom;
                        if (el2 && el2.getBoundingClientRect().top < refY - 24) {
                            bestIdx = j;
                            break;
                        }
                    }
                    if (bestIdx === 0 && scroller.scrollTop <= 4) {
                        var firstEl = items[0].targetEl || items[0].dom;
                        if (firstEl && firstEl.getBoundingClientRect().top > sRect2.top + 20) {
                            bestIdx = -1;
                        }
                    }
                    idx = bestIdx >= 0 ? bestIdx : (items.length - 1);
                }
            } else {
                idx = ((idx < 0 ? 0 : idx) + delta + items.length) % items.length;
            }
            jumpToSceneBookmark(items[idx]);
        }

        function _bmClearOptimisticPins() {
            document.querySelectorAll('#sceneProseHost .pm-bookmark-ribbon.is-optimistic').forEach(function(el) {
                el.remove();
            });
        }

        function _bmSetBadgeCount(count) {
            var btn = document.getElementById('sceneBookmarksBtn');
            var badge = document.getElementById('sceneBookmarksBadge');
            if (btn) btn.classList.toggle('has-bookmarks', count > 0);
            if (badge) {
                badge.textContent = count > 0 ? String(count) : '';
                badge.hidden = count <= 0;
            }
        }

        function _bmFindLiveBlockByHint(hint) {
            if (hint && hint.blockEl && hint.blockEl.isConnected) return hint.blockEl;
            var proseRoot = document.querySelector('#sceneProseHost .ProseMirror');
            if (!proseRoot || !hint || !hint.needle) return null;
            var blocks = proseRoot.querySelectorAll(':scope > :not(.pm-annotation):not(.ProseMirror-gapcursor)');
            var matches = [];
            for (var i = 0; i < blocks.length; i++) {
                if (_bmCleanDomText(blocks[i]).indexOf(hint.needle) >= 0) matches.push(blocks[i]);
            }
            if (!matches.length) return null;
            if (typeof hint.occIdx === 'number' && matches[hint.occIdx]) return matches[hint.occIdx];
            return matches[0];
        }

        function _bmFindLiveBookmark(hint) {
            var items = collectSceneBookmarks();
            if (!items.length || !hint) return null;
            var match = items.filter(function(it) {
                return hint.commentLine !== null && it.commentLine === hint.commentLine
                    && (it.label || '') === (hint.label || '')
                    && (it.snippet || '') === (hint.snippet || '');
            })[0];
            if (match) return match;
            var same = items.filter(function(it) {
                return (it.label || '') === (hint.label || '') && (it.snippet || '') === (hint.snippet || '');
            });
            if (same.length) {
                if (typeof hint.occIdx === 'number' && same[hint.occIdx]) return same[hint.occIdx];
                return same[0];
            }
            var sameLabel = items.filter(function(it) { return (it.label || '') === (hint.label || ''); });
            if (sameLabel.length === 1) return sameLabel[0];
            return null;
        }

        function _bmRepaintPendingVisuals() {
            _bmClearOptimisticPins();
            _bmPendingAdds.forEach(function(addHint) {
                var blk = _bmFindLiveBlockByHint(addHint);
                if (!blk) return;
                var prev = blk.previousElementSibling;
                if (prev && prev.classList && prev.classList.contains('pm-annotation-bookmark')) return;
                _bmMountOptimisticPin(blk, false);
            });
            _bmPendingDeletes.forEach(function(delHint) {
                var live = _bmFindLiveBookmark(delHint);
                if (!live) return;
                var rib = live.dom && live.dom.querySelector ? live.dom.querySelector('.pm-bookmark-ribbon') : null;
                if (rib) rib.classList.add('is-removing');
                var row = document.querySelector('#sceneBookmarksMenu .scene-bookmark-row[data-bm-pos="' + live.pos + '"]');
                if (row) row.classList.add('is-removing');
                var tick = document.querySelector('#sceneBookmarkRail .scene-bookmark-tick[data-bm-pos="' + live.pos + '"]');
                if (tick) tick.classList.add('is-removing');
            });
            if (_bmPendingAdds.length || _bmPendingDeletes.length) {
                var baseCount = collectSceneBookmarks().length;
                _bmSetBadgeCount(Math.max(0, baseCount + _bmPendingAdds.length - _bmPendingDeletes.length));
            }
        }

        function _bmBlockPinTopPx(blockEl, hostEl) {
            if (!blockEl || !hostEl) return 0;
            var hostRect = hostEl.getBoundingClientRect();
            var blockRect = blockEl.getBoundingClientRect();
            var cs = window.getComputedStyle(blockEl);
            var fs = parseFloat(cs.fontSize) || 18;
            var lh = parseFloat(cs.lineHeight);
            if (!Number.isFinite(lh)) lh = fs * 1.8;
            var padTop = parseFloat(cs.paddingTop) || 0;
            return Math.round((blockRect.top - hostRect.top) + padTop + Math.max(0, (lh - 22) * 0.5));
        }

        function _bmAlignPinWithSource(pin, blockEl) {
            var gutter = blockEl && blockEl.querySelector(':scope > .source-wrap-gutter, :scope > .pv-callout-body > .source-wrap-gutter');
            var number = gutter && gutter.querySelector('.source-wrap-line');
            if (_pmEditMode || !_lineNumbersOn || !number || !pin.parentElement) {
                pin.style.removeProperty('left'); pin.style.removeProperty('top');
                return false;
            }
            var parent = pin.parentElement, origin = parent.getBoundingClientRect();
            var scale = parent.offsetWidth ? origin.width / parent.offsetWidth : 1;
            if (!scale) return false;
            var label = number.getBoundingClientRect();
            // Keep a four-pixel gap between the two independent click targets.
            pin.style.left = ((gutter.getBoundingClientRect().left - origin.left) / scale - 24) + 'px';
            pin.style.top = ((label.top + label.height / 2 - origin.top) / scale - 11) + 'px';
            return true;
        }

        function syncSceneBookmarkSourcePositions() {
            var host = document.getElementById('sceneProseHost');
            if (!host) return;
            host.querySelectorAll('.pm-annotation-bookmark').forEach(function(annotation) {
                var pin = annotation.querySelector('.pm-bookmark-ribbon');
                if (pin) _bmAlignPinWithSource(pin, _bmNextProseElement(annotation));
            });
            var hover = document.getElementById('pmBookmarkHoverPin');
            if (hover && !hover.hidden && _bmHoverBlock && _bmHoverBlock.isConnected) {
                if (!_bmAlignPinWithSource(hover, _bmHoverBlock)) hover.style.top = _bmBlockPinTopPx(_bmHoverBlock, host) + 'px';
            }
        }

        function _bmMountOptimisticPin(blockEl, animate) {
            if (!blockEl) return;
            var host = document.getElementById('sceneProseHost');
            if (!host) return;
            var pin = document.createElement('button');
            pin.type = 'button';
            pin.className = 'pm-bookmark-ribbon is-optimistic' + (animate === false ? '' : ' is-popping');
            pin.setAttribute('aria-hidden', 'true');
            pin.tabIndex = -1;
            pin.innerHTML = '<svg width="11" height="14" viewBox="0 0 16 20" fill="currentColor" aria-hidden="true"><path d="M2.5 1.5A1.5 1.5 0 0 1 4 1h8a1.5 1.5 0 0 1 1.5 1.5v16l-5.5-4.3L2.5 18.5V1.5z"/></svg>';
            host.appendChild(pin);
            if (!_bmAlignPinWithSource(pin, blockEl)) pin.style.top = _bmBlockPinTopPx(blockEl, host) + 'px';
        }

        function _bmReloadSceneFromDisk(scenePath, minDelayMs) {
            var scroller = _bmScroller();
            var savedTop = scroller ? scroller.scrollTop : 0;
            var fetchData = fetch('/scene-data?path=' + encodeURIComponent(scenePath), { cache: 'no-store' })
                .then(function(r) {
                    if (!r.ok) throw new Error('Refresh failed: ' + r.status);
                    return r.json();
                });
            var gate = minDelayMs ? new Promise(function(resolve) { setTimeout(resolve, minDelayMs); }) : Promise.resolve();
            return Promise.all([fetchData, gate])
                .then(function(results) {
                    var data = results[0];
                    if (data && data.contents && data.contents[scenePath] !== undefined) {
                        contents[scenePath] = data.contents[scenePath];
                    }
                    if (data && data.meta && data.meta[scenePath]) {
                        meta[scenePath] = data.meta[scenePath];
                    }
                    if (data && data.highlightsByPath && data.highlightsByPath[scenePath]) {
                        highlightsByPath[scenePath] = data.highlightsByPath[scenePath];
                    }
                    if (document.documentElement.dataset.view === 'scene'
                        && typeof curIdx === 'number' && paths[curIdx] === scenePath) {
                        if (typeof renderSceneFrontmatter === 'function') renderSceneFrontmatter(scenePath);
                        if (typeof mountProseView === 'function') mountProseView(scenePath);
                        if (scroller) {
                            if (typeof writeScrollTop === 'function') writeScrollTop(scroller, savedTop);
                            else scroller.scrollTop = savedTop;
                        }
                        refreshSceneBookmarks();
                        _bmRepaintPendingVisuals();
                    }
                });
        }

        function _bmEnqueueMutation(scenePath, endpoint, buildPayload, options) {
            var minDelayMs = options && options.minDelayMs ? options.minDelayMs : 0;
            var addHint = options && options.addHint ? options.addHint : null;
            var delHint = options && options.delHint ? options.delHint : null;
            if (addHint) _bmPendingAdds.push(addHint);
            if (delHint) _bmPendingDeletes.push(delHint);
            _bmMutationPending++;

            var run = _bmMutationQueue.then(function() {
                var m = meta[scenePath];
                var payload = m ? buildPayload(m) : null;
                if (!payload) {
                    if (addHint) _bmPendingAdds = _bmPendingAdds.filter(function(x) { return x !== addHint; });
                    if (delHint) _bmPendingDeletes = _bmPendingDeletes.filter(function(x) { return x !== delHint; });
                    _bmMutationPending = Math.max(0, _bmMutationPending - 1);
                    _bmRepaintPendingVisuals();
                    return;
                }
                if (typeof _pendingSelfReloads === 'number') _pendingSelfReloads++;
                var startedAt = Date.now();
                return fetch(endpoint, {
                    method: 'POST',
                    headers: pvHeaders(),
                    body: JSON.stringify(payload)
                }).then(function(r) {
                    return r.json().then(function(data) {
                        if (!r.ok || !data || !data.ok) {
                            throw new Error((data && data.error) || ('Request failed: ' + r.status));
                        }
                        return data;
                    });
                }).then(function(data) {
                    if (meta[scenePath] && data.mtime) meta[scenePath].mtime = data.mtime;
                    if (addHint) _bmPendingAdds = _bmPendingAdds.filter(function(x) { return x !== addHint; });
                    if (delHint) _bmPendingDeletes = _bmPendingDeletes.filter(function(x) { return x !== delHint; });
                    var remaining = _bmMutationPending > 1 ? 0 : Math.max(0, minDelayMs - (Date.now() - startedAt));
                    return _bmReloadSceneFromDisk(scenePath, remaining);
                }).catch(function(err) {
                    if (addHint) _bmPendingAdds = _bmPendingAdds.filter(function(x) { return x !== addHint; });
                    if (delHint) _bmPendingDeletes = _bmPendingDeletes.filter(function(x) { return x !== delHint; });
                    document.querySelectorAll('.pm-bookmark-ribbon.is-removing, .scene-bookmark-row.is-removing, .scene-bookmark-row.is-saving, .scene-bookmark-tick.is-removing').forEach(function(el) {
                        el.classList.remove('is-removing', 'is-saving');
                    });
                    renderSceneBookmarksMenu();
                    _bmRepaintPendingVisuals();
                    if (typeof sidebarShowToast === 'function') {
                        sidebarShowToast(err && err.message ? err.message : 'Bookmark update failed', true);
                    }
                }).finally(function() {
                    _bmMutationPending = Math.max(0, _bmMutationPending - 1);
                    if (_bmMutationPending === 0) _bmClearOptimisticPins();
                });
            });
            _bmMutationQueue = run.catch(function() {});
            return run;
        }

        function _bmBuildAddHint(blockEl, selTextFallback) {
            var selText = blockEl ? _bmCleanDomText(blockEl).slice(0, 120) : String(selTextFallback || '').trim().slice(0, 120);
            var needle = selText.slice(0, 50);
            var occIdx = 0;
            if (blockEl && needle) {
                var proseRoot = document.querySelector('#sceneProseHost .ProseMirror');
                var blocks = proseRoot ? proseRoot.querySelectorAll(':scope > :not(.pm-annotation):not(.ProseMirror-gapcursor)') : [];
                for (var i = 0; i < blocks.length; i++) {
                    if (blocks[i] === blockEl) break;
                    if (_bmCleanDomText(blocks[i]).indexOf(needle) >= 0) occIdx++;
                }
            }
            var lineAttr = blockEl && blockEl.getAttribute ? parseInt(blockEl.getAttribute('data-line') || '', 10) : NaN;
            return {
                blockEl: blockEl || null,
                selText: selText,
                needle: needle,
                occIdx: occIdx,
                paragraphLine: Number.isFinite(lineAttr) ? lineAttr : null
            };
        }

        function addBookmarkAtPassage(selText, paragraphLine, label, blockEl) {
            if (!_bmCanMutate() || !_pmView) return Promise.resolve();
            if (typeof curIdx !== 'number' || curIdx < 0 || !paths[curIdx]) return Promise.resolve();
            var p = paths[curIdx];
            if (!meta[p]) return Promise.resolve();
            var hint = _bmBuildAddHint(blockEl, selText);
            if (paragraphLine && !hint.paragraphLine) hint.paragraphLine = paragraphLine;
            if (blockEl) {
                _bmMountOptimisticPin(blockEl, true);
                _bmSetBadgeCount(Math.max(0, collectSceneBookmarks().length + _bmPendingAdds.length + 1 - _bmPendingDeletes.length));
            }
            return _bmEnqueueMutation(p, '/add-bookmark', function(m) {
                var liveBlock = _bmFindLiveBlockByHint(hint);
                var liveLineAttr = liveBlock && liveBlock.getAttribute ? parseInt(liveBlock.getAttribute('data-line') || '', 10) : NaN;
                var liveLine = Number.isFinite(liveLineAttr) ? liveLineAttr : hint.paragraphLine;
                var liveSelText = liveBlock ? _bmCleanDomText(liveBlock).slice(0, 120) : hint.selText;
                return {
                    abs_path: m.abs_path,
                    selection_text: liveSelText,
                    txt_line_offset: m.txt_line_offset || 0,
                    paragraph_line: liveLine,
                    label: label || '',
                    open_mtime: m.mtime
                };
            }, { addHint: hint });
        }

        function _bmFadeRemovedRibbon(item) {
            if (!item || !item.dom) return;
            var host = document.getElementById('sceneProseHost');
            var rib = item.dom.querySelector ? item.dom.querySelector('.pm-bookmark-ribbon') : null;
            if (!host || !rib) return;
            var hostRect = host.getBoundingClientRect();
            var ribRect = rib.getBoundingClientRect();
            if (!ribRect.width && !ribRect.height) return;
            var ghost = document.createElement('span');
            ghost.className = 'pm-bookmark-ribbon is-removing';
            ghost.setAttribute('aria-hidden', 'true');
            ghost.innerHTML = rib.innerHTML;
            ghost.style.left = Math.round(ribRect.left - hostRect.left) + 'px';
            ghost.style.top = Math.round(ribRect.top - hostRect.top) + 'px';
            ghost.style.width = Math.round(ribRect.width) + 'px';
            ghost.style.height = Math.round(ribRect.height) + 'px';
            host.appendChild(ghost);
            setTimeout(function() { ghost.remove(); }, 250);
        }

        function addBookmarkAtBlock(blockEl, label) {
            if (!_bmCanMutate() || !blockEl || !_pmView) return Promise.resolve();
            if (typeof curIdx !== 'number' || curIdx < 0 || !paths[curIdx]) return Promise.resolve();
            if (_pmEditMode) {
                var PM = window._PM;
                if (!PM) return Promise.resolve();
                try {
                    var rawPos = _pmView.posAtDOM(blockEl, 0);
                    var $rawPos = _pmView.state.doc.resolve(rawPos);
                    var pos = $rawPos.depth >= 1 ? $rawPos.before(1) : Math.max(0, rawPos);
                    var node = PM.mySchema.nodes.annotation.create({ raw: _bmFormatComment(label || '') });
                    _pmView.dispatch(_pmView.state.tr.insert(pos, node));
                    refreshSceneBookmarks();
                    var mounted = _pmView.nodeDOM(pos);
                    var mountedRib = mounted && mounted.querySelector ? mounted.querySelector('.pm-bookmark-ribbon') : null;
                    if (mountedRib) mountedRib.classList.add('is-popping');
                } catch (err) {}
                return Promise.resolve();
            }
            return addBookmarkAtPassage(_bmCleanDomText(blockEl).slice(0, 120), null, label || '', blockEl);
        }

        function _bmBuildBookmarkHint(item) {
            var all = collectSceneBookmarks();
            var occIdx = 0;
            for (var i = 0; i < all.length; i++) {
                if (all[i].pos === item.pos) break;
                if ((all[i].label || '') === (item.label || '') && (all[i].snippet || '') === (item.snippet || '')) {
                    occIdx++;
                }
            }
            return {
                label: item.label || '',
                snippet: item.snippet || '',
                commentLine: item.commentLine !== undefined ? item.commentLine : item.line,
                occIdx: occIdx
            };
        }

        function renameSceneBookmark(item, newLabel) {
            if (!_bmCanMutate() || !item || !_pmView) return;
            if (typeof curIdx !== 'number' || curIdx < 0 || !paths[curIdx]) return;
            var p = paths[curIdx];
            if (!meta[p]) return;
            var clean = _bmEscapeAttr(newLabel);
            if (_pmEditMode) {
                _pmView.dispatch(_pmView.state.tr.setNodeMarkup(item.pos, null, { raw: _bmFormatComment(clean) }));
                refreshSceneBookmarks();
                return;
            }
            var savingRow = document.querySelector('#sceneBookmarksMenu .scene-bookmark-row[data-bm-pos="' + item.pos + '"]');
            if (savingRow) savingRow.classList.add('is-saving');
            var hint = _bmBuildBookmarkHint(item);
            _bmEnqueueMutation(p, '/edit-bookmark', function(m) {
                var live = _bmFindLiveBookmark(hint);
                var cLine = live ? live.commentLine : hint.commentLine;
                if (!live && cLine === null) return null;
                return {
                    abs_path: m.abs_path,
                    old_label: live ? (live.label || '') : hint.label,
                    new_label: clean,
                    comment_line: cLine,
                    open_mtime: m.mtime
                };
            });
        }

        function deleteSceneBookmark(item) {
            if (!_bmCanMutate() || !item || !_pmView) return;
            if (typeof curIdx !== 'number' || curIdx < 0 || !paths[curIdx]) return;
            var p = paths[curIdx];
            if (!meta[p]) return;
            if (_pmEditMode) {
                _bmFadeRemovedRibbon(item);
                _pmView.dispatch(_pmView.state.tr.delete(item.pos, item.pos + item.nodeSize));
                refreshSceneBookmarks();
                return;
            }
            var hint = _bmBuildBookmarkHint(item);
            var rib = item.dom && item.dom.querySelector ? item.dom.querySelector('.pm-bookmark-ribbon') : null;
            if (rib) rib.classList.add('is-removing');
            var row = document.querySelector('#sceneBookmarksMenu .scene-bookmark-row[data-bm-pos="' + item.pos + '"]');
            if (row) row.classList.add('is-removing');
            var tick = document.querySelector('#sceneBookmarkRail .scene-bookmark-tick[data-bm-pos="' + item.pos + '"]');
            if (tick) tick.classList.add('is-removing');
            _bmSetBadgeCount(Math.max(0, collectSceneBookmarks().length + _bmPendingAdds.length - (_bmPendingDeletes.length + 1)));
            _bmEnqueueMutation(p, '/delete-bookmark', function(m) {
                var live = _bmFindLiveBookmark(hint);
                if (!live) return null;
                return {
                    abs_path: m.abs_path,
                    label: live.label || '',
                    comment_line: live.commentLine,
                    open_mtime: m.mtime
                };
            }, { minDelayMs: 180, delHint: hint });
        }

        function clearSceneBookmarks() {
            if (!_bmCanMutate() || !_pmView) return;
            if (typeof curIdx !== 'number' || curIdx < 0 || !paths[curIdx]) return;
            var p = paths[curIdx];
            if (!meta[p]) return;
            var items = collectSceneBookmarks();
            if (!items.length && !_bmPendingAdds.length) return;
            if (_pmEditMode) {
                items.forEach(_bmFadeRemovedRibbon);
                var tr = _pmView.state.tr;
                for (var i = items.length - 1; i >= 0; i--) {
                    tr = tr.delete(items[i].pos, items[i].pos + items[i].nodeSize);
                }
                _pmView.dispatch(tr);
                _bmLastJumpIdx = -1;
                _bmLastJumpTop = null;
                refreshSceneBookmarks();
                return;
            }
            _bmClearOptimisticPins();
            _bmPendingAdds = [];
            _bmLastJumpIdx = -1;
            _bmLastJumpTop = null;
            document.querySelectorAll('.pm-bookmark-ribbon, #sceneBookmarksMenu .scene-bookmark-row, #sceneBookmarkRail .scene-bookmark-tick').forEach(function(el) {
                el.classList.add('is-removing');
            });
            _bmSetBadgeCount(0);
            _bmEnqueueMutation(p, '/clear-bookmarks', function(m) {
                return {
                    abs_path: m.abs_path,
                    open_mtime: m.mtime
                };
            }, { minDelayMs: 180 });
        }

        function _bmCurrentViewportBlock() {
            var proseRoot = document.querySelector('#sceneProseHost .ProseMirror');
            var scroller = _bmScroller();
            if (!proseRoot || !scroller) return null;
            var topBound = scroller.getBoundingClientRect().top + 56;
            var blocks = proseRoot.querySelectorAll(':scope > :not(.pm-annotation):not(.ProseMirror-gapcursor)');
            for (var i = 0; i < blocks.length; i++) {
                var r = blocks[i].getBoundingClientRect();
                if (r.bottom >= topBound + 16) return blocks[i];
            }
            return blocks[0] || null;
        }

        function _bmBlockFromNode(node) {
            if (!node) return null;
            var el = node.nodeType === 1 ? node : node.parentElement;
            if (!el || !el.closest) return null;
            var block = el.closest('.ProseMirror > :not(.pm-annotation):not(.ProseMirror-gapcursor)');
            var proseRoot = document.querySelector('#sceneProseHost .ProseMirror');
            return (block && proseRoot && proseRoot.contains(block)) ? block : null;
        }

        function _bmSelectedBlock() {
            if (_pmEditMode && _pmView) {
                try {
                    var $from = _pmView.state.selection.$from;
                    if ($from.depth >= 1) {
                        var dom = _pmView.nodeDOM($from.before(1));
                        if (dom && dom.nodeType === 1 && !dom.classList.contains('pm-annotation')) return dom;
                    }
                } catch (err) {}
            }
            var sel = window.getSelection ? window.getSelection() : null;
            if (sel && sel.rangeCount) {
                var selBlock = _bmBlockFromNode(sel.anchorNode);
                if (selBlock) {
                    if (!sel.isCollapsed) return selBlock;
                    var scroller = _bmScroller();
                    if (scroller) {
                        var sr = scroller.getBoundingClientRect();
                        var br = selBlock.getBoundingClientRect();
                        if (br.bottom > sr.top + 48 && br.top < sr.bottom) return selBlock;
                    }
                }
            }
            if (typeof currentSelectionRange !== 'undefined' && currentSelectionRange
                && document.body.contains(currentSelectionRange.startContainer)) {
                var cachedBlock = _bmBlockFromNode(currentSelectionRange.startContainer);
                if (cachedBlock) return cachedBlock;
            }
            return null;
        }

        function _bmActiveOrViewportBlock() {
            return _bmSelectedBlock() || _bmCurrentViewportBlock();
        }

        function _bmPinOrJumpBlock(block) {
            if (!block || !block.isConnected) return;
            var prev = block.previousElementSibling;
            if (prev && prev.classList && prev.classList.contains('pm-annotation-bookmark')) {
                var items = collectSceneBookmarks();
                var match = items.filter(function(it) { return it.dom === prev; })[0];
                if (match) {
                    jumpToSceneBookmark(match);
                    return;
                }
            }
            addBookmarkAtBlock(block, '');
        }

        function bookmarkCurrentSpot() {
            _bmPinOrJumpBlock(_bmActiveOrViewportBlock());
        }

        function renderSceneBookmarkRail(items) {
            var rail = document.getElementById('sceneBookmarkRail');
            var scroller = _bmScroller();
            if (!rail) return;
            rail.replaceChildren();
            if (document.documentElement.dataset.view !== 'scene' || !items || !items.length || !scroller) {
                rail.hidden = true;
                return;
            }
            var totalH = Math.max(1, scroller.scrollHeight);
            var sRect = scroller.getBoundingClientRect();
            items.forEach(function(item) {
                var el = item.targetEl || item.dom;
                if (!el || !el.isConnected) return;
                var absTop = scroller.scrollTop + (el.getBoundingClientRect().top - sRect.top);
                var pct = Math.max(1.5, Math.min(98.5, (absTop / totalH) * 100));
                var tick = document.createElement('button');
                tick.type = 'button';
                tick.className = 'scene-bookmark-tick';
                tick.setAttribute('data-bm-pos', String(item.pos));
                tick.style.top = pct.toFixed(2) + '%';
                var railLine = _pmEditMode ? null : item.line;
                var tip = (item.label ? item.label : (item.snippet || 'Bookmark'))
                    + (railLine ? (' · Line ' + railLine) : '');
                tick.dataset.tip = tip;
                tick.setAttribute('aria-label', 'Jump to bookmark: ' + tip);
                tick.onclick = function(ev) {
                    ev.preventDefault();
                    ev.stopPropagation();
                    jumpToSceneBookmark(item);
                };
                rail.appendChild(tick);
            });
            rail.hidden = false;
        }

        function renderSceneBookmarksMenu(focusItemDom) {
            var items = collectSceneBookmarks();
            var btn = document.getElementById('sceneBookmarksBtn');
            var badge = document.getElementById('sceneBookmarksBadge');
            var menu = document.getElementById('sceneBookmarksMenu');
            if (btn) btn.classList.toggle('has-bookmarks', items.length > 0);
            if (badge) {
                badge.textContent = items.length ? String(items.length) : '';
                badge.hidden = items.length === 0;
            }
            renderSceneBookmarkRail(items);
            if (!menu) return;
            menu.replaceChildren();

            var head = document.createElement('div');
            head.className = 'scene-bookmarks-head';
            var title = document.createElement('span');
            title.className = 'scene-toolbar-menu-heading';
            title.textContent = items.length ? ('Bookmarks (' + items.length + ')') : 'Bookmarks';

            var nav = document.createElement('div');
            nav.className = 'scene-bookmarks-head-actions';
            var prevBtn = document.createElement('button');
            prevBtn.type = 'button';
            prevBtn.className = 'scene-bookmarks-mini-btn';
            prevBtn.textContent = '‹';
            prevBtn.title = 'Previous bookmark ([)';
            prevBtn.setAttribute('aria-label', 'Previous bookmark');
            prevBtn.disabled = items.length === 0;
            prevBtn.onclick = function(ev) { ev.stopPropagation(); stepSceneBookmark(-1); };

            var nextBtn = document.createElement('button');
            nextBtn.type = 'button';
            nextBtn.className = 'scene-bookmarks-mini-btn';
            nextBtn.textContent = '›';
            nextBtn.title = 'Next bookmark (])';
            nextBtn.setAttribute('aria-label', 'Next bookmark');
            nextBtn.disabled = items.length === 0;
            nextBtn.onclick = function(ev) { ev.stopPropagation(); stepSceneBookmark(1); };

            nav.append(prevBtn, nextBtn);
            if (_bmCanMutate()) {
                var selectedTarget = _bmSelectedBlock();
                var fallbackTarget = selectedTarget || _bmCurrentViewportBlock();
                var targetHint = fallbackTarget ? _bmBuildAddHint(fallbackTarget) : null;
                var targetLine = (!_pmEditMode && fallbackTarget && fallbackTarget.getAttribute)
                    ? fallbackTarget.getAttribute('data-line') : '';
                var addBtn = document.createElement('button');
                addBtn.type = 'button';
                addBtn.className = 'scene-bookmarks-add-btn';
                addBtn.textContent = selectedTarget ? '+ Pin selected' : '+ Pin top';
                addBtn.title = selectedTarget
                    ? ('Bookmark selected paragraph' + (targetLine ? ' (line ' + targetLine + ')' : '') + ' · M or ⌘⇧B')
                    : ('Bookmark paragraph at top of view' + (targetLine ? ' (line ' + targetLine + ')' : '') + ' · select text to pin elsewhere · M or ⌘⇧B');
                addBtn.onclick = function(ev) {
                    ev.stopPropagation();
                    var liveTarget = (fallbackTarget && fallbackTarget.isConnected)
                        ? fallbackTarget : (targetHint ? _bmFindLiveBlockByHint(targetHint) : null);
                    if (liveTarget) {
                        _bmPinOrJumpBlock(liveTarget);
                    } else {
                        bookmarkCurrentSpot();
                    }
                };
                nav.appendChild(addBtn);
            }
            head.append(title, nav);
            menu.appendChild(head);

            if (!items.length) {
                var empty = document.createElement('p');
                empty.className = 'scene-bookmarks-empty';
                empty.textContent = 'No bookmarks in this scene yet. Hover any paragraph\u2019s left margin or press M to pin a spot.';
                menu.appendChild(empty);
                return;
            }

            var list = document.createElement('div');
            list.className = 'scene-bookmarks-list';
            items.forEach(function(item) {
                var row = document.createElement('div');
                row.className = 'scene-bookmark-row';
                row.setAttribute('data-bm-pos', String(item.pos));
                if (focusItemDom && item.dom === focusItemDom) row.classList.add('is-focused');

                var jump = document.createElement('button');
                jump.type = 'button';
                jump.className = 'scene-bookmark-jump';
                var primary = document.createElement('span');
                primary.className = 'scene-bookmark-primary';
                primary.textContent = item.label || item.snippet || 'Bookmark';
                var displayLine = _pmEditMode ? null : item.line;
                var sub = document.createElement('span');
                sub.className = 'scene-bookmark-sub';
                sub.textContent = (displayLine ? ('Line ' + displayLine) : 'Scene bookmark')
                    + (item.label && item.snippet ? (' \u00b7 ' + item.snippet) : '');
                jump.append(primary, sub);
                jump.onclick = function(ev) {
                    ev.stopPropagation();
                    if (typeof closeSceneToolbarMenus === 'function') closeSceneToolbarMenus();
                    jumpToSceneBookmark(item);
                };
                row.appendChild(jump);

                if (_bmCanMutate()) {
                    var tools = document.createElement('div');
                    tools.className = 'scene-bookmark-row-actions';

                    var renameBtn = document.createElement('button');
                    renameBtn.type = 'button';
                    renameBtn.className = 'scene-bookmarks-mini-btn';
                    renameBtn.title = 'Label or rename bookmark';
                    renameBtn.setAttribute('aria-label', 'Rename bookmark');
                    renameBtn.innerHTML = '<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M17 3a2.828 2.828 0 1 1 4 4L7.5 20.5 2 22l1.5-5.5L17 3z"/></svg>';
                    renameBtn.onclick = function(ev) {
                        ev.stopPropagation();
                        row.replaceChildren();
                        var form = document.createElement('form');
                        form.className = 'scene-bookmark-rename-form';
                        var inp = document.createElement('input');
                        inp.type = 'text';
                        inp.name = 'bookmark-label';
                        inp.className = 'scene-bookmark-rename-input';
                        inp.value = item.label || '';
                        inp.placeholder = 'Bookmark label…';
                        inp.setAttribute('aria-label', 'Bookmark label');
                        var saveBtn = document.createElement('button');
                        saveBtn.type = 'submit';
                        saveBtn.className = 'scene-bookmarks-add-btn';
                        saveBtn.textContent = 'Save';
                        form.onsubmit = function(subEv) {
                            subEv.preventDefault();
                            subEv.stopPropagation();
                            renameSceneBookmark(item, inp.value);
                        };
                        inp.onkeydown = function(kEv) {
                            if (kEv.key === 'Escape') {
                                kEv.preventDefault();
                                kEv.stopPropagation();
                                renderSceneBookmarksMenu();
                            }
                        };
                        form.append(inp, saveBtn);
                        row.appendChild(form);
                        inp.focus();
                        inp.select();
                    };

                    var delBtn = document.createElement('button');
                    delBtn.type = 'button';
                    delBtn.className = 'scene-bookmarks-mini-btn is-danger';
                    delBtn.title = 'Remove bookmark';
                    delBtn.setAttribute('aria-label', 'Remove bookmark');
                    delBtn.textContent = '\u00d7';
                    delBtn.onclick = function(ev) {
                        ev.stopPropagation();
                        deleteSceneBookmark(item);
                    };

                    tools.append(renameBtn, delBtn);
                    row.appendChild(tools);
                }
                list.appendChild(row);
            });
            menu.appendChild(list);

            if (_bmCanMutate()) {
                var foot = document.createElement('div');
                foot.className = 'scene-bookmarks-foot';
                var clearBtn = document.createElement('button');
                clearBtn.type = 'button';
                clearBtn.id = 'sceneBookmarksClearBtn';
                clearBtn.className = 'scene-bookmarks-clear-btn';
                clearBtn.textContent = 'Remove all';
                clearBtn.title = 'Remove all bookmarks in this scene';

                var cancelClearBtn = document.createElement('button');
                cancelClearBtn.type = 'button';
                cancelClearBtn.className = 'scene-bookmarks-clear-cancel';
                cancelClearBtn.textContent = 'Cancel';
                cancelClearBtn.hidden = true;

                var clearTimer = null;
                function disarmClear() {
                    if (clearTimer) { clearTimeout(clearTimer); clearTimer = null; }
                    clearBtn.classList.remove('is-confirming', 'pv-confirm-armed', 'pv-confirm-pointer');
                    clearBtn.textContent = 'Remove all';
                    cancelClearBtn.hidden = true;
                }
                clearBtn.onclick = function(ev) {
                    ev.stopPropagation();
                    if (!clearBtn.classList.contains('is-confirming')) {
                        var viaPointer = typeof _pvLastInputWasPointer !== 'undefined' && _pvLastInputWasPointer;
                        clearBtn.innerHTML = '';
                        var span = document.createElement('span');
                        span.className = 'pv-confirm-label';
                        span.textContent = 'Remove all ' + items.length + '?';
                        clearBtn.appendChild(span);
                        clearBtn.classList.add('is-confirming', 'pv-confirm-armed');
                        if (viaPointer) clearBtn.classList.add('pv-confirm-pointer');
                        cancelClearBtn.hidden = false;
                        clearTimer = setTimeout(disarmClear, 8000);
                        return;
                    }
                    disarmClear();
                    clearSceneBookmarks();
                };
                cancelClearBtn.onclick = function(ev) {
                    ev.stopPropagation();
                    disarmClear();
                };
                foot.append(clearBtn, cancelClearBtn);
                menu.appendChild(foot);
            }
        }

        function refreshSceneBookmarks() {
            var menu = document.getElementById('sceneBookmarksMenu');
            var wasOpen = menu && !menu.hidden;
            renderSceneBookmarksMenu();
            if (wasOpen && menu) menu.hidden = false;
        }

        function toggleSceneBookmarksMenu(opener) {
            renderSceneBookmarksMenu();
            if (typeof toggleSceneToolbarMenu === 'function') {
                toggleSceneToolbarMenu('sceneBookmarksMenu', opener);
            }
        }

        function removeBookmarkByDom(nodeDom) {
            if (!_bmCanMutate()) {
                openSceneBookmarksAt(nodeDom);
                return;
            }
            var items = collectSceneBookmarks();
            var match = items.filter(function(it) { return it.dom === nodeDom; })[0];
            if (match) deleteSceneBookmark(match);
        }
        window.removeBookmarkByDom = removeBookmarkByDom;

        function openSceneBookmarksAt(nodeDom) {
            var btn = document.getElementById('sceneBookmarksBtn');
            var menu = document.getElementById('sceneBookmarksMenu');
            if (!btn || !menu) return;
            renderSceneBookmarksMenu(nodeDom);
            if (menu.hidden && typeof toggleSceneToolbarMenu === 'function') {
                toggleSceneToolbarMenu('sceneBookmarksMenu', btn);
                renderSceneBookmarksMenu(nodeDom);
            }
        }

        function _ensureBookmarkHoverPin() {
            var pin = document.getElementById('pmBookmarkHoverPin');
            if (!pin) {
                pin = document.createElement('button');
                pin.id = 'pmBookmarkHoverPin';
                pin.type = 'button';
                pin.className = 'pm-bookmark-hover-pin';
                pin.hidden = true;
                pin.setAttribute('aria-label', 'Bookmark this paragraph');
                pin.title = 'Bookmark this paragraph';
                pin.innerHTML = '<svg width="11" height="14" viewBox="0 0 16 20" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round" aria-hidden="true"><path d="M2.5 1.5A1.5 1.5 0 0 1 4 1h8a1.5 1.5 0 0 1 1.5 1.5v16l-5.5-4.3L2.5 18.5V1.5z"/></svg>';
                pin.onmouseenter = function() { clearTimeout(_bmHoverTimer); };
                pin.onmouseleave = function(ev) {
                    var to = ev && ev.relatedTarget;
                    var track = document.getElementById('modalBody');
                    if (track && to && track.contains(to)) return;
                    _bmHoverTimer = setTimeout(_hideBookmarkHoverPin, 160);
                };
                pin.onclick = function(ev) {
                    ev.preventDefault();
                    ev.stopPropagation();
                    var target = _bmHoverBlock;
                    _hideBookmarkHoverPin();
                    if (target) addBookmarkAtBlock(target, '');
                };
            }
            var host = document.getElementById('sceneProseHost');
            if (host && pin.parentElement !== host) host.appendChild(pin);
            return pin;
        }

        function _hideBookmarkHoverPin() {
            clearTimeout(_bmHoverTimer);
            var pin = document.getElementById('pmBookmarkHoverPin');
            if (pin) pin.hidden = true;
            _bmHoverBlock = null;
        }

        function initSceneBookmarkAffordance(view) {
            if (!view || !view.dom) return;
            var host = document.getElementById('sceneProseHost');
            if (!host || !_bmCanMutate()) return;
            _ensureBookmarkHoverPin();
            if (_bmPositionObserver && _bmObservedHost !== host) {
                _bmPositionObserver.disconnect(); _bmPositionObserver.observe(host); _bmObservedHost = host;
            }
            var track = host.closest('.modal-body') || host;
            if (track.__bmAffordanceBound) return;
            track.__bmAffordanceBound = true;

            track.addEventListener('mousemove', function(e) {
                if (_pmEditMode || document.documentElement.dataset.view !== 'scene') {
                    _hideBookmarkHoverPin();
                    return;
                }
                if (e.target.closest && e.target.closest('.source-wrap-detail')) {
                    _hideBookmarkHoverPin(); return;
                }
                var liveHost = document.getElementById('sceneProseHost');
                var proseRoot = liveHost ? liveHost.querySelector('.ProseMirror') : null;
                var pin = document.getElementById('pmBookmarkHoverPin');
                if (!liveHost || !proseRoot || !pin) {
                    _hideBookmarkHoverPin();
                    return;
                }
                if (e.target === pin || pin.contains(e.target)) {
                    clearTimeout(_bmHoverTimer);
                    return;
                }
                var block = e.target && e.target.closest ? e.target.closest('.ProseMirror > :not(.pm-annotation):not(.ProseMirror-widget):not(.ProseMirror-gapcursor)') : null;
                if (!block) {
                    var hostRect = liveHost.getBoundingClientRect();
                    if (e.clientX >= hostRect.left - 84 && e.clientX <= hostRect.right + 28) {
                        var candidates = proseRoot.querySelectorAll(':scope > :not(.pm-annotation):not(.ProseMirror-widget):not(.ProseMirror-gapcursor)');
                        for (var i = 0; i < candidates.length; i++) {
                            var r = candidates[i].getBoundingClientRect();
                            if (e.clientY >= r.top - 6 && e.clientY <= r.bottom + 6) {
                                block = candidates[i];
                                break;
                            }
                        }
                    }
                }
                if (!block || !proseRoot.contains(block) || block.classList.contains('pm-annotation')) {
                    clearTimeout(_bmHoverTimer);
                    _bmHoverTimer = setTimeout(_hideBookmarkHoverPin, 140);
                    return;
                }
                var prev = block.previousElementSibling;
                if (prev && prev.classList && prev.classList.contains('pm-annotation-bookmark')) {
                    _hideBookmarkHoverPin();
                    return;
                }
                clearTimeout(_bmHoverTimer);
                _bmHoverBlock = block;
                if (!_bmAlignPinWithSource(pin, block)) pin.style.top = _bmBlockPinTopPx(block, liveHost) + 'px';
                pin.hidden = false;
            });

            track.addEventListener('mouseleave', function() {
                clearTimeout(_bmHoverTimer);
                _bmHoverTimer = setTimeout(_hideBookmarkHoverPin, 160);
            });
        }

        function clearSceneBookmarksUi() {
            _hideBookmarkHoverPin();
            if (_bmPositionObserver) _bmPositionObserver.disconnect();
            _bmObservedHost = null;
            _bmLastJumpIdx = -1;
            _bmLastJumpTop = null;
            _bmLastJumpAt = 0;
            var rail = document.getElementById('sceneBookmarkRail');
            if (rail) {
                rail.replaceChildren();
                rail.hidden = true;
            }
        }

        var _bmResizeRaf = 0;
        window.addEventListener('resize', function() {
            if (document.documentElement.dataset.view !== 'scene' || _bmResizeRaf) return;
            _bmResizeRaf = requestAnimationFrame(function() {
                _bmResizeRaf = 0;
                if (document.documentElement.dataset.view === 'scene') {
                    renderSceneBookmarkRail(collectSceneBookmarks());
                }
            });
        });
