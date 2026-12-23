// Source display preferences belong to the book, independent of server port.
// Each request can finish during a refresh; the server serializes updates.
var _sourcePreferencesSave = Promise.resolve();
function saveSourcePreferences(patch) {
    if (window.PROSEVIEW_STATIC) return Promise.resolve(true);
    var request = fetch('/api/settings', {method:'PATCH', headers:pvHeaders(), body:JSON.stringify(patch), keepalive:true})
            .then(function(r) { return r.json().then(function(data) {
                if (!r.ok || !data.ok) throw new Error(data.error || 'Could not save source settings');
                if (!data.source_settings) throw new Error('Restart Proseview to load source settings, then choose them again.');
                return true;
            }); }).catch(function(error) {
                sidebarShowToast('Source settings were not saved: ' + error.message, true);
                return false;
            });
    _sourcePreferencesSave = Promise.all([_sourcePreferencesSave, request]).then(function(results) { return results[1]; });
    return _sourcePreferencesSave;
}
