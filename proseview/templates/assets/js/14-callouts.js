        // Callouts: > [!type] Title boxes, GitHub's and Obsidian's syntax.
        //
        // A quotation whose first line is exactly [!type], optionally with
        // - or + (Obsidian's folding: kept, never acted on) and a title, is
        // a callout: book text in a box, unlike TODOs and notes, which are
        // comments. The same rule as proseview/callouts.py, which the
        // exports use; tests/test_callout_editor.py runs both on one set of
        // cases. The type is kept as written ("NOTE") so a save writes it
        // back unchanged; CSS and colours match it lower-cased.

        var CALLOUT_MARKER_RE = /^\[!([A-Za-z][A-Za-z0-9-]*)\]([+-]?)(?:[ \t]+(.*?))?[ \t]*$/;
        var CALLOUT_TYPE_RE = /^[A-Za-z][A-Za-z0-9-]*$/;
        var EMAIL_LABEL_RE = /^((?:From|To|Subject|Date):)(?=[ \t]|\\$|$)/i;
        var EMAIL_HARD_BREAK_RE = /(?: {2,}|(?<!\\)((?:\\\\)*)\\)$/;
        // The types GitHub draws; a book's own (letter, sms) come from the config.
        var CALLOUT_GITHUB_TYPES = ['note', 'tip', 'important', 'warning', 'caution'];

        // {type, fold, title} for a callout's first line, else null.
        function parseCalloutMarker(line) {
            var match = CALLOUT_MARKER_RE.exec(line);
            if (!match) return null;
            return {type: match[1], fold: match[2], title: (match[3] || '').trim()};
        }

        function emailHeaderLines(text) {
            var lines = text.split('\n');
            var labels = new Set();
            for (var line of lines) {
                var match = EMAIL_LABEL_RE.exec(line);
                if (!match || labels.has(match[1].toLowerCase())) return null;
                labels.add(match[1].toLowerCase());
            }
            return lines;
        }

        function emailHeaderFields(lines) {
            return lines.map(function(line, index) {
                var label = EMAIL_LABEL_RE.exec(line)[1];
                var content = index < lines.length - 1 ? line.replace(EMAIL_HARD_BREAK_RE, '$1') : line;
                content = content.trimEnd();
                return {label: label, name: label.slice(0, -1).toLowerCase(), content: content,
                    ending: line.slice(content.length)};
            });
        }

        function emailSubjectFirst(fields) {
            return fields.sort(function(a, b) { return Number(b.name === 'subject') - Number(a.name === 'subject'); });
        }

        function emailHeaderMarkdown(lines) {
            var fields = emailSubjectFirst(emailHeaderFields(lines));
            return fields.map(function(field, index) {
                return field.content + (index < fields.length - 1 ? '  ' : '');
            }).join('\n');
        }

        // The viewer leads with the subject. When editing an existing email,
        // save its fields in the writer's order and keep their line endings.
        function restoreEmailHeader(lines, oldLines) {
            var fields = emailHeaderFields(lines);
            var old = new Map(emailHeaderFields(oldLines).map(function(field) { return [field.name, field]; }));
            var current = new Map(fields.map(function(field) { return [field.name, field]; }));
            var ordered = Array.from(old.keys()).filter(function(name) { return current.has(name); })
                .concat(fields.filter(function(field) { return !old.has(field.name); }).map(function(field) { return field.name; }));
            return ordered.map(function(name, index) {
                var field = current.get(name);
                return field.content + (index === ordered.length - 1 ? '' : (old.get(name) || field).ending);
            }).join('\n');
        }

        // Adds the callout rule to a markdown-it instance, once.
        function calloutPlugin(md) {
            if (md.__proseviewCallouts) return md;
            md.__proseviewCallouts = true;
            md.core.ruler.after('block', 'callouts', calloutRule);
            return md;
        }

        function calloutRule(state) {
            var tokens = state.tokens;
            for (var i = 0; i < tokens.length; i++) {
                var token = tokens[i];
                if (token.type !== 'blockquote_open' || i + 2 >= tokens.length) continue;
                var para = tokens[i + 1], inline = tokens[i + 2];
                if (para.type !== 'paragraph_open' || inline.type !== 'inline') continue;
                var newline = inline.content.indexOf('\n');
                var first = newline < 0 ? inline.content : inline.content.slice(0, newline);
                var rest = newline < 0 ? '' : inline.content.slice(newline + 1);
                var marker = parseCalloutMarker(first);
                if (!marker) continue;
                var close = calloutMatchingClose(tokens, i);
                var kind = marker.type.toLowerCase();
                token.type = 'callout_open';
                token.tag = 'div';
                token.attrs = [['class', 'callout callout-' + kind], ['data-callout', kind]];
                token.meta = {type: kind, raw: marker.type, fold: marker.fold, title: marker.title};
                tokens[close].type = 'callout_close';
                tokens[close].tag = 'div';
                if (kind === 'email') {
                    var headerIndex = i + (rest.trim() ? 1 : 4);
                    if (headerIndex < close && tokens[headerIndex].type === 'paragraph_open') {
                        var body = tokens[headerIndex + 1];
                        var lines = emailHeaderLines(headerIndex === i + 1 ? rest : body.content);
                        if (lines && headerIndex === i + 1) rest = emailHeaderMarkdown(lines);
                        else if (lines) body.content = emailHeaderMarkdown(lines);
                    }
                }
                var titleTokens = [];
                if (marker.title) {
                    var opener = new state.Token('callout_title_open', 'p', 1);
                    opener.attrs = [['class', 'callout-title']];
                    opener.map = inline.map;
                    opener.level = token.level + 1;
                    opener.block = true;
                    var text = new state.Token('inline', '', 0);
                    text.content = marker.title;
                    text.map = inline.map;
                    text.level = token.level + 2;
                    text.children = [];
                    var closer = new state.Token('callout_title_close', 'p', -1);
                    closer.level = token.level + 1;
                    closer.block = true;
                    titleTokens = [opener, text, closer];
                }
                if (rest.trim()) {
                    inline.content = rest;
                    tokens.splice.apply(tokens, [i + 1, 0].concat(titleTokens));
                } else {
                    // The marker was the whole paragraph: drop it.
                    tokens.splice.apply(tokens, [i + 1, 3].concat(titleTokens));
                }
            }
        }

        function calloutMatchingClose(tokens, start) {
            var depth = 0;
            for (var j = start; j < tokens.length; j++) {
                if (tokens[j].type === 'blockquote_open') depth++;
                else if (tokens[j].type === 'blockquote_close' && --depth === 0) return j;
            }
            throw new Error('unbalanced blockquote tokens');
        }

        // ProseMirror: a callout holds its title line (empty when it has
        // none) and then blocks, as a quotation does.
        var calloutNodeSpec = {
            attrs: {type: {default: 'note'}, fold: {default: ''}},
            content: 'callout_title block+',
            group: 'block',
            defining: true,
            createGapCursor: true,
            parseDOM: [{tag: 'div.pv-callout', getAttrs: function(dom) {
                return {type: dom.getAttribute('data-callout-type') || 'note', fold: dom.getAttribute('data-callout-fold') || ''};
            }}],
            toDOM: function(node) {
                return ['div', {
                    'class': 'pv-callout',
                    'data-callout': String(node.attrs.type).toLowerCase(),
                    'data-callout-type': node.attrs.type,
                    'data-callout-fold': node.attrs.fold
                }, 0];
            }
        };

        var calloutTitleNodeSpec = {
            content: 'inline*',
            defining: true,
            parseDOM: [{tag: 'p.pv-callout-title', priority: 60}],
            toDOM: function() { return ['p', {'class': 'pv-callout-title'}, 0]; }
        };

        // MarkdownParser token handlers; a callout with no title gets an
        // empty title line from ProseMirror's createAndFill.
        var calloutParserTokens = {
            callout: {block: 'callout', getAttrs: function(tok) { return {type: tok.meta.raw, fold: tok.meta.fold}; }},
            callout_title: {block: 'callout_title'}
        };

        // MarkdownSerializer node writers: "> [!type]- Title" on the first
        // line, the body on the lines after it, every line behind "> ".
        var calloutSerializerNodes = {
            callout: function(state, node) {
                state.wrapBlock('> ', null, node, function() { state.renderContent(node); });
            },
            callout_title: function(state, node, parent) {
                state.write('[!' + parent.attrs.type + ']' + parent.attrs.fold);
                if (node.content.size) {
                    state.write(' ');
                    state.renderInline(node, false);
                }
                // No blank line before the body: GitHub's own layout.
                state.ensureNewLine();
            }
        };

        // A box for the callout's type, shown above the text while editing;
        // the text is ProseMirror's to edit as usual.
        function CalloutNodeView(node, view, getPos) {
            var self = this;
            this.node = node;
            this.dom = document.createElement('div');
            this.dom.className = 'pv-callout';
            var head = document.createElement('div');
            head.className = 'pv-callout-type';
            head.contentEditable = 'false';
            var label = document.createElement('label');
            label.textContent = 'Callout';
            var input = document.createElement('input');
            input.type = 'text';
            input.spellcheck = false;
            input.setAttribute('aria-label', 'Callout type');
            input.setAttribute('list', 'calloutTypeOptions');
            label.appendChild(input);
            head.appendChild(label);
            this.head = head;
            this.input = input;
            this.contentDOM = document.createElement('div');
            this.contentDOM.className = 'pv-callout-body';
            this.dom.appendChild(head);
            this.dom.appendChild(this.contentDOM);
            function commit() {
                var value = input.value.trim();
                var pos = getPos();
                input.placeholder = '';
                if (!CALLOUT_TYPE_RE.test(value) || typeof pos !== 'number') {
                    input.value = self.node.attrs.type;
                    input.setCustomValidity('');
                    return;
                }
                if (value === self.node.attrs.type) return;
                var attrs = Object.assign({}, self.node.attrs, {type: value});
                view.dispatch(view.state.tr.setNodeMarkup(pos, null, attrs));
            }
            input.addEventListener('input', function() {
                input.setCustomValidity(CALLOUT_TYPE_RE.test(input.value.trim()) ? '' : 'Letters, digits and -, starting with a letter');
            });
            // The browser lists only the types that match what the field
            // holds, so it is emptied on focus (the type shows as its
            // placeholder) and every type is offered; leaving it empty keeps
            // the type it had.
            input.addEventListener('focus', function() {
                input.placeholder = self.node.attrs.type;
                input.value = '';
            });
            input.addEventListener('change', commit);
            input.addEventListener('blur', commit);
            input.addEventListener('keydown', function(event) {
                if (event.key === 'Enter') {
                    event.preventDefault();
                    commit();
                    view.focus();
                } else if (event.key === 'Escape') {
                    input.value = '';
                    commit();
                    view.focus();
                }
            });
            this.render();
        }
        CalloutNodeView.prototype.render = function() {
            var type = String(this.node.attrs.type);
            this.dom.setAttribute('data-callout', type.toLowerCase());
            this.dom.setAttribute('data-callout-type', type);
            this.dom.setAttribute('data-callout-fold', this.node.attrs.fold);
            if (document.activeElement !== this.input) this.input.value = type;
        };
        CalloutNodeView.prototype.update = function(node) {
            if (node.type !== this.node.type) return false;
            this.node = node;
            this.render();
            return true;
        };
        CalloutNodeView.prototype.stopEvent = function(event) {
            return this.head.contains(event.target);
        };
        CalloutNodeView.prototype.ignoreMutation = function(mutation) {
            // The type control and lamp are outside the editable body.
            return this.head.contains(mutation.target)
                || (mutation.type !== 'selection' && !this.contentDOM.contains(mutation.target));
        };

        function createCalloutNodeView(node, view, getPos) {
            return new CalloutNodeView(node, view, getPos);
        }

        // Decorate callout titles and email headers without changing the
        // document model. Header lines are editable prose with hard breaks.
        // Found once per change to the document, looking only through blocks
        // that hold blocks, so a long scene costs little per keystroke.
        function buildCalloutDecorationsPlugin(PM) {
            function find(doc) {
                var found = [];
                doc.descendants(function(node, pos, parent, index) {
                    if (node.type.name === 'callout_title' && node.content.size === 0) {
                        found.push(PM.Decoration.node(pos, pos + node.nodeSize, {'class': 'is-empty'}));
                    }
                    if (index === 1 && node.type.name === 'paragraph' && parent.type.name === 'callout'
                        && parent.attrs.type.toLowerCase() === 'email') {
                        var lines = emailHeaderLines(node.textBetween(0, node.content.size, null, function(leaf) {
                            return leaf.type.name === 'hard_break' ? '\n' : '\ufffc';
                        }));
                        if (lines) {
                            found.push(PM.Decoration.node(pos, pos + node.nodeSize, {'class': 'pv-email-header'}));
                            var offset = pos + 1;
                            lines.forEach(function(line) {
                                var label = EMAIL_LABEL_RE.exec(line)[1];
                                var subject = label.toLowerCase() === 'subject:' && line.slice(label.length).trim();
                                var labelEnd = label.length + /^[ \t]*/.exec(line.slice(label.length))[0].length;
                                found.push(PM.Decoration.inline(offset, offset + labelEnd,
                                    {'class': 'pv-email-label' + (subject ? ' pv-email-subject-label' : '')}));
                                if (subject) {
                                    found.push(PM.Decoration.inline(offset + labelEnd, offset + line.length,
                                        {'class': 'pv-email-subject'}));
                                }
                                offset += line.length + 1;
                            });
                        }
                    }
                    return !node.isTextblock;
                });
                return found.length ? PM.DecorationSet.create(doc, found) : PM.DecorationSet.empty;
            }
            return new PM.Plugin({
                state: {
                    init: function(_config, state) { return find(state.doc); },
                    apply: function(tr, set) { return tr.docChanged ? find(tr.doc) : set; }
                },
                props: {
                    decorations: function(state) { return this.getState(state); },
                    handleKeyDown: function(view, event) {
                        if (event.key !== 'Enter' || !event.shiftKey || event.metaKey || event.ctrlKey
                            || event.altKey || !view.editable) return false;
                        var $from = view.state.selection.$from;
                        if ($from.parent.type.name !== 'paragraph') return false;
                        for (var depth = $from.depth - 1; depth > 0; depth--) {
                            var node = $from.node(depth);
                            if (node.type.name !== 'callout') continue;
                            if (node.attrs.type.toLowerCase() !== 'email') return false;
                            var hardBreak = view.state.schema.nodes.hard_break.create();
                            view.dispatch(view.state.tr.replaceSelectionWith(hardBreak).scrollIntoView());
                            return true;
                        }
                        return false;
                    }
                }
            });
        }

        window.insertEmailCallout = function() {
            var view = activeEditableProseView();
            if (!view || !window._PM) return;
            var PM = window._PM;
            var state = view.state;
            var selection = state.selection;
            var range = selection.$from.blockRange(selection.$to, function(parent) {
                return parent === state.doc;
            });
            if (!range) return;
            var paragraph = state.schema.nodes.paragraph;
            var hardBreak = state.schema.nodes.hard_break.create();
            var header = paragraph.create(null, [state.schema.text('Subject: '), hardBreak,
                state.schema.text('From: '), hardBreak, state.schema.text('To: ')]);
            var content = selection.empty ? PM.Fragment.from(paragraph.create())
                : state.doc.slice(range.start, range.end).content;
            var email = state.schema.nodes.callout.createChecked({type: 'email'}, PM.Fragment.fromArray([
                state.schema.nodes.callout_title.create(), header
            ]).append(content));
            var from = range.start, to = range.end;
            var block = state.doc.maybeChild(range.startIndex);
            if (selection.empty && block && (block.type !== paragraph || block.content.size)) {
                if (selection.from === from + 1) to = from;
                else from = to;
            }
            var tr = state.tr.replaceWith(from, to, email);
            tr.setSelection(PM.TextSelection.create(tr.doc, from + 4 + 'Subject: '.length));
            view.dispatch(tr.scrollIntoView());
            view.focus();
            if (window.refreshSelectionPillAfterFormat) window.refreshSelectionPillAfterFormat();
        };

        // Wraps the selected blocks in a callout of *type*, or lifts the
        // blocks out of the callout the caret is in. The caret goes to the
        // title line, where a title can be typed.
        window.toggleCallout = function(type) {
            var view = typeof activeEditableProseView === 'function'
                ? activeEditableProseView()
                : (typeof _pmView !== 'undefined' && _pmView && _pmView.editable ? _pmView : null);
            if (!view || !window._PM) return;
            var PM = window._PM;
            var state = view.state;
            var calloutType = state.schema.nodes.callout;
            if (!calloutType) return;
            var $from = state.selection.$from;
            for (var depth = $from.depth; depth > 0; depth--) {
                if ($from.node(depth).type === calloutType) {
                    unwrapCallout(PM, $from.before(depth), view);
                    view.focus();
                    if (window.refreshSelectionPillAfterFormat) window.refreshSelectionPillAfterFormat();
                    return;
                }
            }
            var range = $from.blockRange(state.selection.$to);
            if (!range) return;
            var title = state.schema.nodes.callout_title.create();
            var content = state.doc.slice(range.start, range.end).content;
            var node = calloutType.createChecked({type: type || 'note', fold: ''}, PM.Fragment.from(title).append(content));
            var tr = state.tr.replaceWith(range.start, range.end, node);
            tr.setSelection(PM.TextSelection.create(tr.doc, range.start + 2));
            view.dispatch(tr.scrollIntoView());
            view.focus();
            if (window.refreshSelectionPillAfterFormat) window.refreshSelectionPillAfterFormat();
        };

        // Replaces the callout at *pos* with its blocks, its title (if any)
        // becoming the first paragraph.
        function unwrapCallout(PM, pos, targetView) {
            var view = targetView || _pmView;
            var state = view.state;
            var node = state.doc.nodeAt(pos);
            var blocks = [];
            node.forEach(function(child) {
                if (child.type.name !== 'callout_title') blocks.push(child);
                else if (child.content.size) blocks.push(state.schema.nodes.paragraph.create(null, child.content));
            });
            var tr = state.tr.replaceWith(pos, pos + node.nodeSize, blocks);
            tr.setSelection(PM.TextSelection.near(tr.doc.resolve(Math.min(pos + 1, tr.doc.content.size))));
            view.dispatch(tr.scrollIntoView());
        }
