// ── Reading Room: daily literature curator tab ──────────────────────
(function() {
    var _rrPollTimer = 0;
    var _rrLastData = null;
    var _rrCraftOffset = 0;
    var _rrCraftAnchorKey = '';
    var _rrCraftPane = 'working';
    var _rrLoading = false;
    var _rrSelectedDate = '';
    var _rrFilterKind = 'all';
    var _rrSavedIds = Object.create(null);
    var _rrSavedItems = [];
    var _rrSavedOpen = false;
    var _rrKbIndex = -1;
    var _rrVisibleCards = [];

    var READ_IDS_KEY = 'proseview-rr-read-ids';

    function _rrLoadReadMap() {
        try {
            var raw = localStorage.getItem(READ_IDS_KEY);
            var arr = raw ? JSON.parse(raw) : [];
            var map = Object.create(null);
            if (Array.isArray(arr)) {
                arr.forEach(function(id) { if (id) map[String(id)] = true; });
            }
            return map;
        } catch (e) {
            return Object.create(null);
        }
    }

    var _rrReadIds = _rrLoadReadMap();

    function _rrMarkRead(itemId) {
        var clean = String(itemId || '').trim();
        if (!clean) return;
        _rrReadIds[clean] = true;
        try {
            var keys = Object.keys(_rrReadIds).slice(-200);
            localStorage.setItem(READ_IDS_KEY, JSON.stringify(keys));
        } catch (e) {}
    }

    function _rrEl(tag, className, text) {
        var el = document.createElement(tag);
        if (className) el.className = className;
        if (text !== undefined && text !== null && text !== '') el.textContent = String(text);
        return el;
    }

    function _rrSafeHttpUrl(raw) {
        var url = String(raw || '').trim();
        if (!url) return '';
        if (/^https?:\/\//i.test(url)) return url;
        return '';
    }

    function _rrSafeImageUrl(raw) {
        var url = String(raw || '').trim();
        if (!url) return '';
        if (/^https:\/\//i.test(url)) return url;
        return '';
    }

    function _rrLink(text, url, className) {
        var safe = _rrSafeHttpUrl(url);
        if (!safe) return _rrEl('span', className || '', text);
        var a = _rrEl('a', className || '', text);
        a.href = safe;
        a.target = '_blank';
        a.rel = 'noopener noreferrer';
        return a;
    }

    function _rrBookmarkIcon(filled) {
        var svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
        svg.setAttribute('viewBox', '0 0 24 24');
        svg.setAttribute('width', '14');
        svg.setAttribute('height', '14');
        svg.setAttribute('fill', filled ? 'currentColor' : 'none');
        svg.setAttribute('stroke', 'currentColor');
        svg.setAttribute('stroke-width', '2');
        svg.setAttribute('stroke-linecap', 'round');
        svg.setAttribute('stroke-linejoin', 'round');
        svg.setAttribute('aria-hidden', 'true');
        var p = document.createElementNS('http://www.w3.org/2000/svg', 'path');
        p.setAttribute('d', 'M19 21l-7-5-7 5V5a2 2 0 0 1 2-2h10a2 2 0 0 1 2 2z');
        svg.appendChild(p);
        return svg;
    }

    function _rrRefreshIcon() {
        var svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
        svg.setAttribute('viewBox', '0 0 24 24');
        svg.setAttribute('width', '13');
        svg.setAttribute('height', '13');
        svg.setAttribute('fill', 'none');
        svg.setAttribute('stroke', 'currentColor');
        svg.setAttribute('stroke-width', '2.1');
        svg.setAttribute('stroke-linecap', 'round');
        svg.setAttribute('stroke-linejoin', 'round');
        svg.setAttribute('aria-hidden', 'true');
        var p1 = document.createElementNS('http://www.w3.org/2000/svg', 'path');
        p1.setAttribute('d', 'M21 12a9 9 0 1 1-3.2-6.9');
        var p2 = document.createElementNS('http://www.w3.org/2000/svg', 'polyline');
        p2.setAttribute('points', '21 3 21 8 16 8');
        svg.appendChild(p1);
        svg.appendChild(p2);
        return svg;
    }

    function _rrCapWord(str) {
        var s = String(str || '').trim();
        return s ? s.charAt(0).toUpperCase() + s.slice(1) : '';
    }

    function _rrSourceTintIndex(seed) {
        var str = String(seed || 'lr');
        var h = 0;
        for (var i = 0; i < str.length; i++) h = ((h * 31) + str.charCodeAt(i)) | 0;
        return Math.abs(h) % 6;
    }

    function _rrEstimateReadLabel(card) {
        if (!card) return '';
        if (card.read_minutes) return String(card.read_minutes) + ' min read';
        var kind = String(card.kind || '').toLowerCase();
        if (kind === 'essay' || kind === 'criticism') return '5 min read';
        if (kind === 'interview') return '6 min read';
        if (kind === 'review') return '4 min read';
        if (kind === 'translated') return '5 min read';
        if (kind === 'craft') return '4 min read';
        if (kind === 'news' || kind === 'business') return '2 min read';
        var wc = String(card.summary || '').trim().split(/\s+/).filter(Boolean).length;
        return (wc >= 40 ? '4 min read' : '3 min read');
    }

    function _rrFormatBuiltTime(iso) {
        if (!iso) return '';
        var d = new Date(iso);
        if (isNaN(d.getTime())) return '';
        try {
            return d.toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' });
        } catch (e) {
            return '';
        }
    }

    function _rrFormatIssueDate(dateStr) {
        if (!dateStr) return "Today's issue";
        var parts = String(dateStr).split('-');
        if (parts.length !== 3) return dateStr;
        var dt = new Date(Number(parts[0]), Number(parts[1]) - 1, Number(parts[2]));
        if (isNaN(dt.getTime())) return dateStr;
        try {
            return dt.toLocaleDateString([], { weekday: 'long', month: 'long', day: 'numeric', year: 'numeric' });
        } catch (e) {
            return dateStr;
        }
    }

    function _rrStopPoll() {
        if (_rrPollTimer) {
            clearTimeout(_rrPollTimer);
            _rrPollTimer = 0;
        }
    }

    function _rrCraftLanes() {
        var list = [];
        var guides = (typeof DISCUSS_CRAFT_LENSES !== 'undefined' && Array.isArray(DISCUSS_CRAFT_LENSES))
            ? DISCUSS_CRAFT_LENSES
            : [];
        guides.forEach(function(g) {
            var lanes = Array.isArray(g && g.lanes) ? g.lanes : [];
            lanes.forEach(function(lane) {
                list.push({
                    guideId: String(g.id || ''),
                    book: String(g.book || g.label || ''),
                    author: String(g.author || ''),
                    lane: lane || {},
                });
            });
        });
        return list;
    }

    function _rrResolveCraftEntry(tech) {
        var lanes = _rrCraftLanes();
        if (!lanes.length) return null;
        var key = tech ? (String(tech.guide_id || '') + ':' + String(tech.lane_id || '')) : '';
        if (key !== _rrCraftAnchorKey) {
            _rrCraftAnchorKey = key;
            _rrCraftOffset = 0;
        }
        var baseIdx = 0;
        if (tech && tech.guide_id && tech.lane_id) {
            for (var i = 0; i < lanes.length; i++) {
                if (lanes[i].guideId === tech.guide_id && String(lanes[i].lane.id || '') === String(tech.lane_id)) {
                    baseIdx = i;
                    break;
                }
            }
        }
        return lanes[(baseIdx + _rrCraftOffset) % lanes.length];
    }

    function _rrMonogramTile(card, compact) {
        var letter = String((card && card.monogram) || (card && card.source ? card.source.slice(0, 2) : 'LR')).toUpperCase();
        var tint = _rrSourceTintIndex((card && (card.source_id || card.source)) || letter);
        var cls = 'rr-monogram rr-tint-' + tint + (compact ? ' is-tile' : '');
        var box = _rrEl('div', cls, letter);
        box.setAttribute('aria-hidden', 'true');
        return box;
    }

    function _rrImageUrlForCard(card, locked) {
        var cachedName = !locked && card && card.cached_image ? String(card.cached_image).trim() : '';
        if (cachedName) return '/api/reading-room/image?file=' + encodeURIComponent(cachedName);
        return locked ? '' : _rrSafeImageUrl(card && card.image);
    }

    function _rrMediaNode(card, isLead, locked) {
        var imgUrl = _rrImageUrlForCard(card, locked);
        if (!imgUrl) return null;
        var wrap = _rrEl('div', 'rr-media' + (isLead ? ' is-lead' : ''));
        var img = document.createElement('img');
        img.className = 'rr-thumb' + (isLead ? ' is-lead' : '');
        img.src = imgUrl;
        img.alt = '';
        img.loading = 'lazy';
        img.decoding = 'async';
        img.setAttribute('referrerpolicy', 'no-referrer');
        img.addEventListener('load', function() { img.classList.add('is-loaded'); });
        if (img.complete) img.classList.add('is-loaded');
        img.addEventListener('error', function() {
            wrap.classList.add('is-fallback');
            wrap.innerHTML = '';
            wrap.appendChild(_rrMonogramTile(card, true));
        });
        wrap.appendChild(img);
        return wrap;
    }

    function _rrBadgesNode(card, compact) {
        var row = _rrEl('div', 'rr-badges');
        if (card.kind) row.appendChild(_rrEl('span', 'rr-badge rr-kind-badge', card.kind));
        if (card.subscriber) row.appendChild(_rrEl('span', 'rr-badge rr-sub-badge', 'Subscriber'));
        if (card.ai_publishing) row.appendChild(_rrEl('span', 'rr-badge rr-ai-badge', 'AI & publishing'));
        if (!compact && card.id && !_rrReadIds[String(card.id)]) {
            row.appendChild(_rrEl('span', 'rr-unread-dot', ''));
        }
        return row;
    }

    function _rrSyncSavedSet(savedIds) {
        _rrSavedIds = Object.create(null);
        (Array.isArray(savedIds) ? savedIds : []).forEach(function(id) {
            if (id) _rrSavedIds[String(id)] = true;
        });
    }

    function _rrToggleSaved(itemPayload, btn, onDone) {
        if (!itemPayload || !itemPayload.id || window.PROSEVIEW_STATIC) return;
        var id = String(itemPayload.id);
        var nextSaved = !_rrSavedIds[id];
        if (btn) btn.disabled = true;
        fetch('/api/reading-room/saved', {
            method: 'POST',
            headers: pvHeaders(),
            body: JSON.stringify({ id: id, saved: nextSaved }),
        })
            .then(function(r) { return r.ok ? r.json() : null; })
            .then(function(res) {
                if (btn) btn.disabled = false;
                if (!res || !res.ok) return;
                _rrSyncSavedSet(res.saved_ids);
                _rrSavedItems = Array.isArray(res.items) ? res.items : _rrSavedItems;
                var mount = document.getElementById('readingRoomContent');
                if (mount && _rrLastData) {
                    _rrLastData.saved_ids = res.saved_ids;
                    _rrRenderState(mount, _rrLastData);
                }
                if (typeof onDone === 'function') onDone(res);
            })
            .catch(function() { if (btn) btn.disabled = false; });
    }

    function _rrOpenReader(itemPayload, navList) {
        if (!itemPayload || !itemPayload.id || window.PROSEVIEW_STATIC) return;
        _rrMarkRead(itemPayload.id);

        var items = Array.isArray(navList) && navList.length ? navList : [itemPayload];
        var curIdx = -1;
        for (var k = 0; k < items.length; k++) {
            if (items[k] && String(items[k].id) === String(itemPayload.id)) { curIdx = k; break; }
        }
        if (curIdx < 0) { items = [itemPayload]; curIdx = 0; }

        var dlg = document.getElementById('rrReaderDialog');
        if (!dlg) {
            dlg = document.createElement('dialog');
            dlg.id = 'rrReaderDialog';
            dlg.className = 'ledger-dialog rr-reader-dialog';
            dlg.setAttribute('aria-labelledby', 'rrReaderTitle');
            document.body.appendChild(dlg);
        }
        dlg.innerHTML = '';
        try {
            var savedW = parseInt(localStorage.getItem('proseview-rr-reader-width') || '', 10);
            if (savedW >= 460 && savedW <= window.innerWidth * 0.96) {
                dlg.style.width = savedW + 'px';
            }
        } catch (e) {}

        var resizeHandle = _rrEl('div', 'rr-reader-resize');
        resizeHandle.setAttribute('role', 'separator');
        resizeHandle.setAttribute('aria-orientation', 'vertical');
        resizeHandle.setAttribute('aria-label', 'Resize reader width');
        resizeHandle.tabIndex = 0;
        resizeHandle.title = 'Drag edge or corner to resize · Double-click to reset width';
        var _applyReaderWidth = function(w, persist) {
            var minW = Math.min(460, Math.floor(window.innerWidth * 0.92));
            var maxW = Math.floor(window.innerWidth * 0.96);
            var clamped = Math.max(minW, Math.min(maxW, Math.round(w)));
            dlg.style.width = clamped + 'px';
            if (persist) {
                try { localStorage.setItem('proseview-rr-reader-width', String(clamped)); } catch (e) {}
            }
        };
        resizeHandle.addEventListener('pointerdown', function(ev) {
            ev.preventDefault();
            var rect = dlg.getBoundingClientRect();
            var startX = ev.clientX;
            var startW = rect.width;
            resizeHandle.classList.add('is-dragging');
            var onMove = function(mEv) {
                _applyReaderWidth(startW + (mEv.clientX - startX) * 2, false);
            };
            var onUp = function() {
                resizeHandle.classList.remove('is-dragging');
                document.removeEventListener('pointermove', onMove);
                document.removeEventListener('pointerup', onUp);
                _applyReaderWidth(dlg.getBoundingClientRect().width, true);
            };
            document.addEventListener('pointermove', onMove);
            document.addEventListener('pointerup', onUp);
        });
        resizeHandle.addEventListener('dblclick', function() {
            dlg.style.width = '';
            dlg.style.height = '';
            try { localStorage.removeItem('proseview-rr-reader-width'); } catch (e) {}
        });
        resizeHandle.addEventListener('keydown', function(ev) {
            if (ev.key !== 'ArrowLeft' && ev.key !== 'ArrowRight') return;
            ev.preventDefault();
            ev.stopPropagation();
            var step = (ev.shiftKey ? 80 : 32) * (ev.key === 'ArrowRight' ? 1 : -1);
            _applyReaderWidth(dlg.getBoundingClientRect().width + step, true);
        });
        dlg.appendChild(resizeHandle);

        var head = _rrEl('div', 'ledger-head rr-reader-head');
        var titleWrap = _rrEl('div', 'rr-reader-head-copy');
        var h2 = _rrEl('h2', 'rr-reader-title', itemPayload.title || 'Article');
        h2.id = 'rrReaderTitle';
        titleWrap.appendChild(h2);

        var metaEl = _rrEl('p', 'rr-meta');
        var _setMeta = function(readMins) {
            var bits = [
                itemPayload.source || '',
                itemPayload.author || '',
                itemPayload.published_at ? String(itemPayload.published_at).slice(0, 10) : '',
                readMins ? (String(readMins) + ' min read') : '',
            ].filter(Boolean);
            metaEl.textContent = bits.join(' · ');
        };
        _setMeta('');
        titleWrap.appendChild(metaEl);
        head.appendChild(titleWrap);

        var headTools = _rrEl('div', 'rr-reader-tools');
        if (items.length > 1) {
            var prevBtn = _rrEl('button', 'rr-action-btn rr-reader-nav-btn', '←');
            prevBtn.type = 'button';
            prevBtn.title = 'Previous item';
            prevBtn.disabled = curIdx <= 0;
            prevBtn.setAttribute('aria-label', 'Previous item');
            prevBtn.addEventListener('click', function() { if (curIdx > 0) _rrOpenReader(items[curIdx - 1], items); });
            headTools.appendChild(prevBtn);

            var nextBtn = _rrEl('button', 'rr-action-btn rr-reader-nav-btn', '→');
            nextBtn.type = 'button';
            nextBtn.title = 'Next item';
            nextBtn.disabled = curIdx >= items.length - 1;
            nextBtn.setAttribute('aria-label', 'Next item');
            nextBtn.addEventListener('click', function() { if (curIdx < items.length - 1) _rrOpenReader(items[curIdx + 1], items); });
            headTools.appendChild(nextBtn);
        }

        var isSavedNow = !!_rrSavedIds[String(itemPayload.id)];
        var readerSaveBtn = _rrEl('button', 'rr-action-btn rr-save-btn' + (isSavedNow ? ' is-saved' : ''), isSavedNow ? 'Saved' : 'Save');
        readerSaveBtn.type = 'button';
        readerSaveBtn.setAttribute('aria-pressed', isSavedNow ? 'true' : 'false');
        readerSaveBtn.addEventListener('click', function() {
            _rrToggleSaved(itemPayload, readerSaveBtn, function() {
                var nowSaved = !!_rrSavedIds[String(itemPayload.id)];
                readerSaveBtn.classList.toggle('is-saved', nowSaved);
                readerSaveBtn.textContent = nowSaved ? 'Saved' : 'Save';
                readerSaveBtn.setAttribute('aria-pressed', nowSaved ? 'true' : 'false');
            });
        });
        headTools.appendChild(readerSaveBtn);

        var st = _rrLastData || {};
        if (st.tools_off_discuss && !st.locked && typeof openReadingRoomDiscuss === 'function') {
            var readerDiscBtn = _rrEl('button', 'rr-action-btn rr-discuss-btn', 'Discuss');
            readerDiscBtn.type = 'button';
            readerDiscBtn.addEventListener('click', function() {
                dlg.close();
                openReadingRoomDiscuss(itemPayload, document.getElementById('readingRoomContent') || readerDiscBtn);
            });
            headTools.appendChild(readerDiscBtn);
        }

        if (itemPayload.url) {
            var extLink = _rrLink('Open ↗', itemPayload.url, 'rr-action-btn rr-reader-ext');
            headTools.appendChild(extLink);
        }

        var close = _rrEl('button', 'ledger-close', '×');
        close.id = 'rrReaderClose';
        close.type = 'button';
        close.setAttribute('aria-label', 'Close reader');
        close.addEventListener('click', function() { dlg.close(); });
        headTools.appendChild(close);
        head.appendChild(headTools);
        dlg.appendChild(head);

        var body = _rrEl('div', 'rr-reader-body');
        body.appendChild(_rrEl('p', 'rr-reader-loading', 'Loading article…'));
        dlg.appendChild(body);

        dlg.onkeydown = function(ev) {
            if (ev.target === resizeHandle) return;
            if (ev.key === 'ArrowLeft' && curIdx > 0) {
                ev.preventDefault();
                _rrOpenReader(items[curIdx - 1], items);
            } else if (ev.key === 'ArrowRight' && curIdx < items.length - 1) {
                ev.preventDefault();
                _rrOpenReader(items[curIdx + 1], items);
            }
        };

        if (!dlg.open) dlg.showModal();

        var mount = document.getElementById('readingRoomContent');
        if (mount && _rrLastData) _rrRenderState(mount, _rrLastData);

        if (itemPayload.subscriber) {
            body.innerHTML = '';
            body.appendChild(_rrEl('p', 'rr-empty-note', 'Subscriber-only article — preview available below.'));
            if (itemPayload.summary) body.appendChild(_rrEl('p', 'rr-reader-para', itemPayload.summary));
            if (itemPayload.url) {
                var subFoot = _rrEl('p', 'rr-reader-foot');
                subFoot.appendChild(_rrLink('Open original article ↗', itemPayload.url, 'rr-article-link'));
                body.appendChild(subFoot);
            }
            return;
        }

        fetch('/api/reading-room/article', {
            method: 'POST',
            headers: pvHeaders(),
            body: JSON.stringify({ id: String(itemPayload.id) }),
        })
            .then(function(r) {
                return r.json().catch(function() { return {}; }).then(function(res) {
                    return { ok: r.ok, res: res };
                });
            })
            .then(function(outcome) {
                body.innerHTML = '';
                var res = outcome.res || {};
                if (!outcome.ok || !res.ok) {
                    body.appendChild(_rrEl('p', 'rr-empty-note', res.error || 'Could not load article text.'));
                    var extUrl = res.url || itemPayload.url;
                    if (extUrl) {
                        var extP = _rrEl('p', '');
                        extP.appendChild(_rrLink('Open in browser ↗', extUrl, 'rr-article-link'));
                        body.appendChild(extP);
                    }
                    return;
                }
                if (res.title) h2.textContent = res.title;
                var paras = Array.isArray(res.paragraphs) ? res.paragraphs : [];
                var wordCount = paras.reduce(function(acc, p) {
                    return acc + String(p || '').trim().split(/\s+/).filter(Boolean).length;
                }, 0);
                if (wordCount > 0) _setMeta(Math.max(1, Math.round(wordCount / 220)));

                if (!paras.length) {
                    body.appendChild(_rrEl('p', 'rr-empty-note', 'No readable paragraphs extracted.'));
                } else {
                    paras.forEach(function(pText) {
                        body.appendChild(_rrEl('p', 'rr-reader-para', pText));
                    });
                }
                if (res.url || itemPayload.url) {
                    var foot = _rrEl('p', 'rr-reader-foot');
                    foot.appendChild(_rrLink('Open original article ↗', res.url || itemPayload.url, 'rr-article-link'));
                    body.appendChild(foot);
                }
            })
            .catch(function() {
                body.innerHTML = '';
                body.appendChild(_rrEl('p', 'rr-empty-note', 'Could not load article right now.'));
                if (itemPayload.url) {
                    var p = _rrEl('p', '');
                    p.appendChild(_rrLink('Open in browser ↗', itemPayload.url, 'rr-article-link'));
                    body.appendChild(p);
                }
            });
    }

    function _rrCardActionsRow(itemPayload, opts, state, navList) {
        if (!itemPayload || window.PROSEVIEW_STATIC) return null;
        var st = state || _rrLastData || {};
        var locked = !!st.locked;
        var canRead = !!(opts && opts.canRead && !itemPayload.subscriber && itemPayload.url && !locked);
        var canSave = !!(opts && opts.canSave && itemPayload.id);
        var canDiscuss = !!(opts && opts.canDiscuss !== false && st.tools_off_discuss && !locked && typeof openReadingRoomDiscuss === 'function');
        if (!canRead && !canSave && !canDiscuss) return null;

        var row = _rrEl('div', 'rr-card-actions' + (opts && opts.compact ? ' is-compact' : ''));
        if (canRead && !(opts && opts.iconSaveOnly)) {
            var readBtn = _rrEl('button', 'rr-action-btn rr-read-btn', 'Read here');
            readBtn.type = 'button';
            readBtn.addEventListener('click', function() { _rrOpenReader(itemPayload, navList); });
            row.appendChild(readBtn);
        }
        if (canSave) {
            var isSaved = !!_rrSavedIds[String(itemPayload.id)];
            var iconOnly = !!(opts && opts.iconSaveOnly);
            var saveBtn = _rrEl(
                'button',
                'rr-action-btn rr-save-btn' + (isSaved ? ' is-saved' : '') + (iconOnly ? ' is-icon' : ''),
                iconOnly ? '' : (isSaved ? 'Saved' : 'Save')
            );
            saveBtn.type = 'button';
            saveBtn.setAttribute('aria-pressed', isSaved ? 'true' : 'false');
            saveBtn.setAttribute('aria-label', isSaved ? 'Remove bookmark' : 'Save item');
            saveBtn.title = isSaved ? 'Saved (click to remove)' : 'Save for later';
            if (iconOnly) saveBtn.appendChild(_rrBookmarkIcon(isSaved));
            saveBtn.addEventListener('click', function(ev) {
                ev.stopPropagation();
                _rrToggleSaved(itemPayload, saveBtn);
            });
            row.appendChild(saveBtn);
        }
        if (canDiscuss && !(opts && opts.iconSaveOnly)) {
            var discBtn = _rrEl('button', 'rr-action-btn rr-discuss-btn', 'Discuss');
            discBtn.type = 'button';
            discBtn.title = 'Discuss with Claude (no access to your book)';
            discBtn.addEventListener('click', function(ev) {
                ev.stopPropagation();
                openReadingRoomDiscuss(itemPayload, discBtn);
            });
            row.appendChild(discBtn);
        }
        return row;
    }

    function _rrArticleCard(card, isLead, locked, navList) {
        var imgUrl = _rrImageUrlForCard(card, locked);
        var hasPhoto = !!imgUrl;
        var cls = (isLead ? 'card rr-lead-card' : 'card rr-pick-card') +
            (hasPhoto ? '' : ' is-no-media') +
            (card.id && _rrReadIds[String(card.id)] ? ' is-read' : '');
        var article = _rrEl('article', cls);
        if (card.id) article.dataset.rrItemId = String(card.id);

        if (isLead && hasPhoto) {
            article.appendChild(_rrMediaNode(card, true, locked));
        } else if (!isLead && hasPhoto) {
            article.appendChild(_rrMediaNode(card, false, locked));
        }

        var body = _rrEl('div', 'rr-card-body');
        var topRow = _rrEl('div', 'rr-card-top');
        if (!hasPhoto) topRow.appendChild(_rrMonogramTile(card, true));
        var topMain = _rrEl('div', 'rr-card-top-main');
        topMain.appendChild(_rrBadgesNode(card, isLead));

        var h = _rrEl(isLead ? 'h2' : 'h3', isLead ? 'rr-lead-title' : 'rr-pick-title');
        var titleLink = _rrLink(card.title || 'Untitled', card.url, 'rr-article-link');
        if (!isLead && !card.subscriber && card.id && !locked && !window.PROSEVIEW_STATIC) {
            titleLink.addEventListener('click', function(ev) {
                if (ev.metaKey || ev.ctrlKey || ev.shiftKey || ev.altKey) return;
                ev.preventDefault();
                _rrOpenReader(card, navList);
            });
        } else if (card.id) {
            titleLink.addEventListener('click', function() { _rrMarkRead(card.id); });
        }
        h.appendChild(titleLink);
        topMain.appendChild(h);
        topRow.appendChild(topMain);
        body.appendChild(topRow);

        var readLabel = _rrEstimateReadLabel(card);
        var metaParts = [card.source || ''];
        if (isLead && card.author) metaParts.push(card.author);
        if (card.published_at) {
            var day = String(card.published_at).slice(0, 10);
            if (day) metaParts.push(day);
        }
        if (readLabel) metaParts.push(readLabel);
        body.appendChild(_rrEl('p', 'rr-meta', metaParts.filter(Boolean).join(' · ')));

        if (card.summary) {
            body.appendChild(_rrEl('p', 'rr-summary', card.summary));
        }
        if (card.reason) {
            var note = _rrEl('p', 'rr-reason');
            note.appendChild(_rrEl('span', 'rr-reason-label', "Curator's note: "));
            note.appendChild(document.createTextNode(card.reason));
            body.appendChild(note);
        }
        var siblings = Array.isArray(card.also_in) ? card.also_in : [];
        if (siblings.length) {
            var also = _rrEl('p', 'rr-also-in', 'Also in ');
            siblings.forEach(function(sib, idx) {
                if (!sib || !sib.source) return;
                if (idx > 0) also.appendChild(document.createTextNode(', '));
                also.appendChild(_rrLink(sib.source, sib.url, 'rr-also-link'));
            });
            body.appendChild(also);
        }

        if (isLead) {
            var leadActions = _rrCardActionsRow(card, { canRead: true, canSave: true, canDiscuss: true }, _rrLastData, navList);
            if (leadActions) body.appendChild(leadActions);
        } else {
            var pickFoot = _rrEl('div', 'rr-pick-footer');
            var openCue = !card.subscriber && card.id && !locked && !window.PROSEVIEW_STATIC
                ? _rrEl('span', 'rr-pick-open-cue', 'Open reader →')
                : _rrEl('span', 'rr-pick-open-cue', card.subscriber ? 'Subscriber ↗' : '');
            pickFoot.appendChild(openCue);
            var pickSave = _rrCardActionsRow(card, { canRead: false, canSave: true, canDiscuss: false, iconSaveOnly: true, compact: true }, _rrLastData, navList);
            if (pickSave) pickFoot.appendChild(pickSave);
            body.appendChild(pickFoot);

            article.classList.add('is-clickable');
            article.addEventListener('click', function(ev) {
                if (ev.target && ev.target.closest && ev.target.closest('a, button')) return;
                if (!card.subscriber && card.id && !locked && !window.PROSEVIEW_STATIC) {
                    _rrOpenReader(card, navList);
                } else if (card.url) {
                    _rrMarkRead(card.id);
                    window.open(_rrSafeHttpUrl(card.url), '_blank', 'noopener,noreferrer');
                }
            });
        }

        article.appendChild(body);
        return article;
    }

    function _rrRenderCraftCard(container, state) {
        container.innerHTML = '';
        var issue = (state && state.issue) || {};
        var entry = _rrResolveCraftEntry(issue.craft_technique);
        if (!entry) {
            container.hidden = true;
            return;
        }
        container.hidden = false;
        var lane = entry.lane || {};

        var head = _rrEl('div', 'rr-companion-head');
        var headCopy = _rrEl('div', 'rr-companion-head-copy');
        headCopy.appendChild(_rrEl('p', 'rr-section-eyebrow', 'Craft technique of the day'));
        headCopy.appendChild(_rrEl('h3', 'rr-companion-title', lane.title || lane.tab || 'Craft technique'));

        var lens = _rrEl('p', 'rr-craft-lens');
        lens.appendChild(document.createTextNode('Lens: '));
        if (entry.book) lens.appendChild(_rrEl('em', '', entry.book));
        if (entry.author) lens.appendChild(document.createTextNode((entry.book ? ', ' : '') + entry.author));
        headCopy.appendChild(lens);
        head.appendChild(headCopy);

        var headActions = _rrEl('div', 'rr-craft-actions');
        var another = _rrEl('button', 'reentry-icon-btn rr-another-btn', '↻ Another');
        another.type = 'button';
        another.title = 'Cycle to the next reviewed craft technique';
        another.addEventListener('click', function() {
            _rrCraftOffset += 1;
            _rrRenderCraftCard(container, state);
        });
        headActions.appendChild(another);
        head.appendChild(headActions);
        container.appendChild(head);

        if (lane.brief) {
            container.appendChild(_rrEl('p', 'rr-craft-brief', lane.brief));
        }

        if (lane.flat || lane.working) {
            var switcher = _rrEl('div', 'rr-craft-switch');
            var panes = _rrEl('div', 'rr-craft-switch-tabs');
            panes.setAttribute('role', 'tablist');
            var activePane = _rrCraftPane;
            if (activePane === 'flat' && !lane.flat) activePane = 'working';
            if (activePane === 'working' && !lane.working) activePane = 'flat';

            var paneBody = _rrEl('div', 'rr-craft-switch-body');
            var _drawPane = function() {
                panes.innerHTML = '';
                paneBody.innerHTML = '';
                [['working', 'Working', lane.working], ['flat', 'Flat', lane.flat]].forEach(function(item) {
                    var key = item[0], label = item[1], txt = item[2];
                    if (!txt) return;
                    var isSel = activePane === key;
                    var tab = _rrEl('button', 'rr-craft-tab' + (isSel ? ' is-active' : ''), label);
                    tab.type = 'button';
                    tab.setAttribute('role', 'tab');
                    tab.setAttribute('aria-selected', isSel ? 'true' : 'false');
                    tab.addEventListener('click', function() {
                        activePane = key;
                        _rrCraftPane = key;
                        _drawPane();
                    });
                    panes.appendChild(tab);
                });
                var shownText = activePane === 'flat' ? lane.flat : lane.working;
                paneBody.className = 'rr-craft-switch-body ' + (activePane === 'flat' ? 'is-flat' : 'is-working');
                paneBody.appendChild(_rrEl('p', '', shownText || ''));
            };
            _drawPane();
            switcher.appendChild(panes);
            switcher.appendChild(paneBody);
            container.appendChild(switcher);
        }

        if (state && state.can_discuss && state.hero_scene && !state.locked && !window.PROSEVIEW_STATIC && typeof openDiscuss === 'function') {
            var footer = _rrEl('div', 'rr-craft-footer');
            var _openOnScene = function(scenePath, triggerEl) {
                var prompt =
                    'Craft technique: ' + String(lane.title || lane.tab || '') +
                    (entry.book ? ' (' + entry.book + (entry.author ? ', ' + entry.author : '') + ')' : '') +
                    '\n' +
                    (lane.tryIt ? 'Prompt: ' + lane.tryIt + '\n' : '') +
                    '\nHow could I apply this technique to this scene? Point to 1–2 concrete spots.';
                openDiscuss(triggerEl, {
                    document: { kind: 'scene', path: scenePath },
                    prefill: prompt,
                    prefillMode: 'append',
                });
            };

            var _dedupSceneLabel = function(chapter, title) {
                var ch = String(chapter || '').trim();
                var tt = String(title || '').trim();
                if (!tt) return ch;
                if (!ch) return tt;
                var chLow = ch.toLowerCase();
                var ttLow = tt.toLowerCase();
                if (chLow === ttLow || chLow.indexOf(ttLow) >= 0) return ch;
                if (ttLow.indexOf(chLow) >= 0) return tt;
                return ch + ' · ' + tt;
            };

            var sceneList = [];
            var allPaths = (typeof paths !== 'undefined' && Array.isArray(paths)) ? paths : [];
            var metaMap = (typeof meta !== 'undefined' && meta && typeof meta === 'object') ? meta : {};
            var _labelFor = function(p) {
                var m = metaMap[p];
                if (m && (m.title || m.chapter)) return _dedupSceneLabel(m.chapter, m.title);
                return String(p || '').split('/').pop().replace(/\.md$/i, '');
            };
            sceneList.push({ path: state.hero_scene, label: _labelFor(state.hero_scene), hero: true });
            allPaths.forEach(function(p) {
                if (p && p !== state.hero_scene) {
                    sceneList.push({ path: p, label: _labelFor(p), hero: false });
                }
            });

            var splitWrap = _rrEl('div', 'rr-try-scene-wrap');
            var btn = _rrEl('button', 'reentry-catchup-btn rr-try-scene-btn', 'Try on ' + _labelFor(state.hero_scene));
            btn.type = 'button';
            btn.addEventListener('click', function() { _openOnScene(state.hero_scene, btn); });
            splitWrap.appendChild(btn);

            if (sceneList.length > 1) {
                var toggle = _rrEl('button', 'reentry-catchup-btn rr-scene-picker-toggle', '▾');
                toggle.type = 'button';
                toggle.setAttribute('aria-label', 'Choose another scene');
                toggle.setAttribute('aria-haspopup', 'menu');
                toggle.setAttribute('aria-expanded', 'false');

                var menu = _rrEl('div', 'rr-scene-menu');
                menu.setAttribute('role', 'menu');
                menu.hidden = true;

                var filterInput = document.createElement('input');
                filterInput.type = 'search';
                filterInput.className = 'rr-scene-filter';
                filterInput.placeholder = 'Filter scenes…';
                filterInput.setAttribute('aria-label', 'Filter scenes');
                menu.appendChild(filterInput);

                var optsWrap = _rrEl('div', 'rr-scene-options');
                menu.appendChild(optsWrap);

                var _renderMenuOptions = function(q) {
                    optsWrap.innerHTML = '';
                    var needle = String(q || '').trim().toLowerCase();
                    var matches = sceneList.filter(function(item) {
                        return !needle || item.label.toLowerCase().indexOf(needle) >= 0 || item.path.toLowerCase().indexOf(needle) >= 0;
                    });
                    if (!matches.length) {
                        optsWrap.appendChild(_rrEl('p', 'rr-scene-empty', 'No matching scenes'));
                        return;
                    }
                    matches.forEach(function(item) {
                        var opt = _rrEl('button', 'rr-scene-option' + (item.hero ? ' is-hero' : ''), item.label);
                        opt.type = 'button';
                        opt.setAttribute('role', 'menuitem');
                        opt.dataset.scenePath = item.path;
                        if (item.hero) opt.appendChild(_rrEl('span', 'rr-scene-tag', 'Last scene'));
                        opt.addEventListener('click', function() {
                            _closeMenu();
                            _openOnScene(item.path, btn);
                        });
                        optsWrap.appendChild(opt);
                    });
                };

                var _outsideClick = function(ev) {
                    if (!splitWrap.contains(ev.target)) _closeMenu();
                };
                var _closeMenu = function() {
                    if (menu.hidden) return;
                    menu.hidden = true;
                    toggle.setAttribute('aria-expanded', 'false');
                    document.removeEventListener('click', _outsideClick, true);
                };
                var _openMenu = function() {
                    filterInput.value = '';
                    _renderMenuOptions('');
                    menu.hidden = false;
                    toggle.setAttribute('aria-expanded', 'true');
                    document.addEventListener('click', _outsideClick, true);
                    setTimeout(function() { filterInput.focus(); }, 0);
                };

                toggle.addEventListener('click', function(ev) {
                    ev.stopPropagation();
                    if (menu.hidden) _openMenu(); else _closeMenu();
                });
                filterInput.addEventListener('input', function() {
                    _renderMenuOptions(filterInput.value);
                });
                menu.addEventListener('keydown', function(ev) {
                    var items = Array.prototype.slice.call(optsWrap.querySelectorAll('.rr-scene-option'));
                    if (ev.key === 'Escape') {
                        ev.preventDefault();
                        _closeMenu();
                        toggle.focus();
                        return;
                    }
                    if (!items.length) return;
                    var idx = items.indexOf(document.activeElement);
                    if (ev.key === 'ArrowDown') {
                        ev.preventDefault();
                        items[idx < 0 ? 0 : Math.min(items.length - 1, idx + 1)].focus();
                    } else if (ev.key === 'ArrowUp') {
                        ev.preventDefault();
                        if (idx <= 0) filterInput.focus();
                        else items[idx - 1].focus();
                    } else if (ev.key === 'Enter' && document.activeElement === filterInput) {
                        ev.preventDefault();
                        items[0].click();
                    }
                });

                splitWrap.appendChild(toggle);
                splitWrap.appendChild(menu);
            }

            footer.appendChild(splitWrap);
            container.appendChild(footer);
        }

        var famousList = Array.isArray(lane.famousExamples) ? lane.famousExamples : [];
        var anotherEx = lane.anotherExample;
        var hasMore = Boolean(lane.why || lane.tryIt || famousList.length || (anotherEx && anotherEx.text));
        if (hasMore) {
            var moreBox = document.createElement('details');
            moreBox.className = 'rr-craft-more';
            var moreSummary = document.createElement('summary');
            moreSummary.className = 'rr-craft-more-summary';
            moreSummary.textContent = famousList.length
                ? ('Why it works & examples from famous books (' + famousList.length + ')')
                : 'Why it works & more examples';
            moreBox.appendChild(moreSummary);

            var moreBody = _rrEl('div', 'rr-craft-more-body');
            if (lane.why) {
                var whyRow = _rrEl('p', 'rr-craft-detail');
                whyRow.appendChild(_rrEl('strong', '', 'Why it works: '));
                whyRow.appendChild(document.createTextNode(lane.why));
                moreBody.appendChild(whyRow);
            }
            if (lane.tryIt) {
                var tryRow = _rrEl('p', 'rr-craft-detail');
                tryRow.appendChild(_rrEl('strong', '', 'When to reach for it: '));
                tryRow.appendChild(document.createTextNode(lane.tryIt));
                moreBody.appendChild(tryRow);
            }

            if (famousList.length) {
                var famousBox = _rrEl('div', 'rr-famous-examples');
                famousBox.appendChild(_rrEl('span', 'rr-illustration-pill', 'From famous books'));
                famousList.forEach(function(item) {
                    if (!item || (!item.scene && !item.quote)) return;
                    var row = _rrEl('div', 'rr-famous-item');
                    if (item.book || item.author) {
                        var cite = _rrEl('p', 'rr-famous-cite');
                        if (item.book) cite.appendChild(_rrEl('em', '', item.book));
                        if (item.author) cite.appendChild(document.createTextNode((item.book ? ' — ' : '') + item.author));
                        row.appendChild(cite);
                    }
                    if (item.subtitle) {
                        row.appendChild(_rrEl('p', 'rr-famous-subtitle', item.subtitle));
                    }
                    if (item.scene) {
                        row.appendChild(_rrEl('p', 'rr-famous-scene', item.scene));
                    }
                    if (item.quote) {
                        var qRaw = String(item.quote).trim();
                        var wrapped = (/^[“"]/.test(qRaw) || /[”"]$/.test(qRaw)) ? qRaw : ('“' + qRaw + '”');
                        var qCard = _rrEl('figure', 'rr-quote-block rr-famous-quote-card');
                        var qBlock = _rrEl('blockquote', 'rr-quote-text rr-famous-quote');
                        wrapped.split('\n').forEach(function(line) {
                            var trimmed = line.trim();
                            if (trimmed) qBlock.appendChild(_rrEl('p', 'rr-famous-quote-line', trimmed));
                        });
                        qCard.appendChild(qBlock);
                        if (item.book || item.url) {
                            var qCap = _rrEl('figcaption', 'rr-quote-caption');
                            var attribText = item.book ? ('— ' + item.book + (item.subtitle ? ', ' + item.subtitle : '')) : '';
                            if (attribText) qCap.appendChild(document.createTextNode(attribText + (item.url ? ' · ' : '')));
                            if (item.url) {
                                var linkEl = _rrLink('Read complete passage ↗', item.url, 'rr-famous-link');
                                if (linkEl) qCap.appendChild(linkEl);
                            }
                            qCard.appendChild(qCap);
                        }
                        row.appendChild(qCard);
                    }
                    var howText = item.how || item.why;
                    if (howText) {
                        var howP = _rrEl('p', 'rr-famous-how');
                        howP.appendChild(_rrEl('strong', 'rr-famous-how-label', 'How it uses the technique: '));
                        howP.appendChild(document.createTextNode(howText));
                        row.appendChild(howP);
                    }
                    famousBox.appendChild(row);
                });
                moreBody.appendChild(famousBox);
            }

            if (anotherEx && anotherEx.text) {
                var exBox = _rrEl('div', 'rr-another-example');
                exBox.appendChild(_rrEl('span', 'rr-illustration-pill', 'Another illustration'));
                var exRaw = String(anotherEx.text).trim();
                var exWrapped = (/^[“"]/.test(exRaw) || /[”"]$/.test(exRaw)) ? exRaw : ('“' + exRaw + '”');
                var exQuote = _rrEl('figure', 'rr-quote-block rr-another-example-quote');
                exQuote.appendChild(_rrEl('blockquote', 'rr-quote-text rr-another-example-text', exWrapped));
                if (anotherEx.title) {
                    exQuote.appendChild(_rrEl('figcaption', 'rr-quote-caption', '— ' + anotherEx.title));
                }
                exBox.appendChild(exQuote);
                if (anotherEx.why) exBox.appendChild(_rrEl('p', 'rr-another-example-why', anotherEx.why));
                moreBody.appendChild(exBox);
            }

            moreBox.appendChild(moreBody);
            container.appendChild(moreBox);
        }
    }

    function _rrRenderWriterAndQuote(cardData, quoteData, locked) {
        var card = _rrEl('section', 'card rr-writer-quote-card');
        var head = _rrEl('div', 'rr-companion-head');
        head.appendChild(_rrEl('p', 'rr-section-eyebrow', 'Writer & quote of the day'));
        if (cardData) {
            var wItemHeader = {
                id: 'writer:' + String(cardData.title || cardData.name || 'today'),
                kind: 'writer',
                title: cardData.name || cardData.title || 'Writer of the day',
                source: 'Wikipedia',
                url: cardData.page_url || '',
                summary: cardData.description || '',
                facts: cardData.facts || [],
            };
            var wSave = _rrCardActionsRow(wItemHeader, { canRead: false, canSave: true, canDiscuss: false, iconSaveOnly: true, compact: true }, _rrLastData);
            if (wSave) head.appendChild(wSave);
        }
        card.appendChild(head);

        if (cardData) {
            var body = _rrEl('div', 'reentry-writer-body rr-writer-body');
            if (cardData.image && cardData.image.url && !locked) {
                var img = document.createElement('img');
                img.className = 'reentry-writer-portrait';
                img.width = 76;
                img.height = 94;
                img.src = cardData.image.url;
                img.alt = 'Portrait of ' + (cardData.name || 'writer');
                img.loading = 'lazy';
                img.decoding = 'async';
                img.addEventListener('error', function() {
                    var initials = String(cardData.name || '?').split(/\s+/).filter(Boolean)
                        .map(function(w) { return w.charAt(0); }).slice(0, 2).join('').toUpperCase();
                    var mono = _rrEl('div', 'reentry-writer-portrait is-monogram', initials);
                    img.replaceWith(mono);
                });
                body.appendChild(img);
            }

            var text = _rrEl('div', 'reentry-writer-text');
            text.appendChild(_rrEl('h3', 'rr-companion-title', cardData.name || 'Writer of the day'));
            if (cardData.description) text.appendChild(_rrEl('p', 'reentry-writer-desc', cardData.description));

            var facts = Array.isArray(cardData.facts) ? cardData.facts : [];
            if (facts.length) {
                var ul = _rrEl('ul', 'reentry-writer-facts');
                var firstFact = facts[0];
                if (firstFact && firstFact.text) {
                    var li0 = _rrEl('li', '');
                    if (firstFact.label) li0.appendChild(_rrEl('strong', '', firstFact.label + ': '));
                    li0.appendChild(document.createTextNode(firstFact.text));
                    ul.appendChild(li0);
                }
                text.appendChild(ul);
                if (facts.length > 1) {
                    var moreFacts = document.createElement('details');
                    moreFacts.className = 'rr-facts-more';
                    moreFacts.appendChild(_rrEl('summary', '', 'More facts (' + (facts.length - 1) + ')'));
                    var ulRest = _rrEl('ul', 'reentry-writer-facts');
                    facts.slice(1).forEach(function(fact) {
                        if (!fact || !fact.text) return;
                        var li = _rrEl('li', '');
                        if (fact.label) li.appendChild(_rrEl('strong', '', fact.label + ': '));
                        li.appendChild(document.createTextNode(fact.text));
                        ulRest.appendChild(li);
                    });
                    moreFacts.appendChild(ulRest);
                    text.appendChild(moreFacts);
                }
            }

            var credit = _rrEl('p', 'reentry-writer-credit');
            var bits = [];
            if (cardData.image && (cardData.image.credit || cardData.image.license)) {
                bits.push('Photo: ' + [cardData.image.credit, cardData.image.license].filter(Boolean).join(', '));
            }
            if (bits.length) credit.appendChild(document.createTextNode(bits.join('') + ' · '));
            if (cardData.page_url) {
                credit.appendChild(_rrLink('Wikipedia', cardData.page_url));
            }
            text.appendChild(credit);
            body.appendChild(text);
            card.appendChild(body);
        }

        if (quoteData && quoteData.text) {
            var qBox = _rrEl('figure', 'rr-quote-block');
            var bq = _rrEl('blockquote', 'rr-quote-text rr-writer-pullquote', '“' + quoteData.text + '”');
            qBox.appendChild(bq);
            var cap = _rrEl('figcaption', 'rr-quote-caption');
            var attrib = [];
            if (quoteData.source) {
                attrib.push(quoteData.speaker_kind === 'work' ? ('from ' + quoteData.source) : quoteData.source);
            }
            if (attrib.length) cap.appendChild(document.createTextNode('— ' + attrib.join('') + ' · '));
            if (quoteData.url) cap.appendChild(_rrLink('Wikiquote', quoteData.url));
            var st = _rrLastData || {};
            if (st.tools_off_discuss && !st.locked && typeof openReadingRoomDiscuss === 'function') {
                cap.appendChild(document.createTextNode(' · '));
                var qLinkBtn = _rrEl('button', 'rr-inline-discuss-btn', 'Discuss');
                qLinkBtn.type = 'button';
                qLinkBtn.addEventListener('click', function() {
                    openReadingRoomDiscuss({
                        id: 'quote:' + String((cardData && cardData.title) || 'today'),
                        kind: 'quote',
                        title: (cardData && cardData.name ? cardData.name + ' quote' : 'Quote of the day'),
                        source: quoteData.source || 'Wikiquote',
                        url: quoteData.url || '',
                        summary: quoteData.text,
                    }, qLinkBtn);
                });
                cap.appendChild(qLinkBtn);
            }
            qBox.appendChild(cap);
            card.appendChild(qBox);
        }

        if (!cardData && !(quoteData && quoteData.text)) {
            card.appendChild(_rrEl('p', 'rr-empty-note', 'Writer profile will appear once today’s issue finishes building.'));
        }
        return card;
    }

    function _rrOtdKindLabel(kind) {
        if (kind === 'birth') return 'Born';
        if (kind === 'death') return 'Died';
        if (kind === 'event') return 'Event';
        return '';
    }

    function _rrRenderOnThisDay(events, locked) {
        var card = _rrEl('section', 'card rr-otd-card');
        card.appendChild(_rrEl('p', 'rr-section-eyebrow', 'On this day in literature'));
        var rows = Array.isArray(events) ? events : [];
        if (!rows.length) {
            card.appendChild(_rrEl('p', 'rr-empty-note', 'No literary calendar entries cached yet for today.'));
            return card;
        }
        var ul = _rrEl('ul', 'rr-otd-list');
        rows.forEach(function(ev) {
            if (!ev || !ev.text) return;
            var li = _rrEl('li', 'rr-otd-item');
            var mediaWrap = _rrEl('div', 'rr-otd-media');
            var cachedName = !locked && ev.cached_image ? String(ev.cached_image).trim() : '';
            var imgUrl = cachedName
                ? ('/api/reading-room/image?file=' + encodeURIComponent(cachedName))
                : (locked ? '' : _rrSafeImageUrl(ev.image));
            var initSeed = String(ev.title || ev.text || '?').trim();
            var initials = initSeed.split(/\s+/).slice(0, 2).map(function(w) { return w ? w.charAt(0).toUpperCase() : ''; }).join('') || '·';
            if (imgUrl) {
                var thumb = document.createElement('img');
                thumb.className = 'rr-otd-thumb';
                thumb.src = imgUrl;
                thumb.alt = '';
                thumb.loading = 'lazy';
                thumb.decoding = 'async';
                thumb.setAttribute('referrerpolicy', 'no-referrer');
                thumb.addEventListener('error', function() {
                    mediaWrap.innerHTML = '';
                    var fb = _rrEl('div', 'rr-otd-monogram', initials);
                    fb.setAttribute('aria-hidden', 'true');
                    mediaWrap.appendChild(fb);
                });
                mediaWrap.appendChild(thumb);
            } else {
                var mono = _rrEl('div', 'rr-otd-monogram', initials);
                mono.setAttribute('aria-hidden', 'true');
                mediaWrap.appendChild(mono);
            }
            li.appendChild(mediaWrap);

            var body = _rrEl('div', 'rr-otd-body');
            var meta = _rrEl('div', 'rr-otd-meta');
            var kindLabel = _rrOtdKindLabel(ev.kind);
            if (ev.year !== undefined && ev.year !== null && ev.year !== '') {
                meta.appendChild(_rrEl('span', 'rr-otd-year', String(ev.year)));
            }
            if (kindLabel) {
                meta.appendChild(_rrEl('span', 'rr-otd-kind is-' + String(ev.kind), kindLabel));
            }
            if (meta.childNodes.length) body.appendChild(meta);

            var copy = _rrEl('p', 'rr-otd-text', ev.text + ' ');
            if (ev.url) copy.appendChild(_rrLink('Wikipedia →', ev.url, 'rr-otd-link'));
            body.appendChild(copy);
            li.appendChild(body);
            ul.appendChild(li);
        });
        card.appendChild(ul);
        return card;
    }

    function _rrRenderSkeleton(mount, data) {
        mount.innerHTML = '';
        var head = _rrEl('header', 'rr-masthead');
        var left = _rrEl('div', 'rr-masthead-title-wrap');
        left.appendChild(_rrEl('p', 'rr-masthead-kicker', "Today's issue"));
        left.appendChild(_rrEl('h2', 'rr-masthead-date', _rrFormatIssueDate('')));
        head.appendChild(left);
        var msg = (data && data.build_progress) ? data.build_progress : 'Gathering today’s literary feeds…';
        head.appendChild(_rrEl('div', 'rr-masthead-status', msg));
        mount.appendChild(head);

        var grid = _rrEl('div', 'rr-magazine-layout');
        var main = _rrEl('div', 'rr-main-col');
        var skLead = _rrEl('div', 'card rr-skeleton-card rr-sk-lead');
        skLead.setAttribute('aria-hidden', 'true');
        for (var i = 0; i < 4; i++) skLead.appendChild(_rrEl('span', i === 0 ? 'rr-sk-line is-wide' : 'rr-sk-line'));
        main.appendChild(skLead);
        var skPicks = _rrEl('div', 'rr-picks-grid');
        for (var p = 0; p < 2; p++) {
            var skCard = _rrEl('div', 'card rr-skeleton-card');
            skCard.setAttribute('aria-hidden', 'true');
            for (var j = 0; j < 3; j++) skCard.appendChild(_rrEl('span', j === 0 ? 'rr-sk-line is-wide' : 'rr-sk-line'));
            skPicks.appendChild(skCard);
        }
        main.appendChild(skPicks);
        grid.appendChild(main);

        var side = _rrEl('div', 'rr-side-col');
        var skSide = _rrEl('div', 'card rr-skeleton-card');
        skSide.setAttribute('aria-hidden', 'true');
        for (var k = 0; k < 3; k++) skSide.appendChild(_rrEl('span', 'rr-sk-line'));
        side.appendChild(skSide);
        grid.appendChild(side);
        mount.appendChild(grid);
    }

    function _rrRequestRefresh(btn) {
        if (!btn) return;
        _rrSelectedDate = '';
        btn.disabled = true;
        btn.title = 'Refreshing…';
        fetch('/api/reading-room/refresh', {
            method: 'POST',
            headers: pvHeaders(),
            body: JSON.stringify({}),
        })
            .then(function(r) {
                return r.json().catch(function() { return {}; }).then(function(body) {
                    return { ok: r.ok, status: r.status, body: body };
                });
            })
            .then(function(res) {
                if (!res.ok) {
                    btn.disabled = false;
                    if (typeof sidebarShowToast === 'function' && res.body && res.body.error) {
                        sidebarShowToast(res.body.error, res.status !== 429);
                    }
                    return;
                }
                _rrPollNow(800);
            })
            .catch(function() {
                btn.disabled = false;
            });
    }

    function _rrOpenWhyNotDialog(issue) {
        var dlg = document.getElementById('rrWhyNotDialog');
        if (!dlg) {
            dlg = document.createElement('dialog');
            dlg.id = 'rrWhyNotDialog';
            dlg.className = 'ledger-dialog rr-whynot-dialog';
            dlg.setAttribute('aria-labelledby', 'rrWhyNotTitle');
            document.body.appendChild(dlg);
        }
        dlg.innerHTML = '';
        var head = _rrEl('div', 'ledger-head');
        var h2 = _rrEl('h2', '', 'Why not today?');
        h2.id = 'rrWhyNotTitle';
        head.appendChild(h2);
        var headRight = _rrEl('div', 'rr-whynot-head-actions');
        if (!window.PROSEVIEW_STATIC && typeof openReadingRoomSettings === 'function') {
            var setBtn = _rrEl('button', 'reentry-text-btn rr-whynot-settings-btn', 'Curator settings →');
            setBtn.type = 'button';
            setBtn.addEventListener('click', function() {
                dlg.close();
                openReadingRoomSettings();
            });
            headRight.appendChild(setBtn);
        }
        var close = _rrEl('button', 'ledger-close', '×');
        close.id = 'rrWhyNotClose';
        close.type = 'button';
        close.setAttribute('aria-label', 'Close');
        close.addEventListener('click', function() { dlg.close(); });
        headRight.appendChild(close);
        head.appendChild(headRight);
        dlg.appendChild(head);

        var body = _rrEl('div', 'rr-whynot-body');
        var rejected = Array.isArray(issue && issue.rejected) ? issue.rejected : [];
        var notSel = Array.isArray(issue && issue.not_selected) ? issue.not_selected : [];

        var secCut = _rrEl('section', 'rr-whynot-section');
        secCut.appendChild(_rrEl('h3', 'rr-whynot-heading', 'Cut (' + rejected.length + ')'));
        if (!rejected.length) {
            secCut.appendChild(_rrEl('p', 'rr-empty-note', 'Nothing was rejected in this issue.'));
        } else {
            var ulCut = _rrEl('ul', 'rr-whynot-list');
            rejected.forEach(function(item) {
                var li = _rrEl('li', 'rr-whynot-row');
                li.appendChild(_rrEl('span', 'rr-badge', String(item.code || 'cut')));
                li.appendChild(_rrEl('span', 'rr-whynot-title', (item.source ? item.source + ': ' : '') + (item.title || '')));
                ulCut.appendChild(li);
            });
            secCut.appendChild(ulCut);
        }
        body.appendChild(secCut);

        var secHold = _rrEl('section', 'rr-whynot-section');
        secHold.appendChild(_rrEl('h3', 'rr-whynot-heading', 'Good, but not in today’s issue (' + notSel.length + ')'));
        if (!notSel.length) {
            secHold.appendChild(_rrEl('p', 'rr-empty-note', 'No extra eligible items remaining.'));
        } else {
            var ulHold = _rrEl('ul', 'rr-whynot-list');
            notSel.forEach(function(item) {
                var li = _rrEl('li', 'rr-whynot-row');
                if (item.kind) li.appendChild(_rrEl('span', 'rr-badge', String(item.kind)));
                li.appendChild(_rrEl('span', 'rr-whynot-title', (item.source ? item.source + ': ' : '') + (item.title || '')));
                ulHold.appendChild(li);
            });
            secHold.appendChild(ulHold);
        }
        body.appendChild(secHold);
        dlg.appendChild(body);
        if (!dlg.open) dlg.showModal();
    }

    function _rrShortDateLabel(iso, todayIso) {
        if (!iso) return '';
        if (todayIso && iso === todayIso) return 'Today';
        var parts = String(iso).split('-');
        if (parts.length !== 3) return iso;
        var d = new Date(Number(parts[0]), Number(parts[1]) - 1, Number(parts[2]));
        if (isNaN(d.getTime())) return iso;
        try {
            return d.toLocaleDateString([], { month: 'short', day: 'numeric' });
        } catch (e) {
            return iso;
        }
    }

    function _rrRenderLiteraryAgents(agentsData, locked) {
        var block = agentsData && typeof agentsData === 'object' ? agentsData : {};
        var handles = Array.isArray(block.handles) ? block.handles : [];
        var posts = Array.isArray(block.posts) ? block.posts : [];
        var deal = block.deal && typeof block.deal === 'object' ? block.deal : null;

        var sec = _rrEl('section', 'card rr-agents-card');
        var head = _rrEl('div', 'rr-companion-head');
        head.appendChild(_rrEl('p', 'rr-section-eyebrow', 'Literary agents'));
        if (!window.PROSEVIEW_STATIC && typeof openReadingRoomSettings === 'function') {
            var cfgBtn = _rrEl('button', 'rr-inline-discuss-btn', handles.length ? 'Edit handles' : 'Settings →');
            cfgBtn.type = 'button';
            cfgBtn.addEventListener('click', openReadingRoomSettings);
            head.appendChild(cfgBtn);
        }
        sec.appendChild(head);

        if (deal) {
            var dealBox = _rrEl('div', 'rr-agent-deal');
            dealBox.appendChild(_rrEl('span', 'rr-badge rr-deal-badge', 'Publishing deal'));
            var dealTitle = _rrEl('h3', 'rr-agent-deal-title');
            dealTitle.appendChild(_rrLink(deal.title || 'Deal item', deal.url, 'rr-article-link'));
            dealBox.appendChild(dealTitle);
            if (deal.source || deal.published_at) {
                var meta = [deal.source || '', deal.published_at ? String(deal.published_at).slice(0, 10) : ''].filter(Boolean).join(' · ');
                dealBox.appendChild(_rrEl('p', 'rr-meta', meta));
            }
            if (deal.summary) dealBox.appendChild(_rrEl('p', 'rr-summary', deal.summary));
            var dealSave = _rrCardActionsRow(deal, { canRead: false, canSave: true, canDiscuss: false, iconSaveOnly: true, compact: true }, _rrLastData);
            if (dealSave) dealBox.appendChild(dealSave);
            sec.appendChild(dealBox);
        }

        if (posts.length) {
            var list = _rrEl('ul', 'rr-agents-list');
            posts.forEach(function(post) {
                if (!post || !post.text) return;
                var li = _rrEl('li', 'rr-agent-post');
                var postHead = _rrEl('div', 'rr-agent-post-head');
                postHead.appendChild(_rrLink(post.author || ('@' + (post.handle || '')), post.url, 'rr-agent-handle'));
                if (post.repost) postHead.appendChild(_rrEl('span', 'rr-badge', 'Repost'));
                if (post.published_at) postHead.appendChild(_rrEl('span', 'rr-agent-date', String(post.published_at).slice(0, 10)));
                var postPayload = {
                    id: post.id || ('bsky:' + String(post.handle || '')),
                    kind: 'agent',
                    title: (post.author || '@' + (post.handle || '')) + ': ' + post.text.slice(0, 100),
                    source: post.author || 'Bluesky',
                    url: post.url || '',
                    summary: post.text,
                    published_at: post.published_at || '',
                };
                var pSave = _rrCardActionsRow(postPayload, { canRead: false, canSave: true, canDiscuss: false, iconSaveOnly: true, compact: true }, _rrLastData);
                if (pSave) postHead.appendChild(pSave);
                li.appendChild(postHead);
                li.appendChild(_rrEl('p', 'rr-agent-text', post.text));
                list.appendChild(li);
            });
            sec.appendChild(list);
        } else if (!handles.length && !deal) {
            sec.appendChild(_rrEl('p', 'rr-empty-note', 'Follow literary agents on Bluesky in Settings › Reading Room to see their recent posts here.'));
        } else if (!deal && handles.length) {
            sec.appendChild(_rrEl('p', 'rr-empty-note', 'No new Bluesky posts from your followed agents in the last 3 days.'));
        }
        return sec;
    }

    function _rrRenderForums(forumsData, settingsForumsEnabled) {
        var block = forumsData && typeof forumsData === 'object' ? forumsData : {};
        var isEnabled = !!(block.enabled || settingsForumsEnabled);
        if (!isEnabled) return null;
        var posts = Array.isArray(block.posts) ? block.posts : [];
        var errors = block.errors && typeof block.errors === 'object' ? block.errors : {};
        var errKeys = Object.keys(errors);
        var sec = _rrEl('section', 'card rr-forums-card');
        var head = _rrEl('div', 'rr-companion-head');
        head.appendChild(_rrEl('p', 'rr-section-eyebrow', 'Writing forums'));
        var links = _rrEl('div', 'rr-forums-links');
        links.appendChild(_rrLink('r/writing ↗', 'https://www.reddit.com/r/writing/', 'rr-otd-link'));
        links.appendChild(_rrLink('r/PubTips ↗', 'https://www.reddit.com/r/PubTips/', 'rr-otd-link'));
        head.appendChild(links);
        sec.appendChild(head);
        if (!posts.length) {
            if (errKeys.length) {
                var errDetail = errKeys.map(function(k) { return k.replace('reddit_', 'r/') + ': ' + errors[k]; }).join(', ');
                sec.appendChild(_rrEl('p', 'rr-empty-note', 'Reddit blocked or rate-limited RSS fetches (' + errDetail + '). Open r/writing or r/PubTips directly above.'));
            } else if (!block.enabled && settingsForumsEnabled) {
                sec.appendChild(_rrEl('p', 'rr-empty-note', 'Enabled in Settings — will fetch on next Refresh (note: Reddit frequently rate-limits public RSS with HTTP 429).'));
            } else {
                sec.appendChild(_rrEl('p', 'rr-empty-note', 'No recent public forum threads available right now.'));
            }
            return sec;
        }
        var ul = _rrEl('ul', 'rr-agents-list');
        posts.forEach(function(post) {
            if (!post || !post.title) return;
            var li = _rrEl('li', 'rr-agent-post');
            var head = _rrEl('div', 'rr-agent-post-head');
            if (post.source) head.appendChild(_rrEl('span', 'rr-badge', post.source));
            if (post.published_at) head.appendChild(_rrEl('span', 'rr-agent-date', String(post.published_at).slice(0, 10)));
            var fSave = _rrCardActionsRow(post, { canRead: false, canSave: true, canDiscuss: false, iconSaveOnly: true, compact: true }, _rrLastData);
            if (fSave) head.appendChild(fSave);
            li.appendChild(head);
            var t = _rrEl('p', 'rr-forum-title');
            t.appendChild(_rrLink(post.title, post.url, 'rr-article-link'));
            li.appendChild(t);
            if (post.summary) li.appendChild(_rrEl('p', 'rr-agent-text', post.summary));
            ul.appendChild(li);
        });
        sec.appendChild(ul);
        return sec;
    }

    function _rrOpenSavedDrawer() {
        _rrSavedOpen = true;
        fetch('/api/reading-room/saved', { cache: 'no-store' })
            .then(function(r) { return r.ok ? r.json() : null; })
            .then(function(res) {
                if (res && res.ok) {
                    _rrSavedItems = Array.isArray(res.items) ? res.items : [];
                    _rrSyncSavedSet(res.saved_ids);
                    if (_rrLastData) _rrLastData.saved_ids = res.saved_ids;
                }
                var mount = document.getElementById('readingRoomContent');
                if (mount && _rrLastData) _rrRenderState(mount, _rrLastData);
            })
            .catch(function() {
                var mount = document.getElementById('readingRoomContent');
                if (mount && _rrLastData) _rrRenderState(mount, _rrLastData);
            });
    }

    function _rrCloseSavedDrawer() {
        if (!_rrSavedOpen) return;
        _rrSavedOpen = false;
        var mount = document.getElementById('readingRoomContent');
        if (mount && _rrLastData) _rrRenderState(mount, _rrLastData);
    }

    function _rrUpdateKbFocus() {
        var mount = document.getElementById('readingRoomContent');
        if (!mount) return;
        var nodes = mount.querySelectorAll('.rr-lead-card, .rr-pick-card');
        Array.prototype.forEach.call(nodes, function(el, idx) {
            var active = idx === _rrKbIndex;
            el.classList.toggle('is-kb-focus', active);
            if (active && typeof el.scrollIntoView === 'function') {
                el.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
            }
        });
    }

    function _rrRenderState(mount, data) {
        _rrLastData = data;
        if (data && Array.isArray(data.saved_ids)) _rrSyncSavedSet(data.saved_ids);
        mount.innerHTML = '';
        _rrVisibleCards = [];

        if (!data || data.enabled === false) {
            var offCard = _rrEl('section', 'card rr-empty-card');
            offCard.appendChild(_rrEl('h2', '', 'Reading Room is turned off'));
            offCard.appendChild(_rrEl('p', '', 'Turn it back on in Settings › Reading Room to browse today’s literary issue.'));
            mount.appendChild(offCard);
            return;
        }

        var issue = data.issue;
        var todayIso = String(data.today || '');
        var activeIso = String(data.date || (issue && issue.date) || todayIso);
        var isHistorical = !!(todayIso && activeIso && activeIso !== todayIso);

        var masthead = _rrEl('header', 'rr-masthead');
        var left = _rrEl('div', 'rr-masthead-title-wrap');
        left.appendChild(_rrEl('p', 'rr-masthead-kicker', isHistorical ? 'Past issue' : "Today's issue"));
        left.appendChild(_rrEl('h2', 'rr-masthead-date', _rrFormatIssueDate((issue && issue.date) || activeIso)));
        masthead.appendChild(left);

        var right = _rrEl('div', 'rr-masthead-controls');
        var bylineBits = [];
        var bylineTip = '';
        if (data.building) {
            bylineBits.push(data.build_progress || 'Building today’s issue…');
        } else if (data.built_at) {
            if (issue && issue.mode === 'curator') {
                var agentName = _rrCapWord(issue.agent || 'Claude');
                var modelSuffix = issue.curator_model ? (' (' + issue.curator_model + ')') : '';
                bylineBits.push('Curated by ' + agentName + modelSuffix);
            } else if (issue) {
                if (issue.fallback_reason) {
                    var shortReason = String(issue.fallback_reason).split('(')[0].replace(/\.$/, '').trim();
                    if (shortReason.length > 52) shortReason = shortReason.slice(0, 49).trim() + '…';
                    bylineBits.push(shortReason + ' · picked by rules');
                    bylineTip = String(issue.fallback_reason);
                } else {
                    bylineBits.push('Picked by rules');
                }
            }
            var builtClock = _rrFormatBuiltTime(data.built_at);
            if (builtClock) bylineBits.push(builtClock);
            bylineBits.push(String(data.sources_ok || 0) + ' of ' + String(data.sources_total || 0) + ' sources');
        }
        var statusSpan = _rrEl('span', 'rr-masthead-status', bylineBits.join(' · '));
        if (bylineTip) statusSpan.title = bylineTip;
        right.appendChild(statusSpan);

        if (isHistorical) {
            var todayBtn = _rrEl('button', 'reentry-text-btn rr-today-btn', 'Today');
            todayBtn.type = 'button';
            todayBtn.addEventListener('click', function() { _rrLoadIssue(''); });
            right.appendChild(todayBtn);
        }

        if (!window.PROSEVIEW_STATIC) {
            var savedCount = Object.keys(_rrSavedIds).length;
            var savedBtn = _rrEl('button', 'reentry-text-btn rr-saved-view-btn', 'Saved (' + savedCount + ')');
            savedBtn.type = 'button';
            savedBtn.addEventListener('click', _rrOpenSavedDrawer);
            right.appendChild(savedBtn);
        }

        if (issue && issue.mode === 'curator') {
            var whyBtn = _rrEl('button', 'reentry-text-btn rr-whynot-btn', 'Why not?');
            whyBtn.type = 'button';
            whyBtn.addEventListener('click', function() { _rrOpenWhyNotDialog(issue); });
            right.appendChild(whyBtn);
        }

        if (!data.locked && !window.PROSEVIEW_STATIC && !isHistorical) {
            var cdMin = data.refresh_retry_after_s ? Math.max(1, Math.ceil(data.refresh_retry_after_s / 60)) : 0;
            var refreshBtn = _rrEl('button', 'reentry-icon-btn rr-refresh-btn' + (cdMin ? ' is-cooldown' : ''), '');
            refreshBtn.type = 'button';
            refreshBtn.appendChild(_rrRefreshIcon());
            refreshBtn.setAttribute('aria-label', cdMin ? ('Refresh (cooldown ' + cdMin + ' min)') : 'Refresh Reading Room');
            refreshBtn.title = data.building
                ? 'Build running…'
                : (cdMin ? ('Refreshed recently — next refresh in ' + cdMin + ' min') : 'Refresh Reading Room');
            refreshBtn.disabled = !!data.building;
            if (cdMin && !data.building) {
                refreshBtn.appendChild(_rrEl('span', 'rr-refresh-cd', cdMin + 'm'));
            }
            refreshBtn.addEventListener('click', function() { _rrRequestRefresh(refreshBtn); });
            right.appendChild(refreshBtn);
        }
        masthead.appendChild(right);
        mount.appendChild(masthead);

        var pastDates = Array.isArray(data.past_dates) ? data.past_dates : [];
        if (pastDates.length > 1) {
            var archiveRow = _rrEl('nav', 'rr-past-dates');
            archiveRow.setAttribute('aria-label', 'Past issues');
            var curIdx = pastDates.indexOf(activeIso);
            if (curIdx < 0) curIdx = 0;
            var prevOlderBtn = _rrEl('button', 'rr-past-arrow', '‹');
            prevOlderBtn.type = 'button';
            prevOlderBtn.title = 'Previous issue';
            prevOlderBtn.setAttribute('aria-label', 'Previous issue');
            prevOlderBtn.disabled = curIdx >= pastDates.length - 1;
            prevOlderBtn.addEventListener('click', function() {
                if (curIdx < pastDates.length - 1) _rrLoadIssue(pastDates[curIdx + 1]);
            });
            archiveRow.appendChild(prevOlderBtn);

            pastDates.forEach(function(dStr) {
                var isCur = dStr === activeIso;
                var pill = _rrEl('button', 'rr-past-pill' + (isCur ? ' is-active' : ''), _rrShortDateLabel(dStr, todayIso));
                pill.type = 'button';
                pill.dataset.issueDate = dStr;
                pill.setAttribute('aria-pressed', isCur ? 'true' : 'false');
                pill.addEventListener('click', function() {
                    _rrLoadIssue(todayIso && dStr === todayIso ? '' : dStr);
                });
                archiveRow.appendChild(pill);
            });

            var nextNewerBtn = _rrEl('button', 'rr-past-arrow', '›');
            nextNewerBtn.type = 'button';
            nextNewerBtn.title = 'Newer issue';
            nextNewerBtn.setAttribute('aria-label', 'Newer issue');
            nextNewerBtn.disabled = curIdx <= 0;
            nextNewerBtn.addEventListener('click', function() {
                if (curIdx > 0) {
                    var targetD = pastDates[curIdx - 1];
                    _rrLoadIssue(todayIso && targetD === todayIso ? '' : targetD);
                }
            });
            archiveRow.appendChild(nextNewerBtn);
            mount.appendChild(archiveRow);
        }

        if (data.locked) {
            mount.appendChild(_rrEl('p', 'rr-locked-note', 'Privacy screen is active. Showing the last cached issue with remote images hidden.'));
        }

        if (_rrSavedOpen) {
            var drawer = _rrEl('section', 'rr-saved-drawer');
            drawer.setAttribute('aria-label', 'Saved bookmarks drawer');
            var dHead = _rrEl('div', 'rr-saved-drawer-head');
            dHead.appendChild(_rrEl('h3', 'rr-saved-drawer-title', 'Saved bookmarks (' + _rrSavedItems.length + ')'));
            var backBtn = _rrEl('button', 'reentry-text-btn rr-back-issue-btn', '← Back to issue');
            backBtn.type = 'button';
            backBtn.addEventListener('click', _rrCloseSavedDrawer);
            dHead.appendChild(backBtn);
            drawer.appendChild(dHead);

            if (!_rrSavedItems.length) {
                var emptySaved = _rrEl('section', 'card rr-empty-card');
                emptySaved.appendChild(_rrEl('p', 'rr-empty-note', 'No saved items yet. Click the bookmark icon on any story, writer, or post to keep it here.'));
                drawer.appendChild(emptySaved);
            } else {
                var sList = _rrEl('section', 'rr-picks-grid');
                _rrSavedItems.forEach(function(item) {
                    sList.appendChild(_rrArticleCard(item, false, !!data.locked, _rrSavedItems));
                });
                drawer.appendChild(sList);
            }
            mount.appendChild(drawer);
            return;
        }

        var mag = _rrEl('div', 'rr-magazine-layout');
        var mainCol = _rrEl('div', 'rr-main-col');
        var sideCol = _rrEl('div', 'rr-side-col');

        if (!issue && data.building) {
            var skLead = _rrEl('div', 'card rr-skeleton-card rr-sk-lead');
            skLead.setAttribute('aria-hidden', 'true');
            for (var s0 = 0; s0 < 4; s0++) skLead.appendChild(_rrEl('span', s0 === 0 ? 'rr-sk-line is-wide' : 'rr-sk-line'));
            mainCol.appendChild(skLead);
        } else if (!issue) {
            var empty = _rrEl('section', 'card rr-empty-card');
            empty.appendChild(_rrEl('h2', '', 'No issue cached yet'));
            empty.appendChild(_rrEl('p', '', 'Unlock the privacy screen or click Refresh to build today’s Reading Room issue.'));
            mainCol.appendChild(empty);
        } else {
            var allIssueCards = [];
            if (issue.lead) allIssueCards.push(issue.lead);
            (Array.isArray(issue.picks) ? issue.picks : []).forEach(function(p) { if (p) allIssueCards.push(p); });

            // Filter chips strip when there is more than 1 distinct kind or >1 card.
            if (allIssueCards.length > 1) {
                var kindCounts = Object.create(null);
                allIssueCards.forEach(function(c) {
                    var k = String(c.kind || '').toLowerCase();
                    if (k) kindCounts[k] = (kindCounts[k] || 0) + 1;
                });
                var availKinds = Object.keys(kindCounts);
                if (_rrFilterKind !== 'all' && !kindCounts[_rrFilterKind]) _rrFilterKind = 'all';
                if (availKinds.length > 1) {
                    var chipRow = _rrEl('div', 'rr-filter-bar');
                    chipRow.setAttribute('role', 'tablist');
                    chipRow.setAttribute('aria-label', 'Filter stories by kind');
                    var _addChip = function(kindVal, label, count) {
                        var isOn = _rrFilterKind === kindVal;
                        var chip = _rrEl('button', 'rr-filter-chip' + (isOn ? ' is-active' : ''), label + ' (' + count + ')');
                        chip.type = 'button';
                        chip.setAttribute('aria-pressed', isOn ? 'true' : 'false');
                        chip.addEventListener('click', function() {
                            _rrFilterKind = kindVal;
                            _rrKbIndex = -1;
                            _rrRenderState(mount, _rrLastData);
                        });
                        chipRow.appendChild(chip);
                    };
                    _addChip('all', 'All', allIssueCards.length);
                    availKinds.forEach(function(k) { _addChip(k, _rrCapWord(k), kindCounts[k]); });
                    mainCol.appendChild(chipRow);
                }
            }

            var visibleList = _rrFilterKind === 'all'
                ? allIssueCards
                : allIssueCards.filter(function(c) { return String(c.kind || '').toLowerCase() === _rrFilterKind; });
            _rrVisibleCards = visibleList;

            if (_rrFilterKind === 'all') {
                if (issue.lead) {
                    mainCol.appendChild(_rrArticleCard(issue.lead, true, !!data.locked, allIssueCards));
                }
                var picks = Array.isArray(issue.picks) ? issue.picks : [];
                if (picks.length) {
                    var grid = _rrEl('section', 'rr-picks-grid');
                    grid.setAttribute('aria-label', 'More picks');
                    picks.forEach(function(pick) {
                        if (pick) grid.appendChild(_rrArticleCard(pick, false, !!data.locked, allIssueCards));
                    });
                    mainCol.appendChild(grid);
                }
            } else {
                var filteredGrid = _rrEl('section', 'rr-picks-grid');
                visibleList.forEach(function(item) {
                    filteredGrid.appendChild(_rrArticleCard(item, false, !!data.locked, visibleList));
                });
                mainCol.appendChild(filteredGrid);
            }
        }

        var forumsCard = _rrRenderForums(issue && issue.forums, !!data.forums_enabled);
        if (forumsCard) mainCol.appendChild(forumsCard);

        var craftSlot = _rrEl('section', 'card rr-craft-card');
        _rrRenderCraftCard(craftSlot, data);
        if (!craftSlot.hidden) sideCol.appendChild(craftSlot);

        sideCol.appendChild(_rrRenderWriterAndQuote(issue && issue.writer, issue && issue.quote, !!data.locked));
        sideCol.appendChild(_rrRenderOnThisDay(issue && issue.on_this_day, !!data.locked));
        sideCol.appendChild(_rrRenderLiteraryAgents(issue && issue.literary_agents, !!data.locked));

        mag.appendChild(mainCol);
        mag.appendChild(sideCol);
        mount.appendChild(mag);
        if (_rrKbIndex >= _rrVisibleCards.length) _rrKbIndex = -1;
        if (_rrKbIndex >= 0) _rrUpdateKbFocus();
    }

    function _rrPollNow(delayMs) {
        _rrStopPoll();
        _rrPollTimer = setTimeout(function() {
            _rrPollTimer = 0;
            if (_rrSelectedDate) return;
            if (typeof currentTab === 'string' && currentTab !== 'reading-room') return;
            _rrLoadIssue('');
        }, delayMs);
    }

    function _rrLoadIssue(dateStr) {
        var mount = document.getElementById('readingRoomContent');
        if (!mount || window.PROSEVIEW_STATIC || _rrLoading) return;
        if (dateStr !== undefined) {
            _rrSelectedDate = String(dateStr || '').trim();
            _rrFilterKind = 'all';
            _rrKbIndex = -1;
        }
        _rrLoading = true;
        if (!_rrLastData) _rrRenderSkeleton(mount, null);
        var url = '/api/reading-room/issue' + (_rrSelectedDate ? ('?date=' + encodeURIComponent(_rrSelectedDate)) : '');
        fetch(url, { cache: 'no-store' })
            .then(function(r) { return r.json(); })
            .then(function(data) {
                _rrLoading = false;
                if (data && data.ok) {
                    _rrRenderState(mount, data);
                    if (data.building && !_rrSelectedDate && typeof currentTab === 'string' && currentTab === 'reading-room') {
                        _rrPollNow(3000);
                    } else {
                        _rrStopPoll();
                    }
                }
            })
            .catch(function() {
                _rrLoading = false;
                if (!_rrLastData) {
                    mount.innerHTML = '';
                    var errCard = _rrEl('section', 'card rr-empty-card');
                    errCard.appendChild(_rrEl('h2', '', 'Could not load Reading Room'));
                    errCard.appendChild(_rrEl('p', '', 'Try refreshing in a moment.'));
                    mount.appendChild(errCard);
                }
            });
    }

    window.buildReadingRoomTab = function() {
        _rrStopPoll();
        _rrLoadIssue(_rrSelectedDate);
    };

    var _SOURCE_GROUP_LABELS = {
        essay: 'Essays & Criticism',
        criticism: 'Essays & Criticism',
        review: 'Reviews & Interviews',
        interview: 'Reviews & Interviews',
        craft: 'Craft',
        news: 'News & Publishing',
        business: 'News & Publishing',
        translated: 'Translated Literature',
    };

    function _rrRenderSourcesSettings(sources, disabled) {
        var box = document.getElementById('settingsReadingRoomSources');
        if (!box) return;
        box.innerHTML = '';
        var groups = Object.create(null);
        var order = ['Essays & Criticism', 'Reviews & Interviews', 'News & Publishing', 'Craft', 'Translated Literature'];
        (Array.isArray(sources) ? sources : []).forEach(function(src) {
            if (!src || !src.id) return;
            var grp = _SOURCE_GROUP_LABELS[String(src.kind || '').toLowerCase()] || 'Other';
            if (!groups[grp]) {
                groups[grp] = [];
                if (order.indexOf(grp) < 0) order.push(grp);
            }
            groups[grp].push(src);
        });
        order.forEach(function(grpName) {
            var rows = groups[grpName];
            if (!rows || !rows.length) return;
            var grpEl = _rrEl('div', 'settings-rr-source-group');
            grpEl.appendChild(_rrEl('p', 'settings-rr-source-group-title', grpName));
            var gridEl = _rrEl('div', 'settings-rr-source-group-grid');
            rows.forEach(function(src) {
                var lbl = document.createElement('label');
                lbl.className = 'settings-rr-source-item';
                var cb = document.createElement('input');
                cb.type = 'checkbox';
                cb.checked = src.enabled !== false;
                cb.disabled = !!disabled;
                cb.dataset.sourceId = String(src.id);
                cb.addEventListener('change', function() {
                    window.setReadingRoomSourceEnabled(String(src.id), cb.checked);
                });
                lbl.appendChild(cb);
                lbl.appendChild(document.createTextNode(' ' + String(src.name || src.id)));
                gridEl.appendChild(lbl);
            });
            grpEl.appendChild(gridEl);
            box.appendChild(grpEl);
        });
    }

    function _rrRenderHandleChips(handles, disabled) {
        var wrap = document.getElementById('settingsReadingRoomAgentsChips');
        if (!wrap) return;
        wrap.innerHTML = '';
        (Array.isArray(handles) ? handles : []).forEach(function(handle) {
            var clean = String(handle || '').trim();
            if (!clean) return;
            var chip = _rrEl('span', 'settings-rr-chip');
            chip.appendChild(_rrEl('span', '', '@' + clean));
            var rm = _rrEl('button', 'settings-rr-chip-rm', '×');
            rm.type = 'button';
            rm.disabled = !!disabled;
            rm.setAttribute('aria-label', 'Remove @' + clean);
            rm.addEventListener('click', function() {
                var next = handles.filter(function(h) { return String(h) !== clean; });
                _rrSaveHandlesList(next);
            });
            chip.appendChild(rm);
            wrap.appendChild(chip);
        });
    }

    function _rrSaveHandlesList(handles) {
        var agEl = document.getElementById('settingsReadingRoomAgents');
        var stEl = document.getElementById('settingsReadingRoomAgentsStatus');
        if (stEl) {
            stEl.textContent = 'Saving…';
            stEl.classList.remove('is-error');
        }
        fetch('/api/reading-room/settings', {
            method: 'POST',
            headers: pvHeaders(),
            body: JSON.stringify({ literary_agents: handles }),
        })
            .then(function(r) {
                return r.json().catch(function() { return {}; }).then(function(data) {
                    return { ok: r.ok, data: data };
                });
            })
            .then(function(res) {
                if (!res.ok || !res.data || !res.data.ok) {
                    if (stEl) {
                        stEl.textContent = (res.data && res.data.error) ? res.data.error : 'Invalid handle list.';
                        stEl.classList.add('is-error');
                    }
                    return;
                }
                if (agEl) agEl.value = Array.isArray(res.data.literary_agents) ? res.data.literary_agents.join(', ') : '';
                _rrRenderHandleChips(res.data.literary_agents, res.data.enabled === false);
                if (stEl) {
                    stEl.textContent = 'Saved (' + (res.data.literary_agents ? res.data.literary_agents.length : 0) + ' handles). Applies on next refresh.';
                }
            })
            .catch(function() {
                if (stEl) {
                    stEl.textContent = 'Could not save handles.';
                    stEl.classList.add('is-error');
                }
            });
    }

    window.setReadingRoomSourceEnabled = function(sourceId, enabled) {
        var box = document.getElementById('settingsReadingRoomSources');
        if (!box) return;
        var disabledList = [];
        Array.prototype.forEach.call(box.querySelectorAll('input[type="checkbox"][data-source-id]'), function(cb) {
            if (!cb.checked) disabledList.push(cb.dataset.sourceId);
        });
        fetch('/api/reading-room/settings', {
            method: 'POST',
            headers: pvHeaders(),
            body: JSON.stringify({ disabled_sources: disabledList }),
        })
            .then(function(r) { return r.ok ? r.json() : null; })
            .then(function(data) {
                if (!data || !data.ok) return;
                _rrRenderSourcesSettings(data.sources, data.enabled === false);
                if (typeof currentTab === 'string' && currentTab === 'reading-room') {
                    _rrLoadIssue();
                }
            })
            .catch(function() {});
    };

    function _rrSyncCuratorControl(data, off) {
        var curEl = document.getElementById('settingsReadingRoomCurator');
        var modEl = document.getElementById('settingsReadingRoomCuratorModel');
        var modBtn = document.getElementById('settingsReadingRoomCuratorModelSave');
        var curNote = document.getElementById('settingsReadingRoomCuratorStatus');
        if (!curEl || !data) return;
        curEl.disabled = !!off;
        if (Array.isArray(data.curator_options)) {
            Array.prototype.forEach.call(curEl.options, function(opt) {
                var match = data.curator_options.filter(function(o) { return o.id === opt.value; })[0];
                if (match) {
                    opt.textContent = match.label + (!match.available && opt.value !== 'auto' ? ' (unavailable)' : '');
                    opt.disabled = !match.available && opt.value !== 'auto' && opt.value !== 'off';
                }
            });
        }
        curEl.value = data.curator || 'auto';
        if (modEl) {
            if (document.activeElement !== modEl) {
                modEl.value = String(data.curator_model || '');
            }
            modEl.disabled = !!off || curEl.value === 'off';
        }
        if (modBtn) modBtn.disabled = !!off || curEl.value === 'off';
        if (curNote) {
            if (data.curator === 'off') {
                curNote.textContent = 'Using deterministic rules only.';
            } else if (data.resolved_curator) {
                var mLabel = data.curator_model ? (' [' + data.curator_model + ']') : '';
                curNote.textContent = 'Using ' + data.resolved_curator + mLabel + ' (isolated, tools off).';
            } else {
                curNote.textContent = data.curator_reason || 'Falling back to rules until a tools-off curator is available.';
            }
        }
    }

    window.saveReadingRoomCuratorModel = function() {
        var modEl = document.getElementById('settingsReadingRoomCuratorModel');
        var curNote = document.getElementById('settingsReadingRoomCuratorStatus');
        if (!modEl) return;
        fetch('/api/reading-room/settings', {
            method: 'POST',
            headers: pvHeaders(),
            body: JSON.stringify({ curator_model: String(modEl.value || '').trim() }),
        })
            .then(function(r) {
                return r.json().catch(function() { return {}; }).then(function(data) {
                    return { ok: r.ok, data: data };
                });
            })
            .then(function(res) {
                if (!res.ok || !res.data || !res.data.ok) {
                    if (curNote) curNote.textContent = (res.data && res.data.error) ? res.data.error : 'Invalid curator model.';
                    return;
                }
                modEl.value = String(res.data.curator_model || '');
                _rrSyncCuratorControl(res.data, res.data.enabled === false);
            })
            .catch(function() {});
    };

    var _rrSettingsLoaded = false;

    window.syncReadingRoomSettings = function() {
        var enEl = document.getElementById('settingsReadingRoomEnabled');
        var aiEl = document.getElementById('settingsReadingRoomAi');
        var foEl = document.getElementById('settingsReadingRoomForums');
        var agEl = document.getElementById('settingsReadingRoomAgents');
        var curEl = document.getElementById('settingsReadingRoomCurator');
        var agSave = document.getElementById('settingsReadingRoomAgentsSave');
        var stEl = document.getElementById('settingsReadingRoomAgentsStatus');
        if (!enEl && !aiEl && !agEl && !foEl && !curEl) return;
        fetch('/api/reading-room/settings', { cache: 'no-store' })
            .then(function(r) { return r.ok ? r.json() : null; })
            .then(function(data) {
                if (!data || !data.ok) return;
                _rrSettingsLoaded = true;
                var off = data.enabled === false;
                if (enEl) enEl.checked = !off;
                if (aiEl) {
                    aiEl.checked = data.ai_publishing !== false;
                    aiEl.disabled = off;
                }
                if (foEl) {
                    foEl.checked = !!data.forums_enabled;
                    foEl.disabled = off;
                }
                _rrSyncCuratorControl(data, off);
                if (agEl) {
                    if (document.activeElement !== agEl && (!agEl.value || !stEl || !stEl.textContent)) {
                        agEl.value = Array.isArray(data.literary_agents) ? data.literary_agents.join(', ') : '';
                    }
                    agEl.disabled = off;
                }
                _rrRenderHandleChips(data.literary_agents, off);
                if (agSave) agSave.disabled = off;
                _rrRenderSourcesSettings(data.sources, off);
            })
            .catch(function() {});
    };

    window.saveReadingRoomAgents = function() {
        var agEl = document.getElementById('settingsReadingRoomAgents');
        if (!agEl) return;
        var raw = String(agEl.value || '');
        var handles = raw.split(/[\s,]+/).map(function(s) {
            return s.trim().replace(/^@+/, '').toLowerCase();
        }).filter(Boolean);
        _rrSaveHandlesList(handles);
    };

    window.setReadingRoomSetting = function(key, val) {
        var payload = {};
        payload[key] = key === 'curator' ? String(val || 'auto') : !!val;
        fetch('/api/reading-room/settings', {
            method: 'POST',
            headers: pvHeaders(),
            body: JSON.stringify(payload),
        })
            .then(function(r) { return r.json(); })
            .then(function(data) {
                if (!data || !data.ok) return;
                var navBtn = document.getElementById('navReadingRoomTab');
                var panel = document.getElementById('tab-reading-room');
                var aiEl = document.getElementById('settingsReadingRoomAi');
                var foEl = document.getElementById('settingsReadingRoomForums');
                var agEl = document.getElementById('settingsReadingRoomAgents');
                var agSave = document.getElementById('settingsReadingRoomAgentsSave');
                var on = data.enabled !== false;
                if (navBtn) navBtn.hidden = !on;
                if (panel) panel.hidden = !on;
                if (aiEl) aiEl.disabled = !on;
                if (foEl) foEl.disabled = !on;
                _rrSyncCuratorControl(data, !on);
                if (agEl) agEl.disabled = !on;
                if (agSave) agSave.disabled = !on;
                _rrRenderHandleChips(data.literary_agents, !on);
                _rrRenderSourcesSettings(data.sources, !on);
                if (!on && typeof currentTab === 'string' && currentTab === 'reading-room' && typeof showTab === 'function') {
                    showTab('overview');
                } else if (typeof currentTab === 'string' && currentTab === 'reading-room') {
                    _rrLoadIssue();
                }
            })
            .catch(function() {});
    };

    // Keyboard navigation on the Reading Room tab: j/k move, o open, s save, d discuss, Esc close.
    document.addEventListener('keydown', function(ev) {
        if (ev.metaKey || ev.ctrlKey || ev.altKey) return;
        if (typeof currentTab !== 'string' || currentTab !== 'reading-room') return;
        var tgt = ev.target;
        if (tgt && tgt.tagName && /^(INPUT|TEXTAREA|SELECT)$/.test(tgt.tagName)) return;
        if (tgt && tgt.isContentEditable) return;
        var openModal = document.querySelector('dialog[open]');
        if (ev.key === 'Escape') {
            if (_rrSavedOpen && !openModal) {
                ev.preventDefault();
                _rrCloseSavedDrawer();
            }
            return;
        }
        if (openModal || _rrSavedOpen || !_rrVisibleCards.length) return;
        var k = ev.key.toLowerCase();
        if (k === 'j') {
            ev.preventDefault();
            _rrKbIndex = _rrKbIndex < _rrVisibleCards.length - 1 ? (_rrKbIndex + 1) : 0;
            _rrUpdateKbFocus();
        } else if (k === 'k') {
            ev.preventDefault();
            _rrKbIndex = _rrKbIndex > 0 ? (_rrKbIndex - 1) : (_rrVisibleCards.length - 1);
            _rrUpdateKbFocus();
        } else if (k === 'o' || ev.key === 'Enter') {
            if (_rrKbIndex >= 0 && _rrKbIndex < _rrVisibleCards.length) {
                var cardO = _rrVisibleCards[_rrKbIndex];
                if (cardO) {
                    ev.preventDefault();
                    _rrOpenReader(cardO, _rrVisibleCards);
                }
            }
        } else if (k === 's') {
            if (_rrKbIndex >= 0 && _rrKbIndex < _rrVisibleCards.length) {
                var cardS = _rrVisibleCards[_rrKbIndex];
                if (cardS && cardS.id) {
                    ev.preventDefault();
                    _rrToggleSaved(cardS);
                }
            }
        } else if (k === 'd') {
            if (_rrKbIndex >= 0 && _rrKbIndex < _rrVisibleCards.length) {
                var cardD = _rrVisibleCards[_rrKbIndex];
                var st = _rrLastData || {};
                if (cardD && st.tools_off_discuss && !st.locked && typeof openReadingRoomDiscuss === 'function') {
                    ev.preventDefault();
                    openReadingRoomDiscuss(cardD, document.getElementById('readingRoomContent'));
                }
            }
        }
    });

    var activePanel = document.getElementById('tab-reading-room');
    if (activePanel && activePanel.classList.contains('active') && !activePanel.hidden && !window.PROSEVIEW_STATIC) {
        window.buildReadingRoomTab();
    }
})();
