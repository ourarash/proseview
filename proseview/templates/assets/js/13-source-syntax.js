// Source-only highlighting. Languages return sorted UTF-16 ranges, never HTML.
// Rendering is safe for manuscript text and independent of any editor or scene.
var SourceSyntax = (function() {
    var languages = new Map(), renders = new WeakMap();

    function registerLanguage(name, load) {
        languages.set(name, {load:load, language:null, pending:null});
    }

    function loadLanguage(name) {
        var entry = languages.get(name);
        if (!entry) return Promise.reject(new Error('Unknown source language: ' + name));
        if (entry.language) return Promise.resolve(entry.language);
        if (!entry.pending) {
            entry.pending = Promise.resolve().then(entry.load).then(function(language) {
                if (!language || typeof language.tokenize !== 'function') throw new Error('Invalid source language: ' + name);
                entry.language = language; return language;
            }).catch(function(error) { entry.pending = null; throw error; });
        }
        return entry.pending;
    }

    function paint(code, text, ranges) {
        var fragment = document.createDocumentFragment(), at = 0;
        ranges.forEach(function(range) {
            if (!Number.isInteger(range.from) || !Number.isInteger(range.to) || range.from < at
                || range.to <= range.from || range.to > text.length
                || !/^syntax-[a-z-]+(?: syntax-[a-z-]+)*$/.test(range.className)) {
                throw new Error('Invalid source syntax range');
            }
            if (range.from > at) fragment.appendChild(document.createTextNode(text.slice(at,range.from)));
            var span = document.createElement('span');
            span.className = range.className; span.textContent = text.slice(range.from,range.to);
            fragment.appendChild(span); at = range.to;
        });
        if (at < text.length) fragment.appendChild(document.createTextNode(text.slice(at)));
        code.replaceChildren(fragment); code.dataset.syntaxState = 'ready';
    }

    function render(code, value, language) {
        var text = String(value), revision = {}, entry = languages.get(language);
        renders.set(code,revision); code.classList.add('source-syntax');
        function apply(loaded) {
            if (renders.get(code) !== revision) return false;
            paint(code,text,loaded.tokenize(text)); return true;
        }
        function fallback() {
            if (renders.get(code) === revision) {
                code.textContent = text; code.dataset.syntaxState = 'plain';
            }
            return false;
        }
        if (entry && entry.language) {
            try { return Promise.resolve(apply(entry.language)); }
            catch (error) { return Promise.resolve(fallback()); }
        }
        code.textContent = text; code.dataset.syntaxState = 'loading';
        return loadLanguage(language).then(apply).catch(fallback);
    }

    return {
        registerLanguage:registerLanguage,
        tokenize:function(text, language) { return loadLanguage(language).then(function(loaded) { return loaded.tokenize(text); }); },
        render:render,
        cancel:function(code) { renders.delete(code); }
    };
})();
