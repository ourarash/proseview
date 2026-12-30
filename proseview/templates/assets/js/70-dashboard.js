        // Hash hydration runs before the preview function's source position, so
        // lifecycle state used by it must be initialized at bundle entry.
        var _repoPreviewRequestVersion = 0;


        syncThemeToggle();
        syncFontToggle();
        syncLabelColorMode();
        syncModalFontSize();
        document.addEventListener('scroll', scheduleScrollSave, true);
        window.addEventListener('beforeunload', saveActiveScrollPosition);

        // Defer chart init so the page layout settles before Chart.js attaches
        // its ResizeObserver. Initialising charts synchronously in a WebView
        // (VS Code Live Preview uses Electron/Chromium) can cause an immediate
        // ResizeObserver → resize → ResizeObserver loop that exhausts the call
        // stack (RangeError from the cross-origin chart.js bundle).
        requestAnimationFrame(function() {
          // responsive:false avoids the ResizeObserver setter cycle (Object.set
          // ↔ Object.set infinite recursion) in Electron/Chromium WebViews.
          function renderChartData(id, cfg) {
            var canvas = document.getElementById(id);
            var figure = canvas && canvas.closest('.chart-figure');
            var mount = figure && figure.querySelector('.chart-data');
            if (!mount) return;
            mount.replaceChildren();
            var details = document.createElement('details');
            var summary = document.createElement('summary');
            summary.textContent = 'View chart data';
            details.appendChild(summary);
            var table = document.createElement('table');
            table.className = 'chart-data-table';
            var labels = (cfg.data && cfg.data.labels) || [];
            var datasets = (cfg.data && cfg.data.datasets) || [];
            var scatter = datasets.some(function(ds) {
              return (ds.data || []).some(function(point) {
                return point && typeof point === 'object' && point.x !== undefined;
              });
            });
            var head = document.createElement('thead');
            var headRow = document.createElement('tr');
            var xAxisName = cfg.options && cfg.options.scales && cfg.options.scales.x &&
              cfg.options.scales.x.title && cfg.options.scales.x.title.text || 'X';
            var yAxisName = cfg.options && cfg.options.scales && cfg.options.scales.y &&
              cfg.options.scales.y.title && cfg.options.scales.y.title.text || 'Y';
            var isLexScatter = id === 'lexicalScatterChart';
            var headers = isLexScatter
              ? ['Scene', xAxisName, yAxisName, 'Most repeated']
              : (scatter ? ['Point', 'Series', xAxisName, yAxisName] : ['Category', 'Series', 'Value']);
            headers.forEach(function(label) {
              var th = document.createElement('th');
              th.scope = 'col';
              th.textContent = label;
              headRow.appendChild(th);
            });
            head.appendChild(headRow);
            table.appendChild(head);
            var body = document.createElement('tbody');
            datasets.forEach(function(ds, datasetIndex) {
              var rowsData = (ds.data || []).slice();
              if (isLexScatter) {
                rowsData.sort(function(a, b) {
                  return ((a.y || 0) / 100 + (a.x || 0)) - ((b.y || 0) / 100 + (b.x || 0));
                });
              }
              rowsData.forEach(function(value, index) {
                var row = document.createElement('tr');
                if (isLexScatter && value && typeof value === 'object') {
                  var nameTh = document.createElement('th');
                  nameTh.scope = 'row';
                  if (value.label) {
                    var linkBtn = document.createElement('button');
                    linkBtn.type = 'button';
                    linkBtn.className = 'chart-data-scene-btn';
                    linkBtn.textContent = value.title || value.label;
                    linkBtn.title = value.label;
                    linkBtn.addEventListener('click', function() { openSceneModal(value.label); });
                    nameTh.appendChild(linkBtn);
                  } else {
                    nameTh.textContent = value.title || 'Scene ' + (index + 1);
                  }
                  var tdX = document.createElement('td');
                  tdX.textContent = typeof value.x === 'number' ? (value.x * 100).toFixed(1) + '%' : '—';
                  var tdY = document.createElement('td');
                  tdY.textContent = typeof value.y === 'number' ? Math.round(value.y) + ' words' : '—';
                  var tdRep = document.createElement('td');
                  tdRep.textContent = value.rep || '—';
                  row.append(nameTh, tdX, tdY, tdRep);
                  body.appendChild(row);
                  return;
                }
                var cells;
                if (scatter && value && typeof value === 'object') {
                  cells = [value.label || labels[index] || 'Point ' + (index + 1), ds.label || 'Value', value.x, value.y];
                } else {
                  cells = [labels[index] || 'Item ' + (index + 1), ds.label || 'Value', value];
                }
                cells.forEach(function(value, cellIndex) {
                  var cell = document.createElement(cellIndex === 0 ? 'th' : 'td');
                  if (cellIndex === 0) cell.scope = 'row';
                  var displayed = value;
                  if (typeof value === 'number' && !Number.isInteger(value)) {
                    displayed = Number(value.toFixed(3));
                  }
                  cell.textContent = displayed === null || displayed === undefined ? '—' : String(displayed);
                  row.appendChild(cell);
                });
                body.appendChild(row);
              });
            });
            table.appendChild(body);
            var annotations = cfg.options && cfg.options.plugins && cfg.options.plugins.annotation &&
              cfg.options.plugins.annotation.annotations;
            var target = annotations && annotations.target;
            if (target && target.xMin !== undefined && target.xMax !== undefined &&
                target.yMin !== undefined && target.yMax !== undefined) {
              var context = document.createElement('p');
              context.className = 'chart-data-context';
              context.textContent = 'Healthy area: ' + xAxisName + ' at least ' + target.xMin +
                ', and ' + yAxisName + ' at least ' + target.yMin + '.';
              details.appendChild(context);
            }
            details.appendChild(table);
            mount.appendChild(details);
          }

          function makeChart(id, h, cfg) {
            var canvas = document.getElementById(id);
            if (!canvas) return null;
            var w = (canvas.parentElement ? canvas.parentElement.offsetWidth : 0) || 400;
            canvas.width = w;
            canvas.height = h;
            // animation:false + responsive:false prevent both the async rAF
            // render path and the ResizeObserver setter cycle in Electron WebViews.
            cfg.options = Object.assign({responsive: false, maintainAspectRatio: false, animation: false}, cfg.options || {});
            applyThemeToConfig(id, cfg, getThemePalette());
            renderChartData(id, cfg);
            var chart;
            try { chart = new Chart(canvas, cfg); }
            catch(e) { console.error('proseview: chart init failed (' + id + ')', e); return null; }
            followFrameWidth(chart, canvas, h);
            return chart;
          }

          // responsive:false leaves the canvas at the width it was drawn at,
          // and CSS then stretches its pixels when the card narrows or
          // widens (a dragged divider, a resized window, a tab drawn while
          // hidden). Redraw at the frame's new width instead, once per frame.
          // The frame's width never depends on the canvas, so this cannot loop.
          function followFrameWidth(chart, canvas, h) {
            var frame = canvas.parentElement;
            if (!frame || typeof ResizeObserver !== 'function') return;
            var pending = false;
            var observer = new ResizeObserver(function() {
              if (pending) return;
              pending = true;
              requestAnimationFrame(function() {
                pending = false;
                if (!chart.canvas || !canvas.isConnected) { observer.disconnect(); return; }
                var w = frame.clientWidth;
                if (w > 0 && Math.abs(w - chart.width) > 1) chart.resize(w, h);
              });
            });
            observer.observe(frame);
          }

          // A chart with no rows renders as an empty axis box, which looks
          // identical whether the manuscript has no characters configured or
          // the name matching is broken. Say which.
          function noteIfEmpty(id, data, message) {
              const rows = (data.datasets || []).reduce(function(n, d) {
                  return n + ((d.data || []).length);
              }, 0);
              if (rows) return;
              const canvas = document.getElementById(id);
              if (!canvas || !canvas.parentElement) return;
              const note = document.createElement('p');
              note.className = 'story-empty chart-empty';
              note.innerHTML = message;
              canvas.parentElement.replaceChildren(note);
              if (chartRefs[id]) { chartRefs[id].destroy(); delete chartRefs[id]; }
          }



            const _lexicalScatterState = {
              data: null,
              labels: 'outliers',
              color: 'health',
              chapter: 'all',
              showMedian: true,
              selectedPath: '',
            };

            function _computeLexicalBounds(points, bands) {
              const mattrFloor = (bands && bands.mattr && bands.mattr[0]) || 0.66;
              const mtldFloor = (bands && bands.mtld && bands.mtld[0]) || 60;
              if (!points || !points.length) {
                return { xMin: 0.65, xMax: 0.85, yMin: 50, yMax: 180 };
              }
              let minX = mattrFloor;
              let maxX = (bands && bands.mattr && bands.mattr[1]) || 0.72;
              let minY = mtldFloor;
              let maxY = (bands && bands.mtld && bands.mtld[1]) || 85;
              points.forEach(function(p) {
                if (typeof p.x === 'number') {
                  if (p.x < minX) minX = p.x;
                  if (p.x > maxX) maxX = p.x;
                }
                if (typeof p.y === 'number') {
                  if (p.y < minY) minY = p.y;
                  if (p.y > maxY) maxY = p.y;
                }
              });
              const xMin = Math.max(0.4, Math.floor((minX - 0.015) * 100) / 100);
              const xMax = Math.min(1.0, Math.ceil((maxX + 0.015) * 100) / 100);
              const yMin = Math.max(10, Math.floor((minY - 8) / 10) * 10);
              const yMax = Math.ceil((maxY + 12) / 10) * 10;
              return {
                xMin: xMin,
                xMax: xMax > xMin ? xMax : xMin + 0.1,
                yMin: yMin,
                yMax: yMax > yMin ? yMax : yMin + 40,
              };
            }

            var lexicalLabelsPlugin = {
              id: 'lexicalLabels',
              afterDatasetsDraw: function(chart) {
                var dataObj = chart.config && chart.config.data;
                var mode = dataObj && dataObj._lexLabelsMode;
                var ctx = chart.ctx;
                var area = chart.chartArea;
                if (!area) return;
                ctx.save();
                ctx.font = '600 10px Inter, system-ui, sans-serif';
                ctx.fillStyle = dataObj._lexLabelColor || '#94a3b8';
                ctx.globalAlpha = 0.65;
                ctx.textAlign = 'left';
                ctx.textBaseline = 'bottom';
                ctx.fillText('\u2199 Repeats more', area.left + 6, area.bottom - 5);
                ctx.textAlign = 'right';
                ctx.textBaseline = 'top';
                ctx.fillText('Richer variety \u2197', area.right - 6, area.top + 6);
                ctx.restore();
                if (!mode || mode === 'none') return;
                var meta = chart.getDatasetMeta(0);
                var pts = (dataObj.datasets && dataObj.datasets[0] && dataObj.datasets[0].data) || [];
                if (!meta || !Array.isArray(meta.data) || !pts.length) return;
                var outlierSet = dataObj._lexOutlierSet || {};
                var selectedPath = dataObj._lexSelectedPath || '';
                ctx.save();
                ctx.font = '600 10.5px Inter, system-ui, sans-serif';
                ctx.fillStyle = dataObj._lexLabelColor || '#94a3b8';
                ctx.textBaseline = 'middle';
                meta.data.forEach(function(el, i) {
                  var p = pts[i];
                  if (!p) return;
                  var show = mode === 'all' || (mode === 'outliers' && (outlierSet[p.label] || p.label === selectedPath));
                  if (!show) return;
                  var props = el.getProps(['x', 'y'], true);
                  var label = p.title || p.label || '';
                  if (!label) return;
                  var alignRight = props.x > area.right - 95;
                  ctx.textAlign = alignRight ? 'right' : 'left';
                  ctx.fillText(label, props.x + (alignRight ? -9 : 9), props.y);
                });
                ctx.restore();
              }
            };

            function _buildLexicalScatterConfig(points, bands, lex, opts) {
              const expanded = !!(opts && opts.expanded);
              const bounds = _computeLexicalBounds(points, bands);
              const mattrMed = Number(lex && lex.mattrMedian) || 0;
              const mtldMed = Number(lex && lex.mtldMedian) || 0;
              const chapters = [];
              const chIndex = {};
              points.forEach(function(p) {
                if (p && p.chapter && chIndex[p.chapter] === undefined) {
                  chIndex[p.chapter] = chapters.length;
                  chapters.push(p.chapter);
                }
              });
              const sorted = points.slice().sort(function(a, b) {
                return ((a.y || 0) / 100 + (a.x || 0)) - ((b.y || 0) / 100 + (b.x || 0));
              });
              const outlierSet = {};
              sorted.slice(0, 4).forEach(function(p) { if (p.label) outlierSet[p.label] = true; });
              sorted.slice(-2).forEach(function(p) { if (p.label) outlierSet[p.label] = true; });

              const mattrFloor = (bands && bands.mattr && bands.mattr[0]) || 0.66;
              const mtldFloor = (bands && bands.mtld && bands.mtld[0]) || 60;
              const annotations = {
                target: {
                  type: 'box',
                  display: false,
                  xMin: mattrFloor,
                  xMax: bounds.xMax,
                  yMin: mtldFloor,
                  yMax: bounds.yMax,
                  borderWidth: 0,
                }
              };
              if (bounds.xMin < mattrFloor) {
                annotations.belowLeft = {
                  type: 'box',
                  xMin: bounds.xMin,
                  xMax: mattrFloor,
                  yMin: bounds.yMin,
                  yMax: bounds.yMax,
                  borderWidth: 0,
                };
              }
              if (bounds.yMin < mtldFloor) {
                annotations.belowBottom = {
                  type: 'box',
                  xMin: Math.max(bounds.xMin, mattrFloor),
                  xMax: bounds.xMax,
                  yMin: bounds.yMin,
                  yMax: mtldFloor,
                  borderWidth: 0,
                };
              }
              if (bounds.xMin < mattrFloor && bounds.yMax > mtldFloor) {
                annotations.floorX = {
                  type: 'line',
                  xMin: mattrFloor,
                  xMax: mattrFloor,
                  yMin: Math.max(bounds.yMin, mtldFloor),
                  yMax: bounds.yMax,
                  borderWidth: 1,
                };
              }
              if (bounds.yMin < mtldFloor && bounds.xMax > mattrFloor) {
                annotations.floorY = {
                  type: 'line',
                  xMin: Math.max(bounds.xMin, mattrFloor),
                  xMax: bounds.xMax,
                  yMin: mtldFloor,
                  yMax: mtldFloor,
                  borderWidth: 1,
                };
              }
              const showMedian = expanded ? _lexicalScatterState.showMedian : true;
              if (showMedian && mattrMed > 0) {
                annotations.medianX = {
                  type: 'line',
                  xMin: mattrMed,
                  xMax: mattrMed,
                  yMin: bounds.yMin,
                  yMax: bounds.yMax,
                  borderWidth: 1,
                  borderDash: [4, 4],
                };
              }
              if (showMedian && mtldMed > 0) {
                annotations.medianY = {
                  type: 'line',
                  xMin: bounds.xMin,
                  xMax: bounds.xMax,
                  yMin: mtldMed,
                  yMax: mtldMed,
                  borderWidth: 1,
                  borderDash: [4, 4],
                };
              }

              return {
                type: 'scatter',
                data: {
                  _lexColorMode: expanded ? _lexicalScatterState.color : 'health',
                  _lexLabelsMode: expanded ? _lexicalScatterState.labels : 'none',
                  _lexChapterIndex: chIndex,
                  _lexMattrMedian: mattrMed,
                  _lexMtldMedian: mtldMed,
                  _lexOutlierSet: outlierSet,
                  _lexSelectedPath: expanded ? _lexicalScatterState.selectedPath : '',
                  datasets: [{
                    data: points,
                    pointRadius: expanded ? 5.5 : 4.2,
                    pointHoverRadius: expanded ? 7.5 : 6.2,
                  }],
                },
                plugins: [lexicalLabelsPlugin],
                options: {
                  scales: {
                    x: {
                      min: bounds.xMin,
                      max: bounds.xMax,
                      ticks: {
                        callback: function(v) { return Math.round(v * 100) + '%'; }
                      },
                      title: { display: true, text: 'Nearby words (MATTR)' }
                    },
                    y: {
                      min: bounds.yMin,
                      max: bounds.yMax,
                      title: { display: true, text: 'Across a scene (MTLD)' }
                    }
                  },
                  onHover: function(evt, elements) {
                    var target = evt && evt.native && evt.native.target;
                    if (!target) return;
                    if (elements && elements.length) target.style.cursor = 'pointer';
                    else target.style.cursor = expanded ? 'default' : 'zoom-in';
                  },
                  onClick: function(evt, elements) {
                    if (elements && elements.length) {
                      var idx = elements[0].index;
                      var pt = points[idx];
                      if (pt && pt.label) {
                        if (expanded) {
                          _lexicalScatterState.selectedPath = pt.label;
                          _renderLexicalExpandedChart();
                        } else {
                          openSceneModal(pt.label);
                        }
                      }
                      return;
                    }
                    if (!expanded) openLexicalScatterModal();
                  },
                  plugins: {
                    legend: { display: false },
                    tooltip: {
                      callbacks: {
                        title: function(items) {
                          var raw = items && items[0] && items[0].raw;
                          return raw ? (raw.title || raw.label || 'Scene') : 'Scene';
                        },
                        label: function(ctx) {
                          var raw = ctx.raw || {};
                          var lines = [];
                          if (raw.label) lines.push(raw.label + (raw.words ? ' · ' + raw.words.toLocaleString() + ' words' : ''));
                          if (typeof raw.x === 'number') lines.push('Nearby words: ' + (raw.x * 100).toFixed(1) + '%');
                          if (typeof raw.y === 'number') lines.push('Across scene: ' + Math.round(raw.y) + ' words');
                          if (raw.rep) lines.push('Most repeated: ' + raw.rep);
                          lines.push(expanded ? 'Click dot to inspect' : 'Click dot to open scene');
                          return lines;
                        }
                      }
                    },
                    annotation: { annotations: annotations }
                  }
                }
              };
            }

            function _renderLexicalLegend(container, mode, chapters) {
              if (!container) return;
              container.replaceChildren();
              container.hidden = false;
              const palette = getThemePalette();
              const addDot = function(color, text) {
                const item = document.createElement('span');
                item.className = 'variety-legend-item';
                const dot = document.createElement('span');
                dot.className = 'variety-legend-dot';
                dot.style.background = color;
                item.append(dot, text);
                container.appendChild(item);
              };
              if (mode === 'chapter') {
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
                chapters.forEach(function(ch, i) {
                  addDot(chColors[i % chColors.length], ch);
                });
              } else {
                addDot(palette.primary, 'Healthy variety');
                addDot(palette.warning, 'Flatter than your median');
                addDot(palette.danger, 'Repeats words (below usual)');
              }
              const medItem = document.createElement('span');
              medItem.className = 'variety-legend-item';
              const dash = document.createElement('span');
              dash.className = 'variety-legend-dash';
              medItem.append(dash, 'Your book’s median');
              const zoneItem = document.createElement('span');
              zoneItem.className = 'variety-legend-item';
              const zoneSwatch = document.createElement('span');
              zoneSwatch.className = 'variety-legend-zone';
              zoneItem.append(zoneSwatch, 'Below usual floor');
              container.append(medItem, zoneItem);
            }

            function _renderLexicalExpandedModal() {
              const payload = _lexicalScatterState.data;
              if (!payload || !payload.scatterChart) return;
              const allPts = (payload.scatterChart.datasets && payload.scatterChart.datasets[0] && payload.scatterChart.datasets[0].data) || [];
              const bands = payload.scatterChart.bands || { mattr: [0.66, 0.72], mtld: [60, 85] };
              const lex = payload.lexical || {};

              const chapters = [];
              allPts.forEach(function(p) {
                if (p && p.chapter && chapters.indexOf(p.chapter) === -1) chapters.push(p.chapter);
              });
              const chSel = document.getElementById('lexicalModalChapter');
              if (chSel) {
                const prev = _lexicalScatterState.chapter;
                chSel.replaceChildren();
                const allOpt = document.createElement('option');
                allOpt.value = 'all';
                allOpt.textContent = 'All chapters';
                chSel.appendChild(allOpt);
                chapters.forEach(function(c) {
                  const opt = document.createElement('option');
                  opt.value = c;
                  opt.textContent = c;
                  chSel.appendChild(opt);
                });
                chSel.value = chapters.indexOf(prev) >= 0 ? prev : 'all';
                _lexicalScatterState.chapter = chSel.value;
              }

              const sub = document.getElementById('lexicalModalSubtitle');
              if (sub) {
                sub.textContent = allPts.length + ' scenes · Usual for ' + (lex.genreLabel || 'your range') + ': ' +
                  Math.round(bands.mattr[0] * 100) + '–' + Math.round(bands.mattr[1] * 100) + '% nearby, ' +
                  bands.mtld[0] + '–' + bands.mtld[1] + ' words across scene';
              }

              document.querySelectorAll('[data-lex-labels]').forEach(function(btn) {
                const active = btn.dataset.lexLabels === _lexicalScatterState.labels;
                btn.classList.toggle('is-active', active);
                btn.setAttribute('aria-pressed', active ? 'true' : 'false');
              });
              document.querySelectorAll('[data-lex-color]').forEach(function(btn) {
                const active = btn.dataset.lexColor === _lexicalScatterState.color;
                btn.classList.toggle('is-active', active);
                btn.setAttribute('aria-pressed', active ? 'true' : 'false');
              });
              const medChk = document.getElementById('lexicalModalShowMedian');
              if (medChk) medChk.checked = _lexicalScatterState.showMedian;

              _renderLexicalExpandedChart();
              _renderLexicalLegend(document.getElementById('lexicalModalLegend'), _lexicalScatterState.color, chapters);
            }

            function _renderLexicalExpandedChart() {
              const payload = _lexicalScatterState.data;
              if (!payload || !payload.scatterChart) return;
              const allPts = (payload.scatterChart.datasets && payload.scatterChart.datasets[0] && payload.scatterChart.datasets[0].data) || [];
              const bands = payload.scatterChart.bands || { mattr: [0.66, 0.72], mtld: [60, 85] };
              const lex = payload.lexical || {};
              const pts = _lexicalScatterState.chapter === 'all'
                ? allPts
                : allPts.filter(function(p) { return p.chapter === _lexicalScatterState.chapter; });

              if (chartRefs.lexicalScatterExpandedChart) {
                chartRefs.lexicalScatterExpandedChart.destroy();
              }
              const cfg = _buildLexicalScatterConfig(pts, bands, lex, { expanded: true });
              chartRefs.lexicalScatterExpandedChart = makeChart('lexicalScatterExpandedChart', 440, cfg);
              _renderLexicalModalInspector(pts, lex);
            }

            function _renderLexicalModalInspector(pts, lex) {
              const panel = document.getElementById('lexicalModalInspector');
              if (!panel) return;
              panel.replaceChildren();
              if (!pts.length) return;
              const sorted = pts.slice().sort(function(a, b) {
                return ((a.y || 0) / 100 + (a.x || 0)) - ((b.y || 0) / 100 + (b.x || 0));
              });
              let selected = pts.find(function(p) { return p.label === _lexicalScatterState.selectedPath; }) || sorted[0];
              _lexicalScatterState.selectedPath = selected.label;

              const card = document.createElement('div');
              card.className = 'chart-inspector-card';
              const kicker = document.createElement('div');
              kicker.className = 'chart-inspector-kicker';
              kicker.textContent = 'Selected scene';
              const title = document.createElement('h3');
              title.className = 'chart-inspector-title';
              title.textContent = selected.title || selected.label;
              const path = document.createElement('div');
              path.className = 'chart-inspector-path';
              path.textContent = selected.label + (selected.words ? ' · ' + selected.words.toLocaleString() + ' words' : '');

              const stats = document.createElement('div');
              stats.className = 'chart-inspector-stats';
              const makeBox = function(lbl, val, sub) {
                const box = document.createElement('div');
                box.className = 'chart-inspector-stat';
                const l = document.createElement('div'); l.className = 'chart-inspector-stat-label'; l.textContent = lbl;
                const v = document.createElement('div'); v.className = 'chart-inspector-stat-val'; v.textContent = val;
                const s = document.createElement('div'); s.className = 'chart-inspector-stat-sub'; s.textContent = sub;
                box.append(l, v, s);
                return box;
              };
              stats.append(
                makeBox('Nearby words', typeof selected.x === 'number' ? (selected.x * 100).toFixed(1) + '%' : '—', 'median ' + (lex.mattrMedianText || '—')),
                makeBox('Across scene', typeof selected.y === 'number' ? Math.round(selected.y) + '\u00a0words' : '—', 'median ' + (lex.mtldMedianText || '—'))
              );
              card.append(kicker, title, path, stats);

              const reps = Array.isArray(selected.topReps) && selected.topReps.length ? selected.topReps : (selected.rep ? [selected.rep] : []);
              if (reps.length) {
                const repLine = document.createElement('div');
                repLine.style.cssText = 'font-size:11px;color:var(--text-muted);margin-bottom:10px;';
                repLine.append('Top repeated: ');
                const strong = document.createElement('strong');
                strong.style.color = 'var(--text-main)';
                strong.textContent = reps.join(', ');
                repLine.appendChild(strong);
                card.appendChild(repLine);
              }

              const openBtn = document.createElement('button');
              openBtn.type = 'button';
              openBtn.className = 'chart-inspector-open-btn';
              openBtn.textContent = 'Open scene →';
              openBtn.addEventListener('click', function() {
                closeLexicalScatterModal();
                openSceneModal(selected.label);
              });
              card.appendChild(openBtn);
              panel.appendChild(card);

              const listLabel = document.createElement('div');
              listLabel.className = 'chart-inspector-kicker';
              listLabel.textContent = 'Lowest variety first';
              panel.appendChild(listLabel);

              const list = document.createElement('div');
              list.className = 'chart-inspector-list';
              sorted.slice(0, 12).forEach(function(sc) {
                const row = document.createElement('button');
                row.type = 'button';
                row.className = 'chart-inspector-row' + (sc.label === selected.label ? ' is-active' : '');
                const rowTitle = document.createElement('span');
                rowTitle.className = 'chart-inspector-row-title';
                rowTitle.textContent = sc.title || sc.label;
                const rowVals = document.createElement('span');
                rowVals.className = 'chart-inspector-row-vals';
                rowVals.textContent = (sc.x * 100).toFixed(0) + '% · ' + Math.round(sc.y) + '\u00a0words';
                row.append(rowTitle, rowVals);
                row.addEventListener('click', function() {
                  _lexicalScatterState.selectedPath = sc.label;
                  _renderLexicalExpandedChart();
                });
                list.appendChild(row);
              });
              panel.appendChild(list);

              const guide = document.createElement('div');
              guide.className = 'chart-inspector-card chart-inspector-guide';
              const guideKicker = document.createElement('div');
              guideKicker.className = 'chart-inspector-kicker';
              guideKicker.textContent = 'How to read this';
              const p1 = document.createElement('p');
              p1.textContent = 'Bottom-left scenes repeat words both close together and across the scene—start there if prose feels flat.';
              const p2 = document.createElement('p');
              p2.textContent = 'Dashed lines mark your book’s median; the faint amber zone marks the genre minimum in Settings.';
              guide.append(guideKicker, p1, p2);
              panel.appendChild(guide);
            }

            window.openLexicalScatterModal = function() {
              const dlg = document.getElementById('lexicalScatterModal');
              if (!dlg || !_lexicalScatterState.data) return;
              if (!dlg.open) dlg.showModal();
              requestAnimationFrame(function() { _renderLexicalExpandedModal(); });
            };
            window.closeLexicalScatterModal = function() {
              const dlg = document.getElementById('lexicalScatterModal');
              if (dlg && dlg.open) dlg.close();
            };
            window.setLexicalModalLabels = function(mode) {
              _lexicalScatterState.labels = mode;
              _renderLexicalExpandedModal();
            };
            window.setLexicalModalColor = function(mode) {
              _lexicalScatterState.color = mode;
              _renderLexicalExpandedModal();
            };
            window.setLexicalModalChapter = function(ch) {
              _lexicalScatterState.chapter = ch || 'all';
              _renderLexicalExpandedModal();
            };
            window.setLexicalModalMedian = function(show) {
              _lexicalScatterState.showMedian = !!show;
              _renderLexicalExpandedChart();
            };

            const lexDlg = document.getElementById('lexicalScatterModal');
            if (lexDlg && !lexDlg.dataset.boundBackdrop) {
              lexDlg.dataset.boundBackdrop = '1';
              lexDlg.addEventListener('click', function(e) {
                if (e.target === lexDlg) closeLexicalScatterModal();
              });
            }

            // Built on demand by the Analysis tab -- see 19-analysis.js. Kept in
            // this closure so it still has makeChart and the theme helpers.
            window.buildAnalysisCharts = function(data) {
              if (chartRefs.lexicalScatterChart) { chartRefs.lexicalScatterChart.destroy(); }
              if (chartRefs.presenceChart) { chartRefs.presenceChart.destroy(); }
              if (chartRefs.locationChart) { chartRefs.locationChart.destroy(); }
              if (chartRefs.coOccurChart) { chartRefs.coOccurChart.destroy(); }

              // On a phone the legend goes below the plot, and takes height from it.
              var phone = window.innerWidth < 640;
              chartRefs.presenceChart = makeChart('presenceChart', phone ? 460 : 250, {
                  type: 'line', data: presenceChartData,
                  options: { scales: { x: { title: { display: true, text: 'Chapter' } }, y: { beginAtZero: true, ticks: { precision: 0 }, title: { display: true, text: 'Scenes' } } }, plugins: { legend: { position: phone ? 'bottom' : 'right', labels: { boxWidth: 10, font: { size: 9 } } } } }
              });

              chartRefs.locationChart = makeChart('locationChart', 250, {
                  type: 'bar', data: locationChartData,
                  options: { indexAxis: 'y', plugins: { legend: { display: false } } }
              });

              chartRefs.coOccurChart = makeChart('coOccurChart', 250, {
                  type: 'bar', data: coOccurChartData,
                  options: { indexAxis: 'y', scales: { x: { ticks: { precision: 0 } } }, plugins: { legend: { display: false } } }
              });

              const NO_CAST = 'No characters yet. Add a <code>characters:</code> list to '
                  + '<code>.proseview.yaml</code>, or put one Markdown file per character in '
                  + '<code>story-bible/characters/</code>. A character file\u2019s '
                  + '<code>name:</code> is matched against each scene\u2019s <code>characters:</code> '
                  + 'list, or its prose, so multi-word names work.';
              noteIfEmpty('presenceChart', presenceChartData, NO_CAST);
              noteIfEmpty('coOccurChart', coOccurChartData, NO_CAST);
              noteIfEmpty('locationChart', locationChartData,
                  'No settings yet. Add <code>where:</code> to a scene\u2019s frontmatter, or '
                  + 'group scenes into folders by location.');

              _lexicalScatterState.data = data;
              var scatterPts = (data.scatterChart && data.scatterChart.datasets && data.scatterChart.datasets[0] && data.scatterChart.datasets[0].data) || [];
              var scatterBands = (data.scatterChart && data.scatterChart.bands) || { mattr: [0.66, 0.72], mtld: [60, 85] };
              chartRefs.lexicalScatterChart = makeChart('lexicalScatterChart', 300,
                _buildLexicalScatterConfig(scatterPts, scatterBands, data.lexical || {}, { expanded: false })
              );
              _renderLexicalLegend(document.getElementById('lexicalScatterLegend'), 'health', []);
            };

          const _rhythmState = { range: '30', view: 'daily' };

          function _rhythmShortDate(iso) {
            if (!iso || typeof iso !== 'string') return '';
            const parts = iso.split('-').map(Number);
            if (parts.length !== 3) return iso;
            return new Date(parts[0], parts[1] - 1, parts[2]).toLocaleDateString('en-US', { month: 'short', day: 'numeric' });
          }

          function _rhythmCutoffIso(daysList, rangeVal) {
            if (rangeVal === 'all' || !daysList.length) return '';
            const n = Number(rangeVal);
            if (!Number.isFinite(n) || n <= 0) return '';
            const idx = Math.max(0, daysList.length - n);
            return daysList[idx].date || '';
          }

          function _writingNetLabel(added, removed) {
            const net = Number(added || 0) - Number(removed || 0);
            return 'Net: ' + (net > 0 ? '+' : net < 0 ? '\u2212' : '') + Math.abs(net).toLocaleString('en-US');
          }

          window.setWritingRhythmRange = function(range) {
            _rhythmState.range = (range === '7' || range === '90' || range === 'all') ? range : '30';
            buildWritingRhythmChart();
          };

          window.setWritingRhythmView = function(view) {
            _rhythmState.view = view === 'streaks' ? 'streaks' : 'daily';
            buildWritingRhythmChart();
          };

          function _drawGitBranchIcon(ctx, cx, cy, color) {
            ctx.save();
            ctx.strokeStyle = color;
            ctx.lineWidth = 1.2;
            ctx.lineCap = 'round';
            ctx.lineJoin = 'round';
            // Main vertical stem between top-left & bottom nodes
            ctx.beginPath();
            ctx.moveTo(cx - 2.2, cy - 2);
            ctx.lineTo(cx - 2.2, cy + 2);
            ctx.stroke();
            // Branch curve to top-right node
            ctx.beginPath();
            ctx.moveTo(cx - 2.2, cy + 1.4);
            ctx.quadraticCurveTo(cx + 2.2, cy + 1.4, cx + 2.2, cy - 0.5);
            ctx.stroke();
            // Three commit circles (hollow filled with white/dark center look via stroke)
            [[cx - 2.2, cy - 3.2], [cx - 2.2, cy + 3.2], [cx + 2.2, cy - 1.8]].forEach(function(pt) {
              ctx.beginPath();
              ctx.arc(pt[0], pt[1], 1.35, 0, Math.PI * 2);
              ctx.stroke();
            });
            ctx.restore();
          }

          var gitBarDashPlugin = {
            id: 'gitBarDash',
            beforeDatasetsDraw: function(chart) {
              var dataObj = chart.config && chart.config.data;
              var sources = dataObj && dataObj._rhythmSources;
              var area = chart.chartArea;
              if (!Array.isArray(sources) || !sources.length || !area) return;
              var meta0 = chart.getDatasetMeta(0);
              if (!meta0 || !Array.isArray(meta0.data) || !meta0.data.length) return;
              var lastGitIdx = -1;
              var firstRecAfterIdx = -1;
              var vals0 = (chart.data.datasets[0] && chart.data.datasets[0].data) || [];
              var vals1 = (chart.data.datasets[1] && chart.data.datasets[1].data) || [];
              sources.forEach(function(src, i) {
                var active = (vals0[i] || 0) !== 0 || (vals1[i] || 0) !== 0;
                if (!active) return;
                if (src === 'git' || src === 'mixed') lastGitIdx = i;
                else if (lastGitIdx >= 0 && firstRecAfterIdx < 0 && src === 'record') firstRecAfterIdx = i;
              });
              if (lastGitIdx < 0) return;
              var ctx = chart.ctx;
              var tint = dataObj._gitTintColor;
              var divCol = dataObj._gitDividerColor;
              var lblCol = dataObj._gitLabelColor;
              var iconCol = dataObj._gitIconColor || lblCol;
              var labelY = area.top - 14;
              ctx.save();
              ctx.font = '500 10px -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif';
              ctx.textBaseline = 'top';
              if (firstRecAfterIdx > lastGitIdx && meta0.data[firstRecAfterIdx] && meta0.data[firstRecAfterIdx - 1]) {
                var xA = meta0.data[firstRecAfterIdx - 1].x;
                var xB = meta0.data[firstRecAfterIdx].x;
                var splitX = (xA + xB) / 2;
                if (tint) {
                  ctx.fillStyle = tint;
                  ctx.fillRect(area.left, area.top, Math.max(0, splitX - area.left), area.bottom - area.top);
                }
                if (divCol) {
                  ctx.strokeStyle = divCol;
                  ctx.lineWidth = 1;
                  ctx.setLineDash([3, 3]);
                  ctx.beginPath();
                  ctx.moveTo(splitX, labelY);
                  ctx.lineTo(splitX, area.bottom);
                  ctx.stroke();
                  ctx.setLineDash([]);
                }
                if (lblCol) {
                  ctx.fillStyle = lblCol;
                  if (splitX - area.left >= 82) {
                    var labelW = ctx.measureText('Git commits').width;
                    ctx.textAlign = 'right';
                    ctx.fillText('Git commits', splitX - 6, labelY);
                    if (iconCol) _drawGitBranchIcon(ctx, splitX - 6 - labelW - 8, labelY + 5, iconCol);
                  }
                  if (area.right - splitX >= 68) {
                    ctx.textAlign = 'left';
                    ctx.fillText('Daily record', splitX + 6, labelY);
                  }
                }
              } else {
                if (tint) {
                  ctx.fillStyle = tint;
                  ctx.fillRect(area.left, area.top, area.right - area.left, area.bottom - area.top);
                }
                if (lblCol) {
                  ctx.fillStyle = lblCol;
                  ctx.textAlign = 'left';
                  if (iconCol) _drawGitBranchIcon(ctx, area.left + 8, labelY + 5, iconCol);
                  ctx.fillText('From git commits', area.left + 17, labelY);
                }
              }
              ctx.restore();
            },
            afterDatasetsDraw: function(chart) {
              var dataObj = chart.config && chart.config.data;
              var sources = dataObj && dataObj._rhythmSources;
              var area = chart.chartArea;
              if (!Array.isArray(sources) || !sources.length || !area) return;
              var iconCol = dataObj._gitIconColor || dataObj._gitLabelColor;
              if (!iconCol) return;
              var ctx = chart.ctx;
              var minGap = 11;
              var lastDrawnX = -999;
              sources.forEach(function(src, i) {
                if (src !== 'git' && src !== 'mixed') return;
                var topY = null;
                var barX = null;
                chart.data.datasets.forEach(function(ds, dsIdx) {
                  if (!chart.isDatasetVisible(dsIdx)) return;
                  var meta = chart.getDatasetMeta(dsIdx);
                  var el = meta && meta.data && meta.data[i];
                  if (!el) return;
                  var props = el.getProps(['x', 'y', 'base'], true);
                  if (Math.abs(props.base - props.y) < 0.5) return;
                  barX = props.x;
                  var candidateTop = Math.min(props.y, props.base);
                  if (topY === null || candidateTop < topY) topY = candidateTop;
                });
                if (topY === null || barX === null) return;
                if (barX - lastDrawnX < minGap) return;
                lastDrawnX = barX;
                var iconY = Math.max(6, topY - 7);
                _drawGitBranchIcon(ctx, barX, iconY, iconCol);
              });
            }
          };

          function _niceMidTick(bound) {
            const sign = bound < 0 ? -1 : 1;
            const half = Math.abs(bound) / 2;
            if (half <= 0) return 0;
            const mag = Math.pow(10, Math.floor(Math.log10(half)));
            const step = mag >= 100 ? mag / 2 : (mag >= 10 ? 10 : 1);
            return sign * Math.round(half / step) * step;
          }

          function _divergingWordScale(writtenData, cutData, goalValue) {
            const maxWritten = writtenData.reduce(function(m, v) { return Math.max(m, Number(v) || 0); }, 0);
            const maxCut = cutData.reduce(function(m, v) { return Math.max(m, Math.abs(Number(v) || 0)); }, 0);
            let posMax = maxWritten;
            if (goalValue > 0 && (posMax === 0 || goalValue <= posMax * 2)) {
              posMax = Math.max(posMax, goalValue);
            }
            if (posMax === 0 && maxCut === 0) return null;
            return { min: maxCut > 0 ? -maxCut : 0, max: posMax };
          }

          function _buildDivergingYScale(bounds, tickLimit) {
            const scale = {
              stacked: true,
              beginAtZero: true,
              ticks: { precision: 0, maxTicksLimit: tickLimit },
              title: { display: true, text: 'Words' }
            };
            if (!bounds) return scale;
            scale.min = bounds.min;
            scale.max = bounds.max;
            scale.afterBuildTicks = function(axis) {
              const yMin = Number(axis.min);
              const yMax = Number(axis.max);
              const span = yMax - yMin;
              if (!Number.isFinite(span) || span <= 0) return;
              const vals = [0];
              if (yMax > 0 && yMax / span >= 0.11) {
                if (yMax / span >= 0.48) {
                  const mid = _niceMidTick(yMax);
                  if (mid >= span * 0.18 && (yMax - mid) >= span * 0.18) vals.push(mid);
                }
                vals.push(yMax);
              }
              if (yMin < 0 && Math.abs(yMin) / span >= 0.11) {
                if (Math.abs(yMin) / span >= 0.48) {
                  const mid = _niceMidTick(yMin);
                  if (Math.abs(mid) >= span * 0.18 && Math.abs(yMin - mid) >= span * 0.18) vals.push(mid);
                }
                vals.push(yMin);
              }
              vals.sort(function(a, b) { return a - b; });
              const uniq = vals.filter(function(v, idx) { return idx === 0 || v !== vals[idx - 1]; });
              axis.ticks = uniq.map(function(v) { return { value: v }; });
            };
            return scale;
          }

          window.buildWritingRhythmChart = function() {
            if (typeof writingRhythmData !== 'object' || !writingRhythmData || !writingRhythmData.active_days) return;
            const dailyCanvas = document.getElementById('writingRhythmChart');
            const streaksCanvas = document.getElementById('writingStreaksChart');
            if (!dailyCanvas && !streaksCanvas) return;

            const rangeSel = document.getElementById('writingRhythmRange');
            if (rangeSel) rangeSel.value = _rhythmState.range;

            const dailyPanel = document.getElementById('writingRhythmPanelDaily');
            const streaksPanel = document.getElementById('writingRhythmPanelStreaks');
            const dailyBtn = document.getElementById('rhythmViewDailyBtn');
            const streaksBtn = document.getElementById('rhythmViewStreaksBtn');
            const showStreaks = _rhythmState.view === 'streaks' && !!streaksCanvas;
            if (dailyPanel) dailyPanel.hidden = showStreaks;
            if (streaksPanel) streaksPanel.hidden = !showStreaks;
            if (dailyBtn) {
              dailyBtn.classList.toggle('is-active', !showStreaks);
              dailyBtn.setAttribute('aria-pressed', showStreaks ? 'false' : 'true');
            }
            if (streaksBtn) {
              streaksBtn.classList.toggle('is-active', showStreaks);
              streaksBtn.setAttribute('aria-pressed', showStreaks ? 'true' : 'false');
            }

            if (chartRefs.writingRhythmChart) {
              chartRefs.writingRhythmChart.destroy();
              delete chartRefs.writingRhythmChart;
            }
            if (chartRefs.writingStreaksChart) {
              chartRefs.writingStreaksChart.destroy();
              delete chartRefs.writingStreaksChart;
            }

            const phone = window.innerWidth < 640;
            const inDeskPair = !!(dailyCanvas && dailyCanvas.closest('.overview-desk-row:not(.is-single)'));
            const chartHeight = phone ? 165 : (inDeskPair ? 185 : 195);
            const allDays = Array.isArray(writingRhythmData.days) ? writingRhythmData.days : [];
            const allStreaks = Array.isArray(writingRhythmData.streaks) ? writingRhythmData.streaks : [];
            const dailyTarget = Number(writingRhythmData.daily_target) || 0;
            const cutoffIso = _rhythmCutoffIso(allDays, _rhythmState.range);

            const days = cutoffIso
              ? allDays.filter(function(d) { return d.date >= cutoffIso; })
              : allDays;
            const streaks = cutoffIso
              ? allStreaks.filter(function(s) { return s.end >= cutoffIso; })
              : allStreaks;

            const dailySummaryEl = document.getElementById('writingRhythmSummary');
            if (dailySummaryEl) {
              const activeDays = days.filter(function(d) { return d.active; });
              const activeCount = activeDays.length;
              const gitCount = activeDays.filter(function(d) { return d.source === 'git'; }).length;
              let summaryText = activeCount + ' active ' + (activeCount === 1 ? 'day' : 'days');
              if (gitCount > 0) {
                summaryText += gitCount === activeCount
                  ? ' (from git)'
                  : ' (' + gitCount + ' from git)';
              }
              dailySummaryEl.textContent = summaryText;
            }

            const streaksSummaryEl = document.getElementById('writingStreaksSummary');
            if (streaksSummaryEl) {
              const curS = Number(writingRhythmData.current_streak) || 0;
              const bestS = streaks.reduce(function(m, s) { return Math.max(m, Number(s.days) || 0); }, 0);
              streaksSummaryEl.textContent =
                'Current ' + curS + (curS === 1 ? ' day' : ' days') +
                ' \u00b7 Longest ' + bestS + (bestS === 1 ? ' day' : ' days') +
                ' \u00b7 ' + streaks.length + (streaks.length === 1 ? ' streak' : ' streaks');
            }

            if (dailyCanvas && (!dailyPanel || !dailyPanel.hidden)) {
              const lastStreak = allStreaks.length ? allStreaks[allStreaks.length - 1] : null;
              const curStart = lastStreak && lastStreak.current ? lastStreak.start : '';
              const curEnd = lastStreak && lastStreak.current ? lastStreak.end : '';
              const writtenData = days.map(function(d) { return d.written || 0; });
              const cutData = days.map(function(d) { return -Number(d.cut || 0); });
              const hasCuts = cutData.some(function(v) { return v < 0; });
              const datasets = [{
                label: 'Words added',
                data: writtenData,
                borderRadius: 3,
                maxBarThickness: 18
              }];
              if (hasCuts) {
                datasets.push({
                  label: 'Words removed',
                  data: cutData,
                  borderRadius: 2,
                  maxBarThickness: 18
                });
              }
              const goalKeyEl = document.getElementById('writingRhythmGoalKey');
              const goalTextEl = document.getElementById('writingRhythmGoalText');
              if (goalKeyEl && goalTextEl) {
                if (dailyTarget > 0) {
                  goalTextEl.textContent = 'Net goal ' + dailyTarget.toLocaleString('en-US');
                  goalKeyEl.hidden = false;
                } else {
                  goalKeyEl.hidden = true;
                }
              }
              const annotations = {};
              if (dailyTarget > 0) {
                annotations.goal = {
                  type: 'line',
                  yMin: dailyTarget,
                  yMax: dailyTarget,
                  borderWidth: 1,
                  borderDash: [4, 4],
                  label: {
                    display: false,
                    content: 'Net goal ' + dailyTarget.toLocaleString('en-US'),
                    position: 'end',
                    padding: { x: 5, y: 2 },
                    font: { size: 10, weight: '500' }
                  }
                };
              }
              const hasGitRhythm = days.some(function(d) { return d.active && d.source === 'git'; });
              const dailyBounds = _divergingWordScale(writtenData, cutData, dailyTarget);
              chartRefs.writingRhythmChart = makeChart('writingRhythmChart', chartHeight, {
                type: 'bar',
                plugins: [gitBarDashPlugin],
                data: {
                  _rhythmMode: 'days',
                  _rhythmFlags: days.map(function(d) {
                    return !!(curStart && d.date >= curStart && d.date <= curEnd);
                  }),
                  _rhythmSources: days.map(function(d) { return d.source || 'record'; }),
                  labels: days.map(function(d) { return _rhythmShortDate(d.date); }),
                  datasets: datasets
                },
                options: {
                  layout: { padding: { top: hasGitRhythm ? 18 : 0 } },
                  interaction: { mode: 'index', intersect: false },
                  scales: {
                    x: {
                      stacked: true,
                      grid: { display: false },
                      ticks: { maxRotation: 0, autoSkip: true, maxTicksLimit: phone ? 5 : 8 }
                    },
                    y: _buildDivergingYScale(dailyBounds, 5)
                  },
                  plugins: {
                    legend: {
                      display: hasCuts,
                      position: 'bottom',
                      labels: { boxWidth: 10, font: { size: 10 } }
                    },
                    annotation: { annotations: annotations },
                    tooltip: {
                      callbacks: {
                        title: function(items) {
                          if (!items || !items.length) return '';
                          const d = days[items[0].dataIndex];
                          if (!d) return '';
                          const label = _rhythmShortDate(d.date);
                          if (!d.active) return label + ' \u00b7 Rest day';
                          const streakPart = d.streak > 1
                            ? 'Day ' + d.streak_day + ' of ' + d.streak + 'd streak'
                            : '1d streak';
                          const baseTitle = d.revision_only
                            ? label + ' \u00b7 Revision (' + streakPart + ')'
                            : label + ' \u00b7 ' + streakPart;
                          return d.source === 'git' ? baseTitle + ' \u00b7 from git commit' : baseTitle;
                        },
                        label: function(ctx) {
                          const val = Math.abs(Number(ctx.parsed.y || 0));
                          return (ctx.datasetIndex === 0 ? 'Added: ' : 'Removed: ') + val.toLocaleString('en-US');
                        },
                        footer: function(items) {
                          const d = items && items.length && days[items[0].dataIndex];
                          return d ? _writingNetLabel(d.written, d.cut) : '';
                        }
                      }
                    }
                  }
                }
              });
            }

            if (streaksCanvas && (!streaksPanel || !streaksPanel.hidden)) {
              const emptyNote = document.getElementById('writingStreaksEmpty');
              const hasStreaks = streaks.length > 0;
              streaksCanvas.hidden = !hasStreaks;
              if (emptyNote) emptyNote.hidden = hasStreaks;
              if (hasStreaks) {
                const labels = streaks.map(function(s) {
                  if (s.start === s.end) return _rhythmShortDate(s.start);
                  return _rhythmShortDate(s.start) + '\u2013' + _rhythmShortDate(s.end);
                });
                chartRefs.writingStreaksChart = makeChart('writingStreaksChart', chartHeight, {
                  type: 'bar',
                  data: {
                    _rhythmMode: 'streaks',
                    _rhythmFlags: streaks.map(function(s) { return !!s.current; }),
                    labels: labels,
                    datasets: [{
                      label: 'Streak (days)',
                      data: streaks.map(function(s) { return s.days; }),
                      borderRadius: 4,
                      maxBarThickness: 32
                    }]
                  },
                  options: {
                    scales: {
                      x: {
                        grid: { display: false },
                        ticks: { maxRotation: 0, autoSkip: true, maxTicksLimit: phone ? 4 : 6 }
                      },
                      y: {
                        beginAtZero: true,
                        ticks: { precision: 0, maxTicksLimit: 6 },
                        title: { display: true, text: 'Days' }
                      }
                    },
                    plugins: {
                      legend: { display: false },
                      tooltip: {
                        callbacks: {
                          title: function(items) {
                            if (!items || !items.length) return '';
                            const s = streaks[items[0].dataIndex];
                            if (!s) return '';
                            return s.start === s.end
                              ? _rhythmShortDate(s.start)
                              : _rhythmShortDate(s.start) + ' \u2013 ' + _rhythmShortDate(s.end);
                          },
                          label: function(ctx) {
                            const s = streaks[ctx.dataIndex];
                            if (!s) return '';
                            const parts = [
                              s.days + (s.days === 1 ? ' day' : ' days'),
                              '+' + Number(s.written || 0).toLocaleString('en-US') + ' written'
                            ];
                            if (s.cut) parts.push('\u2212' + Number(s.cut).toLocaleString('en-US') + ' cut');
                            if (s.revision_days) parts.push(s.revision_days + ' revision-only');
                            if (s.current) parts.push('Active');
                            return parts.join(' \u00b7 ');
                          }
                        }
                      }
                    }
                  }
                });
              }
            }

            const noteEl = document.getElementById('writingRhythmNote');
            if (noteEl) {
              const parts = [];
              if (writingRhythmData.has_commits_before && writingRhythmData.record_since) {
                parts.push('Proseview daily record since ' + _rhythmShortDate(writingRhythmData.record_since) + '; git commits before that.');
              } else if (writingRhythmData.record_since) {
                parts.push('Measured from Proseview\u2019s daily record.');
              } else {
                parts.push('Measured from git manuscript commits.');
              }
              parts.push('Revision and cutting days still keep your streak.');
              if (dailyTarget > 0) parts.push('The goal measures net growth: words added minus words removed.');
              noteEl.textContent = parts.join(' ');
            }
          };

          buildWritingRhythmChart();

          window.buildRevisionSceneChart = function(info) {
            if (chartRefs.revisionSceneChart) {
              chartRefs.revisionSceneChart.destroy();
              delete chartRefs.revisionSceneChart;
            }
            const panel = document.getElementById('revisionSceneChartPanel');
            if (!panel || !info || !Array.isArray(info.sessions)) {
              if (panel) panel.hidden = true;
              return;
            }
            const canvas = document.getElementById('revisionSceneChart');
            if (!canvas) return;
            panel.hidden = false;

            const titleEl = document.getElementById('revisionSceneChartTitle');
            const metaEl = document.getElementById('revisionSceneChartMeta');
            const openBtn = document.getElementById('revisionSceneOpenBtn');
            if (titleEl) titleEl.textContent = info.title || '';
            if (metaEl) metaEl.textContent = info.meta || '';
            if (openBtn) {
              openBtn.onclick = function() {
                if (info.path) openSceneModal(info.path);
              };
            }

            const sessions = info.sessions;
            if (!sessions.length) {
              const mount = panel.querySelector('.chart-data');
              if (mount) mount.replaceChildren();
              return;
            }
            const labels = sessions.map(function(s) { return _rhythmShortDate(s[0]); });
            const writtenData = sessions.map(function(s) { return s[1] || 0; });
            const cutData = sessions.map(function(s) { return -Number(s[2] || 0); });
            const hasCuts = cutData.some(function(v) { return v < 0; });
            const datasets = [{
              label: 'Words added',
              data: writtenData,
              borderRadius: 3,
              maxBarThickness: 28
            }];
            if (hasCuts) {
              datasets.push({
                label: 'Words removed',
                data: cutData,
                borderRadius: 2,
                maxBarThickness: 28
              });
            }
            const phone = window.innerWidth < 640;
            const hasGitScene = sessions.some(function(s) { return s[3] === 'git' || s[3] === 'mixed'; });
            const sceneBounds = _divergingWordScale(writtenData, cutData, 0);
            chartRefs.revisionSceneChart = makeChart('revisionSceneChart', phone ? 165 : 175, {
              type: 'bar',
              plugins: [gitBarDashPlugin],
              data: {
                _rhythmMode: 'days',
                _rhythmFlags: sessions.map(function(_, idx) { return idx === sessions.length - 1; }),
                _rhythmSources: sessions.map(function(s) { return s[3] || 'record'; }),
                labels: labels,
                datasets: datasets
              },
              options: {
                layout: { padding: { top: hasGitScene ? 18 : 0 } },
                interaction: { mode: 'index', intersect: false },
                scales: {
                  x: {
                    stacked: true,
                    grid: { display: false },
                    ticks: { maxRotation: 0, autoSkip: true, maxTicksLimit: phone ? 5 : 10 }
                  },
                  y: _buildDivergingYScale(sceneBounds, 4)
                },
                plugins: {
                  legend: {
                    display: hasCuts,
                    position: 'bottom',
                    labels: { boxWidth: 10, font: { size: 10 } }
                  },
                  tooltip: {
                    callbacks: {
                      title: function(items) {
                        if (!items || !items.length) return '';
                        const s = sessions[items[0].dataIndex];
                        if (!s) return '';
                        const dayLabel = _rhythmShortDate(s[0]);
                        if (s[3] === 'git') return dayLabel + ' \u00b7 from git commit';
                        if (s[3] === 'mixed') return dayLabel + ' \u00b7 includes git commit';
                        return dayLabel;
                      },
                      label: function(ctx) {
                        return (ctx.datasetIndex === 0 ? 'Added: ' : 'Removed: ') + Math.abs(Number(ctx.parsed.y || 0)).toLocaleString('en-US');
                      },
                      footer: function(items) {
                        const s = items && items.length && sessions[items[0].dataIndex];
                        return s ? _writingNetLabel(s[1], s[2]) : '';
                      }
                    }
                  }
                }
              }
            });
          };

        });

        function _mtimeForAbsPath(absPath) {
            // The annotation endpoints refuse a write when the file changed
            // since this page rendered it. meta is keyed by display path, so
            // find the entry whose abs_path matches.
            for (const p in meta) {
                if (meta[p] && meta[p].abs_path === absPath) return meta[p].mtime;
            }
            return undefined;
        }

        // Tasks: every TODO and note in the scenes, laid out like Plans (a
        // search, filter pills, one list). Editing happens in the scene: a
        // row opens its scene at that line. A TODO can become a plan.
        var _tasksFilter = {q: '', kind: 'all', tag: ''};
        // TODOs turned into plans this visit, shown in place with Undo.
        var _tasksConverted = [];
        var PLAN_ICON = '<svg viewBox="0 0 24 24" aria-hidden="true" focusable="false"><path d="M9 5H7a2 2 0 0 0-2 2v12a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V7a2 2 0 0 0-2-2h-2"/><rect x="9" y="3" width="6" height="4" rx="1"/><path d="M9 12h6M9 16h4"/></svg>';

        function _taskItems() {
            var items = [];
            paths.forEach(function(path, order) {
                var m = meta[path] || {};
                (m.todos || []).forEach(function(t) { items.push({kind: 'todo', tag: 'todo', path: path, order: order, t: t}); });
                (m.notes || []).forEach(function(n) { items.push({kind: 'note', tag: n.tag || 'note', path: path, order: order, t: n}); });
            });
            _tasksConverted.forEach(function(c) { items.push({kind: 'converted', tag: 'todo', path: c.path, order: paths.indexOf(c.path), t: c.t, c: c}); });
            items.sort(function(x, y) { return (x.order - y.order) || ((x.t.line || 0) - (y.t.line || 0)); });
            return items;
        }

        function _taskSceneLabel(path) {
            var m = meta[path] || {};
            return m.title || path.split('/').pop().replace(/\.md$/i, '');
        }

        // "Ch 3 · Scene 2" from the chapter folder and the scene's place in
        // it, in reading order. A ch00-prolog folder reads "Prologue"; a
        // file outside a chapter folder has no number.
        // "Chapter 2 · Scene 4": the chapter as Read the book heads it (its
        // name, or its place in the book's order, whatever its folder is
        // called), and the scene's place in it. Arcs labels scenes the same way.
        var _taskPlaces = null;
        function _taskPlace(path) {
            if (!_taskPlaces || _taskPlaces.paths !== paths || _taskPlaces.n !== paths.length) {
                _taskPlaces = {paths: paths, n: paths.length, at: {}};
                var chapters = typeof _bookChapters === 'function' ? _bookChapters() : [];
                chapters.forEach(function(chapter) {
                    var first = chapter.scenes[0] || '';
                    var folder = first.slice(0, first.lastIndexOf('/') + 1).replace(/\/$/, '');
                    var heading = /(?:^|\/)[^/]*prolog[^/]*$/i.test(folder) ? 'Prologue'
                        : /(?:^|\/)[^/]*epilog[^/]*$/i.test(folder) ? 'Epilogue' : chapter.heading;
                    chapter.scenes.forEach(function(p, i) {
                        _taskPlaces.at[p] = heading ? heading + ' \u00b7 Scene ' + (i + 1) : (chapter.scenes.length > 1 ? 'Scene ' + (i + 1) : '');
                    });
                });
            }
            return _taskPlaces.at[path] || '';
        }

        function _taskMatches(item, f) {
            if (f.kind === 'todo' && item.tag !== 'todo') return false;
            if (f.kind === 'note' && item.kind !== 'note') return false;
            if (f.tag && item.tag !== f.tag) return false;
            if (!f.q) return true;
            var hay = [item.t.text, item.tag, item.path, _taskSceneLabel(item.path), (meta[item.path] || {}).chapter, _taskPlace(item.path)].join('\n').toLowerCase();
            return hay.indexOf(f.q.toLowerCase()) !== -1;
        }

        function _taskRowHtml(item) {
            var t = item.t, path = item.path;
            var place = _taskPlace(path);
            var meta2 = place ? ['<span class="task-place">' + escHtml(place) + '</span>'] : [];
            meta2.push('<span>' + escHtml(_taskSceneLabel(path)) + '</span>');
            meta2.push('<span>' + (t.source === 'frontmatter' ? 'In frontmatter' : t.line ? 'Line ' + t.line : 'In scene') + '</span>');
            if (item.kind === 'converted') {
                var c = item.c;
                return '<article class="dash-list-row task-row is-converted" data-converted="' + attrEscape(c.undo) + '">' +
                    '<div class="dash-row-heading"><span class="note-tag-chip note-tag-plan">plan</span>' +
                    '<a class="dash-row-title" href="#/plan/' + encodeURIComponent(c.number) + '">' + escHtml(c.number + ' \u00b7 ' + c.title) + '</a>' +
                    '<span class="task-row-actions"><button type="button" class="btn-ghost task-undo-btn"' + (c.busy ? ' disabled' : '') + '>Undo</button></span></div>' +
                    '<div class="dash-row-meta"><span>Turned into a plan</span>' + meta2.join('') + '</div>' +
                    (c.error ? '<p class="task-row-error" role="alert">' + escHtml(c.error) + '</p>' : '') + '</article>';
            }
            var abs = (meta[path] || {}).abs_path || '';
            var canPlan = item.kind === 'todo' && !window.PROSEVIEW_STATIC && abs;
            var key = item.kind + '|' + path + '|' + (t.line || '') + '|' + t.text;
            return '<article class="dash-list-row task-row" data-task-key="' + attrEscape(key) + '">' +
                '<div class="dash-row-heading"><span class="note-tag-chip note-tag-' + escHtml(item.tag) + '">' + escHtml(item.tag) + '</span>' +
                '<a class="dash-row-title task-open" href="#/scene/' + encodeURIComponent(path) + '" data-scene-path="' + attrEscape(path) + '" data-para="' + (typeof t.paragraph_index === 'number' ? t.paragraph_index : -1) + '">' + escHtml(t.text) + '</a>' +
                (canPlan ? '<span class="task-row-actions"><button type="button" class="task-row-icon task-to-plan" title="Make a plan from this TODO; it leaves the scene" data-path="' + attrEscape(path) + '" data-abs-path="' + attrEscape(abs) + '" data-text="' + attrEscape(t.text) + '" data-line="' + (t.line || '') + '" data-source="' + attrEscape(t.source || 'inline') + '">' + PLAN_ICON + '<span>Make a plan</span></button></span>' : '') +
                '</div><div class="dash-row-meta">' + meta2.join('') + '</div>' +
                (item.error ? '<p class="task-row-error" role="alert">' + escHtml(item.error) + '</p>' : '') + '</article>';
        }

        function buildTasksTab() {
            var list = document.getElementById('tasksList');
            var pills = document.getElementById('tasksFilters');
            if (!list || !pills) return;
            var f = _tasksFilter;
            var items = _taskItems();
            var real = items.filter(function(i) { return i.kind !== 'converted'; });
            var tags = [];
            real.forEach(function(i) { if (i.kind === 'note' && tags.indexOf(i.tag) === -1) tags.push(i.tag); });
            if (f.tag && tags.indexOf(f.tag) === -1) f.tag = '';
            function count(fn) { return real.filter(fn).length; }
            function pill(label, n, active, attrs) {
                return '<button type="button" class="dash-filter-pill' + (active ? ' active' : '') + '" aria-pressed="' + active + '" ' + attrs + '>' + escHtml(label) + (n === null ? '' : '<small>' + n + '</small>') + '</button>';
            }
            var html = pill('All', real.length, f.kind === 'all' && !f.tag, 'data-kind="all"') +
                pill('TODOs', count(function(i) { return i.kind === 'todo'; }), f.kind === 'todo', 'data-kind="todo"') +
                pill('Notes', count(function(i) { return i.kind === 'note'; }), f.kind === 'note' && !f.tag, 'data-kind="note"');
            if (tags.length > 1 || (tags.length === 1 && tags[0] !== 'note')) {
                html += '<span class="dash-filter-sep" aria-hidden="true"></span>' + tags.map(function(tag) {
                    return pill(tag.charAt(0).toUpperCase() + tag.slice(1), count(function(i) { return i.tag === tag; }), f.tag === tag, 'data-tag="' + attrEscape(tag) + '"');
                }).join('');
            }
            pills.innerHTML = html;
            var search = document.getElementById('tasksSearch');
            if (search && search.value !== f.q && document.activeElement !== search) search.value = f.q;
            var shown = items.filter(function(i) { return _taskMatches(i, f); });
            if (!real.length && !_tasksConverted.length) {
                list.innerHTML = '<p class="notes-empty">No TODOs or tagged notes in your scenes yet. Select text and choose <strong>Add comment</strong>, or write <code>&lt;!-- TODO: \u2026 --&gt;</code>, <code>%% TODO: \u2026 %%</code>, or <code>&lt;!-- NOTE[tag]: \u2026 --&gt;</code>.</p>';
                return;
            }
            if (!shown.length) {
                list.innerHTML = '<p class="notes-empty">Nothing matches. <button type="button" class="view-description-link tasks-clear-filters">Show all</button></p>';
                return;
            }
            list.innerHTML = shown.map(_taskRowHtml).join('');
        }
        function buildTodosTab() { buildTasksTab(); }
        function buildNotesTab() { buildTasksTab(); }


        // "What changed": words written and cut, scene by scene, from
        // Proseview's own daily record or against a chosen commit. Every view
        // says what it is measured against; a gap in the record is named.
        const _ledger = {source: 'record', period: 'today', sha: '', seq: 0};

        function openLedger(source) {
            const dialog = document.getElementById('ledgerDialog');
            if (!dialog) return;
            if (source) _ledger.source = source;
            if (!dialog.open) dialog.showModal();
            loadLedger();
        }

        function _ledgerDay(iso) {
            const [y, m, d] = iso.split('-').map(Number);
            return new Date(y, m - 1, d).toLocaleDateString('en-US', {month: 'short', day: 'numeric'});
        }

        function loadLedger() {
            document.querySelectorAll('[data-ledger-source]').forEach(function(btn) {
                btn.setAttribute('aria-checked', String(btn.dataset.ledgerSource === _ledger.source));
            });
            const period = document.getElementById('ledgerPeriod');
            const commit = document.getElementById('ledgerCommit');
            period.hidden = _ledger.source !== 'record';
            period.value = _ledger.period;
            // The diagram draws the commits as a line to click; the list stays for state.
            commit.hidden = true;
            const body = document.getElementById('ledgerBody');
            body.innerHTML = '<p class="ledger-basis">Measuring…</p>';
            const query = new URLSearchParams({source: _ledger.source, period: _ledger.period, sha: _ledger.sha});
            const seq = ++_ledger.seq;
            fetch('/api/what-changed?' + query, {headers: pvHeaders()})
                .then(function(r) { return r.json(); })
                .then(function(data) { if (seq === _ledger.seq) renderLedger(data); })
                .catch(function(err) {
                    if (seq === _ledger.seq) body.innerHTML = '<p class="ledger-basis">Could not measure: ' + escHtml(String(err)) + '</p>';
                });
        }

        function renderLedger(data) {
            const body = document.getElementById('ledgerBody');
            const commit = document.getElementById('ledgerCommit');
            if (data.source === 'git' && data.commits) {
                commit.innerHTML = data.commits.map(function(c) {
                    return '<option value="' + attrEscape(c.sha) + '"' + (c.sha === data.sha ? ' selected' : '') + '>'
                        + escHtml(_ledgerDay(c.date) + ' · ' + c.subject) + '</option>';
                }).join('');
                _ledger.sha = data.sha || '';
            }
            if (data.error) {
                body.innerHTML = '<p class="ledger-basis">Could not measure: ' + escHtml(data.error) + '</p>';
                return;
            }
            let html = '';
            if (data.title) html += '<p class="ledger-subtitle">' + escHtml(data.title) + '</p>';
            if (data.basis) html += '<p class="ledger-basis">' + escHtml(data.basis) + '</p>';
            (data.notes || []).forEach(function(note) {
                html += '<p class="ledger-note-callout">' + escHtml(note) + '</p>';
            });
            if (data.empty) {
                body.innerHTML = html + '<p class="ledger-empty-note">' + escHtml(data.empty) + '</p>';
                return;
            }
            html += '<div class="ledger-diagram"></div>';
            html += '<p class="ledger-note">Text moved from one scene to another counts as cut where it left and written where it landed.</p>';
            body.innerHTML = html;
            const seq = _ledger.seq;
            _ledgerDiagramModule().then(function(mod) {
                const box = body.querySelector('.ledger-diagram');
                if (!box || seq !== _ledger.seq) return;
                mod.render(box, data, {
                    onPick: function(path) { document.getElementById('ledgerDialog').close(); openSceneModal(path); },
                    onCommit: function(sha) { _ledger.sha = sha; loadLedger(); },
                });
            }, function() {
                const box = body.querySelector('.ledger-diagram');
                if (box) box.innerHTML = '<p class="ledger-basis">Could not load the diagram. Reload the page and try again.</p>';
            });
        }

        // The diagram is loaded on first open (assets/lazy/what-changed.*).
        let _ledgerDiagramLoading = null;
        function _ledgerDiagramModule() {
            if (window.proseviewWhatChanged) return Promise.resolve(window.proseviewWhatChanged);
            if (_ledgerDiagramLoading) return _ledgerDiagramLoading;
            _ledgerDiagramLoading = new Promise(function(resolve, reject) {
                const css = document.createElement('link');
                css.rel = 'stylesheet';
                css.href = '/assets/lazy/what-changed.css';
                document.head.appendChild(css);
                const script = document.createElement('script');
                script.src = '/assets/lazy/what-changed.js';
                script.onload = function() { window.proseviewWhatChanged ? resolve(window.proseviewWhatChanged) : reject(); };
                script.onerror = function() { _ledgerDiagramLoading = null; script.remove(); reject(); };
                document.head.appendChild(script);
            });
            return _ledgerDiagramLoading;
        }

        document.addEventListener('click', function(e) {
            const source = e.target.closest('#ledgerDialog [data-ledger-source]');
            if (source) {
                _ledger.source = source.dataset.ledgerSource;
                loadLedger();
            }
        });

        document.addEventListener('change', function(e) {
            if (e.target.id === 'ledgerPeriod') { _ledger.period = e.target.value; loadLedger(); }
            if (e.target.id === 'ledgerCommit') { _ledger.sha = e.target.value; loadLedger(); }
        });


        function _refreshSceneMeta(path) {
            return fetch('/scene-data?path=' + encodeURIComponent(path), {cache: 'no-store'})
                .then(function(r) { return r.ok ? r.json() : null; })
                .then(function(data) {
                    if (data && data.meta && data.meta[path]) meta[path] = data.meta[path];
                    if (data && data.contents && data.contents[path] !== undefined) contents[path] = data.contents[path];
                })
                .catch(function() {});
        }

        function _tasksPost(url, body) {
            return fetch(url, {method: 'POST', headers: pvHeaders(), body: JSON.stringify(body)})
                .then(function(r) { return r.json(); }, function() { return {ok: false, error: 'Proseview could not be reached. Try again.'}; });
        }

        function _taskToPlan(btn) {
            var row = btn.closest('.task-row');
            btn.disabled = true;
            var path = btn.dataset.path;
            var t = {text: btn.dataset.text, line: parseInt(btn.dataset.line, 10) || null, source: btn.dataset.source};
            _tasksPost('/todo-to-plan', {abs_path: btn.dataset.absPath, scene: path, todo_text: t.text, line: t.line,
                source: t.source, open_mtime: _mtimeForAbsPath(btn.dataset.absPath)}).then(function(data) {
                if (!data.ok) {
                    btn.disabled = false;
                    var err = row && row.querySelector('.task-row-error');
                    if (!err && row) { err = document.createElement('p'); err.className = 'task-row-error'; err.setAttribute('role', 'alert'); row.appendChild(err); }
                    if (err) err.textContent = 'Could not make a plan: ' + (data.error || 'unknown error') + '. The TODO is still in the scene.';
                    return;
                }
                _tasksConverted.push({path: path, t: t, number: data.plan.number, title: data.plan.title, undo: data.undo});
                return _refreshSceneMeta(path).then(function() {
                    buildTasksTab();
                    var undo = document.querySelector('.task-row[data-converted="' + data.undo + '"] .task-undo-btn');
                    if (undo) undo.focus();
                });
            });
        }

        function _taskUndo(btn) {
            var row = btn.closest('.task-row');
            var c = _tasksConverted.find(function(x) { return x.undo === row.dataset.converted; });
            if (!c) return;
            c.busy = true; c.error = '';
            buildTasksTab();
            _tasksPost('/todo-to-plan/undo', {undo: c.undo}).then(function(data) {
                c.busy = false;
                if (!data.ok) { c.error = data.error || 'Could not undo.'; buildTasksTab(); return; }
                _tasksConverted = _tasksConverted.filter(function(x) { return x !== c; });
                return _refreshSceneMeta(c.path).then(buildTasksTab);
            });
        }

        function _openTask(link) {
            var path = link.dataset.scenePath;
            var para = parseInt(link.dataset.para, 10);
            if (openSceneModal(path) === false) return;
            if (para >= 0) setTimeout(function() { _scrollToPara(para); }, 120);
        }

        document.addEventListener('input', function(e) {
            if (e.target && e.target.id === 'tasksSearch') { _tasksFilter.q = e.target.value.trim(); buildTasksTab(); }
        });
        document.addEventListener('click', function(e) {
            if (!e.target.closest) return;
            var pill = e.target.closest('#tasksFilters .dash-filter-pill');
            if (pill) {
                if (pill.dataset.tag) {
                    var same = _tasksFilter.tag === pill.dataset.tag;
                    _tasksFilter.kind = same ? 'all' : 'note';
                    _tasksFilter.tag = same ? '' : pill.dataset.tag;
                } else {
                    _tasksFilter.kind = pill.dataset.kind; _tasksFilter.tag = '';
                }
                buildTasksTab();
                var again = document.querySelector('#tasksFilters .dash-filter-pill.active');
                if (again) again.focus();
                return;
            }
            if (e.target.closest('.tasks-clear-filters')) {
                _tasksFilter = {q: '', kind: 'all', tag: ''};
                var box = document.getElementById('tasksSearch'); if (box) box.value = '';
                buildTasksTab();
                return;
            }
            var toPlan = e.target.closest('.task-to-plan');
            if (toPlan) { e.preventDefault(); _taskToPlan(toPlan); return; }
            var undo = e.target.closest('.task-undo-btn');
            if (undo) { e.preventDefault(); _taskUndo(undo); return; }
            var open = e.target.closest('a.task-open[data-scene-path]');
            // A plain click opens the scene in place at the line; a modified
            // click opens it in a new tab (86-new-tab-links.js).
            if (open && !e.metaKey && !e.ctrlKey && !e.shiftKey && e.button === 0) { e.preventDefault(); _openTask(open); }
        });

        // Try several strategies to locate the paragraph in the live DOM
        // and scroll/flash it. Falls back to retries because ProseMirror
        // may finish mounting after the click fires (the user can click
        // immediately after a refresh).
        function _scrollToPara(paraIdx, attempt) {
            attempt = attempt || 0;
            var target = _findParaTarget(paraIdx);
            if (!target && attempt < 4) {
                setTimeout(function() { _scrollToPara(paraIdx, attempt + 1); }, 80);
                return;
            }
            if (!target) {
                console.warn('[proseview] task-jump: no DOM target for paragraph', paraIdx);
                return;
            }
            // ``block: 'start'`` aligns the target to the top of the
            // scroll container (modulo CSS scroll-padding-top). This makes
            // the jump visually unambiguous even when two TODO/Note
            // markers sit a few pixels apart in adjacent paragraphs --
            // ``block: 'center'`` produced nearly identical scroll
            // positions for those, so the second click looked like a no-op.
            target.scrollIntoView({ behavior: 'smooth', block: 'start' });
            target.classList.add('para-flash');
            setTimeout(function() { target.classList.remove('para-flash'); }, 1600);
        }

        // Resolve a paragraph index (counted by paragraph_blocks() in
        // scenes.py) to a DOM element under the live ProseMirror view.
        // paragraph_blocks() splits on blank lines and filters out
        // headings; we apply the same filter to the rendered DOM so the
        // index lines up.
        //
        // Subtle point: the line-number gutter plugin emits a
        // Decoration.widget(offset+1) for every top-level node. For
        // paragraphs (non-atom) the widget renders INSIDE the <p>, so
        // it doesn't appear as a sibling. For annotation atoms the
        // widget can't render inside the atom, so ProseMirror places it
        // as a top-level sibling immediately after the annotation. That
        // shifted every index past the first annotation by one and made
        // task-jump arrows for any TODO/Note after a previous annotation
        // land on a .pm-line-jump <a> instead of the annotation itself.
        function _findParaTarget(paraIdx) {
            if (!Number.isFinite(paraIdx) || paraIdx < 0) return null;
            var host = document.getElementById('sceneProseHost');
            if (!host) return null;
            var root = host.querySelector('.ProseMirror');
            if (!root) return null;
            var blocks = [];
            for (var i = 0; i < root.children.length; i++) {
                var el = root.children[i];
                if (/^H[1-6]$/i.test(el.tagName)) continue;
                if (el.classList && el.classList.contains('ProseMirror-widget')) continue;
                blocks.push(el);
            }
            return blocks[paraIdx] || null;
        }

        function closeAllPopovers() {
            document.querySelectorAll('.note-popover.is-open, .todo-popover.is-open').forEach(function(p) { p.classList.remove('is-open'); });
        }

        function postAndReload(url, body, errorMsg, disableBtn) {
            if (disableBtn) disableBtn.disabled = true;
            fetch(url, {method: 'POST', headers: pvHeaders(), body: JSON.stringify(body)})
                .then(function(r) { return r.json(); })
                .then(function(data) {
                    if (data.ok) {
                        if (typeof _dashboardStale !== 'undefined') _dashboardStale = true;
                        var activeScene = (typeof paths !== 'undefined' && typeof curIdx !== 'undefined' && curIdx >= 0) ? paths[curIdx] : null;
                        if (typeof refreshContent === 'function') {
                            refreshContent(activeScene ? [activeScene] : null);
                        } else {
                            location.reload();
                        }
                    } else {
                        if (disableBtn) disableBtn.disabled = false;
                        var msg = errorMsg + ': ' + (data.error || 'unknown error');
                        if (typeof sidebarShowToast === 'function') {
                            sidebarShowToast(msg, true);
                        }
                    }
                })
                .catch(function(err) {
                    if (disableBtn) disableBtn.disabled = false;
                    var msg = 'Request failed: ' + (err.message || err);
                    if (typeof sidebarShowToast === 'function') {
                        sidebarShowToast(msg, true);
                    }
                });
        }

        document.addEventListener('click', function(e) {
            // "+ Add frontmatter": write an empty frontmatter scaffold into a
            // scene that has none. Every key lands blank on purpose -- a
            // guessed value would read like something the writer typed.
            const fmAddBtn = e.target.closest('.fm-add-scaffold');
            if (fmAddBtn) {
                const absPath = fmAddBtn.dataset.absPath;
                if (!absPath) return;
                postAndReload(
                    '/add-frontmatter',
                    {abs_path: absPath, open_mtime: _mtimeForAbsPath(absPath)},
                    'Could not add the frontmatter block',
                    fmAddBtn
                );
                return;
            }
            // Note icon: toggle popover open/closed
            const noteIcon = e.target.closest('.note-marker-icon');
            if (noteIcon) {
                const popover = noteIcon.closest('.note-marker') && noteIcon.closest('.note-marker').querySelector('.note-popover');
                if (popover) {
                    const wasOpen = popover.classList.contains('is-open');
                    closeAllPopovers();
                    if (!wasOpen) popover.classList.add('is-open');
                }
                return;
            }

            // TODO icon: toggle popover open/closed
            const todoIcon = e.target.closest('.todo-marker-icon');
            if (todoIcon) {
                const popover = todoIcon.closest('.todo-marker') && todoIcon.closest('.todo-marker').querySelector('.todo-popover');
                if (popover) {
                    const wasOpen = popover.classList.contains('is-open');
                    closeAllPopovers();
                    if (!wasOpen) popover.classList.add('is-open');
                }
                return;
            }

            // Click outside all markers/popovers: close everything
            if (!e.target.closest('.note-marker') && !e.target.closest('.note-popover') &&
                !e.target.closest('.todo-marker') && !e.target.closest('.todo-popover')) {
                closeAllPopovers();
            }
        });

        document.addEventListener('keydown', function(e) {
            if (e.key === 'Escape') closeAllPopovers();
        });

        // The section tabs scroll sideways in a narrow window, and their right
        // edge fades out. Center the active tab in the strip (the page itself
        // never scrolls for it), and drop the fade once the strip is at its end.
        function syncTabNavFade(nav) {
            if (!nav) return;
            var atEnd = nav.scrollLeft + nav.clientWidth >= nav.scrollWidth - 2;
            nav.classList.toggle('is-at-end', atEnd);
        }
        function keepTabInView(btn) {
            var nav = btn && btn.closest ? btn.closest('.tab-nav') : null;
            if (!nav) return;
            if (nav.scrollWidth > nav.clientWidth + 1) {
                var nr = nav.getBoundingClientRect();
                var br = btn.getBoundingClientRect();
                nav.scrollLeft += (br.left + br.width / 2) - (nr.left + nr.width / 2);
            }
            syncTabNavFade(nav);
        }
        document.querySelectorAll('.tab-nav').forEach(function(nav) {
            nav.addEventListener('scroll', function() { syncTabNavFade(nav); }, {passive: true});
        });
        window.addEventListener('resize', function() {
            keepTabInView(document.querySelector('.app-toolbar button[data-tab].active'));
        });

        function showTab(name) {
            name = canonicalTab(name);
            if (name === 'settings') {
                openSettings();
                return;
            }
            const targetBtn = document.querySelector('.app-toolbar button[data-tab="' + name + '"]');
            if (name === 'reading-room' && (window.PROSEVIEW_STATIC || (targetBtn && targetBtn.hidden))) {
                name = 'overview';
            }
            saveActiveScrollPosition();
            if (_dashboardStale) {
                history.replaceState(history.state, '', '#/tab/' + name);
                if (reloadIfDashboardStale()) return;
            }
            if (typeof window.hideSelectionPill === 'function') window.hideSelectionPill();
            document.querySelectorAll('.tab-panel').forEach(p => p.classList.remove('active'));
            delete document.documentElement.dataset.planPage;
            document.querySelectorAll('.app-toolbar button[data-tab], .activity-btn[data-tab]').forEach(function(b) {
                b.classList.remove('active');
                b.removeAttribute('aria-current');
            });
            document.querySelectorAll('.activity-btn[data-tab="' + name + '"]').forEach(function(b) {
                b.classList.add('active');
                b.setAttribute('aria-current', 'page');
            });
            const panel = document.getElementById('tab-' + name);
            if (panel) panel.classList.add('active');
            const btn = document.querySelector('.app-toolbar button[data-tab="' + name + '"]');
            if (btn) {
                btn.classList.add('active');
                btn.setAttribute('aria-current', 'page');
                // In a narrow window the tabs scroll in their own strip with a
                // fading right edge; bring the chosen one clear of the fade.
                keepTabInView(btn);
            }
            currentTab = name;
            refreshLongformOutline();
            if (name === 'overview' && typeof buildWritingRhythmChart === 'function') buildWritingRhythmChart();
            if (name === 'analysis') buildAnalysisTab();
            if (name === 'timeline') buildTimelineTab();
            if (name === 'links') loadLinksTab();
            if (name === 'arcs') loadArcsTab();
            if (name === 'tasks') buildTasksTab();
            if (name === 'plans' && typeof loadPlansUI === 'function') loadPlansUI();
            if (name === 'reading-room' && typeof buildReadingRoomTab === 'function') buildReadingRoomTab();
            if (name === 'reading-room' && typeof syncInspirationAiNote === 'function') syncInspirationAiNote();
            routeToHash('/tab/' + name, true);
            restoreActiveScrollPosition();
            // The chat names the view it is on, so it follows a change of tab.
            if (typeof renderDiscussContext === 'function' && document.getElementById('discussContext')) renderDiscussContext();
        }

        const ROUTE_HISTORY_INDEX = 'proseviewRouteIndex';
        const ROUTE_HISTORY_MAX_KEY = 'proseview-route-max-index';
        let routeHistoryIndex = Number.isInteger(history.state && history.state[ROUTE_HISTORY_INDEX])
            ? history.state[ROUTE_HISTORY_INDEX]
            : 0;
        let routeHistoryMaxIndex = routeHistoryIndex;
        try {
            const storedMax = parseInt(sessionStorage.getItem(ROUTE_HISTORY_MAX_KEY), 10);
            if (Number.isInteger(storedMax) && storedMax > routeHistoryMaxIndex) {
                routeHistoryMaxIndex = storedMax;
            }
        } catch (err) { /* ignore storage errors */ }
        if (!Number.isInteger(history.state && history.state[ROUTE_HISTORY_INDEX])) {
            history.replaceState(
                Object.assign({}, history.state || {}, {[ROUTE_HISTORY_INDEX]: routeHistoryIndex}),
                '',
                window.location.href
            );
        }
        let restoringGuardedTraversal = null;

        function _persistRouteHistoryMax() {
            try { sessionStorage.setItem(ROUTE_HISTORY_MAX_KEY, String(routeHistoryMaxIndex)); } catch (err) {}
        }

        function syncPwaDisplayMode() {
            const queries = [
                '(display-mode: standalone)',
                '(display-mode: tabbed)',
                '(display-mode: minimal-ui)',
                '(display-mode: window-controls-overlay)',
            ];
            const isPwa = window.navigator.standalone === true
                || (typeof window.matchMedia === 'function'
                    && queries.some(function(q) { return window.matchMedia(q).matches; }));
            if (isPwa) {
                document.documentElement.dataset.pwa = 'true';
            } else {
                delete document.documentElement.dataset.pwa;
            }
        }

        function syncPwaNavButtons() {
            const canBack = routeHistoryIndex > 0;
            const canForward = routeHistoryIndex < routeHistoryMaxIndex;
            document.querySelectorAll('.pwa-nav-btn[data-pwa-nav="back"]').forEach(function(btn) {
                btn.disabled = !canBack;
            });
            document.querySelectorAll('.pwa-nav-btn[data-pwa-nav="forward"]').forEach(function(btn) {
                btn.disabled = !canForward;
            });
        }

        function pwaNavBack() {
            if (routeHistoryIndex > 0) history.back();
        }

        function pwaNavForward() {
            if (routeHistoryIndex < routeHistoryMaxIndex) history.forward();
        }

        function pwaNavRefresh() {
            if (typeof guardDirtySceneNavigation === 'function' && guardDirtySceneNavigation()) {
                if (typeof showUnsavedDialog === 'function') {
                    showUnsavedDialog({ onContinue: function() { window.location.reload(); } });
                    return;
                }
            }
            window.location.reload();
        }

        syncPwaDisplayMode();
        if (typeof window.matchMedia === 'function') {
            ['(display-mode: standalone)', '(display-mode: tabbed)', '(display-mode: minimal-ui)', '(display-mode: window-controls-overlay)'].forEach(function(q) {
                try {
                    const mq = window.matchMedia(q);
                    if (mq && typeof mq.addEventListener === 'function') mq.addEventListener('change', syncPwaDisplayMode);
                } catch (err) {}
            });
        }
        syncPwaNavButtons();

        function routeToHash(fragment, push) {
            if (suppressHashWrite) return;
            const full = '#' + fragment;
            if (window.location.hash === full) return;
            if (push) {
                routeHistoryIndex += 1;
                routeHistoryMaxIndex = routeHistoryIndex;
                _persistRouteHistoryMax();
                history.pushState({[ROUTE_HISTORY_INDEX]: routeHistoryIndex}, '', full);
            } else {
                history.replaceState({[ROUTE_HISTORY_INDEX]: routeHistoryIndex}, '', full);
            }
            syncPwaNavButtons();
        }

        function parseHashRoute() {
            const raw = window.location.hash;
            if (!raw || raw === '#' || raw === '#/') return null;
            const clean = raw.replace(/^#\/?/, '');
            const slash = clean.indexOf('/');
            if (slash < 0) return { kind: clean, arg: '' };
            const kind = clean.substring(0, slash);
            let arg = clean.substring(slash + 1);
            try { arg = decodeURIComponent(arg); } catch (err) { /* keep raw */ }
            // Cases were renamed plans: old links (#/case/CS-1001, #/tab/cases) still work.
            if (kind === 'case') return { kind: 'plan', arg: arg.replace(/^CS-/i, 'PL-') };
            if (kind === 'tab' && arg === 'cases') return { kind: 'tab', arg: 'plans' };
            return { kind: kind, arg: arg };
        }

        function applyHashRoute() {
            const route = parseHashRoute();
            const planReturn = _diffPageIsOpen() ? _diffPage.planReturn : null;
            if (restoringGuardedTraversal) {
                const pending = restoringGuardedTraversal;
                restoringGuardedTraversal = null;
                routeHistoryIndex = pending.activeIndex;
                syncPwaNavButtons();
                showUnsavedDialog({onContinue: function() {
                    history.go(pending.delta);
                }});
                return;
            }
            if (typeof guardDirtySceneNavigation === 'function' && guardDirtySceneNavigation()) {
                const activeScene = paths[curIdx];
                const sameScene = route && route.kind === 'scene' && route.arg === activeScene;
                if (!sameScene) {
                    const targetIndex = history.state && history.state[ROUTE_HISTORY_INDEX];
                    const delta = Number.isInteger(targetIndex) ? targetIndex - routeHistoryIndex : 0;
                    if (delta) {
                        restoringGuardedTraversal = {
                            activeIndex: routeHistoryIndex,
                            delta: delta,
                        };
                        history.go(-delta);
                    } else {
                        // A manually assigned hash has no indexed History API
                        // entry. Keep the active route visible without adding
                        // synthetic entries, then replay the pending URL only
                        // after the writer confirms.
                        const pendingUrl = window.location.href;
                        const activeHash = '#/scene/' + encodeURIComponent(activeScene).replace(/%2F/gi, '/');
                        history.replaceState(
                            {[ROUTE_HISTORY_INDEX]: routeHistoryIndex}, '', activeHash
                        );
                        showUnsavedDialog({onContinue: function() {
                            history.replaceState(
                                {[ROUTE_HISTORY_INDEX]: routeHistoryIndex}, '', pendingUrl
                            );
                            applyHashRoute();
                        }});
                    }
                    return;
                }
                return;
            }
            const targetIndex = history.state && history.state[ROUTE_HISTORY_INDEX];
            if (Number.isInteger(targetIndex)) {
                routeHistoryIndex = targetIndex;
                if (routeHistoryIndex > routeHistoryMaxIndex) {
                    routeHistoryMaxIndex = routeHistoryIndex;
                    _persistRouteHistoryMax();
                }
            } else {
                routeHistoryIndex += 1;
                routeHistoryMaxIndex = routeHistoryIndex;
                _persistRouteHistoryMax();
                history.replaceState(
                    Object.assign({}, history.state || {}, {[ROUTE_HISTORY_INDEX]: routeHistoryIndex}),
                    '',
                    window.location.href
                );
            }
            syncPwaNavButtons();
            suppressHashWrite = true;
            routeHydrating = true;
            try {
                if ((!route || route.kind !== 'scene') && typeof window.hideSelectionPill === 'function') window.hideSelectionPill();
                if (!route) {
                    delete document.documentElement.dataset.view;
                    showTab('overview');
                    return;
                }
                if (route.kind === 'tab') {
                    delete document.documentElement.dataset.view;
                    showTab(canonicalTab(route.arg));
                } else if (route.kind === 'scene' && route.arg && paths.indexOf(route.arg) >= 0) {
                    openSceneModal(route.arg);
                } else if (route.kind === 'file' && route.arg) {
                    previewRepoFile(route.arg, { route: false });
                } else if (route.kind === 'book' && paths.length) {
                    openBookView(route.arg || null, { route: false, focus: false });
                } else if (route.kind === 'diff' && diffPageTarget(route.arg)) {
                    openDiffPage(diffPageTarget(route.arg), { route: false });
                } else if (route.kind === 'plan' && route.arg && typeof showPlanPage === 'function') {
                    delete document.documentElement.dataset.view;
                    showPlanPage(route.arg);
                } else {
                    delete document.documentElement.dataset.view;
                    showTab('overview');
                }
            } finally {
                routeHydrating = false;
                suppressHashWrite = false;
                restoreActiveScrollPosition();
                if (planReturn && planReturn.routeIndex === routeHistoryIndex) scReturnToPlanGroup(planReturn);
            }
        }

        window.addEventListener('popstate', applyHashRoute);
        if ('scrollRestoration' in history) history.scrollRestoration = 'manual';
        if (window.location.hash && window.location.hash !== '#' && window.location.hash !== '#/') {
            applyHashRoute();
            // The view is open: drop the placeholder set before first paint.
            delete document.documentElement.dataset.opening;
        } else {
            restoreActiveScrollPosition();
        }

        function escHtml(s) {
            return String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
        }

        function repoFileNote(text) {
            const note = document.createElement('div');
            note.className = 'repo-warn';
            note.textContent = text;
            return note;
        }

        function renderRepoFile(node, options) {
            options = options || {};
            var path = node.path;
            // Showing a file ends any edit of the one shown before; the
            // unsaved-changes guard has already asked when it mattered.
            if (typeof fileEditActive === 'function' && fileEditActive()) unmountFileEditor();
            saveActiveScrollPosition();
            highlightSidebarItem(path);
            if (options.route !== false) routeToHash('/file/' + encodeURIComponent(path), true);
            document.getElementById('filePreviewTitle').textContent = node.path;
            const displayTitleEl = document.getElementById('filePreviewDisplayTitle');
            if (displayTitleEl) displayTitleEl.textContent = fileDisplayTitle(node);
            const sizeKb = (node.size / 1024).toFixed(1);
            const metaText = 'Last modified ' + node.modified_at + ' \u00b7 ' + sizeKb + ' KB';
            document.getElementById('filePreviewMeta').textContent = metaText;
            const headingEl = document.querySelector('#file-preview-panel .file-preview-heading');
            if (headingEl) headingEl.title = metaText;
            const editorBtn = document.getElementById('filePreviewEditorBtn');
            editorBtn.href = buildEditorUrl(node.abs_path);
            editorBtn.title = 'Open in ' + editorLabel;
            const body = document.getElementById('filePreviewBody');
            const imageUrl = /\.(png|jpe?g|gif|webp|avif|svg)$/i.test(node.name) && typeof repoAssetUrl === 'function'
                ? repoAssetUrl('/' + node.path) : null;
            if (imageUrl) {
                const figure = document.createElement('figure');
                figure.className = 'repo-image';
                const img = document.createElement('img');
                img.src = imageUrl;
                img.alt = node.name;
                img.onerror = function() {
                    figure.replaceChildren(repoFileNote('This image could not be shown here.'));
                };
                figure.appendChild(img);
                body.replaceChildren(figure);
            } else if (node.too_large) {
                const limitKb = (repoPreviewMax / 1024).toFixed(0);
                body.innerHTML = '<div class="repo-warn">This file is ' + sizeKb + ' KB, above the ' + limitKb + ' KB preview limit.</div>';
            } else if (!node.is_text || node.body === null) {
                body.replaceChildren(repoFileNote('Proseview can only show text and images, so it cannot open '
                    + node.name + '. Open it in another app.'));
            } else {
                const lname = node.name.toLowerCase();
                if (lname.endsWith('.md') || lname.endsWith('.markdown')) {
                    if (node.body.length > 65536) {
                        body.innerHTML = '<div class="repo-warn">This file is ' + sizeKb + ' KB \u2014 too large for inline rendering. <a class="editor-btn" href="' + editorBtn.href + '" target="_blank">\u2197 Open in ' + escHtml(editorLabel) + '</a></div>';
                    } else {
                        body.replaceChildren();
                        // Frontmatter shows as the YAML it is, not as Markdown
                        // (where its closing --- made it one giant heading).
                        var parts = typeof splitNoteHeader === 'function' ? splitNoteHeader(node.body) : {header: '', body: node.body};
                        if (parts.header) body.appendChild(renderFrontmatterBlock(frontmatterInner(parts.header)));
                        var prose = document.createElement('div');
                        prose.className = 'repo-markdown-preview';
                        body.appendChild(prose);
                        // Notes such as beat maps draw their ```mermaid fences, as chats do.
                        renderSafeMarkdown(prose, parts.body, {basePath: node.path, mermaid: true, obsidian: true});
                        if (typeof renderObsidianBacklinks === 'function') renderObsidianBacklinks(body, node.path);
                    }
                } else if ((lname.endsWith('.yaml') || lname.endsWith('.yml')) && typeof fillFrontmatterHighlight === 'function') {
                    var yamlWrap = document.createElement('div');
                    yamlWrap.className = 'fm yaml-file-view';
                    var yamlPre = document.createElement('pre');
                    yamlPre.className = 'fm-block';
                    yamlPre.setAttribute('aria-label', 'YAML of ' + node.path);
                    fillFrontmatterHighlight(yamlPre, node.body, { highlightYamlColors: true });
                    yamlWrap.appendChild(yamlPre);
                    body.replaceChildren(yamlWrap);
                } else {
                    body.innerHTML = '';
                    const pre = document.createElement('pre');
                    pre.className = 'repo-plain-text';
                    pre.innerText = node.body;
                    body.appendChild(pre);
                }
            }
            body.scrollTop = 0;
            document.documentElement.dataset.view = 'file';
            restoreActiveScrollPosition();
            if (typeof discussFollowActiveDocument === 'function') discussFollowActiveDocument();
            if (typeof fileEditAfterRender === 'function') fileEditAfterRender(node);
            if (options.focus) document.getElementById('filePreviewTitle').focus({ preventScroll: true });
            return node;
        }

        const _repoFileLoads = {};

        // A file's text, for code that needs it without opening the file.
        // Resolves to the full node, or null when it cannot be read.
        function loadRepoFileText(path) {
            const node = repoFileByPath[path];
            if (!node || !node.body_omitted) return Promise.resolve(node || null);
            if (!_repoFileLoads[path]) {
                _repoFileLoads[path] = fetch('/repo-file?path=' + encodeURIComponent(path), { cache: 'no-store' })
                    .then(function(response) { return response.json(); })
                    .then(function(data) {
                        if (!data || !data.ok || !data.node) return null;
                        // An open or save in the meantime has the newer text.
                        const now = repoFileByPath[path];
                        if (now && now.body_omitted) repoFileByPath[path] = data.node;
                        return repoFileByPath[path] || null;
                    })
                    .catch(function() { return null; })
                    .then(function(loaded) { delete _repoFileLoads[path]; return loaded; });
            }
            return _repoFileLoads[path];
        }

        function fileDisplayTitle(node) {
            if (!node) return '';
            if (node.title && String(node.title).trim()) return String(node.title).trim();
            const content = typeof node.body === 'string' ? node.body : (typeof node.content === 'string' ? node.content : '');
            const isMd = /\.(md|markdown)$/i.test(node.name || node.path || '');
            if (isMd && content) {
                const fm = /^---\r?\n([\s\S]*?)\r?\n---/.exec(content);
                if (fm) {
                    const fmTitle = /^title:[ \t]*(.+)$/m.exec(fm[1]);
                    if (fmTitle) return fmTitle[1].trim().replace(/^["']|["']$/g, '');
                }
                const body = content.replace(/^---\r?\n[\s\S]*?\r?\n---\r?\n?/, '');
                const h1 = /^#\s+(.+?)\s*#*$/m.exec(body);
                if (h1) return h1[1].trim().replace(/[*_`]+/g, '');
            }
            const base = String(node.path || node.name || '').split('/').pop();
            return base.replace(/\.[^.]+$/, '').replace(/[-_]+/g, ' ').trim() || base;
        }

        // A plan's file opens as its plan page, which has a Plan | Markdown
        // switch; a link to the file opens the Markdown there. A broken plan
        // file (options.markdown) stays in the file view, to be fixed.
        function planFileMatch(path) { return /^plans\/(PL-\d+)\.md$/i.exec(path || ''); }

        function previewRepoFile(path, options) {
            options = options || {};
            var planFile = planFileMatch(path);
            if (planFile && !options.markdown && !window.PROSEVIEW_STATIC && typeof showPlanPage === 'function') {
                if (typeof guardDirtySceneNavigation === 'function' && guardDirtySceneNavigation()) {
                    showUnsavedDialog({onContinue: function() { previewRepoFile(path, options); }});
                    return Promise.resolve(null);
                }
                if (typeof highlightSidebarItem === 'function') highlightSidebarItem(path);
                delete document.documentElement.dataset.view;
                var asSource = options.route === false || options.line;
                var planRoute = planFile[1].toUpperCase() + (asSource ? '/markdown' : '');
                showPlanPage(planRoute);
                // While a #/file/ link is being routed, hash writes are held:
                // put the plan's own address in its place.
                if (options.route === false) history.replaceState(history.state, '', '#/plan/' + planRoute);
                return Promise.resolve(null);
            }
            if (typeof guardDirtySceneNavigation === 'function' && guardDirtySceneNavigation()) {
                showUnsavedDialog({onContinue: function() { previewRepoFile(path, options); }});
                return Promise.resolve(null);
            }
            const requestVersion = ++_repoPreviewRequestVersion;
            // The page lists every file without its text (body_omitted), which
            // is fetched the first time the file is opened.
            const cached = repoFileByPath[path];
            if (cached && !cached.body_omitted) return Promise.resolve(renderRepoFile(cached, options));

            saveActiveScrollPosition();
            highlightSidebarItem(path);
            if (options.route !== false) routeToHash('/file/' + encodeURIComponent(path), true);
            document.getElementById('filePreviewTitle').textContent = path;
            const loadingDisplayEl = document.getElementById('filePreviewDisplayTitle');
            if (loadingDisplayEl) loadingDisplayEl.textContent = fileDisplayTitle({path: path});
            const absPathForEditor = (typeof repoRoot !== 'undefined' ? repoRoot + '/' : '') + path;
            const editorBtn = document.getElementById('filePreviewEditorBtn');
            editorBtn.href = typeof buildEditorUrl === 'function' ? buildEditorUrl(absPathForEditor) : '#';
            editorBtn.title = 'Open in ' + (typeof editorLabel !== 'undefined' ? editorLabel : 'Editor');
            document.getElementById('filePreviewMeta').textContent = 'Loading preview…';
            document.getElementById('filePreviewBody').innerHTML = '<div class="repo-warn">Loading preview…</div>';
            document.documentElement.dataset.view = 'file';
            if (options.focus) document.getElementById('filePreviewTitle').focus({ preventScroll: true });

            // Moving on to a scene or another view while the file loads must
            // not be undone when it arrives.
            function stillWanted() {
                return requestVersion === _repoPreviewRequestVersion
                    && document.documentElement.dataset.view === 'file'
                    && document.getElementById('filePreviewTitle').textContent === path;
            }

            return fetch('/repo-file?path=' + encodeURIComponent(path), { cache: 'no-store' })
                .then(function(response) {
                    return response.json().then(function(data) {
                        if (!response.ok || !data || !data.ok || !data.node) {
                            throw new Error((data && data.error) || 'Could not load file preview');
                        }
                        return data.node;
                    });
                })
                .then(function(node) {
                    if (!node || node.path !== path) throw new Error('File preview returned the wrong document');
                    repoFileByPath[path] = node;
                    if (!stillWanted()) return null;
                    return renderRepoFile(node, { route: false, focus: options.focus });
                })
                .catch(function(error) {
                    if (!stillWanted()) return null;
                    document.getElementById('filePreviewMeta').textContent = 'Preview unavailable';
                    document.getElementById('filePreviewBody').innerHTML = '';
                    var warning = document.createElement('div');
                    warning.className = 'repo-warn';
                    warning.textContent = error.message || 'Could not load file preview';
                    document.getElementById('filePreviewBody').appendChild(warning);
                    return null;
                });
        }

        function closeFilePreview(options) {
            options = options || {};
            saveActiveScrollPosition();
            delete document.documentElement.dataset.view;
            if (options.home) {
                showTab('overview');
                window.scrollTo({ top: 0, behavior: 'auto' });
                return;
            }
            routeToHash('/tab/' + currentTab, true);
            restoreActiveScrollPosition();
        }

        // The activity bar's views open through the hash, so a scene or file
        // that is open is left as a #/tab/ link leaves it.
        function openWorkView(name) {
            if (location.hash === '#/tab/' + name) showTab(name);
            else location.hash = '#/tab/' + name;
        }

        function goDashboardHome() {
            showTab('overview');
            window.scrollTo({ top: 0, behavior: 'auto' });
        }

        function goHomeFromFile() {
            closeFilePreview({ home: true });
        }

        // Re-fetch the currently previewed file from disk and re-render only
        // the file preview body, leaving other UI state untouched.
        function refreshFilePreview(options) {
            options = options || {};
            var titleEl = document.getElementById('filePreviewTitle');
            var path = titleEl ? titleEl.textContent.trim() : '';
            if (!path) return;
            if (options.changedPaths && !pathListContains(options.changedPaths, path)) return;
            // A change on disk never closes the editor or prompts about it.
            if (options.silent && typeof fileEditActive === 'function' && fileEditActive()) {
                refreshFileEditor(path);
                return;
            }
            var btn = document.getElementById('filePreviewRefreshBtn');
            var prevHTML = btn ? btn.innerHTML : '';
            if (btn && !options.silent) { btn.disabled = true; btn.innerHTML = '\u2026'; }
            fetch('/repo-file?path=' + encodeURIComponent(path), { cache: 'no-store' })
                .then(function(r) { return r.json(); })
                .then(function(data) {
                    if (!data || !data.ok || !data.node) {
                        throw new Error((data && data.error) || 'unknown error');
                    }
                    repoFileByPath[path] = data.node;
                    if (activeRouteKey() !== '/file/' + path) return;
                    previewRepoFile(path, { route: false });
                })
                .catch(function(err) {
                    if (!options.silent) {
                        var msg = 'Could not refresh file: ' + (err.message || err);
                        if (typeof sidebarShowToast === 'function') {
                            sidebarShowToast(msg, true);
                        } else {
                            sidebarShowToast(msg, true);
                        }
                    }
                })
                .finally(function() {
                    if (btn && !options.silent) { btn.disabled = false; btn.innerHTML = prevHTML || '\u21BB'; }
                });
        }

        // Re-entry card: Catch me up opens the chat dock on the hero scene
        // with the writer's chosen agent, model, and reasoning effort.
        var REENTRY_PREFS_KEY = 'proseview-reentry-prefs';
        var _reentryAgents = [];
        var _reentryPickerOpen = false;
        var _reentryModelNote = '';
        var _reentryPrefs = (function() {
            try {
                var parsed = JSON.parse(localStorage.getItem(REENTRY_PREFS_KEY) || '{}');
                return {
                    agent: typeof parsed.agent === 'string' ? parsed.agent : '',
                    models: (parsed.models && typeof parsed.models === 'object') ? parsed.models : {}
                };
            } catch (e) {
                return { agent: '', models: {} };
            }
        })();

        function _reentryEl(tag, cls, text) {
            var el = document.createElement(tag);
            if (cls) el.className = cls;
            if (text) el.textContent = text;
            return el;
        }

        function _saveReentryPrefs() {
            try { localStorage.setItem(REENTRY_PREFS_KEY, JSON.stringify(_reentryPrefs)); } catch (e) {}
        }

        function _reentryActiveAgent() {
            var avail = _reentryAgents.filter(function(a) { return a.available; }).map(function(a) { return a.id; });
            if (_reentryPrefs.agent && avail.indexOf(_reentryPrefs.agent) >= 0) return _reentryPrefs.agent;
            if (avail.length) return avail[0];
            return _reentryPrefs.agent || 'codex';
        }

        function _reentryModelSelection(agentId) {
            var agent = agentId || _reentryActiveAgent();
            var entry = _reentryPrefs.models[agent] || {};
            return { model: entry.model || '', effort: entry.effort || '' };
        }

        function _reentryAgentLabel(agentId) {
            var hit = _reentryAgents.find(function(a) { return a.id === agentId; });
            if (hit && hit.label) return hit.label;
            return typeof discussAgentLabel === 'function' ? discussAgentLabel(agentId) : (agentId || 'Codex');
        }

        function _reentryCatalog(agentId) {
            var agent = agentId || _reentryActiveAgent();
            return (typeof _discussModelCatalogs === 'object' && _discussModelCatalogs) ? (_discussModelCatalogs[agent] || null) : null;
        }

        function _loadReentryModelCatalog(agentId) {
            var agent = agentId || _reentryActiveAgent();
            if (_reentryCatalog(agent)) {
                renderReentryModelChip();
                if (_reentryPickerOpen) renderReentryModelPicker();
                return Promise.resolve(_reentryCatalog(agent));
            }
            return fetch('/api/discuss/models', {
                method: 'POST',
                headers: pvHeaders(),
                body: JSON.stringify({ agent: agent })
            }).then(function(r) { return r.ok ? r.json() : null; }).then(function(data) {
                var cat = (data && data.ok && data.catalog) ? data.catalog : null;
                if (typeof _discussModelCatalogs === 'object' && _discussModelCatalogs) {
                    _discussModelCatalogs[agent] = cat;
                }
                if (agent === _reentryActiveAgent()) {
                    renderReentryModelChip();
                    if (_reentryPickerOpen) renderReentryModelPicker();
                }
                return cat;
            }).catch(function() { return null; });
        }

        function renderReentryAgentSwitch() {
            var sw = document.getElementById('reentryAgentSwitch');
            if (!sw) return;
            var current = _reentryActiveAgent();
            sw.querySelectorAll('[data-reentry-agent]').forEach(function(btn) {
                var id = btn.dataset.reentryAgent;
                var info = _reentryAgents.find(function(a) { return a.id === id; });
                var available = info ? !!info.available : false;
                var active = id === current;
                btn.disabled = !available;
                btn.classList.toggle('is-active', active);
                btn.setAttribute('aria-pressed', active ? 'true' : 'false');
                btn.title = available ? _reentryAgentLabel(id) : _reentryAgentLabel(id) + ' is not configured';
            });
        }

        function renderReentryModelChip() {
            var agent = _reentryActiveAgent();
            var agentEl = document.getElementById('reentryAgentName');
            var modelEl = document.getElementById('reentryModelLabel');
            var effSep = document.getElementById('reentryModelEffortSep');
            var effEl = document.getElementById('reentryModelEffort');
            var chip = document.getElementById('reentryModelChip');
            if (!chip || !agentEl || !modelEl) return;
            agentEl.textContent = _reentryAgentLabel(agent);
            var catalog = _reentryCatalog(agent);
            var sel = _reentryModelSelection(agent);
            var fallback = (catalog && catalog.default) || {};
            var row = (catalog && typeof discussModelRow === 'function') ? discussModelRow(catalog, sel.model) : null;
            var modelLabel = sel.model
                ? ((row && row.label) || sel.model)
                : (fallback.label || fallback.model || 'Default');
            var effort = sel.effort || (sel.model ? ((row && row.default_effort) || '') : (fallback.effort || ''));
            modelEl.textContent = modelLabel;
            chip.dataset.inherited = (!sel.model && !sel.effort) ? 'true' : 'false';
            if (effEl && effSep) {
                effEl.textContent = effort;
                effEl.hidden = !effort;
                effSep.hidden = !effort;
            }
            chip.setAttribute('aria-label',
                'Catch me up settings: ' + _reentryAgentLabel(agent) + ', ' + modelLabel +
                (effort ? ', ' + effort + ' effort' : '') + '. Change');
            renderReentryAgentSwitch();
        }

        function renderReentryModelPicker() {
            var agent = _reentryActiveAgent();
            var catalog = _reentryCatalog(agent);
            var list = document.getElementById('reentryModelList');
            var efforts = document.getElementById('reentryModelEfforts');
            var desc = document.getElementById('reentryModelEffortDesc');
            var foot = document.getElementById('reentryModelFoot');
            renderReentryAgentSwitch();
            if (!list || !efforts) return;
            if (!catalog || typeof renderChatModelOptions !== 'function') {
                list.replaceChildren(_reentryEl('p', 'discuss-model-foot', 'Loading models for ' + _reentryAgentLabel(agent) + '\u2026'));
                efforts.replaceChildren();
                if (desc) desc.textContent = '';
                if (foot) foot.textContent = '';
                return;
            }
            renderChatModelOptions({
                catalog: catalog,
                selection: _reentryModelSelection(agent),
                agentLabel: _reentryAgentLabel(agent),
                list: list,
                efforts: efforts,
                description: desc,
                foot: foot,
                chooseModel: chooseReentryModel,
                chooseEffort: chooseReentryEffort,
                note: _reentryModelNote,
                footNote: _reentryModelSelection(agent).model
                    ? 'Saved for Catch me up.'
                    : 'Uses ' + _reentryAgentLabel(agent) + '\u2019s own configuration.'
            });
        }

        window.chooseReentryAgent = function(agentId) {
            var info = _reentryAgents.find(function(a) { return a.id === agentId && a.available; });
            if (!info) return;
            _reentryPrefs.agent = agentId;
            _reentryModelNote = '';
            _saveReentryPrefs();
            renderReentryModelChip();
            renderReentryModelPicker();
            _loadReentryModelCatalog(agentId);
        };

        window.chooseReentryModel = function(modelId) {
            var agent = _reentryActiveAgent();
            var catalog = _reentryCatalog(agent);
            if (!catalog) return;
            if (!modelId) {
                _reentryPrefs.models[agent] = { model: '', effort: '' };
                _reentryModelNote = '';
                _saveReentryPrefs();
                renderReentryModelChip();
                renderReentryModelPicker();
                return;
            }
            var cur = _reentryModelSelection(agent);
            var ladder = typeof discussModelEfforts === 'function' ? discussModelEfforts(catalog, modelId) : [];
            var effort = cur.effort || (catalog.default && catalog.default.effort) || '';
            var supported = ladder.some(function(entry) { return entry.id === effort; });
            var note = '';
            if (!effort) {
                effort = '';
            } else if (!supported) {
                var wanted = effort;
                effort = ladder.length ? ladder[ladder.length - 1].id : '';
                var row = typeof discussModelRow === 'function' ? discussModelRow(catalog, modelId) : null;
                note = wanted + ' is not available on ' + ((row && row.label) || modelId) + (effort ? ' \u2014 using ' + effort + '.' : '.');
            }
            _reentryPrefs.models[agent] = { model: modelId, effort: effort };
            _reentryModelNote = note;
            _saveReentryPrefs();
            renderReentryModelChip();
            renderReentryModelPicker();
        };

        window.chooseReentryEffort = function(effortId) {
            var agent = _reentryActiveAgent();
            var cur = _reentryModelSelection(agent);
            if (!cur.model) return;
            _reentryPrefs.models[agent] = { model: cur.model, effort: effortId };
            _reentryModelNote = '';
            _saveReentryPrefs();
            renderReentryModelChip();
            renderReentryModelPicker();
        };

        window.closeReentryModelPicker = function(options) {
            if (!_reentryPickerOpen) return;
            _reentryPickerOpen = false;
            _reentryModelNote = '';
            var picker = document.getElementById('reentryModelPicker');
            if (picker) picker.hidden = true;
            var chip = document.getElementById('reentryModelChip');
            if (chip) {
                chip.setAttribute('aria-expanded', 'false');
                if (options && options.focus && !chip.hidden && !chip.disabled) chip.focus();
            }
        };

        window.toggleReentryModelPicker = function() {
            if (_reentryPickerOpen) {
                closeReentryModelPicker();
                return;
            }
            var picker = document.getElementById('reentryModelPicker');
            var chip = document.getElementById('reentryModelChip');
            if (!picker || !chip) return;
            _reentryModelNote = '';
            _reentryPickerOpen = true;
            picker.hidden = false;
            chip.setAttribute('aria-expanded', 'true');
            renderReentryModelPicker();
            _loadReentryModelCatalog(_reentryActiveAgent());
        };

        document.addEventListener('mousedown', function(event) {
            if (!_reentryPickerOpen) return;
            if (event.target.closest && event.target.closest('#reentryCatchupWrap')) return;
            closeReentryModelPicker();
        });

        document.addEventListener('keydown', function(event) {
            if (!_reentryPickerOpen || event.key !== 'Escape') return;
            event.preventDefault();
            event.stopPropagation();
            closeReentryModelPicker({ focus: true });
        });

        (function initReentryCard() {
            var card = document.getElementById('reentryCard');
            if (!card || window.PROSEVIEW_STATIC) return;
            var hero = card.dataset.heroScene || '';
            if (!hero) return;

            var wrap = document.getElementById('reentryCatchupWrap');
            var actions = card.querySelector('.reentry-actions');
            var catchupSkel = null;
            if (actions && wrap && wrap.hidden) {
                catchupSkel = _reentryEl('span', 'reentry-btn-skeleton');
                catchupSkel.id = 'reentryCatchupSkeleton';
                catchupSkel.setAttribute('aria-hidden', 'true');
                actions.appendChild(catchupSkel);
            }

            fetch('/api/reentry?path=' + encodeURIComponent(hero), { cache: 'no-store' })
                .then(function(r) { return r.ok ? r.json() : null; })
                .then(function(data) {
                    if (!data || !data.ok) return;
                    _reentryAgents = Array.isArray(data.agents) ? data.agents : [];
                    if (!_reentryAgents.length && data.default_agent) {
                        _reentryAgents = [{ id: data.default_agent, label: _reentryAgentLabel(data.default_agent), available: !!data.agent_available }];
                    }
                    if (!data.agent_available || !wrap) return;
                    if (!_reentryPrefs.agent && data.default_agent) _reentryPrefs.agent = data.default_agent;
                    wrap.hidden = false;
                    renderReentryModelChip();
                    _loadReentryModelCatalog(_reentryActiveAgent());
                })
                .catch(function() {})
                .then(function() {
                    if (catchupSkel && catchupSkel.parentNode) catchupSkel.parentNode.removeChild(catchupSkel);
                });
        })();

        window.requestReentryBrief = function(scenePath) {
            var btn = document.getElementById('reentryCatchupBtn');
            if (!scenePath || window.PROSEVIEW_STATIC) return;
            closeReentryModelPicker();
            var agent = _reentryActiveAgent();
            var sel = _reentryModelSelection(agent);
            var prompt =
                'Catch me up on this scene so I can start writing right away.\n\n' +
                'Give me:\n' +
                '1. Where the story stands right now and why this moment matters (linking back to the preceding scene or frontmatter beats).\n' +
                '2. One concrete first move to resume drafting (including any open NOTE or TODO breadcrumbs).\n' +
                '3. 2\u20133 distinct options for what could happen next (story turns, not prose).\n' +
                '4. One strong sentence I already wrote here (quoted verbatim) or a quick craft nudge to get me moving.';
            if (typeof window.openReentryBriefInChat === 'function') {
                window.openReentryBriefInChat(btn, {
                    scenePath: scenePath,
                    agent: agent,
                    model: sel.model,
                    effort: sel.effort,
                    prompt: prompt
                });
            }
        };

        window.pickReentrySpark = function(btn) {
            if (!btn) return;
            var card = document.getElementById('reentryCard');
            var hero = (card && card.dataset.heroScene) || '';
            var wasPicked = btn.classList.contains('is-picked');
            document.querySelectorAll('.reentry-spark-btn').forEach(function(el) {
                el.classList.remove('is-picked');
                el.setAttribute('aria-pressed', 'false');
            });
            if (wasPicked) {
                window._pickedReentrySpark = null;
                return;
            }
            btn.classList.add('is-picked');
            btn.setAttribute('aria-pressed', 'true');
            window._pickedReentrySpark = {
                scenePath: hero,
                label: btn.dataset.sparkLabel || '',
                text: btn.dataset.sparkText || ''
            };
        };

        window.dismissReentryPush = function(btn) {
            var line = btn && btn.closest ? btn.closest('.reentry-push-line') : null;
            if (line) line.remove();
        };
