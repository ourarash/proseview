// "What changed" drawn as a map of the book: one column per scene in book
// order, grouped by chapter folder; words written rise above the line and
// words cut drop below it. Over 7 or 30 days a day strip sits above, and
// under Git a line of commits replaces the drop-down. Loaded on first use
// by js/70-dashboard.js (renderLedger).
window.proseviewWhatChanged = (function() {
    function el(tag, props, kids) {
        var node = document.createElement(tag);
        Object.keys(props || {}).forEach(function(k) {
            var v = props[k];
            if (v === undefined || v === null || v === false) return;
            if (k === 'text') node.textContent = v;
            else if (k === 'className') node.className = v;
            else if (k === 'style') node.setAttribute('style', v);
            else if (k.slice(0, 2) === 'on') node.addEventListener(k.slice(2), v);
            else node.setAttribute(k, v);
        });
        (kids || []).forEach(function(kid) { if (kid) node.append(kid); });
        return node;
    }

    // A bar's height as a share of the largest, never thinner than 2px.
    function bar(n, max) { return el('i', {style: 'height:max(2px,' + Math.round(n / max * 100) + '%)'}); }

    function num(n) { return Math.abs(n).toLocaleString('en-US'); }
    function signed(n) { return n ? (n > 0 ? '+' : '\u2212') + num(n) : '0'; }

    function day(iso) {
        var p = iso.split('-').map(Number);
        return new Date(p[0], p[1] - 1, p[2]).toLocaleDateString('en-US', {month: 'short', day: 'numeric'});
    }

    function isoOf(d) {
        return d.getFullYear() + '-' + String(d.getMonth() + 1).padStart(2, '0') + '-' + String(d.getDate()).padStart(2, '0');
    }

    function when(seconds) {
        if (!seconds) return '';
        var then = new Date(seconds * 1000), now = new Date();
        var start = function(d) { return new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime(); };
        var days = Math.round((start(now) - start(then)) / 86400000);
        var time = then.toLocaleTimeString([], {hour: '2-digit', minute: '2-digit', hour12: false});
        if (days === 0) return 'today ' + time;
        if (days === 1) return 'yesterday ' + time;
        return then.toLocaleDateString('en-US', {month: 'short', day: 'numeric'}) + ' ' + time;
    }

    function totals(rows) {
        var w = rows.reduce(function(n, r) { return n + r.written; }, 0);
        var c = rows.reduce(function(n, r) { return n + r.cut; }, 0);
        function cell(value, label, cls) {
            return el('div', {}, [el('span', {className: 'ledger-total' + (cls ? ' ' + cls : ''), text: value}), el('span', {text: label})]);
        }
        return el('div', {className: 'ledger-totals'}, [
            cell('+' + num(w), 'written', 'ledger-written'), cell(w || c ? '\u2212' + num(c) : '0', 'cut', 'ledger-cut'),
            cell(signed(w - c), 'net')]);
    }

    // One column per day of the period, oldest left; days the record has
    // nothing for are said to be so rather than drawn as zero.
    function dayStrip(byDay, period) {
        var span = period === 'month' ? 30 : 7;
        var seen = {};
        byDay.forEach(function(d) { seen[d.day] = d; });
        var today = new Date();
        var days = [];
        for (var i = span - 1; i >= 0; i--) {
            var d = new Date(today.getFullYear(), today.getMonth(), today.getDate() - i);
            days.push(isoOf(d));
        }
        var max = Math.max(1, Math.max.apply(null, byDay.map(function(d) { return Math.max(d.written, d.cut); })));
        var cols = days.map(function(iso, i) {
            var d = seen[iso], last = i === days.length - 1;
            var label = last ? 'Today' : day(iso);
            // Every day over a week; over a month, a week apart counting back from today.
            var showLabel = span === 7 || (span - 1 - i) % 7 === 0;
            var tip = d ? label + ': +' + num(d.written) + ' written, \u2212' + num(d.cut) + ' cut'
                : label + ': Proseview has no record of this day';
            return el('div', {className: 'wc-day' + (d ? '' : ' is-missing') + (last ? ' is-today' : ''), title: tip, role: 'img', 'aria-label': tip}, [
                el('div', {className: 'wc-up'}, [d && d.written ? bar(d.written, max) : null]),
                el('div', {className: 'wc-axis'}),
                el('div', {className: 'wc-down'}, [d && d.cut ? bar(d.cut, max) : null]),
                showLabel ? el('span', {className: 'wc-day-label', text: label}) : el('span', {className: 'wc-day-label', text: '\u00a0'}),
                span === 7 ? el('span', {className: 'wc-day-net', text: d ? signed(d.written - d.cut) : 'no record'}) : null
            ]);
        });
        return el('section', {className: 'wc-section'}, [
            el('h3', {className: 'wc-head', text: 'Day by day'}),
            el('div', {className: 'wc-days' + (span === 30 ? ' is-month' : '')}, cols)]);
    }

    // The commits, oldest left, as dots on a line ending at the files now.
    function commitLine(data, onCommit) {
        var commits = (data.commits || []).slice().reverse();
        if (!commits.length) return null;
        var picked = commits.find(function(c) { return c.sha === data.sha; }) || commits[commits.length - 1];
        var dots = commits.map(function(c) {
            var on = c.sha === picked.sha;
            return el('button', {type: 'button', className: 'wc-commit' + (on ? ' is-on' : ''), 'aria-pressed': on ? 'true' : 'false',
                title: day(c.date) + ' \u00b7 ' + c.subject, 'aria-label': 'Compare with commit of ' + day(c.date) + ': ' + c.subject,
                onclick: function() { if (!on) onCommit(c.sha); }}, [el('span')]);
        });
        return el('section', {className: 'wc-section'}, [
            el('h3', {className: 'wc-head', text: 'Compare with a commit'}),
            el('div', {className: 'wc-commits'}, [el('div', {className: 'wc-commit-track'}, dots), el('span', {className: 'wc-now', text: 'Now'})]),
            el('div', {className: 'wc-commit-ends'}, [el('span', {text: day(commits[0].date)}), el('span', {text: 'Today, with uncommitted edits'})])]);
    }

    function chapterGroups(rows) {
        var byPath = {};
        rows.forEach(function(r) { byPath[r.path] = r; });
        var order = (typeof paths !== 'undefined' && Array.isArray(paths)) ? paths : [];
        var groups = [], index = {};
        function group(key, label) {
            if (!(key in index)) { index[key] = groups.length; groups.push({key: key, label: label, scenes: []}); }
            return groups[index[key]];
        }
        order.forEach(function(p) {
            var folder = p.indexOf('/') === -1 ? '' : p.slice(0, p.lastIndexOf('/'));
            var m = (typeof meta !== 'undefined' && meta[p]) || {};
            group(folder, m.chapter ? String(m.chapter) : '').scenes.push({path: p, title: m.title || p, row: byPath[p] || null});
            delete byPath[p];
        });
        // Changed scenes the page doesn't list yet, such as one just created.
        var rest = Object.keys(byPath).map(function(k) { return byPath[k]; }).filter(function(r) { return r.live; });
        if (rest.length) {
            var g = group('\u0000new', 'New');
            rest.forEach(function(r) { g.scenes.push({path: r.path, title: r.title, row: r}); });
        }
        groups.forEach(function(g, i) { if (!g.label) g.label = String(i + 1); });
        return groups;
    }

    function bookMap(rows, onPick) {
        var groups = chapterGroups(rows);
        var removed = rows.filter(function(r) { return !r.live; });
        var max = Math.max(1, Math.max.apply(null, rows.map(function(r) { return Math.max(r.written, r.cut); })));
        var total = groups.reduce(function(n, g) { return n + g.scenes.length; }, 0);
        var changed = rows.filter(function(r) { return r.live; }).length;
        var detail = el('div', {className: 'wc-detail', 'aria-live': 'polite'});

        function show(s, button) {
            var r = s.row;
            var tag = r.status === 'new' ? 'new' : r.status === 'renamed' ? 'renamed' : '';
            detail.replaceChildren.apply(detail, [
                el('strong', {text: s.title}),
                tag ? el('span', {className: 'ledger-tag', text: tag, title: r.status === 'renamed' ? r.old_path : null}) : null,
                el('span', {className: 'wc-detail-nums'}, [
                    el('b', {className: 'ledger-written', text: '+' + num(r.written)}), document.createTextNode(' written \u00b7 '),
                    el('b', {className: 'ledger-cut', text: r.cut ? '\u2212' + num(r.cut) : '0'}), document.createTextNode(' cut \u00b7 ' + signed(r.written - r.cut) + ' net')]),
                r.saved ? el('span', {className: 'wc-muted', text: 'Saved ' + when(r.saved)}) : null].filter(Boolean));
            map.querySelectorAll('.wc-scene.is-on').forEach(function(b) { b.classList.remove('is-on'); });
            if (button) button.classList.add('is-on');
        }

        var first = null, firstSize = -1;
        var map = el('div', {className: 'wc-map'}, groups.map(function(g) {
            var touched = g.scenes.some(function(s) { return s.row; });
            return el('div', {className: 'wc-chapter' + (touched ? ' is-touched' : ''), style: 'flex-grow:' + g.scenes.length}, [
                el('div', {className: 'wc-chapter-scenes'}, g.scenes.map(function(s) {
                    var r = s.row;
                    if (!r) return el('span', {className: 'wc-scene is-same', title: s.title + ': unchanged'}, [el('div', {className: 'wc-up'}), el('div', {className: 'wc-axis'}), el('div', {className: 'wc-down'})]);
                    var label = s.title + ': +' + num(r.written) + ' written, \u2212' + num(r.cut) + ' cut';
                    var b = el('button', {type: 'button', className: 'wc-scene', 'data-scene-path': s.path, 'aria-label': label}, [
                        el('div', {className: 'wc-up'}, [r.written ? bar(r.written, max) : null]),
                        el('div', {className: 'wc-axis'}),
                        el('div', {className: 'wc-down'}, [r.cut ? bar(r.cut, max) : null]),
                        r.status === 'new' ? el('span', {className: 'wc-new', text: 'new', 'aria-hidden': 'true'}) : null]);
                    var show1 = function() { show(s, b); };
                    b.addEventListener('mouseenter', show1);
                    b.addEventListener('focus', show1);
                    b.addEventListener('click', function() { onPick(s.path); });
                    var size = r.written + r.cut;
                    if (size > firstSize) { first = [s, b]; firstSize = size; }
                    return b;
                })),
                el('span', {className: 'wc-chapter-label', text: g.label, title: g.key || null})]);
        }));
        if (first) show(first[0], first[1]);
        else detail.append(el('span', {className: 'wc-muted', text: 'No scene has changed.'}));

        var kids = [
            el('div', {className: 'wc-head-row'}, [el('h3', {className: 'wc-head', text: 'Where in the book'}),
                el('span', {className: 'wc-muted', text: 'One column per scene, in book order. Hover for its numbers, click to open it.'})]),
            map, detail,
            el('div', {className: 'wc-legend'}, [
                el('span', {}, [el('i', {className: 'is-written'}), document.createTextNode('written')]),
                el('span', {}, [el('i', {className: 'is-cut'}), document.createTextNode('cut')]),
                el('span', {text: changed + ' of ' + total + (total === 1 ? ' scene' : ' scenes') + ' changed'})])];
        if (removed.length) {
            kids.push(el('p', {className: 'wc-muted wc-removed', text: 'Removed: ' + removed.map(function(r) {
                return r.title + ' (\u2212' + num(r.cut) + ')';
            }).join(', ')}));
        }
        return el('section', {className: 'wc-section'}, kids);
    }

    function render(body, data, hooks) {
        var rows = data.rows || [];
        var parts = [];
        if (data.source === 'git') parts.push(commitLine(data, hooks.onCommit));
        parts.push(totals(rows));
        if (data.by_day && data.by_day.length) parts.push(dayStrip(data.by_day, data.period));
        parts.push(bookMap(rows, hooks.onPick));
        parts.forEach(function(p) { if (p) body.append(p); });
    }

    return {render: render};
})();
