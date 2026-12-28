        // Footnotes: [^label] in the text, [^label]: note below it.
        //
        // The rules of proseview/footnotes.py, which the exports use;
        // tests/test_footnote_editor.py runs both on one set of cases. In
        // the editor a reference is a small number and a note stays where
        // it was written, as a block marked with its number, so a save
        // writes the file back as it was. Numbers follow the order the notes
        // are first referred to, as in the book.

        var FOOTNOTE_DEF_RE = /^\[\^([^\]\s]+)\]:/;
        var FOOTNOTE_REF_RE = /^\[\^([^\]\s]+)\]/;

        // Adds the footnote rules to a markdown-it instance, once. With
        // anyLabel, a reference needs no definition: the editor keeps one
        // whose note was deleted, and a passage parsed on its own (an AI
        // proposal) keeps references to notes elsewhere in the scene.
        function footnotePlugin(md, options) {
            if (md.__proseviewFootnotes) return md;
            md.__proseviewFootnotes = {anyLabel: !!(options && options.anyLabel)};
            md.block.ruler.before('reference', 'footnote_def', footnoteDefRule, {alt: ['paragraph', 'reference']});
            md.inline.ruler.after('image', 'footnote_ref', footnoteRefRule);
            return md;
        }

        function _footnoteLabels(env) {
            if (!env.footnoteLabels) env.footnoteLabels = {};
            return env.footnoteLabels;
        }

        function footnoteDefRule(state, startLine, endLine, silent) {
            var start = state.bMarks[startLine] + state.tShift[startLine];
            var max = state.eMarks[startLine];
            if (state.sCount[startLine] - state.blkIndent >= 4) return false;
            var match = FOOTNOTE_DEF_RE.exec(state.src.slice(start, max));
            if (!match) return false;
            if (silent) return true;
            var label = match[1];
            _footnoteLabels(state.env)[label] = true;
            var pos = start + match[0].length;

            var token = state.push('footnote_def_open', '', 1);
            token.meta = {label: label};
            token.map = [startLine, startLine];

            var oldBMark = state.bMarks[startLine], oldTShift = state.tShift[startLine];
            var oldSCount = state.sCount[startLine], oldParent = state.parentType;
            var afterColon = pos;
            var initial = state.sCount[startLine] + pos - (state.bMarks[startLine] + state.tShift[startLine]);
            var offset = initial;
            while (pos < max) {
                var ch = state.src.charCodeAt(pos);
                if (ch === 0x09) offset += 4 - offset % 4;
                else if (ch === 0x20) offset++;
                else break;
                pos++;
            }
            state.tShift[startLine] = pos - afterColon;
            state.sCount[startLine] = offset - initial;
            state.bMarks[startLine] = afterColon;
            state.blkIndent += 4;
            state.parentType = 'footnote';
            if (state.sCount[startLine] < state.blkIndent) state.sCount[startLine] += state.blkIndent;

            state.md.block.tokenize(state, startLine, endLine, true);

            state.parentType = oldParent;
            state.blkIndent -= 4;
            state.tShift[startLine] = oldTShift;
            state.sCount[startLine] = oldSCount;
            state.bMarks[startLine] = oldBMark;
            token.map = [startLine, state.line];
            state.push('footnote_def_close', '', -1);
            return true;
        }

        function footnoteRefRule(state, silent) {
            if (state.src.charCodeAt(state.pos) !== 0x5B || state.src.charCodeAt(state.pos + 1) !== 0x5E) return false;
            var match = FOOTNOTE_REF_RE.exec(state.src.slice(state.pos, state.posMax));
            if (!match) return false;
            var any = state.md.__proseviewFootnotes && state.md.__proseviewFootnotes.anyLabel;
            if (!any && !_footnoteLabels(state.env)[match[1]]) return false;
            if (!silent) {
                var token = state.push('footnote_ref', '', 0);
                token.meta = {label: match[1]};
                token.content = match[0];
            }
            state.pos += match[0].length;
            return true;
        }

        // ProseMirror: a reference is a small number in the line; a note is
        // a block of paragraphs. The numbers come from buildFootnotePlugin.
        var footnoteRefNodeSpec = {
            attrs: {label: {default: '1'}},
            inline: true,
            group: 'inline',
            atom: true,
            selectable: true,
            parseDOM: [{tag: 'sup.pv-footnote-ref', getAttrs: function(dom) {
                return {label: dom.getAttribute('data-label') || '1'};
            }}],
            toDOM: function(node) {
                return ['sup', {'class': 'pv-footnote-ref', 'data-label': node.attrs.label}];
            }
        };

        var footnoteDefNodeSpec = {
            attrs: {label: {default: '1'}},
            content: 'block+',
            group: 'block',
            defining: true,
            createGapCursor: true,
            parseDOM: [{tag: 'div.pv-footnote-def', getAttrs: function(dom) {
                return {label: dom.getAttribute('data-label') || '1'};
            }}],
            toDOM: function(node) {
                return ['div', {'class': 'pv-footnote-def', 'data-label': node.attrs.label}, 0];
            }
        };

        var footnoteParserTokens = {
            footnote_ref: {node: 'footnote_ref', getAttrs: function(tok) { return {label: tok.meta.label}; }},
            footnote_def: {block: 'footnote_def', getAttrs: function(tok) { return {label: tok.meta.label}; }}
        };

        // "[^label]: " before the note's first line, four spaces before the
        // lines after it, as GitHub and Pandoc write them.
        var footnoteSerializerNodes = {
            footnote_ref: function(state, node) {
                state.write('[^' + node.attrs.label + ']');
            },
            footnote_def: function(state, node) {
                state.wrapBlock('    ', '[^' + node.attrs.label + ']: ', node, function() { state.renderContent(node); });
            }
        };

        // Each label's number, in the order the text first refers to it,
        // and each note's text, for the reference's tooltip.
        function footnoteNumbers(doc) {
            var numbers = {}, notes = {}, next = 1;
            doc.descendants(function(node) {
                if (node.type.name === 'footnote_ref' && !numbers[node.attrs.label]) numbers[node.attrs.label] = next++;
                if (node.type.name === 'footnote_def' && !(node.attrs.label in notes)) {
                    var parts = [];
                    node.forEach(function(block) { parts.push(block.textContent); });
                    notes[node.attrs.label] = parts.join(' ');
                }
            });
            return {numbers: numbers, notes: notes};
        }

        // Puts each reference's number on it and each note's number beside
        // the note, recounted once per change to the document. A click on a
        // number goes to the note; a click on a note's number goes back to
        // where it is first referred to.
        function buildFootnotePlugin(PM) {
            function find(doc) {
                var found = [];
                var info = footnoteNumbers(doc);
                doc.descendants(function(node, pos) {
                    var name = node.type.name;
                    if (name !== 'footnote_ref' && name !== 'footnote_def') return true;
                    var n = info.numbers[node.attrs.label];
                    var attrs = {};
                    if (name === 'footnote_ref') {
                        var note = info.notes[node.attrs.label];
                        attrs['data-n'] = n ? String(n) : '?';
                        attrs.title = note === undefined ? 'No note [^' + node.attrs.label + ']: below this reference yet'
                            : (note.length > 240 ? note.slice(0, 239) + '…' : note);
                        if (note === undefined) attrs['class'] = 'is-missing';
                    } else {
                        if (n) attrs['data-n'] = String(n);
                        else attrs['class'] = 'is-unused';
                        attrs.title = n ? 'Note ' + n + ': click its number to go back to the text' : 'Nothing in the text refers to [^' + node.attrs.label + '], so it will not print';
                    }
                    found.push(PM.Decoration.node(pos, pos + node.nodeSize, attrs));
                    return true;
                });
                return found.length ? PM.DecorationSet.create(doc, found) : PM.DecorationSet.empty;
            }
            function goTo(view, wanted) {
                var target = null;
                view.state.doc.descendants(function(node, pos) {
                    if (target !== null) return false;
                    if (wanted(node)) { target = pos; return false; }
                    return true;
                });
                if (target === null) return false;
                var dom = view.nodeDOM(target);
                if (dom && dom.scrollIntoView) dom.scrollIntoView({block: 'center', behavior: 'smooth'});
                if (dom && dom.classList) {
                    dom.classList.remove('para-flash');
                    void dom.offsetWidth;
                    dom.classList.add('para-flash');
                }
                return true;
            }
            return new PM.Plugin({
                state: {
                    init: function(_config, state) { return find(state.doc); },
                    apply: function(tr, set) { return tr.docChanged ? find(tr.doc) : set; }
                },
                props: {
                    decorations: function(state) { return this.getState(state); },
                    handleTextInput: function(view, from, to, text) {
                        return footnoteTextInput(view, from, to, text);
                    },
                    // On the DOM click, so it works while reading as well as editing.
                    handleDOMEvents: {
                        click: function(view, event) {
                            var target = event.target;
                            if (!target || !target.closest || event.button !== 0) return false;
                            var ref = target.closest('.pv-footnote-ref');
                            var def = target.classList && target.classList.contains('pv-footnote-def') ? target : null;
                            var el = ref || def;
                            if (!el || !view.dom.contains(el)) return false;
                            var label = el.getAttribute('data-label');
                            var want = ref ? 'footnote_def' : 'footnote_ref';
                            var moved = goTo(view, function(n) { return n.type.name === want && n.attrs.label === label; });
                            if (moved) event.preventDefault();
                            return moved;
                        }
                    }
                }
            });
        }

        // Typing the Markdown makes a footnote, as the stock serializer would
        // otherwise save "[^1]" escaped as "\[^1\]": the "]" of "[^label]"
        // makes a reference, and the space after "[^label]:" at the start
        // of a paragraph makes the paragraph that label's note.
        function footnoteTextInput(view, from, to, text) {
            var state = view.state;
            var schema = state.schema;
            if (!schema.nodes.footnote_ref || !window._PM) return false;
            var $from = state.doc.resolve(from);
            if (!$from.parent.inlineContent || $from.parent.type.spec.code || $from.sameParent(state.doc.resolve(to)) === false) return false;
            if (schema.marks.code && schema.marks.code.isInSet($from.marks())) return false;
            var before = $from.parent.textBetween(0, $from.parentOffset, null, '\ufffc');
            var full = before + text;
            var isDef = $from.depth === 1 && $from.parent.type === schema.nodes.paragraph;
            var def = isDef ? /^\[\^([^\]\s\ufffc]+)\]: /.exec(full) : null;
            if (def && def[0].length <= before.length) def = null;  // the paragraph was a note already
            var ref = !def && /\]$/.test(text) ? /\[\^([^\]\s\ufffc]+)\]$/.exec(full) : null;
            if (!def && !ref) return false;
            var tr = state.tr.insertText(text, from, to);
            var end = from + text.length;
            if (ref) {
                tr.replaceWith(end - ref[0].length, end, schema.nodes.footnote_ref.create({label: ref[1]}));
            } else {
                var at = $from.before(1);
                var para = tr.doc.nodeAt(at);
                var note = schema.nodes.footnote_def.create({label: def[1]},
                    schema.nodes.paragraph.create(para.attrs, para.content.cut(def[0].length)));
                tr.replaceWith(at, at + para.nodeSize, note);
                var caret = at + 2 + Math.max(0, $from.parentOffset + text.length - def[0].length);
                tr.setSelection(window._PM.TextSelection.create(tr.doc, Math.min(caret, tr.doc.content.size)));
            }
            view.dispatch(tr.scrollIntoView());
            return true;
        }

        // A label no note in *doc* uses yet: the next number.
        function nextFootnoteLabel(doc) {
            var used = {}, top = 0;
            doc.descendants(function(node) {
                if (node.type.name === 'footnote_ref' || node.type.name === 'footnote_def') {
                    used[node.attrs.label] = true;
                    if (/^\d+$/.test(node.attrs.label)) top = Math.max(top, parseInt(node.attrs.label, 10));
                }
            });
            var n = top + 1;
            while (used[String(n)]) n++;
            return String(n);
        }

        // Adds a footnote where the caret is (after the selection, if any):
        // the number in the text, and an empty note after the paragraph,
        // where the caret goes so the note can be typed at once.
        window.insertFootnote = function() {
            var view = typeof activeEditableProseView === 'function'
                ? activeEditableProseView()
                : (typeof _pmView !== 'undefined' && _pmView && _pmView.editable ? _pmView : null);
            if (!view || !window._PM || !view.editable) return;
            var PM = window._PM;
            var state = view.state;
            var schema = state.schema;
            if (!schema.nodes.footnote_ref || !schema.nodes.footnote_def) return;
            var $to = state.selection.$to;
            if (!$to.parent.inlineContent || $to.depth < 1) return;
            // A note cannot hold a note (Word refuses them, and books avoid them).
            for (var d = $to.depth; d > 0; d--) if ($to.node(d).type === schema.nodes.footnote_def) return;
            var label = nextFootnoteLabel(state.doc);
            var tr = state.tr.insert($to.pos, schema.nodes.footnote_ref.create({label: label}));
            // After the top-level block that holds the caret (a paragraph, or
            // the quotation or list around it), so the note is a block of its own.
            var after = tr.mapping.map($to.after(1));
            var note = schema.nodes.footnote_def.create({label: label}, schema.nodes.paragraph.create());
            tr.insert(after, note);
            tr.setSelection(PM.TextSelection.create(tr.doc, after + 2));
            view.dispatch(tr.scrollIntoView());
            view.focus();
            if (window.refreshSelectionPillAfterFormat) window.refreshSelectionPillAfterFormat();
        };

        // -- The reader (the Book view): marked has no footnotes --------------

        // *markdown* with each note taken out, and the notes by label. A note
        // runs on over lines that follow it, and over lines indented by four
        // spaces after a blank line, as footnoteDefRule reads it. Fenced code
        // is left alone.
        function extractFootnoteDefinitions(markdown) {
            var lines = String(markdown || '').split('\n');
            var kept = [], notes = {}, order = [];
            var label = null, body = [], blank = false, fence = null;
            function finish() {
                if (label !== null && !(label in notes)) {
                    notes[label] = body.join('\n').replace(/\s+$/, '');
                    order.push(label);
                }
                label = null; body = []; blank = false;
            }
            lines.forEach(function(line) {
                if (label === null) {
                    var fenceMatch = /^ {0,3}(`{3,}|~{3,})/.exec(line);
                    if (fence) {
                        if (fenceMatch && fenceMatch[1][0] === fence[0] && fenceMatch[1].length >= fence.length) fence = null;
                        kept.push(line);
                        return;
                    }
                    if (fenceMatch) { fence = fenceMatch[1]; kept.push(line); return; }
                }
                var def = /^ {0,3}\[\^([^\]\s]+)\]:[ \t]?(.*)$/.exec(line);
                if (def) {
                    finish();
                    label = def[1];
                    body = [def[2]];
                    return;
                }
                if (label !== null) {
                    if (!line.trim()) { blank = true; body.push(''); return; }
                    if (/^(?: {4}|\t)/.test(line)) { body.push(line.replace(/^(?: {4}|\t)/, '')); blank = false; return; }
                    if (!blank && !/^ {0,3}(?:#{1,6}\s|>|[-*_](?:\s*[-*_]){2,}\s*$|```|~~~)/.test(line)) { body.push(line); return; }
                    finish();
                }
                kept.push(line);
            });
            finish();
            return {markdown: kept.join('\n'), notes: notes, order: order};
        }

        // Turns each [^label] in *root*'s text into a small linked number and
        // lists the notes after it, numbered as the book numbers them. Code
        // is left alone; a label with no note stays as typed.
        function renderFootnotesInto(root, extracted, ctx) {
            var notes = extracted.notes;
            if (ctx) ctx.footnoteCount = 0;
            if (!extracted.order.length) return;
            var prefix = 'fn-' + Math.random().toString(36).slice(2, 8);
            // The Book view counts on from the scene before, as the book does.
            var start = (ctx && ctx.footnoteStart) || 0;
            var numbers = {}, order = [], next = start + 1;
            var walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT, {
                acceptNode: function(node) {
                    return node.parentNode && node.parentNode.closest && node.parentNode.closest('code, pre')
                        ? NodeFilter.FILTER_REJECT : NodeFilter.FILTER_ACCEPT;
                }
            });
            var texts = [];
            while (walker.nextNode()) if (walker.currentNode.nodeValue.indexOf('[^') >= 0) texts.push(walker.currentNode);
            texts.forEach(function(textNode) {
                var value = textNode.nodeValue;
                var re = /\[\^([^\]\s]+)\]/g, last = 0, match, frag = null;
                while ((match = re.exec(value))) {
                    if (!(match[1] in notes)) continue;
                    frag = frag || document.createDocumentFragment();
                    frag.appendChild(document.createTextNode(value.slice(last, match.index)));
                    var label = match[1];
                    var first = !numbers[label];
                    if (first) { numbers[label] = next++; order.push(label); }
                    var sup = document.createElement('sup');
                    sup.className = 'pv-footnote-ref';
                    var link = document.createElement('a');
                    link.href = '#' + prefix + '-' + numbers[label];
                    if (first) link.id = prefix + 'ref-' + numbers[label];
                    link.textContent = String(numbers[label]);
                    link.title = notes[label].replace(/\s+/g, ' ').slice(0, 240);
                    link.setAttribute('aria-label', 'Note ' + numbers[label]);
                    sup.appendChild(link);
                    frag.appendChild(sup);
                    last = re.lastIndex;
                }
                if (!frag) return;
                frag.appendChild(document.createTextNode(value.slice(last)));
                textNode.parentNode.replaceChild(frag, textNode);
            });
            if (ctx) ctx.footnoteCount = order.length;
            if (!order.length) return;
            var noteCtx = Object.assign({}, ctx || {}, {footnotes: false});
            var list = document.createElement('ol');
            list.className = 'pv-footnotes';
            list.setAttribute('aria-label', 'Notes');
            order.forEach(function(label) {
                var item = document.createElement('li');
                item.id = prefix + '-' + numbers[label];
                item.value = numbers[label];
                renderSafeMarkdown(item, notes[label], noteCtx);
                var back = document.createElement('a');
                back.className = 'pv-footnote-back';
                back.href = '#' + prefix + 'ref-' + numbers[label];
                back.textContent = '↩';
                back.setAttribute('aria-label', 'Back to the text');
                (item.lastElementChild || item).appendChild(back);
                item.querySelectorAll('[id]').forEach(function(el) { if (el !== item) el.removeAttribute('id'); });
                list.appendChild(item);
            });
            root.appendChild(list);
            // In-page links scroll the reader, not the app's router.
            root.addEventListener('click', function(event) {
                var link = event.target.closest && event.target.closest('.pv-footnote-ref a, .pv-footnote-back');
                if (!link || !root.contains(link)) return;
                var target = document.getElementById(link.getAttribute('href').slice(1));
                if (!target) return;
                event.preventDefault();
                target.scrollIntoView({block: 'center', behavior: 'smooth'});
                target.classList.remove('para-flash');
                void target.offsetWidth;
                target.classList.add('para-flash');
            });
        }
