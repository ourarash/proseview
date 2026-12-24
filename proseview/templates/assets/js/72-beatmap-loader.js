// ── Beat Map: loaded on first use ───────────────────────────────────────
// The beat map (assets/lazy/beatmap.js) arrives with the first scene opened,
// so the dashboard does not carry it. Until then these stand in: the pin's
// state is answered here, and every other call waits for the script, which
// replaces them. A static copy of the book inlines the script instead.
var _beatMapLoad = null;
function ensureBeatMapScript(opener) {
    if (!_beatMapLoad) {
        _beatMapLoad = new Promise(function (resolve, reject) {
            // When loadSceneBeatMap fetched it, that call opens the right
            // scene and the script's own boot-time load would only draw the
            // pane a second time. Any other first call (the pinned pane
            // placing itself, a chat card's update) loads nothing, so the
            // boot-time load has to run or the map shows as not generated.
            window._beatMapLoadedOnDemand = opener === 'loadSceneBeatMap';
            var script = document.createElement('script');
            script.src = '/assets/lazy/beatmap.js';
            script.onload = resolve;
            script.onerror = reject;
            document.head.appendChild(script);
        }).then(function () {
            // A pinned map takes its side column once it can be drawn there.
            if (beatMapPinActive() && typeof renderBtwSplit === 'function') renderBtwSplit();
        }, function (error) { _beatMapLoad = null; throw error; });
    }
    return _beatMapLoad;
}

var BEATMAP_PIN_KEY = 'proseview_beatmap_pinned';

function beatMapIsPinned() {
    if (!AI_ON) return false;
    try { return localStorage.getItem(BEATMAP_PIN_KEY) === '1'; } catch (e) { return false; }
}

// Below this the prose would be crushed between two columns, so a pinned map
// goes back to its tab until the window is wide again.
var BEATMAP_PIN_MIN_VIEWPORT = 1280;

function beatMapPinFits() {
    var root = document.documentElement;
    if (root.dataset.cssZoom === 'true' || root.dataset.utilityOverlay === 'true') return false;
    var vw = typeof workspaceLogicalViewportWidth === 'function' ? workspaceLogicalViewportWidth() : window.innerWidth;
    return vw >= BEATMAP_PIN_MIN_VIEWPORT;
}

// Pinned and with room for it: the map is in the side column.
function beatMapPinActive() {
    return beatMapIsPinned() && beatMapPinFits();
}

function beatMapPinVisible(panel) {
    if (!beatMapPinActive() || !panel || panel.hidden) return false;
    return typeof _sceneScopedViewIsOpen !== 'function' || _sceneScopedViewIsOpen();
}

['loadSceneBeatMap', 'updateBeatMapState', 'renderSceneBeatMapPane', 'placeBeatMapPane',
 'setBeatMapPinned', 'toggleBeatMapPlacement', 'switchBeatMapPlacement', 'renderHorizontalStrip',
 'showHorizontalStrip', 'hideHorizontalStrip', 'toggleHorizontalStrip', 'selectBeat', 'selectMoment',
 'jumpToActiveMoment', 'deleteSceneBeatMap'].forEach(function (name) {
    var stub = function () {
        var args = arguments;
        if (window.PROSEVIEW_STATIC || !AI_ON) return;
        ensureBeatMapScript(name).then(function () {
            if (window[name] !== stub) window[name].apply(window, args);
        }, function () {
            // Offline, or the page is closing: the next call tries again.
        });
    };
    window[name] = stub;
});
window.getBeatMapData = function () { return null; };
