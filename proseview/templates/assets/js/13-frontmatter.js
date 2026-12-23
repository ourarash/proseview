        // A file's frontmatter, shown above its prose as the YAML it is: keys
        // in one colour, values in another. In edit mode it is a text box,
        // saved exactly as typed once the server has checked it is YAML.

        function _fmSpan(className, text) {
            var span = document.createElement('span');
            span.className = className;
            span.textContent = text;
            return span;
        }

        function _fmValue(text) {
            // A trailing "# comment" after the value is a comment.
            var comment = /^([^"'#]*?)(\s+#.*)$/.exec(text);
            if (comment) {
                var both = document.createDocumentFragment();
                if (comment[1]) both.appendChild(_fmValue(comment[1]));
                both.appendChild(_fmSpan('fm-comment', comment[2]));
                return both;
            }
            var trimmed = text.trim();
            if (/^(-?\d+(\.\d+)?|true|false|null|yes|no)$/i.test(trimmed)) return _fmSpan('fm-number', text);
            return _fmSpan('fm-string', text);
        }

        function _fmUnquote(raw) {
            var m = /^(\s*)(["'])(.*)\2(\s*)$/.exec(raw);
            if (m) return { before: m[1] + m[2], name: m[3].trim(), after: m[2] + m[4] };
            var trimmed = raw.trim();
            var idx = raw.indexOf(trimmed);
            return {
                before: idx > 0 ? raw.slice(0, idx) : '',
                name: trimmed,
                after: idx >= 0 ? raw.slice(idx + trimmed.length) : ''
            };
        }

        function _fmCharButton(name, options) {
            var btn = document.createElement('button');
            btn.type = 'button';
            btn.className = 'fm-char-link';
            btn.dataset.charName = name;
            btn.textContent = name;
            var metrics = options.charMentions && options.charMentions[name];
            btn.title = metrics
                ? 'Mentions: ' + metrics.dialogue + ' dialogue, ' + metrics.prose + ' prose \u00b7 Click to read bio'
                : 'Read bio';
            btn.addEventListener('click', function() { options.onCharacter(name); });
            return btn;
        }

        function _fmAppendCharToken(target, raw, options) {
            var parts = _fmUnquote(raw);
            if (!parts.name) {
                if (raw) target.appendChild(_fmSpan('fm-string', raw));
                return;
            }
            if (parts.before) target.appendChild(_fmSpan('fm-string', parts.before));
            target.appendChild(_fmCharButton(parts.name, options));
            if (parts.after) target.appendChild(_fmSpan('fm-string', parts.after));
        }

        function _fmAppendCharValue(target, text, options) {
            var comment = /^([^"'#]*?)(\s+#.*)$/.exec(text);
            if (comment) {
                if (comment[1]) _fmAppendCharValue(target, comment[1], options);
                target.appendChild(_fmSpan('fm-comment', comment[2]));
                return;
            }
            var bracketed = /^(\s*\[)([\s\S]*?)(\]\s*)$/.exec(text);
            if (bracketed) {
                target.appendChild(_fmSpan('fm-colon', bracketed[1]));
                bracketed[2].split(',').forEach(function(part, idx) {
                    if (idx) target.appendChild(_fmSpan('fm-colon', ','));
                    _fmAppendCharToken(target, part, options);
                });
                target.appendChild(_fmSpan('fm-colon', bracketed[3]));
                return;
            }
            if (text.indexOf(',') >= 0 && !/^\s*["']/.test(text)) {
                text.split(',').forEach(function(part, idx) {
                    if (idx) target.appendChild(_fmSpan('fm-colon', ','));
                    _fmAppendCharToken(target, part, options);
                });
                return;
            }
            _fmAppendCharToken(target, text, options);
        }

        function _fmAppendPovValue(target, text, options) {
            var comment = /^([^"'#]*?)(\s+#.*)$/.exec(text);
            var body = comment ? comment[1] : text;
            var parts = _fmUnquote(body);
            if (parts.name && (!options.canLinkCharacter || options.canLinkCharacter(parts.name))) {
                if (parts.before) target.appendChild(_fmSpan('fm-string', parts.before));
                target.appendChild(_fmCharButton(parts.name, options));
                if (parts.after) target.appendChild(_fmSpan('fm-string', parts.after));
                if (comment) target.appendChild(_fmSpan('fm-comment', comment[2]));
                return;
            }
            target.appendChild(_fmValue(text));
        }

        var _YAML_NAMED_COLORS = {
            blue: 'var(--story-c0)',
            orange: 'var(--story-c1)',
            teal: 'var(--story-c2)',
            amber: 'var(--story-c3)',
            pink: 'var(--story-c4)',
            green: 'var(--story-c5)',
            purple: 'var(--story-c6)',
            red: 'var(--story-c7)',
            c0: 'var(--story-c0)',
            c1: 'var(--story-c1)',
            c2: 'var(--story-c2)',
            c3: 'var(--story-c3)',
            c4: 'var(--story-c4)',
            c5: 'var(--story-c5)',
            c6: 'var(--story-c6)',
            c7: 'var(--story-c7)'
        };

        function _fmYamlColorExpr(raw) {
            var comment = /^([^"'#]*?)(\s+#.*)$/.exec(raw);
            var body = comment ? comment[1] : raw;
            var parts = _fmUnquote(body);
            var tok = (parts.name || '').trim().toLowerCase();
            if (_YAML_NAMED_COLORS[tok]) return _YAML_NAMED_COLORS[tok];
            if (/^#(?:[0-9a-f]{3}|[0-9a-f]{6})$/i.test(tok)) return tok;
            return '';
        }

        function _fmAppendLabelValue(target, text, options) {
            var comment = /^([^"'#]*?)(\s+#.*)$/.exec(text);
            var body = comment ? comment[1] : text;
            var parts = _fmUnquote(body);
            if (parts.name && options && typeof options.onLabel === 'function') {
                if (parts.before) target.appendChild(_fmSpan('fm-string', parts.before));
                var wrap = document.createElement('span');
                wrap.className = 'fm-label-wrap';
                var btn = document.createElement('button');
                btn.type = 'button';
                btn.className = 'fm-char-link fm-label-link';
                btn.setAttribute('aria-haspopup', 'menu');
                btn.setAttribute('aria-expanded', 'false');
                btn.title = 'Scene label: ' + parts.name + ' (click to change)';
                if (options.labelColor) {
                    var dot = document.createElement('span');
                    dot.className = 'fm-label-dot';
                    dot.style.setProperty('--label-color', options.labelColor);
                    dot.setAttribute('aria-hidden', 'true');
                    btn.appendChild(dot);
                }
                btn.appendChild(document.createTextNode(parts.name));
                wrap.appendChild(btn);
                options.onLabel(wrap, btn);
                target.appendChild(wrap);
                if (parts.after) target.appendChild(_fmSpan('fm-string', parts.after));
                if (comment) target.appendChild(_fmSpan('fm-comment', comment[2]));
                return;
            }
            if (options && options.labelColor) {
                var plainDot = document.createElement('span');
                plainDot.className = 'fm-label-dot';
                plainDot.style.setProperty('--label-color', options.labelColor);
                plainDot.setAttribute('aria-hidden', 'true');
                target.appendChild(plainDot);
            }
            target.appendChild(_fmValue(text));
        }

        // Fill *pre* with *text* (the lines between the --- fences), coloured.
        // When *options* is given (scene reading mode), character names become
        // clickable bio links and frontmatter TODO list items get checkboxes.
        function fillFrontmatterHighlight(pre, text, options) {
            pre.replaceChildren();
            var activeKey = '';
            var activeIndent = -1;
            String(text || '').split('\n').forEach(function(line, index) {
                if (index) pre.appendChild(document.createTextNode('\n'));
                var comment = /^(\s*)(#.*)$/.exec(line);
                if (comment) {
                    pre.appendChild(document.createTextNode(comment[1]));
                    pre.appendChild(_fmSpan('fm-comment', comment[2]));
                    return;
                }
                if (!line.trim()) return;
                var field = /^(\s*)(-\s+)?([^\s:#][^:]*?)(:)(\s+(.*))?$/.exec(line);
                if (field && !/^\s*-\s+["']/.test(line)) {
                    if (!field[2]) {
                        activeKey = field[3].trim().toLowerCase();
                        activeIndent = field[1].length;
                    }
                    pre.appendChild(document.createTextNode(field[1] + (field[2] || '')));
                    pre.appendChild(_fmSpan('fm-key', field[3]));
                    pre.appendChild(_fmSpan('fm-colon', field[4]));
                    if (field[5] !== undefined) {
                        pre.appendChild(document.createTextNode(field[5].slice(0, field[5].length - field[6].length)));
                        if (!field[2] && options && options.onCharacter && activeKey === 'characters') {
                            _fmAppendCharValue(pre, field[6], options);
                        } else if (!field[2] && options && options.onCharacter && activeKey === 'pov') {
                            _fmAppendPovValue(pre, field[6], options);
                        } else if (!field[2] && options && options.labelField && activeKey === String(options.labelField).toLowerCase()) {
                            _fmAppendLabelValue(pre, field[6], options);
                        } else {
                            var yamlDotColor = options && options.highlightYamlColors ? _fmYamlColorExpr(field[6]) : '';
                            if (yamlDotColor) {
                                var yamlDot = document.createElement('span');
                                yamlDot.className = 'fm-label-dot';
                                yamlDot.style.setProperty('--label-color', yamlDotColor);
                                yamlDot.setAttribute('aria-hidden', 'true');
                                pre.appendChild(yamlDot);
                            }
                            pre.appendChild(_fmValue(field[6]));
                        }
                    }
                    return;
                }
                var item = /^(\s*)(-\s+)(.*)$/.exec(line);
                if (item) {
                    if (item[1].length < activeIndent) {
                        activeKey = '';
                        activeIndent = -1;
                    }
                    if (options && options.onTodoComplete && activeKey === 'todos') {
                        var todoParts = _fmUnquote(item[3]);
                        if (todoParts.name) {
                            var itemWrap = document.createElement('span');
                            itemWrap.className = 'fm-todo-item';
                            itemWrap.appendChild(document.createTextNode(item[1]));
                            var cb = document.createElement('input');
                            cb.type = 'checkbox';
                            cb.className = 'fm-todo-cb';
                            cb.setAttribute('aria-label', 'Complete TODO: ' + todoParts.name);
                            cb.title = 'Mark TODO complete and remove from frontmatter';
                            var textSpan = document.createElement('span');
                            textSpan.appendChild(_fmSpan('fm-dash', item[2]));
                            textSpan.appendChild(_fmValue(item[3]));
                            cb.addEventListener('change', function() {
                                options.onTodoComplete(cb, todoParts.name, itemWrap);
                            });
                            itemWrap.append(cb, textSpan);
                            pre.appendChild(itemWrap);
                            return;
                        }
                    }
                    pre.appendChild(document.createTextNode(item[1]));
                    pre.appendChild(_fmSpan('fm-dash', item[2]));
                    if (options && options.onCharacter && activeKey === 'characters') {
                        _fmAppendCharValue(pre, item[3], options);
                    } else {
                        pre.appendChild(_fmValue(item[3]));
                    }
                    return;
                }
                var indentMatch = /^(\s*)/.exec(line);
                if (indentMatch && indentMatch[1].length <= activeIndent) {
                    activeKey = '';
                    activeIndent = -1;
                }
                // A folded continuation line, or anything else, as written.
                pre.appendChild(_fmValue(line));
            });
        }

        var FRONTMATTER_COLLAPSED_KEY = 'proseview-frontmatter-collapsed';

        function _fmCollapsed() {
            // Until a choice is made, folded on a phone, where it would fill the screen.
            var stored = null;
            try { stored = localStorage.getItem(FRONTMATTER_COLLAPSED_KEY); } catch (e) {}
            if (stored === null) return window.innerWidth < 640;
            return stored === 'true';
        }

        function _fmFieldCount(text) {
            return String(text || '').split('\n').filter(function(line) { return /^[^\s#-][^:]*:/.test(line); }).length;
        }

        // A quiet line above the frontmatter that folds it away and back.
        // One choice for every file, remembered in this browser.
        function _fmFrame(text, content, actions) {
            var frame = document.createElement('div');
            frame.className = 'fm';
            var toggle = document.createElement('button');
            toggle.type = 'button';
            toggle.className = 'fm-toggle';
            var label = function() {
                var collapsed = frame.classList.contains('is-collapsed');
                var count = _fmFieldCount(typeof text === 'function' ? text() : text);
                toggle.textContent = (collapsed ? '▸ ' : '▾ ') + 'Frontmatter'
                    + (collapsed && count ? ' · ' + count + (count === 1 ? ' field' : ' fields') : '');
                toggle.setAttribute('aria-expanded', collapsed ? 'false' : 'true');
            };
            frame.classList.toggle('is-collapsed', _fmCollapsed());
            toggle.addEventListener('click', function() {
                var collapsed = !frame.classList.contains('is-collapsed');
                frame.classList.toggle('is-collapsed', collapsed);
                try { localStorage.setItem(FRONTMATTER_COLLAPSED_KEY, collapsed ? 'true' : 'false'); } catch (e) {}
                label();
            });
            label();
            if (actions) {
                var head = document.createElement('div');
                head.className = 'fm-head';
                head.append(toggle, actions);
                frame.append(head, content);
            } else {
                frame.append(toggle, content);
            }
            return frame;
        }

        function _fmMakeCharChipOrText(raw, options) {
            var parts = _fmUnquote(raw);
            if (!parts.name) return null;
            if (options && options.onCharacter) return _fmCharButton(parts.name, options);
            return _fmSpan('fm-list-chip', parts.name);
        }

        function _fmParseCardEntries(text) {
            var entries = [];
            var current = null;
            String(text || '').split('\n').forEach(function(line) {
                var trimmed = line.trim();
                if (!trimmed) return;
                var topComment = /^#\s?(.*)$/.exec(line);
                if (topComment) {
                    current = null;
                    entries.push({ kind: 'comment', text: line });
                    return;
                }
                var topField = /^([^\s:#][^:]*?)(:)(\s+(.*))?$/.exec(line);
                if (topField && !/^-\s/.test(line)) {
                    current = {
                        kind: 'field',
                        key: topField[1],
                        colon: topField[2] + (topField[3] ? topField[3].slice(0, topField[3].length - topField[4].length) : ' '),
                        inline: topField[4] !== undefined ? topField[4] : '',
                        children: []
                    };
                    entries.push(current);
                    return;
                }
                if (current) {
                    current.children.push(line);
                } else {
                    entries.push({ kind: 'raw', text: line });
                }
            });
            return entries;
        }

        function _fmAppendScalarInline(target, keyLower, raw, options) {
            if (options && options.onCharacter && keyLower === 'characters') {
                var comment = /^([^"'#]*?)(\s+#.*)$/.exec(raw);
                var body = comment ? comment[1] : raw;
                var bracketed = /^\s*\[([\s\S]*)\]\s*$/.exec(body);
                var inner = bracketed ? bracketed[1] : body;
                if (bracketed || inner.indexOf(',') >= 0 && !/^\s*["']/.test(inner)) {
                    var inlineWrap = document.createElement('div');
                    inlineWrap.className = 'fm-list-inline';
                    inner.split(',').forEach(function(part) {
                        var chip = _fmMakeCharChipOrText(part, options);
                        if (chip) inlineWrap.appendChild(chip);
                    });
                    target.appendChild(inlineWrap);
                    if (comment) target.appendChild(_fmSpan('fm-comment', comment[2]));
                    return;
                }
                _fmAppendCharValue(target, raw, options);
                return;
            }
            if (options && options.onCharacter && keyLower === 'pov') {
                _fmAppendPovValue(target, raw, options);
                return;
            }
            if (options && options.labelField && keyLower === String(options.labelField).toLowerCase()) {
                _fmAppendLabelValue(target, raw, options);
                return;
            }
            var yamlDotColor = options && options.highlightYamlColors ? _fmYamlColorExpr(raw) : '';
            if (yamlDotColor) {
                var yamlDot = document.createElement('span');
                yamlDot.className = 'fm-label-dot';
                yamlDot.style.setProperty('--label-color', yamlDotColor);
                yamlDot.setAttribute('aria-hidden', 'true');
                target.appendChild(yamlDot);
            }
            target.appendChild(_fmValue(raw));
        }

        function _fmAppendBlockChildren(target, keyLower, children, options) {
            var listItems = [];
            var itemIndent = -1;
            var allList = children.every(function(line) {
                var item = /^(\s*)-\s+(.*)$/.exec(line);
                if (item) {
                    itemIndent = item[1].length;
                    listItems.push(item[2]);
                    return true;
                }
                // A long item wrapped onto deeper-indented lines is still one
                // item; a "key: value" line means a nested mapping instead.
                var cont = /^(\s*)(\S.*)$/.exec(line);
                if (cont && listItems.length && cont[1].length > itemIndent
                    && !/^[^\s:#"'][^:]*:(\s|$)/.test(cont[2])) {
                    listItems[listItems.length - 1] += ' ' + cont[2];
                    return true;
                }
                return false;
            });
            if (allList && listItems.length) {
                if (options && options.onTodoComplete && keyLower === 'todos') {
                    var todoStack = document.createElement('div');
                    todoStack.className = 'fm-list-stack';
                    listItems.forEach(function(rawItem) {
                        var todoParts = _fmUnquote(rawItem);
                        if (!todoParts.name) {
                            var fallback = document.createElement('span');
                            fallback.className = 'fm-list-line';
                            fallback.appendChild(_fmValue(rawItem));
                            todoStack.appendChild(fallback);
                            return;
                        }
                        var itemWrap = document.createElement('span');
                        itemWrap.className = 'fm-todo-item';
                        var cb = document.createElement('input');
                        cb.type = 'checkbox';
                        cb.className = 'fm-todo-cb';
                        cb.setAttribute('aria-label', 'Complete TODO: ' + todoParts.name);
                        cb.title = 'Mark TODO complete and remove from frontmatter';
                        var textSpan = document.createElement('span');
                        textSpan.appendChild(_fmSpan('fm-dash', '- '));
                        textSpan.appendChild(_fmValue(rawItem));
                        cb.addEventListener('change', function() {
                            options.onTodoComplete(cb, todoParts.name, itemWrap);
                        });
                        itemWrap.append(cb, textSpan);
                        todoStack.appendChild(itemWrap);
                    });
                    target.appendChild(todoStack);
                    return;
                }
                if (keyLower === 'characters') {
                    var charWrap = document.createElement('div');
                    charWrap.className = 'fm-list-inline';
                    listItems.forEach(function(rawItem) {
                        var chip = _fmMakeCharChipOrText(rawItem, options);
                        if (chip) charWrap.appendChild(chip);
                    });
                    target.appendChild(charWrap);
                    return;
                }
                var shortChips = keyLower !== 'note' && keyLower !== 'notes' && listItems.every(function(rawItem) {
                    return rawItem.trim().length <= 36 && rawItem.indexOf('#') < 0;
                });
                var listWrap = document.createElement('div');
                listWrap.className = shortChips ? 'fm-list-inline' : 'fm-list-stack';
                listItems.forEach(function(rawItem) {
                    var unquoted = _fmUnquote(rawItem);
                    if (shortChips && unquoted.name) {
                        listWrap.appendChild(_fmSpan('fm-list-chip', unquoted.name));
                    } else {
                        var lineEl = document.createElement('span');
                        lineEl.className = 'fm-list-line';
                        lineEl.appendChild(_fmValue(rawItem));
                        listWrap.appendChild(lineEl);
                    }
                });
                target.appendChild(listWrap);
                return;
            }
            var hasNestedYaml = children.some(function(line) {
                return /^\s+([^\s:#][^:]*?:|-\s+)/.test(line);
            });
            if (hasNestedYaml) {
                var subPre = document.createElement('pre');
                subPre.className = 'fm-subyaml';
                fillFrontmatterHighlight(subPre, children.join('\n'), options);
                target.appendChild(subPre);
                return;
            }
            var plainText = children.map(function(line) { return line.trim(); }).join(' ');
            target.appendChild(_fmValue(plainText));
        }

        function _fillFrontmatterCard(card, text, options) {
            card.replaceChildren();
            _fmParseCardEntries(text).forEach(function(entry) {
                if (entry.kind === 'comment' || entry.kind === 'raw') {
                    var note = document.createElement('div');
                    note.className = 'fm-comment-row';
                    note.textContent = entry.text;
                    card.appendChild(note);
                    return;
                }
                var row = document.createElement('div');
                row.className = 'fm-row';
                var label = document.createElement('div');
                label.className = 'fm-row-label';
                label.appendChild(_fmSpan('fm-key', entry.key));
                label.appendChild(_fmSpan('fm-colon', entry.colon));
                var val = document.createElement('div');
                val.className = 'fm-row-value';
                var keyLower = entry.key.trim().toLowerCase();
                var inlineTrim = entry.inline.trim();
                if (entry.children.length && (!inlineTrim || inlineTrim === '|' || inlineTrim === '>' || inlineTrim === '|-' || inlineTrim === '>-')) {
                    _fmAppendBlockChildren(val, keyLower, entry.children, options);
                } else if (entry.children.length) {
                    var combined = entry.inline + ' ' + entry.children.map(function(l) { return l.trim(); }).join(' ');
                    _fmAppendScalarInline(val, keyLower, combined, options);
                } else if (entry.inline !== '') {
                    _fmAppendScalarInline(val, keyLower, entry.inline, options);
                } else {
                    val.appendChild(_fmSpan('fm-comment', '—'));
                }
                row.append(label, val);
                card.appendChild(row);
            });
        }

        // The highlighted, foldable block for *text*.
        function renderFrontmatterBlock(text, actions, options) {
            var block = document.createElement('div');
            block.className = 'fm-block fm-card';
            block.setAttribute('aria-label', 'Frontmatter');
            _fillFrontmatterCard(block, text, options);
            return _fmFrame(text, block, actions);
        }

        // The edit box for *text*; *onInput* runs on every change. A text box
        // with clear text over the highlighted copy of what it holds, so the
        // colours stay while typing.
        function frontmatterEditor(text, onInput, options) {
            options = options || {};
            var wrap = document.createElement('div');
            wrap.className = options.plain ? 'fm fm-edit yaml-edit' : 'fm-edit';
            var area = document.createElement('div');
            area.className = 'fm-edit-area';
            var under = document.createElement('pre');
            under.className = 'fm-block fm-under';
            under.setAttribute('aria-hidden', 'true');
            var box = document.createElement('textarea');
            box.className = 'fm-editor';
            box.value = String(text || '');
            box.spellcheck = false;
            box.setAttribute('aria-label', options.ariaLabel || 'Frontmatter (YAML)');
            var paint = function() {
                // The trailing space keeps a last empty line its height.
                fillFrontmatterHighlight(under, box.value + ' ');
            };
            box.addEventListener('input', function() { paint(); if (onInput) onInput(box.value); });
            box.addEventListener('scroll', function() { under.scrollTop = box.scrollTop; });
            if (options.indentWithTab) {
                box.addEventListener('keydown', function(event) {
                    if (event.key !== 'Tab' || event.shiftKey || event.metaKey || event.ctrlKey || event.altKey) return;
                    event.preventDefault();
                    var start = box.selectionStart;
                    var end = box.selectionEnd;
                    box.value = box.value.slice(0, start) + '  ' + box.value.slice(end);
                    box.setSelectionRange(start + 2, start + 2);
                    paint();
                    if (onInput) onInput(box.value);
                });
            }
            paint();
            area.append(under, box);
            var error = document.createElement('p');
            error.className = 'fm-error';
            error.setAttribute('role', 'alert');
            error.hidden = true;
            wrap.append(options.plain ? area : _fmFrame(function() { return box.value; }, area), error);
            return wrap;
        }

        // For a file with no frontmatter: a button that asks for the box.
        function addFrontmatterButton(onClick) {
            var button = document.createElement('button');
            button.type = 'button';
            button.className = 'fm-add';
            button.textContent = '+ Add frontmatter';
            button.addEventListener('click', onClick);
            return button;
        }

        function showFrontmatterError(container, message) {
            var error = container && container.querySelector('.fm-error');
            if (!error) return false;
            error.textContent = message;
            error.hidden = !message;
            return true;
        }
