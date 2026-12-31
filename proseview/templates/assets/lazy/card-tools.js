// Overview scene cards: the per-card menu (plans, a TODO, the planning
// note, status, a new scene after this one) and the "+ Add a scene" tile
// that ends each chapter. Loaded by 50-discard-confirm.js on first use.
// The menu is a .scene-toolbar-popover inside a .scene-toolbar-menu-wrap,
// so Escape, clicking outside and focus return work as in the scene toolbar.
(function() {
    'use strict';

    var MENU_ID = 'sceneCardMenu';

    function el(tag, props, children) {
        var node = document.createElement(tag);
        Object.keys(props || {}).forEach(function(key) {
            if (key === 'text') node.textContent = props[key];
            else if (key === 'className') node.className = props[key];
            else if (key === 'onclick') node.addEventListener('click', props[key]);
            else node.setAttribute(key, props[key]);
        });
        (children || []).forEach(function(child) { if (child) node.appendChild(child); });
        return node;
    }

    function toast(message, isError) {
        if (typeof sidebarShowToast === 'function') sidebarShowToast(message, isError);
    }

    function quote(text) {
        return typeof _formatYamlScalar === 'function' ? _formatYamlScalar(text) : JSON.stringify(text);
    }

    // ── TODOs go in the frontmatter's todos: list, where Tasks reads them ──
    function appendTodo(fmText, todo) {
        var lines = String(fmText || '').split('\n');
        if (!String(fmText || '').trim()) return 'todos:\n  - ' + quote(todo);
        for (var i = 0; i < lines.length; i++) {
            var key = /^todos\s*:(.*)$/.exec(lines[i]);
            if (!key) continue;
            var inline = key[1].replace(/\s+#.*$/, '').trim();
            var end = i;
            // Blank and comment lines inside the list belong to it; ones after
            // its last item do not.
            for (var j = i + 1; j < lines.length; j++) {
                if (/^\s*(#.*)?$/.test(lines[j])) continue;
                if (!/^(\s+\S|-(\s|$))/.test(lines[j])) break;
                end = j;
            }
            if (/^\[\s*\]$/.test(inline) && end === i) {
                lines.splice(i, 1, 'todos:', '  - ' + quote(todo));
                return lines.join('\n');
            }
            if (inline.charAt(0) === '[') {
                throw new Error('its todos are written as [a, b]; add this one in the scene');
            }
            if (inline && end === i) {
                lines.splice(i, 1, 'todos:', '  - ' + inline, '  - ' + quote(todo));
                return lines.join('\n');
            }
            if (inline || end === i) throw new Error('its todos: is not a list; add this one in the scene');
            var item = lines.slice(i + 1, end + 1).filter(function(l) { return /^\s*-/.test(l); })[0] || '  -';
            var indent = item.slice(0, item.length - item.replace(/^\s+/, '').length);
            lines.splice(end + 1, 0, indent + '- ' + quote(todo));
            return lines.join('\n');
        }
        return String(fmText).replace(/\s+$/, '') + '\ntodos:\n  - ' + quote(todo);
    }

    // A card is drawn again after a change; keep the keyboard on its menu button.
    function menuButton(p) {
        var grid = document.getElementById('sceneCardsGrid');
        var card = grid && Array.prototype.find.call(grid.querySelectorAll('.scene-overview-card'), function(c) { return c.dataset.scenePath === p; });
        return card && card.querySelector('.scene-card-more');
    }
    function redraw(p) {
        rerenderOverviewSceneCard(p);
        var more = menuButton(p);
        if (more) more.focus({preventScroll: true});
    }

    function saveTodo(p, todo) {
        return saveSceneFrontmatter(p, function(m) {
            var current = _cardFm(m).todos;
            var list = Array.isArray(current) ? current.slice() : (current ? [current] : []);
            list.push(todo);
            return {text: appendTodo(m.frontmatter_text, todo), fields: {todos: list}};
        }).then(function(ok) {
            if (!ok) return false;
            var m = meta[p];
            if (m) m.fm_todos = (m.fm_todos || []).concat([todo]);
            closeMenu(false);
            redraw(p);
            toast('TODO added to ' + ((m && m.title) || p) + '.');
            return true;
        });
    }

    // ── Statuses: the ones the book already uses, and sketch for plans ──
    function statuses() {
        var seen = [];
        paths.forEach(function(q) {
            var s = _cardText(_cardFm(meta[q]).status);
            if (s && seen.indexOf(s) === -1) seen.push(s);
        });
        if (seen.indexOf('sketch') === -1) seen.unshift('sketch');
        return seen;
    }

    function setStatus(p, value) {
        var shown = _cardText(_cardFm(meta[p]).status);
        if (shown === value) return;
        saveSceneStoryField(p, 'status', shown, value).then(function(ok) {
            if (!ok) return;
            redraw(p);
            if (typeof _dashboardStale !== 'undefined') _dashboardStale = true;
        });
    }

    // ── Adding a scene ───────────────────────────────────────────────
    function planScene(afterPath, title) {
        // Adding a scene reloads the page, so ask whatever guards closing the
        // tab (a scene, note, paragraph or plan draft) before making it.
        var probe = new Event('beforeunload', {cancelable: true});
        window.dispatchEvent(probe);
        if (probe.defaultPrevented) {
            return Promise.reject(new Error('Save or cancel your open edits first'));
        }
        return fetch('/api/scenes/plan', {
            method: 'POST',
            headers: pvHeaders(),
            // The same template as New scene after this, kept per book.
            body: JSON.stringify({after: afterPath, title: title,
                                  template: typeof pvDefaultTemplate === 'function' ? pvDefaultTemplate() : ''})
        }).then(function(r) {
            return r.json().catch(function() { return {}; }).then(function(data) {
                if (!r.ok || !data.ok) throw new Error(data.error || 'The scene could not be added');
                return data;
            });
        }).then(function(data) {
            try {
                if (data.scene_path) sessionStorage.setItem('proseview-planned-scene', data.scene_path);
                if (data.unlisted) sessionStorage.setItem('proseview-longform-manager', 'open');
                sessionStorage.setItem('proseview-file-flash', data.warning || ('Added ' + data.path + '.'));
            } catch (e) {}
            window._sidebarReloading = true;
            location.reload();
        });
    }

    // One text box that adds something on Enter: a TODO or a new scene.
    function promptRow(label, placeholder, onSubmit, onCancel) {
        var input = el('input', {type: 'text', className: 'scene-card-prompt-input', placeholder: placeholder, 'aria-label': label, maxlength: '300'});
        var error = el('p', {className: 'scene-card-prompt-error', role: 'alert'});
        error.hidden = true;
        var busy = false;
        input.addEventListener('keydown', function(e) {
            if (e.key === 'Enter' && !e.isComposing) {
                e.preventDefault();
                var value = input.value.trim();
                if (!value || busy) return;
                busy = true;
                input.readOnly = true;
                Promise.resolve(onSubmit(value)).then(function(ok) {
                    busy = false;
                    input.readOnly = false;
                    if (ok === false) input.focus();
                }, function(err) {
                    busy = false;
                    input.readOnly = false;
                    error.textContent = (err && err.message) || 'That did not work.';
                    error.hidden = false;
                    input.focus();
                });
            } else if (e.key === 'Escape' && onCancel) {
                e.preventDefault();
                e.stopPropagation();
                onCancel();
            }
        });
        var row = el('div', {className: 'scene-card-prompt'}, [
            el('label', {className: 'scene-toolbar-menu-heading', text: label}),
            input,
            el('p', {className: 'scene-card-prompt-hint', text: 'Enter to add · Esc to cancel'}),
            error
        ]);
        return {row: row, input: input};
    }

    // ── The menu ─────────────────────────────────────────────────────
    function closeMenu(restoreFocus) {
        if (typeof closeSceneToolbarMenus === 'function') closeSceneToolbarMenus({restoreFocus: !!restoreFocus});
    }

    function action(text, onclick, extra) {
        var props = Object.assign({type: 'button', className: 'scene-toolbar-menu-action', text: text, onclick: onclick}, extra || {});
        return el('button', props);
    }

    function fillMenu(menu, opener, p) {
        var m = meta[p] || {};
        var fm = _cardFm(m);
        var linked = typeof _cardPlansFor === 'function' ? _cardPlansFor(p) : [];
        var items = [el('div', {className: 'scene-toolbar-menu-heading', text: 'Plans'})];
        linked.forEach(function(c) {
            items.push(el('a', {
                className: 'scene-toolbar-menu-action scene-card-menu-plan' + (c.status === 'open' ? '' : ' is-closed'),
                href: '#/plan/' + encodeURIComponent(c.number),
                text: c.number + '  ' + c.title,
                onclick: function() { closeMenu(false); }
            }));
        });
        items.push(action('+ New plan for this scene', function() {
            closeMenu(false);
            newPlanForScene(p, opener);
        }));

        items.push(el('div', {className: 'scene-toolbar-menu-heading', text: 'Plan'}));
        items.push(action('Add a TODO…', function() {
            var prompt = promptRow('New TODO', 'What still needs doing here', function(text) {
                return saveTodo(p, text);
            });
            menu.replaceChildren(prompt.row);
            prompt.input.focus();
        }));
        items.push(action(_cardText(fm.note) ? 'Edit the planning note' : 'Add a planning note', function() {
            closeMenu(false);
            editOverviewCardNote(p);
        }));
        items.push(action('New scene after this…', function() {
            // A folder book keeps its order in the file names: show the
            // renames first (75-file-management.js).
            if (typeof sidebarNewSceneAfter === 'function' && (typeof longformIndex === 'undefined' || !longformIndex)) {
                closeMenu(false);
                sidebarNewSceneAfter(p, opener, {onAdded: function(result) {
                    // Back to the cards, at the new one, typing its summary.
                    try { sessionStorage.setItem('proseview-planned-scene', result.scene_path); } catch (e) {}
                    location.reload();
                }});
                return;
            }
            var prompt = promptRow('New scene after ' + (m.title || p), 'Title', function(title) {
                return planScene(p, title);
            });
            menu.replaceChildren(prompt.row);
            prompt.input.focus();
        }));

        items.push(el('div', {className: 'scene-toolbar-menu-heading', text: 'Status'}));
        var current = _cardText(fm.status);
        var group = el('div', {className: 'scene-card-menu-statuses', role: 'group', 'aria-label': 'Status'});
        statuses().forEach(function(s) {
            group.appendChild(el('button', {
                type: 'button',
                className: 'scene-card-menu-status' + (s === current ? ' is-current' : ''),
                'aria-pressed': s === current ? 'true' : 'false',
                text: s,
                onclick: function() { closeMenu(true); setStatus(p, s); }
            }));
        });
        items.push(group);
        menu.replaceChildren.apply(menu, items);
    }

    function toggleMenu(opener, p) {
        // The card may have been drawn again (its plans arrived) while this
        // script was loading; open the menu on the card that is there now.
        if (!opener.isConnected) opener = menuButton(p);
        if (!opener) return;
        var existing = document.getElementById(MENU_ID);
        var openHere = existing && !existing.hidden && opener.getAttribute('aria-controls') === MENU_ID;
        closeMenu(false);
        if (existing) existing.remove();
        document.querySelectorAll('.scene-card-more[aria-controls]').forEach(function(b) { b.removeAttribute('aria-controls'); });
        if (openHere) return;
        var menu = el('div', {id: MENU_ID, className: 'scene-toolbar-popover scene-more-menu scene-card-menu', role: 'dialog', 'aria-label': 'Scene actions'});
        fillMenu(menu, opener, p);
        opener.parentNode.appendChild(menu);
        opener.setAttribute('aria-controls', MENU_ID);
        opener.setAttribute('aria-expanded', 'true');
        var first = menu.querySelector('a, button');
        if (first) first.focus();
    }

    // A chapter heading's "+ Add a scene" turns into a title box.
    function addAtEnd(tile, afterPath) {
        var holder = el('div', {className: 'scene-cards-add-box'});
        function restore() {
            holder.replaceWith(tile);
            tile.focus();
        }
        var prompt = promptRow('New scene at the end of the chapter', 'Title', function(title) {
            return planScene(afterPath, title);
        }, restore);
        prompt.input.addEventListener('blur', function() {
            setTimeout(function() {
                if (holder.isConnected && !prompt.input.value.trim() && !holder.contains(document.activeElement)) restore();
            }, 120);
        });
        holder.appendChild(prompt.row);
        tile.replaceWith(holder);
        prompt.input.focus();
    }

    window.proseviewCardTools = {toggleMenu: toggleMenu, addAtEnd: addAtEnd, appendTodo: appendTodo};
})();
