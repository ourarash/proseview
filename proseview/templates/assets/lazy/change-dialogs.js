// The change dialogs: New scene after this, and a file's Rename and Delete
// when other files name it. Loaded by 75-file-management.js on first use.
// One nonmodal dialog: the chapter on the left, the writer's own files that
// name the changed ones on the right, each with its own checkbox. Centred at
// first; the header moves it and the corner handle resizes it, inside the
// window at any zoom. Proseview's own data in .proseview/ moves without being
// listed. The toast afterwards offers one Undo.
(function() {
    'use strict';
    // ── Change dialogs: New scene after this, Rename, Delete ────────────
    // One nonmodal dialog for changes that rename or remove manuscript
    // files: the chapter on the left, the writer's own files that name the
    // changed ones on the right, each with its own checkbox. Centred at
    // first; the header moves it and the corner handle resizes it, inside
    // the window at any zoom. Proseview's own data in .proseview/ moves
    // without being listed. The toast afterwards offers one Undo.

    function pvEl(tag, className, text) {
        var node = document.createElement(tag);
        if (className) node.className = className;
        if (text != null) node.textContent = text;
        return node;
    }

    function pvPlural(n, word) { return n + ' ' + word + (n === 1 ? '' : 's'); }

    // The chapter label the Outline shows: "Chapter 8" for a bare number.
    function pvChapterLabel(scenePath) {
        var m = (typeof meta === 'object' && meta && scenePath) ? meta[scenePath] : null;
        var chapter = String((m && m.chapter) || '').trim();
        return !chapter ? '' : /^\d+$/.test(chapter) ? 'Chapter ' + chapter : chapter;
    }

    // The page would reload after the change, so ask whatever guards
    // closing the tab (a scene, note or plan draft) first.
    function pvOpenEditsBlock() {
        var probe = new Event('beforeunload', {cancelable: true});
        window.dispatchEvent(probe);
        return probe.defaultPrevented;
    }

    // "Rename in Git too": git mv for tracked files, remembered per book.
    function pvGitKey() { return 'proseview-git-mv:' + (typeof repoRoot === 'string' ? repoRoot : ''); }
    function pvGitPreference() {
        try { return localStorage.getItem(pvGitKey()) !== '0'; } catch (error) { return true; }
    }
    function pvGitNote(result) {
        var n = result && result.git_failed;
        return n ? ' Git couldn\u2019t record ' + pvPlural(n, 'rename') + ', so ' + (n === 1 ? 'it was' : 'they were') + ' renamed plainly.' : '';
    }

    // As the server's title_from_typed: "the-laptop" is "The Laptop".
    function pvTitleFromTyped(text) {
        var title = String(text || '').replace(/\s+/g, ' ').trim();
        var slug = title.replace(/\.md$/i, '');
        if (!/^[a-z0-9]+(?:[-_][a-z0-9]+)+$/.test(slug)) return title;
        return slug.split(/[-_]/).map(function(w) { return w.charAt(0).toUpperCase() + w.slice(1); }).join(' ');
    }

    function pvChangeDialog(opts) {
        if (typeof closeObsidianPopover === 'function') closeObsidianPopover(false);
        var pop = pvEl('div', 'pv-new-scene');
        pop.setAttribute('role', 'dialog');
        pop.setAttribute('aria-label', opts.label);
        var scroller = pvEl('div', 'pv-new-scene-scroll');
        pop.appendChild(scroller);
        var head = pvEl('div', 'pv-new-scene-head');
        var titleEl = pvEl('h2', 'pv-new-scene-title', opts.title);
        var subtitle = pvEl('p', 'pv-new-scene-subtitle', '\u00a0');
        var fields = pvEl('div', 'pv-new-scene-fields');
        head.append(titleEl, subtitle, fields);
        var body = pvEl('div', 'pv-new-scene-body');
        body.setAttribute('aria-live', 'polite');
        var footer = pvEl('div', 'pv-new-scene-footer');
        var actions = pvEl('div', 'pv-new-scene-actions');
        var git = pvEl('label', 'pv-cd-git');
        git.hidden = true;
        git.title = 'Uses git mv so Git shows these as renames; only the renames are staged, not your text changes.';
        var gitCheck = pvEl('input');
        gitCheck.type = 'checkbox';
        gitCheck.checked = pvGitPreference();
        gitCheck.onchange = function() {
            try { localStorage.setItem(pvGitKey(), gitCheck.checked ? '1' : '0'); } catch (error) {}
        };
        git.append(gitCheck, pvEl('span', '', 'Rename in Git too'));
        // The dialog's settings, at the top under the name fields.
        var options = pvEl('div', 'pv-cd-options');
        options.appendChild(git);
        head.appendChild(options);
        footer.appendChild(actions);
        scroller.append(head, body, footer);
        var grip = pvEl('button', 'pv-new-scene-resize');
        grip.type = 'button';
        grip.title = 'Drag to resize';
        grip.setAttribute('aria-label', 'Resize');
        pop.appendChild(grip);

        var BOX_KEY = 'proseview-change-dialog-box';
        var box = null;
        try { box = JSON.parse(localStorage.getItem(BOX_KEY) || 'null'); } catch (error) {}
        function place() {
            if (!pop.isConnected) return;
            var vw = window.innerWidth, vh = window.innerHeight;
            if (vw <= 600) {
                pop.style.width = pop.style.height = '';
                pop.style.left = '12px';
                pop.style.top = Math.max(12, (vh - pop.offsetHeight) / 2) + 'px';
                return;
            }
            if (box && box.width) pop.style.width = Math.min(box.width, vw - 24) + 'px';
            if (box && box.height) pop.style.height = Math.min(box.height, vh - 48) + 'px';
            var w = pop.offsetWidth, h = pop.offsetHeight;
            var left = box && box.left != null ? box.left : (vw - w) / 2;
            var top = box && box.top != null ? box.top : (vh - h) / 2;
            pop.style.left = Math.round(Math.max(12, Math.min(left, vw - w - 12))) + 'px';
            pop.style.top = Math.round(Math.max(12, Math.min(top, vh - h - 12))) + 'px';
        }
        function remember(next) {
            box = Object.assign({}, box || {}, next);
            try { localStorage.setItem(BOX_KEY, JSON.stringify(box)); } catch (error) {}
        }
        function track(event, move) {
            if (event.button !== 0 || window.innerWidth <= 600) return;
            if (event.target.closest('button, input, a')) return;
            event.preventDefault();
            var startX = event.clientX, startY = event.clientY;
            var rect = pop.getBoundingClientRect();
            pop.classList.add('is-dragging');
            function onMove(e) { move(rect, e.clientX - startX, e.clientY - startY); }
            function onUp() {
                pop.classList.remove('is-dragging');
                document.removeEventListener('pointermove', onMove);
                document.removeEventListener('pointerup', onUp);
                var r = pop.getBoundingClientRect();
                remember({left: r.left, top: r.top, width: r.width, height: pop.style.height ? r.height : null});
            }
            document.addEventListener('pointermove', onMove);
            document.addEventListener('pointerup', onUp);
        }
        function resizeBy(rect, dx, dy) {
            pop.style.width = Math.max(360, Math.min(rect.width + dx, window.innerWidth - rect.left - 12)) + 'px';
            pop.style.height = Math.max(260, Math.min(rect.height + dy, window.innerHeight - rect.top - 12)) + 'px';
        }
        head.addEventListener('pointerdown', function(event) {
            track(event, function(rect, dx, dy) {
                var vw = window.innerWidth, vh = window.innerHeight;
                pop.style.left = Math.max(12, Math.min(rect.left + dx, vw - rect.width - 12)) + 'px';
                pop.style.top = Math.max(12, Math.min(rect.top + dy, vh - rect.height - 12)) + 'px';
            });
        });
        grip.addEventListener('pointerdown', function(event) {
            if (event.button !== 0 || window.innerWidth <= 600) return;
            event.preventDefault();
            var startX = event.clientX, startY = event.clientY;
            var rect = pop.getBoundingClientRect();
            function onMove(e) { resizeBy(rect, e.clientX - startX, e.clientY - startY); }
            function onUp() {
                document.removeEventListener('pointermove', onMove);
                document.removeEventListener('pointerup', onUp);
                remember({width: pop.offsetWidth, height: pop.offsetHeight});
            }
            document.addEventListener('pointermove', onMove);
            document.addEventListener('pointerup', onUp);
        });
        // Arrow keys on the focused handle resize too.
        grip.addEventListener('keydown', function(event) {
            var step = event.shiftKey ? 40 : 10;
            var dx = {ArrowLeft: -step, ArrowRight: step}[event.key] || 0;
            var dy = {ArrowUp: -step, ArrowDown: step}[event.key] || 0;
            if (!dx && !dy) return;
            event.preventDefault();
            resizeBy(pop.getBoundingClientRect(), dx, dy);
            remember({width: pop.offsetWidth, height: pop.offsetHeight});
        });
        function onWindowResize() {
            if (!pop.isConnected) { window.removeEventListener('resize', onWindowResize); return; }
            place();
        }
        window.addEventListener('resize', onWindowResize);
        pop.addEventListener('keydown', function(event) {
            if (event.key !== 'Enter' || event.isComposing) return;
            if (event.metaKey || event.ctrlKey || (event.target.matches && event.target.matches('input[type=text]'))) {
                event.preventDefault();
                opts.onSubmit();
            }
        });

        function button(text, primary, onClick) {
            var b = pvEl('button', 'pv-obsidian-btn' + (primary ? ' is-primary' : ''), text);
            b.type = 'button';
            b.onclick = onClick;
            return b;
        }
        function close() {
            if (typeof closeObsidianPopover === 'function' && _obsidianPopover === pop) closeObsidianPopover(true);
            else pop.remove();
        }
        var cancelBtn = button('Cancel', false, close);
        var api = {
            pop: pop, titleEl: titleEl, subtitle: subtitle, fields: fields, body: body,
            actions: actions, button: button, place: place, close: close, options: options,
            // Shown when git tracks a file the change renames.
            gitOption: function(show) { git.hidden = !show; },
            useGit: function() { return !git.hidden && gitCheck.checked; },
            // Keeps the scroll position, so a new preview does not jump.
            layout: function(left, right) {
                var scroller = pop.querySelector('.pv-new-scene-scroll');
                var top = scroller ? scroller.scrollTop : 0;
                body.innerHTML = '';
                body.classList.toggle('has-side', !!right);
                [left, right].forEach(function(part) {
                    if (!part) return;
                    var col = pvEl('div', 'pv-cd-col');
                    col.appendChild(part);
                    body.appendChild(col);
                });
                place();
                if (scroller) scroller.scrollTop = top;
            },
            setActions: function(primaryButtons) {
                actions.innerHTML = '';
                actions.appendChild(cancelBtn);
                primaryButtons.forEach(function(b) { actions.appendChild(b); });
            },
            open: function(anchor, focus) {
                document.body.appendChild(pop);
                if (typeof _obsidianPopover !== 'undefined') {
                    _obsidianPopover = pop;
                    _obsidianPopoverOpener = anchor;
                }
                place();
                (focus || cancelBtn).focus();
            }
        };
        return api;
    }

    function pvSplitName(name) {
        var m = /^(\d+)-?(.*)$/.exec(name || '');
        return m ? {number: m[1], slug: m[2]} : {number: '', slug: name || ''};
    }

    // A column's header line: a label on the left (or a node, such as a
    // select-all checkbox), a count on the right.
    function pvColumnHead(label, count) {
        var head = pvEl('div', 'pv-cd-colhead');
        var left = typeof label === 'string' ? pvEl('span', 'pv-cd-collabel', label) : label;
        var right = pvEl('span', 'pv-cd-colcount', count || '');
        head.append(left, right);
        return {el: head, count: right};
    }

    // The chapter as a list: number, title, file name without the number.
    // opts: label, count, newTitle, state ({showEarlier}), onChange.
    function pvChapterList(rows, opts) {
        var wrap = pvEl('div', 'pv-cd-section pv-chapter');
        wrap.appendChild(pvColumnHead(opts.label || 'Scenes', opts.count).el);
        var list = pvEl('ol', 'pv-cd-rows pv-chapter-rows');
        list.setAttribute('aria-label', opts.label || 'Scenes');
        function number(row) {
            var b = pvEl('span', 'pv-chapter-num');
            // A chapter row gives its numbers (ch09 → 09); a scene's come from its name.
            var was = row.from ? (row.was != null ? row.was : pvSplitName(row.from).number) : '';
            var now = row.num != null ? row.num : pvSplitName(row.name).number;
            if (row.from && was && now && was !== now) {
                b.append(pvEl('span', 'pv-chapter-was', was), pvEl('span', 'pv-chapter-arrow', '\u2192'),
                         pvEl('span', 'pv-chapter-now', now));
                b.setAttribute('aria-label', 'number ' + was + ' becomes ' + now);
            } else {
                b.textContent = now;
            }
            return b;
        }
        function item(row) {
            var li = pvEl('li', 'pv-cd-row pv-chapter-row is-' + row.kind);
            li.dataset.name = row.name;
            if (row.from) li.dataset.from = row.from;
            var text = pvEl('span', 'pv-cd-text');
            var title = row.kind === 'new' && opts.newTitle !== undefined ? opts.newTitle : (row.title || '');
            var titleEl = pvEl('span', 'pv-chapter-title' + (title ? '' : row.kind === 'new' ? ' is-untitled' : ''),
                               title || (row.kind === 'new' ? 'Untitled' : pvSplitName(row.name).slug));
            var oldSlug = row.from ? pvSplitName(row.from).slug : '';
            var newSlug = pvSplitName(row.name).slug;
            var slug = pvEl('code', 'pv-chapter-slug');
            if (row.note) {
                slug.textContent = row.note;
            } else if (row.from && oldSlug && oldSlug !== newSlug) {
                slug.append(pvEl('s', '', oldSlug), document.createTextNode(' \u2192 ' + newSlug));
            } else {
                slug.textContent = newSlug;
            }
            text.append(titleEl, slug);
            var end = pvEl('span', 'pv-cd-end');
            if (row.kind === 'new') end.appendChild(pvEl('span', 'pv-chapter-pill is-new', row.pill || 'New'));
            if (row.kind === 'deleted') end.appendChild(pvEl('span', 'pv-chapter-pill', row.pill || 'To trash'));
            if (row.scene) {
                var was = pvSplitName(row.from).number, now = pvSplitName(row.name).number;
                if (!(Number(was) === row.scene[0] && Number(now) === row.scene[1])) {
                    end.appendChild(pvEl('span', 'pv-chapter-pill', 'scene: ' + row.scene[0] + ' \u2192 ' + row.scene[1]));
                }
            }
            if (row.folder) li.classList.add('is-folder');
            else li.appendChild(number(row));
            li.append(text, end);
            return li;
        }
        // The scenes before the change that stay as they are fold into one
        // row that opens them.
        var firstChange = rows.findIndex(function(r) {
            return !((r.kind === 'same' || r.kind === 'after') && (!r.from || r.from === r.name));
        });
        var earlier = firstChange > 0 ? firstChange : 0;
        var hidden = (earlier > 1 && !opts.state.showEarlier) ? earlier : 0;
        if (hidden) {
            var more = pvEl('li', 'pv-chapter-fold');
            var open = pvEl('button', 'pv-cd-row pv-chapter-row is-more');
            open.type = 'button';
            open.setAttribute('aria-expanded', 'false');
            var numOf = function(r) { return r.num != null ? r.num : pvSplitName(r.name).number; };
            var from = numOf(rows[0]), to = numOf(rows[hidden - 1]);
            open.append(pvEl('span', 'pv-chapter-num', from && to ? from + '\u2013' + to : ''),
                        pvEl('span', 'pv-cd-text', pvPlural(hidden, 'earlier ' + (opts.noun || 'scene')) + ' stay'));
            open.onclick = function() {
                opts.state.showEarlier = true;
                opts.onChange();
            };
            more.appendChild(open);
            list.appendChild(more);
        }
        rows.forEach(function(row, i) {
            if (i < hidden) return;
            list.appendChild(item(row));
        });
        wrap.appendChild(list);
        return wrap;
    }

    // The writer's files, a checkbox each and one in the header for all of
    // them. opts: files [{path, count, title, lines, fixed}], isChecked(path),
    // setChecked(path, on), label, title (tooltip), state ({moreFiles}),
    // empty (the line when there are no files).
    function pvFileChecklist(opts) {
        var wrap = pvEl('div', 'pv-cd-section pv-cd-files');
        var files = (opts.files || []).slice().sort(function(a, b) { return b.count - a.count; });
        if (!files.length) {
            wrap.appendChild(pvColumnHead(opts.label, 'none').el);
            wrap.appendChild(pvEl('p', 'pv-new-scene-note pv-cd-empty', opts.empty || 'None of your other files name it.'));
            return wrap;
        }
        var choosable = files.filter(function(f) { return !f.fixed; });
        var all = pvEl('label', 'pv-cd-collabel pv-new-scene-all');
        var allCheck = pvEl('input');
        allCheck.type = 'checkbox';
        all.append(allCheck, pvEl('span', '', opts.label));
        if (opts.title) all.title = opts.title;
        var head = pvColumnHead(all, '');
        wrap.appendChild(head.el);
        var list = pvEl('ul', 'pv-cd-rows pv-new-scene-files');
        var checks = [];
        var SHOWN = 4;
        var open = !!(opts.state && opts.state.moreFiles);
        files.forEach(function(f, i) {
            var li = pvEl('li');
            if (i >= SHOWN && !open) li.hidden = true;
            var row = pvEl('label', 'pv-cd-row pv-file-row');
            var check = pvEl('input');
            check.type = 'checkbox';
            if (f.fixed) {
                check.disabled = true;
                row.classList.add('is-fixed', 'is-off');
            } else {
                check.onchange = function() { opts.setChecked(f.path, check.checked); sync(); };
                checks.push([f, check, row]);
            }
            var name = f.path.split('/').pop().replace(/\.md$/i, '');
            var folder = f.path.indexOf('/') === -1 ? './' : f.path.slice(0, f.path.lastIndexOf('/') + 1);
            var text = pvEl('span', 'pv-cd-text');
            text.append(pvEl('span', 'pv-file-title', f.title ? name + ' \u00b7 ' + f.title : name),
                        pvEl('code', 'pv-file-path', folder + (f.fixed ? ' \u00b7 ' + f.fixed : '')));
            // A range that now names scenes in two chapters: what it becomes.
            (f.splits || []).forEach(function(split) {
                var line = pvEl('code', 'pv-cd-split', split.before + ' \u2192 ' + split.after);
                line.title = 'Line ' + split.line + ': the same scenes at their new addresses.';
                text.appendChild(line);
            });
            var end = pvEl('span', 'pv-cd-end');
            end.appendChild(pvEl('span', 'pv-file-count', String(f.count)));
            row.append(check, text, end);
            row.title = f.path + '\n' + (f.lines || []).map(function(line) { return line.line + ': ' + line.text; }).join('\n');
            li.appendChild(row);
            list.appendChild(li);
        });
        if (files.length > SHOWN && !open) {
            var moreLi = pvEl('li');
            var more = pvEl('button', 'pv-cd-row pv-file-more', pvPlural(files.length - SHOWN, 'more file'));
            more.type = 'button';
            more.onclick = function() {
                if (opts.state) opts.state.moreFiles = true;
                list.querySelectorAll('li[hidden]').forEach(function(li) { li.hidden = false; });
                var next = list.querySelectorAll('li')[SHOWN];
                moreLi.remove();
                var focus = next && next.querySelector('input:not(:disabled)');
                if (focus) focus.focus();
            };
            moreLi.appendChild(more);
            list.appendChild(moreLi);
        }
        wrap.appendChild(list);
        function sync() {
            var on = checks.filter(function(pair) { return opts.isChecked(pair[0].path); });
            checks.forEach(function(pair) {
                pair[1].checked = opts.isChecked(pair[0].path);
                pair[2].classList.toggle('is-off', !pair[1].checked);
            });
            allCheck.checked = choosable.length > 0 && on.length === choosable.length;
            allCheck.indeterminate = on.length > 0 && on.length < choosable.length;
            allCheck.disabled = !choosable.length;
            var counted = choosable.length ? on.map(function(pair) { return pair[0]; }) : files;
            var places = counted.reduce(function(sum, f) { return sum + f.count; }, 0);
            head.count.textContent = places + ' in ' + pvPlural(counted.length, 'file');
        }
        allCheck.onchange = function() {
            var on = allCheck.checked;
            choosable.forEach(function(f) { opts.setChecked(f.path, on); });
            sync();
        };
        sync();
        return wrap;
    }

    // The Name box: an optional number prefix ("04-", its own small field,
    // in the success colour) and the name after it, in one 40px box.
    function pvNameField(label) {
        var wrap = pvEl('div', 'pv-new-scene-field is-name');
        var id = 'pvName' + Math.random().toString(36).slice(2, 8);
        var title = pvEl('label', '', label);
        title.htmlFor = id;
        var box = pvEl('div', 'pv-cd-box');
        var prefix = pvEl('input', 'pv-cd-prefix');
        prefix.type = 'text';
        prefix.inputMode = 'numeric';
        prefix.hidden = true;
        prefix.setAttribute('aria-label', 'Number');
        var dash = pvEl('span', 'pv-cd-dash', '-');
        dash.hidden = true;
        var input = pvEl('input', 'pv-cd-name');
        input.type = 'text';
        input.id = id;
        box.append(prefix, dash, input);
        box.addEventListener('mousedown', function(event) {
            if (event.target === box) { event.preventDefault(); input.focus(); }
        });
        // Backspace at the start of the name goes into the number; "-" or
        // → at the end of the number goes back to the name.
        input.addEventListener('keydown', function(event) {
            if (prefix.hidden || input.selectionStart !== 0 || input.selectionEnd !== 0) return;
            if (event.key === 'Backspace' || event.key === 'ArrowLeft') {
                event.preventDefault();
                prefix.focus();
                prefix.setSelectionRange(prefix.value.length, prefix.value.length);
            }
        });
        prefix.addEventListener('keydown', function(event) {
            var atEnd = prefix.selectionStart === prefix.value.length;
            if (event.key === '-' || (event.key === 'ArrowRight' && atEnd)) {
                event.preventDefault();
                input.focus();
                input.setSelectionRange(0, 0);
            }
        });
        function fit() { prefix.style.width = Math.max(prefix.value.length, prefix.placeholder.length, 1) + 'ch'; }
        prefix.addEventListener('input', function() {
            prefix.value = prefix.value.replace(/\D/g, '');
            fit();
        });
        wrap.append(title, box);
        return {
            el: wrap, input: input, prefix: prefix,
            showPrefix: function(value, placeholder) {
                prefix.hidden = dash.hidden = false;
                prefix.value = value;
                prefix.placeholder = placeholder;
                fit();
            }
        };
    }

    function pvTemplatePicker(value, onPick) {
        var files = pvMarkdownFiles();
        var wrap = pvEl('div', 'pv-new-scene-field pv-template');
        var labelId = 'pvTemplateLabel' + Math.random().toString(36).slice(2, 8);
        var label = pvEl('span', '', 'Template');
        label.id = labelId;
        var opener = pvEl('button', 'pv-cd-box pv-template-btn');
        opener.type = 'button';
        opener.setAttribute('aria-haspopup', 'listbox');
        opener.setAttribute('aria-expanded', 'false');
        opener.setAttribute('aria-labelledby', labelId + ' ' + labelId + 'v');
        var shown = pvEl('code', 'pv-template-value');
        shown.id = labelId + 'v';
        var caret = pvEl('span', 'pv-template-caret');
        caret.innerHTML = '<svg width="12" height="12" viewBox="0 0 12 12" aria-hidden="true"><path d="M3 4.5 6 7.5 9 4.5" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round"/></svg>';
        opener.append(shown, caret);
        wrap.append(label, opener);
        var menu = null;
        function show() {
            shown.textContent = value || 'None';
            shown.classList.toggle('is-none', !value);
            opener.title = value ? value : files.indexOf(PV_SCENE_TEMPLATE) === -1
                ? 'No ' + PV_SCENE_TEMPLATE + ' in this book.' : 'No template: the scene starts empty.';
        }
        function closeMenu(focus) {
            if (!menu) return;
            menu.remove();
            menu = null;
            opener.setAttribute('aria-expanded', 'false');
            document.removeEventListener('pointerdown', onOutside, true);
            window.removeEventListener('keydown', onEscape, true);
            if (focus) opener.focus();
        }
        function onOutside(event) { if (menu && !menu.contains(event.target) && event.target !== opener) closeMenu(false); }
        // Ahead of the dialog's own Escape (a document capture listener),
        // so Escape closes only this menu.
        function onEscape(event) {
            if (event.key !== 'Escape' || !menu) return;
            event.preventDefault();
            event.stopPropagation();
            closeMenu(true);
        }
        function pick(path) {
            value = path;
            try { localStorage.setItem(pvTemplateKey(), path); } catch (error) {}
            show();
            closeMenu(true);
            onPick(path);
        }
        function openMenu() {
            menu = pvEl('div', 'pv-template-menu');
            var search = pvEl('input');
            search.type = 'search';
            search.placeholder = 'Search the book\u2019s files';
            search.setAttribute('aria-label', 'Search for a template');
            var list = pvEl('ul');
            list.setAttribute('role', 'listbox');
            menu.append(search, list);
            function fill() {
                var q = search.value.trim().toLowerCase();
                list.innerHTML = '';
                // Files with "template" in the path first, then the rest.
                var hits = files.filter(function(p) { return !q || p.toLowerCase().indexOf(q) !== -1; });
                var named = hits.filter(function(p) { return /template/i.test(p); });
                var choices = [''].concat(named, hits.filter(function(p) { return named.indexOf(p) === -1; })).slice(0, 9);
                choices.forEach(function(path) {
                    var li = pvEl('li');
                    var b = pvEl('button', 'pv-template-option' + (path === value ? ' is-current' : ''));
                    b.type = 'button';
                    b.setAttribute('role', 'option');
                    b.setAttribute('aria-selected', path === value ? 'true' : 'false');
                    b.appendChild(path ? pvEl('code', '', path) : pvEl('span', '', 'None'));
                    b.onclick = function() { pick(path); };
                    li.appendChild(b);
                    list.appendChild(li);
                });
            }
            menu.addEventListener('keydown', function(event) {
                var options = Array.prototype.slice.call(list.querySelectorAll('button'));
                var at = options.indexOf(document.activeElement);
                if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
                    event.preventDefault();
                    var next = event.key === 'ArrowDown' ? at + 1 : at - 1;
                    if (next < 0) { search.focus(); return; }
                    if (options[Math.min(next, options.length - 1)]) options[Math.min(next, options.length - 1)].focus();
                } else if (event.key === 'Enter' && event.target === search) {
                    event.preventDefault();
                    event.stopPropagation();
                    if (options[q() ? 1 : 0]) options[q() ? 1 : 0].click();
                }
                function q() { return search.value.trim() && options.length > 1; }
            });
            search.addEventListener('input', fill);
            fill();
            wrap.appendChild(menu);
            opener.setAttribute('aria-expanded', 'true');
            document.addEventListener('pointerdown', onOutside, true);
            window.addEventListener('keydown', onEscape, true);
            search.focus();
        }
        opener.onclick = function() { if (menu) closeMenu(true); else openMenu(); };
        show();
        return wrap;
    }

    // ── New scene after this (folder books) ─────────────────────────────
    // The order is in the file names, so the numbered scenes after this one
    // move up by one. The name box starts with the new number ("04-"); a
    // different number puts the scene there instead. options.onAdded(result)
    // replaces the default of opening the new scene (the Outline cards come
    // back to the new card).
    // scenePath can be an empty chapter folder ("ch10/"): its first scene.
    function sidebarNewSceneAfter(scenePath, anchor, options) {
        var sceneMeta = (typeof meta === 'object' && meta) ? meta[scenePath] : null;
        var label = (sceneMeta && sceneMeta.title) || scenePath.replace(/\/$/, '').split('/').pop();
        var chapterLabel = pvChapterLabel(scenePath);
        var state = {preview: null, numberChapter: false, busy: false, timer: null, request: 0,
                     skipped: {}, showEarlier: false, template: pvDefaultTemplate(), prefixed: false};
        var dlg = pvChangeDialog({label: 'New scene after ' + label, title: 'New scene after \u201c' + label + '\u201d',
                                  onSubmit: submit});
        var name = pvNameField('Name');
        var input = name.input;
        input.maxLength = 130;
        input.placeholder = 'Untitled';
        dlg.fields.appendChild(name.el);
        dlg.fields.appendChild(pvTemplatePicker(state.template, function(path) {
            state.template = path;
            refresh(0);
        }));
        var addBtn = dlg.button('Add scene', true, submit);
        dlg.setActions([addBtn]);

        // The number box gives the position; empty, the scene takes the
        // next number.
        function parsed() {
            var digits = name.prefix.hidden ? '' : name.prefix.value;
            var number = digits ? parseInt(digits, 10) : null;
            // The number the box starts with is the default: the same as none.
            if (number === state.defaultNumber) number = null;
            return {number: number, title: pvTitleFromTyped(input.value)};
        }

        function checkedMentions(data) {
            return (data.mentions || []).filter(function(m) { return !state.skipped[m.path]; });
        }
        // What a preview was asked for: a submit with anything else waits
        // for a new one.
        function wanted() {
            var want = parsed();
            return JSON.stringify([want.title, want.number, state.numberChapter, state.template]);
        }
        // Undo goes back to where the dialog was opened (a scene, the Overview).
        var hashAtOpen = window.location.hash;

        function render() {
            var data = state.preview;
            dlg.gitOption(!!(data && data.git_tracked));
            addBtn.textContent = state.numberChapter ? 'Number and add scene' : 'Add scene';
            addBtn.disabled = state.busy || !data || !!data.needs_numbering || !!data.error;
            if (!data) { dlg.layout(pvEl('div', 'pv-new-scene-note', 'Checking\u2026')); return; }
            if (data.error) { dlg.layout(pvEl('div', 'pv-new-scene-note is-error', data.error)); return; }
            if (data.needs_numbering) {
                dlg.subtitle.textContent = data.message;
                var numberBtn = dlg.button('Number this chapter', false, function() {
                    state.numberChapter = true;
                    refresh(0);
                    input.focus();
                });
                numberBtn.title = 'Shows how the chapter\u2019s scenes would be renamed 01, 02\u2026 in their current order.';
                dlg.layout(numberBtn);
                return;
            }
            var heading = data.after_name
                ? 'New scene after \u201c' + (data.after_title || data.after_name) + '\u201d'
                : 'New scene at the start of ' + (chapterLabel || data.chapter);
            dlg.titleEl.textContent = heading;
            var renames = data.renames || [];
            dlg.subtitle.textContent = (chapterLabel ? chapterLabel + '. ' : '') + (state.numberChapter
                ? 'The chapter\u2019s scenes get numbers in their current order.'
                : renames.length ? 'The scenes after it move down one number.' : 'No other file is renamed.');
            var left = pvChapterList(data.rows || [], {
                label: chapterLabel || data.chapter, count: renames.length ? renames.length + ' renamed' : '',
                newTitle: parsed().title, state: state, onChange: render
            });
            var right = renames.length ? pvFileChecklist({
                files: data.mentions || [], state: state,
                isChecked: function(path) { return !state.skipped[path]; },
                setChecked: function(path, on) { if (on) delete state.skipped[path]; else state.skipped[path] = true; },
                label: 'Update old names in your files',
                title: 'Wikilinks, plans\u2019 scene lists and other places in the book\u2019s files that name the renamed scenes.',
                empty: 'None of your other files name these scenes.'
            }) : null;
            dlg.layout(left, right);
        }

        // What the dialog shows apart from the new scene's own name: when a
        // new preview leaves this the same, only the new row is patched.
        function shape(data) {
            if (!data) return '';
            return JSON.stringify([data.error, data.needs_numbering, data.after_name, data.renames,
                (data.rows || []).map(function(r) { return r.kind === 'new' ? ['new', split(r.name).number] : r; }),
                (data.mentions || []).map(function(m) { return [m.path, m.count]; })]);
        }
        var split = pvSplitName;
        // Typing changes only the new row's title, in place.
        function patchNewRow(name) {
            var row = dlg.body.querySelector('.pv-chapter-row.is-new');
            if (!row) return;
            var title = parsed().title;
            var titleEl = row.querySelector('.pv-chapter-title');
            titleEl.textContent = title || 'Untitled';
            titleEl.classList.toggle('is-untitled', !title);
            if (name) {
                row.dataset.name = name;
                var slug = row.querySelector('.pv-chapter-slug');
                if (slug) slug.textContent = split(name).slug;
            }
        }

        function refresh(delay) {
            clearTimeout(state.timer);
            state.timer = setTimeout(function() {
                var request = ++state.request;
                var want = parsed();
                var key = wanted();
                sidebarApi('/api/scenes/insert/preview', {
                    after: scenePath, title: want.title, number_chapter: state.numberChapter,
                    number: want.number, template: state.template
                }).then(function(data) {
                    if (request !== state.request) return;
                    // The first answer gives the number the box starts with.
                    if (!state.prefixed && data.width) {
                        state.prefixed = true;
                        state.defaultNumber = data.new_number;
                        var n = String(data.new_number).padStart(data.width, '0');
                        name.showPrefix(n, n);
                    }
                    var same = shape(data) === shape(state.preview);
                    state.preview = data;
                    state.previewKey = key;
                    if (!same) {
                        render();
                    } else {
                        var row = (data.rows || []).filter(function(r) { return r.kind === 'new'; })[0];
                        patchNewRow(row && row.name);
                        addBtn.disabled = state.busy || !!data.error || !!data.needs_numbering;
                    }
                    // Only for what Enter was pressed on, and only if it worked.
                    if (state.submitWhenReady) {
                        var armed = state.submitWhenReady === key;
                        state.submitWhenReady = false;
                        if (armed && key === wanted() && !data.error && !data.needs_numbering) submit();
                    }
                }).catch(function(error) {
                    if (request !== state.request) return;
                    state.submitWhenReady = false;
                    state.preview = {error: error.message};
                    render();
                });
            }, delay);
        }

        function submit() {
            var data = state.preview;
            var want = parsed();
            if (!want.title) { input.focus(); return; }
            // Pressed before the preview for what was typed came back: add
            // the scene when it does.
            if (!state.busy && (!data || state.previewKey !== wanted())) {
                state.submitWhenReady = wanted();
                refresh(0);
                return;
            }
            if (state.busy || data.needs_numbering || data.error) return;
            if (pvOpenEditsBlock()) {
                state.preview = {error: 'Save or cancel your open edits first.'};
                render();
                return;
            }
            state.busy = true;
            render();
            sidebarApi('/api/scenes/insert', {
                after: scenePath, title: want.title, number_chapter: state.numberChapter, number: want.number,
                template: state.template, expected_hashes: data.expected_hashes,
                mentions: checkedMentions(data).map(function(m) { return m.path; }), git: dlg.useGit()
            }).then(function(result) {
                var did = [];
                if (result.renamed) did.push('Renamed ' + pvPlural(result.renamed, 'file'));
                if (result.updated) did.push((did.length ? 'updated ' : 'Updated ') + result.updated + ' other' + (result.updated === 1 ? '' : 's'));
                sidebarStoreFlash('Added \u201c' + want.title + '\u201d.' + (did.length ? ' ' + did.join(' and ') + '.' : '') + pvGitNote(result));
                pvRememberUndo(result.undo_id, hashAtOpen || '#/scene/' + encodeURIComponent(scenePath),
                               'Undone. The scenes have their old names again.');
                sidebarRememberExpanded({operation: 'create'});
                window._sidebarReloading = true;
                if (options && options.onAdded) {
                    options.onAdded(result);
                    return;
                }
                try { sessionStorage.setItem('proseview-auto-edit-scene', result.scene_path); } catch (error) {}
                history.replaceState(history.state, '', '#/scene/' + encodeURIComponent(result.scene_path));
                location.reload();
            }).catch(function(error) {
                state.busy = false;
                state.preview = {error: error.message};
                render();
                // A change since the preview: show the current one again.
                setTimeout(function() { refresh(0); }, 1500);
            });
        }

        input.addEventListener('input', function() { patchNewRow(); refresh(250); });
        name.prefix.addEventListener('input', function() { refresh(250); });
        render();
        dlg.open(anchor, input);
        refresh(0);
    }

    // ── New chapter after this: the New scene dialog, one level up ─────
    // folderPath is the chapter folder, repository-relative.
    function sidebarNewChapterAfter(folderPath, anchor) {
        var folderName = folderPath.split('/').pop();
        var state = {preview: null, busy: false, timer: null, request: 0, skipped: {}, showEarlier: false,
                     prefixed: false};
        var dlg = pvChangeDialog({label: 'New chapter after ' + folderName,
                                  title: 'New chapter after \u201c' + folderName + '\u201d', onSubmit: submit});
        var name = pvNameField('Name');
        var input = name.input;
        input.maxLength = 100;
        input.placeholder = 'Optional';
        name.prefix.readOnly = true;
        name.prefix.tabIndex = -1;
        dlg.fields.appendChild(name.el);
        var addBtn = dlg.button('Add chapter', true, submit);
        dlg.setActions([addBtn]);
        var hashAtOpen = window.location.hash;

        function wanted() {
            return input.value.trim();
        }
        function render() {
            var data = state.preview;
            dlg.gitOption(!!(data && data.git_tracked));
            addBtn.disabled = state.busy || !data || !!data.error;
            if (!data) { dlg.layout(pvEl('div', 'pv-new-scene-note', 'Checking\u2026')); return; }
            if (data.error) { dlg.layout(pvEl('div', 'pv-new-scene-note is-error', data.error)); return; }
            var moved = (data.rows || []).filter(function(r) { return r.kind === 'after'; }).length;
            dlg.subtitle.textContent = moved ? 'The chapters after it move down one number.' : 'No other folder is renamed.';
            var left = pvChapterList(data.rows || [], {
                label: data.folder || 'Chapters', count: moved ? moved + ' renamed' : '', noun: 'chapter',
                newTitle: pvTitleFromTyped(input.value), state: state, onChange: render
            });
            var right = moved ? pvFileChecklist({
                files: data.mentions || [], state: state,
                isChecked: function(path) { return !state.skipped[path]; },
                setChecked: function(path, on) { if (on) delete state.skipped[path]; else state.skipped[path] = true; },
                label: 'Update old names in your files',
                title: 'Links, plans\u2019 scene lists and other places in the book\u2019s files that name the renamed chapters.',
                empty: 'None of your other files name these chapters.'
            }) : null;
            dlg.layout(left, right);
        }
        // Typing changes only the new row, in place.
        function patchNewRow(data) {
            var row = dlg.body.querySelector('.pv-chapter-row.is-new');
            if (!row) return;
            var title = pvTitleFromTyped(input.value);
            var titleEl = row.querySelector('.pv-chapter-title');
            titleEl.textContent = title || 'Untitled';
            titleEl.classList.toggle('is-untitled', !title);
            var newRow = data && (data.rows || []).filter(function(r) { return r.kind === 'new'; })[0];
            if (newRow) {
                row.dataset.name = newRow.name;
                row.querySelector('.pv-chapter-slug').textContent = newRow.note;
            }
        }
        function shape(data) {
            if (!data) return '';
            return JSON.stringify([data.error, (data.rows || []).filter(function(r) { return r.kind !== 'new'; }),
                (data.mentions || []).map(function(m) { return [m.path, m.count]; })]);
        }
        function refresh(delay) {
            clearTimeout(state.timer);
            state.timer = setTimeout(function() {
                var request = ++state.request;
                var key = wanted();
                sidebarApi('/api/chapters/insert/preview', {
                    after: folderPath, name: input.value
                }).then(function(data) {
                    if (request !== state.request) return;
                    if (!state.prefixed && data.new_folder) {
                        state.prefixed = true;
                        var digits = /^(\D*\d+)/.exec(data.new_folder);
                        name.showPrefix(digits ? digits[1] : data.new_folder, '');
                    }
                    var same = shape(data) === shape(state.preview);
                    state.preview = data;
                    state.previewKey = key;
                    if (same) {
                        patchNewRow(data);
                        addBtn.disabled = state.busy || !!data.error;
                    } else {
                        render();
                    }
                    if (state.submitWhenReady) {
                        var armed = state.submitWhenReady === key;
                        state.submitWhenReady = false;
                        if (armed && key === wanted() && !data.error) submit();
                    }
                }).catch(function(error) {
                    if (request !== state.request) return;
                    state.submitWhenReady = false;
                    state.preview = {error: error.message};
                    render();
                });
            }, delay);
        }
        function submit() {
            var data = state.preview;
            if (!state.busy && (!data || state.previewKey !== wanted())) {
                state.submitWhenReady = wanted();
                refresh(0);
                return;
            }
            if (state.busy || data.error) return;
            if (pvOpenEditsBlock()) {
                state.preview = {error: 'Save or cancel your open edits first.'};
                render();
                return;
            }
            state.busy = true;
            render();
            sidebarApi('/api/chapters/insert', {
                after: folderPath, name: input.value,
                expected_hashes: data.expected_hashes, git: dlg.useGit(),
                mentions: (data.mentions || []).filter(function(m) { return !state.skipped[m.path]; })
                    .map(function(m) { return m.path; })
            }).then(function(result) {
                var did = [];
                if (result.renamed) did.push('Renamed ' + pvPlural(result.renamed, 'chapter'));
                if (result.updated) did.push((did.length ? 'updated ' : 'Updated ') + result.updated + ' other' + (result.updated === 1 ? '' : 's'));
                sidebarStoreFlash('Added ' + result.folder.split('/').pop() + '.' + (did.length ? ' ' + did.join(' and ') + '.' : '') + pvGitNote(result));
                pvRememberUndo(result.undo_id, hashAtOpen || '#/tab/overview', 'Undone. The chapters have their old names again.');
                sidebarRememberExpanded({operation: 'create'});
                window._sidebarReloading = true;
                location.reload();
            }).catch(function(error) {
                state.busy = false;
                state.preview = {error: error.message};
                render();
                setTimeout(function() { if (dlg.pop.isConnected) refresh(0); }, 1500);
            });
        }
        input.addEventListener('input', function() { patchNewRow(); refresh(250); });
        render();
        dlg.open(anchor, input);
        refresh(0);
    }

    // ── Rename a file, with the files that name it ──────────────────────
    // preview is /api/files/rename/preview's answer for the name typed in
    // the tree; the dialog can change the name again.
    function sidebarRenameDialog(node, preview, anchor) {
        var scenePath = typeof obsidianSceneKeyForPath === 'function' ? obsidianSceneKeyForPath(node.path) : null;
        var chapterLabel = pvChapterLabel(scenePath);
        var state = {preview: preview, busy: false, timer: null, request: 0, skipped: {}, showEarlier: false};
        var dlg = pvChangeDialog({label: 'Rename ' + node.name, title: 'Rename \u201c' + node.name + '\u201d', onSubmit: submit});
        var field = pvNameField('Name');
        var input = field.input;
        input.value = preview.new_path.split('/').pop();
        dlg.fields.appendChild(field.el);
        var renameBtn = dlg.button('Rename', true, submit);
        dlg.setActions([renameBtn]);
        dlg.subtitle.textContent = (chapterLabel ? chapterLabel + '. ' : '') + (preview.folder ? 'In ' + preview.folder + '.' : '');
        var charsOpt = pvEl('label', 'pv-cd-git');
        charsOpt.hidden = true;
        var charsCheck = pvEl('input');
        charsCheck.type = 'checkbox';
        charsCheck.checked = true;
        var charsLabel = pvEl('span', '', 'Update characters_path');
        charsOpt.append(charsCheck, charsLabel);
        dlg.options.appendChild(charsOpt);

        function render() {
            var data = state.preview;
            dlg.gitOption(!!(data && data.git_tracked));
            var charsUpdate = data && data.characters_path_update;
            charsOpt.hidden = !charsUpdate;
            if (charsUpdate) {
                charsLabel.textContent = 'Update characters_path (' + charsUpdate.new + ')';
                charsOpt.title = 'Updates characters_path in .proseview.yaml: ' + charsUpdate.old + ' \u2192 ' + charsUpdate.new + '.';
            }
            renameBtn.disabled = state.busy || !data || !!data.error || data.new_path === data.old_path;
            if (!data) { dlg.layout(pvEl('div', 'pv-new-scene-note', 'Checking\u2026')); return; }
            if (data.error) { dlg.layout(pvEl('div', 'pv-new-scene-note is-error', data.error)); return; }
            var leftWrap = pvEl('div', 'pv-new-scene-main');
            if (data.warning) {
                var warnNote = pvEl('p', 'pv-new-scene-note is-warning', data.warning);
                warnNote.setAttribute('role', 'alert');
                leftWrap.appendChild(warnNote);
            }
            leftWrap.appendChild(pvChapterList(data.rows || [], {
                label: chapterLabel || data.folder || 'Book',
                count: data.new_path === data.old_path ? '' : data.is_folder ? pvPlural(data.files, 'file') + ' move' : '1 renamed',
                state: state, onChange: render
            }));
            var left = leftWrap;
            var right = pvFileChecklist({
                files: data.mentions || [], state: state,
                isChecked: function(path) { return !state.skipped[path]; },
                setChecked: function(path, on) { if (on) delete state.skipped[path]; else state.skipped[path] = true; },
                label: 'Update old names in your files',
                title: 'Wikilinks, plans\u2019 scene lists and other places in the book\u2019s files that name this file.'
            });
            dlg.layout(left, right);
        }
        function refresh(delay) {
            clearTimeout(state.timer);
            state.timer = setTimeout(function() {
                var request = ++state.request;
                sidebarApi('/api/files/rename/preview', {path: node.path, name: input.value.trim()}).then(function(data) {
                    if (request !== state.request) return;
                    state.preview = data;
                    render();
                }).catch(function(error) {
                    if (request !== state.request) return;
                    state.preview = {error: error.message};
                    render();
                });
            }, delay);
        }
        function submit() {
            var data = state.preview;
            if (state.busy || !data || data.error || data.new_path === data.old_path) return;
            if (pvOpenEditsBlock()) {
                state.preview = {error: 'Save or cancel your open edits first.'};
                render();
                return;
            }
            state.busy = true;
            render();
            sidebarSubmitRename(node, input.value.trim(), data, (data.mentions || []).filter(function(m) {
                return !state.skipped[m.path];
            }).map(function(m) { return m.path; }), dlg.useGit(), !charsOpt.hidden && charsCheck.checked).catch(function(error) {
                state.busy = false;
                state.preview = {error: error.message};
                render();
                setTimeout(function() { refresh(0); }, 1500);
            });
        }
        input.addEventListener('input', function() { refresh(250); });
        render();
        dlg.open(anchor, input);
        var dot = input.value.toLowerCase().endsWith('.md') ? input.value.length - 3 : input.value.length;
        input.setSelectionRange(0, dot);
    }

    // Rename through the dialog's endpoint: one file or folder, the ticked
    // files' mentions, Proseview's data, and Undo in the toast. With no
    // dialog (nothing names it), git follows the remembered choice.
    function sidebarSubmitRename(node, name, preview, mentions, git, updateCharactersPath) {
        var activeBefore = sidebarCurrentPath();
        var routeBefore = typeof parseHashRoute === 'function' ? parseHashRoute() : null;
        var hashBefore = window.location.hash;
        if (git === undefined) git = !!preview.git_tracked && pvGitPreference();
        var payload = {
            path: node.path, name: name, expected_hashes: preview.expected_hashes, mentions: mentions, git: git
        };
        if (updateCharactersPath) payload.update_characters_path = true;
        return sidebarApi('/api/files/rename', payload).then(function(data) {
            var flash = 'Renamed to ' + data.path + '.';
            if (data.updated) flash += ' Updated ' + pvPlural(data.updated, 'other file') + '.';
            flash += pvGitNote(data);
            data.flash = flash;
            if (data.undo_id) pvRememberUndo(data.undo_id, hashBefore, 'Undone. ' + node.name + ' has its old name again.');
            sidebarFinishMutation(data, activeBefore, routeBefore);
            if (typeof obsidianRefreshVaultIndex === 'function') obsidianRefreshVaultIndex();
        });
    }

    // ── Delete a file, with the files that name it ──────────────────────
    function sidebarDeleteDialog(node, preview, anchor) {
        var scenePath = typeof obsidianSceneKeyForPath === 'function' ? obsidianSceneKeyForPath(node.path) : null;
        var chapterLabel = pvChapterLabel(scenePath);
        var state = {preview: preview, busy: false, request: 0, remove: {}, skipped: {}, showEarlier: false,
                     closeGap: false};
        var dlg = pvChangeDialog({label: 'Delete ' + node.name, title: 'Delete \u201c' + node.name + '\u201d', onSubmit: submit});
        var trashBtn = dlg.button('Move to trash', true, submit);
        dlg.setActions([trashBtn]);
        dlg.subtitle.textContent = 'It moves to Proseview Trash (.proseview/trash). Nothing is permanently erased.';
        // A setting at the top, with Rename in Git too.
        var gap = pvEl('label', 'pv-cd-git');
        gap.hidden = true;
        var gapCheck = pvEl('input');
        gapCheck.type = 'checkbox';
        gapCheck.onchange = function() {
            state.closeGap = gapCheck.checked;
            refresh();
        };
        gap.append(gapCheck, pvEl('span', '', 'Renumber the scenes after it'));
        dlg.options.prepend(gap);

        function render() {
            var data = state.preview;
            dlg.gitOption(!!(data && data.git_tracked));
            trashBtn.disabled = state.busy || !data || !!data.error;
            if (!data) { dlg.layout(pvEl('div', 'pv-new-scene-note', 'Checking\u2026')); return; }
            if (data.error) { dlg.layout(pvEl('div', 'pv-new-scene-note is-error', data.error)); return; }
            var left = pvEl('div', 'pv-new-scene-main');
            var renamed = (data.rows || []).filter(function(r) { return r.kind === 'rename'; }).length;
            left.appendChild(pvChapterList(data.rows || [], {
                label: chapterLabel || data.folder || 'Book',
                count: '1 to trash' + (renamed ? ' \u00b7 ' + renamed + ' renamed' : ''),
                state: state, onChange: render
            }));
            if (data.can_close_gap) gap.hidden = false;
            var right = pvEl('div', 'pv-new-scene-main');
            var refs = (data.refs || []).map(function(r) {
                return {path: r.path, count: r.removable + r.plain, lines: r.lines, title: r.title,
                        fixed: r.removable ? '' : 'mention only'};
            });
            right.appendChild(pvFileChecklist({
                files: refs, state: state,
                isChecked: function(path) { return !!state.remove[path]; },
                setChecked: function(path, on) { if (on) state.remove[path] = true; else delete state.remove[path]; },
                label: 'Files that mention it',
                title: 'In ticked files, links to it become plain text and plans drop it from their scene lists. Other mentions are only listed.'
            }));
            if (state.closeGap && renamed) {
                right.appendChild(pvFileChecklist({
                    files: data.mentions || [], state: state,
                    isChecked: function(path) { return !state.skipped[path]; },
                    setChecked: function(path, on) { if (on) delete state.skipped[path]; else state.skipped[path] = true; },
                    label: 'Update old names in your files',
                    title: 'Wikilinks, plans\u2019 scene lists and other places in the book\u2019s files that name the renamed scenes.',
                    empty: 'None of your other files name these scenes.'
                }));
            }
            if (state.closeGap && (data.deleted_refs || []).length) right.appendChild(deletedRefs(data.deleted_refs));
            dlg.layout(left, right);
        }
        // Short references such as ch08/04 to this scene: after renumbering
        // they would name the next scene, so they are listed to fix by hand.
        function deletedRefs(refs) {
            return pvRefList(dlg, 'Points to the scene you\u2019re deleting', refs,
                'These name it by number, which the next scene takes. Proseview leaves them for you to fix.');
        }
        function refresh() {
            var request = ++state.request;
            state.preview = null;
            render();
            sidebarApi('/api/files/delete/preview', {path: node.path, close_gap: state.closeGap}).then(function(data) {
                if (request !== state.request) return;
                state.preview = data;
                render();
            }).catch(function(error) {
                if (request !== state.request) return;
                state.preview = {error: error.message};
                render();
            });
        }
        function submit() {
            var data = state.preview;
            if (state.busy || !data || data.error) return;
            if (pvOpenEditsBlock()) {
                state.preview = {error: 'Save or cancel your open edits first.'};
                render();
                return;
            }
            state.busy = true;
            render();
            var activeBefore = sidebarCurrentPath();
            var routeBefore = typeof parseHashRoute === 'function' ? parseHashRoute() : null;
            var hashBefore = window.location.hash;
            sidebarApi('/api/files/delete', {
                path: node.path, dialog: true, close_gap: state.closeGap, expected_hashes: data.expected_hashes,
                remove_refs: Object.keys(state.remove),
                mentions: (state.closeGap ? (data.mentions || []) : []).filter(function(m) {
                    return !state.skipped[m.path];
                }).map(function(m) { return m.path; }),
                git: dlg.useGit()
            }).then(function(result) {
                var flash = 'Moved ' + result.path + ' to Proseview Trash.';
                var did = [];
                if (result.renamed) did.push('Renamed ' + pvPlural(result.renamed, 'file'));
                if (result.updated) did.push((did.length ? 'updated ' : 'Updated ') + result.updated + ' other' + (result.updated === 1 ? '' : 's'));
                if (did.length) flash += ' ' + did.join(' and ') + '.';
                result.flash = flash + pvGitNote(result);
                pvRememberUndo(result.undo_id, hashBefore, 'Undone. ' + node.name + ' is back.');
                sidebarFinishMutation(result, activeBefore, routeBefore);
            }).catch(function(error) {
                state.busy = false;
                state.preview = {error: error.message};
                render();
                setTimeout(refresh, 1500);
            });
        }
        render();
        dlg.open(anchor, trashBtn);
    }

    // Lines for the writer to fix by hand, each opening its file at the line.
    function pvRefList(dlg, heading, refs, hint) {
        var wrap = pvEl('div', 'pv-cd-section pv-cd-deleted-refs');
        wrap.appendChild(pvColumnHead(heading, pvPlural(refs.length, 'place')).el);
        wrap.appendChild(pvEl('div', 'pv-cd-hint', hint));
        var list = pvEl('ul', 'pv-cd-rows');
        refs.forEach(function(ref) {
            var item = pvEl('li');
            var row = pvEl('button', 'pv-cd-row pv-file-row pv-cd-ref-row');
            row.type = 'button';
            row.title = 'Open ' + ref.path + ' at line ' + ref.line;
            var name = ref.path.split('/').pop().replace(/\.md$/i, '');
            var text = pvEl('span', 'pv-cd-text');
            text.append(pvEl('span', 'pv-file-title', ref.title ? name + ' \u00b7 ' + ref.title : name),
                        pvEl('span', 'pv-file-path', ref.text));
            var end = pvEl('span', 'pv-cd-end');
            end.appendChild(pvEl('span', 'pv-file-count', 'line ' + ref.line));
            row.append(text, end);
            row.onclick = function() {
                dlg.close();
                if (typeof obsidianOpenTarget === 'function') obsidianOpenTarget(ref.path, '', ref.line);
            };
            item.appendChild(row);
            list.appendChild(item);
        });
        wrap.appendChild(list);
        return wrap;
    }

    // ── Move scenes to another chapter ──────────────────────────────────
    // The Template picker's look, for a short list of choices
    // ({value, label, sub}); onPick(value).
    function pvChoicePicker(labelText, choices, value, onPick) {
        var wrap = pvEl('div', 'pv-new-scene-field pv-template pv-choice');
        var labelId = 'pvChoice' + Math.random().toString(36).slice(2, 8);
        var label = pvEl('span', '', labelText);
        label.id = labelId;
        var opener = pvEl('button', 'pv-cd-box pv-template-btn');
        opener.type = 'button';
        opener.setAttribute('aria-haspopup', 'listbox');
        opener.setAttribute('aria-expanded', 'false');
        opener.setAttribute('aria-labelledby', labelId + ' ' + labelId + 'v');
        var shown = pvEl('code', 'pv-template-value');
        shown.id = labelId + 'v';
        var caret = pvEl('span', 'pv-template-caret');
        caret.innerHTML = '<svg width="12" height="12" viewBox="0 0 12 12" aria-hidden="true"><path d="M3 4.5 6 7.5 9 4.5" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round"/></svg>';
        opener.append(shown, caret);
        wrap.append(label, opener);
        var menu = null;
        function show() {
            var current = choices.filter(function(c) { return c.value === value; })[0];
            shown.textContent = current ? current.label : '';
            opener.title = current && current.sub ? current.sub : '';
        }
        function closeMenu(focus) {
            if (!menu) return;
            menu.remove();
            menu = null;
            opener.setAttribute('aria-expanded', 'false');
            document.removeEventListener('pointerdown', onOutside, true);
            window.removeEventListener('keydown', onKey, true);
            if (focus) opener.focus();
        }
        function onOutside(event) { if (menu && !menu.contains(event.target) && !opener.contains(event.target)) closeMenu(false); }
        function onKey(event) {
            if (!menu) return;
            var options = Array.prototype.slice.call(menu.querySelectorAll('button'));
            var at = options.indexOf(document.activeElement);
            if (event.key === 'Escape') {
                event.preventDefault();
                event.stopPropagation();
                closeMenu(true);
            } else if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
                event.preventDefault();
                var next = Math.max(0, Math.min(options.length - 1, at + (event.key === 'ArrowDown' ? 1 : -1)));
                if (options[next]) options[next].focus();
            }
        }
        function openMenu() {
            menu = pvEl('div', 'pv-template-menu');
            var list = pvEl('ul');
            list.setAttribute('role', 'listbox');
            choices.forEach(function(c) {
                var li = pvEl('li');
                var b = pvEl('button', 'pv-template-option' + (c.value === value ? ' is-current' : ''));
                b.type = 'button';
                b.setAttribute('role', 'option');
                b.setAttribute('aria-selected', c.value === value ? 'true' : 'false');
                b.appendChild(pvEl('code', '', c.label));
                if (c.sub) b.appendChild(pvEl('span', 'pv-choice-sub', c.sub));
                b.onclick = function() {
                    value = c.value;
                    show();
                    closeMenu(true);
                    onPick(c.value);
                };
                li.appendChild(b);
                list.appendChild(li);
            });
            menu.appendChild(list);
            wrap.appendChild(menu);
            opener.setAttribute('aria-expanded', 'true');
            document.addEventListener('pointerdown', onOutside, true);
            window.addEventListener('keydown', onKey, true);
            var current = menu.querySelector('.is-current') || menu.querySelector('button');
            if (current) current.focus();
        }
        opener.onclick = function() { if (menu) closeMenu(true); else openMenu(); };
        show();
        return {el: wrap, set: function(next, list) { value = next; if (list) choices = list; show(); }};
    }

    // scenePath as the page knows it (ch08/04-the-laptop.md).
    function sidebarMoveScene(scenePath, anchor) {
        var sceneMeta = (typeof meta === 'object' && meta) ? meta[scenePath] : null;
        var label = (sceneMeta && sceneMeta.title) || scenePath.split('/').pop();
        var state = {preview: null, busy: false, timer: null, request: 0, skipped: {}, showEarlier: false,
                     target: '', closeGap: true, prefixed: false, to: {showEarlier: false}, paths: [scenePath]};
        var dlg = pvChangeDialog({label: 'Move ' + label, title: 'Move \u201c' + label + '\u201d to another chapter',
                                  onSubmit: submit});
        var picker = pvChoicePicker('Chapter', [], '', function(value) {
            state.target = value;
            state.prefixed = false;
            name.prefix.value = '';
            refresh(0);
        });
        var name = pvNameField('New name');
        name.input.readOnly = true;
        name.input.tabIndex = -1;
        dlg.fields.append(picker.el, name.el);
        var gap = pvEl('label', 'pv-cd-git');
        var gapCheck = pvEl('input');
        gapCheck.type = 'checkbox';
        gapCheck.checked = true;
        gapCheck.onchange = function() { state.closeGap = gapCheck.checked; refresh(0); };
        gap.append(gapCheck, pvEl('span', '', 'Renumber the scenes after it'));
        gap.title = 'The scenes after the moved ones in the old chapter take the free numbers, so no gap is left.';
        dlg.options.prepend(gap);
        var moveBtn = dlg.button('Move scene', true, submit);
        dlg.setActions([moveBtn]);
        var hashAtOpen = window.location.hash;

        function number() {
            var digits = name.prefix.hidden ? '' : name.prefix.value;
            return digits ? parseInt(digits, 10) : null;
        }
        function wanted() { return JSON.stringify([state.target, number(), state.closeGap, state.paths]); }
        // The chapter's scenes, the ones to move ticked.
        function sceneChecklist(scenes) {
            var wrap = pvEl('div', 'pv-cd-section pv-cd-move-scenes');
            var head = pvColumnHead('Scenes to move', pvPlural(state.paths.length, 'scene'));
            wrap.appendChild(head.el);
            var list = pvEl('ul', 'pv-cd-rows');
            scenes.forEach(function(scene) {
                var li = pvEl('li');
                var row = pvEl('label', 'pv-cd-row pv-file-row' + (scene.checked ? '' : ' is-off'));
                var check = pvEl('input');
                check.type = 'checkbox';
                check.checked = scene.checked;
                check.dataset.scene = scene.path;
                check.onchange = function() {
                    state.focusScene = scene.path;
                    var next = state.paths.filter(function(p) { return p !== scene.path; });
                    if (check.checked) next.push(scene.path);
                    if (!next.length) { check.checked = true; return; }
                    state.paths = scenes.map(function(s) { return s.path; })
                        .filter(function(p) { return next.indexOf(p) !== -1; });
                    refresh(0);
                };
                var split = pvSplitName(scene.name);
                var text = pvEl('span', 'pv-cd-text');
                text.append(pvEl('span', 'pv-file-title', scene.title || split.slug),
                            pvEl('code', 'pv-file-path', scene.name));
                row.append(check, text);
                li.appendChild(row);
                list.appendChild(li);
            });
            wrap.appendChild(list);
            return wrap;
        }
        function render() {
            var data = state.preview;
            dlg.gitOption(!!(data && data.git_tracked));
            moveBtn.disabled = state.busy || !data || !!data.error;
            if (!data) { dlg.layout(pvEl('div', 'pv-new-scene-note', 'Checking\u2026')); return; }
            if (data.error) { dlg.layout(pvEl('div', 'pv-new-scene-note is-error', data.error)); return; }
            var many = state.paths.length > 1;
            dlg.titleEl.textContent = many ? 'Move ' + state.paths.length + ' scenes to another chapter'
                : 'Move \u201c' + label + '\u201d to another chapter';
            dlg.subtitle.textContent = 'From ' + data.from.split('/').pop() + ' to ' + data.to.split('/').pop()
                + (data.chapter ? '. ' + (many ? 'Their' : 'Its') + ' chapter: becomes ' + data.chapter[1] + '.' : '.');
            moveBtn.textContent = many ? 'Move ' + state.paths.length + ' scenes' : 'Move scene';
            var left = pvEl('div', 'pv-new-scene-main');
            left.appendChild(sceneChecklist(data.scenes || []));
            var leaving = (data.rows_from || []).filter(function(r) { return r.kind === 'after'; }).length;
            var arriving = (data.rows_to || []).filter(function(r) { return r.kind === 'after'; }).length;
            left.appendChild(pvChapterList(data.rows_from || [], {
                label: 'From ' + data.from.split('/').pop(), count: leaving ? leaving + ' renamed' : '',
                state: state, onChange: render
            }));
            left.appendChild(pvChapterList(data.rows_to || [], {
                label: 'To ' + data.to.split('/').pop(), count: arriving ? arriving + ' renamed' : '',
                state: state.to, onChange: render
            }));
            var right = pvEl('div', 'pv-new-scene-main');
            right.appendChild(pvFileChecklist({
                files: data.mentions || [], state: state,
                isChecked: function(path) { return !state.skipped[path]; },
                setChecked: function(path, on) { if (on) delete state.skipped[path]; else state.skipped[path] = true; },
                label: 'Update old names in your files',
                title: 'Links, plans\u2019 scene lists, paths and short forms such as ch08/04 that name the moved scenes.',
                empty: 'None of your other files name these scenes.'
            }));
            dlg.layout(left, right);
            // The list is drawn again: keep the focus on the box just ticked.
            var ticked = state.focusScene && Array.prototype.filter.call(
                dlg.body.querySelectorAll('.pv-cd-move-scenes input'), function(box) {
                    return box.dataset.scene === state.focusScene;
                })[0];
            if (ticked) {
                ticked.focus();
                state.focusScene = '';
            }
        }
        function refresh(delay) {
            clearTimeout(state.timer);
            state.timer = setTimeout(function() {
                var request = ++state.request;
                var key = wanted();
                sidebarApi('/api/scenes/move/preview', {
                    paths: state.paths, target: state.target, number: number(), close_gap: state.closeGap
                }).then(function(data) {
                    if (request !== state.request) return;
                    if (!state.target) state.target = data.to;
                    picker.set(data.to, (data.targets || []).map(function(t) {
                        return {value: t.path, label: t.name, sub: t.title};
                    }));
                    var names = data.new_names || [];
                    var split = pvSplitName(names[0] || '');
                    if (!state.prefixed && data.width) {
                        state.prefixed = true;
                        var n = String(data.number).padStart(data.width, '0');
                        name.showPrefix(n, n);
                        name.prefix.focus();
                        name.prefix.select();
                    }
                    name.input.value = (split.number ? split.slug : names[0] || '')
                        + (names.length > 1 ? ' + ' + (names.length - 1) + ' more' : '');
                    state.preview = data;
                    state.previewKey = wanted();
                    render();
                    if (state.submitWhenReady) {
                        var armed = state.submitWhenReady === key;
                        state.submitWhenReady = false;
                        if (armed && !data.error) submit();
                    }
                }).catch(function(error) {
                    if (request !== state.request) return;
                    state.submitWhenReady = false;
                    state.preview = {error: error.message};
                    render();
                });
            }, delay);
        }
        function submit() {
            var data = state.preview;
            if (!state.busy && (!data || state.previewKey !== wanted())) {
                state.submitWhenReady = wanted();
                refresh(0);
                return;
            }
            if (state.busy || data.error) return;
            if (pvOpenEditsBlock()) {
                state.preview = {error: 'Save or cancel your open edits first.'};
                render();
                return;
            }
            state.busy = true;
            render();
            sidebarApi('/api/scenes/move', {
                paths: state.paths, target: state.target, number: number(), close_gap: state.closeGap,
                expected_hashes: data.expected_hashes, git: dlg.useGit(),
                mentions: (data.mentions || []).filter(function(m) { return !state.skipped[m.path]; })
                    .map(function(m) { return m.path; })
            }).then(function(result) {
                var did = [];
                if (result.renamed) did.push('Renamed ' + pvPlural(result.renamed, 'other scene'));
                if (result.updated) did.push((did.length ? 'updated ' : 'Updated ') + result.updated + ' other file' + (result.updated === 1 ? '' : 's'));
                var what = result.moved > 1 ? result.moved + ' scenes' : '\u201c' + label + '\u201d';
                sidebarStoreFlash('Moved ' + what + ' to ' + data.to.split('/').pop() + '.'
                    + (did.length ? ' ' + did.join(' and ') + '.' : '') + pvGitNote(result));
                pvRememberUndo(result.undo_id, hashAtOpen || '#/tab/overview',
                    result.moved > 1 ? 'Undone. The scenes are back in their chapter.' : 'Undone. The scene is back in its chapter.');
                sidebarRememberExpanded({operation: 'create'});
                window._sidebarReloading = true;
                history.replaceState(history.state, '', '#/scene/' + encodeURIComponent(result.scene_path));
                location.reload();
            }).catch(function(error) {
                state.busy = false;
                state.preview = {error: error.message};
                render();
                setTimeout(function() { if (dlg.pop.isConnected) refresh(0); }, 1500);
            });
        }
        name.prefix.addEventListener('input', function() { refresh(300); });
        render();
        dlg.open(anchor, picker.el.querySelector('button'));
        refresh(0);
    }

    window.proseviewChangeDialogs = {
        moveScene: sidebarMoveScene,
        newSceneAfter: sidebarNewSceneAfter,
        newChapterAfter: sidebarNewChapterAfter,
        rename: sidebarRenameDialog,
        submitRename: sidebarSubmitRename,
        remove: sidebarDeleteDialog
    };
})();
