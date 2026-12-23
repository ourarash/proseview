// ── Timeline tab: book map, story time, rhythm, progress, missing data ────────────────────
// Views over `storyModel`. The book map always renders: one column per
// scene, shared by every row so a scene lines up all the way down. Story
// time needs the day field on two or more scenes. A view whose data is
// absent says what it would need — never a nag, never an inferred value.

        const STORY_HUES = 8;
        var _timelineBuilt = false;
        var _timelineShapeColorBy = '';

        function _storyEsc(s) {
            return String(s == null ? '' : s)
                .replace(/&/g, '&amp;').replace(/</g, '&lt;')
                .replace(/>/g, '&gt;').replace(/"/g, '&quot;');
        }

        function _storyChapters() {
            const seen = [];
            for (const s of storyModel.scenes) {
                if (!seen.includes(s.chapter)) seen.push(s.chapter);
            }
            return seen;
        }

        // A frontmatter `chapter: 2` is just "2", which reads as noise beside
        // the other facts. Name it, unless the value already names itself.
        function _storyChapterLabel(value) {
            const text = String(value == null ? '' : value).trim();
            if (!text) return '';
            return /^\d+$/.test(text) ? 'Chapter ' + text : text;
        }

        function _storyCardHtml(scene) {
            const bits = [_storyEsc(_storyChapterLabel(scene.chapter))];
            if (scene.day != null) bits.push(_storyEsc(storyModel.day_field + ' ' + scene.day));
            if (scene.thread) bits.push(_storyEsc(scene.thread));
            if (scene.label && scene.label !== scene.thread) bits.push(_storyEsc(scene.label));
            if (scene.status) bits.push(_storyEsc(scene.status));
            bits.push(scene.words.toLocaleString() + ' words');
            let html = '<b>' + _storyEsc(scene.title || scene.path) + '</b>'
                + '<em>' + bits.join(' · ') + '</em>';
            const place = [scene.when, scene.where].filter(Boolean).map(_storyEsc).join(' · ');
            if (place) html += '<em>' + place + '</em>';
            if (scene.blurb) html += '<p>' + _storyEsc(scene.blurb) + '</p>';
            return html;
        }

        var _storyCard = null;

        function _storyCardEl() {
            if (!_storyCard) {
                _storyCard = document.createElement('div');
                _storyCard.id = 'storyCard';
                _storyCard.setAttribute('role', 'tooltip');
                document.body.appendChild(_storyCard);
            }
            return _storyCard;
        }

        function _storyCardShow(scene, event) {
            const card = _storyCardEl();
            card.innerHTML = _storyCardHtml(scene);
            card.classList.add('on');
            const pad = 16;
            const w = card.offsetWidth || 320, h = card.offsetHeight || 120;
            let x = event.clientX + pad, y = event.clientY + pad;
            if (x + w > window.innerWidth - 8) x = event.clientX - w - pad;
            if (y + h > window.innerHeight - 8) y = Math.max(8, event.clientY - h - pad);
            card.style.left = x + 'px';
            card.style.top = y + 'px';
        }

        function _storyCardHide() {
            if (_storyCard) _storyCard.classList.remove('on');
        }

        function _storySceneAccessibleName(scene, mark) {
            const facts = ['Open scene ' + (scene.title || scene.path)];
            if (scene.chapter) facts.push(_storyChapterLabel(scene.chapter));
            facts.push(scene.words.toLocaleString() + ' words');
            if (scene.thread) facts.push('storyline ' + scene.thread);
            if (scene.day != null) facts.push(storyModel.day_field + ' ' + scene.day);
            const view = mark.dataset.timelineView;
            if (view === 'words') {
                const share = storyModel.total_words ? (100 * scene.words / storyModel.total_words).toFixed(1) : '0.0';
                facts.push(share + ' percent of manuscript words');
            } else if (view === 'reading' || view === 'story' || view === 'story-time') {
                facts.push(
                    (view === 'reading' ? 'reading order' : 'story order') +
                    ' position ' + mark.dataset.orderPosition + ' of ' + mark.dataset.orderCount
                );
            }
            return facts.join('. ');
        }

        function _storyEmpty(message) {
            return '<p class="story-empty">' + message + '</p>';
        }

        // Scenes this short are outlines, not prose. A fact about the file,
        // not a guess about intent: the legend says what the threshold is.
        const STORY_OUTLINE_WORDS = 100;

        function _storyWordsShort(n) {
            return n >= 1000 ? (n / 1000).toFixed(1).replace(/\.0$/, '') + 'k' : String(n);
        }

        function _storyThreadHue(name) {
            const i = storyModel.threads.indexOf(name);
            return i < 0 ? '' : 'var(--story-c' + (i % STORY_HUES) + ')';
        }

        function _storyStatuses() {
            const seen = [];
            storyModel.scenes.forEach(s => { if (s.status && !seen.includes(s.status)) seen.push(s.status); });
            return seen;
        }

        // Status hues start after the storyline hues, so "draft" never shares
        // a colour with a storyline shown a section away.
        function _storyStatusHue(status) {
            const i = _storyStatuses().indexOf(status);
            return i < 0 ? '' : 'var(--story-c' + ((i + storyModel.threads.length) % STORY_HUES) + ')';
        }

        function _storyColorModes() {
            const modes = [];
            if (storyModel.has_threads) modes.push(['thread', 'Storyline']);
            modes.push(['chapter', 'Chapter']);
            if (storyModel.has_labels) modes.push(['label', 'Label']);
            if (_storyStatuses().length) modes.push(['status', 'Status']);
            return modes;
        }

        function _storyColorMode() {
            const modes = _storyColorModes().map(m => m[0]);
            return modes.includes(_timelineShapeColorBy) ? _timelineShapeColorBy : modes[0];
        }

        // One colour per scene for the active mode, or '' for "no value",
        // which the CSS draws as a hatch so absence never reads as a hue.
        function _storySceneColor(scene, chapterIndex, mode) {
            if (mode === 'thread') return _storyThreadHue(scene.thread);
            if (mode === 'label') {
                if (!scene.label) return '';
                return (typeof labelColorCssExpr === 'function' ? labelColorCssExpr(scene.label_slot) : '') || '';
            }
            if (mode === 'status') {
                return _storyStatusHue(scene.status);
            }
            return 'var(--story-c' + (chapterIndex[scene.chapter] % STORY_HUES) + ')';
        }

        function setTimelineShapeColorBy(mode) {
            _timelineShapeColorBy = mode;
            refreshTimelineTab();
        }

        // A label that does not fit is replaced by a shorter one that does,
        // rather than cut off mid-word. Candidates go longest first; the last
        // resort is an empty label, with the full name still on hover.
        function _storyFitAttr(candidates) {
            const list = candidates.filter((c, i) => c && candidates.indexOf(c) === i);
            return ' data-fit="' + _storyEsc(JSON.stringify(list)) + '"';
        }

        function _storyFitLabels(host) {
            host.querySelectorAll('[data-fit]').forEach(function(el) {
                let list;
                try { list = JSON.parse(el.dataset.fit); } catch (_) { return; }
                const room = el.clientWidth;
                if (!room) return;
                let chosen = '';
                for (const text of list) {
                    el.textContent = text;
                    if (el.scrollWidth <= room + 0.5) { chosen = text; break; }
                }
                el.textContent = chosen;
            });
        }

        function _storyShortChapter(value) {
            const text = String(value == null ? '' : value).trim();
            if (/^\d+$/.test(text)) return ['Ch ' + text, text];
            const head = text.split(/[.\u2014:-]/)[0].trim();
            return head && head !== text ? [head] : [];
        }

        function _storyColorToggle(mode) {
            const modes = _storyColorModes();
            if (modes.length < 2) return '';
            return '<div class="story-color-toggle" role="group" aria-label="Color timeline by">'
                + modes.map(function(m, i) {
                    const on = m[0] === mode;
                    return '<button type="button" class="story-color-btn' + (on ? ' is-active' : '') + '"'
                        + ' onclick="setTimelineShapeColorBy(\'' + m[0] + '\')" aria-pressed="' + on + '">'
                        + (i === 0 ? 'Color by: ' : '') + m[1] + '</button>';
                }).join('') + '</div>';
        }

        function _storyLegend(mode, chapterIndex) {
            const scenes = storyModel.scenes;
            const total = storyModel.total_words || 1;
            const items = [];
            const swatch = c => c
                ? '<i class="story-swatch" style="background:' + c + '"></i>'
                : '<i class="story-swatch story-swatch-none"></i>';
            const share = list => Math.round(100 * list.reduce((a, s) => a + s.words, 0) / total) + '%';
            if (mode === 'thread') {
                storyModel.threads.forEach(function(name) {
                    const mine = scenes.filter(s => s.thread === name);
                    const first = scenes.findIndex(s => s.thread === name);
                    items.push(swatch(_storyThreadHue(name)) + '<b>' + _storyEsc(name) + '</b> '
                        + mine.length + ' scenes · ' + share(mine) + ' of words'
                        + (first > 0 ? ' · first at scene ' + (first + 1) : ''));
                });
                const none = scenes.filter(s => !s.thread).length;
                if (none) items.push(swatch('') + '<b>no ' + _storyEsc(storyModel.thread_field) + '</b> ' + none);
            } else if (mode === 'status') {
                _storyStatuses().forEach(function(st, i) {
                    items.push(swatch(_storyStatusHue(st)) + '<b>' + _storyEsc(st) + '</b> '
                        + scenes.filter(s => s.status === st).length);
                });
                const none = scenes.filter(s => !s.status).length;
                if (none) items.push(swatch('') + '<b>no status</b> ' + none);
            } else if (mode === 'label') {
                (storyModel.label_catalog || []).forEach(function(entry) {
                    if (!entry.count) return;
                    const c = typeof labelColorCssExpr === 'function' ? labelColorCssExpr(entry.slot) : '';
                    items.push(swatch(c) + '<b>' + _storyEsc(entry.label) + '</b> ' + entry.count);
                });
                const none = scenes.filter(s => !s.label).length;
                if (none) items.push(swatch('') + '<b>no label</b> ' + none);
            }
            if (scenes.some(s => s.words < STORY_OUTLINE_WORDS)) {
                items.push('<i class="story-swatch story-swatch-outline"></i><b>outline</b> under '
                    + STORY_OUTLINE_WORDS + ' words');
            }
            return items.length
                ? '<div class="story-legend">' + items.map(i => '<span>' + i + '</span>').join('') + '</div>'
                : '';
        }

        // ── Book map: one column per scene, shared by every row ──────────
        function _renderMap(chapterIndex) {
            const scenes = storyModel.scenes;
            if (!scenes.length) return _storyEmpty('No scenes yet.');
            const total = storyModel.total_words || 0;
            const max = Math.max.apply(null, scenes.map(s => s.words)) || 1;
            const mode = _storyColorMode();
            const n = scenes.length;

            const bands = storyModel.bands.map(function(b, i) {
                const full = _storyChapterLabel(b.chapter);
                const words = _storyWordsShort(b.words);
                const unit = words + ' word' + (b.words === 1 ? '' : 's');
                const subs = b.day_span
                    ? [unit + ' · ' + b.day_span, words + ' · ' + b.day_span, unit, words]
                    : [unit, words];
                return '<div class="story-band' + (i % 2 ? ' is-alt' : '') + '" style="grid-column:span ' + b.scenes + '"'
                    + ' title="' + _storyEsc(full + ' · ' + b.scenes + ' scene' + (b.scenes === 1 ? '' : 's')
                        + ' · ' + b.words.toLocaleString() + ' words' + (b.day_span ? ' · ' + b.day_span : '')) + '">'
                    + '<span class="story-band-name"' + _storyFitAttr([full].concat(_storyShortChapter(b.chapter))) + '>'
                    + _storyEsc(full) + '</span>'
                    + '<span class="story-band-sub"' + _storyFitAttr(subs) + '>' + _storyEsc(subs[0]) + '</span></div>';
            }).join('');

            const bandOf = {};
            storyModel.bands.forEach((b, i) => { for (let k = 0; k < b.scenes; k++) bandOf[b.start + k] = i; });

            const bars = scenes.map(function(s) {
                const color = _storySceneColor(s, chapterIndex, mode);
                const outline = s.words < STORY_OUTLINE_WORDS;
                const cls = 'story-bar' + (color ? '' : ' is-none') + (outline ? ' is-outline' : '');
                const h = outline ? 0 : 100 * s.words / max;
                return '<div class="story-barwrap' + (bandOf[s.index] % 2 ? ' is-alt' : '') + '"'
                    + ' data-scene="' + s.index + '" data-timeline-view="words">'
                    + '<div class="' + cls + '" style="height:' + h.toFixed(2) + '%'
                    + (color ? ';--bar:' + color : '') + '"></div></div>';
            }).join('');

            // The day row repeats nothing: a run of scenes on the same day is
            // labelled once, at its first scene.
            const anyDay = scenes.some(s => s.day != null);
            const days = anyDay ? scenes.map(function(s, i) {
                const prev = i ? scenes[i - 1].day : null;
                const show = s.day != null && s.day !== prev;
                return '<span class="story-day"' + (show ? _storyFitAttr([String(s.day)]) : '') + '>'
                    + (show ? s.day : '') + '</span>';
            }).join('') : '';

            const outlines = scenes.filter(s => s.words < STORY_OUTLINE_WORDS).length;
            const facts = [n + ' scene' + (n === 1 ? '' : 's'), total.toLocaleString() + ' words'];
            if (outlines) facts.push(outlines + ' under ' + STORY_OUTLINE_WORDS + ' words');

            const threadsHint = storyModel.has_threads ? '' : _storyEmpty('No storylines yet. Add <code>'
                + _storyEsc(storyModel.thread_field) + ': &lt;name&gt;</code> to a scene’s frontmatter to colour the map by storyline.');

            return '<div class="story-h-row"><h3 class="story-h">Book map</h3>' + _storyColorToggle(mode) + '</div>'
                + _storyLegend(mode, chapterIndex)
                + '<div class="story-map" style="--story-n:' + n + '">'
                + '<div class="story-map-row story-bands">' + bands + '</div>'
                + '<div class="story-map-row story-chart">' + bars + '</div>'
                + (anyDay ? '<div class="story-map-row story-days" title="' + _storyEsc(storyModel.day_field) + '">' + days + '</div>' : '')
                + '</div>'
                + '<p class="story-note">' + facts.join(' · ') + '. Bar height is words'
                + (anyDay ? '; numbers under the bars are <code>' + _storyEsc(storyModel.day_field) + '</code>' : '')
                + '. Select a scene to open it.</p>'
                + threadsHint;
        }

        // ── Story time: where the dated scenes fall on their own clock ───
        function _chapterLabel(chapter, cx, cy, boxWidth) {
            // ~5.2px per character at font-size 9. Below that the label is
            // noise, so drop it and let the hover card carry the chapter.
            const maxChars = Math.floor((boxWidth - 4) / 5.2);
            if (maxChars < 2) return '';
            let label = String(chapter || '');
            if (label.length > maxChars) {
                const head = label.split(/[.\u2014:-]/)[0].trim();
                label = head && head.length <= maxChars
                    ? head
                    : label.slice(0, Math.max(1, maxChars - 1)) + '\u2026';
            }
            return '<text x="' + cx.toFixed(1) + '" y="' + cy + '" text-anchor="middle" '
                + 'font-size="9" fill="#fff" opacity=".85">' + _storyEsc(label) + '</text>';
        }

        // The crossing chart, drawn only when some scene is read away from
        // where it happens: for a book read in order it is two equal rows.
        function _renderCrossings(dated, chrono, chapterIndex, movedAway) {
            const SLOT = 46;
            const step = SLOT;
            const W = Math.max(1180, 40 + dated.length * SLOT);
            const BW = SLOT - 6;
            const TOP = 26;
            const BOT = 176;
            const H = BOT + 74;
            const readAt = {}, storyAt = {};
            dated.forEach((s, i) => { readAt[s.index] = 20 + i * step; });
            chrono.forEach((s, i) => { storyAt[s.index] = 20 + i * step; });

            let svg = '<svg viewBox="0 0 ' + W + ' ' + H + '" width="' + W + '" height="' + H + '" '
                + 'class="story-svg" role="img" '
                + 'aria-label="Reading order compared with story order">';
            dated.forEach(function(s) {
                const x1 = readAt[s.index] + BW / 2, x2 = storyAt[s.index] + BW / 2;
                const moved = movedAway(s);
                const c1 = 74 + (BOT - 74) * 0.55, c2 = 74 + (BOT - 74) * 0.45;
                svg += '<path d="M' + x1.toFixed(1) + ',74 C' + x1.toFixed(1) + ',' + c1.toFixed(1) + ' '
                    + x2.toFixed(1) + ',' + c2.toFixed(1) + ' ' + x2.toFixed(1) + ',' + BOT + '" fill="none" '
                    + 'stroke="var(--story-c' + (chapterIndex[s.chapter] % STORY_HUES) + ')" '
                    + 'stroke-width="' + (moved ? 2.4 : 1.2) + '" opacity="' + (moved ? 0.95 : 0.4) + '"/>';
            });
            [[dated, TOP], [chrono, BOT]].forEach(function(pair) {
                const arr = pair[0], y = pair[1];
                arr.forEach(function(s, i) {
                    const x = 20 + i * step;
                    svg += '<g data-scene="' + s.index + '" class="story-node" data-timeline-view="'
                        + (y === TOP ? 'reading' : 'story') + '" data-order-position="' + (i + 1)
                        + '" data-order-count="' + arr.length + '">'
                        + '<rect x="' + x.toFixed(1) + '" y="' + y + '" width="' + BW + '" height="48" rx="5" '
                        + 'fill="var(--story-c' + (chapterIndex[s.chapter] % STORY_HUES) + ')"/>'
                        + '<text x="' + (x + BW / 2).toFixed(1) + '" y="' + (y + 20) + '" text-anchor="middle" '
                        + 'font-size="11" fill="#fff" font-weight="600">' + s.day + '</text>'
                        + _chapterLabel(s.chapter, x + BW / 2, y + 36, BW) + '</g>';
                });
            });
            svg += '</svg>';
            return '<h3 class="story-h story-h-gap">Reading order vs story order</h3>'
                + '<p class="story-sub">Top row is the order a reader meets these ' + dated.length
                + ' scenes. Bottom row is the order the events happen. Thick lines are the jumps.</p>'
                + '<div class="story-scroll">' + svg + '</div>';
        }

        function _storyTicks(lo, hi) {
            const span = hi - lo;
            const raw = span / 5;
            const mag = Math.pow(10, Math.floor(Math.log10(raw || 1)));
            const step = [1, 2, 5, 10].map(m => m * mag).find(m => m >= raw) || mag;
            const ticks = [];
            for (let v = Math.ceil(lo / step) * step; v <= hi; v += step) ticks.push(v);
            if (!ticks.includes(lo)) ticks.unshift(lo);
            if (!ticks.includes(hi)) ticks.push(hi);
            return ticks;
        }

        function _renderStoryTime(chapterIndex) {
            const field = _storyEsc(storyModel.day_field);
            if (!storyModel.has_chronology) {
                return _storyEmpty('No chronology yet. Add <code>' + field
                    + ': &lt;number&gt;</code> to two or more scenes to see story time '
                    + 'and compare reading order with the order events happen.');
            }
            const byIndex = {};
            storyModel.scenes.forEach(s => { byIndex[s.index] = s; });
            const dated = storyModel.scenes.filter(s => s.day != null);
            const chrono = storyModel.chronological.map(i => byIndex[i]).filter(Boolean);
            const down = chrono.length > 1 && chrono[0].day > chrono[chrono.length - 1].day;

            const readRank = {}, storyRank = {};
            dated.forEach((s, i) => { readRank[s.index] = i; });
            chrono.forEach((s, i) => { storyRank[s.index] = i; });
            // "Moved" is measured in scene positions and scales with the book:
            // a one-slot swap is noise in a long book and a third of a short one.
            const jumpBy = Math.max(2, Math.ceil(dated.length * 0.15));
            const movedAway = s => Math.abs(readRank[s.index] - storyRank[s.index]) >= jumpBy;
            const moved = dated.filter(movedAway);

            const days = dated.map(s => s.day);
            const lo = Math.min.apply(null, days), hi = Math.max.apply(null, days);
            const range = Math.max(hi - lo, 1);
            // Position along story time, as a fraction: the story's start is
            // always on the left, whichever way the numbers run.
            const at = d => down ? (hi - d) / range : (d - lo) / range;
            const pct = f => (f * 100).toFixed(3) + '%';
            const plural = (n, noun) => n + ' ' + noun + (n === 1 ? '' : 's');
            const dayText = (a, b) => a === b ? 'day ' + a : 'days ' + a + '–' + b;

            // One row per chapter, like a schedule: a bar over the days the
            // chapter covers, its scenes as dots on it, in plain words at the
            // right. Rows keep reading order, so a chapter set earlier in
            // the story sits to the left of the one above it.
            const rows = [];
            const undatedChapters = [];
            let prevEnd = null;
            storyModel.bands.forEach(function(b) {
                const mine = storyModel.scenes.slice(b.start, b.start + b.scenes);
                const withDay = mine.filter(s => s.day != null);
                const full = _storyChapterLabel(b.chapter);
                // A chapter with no dated scene has no place on this line;
                // it is named once below instead of taking an empty row.
                if (!withDay.length) { undatedChapters.push(b); return; }
                const ds = withDay.map(s => s.day);
                const first = down ? Math.max.apply(null, ds) : Math.min.apply(null, ds);
                const last = down ? Math.min.apply(null, ds) : Math.max.apply(null, ds);
                // A stretch of story time between this chapter and the last
                // that no scene covers. Overlaps and backward steps are left
                // to the crossings chart below.
                if (prevEnd != null) {
                    const skipped = (down ? prevEnd - first : first - prevEnd) - 1;
                    if (skipped >= 2) {
                        rows.push('<div class="story-row is-skip"><span></span><span class="story-row-track">'
                            + '<span class="story-skip" style="left:' + pct(at(prevEnd)) + ';width:' + pct(at(first) - at(prevEnd)) + '"></span>'
                            + '</span><span class="story-row-facts">' + plural(skipped, 'day') + ' skipped</span></div>');
                    }
                }
                prevEnd = last;
                const dots = withDay.map(function(s) {
                    const pos = chrono.indexOf(s);
                    return '<span class="story-dot" style="left:' + pct(at(s.day))
                        + ';--dot:' + (_storyThreadHue(s.thread) || 'var(--text-muted)') + '" data-scene="' + s.index + '"'
                        + ' data-timeline-view="story-time" data-order-position="' + (pos + 1) + '" data-order-count="' + chrono.length + '"></span>';
                }).join('');
                const facts = dayText(first, last) + ' · ' + plural(withDay.length, 'scene')
                    + (withDay.length < mine.length ? ' <span class="story-row-aside" title="Scenes in this chapter with no ' + field + ' are not on the chart">+'
                        + (mine.length - withDay.length) + ' not shown</span>' : '');
                rows.push('<div class="story-row">'
                    + '<span class="story-row-name"' + _storyFitAttr([full].concat(_storyShortChapter(b.chapter)))
                    + ' title="' + _storyEsc(full) + '">' + _storyEsc(full) + '</span>'
                    + '<span class="story-row-track"><span class="story-row-bar" style="left:' + pct(at(first))
                    + ';width:' + pct(at(last) - at(first)) + '"></span>' + dots + '</span>'
                    + '<span class="story-row-facts">' + facts + '</span></div>');
            });
            const offLine = _storyOffLineNote(undatedChapters, field);

            const ticks = _storyTicks(lo, hi).map(v =>
                '<span class="story-tick" style="left:' + pct(at(v)) + '">' + v + '</span>').join('');

            const verdict = moved.length
                ? '<p class="story-note"><b>' + moved.length + ' scene' + (moved.length === 1 ? '' : 's')
                  + '</b> read far from where they happen: '
                  + moved.map(s => _storyEsc(s.title || s.path)).join(', ') + '.</p>'
                : '<p class="story-verdict"><span aria-hidden="true">✓</span> All ' + dated.length
                  + ' dated scenes are read in the order they happen.</p>';

            return '<div class="story-h-row"><h3 class="story-h">Story time, by ' + field + '</h3></div>'
                + '<p class="story-sub">Which ' + field + ' days each chapter covers, from ' + (down ? hi : lo)
                + ' on the left to ' + (down ? lo : hi) + ' on the right. Each dot is a scene, coloured by storyline.</p>'
                + verdict
                + '<div class="story-rows">'
                + '<div class="story-row is-axis"><span></span><span class="story-row-track">' + ticks + '</span><span></span></div>'
                + rows.join('') + '</div>'
                + offLine
                + (moved.length ? _renderCrossings(dated, chrono, chapterIndex, movedAway) : '');
        }

        // Why the chart leaves things out, said once and plainly: whole
        // storylines with no day field, chapters with none yet, and stray
        // scenes inside charted chapters. Ends with how to add one.
        function _storyOffLineNote(undatedChapters, field) {
            const scenes = storyModel.scenes;
            const list = names => names.length > 1
                ? names.slice(0, -1).join(', ') + ' and ' + names[names.length - 1] : names[0];
            const chName = b => _storyEsc(_storyChapterLabel(b.chapter));
            // "Chapters 0, 1 and 4" rather than "Chapter 0, Chapter 1 and Chapter 4".
            const chList = bs => bs.length > 1 && bs.every(b => /^\d+$/.test(String(b.chapter).trim()))
                ? 'Chapters ' + list(bs.map(b => String(b.chapter).trim()))
                : list(bs.map(chName));
            const code = '<code>' + field + '</code>';
            const lines = [];
            const bare = storyModel.threads.filter(t => scenes.some(s => s.thread === t) && !scenes.some(s => s.thread === t && s.day != null));
            const inBare = b => scenes.slice(b.start, b.start + b.scenes).every(s => bare.includes(s.thread));
            bare.forEach(function(t) {
                const chs = undatedChapters.filter(b => inBare(b) && scenes.slice(b.start, b.start + b.scenes).some(s => s.thread === t));
                lines.push('The <b>' + _storyEsc(t) + '</b> storyline has no ' + code + ', so '
                    + (chs.length ? chList(chs).replace(/^Chapters /, 'chapters ') + (chs.length === 1 ? ' is' : ' are') : 'it is')
                    + ' not on this chart.');
            });
            const rest = undatedChapters.filter(b => !inBare(b));
            if (rest.length) {
                lines.push(chList(rest) + (rest.length === 1 ? ' has' : ' have') + ' no ' + code + ' yet.');
            }
            const charted = new Set(storyModel.bands.filter(b => !undatedChapters.includes(b)).map(b => b.start));
            const stray = storyModel.bands.filter(b => charted.has(b.start))
                .flatMap(b => scenes.slice(b.start, b.start + b.scenes).filter(s => s.day == null)
                    .map(s => '“' + _storyEsc(s.title || s.path) + '” (' + chName(b) + ')'));
            if (stray.length) {
                lines.push((stray.length === 1 ? 'One scene' : stray.length + ' scenes') + ' in the chapters above '
                    + (stray.length === 1 ? 'has' : 'have') + ' no ' + code + ': ' + list(stray) + '.');
            }
            if (!lines.length) return '';
            return '<div class="story-offline"><p>' + lines.join(' ') + '</p>'
                + '<p>To place a scene here, add <code>' + field + ': &lt;number&gt;</code> to its frontmatter.</p></div>';
        }

        // ── Storyline rhythm: when each storyline is on and off the page ──
        function _renderRhythm() {
            if (!storyModel.has_threads) return '';
            const scenes = storyModel.scenes;
            const n = scenes.length;
            const chapterOf = i => _storyChapterLabel(scenes[i].chapter);
            const rows = storyModel.threads.map(function(name) {
                const at = [];
                scenes.forEach((s, i) => { if (s.thread === name) at.push(i); });
                if (!at.length) return '';
                // The longest run of scenes between two appearances.
                let gap = 0, from = -1;
                for (let k = 1; k < at.length; k++) {
                    const g = at[k] - at[k - 1] - 1;
                    if (g > gap) { gap = g; from = at[k - 1] + 1; }
                }
                const facts = [at.length + ' scene' + (at.length === 1 ? '' : 's'),
                    'first at scene ' + (at[0] + 1) + (at[0] ? ' (' + _storyEsc(chapterOf(at[0])) + ')' : '')];
                if (gap >= 2) {
                    const a = chapterOf(from), z = chapterOf(from + gap - 1);
                    facts.push('away longest for ' + gap + ' scenes (' + _storyEsc(a === z ? a : a + ' to ' + z) + ')');
                }
                if (at[at.length - 1] < n - 1) facts.push('last at scene ' + (at[at.length - 1] + 1));
                const hue = _storyThreadHue(name);
                const cells = scenes.map(s => '<i' + (s.thread === name ? ' class="on"' : '') + '></i>').join('');
                return '<div class="story-rhythm-row"><span class="story-rhythm-name"><i class="story-swatch" style="background:'
                    + hue + '"></i>' + _storyEsc(name) + '</span>'
                    + '<span class="story-rhythm-strip" style="--n:' + n + ';--hue:' + hue + '" aria-hidden="true">' + cells + '</span>'
                    + '<span class="story-rhythm-facts">' + facts.join(' · ') + '</span></div>';
            }).join('');
            return '<h3 class="story-h">Storyline rhythm</h3>'
                + '<p class="story-sub">Where each storyline is on the page, scene by scene in reading order.</p>'
                + '<div class="story-rhythm">' + rows + '</div>';
        }

        // ── Progress: each chapter's scenes by status ─────────────────────
        function _renderProgress() {
            const statuses = _storyStatuses();
            if (!statuses.length) return '';
            const scenes = storyModel.scenes;
            const hue = _storyStatusHue;
            const most = Math.max.apply(null, storyModel.bands.map(b => b.scenes)) || 1;
            const rows = storyModel.bands.map(function(b) {
                const mine = scenes.slice(b.start, b.start + b.scenes);
                const full = _storyChapterLabel(b.chapter);
                const cells = mine.map(function(s) {
                    const c = hue(s.status);
                    return '<i' + (c ? ' style="background:' + c + '"' : ' class="is-none"')
                        + ' title="' + _storyEsc((s.title || s.path) + ' · ' + (s.status || 'no status') + ' · ' + s.words.toLocaleString() + ' words') + '"></i>';
                }).join('');
                const counts = statuses.concat(['']).map(function(st) {
                    const k = mine.filter(s => s.status === st).length;
                    return k ? k + ' ' + _storyEsc(st || 'no status') : '';
                }).filter(Boolean);
                return '<div class="story-progress-row"><span class="story-row-name"'
                    + _storyFitAttr([full].concat(_storyShortChapter(b.chapter))) + ' title="' + _storyEsc(full) + '">'
                    + _storyEsc(full) + '</span>'
                    + '<span class="story-progress-bar" style="width:' + (100 * b.scenes / most).toFixed(2) + '%">' + cells + '</span>'
                    + '<span class="story-row-facts">' + counts.join(' · ') + ' · ' + _storyWordsShort(b.words) + ' words</span></div>';
            }).join('');
            const legend = statuses.map(st => '<span><i class="story-swatch" style="background:' + hue(st) + '"></i><b>'
                + _storyEsc(st) + '</b> ' + scenes.filter(s => s.status === st).length + '</span>');
            const none = scenes.filter(s => !s.status).length;
            if (none) legend.push('<span><i class="story-swatch story-swatch-none"></i><b>no status</b> ' + none + '</span>');
            return '<h3 class="story-h">Progress by chapter</h3>'
                + '<p class="story-sub">Each block is a scene, coloured by its <code>status</code>.</p>'
                + '<div class="story-legend">' + legend.join('') + '</div>'
                + '<div class="story-progress">' + rows + '</div>';
        }

        // ── Missing data: what keeps a scene off the views above ─────────
        function _storyMissingRow(what, scenes) {
            if (!scenes.length) return '';
            const SHOWN = 6;
            const chip = s => '<button type="button" class="story-chip" data-scene="' + s.index + '" data-timeline-view="missing">'
                + _storyEsc(s.title || s.path) + '</button>';
            const head = scenes.slice(0, SHOWN).map(chip).join('');
            const rest = scenes.slice(SHOWN);
            const more = rest.length
                ? '<details class="story-more"><summary>' + rest.length + ' more</summary>' + rest.map(chip).join('') + '</details>'
                : '';
            return '<div class="story-missing-row"><span class="story-missing-what">' + what + '</span>'
                + '<span class="story-missing-list">' + head + more + '</span></div>';
        }

        function _renderMissing() {
            const scenes = storyModel.scenes;
            const field = s => '<code>' + _storyEsc(s) + '</code>';
            const count = (n, noun) => n + ' ' + noun + (n === 1 ? '' : 's');
            const bare = scenes.filter(s => !s.has_frontmatter);
            const rows = [];
            if (bare.length) rows.push(_storyMissingRow(count(bare.length, 'scene') + ' with no frontmatter', bare));
            if (storyModel.has_threads) {
                const noThread = scenes.filter(s => s.has_frontmatter && !s.thread);
                if (noThread.length) rows.push(_storyMissingRow(count(noThread.length, 'scene') + ' with no ' + field(storyModel.thread_field), noThread));
            }
            if (storyModel.has_chronology) {
                // A storyline is dated once any of its scenes is; its other
                // scenes are then missing a value rather than not using it.
                const dated = storyModel.threads.filter(t => scenes.some(s => s.thread === t && s.day != null));
                dated.forEach(function(t) {
                    const missing = scenes.filter(s => s.thread === t && s.day == null);
                    if (missing.length) rows.push(_storyMissingRow(count(missing.length, _storyEsc(t) + ' scene')
                        + ' with no ' + field(storyModel.day_field), missing));
                });
            }
            if (!rows.length) return '';
            return '<h3 class="story-h">Missing from the timeline</h3><div class="story-missing">' + rows.join('') + '</div>';
        }

        function buildTimelineTab() {
            if (_timelineBuilt) return;
            const host = document.getElementById('timelineContent');
            if (!host || typeof storyModel !== 'object' || !storyModel) return;
            const chapters = _storyChapters();
            const chapterIndex = {};
            chapters.forEach((c, i) => { chapterIndex[c] = i; });

            const section = html => html ? '<div class="story-section">' + html + '</div>' : '';
            const missing = _renderMissing();
            host.innerHTML =
                '<div class="story-section">' + _renderMap(chapterIndex) + '</div>'
                + '<div class="story-section">' + _renderStoryTime(chapterIndex) + '</div>'
                + section(_renderRhythm())
                + section(_renderProgress())
                + (missing ? '<div class="story-section">' + missing + '</div>' : '');

            // Any marked element opens its scene, so the views are navigation
            // as well as diagnosis.
            host.querySelectorAll('[data-scene]').forEach(function(el) {
                const scene = storyModel.scenes[+el.dataset.scene];
                if (!scene) return;
                el.style.cursor = 'pointer';
                el.setAttribute('role', 'button');
                el.setAttribute('tabindex', '0');
                el.setAttribute('aria-label', _storySceneAccessibleName(scene, el));
                el.addEventListener('mousemove', function(e) { _storyCardShow(scene, e); });
                el.addEventListener('mouseleave', _storyCardHide);
                el.addEventListener('click', function() {
                    _storyCardHide();
                    if (typeof openSceneModal === 'function') openSceneModal(scene.path);
                });
                el.addEventListener('keydown', function(event) {
                    if (event.key !== 'Enter' && event.key !== ' ') return;
                    event.preventDefault();
                    el.click();
                });
            });
            _storyFitLabels(host);
            if (!_timelineResize && typeof ResizeObserver === 'function') {
                _timelineResize = new ResizeObserver(function() {
                    const el = document.getElementById('timelineContent');
                    if (el && el.offsetParent) _storyFitLabels(el);
                });
                _timelineResize.observe(host);
            }
            // A scroll or a tab change must not strand the card on screen.
            window.addEventListener('scroll', _storyCardHide, { passive: true });
            _timelineBuilt = true;
        }

        var _timelineResize = null;

        function refreshTimelineTab() {
            _timelineBuilt = false;
            if (currentTab === 'timeline') buildTimelineTab();
        }
