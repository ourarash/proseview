// A rich editing surface backed by the existing Markdown input. Keeping that
// value and selection API lets mentions, queued messages and drafts share it.
function chatInputHasFocus(input) {
    return !!input && (document.activeElement === input ||
        !!(input._chatRich && input._chatRich.surface.contains(document.activeElement)));
}
function focusChatInput(input, options) {
    if (!input) return;
    if (input._chatRich) input._chatRich.focus(options);
    else input.focus(options);
}
function chatInputReady(input) {
    if (!input || !input._chatRich) return true;
    if (input.maxLength > 0 && input.value.length > input.maxLength) {
        input._chatRich.status.hidden = false;
        input._chatRich.status.textContent = 'This message is too long. Shorten it before sending.';
        return false;
    }
    if (!input._chatRich.pending()) return true;
    input._chatRich.status.hidden = false;
    return false;
}
function wireChatRichInput(input) {
    if (!input || input._chatRich || !window._PM) return;
    var PM = window._PM, wrap = input.parentElement;
    var valueProperty = Object.getOwnPropertyDescriptor(input, 'value') ||
        Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value');
    var startProperty = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'selectionStart');
    var endProperty = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'selectionEnd');
    var nativeRange = input.setSelectionRange.bind(input), nativeReplace = input.setRangeText.bind(input);
    var surface = document.createElement('div'), toolbar = document.createElement('div'), status = document.createElement('div');
    surface.className = 'chat-rich-surface';
    toolbar.className = 'chat-format-toolbar'; toolbar.setAttribute('role', 'toolbar'); toolbar.setAttribute('aria-label', 'Format message');
    status.className = 'chat-input-status'; status.setAttribute('role', 'status'); status.hidden = true;
    input.setAttribute('aria-hidden', 'true'); input.tabIndex = -1;
    wrap.classList.add('chat-input-rich');
    wrap.append(surface, toolbar, status);
    var grip = document.createElement('span'); grip.className = 'chat-native-grip'; grip.setAttribute('aria-hidden', 'true'); wrap.appendChild(grip);
    var previous = input._chatRichSnapshot;
    if (previous && previous.value !== valueProperty.get.call(input)) previous = null;
    var shared = previous ? previous.shared : {uploads: new Map(), finished: new Map(), tokenIndex: 0};
    var editing = false, view, uploads = shared.uploads, growFrame = 0;
    var marker = '\uE000CHAT_CARET\uE001';
    var schema = previous ? previous.state.schema : new PM.Schema({nodes: PM.mdSchema.spec.nodes, marks: PM.mdSchema.spec.marks.update('link',
        Object.assign({}, PM.mdSchema.spec.marks.get('link'), {
            toDOM: function(mark) { return ['span', {class: 'chat-rich-link', title: mark.attrs.href}, 0]; }
        }))});
    var tokenizer = new PM.defaultMarkdownParser.tokenizer.constructor('commonmark', {html: false});
    var parser = new PM.MarkdownParser(schema, tokenizer, PM.defaultMarkdownParser.tokens);
    function parseMarkdown(text) {
        text = String(text || '');
        if (!/[ \t]$/.test(text) || /^\s*(?:```|~~~)/.test(text.split('\n').pop())) return parser.parse(text);
        // Markdown parsers trim trailing spaces, but the space after a mention
        // or a word is still being edited and must keep its caret position.
        var doc = parser.parse(text + marker), position = null;
        doc.descendants(function(node, pos) { if (node.isText && node.text.indexOf(marker) >= 0) position = pos + node.text.indexOf(marker); });
        return position === null ? doc : PM.EditorState.create({schema: schema, doc: doc}).tr.delete(position, position + marker.length).doc;
    }
    var serializer = new PM.MarkdownSerializer(Object.assign({}, PM.defaultMarkdownSerializer.nodes, {
        image: function(state, node) {
            if (/^(?:upload|failed):/.test(node.attrs.src)) return;
            PM.defaultMarkdownSerializer.nodes.image(state, node);
        }
    }), PM.defaultMarkdownSerializer.marks);
    function markdown(doc) { return serializer.serialize(doc || view.state.doc); }
    function markdownOffset(pos) {
        var doc = view.state.doc, resolved = doc.resolve(pos);
        var tr = view.state.tr.insert(pos, schema.text(marker, resolved.marks()));
        return Math.min(markdown(doc).length, Math.max(0, markdown(tr.doc).indexOf(marker)));
    }
    function documentOffset(text, offset) {
        var marked = parser.parse(text.slice(0, offset) + marker + text.slice(offset)), position = 1;
        marked.descendants(function(node, pos) {
            if (node.isText && node.text.indexOf(marker) >= 0) position = pos + node.text.indexOf(marker);
        });
        return Math.min(view.state.doc.content.size, Math.max(0, position));
    }
    function setSelection(start, end) {
        var text = valueProperty.get.call(input);
        var from = documentOffset(text, Math.max(0, Math.min(text.length, Number(start) || 0)));
        var to = documentOffset(text, Math.max(0, Math.min(text.length, Number(end) || 0)));
        if (from === view.state.selection.from && to === view.state.selection.to) return;
        view.dispatch(view.state.tr.setSelection(PM.TextSelection.between(view.state.doc.resolve(from), view.state.doc.resolve(to))));
    }
    function pending() {
        var found = false;
        view.state.doc.descendants(function(node) { if (node.type.name === 'image' && /^(?:upload|failed):/.test(node.attrs.src)) found = true; });
        return found;
    }
    function syncAttributes() {
        var dom = view.dom;
        dom.setAttribute('role', 'textbox'); dom.setAttribute('aria-multiline', 'true');
        dom.setAttribute('aria-label', input.getAttribute('aria-label') ||
            (input.labels && input.labels[0] ? input.labels[0].textContent :
                (input.id === 'groupInput' ? 'Message the group' : (input.id === 'btwInput' ? 'Ask or follow up in this side question' : 'Chat message'))));
        ['aria-describedby', 'aria-controls', 'aria-expanded', 'aria-autocomplete'].forEach(function(name) {
            if (input.hasAttribute(name)) dom.setAttribute(name, input.getAttribute(name));
            else dom.removeAttribute(name);
        });
        dom.dataset.placeholder = input.placeholder || 'Message…';
        view.setProps({editable: function() { return !input.disabled; }});
    }
    function syncState() {
        surface.classList.toggle('is-empty', view.state.doc.childCount === 1 && !view.state.doc.firstChild.content.size);
        var busy = false;
        view.state.doc.descendants(function(node) { if (node.type.name === 'image' && /^upload:/.test(node.attrs.src)) busy = true; });
        status.hidden = !pending();
        if (busy) status.textContent = 'Adding image…';
        else if (pending()) status.textContent = 'Image upload failed. Paste it again or remove it.';
        toolbar.querySelectorAll('[data-mark]').forEach(function(button) {
            var mark = schema.marks[button.dataset.mark], selection = view.state.selection;
            button.setAttribute('aria-pressed', String(selection.empty
                ? mark.isInSet(view.state.storedMarks || selection.$from.marks()) !== undefined
                : view.state.doc.rangeHasMark(selection.from, selection.to, mark)));
        });
    }
    function emitInput() {
        editing = true;
        valueProperty.set.call(input, markdown());
        nativeRange(markdownOffset(view.state.selection.from), markdownOffset(view.state.selection.to));
        input.dispatchEvent(new Event('input', {bubbles: true}));
        editing = false;
        scheduleGrow();
    }
    function updateFromInput() {
        if (editing) return;
        var next = parseMarkdown(valueProperty.get.call(input));
        if (next.eq(view.state.doc)) return;
        view.updateState(PM.EditorState.create({schema: schema, doc: next, plugins: plugins}));
        syncState();
        scheduleGrow();
    }
    function scheduleGrow() {
        if (!growFrame) growFrame = requestAnimationFrame(grow);
    }
    function grow() {
        growFrame = 0;
        if (!input.isConnected || !input.clientWidth || input._chatResizing) return;
        // An inline height different from our last automatic size belongs to
        // the writer's resize gesture, including a size restored from a draft.
        if (input.style.height && input.style.height !== input._chatAutoHeight) return;
        var style = getComputedStyle(input), box = getComputedStyle(surface), minimum = view.dom.style.minHeight;
        view.dom.style.minHeight = '0';
        var content = view.dom.scrollHeight;
        view.dom.style.minHeight = minimum;
        var height = content + parseFloat(box.paddingTop) + parseFloat(box.paddingBottom) +
            parseFloat(box.borderTopWidth) + parseFloat(box.borderBottomWidth) + 2;
        height = Math.max(parseFloat(style.minHeight) || 0, Math.min(parseFloat(style.maxHeight) || Infinity, height));
        if (Math.abs(height - parseFloat(style.height)) > 1) input._chatResizeTo(height, true);
    }
    function toggleList(type) {
        return function(state, dispatch) {
            var list = schema.nodes[type], $from = state.selection.$from;
            for (var depth = $from.depth; depth > 0; depth--) {
                var node = $from.node(depth);
                if (node.type === list) return PM.liftListItem(schema.nodes.list_item)(state, dispatch);
                if (node.type === schema.nodes.bullet_list || node.type === schema.nodes.ordered_list) {
                    if (dispatch) dispatch(state.tr.setNodeMarkup($from.before(depth), list));
                    return true;
                }
            }
            return PM.wrapInList(list)(state, dispatch);
        };
    }
    function addButton(label, text, command, mark) {
        var button = document.createElement('button');
        button.type = 'button'; button.className = 'chat-format-button'; button.textContent = text;
        button.title = label; button.setAttribute('aria-label', label);
        if (mark) { button.dataset.mark = mark; button.setAttribute('aria-pressed', 'false'); }
        button.addEventListener('mousedown', function(event) { event.preventDefault(); });
        button.onclick = function() { command(view.state, view.dispatch, view); view.focus(); syncState(); };
        toolbar.appendChild(button);
    }
    function markRule(pattern, mark) {
        return new PM.InputRule(pattern, function(state, match, start, end) {
            var from = start + match[0].indexOf(match[1]), length = match[2].length;
            return state.tr.delete(from + match[1].length + length, end)
                .delete(from, from + match[1].length).addMark(from, from + length, mark.create()).removeStoredMark(mark);
        });
    }
    var plugins = [
        PM.history(),
        new PM.Plugin({props: {decorations: function(state) {
            var decorations = [];
            state.doc.descendants(function(node, pos) {
                if (!node.isText) return;
                var group = input.id === 'groupInput';
                var ranges = chatMentionRanges(node.text, group ? _groupMentionOptions() : [])
                    .concat(group ? groupSkillMentionRanges(node.text) : discussSkillRanges(node.text));
                ranges.forEach(function(range) {
                    decorations.push(PM.Decoration.inline(pos + range.start, pos + range.end, {class: 'discuss-mention'}));
                });
            });
            return PM.DecorationSet.create(state.doc, decorations);
        }}}),
        PM.inputRules({rules: [
            markRule(/(?:^|\s)(\*\*)([^*]+)\*\*$/, schema.marks.strong),
            markRule(/(?:^|\s)(\*)([^*]+)\*$/, schema.marks.em),
            PM.wrappingInputRule(/^\s*>\s$/, schema.nodes.blockquote),
            PM.wrappingInputRule(/^\s*([-+*])\s$/, schema.nodes.bullet_list, {tight: true}),
            PM.wrappingInputRule(/^(\d+)\.\s$/, schema.nodes.ordered_list, function(match) { return {order: +match[1], tight: true}; })
        ]}),
        PM.keymap({
            'Mod-b': PM.toggleMark(schema.marks.strong), 'Mod-i': PM.toggleMark(schema.marks.em),
            'Mod-e': PM.toggleMark(schema.marks.code), 'Mod-z': PM.undo, 'Mod-y': PM.redo, 'Mod-Shift-z': PM.redo,
            'Shift-Enter': PM.chainCommands(PM.splitListItem(schema.nodes.list_item), PM.baseKeymap.Enter)
        }),
        PM.keymap(PM.baseKeymap)
    ];
    view = new PM.EditorView(surface, {
        state: previous ? previous.state.reconfigure({plugins: plugins}) : PM.EditorState.create({schema: schema, doc: parseMarkdown(valueProperty.get.call(input)), plugins: plugins}),
        attributes: {class: 'chat-rich-content', spellcheck: 'true'},
        dispatchTransaction: function(transaction) {
            view.updateState(view.state.apply(transaction));
            syncState();
            if (transaction.docChanged) emitInput();
            else if (view.hasFocus()) nativeRange(markdownOffset(view.state.selection.from), markdownOffset(view.state.selection.to));
        },
        handleDOMEvents: {
            keydown: function(editor, event) {
                event.stopPropagation();
                if (event.isComposing) return false;
                // Formatting and undo belong to this editor. Chat shortcuts,
                // mentions and sending keep their existing handlers.
                if ((event.metaKey || event.ctrlKey) && ['b', 'i', 'e', 'z', 'y'].indexOf(event.key.toLowerCase()) >= 0) return false;
                if (event.key === 'Enter' && event.shiftKey) return false;
                var forwarded = new KeyboardEvent('keydown', {key: event.key, code: event.code,
                    ctrlKey: event.ctrlKey, metaKey: event.metaKey, altKey: event.altKey, shiftKey: event.shiftKey,
                    bubbles: true, cancelable: true});
                if (!input.dispatchEvent(forwarded)) { event.preventDefault(); return true; }
                return false;
            },
            keyup: function(editor, event) {
                event.stopPropagation();
                input.dispatchEvent(new KeyboardEvent('keyup', {key: event.key, code: event.code, bubbles: true}));
                return false;
            },
            click: function(editor, event) {
                event.stopPropagation();
                input.dispatchEvent(new MouseEvent('click', {bubbles: true}));
                return false;
            },
            blur: function() { input.dispatchEvent(new Event('blur')); return false; },
            compositionstart: function() { input.dispatchEvent(new CompositionEvent('compositionstart')); return false; },
            compositionend: function() { input.dispatchEvent(new CompositionEvent('compositionend')); return false; }
        },
        handlePaste: function(editor, event) {
            var files = Array.from(event.clipboardData && event.clipboardData.files || []).filter(function(file) { return /^image\//.test(file.type); });
            if (!files.length) return false;
            event.preventDefault(); pasteImages(files); return true;
        },
        clipboardTextParser: function(text) { return new PM.Slice(parser.parse(text).content, 0, 0); },
        nodeViews: {image: imageView}
    });
    Object.defineProperty(input, 'value', {
        configurable: true, get: function() { return valueProperty.get.call(input); },
        set: function(value) { valueProperty.set.call(input, value); updateFromInput(); }
    });
    ['selectionStart', 'selectionEnd'].forEach(function(name) {
        var property = name === 'selectionStart' ? startProperty : endProperty;
        Object.defineProperty(input, name, {configurable: true,
            get: function() { return chatInputHasFocus(input) && document.activeElement !== input
                ? markdownOffset(name === 'selectionStart' ? view.state.selection.from : view.state.selection.to) : property.get.call(input); },
            set: function(value) { property.set.call(input, value); setSelection(startProperty.get.call(input), endProperty.get.call(input)); }});
    });
    input.setSelectionRange = function(start, end, direction) { nativeRange(start, end, direction); setSelection(start, end); };
    input.setRangeText = function(text, start, end, mode) {
        if (arguments.length === 1) nativeReplace(text);
        else nativeReplace(text, start, end, mode);
        updateFromInput();
        setSelection(startProperty.get.call(input), endProperty.get.call(input));
    };
    input.addEventListener('input', updateFromInput);
    input.addEventListener('pointerup', function() { if (document.activeElement === input) focusChatInput(input); });
    input._chatRich = {
        surface: surface, status: status, pending: pending,
        snapshot: function() { return {state: view.state, shared: shared, value: valueProperty.get.call(input)}; },
        visualBoundary: function(edge) {
            var state = view.state, caret = view.coordsAtPos(state.selection.head);
            var boundary = view.coordsAtPos(edge === 'first' ? PM.Selection.atStart(state.doc).from : PM.Selection.atEnd(state.doc).to);
            return edge === 'first' ? caret.top <= boundary.top + 1 : caret.bottom >= boundary.bottom - 1;
        },
        focus: function(options) {
            setSelection(startProperty.get.call(input), endProperty.get.call(input));
            view.dom.focus(options || {preventScroll: true});
            if (!options || !options.preventScroll) view.dispatch(view.state.tr.scrollIntoView());
        },
        destroy: function() {
            view.destroy(); sizeObserver.disconnect(); attributeObserver.disconnect();
            cancelAnimationFrame(growFrame);
        }
    };
    shared.update = function(token, src) {
        if (!input.isConnected) return;
        var position = null, attrs;
        view.state.doc.descendants(function(node, pos) {
            if (node.type.name === 'image' && node.attrs.src === token) { position = pos; attrs = node.attrs; }
        });
        if (position !== null) view.dispatch(view.state.tr.setNodeMarkup(position, null, Object.assign({}, attrs, {src: src})));
        shared.finished.delete(token);
    };
    queueMicrotask(function() { shared.finished.forEach(function(src, token) { shared.update(token, src); }); });
    addButton('Bold (⌘/Ctrl+B)', 'B', PM.toggleMark(schema.marks.strong), 'strong');
    addButton('Italic (⌘/Ctrl+I)', 'I', PM.toggleMark(schema.marks.em), 'em');
    addButton('Bulleted list', '•', toggleList('bullet_list'));
    addButton('Numbered list', '1.', toggleList('ordered_list'));
    addButton('Quote', '“', PM.wrapIn(schema.nodes.blockquote));
    addButton('Code (⌘/Ctrl+E)', '</>', PM.toggleMark(schema.marks.code), 'code');
    var choose = document.createElement('input'); choose.type = 'file'; choose.accept = 'image/png,image/jpeg,image/gif,image/webp'; choose.multiple = true; choose.hidden = true;
    choose.onchange = function() { pasteImages(Array.from(choose.files)); choose.value = ''; };
    toolbar.appendChild(choose);
    addButton('Attach images', '▧', function() { choose.click(); return true; });
    function imageView(node, editor, getPos) {
        var container = document.createElement('span'); container.className = 'chat-prompt-image'; container.contentEditable = 'false';
        var upload = uploads.get(node.attrs.src), image = document.createElement('img');
        var managed = /^\/api\/discuss\/chat-images\/[a-f0-9]{32}\.(png|jpg|webp|gif)$/.test(node.attrs.src);
        if (managed || upload) { image.src = managed ? node.attrs.src : upload.url; image.alt = node.attrs.alt || 'Pasted image'; container.appendChild(image); }
        else container.appendChild(document.createTextNode(node.attrs.alt || 'Image'));
        var remove = document.createElement('button'); remove.type = 'button'; remove.textContent = '×'; remove.setAttribute('aria-label', 'Remove image');
        remove.onmousedown = function(event) { event.preventDefault(); };
        remove.onclick = function() { var pos = getPos(); if (typeof pos === 'number') editor.dispatch(editor.state.tr.delete(pos, pos + node.nodeSize)); editor.focus(); };
        container.appendChild(remove);
        return {dom: container, stopEvent: function(event) { return remove.contains(event.target); }};
    }
    async function pasteImages(files) {
        var count = 0; view.state.doc.descendants(function(node) { if (node.type.name === 'image') count++; });
        if (count + files.length > 8) { status.hidden = false; status.textContent = 'Attach up to 8 images per message.'; return; }
        for (var file of files) {
            if (!/^image\/(?:png|jpeg|gif|webp)$/.test(file.type)) { status.hidden = false; status.textContent = 'Paste a PNG, JPEG, GIF, or WebP image.'; continue; }
            if (file.size > 5 * 1024 * 1024) { status.hidden = false; status.textContent = 'Images must be 5 MB or smaller.'; continue; }
            var token = 'upload:' + (++shared.tokenIndex);
            uploads.set(token, {url: URL.createObjectURL(file)});
            view.dispatch(view.state.tr.replaceSelectionWith(schema.nodes.image.create({src: token, alt: file.name || 'Pasted image'})).scrollIntoView());
            (async function(file, token) {
                try {
                    var data = await new Promise(function(resolve, reject) {
                        var reader = new FileReader(); reader.onload = function() { resolve(String(reader.result).split(',')[1]); }; reader.onerror = reject; reader.readAsDataURL(file);
                    });
                    var response = await discussApi('/api/discuss/chat-images', {name: file.name || 'Pasted image', data: data});
                    shared.finished.set(token, response.image.url);
                    shared.update(token, response.image.url);
                } catch (error) {
                    shared.finished.set(token, 'failed:' + token);
                    shared.update(token, 'failed:' + token);
                } finally {
                    var item = uploads.get(token); if (item) URL.revokeObjectURL(item.url); uploads.delete(token);
                }
            })(file, token);
        }
        view.focus();
    }
    var sizeObserver = new ResizeObserver(function() {
        if (!input.isConnected) return;
        wrap.style.setProperty('--chat-input-h', getComputedStyle(input).height);
        scheduleGrow();
    });
    sizeObserver.observe(input);
    var attributeObserver = new MutationObserver(syncAttributes);
    attributeObserver.observe(input, {attributes: true, attributeFilter: ['placeholder', 'disabled', 'aria-label', 'aria-describedby', 'aria-controls', 'aria-expanded', 'aria-autocomplete']});
    syncAttributes(); syncState();
    surface.addEventListener('load', scheduleGrow, true);
    scheduleGrow();
    if (previous) emitInput();
}
window.addEventListener('proseview:editor-ready', function() {
    ['discussInput', 'btwInput', 'groupInput'].forEach(function(id) { wireChatRichInput(document.getElementById(id)); });
});
