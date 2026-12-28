        // Keep the scene's editor state, history included, for its next mount.
        function stashSceneEditorState() {
            if (!_pmView || !_pmViewPath) return;
            delete _pmUndoStates[_pmViewPath];
            _pmUndoStates[_pmViewPath] = _pmView.state;
            var keys = Object.keys(_pmUndoStates);
            if (keys.length > 20) delete _pmUndoStates[keys[0]];
        }

        function createSceneImageNodeView(node, view, getPos) {
            var dom = document.createElement('span');
            dom.className = 'pm-scene-image-wrap';
            dom.contentEditable = 'false';

            function renderNode(curNode) {
                dom.replaceChildren();
                var rawSrc = String((curNode.attrs && curNode.attrs.src) || '').trim();
                var alt = String((curNode.attrs && curNode.attrs.alt) || '').trim();
                var title = String((curNode.attrs && curNode.attrs.title) || '').trim();
                var sceneRel = (typeof _pmViewPath === 'string' && _pmViewPath) || (paths && curIdx >= 0 ? paths[curIdx] : '');
                var prefix = (typeof manuscriptSubdir === 'string' && manuscriptSubdir) ? manuscriptSubdir.replace(/\/+$/, '') : 'manuscript';
                var basePath = sceneRel ? (prefix + '/' + sceneRel) : '';
                var resolved = typeof resolveImageSrc === 'function'
                    ? resolveImageSrc(rawSrc, {basePath: basePath})
                    : rawSrc;

                if (!resolved) {
                    var ph = document.createElement('span');
                    ph.className = 'md-image-placeholder';
                    ph.textContent = alt || title || 'image';
                    dom.appendChild(ph);
                    return;
                }
                var img = document.createElement('img');
                img.className = 'md-image pm-scene-image';
                img.src = resolved;
                img.alt = alt;
                if (title) img.title = title;
                img.loading = 'lazy';
                img.referrerPolicy = 'no-referrer';
                dom.appendChild(img);

                // Whisper-quiet hover controls for local repo images in reading mode.
                if (!window.PROSEVIEW_STATIC && /^\/repo-asset\//.test(resolved)) {
                    var actions = document.createElement('span');
                    actions.className = 'pm-scene-image-actions';
                    actions.setAttribute('aria-label', 'Scene image actions');

                    var regenBtn = document.createElement('button');
                    regenBtn.type = 'button';
                    regenBtn.className = 'pm-scene-image-action';
                    regenBtn.textContent = 'Style / refine…';
                    regenBtn.onclick = function(ev) {
                        ev.preventDefault();
                        ev.stopPropagation();
                        if (typeof openSceneImagePopover === 'function') openSceneImagePopover();
                    };

                    var chatBtn = document.createElement('button');
                    chatBtn.type = 'button';
                    chatBtn.className = 'pm-scene-image-action';
                    chatBtn.textContent = 'Iterate in chat';
                    chatBtn.onclick = function(ev) {
                        ev.preventDefault();
                        ev.stopPropagation();
                        if (typeof iterateSceneImageInChat === 'function') iterateSceneImageInChat(rawSrc);
                    };

                    var removeBtn = document.createElement('button');
                    removeBtn.type = 'button';
                    removeBtn.className = 'pm-scene-image-action';
                    removeBtn.textContent = 'Remove';
                    removeBtn.onclick = function(ev) {
                        ev.preventDefault();
                        ev.stopPropagation();
                        if (typeof removeSceneImageFromScene === 'function') removeSceneImageFromScene();
                    };

                    if (AI_ON) actions.append(regenBtn, chatBtn);
                    actions.append(removeBtn);
                    dom.appendChild(actions);
                }
            }

            renderNode(node);
            return {
                dom: dom,
                update: function(nextNode) {
                    if (nextNode.type !== node.type) return false;
                    node = nextNode;
                    renderNode(nextNode);
                    return true;
                },
                stopEvent: function(ev) {
                    return !!(ev && ev.target && ev.target.closest && ev.target.closest('.pm-scene-image-actions'));
                },
                ignoreMutation: function() { return true; }
            };
        }

        function mountProseView(p) {
            stopReadAloud();
            if (_pmView) { stashSceneEditorState(); _pmView.destroy(); _pmView = null; }
            var PM = window._PM;
            if (!PM) return;
            var host = document.getElementById('sceneProseHost');
            if (!host) return;

            var markdown = (contents[p] || '').trim();

            // Annotation is an atom node, and markdown-it emits a single
            // html_block token (not an open/close pair), so we use the
            // ``node:`` spec form rather than ``block:`` -- otherwise older
            // prosemirror-markdown registers html_block_open / _close
            // handlers that never match and the parser throws
            // "Token type `html_block` not supported".
            //
            // Inline HTML (raw HTML inside a paragraph) stays as literal
            // text; see tokenizerKeepingInlineHtml.
            var tokenizer = obsidianWrapTokenizerForTables(tokenizerKeepingInlineHtml(PM.defaultMarkdownParser.tokenizer));
            var parser = new PM.MarkdownParser(
                PM.mySchema,
                tokenizer,
                Object.assign({}, PM.defaultMarkdownParser.tokens, calloutParserTokens, footnoteParserTokens, obsidianParserTokens, {
                    html_block: {
                        node: 'annotation',
                        getAttrs: function(tok) { return { raw: tok.content.trim() }; }
                    },
                    html_inline: { ignore: true },
                    table_raw: { node: 'raw_block', getAttrs: function(tok) { return { raw: tok.content }; } }
                })
            );

            var doc = parser.parse(markdown);
            _pmSavedDoc = doc;
            // What each block was in the file, so a save leaves untouched
            // blocks byte for byte (see 12-lossless-markdown.js).
            _pmSourceBlocks = markdownSourceBlocks(tokenizer, markdown, doc, sceneEditorSerializer(PM));

            var lnPlugin = _buildLnPlugin();

            function buildListInputRules(PM) {
                if (!PM.inputRules || !PM.wrappingInputRule) return null;
                return PM.inputRules({
                    rules: [
                        PM.wrappingInputRule(/^\s*([-+*])\s$/, PM.mdSchema.nodes.bullet_list, { tight: true }),
                        PM.wrappingInputRule(/^(\d+)\.\s$/, PM.mdSchema.nodes.ordered_list, match => ({order: +match[1], tight: true}), (match, node) => node.childCount + node.attrs.order == +match[1])
                    ]
                });
            }

            var plugins = [
                PM.buildHlPlugin(),
                lnPlugin,
                buildSceneWrappingPlugin(PM),
                buildReadAloudStartPlugin(PM),
                buildCalloutTitlePlugin(PM),
                buildFootnotePlugin(PM),
                (typeof buildObsidianPlugin === 'function' ? buildObsidianPlugin(PM) : null),
                (typeof buildAiProposalPlugin === 'function' ? buildAiProposalPlugin(PM) : null),
                buildListInputRules(PM),
                PM.history(),
                PM.keymap({
                    'Home': typewriterLineBoundary('backward'),
                    'End': typewriterLineBoundary('forward'),
                    'Shift-Home': typewriterLineBoundary('backward', true),
                    'Shift-End': typewriterLineBoundary('forward', true),
                    'ArrowRight': caretIntoGap(PM, 'right'),
                    'ArrowDown': caretIntoGap(PM, 'down'),
                    'ArrowLeft': caretIntoGap(PM, 'left'),
                    'ArrowUp': caretIntoGap(PM, 'up')
                }),
                clickBetweenContainers(PM),
                // Lets the caret sit between two blocks that hold no text,
                // such as TODOs stacked one after another, so the writer can
                // type there.
                PM.gapCursor(),
                PM.keymap(Object.assign({}, PM.baseKeymap, {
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
                    'Enter': function(state, dispatch, view) {
                        return PM.chainCommands(PM.splitListItem(state.schema.nodes.list_item), PM.baseKeymap.Enter)(state, dispatch, view);
                    },
                    'Backspace': function(state, dispatch, view) {
                        var sel = state.selection;
                        if (sel.$cursor && sel.$cursor.parentOffset === 0 && sel.$cursor.depth >= 1) {
                            var topIdx = sel.$cursor.index(0);
                            if (topIdx > 0) {
                                var prevTop = state.doc.child(topIdx - 1);
                                if (prevTop.type.name === 'annotation'
                                    && /^<!--\s*BOOKMARK(?:\s*:|\s*-->)/i.test(prevTop.attrs.raw || '')) {
                                    // Preserve hidden bookmark above the merged paragraph instead of
                                    // trapping Backspace or deleting it invisibly.
                                    if (topIdx >= 2 && state.doc.child(topIdx - 2).isTextblock && sel.$cursor.parent.isTextblock) {
                                        if (!dispatch) return true;
                                        var prevBlock = state.doc.child(topIdx - 2);
                                        var curBlockPos = sel.$cursor.before(1);
                                        var prevBlockPos = curBlockPos - prevTop.nodeSize - prevBlock.nodeSize;
                                        var curContent = sel.$cursor.parent.content;
                                        var tr = state.tr
                                            .delete(curBlockPos - prevTop.nodeSize, curBlockPos + sel.$cursor.parent.nodeSize)
                                            .insert(prevBlockPos, prevTop.type.create(prevTop.attrs));
                                        var shiftedEnd = prevBlockPos + prevTop.nodeSize + 1 + prevBlock.content.size;
                                        tr = tr.insert(shiftedEnd, curContent);
                                        tr = tr.setSelection(PM.TextSelection.create(tr.doc, shiftedEnd));
                                        dispatch(tr.scrollIntoView());
                                        return true;
                                    }
                                    return true;
                                }
                            }
                        }
                        return PM.baseKeymap.Backspace(state, dispatch, view);
                    },
                    'Mod-Shift-8': function() { window.toggleList('bullet_list'); return true; },
                    'Mod-Alt-f': function() { window.insertFootnote(); return true; },
                    'Mod-Shift-7': function() { window.toggleList('ordered_list'); return true; },
                    'Mod-Shift-t': function() { window.insertInlineTodoAtCaret(); return true; },
                    // Edit is a mode you enter on purpose, so saving finishes
                    // it, as the Save button does. E brings the caret back.
                    'Mod-s': function() {
                        // Nothing changed: still leave edit mode, as a save
                        // would, and say so without writing the file.
                        if (!_pmDirty && !_pmSaveInFlight) {
                            if (cancelSceneEdit() !== false && typeof sidebarShowToast === 'function') {
                                sidebarShowToast(SCENE_UNCHANGED_TOAST);
                            }
                            return true;
                        }
                        saveSceneEdit();
                        return true;
                    }
                }))
            ].filter(Boolean);

            var state = null;
            var kept = _pmUndoStates[p];
            if (kept && kept.schema === PM.mySchema) {
                try {
                    // Same history, fresh plugins: undo reaches back past
                    // saves and past leaving edit mode.
                    state = kept.reconfigure({ plugins: plugins });
                    if (!state.doc.eq(doc)) {
                        // The file changed since -- Codex edited it, or edits
                        // were thrown away. The change is one more step, so
                        // undo can take it back too.
                        state = state.apply(state.tr.replaceWith(0, state.doc.content.size, doc.content));
                    }
                } catch (e) {
                    state = null;
                }
            }
            if (!state || !state.doc.eq(doc)) state = PM.EditorState.create({ doc: doc, plugins: plugins });
            _pmView = new PM.EditorView(host, {
                state: state,
                editable: function() { return _pmEditMode; },
                // Keep the cursor away from the very top/bottom of the
                // modal scroll container so arrow-key navigation produces
                // small, frequent scrolls instead of one large jump when
                // the cursor finally hits the edge.
                scrollThreshold: 80,
                scrollMargin: 80,
                handleKeyDown: function(view, event) {
                    typewriterBeforeKeydown(event);
                    return false;
                },
                // Track unsaved changes so the edit pill / title can show a
                // modified indicator. Compare with the saved document so
                // undoing all changes clears the warning as well.
                dispatchTransaction: function(tr) {
                    var previousLine = !tr.docChanged && tr.selectionSet ? typewriterCaretLine() : null;
                    var newState = _pmView.state.apply(tr);
                    _pmView.updateState(newState);
                    if (_pmEditMode && tr.docChanged) {
                        refreshSceneDirtyState();
                        _updateEditWordDelta();
                        _scheduleSceneDraftSave();
                    }
                    if (window._editBarFollowSelection) window._editBarFollowSelection();
                    if (tr.docChanged) {
                        sceneWrappingDocumentChanged();
                        stopReadAloud();
                        if (typeof refreshSceneBookmarks === 'function') refreshSceneBookmarks();
                    }
                    typewriterAfterTransaction(tr, previousLine);
                },
                nodeViews: {
                    annotation: PM.createAnnotationNodeView,
                    callout: createCalloutNodeView,
                    image: createSceneImageNodeView,
                    raw_block: createObsidianRawBlockView
                }
            });

            _pmViewPath = p;
            initAffordance(_pmView);
            updatePMHighlightDecorations();
            ensureSceneHighlights(p);
            if (typeof refreshSceneRhythm === 'function') refreshSceneRhythm();

            // Tag each top-level block with its source line and apply the
            // toggle's current state (so a freshly-mounted scene reflects
            // the saved preference).
            try {
                var lnSet = _buildLineNumberDecorations(_pmView.state.doc, markdown, (meta[p] && meta[p].txt_line_offset) || 0, meta[p] && meta[p].abs_path);
                if (lnSet) {
                    var tr = _pmView.state.tr.setMeta(lnPluginKey, lnSet);
                    _pmView.dispatch(tr);
                }
            } catch (e) {}
            _applyLineNumbersClass();
            _applyEditingProseClass();
            _applyTypewriterClass();
            sceneWrappingMounted(p, parser, tokenizer);
            if (typeof initSceneBookmarkAffordance === 'function') initSceneBookmarkAffordance(_pmView);
            if (typeof refreshSceneBookmarks === 'function') refreshSceneBookmarks();
            if (_pmEditMode) _updateEditWordDelta();
            _maybeShowSceneDraftBanner(p);
            if (typeof aiMaybeRefocusActiveProposal === 'function') {
                setTimeout(function() { aiMaybeRefocusActiveProposal(p); }, 0);
            }
        }

        // Whether `needle` sits at `at` in `text` as whole words, so a
        // highlight for "route" never lands inside "routes".
        function _hlTextAt(text, needle, at) {
            if (text.substr(at, needle.length) !== needle) return false;
            var word = /[\p{L}\p{N}_]/u;
            return !(at > 0 && word.test(text[at - 1]) && word.test(needle[0]))
                && !(word.test(text[at + needle.length] || '') && word.test(needle[needle.length - 1]));
        }

        function _hlFindText(text, needle, from) {
            for (var at = text.indexOf(needle, from); at >= 0; at = text.indexOf(needle, at + 1)) {
                if (_hlTextAt(text, needle, at)) return at;
            }
            return -1;
        }

        // Whether the caret can stop at a top-level gap between these two
        // blocks: beside a TODO or note, or between two blocks that hold
        // their text inside them, such as two quotes in a row. The gap
        // cursor alone offers neither: text inside the blocks could already
        // take the caret, so it sees no need to stop between them.
        function isGapBetween(before, after) {
            if (!before || !after) return false;
            if (before.type.name === 'annotation' || after.type.name === 'annotation') return true;
            return !before.isTextblock && !before.isAtom && !after.isTextblock && !after.isAtom;
        }

        // An arrow key at the edge of text (a paragraph, the end of a quote)
        // next to such a gap stops in it, ready to type there.
        function caretIntoGap(PM, dir) {
            return function(state, dispatch, view) {
                var sel = state.selection;
                if (!(sel instanceof PM.TextSelection) || !sel.empty) return false;
                var $head = sel.$head;
                var forward = dir === 'right' || dir === 'down';
                if ($head.depth < 1 || !$head.parent.isTextblock) return false;
                if ($head.parentOffset !== (forward ? $head.parent.content.size : 0)) {
                    if (dir === 'left' || dir === 'right' || !view.endOfTextblock(dir)) return false;
                }
                // The caret must be at that edge of every block it is in.
                for (var d = $head.depth - 1; d >= 1; d--) {
                    var index = $head.index(d);
                    if (forward ? index !== $head.node(d).childCount - 1 : index !== 0) return false;
                }
                var pos = forward ? $head.after(1) : $head.before(1);
                var $pos = state.doc.resolve(pos);
                var beside = forward ? $pos.nodeAfter : $pos.nodeBefore;
                var own = $head.node(1);
                var isGap = beside ? (beside.type.name === 'annotation' ||
                    isGapBetween(forward ? own : beside, forward ? beside : own))
                    : (!own.isTextblock && !own.isAtom && PM.GapCursor && PM.GapCursor.valid && PM.GapCursor.valid($pos));
                if (!isGap) return false;
                if (dispatch) dispatch(state.tr.setSelection(new PM.GapCursor($pos)).scrollIntoView());
                return true;
            };
        }

        // A click in the space between two such blocks puts the caret in
        // the gap. The browser would otherwise drop it into the nearer
        // block's text, leaving no way to type between two quotes.
        function clickBetweenContainers(PM) {
            return new PM.Plugin({
                props: {
                    handleClick: function(view, pos, event) {
                        if (event.target !== view.dom) return false;
                        var doc = view.state.doc, found = null, prev = null;
                        doc.forEach(function(node, offset) {
                            if (found !== null) return;
                            var dom = view.nodeDOM(offset);
                            if (!dom || !dom.getBoundingClientRect) { prev = null; return; }
                            var rect = dom.getBoundingClientRect();
                            if (prev && event.clientY >= prev.bottom && event.clientY <= rect.top &&
                                isGapBetween(prev.node, node)) found = offset;
                            prev = { node: node, bottom: rect.bottom };
                        });
                        if (found === null && prev && event.clientY >= prev.bottom &&
                            !prev.node.isTextblock && !prev.node.isAtom &&
                            PM.GapCursor && PM.GapCursor.valid && PM.GapCursor.valid(doc.resolve(doc.content.size))) {
                            found = doc.content.size;
                        }
                        if (found === null) return false;
                        view.dispatch(view.state.tr.setSelection(new PM.GapCursor(doc.resolve(found))));
                        return true;
                    }
                }
            });
        }

        // A scene's highlight marks are fetched when it opens, not carried in
        // the page: from the server, or (01-static-snapshot.js) from
        // highlights/<scene>.json beside a snapshot. Kept until the scene
        // changes, which drops them (see the refresh in 60-selection.js).
        var _hlLoading = Object.create(null);
        function ensureSceneHighlights(path) {
            if (!path || highlightsByPath[path]) return Promise.resolve(highlightsByPath[path] || null);
            if (_hlLoading[path]) return _hlLoading[path];
            var url = '/api/scene/highlights?path=' + encodeURIComponent(path);
            _hlLoading[path] = fetch(url).then(function(r) { return r.json(); }).then(function(data) {
                delete _hlLoading[path];
                if (!data || data.ok === false) return null;
                highlightsByPath[path] = {paragraphs: data.paragraphs || [], highlights: data.highlights || {},
                                          stats: data.stats || {}};
                if (typeof paths !== 'undefined' && paths[curIdx] === path) {
                    updatePMHighlightDecorations();
                    if (typeof refreshScenePassList === 'function') refreshScenePassList(path);
                }
                return highlightsByPath[path];
            }).catch(function() { delete _hlLoading[path]; return null; });
            return _hlLoading[path];
        }

        // The word a Repeats mark is, in all its forms ("block/blocks").
        function _hlRepeatGroup(inst) {
            return inst.group || String(inst.text || '').toLowerCase();
        }

        function updatePMHighlightDecorations() {
            if (!_pmView || !window._PM) return;
            var p = paths[curIdx];
            var PM = window._PM;
            // Whichever way the scene was drawn, its marks are fetched if
            // they have not been yet; this runs again once they arrive.
            if (!highlightsByPath[p]) ensureSceneHighlights(p);
            var sceneHls = highlightsByPath[p] || { paragraphs: [], highlights: {} };
            var hlData = sceneHls.highlights || {};
            var doc = _pmView.state.doc;

            // The scene's text as the editor holds it, with the document
            // position of every character, and where each top-level block's
            // text starts and ends in it. The server's paragraphs are those
            // blocks (a callout is one, title and body), but its offsets
            // count its own markdown-stripped text in code points, which
            // drifts after an emoji, an escape, an intraword underscore or a
            // line break. So each highlight goes on the matching word in its
            // block nearest to where the server put it.
            var lower = '', posAt = [], blocks = [];
            doc.forEach(function(top, topOffset) {
                var block = { start: lower.length };
                function addText(node, pos) {
                    lower += '\n';
                    posAt.push(pos);
                    node.forEach(function(child, offset) {
                        var start = pos + 1 + offset;
                        var t = child.isText ? child.text : '\uFFFC';
                        // Lowercase only where it keeps the length ("İ" does not).
                        if (t.toLowerCase().length === t.length) t = t.toLowerCase();
                        for (var i = 0; i < t.length; i++) posAt.push(start + i);
                        lower += t;
                    });
                }
                if (top.isTextblock) addText(top, topOffset);
                else top.descendants(function(node, pos) {
                    if (!node.isTextblock) return true;
                    addText(node, topOffset + 1 + pos);
                    return false;
                });
                block.end = lower.length;
                blocks.push(block);
            });

            var decorations = [];
            var seenEcho = {};
            var echoSizes = {};
            // Each word's place in its echo, in reading order: 1 of 3, 2 of 3.
            var echoPlace = [];
            (hlData.echoes || []).forEach(function(inst, i) {
                var g = (inst.note || '').split(' \u00b7 ')[0];
                echoSizes[g] = (echoSizes[g] || 0) + 1;
                echoPlace[i] = echoSizes[g];
            });
            // A repeated word's place among its uses in the scene, forms
            // counted together, numbered the same way.
            var repeatSizes = {};
            var repeatPlace = [];
            (hlData.repeats || []).forEach(function(inst, i) {
                var g = _hlRepeatGroup(inst);
                repeatSizes[g] = (repeatSizes[g] || 0) + 1;
                repeatPlace[i] = repeatSizes[g];
            });
            PASS_ORDER.forEach(function(name) {
                if (!hls[name]) return;
                // Starts already marked, so two of the server's matches never
                // share one word and stack a second badge on it.
                var taken = {};
                (hlData[name] || []).forEach(function(inst, instIndex) {
                    var block = blocks[inst.paragraph_index];
                    if (!block || !inst.char_offsets || !inst.text) return;
                    // A paragraph wrapped over several lines in the file reads as
                    // one line in the editor: its line breaks are spaces there.
                    var needle = inst.text.toLowerCase().replace(/[ \t]*\n[ \t]*/g, ' ');
                    // +1: the block's text starts with a separator.
                    var want = block.start + 1 + inst.char_offsets[0], at = -1;
                    for (var cand = _hlFindText(lower, needle, block.start); cand >= 0 && cand + needle.length <= block.end;
                         cand = _hlFindText(lower, needle, cand + 1)) {
                        if (!taken[cand] && (at < 0 || Math.abs(cand - want) < Math.abs(at - want))) at = cand;
                    }
                    if (at < 0) return;
                    taken[at] = true;
                    var from = posAt[at];
                    var to = posAt[at + needle.length - 1] + 1;
                    if (from >= to || to > doc.content.size) return;
                    var cls = PASS_CLASSES[name] || '';
                    var attrs = { class: cls };
                    if (name === 'echoes') {
                        // Which word of its echo this is and how many it has
                        // (2/3), after the word as Repeats shows its count; the
                        // first word of an echo is lighter,
                        // and the group lets pointing at one light its partners.
                        var group = (inst.note || '').split(' \u00b7 ')[0];
                        var size = (echoPlace[instIndex] || '?') + '/' + (echoSizes[group] || 0);
                        attrs['data-hl-group'] = 'echo-' + group;
                        if (!seenEcho[group]) { seenEcho[group] = true; attrs.class = cls + ' is-first'; }
                        decorations.push(PM.Decoration.widget(to, function() {
                            var badge = document.createElement('span');
                            badge.className = 'hl-echo-count';
                            badge.textContent = size;
                            return badge;
                        }, { side: -1, ignoreSelection: true, key: 'hl-echo-' + to + '-' + group + '-' + size }));
                    }
                    if (name === 'repeats') {
                        // Every form of the word, so pointing at one lights the rest.
                        if (inst.group) attrs['data-hl-repeat'] = inst.group;
                        // Which use of the word this is and how many the scene
                        // has (2/6), as an echo's words are numbered. It is its
                        // own widget after the word: another pass overlapping
                        // part of the word ("I" in "I'm") splits the inline
                        // span, and a badge on the span would then repeat
                        // after every piece.
                        var count = (repeatPlace[instIndex] || '?') + '/' + (repeatSizes[_hlRepeatGroup(inst)] || 0);
                        decorations.push(PM.Decoration.widget(to, function() {
                            var badge = document.createElement('span');
                            badge.className = 'hl-repeat-count';
                            badge.textContent = count;
                            return badge;
                        }, { side: -1, ignoreSelection: true, key: 'hl-count-' + to + '-' + count }));
                    }
                    
                    // Which mark this is, so a click can open its suggestion card.
                    attrs['data-hl-key'] = name + ':' + instIndex;
                    
                    decorations.push(PM.Decoration.inline(from, to, attrs));
                });
            });

            // Text a suggestion replaced, which stays clickable to undo it.
            if (typeof hlAppliedDecorations === 'function') hlAppliedDecorations(PM, p, lower, posAt, decorations);
            var decoSet = PM.DecorationSet.create(doc, decorations);
            var tr = _pmView.state.tr.setMeta(PM.hlPluginKey, decoSet);
            _pmView.dispatch(tr);
            // The open card's ring, which redrawn marks lose, and the pane's
            // card once marks that were loading arrive.
            if (typeof hlRefreshRing === 'function') hlRefreshRing();
            if (window._hlCardLoaded && typeof hlSyncDock === 'function') hlSyncDock(null);
        }

        // The paragraph at the top of the reading view and where it sits, so
        // switching into or out of edit mode -- which swaps the frontmatter
        // block and the editor's own spacing -- leaves the page where it was.
        // Top-level blocks of the scene as [{index, dom}], by document
        // position: the DOM also holds widgets (line numbers, affordances)
        // that differ between reading and editing, so DOM order is not it.
        function _sceneBlocks() {
            var blocks = [];
            if (!_pmView) return blocks;
            _pmView.state.doc.forEach(function(node, offset, index) {
                var dom = _pmView.nodeDOM(offset);
                if (dom && dom.getBoundingClientRect) blocks.push({index: index, dom: dom});
            });
            return blocks;
        }

        function _sceneReadingAnchor() {
            var scrollEl = document.querySelector('#sceneModal .modal-content');
            if (!scrollEl || !_pmView) return null;
            var top = scrollEl.getBoundingClientRect().top;
            var blocks = _sceneBlocks();
            for (var i = 0; i < blocks.length; i++) {
                var rect = blocks[i].dom.getBoundingClientRect();
                if (rect.bottom > top + 1) return {scrollEl: scrollEl, index: blocks[i].index, offset: rect.top - top};
            }
            return null;
        }

        function _restoreSceneReadingAnchor(anchor) {
            if (!anchor) return;
            var block = _sceneBlocks().filter(function(b) { return b.index === anchor.index; })[0];
            if (!block) return;
            var top = anchor.scrollEl.getBoundingClientRect().top;
            var delta = (block.dom.getBoundingClientRect().top - top) - anchor.offset;
            // Instantly: the reading column scrolls smoothly, and an animated
            // correction is itself the jump this exists to prevent.
            if (delta) {
                _sceneScrollIsOursUntil = performance.now() + 100;
                anchor.scrollEl.scrollTo({top: anchor.scrollEl.scrollTop + delta, behavior: 'instant'});
            }
        }

        // Hold the anchor for the next moments too: the remounted editor
        // decorates its blocks (line numbers, highlights) a frame or two later,
        // which moves them again. Stops as soon as the writer scrolls.
        function _holdSceneReadingAnchor(anchor) {
            if (!anchor) return;
            _restoreSceneReadingAnchor(anchor);
            var expected = anchor.scrollEl.scrollTop;
            [16, 60, 150, 300].forEach(function(delay) {
                setTimeout(function() {
                    if (Math.abs(anchor.scrollEl.scrollTop - expected) > 1) return;
                    _restoreSceneReadingAnchor(anchor);
                    expected = anchor.scrollEl.scrollTop;
                }, delay);
            });
        }

        var SCENE_UNCHANGED_TOAST = 'No changes. Back to reading.';
        var _pmEditStartWords = 0;
        var _sceneSprintTimer = null;
        var _sceneSprintEndAt = 0;

        function _countDocWords(doc) {
            if (!doc) return 0;
            var total = 0;
            doc.forEach(function(node) {
                if (node.type.name === 'annotation') return;
                var txt = node.textContent.trim();
                if (!txt) return;
                total += txt.split(/\s+/).filter(Boolean).length;
            });
            return total;
        }

        var WORD_COUNT_COMPACT_KEY = 'proseview-edit-word-compact';
        var _wordCountCompact = false;
        try {
            _wordCountCompact = localStorage.getItem(WORD_COUNT_COMPACT_KEY) === 'true';
        } catch (e) {}

        function _formatCompactWords(num) {
            if (typeof num !== 'number' || isNaN(num)) return '0';
            if (num >= 1000000) {
                return (num / 1000000).toFixed(1).replace(/\.0$/, '') + 'M';
            }
            if (num >= 1000) {
                return (num / 1000).toFixed(1).replace(/\.0$/, '') + 'k';
            }
            return num.toLocaleString();
        }

        function _getBookBaselineWords() {
            var sum = 0;
            if (typeof paths !== 'undefined' && Array.isArray(paths) && typeof meta === 'object' && meta) {
                var counted = 0;
                for (var i = 0; i < paths.length; i++) {
                    var sp = paths[i];
                    if (meta[sp] && typeof meta[sp].words === 'number') {
                        sum += meta[sp].words;
                        counted++;
                    }
                }
                if (counted > 0) return sum;
            }
            if (typeof storyModel === 'object' && storyModel && typeof storyModel.total_words === 'number' && storyModel.total_words > 0) {
                return storyModel.total_words;
            }
            if (typeof meta === 'object' && meta) {
                for (var k in meta) {
                    if (meta[k] && typeof meta[k].words === 'number') {
                        sum += meta[k].words;
                    }
                }
            }
            return sum;
        }

        function _updateEditWordDelta() {
            var el = document.getElementById('sceneEditWordDelta');
            if (!el || !_pmView) return;
            try {
                _wordCountCompact = localStorage.getItem(WORD_COUNT_COMPACT_KEY) === 'true';
            } catch (err) {}
            var now = _countDocWords(_pmView.state.doc);
            var delta = now - _pmEditStartWords;
            var sign = delta >= 0 ? '+' : '';
            el.textContent = sign + delta + 'w';
            el.classList.toggle('is-positive', delta > 0);
            el.classList.toggle('is-negative', delta < 0);

            var bookBaseline = _getBookBaselineWords();
            var bookNow = Math.max(0, bookBaseline + delta);

            var totalEl = document.getElementById('sceneEditWordTotal');
            if (totalEl) {
                if (_wordCountCompact) {
                    var sceneCompact = (now >= 10000) ? _formatCompactWords(now) : now.toLocaleString();
                    var bookCompact = _formatCompactWords(bookNow);
                    totalEl.textContent = sceneCompact + ' / ' + bookCompact;
                } else {
                    totalEl.textContent = now.toLocaleString() + ' / ' + bookNow.toLocaleString();
                }
            }

            var tip = (delta >= 0 ? '+' : '') + delta + ' words this session · '
                + now.toLocaleString() + ' in scene · '
                + bookNow.toLocaleString() + ' in manuscript (click to toggle format)';
            var countsBtn = document.getElementById('sceneEditWordCounts');
            if (countsBtn) {
                countsBtn.dataset.tip = tip;
                el.removeAttribute('data-tip');
            } else {
                el.dataset.tip = tip;
            }
        }

        window._getBookBaselineWords = _getBookBaselineWords;
        window._formatCompactWords = _formatCompactWords;
        window._updateEditWordDelta = _updateEditWordDelta;

        window.toggleEditWordCountFormat = function(e) {
            if (e && typeof e.stopPropagation === 'function') e.stopPropagation();
            _wordCountCompact = !_wordCountCompact;
            try {
                localStorage.setItem(WORD_COUNT_COMPACT_KEY, _wordCountCompact ? 'true' : 'false');
            } catch (err) {}
            _updateEditWordDelta();
            if (typeof refreshSceneSummary === 'function') {
                refreshSceneSummary();
            }
        };

        function _renderSprintBtn() {
            var btn = document.getElementById('sceneSprintBtn');
            if (!btn) return;
            if (!_sceneSprintEndAt) {
                btn.textContent = '⏱ 15m';
                btn.classList.remove('is-running', 'is-done');
                return;
            }
            var remMs = Math.max(0, _sceneSprintEndAt - Date.now());
            var totalSec = Math.ceil(remMs / 1000);
            var m = Math.floor(totalSec / 60);
            var s = totalSec % 60;
            if (remMs <= 0) {
                clearInterval(_sceneSprintTimer);
                _sceneSprintTimer = null;
                _sceneSprintEndAt = 0;
                btn.textContent = '✓ 15m!';
                btn.classList.remove('is-running');
                btn.classList.add('is-done');
                if (typeof sidebarShowToast === 'function') {
                    var deltaEl = document.getElementById('sceneEditWordDelta');
                    sidebarShowToast('Sprint complete! (' + (deltaEl ? deltaEl.textContent : '+0w') + ' this session)');
                }
                return;
            }
            btn.textContent = '⏱ ' + m + ':' + (s < 10 ? '0' + s : s);
            btn.classList.add('is-running');
            btn.classList.remove('is-done');
        }

        window.toggleSceneSprint = function(minutes) {
            if (_sceneSprintTimer) {
                clearInterval(_sceneSprintTimer);
                _sceneSprintTimer = null;
                _sceneSprintEndAt = 0;
                _renderSprintBtn();
                return;
            }
            var mins = Number(minutes) > 0 ? Number(minutes) : 15;
            _sceneSprintEndAt = Date.now() + mins * 60 * 1000;
            _renderSprintBtn();
            _sceneSprintTimer = setInterval(_renderSprintBtn, 1000);
            if (_pmView && _pmEditMode) _pmView.focus();
        };

        window.insertInlineTodoAtCaret = function() {
            if (!_pmView || !window._PM) return;
            if (!_pmEditMode) toggleSceneEdit();
            if (!_pmView || !_pmEditMode) return;
            var PM = window._PM;
            var state = _pmView.state;
            var $from = state.selection.$from;
            var insertPos = $from.depth >= 1 ? $from.after(1) : $from.pos;
            var annotNode = PM.mySchema.nodes.annotation.create({ raw: '<!-- TODO:  -->' });
            var wasDirty = _pmDirty;
            var tr = state.tr.insert(insertPos, annotNode);
            _pmView.dispatch(tr);
            hideInsertAffordance();
            setTimeout(function() {
                openAnnotationPopover(insertPos, annotNode, {
                    insertedFrom: { wasDirty: wasDirty, focusEditorAfterSave: true }
                });
            }, 0);
        };

        function toggleSceneEdit() {
            if (sceneParagraphSourceHasDraft()) { showUnsavedDialog({onContinue:toggleSceneEdit}); return; }
            if (_paragraphSourceDraft && !cancelParagraphSourceEdit(false)) return;
            if (typeof _sceneWrap !== 'undefined' && _sceneWrap.writing) return;
            // A snapshot has nowhere to save to, so reading is all it offers --
            // unless it is the demo, whose saves stay in the visitor's tab.
            if (!window._PM || (window.PROSEVIEW_STATIC && !window.PROSEVIEW_STATIC_EDITS)) return;
            if (_pmEditMode) {
                cancelSceneEdit();
                return;
            }
            if (!_pmView) {
                render();
                if (!_pmView) return;
            }
            // Back to editing, the "No changes" note from the last Cmd+S
            // has nothing left to say.
            var toast = document.getElementById('sidebarFileToast');
            if (toast && !toast.hidden && toast.textContent === SCENE_UNCHANGED_TOAST) toast.hidden = true;
            var anchor = _sceneReadingAnchor();
            _pmEditMode = true;
            _pmView.setProps({ editable: function() { return true; } });
            var editBar = document.getElementById('sceneEditBar');
            if (editBar) editBar.hidden = false;
            var btn = document.getElementById('sceneEditBtn');
            if (btn) {
                var label = btn.querySelector('.scene-toolbar-action-label');
                if (label) label.textContent = 'Cancel';
                btn.setAttribute('aria-pressed', 'true');
                btn.setAttribute('aria-label', 'Cancel editing (Esc)');
                btn.setAttribute('title', 'Cancel editing (Esc)');
            }
            var p = paths[curIdx];
            _pmOpenMtime = meta[p] && meta[p].mtime;
            _pmFrontmatterDraft = null;
            renderSceneFrontmatter(p);
            _pmEditStartWords = _countDocWords(_pmView.state.doc);
            _updateEditWordDelta();
            if (window._placeEditBar) window._placeEditBar();
            setPmDirty(false);
            _applyEditingProseClass();
            _maybeShowSceneDraftBanner(p);
            if (typeof _hideBookmarkHoverPin === 'function') _hideBookmarkHoverPin();
            if (typeof refreshSceneBookmarks === 'function') refreshSceneBookmarks();
            // Back to the caret of the last edit of this scene, unless the
            // writer has since put it somewhere else.
            if (_pmLastCaret && _pmLastCaret.path === p && _pmView.state.selection.head <= 1) {
                var size = _pmView.state.doc.content.size;
                var at = _pmView.state.doc.resolve(Math.max(0, Math.min(_pmLastCaret.pos, size)));
                _pmView.dispatch(_pmView.state.tr.setSelection(window._PM.TextSelection.near(at)));
            }
            // Pressing E does not move the page. A caret that is not on screen
            // goes to the paragraph being read, so typing does not jump either.
            _restoreSceneReadingAnchor(anchor);
            if (anchor) {
                var coords = null;
                try { coords = _pmView.coordsAtPos(_pmView.state.selection.head); } catch (e) {}
                var view = anchor.scrollEl.getBoundingClientRect();
                if (!coords || coords.top < view.top + 80 || coords.bottom > view.bottom - 80) {
                    // The first paragraph that starts on screen, clear of the
                    // editor's scroll margin, so placing the caret scrolls nothing.
                    var blocks = _sceneBlocks();
                    var block = null;
                    for (var i = 0; i < blocks.length && !block; i++) {
                        if (blocks[i].index >= anchor.index && blocks[i].dom.getBoundingClientRect().top >= view.top + 80) block = blocks[i].dom;
                    }
                    try {
                        if (!block) throw new Error('no paragraph on screen');
                        var pos = _pmView.posAtDOM(block, 0);
                        _pmView.dispatch(_pmView.state.tr.setSelection(window._PM.TextSelection.near(_pmView.state.doc.resolve(pos))));
                    } catch (e) {}
                }
            }
            _pmView.focus();
            _holdSceneReadingAnchor(anchor);
        }

        function _localIsoDate(dateObj) {
            var d = dateObj || new Date();
            var m = String(d.getMonth() + 1).padStart(2, '0');
            var day = String(d.getDate()).padStart(2, '0');
            return d.getFullYear() + '-' + m + '-' + day;
        }

        function _shortMonthDay(iso) {
            var match = /^(\d{4})-(\d{2})-(\d{2})/.exec(String(iso || ''));
            if (!match) return String(iso || '');
            var months = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
            var month = months[Number(match[2]) - 1] || match[2];
            var day = Number(match[3]);
            var currentYear = String(new Date().getFullYear());
            return match[1] === currentYear ? (month + ' ' + day) : (month + ' ' + day + ', ' + match[1]);
        }

        function _sceneLabelField() {
            return (typeof storyModel === 'object' && storyModel && storyModel.label_field)
                ? storyModel.label_field : 'label';
        }

        function _formatYamlScalar(value) {
            var s = String(value || '').trim();
            if (!s) return '';
            if (/^[A-Za-z0-9][A-Za-z0-9 _./()-]*$/.test(s)
                && !/^(true|false|null|yes|no|on|off)$/i.test(s)
                && s.indexOf(': ') < 0 && s.indexOf(' #') < 0) {
                return s;
            }
            return JSON.stringify(s);
        }

        // Items of a flow list's inside ("a, \"b, c\"") split on commas outside quotes.
        function _splitYamlFlowItems(inner) {
            var items = [];
            var cur = '';
            var quote = '';
            for (var i = 0; i < inner.length; i++) {
                var ch = inner[i];
                if (quote) {
                    cur += ch;
                    if (quote === '"' && ch === '\\') { cur += inner[++i] || ''; continue; }
                    if (ch === quote) quote = '';
                } else if (ch === '"' || ch === "'") {
                    quote = ch;
                    cur += ch;
                } else if (ch === ',') {
                    items.push(cur);
                    cur = '';
                } else {
                    cur += ch;
                }
            }
            items.push(cur);
            return items.map(_stripInlineYamlComment).filter(function(item) { return item; });
        }

        // Set or clear a scalar field in frontmatter text. When the field is a
        // list, only its first item (the one Proseview reads) changes; the rest
        // are kept. Mirrors update_frontmatter_scalar in scenes.py.
        function updateYamlScalarField(fmText, fieldName, newValue) {
            var clean = String(newValue || '').trim();
            var formatted = clean ? fieldName + ': ' + _formatYamlScalar(clean) : '';
            if (fmText === null || fmText === undefined || !String(fmText).trim()) {
                return formatted;
            }
            var escaped = fieldName.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
            var keyRe = new RegExp('^' + escaped + '\\s*:(.*)$');
            var lines = String(fmText).split('\n');
            var out = [];
            var found = false;
            for (var i = 0; i < lines.length; i++) {
                var km = keyRe.exec(lines[i]);
                if (!km) { out.push(lines[i]); continue; }
                found = true;
                var inlineVal = km[1].replace(/\s+#.*$/, '').trim();
                // The value runs until the next top-level key: indented lines
                // (block lists, folded text) and unindented "- item" lines.
                var valueLines = [];
                while (i + 1 < lines.length && /^(\s+\S|-(\s|$))/.test(lines[i + 1])) valueLines.push(lines[++i]);
                var listItems = null;
                var flow = inlineVal.charAt(0) === '[';
                if (flow) {
                    var close = inlineVal.lastIndexOf(']');
                    listItems = _splitYamlFlowItems(inlineVal.slice(1, close >= 0 ? close : inlineVal.length));
                } else if (!inlineVal && valueLines.length && valueLines.every(function(l) { return /^\s*-(\s|$)/.test(l) || /^\s*#/.test(l); })) {
                    listItems = valueLines.filter(function(l) { return /^\s*-(\s|$)/.test(l); })
                        .map(function(l) { return _stripInlineYamlComment(l.replace(/^\s*-\s*/, '')); })
                        .filter(function(item) { return item; });
                }
                if (listItems) {
                    var items = (clean ? [clean] : []).concat(listItems.slice(1)).map(_formatYamlScalar);
                    if (!items.length) continue;
                    if (flow) {
                        out.push(fieldName + ': [' + items.join(', ') + ']');
                    } else {
                        var first = valueLines.filter(function(l) { return /^\s*-/.test(l); })[0] || '';
                        var indent = first.slice(0, first.length - first.replace(/^\s+/, '').length);
                        out.push(fieldName + ':');
                        items.forEach(function(item) { out.push(indent + '- ' + item); });
                    }
                } else if (formatted) {
                    out.push(formatted);
                }
            }
            if (!found && formatted) out.push(formatted);
            return out.join('\n').replace(/^\n+|\n+$/g, '');
        }

        function _stripInlineYamlComment(raw) {
            var s = String(raw || '').trim();
            if (!s) return '';
            if (s[0] === '"' || s[0] === "'") {
                var q = s[0];
                for (var i = 1; i < s.length; i++) {
                    if (q === '"' && s[i] === '\\') { i++; continue; }
                    if (s[i] === q) return s.slice(1, i).trim();
                }
                return s.slice(1).trim();
            }
            return s.replace(/\s+#.*$/, '').trim();
        }

        function _extractScalarFromFmText(fmText, fieldName) {
            if (!fmText) return '';
            var escaped = fieldName.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
            var keyRe = new RegExp('^' + escaped + '\\s*:\\s*(.*)$');
            var lines = String(fmText).split('\n');
            for (var i = 0; i < lines.length; i++) {
                var m = keyRe.exec(lines[i]);
                if (!m) continue;
                var rawVal = m[1].trim();
                if (rawVal.startsWith('[')) {
                    var closeIdx = rawVal.indexOf(']');
                    var inner = closeIdx >= 0 ? rawVal.slice(1, closeIdx) : rawVal.slice(1);
                    return _stripInlineYamlComment(inner.split(',')[0] || '');
                }
                var val = _stripInlineYamlComment(rawVal);
                if (!val && i + 1 < lines.length && /^\s*-\s+(.*)$/.test(lines[i + 1])) {
                    val = _stripInlineYamlComment(lines[i + 1].replace(/^\s*-\s+/, ''));
                }
                return val;
            }
            return '';
        }

        function saveSceneLabelOnDisk(p, newLabel, triggerBtn, onDone) {
            if (_pmSaveInFlight) return;
            if (_pmEditMode && typeof paths !== 'undefined' && typeof curIdx === 'number' && paths[curIdx] === p) {
                if (typeof sidebarShowToast === 'function') {
                    sidebarShowToast('Save or cancel your open edits in this scene before changing its label.', true);
                }
                return;
            }
            var m = meta[p];
            if (!m || !m.abs_path) return;
            var fieldName = _sceneLabelField();
            var nextFm = updateYamlScalarField(m.frontmatter_text, fieldName, newLabel);
            var clean = String(newLabel || '').trim();
            if (triggerBtn) triggerBtn.disabled = true;

            // Register newly created labels in .proseview.yaml before writing the scene file so clearing it keeps the label available.
            var catalogNow = (typeof storyModel === 'object' && storyModel && Array.isArray(storyModel.label_catalog))
                ? storyModel.label_catalog : [];
            var isKnownLabel = !clean || catalogNow.some(function(entry) { return entry && entry.label === clean; });
            var canPersistSetting = !(typeof IS_STATIC_SNAPSHOT !== 'undefined' && IS_STATIC_SNAPSHOT)
                && !window.PROSEVIEW_STATIC && typeof _applyServerLabelMutation === 'function';
            var ensureRegistered = (!isKnownLabel && canPersistSetting)
                ? _applyServerLabelMutation({ label_add: { name: clean } }, false).catch(function() { return false; })
                : Promise.resolve(true);

            ensureRegistered.then(function() {
                _pendingSelfReloads++;
                if (_pendingSelfReloadTimer) clearTimeout(_pendingSelfReloadTimer);
                _pendingSelfReloadTimer = setTimeout(function() {
                    _pendingSelfReloads = 0;
                    _pendingSelfReloadTimer = null;
                }, 4000);

                return fetch('/save-scene', {
                    method: 'POST',
                    headers: pvHeaders(),
                    body: JSON.stringify({
                        abs_path: m.abs_path,
                        content: null,
                        open_mtime: m.mtime,
                        frontmatter: nextFm
                    })
                });
            }).then(function(r) {
                if (r.status === 409) {
                    throw new Error('File changed on disk — refresh before setting label.');
                }
                return r.json();
            }).then(function(data) {
                if (!data || !data.ok) {
                    throw new Error((data && data.error) || 'Could not update label.');
                }
                // A refresh that read the scene before this save can land
                // while it runs and replace meta[p]; that copy takes the new
                // label too, or the picker is redrawn from it as unlabelled
                // (seen on Linux CI: file and toast right, button "+ Label").
                [m, meta[p]].filter(function(entry, i, all) { return entry && all.indexOf(entry) === i; }).forEach(function(entry) {
                    entry.frontmatter_text = nextFm.trim() ? nextFm.trim() : null;
                    if (data.mtime) entry.mtime = data.mtime;
                    if (data.revision) entry.revision = data.revision;
                    entry.label = clean;
                    entry.fm = entry.fm || {};
                    if (clean) entry.fm[fieldName] = clean;
                    else delete entry.fm[fieldName];
                });
                if (typeof recomputeClientLabelSlots === 'function') recomputeClientLabelSlots();
                var openPath = (document.documentElement.dataset.view === 'scene'
                    && typeof paths !== 'undefined' && typeof curIdx === 'number' && curIdx >= 0)
                    ? paths[curIdx] : null;
                if (typeof syncAllLabelSurfaces === 'function') {
                    syncAllLabelSurfaces(openPath === p ? p : null);
                }
                if (typeof sidebarShowToast === 'function') {
                    sidebarShowToast(clean ? ('Label set to \u201c' + clean + '\u201d') : 'Label cleared');
                }
                if (typeof onDone === 'function') onDone();
            }).catch(function(err) {
                if (triggerBtn) triggerBtn.disabled = false;
                if (typeof sidebarShowToast === 'function') {
                    sidebarShowToast('Label update failed: ' + (err && err.message || 'unknown error'), true);
                }
            });
        }

        function _attachSceneLabelPopover(p, m, wrap, btn) {
            var currentLabel = (m && m.label) ? String(m.label).trim() : '';
            var menu = document.createElement('div');
            menu.className = 'scene-label-popover';
            menu.setAttribute('role', 'menu');
            menu.hidden = true;

            var docHandler = null;
            function closeMenu(restoreFocus) {
                if (menu.hidden) return;
                menu.hidden = true;
                btn.setAttribute('aria-expanded', 'false');
                if (docHandler) {
                    document.removeEventListener('mousedown', docHandler, true);
                    docHandler = null;
                }
                if (restoreFocus && btn.isConnected) btn.focus({preventScroll: true});
            }

            btn.addEventListener('click', function(ev) {
                ev.stopPropagation();
                if (!menu.hidden) {
                    closeMenu(false);
                    return;
                }
                if (typeof buildSceneLabelMenuPanel === 'function') {
                    buildSceneLabelMenuPanel({
                        container: menu,
                        titleText: 'Scene label',
                        currentLabel: currentLabel,
                        onSelect: function(selectedLabel) {
                            closeMenu(false);
                            saveSceneLabelOnDisk(p, selectedLabel, btn);
                        },
                        onAfterColorChange: function() {
                            // Re-tint the open trigger dot if this scene uses the recolored label.
                            var updated = meta[p];
                            var dotEl = btn.querySelector('.scene-label-dot, .fm-label-dot');
                            if (dotEl && updated) {
                                var nextColor = labelColorCssExpr(updated.label_slot);
                                if (nextColor) dotEl.style.setProperty('--label-color', nextColor);
                            }
                        },
                        onCancel: function() { closeMenu(true); },
                        onClose: function() { closeMenu(false); }
                    });
                }
                menu.hidden = false;
                btn.setAttribute('aria-expanded', 'true');
                docHandler = function(e) {
                    if (!wrap.contains(e.target)) closeMenu(false);
                };
                document.addEventListener('mousedown', docHandler, true);
            });

            menu.addEventListener('keydown', function(ev) {
                if (ev.key === 'Escape') {
                    ev.stopPropagation();
                    closeMenu(true);
                }
            });

            wrap.appendChild(menu);
        }

        function _canEditSceneLabelInline() {
            return !_pmEditMode
                && !(typeof IS_STATIC_SNAPSHOT !== 'undefined' && IS_STATIC_SNAPSHOT)
                && !(window.PROSEVIEW_STATIC && !window.PROSEVIEW_STATIC_EDITS);
        }

        function _buildSceneLabelPicker(p, m) {
            if (!_canEditSceneLabelInline()) return null;
            var currentLabel = (m && m.label) ? String(m.label).trim() : '';
            var colorExpr = (currentLabel && typeof labelColorCssExpr === 'function')
                ? labelColorCssExpr(m && m.label_slot) : '';

            var wrap = document.createElement('div');
            wrap.className = 'scene-label-picker';

            var btn = document.createElement('button');
            btn.type = 'button';
            btn.className = 'scene-label-picker-btn' + (currentLabel ? '' : ' is-empty');
            btn.setAttribute('aria-haspopup', 'menu');
            btn.setAttribute('aria-expanded', 'false');
            btn.title = currentLabel ? ('Scene label: ' + currentLabel + ' (click to change)') : 'Set scene label';

            if (currentLabel && colorExpr) {
                var dot = document.createElement('span');
                dot.className = 'scene-label-dot';
                dot.style.setProperty('--label-color', colorExpr);
                dot.setAttribute('aria-hidden', 'true');
                btn.appendChild(dot);
            }
            var txt = document.createElement('span');
            txt.textContent = currentLabel || '+ Label';
            var caret = document.createElement('span');
            caret.className = 'scene-label-caret';
            caret.setAttribute('aria-hidden', 'true');
            caret.textContent = '▾';
            btn.append(txt, caret);

            wrap.appendChild(btn);
            _attachSceneLabelPopover(p, m, wrap, btn);
            return wrap;
        }

        function _buildSceneFrontmatterActions(p) {
            if (typeof IS_STATIC_SNAPSHOT !== 'undefined' && IS_STATIC_SNAPSHOT) return null;
            var wrap = document.createElement('div');
            wrap.className = 'fm-head-actions';
            var labelPicker = _buildSceneLabelPicker(p, meta[p] || null);
            if (labelPicker) wrap.appendChild(labelPicker);

            var fm = (meta[p] && meta[p].fm) || {};
            var rawUpdated = fm.frontmatter_updated ? String(fm.frontmatter_updated).trim() : '';
            var match = /^(\d{4}-\d{2}-\d{2})/.exec(rawUpdated);
            var updatedIso = match ? match[1] : '';
            var todayIso = _localIsoDate(new Date());
            var mtimeSec = meta[p] && typeof meta[p].mtime === 'number' ? meta[p].mtime : 0;
            var mtimeIso = mtimeSec ? _localIsoDate(new Date(mtimeSec * 1000)) : '';
            var syncing = typeof isDiscussFrontmatterSyncRunning === 'function' && isDiscussFrontmatterSyncRunning(p);

            var age = document.createElement('span');
            // The sync date only matters beside the AI update, so it goes with it.
            age.className = 'fm-age ai-only';
            age.tabIndex = 0;
            var dot = document.createElement('span');
            dot.className = 'fm-dot';
            var ageText = document.createElement('span');
            var ageTip = '';

            if (syncing) {
                var agentName = typeof discussAgentLabel === 'function' ? discussAgentLabel() : 'the agent';
                ageText.textContent = 'Updating in ' + agentName + '…';
                ageTip = agentName + ' is updating the story fields from the prose.';
            } else if (updatedIso && updatedIso === todayIso) {
                dot.classList.add('is-fresh');
                ageText.textContent = 'Synced today';
                ageTip = 'The story fields above were last updated from the prose today.';
            } else if (updatedIso && mtimeIso && mtimeIso > updatedIso) {
                dot.classList.add('is-stale');
                ageText.textContent = 'Updated ' + _shortMonthDay(updatedIso) + ' · older than file';
                ageTip = 'The story fields were last updated from the prose on ' + _shortMonthDay(updatedIso) + ', and the scene has changed since (' + _shortMonthDay(mtimeIso) + '). They may be out of date.';
            } else if (updatedIso) {
                ageText.textContent = 'Updated ' + _shortMonthDay(updatedIso);
                ageTip = 'The story fields were last updated from the prose on ' + _shortMonthDay(updatedIso) + ', after the last change to the scene.';
            } else {
                ageText.textContent = 'Not updated yet';
                ageTip = 'The story fields have never been updated from the prose, so they may not match it. Use Draft an update to have the agent check them.';
            }
            if (ageTip) {
                age.dataset.tip = ageTip;
                age.setAttribute('aria-label', ageText.textContent + '. ' + ageTip);
            }
            age.append(dot, ageText);

            var syncBtn = document.createElement('button');
            syncBtn.type = 'button';
            syncBtn.className = 'fm-sync-btn ai-only';
            syncBtn.textContent = syncing ? 'Updating…' : 'Draft an update';
            syncBtn.disabled = !!syncing;
            var syncTip = 'Writes a request in the chat to update these story fields from the prose. Nothing is sent until you press Send.';
            syncBtn.dataset.tip = syncTip;
            syncBtn.setAttribute('aria-label', 'Draft an update of the story fields. ' + syncTip);
            syncBtn.addEventListener('click', function() {
                if (typeof syncSceneFrontmatterFromDiscuss === 'function') {
                    syncSceneFrontmatterFromDiscuss(syncBtn, p);
                }
            });

            wrap.append(age, syncBtn);
            return wrap;
        }

        function _buildSceneFrontmatterOptions(p, m) {
            var charMentions = (m && m.char_mentions) || {};
            var labelColor = (m && m.label && typeof labelColorCssExpr === 'function')
                ? labelColorCssExpr(m.label_slot) : '';
            return {
                labelField: _sceneLabelField(),
                labelColor: labelColor,
                onLabel: _canEditSceneLabelInline() ? function(wrap, btn) {
                    _attachSceneLabelPopover(p, m, wrap, btn);
                } : null,
                charMentions: charMentions,
                canLinkCharacter: function(name) {
                    var slug = String(name || '').toLowerCase().replace(/\s+/g, '-');
                    return !!(typeof bios === 'object' && bios && bios[slug]) || !!charMentions[name];
                },
                onCharacter: function(name) {
                    if (typeof openBio === 'function') openBio(name);
                },
                onTodoComplete: function(cb, todoText) {
                    if (typeof completeFmTodo === 'function' && m) {
                        completeFmTodo(cb, m.abs_path, todoText, m.mtime);
                    }
                }
            };
        }

        // The scene's frontmatter above its prose: highlighted while reading,
        // a YAML box in edit mode.
        function renderSceneFrontmatter(p) {
            var host = document.getElementById('sceneFrontmatter');
            if (!host) return;
            host.replaceChildren();
            var m = meta[p] || null;
            var text = m ? m.frontmatter_text : null;
            if (_pmEditMode && (text === null || text === undefined) && _pmFrontmatterDraft === null) {
                host.appendChild(addFrontmatterButton(function() {
                    _pmFrontmatterDraft = '';
                    renderSceneFrontmatter(p);
                    var area = host.querySelector('textarea');
                    if (area) area.focus();
                }));
            } else if (_pmEditMode) {
                var editor = frontmatterEditor(_pmFrontmatterDraft !== null ? _pmFrontmatterDraft : (text || ''), function(value) {
                    _pmFrontmatterDraft = value;
                    refreshSceneDirtyState();
                    _scheduleSceneDraftSave();
                });
                editor.querySelector('textarea').addEventListener('keydown', function(event) {
                    if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 's') {
                        event.preventDefault();
                        saveSceneEdit();
                    }
                });
                host.appendChild(editor);
            } else if (text !== null && text !== undefined) {
                host.appendChild(renderFrontmatterBlock(text, _buildSceneFrontmatterActions(p), _buildSceneFrontmatterOptions(p, m)));
            } else {
                var bare = document.createElement('div');
                bare.className = 'fm fm-bare';
                var addBtn = document.createElement('button');
                addBtn.type = 'button';
                addBtn.className = 'fm-add fm-add-scaffold';
                addBtn.dataset.absPath = (m && m.abs_path) || '';
                addBtn.title = 'Add starter YAML frontmatter keys (characters, where, when, goal, conflict, outcome)';
                addBtn.textContent = '+ Add frontmatter';
                bare.appendChild(addBtn);
                var bareLabelPicker = _buildSceneLabelPicker(p, m);
                if (bareLabelPicker) bare.appendChild(bareLabelPicker);
                host.appendChild(bare);
            }
        }

        function sceneEditorSerializer(PM) {
            var nodes = Object.assign({}, PM.defaultMarkdownSerializer.nodes, calloutSerializerNodes, footnoteSerializerNodes, obsidianSerializerNodes, {
                annotation: function(state, node) {
                    state.write(node.attrs.raw);
                    state.closeBlock(node);
                },
                raw_block: function(state, node) {
                    state.write(node.attrs.raw);
                    state.closeBlock(node);
                }
            });
            var marks = Object.assign({}, PM.defaultMarkdownSerializer.marks, obsidianSerializerMarks);
            return new PM.MarkdownSerializer(nodes, marks);
        }

        function serializeSceneEditorMarkdown() {
            if (!_pmView || !window._PM) return '';
            return serializeKeepingSource(_pmSourceBlocks, _pmView.state.doc, sceneEditorSerializer(window._PM));
        }

        function refreshSceneDirtyState() {
            if (!_pmView || !_pmEditMode) return false;
            var p = paths[curIdx];
            var savedFrontmatter = (meta[p] && meta[p].frontmatter_text) || '';
            // A pending save can still change disk even if undo has brought
            // the editor back to its previous contents. Keep guarding until
            // its response establishes the new saved document.
            var dirty = _pmSaveInFlight || !_pmSavedDoc || !_pmView.state.doc.eq(_pmSavedDoc)
                || _pmWrappingDirty || (_pmFrontmatterDraft !== null && _pmFrontmatterDraft !== savedFrontmatter);
            if (dirty !== _pmDirty) setPmDirty(dirty);
            return dirty;
        }

        function currentSceneLiveDocumentSnapshot() {
            if (!_pmView || !_pmDirty || !_pmEditMode || _pmOpenMtime === null || _pmOpenMtime === undefined) return null;
            return {content: serializeSceneEditorMarkdown(), base_mtime: _pmOpenMtime};
        }

        function saveSceneEdit(onSaved, exitEditMode, overwrite) {
            if (!_pmView || !_pmEditMode) return;
            if (!_pmDirty) return;
            if (_pmSaveInFlight) return;
            var p = paths[curIdx];
            var submittedDoc = _pmView.state.doc;
            var markdown = serializeSceneEditorMarkdown();
            var savedFrontmatter = (meta[p] && meta[p].frontmatter_text) || '';
            var frontmatter = _pmFrontmatterDraft !== null && _pmFrontmatterDraft !== savedFrontmatter
                ? _pmFrontmatterDraft : null;
            _pmSaveInFlight = true;
            showFrontmatterError(document.getElementById('sceneFrontmatter'), '');

            // Stay in edit mode while the request is in flight; reflect
            // progress in the pill instead of yanking the bar away.
            setPmSaving();

            // The save will trigger an SSE "reload" event via the server's
            // file-watcher invalidation. Mark it expected so reloadOrDefer
            // can swallow it (else we'd get a jolting full page reload).
            // A frontmatter change moves story fields the whole dashboard
            // shows, so that reload is wanted and is let through.
            if (frontmatter === null) _pendingSelfReloads++;
            if (_pendingSelfReloadTimer) clearTimeout(_pendingSelfReloadTimer);
            _pendingSelfReloadTimer = setTimeout(function() {
                _pendingSelfReloads = 0;
                _pendingSelfReloadTimer = null;
            }, 4000);

            var absPath = meta[p] && meta[p].abs_path;
            return fetch('/save-scene', {
                method: 'POST',
                headers: pvHeaders(),
                body: JSON.stringify({
                    abs_path: absPath,
                    content: markdown,
                    open_mtime: _pmOpenMtime,
                    frontmatter: frontmatter,
                    // Set only by the conflict dialog's explicit "mine wins".
                    // The server still backs up the version it replaces.
                    overwrite: !!overwrite,
                    // A save that applies or undoes a highlight suggestion is
                    // named so in History.
                    suggestion: window._pmNextSaveSuggestion || undefined
                })
            }).then(function(r) {
                if (r.status === 409) {
                    _pmSaveInFlight = false;
                    setPmDirty(true);
                    _pmConflictDraft = markdown;
                    var conflictButton = document.getElementById('sceneConflictReopen');
                    if (conflictButton) conflictButton.hidden = false;
                    openSceneConflictDialog();
                    return null;
                }
                return r.json();
            }).then(function(data) {
                if (!data) return;
                _pmSaveInFlight = false;
                if (!data.ok) {
                    setPmDirty(true);
                    var message = data.error || 'The scene could not be saved.';
                    if (!/frontmatter/i.test(message) || !showFrontmatterError(document.getElementById('sceneFrontmatter'), message)) {
                        if (typeof sidebarShowToast === 'function') {
                            sidebarShowToast('Save failed: ' + message, true);
                        } else {
                            sidebarShowToast('Save failed: ' + message, true);
                        }
                    }
                    return;
                }
                if (typeof data.content === 'string') markdown = data.content;
                _pmSourceBlocks = markdownSourceBlocks(_sceneWrapTokenizer, markdown, submittedDoc, sceneEditorSerializer(window._PM));
                _pmWrappingDirty = false;
                if (frontmatter !== null && meta[p]) {
                    meta[p].frontmatter_text = frontmatter.replace(/^\n+|\n+$/g, '') || null;
                    meta[p].label = _extractScalarFromFmText(meta[p].frontmatter_text, _sceneLabelField());
                    if (typeof recomputeClientLabelSlots === 'function') recomputeClientLabelSlots();
                    if (typeof syncAllLabelSurfaces === 'function') syncAllLabelSurfaces(null);
                    if (_pmFrontmatterDraft === frontmatter) _pmFrontmatterDraft = null;
                    _dashboardStale = true;
                }
                if (data.mtime) _pmOpenMtime = data.mtime;
                // meta is the baseline every later write reads: the next edit
                // session and the annotation endpoints. refreshContent() would
                // normally carry the new mtime in, but it is a no-op while the
                // editor is open and never retries, so our own save has to
                // advance it. Leaving it stale makes the *next* save look like
                // someone else changed the file underneath us.
                if (meta[p] && data.mtime) meta[p].mtime = data.mtime;
                if (meta[p] && data.revision) meta[p].revision = data.revision;
                var prevWords = (meta[p] && typeof meta[p].words === 'number') ? meta[p].words : _pmEditStartWords;
                var nextWords = _pmView ? _countDocWords(_pmView.state.doc) : prevWords;
                if (meta[p] && _pmView) meta[p].words = nextWords;
                if (nextWords !== prevWords) _dashboardStale = true;
                var netAdded = Math.max(0, nextWords - _pmEditStartWords);
                if (netAdded > 0) _pmSessionAddedWords = Math.max(_pmSessionAddedWords, netAdded);
                contents[p] = markdown;
                syncSceneWrappingLineNumbers(serializeSceneEditorMarkdown());
                _pmSavedDoc = submittedDoc;
                if (refreshSceneDirtyState()) {
                    setPmDirty(true);
                    return;
                }
                setPmSaved();
                _clearSceneDraft(p);
                clearSceneConflictState();
                if (typeof aiMarkAppliedProposalsSaved === 'function') aiMarkAppliedProposalsSaved();
                var historyPane = document.getElementById('sceneHistoryPane');
                if (historyPane && !historyPane.hidden && paths[curIdx] && typeof loadSceneHistory === 'function') {
                    loadSceneHistory(paths[curIdx]);
                }
                if (typeof loadSceneBeatMap === 'function' && paths[curIdx]) {
                    loadSceneBeatMap(paths[curIdx]);
                }
                var shouldOfferHook = _pmSessionAddedWords >= 200 && !_pmHookDismissed[p]
                    && !window.PROSEVIEW_STATIC && !_sceneTailHasNote(_pmView && _pmView.state.doc);
                if (exitEditMode !== false) cancelSceneEdit();
                if (shouldOfferHook) showSceneHookNudge(p);
                if (typeof onSaved === 'function') onSaved();
            }).catch(function(err) {
                _pmSaveInFlight = false;
                setPmDirty(true);
                var errMsg = (err && err.message) || 'unknown error';
                if (typeof sidebarShowToast === 'function') {
                    sidebarShowToast('Save failed: ' + errMsg, true);
                } else {
                    sidebarShowToast('Save failed: ' + errMsg, true);
                }
            });
        }

        function openSceneConflictDialog() {
            var dialog = document.getElementById('sceneConflictDialog');
            if (!dialog || !_pmConflictDraft) return;
            var status = document.getElementById('sceneConflictStatus');
            if (status) status.textContent = '';
            if (!dialog.open) dialog.showModal();
            var keep = dialog.querySelector('button');
            if (keep) keep.focus();
        }

        function keepEditingAfterConflict() {
            var dialog = document.getElementById('sceneConflictDialog');
            if (dialog && dialog.open) dialog.close('keep-editing');
            if (_pmView) _pmView.focus();
        }

        function currentConflictDraft() {
            // The writer may continue editing after the first 409. Use what is
            // in the editor now, not the snapshot captured at conflict time, so
            // no recovery action silently omits later work.
            return (_pmEditMode && _pmView) ? serializeSceneEditorMarkdown() : (_pmConflictDraft || '');
        }

        function clearSceneConflictState() {
            _pmConflictDraft = null;
            var conflictButton = document.getElementById('sceneConflictReopen');
            if (conflictButton) conflictButton.hidden = true;
            var dialog = document.getElementById('sceneConflictDialog');
            if (dialog && dialog.open) dialog.close('resolved');
        }

        function showConflictDiff() {
            var p = paths[curIdx];
            var absPath = meta[p] && meta[p].abs_path;
            if (!absPath) return;
            // A modal <dialog> renders in the top layer, so it would sit over
            // the diff overlay. Close it; closeDiffModal() brings it back.
            var dialog = document.getElementById('sceneConflictDialog');
            if (dialog && dialog.open) dialog.close('show-diff');
            openConflictDiffModal(absPath, currentConflictDraft());
        }

        function overwriteDiskWithConflictDraft() {
            var dialog = document.getElementById('sceneConflictDialog');
            if (dialog && dialog.open) dialog.close('overwrite');
            var overlay = document.getElementById('diffModalOverlay');
            if (overlay && !overlay.hidden) {
                // Drop the conflict chrome first so closeDiffModal() does not
                // read this as an unresolved conflict and reopen the dialog.
                document.getElementById('diffModalOverwriteBtn').hidden = true;
                closeDiffModal();
            }
            saveSceneEdit(null, false, true);
        }

        function copyConflictDraft() {
            var status = document.getElementById('sceneConflictStatus');
            var draft = currentConflictDraft();
            var copied = function() { if (status) status.textContent = 'Draft copied to the clipboard.'; };
            var failed = function() { if (status) status.textContent = 'Clipboard access was unavailable. Keep editing to preserve the draft.'; };
            if (navigator.clipboard && navigator.clipboard.writeText) navigator.clipboard.writeText(draft).then(copied, failed);
            else failed();
        }

        function reloadConflictDiskVersion() {
            var p = paths[curIdx];
            var dialog = document.getElementById('sceneConflictDialog');
            if (dialog && dialog.open) dialog.close('reload-disk');
            clearSceneConflictState();
            cancelSceneEdit();
            refreshContent([p]);
        }

        function cancelSceneEdit() {
            // The response still owns the acknowledged snapshot while a save
            // is in flight. Exiting now would let it mutate hidden editor
            // state and make the durable file disagree with the page.
            if (_pmSaveInFlight) return false;
            // Before anything changes the layout.
            var anchor = _sceneReadingAnchor();
            if (typeof aiDiscardAppliedProposals === 'function') aiDiscardAppliedProposals();
            _pmEditMode = false;
            _pmSaveInFlight = false;
            clearSceneConflictState();
            setPmDirty(false);
            _applyEditingProseClass();
            if (typeof _hideBookmarkHoverPin === 'function') _hideBookmarkHoverPin();
            if (typeof refreshSceneBookmarks === 'function') refreshSceneBookmarks();
            hideInsertAffordance();
            closeAnnotationPopover();
            if (typeof hideSelectionPill === 'function') hideSelectionPill();
            if (_pmView) _pmView.setProps({ editable: function() { return false; } });
            var editBar = document.getElementById('sceneEditBar');
            if (editBar) {
                editBar.hidden = true;
                editBar.classList.remove('is-saving', 'is-saved', 'is-dirty');
            }
            var btn = document.getElementById('sceneEditBtn');
            if (btn) {
                var label = btn.querySelector('.scene-toolbar-action-label');
                if (label) label.textContent = 'Edit';
                btn.removeAttribute('aria-pressed');
                btn.setAttribute('aria-label', 'Edit scene');
                btn.setAttribute('title', 'Edit scene in place (E)');
            }
            var p = paths[curIdx];
            // Where the caret was, so E picks up from there.
            if (_pmView) _pmLastCaret = {path: p, pos: _pmView.state.selection.head};
            var scrollEl = document.querySelector('#sceneModal .modal-content');
            var bodyEl = document.getElementById('modalBody');
            if (scrollEl && bodyEl) bodyEl.style.minHeight = scrollEl.scrollHeight + 'px';
            var wasDirty = _pmDirty;
            _pmFrontmatterDraft = null;
            if (wasDirty) _clearSceneDraft(p);
            else {
                if (_pmDraftTimer) { clearTimeout(_pmDraftTimer); _pmDraftTimer = null; }
                _removeSceneDraftBanner();
            }
            renderSceneFrontmatter(p);
            mountProseView(p);
            if (bodyEl) bodyEl.style.minHeight = '';
            _holdSceneReadingAnchor(anchor);
            return true;
        }

        // ── Local draft recovery (never writes to disk) ─────────────
        var _pmDraftTimer = null;

        function _sceneDraftBannerEl() {
            return document.getElementById('sceneDraftBannerHost');
        }

        function _removeSceneDraftBanner() {
            var existing = _sceneDraftBannerEl();
            if (existing) existing.remove();
        }

        function _clearSceneDraft(p) {
            if (_pmDraftTimer) { clearTimeout(_pmDraftTimer); _pmDraftTimer = null; }
            _removeSceneDraftBanner();
            if (p && typeof pvDraftClear === 'function') pvDraftClear('scene', p);
        }

        function _writeSceneDraftNow() {
            if (!_pmEditMode || !_pmView || !_pmDirty) return;
            var p = paths[curIdx];
            if (!p || typeof pvDraftWrite !== 'function') return;
            var savedFrontmatter = (meta[p] && meta[p].frontmatter_text) || '';
            var fmDraft = (_pmFrontmatterDraft !== null && _pmFrontmatterDraft !== savedFrontmatter)
                ? _pmFrontmatterDraft : null;
            pvDraftWrite('scene', p, {
                content: serializeSceneEditorMarkdown(),
                frontmatter: fmDraft,
                mtime: _pmOpenMtime
            });
        }

        function _scheduleSceneDraftSave() {
            if (!_pmEditMode || !_pmView) return;
            if (_pmDraftTimer) clearTimeout(_pmDraftTimer);
            _pmDraftTimer = setTimeout(function() {
                _pmDraftTimer = null;
                if (_pmDirty) _writeSceneDraftNow();
                else if (paths[curIdx] && typeof pvDraftClear === 'function') pvDraftClear('scene', paths[curIdx]);
            }, 400);
        }

        function _applySceneDraft(p, draft, contentDiffers, fmDiffers) {
            if (!_pmEditMode || !_pmView || !window._PM) return;
            if (contentDiffers) {
                var PM = window._PM;
                var tokenizer = obsidianWrapTokenizerForTables(tokenizerKeepingInlineHtml(PM.defaultMarkdownParser.tokenizer));
                var parser = new PM.MarkdownParser(
                    PM.mySchema,
                    tokenizer,
                    Object.assign({}, PM.defaultMarkdownParser.tokens, calloutParserTokens, footnoteParserTokens, obsidianParserTokens, {
                        html_block: {
                            node: 'annotation',
                            getAttrs: function(tok) { return { raw: tok.content.trim() }; }
                        },
                        html_inline: { ignore: true },
                        table_raw: { node: 'raw_block', getAttrs: function(tok) { return { raw: tok.content }; } }
                    })
                );
                var doc = parser.parse(draft.content);
                _pmSourceBlocks = markdownSourceBlocks(tokenizer, draft.content, doc, sceneEditorSerializer(PM));
                var tr = _pmView.state.tr.replaceWith(0, _pmView.state.doc.content.size, doc.content);
                _pmView.dispatch(tr);
            }
            if (fmDiffers) {
                _pmFrontmatterDraft = draft.frontmatter;
                renderSceneFrontmatter(p);
            }
            _removeSceneDraftBanner();
            refreshSceneDirtyState();
            _updateEditWordDelta();
            if (_pmView) _pmView.focus();
        }

        function _maybeShowSceneDraftBanner(p) {
            _removeSceneDraftBanner();
            if (window.PROSEVIEW_STATIC && !window.PROSEVIEW_STATIC_EDITS) return;
            if (!p || typeof pvDraftRead !== 'function' || typeof pvDraftBanner !== 'function') return;
            var draft = pvDraftRead('scene', p);
            if (!draft) return;
            var diskContent = typeof contents[p] === 'string' ? contents[p] : '';
            var diskFm = (meta[p] && meta[p].frontmatter_text) || '';
            var contentDiffers = typeof draft.content === 'string' && draft.content !== diskContent;
            var fmDiffers = draft.frontmatter !== null && draft.frontmatter !== undefined && draft.frontmatter !== diskFm;
            if (!contentDiffers && !fmDiffers) {
                pvDraftClear('scene', p);
                return;
            }
            var host = document.getElementById('sceneProseHost');
            if (!host || !host.parentNode) return;
            var baseMtime = _pmEditMode ? _pmOpenMtime : (meta[p] && meta[p].mtime);
            var stale = !!(draft.mtime && baseMtime && draft.mtime !== baseMtime);
            var banner = pvDraftBanner({
                draft: draft,
                stale: stale,
                onRestore: function() {
                    if (!_pmEditMode) {
                        toggleSceneEdit();
                    }
                    _applySceneDraft(p, draft, contentDiffers, fmDiffers);
                },
                onDiscard: function() {
                    _clearSceneDraft(p);
                }
            });
            if (!banner) return;
            banner.id = 'sceneDraftBannerHost';
            host.parentNode.insertBefore(banner, host);
        }

        window.addEventListener('pagehide', _writeSceneDraftNow);
        document.addEventListener('visibilitychange', function() {
            if (document.visibilityState === 'hidden') _writeSceneDraftNow();
        });

        window.addEventListener('beforeunload', function(event) {
            if (!_pmEditMode || !_pmDirty) return;
            _writeSceneDraftNow();
            event.preventDefault();
            event.returnValue = '';
        });

        window.toggleFormat = function(markName) {
            if (!_pmView || !window._PM) return;
            var PM = window._PM;
            var markType = _pmView.state.schema.marks[markName];
            if (markType) {
                PM.toggleMark(markType)(_pmView.state, _pmView.dispatch);
                _pmView.focus();
                if (window.refreshSelectionPillAfterFormat) window.refreshSelectionPillAfterFormat();
            }
        };

        window.toggleList = function(listType) {
            if (!_pmView || !window._PM) return;
            var PM = window._PM;
            var state = _pmView.state;
            var dispatch = _pmView.dispatch.bind(_pmView);
            var nodeType = state.schema.nodes[listType];
            var itemType = state.schema.nodes.list_item;
            if (!nodeType || !itemType) return;
            
            // The innermost list around the selection decides what happens:
            // the same kind is taken away, the other kind is switched in
            // place, and only text in no list is wrapped in one. Switching by
            // lifting the items out and wrapping them again nested the lists,
            // or threw inside ProseMirror when the selection spanned items.
            var listTypes = [state.schema.nodes.bullet_list, state.schema.nodes.ordered_list];
            var $from = state.selection.$from;
            var listDepth = 0;
            for (var i = $from.depth; i > 0; i--) {
                if (listTypes.indexOf($from.node(i).type) >= 0) {
                    listDepth = i;
                    break;
                }
            }

            if (listDepth && $from.node(listDepth).type === nodeType) {
                if (PM.liftListItem && PM.liftListItem(itemType)(state)) {
                    PM.liftListItem(itemType)(state, dispatch);
                }
            } else if (listDepth) {
                var list = $from.node(listDepth);
                var attrs = {};
                Object.keys(nodeType.spec.attrs || {}).forEach(function(name) {
                    if (name in list.attrs) attrs[name] = list.attrs[name];
                });
                dispatch(state.tr.setNodeMarkup($from.before(listDepth), nodeType, attrs));
            } else if (PM.wrapInList && PM.wrapInList(nodeType, { tight: true })(state)) {
                PM.wrapInList(nodeType, { tight: true })(state, dispatch);
            }
            _pmView.focus();
            if (window.refreshSelectionPillAfterFormat) window.refreshSelectionPillAfterFormat();
        };

        window.toggleBlockquote = function() {
            if (!_pmView || !window._PM) return;
            var PM = window._PM;
            var state = _pmView.state;
            var nodeType = state.schema.nodes.blockquote;
            if (!nodeType) return;
            
            var dispatch = _pmView.dispatch.bind(_pmView);
            
            var isActive = false;
            var $from = state.selection.$from;
            for (var i = $from.depth; i > 0; i--) {
                if ($from.node(i).type === nodeType) {
                    isActive = true;
                    break;
                }
            }

            if (isActive) {
                if (PM.lift && PM.lift(state)) {
                    PM.lift(state, dispatch);
                }
            } else {
                if (PM.wrapIn && PM.wrapIn(nodeType)(state)) {
                    PM.wrapIn(nodeType)(state, dispatch);
                }
            }
            _pmView.focus();
            if (window.refreshSelectionPillAfterFormat) window.refreshSelectionPillAfterFormat();
        };

        // The edit bar can be dragged by any part of it. A press that moves
        // a few pixels becomes a drag; one that doesn't stays a click, so
        // the buttons work as before. Where it was left is remembered and
        // used the next time edit mode opens. While text is selected the
        // bar sits just above the selection, and goes back once it clears.
        (function() {
            var editBar = document.getElementById('sceneEditBar');
            if (!editBar) return;

            var STORE_KEY = 'proseview-edit-bar-pos';
            var DRAG_THRESHOLD = 4;
            var originalParent = editBar.parentNode;
            var originalNextSibling = editBar.nextSibling;

            var pressed = false, isDragging = false, justDragged = false;
            var atSelection = false, selectingWithMouse = false, followFrame = 0;
            var downX = 0, downY = 0, startX = 0, startY = 0;

            function clampInView(left, top) {
                var w = editBar.offsetWidth, h = editBar.offsetHeight;
                return {
                    left: Math.max(0, Math.min(left, window.innerWidth - w)),
                    top: Math.max(0, Math.min(top, window.innerHeight - h))
                };
            }

            function float(left, top) {
                if (editBar.parentNode !== document.body) document.body.appendChild(editBar);
                editBar.style.position = 'fixed';
                editBar.style.margin = '0';
                editBar.style.bottom = 'auto';
                editBar.style.right = 'auto';
                editBar.style.transform = 'none';
                editBar.style.zIndex = '3000';
                var p = clampInView(left, top);
                editBar.style.left = p.left + 'px';
                editBar.style.top = p.top + 'px';
            }

            editBar.addEventListener('mousedown', function(e) {
                if (e.button !== 0) return;
                pressed = true;
                downX = e.clientX;
                downY = e.clientY;
                var rect = editBar.getBoundingClientRect();
                startX = e.clientX - rect.left;
                startY = e.clientY - rect.top;
                // Keep the editor's caret and selection; buttons already do.
                if (!e.target.closest('button')) e.preventDefault();
            });

            document.addEventListener('mousemove', function(e) {
                if (!pressed) return;
                if (!isDragging) {
                    if (Math.abs(e.clientX - downX) < DRAG_THRESHOLD &&
                        Math.abs(e.clientY - downY) < DRAG_THRESHOLD) return;
                    isDragging = true;
                    editBar.classList.add('is-dragging');
                }
                float(e.clientX - startX, e.clientY - startY);
                e.preventDefault();
            });

            document.addEventListener('mouseup', function() {
                pressed = false;
                if (!isDragging) return;
                isDragging = false;
                justDragged = true;
                atSelection = false;
                editBar.classList.remove('is-dragging');
                try {
                    localStorage.setItem(STORE_KEY, JSON.stringify({
                        left: parseFloat(editBar.style.left), top: parseFloat(editBar.style.top)
                    }));
                } catch (err) {}
                setTimeout(function() { justDragged = false; }, 0);
            });

            // The click that ends a drag should not press the button under it.
            editBar.addEventListener('click', function(e) {
                if (!justDragged) return;
                justDragged = false;
                e.stopPropagation();
                e.preventDefault();
            }, true);

            // Called when edit mode opens: put the bar where it was left.
            window._placeEditBar = function() {
                atSelection = false;
                editBar.classList.remove('is-at-selection');
                var saved = null;
                try { saved = JSON.parse(localStorage.getItem(STORE_KEY) || 'null'); } catch (err) {}
                if (saved && isFinite(saved.left) && isFinite(saved.top)) float(saved.left, saved.top);
                else if (window._resetEditBarPosition) window._resetEditBarPosition();
            };

            function followSelection() {
                followFrame = 0;
                if (!_pmView || !_pmEditMode || editBar.hidden || isDragging || selectingWithMouse) return;
                var sel = _pmView.state.selection;
                if (sel.empty) {
                    if (atSelection) window._placeEditBar();
                    return;
                }
                var start, end;
                try {
                    start = _pmView.coordsAtPos(sel.from);
                    end = _pmView.coordsAtPos(sel.to);
                } catch (err) { return; }
                editBar.classList.add('is-at-selection');
                var w = editBar.offsetWidth, h = editBar.offsetHeight;
                var oneLine = Math.abs(start.top - end.top) < 4;
                var x = oneLine ? (start.left + end.left) / 2 : start.left;
                var top = Math.min(start.top, end.top) - h - 22;
                if (top < 8) top = Math.max(start.bottom, end.bottom) + 22;
                float(x - w / 2, top);
                atSelection = true;
            }

            // The session dock stays parked where it was left; formatting
            // appears in the unified selection bar (#selectionPill) instead.
            window._editBarFollowSelection = function() {};

            // Wait for a mouse selection to finish before moving the bar.
            document.addEventListener('mousedown', function(e) {
                if (e.button === 0 && e.target.closest && e.target.closest('#sceneProseHost')) selectingWithMouse = true;
            }, true);
            document.addEventListener('mouseup', function() {
                if (!selectingWithMouse) return;
                selectingWithMouse = false;
                window._editBarFollowSelection();
            }, true);
            document.addEventListener('scroll', function() {
                if (atSelection) window._editBarFollowSelection();
            }, true);

            window._resetEditBarPosition = function() {
                editBar.classList.remove('is-at-selection');
                if (editBar.parentNode !== originalParent) {
                    originalParent.insertBefore(editBar, originalNextSibling);
                    editBar.style.position = '';
                    editBar.style.margin = '';
                    editBar.style.bottom = '';
                    editBar.style.right = '';
                    editBar.style.left = '';
                    editBar.style.top = '';
                    editBar.style.transform = '';
                    editBar.style.zIndex = '';
                }
            };
        })();

        // Pointing at an echo lights the other words in it, and pointing at a
        // repeated word lights its other uses.
        (function() {
            // An echo's words share data-hl-group; a repeated word's forms share
            // data-hl-repeat. A word marked by both lights both sets.
            var lit = null;
            function light(selector, on) {
                document.querySelectorAll(selector).forEach(function(el) {
                    el.classList.toggle('is-partner', on);
                });
            }
            document.addEventListener('mouseover', function(e) {
                var mark = e.target && e.target.closest
                    && e.target.closest('#sceneProseHost [data-hl-group], #sceneProseHost [data-hl-repeat]');
                var selector = mark ? ['data-hl-group', 'data-hl-repeat'].filter(function(attr) {
                    return mark.hasAttribute(attr);
                }).map(function(attr) {
                    return '#sceneProseHost [' + attr + '="' + CSS.escape(mark.getAttribute(attr)) + '"]';
                }).join(', ') : null;
                if (selector === lit) return;
                if (lit) light(lit, false);
                lit = selector;
                if (lit) light(lit, true);
            });
        })();

        // Re-entry helpers: jump straight into edit mode at the breadcrumb or tail,
        // carry a picked spark into the scene view, and offer a gentle hook note
        // after substantial sessions.
        var _pmSessionAddedWords = 0;
        var _pmHookDismissed = {};
        window._pickedReentrySpark = window._pickedReentrySpark || null;

        function _sceneTailHasNote(doc) {
            if (!doc) return false;
            var total = doc.content.size;
            var tailStart = Math.max(0, total - 900);
            var found = false;
            doc.nodesBetween(tailStart, total, function(node) {
                if (found) return false;
                if (node.type && node.type.name === 'annotation') {
                    var raw = String((node.attrs && node.attrs.raw) || '');
                    if (/<!--\s*NOTE(?:\[\w+\])?\s*:/i.test(raw)) {
                        found = true;
                        return false;
                    }
                }
            });
            return found;
        }

        function _placeCaretForReentry(focusBreadcrumb) {
            if (!_pmView || !window._PM) return;
            var PM = window._PM;
            var doc = _pmView.state.doc;
            var targetPos = doc.content.size;
            if (focusBreadcrumb) {
                var lastAnnotEnd = -1;
                doc.descendants(function(node, pos) {
                    if (node.type && node.type.name === 'annotation') {
                        lastAnnotEnd = pos + node.nodeSize;
                    }
                });
                if (lastAnnotEnd >= 0) targetPos = lastAnnotEnd;
            }
            var clamped = Math.max(0, Math.min(targetPos, doc.content.size));
            var sel = PM.TextSelection.near(doc.resolve(clamped), -1);
            var tr = _pmView.state.tr.setSelection(sel).scrollIntoView();
            _pmView.dispatch(tr);
            _pmView.focus();
        }

        function _scrollReadingToEnd() {
            var body = document.getElementById('modalBody');
            if (!body) return;
            var blocks = body.querySelectorAll('p, blockquote, li, h1, h2, h3, h4, pre');
            var last = null;
            for (var i = blocks.length - 1; i >= 0; i--) {
                if (blocks[i].textContent.trim() && blocks[i].offsetParent !== null) { last = blocks[i]; break; }
            }
            if (last) last.scrollIntoView({ block: 'center' });
        }

        window.openSceneAndEdit = function(scenePath, opts) {
            opts = opts || {};
            if (!scenePath) return false;
            if (!openSceneModal(scenePath)) return false;
            _pmSessionAddedWords = 0;
            var sparkBanner = document.getElementById('sceneReentrySparkBanner');
            var sparkText = document.getElementById('sceneReentrySparkText');
            if (sparkBanner && sparkText) {
                var sp = window._pickedReentrySpark;
                if (sp && sp.text && (!sp.scenePath || sp.scenePath === scenePath)) {
                    sparkText.textContent = (sp.label ? sp.label + ': ' : 'Next beat: ') + sp.text;
                    sparkBanner.hidden = false;
                } else {
                    sparkBanner.hidden = true;
                }
            }
            // Continue writing opens the scene for reading, at the lines
            // where the card's excerpt left off; Edit is one click away.
            if (opts.edit === false) {
                window.setTimeout(function() {
                    if (paths[curIdx] !== scenePath) return;
                    _scrollReadingToEnd();
                }, 30);
                return true;
            }
            var canEdit = !window.PROSEVIEW_STATIC || !!window.PROSEVIEW_STATIC_EDITS;
            if (!canEdit) return true;
            window.setTimeout(function() {
                if (paths[curIdx] !== scenePath) return;
                if (!_pmEditMode && typeof toggleSceneEdit === 'function') {
                    toggleSceneEdit();
                }
                _placeCaretForReentry(!!opts.focusBreadcrumb);
            }, 30);
            return true;
        };

        window.dismissSceneSparkBanner = function() {
            var el = document.getElementById('sceneReentrySparkBanner');
            if (el) el.hidden = true;
            window._pickedReentrySpark = null;
        };

        function showSceneHookNudge(scenePath) {
            var nudge = document.getElementById('sceneHookNudge');
            var input = document.getElementById('sceneHookInput');
            if (!nudge || !input) return;
            nudge.dataset.scenePath = scenePath || '';
            input.value = '';
            nudge.hidden = false;
        }

        window.dismissSceneHookNudge = function() {
            var nudge = document.getElementById('sceneHookNudge');
            if (!nudge) return;
            var p = nudge.dataset.scenePath || paths[curIdx];
            if (p) _pmHookDismissed[p] = true;
            nudge.hidden = true;
        };

        window.submitSceneHookNote = function() {
            var nudge = document.getElementById('sceneHookNudge');
            var input = document.getElementById('sceneHookInput');
            if (!nudge || !input) return;
            var note = String(input.value || '').replace(/-->/g, '--').trim();
            var p = nudge.dataset.scenePath || paths[curIdx];
            if (!note || !p || !meta[p]) {
                dismissSceneHookNudge();
                return;
            }
            var raw = String(contents[p] || '').replace(/\s+$/, '');
            var nextMarkdown = (raw ? raw + '\n\n' : '') + '<!-- NOTE: ' + note + ' -->\n';
            fetch('/save-scene', {
                method: 'POST',
                headers: pvHeaders(),
                body: JSON.stringify({
                    abs_path: meta[p].abs_path,
                    content: nextMarkdown,
                    open_mtime: meta[p].mtime,
                    frontmatter: null,
                    overwrite: false
                })
            }).then(function(r) { return r.json(); }).then(function(data) {
                if (!data || !data.ok) return;
                if (data.mtime) {
                    meta[p].mtime = data.mtime;
                    _pmOpenMtime = data.mtime;
                }
                contents[p] = nextMarkdown;
                _dashboardStale = true;
                _pmHookDismissed[p] = true;
                nudge.hidden = true;
                if (paths[curIdx] === p && !_pmEditMode && typeof mountProseView === 'function') {
                    mountProseView(p);
                }
                if (typeof sidebarShowToast === 'function') {
                    sidebarShowToast('Added NOTE for your next session.');
                }
            }).catch(function() {
                dismissSceneHookNudge();
            });
        };
