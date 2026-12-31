(function () {
    'use strict';

        let vaultSetupOptions = [];
        let vaultSetupPreview = 0;

        function vaultBookRequest(path, data) {
            return fetch(path, data === undefined ? {} : {
                method: 'POST', headers: pvHeaders(), body: JSON.stringify(data)
            }).then(async response => {
                const data = await response.json();
                if (!response.ok || !data.ok) throw new Error(data.error || 'Could not complete book setup.');
                return data;
            });
        }

        function vaultSetupValues() {
            const selector = document.getElementById('vaultBookChoice');
            const option = vaultSetupOptions[Number(selector.value)];
            return {
                manuscript_path: option ? option.path : document.getElementById('vaultCustomPath').value,
                longform_index: option ? option.index || '' : '',
                parts: document.getElementById('vaultParts').checked,
                chapter_per_file: document.getElementById('vaultChapterPerFile').checked,
                natural_sort: document.getElementById('vaultNaturalSort').checked,
                exclude_dirs: document.getElementById('vaultExcludedDirs').value.split(',').map(s => s.trim()).filter(Boolean),
                characters_path: document.getElementById('vaultCharactersPath').value
            };
        }

        function vaultSetupError(message) {
            const el = document.getElementById('manuscriptChooserError');
            el.textContent = message || '';
            el.hidden = !message;
        }

        function previewVaultSetup() {
            const revision = ++vaultSetupPreview;
            const summary = document.getElementById('vaultBookPreview');
            const submit = document.getElementById('vaultUseBook');
            const share = document.getElementById('vaultShareBook');
            submit.disabled = true;
            share.disabled = true;
            summary.textContent = 'Checking the book setup…';
            vaultSetupError('');
            vaultBookRequest('/api/book/setup/preview', vaultSetupValues()).then(result => {
                if (revision !== vaultSetupPreview) return;
                const scenes = result.scene_count + (result.scene_count === 1 ? ' scene' : ' scenes');
                const chapters = result.chapter_count + (result.chapter_count === 1 ? ' chapter' : ' chapters');
                summary.textContent = result.path + ' · ' + scenes + ' · ' + chapters +
                    (result.excluded.length ? ' · Excludes ' + result.excluded.join(', ') : '');
                if (result.shared_layout) {
                    summary.textContent += '. This vault uses the layout in .proseview.yaml. Save there to change it.';
                } else if (result.shared_options) {
                    summary.textContent += '. The preview uses options from .proseview.yaml.';
                }
                submit.disabled = result.shared_layout;
                share.disabled = false;
            }).catch(error => {
                if (revision !== vaultSetupPreview) return;
                summary.textContent = '';
                vaultSetupError(error.message);
            });
        }

        function selectVaultSetup(option) {
            document.getElementById('vaultManualFolder').hidden = !!option;
            const fields = option || {};
            document.getElementById('vaultParts').checked = !!fields.parts;
            document.getElementById('vaultChapterPerFile').checked = !!fields.chapter_per_file;
            document.getElementById('vaultNaturalSort').checked = !!fields.natural_sort;
            document.getElementById('vaultExcludedDirs').value = (fields.exclude_dirs || []).join(', ');
            document.getElementById('vaultCharactersPath').value = fields.characters_path || 'story-bible/characters';
            previewVaultSetup();
        }

        function openManuscriptChooser() {
            const dialog = document.getElementById('manuscriptChooser');
            const start = () => {
                if (!dialog.open) dialog.showModal();
                vaultSetupError('');
                const selector = document.getElementById('vaultBookChoice');
                selector.replaceChildren();
                document.getElementById('vaultUseBook').disabled = true;
                document.getElementById('vaultShareBook').disabled = true;
                document.getElementById('vaultBookPreview').textContent = 'Finding book folders and drafts…';
                vaultBookRequest('/api/book/setup').then(data => {
                    vaultSetupOptions = data.options;
                    const current = data.current;
                    let currentIndex = -1;
                    vaultSetupOptions.forEach((option, index) => {
                        const label = document.createElement('option');
                        label.value = String(index);
                        label.textContent = option.name + (option.index ? ' · ' + option.index : '') +
                            (option.unsupported ? ' · Single-file draft' : '');
                        label.disabled = !!option.unsupported;
                        selector.append(label);
                        if (!option.unsupported && ((option.index && option.index === current.longform_index) ||
                            (!option.index && !current.longform_index && option.path === current.manuscript_path.replace(/\/$/, ''))))
                            currentIndex = index;
                    });
                    const manual = document.createElement('option');
                    manual.value = 'manual';
                    manual.textContent = 'Enter another folder…';
                    selector.append(manual);
                    if (currentIndex < 0) currentIndex = vaultSetupOptions.findIndex(option => !option.unsupported);
                    selector.value = currentIndex < 0 ? 'manual' : String(currentIndex);
                    selector.onchange = () => selectVaultSetup(vaultSetupOptions[Number(selector.value)]);
                    dialog.querySelectorAll('input').forEach(input => input.onchange = previewVaultSetup);
                    const chosen = vaultSetupOptions[currentIndex];
                    const same = chosen && (chosen.index ? chosen.index === current.longform_index
                        : chosen.path === current.manuscript_path.replace(/\/$/, '')) && !data.errors.length;
                    selectVaultSetup(same ? {...chosen, ...current} : chosen);
                }).catch(error => vaultSetupError(error.message));
            };
            if (typeof sidebarRunAfterDirtyGuard === 'function') sidebarRunAfterDirtyGuard(start);
            else start();
        }

        function saveManuscriptChoice(share) {
            const action = share ? 'share' : 'save';
            vaultBookRequest('/api/book/setup/' + action, vaultSetupValues()).then(() => {
                location.href = location.pathname;
            }).catch(error => vaultSetupError(error.message));
        }

        function shareVaultBookSetup() {
            vaultBookRequest('/api/book/setup').then(data =>
                vaultBookRequest('/api/book/setup/share', data.current)
            ).then(() => sidebarShowToast('Saved book setup to .proseview.yaml.'))
             .catch(error => sidebarShowToast(error.message, true));
        }

        function openVaultBookPicker() {
            const dialog = document.getElementById('vaultOpenDialog');
            const list = document.getElementById('vaultOpenList');
            list.textContent = '';
            document.getElementById('vaultOpenError').textContent = '';
            dialog.showModal();
            vaultBookRequest('/api/books/open').then(data => {
                if (!data.books.length) return;
                const title = document.createElement('p');
                title.textContent = 'Recent books and Obsidian vaults';
                list.append(title);
                data.books.forEach(book => {
                    const button = document.createElement('button');
                    button.type = 'button';
                    button.textContent = book.name;
                    button.dataset.bookChoice = '';
                    button.title = book.path;
                    button.onclick = () => switchVaultBook(book.path);
                    list.append(button);
                });
            }).catch(error => document.getElementById('vaultOpenError').textContent = error.message);
        }

        function switchVaultBook(path) {
            const dialog = document.getElementById('vaultOpenDialog');
            const status = document.getElementById('vaultOpenError');
            if (dialog.dataset.switching) return;
            const probe = new Event('beforeunload', {cancelable: true});
            window.dispatchEvent(probe);
            if (probe.defaultPrevented) {
                status.textContent = 'Save or discard your unsaved edits before opening another book.';
                return;
            }
            function setSwitching(switching) {
                dialog.dataset.switching = switching ? 'true' : '';
                dialog.querySelectorAll('[data-book-choice]').forEach(button => button.disabled = switching);
            }
            setSwitching(true);
            status.textContent = '';
            vaultBookRequest('/api/books/open', {path: path}).then(data => {
                if (data.cancelled || data.path === repoRoot) {
                    setSwitching(false);
                    if (!data.cancelled) dialog.close();
                    return;
                }
                status.textContent = 'Opening the book…';
                let attempts = 0;
                function waitForBook() {
                    if (++attempts > 60) {
                        setSwitching(false);
                        status.textContent = 'The book is taking longer to open. Reload to try again.';
                        return;
                    }
                    fetch('/api/books/open', {cache: 'no-store'}).then(response => response.json()).then(result => {
                        if (result.current === data.path) location.href = '/';
                        else setTimeout(waitForBook, 400);
                    }).catch(() => setTimeout(waitForBook, 400));
                }
                setTimeout(waitForBook, 400);
            }).catch(error => {
                setSwitching(false);
                status.textContent = error.message;
            });
        }

        function longformQuitGate(path, anchor, run, cancel) {
            if (typeof longformIndex === 'undefined' || !longformIndex) {
                run({});
                return;
            }
            vaultBookRequest('/api/longform/quit-check', {path: path}).then(state => {
                if (!state.requires_quit) {
                    run({index_revision: state.revision});
                    return;
                }
                const pop = document.createElement('div');
                pop.className = 'pv-obsidian-popover';
                pop.setAttribute('role', 'dialog');
                pop.setAttribute('aria-label', 'Quit Obsidian before continuing');
                const note = document.createElement('p');
                note.textContent = 'Quit Obsidian before continuing. You can keep managing scenes here in Proseview.';
                const actions = document.createElement('div');
                actions.className = 'pv-obsidian-popover-actions';
                const stop = document.createElement('button');
                stop.type = 'button';
                stop.textContent = 'Cancel';
                const next = document.createElement('button');
                next.type = 'button';
                next.textContent = 'Continue';
                function dismiss() {
                    pop.remove();
                    document.removeEventListener('keydown', onKey);
                    document.removeEventListener('click', onOutside, true);
                }
                function abort() {
                    dismiss();
                    if (cancel) cancel();
                    if (anchor && anchor.isConnected) anchor.focus();
                }
                function onKey(event) {
                    if (event.key === 'Escape') {
                        event.stopImmediatePropagation();
                        event.preventDefault();
                        abort();
                    }
                }
                function onOutside(event) {
                    if (!pop.contains(event.target)) abort();
                }
                stop.onclick = abort;
                next.onclick = () => {
                    next.disabled = true;
                    vaultBookRequest('/api/longform/quit-check', {path: path}).then(fresh => {
                        if (fresh.running === true) {
                            note.textContent = 'Obsidian is still running. Quit it and click Continue again.';
                            next.disabled = false;
                            return;
                        }
                        dismiss();
                        run({obsidian_quit_confirmed: fresh.running === null, index_revision: state.revision});
                    }).catch(error => {
                        note.textContent = error.message;
                        next.disabled = false;
                    });
                };
                actions.append(stop, next);
                pop.append(note, actions);
                if (anchor && typeof _positionObsidianPopover === 'function') _positionObsidianPopover(pop, anchor);
                else document.body.append(pop);
                document.addEventListener('keydown', onKey, true);
                setTimeout(() => { if (pop.isConnected) document.addEventListener('click', onOutside, true); }, 0);
                next.focus();
            }).catch(error => {
                if (cancel) cancel();
                sidebarShowToast(error.message, true);
            });
        }

        (function initLongformSceneManager() {
            const manager = document.getElementById('longformSceneManager');
            if (!manager) return;
            const status = document.getElementById('longformSceneStatus');
            const from = document.getElementById('longformMoveScene');
            const placement = document.getElementById('longformMovePlacement');
            const after = document.getElementById('longformMoveAfter');
            const move = document.getElementById('longformMoveButton');
            const unlisted = document.getElementById('longformUnlisted');
            let order;
            function sceneOption(entry) {
                const hint = entry.divider ? ' (chapter divider)' : entry.exists ? '' : ' (missing)';
                return new Option('  '.repeat(entry.depth) + entry.name + hint, entry.name);
            }
            function showDestinations() {
                const intoChapter = placement.value === 'move_into_chapter';
                const choices = intoChapter
                    ? order.indexed.filter(entry => entry.depth === 0)
                    : order.indexed;
                const options = choices.map(sceneOption);
                if (!intoChapter) options.unshift(new Option('Start of book', ''));
                after.replaceChildren(...options);
            }
            placement.addEventListener('change', showDestinations);
            function reloadOrder() {
                move.disabled = true;
                status.textContent = 'Checking the scene list…';
                vaultBookRequest('/api/longform/scenes').then(data => {
                    status.textContent = '';
                    const previousScene = from.value;
                    const previousDestination = after.value;
                    order = data;
                    from.replaceChildren(...data.indexed.map(sceneOption));
                    if (data.indexed.some(entry => entry.name === previousScene)) from.value = previousScene;
                    const intoChapter = placement.querySelector('option[value="move_into_chapter"]');
                    intoChapter.disabled = !data.indexed.some(entry => entry.depth > 0);
                    if (intoChapter.disabled) placement.value = 'move';
                    showDestinations();
                    if (Array.from(after.options).some(option => option.value === previousDestination)) {
                        after.value = previousDestination;
                    }
                    move.disabled = data.indexed.length < 2;
                    unlisted.replaceChildren();
                    data.indexed.filter(entry => entry.divider).forEach(entry => {
                        const li = document.createElement('li');
                        const link = document.createElement('a');
                        link.href = '#/file/' + encodeURIComponent(entry.path);
                        link.textContent = entry.name;
                        li.append(link, ' · Chapter divider. Add prose to count it as a scene.');
                        unlisted.append(li);
                    });
                    data.unlisted.forEach(entry => {
                        const li = document.createElement('li');
                        const link = document.createElement('a');
                        link.href = '#/file/' + encodeURIComponent(entry.path);
                        link.textContent = entry.name;
                        li.append(link, ' · Not in index ');
                        [['add', 'Add to index'], ['ignore', 'Ignore']].forEach(([operation, label]) => {
                            const button = document.createElement('button');
                            button.type = 'button';
                            button.textContent = label;
                            button.onclick = () => edit(operation, entry.name, '', button);
                            li.append(button, ' ');
                        });
                        unlisted.append(li);
                    });
                }).catch(error => status.textContent = error.message);
            }
            function edit(operation, name, target, button) {
                if (!order) return;
                button.disabled = true;
                vaultBookRequest('/api/longform/edit', {operation, name, after: target, revision: order.revision})
                    .then(() => { sessionStorage.setItem('proseview-longform-manager', 'open'); location.reload(); })
                    .catch(error => { status.textContent = error.message; button.disabled = false; });
            }
            manager.addEventListener('toggle', () => { if (manager.open) reloadOrder(); });
            manager.addEventListener('longform-membership-change', reloadOrder);
            if (sessionStorage.getItem('proseview-longform-manager') === 'open') {
                sessionStorage.removeItem('proseview-longform-manager');
                manager.open = true;
            }
            if (manager.open) reloadOrder();
            document.getElementById('longformReorder').onsubmit = event => {
                event.preventDefault();
                if (from.value === after.value) {
                    status.textContent = 'Choose a different destination.';
                    return;
                }
                edit(placement.value, from.value, after.value, move);
            };
            document.getElementById('longformNewScene').onsubmit = event => {
                event.preventDefault();
                const submit = event.submitter;
                if (submit) submit.disabled = true;
                vaultBookRequest('/api/scenes/plan', {
                    title: document.getElementById('longformNewSceneName').value,
                    template: typeof pvDefaultTemplate === 'function' ? pvDefaultTemplate() : null
                })
                    .then(data => {
                        if (data.warning) {
                            reloadOrder();
                            sidebarShowToast(data.warning, true);
                            if (submit) submit.disabled = false;
                            return;
                        }
                        sessionStorage.setItem('proseview-longform-manager', 'open');
                        location.reload();
                    }).catch(error => { status.textContent = error.message; if (submit) submit.disabled = false; });
            };
        })();

    window.pvVaultTools = {
        openManuscriptChooser,
        saveManuscriptChoice,
        shareVaultBookSetup,
        openVaultBookPicker,
        switchVaultBook,
        longformQuitGate,
    };
})();
