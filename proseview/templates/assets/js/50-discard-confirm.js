        // ── Confirm-on-discard dialog for Esc-out-of-edit ─────────────────
        // Returns true if the keydown should be considered handled (i.e. we
        // either cancelled cleanly or popped a confirmation; the caller
        // should stop further Esc handlers from also firing).
        function tryEscapeEditMode() {
            if (!_pmEditMode) return false;
            if (typeof sceneToolbarMenuIsOpen === 'function' && sceneToolbarMenuIsOpen()) {
                closeSceneToolbarMenus({ restoreFocus: true });
                return true;
            }
            if (!_pmDirty) {
                cancelSceneEdit();
                return true;
            }
            showUnsavedDialog();
            return true;
        }

        var _unsavedDialog = null;
        function showUnsavedDialog(options) {
            if (_unsavedDialog) return;
            options = options || {};
            var paragraphSource = typeof sceneParagraphSourceHasDraft === 'function' && sceneParagraphSourceHasDraft();
            var returnFocus = document.activeElement;
            var overlay = document.createElement('div');
            overlay.className = 'unsaved-dialog-overlay';
            overlay.innerHTML =
                '<div class="unsaved-dialog" role="dialog" aria-modal="true" aria-labelledby="unsavedDialogTitle">' +
                    '<div class="unsaved-dialog-title" id="unsavedDialogTitle">Unsaved changes</div>' +
                    '<div class="unsaved-dialog-body">You have unsaved edits in this scene. Save them before exiting edit mode?</div>' +
                    '<div class="unsaved-dialog-actions">' +
                        '<button type="button" class="unsaved-dialog-btn unsaved-dialog-cancel" data-action="cancel">Cancel</button>' +
                        '<button type="button" class="unsaved-dialog-btn unsaved-dialog-discard" data-action="discard">Discard</button>' +
                        '<button type="button" class="unsaved-dialog-btn unsaved-dialog-save" data-action="save">Save</button>' +
                    '</div>' +
                '</div>';
            document.body.appendChild(overlay);
            if (paragraphSource) overlay.querySelector('.unsaved-dialog-body').textContent = 'Save this paragraph’s Markdown before leaving?';
            _unsavedDialog = overlay;
            var inerted = Array.from(document.body.children).filter(function(el) {
                return el !== overlay && !el.inert;
            });
            inerted.forEach(function(el) { el.inert = true; });
            function close() {
                if (!_unsavedDialog) return;
                document.removeEventListener('keydown', onKey, true);
                _unsavedDialog.remove();
                _unsavedDialog = null;
                inerted.forEach(function(el) { el.inert = false; });
                if (returnFocus && returnFocus.isConnected && typeof returnFocus.focus === 'function') {
                    returnFocus.focus({preventScroll: true});
                }
            }
            function onKey(e) {
                if (e.key === 'Escape') {
                    e.preventDefault(); e.stopPropagation();
                    close();
                } else if (e.key === 'Tab') {
                    var controls = Array.from(overlay.querySelectorAll('button:not([disabled])'));
                    if (!controls.length) return;
                    var first = controls[0], last = controls[controls.length - 1];
                    if (e.shiftKey && document.activeElement === first) {
                        last.focus(); e.preventDefault(); e.stopPropagation();
                    } else if (!e.shiftKey && document.activeElement === last) {
                        first.focus(); e.preventDefault(); e.stopPropagation();
                    }
                }
            }
            overlay.addEventListener('click', function(e) {
                var btn = e.target.closest('button[data-action]');
                if (!btn && e.target === overlay) { close(); return; }
                if (!btn) return;
                var action = btn.dataset.action;
                close();
                if (action === 'save') {
                    if (paragraphSource) saveParagraphSourceEdit(options.onContinue);
                    else saveSceneEdit(options.onContinue);
                } else if (action === 'discard') {
                    var discarded = paragraphSource ? cancelParagraphSourceEdit(false) : cancelSceneEdit();
                    if (discarded !== false && typeof options.onContinue === 'function') {
                        options.onContinue();
                    }
                }
            });
            document.addEventListener('keydown', onKey, true);
            var saveBtn = overlay.querySelector('.unsaved-dialog-save');
            if (saveBtn) saveBtn.focus();
        }

        function parseAnnotationRaw(raw) {
            var p = parseCommentRaw(raw);
            if (p.kind === 'todo') return { tag: 'TODO', text: p.text, kind: p.kind, wrapper: p.wrapper };
            if (p.kind === 'bookmark') return { tag: 'BOOKMARK', text: p.text, kind: p.kind, wrapper: p.wrapper };
            if (p.kind === 'note') return { tag: p.tag || 'NOTE', text: p.text, kind: p.kind, wrapper: p.wrapper };
            return { tag: '', text: p.text, kind: p.kind, wrapper: p.wrapper };
        }

        function buildAnnotationRaw(tag, text, wrapper) {
            var upper = String(tag || '').trim().toUpperCase();
            if (upper === 'BOOKMARK') return buildCommentRaw({ kind: 'bookmark', text: text });
            if (upper === 'TODO') return buildCommentRaw({ kind: 'todo', text: text, wrapper: wrapper });
            if (upper === 'NOTE') return buildCommentRaw({ kind: 'note', tag: '', text: text, wrapper: wrapper });
            if (!upper || upper === 'COMMENT') return buildCommentRaw({ kind: 'comment', text: text, wrapper: wrapper });
            return buildCommentRaw({ kind: 'note', tag: upper.toLowerCase(), text: text, wrapper: wrapper });
        }

        function initAffordance(view) {
            var btn = document.getElementById('pmInsertAffordance');
            if (!btn) return;

            btn.onmouseenter = function() { clearTimeout(_pmAffordanceTimer); };
            btn.onmouseleave = function() { _pmAffordanceTimer = setTimeout(hideInsertAffordance, 180); };
            btn.onclick = function() {
                if (_pmAffordancePos < 0 || !_pmView) return;
                var PM = window._PM;
                var annotNode = createCommentNode(PM, { kind: 'todo', text: '' });
                var insertPos = _pmAffordancePos;
                var wasDirty = _pmDirty;
                var tr = _pmView.state.tr.insert(insertPos, annotNode);
                _pmView.dispatch(tr);
                hideInsertAffordance();
                setTimeout(function() { openAnnotationPopover(insertPos, annotNode, { insertedFrom: { wasDirty: wasDirty } }); }, 0);
            };

            view.dom.addEventListener('mousemove', function(e) {
                if (!_pmEditMode) { _pmAffordanceTimer = setTimeout(hideInsertAffordance, 180); return; }
                var p = e.target.closest && e.target.closest('p');
                if (!p || !view.dom.contains(p)) { _pmAffordanceTimer = setTimeout(hideInsertAffordance, 180); return; }
                clearTimeout(_pmAffordanceTimer);
                if (p !== _pmAffordancePara) {
                    _pmAffordancePara = p;
                    try { _pmAffordancePos = view.posAtDOM(p, 0) - 1; }
                    catch(err) { _pmAffordancePos = -1; }
                }
                if (_pmAffordancePos >= 0) {
                    var rect = p.getBoundingClientRect();
                    var prevSib = p.previousElementSibling;
                    var hasBookmarkRibbon = !!(prevSib && prevSib.classList && prevSib.classList.contains('pm-annotation-bookmark'));
                    btn.style.top = (rect.top + (hasBookmarkRibbon ? 26 : 2)) + 'px';
                    btn.style.left = (rect.left - 30) + 'px';
                    btn.hidden = false;
                }
            });

            view.dom.addEventListener('mouseleave', function() {
                _pmAffordanceTimer = setTimeout(hideInsertAffordance, 180);
            });
        }

        function hideInsertAffordance() {
            clearTimeout(_pmAffordanceTimer);
            var btn = document.getElementById('pmInsertAffordance');
            if (btn) btn.hidden = true;
            _pmAffordancePara = null;
            _pmAffordancePos = -1;
        }

        function openAnnotationPopover(nodePos, node, options) {
            if (!_pmView) return;
            var dom = _pmView.nodeDOM(nodePos);
            if (dom && dom._annotationStartEdit) {
                dom._annotationStartEdit(!!(options && options.autoSave), options && options.insertedFrom);
            }
        }

        function closeAnnotationPopover() {
            _pmAnnotationPos = -1;
            _pmAnnotationAutoSave = false;
        }

        function saveAnnotationPopover() {
            return;
        }

        function deleteAnnotationNode() {
            return;
        }

        window.onclick = e => {
        };
        function _sceneRowMatchesFilter(r, f) {
            const d = parseFloat(r.dataset.dlg), s = parseFloat(r.dataset.sent), rp = parseFloat(r.dataset.rep);
            const todos = parseInt(r.dataset.todos || '0', 10);
            const notes = parseInt(r.dataset.notes || '0', 10);
            const words = parseInt(r.dataset.words || '0', 10);
            const missingBeats = r.dataset.missingBeats === '1';
            if (f.startsWith('label:')) {
                const wanted = f.slice(6);
                const actual = r.dataset.label || '';
                return wanted === '__none__' ? !actual : actual === wanted;
            }
            return f === 'all'
                || (f === 'repetition' && rp > 25)
                || (f === 'clipped' && s < 8.5)
                || (f === 'talky' && d > 45)
                || (f === 'dense' && d < 8)
                || (f === 'todos' && todos > 0)
                || (f === 'notes' && notes > 0)
                || (f === 'stubs' && words < 200)
                || (f === 'missing-beats' && missingBeats)
                || (f.startsWith('status-') && r.dataset.status === f.slice(7));
        }

        function syncOverviewLabelFilter() {
            const sel = document.getElementById('issueFilter');
            if (!sel || typeof storyModel !== 'object' || !storyModel) return;
            const current = sel.value || 'all';
            const catalog = Array.isArray(storyModel.label_catalog) ? storyModel.label_catalog : [];
            // Rebuild only the trailing label optgroup/section after status-unknown.
            const options = Array.from(sel.options);
            const baseEnd = options.findIndex(o => o.value === 'status-unknown');
            if (baseEnd < 0) return;
            while (sel.options.length > baseEnd + 1) {
                sel.remove(baseEnd + 1);
            }
            if (catalog.length) {
                const sep = document.createElement('option');
                sep.disabled = true;
                sep.textContent = '──────';
                sel.appendChild(sep);
                catalog.forEach(function(entry) {
                    const opt = document.createElement('option');
                    opt.value = 'label:' + entry.label;
                    opt.textContent = 'Label: ' + entry.label + ' (' + entry.count + ')';
                    sel.appendChild(opt);
                });
                const noneOpt = document.createElement('option');
                noneOpt.value = 'label:__none__';
                noneOpt.textContent = 'No label';
                sel.appendChild(noneOpt);
            }
            if (Array.from(sel.options).some(o => o.value === current)) {
                sel.value = current;
            } else {
                sel.value = 'all';
            }
        }

        function syncOverviewTableLabels() {
            if (typeof meta !== 'object' || !meta) return;
            document.querySelectorAll('#sceneTable .scene-row').forEach(function(row) {
                const link = row.querySelector('.scene-table-link');
                const p = link && link.dataset.scenePath;
                if (!p || !meta[p]) return;
                const m = meta[p];
                const lbl = m.label ? String(m.label).trim() : '';
                const colorExpr = (lbl && typeof labelColorCssExpr === 'function') ? labelColorCssExpr(m.label_slot) : '';
                row.dataset.label = lbl;
                const cell = link.parentElement;
                if (!cell) return;
                const oldDot = cell.querySelector('.table-label-dot');
                if (oldDot) oldDot.remove();
                const tags = cell.querySelector('.scene-row-tags');
                if (tags) {
                    const oldPill = tags.querySelector('.label-pill');
                    if (oldPill) oldPill.remove();
                }
                if (lbl && colorExpr) {
                    const dot = document.createElement('span');
                    dot.className = 'table-label-dot';
                    dot.style.setProperty('--label-color', colorExpr);
                    dot.title = 'Label: ' + lbl;
                    dot.setAttribute('aria-hidden', 'true');
                    cell.insertBefore(dot, link);
                    if (tags) {
                        const pill = document.createElement('span');
                        pill.className = 'badge label-pill';
                        pill.style.setProperty('--label-color', colorExpr);
                        pill.textContent = lbl;
                        const todoOrNote = tags.querySelector('.todo-badge, .note-badge');
                        if (todoOrNote) tags.insertBefore(pill, todoOrNote);
                        else tags.appendChild(pill);
                    }
                }
            });
        }

        var _collapsedOverviewChapters = Object.create(null);

        function toggleOverviewChapter(btn) {
            if (!btn) return;
            var key = btn.dataset.chapterKey || '';
            if (!key) return;
            var collapsed = !_collapsedOverviewChapters[key];
            if (collapsed) _collapsedOverviewChapters[key] = true;
            else delete _collapsedOverviewChapters[key];
            btn.setAttribute('aria-expanded', collapsed ? 'false' : 'true');
            var row = btn.closest('.ch-row');
            if (row) row.classList.toggle('is-collapsed', collapsed);
            applyIssueFilter();
        }
        window.toggleOverviewChapter = toggleOverviewChapter;

        function applyIssueFilter() {
            const sel = document.getElementById('issueFilter');
            const f = sel ? sel.value : 'all';
            const table = document.getElementById('sceneTable');
            const sorted = !!(table && table.dataset.sortCol);
            const showChapters = f === 'all' && !sorted;
            document.querySelectorAll('#sceneTable .ch-row').forEach(function(r) {
                r.style.display = f === 'all' ? '' : 'none';
            });
            document.querySelectorAll('#sceneTable .scene-row').forEach(function(r) {
                var matches = _sceneRowMatchesFilter(r, f);
                if (matches && showChapters) {
                    var chKey = r.dataset.chapterKey || '';
                    if (chKey && _collapsedOverviewChapters[chKey]) matches = false;
                }
                r.style.display = matches ? '' : 'none';
            });
            document.querySelectorAll('.scene-overview-card').forEach(function(c) {
                c.style.display = _sceneRowMatchesFilter(c, f) ? '' : 'none';
            });
            // A chapter heading shows while any of its cards does; adding a
            // scene belongs to the whole chapter, so only with no filter.
            document.querySelectorAll('#sceneCardsGrid .scene-cards-chapter').forEach(function(h) {
                var shown = false;
                // In Cards each chapter is a lane: it hides as a whole.
                var lane = h.closest('.scene-cards-lane');
                if (lane) {
                    shown = Array.prototype.some.call(lane.querySelectorAll('.scene-overview-card'), function(c) { return c.style.display !== 'none'; });
                    lane.style.display = shown ? '' : 'none';
                    return;
                }
                for (var el = h.nextElementSibling; el && !el.classList.contains('scene-cards-chapter'); el = el.nextElementSibling) {
                    if (el.classList.contains('scene-overview-card') && el.style.display !== 'none') { shown = true; break; }
                }
                h.style.display = shown ? '' : 'none';
            });
            document.querySelectorAll('#sceneCardsGrid .scene-cards-add').forEach(function(a) {
                a.style.display = f === 'all' ? '' : 'none';
            });
        }

        // ── Overview scene cards ─────────────────────────────────────────
        // One card per scene: its summary, POV/place/time, and Goal /
        // Conflict / Outcome, all read from the scene's frontmatter. The
        // summary and the three beats can be edited on the card: click one,
        // type, and Enter (or clicking away) saves it to the scene file's
        // frontmatter; Esc puts it back.
        var CARD_STORY_FIELDS = [['goal', 'Goal'], ['conflict', 'Conflict'], ['outcome', 'Outcome']];
        var CARD_BEAT_TIPS = {
            goal: 'From goal: in this scene’s YAML frontmatter — what the POV character wants at the start of the scene.',
            conflict: 'From conflict: in this scene’s YAML frontmatter — what obstacle or friction stands in their way.',
            outcome: 'From outcome: in this scene’s YAML frontmatter — how the scene turns out (for example, yes-but or no-and).'
        };

        function _cardFm(m) {
            return (m && m.fm && typeof m.fm === 'object' && !Array.isArray(m.fm)) ? m.fm : {};
        }

        function _cardText(value) {
            if (value == null) return '';
            if (Array.isArray(value)) return value.map(function(v) { return String(v); }).join(', ');
            if (typeof value === 'object') return '';
            return _unquoteYamlScalar(String(value).trim());
        }

        // The page's frontmatter reader keeps a quoted YAML string's quotes
        // (a value with ": " in it has to be quoted); show the text inside.
        function _unquoteYamlScalar(s) {
            // A folded or literal block (summary: >) reads as its text.
            s = s.replace(/^[>|][+-]?\s+/, '');
            if (s.length >= 2 && s[0] === '"' && s[s.length - 1] === '"') {
                try { return JSON.parse(s); } catch (e) { return s.slice(1, -1); }
            }
            if (s.length >= 2 && s[0] === "'" && s[s.length - 1] === "'") {
                return s.slice(1, -1).replace(/''/g, "'");
            }
            return s;
        }

        function _cardsEditable() {
            return !(window.PROSEVIEW_STATIC && !window.PROSEVIEW_STATIC_EDITS);
        }

        // Save a change to scene p's frontmatter. The card may hold an old
        // copy of the scene (the dashboard does not refetch scenes as files
        // change), so the scene is read again first. change(m) gets it as it
        // is on disk now and returns {text, fields}: the whole new
        // frontmatter, and the fields it sets (null removes one) for the
        // page's copy. It throws to refuse, and the reason is shown.
        function saveSceneFrontmatter(p, change) {
            if (typeof _pmEditMode !== 'undefined' && _pmEditMode && typeof curIdx === 'number' && paths[curIdx] === p) {
                if (typeof sidebarShowToast === 'function') {
                    sidebarShowToast('Save or cancel your open edits in this scene first.', true);
                }
                return Promise.resolve(false);
            }
            if (!meta[p] || !meta[p].abs_path) return Promise.resolve(false);
            return fetch('/scene-data?path=' + encodeURIComponent(p), { cache: 'no-store' }).then(function(r) {
                return r.ok ? r.json() : null;
            }).catch(function() { return null; }).then(function(data) {
                var fresh = data && data.meta && data.meta[p];
                if (fresh) {
                    meta[p] = fresh;
                    if (data.contents && typeof data.contents[p] === 'string') contents[p] = data.contents[p];
                }
                var m = meta[p];
                var next = change(m);
                return fetch('/save-scene', {
                    method: 'POST',
                    headers: pvHeaders(),
                    body: JSON.stringify({ abs_path: m.abs_path, content: null, open_mtime: m.mtime, frontmatter: next.text })
                }).then(function(r) {
                    if (r.status === 409) throw new Error('the scene changed on disk while saving; try again');
                    return r.json();
                }).then(function(res) {
                    if (!res || !res.ok) throw new Error((res && res.error) || 'the save failed');
                    m.frontmatter_text = next.text.trim() ? next.text.trim() : null;
                    if (res.mtime) m.mtime = res.mtime;
                    if (res.revision) m.revision = res.revision;
                    m.fm = Object.assign({}, _cardFm(m));
                    Object.keys(next.fields || {}).forEach(function(key) {
                        var value = next.fields[key];
                        if (value == null || value === '') delete m.fm[key];
                        else m.fm[key] = value;
                    });
                    return true;
                });
            }).catch(function(err) {
                if (typeof sidebarShowToast === 'function') {
                    sidebarShowToast('Not saved: ' + ((err && err.message) || 'unknown error') + '.', true);
                }
                return false;
            });
        }
        window.saveSceneFrontmatter = saveSceneFrontmatter;

        // Save one story field, but only if it still says what the card
        // showed, never over a change made elsewhere to that same field.
        function saveSceneStoryField(p, field, shownValue, newValue) {
            return saveSceneFrontmatter(p, function(m) {
                if (_cardText(_cardFm(m)[field]) !== shownValue) {
                    throw new Error('its ' + field + ' changed in the file since; the card now shows it');
                }
                var value = _cardFm(m)[field];
                if (value != null && typeof value === 'object') {
                    throw new Error('its ' + field + ' is a list or a block; edit it in the scene');
                }
                var fields = {};
                fields[field] = newValue;
                return { text: updateYamlScalarField(m.frontmatter_text, field, newValue), fields: fields };
            });
        }
        window.saveSceneStoryField = saveSceneStoryField;

        function _rerenderOverviewCard(p, focusField) {
            var grid = document.getElementById('sceneCardsGrid');
            if (!grid) return;
            var old = Array.prototype.find.call(grid.querySelectorAll('.scene-overview-card'), function(c) { return c.dataset.scenePath === p; });
            if (!old) return;
            // Focus goes back to the field only if it has not moved on: a
            // save can finish after the writer clicked somewhere else.
            var active = document.activeElement;
            var focusHere = !active || active === document.body || old.contains(active);
            var card = _buildOverviewSceneCard(p);
            old.replaceWith(card);
            if (focusField && focusHere) {
                var target = card.querySelector('[data-field="' + focusField + '"]');
                if (target) target.focus({ preventScroll: true });
            }
            applyIssueFilter();
        }

        function _startCardFieldEdit(control, p, field, label, original) {
            var input = document.createElement('textarea');
            input.className = 'scene-card-field-input';
            input.rows = 1;
            input.value = original;
            input.dataset.field = field;
            input.setAttribute('aria-label', label + ' of ' + ((meta[p] && meta[p].title) || p));
            input.placeholder = control.dataset.placeholder || '';
            control.replaceWith(input);
            function fit() {
                input.style.height = 'auto';
                input.style.height = input.scrollHeight + 'px';
            }
            fit();
            input.focus();
            input.setSelectionRange(input.value.length, input.value.length);
            var done = false;
            function finish(save, keepFocus) {
                if (done) return;
                done = true;
                // Frontmatter fields are one line each.
                var value = input.value.replace(/\s*\n\s*/g, ' ').trim();
                var refocus = keepFocus ? field : '';
                if (!save || value === original) {
                    _rerenderOverviewCard(p, refocus);
                    return;
                }
                input.readOnly = true;
                input.classList.add('is-saving');
                saveSceneStoryField(p, field, original, value).then(function() {
                    _rerenderOverviewCard(p, refocus);
                });
            }
            input.addEventListener('input', fit);
            input.addEventListener('keydown', function(e) {
                if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) {
                    e.preventDefault();
                    finish(true, true);
                } else if (e.key === 'Escape') {
                    e.preventDefault();
                    e.stopPropagation();
                    finish(false, true);
                }
            });
            input.addEventListener('blur', function() { finish(true, false); });
        }

        // The text of one editable field: a button that turns into a text box.
        function _cardFieldControl(p, field, label, value, placeholder) {
            var text = _cardText(value);
            var editable = _cardsEditable() && !(value != null && typeof value === 'object');
            var el = document.createElement(editable ? 'button' : 'span');
            el.className = 'scene-card-field' + (text ? '' : ' is-empty');
            el.dataset.field = field;
            el.textContent = text || (editable ? placeholder : 'Not set in frontmatter');
            if (editable) {
                el.type = 'button';
                el.dataset.placeholder = placeholder;
                el.title = 'Edit the ' + label.toLowerCase() + ' (saved in this scene’s frontmatter)';
                el.addEventListener('click', function() { _startCardFieldEdit(el, p, field, label, text); });
            }
            return el;
        }

        function _buildOverviewSceneCard(p) {
            const m = meta[p] || {};
            const fm = _cardFm(m);
            const words = typeof m.words === 'number' ? m.words : 0;
            const todos = (m.todos ? m.todos.length : 0) + (m.fm_todos ? m.fm_todos.length : 0);
            const notes = m.notes ? m.notes.length : 0;
            const status = _cardText(fm.status);
            const missingBeats = (!_cardText(fm.goal) || !_cardText(fm.conflict)) ? '1' : '0';
            const card = document.createElement('article');
            card.className = 'scene-overview-card' + (words < 200 ? ' is-stub' : '');
            card.dataset.scenePath = p;
            card.dataset.chapterColor = '1';
            card.style.setProperty('--chapter-color', _cardChapterColor(m.chapter));
            card.dataset.dlg = String(m.dlg_pct || 0);
            card.dataset.sent = String(m.avg_sent || 0);
            card.dataset.rep = String(m.rep_pct || 0);
            // The same slug as the scene table's rows, so the status filter matches both.
            const statusSlug = status ? status.toLowerCase().replace(/[^a-z0-9]+/g, '-') : 'unknown';
            card.dataset.status = statusSlug;
            card.dataset.todos = String(todos);
            card.dataset.notes = String(notes);
            card.dataset.words = String(words);
            card.dataset.missingBeats = missingBeats;
            const lbl = m.label ? String(m.label).trim() : '';
            const colorExpr = (lbl && typeof labelColorCssExpr === 'function') ? labelColorCssExpr(m.label_slot) : '';
            card.dataset.label = lbl;
            if (lbl && colorExpr) {
                card.dataset.labelColor = '1';
                card.style.setProperty('--label-color', colorExpr);
            }

            const head = document.createElement('div');
            head.className = 'scene-overview-card-head';
            head.dataset.n = String(paths.indexOf(p) + 1);
            const link = document.createElement('a');
            link.href = 'javascript:void(0)';
            link.className = 'scene-overview-card-title scene-table-link';
            link.dataset.scenePath = p;
            link.textContent = m.title || p;
            link.onclick = function() { openSceneModal(p); };
            const wordsBadge = document.createElement('span');
            wordsBadge.className = 'scene-overview-card-words' + (words < 200 ? ' is-stub' : '');
            wordsBadge.textContent = words.toLocaleString() + 'w' + (words < 200 ? ' · stub (< 200w)' : '');
            wordsBadge.dataset.tip = words < 200
                ? 'Short draft / stub: this scene has fewer than 200 words of prose and still needs drafting.'
                : 'Prose words in this scene (excluding YAML frontmatter and HTML comments).';
            head.append(link, wordsBadge);
            if (_cardsEditable()) {
                // Scene actions: one anchored menu, built by lazy/card-tools.js on first use.
                const wrap = document.createElement('div');
                wrap.className = 'scene-toolbar-menu-wrap scene-card-more-wrap';
                const more = document.createElement('button');
                more.type = 'button';
                more.className = 'scene-card-more';
                more.setAttribute('aria-label', 'Scene actions for ' + (m.title || p));
                more.setAttribute('aria-haspopup', 'dialog');
                more.setAttribute('aria-expanded', 'false');
                more.title = 'Add a plan, a TODO, a note or a new scene, or change the status';
                more.innerHTML = '<svg viewBox="0 0 24 24" aria-hidden="true" focusable="false"><circle cx="5" cy="12" r="1.6"/><circle cx="12" cy="12" r="1.6"/><circle cx="19" cy="12" r="1.6"/></svg>';
                more.addEventListener('click', function() { withCardTools(function(tools) { tools.toggleMenu(more, p); }); });
                wrap.appendChild(more);
                head.appendChild(wrap);
            }
            card.appendChild(head);

            const sub = document.createElement('div');
            sub.className = 'scene-overview-card-sub';
            const metaParts = [m.chapter || ''];
            const pov = _cardText(fm.pov);
            const where = _cardText(fm.where) || _cardText(fm.location);
            const when = _cardText(fm.when);
            if (pov) metaParts.push('POV: ' + pov);
            if (where) metaParts.push(where);
            if (when) metaParts.push(when);
            sub.textContent = metaParts.filter(Boolean).join(' · ');
            card.appendChild(sub);

            const summary = document.createElement('p');
            summary.className = 'scene-overview-card-summary';
            summary.appendChild(_cardFieldControl(p, 'summary', 'Summary', fm.summary, 'Add a one-line summary'));
            card.appendChild(summary);

            const beats = document.createElement('dl');
            beats.className = 'scene-overview-card-beats';
            CARD_STORY_FIELDS.forEach(function(pair) {
                const field = pair[0];
                const label = pair[1];
                const row = document.createElement('div');
                row.className = 'scene-overview-card-beat' + (!_cardText(fm[field]) ? ' is-missing' : '');
                const dt = document.createElement('dt');
                dt.textContent = label;
                dt.dataset.tip = CARD_BEAT_TIPS[field] || '';
                const dd = document.createElement('dd');
                dd.appendChild(_cardFieldControl(p, field, label, fm[field], 'Add ' + label.toLowerCase()));
                row.append(dt, dd);
                beats.appendChild(row);
            });
            card.appendChild(beats);

            // The planning note (note: in the frontmatter), when the scene has one.
            // A scene without one gets it from the card's menu.
            if (_cardText(fm.note) || _cardNoteOpen[p]) {
                const note = document.createElement('div');
                note.className = 'scene-overview-card-note';
                const label = document.createElement('span');
                label.className = 'scene-overview-card-note-label';
                label.textContent = 'Note';
                note.append(label, _cardFieldControl(p, 'note', 'Note', fm.note, 'Add a planning note'));
                card.appendChild(note);
            }

            const foot = document.createElement('div');
            foot.className = 'scene-overview-card-foot';
            if (lbl && colorExpr) {
                const lp = document.createElement('span');
                lp.className = 'badge label-pill';
                lp.style.setProperty('--label-color', colorExpr);
                const dot = document.createElement('span');
                dot.className = 'label-pill-dot';
                lp.append(dot, document.createTextNode(lbl));
                foot.appendChild(lp);
            }
            // As in the scene table: almost every scene is a draft, so only
            // a status that differs from it gets a tag.
            if (status && ['draft', 'drafted'].indexOf(statusSlug) === -1) {
                const st = document.createElement('span');
                st.className = 'badge status-badge status-' + statusSlug;
                st.textContent = status;
                foot.appendChild(st);
            }
            if (todos > 0) {
                const tb = document.createElement('span');
                tb.className = 'badge todo-badge';
                tb.title = todos + ' TODO(s)';
                tb.textContent = todos + ' todo';
                foot.appendChild(tb);
            }
            if (notes > 0) {
                const nb = document.createElement('span');
                nb.className = 'badge note-badge';
                nb.title = notes + ' note(s)';
                nb.textContent = notes + ' note';
                foot.appendChild(nb);
            }
            const plans = _cardPlansFor(p);
            if (plans.length) {
                const cb = document.createElement('a');
                cb.className = 'badge scene-card-plans';
                const open = plans.filter(function(c) { return c.status === 'open'; }).length;
                cb.textContent = plans.length === 1 ? plans[0].number : plans.length + ' plans';
                cb.title = plans.map(function(c) { return c.number + ' · ' + c.title + (c.status === 'open' ? '' : ' (closed)'); }).join('\n');
                cb.href = plans.length === 1 ? '#/plan/' + encodeURIComponent(plans[0].number) : 'javascript:void(0)';
                if (plans.length > 1) cb.addEventListener('click', function(e) {
                    e.preventDefault();
                    const more = card.querySelector('.scene-card-more');
                    if (more) withCardTools(function(tools) { tools.toggleMenu(more, p); });
                });
                if (!open) cb.classList.add('is-closed');
                foot.appendChild(cb);
            }
            if (foot.childNodes.length) card.appendChild(foot);
            return card;
        }

        window.renderOverviewSceneCards = function() {
            const grid = document.getElementById('sceneCardsGrid');
            if (!grid) return;
            // A field being typed in keeps its card until it is saved, and an
            // open card menu or new-scene box stays where it is.
            if (grid.querySelector('.scene-card-field-input, .scene-card-prompt-input, .scene-card-more[aria-expanded="true"]')) return;
            grid.replaceChildren();
            if (typeof paths === 'undefined' || typeof meta === 'undefined') return;
            // Grouped by chapter, as in the Table. A chapter's heading can add
            // a planned scene at its end. In Cards each chapter is a lane, its
            // name in a narrow column at the left; on the Board, a column.
            var board = grid.classList.contains('is-board');
            var chapter = null, into = grid, cardsInto = grid;
            paths.forEach(function(p, i) {
                var ch = String((meta[p] && meta[p].chapter) || '');
                var chapterId = _cardChapterId(p);
                if (chapterId !== chapter) {
                    chapter = chapterId;
                    if (board) {
                        into = document.createElement('section');
                        into.className = 'scene-board-col';
                        into.style.setProperty('--chapter-color', _cardChapterColor(ch));
                        grid.appendChild(into);
                        cardsInto = into;
                    } else {
                        into = document.createElement('section');
                        into.className = 'scene-cards-lane';
                        into.style.setProperty('--chapter-color', _cardChapterColor(ch));
                        cardsInto = document.createElement('div');
                        cardsInto.className = 'scene-cards-lane-body';
                        grid.appendChild(into);
                    }
                    var mine = paths.filter(function(q) { return _cardChapterId(q) === chapterId; });
                    var head = document.createElement('div');
                    head.className = 'scene-cards-chapter';
                    var dot = document.createElement('i');
                    dot.className = 'scene-cards-chapter-dot';
                    dot.setAttribute('aria-hidden', 'true');
                    head.style.setProperty('--chapter-color', _cardChapterColor(ch));
                    head.appendChild(dot);
                    var h = document.createElement('h3');
                    h.textContent = _cardChapterLabel(ch);
                    var facts = document.createElement('span');
                    var chWords = mine.reduce(function(n, q) { return n + ((meta[q] && typeof meta[q].words === 'number') ? meta[q].words : 0); }, 0);
                    facts.textContent = mine.length + (mine.length === 1 ? ' scene' : ' scenes') + ' · ' + chWords.toLocaleString() + ' words';
                    head.append(h, facts);
                    into.appendChild(head);
                    if (!board) {
                        into.setAttribute('aria-label', h.textContent);
                        into.appendChild(cardsInto);
                    }
                    if (_cardsEditable() && !window.PROSEVIEW_STATIC) {
                        var add = _cardAddButton(mine[mine.length - 1], h.textContent);
                        if (board) into._addButton = add; else head.appendChild(add);
                    }
                }
                cardsInto.appendChild(_buildOverviewSceneCard(p));
                // On the Board, adding a scene sits at the foot of its column.
                var next = paths[i + 1];
                if (board && into._addButton && (!next || _cardChapterId(next) !== chapterId)) into.appendChild(into._addButton);
            });
            applyIssueFilter();
            _cardPlansLoad(grid);
        };

        // Each chapter's color, as on the Timeline's book map: the chapters
        // in book order, cycling through the eight story colors.
        function _cardChapterId(path) {
            var scene = meta[path] || {};
            return String(scene.chapter_id || scene.chapter || '');
        }

        function _cardChapterColor(ch) {
            var key = String(ch || ''), seen = [];
            for (var i = 0; i < paths.length; i++) {
                var c = String((meta[paths[i]] && meta[paths[i]].chapter) || '');
                if (seen.indexOf(c) === -1) seen.push(c);
                if (c === key) break;
            }
            return 'var(--story-c' + ((seen.length - 1) % 8) + ')';
        }

        function _cardChapterLabel(ch) {
            if (!ch) return 'No chapter';
            return /^\d+$/.test(ch) ? 'Chapter ' + ch : ch;
        }

        function _cardAddButton(afterPath, chapterLabel) {
            var btn = document.createElement('button');
            btn.type = 'button';
            btn.className = 'scene-cards-add';
            btn.textContent = '+ Add a scene';
            btn.setAttribute('aria-label', 'Add a scene at the end of ' + chapterLabel);
            btn.title = 'Add an empty scene (status: sketch) at the end of this chapter';
            btn.addEventListener('click', function() { withCardTools(function(tools) { tools.addAtEnd(btn, afterPath); }); });
            return btn;
        }

        // Plans linked to the scene itself (not its chapter or the whole
        // book), from the same list as the scene toolbar's Plans menu.
        function _cardPlansFor(p) {
            if (typeof _scenePlans === 'undefined' || !_scenePlans || !_scenePlans.list) return [];
            return _scenePlans.list.filter(function(c) { return (c.scenes || []).indexOf(p) !== -1; });
        }

        function _cardPlansLoad(grid) {
            if (window.PROSEVIEW_STATIC || typeof scenePlansLoad !== 'function') return;
            if (_scenePlans && _scenePlans.list) return;
            scenePlansLoad().then(function(list) {
                if (!list || !list.length) return;
                // Only the cards with a linked plan are drawn again, and not
                // one being typed in or with its menu open.
                Array.prototype.forEach.call(grid.querySelectorAll('.scene-overview-card'), function(card) {
                    var p = card.dataset.scenePath;
                    if (!_cardPlansFor(p).length || card.querySelector('.scene-card-field-input, .scene-card-more[aria-expanded="true"]')) return;
                    _rerenderOverviewCard(p);
                });
            });
        }
        window.rerenderOverviewSceneCard = _rerenderOverviewCard;

        // Open a card's note for typing, adding the row when it has none.
        var _cardNoteOpen = Object.create(null);
        window.editOverviewCardNote = function(p) {
            _cardNoteOpen[p] = true;
            _rerenderOverviewCard(p);
            delete _cardNoteOpen[p];
            var grid = document.getElementById('sceneCardsGrid');
            var card = grid && Array.prototype.find.call(grid.querySelectorAll('.scene-overview-card'), function(c) { return c.dataset.scenePath === p; });
            var control = card && card.querySelector('button.scene-card-field[data-field="note"]');
            if (control) control.click();
        };

        // On load: Table or Cards as last chosen. After a scene is added the
        // page reloads; come back to the cards, at the new scene, ready to
        // type its summary.
        (function reopenCardsAfterPlan() {
            var planned = null, saved = null;
            try { planned = sessionStorage.getItem('proseview-planned-scene'); sessionStorage.removeItem('proseview-planned-scene'); } catch (e) {}
            // Table, Cards or Board, as the writer last left it.
            try { saved = localStorage.getItem('proseview.sceneView'); } catch (e) {}
            if (!planned) {
                if (saved === 'cards' || saved === 'board' || saved === 'grid') setTimeout(function() { window.setOverviewSceneView(saved); }, 0);
                return;
            }
            setTimeout(function() {
                if (typeof paths === 'undefined' || paths.indexOf(planned) === -1) return;
                if (typeof showTab === 'function' && typeof currentTab !== 'undefined' && currentTab !== 'outline') showTab('outline');
                window.setOverviewSceneView(saved === 'board' || saved === 'grid' ? saved : 'cards');
                var grid = document.getElementById('sceneCardsGrid');
                var card = grid && Array.prototype.find.call(grid.querySelectorAll('.scene-overview-card'), function(c) { return c.dataset.scenePath === planned; });
                if (!card) return;
                card.scrollIntoView({ block: 'center' });
                var summary = card.querySelector('button.scene-card-field[data-field="summary"]');
                if (summary) summary.click();
            }, 0);
        })();

        // Outline › Grid (lazy/grid.js): chapters across; storylines,
        // characters and arcs down. The filter is for the scene list views.
        var _gridLoading = null;
        function _showOverviewGrid(show, after) {
            var view = document.getElementById('sceneGridView');
            var filter = document.getElementById('issueFilter');
            if (filter) {
                filter.disabled = show;
                filter.title = show ? 'The filter applies to Table, Cards and Board' : filter.dataset.titleWas || filter.title;
            }
            if (!show) { if (view) view.hidden = true; return; }
            if (!view && after) {
                view = document.createElement('div');
                view.id = 'sceneGridView';
                view.className = 'scene-grid-view';
                after.parentNode.insertBefore(view, after.nextSibling);
            }
            if (!view) return;
            view.hidden = false;
            if (window.proseviewGrid) { window.proseviewGrid.render(view); return; }
            if (!view.firstChild) view.innerHTML = '<div class="analysis-skeleton" aria-hidden="true"></div><span class="sr-only" role="status">Loading the grid…</span>';
            if (!_gridLoading) {
                var load = function(tag, props) {
                    return new Promise(function(resolve, reject) {
                        document.head.appendChild(Object.assign(document.createElement(tag), props, {onload: resolve, onerror: reject}));
                    });
                };
                _gridLoading = Promise.all([load('link', {rel: 'stylesheet', href: '/assets/lazy/grid.css'}), load('script', {src: '/assets/lazy/grid.js'})]);
                _gridLoading.then(function() { var v = document.getElementById('sceneGridView'); if (v && !v.hidden) window.proseviewGrid.render(v); }, function() {
                    _gridLoading = null;
                    var v = document.getElementById('sceneGridView');
                    if (v) v.innerHTML = '<p class="scene-grid-empty" role="alert">The grid could not load. Choose Grid again to retry.</p>';
                });
            }
        }
        (function() { var f = document.getElementById('issueFilter'); if (f) f.dataset.titleWas = f.title; })();

        // lazy/card-tools.js: the card menu, adding a TODO and adding a scene.
        var _cardTools = null;
        function withCardTools(fn) {
            if (!_cardTools) {
                _cardTools = new Promise(function(resolve, reject) {
                    var script = document.createElement('script');
                    script.src = '/assets/lazy/card-tools.js';
                    script.onload = function() { window.proseviewCardTools ? resolve(window.proseviewCardTools) : reject(); };
                    script.onerror = reject;
                    document.head.appendChild(script);
                });
                _cardTools.catch(function() { _cardTools = null; });
            }
            _cardTools.then(fn, function() {
                if (typeof sidebarShowToast === 'function') sidebarShowToast('Scene actions could not load. Reload the page to try again.', true);
            });
        }

        window.setOverviewSceneView = function(mode) {
            const table = document.getElementById('sceneTable');
            const grid = document.getElementById('sceneCardsGrid');
            if (mode !== 'cards' && mode !== 'board' && mode !== 'grid') mode = 'table';
            const showCards = mode === 'cards' || mode === 'board';
            const showGrid = mode === 'grid';
            try { localStorage.setItem('proseview.sceneView', mode); } catch (e) {}
            // The Board's styles load the first time it is shown.
            if (mode === 'board' && !document.getElementById('sceneBoardCss')) {
                const css = document.createElement('link');
                css.id = 'sceneBoardCss';
                css.rel = 'stylesheet';
                css.href = '/assets/lazy/board.css';
                // Unseen until then, so it never shows as unstyled cards.
                if (grid) grid.style.visibility = 'hidden';
                css.onload = css.onerror = function() { if (grid) grid.style.visibility = ''; };
                document.head.appendChild(css);
            }
            if (grid) grid.classList.toggle('is-board', mode === 'board');
            // Drawn each time they are shown, from the scenes as they are now.
            if (showCards && grid) window.renderOverviewSceneCards();
            if (table) table.hidden = showCards || showGrid;
            if (grid) grid.hidden = !showCards;
            _showOverviewGrid(showGrid, grid || table);
            ['table', 'cards', 'board', 'grid'].forEach(function(m) {
                const btn = document.getElementById('sceneView' + m.charAt(0).toUpperCase() + m.slice(1) + 'Btn');
                if (!btn) return;
                btn.classList.toggle('is-active', m === mode);
                btn.setAttribute('aria-pressed', m === mode ? 'true' : 'false');
            });
            _syncCardsWrap(grid, mode === 'cards');
            applyIssueFilter();
            _markCardsOverflow(grid);
        };

        // Cards: a chapter's scenes stay on one row and scroll sideways, or
        // wrap onto more rows. One row is the default.
        function _cardsWrapOn() {
            try { return localStorage.getItem('proseview.cardsWrap') === 'wrap'; } catch (e) { return false; }
        }
        function _syncCardsWrap(grid, show) {
            if (!grid) return;
            grid.classList.toggle('is-nowrap', !_cardsWrapOn());
            var btn = document.getElementById('sceneCardsWrapBtn');
            if (!btn && show) {
                var cardsBtn = document.getElementById('sceneViewCardsBtn'), sw = cardsBtn && cardsBtn.closest('.scene-view-switch');
                if (!sw) return;
                btn = document.createElement('button');
                btn.type = 'button';
                btn.id = 'sceneCardsWrapBtn';
                btn.className = 'scene-view-btn scene-cards-wrap-btn';
                btn.innerHTML = '<svg viewBox="0 0 16 16" aria-hidden="true" focusable="false"><path d="M2 4h12M2 8h9a2 2 0 0 1 0 4H8m0 0 1.5-1.5M8 12l1.5 1.5M2 12h3" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round"/></svg><span>Wrap</span>';
                btn.title = 'Wrap each chapter’s scenes onto more rows, instead of one row you scroll sideways';
                btn.addEventListener('click', function() {
                    try { localStorage.setItem('proseview.cardsWrap', _cardsWrapOn() ? 'nowrap' : 'wrap'); } catch (e) {}
                    _syncCardsWrap(document.getElementById('sceneCardsGrid'), true);
                    _markCardsOverflow(document.getElementById('sceneCardsGrid'));
                });
                sw.insertAdjacentElement('afterend', btn);
            }
            if (!btn) return;
            btn.hidden = !show;
            btn.setAttribute('aria-pressed', _cardsWrapOn() ? 'true' : 'false');
        }

        // The Outline's sideways views scroll with the trackpad or Shift+wheel
        // and show no scroll bars of their own: an edge with more beyond it
        // fades instead. pvMarkSideScroll(el) keeps those fades current.
        function pvMarkSideScroll(el) {
            if (!el) return;
            var room = el.scrollWidth - el.clientWidth;
            el.classList.toggle('has-more', room > 1 && el.scrollLeft < room - 1);
            el.classList.toggle('has-less', room > 1 && el.scrollLeft > 1);
            if (!el._fadeWatch) {
                el._fadeWatch = true;
                el.addEventListener('scroll', function() { pvMarkSideScroll(el); }, { passive: true });
            }
        }
        window.pvMarkSideScroll = pvMarkSideScroll;
        function _markCardsOverflow(grid) {
            if (!grid) return;
            if (grid.classList.contains('is-board')) pvMarkSideScroll(grid);
            else grid.classList.remove('has-more', 'has-less');
            grid.querySelectorAll('.scene-cards-lane-body').forEach(pvMarkSideScroll);
            pvMarkSideScroll(document.querySelector('#sceneGridView .scene-grid-scroll'));
        }
        window.addEventListener('resize', function() { _markCardsOverflow(document.getElementById('sceneCardsGrid')); });
