        // ── Shared ProseMirror core for scenes and notes ─────────────────────
        // One parser, tokenizer, serializer, keymap, input-rules builder, and
        // active-editor handle shared by 40-prose-editor.js, 69-file-edit.js,
        // 65-ai-proposals.js, and the formatting commands in 14-footnotes.js,
        // 14-callouts.js, and 60-selection.js.

        var _proseEditorPaths = typeof WeakMap === 'function' ? new WeakMap() : null;

        function proseEditorSetViewPath(view, path) {
            if (_proseEditorPaths && view && path) {
                _proseEditorPaths.set(view, String(path));
            }
        }

        function proseEditorPathForView(view) {
            if (_proseEditorPaths && view && _proseEditorPaths.has(view)) {
                return _proseEditorPaths.get(view);
            }
            return '';
        }

        function proseEditorTokenizer(PM) {
            var base = tokenizerKeepingInlineHtml(PM.defaultMarkdownParser.tokenizer);
            return typeof obsidianWrapTokenizerForTables === 'function'
                ? obsidianWrapTokenizerForTables(base)
                : base;
        }

        function proseEditorParser(PM, tokenizer) {
            var tok = tokenizer || proseEditorTokenizer(PM);
            var tokens = Object.assign(
                {},
                PM.defaultMarkdownParser.tokens,
                typeof calloutParserTokens !== 'undefined' ? calloutParserTokens : null,
                typeof footnoteParserTokens !== 'undefined' ? footnoteParserTokens : null,
                typeof obsidianParserTokens !== 'undefined' ? obsidianParserTokens : null,
                {
                    html_block: {
                        node: 'annotation',
                        getAttrs: function(t) { return { raw: t.content.trim() }; }
                    },
                    html_inline: { ignore: true },
                    table_raw: {
                        node: 'raw_block',
                        getAttrs: function(t) { return { raw: t.content }; }
                    }
                }
            );
            return new PM.MarkdownParser(PM.mySchema, tok, tokens);
        }

        function proseEditorSerializer(PM) {
            var nodes = Object.assign(
                {},
                PM.defaultMarkdownSerializer.nodes,
                typeof calloutSerializerNodes !== 'undefined' ? calloutSerializerNodes : null,
                typeof footnoteSerializerNodes !== 'undefined' ? footnoteSerializerNodes : null,
                typeof obsidianSerializerNodes !== 'undefined' ? obsidianSerializerNodes : null,
                {
                    annotation: function(state, node) {
                        state.write(node.attrs.raw);
                        state.closeBlock(node);
                    },
                    raw_block: function(state, node) {
                        state.write(node.attrs.raw);
                        state.closeBlock(node);
                    }
                }
            );
            var marks = Object.assign(
                {},
                PM.defaultMarkdownSerializer.marks,
                typeof obsidianSerializerMarks !== 'undefined' ? obsidianSerializerMarks : null
            );
            return new PM.MarkdownSerializer(nodes, marks);
        }

        function proseEditorListInputRules(PM) {
            if (!PM.inputRules || !PM.wrappingInputRule) return null;
            return PM.inputRules({
                rules: [
                    PM.wrappingInputRule(/^\s*([-+*])\s$/, PM.mdSchema.nodes.bullet_list, { tight: true }),
                    PM.wrappingInputRule(
                        /^(\d+)\.\s$/,
                        PM.mdSchema.nodes.ordered_list,
                        function(match) { return { order: +match[1], tight: true }; },
                        function(match, node) { return node.childCount + node.attrs.order == +match[1]; }
                    )
                ]
            });
        }

        function proseEditorFormatKeymap(PM, extra) {
            return Object.assign({}, PM.baseKeymap, {
                'Mod-z': PM.undo,
                'Mod-y': PM.redo,
                'Mod-Shift-z': PM.redo,
                'Mod-b': PM.toggleMark(PM.mySchema.marks.strong),
                'Mod-i': PM.toggleMark(PM.mySchema.marks.em),
                'Mod-Shift-9': function() {
                    if (typeof window.toggleBlockquote === 'function') window.toggleBlockquote();
                    return true;
                },
                'Mod-`': PM.toggleMark(PM.mySchema.marks.code),
                'Mod-e': PM.toggleMark(PM.mySchema.marks.code),
                'Mod-Shift-8': function() {
                    if (typeof window.toggleList === 'function') window.toggleList('bullet_list');
                    return true;
                },
                'Mod-Shift-7': function() {
                    if (typeof window.toggleList === 'function') window.toggleList('ordered_list');
                    return true;
                },
                'Mod-Alt-f': function() {
                    if (typeof window.insertFootnote === 'function') window.insertFootnote();
                    return true;
                },
                'Enter': function(state, dispatch, view) {
                    return PM.chainCommands(PM.splitListItem(state.schema.nodes.list_item), PM.baseKeymap.Enter)(state, dispatch, view);
                }
            }, extra || null);
        }

        // Returns a handle for whichever ProseMirror editor belongs to the
        // current view ('scene' or 'file'), so callers never guess which of
        // two mounted views is active.
        function activeProseEditor() {
            var activeView = document.documentElement && document.documentElement.dataset
                ? document.documentElement.dataset.view : '';
            if (activeView === 'file') {
                if (typeof fileEditActive === 'function' && fileEditActive()
                    && fileEdit.mode === 'rich' && fileEdit.view) {
                    var fPath = fileEdit.path;
                    var fNode = typeof repoFileByPath !== 'undefined' && repoFileByPath ? repoFileByPath[fPath] : null;
                    var fOffset = fileEdit.frontmatter
                        ? String(fileEdit.frontmatter).replace(/\n$/, '').split('\n').length
                        : 0;
                    return {
                        kind: 'file',
                        path: fPath,
                        absPath: (fNode && fNode.abs_path) || '',
                        lineOffset: fOffset,
                        mtime: fileEdit.mtime,
                        view: fileEdit.view,
                        host: document.getElementById('filePreviewBody'),
                        editing: true,
                        dirty: !!fileEdit.dirty,
                        setEditing: function(on) { if (!on && typeof cancelFileEdit === 'function') cancelFileEdit(); },
                        save: function() { return typeof saveFileEdit === 'function' ? saveFileEdit(false) : undefined; },
                        destroy: function() { if (typeof unmountFileEditor === 'function') unmountFileEditor(); }
                    };
                }
                return null;
            }
            if (activeView === 'scene' && typeof _pmView !== 'undefined' && _pmView) {
                var sPath = (typeof _pmViewPath === 'string' && _pmViewPath)
                    || (typeof paths !== 'undefined' && typeof curIdx === 'number' && curIdx >= 0 ? paths[curIdx] : '');
                var sMeta = typeof meta !== 'undefined' && meta && sPath ? meta[sPath] : null;
                return {
                    kind: 'scene',
                    path: sPath,
                    absPath: (sMeta && sMeta.abs_path) || '',
                    lineOffset: (sMeta && sMeta.txt_line_offset) || 0,
                    mtime: typeof _pmOpenMtime !== 'undefined' ? _pmOpenMtime : null,
                    view: _pmView,
                    host: document.getElementById('modalBody'),
                    editing: !!(typeof _pmEditMode !== 'undefined' && _pmEditMode),
                    dirty: !!(typeof _pmDirty !== 'undefined' && _pmDirty),
                    setEditing: function(on) {
                        var isOn = !!(typeof _pmEditMode !== 'undefined' && _pmEditMode);
                        if (Boolean(on) !== isOn && typeof toggleSceneEdit === 'function') toggleSceneEdit();
                    },
                    save: function() { return typeof saveSceneEdit === 'function' ? saveSceneEdit() : undefined; },
                    destroy: function() { if (_pmView) { _pmView.destroy(); _pmView = null; } }
                };
            }
            return null;
        }
        window.activeProseEditor = activeProseEditor;

        function activeEditableProseView() {
            var editor = activeProseEditor();
            if (editor && editor.view && editor.view.editable) return editor.view;
            // Fallback for headless or pre-view callers that still drive _pmView directly.
            if (!editor && typeof _pmView !== 'undefined' && _pmView && _pmView.editable) return _pmView;
            return null;
        }

        // Single shared comment parser & serializer for HTML (`<!-- ... -->`)
        // and standalone Obsidian (`%% ... %%`) comments. Returns:
        //   { kind, tag, text, wrapper, multiline }
        // where kind is 'todo' | 'note' | 'comment' | 'bookmark' | 'html'.
        function parseCommentRaw(raw) {
            var source = String(raw || '');
            var trimmed = source.trim();
            if (trimmed.indexOf('<!--') === 0 && trimmed.slice(-3) === '-->') {
                var m = trimmed.match(/^<!--\s*TODO\s*:\s*([\s\S]*?)\s*-->$/i);
                if (m) return { kind: 'todo', tag: '', text: m[1], wrapper: '<!--', multiline: m[1].indexOf('\n') >= 0 };
                m = trimmed.match(/^<!--\s*BOOKMARK(?:\s*:\s*([\s\S]*?))?\s*-->$/i);
                if (m) return { kind: 'bookmark', tag: '', text: (m[1] || '').trim(), wrapper: '<!--', multiline: false };
                m = trimmed.match(/^<!--\s*NOTE\[(\w+)\]\s*:\s*([\s\S]*?)\s*-->$/i);
                if (m) return { kind: 'note', tag: m[1].toLowerCase(), text: m[2], wrapper: '<!--', multiline: m[2].indexOf('\n') >= 0 };
                m = trimmed.match(/^<!--\s*NOTE\s*:\s*([\s\S]*?)\s*-->$/i);
                if (m) return { kind: 'note', tag: '', text: m[1], wrapper: '<!--', multiline: m[1].indexOf('\n') >= 0 };
                var htmlBody = trimmed.slice(4, -3).trim();
                return { kind: 'comment', tag: '', text: htmlBody, wrapper: '<!--', multiline: htmlBody.indexOf('\n') >= 0 };
            }
            if (trimmed.length >= 4 && trimmed.indexOf('%%') === 0 && trimmed.slice(-2) === '%%') {
                var isMulti = /^%%\s*\n[\s\S]*\n\s*%%$/.test(trimmed);
                var inner = isMulti
                    ? trimmed.replace(/^%%\s*\n/, '').replace(/\n\s*%%$/, '').trim()
                    : trimmed.slice(2, -2).trim();
                var pm = inner.match(/^TODO\s*:\s*([\s\S]*)$/i);
                if (pm) return { kind: 'todo', tag: '', text: pm[1].trim(), wrapper: '%%', multiline: isMulti };
                pm = inner.match(/^NOTE\[(\w+)\]\s*:\s*([\s\S]*)$/i);
                if (pm) return { kind: 'note', tag: pm[1].toLowerCase(), text: pm[2].trim(), wrapper: '%%', multiline: isMulti };
                pm = inner.match(/^NOTE\s*:\s*([\s\S]*)$/i);
                if (pm) return { kind: 'note', tag: '', text: pm[1].trim(), wrapper: '%%', multiline: isMulti };
                return { kind: 'comment', tag: '', text: inner, wrapper: '%%', multiline: isMulti };
            }
            return { kind: 'html', tag: '', text: source, wrapper: '', multiline: false };
        }
        window.parseCommentRaw = parseCommentRaw;

        function buildCommentRaw(spec) {
            var opts = spec || {};
            var kind = opts.kind || 'comment';
            var tag = String(opts.tag || '').trim().toLowerCase();
            var rawText = String(opts.text || '').trim();
            if (kind === 'html') return String(opts.text || '');
            if (kind === 'bookmark') {
                var cleanBm = rawText.replace(/--/g, '\u2014');
                return cleanBm ? '<!-- BOOKMARK: ' + cleanBm + ' -->' : '<!-- BOOKMARK -->';
            }
            var wrapper = opts.wrapper === '%%' ? '%%' : '<!--';
            var body = wrapper === '%%'
                ? rawText.replace(/%%/g, '% %')
                : rawText.replace(/-->/g, '--');
            var prefixed = body;
            if (kind === 'todo') prefixed = 'TODO: ' + body;
            else if (kind === 'note') prefixed = (tag && tag !== 'note' ? 'NOTE[' + tag + ']: ' : 'NOTE: ') + body;
            if (wrapper === '%%') {
                if (opts.multiline || prefixed.indexOf('\n') >= 0) {
                    return '%%\n' + prefixed + '\n%%';
                }
                return '%% ' + prefixed + ' %%';
            }
            return '<!-- ' + prefixed + ' -->';
        }
        window.buildCommentRaw = buildCommentRaw;

        function commentPillLabel(kind, tag) {
            if (kind === 'todo') return 'TODO';
            if (kind === 'bookmark') return 'Bookmark';
            if (kind === 'html') return 'HTML';
            if (kind === 'note') {
                var t = String(tag || '').trim();
                if (!t || t.toLowerCase() === 'note') return 'Note';
                return t.charAt(0).toUpperCase() + t.slice(1).toLowerCase();
            }
            return 'Comment';
        }
        window.commentPillLabel = commentPillLabel;

        // Inline HTML comments (`He ran <!-- check clock --> home`) are kept
        // as literal text by tokenizerKeepingInlineHtml so saving is lossless.
        // Wrap them in an inline decoration so Edit mode shows muted gray and
        // Read mode hides them cleanly with no new schema node.
        function _inlineHtmlCommentDecorations(PM, doc) {
            var decos = [];
            var re = /<!--[\s\S]*?-->/g;
            doc.descendants(function(node, pos) {
                if (!node.isText || !node.text || node.text.indexOf('<!--') < 0) return;
                re.lastIndex = 0;
                var m;
                while ((m = re.exec(node.text)) !== null) {
                    decos.push(PM.Decoration.inline(pos + m.index, pos + m.index + m[0].length, {
                        class: 'pm-inline-html-comment'
                    }));
                }
            });
            return decos.length ? PM.DecorationSet.create(doc, decos) : PM.DecorationSet.empty;
        }

        function buildInlineHtmlCommentPlugin(PM) {
            var key = new PM.PluginKey('inlineHtmlComments');
            return new PM.Plugin({
                key: key,
                state: {
                    init: function(_cfg, state) { return _inlineHtmlCommentDecorations(PM, state.doc); },
                    apply: function(tr, set) {
                        return tr.docChanged ? _inlineHtmlCommentDecorations(PM, tr.doc) : set;
                    }
                },
                props: {
                    decorations: function(state) { return key.getState(state); }
                }
            });
        }
        window.buildInlineHtmlCommentPlugin = buildInlineHtmlCommentPlugin;
