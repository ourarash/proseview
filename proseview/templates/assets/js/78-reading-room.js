// ── Reading Room: daily literature curator tab ──────────────────────
(function() {
    var _rrPollTimer = 0;
    var _rrLastData = null;
    var _rrCraftOffset = 0;
    var _rrCraftAnchorKey = '';
    var _rrCraftExamples = Object.create(null);
    var _rrCraftFreshKey = '';
    var _rrCraftPendingKey = '';
    var _rrCraftStyle = 'default';
    var _rrCraftPicker = null;
    var _rrLoading = false;
    var _rrSelectedDate = '';
    var _rrSectionTab = 'all';
    var _rrFilterKind = 'all';
    var _rrStreamMaxH = 0;
    var _rrStreamIssueKey = '';
    window.addEventListener('resize', function() { _rrStreamMaxH = 0; });
    var _rrSavedIds = Object.create(null);
    var _rrSavedItems = [];
    var _rrSavedOpen = false;
    var _rrKbIndex = -1;
    var _rrVisibleCards = [];
    var _rrReadMinutesById = Object.create(null);
    var _rrReaderReturnId = '';
    var _rrLoadSeq = 0;
    var _rrWasBuilding = false;
    var _rrPendingRefresh = false;
    var _rrPage = 0;
    var _rrMoreCount = 0;
    var TEXT_SCALE_KEY = 'proseview-rr-text-scale';
    var _rrTextPct = (function() {
        try {
            var n = parseInt(localStorage.getItem(TEXT_SCALE_KEY) || '', 10);
            if (n >= 85 && n <= 150) return n;
        } catch (e) {}
        return 100;
    })();
    var _rrActivePopover = null;
    var _rrActivePopoverTrigger = null;
    var _rrPopoverDocHandler = null;
    var _rrPopoverScrollHandler = null;
    var _rrPopoverKeyHandler = null;

    function _rrPositionAnchoredPopover(triggerEl, pop) {
        if (!triggerEl || !pop || !pop.isConnected || !triggerEl.isConnected) return;
        var tr = triggerEl.getBoundingClientRect();
        var pr = pop.getBoundingClientRect();
        var vw = window.innerWidth || document.documentElement.clientWidth || 1200;
        var vh = window.innerHeight || document.documentElement.clientHeight || 800;
        var top = tr.bottom + 8;
        if (top + pr.height > vh - 12 && tr.top - pr.height - 8 > 12) {
            top = tr.top - pr.height - 8;
        }
        top = Math.max(12, Math.min(vh - pr.height - 12, top));
        var left = Math.max(12, Math.min(vw - pr.width - 12, tr.left));
        if (tr.right - pr.width >= 12 && tr.left + pr.width > vw - 12) {
            left = tr.right - pr.width;
        }
        pop.style.top = Math.round(top) + 'px';
        pop.style.left = Math.round(left) + 'px';
    }

    function _rrCloseInfoPopover() {
        if (_rrActivePopover && _rrActivePopover.parentNode) {
            _rrActivePopover.parentNode.removeChild(_rrActivePopover);
        }
        if (_rrActivePopoverTrigger) {
            _rrActivePopoverTrigger.setAttribute('aria-expanded', 'false');
        }
        if (_rrPopoverDocHandler) {
            document.removeEventListener('mousedown', _rrPopoverDocHandler, true);
            _rrPopoverDocHandler = null;
        }
        if (_rrPopoverScrollHandler) {
            document.removeEventListener('scroll', _rrPopoverScrollHandler, true);
            window.removeEventListener('resize', _rrPopoverScrollHandler);
            _rrPopoverScrollHandler = null;
        }
        if (_rrPopoverKeyHandler) {
            document.removeEventListener('keydown', _rrPopoverKeyHandler, true);
            _rrPopoverKeyHandler = null;
        }
        _rrActivePopover = null;
        _rrActivePopoverTrigger = null;
    }

    function _rrOpenAnchoredPopover(triggerEl, extraCls, buildContent) {
        if (!triggerEl) return;
        if (_rrActivePopoverTrigger === triggerEl && _rrActivePopover) {
            _rrCloseInfoPopover();
            return;
        }
        _rrCloseInfoPopover();
        var pop = _rrEl('div', 'rr-floating-popover ' + (extraCls || ''));
        pop.setAttribute('role', 'dialog');
        buildContent(pop);
        document.body.appendChild(pop);

        _rrPositionAnchoredPopover(triggerEl, pop);

        triggerEl.setAttribute('aria-expanded', 'true');
        _rrActivePopover = pop;
        _rrActivePopoverTrigger = triggerEl;

        _rrPopoverDocHandler = function(ev) {
            if (!pop.contains(ev.target) && !triggerEl.contains(ev.target)) {
                _rrCloseInfoPopover();
            }
        };
        _rrPopoverScrollHandler = function() {
            _rrPositionAnchoredPopover(triggerEl, pop);
        };
        _rrPopoverKeyHandler = function(ev) {
            if (ev.key === 'Escape') _rrCloseInfoPopover();
        };
        document.addEventListener('mousedown', _rrPopoverDocHandler, true);
        document.addEventListener('scroll', _rrPopoverScrollHandler, true);
        window.addEventListener('resize', _rrPopoverScrollHandler);
        document.addEventListener('keydown', _rrPopoverKeyHandler, true);
    }

    function _rrActivateOnKey(el, fn) {
        el.addEventListener('keydown', function(ev) {
            if (ev.key === 'Enter' || ev.key === ' ') {
                ev.preventDefault();
                ev.stopPropagation();
                fn();
            }
        });
    }

    function _rrOpenCardWhyPopover(triggerEl, card, issueData) {
        var meta = (card && card.selection_meta) || {};
        _rrOpenAnchoredPopover(triggerEl, 'rr-why-popover', function(pop) {
            var head = _rrEl('div', 'rr-pop-head');
            head.appendChild(_rrEl('strong', 'rr-pop-title', 'Why this article was selected'));
            var closeX = _rrEl('span', 'rr-pop-close', '×');
            closeX.setAttribute('role', 'button');
            closeX.tabIndex = 0;
            closeX.setAttribute('aria-label', 'Close selection explanation');
            closeX.addEventListener('click', function(ev) { ev.stopPropagation(); _rrCloseInfoPopover(); });
            _rrActivateOnKey(closeX, _rrCloseInfoPopover);
            head.appendChild(closeX);
            pop.appendChild(head);

            var methodLabel = 'Selected by priority score';
            var ag = _rrCapWord((issueData && issueData.agent) || 'Claude');
            var explainText = 'Picked automatically by the pre-filter score below (min 0.70 pts).';
            if (meta.picked_by === 'curator') {
                var md = issueData && issueData.curator_model ? ' (' + issueData.curator_model + ')' : '';
                methodLabel = 'Chosen by ' + ag + ' curator' + md;
                var poolLimit = Math.min(60, Number(meta.candidate_count) || 60);
                explainText = ag + ' picks 5 highlights editorially from the top ' + poolLimit + ' candidates ranked by the pre-filter score below.';
            } else if (meta.picked_by === 'extra_fill') {
                methodLabel = 'Filled Page-1 slot by priority score';
                explainText = 'Added from the highest-scoring remaining candidates to fill your Page-1 count.';
            }
            var rankText = (meta.rank && meta.candidate_count)
                ? ('Rank #' + meta.rank + ' of ' + meta.candidate_count + ' candidates')
                : '';
            pop.appendChild(_rrEl('p', 'rr-pop-method', rankText ? (methodLabel + ' · ' + rankText) : methodLabel));
            pop.appendChild(_rrEl('p', 'rr-pop-sub', explainText));

            if (typeof meta.age_days === 'number' && typeof meta.window_days === 'number') {
                var ageText = meta.age_days < 0.5 ? 'Published today' : ('Published ' + meta.age_days + 'd ago');
                pop.appendChild(_rrEl('p', 'rr-pop-sub', ageText + ' (within ' + meta.window_days + 'd window for ' + (card.kind || 'article') + ').'));
            }

            if (typeof meta.score === 'number') {
                var grid = _rrEl('dl', 'rr-pop-metrics');
                var addRow = function(k, v, cls) {
                    var dt = _rrEl('dt', cls || '', k);
                    var dd = _rrEl('dd', cls || '', v);
                    grid.appendChild(dt);
                    grid.appendChild(dd);
                };
                addRow('Pre-filter score', Number(meta.score).toFixed(2) + ' / 1.57 pts', 'is-total');
                addRow('Outlet weight (' + (meta.source_weight != null ? meta.source_weight : '1.0') + '×)', '+' + Number(meta.source_pts || 0).toFixed(2) + ' / 0.69 pts');
                addRow('RSS blurb length', '+' + Number(meta.summary_pts || 0).toFixed(2) + ' / 0.45 pts');
                addRow('Freshness decay', '+' + Number(meta.freshness_pts || 0).toFixed(2) + ' / 0.35 pts');
                var imgPts = Number(meta.image_pts || 0);
                addRow('Thumbnail image', (imgPts > 0 ? '+' : '') + imgPts.toFixed(2) + ' / 0.08 pts');
                pop.appendChild(grid);
            }

            if (meta.also_in_count > 0) {
                pop.appendChild(_rrEl('p', 'rr-pop-foot', 'Merged ' + (meta.also_in_count + 1) + ' matching outlet reports into one story.'));
            }
            if (card && card.article_grounded) {
                pop.appendChild(_rrEl('p', 'rr-pop-foot', 'Summary and “Why read” note were generated from the full fetched article text.'));
            } else if (card && card.reason) {
                pop.appendChild(_rrEl('p', 'rr-pop-foot', 'Curator’s note was written by ' + ag + ' from RSS metadata (full text not fetched).'));
            }
        });
    }

    function _rrOpenFunnelPopover(triggerEl, data) {
        var issue = (data && data.issue) || {};
        var s = issue.selection_summary || {};
        var featuredFallback = (issue.lead ? 1 : 0) + (Array.isArray(issue.picks) ? issue.picks.length : 0);
        var rawFetched = typeof s.raw_fetched === 'number' ? s.raw_fetched : null;
        var preFiltered = typeof s.pre_filtered === 'number' ? s.pre_filtered : (typeof issue.pre_filtered_count === 'number' ? issue.pre_filtered_count : 0);
        var candidates = typeof s.candidates === 'number' ? s.candidates : (typeof issue.candidate_count === 'number' ? issue.candidate_count : 0);
        var curatorPool = typeof s.curator_pool === 'number' ? s.curator_pool : 0;
        var featured = typeof s.featured === 'number' ? s.featured : featuredFallback;
        var extraCount = typeof s.extra_count === 'number' ? s.extra_count : (Array.isArray(issue.extra_picks) ? issue.extra_picks.length : 0);
        var rejectedCount = typeof s.rejected_count === 'number' ? s.rejected_count : (Array.isArray(issue.rejected) ? issue.rejected.length : 0);
        var feedErrors = typeof s.feed_errors === 'number' ? s.feed_errors : Object.keys(issue.feed_errors || {}).length;

        _rrOpenAnchoredPopover(triggerEl, 'rr-funnel-popover', function(pop) {
            var head = _rrEl('div', 'rr-pop-head');
            head.appendChild(_rrEl('strong', 'rr-pop-title', 'How today’s Reading Room was selected'));
            var closeX = _rrEl('span', 'rr-pop-close', '×');
            closeX.setAttribute('role', 'button');
            closeX.tabIndex = 0;
            closeX.setAttribute('aria-label', 'Close selection funnel');
            closeX.addEventListener('click', function(ev) { ev.stopPropagation(); _rrCloseInfoPopover(); });
            _rrActivateOnKey(closeX, _rrCloseInfoPopover);
            head.appendChild(closeX);
            pop.appendChild(head);

            var steps = _rrEl('ol', 'rr-funnel-steps');
            var s1 = _rrEl('li', '');
            s1.appendChild(_rrEl('strong', '', 'Gather & filter feeds: '));
            s1.appendChild(document.createTextNode(
                (rawFetched !== null ? (rawFetched + ' feed items fetched') : (String(data.sources_ok || 0) + ' of ' + String(data.sources_total || 0) + ' feeds loaded')) +
                (feedErrors ? (' (' + feedErrors + ' feed errors)') : '') +
                '. Dropped ' + preFiltered + ' roundups or previously featured stories; grouped duplicate outlets.'
            ));
            steps.appendChild(s1);

            var s2 = _rrEl('li', '');
            s2.appendChild(_rrEl('strong', '', 'Rank candidates: '));
            s2.appendChild(document.createTextNode(
                candidates + ' unique candidates scored by outlet weight (0.55×), summary depth (0.45×), recency (0.35×), and image (+0.08).' +
                (curatorPool ? (' Top ' + curatorPool + ' entered the curator pool.') : '')
            ));
            steps.appendChild(s2);

            var s3 = _rrEl('li', '');
            s3.appendChild(_rrEl('strong', '', 'Curate & enforce diversity: '));
            s3.appendChild(document.createTextNode(
                'Picked ' + featured + ' featured items (open-access Lead, ≤2 news, ≤1 AI & publishing)' +
                (extraCount ? (' + ' + extraCount + ' top-scoring candidates available in the grid') : '') +
                (rejectedCount ? ('. Filtered out ' + rejectedCount + ' low-value/rule-dropped items.') : '.')
            ));
            steps.appendChild(s3);
            pop.appendChild(steps);

            var rejMap = s.rejected_counts || {};
            var rejKeys = Object.keys(rejMap);
            if (rejKeys.length) {
                var chips = _rrEl('p', 'rr-pop-foot');
                chips.textContent = 'Filtered reasons: ' + rejKeys.map(function(k) {
                    return String(k).replace(/^rule:/, '') + ' (' + rejMap[k] + ')';
                }).join(' · ');
                pop.appendChild(chips);
            }
        });
    }

    function _rrApplyTextPct(pct, persist) {
        var clamped = Math.max(85, Math.min(150, Math.round((Number(pct) || 100) / 5) * 5));
        _rrTextPct = clamped;
        document.documentElement.style.setProperty('--rr-scale', (clamped / 100).toFixed(2));
        document.querySelectorAll('.rr-text-size-slider').forEach(function(el) {
            if (String(el.value) !== String(clamped)) el.value = String(clamped);
        });
        document.querySelectorAll('.rr-text-size-out').forEach(function(el) {
            el.textContent = String(clamped) + '%';
        });
        if (persist) {
            try { localStorage.setItem(TEXT_SCALE_KEY, String(clamped)); } catch (e) {}
        }
    }
    _rrApplyTextPct(_rrTextPct, false);

    function _rrMakeTextSizeControl() {
        var wrap = _rrEl('label', 'rr-text-size-ctrl');
        wrap.title = 'Adjust Reading Room text size (images stay fixed) · Double-click label to reset';
        var lbl = _rrEl('span', 'rr-text-size-label', 'Text');
        var slider = document.createElement('input');
        slider.type = 'range';
        slider.className = 'rr-text-size-slider';
        slider.min = '85';
        slider.max = '150';
        slider.step = '5';
        slider.value = String(_rrTextPct);
        slider.setAttribute('aria-label', 'Reading Room text size');
        var out = _rrEl('output', 'rr-text-size-out', String(_rrTextPct) + '%');
        slider.addEventListener('input', function() { _rrApplyTextPct(slider.value, true); });
        slider.addEventListener('change', function() { _rrApplyTextPct(slider.value, true); });
        lbl.addEventListener('dblclick', function(ev) {
            ev.preventDefault();
            _rrApplyTextPct(100, true);
        });
        out.addEventListener('dblclick', function(ev) {
            ev.preventDefault();
            _rrApplyTextPct(100, true);
        });
        wrap.appendChild(lbl);
        wrap.appendChild(slider);
        wrap.appendChild(out);
        return wrap;
    }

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
        var cid = card.id ? String(card.id) : '';
        var explicit = Number(card.read_minutes || (cid ? _rrReadMinutesById[cid] : 0) || 0);
        if (explicit > 0) return String(Math.round(explicit)) + ' min read';
        var words = Number(card.word_count || 0);
        if (words >= 120) return String(Math.max(1, Math.round(words / 220))) + ' min read';
        return '';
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

    function _rrFormatShortDate(iso) {
        if (!iso) return '';
        var s = String(iso).slice(0, 10);
        var parts = s.split('-');
        if (parts.length !== 3) return s;
        var dt = new Date(Number(parts[0]), Number(parts[1]) - 1, Number(parts[2]));
        if (isNaN(dt.getTime())) return s;
        try {
            return dt.toLocaleDateString([], { month: 'short', day: 'numeric' });
        } catch (e) {
            return s;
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

    function _rrBadgesNode(card, compact, issueData) {
        var row = _rrEl('div', 'rr-badges');
        if (card.kind) row.appendChild(_rrEl('span', 'rr-badge rr-kind-badge', card.kind));
        if (card.subscriber) row.appendChild(_rrEl('span', 'rr-badge rr-sub-badge', 'Subscriber'));
        if (card.ai_publishing) row.appendChild(_rrEl('span', 'rr-badge rr-ai-badge', 'AI & publishing'));
        if (card.selection_meta && card.selection_meta.picked_by === 'extra_fill') {
            var fillBadge = _rrEl('span', 'rr-badge rr-fill-badge', 'Score pick');
            fillBadge.title = 'Added from top-scoring candidates to fill your Page-1 target';
            row.appendChild(fillBadge);
        }
        if (card && card.selection_meta) {
            var why = _rrEl('span', 'info-tip rr-why-info', 'i');
            why.setAttribute('role', 'button');
            why.tabIndex = 0;
            why.setAttribute('aria-label', 'Why this article was selected');
            why.setAttribute('aria-expanded', 'false');
            why.title = 'Why this article was selected';
            var openWhy = function() { _rrOpenCardWhyPopover(why, card, issueData); };
            why.addEventListener('click', function(ev) {
                ev.preventDefault();
                ev.stopPropagation();
                openWhy();
            });
            _rrActivateOnKey(why, openWhy);
            row.appendChild(why);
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

    function _rrRenderInlineRuns(parent, runs) {
        (Array.isArray(runs) ? runs : []).forEach(function(run) {
            if (!run) return;
            if (run.br) {
                parent.appendChild(document.createElement('br'));
                return;
            }
            var text = String(run.text || '');
            if (!text) return;
            var node = document.createTextNode(text);
            if (run.code) {
                var codeEl = document.createElement('code');
                codeEl.appendChild(node);
                node = codeEl;
            }
            if (run.italic) {
                var emEl = document.createElement('em');
                emEl.appendChild(node);
                node = emEl;
            }
            if (run.bold) {
                var strongEl = document.createElement('strong');
                strongEl.appendChild(node);
                node = strongEl;
            }
            if (run.href) {
                var safeHref = _rrSafeHttpUrl(run.href);
                if (safeHref) {
                    var aEl = document.createElement('a');
                    aEl.className = 'rr-reader-link';
                    aEl.href = safeHref;
                    aEl.target = '_blank';
                    aEl.rel = 'noopener noreferrer';
                    aEl.appendChild(node);
                    node = aEl;
                }
            }
            parent.appendChild(node);
        });
    }

    function _rrRenderArticleBlocks(body, blocks) {
        var listEl = null;
        var listOrdered = null;
        (Array.isArray(blocks) ? blocks : []).forEach(function(blk) {
            if (!blk) return;
            var tag = String(blk.tag || 'p').toLowerCase();
            var runs = Array.isArray(blk.runs) ? blk.runs : [];
            if (!runs.length) return;
            if (tag === 'li') {
                var isOrdered = !!blk.ordered;
                if (!listEl || listOrdered !== isOrdered) {
                    listEl = document.createElement(isOrdered ? 'ol' : 'ul');
                    listEl.className = 'rr-reader-list';
                    body.appendChild(listEl);
                    listOrdered = isOrdered;
                }
                var li = document.createElement('li');
                _rrRenderInlineRuns(li, runs);
                listEl.appendChild(li);
                return;
            }
            listEl = null;
            listOrdered = null;
            var el;
            if (tag === 'h2' || tag === 'h3' || tag === 'h4') {
                el = document.createElement('h3');
                el.className = 'rr-reader-heading is-' + tag;
            } else if (tag === 'blockquote') {
                el = document.createElement('blockquote');
                el.className = 'rr-reader-quote';
            } else {
                el = document.createElement('p');
                el.className = 'rr-reader-para';
            }
            _rrRenderInlineRuns(el, runs);
            body.appendChild(el);
        });
    }

    function _rrRestoreReaderFocus() {
        var targetId = _rrReaderReturnId;
        _rrReaderReturnId = '';
        var mount = document.getElementById('readingRoomContent');
        if (!mount) return;
        if (targetId) {
            var cards = mount.querySelectorAll('[data-rr-item-id]');
            for (var i = 0; i < cards.length; i++) {
                if (cards[i].dataset && cards[i].dataset.rrItemId === targetId) {
                    var el = cards[i].querySelector('.rr-article-link, .rr-read-btn, button');
                    if (el && typeof el.focus === 'function') {
                        el.focus({ preventScroll: true });
                        return;
                    }
                }
            }
        }
        var fallback = mount.querySelector('.rr-article-link, .rr-refresh-btn');
        if (fallback && typeof fallback.focus === 'function') {
            fallback.focus({ preventScroll: true });
        }
    }

    function _rrOpenReader(itemPayload, navList) {
        if (!itemPayload || !itemPayload.id || window.PROSEVIEW_STATIC) return;
        _rrCloseInfoPopover();
        _rrMarkRead(itemPayload.id);
        _rrReaderReturnId = String(itemPayload.id || '');

        var items = (Array.isArray(navList) && navList.length ? navList : [itemPayload]).filter(function(item) { return item && item.kind !== 'forum'; });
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
            if (dlg.style.left) {
                var curL = parseFloat(dlg.style.left) || 0;
                var maxL = Math.max(8, window.innerWidth - clamped - 8);
                if (curL > maxL) dlg.style.left = Math.round(maxL) + 'px';
            }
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
            dlg.style.margin = '';
            dlg.style.left = '';
            dlg.style.top = '';
            dlg.style.right = '';
            dlg.style.bottom = '';
            try { localStorage.removeItem('proseview-rr-reader-width'); } catch (e) {}
        });
        resizeHandle.addEventListener('keydown', function(ev) {
            if (ev.key !== 'ArrowLeft' && ev.key !== 'ArrowRight') return;
            ev.preventDefault();
            ev.stopPropagation();
            var step = (ev.shiftKey ? 80 : 32) * (ev.key === 'ArrowRight' ? 1 : -1);
            _applyReaderWidth(dlg.getBoundingClientRect().width + step, true);
        });

        var head = _rrEl('div', 'ledger-head rr-reader-head');
        head.title = 'Drag header to move reader';
        head.addEventListener('pointerdown', function(ev) {
            if (ev.button !== 0 || window.innerWidth <= 600) return;
            if (ev.target && ev.target.closest && ev.target.closest('button, a, input, select, textarea, label, .rr-reader-resize')) return;
            ev.preventDefault();
            var rect = dlg.getBoundingClientRect();
            var startX = ev.clientX;
            var startY = ev.clientY;
            var origL = rect.left;
            var origT = rect.top;
            dlg.style.margin = '0';
            dlg.style.right = 'auto';
            dlg.style.bottom = 'auto';
            dlg.style.left = Math.round(origL) + 'px';
            dlg.style.top = Math.round(origT) + 'px';
            dlg.classList.add('is-moving');
            var onMove = function(mEv) {
                var vw = window.innerWidth || document.documentElement.clientWidth || 1200;
                var vh = window.innerHeight || document.documentElement.clientHeight || 800;
                var maxL = Math.max(8, vw - rect.width - 8);
                var maxT = Math.max(8, vh - rect.height - 8);
                var nextL = Math.max(8, Math.min(maxL, origL + (mEv.clientX - startX)));
                var nextT = Math.max(8, Math.min(maxT, origT + (mEv.clientY - startY)));
                dlg.style.left = Math.round(nextL) + 'px';
                dlg.style.top = Math.round(nextT) + 'px';
            };
            var onUp = function() {
                dlg.classList.remove('is-moving');
                document.removeEventListener('pointermove', onMove);
                document.removeEventListener('pointerup', onUp);
            };
            document.addEventListener('pointermove', onMove);
            document.addEventListener('pointerup', onUp);
        });
        var titleWrap = _rrEl('div', 'rr-reader-head-copy');
        var h2 = _rrEl('h2', 'rr-reader-title', itemPayload.title || 'Article');
        h2.id = 'rrReaderTitle';
        h2.tabIndex = -1;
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
        headTools.appendChild(_rrMakeTextSizeControl());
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
            var extLink = _rrLink('Open original ↗', itemPayload.url, 'rr-action-btn rr-reader-ext');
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
        dlg.appendChild(resizeHandle);

        dlg.onclose = _rrRestoreReaderFocus;
        var _rrBackdropDown = false;
        var _isOutsideDialog = function(clientX, clientY) {
            var r = dlg.getBoundingClientRect();
            return clientX < r.left || clientX > r.right || clientY < r.top || clientY > r.bottom;
        };
        dlg.onmousedown = function(ev) {
            _rrBackdropDown = (ev.target === dlg) && _isOutsideDialog(ev.clientX, ev.clientY);
        };
        dlg.onclick = function(ev) {
            var wasOutside = _rrBackdropDown;
            _rrBackdropDown = false;
            if (!wasOutside || ev.target !== dlg) return;
            if (ev.clientX === 0 && ev.clientY === 0) return;
            if (_isOutsideDialog(ev.clientX, ev.clientY)) dlg.close();
        };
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

        if (!dlg.open) {
            dlg.style.margin = '';
            dlg.style.left = '';
            dlg.style.top = '';
            dlg.style.right = '';
            dlg.style.bottom = '';
            dlg.showModal();
        }
        h2.focus({ preventScroll: true });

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
                if (wordCount > 0) {
                    var computedMins = Math.max(1, Math.round(wordCount / 220));
                    _rrReadMinutesById[String(itemPayload.id)] = computedMins;
                    _setMeta(computedMins);
                }

                var blocks = Array.isArray(res.blocks) ? res.blocks : [];
                if (!blocks.length && !paras.length) {
                    body.appendChild(_rrEl('p', 'rr-empty-note', 'No readable paragraphs extracted.'));
                } else if (blocks.length) {
                    _rrRenderArticleBlocks(body, blocks);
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
        var canOriginal = !!(opts && opts.showOriginal && itemPayload.url);
        if (!canRead && !canSave && !canDiscuss && !canOriginal) return null;

        var row = _rrEl('div', 'rr-card-actions' + (opts && opts.compact ? ' is-compact' : ''));
        if (canRead && !(opts && opts.iconSaveOnly)) {
            var readBtn = _rrEl('button', 'rr-action-btn is-primary rr-read-btn', 'Read');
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
        if (canOriginal) {
            var origLink = _rrLink('Open original ↗', itemPayload.url, 'rr-action-btn rr-reader-ext');
            if (origLink) row.appendChild(origLink);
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

        var isForum = card.kind === 'forum';
        var canUseReader = !!(card.id && !isForum && !card.subscriber && !locked && !window.PROSEVIEW_STATIC);
        if (isLead && hasPhoto) {
            var leadMedia = _rrMediaNode(card, true, locked);
            if (canUseReader) {
                leadMedia.classList.add('is-clickable');
                leadMedia.addEventListener('click', function() { _rrOpenReader(card, navList); });
            }
            article.appendChild(leadMedia);
        } else if (!isLead && hasPhoto) {
            article.appendChild(_rrMediaNode(card, false, locked));
        }

        var body = _rrEl('div', 'rr-card-body');
        var topRow = _rrEl('div', 'rr-card-top');
        if (!hasPhoto) topRow.appendChild(_rrMonogramTile(card, true));
        var topMain = _rrEl('div', 'rr-card-top-main');
        topMain.appendChild(_rrBadgesNode(card, isLead, _rrLastData && _rrLastData.issue));

        var h = _rrEl(isLead ? 'h2' : 'h3', isLead ? 'rr-lead-title' : 'rr-pick-title');
        var titleLink = _rrLink(card.title || 'Untitled', card.url, 'rr-article-link');
        if (canUseReader) {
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
        if (isForum && card.saved_at) {
            var snapshot = [];
            if (typeof card.score === 'number') snapshot.push('Score ' + card.score);
            if (typeof card.answer_count === 'number') snapshot.push(card.answer_count + ' answers');
            if (typeof card.reply_count === 'number') snapshot.push(card.reply_count + ' replies');
            if (card.accepted) snapshot.push('Accepted answer');
            if (snapshot.length) body.appendChild(_rrEl('p', 'rr-meta', snapshot.join(' · ') + ' · When saved ' + String(card.saved_at).slice(0, 10)));
        }
        if (card.reason) {
            var note = _rrEl('p', 'rr-reason');
            note.appendChild(_rrEl('span', 'rr-reason-label', card.article_grounded ? 'Why read: ' : "Curator's note: "));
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
            var leadActions = _rrCardActionsRow(card, { canRead: true, canSave: true, canDiscuss: true, showOriginal: true }, _rrLastData, navList);
            if (leadActions) body.appendChild(leadActions);
        } else {
            var pickFoot = _rrEl('div', 'rr-pick-footer');
            var openCue = canUseReader
                ? _rrEl('span', 'rr-pick-open-cue', 'Read →')
                : _rrEl('span', 'rr-pick-open-cue', isForum ? 'Open discussion ↗' : (card.subscriber ? 'Open original ↗' : ''));
            pickFoot.appendChild(openCue);
            var pickSave = _rrCardActionsRow(card, { canRead: false, canSave: true, canDiscuss: false, iconSaveOnly: true, compact: true }, _rrLastData, navList);
            if (pickSave) pickFoot.appendChild(pickSave);
            body.appendChild(pickFoot);

            article.classList.add('is-clickable');
            article.addEventListener('click', function(ev) {
                if (ev.target && ev.target.closest && ev.target.closest('a, button, .rr-why-info, .rr-why-popover')) return;
                if (canUseReader) {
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

    function _rrGetCraftPicker(state) {
        if (!_rrCraftPicker && typeof createScopedModelPicker === 'function') {
            _rrCraftPicker = createScopedModelPicker({
                storageKey: 'proseview-craft-prefs',
                wrapClassName: 'rr-craft-model-wrap',
                chipClassName: 'rr-craft-model-chip',
                pickerId: 'rrCraftModelPicker',
                pickerClassName: 'rr-craft-model-picker',
                pickerAriaLabel: 'Choose Craft Workshop agent, model, and effort',
                footNoteSaved: 'Saved for Craft workshop & fresh examples.',
                footNoteDefaultPrefix: 'Uses ',
            });
        }
        if (_rrCraftPicker && state) {
            _rrCraftPicker.setAgents(state.agents, state.default_agent);
        }
        return _rrCraftPicker;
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
        var laneKey = String(entry.guideId || '') + ':' + String(lane.id || '');
        var customEx = _rrCraftExamples[laneKey] || null;
        var isGenerating = (_rrCraftPendingKey === laneKey);
        var hasAgents = !!(state && ((Array.isArray(state.agents) && state.agents.some(function(a) { return a && a.available; })) || state.can_discuss));
        var canGenerate = hasAgents && !state.locked && !window.PROSEVIEW_STATIC;
        var pickerCtrl = canGenerate ? _rrGetCraftPicker(state) : null;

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
            if (pickerCtrl) pickerCtrl.close();
            _rrCraftOffset += 1;
            _rrRenderCraftCard(container, state);
        });
        headActions.appendChild(another);
        head.appendChild(headActions);
        container.appendChild(head);

        if (lane.brief) {
            container.appendChild(_rrEl('p', 'rr-craft-brief', lane.brief));
        }

        var showFlat = (customEx && customEx.flat) || lane.flat;
        var showWorking = (customEx && customEx.working) || lane.working;
        var showWhy = (customEx && customEx.why) || lane.why;
        var justArrived = (_rrCraftFreshKey === laneKey);
        if (justArrived) _rrCraftFreshKey = '';

        if (showFlat || showWorking || showWhy) {
            // While a fresh example generates, keep the current one in place
            // (no layout jump) and let it breathe gently until the new one lands.
            var liveDemo = _rrEl('div', 'rr-craft-live-demo' + (isGenerating ? ' is-refreshing' : '') + (justArrived ? ' is-arrived' : ''));
            if (isGenerating) liveDemo.setAttribute('aria-busy', 'true');
            if (showFlat || showWorking) {
                var pair = _rrEl('div', 'rr-craft-pair');
                if (showFlat) {
                    var flatBox = _rrEl('div', 'rr-craft-example is-flat');
                    flatBox.appendChild(_rrEl('span', 'rr-craft-example-label', 'Flat'));
                    flatBox.appendChild(_rrEl('p', '', showFlat));
                    pair.appendChild(flatBox);
                }
                if (showWorking) {
                    var workBox = _rrEl('div', 'rr-craft-example is-working');
                    workBox.appendChild(_rrEl('span', 'rr-craft-example-label', 'Working'));
                    workBox.appendChild(_rrEl('p', '', showWorking));
                    pair.appendChild(workBox);
                }
                liveDemo.appendChild(pair);
            }
            if (showWhy) {
                var whyMain = _rrEl('p', 'rr-craft-why');
                whyMain.appendChild(_rrEl('strong', '', 'Why it works: '));
                whyMain.appendChild(document.createTextNode(showWhy));
                liveDemo.appendChild(whyMain);
            }
            container.appendChild(liveDemo);
        }

        if (lane.tryIt) {
            var tryRow = _rrEl('p', 'rr-craft-detail');
            tryRow.appendChild(_rrEl('strong', '', 'When to reach for it: '));
            tryRow.appendChild(document.createTextNode(lane.tryIt));
            container.appendChild(tryRow);
        }

        var hasExampleControls = !!(canGenerate && (lane.flat || lane.working));
        var hasWorkshopControls = !!(state && state.can_discuss && state.hero_scene && !state.locked && !window.PROSEVIEW_STATIC && typeof openDiscuss === 'function');
        if (hasExampleControls || hasWorkshopControls) {
            var controlsBar = _rrEl('div', 'rr-craft-controls');
            if (hasExampleControls) {
                var exGroup = _rrEl('div', 'rr-craft-ctrl-group is-examples');
                var styleSel = document.createElement('select');
                styleSel.className = 'rr-craft-style-select';
                styleSel.setAttribute('aria-label', 'Example tone');
                var styleOpts = [
                    ['default', 'General fiction'],
                    ['literary', 'Quiet literary'],
                    ['dialogue', 'Dialogue-driven'],
                    ['interior', 'Close interior POV'],
                    ['tension', 'Sharp tension']
                ];
                if (state.hero_scene) {
                    styleOpts.splice(1, 0, ['book', 'Match my book']);
                }
                if (_rrCraftStyle === 'book' && !state.hero_scene) _rrCraftStyle = 'default';
                styleOpts.forEach(function(pairOpt) {
                    var o = document.createElement('option');
                    o.value = pairOpt[0];
                    o.textContent = pairOpt[1];
                    if (pairOpt[0] === _rrCraftStyle) o.selected = true;
                    styleSel.appendChild(o);
                });
                styleSel.disabled = isGenerating;
                styleSel.addEventListener('change', function() {
                    _rrCraftStyle = styleSel.value || 'default';
                });
                exGroup.appendChild(styleSel);

                var freshBtn = _rrEl('button', 'rr-action-btn rr-fresh-example-btn' + (isGenerating ? ' is-working' : ''), isGenerating ? 'Generating…' : '↻ Fresh example');
                freshBtn.type = 'button';
                freshBtn.disabled = isGenerating;
                if (isGenerating) {
                    var spin = _rrEl('span', 'rr-craft-spinner');
                    spin.setAttribute('aria-hidden', 'true');
                    freshBtn.insertBefore(spin, freshBtn.firstChild);
                }
                freshBtn.title = 'Generate a fresh Flat / Working example with the selected agent';
                freshBtn.addEventListener('click', function() {
                    var sel = pickerCtrl ? pickerCtrl.getSelection() : { agent: '', model: '', effort: '' };
                    var chosenStyle = styleSel.value || 'default';
                    _rrCraftStyle = chosenStyle;
                    _rrCraftPendingKey = laneKey;
                    _rrRenderCraftCard(container, state);
                    var prevList = (customEx && Array.isArray(customEx.history)) ? customEx.history.slice(-3) : [];
                    if (customEx && customEx.flat && prevList.indexOf(customEx.flat) < 0) prevList.push(customEx.flat);
                    fetch('/api/reading-room/craft-example', {
                        method: 'POST',
                        headers: pvHeaders(),
                        body: JSON.stringify({
                            guide_id: entry.guideId,
                            lane_id: lane.id,
                            style: chosenStyle,
                            scene_path: (chosenStyle === 'book' && state.hero_scene) ? state.hero_scene : '',
                            agent: sel.agent || '',
                            model: sel.model || '',
                            effort: sel.effort || '',
                            previous: prevList
                        })
                    }).then(function(r) {
                        return r.json().catch(function() { return {}; }).then(function(body) {
                            return { ok: r.ok, body: body };
                        });
                    }).then(function(res) {
                        _rrCraftPendingKey = '';
                        if (!res.ok || !res.body || !res.body.ok) {
                            var errMsg = (res.body && res.body.error) || 'Could not generate a fresh craft example.';
                            if (typeof sidebarShowToast === 'function') sidebarShowToast(errMsg, true);
                        } else {
                            _rrCraftExamples[laneKey] = {
                                flat: res.body.flat,
                                working: res.body.working,
                                why: res.body.why,
                                style: res.body.style || chosenStyle,
                                history: prevList.concat([res.body.flat]).slice(-4)
                            };
                            _rrCraftFreshKey = laneKey;
                        }
                        _rrRenderCraftCard(container, state);
                    }).catch(function() {
                        _rrCraftPendingKey = '';
                        if (typeof sidebarShowToast === 'function') {
                            sidebarShowToast('Could not reach Proseview to generate example.', true);
                        }
                        _rrRenderCraftCard(container, state);
                    });
                });
                exGroup.appendChild(freshBtn);

                if (customEx && !isGenerating) {
                    var resetBtn = _rrEl('button', 'rr-action-btn rr-reset-example-btn', 'Default');
                    resetBtn.type = 'button';
                    resetBtn.title = 'Restore the built-in example';
                    resetBtn.addEventListener('click', function() {
                        delete _rrCraftExamples[laneKey];
                        _rrRenderCraftCard(container, state);
                    });
                    exGroup.appendChild(resetBtn);
                }
                controlsBar.appendChild(exGroup);
            }

            if (hasWorkshopControls || pickerCtrl) {
                var wkGroup = _rrEl('div', 'rr-craft-ctrl-group is-workshop');
                if (hasWorkshopControls) {
                    var _openOnScene = function(scenePath, triggerEl) {
                if (pickerCtrl) pickerCtrl.close();
                var sel = pickerCtrl ? pickerCtrl.getSelection() : { agent: '', model: '', effort: '' };
                var prompt =
                    'Craft technique workshop: ' + String(lane.title || lane.tab || '') +
                    (entry.book ? ' (' + entry.book + (entry.author ? ', ' + entry.author : '') + ')' : '') +
                    (lane.brief ? '\nPrinciple: ' + lane.brief : '') +
                    (lane.why ? '\nWhy it works: ' + lane.why : '') +
                    (lane.tryIt ? '\nWhen to reach for it: ' + lane.tryIt : '') +
                    '\n\nApply this craft technique to this scene:' +
                    '\n1. Point to 1–2 concrete moments (quote exact lines with clickable file line links).' +
                    '\n2. Show how each moment handles this technique today and offer a concrete Before / After rewrite or direction that preserves the scene\u2019s voice.';
                if (typeof window.openReentryBriefInChat === 'function') {
                    window.openReentryBriefInChat(triggerEl, {
                        scenePath: scenePath,
                        agent: sel.agent || '',
                        model: sel.model || '',
                        effort: sel.effort || '',
                        prompt: prompt,
                    });
                } else {
                    openDiscuss(triggerEl, {
                        document: { kind: 'scene', path: scenePath },
                        prefill: prompt,
                        prefillMode: 'append',
                    });
                }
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

                    wkGroup.appendChild(splitWrap);
                }
                if (pickerCtrl) {
                    wkGroup.appendChild(pickerCtrl.wrap);
                }
                controlsBar.appendChild(wkGroup);
            }
            container.appendChild(controlsBar);
        }

        var famousList = Array.isArray(lane.famousExamples) ? lane.famousExamples : [];
        var anotherEx = lane.anotherExample;
        var hasMore = Boolean(famousList.length || (anotherEx && anotherEx.text));
        if (hasMore) {
            var moreBox = _rrEl('div', 'rr-craft-more');
            var moreBody = _rrEl('div', 'rr-craft-more-body');

            if (famousList.length) {
                var famousBox = _rrEl('div', 'rr-famous-examples');
                famousBox.appendChild(_rrEl('span', 'rr-illustration-pill', 'From famous books'));
                var famousGrid = _rrEl('div', 'rr-famous-grid');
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
                    famousGrid.appendChild(row);
                });
                famousBox.appendChild(famousGrid);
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

    function _rrBuildSkeletonLead() {
        var skLead = _rrEl('div', 'card rr-skeleton-card rr-sk-lead');
        skLead.setAttribute('aria-hidden', 'true');
        skLead.appendChild(_rrEl('div', 'rr-sk-media'));
        var body = _rrEl('div', 'rr-sk-body');
        var widths = ['is-short', 'is-wide', '', 'is-short'];
        for (var i = 0; i < widths.length; i++) {
            body.appendChild(_rrEl('span', 'rr-sk-line' + (widths[i] ? (' ' + widths[i]) : '')));
        }
        skLead.appendChild(body);
        return skLead;
    }

    function _rrBuildSkeletonCard(eyebrowText, lineCount) {
        var sk = _rrEl('section', 'card rr-skeleton-card');
        sk.setAttribute('aria-hidden', 'true');
        if (eyebrowText) sk.appendChild(_rrEl('p', 'rr-section-eyebrow', eyebrowText));
        var count = Math.max(2, lineCount || 3);
        for (var i = 0; i < count; i++) {
            var cls = i === 0 ? 'rr-sk-line is-wide' : (i === count - 1 ? 'rr-sk-line is-short' : 'rr-sk-line');
            sk.appendChild(_rrEl('span', cls));
        }
        return sk;
    }

    function _rrBuildArticlesRefreshNodes(data) {
        var leadSk = _rrBuildSkeletonLead();
        var maxArticles = Math.max(3, Number((data && data.max_articles) || 10) || 10);
        var pickCount = Math.min(4, Math.max(2, maxArticles - 1));
        if (pickCount % 2 === 1 && pickCount < 4) pickCount += 1;
        var skPicks = _rrEl('div', 'rr-picks-grid');
        for (var p = 0; p < pickCount; p++) {
            skPicks.appendChild(_rrBuildSkeletonCard('', 3));
        }
        return [leadSk, skPicks];
    }

    function _rrRenderSkeleton(mount, data) {
        mount.innerHTML = '';
        var head = _rrEl('header', 'rr-masthead');
        var left = _rrEl('div', 'rr-masthead-title-wrap');
        left.appendChild(_rrEl('p', 'rr-masthead-kicker', "Today's issue"));
        left.appendChild(_rrEl('h2', 'rr-masthead-date', _rrFormatIssueDate('')));
        head.appendChild(left);
        var msg = (data && data.build_progress) ? data.build_progress : 'Gathering today’s literary feeds…';
        head.appendChild(_rrEl('div', 'rr-masthead-status is-working', msg));
        mount.appendChild(head);

        var stream = _rrEl('div', 'rr-stream');
        _rrBuildArticlesRefreshNodes(data).forEach(function(n) { stream.appendChild(n); });
        stream.appendChild(_rrBuildSkeletonCard('Craft technique of the day', 3));
        if (data && data.forums_enabled) {
            stream.appendChild(_rrBuildSkeletonCard('Writers discuss', 3));
        }
        mount.appendChild(stream);
    }

    function _rrRequestRefresh(btn) {
        if (!btn) return;
        _rrSelectedDate = '';
        _rrPendingRefresh = true;
        var mount = document.getElementById('readingRoomContent');
        var prevStatus = (_rrLastData && _rrLastData.build_progress) ? _rrLastData.build_progress : '';
        var stBefore = document.querySelector('#readingRoomContent .rr-masthead-status');
        if (stBefore) prevStatus = stBefore.textContent;
        if (mount && _rrLastData) {
            _rrRenderState(mount, _rrLastData, { preview: true });
        } else {
            btn.disabled = true;
            btn.classList.add('is-spinning');
            btn.title = 'Refreshing…';
            var labelEl = btn.querySelector('.rr-refresh-label');
            if (labelEl) labelEl.textContent = 'Refreshing…';
            if (stBefore) {
                stBefore.classList.add('is-working');
                stBefore.textContent = 'Starting refresh…';
            }
        }
        var _restoreAfterFail = function(msg, isErr) {
            _rrPendingRefresh = false;
            var curMount = document.getElementById('readingRoomContent');
            if (curMount && _rrLastData) {
                _rrRenderState(curMount, _rrLastData);
            }
            var liveBtn = document.querySelector('#readingRoomContent .rr-refresh-btn');
            if (liveBtn) {
                liveBtn.disabled = false;
                liveBtn.classList.remove('is-spinning');
                var liveLabel = liveBtn.querySelector('.rr-refresh-label');
                if (liveLabel) liveLabel.textContent = 'Refresh';
                liveBtn.title = 'Refresh Reading Room';
            }
            var st = document.querySelector('#readingRoomContent .rr-masthead-status');
            if (st) {
                st.classList.remove('is-working');
                st.textContent = msg;
                setTimeout(function() {
                    if (st.isConnected && st.textContent === msg) st.textContent = prevStatus;
                }, 4500);
            }
            if (typeof sidebarShowToast === 'function') sidebarShowToast(msg, !!isErr);
        };
        fetch('/api/reading-room/refresh', {
            method: 'POST',
            headers: pvHeaders(),
            body: JSON.stringify({ force: true }),
        })
            .then(function(r) {
                return r.json().catch(function() { return {}; }).then(function(body) {
                    return { ok: r.ok, status: r.status, body: body };
                });
            })
            .then(function(res) {
                if (!res.ok) {
                    var errMsg = (res.body && res.body.error)
                        ? res.body.error
                        : ('Could not refresh Reading Room (HTTP ' + res.status + '). Reload the page if Proseview restarted.');
                    _restoreAfterFail(errMsg, res.status !== 429);
                    return;
                }
                _rrWasBuilding = true;
                _rrLoadIssue('', { force: true });
            })
            .catch(function() {
                _restoreAfterFail('Could not reach Proseview to refresh Reading Room.', true);
            });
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

        if (!posts.length && !handles.length) {
            sec.appendChild(_rrEl('p', 'rr-empty-note', 'Follow literary agents on Bluesky in Settings › Reading Room to see their recent posts here.'));
        } else if (posts.length) {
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
        } else if (!deal && handles.length) {
            sec.appendChild(_rrEl('p', 'rr-empty-note', 'No new Bluesky posts from your followed agents in the last 3 days.'));
        }
        return sec;
    }

    var _FORUM_SORT_OPTS = [
        ['hot', 'Trending', 'Rising discussions right now'],
        ['activity', 'Active', 'Recently answered or edited'],
        ['week', 'This week', 'Popular discussions this week'],
        ['month', 'This month', 'Popular discussions this month'],
        ['creation', 'Newest', 'Most recently asked'],
        ['votes', 'Top score', 'All-time highest voted'],
    ];
    var _rrForumPending = null;
    var _rrForumError = '';
    var _rrForumExpandedKey = '';

    function _rrForumUpdated(iso) {
        var date = new Date(iso);
        if (isNaN(date.getTime())) return '';
        var today = new Date();
        var prefix = date.toDateString() === today.toDateString() ? '' : date.toLocaleDateString([], {
            month: 'short', day: 'numeric', year: date.getFullYear() !== today.getFullYear() ? 'numeric' : undefined,
        }) + ', ';
        return prefix + _rrFormatBuiltTime(iso);
    }

    function _rrReplaceForums(focusSelector) {
        var old = document.querySelector('#readingRoomContent .rr-forums-card');
        if (!old || !_rrLastData) return;
        var next = _rrRenderForums((_rrLastData.issue || {}).forums, _rrLastData.forums_enabled);
        if (!next) return;
        if (_rrForumPending) next.style.minHeight = old.getBoundingClientRect().height + 'px';
        old.replaceWith(next);
        if (focusSelector) {
            var focus = next.querySelector(focusSelector);
            if (focus) focus.focus({ preventScroll: true });
        }
        var chosen = next.querySelector('.rr-forum-source-tab.is-active');
        if (chosen) {
            var strip = chosen.parentElement;
            if (chosen.offsetLeft < strip.scrollLeft) strip.scrollLeft = chosen.offsetLeft;
            else if (chosen.offsetLeft + chosen.offsetWidth > strip.scrollLeft + strip.clientWidth) {
                strip.scrollLeft = chosen.offsetLeft + chosen.offsetWidth - strip.clientWidth;
            }
        }
    }

    function _rrChooseForum(source, sort, focusSelector) {
        if (_rrForumPending) return;
        _rrForumPending = { source: source, sort: sort };
        _rrForumError = '';
        _rrReplaceForums(focusSelector);
        fetch('/api/reading-room/forums', {
            method: 'POST', headers: pvHeaders(), body: JSON.stringify({ source: source, sort: sort }),
        }).then(function(r) {
            return r.json().then(function(res) {
                if (!r.ok || !res.ok) throw new Error(res.error || 'Couldn’t update forum threads.');
                return res;
            });
        }).then(function(res) {
            var restoreFocus = document.activeElement && document.activeElement.closest('.rr-forums-card');
            _rrForumPending = null;
            _rrForumExpandedKey = '';
            if (_rrLastData) {
                _rrLastData.forum_source = res.forum_source;
                _rrLastData.forum_sorts = res.forum_sorts || {};
                if (_rrLastData.issue) _rrLastData.issue.forums = res.forums;
            }
            _rrReplaceForums(restoreFocus ? focusSelector : '');
        }).catch(function() {
            var restoreFocus = document.activeElement && document.activeElement.closest('.rr-forums-card');
            _rrForumPending = null;
            _rrForumError = 'Couldn’t update. Please try again.';
            _rrReplaceForums(restoreFocus ? focusSelector : '');
        });
    }

    function _rrForumArrowKeys(group) {
        group.addEventListener('keydown', function(ev) {
            if (['ArrowLeft', 'ArrowRight', 'Home', 'End'].indexOf(ev.key) < 0 || _rrForumPending) return;
            var buttons = Array.prototype.slice.call(group.querySelectorAll('button'));
            var index = buttons.indexOf(document.activeElement);
            if (index < 0) return;
            ev.preventDefault();
            if (ev.key === 'Home') index = 0;
            else if (ev.key === 'End') index = buttons.length - 1;
            else index = (index + (ev.key === 'ArrowRight' ? 1 : -1) + buttons.length) % buttons.length;
            buttons[index].click();
        });
    }

    function _rrRenderForums(forumsData, settingsForumsEnabled) {
        var block = forumsData && typeof forumsData === 'object' ? forumsData : {};
        if (!block.enabled && !settingsForumsEnabled) return null;
        var posts = Array.isArray(block.posts) ? block.posts : [];
        var errors = block.errors || {};
        var available = Array.isArray(block.available_sources) ? block.available_sources : [
            { id: 'writing_se', name: 'Writing Stack Exchange', url: 'https://writing.stackexchange.com/questions', monogram: 'WS', site: 'writing' },
        ];
        var actualSource = block.source || 'writing_se';
        var actualSort = block.sort || (_rrLastData && _rrLastData.forum_sort) || 'hot';
        var source = _rrForumPending ? _rrForumPending.source : actualSource;
        var sort = _rrForumPending ? _rrForumPending.sort : actualSort;
        var mutable = !window.PROSEVIEW_STATIC && !(_rrLastData && _rrLastData.locked);
        var sec = _rrEl('section', 'card rr-forums-card');
        sec.setAttribute('aria-label', 'Writing forums');
        sec.setAttribute('aria-busy', _rrForumPending ? 'true' : 'false');
        var head = _rrEl('div', 'rr-companion-head');
        head.appendChild(_rrEl('p', 'rr-section-eyebrow', 'Writing forums'));
        var links = _rrEl('div', 'rr-forums-links');
        available.forEach(function(src) {
            if (source === 'all' || source === src.id) links.appendChild(_rrLink(src.name + ' ↗', src.url, 'rr-otd-link'));
        });
        head.appendChild(links);
        sec.appendChild(head);
        if (!available.length) {
            sec.appendChild(_rrEl('p', 'rr-empty-note', 'Choose forum sources in Settings › Reading Room.'));
            return sec;
        }
        if (mutable) {
            var tabs = _rrEl('div', 'rr-forum-source-tabs');
            tabs.setAttribute('role', 'group');
            tabs.setAttribute('aria-label', 'Forum source');
            var choices = available.concat([{ id: 'all', name: 'All' }]);
            choices.forEach(function(src) {
                var label = src.id === 'writing_se' ? 'Stack Exchange' : (src.id === 'worldbuilding_se' ? 'Worldbuilding' : src.name);
                var button = _rrEl('button', 'rr-forum-source-tab' + (source === src.id ? ' is-active' : ''), label);
                button.type = 'button';
                button.title = src.name;
                button.setAttribute('aria-label', src.name);
                button.dataset.source = src.id;
                button.setAttribute('aria-pressed', source === src.id ? 'true' : 'false');
                button.setAttribute('aria-disabled', _rrForumPending ? 'true' : 'false');
                button.addEventListener('click', function() {
                    var remembered = (block.sorts || (_rrLastData && _rrLastData.forum_sorts) || {})[src.id];
                    _rrChooseForum(src.id, remembered || (src.site ? 'hot' : 'activity'), '.rr-forum-source-tab[data-source="' + src.id + '"]');
                });
                tabs.appendChild(button);
            });
            _rrForumArrowKeys(tabs);
            sec.appendChild(tabs);
            var selected = available.filter(function(src) { return src.id === source; })[0];
            var opts = selected && selected.site ? _FORUM_SORT_OPTS : [
                ['activity', 'Recently active', 'Threads with recent activity'],
                ['replies', 'Most replies', 'Lifetime replies among recently active threads'],
            ];
            if (source !== 'all') {
                var sortBar = _rrEl('div', 'rr-forum-sort-bar');
                sortBar.setAttribute('role', 'group');
                sortBar.setAttribute('aria-label', 'Sort forum threads');
                opts.forEach(function(opt) {
                    var button = _rrEl('button', 'rr-forum-sort-tab' + (sort === opt[0] ? ' is-active' : ''), opt[1]);
                    button.type = 'button';
                    button.dataset.sort = opt[0];
                    button.title = opt[2];
                    button.setAttribute('aria-pressed', sort === opt[0] ? 'true' : 'false');
                    button.setAttribute('aria-disabled', _rrForumPending ? 'true' : 'false');
                    button.addEventListener('click', function() {
                        _rrChooseForum(source, opt[0], '.rr-forum-sort-tab[data-sort="' + opt[0] + '"]');
                    });
                    sortBar.appendChild(button);
                });
                _rrForumArrowKeys(sortBar);
                sec.appendChild(sortBar);
            }
        }
        var status = _rrEl('p', 'rr-forum-status');
        status.setAttribute('role', 'status');
        if (_rrForumPending) status.textContent = 'Loading threads…';
        else if (_rrForumError) status.textContent = _rrForumError;
        else if (Object.keys(errors).length) {
            var names = Object.keys(errors).map(function(id) {
                var item = available.filter(function(src) { return src.id === id; })[0];
                return item ? item.name : 'Forum';
            });
            var limited = Object.keys(errors).some(function(id) { return String(errors[id]).indexOf('slow down') >= 0; });
            status.textContent = limited ? 'Stack Exchange asked us to slow down.' : names.join(' and ') + ' couldn’t update.';
            if (posts.length && block.fetched_at) status.textContent += ' Showing results from ' + _rrForumUpdated(block.fetched_at) + '.';
            else status.textContent += ' Try again later or open the forum above.';
        } else if (actualSource === 'all') status.textContent = 'A balanced mix of recently active discussions.';
        else if (actualSort === 'replies') status.textContent = 'Lifetime replies among recently active threads.';
        else if (block.fetched_at) status.textContent = 'Updated ' + _rrForumUpdated(block.fetched_at);
        if (status.textContent) sec.appendChild(status);
        if (!posts.length) {
            if (!_rrForumPending && !Object.keys(errors).length) {
                sec.appendChild(_rrEl('p', 'rr-empty-note', block.fetched_at ? 'No threads to show. Open the forum above to explore.' : 'Threads load on the next Refresh or when you choose a source.'));
            }
            return sec;
        }
        var key = actualSource + ':' + actualSort;
        var expanded = _rrForumExpandedKey === key;
        var forumCap = 10;
        var ul = _rrEl('ul', 'rr-forum-list' + (_rrForumPending ? ' is-loading' : ''));
        posts.slice(0, expanded ? posts.length : forumCap).forEach(function(post) {
            if (!post || !post.title) return;
            var li = _rrEl('li', 'rr-forum-item' + (_rrReadIds[post.id] ? ' is-read' : ''));
            var score = typeof post.score === 'number' ? post.score : null;
            var replies = typeof post.reply_count === 'number' ? post.reply_count : null;
            if (score !== null || replies !== null) {
                var box = _rrEl('div', 'rr-forum-votes' + (score > 0 ? ' is-positive' : ''));
                box.title = score !== null ? 'Stack Exchange score' : 'Lifetime replies';
                box.setAttribute('aria-label', (score !== null ? 'Score: ' : 'Replies: ') + (score !== null ? score : replies));
                box.appendChild(_rrEl('span', 'rr-forum-votes-arrow', score !== null ? '▲' : '↩'));
                box.appendChild(_rrEl('span', 'rr-forum-votes-num', score !== null ? score : replies));
                li.appendChild(box);
            }
            var body = _rrEl('div', 'rr-forum-body');
            var title = _rrEl('p', 'rr-forum-title');
            if (actualSource === 'all') {
                var badge = _rrEl('span', 'rr-forum-source-badge', post.monogram || post.source);
                badge.title = post.source || '';
                title.appendChild(badge);
            }
            var link = _rrLink(post.title, post.url, 'rr-article-link');
            var markRead = function() { _rrMarkRead(post.id); li.classList.add('is-read'); };
            link.addEventListener('click', markRead);
            title.appendChild(link);
            body.appendChild(title);
            if (post.summary) body.appendChild(_rrEl('p', 'rr-forum-snippet', post.summary));
            var meta = _rrEl('div', 'rr-forum-meta');
            var tags = post.section ? [post.section] : (post.tags || []);
            tags.slice(0, 3).forEach(function(tag) { if (tag) meta.appendChild(_rrEl('span', 'rr-forum-tag', tag)); });
            var bits = [];
            if (typeof post.answer_count === 'number') bits.push(post.answer_count + (post.answer_count === 1 ? ' answer' : ' answers'));
            if (post.author) bits.push(post.author);
            var stamp = post.last_activity_at || post.published_at;
            if (stamp) bits.push((post.last_activity_at ? 'Active ' : '') + _rrFormatShortDate(stamp));
            if (bits.length) meta.appendChild(_rrEl('span', 'rr-forum-byline', bits.join(' · ')));
            if (post.accepted || post.accepted_answer_id) meta.appendChild(_rrEl('span', 'rr-forum-accepted', '✓ Accepted answer'));
            if (_rrReadIds[post.id]) meta.appendChild(_rrEl('span', 'rr-forum-read-note', 'Read'));
            body.appendChild(meta);
            li.appendChild(body);
            var actions = _rrCardActionsRow(post, { canRead: false, canSave: true, canDiscuss: false, iconSaveOnly: true, compact: true }, _rrLastData);
            if (actions) { actions.classList.add('rr-forum-actions'); li.appendChild(actions); }
            li.addEventListener('click', function(ev) {
                if (ev.target.closest('a, button')) return;
                var url = _rrSafeHttpUrl(post.url);
                if (url) { markRead(); window.open(url, '_blank', 'noopener,noreferrer'); }
            });
            ul.appendChild(li);
        });
        sec.appendChild(ul);
        if (posts.length > forumCap) {
            var more = _rrEl('button', 'reentry-text-btn rr-forum-more', expanded ? 'Show less' : 'Show more (' + (posts.length - forumCap) + ')');
            more.type = 'button';
            more.setAttribute('aria-expanded', expanded ? 'true' : 'false');
            more.addEventListener('click', function() {
                if (_rrForumPending) return;
                _rrForumExpandedKey = expanded ? '' : key;
                _rrReplaceForums('.rr-forum-more');
            });
            sec.appendChild(more);
        }
        requestAnimationFrame(function() {
            var chosen = sec.querySelector('.rr-forum-source-tab.is-active');
            if (!chosen || !sec.isConnected) return;
            var strip = chosen.parentElement;
            if (chosen.offsetLeft < strip.scrollLeft) strip.scrollLeft = chosen.offsetLeft;
            else if (chosen.offsetLeft + chosen.offsetWidth > strip.scrollLeft + strip.clientWidth) {
                strip.scrollLeft = chosen.offsetLeft + chosen.offsetWidth - strip.clientWidth;
            }
        });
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

    function _rrRenderState(mount, data, opts) {
        if (!(opts && opts.preview)) _rrLastData = data;
        if (data && Array.isArray(data.saved_ids)) _rrSyncSavedSet(data.saved_ids);

        var scroller = null;
        var curP = mount.parentElement;
        while (curP && curP !== document.body && curP !== document.documentElement) {
            var oy = getComputedStyle(curP).overflowY;
            if ((oy === 'auto' || oy === 'scroll') && curP.scrollHeight > curP.clientHeight + 4) {
                scroller = curP;
                break;
            }
            curP = curP.parentElement;
        }
        var prevScrollTop = scroller
            ? scroller.scrollTop
            : (window.scrollY || (document.documentElement && document.documentElement.scrollTop) || 0);
        var prevMountH = mount.getBoundingClientRect().height;
        var prevNav = mount.querySelector('.rr-section-tabs');
        var prevNavTop = (opts && opts.preserveNav && prevNav) ? prevNav.getBoundingClientRect().top : null;
        if (prevMountH > 0) mount.style.minHeight = Math.ceil(prevMountH) + 'px';

        mount.innerHTML = '';
        _rrVisibleCards = [];

        if (!data || data.enabled === false) {
            mount.style.minHeight = '';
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
        var isRefreshing = !isHistorical && !data.locked && !!(data.building || _rrPendingRefresh);
        // While a build runs, the server streams a partial issue: sections listed
        // in ready_sections are final and render for real; the rest stay skeletons.
        var readySet = Object.create(null);
        if (isRefreshing && data.partial && Array.isArray(data.ready_sections)) {
            data.ready_sections.forEach(function(sec) { readySet[String(sec)] = true; });
        }
        var _secReady = function(sec) { return !isRefreshing || !!readySet[sec]; };
        var streamKey = activeIso + '|' + String(data.built_at || '') + '|' + (isRefreshing ? '1' : '0');
        if (streamKey !== _rrStreamIssueKey) {
            _rrStreamIssueKey = streamKey;
            _rrStreamMaxH = 0;
        }

        var masthead = _rrEl('header', 'rr-masthead');
        var left = _rrEl('div', 'rr-masthead-title-wrap');
        left.appendChild(_rrEl('p', 'rr-masthead-kicker', isHistorical ? 'Past issue' : "Today's issue"));
        left.appendChild(_rrEl('h2', 'rr-masthead-date', _rrFormatIssueDate((issue && issue.date) || activeIso)));
        masthead.appendChild(left);

        var right = _rrEl('div', 'rr-masthead-controls');
        var bylineBits = [];
        var bylineTip = '';
        if (isRefreshing) {
            bylineBits.push((data && data.build_progress) || (_rrPendingRefresh ? 'Starting refresh…' : 'Building today’s issue…'));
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
        _rrCloseInfoPopover();
        var statusSpan = _rrEl('span', 'rr-masthead-status' + (isRefreshing ? ' is-working' : ''), bylineBits.join(' · '));
        if (bylineTip) statusSpan.title = bylineTip;
        right.appendChild(statusSpan);
        if (data.built_at && issue && !(isRefreshing && data.partial)) {
            var funnelBtn = _rrEl('span', 'rr-funnel-trigger', 'How selected');
            funnelBtn.setAttribute('role', 'button');
            funnelBtn.tabIndex = 0;
            funnelBtn.setAttribute('aria-expanded', 'false');
            funnelBtn.title = 'Inspect today’s selection funnel and scoring rules';
            var openFunnel = function() { _rrOpenFunnelPopover(funnelBtn, data); };
            funnelBtn.addEventListener('click', function(ev) {
                ev.preventDefault();
                ev.stopPropagation();
                openFunnel();
            });
            _rrActivateOnKey(funnelBtn, openFunnel);
            right.appendChild(funnelBtn);
        }
        right.appendChild(_rrMakeTextSizeControl());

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

        if (!data.locked && !window.PROSEVIEW_STATIC && !isHistorical) {
            var isBusy = !!(data.building || _rrPendingRefresh);
            var refreshBtn = _rrEl('button', 'reentry-icon-btn rr-refresh-btn' + (isBusy ? ' is-spinning' : ''), '');
            refreshBtn.type = 'button';
            refreshBtn.appendChild(_rrRefreshIcon());
            refreshBtn.appendChild(_rrEl('span', 'rr-refresh-label', isBusy ? 'Refreshing…' : 'Refresh'));
            refreshBtn.setAttribute('aria-label', isBusy ? 'Refreshing Reading Room' : 'Refresh Reading Room');
            refreshBtn.title = isBusy ? 'Build running…' : 'Refresh Reading Room';
            refreshBtn.disabled = isBusy;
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

        if (isRefreshing) {
            var banner = _rrEl('div', 'rr-refresh-banner');
            banner.setAttribute('role', 'status');
            banner.setAttribute('aria-live', 'polite');
            banner.appendChild(_rrEl('span', 'rr-refresh-dot'));
            var bannerMsg = (data && data.build_progress) || (_rrPendingRefresh ? 'Starting refresh…' : 'Building today’s issue…');
            banner.appendChild(_rrEl('span', 'rr-refresh-step', bannerMsg));
            banner.appendChild(_rrEl('span', 'rr-refresh-eta', 'Fetching feeds, curating stories, and writing briefs (~15–30s)'));
            mount.appendChild(banner);
        }

        var stream = _rrEl('div', 'rr-stream');
        var articleNodes = [];
        var articleTotalCount = 0;

        if (data.all_sources_disabled || (issue && issue.all_sources_disabled)) {
            // Every feed is off: say so instead of showing an empty issue.
            var noFeeds = _rrEl('section', 'card rr-empty-card');
            noFeeds.appendChild(_rrEl('h2', '', 'All feed sources are off'));
            noFeeds.appendChild(_rrEl('p', '', 'Turn on at least one source in Settings › Reading Room to get stories. The craft technique, writer and On this day still appear.'));
            if (!window.PROSEVIEW_STATIC && typeof openReadingRoomSettings === 'function') {
                var noFeedsBtn = _rrEl('button', 'rr-action-btn', 'Choose sources');
                noFeedsBtn.type = 'button';
                noFeedsBtn.addEventListener('click', openReadingRoomSettings);
                noFeeds.appendChild(noFeedsBtn);
            }
            articleNodes.push(noFeeds);
        } else if (!_secReady('articles') || (!issue && data.building)) {
            articleNodes = _rrBuildArticlesRefreshNodes(data);
        } else if (!issue) {
            var empty = _rrEl('section', 'card rr-empty-card');
            empty.appendChild(_rrEl('h2', '', 'No issue cached yet'));
            empty.appendChild(_rrEl('p', '', 'Unlock the privacy screen or click Refresh to build today’s Reading Room issue.'));
            articleNodes.push(empty);
        } else {
            var allIssueCards = [];
            var seenCardIds = Object.create(null);
            var _pushCard = function(c) {
                if (!c) return;
                var cid = c.id ? String(c.id) : '';
                if (cid && seenCardIds[cid]) return;
                if (cid) seenCardIds[cid] = true;
                allIssueCards.push(c);
            };
            _pushCard(issue.lead);
            (Array.isArray(issue.picks) ? issue.picks : []).forEach(_pushCard);
            (Array.isArray(issue.extra_picks) ? issue.extra_picks : []).forEach(_pushCard);
            articleTotalCount = allIssueCards.length;

            if (allIssueCards.length) {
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
                        chipRow.setAttribute('role', 'group');
                        chipRow.setAttribute('aria-label', 'Filter stories by kind');
                        var _addChip = function(kindVal, label, count) {
                            var isOn = _rrFilterKind === kindVal;
                            var chip = _rrEl('button', 'rr-filter-chip' + (isOn ? ' is-active' : ''), label + ' (' + count + ')');
                            chip.type = 'button';
                            chip.setAttribute('aria-pressed', isOn ? 'true' : 'false');
                            chip.addEventListener('click', function() {
                                _rrFilterKind = kindVal;
                                _rrPage = 0;
                                _rrMoreCount = 0;
                                _rrKbIndex = -1;
                                _rrRenderState(mount, _rrLastData, { preserveNav: true });
                                var chosen = mount.querySelector('.rr-filter-chip.is-active');
                                if (chosen) chosen.focus({ preventScroll: true });
                            });
                            chipRow.appendChild(chip);
                        };
                        _addChip('all', 'All', allIssueCards.length);
                        availKinds.forEach(function(k) { _addChip(k, _rrCapWord(k), kindCounts[k]); });
                        articleNodes.push(chipRow);
                    }
                }

                var filteredList = _rrFilterKind === 'all'
                    ? allIssueCards
                    : allIssueCards.filter(function(c) { return String(c.kind || '').toLowerCase() === _rrFilterKind; });

                var maxArticles = Math.max(3, Number(data.max_articles || 10) || 10);
                var perPage = Math.max(2, maxArticles - 1);
                if (perPage % 2 === 1) perPage += 1;

                var startIdx = 0;
                var endIdx = 0;
                var leadCard = null;
                var gridCards = [];

                if (_rrFilterKind === 'all' && issue.lead) {
                    var firstPagePicks = Math.max(2, maxArticles - 1) + _rrMoreCount;
                    if (firstPagePicks % 2 === 1) {
                        if (1 + firstPagePicks < filteredList.length) firstPagePicks += 1;
                    }
                    var firstPageEnd = Math.min(filteredList.length, 1 + firstPagePicks);
                    if (_rrPage === 0) {
                        startIdx = 0;
                        endIdx = firstPageEnd;
                        leadCard = filteredList[0];
                        gridCards = filteredList.slice(1, endIdx);
                    } else {
                        startIdx = Math.min(filteredList.length, firstPageEnd + (_rrPage - 1) * perPage);
                        if (startIdx >= filteredList.length && _rrPage > 0) {
                            _rrPage = 0;
                            startIdx = 0;
                            endIdx = firstPageEnd;
                            leadCard = filteredList[0];
                            gridCards = filteredList.slice(1, endIdx);
                        } else {
                            endIdx = Math.min(filteredList.length, startIdx + perPage);
                            gridCards = filteredList.slice(startIdx, endIdx);
                        }
                    }
                } else {
                    startIdx = _rrPage * perPage;
                    if (startIdx >= filteredList.length) {
                        _rrPage = 0;
                        startIdx = 0;
                    }
                    endIdx = Math.min(filteredList.length, startIdx + perPage);
                    gridCards = filteredList.slice(startIdx, endIdx);
                }

                if (gridCards.length % 2 === 1 && endIdx < filteredList.length) {
                    gridCards.push(filteredList[endIdx]);
                    endIdx += 1;
                }

                if (_rrSectionTab === 'all' || _rrSectionTab === 'articles') {
                    _rrVisibleCards = (leadCard ? [leadCard] : []).concat(gridCards);
                }

                if (leadCard) {
                    articleNodes.push(_rrArticleCard(leadCard, true, !!data.locked, filteredList));
                }
                if (gridCards.length) {
                    var grid = _rrEl('section', 'rr-picks-grid');
                    grid.setAttribute('aria-label', 'More picks');
                    gridCards.forEach(function(pick, idx) {
                        if (!pick) return;
                        var node = _rrArticleCard(pick, false, !!data.locked, filteredList);
                        if (gridCards.length % 2 === 1 && idx === gridCards.length - 1) {
                            node.classList.add('is-span-full');
                        }
                        grid.appendChild(node);
                    });
                    articleNodes.push(grid);
                }

                if (filteredList.length > endIdx || _rrPage > 0 || _rrMoreCount > 0) {
                    var pager = _rrEl('div', 'rr-pager');
                    var pMeta = _rrEl('div', 'rr-pager-meta');
                    pMeta.appendChild(_rrEl(
                        'span',
                        'rr-pager-info',
                        'Showing ' + (startIdx + 1) + '–' + endIdx + ' of ' + filteredList.length + ' articles'
                    ));
                    if (!window.PROSEVIEW_STATIC && typeof openReadingRoomSettings === 'function') {
                        var cntLink = _rrEl('button', 'rr-pager-count-link', 'Set count (' + maxArticles + ')');
                        cntLink.type = 'button';
                        cntLink.addEventListener('click', openReadingRoomSettings);
                        pMeta.appendChild(cntLink);
                    }
                    pager.appendChild(pMeta);

                    var pBtns = _rrEl('div', 'rr-pager-actions');
                    if (_rrPage > 0) {
                        var backBtn = _rrEl('button', 'rr-action-btn rr-pager-back', '← Back');
                        backBtn.type = 'button';
                        backBtn.addEventListener('click', function() {
                            _rrPage = Math.max(0, _rrPage - 1);
                            _rrMoreCount = 0;
                            _rrRenderState(mount, _rrLastData);
                            if (typeof mount.scrollIntoView === 'function') mount.scrollIntoView({ block: 'start', behavior: 'smooth' });
                        });
                        pBtns.appendChild(backBtn);
                    }
                    if (_rrPage === 0 && endIdx < filteredList.length) {
                        var moreStep = Math.min(2, filteredList.length - endIdx);
                        var moreBtn = _rrEl('button', 'rr-action-btn rr-pager-more', '+' + moreStep + ' more');
                        moreBtn.type = 'button';
                        moreBtn.addEventListener('click', function() {
                            _rrMoreCount += 2;
                            _rrRenderState(mount, _rrLastData);
                        });
                        pBtns.appendChild(moreBtn);
                    }
                    if (endIdx < filteredList.length) {
                        var nextBtn = _rrEl('button', 'rr-action-btn rr-pager-next', 'Next →');
                        nextBtn.type = 'button';
                        nextBtn.addEventListener('click', function() {
                            _rrPage += 1;
                            _rrMoreCount = 0;
                            _rrRenderState(mount, _rrLastData);
                            if (typeof mount.scrollIntoView === 'function') mount.scrollIntoView({ block: 'start', behavior: 'smooth' });
                        });
                        pBtns.appendChild(nextBtn);
                    }
                    pager.appendChild(pBtns);
                    articleNodes.push(pager);
                }
            }
        }

        var sectionDefs = [
            {
                id: 'articles',
                label: articleTotalCount ? ('Articles (' + articleTotalCount + ')') : 'Articles',
                nodes: articleNodes,
            }
        ];

        var craftSlot = _rrEl('section', 'card rr-craft-card');
        _rrRenderCraftCard(craftSlot, data);
        if (!craftSlot.hidden) {
            sectionDefs.push({ id: 'craft', label: 'Craft', nodes: [craftSlot] });
        }

        if (!_secReady('almanac')) {
            sectionDefs.push({
                id: 'almanac',
                label: 'Writer & history',
                nodes: [
                    _rrBuildSkeletonCard('Writer & quote of the day', 3),
                    _rrBuildSkeletonCard('On this day in literature', 2),
                ],
            });
        } else {
            var almanacNodes = [];
            var writerCard = _rrRenderWriterAndQuote(issue && issue.writer, issue && issue.quote, !!data.locked);
            if (writerCard) almanacNodes.push(writerCard);
            var otdCard = _rrRenderOnThisDay(issue && issue.on_this_day, !!data.locked);
            if (otdCard) almanacNodes.push(otdCard);
            if (almanacNodes.length) {
                sectionDefs.push({ id: 'almanac', label: 'Writer & history', nodes: almanacNodes });
            }
        }
        if (!_secReady('agents')) {
            sectionDefs.push({ id: 'agents', label: 'Agents', nodes: [_rrBuildSkeletonCard('Literary agents', 2)] });
        } else {
            var agentsCard = _rrRenderLiteraryAgents(issue && issue.literary_agents, !!data.locked);
            if (agentsCard) sectionDefs.push({ id: 'agents', label: 'Agents', nodes: [agentsCard] });
        }
        if (!_secReady('forums')) {
            if (data.forums_enabled) {
                sectionDefs.push({ id: 'forums', label: 'Forums', nodes: [_rrBuildSkeletonCard('Writers discuss', 3)] });
            }
        } else {
            var forumsCard = _rrRenderForums(issue && issue.forums, !!data.forums_enabled);
            if (forumsCard) sectionDefs.push({ id: 'forums', label: 'Forums', nodes: [forumsCard] });
        }

        var hasActiveSection = _rrSectionTab === 'all' || sectionDefs.some(function(s) { return s.id === _rrSectionTab; });
        if (!hasActiveSection) _rrSectionTab = 'all';

        if (sectionDefs.length > 1) {
            var secNav = _rrEl('nav', 'rr-section-tabs');
            secNav.setAttribute('aria-label', 'Reading Room sections');
            var _addSectionTab = function(secId, secLabel) {
                var isOn = _rrSectionTab === secId;
                var tabBtn = _rrEl('button', 'rr-section-tab' + (isOn ? ' is-active' : ''), secLabel);
                tabBtn.type = 'button';
                tabBtn.dataset.rrSection = secId;
                tabBtn.setAttribute('aria-pressed', isOn ? 'true' : 'false');
                tabBtn.addEventListener('click', function(ev) {
                    if (_rrSectionTab === secId) return;
                    _rrSectionTab = secId;
                    _rrKbIndex = -1;
                    _rrRenderState(mount, _rrLastData, { preserveNav: true });
                    if (!ev || ev.detail === 0) {
                        var chosen = mount.querySelector('.rr-section-tab.is-active');
                        if (chosen) chosen.focus({ preventScroll: true });
                    }
                });
                secNav.appendChild(tabBtn);
            };
            _addSectionTab('all', 'All');
            sectionDefs.forEach(function(s) { _addSectionTab(s.id, s.label); });
            mount.appendChild(secNav);
        }

        sectionDefs.forEach(function(s) {
            if (_rrSectionTab !== 'all' && _rrSectionTab !== s.id) return;
            s.nodes.forEach(function(node) { stream.appendChild(node); });
        });

        if (_rrStreamMaxH > 0) stream.style.minHeight = _rrStreamMaxH + 'px';
        mount.appendChild(stream);
        var curStreamH = Math.ceil(stream.getBoundingClientRect().height);
        if (curStreamH > _rrStreamMaxH) {
            _rrStreamMaxH = curStreamH;
            stream.style.minHeight = _rrStreamMaxH + 'px';
        }
        mount.style.minHeight = '';
        if (prevNavTop !== null) {
            var newNav = mount.querySelector('.rr-section-tabs');
            if (newNav) {
                var nextTop = newNav.getBoundingClientRect().top;
                var targetScroll = Math.max(0, prevScrollTop + (nextTop - prevNavTop));
                if (scroller) scroller.scrollTop = targetScroll;
                else window.scrollTo(0, targetScroll);
            }
        }
        if (_rrKbIndex >= _rrVisibleCards.length) _rrKbIndex = -1;
        if (_rrKbIndex >= 0) _rrUpdateKbFocus();
    }

    // Build polls arrive every ~second. When no new section is ready, only the
    // progress text changed: update it in place so reading, focus and open
    // popovers are not disturbed by a full re-render.
    function _rrUpdateBuildProgressInPlace(mount, data) {
        var prev = _rrLastData;
        if (!prev || !data || !prev.building || !data.building) return false;
        if (String(prev.date || '') !== String(data.date || '')) return false;
        if (!!prev.partial !== !!data.partial) return false;
        if (Number(prev.partial_rev || 0) !== Number(data.partial_rev || 0)) return false;
        if ((prev.ready_sections || []).join(',') !== (data.ready_sections || []).join(',')) return false;
        if (!mount.querySelector('.rr-refresh-banner')) return false;
        var msg = data.build_progress || 'Building today’s issue…';
        var step = mount.querySelector('.rr-refresh-banner .rr-refresh-step');
        if (step && step.textContent !== msg) step.textContent = msg;
        var status = mount.querySelector('.rr-masthead-status.is-working');
        if (status && status.textContent !== msg) status.textContent = msg;
        _rrLastData = data;
        if (Array.isArray(data.saved_ids)) _rrSyncSavedSet(data.saved_ids);
        return true;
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

    function _rrLoadIssue(dateStr, opts) {
        var mount = document.getElementById('readingRoomContent');
        if (!mount || window.PROSEVIEW_STATIC) return;
        if (_rrLoading && !(opts && opts.force)) return;
        if (dateStr !== undefined) {
            _rrSelectedDate = String(dateStr || '').trim();
            _rrFilterKind = 'all';
            _rrPage = 0;
            _rrMoreCount = 0;
            _rrKbIndex = -1;
        }
        var seq = ++_rrLoadSeq;
        _rrLoading = true;
        if (!_rrLastData) _rrRenderSkeleton(mount, null);
        var url = '/api/reading-room/issue' + (_rrSelectedDate ? ('?date=' + encodeURIComponent(_rrSelectedDate)) : '');
        fetch(url, { cache: 'no-store' })
            .then(function(r) { return r.json(); })
            .then(function(data) {
                if (seq !== _rrLoadSeq) return;
                _rrLoading = false;
                if (data && data.ok) {
                    var wasActive = _rrWasBuilding || _rrPendingRefresh;
                    if (data.building) {
                        _rrWasBuilding = true;
                        _rrPendingRefresh = false;
                    } else {
                        _rrWasBuilding = false;
                        _rrPendingRefresh = false;
                        if (wasActive && data.issue && typeof sidebarShowToast === 'function') {
                            sidebarShowToast('Reading Room refreshed.', false);
                        }
                    }
                    if (!_rrUpdateBuildProgressInPlace(mount, data)) _rrRenderState(mount, data);
                    if (data.building && !_rrSelectedDate && typeof currentTab === 'string' && currentTab === 'reading-room') {
                        _rrPollNow(900);
                    } else {
                        _rrStopPoll();
                    }
                } else {
                    _rrWasBuilding = false;
                    _rrPendingRefresh = false;
                    if (_rrLastData) _rrRenderState(mount, _rrLastData);
                }
            })
            .catch(function() {
                if (seq !== _rrLoadSeq) return;
                _rrLoading = false;
                _rrWasBuilding = false;
                _rrPendingRefresh = false;
                if (!_rrLastData) {
                    mount.innerHTML = '';
                    var errCard = _rrEl('section', 'card rr-empty-card');
                    errCard.appendChild(_rrEl('h2', '', 'Could not load Reading Room'));
                    errCard.appendChild(_rrEl('p', '', 'Try refreshing in a moment.'));
                    mount.appendChild(errCard);
                } else {
                    _rrRenderState(mount, _rrLastData);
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

    function _rrRenderForumSourcesSettings(data) {
        var box = document.getElementById('settingsReadingRoomForumSources');
        if (!box) return;
        var focused = document.activeElement && document.activeElement.dataset.forumSource;
        box.innerHTML = '';
        (data.forum_source_options || []).forEach(function(src) {
            var row = _rrEl('div', 'settings-rr-forum-source');
            var label = _rrEl('label', 'settings-rr-source-item');
            var input = document.createElement('input');
            input.type = 'checkbox';
            input.checked = !!src.enabled;
            input.disabled = data.enabled === false || !data.forums_enabled;
            input.dataset.forumSource = src.id;
            input.addEventListener('change', function() {
                var ids = Array.prototype.filter.call(box.querySelectorAll('input'), function(el) { return el.checked; })
                    .map(function(el) { return el.dataset.forumSource; });
                Array.prototype.forEach.call(box.querySelectorAll('input'), function(el) { el.disabled = true; });
                var note = document.getElementById('settingsReadingRoomForumSourcesStatus');
                if (note) note.textContent = 'Saving…';
                fetch('/api/reading-room/settings', {
                    method: 'POST', headers: pvHeaders(), body: JSON.stringify({ forum_sources: ids }),
                }).then(function(r) {
                    if (!r.ok) throw new Error('Save failed');
                    return r.json();
                }).then(function(saved) {
                    _rrRenderForumSourcesSettings(saved);
                    var next = box.querySelector('[data-forum-source="' + src.id + '"]');
                    if (next) next.focus({ preventScroll: true });
                    if (note) note.textContent = ids.length ? 'Saved. Threads load when you choose a source or refresh.' : 'Saved. No forum sources selected.';
                    if (typeof currentTab === 'string' && currentTab === 'reading-room') _rrLoadIssue();
                }).catch(function() {
                    input.checked = !!src.enabled;
                    Array.prototype.forEach.call(box.querySelectorAll('input'), function(el) { el.disabled = false; });
                    if (note) note.textContent = 'Couldn’t save. Please try again.';
                });
            });
            label.appendChild(input);
            label.appendChild(document.createTextNode(' ' + src.name));
            row.appendChild(label);
            var link = _rrLink('Open ↗', src.url, 'rr-otd-link');
            link.setAttribute('aria-label', 'Open ' + src.name);
            row.appendChild(link);
            box.appendChild(row);
        });
        if (focused) {
            var input = box.querySelector('[data-forum-source="' + focused + '"]');
            if (input) input.focus({ preventScroll: true });
        }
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
                var prefix = (data.curator || 'auto') === 'auto' ? 'Order: Claude → Codex → Agy → Rules. ' : '';
                curNote.textContent = prefix + 'Using ' + data.resolved_curator + mLabel + ' (isolated, tools off).';
            } else {
                curNote.textContent = data.curator_reason || 'Order: Claude → Codex → Agy → Rules. Falling back to rules until a tools-off curator is available.';
            }
        }
        if (modEl && !modEl.dataset.rrEnterBound) {
            modEl.dataset.rrEnterBound = '1';
            modEl.addEventListener('keydown', function(ev) {
                if (ev.key === 'Enter') { ev.preventDefault(); window.saveReadingRoomCuratorModel(); }
            });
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
        var maxEl = document.getElementById('settingsReadingRoomMaxArticles');
        var agEl = document.getElementById('settingsReadingRoomAgents');
        var curEl = document.getElementById('settingsReadingRoomCurator');
        var agSave = document.getElementById('settingsReadingRoomAgentsSave');
        var stEl = document.getElementById('settingsReadingRoomAgentsStatus');
        if (!enEl && !aiEl && !agEl && !foEl && !curEl && !maxEl) return;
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
                if (maxEl) {
                    maxEl.value = String(data.max_articles || 10);
                    maxEl.disabled = off;
                }
                _rrSyncCuratorControl(data, off);
                if (agEl) {
                    if (document.activeElement !== agEl && (!agEl.value || !stEl || !stEl.textContent)) {
                        agEl.value = Array.isArray(data.literary_agents) ? data.literary_agents.join(', ') : '';
                    }
                    agEl.disabled = off;
                    if (!agEl.dataset.rrEnterBound) {
                        agEl.dataset.rrEnterBound = '1';
                        agEl.addEventListener('keydown', function(ev) {
                            if (ev.key === 'Enter') { ev.preventDefault(); window.saveReadingRoomAgents(); }
                        });
                    }
                }
                _rrRenderHandleChips(data.literary_agents, off);
                if (agSave) agSave.disabled = off;
                _rrRenderSourcesSettings(data.sources, off);
                _rrRenderForumSourcesSettings(data);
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
        if (key === 'curator') payload[key] = String(val || 'auto');
        else if (key === 'forum_sort') payload[key] = String(val || 'hot');
        else if (key === 'max_articles') payload[key] = parseInt(val, 10) || 10;
        else payload[key] = !!val;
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
                var maxEl = document.getElementById('settingsReadingRoomMaxArticles');
                var agEl = document.getElementById('settingsReadingRoomAgents');
                var agSave = document.getElementById('settingsReadingRoomAgentsSave');
                var on = data.enabled !== false;
                if (navBtn) navBtn.hidden = !on;
                if (panel) panel.hidden = !on;
                if (aiEl) aiEl.disabled = !on;
                if (foEl) foEl.disabled = !on;
                if (maxEl) {
                    maxEl.value = String(data.max_articles || 10);
                    maxEl.disabled = !on;
                }
                if (key === 'max_articles') {
                    _rrPage = 0;
                    _rrMoreCount = 0;
                }
                _rrSyncCuratorControl(data, !on);
                if (agEl) agEl.disabled = !on;
                if (agSave) agSave.disabled = !on;
                _rrRenderHandleChips(data.literary_agents, !on);
                _rrRenderSourcesSettings(data.sources, !on);
                _rrRenderForumSourcesSettings(data);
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
