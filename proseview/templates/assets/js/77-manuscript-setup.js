        // Load vault and Longform controls only when a writer uses them.
        let vaultToolsPromise;

        function withVaultTools(action, onError) {
            if (!vaultToolsPromise) {
                vaultToolsPromise = new Promise((resolve, reject) => {
                    const script = document.createElement('script');
                    script.src = '/assets/lazy/vault-tools.js';
                    script.onload = () => resolve(window.pvVaultTools);
                    script.onerror = () => {
                        vaultToolsPromise = null;
                        script.remove();
                        reject(new Error('Could not load the book controls. Try again.'));
                    };
                    document.head.appendChild(script);
                });
            }
            return vaultToolsPromise.then(action).catch(error => {
                if (onError) onError(error);
                else sidebarShowToast(error.message, true);
            });
        }

        function openManuscriptChooser() {
            return withVaultTools(tools => tools.openManuscriptChooser());
        }

        function saveManuscriptChoice(share) {
            return withVaultTools(tools => tools.saveManuscriptChoice(share));
        }

        function shareVaultBookSetup() {
            return withVaultTools(tools => tools.shareVaultBookSetup());
        }

        function openVaultBookPicker() {
            return withVaultTools(tools => tools.openVaultBookPicker());
        }

        function switchVaultBook(path) {
            return withVaultTools(tools => tools.switchVaultBook(path));
        }

        function longformQuitGate(path, anchor, run, cancel) {
            if (typeof longformIndex === 'undefined' || !longformIndex) {
                run({});
                return;
            }
            withVaultTools(tools => tools.longformQuitGate(path, anchor, run, cancel), error => {
                if (cancel) cancel();
                sidebarShowToast(error.message, true);
            });
        }

        (function deferLongformControls() {
            const manager = document.getElementById('longformSceneManager');
            if (!manager) return;
            manager.addEventListener('toggle', function () {
                if (manager.open) withVaultTools(() => {});
            });
            if (sessionStorage.getItem('proseview-longform-manager') === 'open') withVaultTools(() => {});
        })();
