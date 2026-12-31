// ── Mermaid diagram rendering for chats ──────────────────────────────
// Lazy-loads the vendored mermaid.min.js only when a chat message contains
// a ```mermaid code fence. Uses securityLevel: 'strict' and caches rendered
// SVGs so streaming re-renders never flicker.

var _mermaidLoadPromise = null;
var _mermaidInitTheme = '';
var _mermaidRenderSeq = 0;
var _mermaidSvgCache = new Map();
var _mermaidMaxCache = 60;
var _mermaidCacheVersion = 'v3';

function _mermaidIsDarkTheme() {
    var root = document.body || document.documentElement;
    if (!root || typeof getComputedStyle !== 'function') return true;
    var bg = getComputedStyle(root).backgroundColor || '';
    var m = bg.match(/rgba?\((\d+),\s*(\d+),\s*(\d+)/i);
    if (!m) return true;
    var r = parseInt(m[1], 10);
    var g = parseInt(m[2], 10);
    var b = parseInt(m[3], 10);
    var luminance = (0.2126 * r + 0.7152 * g + 0.0722 * b) / 255;
    return luminance < 0.5;
}

function _mermaidThemeName() {
    // Mermaid gets only these two themes (no theme colors), so every dark
    // Proseview theme renders the same and can share cached SVGs.
    return _mermaidIsDarkTheme() ? 'dark' : 'default';
}

function _mermaidLoadLib() {
    if (window.mermaid && typeof window.mermaid.render === 'function') {
        return Promise.resolve(window.mermaid);
    }
    if (_mermaidLoadPromise) return _mermaidLoadPromise;
    _mermaidLoadPromise = new Promise(function(resolve, reject) {
        var script = document.createElement('script');
        script.src = new URL('vendor/mermaid.min.js', document.baseURI).href;
        script.async = true;
        script.onload = function() {
            if (window.mermaid && typeof window.mermaid.render === 'function') {
                resolve(window.mermaid);
            } else {
                _mermaidLoadPromise = null;
                reject(new Error('Mermaid failed to initialize.'));
            }
        };
        script.onerror = function() {
            _mermaidLoadPromise = null;
            reject(new Error('Could not load Mermaid bundle.'));
        };
        document.head.appendChild(script);
    });
    return _mermaidLoadPromise;
}

function _mermaidEnsureInit(lib, themeName) {
    if (_mermaidInitTheme === themeName) return;
    _mermaidInitTheme = themeName;
    lib.initialize({
        startOnLoad: false,
        securityLevel: 'strict',
        suppressErrorRendering: true,
        theme: themeName,
        fontFamily: 'inherit',
    });
}

// Compact draws the same diagram with smaller text, tighter boxes and
// wider labels, so a long flowchart takes about half the height. It is
// on by default; the last choice made on any diagram is remembered.
var _mermaidCompactKey = 'proseview-mermaid-compact';
var _mermaidCompactInit = '%%{init: {"themeVariables": {"fontSize": "14px"}, '
    + '"flowchart": {"padding": 10, "nodeSpacing": 28, "rankSpacing": 28, "wrappingWidth": 340}}}%%';

function _mermaidCompactPref() {
    try { return localStorage.getItem(_mermaidCompactKey) !== '0'; } catch (e) { return true; }
}

function _mermaidSetCompactPref(on) {
    try { localStorage.setItem(_mermaidCompactKey, on ? '1' : '0'); } catch (e) {}
}

// The directive goes after a YAML front matter block, which must stay first.
function _mermaidCompactSource(source) {
    var m = /^---\r?\n[\s\S]*?\r?\n---[ \t]*(\r?\n|$)/.exec(source);
    if (m) return source.slice(0, m[0].length) + _mermaidCompactInit + '\n' + source.slice(m[0].length);
    return _mermaidCompactInit + '\n' + source;
}

// Mermaid measures each label while drawing and only wraps it when the
// measured width equals its wrap width exactly. CSS zoom on the page
// (body zoom, browser text zoom) breaks that test, so labels come out on one
// line and cut off. Drawing happens in a hidden box that cancels the zoom,
// so the measurements are at true size.
function _mermaidRenderHost() {
    var host = document.getElementById('pvMermaidRenderHost');
    if (!host) {
        host = document.createElement('div');
        host.id = 'pvMermaidRenderHost';
        host.setAttribute('aria-hidden', 'true');
        host.style.cssText = 'position:fixed;left:-10000px;top:0;width:1000px;visibility:hidden;pointer-events:none;';
    }
    // Put back if something removed it from the page.
    if (host.parentNode !== document.body) document.body.appendChild(host);
    host.style.zoom = '1';
    var width = host.getBoundingClientRect().width;
    if (width > 0 && Math.abs(width - 1000) > 0.5) host.style.zoom = String(1000 / width);
    return host;
}

function _mermaidCacheSet(key, svg) {
    if (_mermaidSvgCache.size >= _mermaidMaxCache) {
        var oldest = _mermaidSvgCache.keys().next().value;
        if (oldest !== undefined) _mermaidSvgCache.delete(oldest);
    }
    _mermaidSvgCache.set(key, svg);
}

function _mermaidReadNaturalSize(svgEl) {
    var vb = svgEl && svgEl.viewBox && svgEl.viewBox.baseVal;
    if (vb && vb.width > 0 && vb.height > 0) {
        return { width: vb.width, height: vb.height };
    }
    var wAttr = parseFloat(svgEl.getAttribute('width') || '0');
    var hAttr = parseFloat(svgEl.getAttribute('height') || '0');
    if (wAttr > 0 && hAttr > 0) {
        return { width: wAttr, height: hAttr };
    }
    var rect = svgEl.getBoundingClientRect();
    return {
        width: rect.width > 0 ? rect.width : 600,
        height: rect.height > 0 ? rect.height : 300,
    };
}

function renderDiscussMermaidCard(rawText, parent) {
    var source = String(rawText || '').replace(/\r\n/g, '\n').trim();
    var card = document.createElement('div');
    card.className = 'md-mermaid-card';
    card.dataset.mermaidSource = source;

    var bar = document.createElement('div');
    bar.className = 'md-mermaid-bar';

    var label = document.createElement('span');
    label.className = 'md-mermaid-label';
    label.textContent = 'Mermaid';
    bar.appendChild(label);

    var actions = document.createElement('div');
    actions.className = 'md-mermaid-actions';

    var zoomOutBtn = document.createElement('button');
    zoomOutBtn.type = 'button';
    zoomOutBtn.className = 'md-mermaid-btn md-mermaid-zoom-btn';
    zoomOutBtn.textContent = '−';
    zoomOutBtn.title = 'Zoom out';
    zoomOutBtn.setAttribute('aria-label', 'Zoom out');
    zoomOutBtn.hidden = true;
    actions.appendChild(zoomOutBtn);

    var zoomResetBtn = document.createElement('button');
    zoomResetBtn.type = 'button';
    zoomResetBtn.className = 'md-mermaid-btn md-mermaid-zoom-readout';
    zoomResetBtn.textContent = '100%';
    zoomResetBtn.title = 'Reset zoom';
    zoomResetBtn.setAttribute('aria-label', 'Reset zoom');
    zoomResetBtn.hidden = true;
    actions.appendChild(zoomResetBtn);

    var zoomInBtn = document.createElement('button');
    zoomInBtn.type = 'button';
    zoomInBtn.className = 'md-mermaid-btn md-mermaid-zoom-btn';
    zoomInBtn.textContent = '+';
    zoomInBtn.title = 'Zoom in';
    zoomInBtn.setAttribute('aria-label', 'Zoom in');
    zoomInBtn.hidden = true;
    actions.appendChild(zoomInBtn);

    var compact = _mermaidCompactPref();
    var compactBtn = document.createElement('button');
    compactBtn.type = 'button';
    compactBtn.className = 'md-mermaid-btn md-mermaid-toggle md-mermaid-compact';
    compactBtn.textContent = 'Compact';
    compactBtn.title = 'Smaller text and tighter boxes';
    compactBtn.setAttribute('aria-pressed', compact ? 'true' : 'false');
    compactBtn.hidden = true;
    actions.appendChild(compactBtn);

    var toggleBtn = document.createElement('button');
    toggleBtn.type = 'button';
    toggleBtn.className = 'md-mermaid-btn md-mermaid-toggle';
    toggleBtn.textContent = 'Source';
    toggleBtn.hidden = true;
    toggleBtn.setAttribute('aria-pressed', 'false');
    actions.appendChild(toggleBtn);

    if (typeof addCopyButton === 'function') {
        var copyWrap = document.createElement('span');
        copyWrap.className = 'md-mermaid-copy-slot';
        addCopyButton(copyWrap, function() { return source; }, 'Copy Mermaid source');
        actions.appendChild(copyWrap);
    }

    bar.appendChild(actions);
    card.appendChild(bar);

    var viewport = document.createElement('div');
    viewport.className = 'md-mermaid-diagram';
    viewport.hidden = true;
    card.appendChild(viewport);

    var resizeHandle = document.createElement('div');
    resizeHandle.className = 'md-mermaid-resize';
    resizeHandle.setAttribute('role', 'separator');
    resizeHandle.setAttribute('aria-orientation', 'horizontal');
    resizeHandle.setAttribute('aria-label', 'Resize diagram height');
    resizeHandle.title = 'Drag to resize height · Double-click to reset';
    resizeHandle.tabIndex = 0;
    resizeHandle.hidden = true;
    card.appendChild(resizeHandle);

    var sourcePre = document.createElement('pre');
    sourcePre.className = 'md-mermaid-source';
    var code = document.createElement('code');
    code.textContent = source;
    sourcePre.appendChild(code);
    card.appendChild(sourcePre);

    // True vector zoom state (scales the SVG's real CSS width/height, never a GPU bitmap transform).
    var svgEl = null;
    var natSize = null;
    var baseWidth = 0;
    var zoom = 1;
    var minZoom = 0.5;
    var maxZoom = 5.0;
    var dragging = false;
    var dragMoved = false;  // a pan, not a click on a beat
    var startX = 0;
    var startY = 0;
    var origScrollLeft = 0;
    var origScrollTop = 0;

    function measureBaseWidth() {
        if (!natSize) return 0;
        var availW = Math.max(0, viewport.clientWidth - 16);
        if (availW > 0) {
            return Math.min(natSize.width, availW);
        }
        return natSize.width;
    }

    function applyVectorZoom(prevZoom) {
        if (!svgEl || !natSize) return;
        if (!baseWidth) baseWidth = measureBaseWidth();
        var aspect = natSize.height / natSize.width;
        var centerFracX = 0.5;
        var centerFracY = 0.5;
        if (prevZoom && viewport.scrollWidth > 0 && viewport.scrollHeight > 0) {
            centerFracX = (viewport.scrollLeft + viewport.clientWidth / 2) / viewport.scrollWidth;
            centerFracY = (viewport.scrollTop + viewport.clientHeight / 2) / viewport.scrollHeight;
        }

        if (Math.abs(zoom - 1) < 0.001) {
            // Fit within the card width, but never wider than the diagram's
            // own size: stretching a small diagram blows its text up.
            svgEl.style.width = natSize.width + 'px';
            svgEl.style.height = 'auto';
            svgEl.style.maxWidth = '100%';
            viewport.classList.remove('is-zoomed');
            viewport.scrollLeft = 0;
            viewport.scrollTop = 0;
        } else {
            var targetW = Math.round(baseWidth * zoom);
            var targetH = Math.round(targetW * aspect);
            svgEl.style.maxWidth = 'none';
            svgEl.style.width = targetW + 'px';
            svgEl.style.height = targetH + 'px';
            viewport.classList.add('is-zoomed');
            if (prevZoom) {
                viewport.scrollLeft = Math.max(0, centerFracX * viewport.scrollWidth - viewport.clientWidth / 2);
                viewport.scrollTop = Math.max(0, centerFracY * viewport.scrollHeight - viewport.clientHeight / 2);
            }
        }
        var scale = natSize.width ? Math.round(baseWidth * zoom / natSize.width * 100) : 100;
        var fitted = Math.abs(zoom - 1) < 0.001;
        // The button always says what it does: "Fit" while fitted, and
        // "Fit · 150%" once zoomed, so the way back stays visible.
        zoomResetBtn.textContent = fitted ? (scale < 100 ? 'Fit' : scale + '%') : 'Fit · ' + scale + '%';
        // At Fit, a shrunk diagram's readout jumps to actual size; otherwise back to Fit.
        var toActual = fitted && scale < 100;
        zoomResetBtn.title = toActual ? 'Actual size' : 'Fit to width';
        zoomResetBtn.setAttribute('aria-label', toActual ? 'Show at actual size' : 'Fit to width');
        zoomOutBtn.disabled = zoom <= minZoom + 0.001;
        zoomInBtn.disabled = zoom >= maxZoom - 0.001;
    }

    function setZoom(nextZoom) {
        var prev = zoom;
        zoom = Math.max(minZoom, Math.min(maxZoom, Math.round(nextZoom * 100) / 100));
        if (Math.abs(zoom - 1) < 0.02) zoom = 1;
        if (!baseWidth) baseWidth = measureBaseWidth();
        applyVectorZoom(prev);
    }

    function showSvg(svg) {
        viewport.innerHTML = svg;
        svgEl = viewport.querySelector('svg');
        if (svgEl) {
            natSize = _mermaidReadNaturalSize(svgEl);
            svgEl.removeAttribute('width');
            svgEl.removeAttribute('height');
            svgEl.style.display = 'block';
            svgEl.style.maxWidth = '100%';
            svgEl.style.height = 'auto';
            svgEl.setAttribute('role', 'img');
            svgEl.setAttribute('aria-label', 'Mermaid diagram');
        }
        card.classList.add('is-rendered');
        viewport.hidden = false;
        resizeHandle.hidden = false;
        sourcePre.hidden = true;
        toggleBtn.hidden = false;
        compactBtn.hidden = false;
        zoomOutBtn.hidden = false;
        zoomResetBtn.hidden = false;
        zoomInBtn.hidden = false;
        toggleBtn.textContent = 'Source';
        toggleBtn.setAttribute('aria-pressed', 'false');
        baseWidth = measureBaseWidth();
        applyVectorZoom(0);
        // After the rest of the file has rendered, so its Beat Lines exist.
        setTimeout(linkMermaidBeats, 0);
    }

    // In a Markdown file, a node labelled "11 · …" links to item 11 of the
    // file's own numbered lists (a beat map's Beat Lines), so a click jumps
    // to the passage that item links to.
    function beatLinkFor(key) {
        var root = card.closest('#filePreviewBody');
        if (!root || !key) return null;
        var items = root.querySelectorAll('li');
        for (var i = 0; i < items.length; i++) {
            var li = items[i];
            if (li.closest('.md-mermaid-card')) continue;
            var itemKey = '';
            // A loose list wraps each item in a <p>.
            var box = li.firstElementChild && li.firstElementChild.tagName === 'P' && !(li.firstChild && li.firstChild.nodeType === 3 && li.firstChild.textContent.trim())
                ? li.firstElementChild : li;
            var lead = (box.firstChild && box.firstChild.nodeType === 3 ? box.firstChild.textContent : '');
            var written = /^\s*(\d+[a-z]?)\.\s/i.exec(lead);
            if (written) itemKey = written[1];
            else if (li.parentElement && li.parentElement.tagName === 'OL') {
                var ol = li.parentElement;
                var index = Array.prototype.indexOf.call(ol.children, li);
                itemKey = String((parseInt(ol.getAttribute('start') || '1', 10) || 1) + index);
            }
            if (itemKey.toLowerCase() !== key.toLowerCase()) continue;
            var link = Array.prototype.find.call(box.children, function(el) { return el.tagName === 'A'; });
            if (link) return link;
        }
        return null;
    }

    function linkMermaidBeats() {
        if (!svgEl || !card.closest('#filePreviewBody')) return;
        svgEl.querySelectorAll('g.node').forEach(function(node) {
            var label = (node.textContent || '').trim();
            var m = /^(\d+[a-z]?)\s*·\s*/i.exec(label);
            var link = m ? beatLinkFor(m[1]) : null;
            if (!link) return;
            node.classList.add('md-mermaid-beat-link');
            node.setAttribute('tabindex', '0');
            node.setAttribute('role', 'link');
            node.setAttribute('aria-label', label.replace(/\s+/g, ' ') + ', go to passage');
            var title = document.createElementNS('http://www.w3.org/2000/svg', 'title');
            title.textContent = 'Go to ' + (link.textContent || 'passage');
            node.insertBefore(title, node.firstChild);
            node.addEventListener('click', function(ev) {
                if (dragMoved) return;
                ev.preventDefault();
                ev.stopPropagation();
                link.click();
            });
            node.addEventListener('keydown', function(ev) {
                if (ev.key !== 'Enter' && ev.key !== ' ') return;
                ev.preventDefault();
                link.click();
            });
        });
    }

    zoomInBtn.addEventListener('click', function(ev) {
        if (ev && ev.stopPropagation) ev.stopPropagation();
        setZoom(zoom + 0.25);
    });
    zoomOutBtn.addEventListener('click', function(ev) {
        if (ev && ev.stopPropagation) ev.stopPropagation();
        setZoom(zoom - 0.25);
    });
    zoomResetBtn.addEventListener('click', function(ev) {
        if (ev && ev.stopPropagation) ev.stopPropagation();
        var prev = zoom;
        baseWidth = measureBaseWidth();
        var actual = baseWidth > 0 && natSize ? natSize.width / baseWidth : 1;
        zoom = (Math.abs(prev - 1) < 0.001 && actual > 1.001) ? Math.min(maxZoom, actual) : 1;
        applyVectorZoom(prev);
    });

    // Native scroll-based drag panning (works cleanly with crisp vector SVGs).
    viewport.addEventListener('pointerdown', function(ev) {
        if (ev.button !== 0 || ev.target.closest('a, button')) return;
        if (viewport.scrollWidth <= viewport.clientWidth && viewport.scrollHeight <= viewport.clientHeight) return;
        dragging = true;
        dragMoved = false;
        startX = ev.clientX;
        startY = ev.clientY;
        origScrollLeft = viewport.scrollLeft;
        origScrollTop = viewport.scrollTop;
        viewport.classList.add('is-dragging');
        if (viewport.setPointerCapture) {
            try { viewport.setPointerCapture(ev.pointerId); } catch (e) {}
        }
    });
    viewport.addEventListener('pointermove', function(ev) {
        if (!dragging) return;
        if (Math.abs(ev.clientX - startX) + Math.abs(ev.clientY - startY) > 4) dragMoved = true;
        viewport.scrollLeft = origScrollLeft - (ev.clientX - startX);
        viewport.scrollTop = origScrollTop - (ev.clientY - startY);
    });
    function endDrag(ev) {
        if (!dragging) return;
        dragging = false;
        viewport.classList.remove('is-dragging');
        if (ev && viewport.releasePointerCapture) {
            try { viewport.releasePointerCapture(ev.pointerId); } catch (e) {}
        }
    }
    viewport.addEventListener('pointerup', endDrag);
    viewport.addEventListener('pointercancel', endDrag);

    // Allow pinch / Ctrl+wheel or Cmd+wheel zoom without hijacking normal chat scroll.
    viewport.addEventListener('wheel', function(ev) {
        if (!(ev.ctrlKey || ev.metaKey)) return;
        ev.preventDefault();
        var delta = ev.deltaY < 0 ? 0.2 : -0.2;
        setZoom(zoom + delta);
    }, { passive: false });

    toggleBtn.addEventListener('click', function(ev) {
        if (ev && ev.stopPropagation) ev.stopPropagation();
        var showingSource = !sourcePre.hidden;
        sourcePre.hidden = showingSource;
        viewport.hidden = !showingSource;
        resizeHandle.hidden = !showingSource;
        zoomOutBtn.hidden = !showingSource;
        zoomResetBtn.hidden = !showingSource;
        zoomInBtn.hidden = !showingSource;
        compactBtn.hidden = !showingSource;
        toggleBtn.textContent = showingSource ? 'Source' : 'Diagram';
        toggleBtn.setAttribute('aria-pressed', showingSource ? 'false' : 'true');
    });

    // Drag the bottom edge to adjust the diagram viewport height.
    var resizing = false;
    var resizeStartY = 0;
    var resizeStartH = 0;
    var minHeight = 100;

    function setViewportHeight(px) {
        // Never taller than the diagram itself, so there is no empty space below it.
        var maxHeight = Math.max(minHeight, viewport.scrollHeight);
        var clamped = Math.max(minHeight, Math.min(maxHeight, Math.round(px)));
        viewport.style.height = clamped + 'px';
        viewport.style.maxHeight = 'none';
    }

    resizeHandle.addEventListener('pointerdown', function(ev) {
        if (ev.button !== 0) return;
        ev.preventDefault();
        ev.stopPropagation();
        resizing = true;
        resizeStartY = ev.clientY;
        resizeStartH = viewport.getBoundingClientRect().height;
        resizeHandle.classList.add('is-dragging');
        if (resizeHandle.setPointerCapture) {
            try { resizeHandle.setPointerCapture(ev.pointerId); } catch (e) {}
        }
    });
    resizeHandle.addEventListener('pointermove', function(ev) {
        if (!resizing) return;
        setViewportHeight(resizeStartH + (ev.clientY - resizeStartY));
    });
    function endResize(ev) {
        if (!resizing) return;
        resizing = false;
        resizeHandle.classList.remove('is-dragging');
        if (ev && resizeHandle.releasePointerCapture) {
            try { resizeHandle.releasePointerCapture(ev.pointerId); } catch (e) {}
        }
    }
    resizeHandle.addEventListener('pointerup', endResize);
    resizeHandle.addEventListener('pointercancel', endResize);
    resizeHandle.addEventListener('dblclick', function(ev) {
        ev.stopPropagation();
        viewport.style.height = '';
        viewport.style.maxHeight = '';
    });
    resizeHandle.addEventListener('keydown', function(ev) {
        if (ev.key === 'ArrowDown' || ev.key === 'ArrowUp') {
            ev.preventDefault();
            var step = ev.shiftKey ? 80 : 32;
            var cur = viewport.getBoundingClientRect().height;
            setViewportHeight(cur + (ev.key === 'ArrowDown' ? step : -step));
        } else if (ev.key === 'Home') {
            ev.preventDefault();
            viewport.style.height = '';
            viewport.style.maxHeight = '';
        }
    });

    parent.appendChild(card);

    if (!source) return;

    var renderSeq = 0;
    function drawDiagram() {
        var mine = ++renderSeq;
        var themeName = _mermaidThemeName();
        var drawn = compact ? _mermaidCompactSource(source) : source;
        var cacheKey = _mermaidCacheVersion + '\n' + themeName + '\n' + drawn;
        if (_mermaidSvgCache.has(cacheKey)) {
            showSvg(_mermaidSvgCache.get(cacheKey));
            return;
        }

        _mermaidLoadLib().then(function(lib) {
            if (!card.isConnected) return;
            _mermaidEnsureInit(lib, themeName);
            return Promise.resolve(lib.parse(drawn, { suppressErrors: true })).then(function(ok) {
                if (!ok || !card.isConnected) return;
                var id = 'pv-mermaid-' + (++_mermaidRenderSeq);
                return lib.render(id, drawn, _mermaidRenderHost()).then(function(result) {
                    var svg = result && result.svg ? result.svg : '';
                    if (!svg) return;
                    _mermaidCacheSet(cacheKey, svg);
                    // A quicker click on Compact may have started a newer drawing.
                    if (card.isConnected && mine === renderSeq) {
                        showSvg(svg);
                    }
                });
            });
        }).catch(function() {
            // Keep the raw source block visible quietly when incomplete or unavailable.
        });
    }

    compactBtn.addEventListener('click', function(ev) {
        if (ev && ev.stopPropagation) ev.stopPropagation();
        compact = !compact;
        _mermaidSetCompactPref(compact);
        compactBtn.setAttribute('aria-pressed', compact ? 'true' : 'false');
        zoom = 1;
        // A height the writer dragged was for the old size.
        viewport.style.height = '';
        viewport.style.maxHeight = '';
        drawDiagram();
    });

    drawDiagram();
}
