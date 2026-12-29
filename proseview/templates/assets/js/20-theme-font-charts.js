
        function currentTheme() {
            const t = document.documentElement.dataset.theme;
            return THEME_ORDER.includes(t) ? t : DEFAULT_THEME;
        }

        function cssVar(name) {
            return getComputedStyle(document.documentElement).getPropertyValue(name).trim();
        }

        function getThemePalette() {
            return {
                text: cssVar('--chart-text'),
                grid: cssVar('--chart-grid'),
                primary: cssVar('--chart-primary'),
                secondary: cssVar('--chart-secondary'),
                success: cssVar('--chart-success'),
                warning: cssVar('--chart-warning'),
                danger: cssVar('--chart-danger'),
                pink: cssVar('--chart-pink'),
                cyan: cssVar('--chart-cyan'),
                neutral: cssVar('--chart-neutral'),
                zoneDanger: cssVar('--chart-zone-danger'),
                zoneSuccess: cssVar('--chart-zone-success'),
                zoneSecondary: cssVar('--chart-zone-secondary'),
                targetFill: cssVar('--chart-target-fill'),
                targetBorder: cssVar('--chart-target-border'),
                tooltipBg: cssVar('--surface-tooltip'),
                tooltipText: cssVar('--text-main'),
                tooltipBorder: cssVar('--border'),
            };
        }

        function applyAxisTheme(axis, palette) {
            if (!axis) return;
            axis.grid = axis.grid || {};
            axis.border = axis.border || {};
            axis.ticks = axis.ticks || {};
            axis.title = axis.title || {};
            axis.grid.color = palette.grid;
            axis.border.color = palette.grid;
            axis.ticks.color = palette.text;
            if (axis.title.display) axis.title.color = palette.text;
        }

        function applyLegendTheme(legend, palette) {
            if (!legend) return;
            legend.labels = legend.labels || {};
            legend.labels.color = palette.text;
        }

        function applyTooltipTheme(plugins, palette) {
            plugins.tooltip = plugins.tooltip || {};
            plugins.tooltip.backgroundColor = palette.tooltipBg;
            plugins.tooltip.titleColor = palette.tooltipText;
            plugins.tooltip.bodyColor = palette.tooltipText;
            plugins.tooltip.borderColor = palette.tooltipBorder;
            plugins.tooltip.borderWidth = 1;
        }

        function chartColorAlpha(color, alpha) {
            if (!color) return color;
            const hex = color.trim();
            const m6 = /^#([0-9a-f]{6})$/i.exec(hex);
            if (m6) {
                const n = parseInt(m6[1], 16);
                return `rgba(${(n >> 16) & 255}, ${(n >> 8) & 255}, ${n & 255}, ${alpha})`;
            }
            const m3 = /^#([0-9a-f]{3})$/i.exec(hex);
            if (m3) {
                const r = parseInt(m3[1][0] + m3[1][0], 16);
                const g = parseInt(m3[1][1] + m3[1][1], 16);
                const b = parseInt(m3[1][2] + m3[1][2], 16);
                return `rgba(${r}, ${g}, ${b}, ${alpha})`;
            }
            const rgb = /^rgba?\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)/i.exec(hex);
            if (rgb) return `rgba(${rgb[1]}, ${rgb[2]}, ${rgb[3]}, ${alpha})`;
            return color;
        }

        function applyThemeToConfig(id, cfg, palette) {
            const opts = cfg.options || {};
            const plugins = opts.plugins || (opts.plugins = {});
            applyTooltipTheme(plugins, palette);
            if (plugins.legend) applyLegendTheme(plugins.legend, palette);
            if (opts.scales) Object.values(opts.scales).forEach(s => applyAxisTheme(s, palette));
            const datasets = (cfg.data || {}).datasets || [];
            if (id === 'presenceChart') {
                const colors = [palette.primary, palette.secondary, palette.success, palette.warning,
                                palette.danger, palette.pink, palette.cyan, palette.neutral];
                datasets.forEach((ds, i) => {
                    const c = colors[i % colors.length];
                    ds.borderColor = ds.backgroundColor = ds.pointBackgroundColor = ds.pointBorderColor = c;
                });
            } else if (id === 'locationChart') {
                if (datasets[0]) {
                    datasets[0].backgroundColor = [palette.primary, palette.success, palette.warning,
                        palette.danger, palette.secondary, palette.pink, palette.cyan, palette.neutral];
                    datasets[0].borderColor = cssVar('--surface-card');
                    datasets[0].borderWidth = 2;
                }
            } else if (id === 'coOccurChart') {
                if (datasets[0]) datasets[0].backgroundColor = palette.secondary;
            } else if (id === 'writingRhythmChart' || id === 'writingStreaksChart' || id === 'revisionSceneChart') {
                const dataObj = cfg.data || {};
                const flags = dataObj._rhythmFlags || [];
                const isDark = getComputedStyle(document.documentElement).colorScheme === 'dark';
                const addColor = isDark ? '#3fa66c' : '#2e9456';
                const cutColor = palette.danger;
                if (id !== 'writingStreaksChart' && opts.scales && opts.scales.y) {
                    opts.scales.y.grid.color = function(context) {
                        return context.tick && context.tick.value === 0
                            ? chartColorAlpha(palette.text, 0.55) : palette.grid;
                    };
                    opts.scales.y.grid.lineWidth = function(context) {
                        return context.tick && context.tick.value === 0 ? 1.5 : 1;
                    };
                }
                dataObj._gitDividerColor = chartColorAlpha(palette.text, 0.24);
                dataObj._gitLabelColor = chartColorAlpha(palette.text, 0.62);
                dataObj._gitIconColor = chartColorAlpha(palette.text, isDark ? 0.68 : 0.62);
                dataObj._gitTintColor = chartColorAlpha(palette.text, isDark ? 0.035 : 0.03);
                if (datasets[0]) {
                    datasets[0].backgroundColor = flags.length
                        ? flags.map(isCur => chartColorAlpha(addColor, isCur ? 0.62 : 0.38))
                        : chartColorAlpha(addColor, 0.45);
                    datasets[0].borderColor = flags.length
                        ? flags.map(isCur => chartColorAlpha(addColor, isCur ? 0.86 : 0.7))
                        : chartColorAlpha(addColor, 0.72);
                    datasets[0].borderWidth = 1;
                }
                if (datasets[1]) {
                    datasets[1].backgroundColor = chartColorAlpha(cutColor, 0.42);
                    datasets[1].borderColor = chartColorAlpha(cutColor, 0.78);
                    datasets[1].borderWidth = 1;
                }
                const ann = ((plugins.annotation || {}).annotations || {});
                if (ann.goal) {
                    ann.goal.borderColor = chartColorAlpha(palette.text, 0.32);
                    if (ann.goal.label) {
                        ann.goal.label.color = palette.text;
                        ann.goal.label.backgroundColor = palette.tooltipBg;
                    }
                }
            } else if (id === 'lexicalScatterChart' || id === 'lexicalScatterExpandedChart') {
                if (datasets[0]) {
                    const pts = datasets[0].data || [];
                    const dataObj = cfg.data || {};
                    const mode = dataObj._lexColorMode || 'health';
                    const chColors = [
                        cssVar('--story-c0') || palette.primary,
                        cssVar('--story-c1') || palette.warning,
                        cssVar('--story-c2') || palette.success,
                        cssVar('--story-c3') || palette.secondary,
                        cssVar('--story-c4') || palette.pink,
                        cssVar('--story-c5') || palette.cyan,
                        cssVar('--story-c6') || palette.danger,
                        cssVar('--story-c7') || palette.neutral,
                    ];
                    const chIndexMap = dataObj._lexChapterIndex || {};
                    const mattrMed = dataObj._lexMattrMedian || 0;
                    const mtldMed = dataObj._lexMtldMedian || 0;
                    const selectedPath = dataObj._lexSelectedPath || '';
                    datasets[0].pointBackgroundColor = pts.map(p => {
                        if (mode === 'chapter' && p && p.chapter) {
                            const idx = chIndexMap[p.chapter] || 0;
                            return chColors[idx % chColors.length];
                        }
                        if (p && p.outlier) return palette.danger;
                        if (p && (p.x < mattrMed - 0.03 || p.y < mtldMed - 25)) return palette.warning;
                        return palette.primary;
                    });
                    datasets[0].pointBorderColor = pts.map(p => (p && selectedPath && p.label === selectedPath) ? palette.tooltipText : 'transparent');
                    datasets[0].pointBorderWidth = pts.map(p => (p && selectedPath && p.label === selectedPath) ? 2.5 : 0);
                    datasets[0].backgroundColor = palette.primary;
                    dataObj._lexLabelColor = palette.text;
                }
                const ann = ((plugins.annotation || {}).annotations || {});
                const warnFill = chartColorAlpha(palette.warning, 0.11);
                const warnBorder = chartColorAlpha(palette.warning, 0.36);
                if (ann.belowLeft) ann.belowLeft.backgroundColor = warnFill;
                if (ann.belowBottom) ann.belowBottom.backgroundColor = warnFill;
                if (ann.floorX) ann.floorX.borderColor = warnBorder;
                if (ann.floorY) ann.floorY.borderColor = warnBorder;
                if (ann.medianX) ann.medianX.borderColor = chartColorAlpha(palette.text, 0.42);
                if (ann.medianY) ann.medianY.borderColor = chartColorAlpha(palette.text, 0.42);
            }
        }

        function applyThemeToChart(chart) {
            if (!chart) return;
            // Theme the *raw* config, never `chart.options`.
            //
            // `chart.options` is Chart.js's resolved-options proxy. Reading a
            // nested object off it and assigning it straight back - which is
            // what `plugins.tooltip = plugins.tooltip || {}` does - stores the
            // proxy inside itself, and the setter then recurses until the
            // stack overflows. `chart.config` is the plain user config the
            // chart was built from, so the same edits are safe there.
            applyThemeToConfig(chart.canvas.id, chart.config, getThemePalette());
            chart.update('none');
        }

        function updateChartsForTheme() {
            Object.values(chartRefs).forEach(chart => applyThemeToChart(chart));
            if (typeof renderRevisionHeatmap === 'function') renderRevisionHeatmap();
        }

        function syncThemeToggle() {
            const theme = currentTheme();
            const label = document.getElementById('themeToggleLabel');
            if (label) label.innerText = THEME_LABELS[theme];
            const button = document.getElementById('themeToggle');
            if (button) button.setAttribute('aria-label', 'Color theme: ' + THEME_LABELS[theme]);
            document.querySelectorAll('.theme-menu-item').forEach(el => {
                el.setAttribute('aria-selected', el.dataset.themeValue === theme ? 'true' : 'false');
            });
            const pvSel = document.getElementById('filePreviewThemeSelect');
            if (pvSel) pvSel.value = theme;
            const mSel = document.getElementById('modalThemeSelect');
            if (mSel) mSel.value = theme;
            if (typeof syncAppearancePickers === 'function') syncAppearancePickers();
        }

        function selectTheme(name) {
            if (!THEME_ORDER.includes(name)) return;
            document.documentElement.dataset.theme = name;
            try { localStorage.setItem(THEME_STORAGE_KEY, name); } catch(e) {}
            syncThemeToggle();
            updateChartsForTheme();
            closeThemeMenu(true);
        }

        let committedTheme = null;
        let themeMenuDocHandler = null;

        function themeMenuIsOpen() {
            const m = document.getElementById('themeMenu');
            return !!(m && m.dataset.open === 'true');
        }

        function openThemeMenu() {
            committedTheme = currentTheme();
            const menu = document.getElementById('themeMenu');
            const btn = document.getElementById('themeToggle');
            if (menu) menu.dataset.open = 'true';
            if (btn) btn.setAttribute('aria-expanded', 'true');
            themeMenuDocHandler = function(e) {
                const menu = document.getElementById('themeMenu');
                if (menu && !menu.contains(e.target)) closeThemeMenu(false);
            };
            document.addEventListener('mousedown', themeMenuDocHandler);
            focusAppearanceOption('themeMenuList', currentTheme(), 'themeValue');
        }

        function closeThemeMenu(commit) {
            const menu = document.getElementById('themeMenu');
            const btn = document.getElementById('themeToggle');
            if (menu) menu.dataset.open = 'false';
            if (btn) btn.setAttribute('aria-expanded', 'false');
            if (themeMenuDocHandler) {
                document.removeEventListener('mousedown', themeMenuDocHandler);
                themeMenuDocHandler = null;
            }
            if (!commit && committedTheme) {
                document.documentElement.dataset.theme = committedTheme;
                syncThemeToggle();
                updateChartsForTheme();
            }
            committedTheme = null;
        }

        function toggleThemeMenu() {
            if (themeMenuIsOpen()) closeThemeMenu(false);
            else openThemeMenu();
        }

        function previewTheme(name) {
            if (!THEME_ORDER.includes(name)) return;
            document.documentElement.dataset.theme = name;
            syncThemeToggle();
        }

        function currentFont() {
            const f = document.documentElement.dataset.font;
            return FONT_ORDER.indexOf(f) >= 0 ? f : 'reader';
        }

        function syncFontToggle() {
            const font = currentFont();
            const label = document.getElementById('fontToggleLabel');
            const button = document.getElementById('fontToggle');
            if (label) label.innerText = FONT_LABELS[font];
            if (button) button.title = 'Reading font: ' + FONT_LABELS[font];
            document.querySelectorAll('.font-menu-item').forEach(el => {
                el.setAttribute('aria-selected', el.dataset.fontValue === font ? 'true' : 'false');
            });
            const sel = document.getElementById('filePreviewFontSelect');
            if (sel) sel.value = font;
            const msel = document.getElementById('modalFontSelect');
            if (msel) msel.value = font;
            if (typeof syncAppearancePickers === 'function') syncAppearancePickers();
        }

        let committedFont = null;
        let fontMenuDocHandler = null;

        function fontMenuIsOpen() {
            const menu = document.getElementById('fontMenu');
            return !!(menu && menu.dataset.open === 'true');
        }

        function openFontMenu() {
            if (fontMenuIsOpen()) return;
            committedFont = currentFont();
            const menu = document.getElementById('fontMenu');
            const button = document.getElementById('fontToggle');
            if (menu) menu.dataset.open = 'true';
            if (button) button.setAttribute('aria-expanded', 'true');
            fontMenuDocHandler = function(e) {
                if (!menu.contains(e.target)) closeFontMenu(false);
            };
            setTimeout(() => document.addEventListener('click', fontMenuDocHandler), 0);
            focusAppearanceOption('fontMenuList', currentFont(), 'fontValue');
        }

        function closeFontMenu(commit) {
            if (!fontMenuIsOpen()) return;
            const menu = document.getElementById('fontMenu');
            const button = document.getElementById('fontToggle');
            if (menu) menu.dataset.open = 'false';
            if (button) button.setAttribute('aria-expanded', 'false');
            if (fontMenuDocHandler) {
                document.removeEventListener('click', fontMenuDocHandler);
                fontMenuDocHandler = null;
            }
            if (!commit && committedFont && currentFont() !== committedFont) {
                document.documentElement.dataset.font = committedFont;
                syncFontToggle();
            }
            committedFont = null;
        }

        function toggleFontMenu() {
            if (fontMenuIsOpen()) closeFontMenu(false);
            else openFontMenu();
        }

        function previewFont(name) {
            if (FONT_ORDER.indexOf(name) < 0) return;
            document.documentElement.dataset.font = name;
            syncFontToggle();
        }

        function selectFont(name) {
            if (FONT_ORDER.indexOf(name) < 0) return;
            document.documentElement.dataset.font = name;
            try {
                localStorage.setItem(FONT_STORAGE_KEY, name);
            } catch (err) {
                // Ignore storage errors and keep the current session font.
            }
            syncFontToggle();
            closeFontMenu(true);
        }

        function focusAppearanceOption(listId, value, dataKey) {
            const list = document.getElementById(listId);
            if (!list) return;
            const options = Array.from(list.querySelectorAll('[role="option"]'));
            const selected = options.find(option => option.dataset[dataKey] === value) || options[0];
            options.forEach(option => { option.tabIndex = option === selected ? 0 : -1; });
            if (selected) selected.focus({preventScroll: true});
        }

        function moveAppearanceOption(list, event, preview, select, close, toggle) {
            const options = Array.from(list.querySelectorAll('[role="option"]'));
            if (!options.length) return;
            let index = Math.max(0, options.indexOf(document.activeElement));
            if (event.key === 'ArrowDown' || event.key === 'ArrowRight') index = (index + 1) % options.length;
            else if (event.key === 'ArrowUp' || event.key === 'ArrowLeft') index = (index - 1 + options.length) % options.length;
            else if (event.key === 'Home') index = 0;
            else if (event.key === 'End') index = options.length - 1;
            else if (event.key === 'Enter' || event.key === ' ') {
                event.preventDefault();
                select(document.activeElement.dataset);
                toggle.focus({preventScroll: true});
                return;
            } else if (event.key === 'Escape') {
                event.preventDefault();
                close(false);
                toggle.focus({preventScroll: true});
                return;
            } else if (event.key === 'Tab') {
                event.preventDefault();
                select(document.activeElement.dataset);
                toggle.focus({preventScroll: true});
                return;
            } else {
                return;
            }
            event.preventDefault();
            options.forEach((option, optionIndex) => { option.tabIndex = optionIndex === index ? 0 : -1; });
            options[index].focus({preventScroll: true});
            preview(options[index].dataset);
        }

        (function initAppearanceListboxKeyboard() {
            const fontList = document.getElementById('fontMenuList');
            const themeList = document.getElementById('themeMenuList');
            const fontToggle = document.getElementById('fontToggle');
            const themeToggle = document.getElementById('themeToggle');
            if (fontList && fontToggle) {
                fontList.addEventListener('keydown', function(event) {
                    moveAppearanceOption(fontList, event,
                        data => previewFont(data.fontValue),
                        data => selectFont(data.fontValue),
                        closeFontMenu, fontToggle);
                });
                fontToggle.addEventListener('keydown', function(event) {
                    if (!['ArrowDown', 'ArrowUp'].includes(event.key)) return;
                    event.preventDefault();
                    if (!fontMenuIsOpen()) openFontMenu();
                });
            }
            if (themeList && themeToggle) {
                themeList.addEventListener('keydown', function(event) {
                    moveAppearanceOption(themeList, event,
                        data => previewTheme(data.themeValue),
                        data => selectTheme(data.themeValue),
                        closeThemeMenu, themeToggle);
                });
                themeToggle.addEventListener('keydown', function(event) {
                    if (!['ArrowDown', 'ArrowUp'].includes(event.key)) return;
                    event.preventDefault();
                    if (!themeMenuIsOpen()) openThemeMenu();
                });
            }
        })();

        function normalizeModalFontSize(value) {
            const parsed = parseInt(value, 10);
            if (Number.isNaN(parsed)) return MODAL_FONT_SIZE_DEFAULT;
            return Math.min(MODAL_FONT_SIZE_MAX, Math.max(MODAL_FONT_SIZE_MIN, parsed));
        }

        function loadModalFontSize() {
            try {
                return normalizeModalFontSize(localStorage.getItem(MODAL_FONT_SIZE_STORAGE_KEY));
            } catch (err) {
                return MODAL_FONT_SIZE_DEFAULT;
            }
        }

        let modalFontSize = loadModalFontSize();

        function syncModalFontSize() {
            const cssSize = modalFontSize + 'px';
            document.documentElement.style.setProperty('--reading-text-scale', modalFontSize / MODAL_FONT_SIZE_DEFAULT);
            const modalBody = document.getElementById('modalBody');
            if (modalBody) modalBody.style.setProperty('--scene-text-size', cssSize);
            for (const id of ['modalBody', 'filePreviewBody', 'bookBody', 'diffModalContent', 'discussDiffModalContent']) {
                const body = document.getElementById(id);
                if (body) body.style.fontSize = cssSize;
            }
            document.querySelectorAll('.scene-toolbar-text-size').forEach(row => {
                const slider = row.querySelector('input');
                slider.value = String(modalFontSize);
                slider.setAttribute('aria-valuetext', modalFontSize + ' pixels');
                row.querySelector('.text-size-value').textContent = cssSize;
                row.querySelector('button').disabled = modalFontSize === MODAL_FONT_SIZE_DEFAULT;
            });
            const diffSlider = document.getElementById('discussDiffFontSize');
            if (diffSlider) {
                diffSlider.value = String(modalFontSize);
                diffSlider.setAttribute('aria-valuetext', modalFontSize + ' pixels');
            }
        }

        function resizePlanMarkdownFields(container) {
            container?.querySelectorAll('textarea.plan-md-input').forEach(field => {
                if (field.getClientRects().length) field.dispatchEvent(new Event('proseview:text-size-changed'));
            });
        }

        function updateFontSize(value) {
            modalFontSize = normalizeModalFontSize(value);
            syncModalFontSize();
            if (document.documentElement.dataset.view === 'file') {
                const source = document.querySelector('#filePreviewBody .file-edit-source');
                if (source) fileEditAutosize(source);
            }
            resizePlanMarkdownFields(document.getElementById('planPageRoot'));
            try {
                localStorage.setItem(MODAL_FONT_SIZE_STORAGE_KEY, String(modalFontSize));
            } catch (err) {
                // Keep the live preference when storage is unavailable.
            }
            syncReadingMeasure();
        }

        function resetModalFontSize(button) {
            button.closest('.scene-toolbar-text-size').querySelector('input').focus({preventScroll: true});
            updateFontSize(MODAL_FONT_SIZE_DEFAULT);
        }

        // ── Reading measure ─────────────────────────────────────────────────

        function isFullReadingMeasure(value) {
            if (value === 'full') return true;
            if (typeof value === 'string' && value.trim().toLowerCase() === 'full') return true;
            return Number(value) === READING_MEASURE_FULL_SLIDER;
        }

        function _wideReadingRatio(value) {
            if (isFullReadingMeasure(value)) return 1;
            if (typeof value === 'string' && value.indexOf('wide:') === 0) {
                const r = parseFloat(value.slice(5));
                if (!Number.isNaN(r) && r > 0 && r < 1) return r;
            }
            const num = Number(value);
            if (Number.isFinite(num) && num > READING_MEASURE_MAX && num < READING_MEASURE_FULL_SLIDER) {
                return (num - READING_MEASURE_MAX) / (READING_MEASURE_FULL_SLIDER - READING_MEASURE_MAX);
            }
            return 0;
        }

        function normalizeReadingMeasure(value) {
            if (isFullReadingMeasure(value) || _wideReadingRatio(value) > 0) return READING_MEASURE_MAX;
            // parseInt, not Number: Number(null) is 0, which then clamps to the
            // minimum and makes an unset preference look like a deliberate
            // choice of the narrowest measure.
            const parsed = parseInt(value, 10);
            if (Number.isNaN(parsed)) return READING_MEASURE_DEFAULT;
            return Math.min(READING_MEASURE_MAX, Math.max(READING_MEASURE_MIN, parsed));
        }

        function storedReadingMeasure() {
            try {
                return normalizeReadingMeasure(localStorage.getItem(READING_MEASURE_STORAGE_KEY));
            } catch (err) {
                return READING_MEASURE_DEFAULT;
            }
        }

        function storedReadingMeasureChoice() {
            try {
                const raw = localStorage.getItem(READING_MEASURE_STORAGE_KEY);
                if (isFullReadingMeasure(raw)) return 'full';
                const wideRatio = _wideReadingRatio(raw);
                if (wideRatio > 0) return 'wide:' + wideRatio.toFixed(2);
                return normalizeReadingMeasure(raw);
            } catch (err) {
                return READING_MEASURE_DEFAULT;
            }
        }

        function _charsPerLine(px) {
            // Rough but honest: average glyph advance is ~0.5em for the reading
            // faces here, so characters ~= width / (fontSize * 0.5).
            return Math.round(px / (modalFontSize * 0.5));
        }

        function _wideEffectiveMeasure(ratio) {
            const view = document.documentElement.dataset.view || '';
            let host = null;
            if (view === 'file') host = document.getElementById('file-preview-panel');
            else if (view === 'scene') host = document.getElementById('modalBody');
            else if (view === 'book') host = document.getElementById('book-panel');
            const avail = host ? Math.max(0, host.clientWidth - 64) : Math.max(0, (window.innerWidth || 1280) - 64);
            if (avail <= READING_MEASURE_MAX) return READING_MEASURE_MAX;
            return Math.round(READING_MEASURE_MAX + (avail - READING_MEASURE_MAX) * ratio);
        }

        function applyReadingMeasure(value) {
            const isFull = isFullReadingMeasure(value);
            const wideRatio = isFull ? 1 : _wideReadingRatio(value);
            const isWide = !isFull && wideRatio > 0;
            const measure = normalizeReadingMeasure(isFull || isWide ? READING_MEASURE_MAX : value);
            document.documentElement.style.setProperty('--reading-measure', measure + 'px');
            if (isFull) {
                document.documentElement.dataset.readingWidth = 'full';
                document.documentElement.style.setProperty('--reading-wide-ratio', '1');
            } else if (isWide) {
                document.documentElement.dataset.readingWidth = 'wide';
                document.documentElement.style.setProperty('--reading-wide-ratio', wideRatio.toFixed(2));
            } else {
                delete document.documentElement.dataset.readingWidth;
                document.documentElement.style.removeProperty('--reading-wide-ratio');
            }
            const sliderTarget = isFull
                ? READING_MEASURE_FULL_SLIDER
                : isWide
                    ? Math.round(READING_MEASURE_MAX + wideRatio * (READING_MEASURE_FULL_SLIDER - READING_MEASURE_MAX))
                    : measure;
            const outLabel = isFull
                ? 'Full'
                : isWide
                    ? (_charsPerLine(_wideEffectiveMeasure(wideRatio)) + ' chars')
                    : (_charsPerLine(measure) + ' chars');
            // The scene's menu, the book's and the file view's.
            ['modalMeasure', 'bookMeasure', 'fileMeasure'].forEach(function(id) {
                const slider = document.getElementById(id);
                if (slider && Number(slider.value) !== sliderTarget) slider.value = String(sliderTarget);
                const out = document.getElementById(id + 'Out');
                if (out) out.textContent = outLabel;
            });
            return isFull ? 'full' : isWide ? ('wide:' + wideRatio.toFixed(2)) : measure;
        }

        function updateReadingMeasure(value) {
            const applied = applyReadingMeasure(value);
            try { localStorage.setItem(READING_MEASURE_STORAGE_KEY, String(applied)); } catch (err) {}
        }

        function syncReadingMeasure() { applyReadingMeasure(storedReadingMeasureChoice()); }

        document.addEventListener('DOMContentLoaded', syncReadingMeasure);
