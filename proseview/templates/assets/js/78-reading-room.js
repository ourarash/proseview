// ── Reading Room: daily literature curator tab ──────────────────────
(function() {
    var _rrPollTimer = 0;
    var _rrLastData = null;
    var _rrCraftOffset = 0;
    var _rrCraftAnchorKey = '';
    var _rrLoading = false;
    var _rrSelectedDate = '';
    var _rrSavedIds = Object.create(null);
    var _rrSavedItems = [];
    var _rrViewMode = 'issue';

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
        var chosen = lanes[(baseIdx + _rrCraftOffset) % lanes.length];
        return chosen;
    }

    function _rrMonogramNode(card, isLead) {
        var letter = String((card && card.monogram) || (card && card.source ? card.source.slice(0, 2) : 'LR')).toUpperCase();
        var box = _rrEl('div', 'rr-monogram' + (isLead ? ' is-lead' : ''), letter);
        box.setAttribute('aria-hidden', 'true');
        return box;
    }

    function _rrMediaNode(card, isLead, locked) {
        var wrap = _rrEl('div', 'rr-media' + (isLead ? ' is-lead' : ''));
        var cachedName = !locked && card && card.cached_image ? String(card.cached_image).trim() : '';
        var imgUrl = cachedName
            ? ('/api/reading-room/image?file=' + encodeURIComponent(cachedName))
            : (locked ? '' : _rrSafeImageUrl(card && card.image));
        if (!imgUrl) {
            wrap.appendChild(_rrMonogramNode(card, isLead));
            return wrap;
        }
        var img = document.createElement('img');
        img.className = 'rr-thumb' + (isLead ? ' is-lead' : '');
        img.src = imgUrl;
        img.alt = '';
        img.loading = 'lazy';
        img.decoding = 'async';
        img.setAttribute('referrerpolicy', 'no-referrer');
        img.addEventListener('error', function() {
            wrap.innerHTML = '';
            wrap.appendChild(_rrMonogramNode(card, isLead));
        });
        wrap.appendChild(img);
        return wrap;
    }

    function _rrBadgesNode(card) {
        var row = _rrEl('div', 'rr-badges');
        if (card.kind) row.appendChild(_rrEl('span', 'rr-badge rr-kind-badge', card.kind));
        if (card.subscriber) row.appendChild(_rrEl('span', 'rr-badge rr-sub-badge', 'Subscriber'));
        if (card.ai_publishing) row.appendChild(_rrEl('span', 'rr-badge rr-ai-badge', 'AI & publishing'));
        return row;
    }

    function _rrArticleCard(card, isLead, locked) {
        var article = _rrEl('article', isLead ? 'card rr-lead-card' : 'card rr-pick-card');
        article.appendChild(_rrMediaNode(card, isLead, locked));

        var body = _rrEl('div', 'rr-card-body');
        body.appendChild(_rrBadgesNode(card));

        var h = _rrEl(isLead ? 'h2' : 'h3', isLead ? 'rr-lead-title' : 'rr-pick-title');
        h.appendChild(_rrLink(card.title || 'Untitled', card.url, 'rr-article-link'));
        body.appendChild(h);

        var metaParts = [card.source || ''];
        if (isLead && card.author) metaParts.push(card.author);
        if (card.published_at) {
            var day = String(card.published_at).slice(0, 10);
            if (day) metaParts.push(day);
        }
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
        var actionsRow = _rrCardActionsRow(card, { canRead: true, canSave: true }, _rrLastData);
        if (actionsRow) body.appendChild(actionsRow);
        article.appendChild(body);
        return article;
    }

    function _rrSyncSavedSet(savedIds) {
        _rrSavedIds = Object.create(null);
        (Array.isArray(savedIds) ? savedIds : []).forEach(function(id) {
            if (id) _rrSavedIds[String(id)] = true;
        });
    }

    function _rrToggleSaved(itemPayload, btn) {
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
            })
            .catch(function() { if (btn) btn.disabled = false; });
    }

    function _rrOpenReader(itemPayload) {
        if (!itemPayload || !itemPayload.id || window.PROSEVIEW_STATIC) return;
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
        } catch(e) {}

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
                try { localStorage.setItem('proseview-rr-reader-width', String(clamped)); } catch(e) {}
            }
        };
        resizeHandle.addEventListener('pointerdown', function(ev) {
            ev.preventDefault();
            var rect = dlg.getBoundingClientRect();
            var startX = ev.clientX;
            var startW = rect.width;
            resizeHandle.classList.add('is-dragging');
            var onMove = function(mEv) {
                // Dialog is centered, so moving right edge shifts width at 2x delta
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
            try { localStorage.removeItem('proseview-rr-reader-width'); } catch(e) {}
        });
        resizeHandle.addEventListener('keydown', function(ev) {
            if (ev.key !== 'ArrowLeft' && ev.key !== 'ArrowRight') return;
            ev.preventDefault();
            var step = (ev.shiftKey ? 80 : 32) * (ev.key === 'ArrowRight' ? 1 : -1);
            _applyReaderWidth(dlg.getBoundingClientRect().width + step, true);
        });
        dlg.appendChild(resizeHandle);

        var head = _rrEl('div', 'ledger-head');
        var titleWrap = _rrEl('div', 'rr-reader-head-copy');
        var h2 = _rrEl('h2', 'rr-reader-title', itemPayload.title || 'Article');
        h2.id = 'rrReaderTitle';
        titleWrap.appendChild(h2);
        if (itemPayload.source || itemPayload.published_at) {
            titleWrap.appendChild(_rrEl('p', 'rr-meta', [itemPayload.source || '', itemPayload.published_at ? String(itemPayload.published_at).slice(0, 10) : ''].filter(Boolean).join(' · ')));
        }
        head.appendChild(titleWrap);
        var close = _rrEl('button', 'ledger-close', '×');
        close.id = 'rrReaderClose';
        close.type = 'button';
        close.setAttribute('aria-label', 'Close reader');
        close.addEventListener('click', function() { dlg.close(); });
        head.appendChild(close);
        dlg.appendChild(head);

        var body = _rrEl('div', 'rr-reader-body');
        body.appendChild(_rrEl('p', 'rr-reader-loading', 'Loading article…'));
        dlg.appendChild(body);
        if (!dlg.open) dlg.showModal();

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

    function _rrCardActionsRow(itemPayload, opts, state) {
        if (!itemPayload || window.PROSEVIEW_STATIC) return null;
        var st = state || _rrLastData || {};
        var locked = !!st.locked;
        var canRead = !!(opts && opts.canRead && !itemPayload.subscriber && itemPayload.url && !locked);
        var canSave = !!(opts && opts.canSave && itemPayload.id);
        var canDiscuss = !!(st.tools_off_discuss && !locked && typeof openReadingRoomDiscuss === 'function');
        if (!canRead && !canSave && !canDiscuss) return null;

        var row = _rrEl('div', 'rr-card-actions');
        if (canRead) {
            var readBtn = _rrEl('button', 'rr-action-btn rr-read-btn', 'Read here');
            readBtn.type = 'button';
            readBtn.addEventListener('click', function() { _rrOpenReader(itemPayload); });
            row.appendChild(readBtn);
        }
        if (canSave) {
            var isSaved = !!_rrSavedIds[String(itemPayload.id)];
            var saveBtn = _rrEl('button', 'rr-action-btn rr-save-btn' + (isSaved ? ' is-saved' : ''), isSaved ? 'Saved' : 'Save');
            saveBtn.type = 'button';
            saveBtn.setAttribute('aria-pressed', isSaved ? 'true' : 'false');
            saveBtn.addEventListener('click', function() { _rrToggleSaved(itemPayload, saveBtn); });
            row.appendChild(saveBtn);
        }
        if (canDiscuss) {
            var discBtn = _rrEl('button', 'rr-action-btn rr-discuss-btn', 'Discuss');
            discBtn.type = 'button';
            discBtn.title = 'Discuss with Claude (no access to your book)';
            discBtn.addEventListener('click', function() { openReadingRoomDiscuss(itemPayload, discBtn); });
            row.appendChild(discBtn);
        }
        return row;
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
            var illHead = _rrEl('div', 'rr-illustration-label-row');
            illHead.appendChild(_rrEl('span', 'rr-illustration-pill', 'Illustration'));
            container.appendChild(illHead);

            var pair = _rrEl('div', 'rr-compare-grid');
            if (lane.flat) {
                var flatBox = _rrEl('div', 'rr-compare-cell is-flat');
                flatBox.appendChild(_rrEl('span', 'rr-compare-tag', 'Flat'));
                flatBox.appendChild(_rrEl('p', '', lane.flat));
                pair.appendChild(flatBox);
            }
            if (lane.working) {
                var workBox = _rrEl('div', 'rr-compare-cell is-working');
                workBox.appendChild(_rrEl('span', 'rr-compare-tag', 'Working'));
                workBox.appendChild(_rrEl('p', '', lane.working));
                pair.appendChild(workBox);
            }
            container.appendChild(pair);
        }

        if (lane.why) {
            var whyRow = _rrEl('p', 'rr-craft-detail');
            whyRow.appendChild(_rrEl('strong', '', 'Why it works: '));
            whyRow.appendChild(document.createTextNode(lane.why));
            container.appendChild(whyRow);
        }
        if (lane.tryIt) {
            var tryRow = _rrEl('p', 'rr-craft-detail');
            tryRow.appendChild(_rrEl('strong', '', 'When to reach for it: '));
            tryRow.appendChild(document.createTextNode(lane.tryIt));
            container.appendChild(tryRow);
        }

        var famousList = Array.isArray(lane.famousExamples) ? lane.famousExamples : [];
        if (famousList.length) {
            var famousBox = _rrEl('div', 'rr-famous-examples');
            famousBox.appendChild(_rrEl('span', 'rr-illustration-pill', 'From famous books'));
            famousList.forEach(function(item) {
                if (!item || (!item.scene && !item.quote)) return;
                var row = _rrEl('div', 'rr-famous-item');
                if (item.book || item.author || item.subtitle) {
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
                if (!item.quote && item.url) {
                    var fallbackLink = _rrLink('Read complete passage ↗', item.url, 'rr-famous-link');
                    if (fallbackLink) {
                        var footer = _rrEl('div', 'rr-famous-footer');
                        footer.appendChild(fallbackLink);
                        row.appendChild(footer);
                    }
                }
                famousBox.appendChild(row);
            });
            container.appendChild(famousBox);
        }

        var anotherEx = lane.anotherExample;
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
            container.appendChild(exBox);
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

            var sceneList = [];
            var allPaths = (typeof paths !== 'undefined' && Array.isArray(paths)) ? paths : [];
            var metaMap = (typeof meta !== 'undefined' && meta && typeof meta === 'object') ? meta : {};
            var _labelFor = function(p) {
                var m = metaMap[p];
                if (m && m.title) return (m.chapter ? m.chapter + ' · ' : '') + m.title;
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
            footer.appendChild(_rrEl('span', 'rr-try-scene-hint', 'Opens a discussion on that scene'));
            container.appendChild(footer);
        }
    }

    function _rrRenderWriterAndQuote(cardData, quoteData, locked) {
        var card = _rrEl('section', 'card rr-writer-quote-card');
        card.appendChild(_rrEl('p', 'rr-section-eyebrow', 'Writer & quote of the day'));

        if (cardData) {
            var body = _rrEl('div', 'reentry-writer-body rr-writer-body');
            if (cardData.image && cardData.image.url && !locked) {
                var img = document.createElement('img');
                img.className = 'reentry-writer-portrait';
                img.width = 84;
                img.height = 104;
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
            } else {
                var initials = String(cardData.name || '?').split(/\s+/).filter(Boolean)
                    .map(function(w) { return w.charAt(0); }).slice(0, 2).join('').toUpperCase();
                var mono = _rrEl('div', 'reentry-writer-portrait is-monogram', initials);
                mono.setAttribute('aria-hidden', 'true');
                body.appendChild(mono);
            }

            var text = _rrEl('div', 'reentry-writer-text');
            var nameLine = _rrEl('p', 'reentry-writer-name', cardData.name || '');
            if (cardData.description) {
                nameLine.appendChild(_rrEl('span', 'reentry-writer-desc', cardData.description));
            }
            text.appendChild(nameLine);

            var facts = Array.isArray(cardData.facts) ? cardData.facts : [];
            if (facts.length) {
                var dl = _rrEl('dl', 'reentry-writer-facts');
                facts.forEach(function(f) {
                    if (!f || !f.text) return;
                    var row = _rrEl('div', 'reentry-writer-fact');
                    if (f.label) row.appendChild(_rrEl('dt', '', f.label));
                    row.appendChild(_rrEl('dd', 'reentry-writer-story', f.text));
                    dl.appendChild(row);
                });
                text.appendChild(dl);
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
            var wItem = {
                id: 'writer:' + String(cardData.title || cardData.name || 'today'),
                kind: 'writer',
                title: cardData.name || cardData.title || 'Writer of the day',
                source: 'Wikipedia',
                url: cardData.page_url || '',
                summary: cardData.description || '',
                facts: cardData.facts || [],
            };
            var wActions = _rrCardActionsRow(wItem, { canRead: false, canSave: true }, _rrLastData);
            if (wActions) text.appendChild(wActions);
            body.appendChild(text);
            card.appendChild(body);
        }

        if (quoteData && quoteData.text) {
            var qBox = _rrEl('figure', 'rr-quote-block');
            var bq = _rrEl('blockquote', 'rr-quote-text', '“' + quoteData.text + '”');
            qBox.appendChild(bq);
            var cap = _rrEl('figcaption', 'rr-quote-caption');
            var attrib = [];
            if (quoteData.source) {
                attrib.push(quoteData.speaker_kind === 'work' ? ('from ' + quoteData.source) : quoteData.source);
            }
            if (attrib.length) cap.appendChild(document.createTextNode('— ' + attrib.join('') + ' · '));
            if (quoteData.url) cap.appendChild(_rrLink('Wikiquote', quoteData.url));
            qBox.appendChild(cap);
            var qActions = _rrCardActionsRow({
                id: 'quote:' + String((cardData && cardData.title) || 'today'),
                kind: 'quote',
                title: (cardData && cardData.name ? cardData.name + ' quote' : 'Quote of the day'),
                source: quoteData.source || 'Wikiquote',
                url: quoteData.url || '',
                summary: quoteData.text,
            }, { canRead: false, canSave: false }, _rrLastData);
            if (qActions) qBox.appendChild(qActions);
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

            var otdPrefix = (kindLabel ? kindLabel + ' ' : '') + (ev.year ? String(ev.year) : '');
            var otdActions = _rrCardActionsRow({
                id: 'otd:' + String(ev.year || '') + ':' + String(ev.text).slice(0, 24),
                kind: 'on_this_day',
                title: (otdPrefix ? otdPrefix.trim() + ': ' : '') + ev.text,
                source: 'Wikipedia On This Day',
                url: ev.url || '',
                summary: ev.text,
            }, { canRead: false, canSave: false }, _rrLastData);
            if (otdActions) body.appendChild(otdActions);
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
        var status = _rrEl('div', 'rr-masthead-meta', 'Gathering today’s literary feeds…');
        head.appendChild(status);
        mount.appendChild(head);

        var skLead = _rrEl('div', 'card rr-skeleton-card');
        skLead.setAttribute('aria-hidden', 'true');
        for (var i = 0; i < 4; i++) skLead.appendChild(_rrEl('span', i === 0 ? 'rr-sk-line is-wide' : 'rr-sk-line'));
        mount.appendChild(skLead);
    }

    function _rrRequestRefresh(btn) {
        if (!btn) return;
        _rrSelectedDate = '';
        btn.disabled = true;
        btn.textContent = 'Refreshing…';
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
                    btn.textContent = 'Refresh';
                    if (typeof sidebarShowToast === 'function' && res.body && res.body.error) {
                        sidebarShowToast(res.body.error, res.status !== 429);
                    }
                    return;
                }
                _rrPollNow(800);
            })
            .catch(function() {
                btn.disabled = false;
                btn.textContent = 'Refresh';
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
        var close = _rrEl('button', 'ledger-close', '×');
        close.id = 'rrWhyNotClose';
        close.type = 'button';
        close.setAttribute('aria-label', 'Close');
        close.addEventListener('click', function() { dlg.close(); });
        head.appendChild(close);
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
        } catch(e) {
            return iso;
        }
    }

    function _rrRenderLiteraryAgents(agentsData, locked) {
        var block = agentsData && typeof agentsData === 'object' ? agentsData : {};
        var handles = Array.isArray(block.handles) ? block.handles : [];
        var posts = Array.isArray(block.posts) ? block.posts : [];
        var deal = block.deal && typeof block.deal === 'object' ? block.deal : null;
        if (!handles.length && !posts.length && !deal) return null;

        var sec = _rrEl('section', 'card rr-agents-card');
        sec.appendChild(_rrEl('p', 'rr-section-eyebrow', 'Literary agents'));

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
            var dealActions = _rrCardActionsRow(deal, { canRead: true, canSave: true }, _rrLastData);
            if (dealActions) dealBox.appendChild(dealActions);
            sec.appendChild(dealBox);
        }

        if (posts.length) {
            var list = _rrEl('ul', 'rr-agents-list');
            posts.forEach(function(post) {
                if (!post || !post.text) return;
                var li = _rrEl('li', 'rr-agent-post');
                var head = _rrEl('div', 'rr-agent-post-head');
                head.appendChild(_rrLink(post.author || ('@' + (post.handle || '')), post.url, 'rr-agent-handle'));
                if (post.repost) head.appendChild(_rrEl('span', 'rr-badge', 'Repost'));
                if (post.published_at) head.appendChild(_rrEl('span', 'rr-agent-date', String(post.published_at).slice(0, 10)));
                li.appendChild(head);
                li.appendChild(_rrEl('p', 'rr-agent-text', post.text));
                var postActions = _rrCardActionsRow({
                    id: post.id || ('bsky:' + String(post.handle || '')),
                    kind: 'agent',
                    title: (post.author || '@' + (post.handle || '')) + ': ' + post.text.slice(0, 100),
                    source: post.author || 'Bluesky',
                    url: post.url || '',
                    summary: post.text,
                    published_at: post.published_at || '',
                }, { canRead: false, canSave: true }, _rrLastData);
                if (postActions) li.appendChild(postActions);
                list.appendChild(li);
            });
            sec.appendChild(list);
        } else if (!deal && handles.length) {
            sec.appendChild(_rrEl('p', 'rr-empty-note', 'No new Bluesky posts from your followed agents in the last 3 days.'));
        }
        return sec;
    }

    function _rrRenderForums(forumsData) {
        var block = forumsData && typeof forumsData === 'object' ? forumsData : {};
        if (!block.enabled) return null;
        var posts = Array.isArray(block.posts) ? block.posts : [];
        var sec = _rrEl('section', 'card rr-forums-card');
        sec.appendChild(_rrEl('p', 'rr-section-eyebrow', 'Writing forums'));
        if (!posts.length) {
            sec.appendChild(_rrEl('p', 'rr-empty-note', 'No public forum threads available right now.'));
            return sec;
        }
        var ul = _rrEl('ul', 'rr-agents-list');
        posts.forEach(function(post) {
            if (!post || !post.title) return;
            var li = _rrEl('li', 'rr-agent-post');
            var head = _rrEl('div', 'rr-agent-post-head');
            if (post.source) head.appendChild(_rrEl('span', 'rr-badge', post.source));
            if (post.published_at) head.appendChild(_rrEl('span', 'rr-agent-date', String(post.published_at).slice(0, 10)));
            li.appendChild(head);
            var t = _rrEl('p', 'rr-forum-title');
            t.appendChild(_rrLink(post.title, post.url, 'rr-article-link'));
            li.appendChild(t);
            if (post.summary) li.appendChild(_rrEl('p', 'rr-agent-text', post.summary));
            var fActions = _rrCardActionsRow(post, { canRead: false, canSave: true }, _rrLastData);
            if (fActions) li.appendChild(fActions);
            ul.appendChild(li);
        });
        sec.appendChild(ul);
        return sec;
    }

    function _rrOpenSavedView() {
        _rrViewMode = 'saved';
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

    function _rrRenderState(mount, data) {
        _rrLastData = data;
        if (data && Array.isArray(data.saved_ids)) _rrSyncSavedSet(data.saved_ids);
        mount.innerHTML = '';

        if (!data || data.enabled === false) {
            var offCard = _rrEl('section', 'card rr-empty-card');
            offCard.appendChild(_rrEl('h2', '', 'Reading Room is turned off'));
            offCard.appendChild(_rrEl('p', '', 'Turn it back on in Settings to browse today’s literary issue.'));
            mount.appendChild(offCard);
            return;
        }

        if (_rrViewMode === 'saved') {
            var sm = _rrEl('header', 'rr-masthead');
            var sl = _rrEl('div', 'rr-masthead-title-wrap');
            sl.appendChild(_rrEl('p', 'rr-masthead-kicker', 'Saved items'));
            sl.appendChild(_rrEl('h2', 'rr-masthead-date', 'Bookmarks'));
            sm.appendChild(sl);
            var sr = _rrEl('div', 'rr-masthead-controls');
            var backBtn = _rrEl('button', 'reentry-text-btn rr-back-issue-btn', '← Back to issue');
            backBtn.type = 'button';
            backBtn.addEventListener('click', function() {
                _rrViewMode = 'issue';
                _rrRenderState(mount, _rrLastData);
            });
            sr.appendChild(backBtn);
            sm.appendChild(sr);
            mount.appendChild(sm);

            if (!_rrSavedItems.length) {
                var emptySaved = _rrEl('section', 'card rr-empty-card');
                emptySaved.appendChild(_rrEl('h2', '', 'No saved items yet'));
                emptySaved.appendChild(_rrEl('p', '', 'Click Save on any Reading Room story, writer, or post to keep it here.'));
                mount.appendChild(emptySaved);
            } else {
                var sList = _rrEl('section', 'rr-picks-grid');
                sList.setAttribute('aria-label', 'Saved bookmarks');
                _rrSavedItems.forEach(function(item) {
                    sList.appendChild(_rrArticleCard(item, false, !!data.locked));
                });
                mount.appendChild(sList);
            }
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
        var bits = [];
        if (data.building) {
            bits.push('Building today’s issue…');
        } else if (data.built_at) {
            var builtClock = _rrFormatBuiltTime(data.built_at);
            if (builtClock) bits.push('Built ' + builtClock);
            bits.push(String(data.sources_ok || 0) + ' of ' + String(data.sources_total || 0) + ' sources');
            if (issue && issue.mode === 'curator') bits.push('Curator');
        }
        right.appendChild(_rrEl('span', 'rr-masthead-status', bits.join(' · ')));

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
            savedBtn.addEventListener('click', _rrOpenSavedView);
            right.appendChild(savedBtn);
        }

        if (issue && issue.mode === 'curator') {
            var whyBtn = _rrEl('button', 'reentry-text-btn rr-whynot-btn', 'Why not?');
            whyBtn.type = 'button';
            whyBtn.addEventListener('click', function() { _rrOpenWhyNotDialog(issue); });
            right.appendChild(whyBtn);
        }

        if (!data.locked && !window.PROSEVIEW_STATIC && !isHistorical) {
            var refreshBtn = _rrEl('button', 'reentry-text-btn rr-refresh-btn', data.building ? 'Building…' : 'Refresh');
            refreshBtn.type = 'button';
            refreshBtn.disabled = !!data.building;
            refreshBtn.addEventListener('click', function() { _rrRequestRefresh(refreshBtn); });
            right.appendChild(refreshBtn);
        }
        masthead.appendChild(right);
        mount.appendChild(masthead);

        var pastDates = Array.isArray(data.past_dates) ? data.past_dates : [];
        if (pastDates.length > 1) {
            var archiveRow = _rrEl('nav', 'rr-past-dates');
            archiveRow.setAttribute('aria-label', 'Past issues');
            archiveRow.appendChild(_rrEl('span', 'rr-past-label', 'Issues:'));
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
            mount.appendChild(archiveRow);
        }

        if (data.locked) {
            mount.appendChild(_rrEl('p', 'rr-locked-note', 'Privacy screen is active. Showing the last cached issue with remote images hidden.'));
        }

        if (!issue && data.building) {
            var sk = _rrEl('div', 'card rr-skeleton-card');
            sk.setAttribute('aria-hidden', 'true');
            for (var i = 0; i < 4; i++) sk.appendChild(_rrEl('span', i === 0 ? 'rr-sk-line is-wide' : 'rr-sk-line'));
            mount.appendChild(sk);
        } else if (!issue) {
            var empty = _rrEl('section', 'card rr-empty-card');
            empty.appendChild(_rrEl('h2', '', 'No issue cached yet'));
            empty.appendChild(_rrEl('p', '', 'Unlock the privacy screen or click Refresh to build today’s Reading Room issue.'));
            mount.appendChild(empty);
        } else {
            if (issue.lead) {
                mount.appendChild(_rrArticleCard(issue.lead, true, !!data.locked));
            }
            var picks = Array.isArray(issue.picks) ? issue.picks : [];
            if (picks.length) {
                var grid = _rrEl('section', 'rr-picks-grid');
                grid.setAttribute('aria-label', 'More picks');
                picks.forEach(function(pick) {
                    if (pick) grid.appendChild(_rrArticleCard(pick, false, !!data.locked));
                });
                mount.appendChild(grid);
            }
        }

        var craftSlot = _rrEl('section', 'card rr-craft-card');
        _rrRenderCraftCard(craftSlot, data);
        if (!craftSlot.hidden) mount.appendChild(craftSlot);

        var agentsCard = _rrRenderLiteraryAgents(issue && issue.literary_agents, !!data.locked);
        if (agentsCard) mount.appendChild(agentsCard);

        var companionGrid = _rrEl('div', 'rr-companion-grid');
        companionGrid.appendChild(_rrRenderWriterAndQuote(issue && issue.writer, issue && issue.quote, !!data.locked));
        companionGrid.appendChild(_rrRenderOnThisDay(issue && issue.on_this_day, !!data.locked));
        mount.appendChild(companionGrid);

        var forumsCard = _rrRenderForums(issue && issue.forums);
        if (forumsCard) mount.appendChild(forumsCard);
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
        if (dateStr !== undefined) _rrSelectedDate = String(dateStr || '').trim();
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

    function _rrRenderSourcesSettings(sources, disabled) {
        var box = document.getElementById('settingsReadingRoomSources');
        if (!box) return;
        box.innerHTML = '';
        (Array.isArray(sources) ? sources : []).forEach(function(src) {
            if (!src || !src.id) return;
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
            box.appendChild(lbl);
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
        if (curNote) {
            if (data.curator === 'off') {
                curNote.textContent = 'Using deterministic rules only.';
            } else if (data.resolved_curator) {
                curNote.textContent = 'Using ' + data.resolved_curator + ' (isolated, tools off).';
            } else {
                curNote.textContent = data.curator_reason || 'Falling back to rules until a tools-off curator is available.';
            }
        }
    }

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
                    agEl.value = Array.isArray(data.literary_agents) ? data.literary_agents.join(', ') : '';
                    agEl.disabled = off;
                }
                if (agSave) agSave.disabled = off;
                if (stEl) stEl.textContent = '';
                _rrRenderSourcesSettings(data.sources, off);
            })
            .catch(function() {});
    };

    window.saveReadingRoomAgents = function() {
        var agEl = document.getElementById('settingsReadingRoomAgents');
        var stEl = document.getElementById('settingsReadingRoomAgentsStatus');
        if (!agEl) return;
        var raw = String(agEl.value || '');
        var handles = raw.split(/[\s,]+/).map(function(s) {
            return s.trim().replace(/^@+/, '').toLowerCase();
        }).filter(Boolean);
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
                agEl.value = Array.isArray(res.data.literary_agents) ? res.data.literary_agents.join(', ') : '';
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
                _rrRenderSourcesSettings(data.sources, !on);
                if (!on && typeof currentTab === 'string' && currentTab === 'reading-room' && typeof showTab === 'function') {
                    showTab('overview');
                } else if (typeof currentTab === 'string' && currentTab === 'reading-room') {
                    _rrLoadIssue();
                }
            })
            .catch(function() {});
    };

    var activePanel = document.getElementById('tab-reading-room');
    if (activePanel && activePanel.classList.contains('active') && !activePanel.hidden && !window.PROSEVIEW_STATIC) {
        window.buildReadingRoomTab();
    }
})();
